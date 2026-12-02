"""G6-03 deterministic read-only reason classification for lots and request lines.

Supports both ``CURRENT_STATE`` and ``RUN_SNAPSHOT`` evaluation using G5 candidate
matching rules, live inventory/request/commitment views, and provenance checks.
Never invokes AI, never infers fraud, and never mutates database state.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import sqlite3
from typing import Literal

from app.v3.catalog import BY_ID, read_catalog_sync_status, unconfirmed_functional_fields, validate_attributes, validate_request_requirements
from app.v3.compatibility import (
    POLICY_VERSION,
    VN,
    MatchingContext,
    MatchingInputError,
    _matches,
    build_candidate_graph,
    parse_timestamp,
    seed_context,
    validated_snapshot,
)
from app.v3.contracts import AllocationLine, Demand, Snapshot, Supply
from app.v3.phase2.contracts import (
    OwnerReasonOut,
    OwnerReasonPage,
    ReasonCode,
    ReasonEvidence,
    ReasonOut,
    ReasonPage,
)
from app.v3.phase2.db_phase2 import has_table, load_labels_vi, parse_utc_z, utc_now_z
from app.v3.phase2.errors import Phase2Error
from app.v3.verification import check_supply_safety, compute_catalog_hash


def _item_vi(item_type_id: str) -> str:
    labels = load_labels_vi()
    return labels["item"].get(item_type_id, BY_ID[item_type_id]["name"])


def _unit_vi(item_type_id: str) -> str:
    labels = load_labels_vi()
    unit = BY_ID[item_type_id]["unit"]
    return labels["unit"].get(unit, unit)


def format_owner_reason_message(
    *,
    entity_kind: Literal["LOT", "REQUEST_LINE"],
    entity_id: int,
    item_type_id: str,
    quantity: int,
    reason_code: ReasonCode,
) -> str:
    """Build sanitized owner-facing Vietnamese message without counterpart/competitor details."""
    item_name = _item_vi(item_type_id)
    unit_name = _unit_vi(item_type_id)
    if entity_kind == "LOT":
        prefix = f"Lô vật phẩm #{entity_id} ({quantity} {unit_name} {item_name}): "
        messages: dict[str, str] = {
            "NO_DEMAND": "Hiện chưa có nhu cầu đang mở cần thêm loại vật phẩm này.",
            "NO_SUPPLY": "Hiện không còn số lượng nguồn cung khả dụng.",
            "INCOMPATIBLE": "Chưa khớp điều kiện phân loại, thuộc tính hoặc hạn sử dụng của các nhu cầu hiện tại.",
            "COMPETITION": "Các nhu cầu phù hợp đã được đáp ứng bởi lô vật phẩm hợp lệ khác trong đợt phân bổ.",
            "AWAITING_CONFIRMATION": "Đã được phân bổ và đang chờ hoàn tất xác nhận bàn giao.",
            "INSUFFICIENT_EVIDENCE": "Chưa đủ dữ liệu đối chiếu hoặc đang chờ đợt chạy phân bổ tiếp theo.",
            "FULFILLED": "Đã hoàn tất bàn giao và xác nhận nhận vật phẩm.",
        }
        return prefix + messages[reason_code]

    prefix = f"Dòng yêu cầu #{entity_id} ({quantity} {unit_name} {item_name}): "
    messages = {
        "NO_DEMAND": "Dòng yêu cầu hiện không còn số lượng cần phân bổ.",
        "NO_SUPPLY": "Kho hiện chưa có nguồn cung khả dụng thuộc loại vật phẩm này.",
        "INCOMPATIBLE": "Nguồn cung cùng loại hiện có chưa đáp ứng điều kiện thuộc tính hoặc tình trạng yêu cầu.",
        "COMPETITION": "Nguồn cung phù hợp hiện có đã được phân bổ cho các yêu cầu hợp lệ khác do giới hạn số lượng.",
        "AWAITING_CONFIRMATION": "Đã có cam kết phân bổ và đang chờ xác nhận sẵn sàng/nhận vật phẩm.",
        "INSUFFICIENT_EVIDENCE": "Chưa đủ dữ liệu đối chiếu hoặc đang chờ đợt chạy phân bổ tiếp theo.",
        "FULFILLED": "Nhu cầu đã được đáp ứng và xác nhận nhận đầy đủ.",
    }
    return prefix + messages[reason_code]


def _read_setting(conn: sqlite3.Connection, key: str) -> object | None:
    row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None:
        return None
    try:
        return json.loads(row["value_json"])
    except (TypeError, json.JSONDecodeError):
        return None


def _load_live_matching_context(conn: sqlite3.Connection) -> tuple[MatchingContext | None, list[str]]:
    missing: list[str] = []
    if not read_catalog_sync_status(conn)["definition_in_sync"]:
        missing.append("catalog_sync")
    expiry = _read_setting(conn, "min_expiry_days")
    if type(expiry) is not int or not (0 <= expiry <= 36500):
        missing.append("min_expiry_days")
    if missing:
        return None, missing
    active_ids = frozenset(
        str(r[0]) for r in conn.execute("SELECT id FROM item_types WHERE active = 1").fetchall()
    )
    try:
        return seed_context(min_expiry_days=expiry, active_item_ids=active_ids), []
    except MatchingInputError:
        return None, ["matching_context"]


def _evaluate_run_snapshot(
    conn: sqlite3.Connection,
    *,
    run_id: int,
    evaluated_at: str,
) -> list[tuple[int, str, ReasonOut]]:
    """Return list of (owner_user_id, owner_role, ReasonOut) from a persisted allocation run."""
    run = conn.execute("SELECT * FROM allocation_runs WHERE id = ?", (run_id,)).fetchone()
    if run is None:
        raise Phase2Error(404, "RUN_NOT_FOUND", f"Không tìm thấy đợt phân bổ #{run_id}.", ["run_id"])

    lot_owners = {
        int(r["id"]): int(r["donor_id"])
        for r in conn.execute(
            "SELECT l.id, df.donor_id FROM inventory_lots l "
            "JOIN donation_lines dl ON dl.id = l.donation_line_id "
            "JOIN donation_forms df ON df.id = dl.donation_id"
        ).fetchall()
    }
    req_owners = {
        int(r["id"]): int(r["recipient_id"])
        for r in conn.execute(
            "SELECT rl.id, rf.recipient_id FROM request_lines rl "
            "JOIN request_forms rf ON rf.id = rl.request_id"
        ).fetchall()
    }

    try:
        raw_snap = json.loads(run["snapshot_json"])
        snap = Snapshot.model_validate(raw_snap)
        cfg = json.loads(run["config_json"])
        if not isinstance(cfg, dict):
            cfg = {}
    except Exception as exc:
        raise Phase2Error(422, "CORRUPT_RUN_SNAPSHOT", f"Dữ liệu snapshot của đợt #{run_id} không hợp lệ.") from exc

    missing_meta: list[str] = []
    if cfg.get("policy_version") != POLICY_VERSION:
        missing_meta.append("policy_version")
    if cfg.get("catalog_hash") != compute_catalog_hash():
        missing_meta.append("catalog_hash")
    min_exp = cfg.get("min_expiry_days")
    if type(min_exp) is not int or not (0 <= min_exp <= 36500):
        missing_meta.append("min_expiry_days")
    active_raw = cfg.get("active_item_ids")
    if not isinstance(active_raw, list) or not all(isinstance(x, str) and x in BY_ID for x in active_raw):
        missing_meta.append("active_item_ids")

    ctx: MatchingContext | None = None
    graph = None
    if not missing_meta:
        try:
            ctx = seed_context(min_expiry_days=min_exp, active_item_ids=frozenset(active_raw))
            snap = validated_snapshot(snap, ctx)
            graph = build_candidate_graph(snap, ctx)
        except MatchingInputError:
            missing_meta.append("validated_snapshot")

    alloc_lines = [
        AllocationLine(
            lot_id=int(r["lot_id"]),
            request_line_id=int(r["request_line_id"]),
            quantity=int(r["quantity"]),
        )
        for r in conn.execute(
            "SELECT lot_id, request_line_id, quantity FROM allocation_lines WHERE run_id = ? ORDER BY id",
            (run_id,),
        ).fetchall()
    ]

    if missing_meta or ctx is None or graph is None:
        results: list[tuple[int, str, ReasonOut]] = []
        for s in sorted(snap.items, key=lambda x: x.lot_id):
            results.append(
                (
                    lot_owners.get(s.lot_id, 0),
                    "DONOR",
                    ReasonOut(
                        entity_kind="LOT",
                        entity_id=s.lot_id,
                        item_type_id=s.item_type_id,
                        quantity=s.quantity,
                        reason_code="INSUFFICIENT_EVIDENCE",
                        evidence=ReasonEvidence(
                            source="RUN_SNAPSHOT",
                            evidence_complete=False,
                            missing_fields=list(missing_meta),
                        ),
                        evaluated_at=evaluated_at,
                        run_id=run_id,
                    ),
                )
            )
        for d in sorted(snap.requests, key=lambda x: x.request_line_id):
            results.append(
                (
                    req_owners.get(d.request_line_id, 0),
                    "RECIPIENT",
                    ReasonOut(
                        entity_kind="REQUEST_LINE",
                        entity_id=d.request_line_id,
                        item_type_id=d.item_type_id,
                        quantity=d.quantity,
                        reason_code="INSUFFICIENT_EVIDENCE",
                        evidence=ReasonEvidence(
                            source="RUN_SNAPSHOT",
                            evidence_complete=False,
                            missing_fields=list(missing_meta),
                        ),
                        evaluated_at=evaluated_at,
                        run_id=run_id,
                    ),
                )
            )
        return results

    alloc_by_lot: Counter[int] = Counter()
    alloc_by_req: Counter[int] = Counter()
    for ln in alloc_lines:
        alloc_by_lot[ln.lot_id] += ln.quantity
        alloc_by_req[ln.request_line_id] += ln.quantity

    run_lot_reserved: Counter[int] = Counter()
    run_lot_received: Counter[int] = Counter()
    run_req_reserved: Counter[int] = Counter()
    run_req_received: Counter[int] = Counter()
    if run["status"] == "APPROVED":
        comm_rows = conn.execute(
            "SELECT lot_id, request_line_id, reserved_quantity, received_quantity "
            "FROM v_commitment_quantities WHERE run_id = ?",
            (run_id,),
        ).fetchall()
        for cr in comm_rows:
            run_lot_reserved[int(cr["lot_id"])] += int(cr["reserved_quantity"])
            run_lot_received[int(cr["lot_id"])] += int(cr["received_quantity"])
            run_req_reserved[int(cr["request_line_id"])] += int(cr["reserved_quantity"])
            run_req_received[int(cr["request_line_id"])] += int(cr["received_quantity"])

    lots_by_type: dict[str, list[Supply]] = defaultdict(list)
    for s in snap.items:
        lots_by_type[s.item_type_id].append(s)
    reqs_by_type: dict[str, list[Demand]] = defaultdict(list)
    for d in snap.requests:
        reqs_by_type[d.item_type_id].append(d)

    edges_by_lot: dict[int, set[int]] = defaultdict(set)
    edges_by_req: dict[int, set[int]] = defaultdict(set)
    for lid, rlid in graph.edges:
        edges_by_lot[lid].add(rlid)
        edges_by_req[rlid].add(lid)

    out: list[tuple[int, str, ReasonOut]] = []

    # 1. Supply lots in run snapshot
    for s in sorted(snap.items, key=lambda x: x.lot_id):
        unconfirmed = unconfirmed_functional_fields(s.item_type_id, s.attributes)
        same_demands = reqs_by_type[s.item_type_id]
        open_dem = sum(d.quantity for d in same_demands)
        compat_reqs = edges_by_lot[s.lot_id]
        alloc_q = alloc_by_lot[s.lot_id]
        rem = s.quantity - alloc_q
        res_q = run_lot_reserved[s.lot_id]
        rec_q = run_lot_received[s.lot_id]

        if unconfirmed:
            code: ReasonCode = "INSUFFICIENT_EVIDENCE"
            qty = rem if rem > 0 else s.quantity
            ev = ReasonEvidence(
                source="RUN_SNAPSHOT",
                evidence_complete=False,
                available_supply=s.quantity,
                open_demand=open_dem,
                eligible_edges=len(compat_reqs),
                reserved=res_q,
                received=rec_q,
                missing_fields=list(unconfirmed),
            )
        elif rem == 0:
            if run["status"] == "APPROVED":
                if res_q > 0:
                    code, qty = "AWAITING_CONFIRMATION", res_q
                elif rec_q > 0:
                    code, qty = "FULFILLED", rec_q
                else:
                    code, qty = "INSUFFICIENT_EVIDENCE", 0
            elif run["status"] == "PROPOSED" and alloc_q > 0:
                code, qty = "AWAITING_CONFIRMATION", alloc_q
            else:
                code, qty = "INSUFFICIENT_EVIDENCE", s.quantity
            ev = ReasonEvidence(
                source="RUN_SNAPSHOT",
                evidence_complete=(code != "INSUFFICIENT_EVIDENCE"),
                available_supply=s.quantity,
                open_demand=open_dem,
                eligible_edges=len(compat_reqs),
                reserved=res_q,
                received=rec_q,
                competing_lines=0,
                competed_units=0,
            )
        else:
            qty = rem
            if open_dem == 0:
                code = "NO_DEMAND"
                comp_lines, comp_units = 0, 0
                complete = True
            elif not compat_reqs:
                code = "INCOMPATIBLE"
                comp_lines, comp_units = 0, 0
                complete = True
            else:
                comp_units = sum(
                    ln.quantity
                    for ln in alloc_lines
                    if ln.request_line_id in compat_reqs and ln.lot_id != s.lot_id
                )
                comp_lines = len(
                    {
                        ln.lot_id
                        for ln in alloc_lines
                        if ln.request_line_id in compat_reqs and ln.lot_id != s.lot_id
                    }
                )
                unmet_compat = sum(
                    d.quantity - alloc_by_req[d.request_line_id]
                    for d in same_demands
                    if d.request_line_id in compat_reqs
                )
                if unmet_compat == 0:
                    if comp_units > 0:
                        code = "COMPETITION"
                        complete = True
                    else:
                        code = "NO_DEMAND"
                        complete = True
                else:
                    code = "INSUFFICIENT_EVIDENCE"
                    complete = False
            ev = ReasonEvidence(
                source="RUN_SNAPSHOT",
                evidence_complete=complete,
                available_supply=s.quantity,
                open_demand=open_dem,
                eligible_edges=len(compat_reqs),
                reserved=res_q,
                received=rec_q,
                competing_lines=comp_lines,
                competed_units=comp_units,
                missing_fields=[] if complete else ["unallocated_compatible_edge"],
            )

        out.append(
            (
                lot_owners.get(s.lot_id, 0),
                "DONOR",
                ReasonOut(
                    entity_kind="LOT",
                    entity_id=s.lot_id,
                    item_type_id=s.item_type_id,
                    quantity=qty,
                    reason_code=code,
                    evidence=ev,
                    evaluated_at=evaluated_at,
                    run_id=run_id,
                ),
            )
        )

    # 2. Demand lines in run snapshot
    for d in sorted(snap.requests, key=lambda x: x.request_line_id):
        same_lots = lots_by_type[d.item_type_id]
        avail_sup = sum(s.quantity for s in same_lots)
        compat_lots = edges_by_req[d.request_line_id]
        alloc_q = alloc_by_req[d.request_line_id]
        rem = d.quantity - alloc_q
        res_q = run_req_reserved[d.request_line_id]
        rec_q = run_req_received[d.request_line_id]

        if rem == 0:
            if run["status"] == "APPROVED":
                if res_q > 0:
                    code, qty = "AWAITING_CONFIRMATION", res_q
                elif rec_q > 0:
                    code, qty = "FULFILLED", rec_q
                else:
                    code, qty = "INSUFFICIENT_EVIDENCE", 0
            elif run["status"] == "PROPOSED" and alloc_q > 0:
                code, qty = "AWAITING_CONFIRMATION", alloc_q
            else:
                code, qty = "INSUFFICIENT_EVIDENCE", d.quantity
            ev = ReasonEvidence(
                source="RUN_SNAPSHOT",
                evidence_complete=(code != "INSUFFICIENT_EVIDENCE"),
                available_supply=avail_sup,
                open_demand=d.quantity,
                eligible_edges=len(compat_lots),
                reserved=res_q,
                received=rec_q,
                competing_lines=0,
                competed_units=0,
            )
        else:
            qty = rem
            if avail_sup == 0:
                code = "NO_SUPPLY"
                comp_lines, comp_units = 0, 0
                complete = True
            elif not compat_lots:
                code = "INCOMPATIBLE"
                comp_lines, comp_units = 0, 0
                complete = True
            else:
                comp_units = sum(
                    ln.quantity
                    for ln in alloc_lines
                    if ln.lot_id in compat_lots and ln.request_line_id != d.request_line_id
                )
                comp_lines = len(
                    {
                        ln.request_line_id
                        for ln in alloc_lines
                        if ln.lot_id in compat_lots and ln.request_line_id != d.request_line_id
                    }
                )
                unused_compat = sum(
                    s.quantity - alloc_by_lot[s.lot_id]
                    for s in same_lots
                    if s.lot_id in compat_lots
                )
                if unused_compat == 0:
                    if comp_units > 0:
                        code = "COMPETITION"
                        complete = True
                    else:
                        code = "NO_SUPPLY"
                        complete = True
                else:
                    code = "INSUFFICIENT_EVIDENCE"
                    complete = False
            ev = ReasonEvidence(
                source="RUN_SNAPSHOT",
                evidence_complete=complete,
                available_supply=avail_sup,
                open_demand=d.quantity,
                eligible_edges=len(compat_lots),
                reserved=res_q,
                received=rec_q,
                competing_lines=comp_lines,
                competed_units=comp_units,
                missing_fields=[] if complete else ["unused_compatible_supply"],
            )

        out.append(
            (
                req_owners.get(d.request_line_id, 0),
                "RECIPIENT",
                ReasonOut(
                    entity_kind="REQUEST_LINE",
                    entity_id=d.request_line_id,
                    item_type_id=d.item_type_id,
                    quantity=qty,
                    reason_code=code,
                    evidence=ev,
                    evaluated_at=evaluated_at,
                    run_id=run_id,
                ),
            )
        )

    return out


def _evaluate_current_state(
    conn: sqlite3.Connection,
    *,
    evaluated_at: str,
) -> list[tuple[int, str, ReasonOut]]:
    """Evaluate CURRENT_STATE reasons across live inventory_lots and approved request_lines."""
    ctx, ctx_missing = _load_live_matching_context(conn)
    local_day = parse_timestamp(evaluated_at).astimezone(VN).date()

    legacy_reverify = False
    legacy_ids: set[int] = set()
    if has_table(conn, "p2_meta") and has_table(conn, "p2_legacy_lots"):
        meta = conn.execute("SELECT legacy_lot_policy FROM p2_meta WHERE id = 1").fetchone()
        if meta is not None and meta["legacy_lot_policy"] == "REVERIFY":
            legacy_reverify = True
        legacy_ids = {
            int(r[0]) for r in conn.execute("SELECT lot_id FROM p2_legacy_lots").fetchall()
        }

    lot_rows = conn.execute(
        "SELECT v.*, df.donor_id, df.status AS form_status, df.revision AS form_revision, "
        "t.active AS item_active "
        "FROM v_inventory_quantities v "
        "JOIN donation_lines dl ON dl.id = v.donation_line_id "
        "JOIN donation_forms df ON df.id = dl.donation_id "
        "JOIN item_types t ON t.id = v.item_type_id "
        "ORDER BY v.id"
    ).fetchall()

    req_rows = conn.execute(
        "SELECT v.*, t.active AS item_active "
        "FROM v_request_quantities v "
        "JOIN item_types t ON t.id = v.item_type_id "
        "WHERE v.form_status IN ('APPROVED', 'CLOSED') AND v.approved_quantity > 0 "
        "ORDER BY v.id"
    ).fetchall()

    comm_rows = conn.execute(
        "SELECT lot_id, request_line_id, reserved_quantity, received_quantity "
        "FROM v_commitment_quantities "
        "WHERE reserved_quantity + received_quantity > 0"
    ).fetchall()
    comm_by_lot: list[dict[str, int]] = [
        {
            "lot_id": int(r["lot_id"]),
            "request_line_id": int(r["request_line_id"]),
            "committed": int(r["reserved_quantity"]) + int(r["received_quantity"]),
        }
        for r in comm_rows
    ]

    if ctx is None:
        out_missing: list[tuple[int, str, ReasonOut]] = []
        for lr in lot_rows:
            phys = (
                int(lr["approved_quantity"])
                - int(lr["withdrawn_quantity"])
                - int(lr["reserved_quantity"])
                - int(lr["delivered_quantity"])
            )
            out_missing.append(
                (
                    int(lr["donor_id"]),
                    "DONOR",
                    ReasonOut(
                        entity_kind="LOT",
                        entity_id=int(lr["id"]),
                        item_type_id=str(lr["item_type_id"]),
                        quantity=max(0, phys),
                        reason_code="INSUFFICIENT_EVIDENCE",
                        evidence=ReasonEvidence(
                            source="CURRENT_STATE",
                            evidence_complete=False,
                            reserved=int(lr["reserved_quantity"]),
                            received=int(lr["delivered_quantity"]),
                            missing_fields=list(ctx_missing),
                        ),
                        evaluated_at=evaluated_at,
                    ),
                )
            )
        for rr in req_rows:
            out_missing.append(
                (
                    int(rr["recipient_id"]),
                    "RECIPIENT",
                    ReasonOut(
                        entity_kind="REQUEST_LINE",
                        entity_id=int(rr["id"]),
                        item_type_id=str(rr["item_type_id"]),
                        quantity=max(0, int(rr["remaining_quantity"])),
                        reason_code="INSUFFICIENT_EVIDENCE",
                        evidence=ReasonEvidence(
                            source="CURRENT_STATE",
                            evidence_complete=False,
                            reserved=int(rr["reserved_quantity"]),
                            received=int(rr["received_quantity"]),
                            missing_fields=list(ctx_missing),
                        ),
                        evaluated_at=evaluated_at,
                    ),
                )
            )
        return out_missing

    # Build parsed Supply & Demand models for pairwise checks
    lot_info: dict[int, dict] = {}
    lots_by_type: dict[str, list[int]] = defaultdict(list)
    for lr in lot_rows:
        lid = int(lr["id"])
        item_id = str(lr["item_type_id"])
        lots_by_type[item_id].append(lid)
        approved_q = int(lr["approved_quantity"])
        withdrawn_q = int(lr["withdrawn_quantity"])
        res_q = int(lr["reserved_quantity"])
        rec_q = int(lr["delivered_quantity"])
        phys_free = approved_q - withdrawn_q - res_q - rec_q

        lot_missing: list[str] = []
        attrs: dict = {}
        try:
            attrs = json.loads(lr["attributes_json"])
            if not isinstance(attrs, dict):
                raise ValueError("not dict")
            validate_attributes(item_id, lr["subtype"], attrs, supply=True)
        except Exception:
            lot_missing.append("attributes_json")

        if lr["form_status"] != "APPROVED":
            lot_missing.append("donation_approval_provenance")
        if legacy_reverify and lid in legacy_ids:
            lot_missing.append("legacy_lot_reverification")
        if not lot_missing:
            unconf = unconfirmed_functional_fields(item_id, attrs)
            if unconf:
                lot_missing.extend(unconf)

        supply_obj: Supply | None = None
        live_eligible_free = 0
        if not lot_missing:
            supply_obj = Supply(
                lot_id=lid,
                item_type_id=item_id,
                subtype=lr["subtype"],
                attributes=attrs,
                condition=lr["condition"],
                expiry_date=lr["expiry_date"],
                quantity=max(1, phys_free if phys_free > 0 else approved_q),
            )
            if (
                phys_free > 0
                and lr["status"] == "AVAILABLE"
                and lr["form_status"] == "APPROVED"
                and int(lr["item_active"]) == 1
            ):
                try:
                    check_supply_safety(supply_obj, local_day, min_expiry_days=ctx.min_expiry_days)
                    live_eligible_free = phys_free
                except Exception:
                    live_eligible_free = 0

        lot_info[lid] = {
            "row": lr,
            "donor_id": int(lr["donor_id"]),
            "item_type_id": item_id,
            "approved": approved_q,
            "withdrawn": withdrawn_q,
            "reserved": res_q,
            "received": rec_q,
            "phys_free": phys_free,
            "eligible_free": live_eligible_free,
            "missing": lot_missing,
            "supply": supply_obj,
        }

    req_info: dict[int, dict] = {}
    reqs_by_type: dict[str, list[int]] = defaultdict(list)
    for rr in req_rows:
        rlid = int(rr["id"])
        item_id = str(rr["item_type_id"])
        reqs_by_type[item_id].append(rlid)
        rem_q = int(rr["remaining_quantity"])
        res_q = int(rr["reserved_quantity"])
        rec_q = int(rr["received_quantity"])
        req_missing: list[str] = []
        reqs_dict: dict = {}
        try:
            reqs_dict = json.loads(rr["requirements_json"])
            if not isinstance(reqs_dict, dict):
                raise ValueError("not dict")
            validate_request_requirements(item_id, rr["subtype"], reqs_dict)
        except Exception:
            req_missing.append("requirements_json")

        demand_obj: Demand | None = None
        if not req_missing and rr["approved_at"] is not None:
            try:
                demand_obj = Demand(
                    request_id=int(rr["request_id"]),
                    request_line_id=rlid,
                    line_order=int(rr["line_order"]),
                    approved_at=str(rr["approved_at"]),
                    item_type_id=item_id,
                    subtype=rr["subtype"],
                    requirements=reqs_dict,
                    min_condition=rr["min_condition"],
                    quantity=max(1, rem_q if rem_q > 0 else int(rr["approved_quantity"])),
                )
            except Exception:
                req_missing.append("demand_model")
        else:
            if rr["approved_at"] is None:
                req_missing.append("approved_at")

        req_info[rlid] = {
            "row": rr,
            "recipient_id": int(rr["recipient_id"]),
            "item_type_id": item_id,
            "approved": int(rr["approved_quantity"]),
            "cancelled": int(rr["cancelled_quantity"]),
            "reserved": res_q,
            "received": rec_q,
            "remaining": rem_q,
            "missing": req_missing,
            "demand": demand_obj,
        }

    out: list[tuple[int, str, ReasonOut]] = []

    # Evaluate LOTs
    for lid in sorted(lot_info):
        li = lot_info[lid]
        item_id = li["item_type_id"]
        same_rids = reqs_by_type[item_id]
        open_rids = [rid for rid in same_rids if req_info[rid]["remaining"] > 0]
        open_dem_units = sum(req_info[rid]["remaining"] for rid in open_rids)
        avail_type_supply = sum(lot_info[x]["eligible_free"] for x in lots_by_type[item_id])

        if li["missing"] or li["phys_free"] < 0:
            miss = list(li["missing"]) or ["negative_balance"]
            out.append(
                (
                    li["donor_id"],
                    "DONOR",
                    ReasonOut(
                        entity_kind="LOT",
                        entity_id=lid,
                        item_type_id=item_id,
                        quantity=max(0, li["phys_free"]),
                        reason_code="INSUFFICIENT_EVIDENCE",
                        evidence=ReasonEvidence(
                            source="CURRENT_STATE",
                            evidence_complete=False,
                            available_supply=li["eligible_free"],
                            open_demand=open_dem_units,
                            reserved=li["reserved"],
                            received=li["received"],
                            missing_fields=miss,
                        ),
                        evaluated_at=evaluated_at,
                    ),
                )
            )
            continue

        if li["phys_free"] == 0:
            if li["reserved"] > 0:
                code: ReasonCode = "AWAITING_CONFIRMATION"
                qty = li["reserved"]
                complete = True
            elif li["received"] > 0:
                code = "FULFILLED"
                qty = li["received"]
                complete = True
            else:
                code = "INSUFFICIENT_EVIDENCE"
                qty = 0
                complete = False
            out.append(
                (
                    li["donor_id"],
                    "DONOR",
                    ReasonOut(
                        entity_kind="LOT",
                        entity_id=lid,
                        item_type_id=item_id,
                        quantity=qty,
                        reason_code=code,
                        evidence=ReasonEvidence(
                            source="CURRENT_STATE",
                            evidence_complete=complete,
                            available_supply=0,
                            open_demand=open_dem_units,
                            eligible_edges=0,
                            reserved=li["reserved"],
                            received=li["received"],
                            competing_lines=0,
                            competed_units=0,
                            missing_fields=[] if complete else ["withdrawn_lot"],
                        ),
                        evaluated_at=evaluated_at,
                    ),
                )
            )
            continue

        # phys_free > 0 (residual supply exists)
        qty = li["phys_free"]
        sup_obj: Supply = li["supply"]
        if li["eligible_free"] == 0:
            # Physically free, but BLOCKED / expired / inactive item_type
            code = "NO_DEMAND" if open_dem_units == 0 else "INCOMPATIBLE"
            out.append(
                (
                    li["donor_id"],
                    "DONOR",
                    ReasonOut(
                        entity_kind="LOT",
                        entity_id=lid,
                        item_type_id=item_id,
                        quantity=qty,
                        reason_code=code,
                        evidence=ReasonEvidence(
                            source="CURRENT_STATE",
                            evidence_complete=True,
                            available_supply=0,
                            open_demand=open_dem_units,
                            eligible_edges=0,
                            reserved=li["reserved"],
                            received=li["received"],
                            competing_lines=0,
                            competed_units=0,
                        ),
                        evaluated_at=evaluated_at,
                    ),
                )
            )
            continue

        compat_open_rids = [
            rid
            for rid in open_rids
            if req_info[rid]["demand"] is not None
            and _matches(sup_obj, req_info[rid]["demand"], local_day, ctx).compatible
        ]

        if compat_open_rids:
            # Compatible open supply AND compatible open demand both exist right now without allocation
            code = "INSUFFICIENT_EVIDENCE"
            complete = False
            comp_lines, comp_units = 0, 0
            miss = ["pending_allocation_run"]
        else:
            # Check if compatible demands in the system were already satisfied by OTHER competing lots
            compat_all_rids = {
                rid
                for rid in same_rids
                if req_info[rid]["demand"] is not None
                and req_info[rid]["remaining"] == 0
                and _matches(sup_obj, req_info[rid]["demand"], local_day, ctx).compatible
            }
            comp_other = [
                c
                for c in comm_by_lot
                if c["request_line_id"] in compat_all_rids and c["lot_id"] != lid
            ]
            comp_units = sum(c["committed"] for c in comp_other)
            comp_lines = len({c["lot_id"] for c in comp_other})
            if comp_units > 0:
                code = "COMPETITION"
                complete = True
                miss = []
            elif open_dem_units == 0:
                code = "NO_DEMAND"
                complete = True
                miss = []
            else:
                code = "INCOMPATIBLE"
                complete = True
                miss = []

        out.append(
            (
                li["donor_id"],
                "DONOR",
                ReasonOut(
                    entity_kind="LOT",
                    entity_id=lid,
                    item_type_id=item_id,
                    quantity=qty,
                    reason_code=code,
                    evidence=ReasonEvidence(
                        source="CURRENT_STATE",
                        evidence_complete=complete,
                        available_supply=avail_type_supply,
                        open_demand=open_dem_units,
                        eligible_edges=len(compat_open_rids),
                        reserved=li["reserved"],
                        received=li["received"],
                        competing_lines=comp_lines,
                        competed_units=comp_units,
                        missing_fields=miss,
                    ),
                    evaluated_at=evaluated_at,
                ),
            )
        )

    # Evaluate REQUEST_LINEs
    for rlid in sorted(req_info):
        ri = req_info[rlid]
        item_id = ri["item_type_id"]
        same_lids = lots_by_type[item_id]
        open_lids = [lid for lid in same_lids if lot_info[lid]["eligible_free"] > 0]
        avail_sup_units = sum(lot_info[lid]["eligible_free"] for lid in open_lids)
        open_type_demand = sum(req_info[x]["remaining"] for x in reqs_by_type[item_id])

        if ri["missing"] or ri["remaining"] < 0:
            miss = list(ri["missing"]) or ["negative_balance"]
            out.append(
                (
                    ri["recipient_id"],
                    "RECIPIENT",
                    ReasonOut(
                        entity_kind="REQUEST_LINE",
                        entity_id=rlid,
                        item_type_id=item_id,
                        quantity=max(0, ri["remaining"]),
                        reason_code="INSUFFICIENT_EVIDENCE",
                        evidence=ReasonEvidence(
                            source="CURRENT_STATE",
                            evidence_complete=False,
                            available_supply=avail_sup_units,
                            open_demand=ri["remaining"],
                            reserved=ri["reserved"],
                            received=ri["received"],
                            missing_fields=miss,
                        ),
                        evaluated_at=evaluated_at,
                    ),
                )
            )
            continue

        if ri["remaining"] == 0:
            if ri["reserved"] > 0:
                code = "AWAITING_CONFIRMATION"
                qty = ri["reserved"]
                complete = True
            elif ri["received"] > 0:
                code = "FULFILLED"
                qty = ri["received"]
                complete = True
            else:
                code = "INSUFFICIENT_EVIDENCE"
                qty = 0
                complete = False
            out.append(
                (
                    ri["recipient_id"],
                    "RECIPIENT",
                    ReasonOut(
                        entity_kind="REQUEST_LINE",
                        entity_id=rlid,
                        item_type_id=item_id,
                        quantity=qty,
                        reason_code=code,
                        evidence=ReasonEvidence(
                            source="CURRENT_STATE",
                            evidence_complete=complete,
                            available_supply=avail_sup_units,
                            open_demand=0,
                            eligible_edges=0,
                            reserved=ri["reserved"],
                            received=ri["received"],
                            competing_lines=0,
                            competed_units=0,
                            missing_fields=[] if complete else ["cancelled_line"],
                        ),
                        evaluated_at=evaluated_at,
                    ),
                )
            )
            continue

        # remaining > 0 (unmet demand residual exists)
        qty = ri["remaining"]
        dem_obj: Demand = ri["demand"]
        compat_open_lids = [
            lid
            for lid in open_lids
            if lot_info[lid]["supply"] is not None
            and _matches(lot_info[lid]["supply"], dem_obj, local_day, ctx).compatible
        ]

        if compat_open_lids:
            code = "INSUFFICIENT_EVIDENCE"
            complete = False
            comp_lines, comp_units = 0, 0
            miss = ["pending_allocation_run"]
        else:
            # Check if compatible lots in warehouse were exhausted by OTHER competing request_lines
            compat_exhausted_lids = {
                lid
                for lid in same_lids
                if lot_info[lid]["supply"] is not None
                and lot_info[lid]["eligible_free"] == 0
                and lot_info[lid]["row"]["status"] == "AVAILABLE"
                and int(lot_info[lid]["row"]["item_active"]) == 1
                and _matches(lot_info[lid]["supply"], dem_obj, local_day, ctx).compatible
            }
            comp_other = [
                c
                for c in comm_by_lot
                if c["lot_id"] in compat_exhausted_lids and c["request_line_id"] != rlid
            ]
            comp_units = sum(c["committed"] for c in comp_other)
            comp_lines = len({c["request_line_id"] for c in comp_other})
            any_free_same_type = any(lot_info[lid]["phys_free"] > 0 for lid in same_lids)

            if comp_units > 0:
                code = "COMPETITION"
                complete = True
                miss = []
            elif any_free_same_type:
                code = "INCOMPATIBLE"
                complete = True
                miss = []
            else:
                code = "NO_SUPPLY"
                complete = True
                miss = []

        out.append(
            (
                ri["recipient_id"],
                "RECIPIENT",
                ReasonOut(
                    entity_kind="REQUEST_LINE",
                    entity_id=rlid,
                    item_type_id=item_id,
                    quantity=qty,
                    reason_code=code,
                    evidence=ReasonEvidence(
                        source="CURRENT_STATE",
                        evidence_complete=complete,
                        available_supply=avail_sup_units,
                        open_demand=open_type_demand,
                        eligible_edges=len(compat_open_lids),
                        reserved=ri["reserved"],
                        received=ri["received"],
                        competing_lines=comp_lines,
                        competed_units=comp_units,
                        missing_fields=miss,
                    ),
                    evaluated_at=evaluated_at,
                ),
            )
        )

    return out


def list_admin_reasons(
    conn: sqlite3.Connection,
    *,
    run_id: int | None = None,
    entity_kind: Literal["LOT", "REQUEST_LINE"] | None = None,
    item_type_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
    as_of_utc: str | None = None,
) -> ReasonPage:
    """Admin reason diagnostic endpoint (CURRENT_STATE or RUN_SNAPSHOT)."""
    if not (1 <= int(limit) <= 100):
        raise Phase2Error(422, "INVALID_PAGINATION", "Tham số limit phải nằm trong khoảng 1..100.", ["limit"])
    if int(offset) < 0:
        raise Phase2Error(422, "INVALID_PAGINATION", "Tham số offset không được âm.", ["offset"])
    if entity_kind is not None and entity_kind not in ("LOT", "REQUEST_LINE"):
        raise Phase2Error(422, "INVALID_ENTITY_KIND", "Loại đối tượng chỉ nhận LOT hoặc REQUEST_LINE.", ["entity_kind"])
    if item_type_id is not None and item_type_id not in BY_ID:
        raise Phase2Error(422, "UNKNOWN_ITEM_TYPE", "Loại vật phẩm không nằm trong danh mục chuẩn.", ["item_type_id"])
    if run_id is not None and int(run_id) < 1:
        raise Phase2Error(422, "INVALID_RUN_ID", "Mã đợt phân bổ phải là số nguyên dương.", ["run_id"])

    if as_of_utc is not None:
        parse_utc_z(as_of_utc, field_path="as_of_utc")
        as_of = as_of_utc
    else:
        as_of = utc_now_z()

    raw = (
        _evaluate_run_snapshot(conn, run_id=int(run_id), evaluated_at=as_of)
        if run_id is not None
        else _evaluate_current_state(conn, evaluated_at=as_of)
    )

    filtered = [
        r
        for _, _, r in raw
        if (entity_kind is None or r.entity_kind == entity_kind)
        and (item_type_id is None or r.item_type_id == item_type_id)
    ]
    filtered.sort(key=lambda r: (0 if r.entity_kind == "LOT" else 1, r.entity_id))

    total = len(filtered)
    sliced = filtered[int(offset) : int(offset) + int(limit)]
    return ReasonPage(
        as_of=as_of,
        items=sliced,
        limit=int(limit),
        offset=int(offset),
        total=total,
    )


def list_owner_reasons(
    conn: sqlite3.Connection,
    user_id: int,
    role: str,
    *,
    item_type_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
    as_of_utc: str | None = None,
) -> OwnerReasonPage:
    """Owner-scoped reason endpoint (DONOR sees own LOTs; RECIPIENT sees own REQUEST_LINEs)."""
    if role not in ("DONOR", "RECIPIENT"):
        raise Phase2Error(403, "ROLE_NOT_PERMITTED", "Vai trò hiện tại không có quyền xem mục này.")
    if not (1 <= int(limit) <= 100):
        raise Phase2Error(422, "INVALID_PAGINATION", "Tham số limit phải nằm trong khoảng 1..100.", ["limit"])
    if int(offset) < 0:
        raise Phase2Error(422, "INVALID_PAGINATION", "Tham số offset không được âm.", ["offset"])
    if item_type_id is not None and item_type_id not in BY_ID:
        raise Phase2Error(422, "UNKNOWN_ITEM_TYPE", "Loại vật phẩm không nằm trong danh mục chuẩn.", ["item_type_id"])

    if as_of_utc is not None:
        parse_utc_z(as_of_utc, field_path="as_of_utc")
        as_of = as_of_utc
    else:
        as_of = utc_now_z()

    target_kind = "LOT" if role == "DONOR" else "REQUEST_LINE"
    raw = _evaluate_current_state(conn, evaluated_at=as_of)

    owned: list[OwnerReasonOut] = []
    for owner_id, owner_role, r in raw:
        if owner_id != int(user_id) or owner_role != role or r.entity_kind != target_kind:
            continue
        if item_type_id is not None and r.item_type_id != item_type_id:
            continue
        owned.append(
            OwnerReasonOut(
                entity_kind=r.entity_kind,
                entity_id=r.entity_id,
                item_type_id=r.item_type_id,
                quantity=r.quantity,
                reason_code=r.reason_code,
                message=format_owner_reason_message(
                    entity_kind=r.entity_kind,
                    entity_id=r.entity_id,
                    item_type_id=r.item_type_id,
                    quantity=r.quantity,
                    reason_code=r.reason_code,
                ),
                evaluated_at=as_of,
            )
        )

    owned.sort(key=lambda r: (0 if r.entity_kind == "LOT" else 1, r.entity_id))
    total = len(owned)
    sliced = owned[int(offset) : int(offset) + int(limit)]
    return OwnerReasonPage(
        as_of=as_of,
        items=sliced,
        limit=int(limit),
        offset=int(offset),
        total=total,
    )
