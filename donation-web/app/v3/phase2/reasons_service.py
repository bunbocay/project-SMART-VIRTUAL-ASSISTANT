"""G6-03 deterministic read-only reason classification for lots and request lines.

Uses shared G5 eligibility (``evaluate_phase2_universe``) for ``CURRENT_STATE``
and ``g5.graph_evidence`` for ``RUN_SNAPSHOT`` (preserving historical run context).
Missing count/legacy/source/safety proof always yields ``INSUFFICIENT_EVIDENCE``
(G6-P0-03). Never invokes AI, never infers fraud, and never writes database state.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import json
import sqlite3
from typing import Any, Callable, Literal

from app.v3.catalog import BY_ID, unconfirmed_functional_fields
from app.v3.compatibility import (
    POLICY_VERSION,
    VN,
    MatchingContext,
    MatchingInputError,
    _matches,
    parse_timestamp,
    seed_context,
    validated_snapshot,
)
from app.v3.contracts import AllocationLine, Demand, Proposal, Snapshot, Supply
from app.v3.phase2.contracts import (
    OwnerReasonOut,
    OwnerReasonPage,
    ReasonCode,
    ReasonEvidence,
    ReasonOut,
    ReasonPage,
)
from app.v3.phase2.db_phase2 import load_labels_vi, parse_utc_z, utc_now_z
from app.v3.phase2.eligibility import (
    MISSING_PROOF_REASONS,
    evaluate_phase2_universe,
    resolve_g5_policy,
)
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g5 import G5Phase2Error, G5Policy, graph_evidence, verify_persisted_candidate
from app.v3.verification import HEX64_RE, AllocationVerifier, VerificationError, compute_catalog_hash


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


def _evaluate_run_snapshot(
    conn: sqlite3.Connection,
    *,
    run_id: int,
    evaluated_at: str,
    policy: G5Policy | None = None,
    policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
) -> list[tuple[int, str, ReasonOut]]:
    """Evaluate historical run context via strict persisted provenance + G5 ``graph_evidence`` (R2-04).

    A pending V4 candidate can be checked against the current capture in the same
    read transaction. A terminal V4 run cannot: RC0 stores only a digest, not the
    original capture proof. Report independently observed handover balances but
    do not claim historical eligibility completeness. V3 retains its strict
    snapshot/graph semantics. No metadata or schema changes are needed.
    """
    effective_policy, _, verified_meta = resolve_g5_policy(
        conn,
        policy=policy,
        policy_loader=policy_loader,
    )
    prepared_at = str(verified_meta["prepared_at"])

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
    except Exception as exc:
        raise Phase2Error(422, "CORRUPT_RUN_SNAPSHOT", f"Dữ liệu snapshot của đợt #{run_id} không hợp lệ.") from exc

    missing_meta: list[str] = []
    cfg: dict[str, Any] = {}
    raw_metrics: dict[str, Any] = {}
    try:
        parsed_cfg = json.loads(run["config_json"])
        parsed_metrics = json.loads(run["metrics_json"])
        if not isinstance(parsed_cfg, dict) or not isinstance(parsed_metrics, dict):
            missing_meta.append("corrupt_run_metadata")
        else:
            cfg = parsed_cfg
            raw_metrics = parsed_metrics
    except Exception:
        missing_meta.append("corrupt_run_metadata")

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
    proposal = Proposal(
        algorithm=run["algorithm"],
        lines=alloc_lines,
        metrics={k: float(v) for k, v in raw_metrics.items() if isinstance(v, (int, float)) and not isinstance(v, bool)},
    )

    triggered_by = str(run["triggered_by"])
    if triggered_by not in ("MANUAL", "SCHEDULED", "BENCHMARK"):
        missing_meta.append("triggered_by")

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

    # Distinguish genuine pre-migration V3 historical runs vs Phase 2 era runs (created_at >= prepared_at)
    try:
        run_created_dt = parse_timestamp(str(run["created_at"]))
        prepared_dt = parse_timestamp(prepared_at)
        is_phase2_era = (
            run_created_dt >= prepared_dt
            or parse_timestamp(snap.as_of) >= prepared_dt
            or "phase2_stamp" in cfg
        )
    except Exception:
        is_phase2_era = True
        missing_meta.append("run_timestamp")

    if is_phase2_era:
        stamp = cfg.get("phase2_stamp")
        if not isinstance(stamp, str) or not HEX64_RE.match(stamp):
            missing_meta.append("phase2_stamp")

    if triggered_by == "SCHEDULED":
        if run["created_by"] is not None:
            missing_meta.append("scheduled_created_by")
        tk = cfg.get("trigger_key")
        if not isinstance(tk, str) or not tk:
            missing_meta.append("scheduled_receipt")
        else:
            rec_row = conn.execute(
                "SELECT value_json FROM settings WHERE key = ?",
                (f"g5_receipt:{tk}",),
            ).fetchone()
            try:
                rec_val = json.loads(rec_row["value_json"]) if rec_row is not None else None
            except Exception:
                rec_val = None
            if type(rec_val) is not int or rec_val != run_id:
                missing_meta.append("scheduled_receipt")

    ctx: MatchingContext | None = None
    g5_ev: dict[str, Any] | None = None
    can_verify_strict = (
        type(min_exp) is int
        and 0 <= min_exp <= 36500
        and isinstance(active_raw, list)
        and all(isinstance(x, str) and x in BY_ID for x in active_raw)
        and triggered_by in ("MANUAL", "SCHEDULED", "BENCHMARK")
        and bool(cfg)
    )
    if can_verify_strict:
        try:
            ctx = seed_context(min_expiry_days=min_exp, active_item_ids=frozenset(active_raw))
            snap = validated_snapshot(snap, ctx)
            AllocationVerifier(min_expiry_days=min_exp).verify_strict(
                snap,
                proposal,
                config=cfg,
                active_policy_version=POLICY_VERSION,
                active_item_types=frozenset(active_raw),
                triggered_by=triggered_by,
            )
            g5_ev = graph_evidence(snap, ctx, proposal)
        except VerificationError as exc:
            missing_meta.append(exc.code)
        except (MatchingInputError, G5Phase2Error, ValueError, TypeError):
            missing_meta.append("graph_evidence")

    # A self-consistent config hash and a syntactically valid stamp are not
    # original capture proof. Only a pending V4 run may use the live verifier;
    # the verifier recomputes the stamp AND checks the admitted state/context.
    # This reads only, on the same guarded connection as the persisted snapshot.
    if is_phase2_era:
        if run["status"] == "PROPOSED" and not missing_meta and g5_ev is not None:
            try:
                verify_persisted_candidate(
                    conn, snap, proposal, cfg, effective_policy,
                    triggered_by=triggered_by,
                )
            except (G5Phase2Error, VerificationError, MatchingInputError, ValueError, TypeError, RuntimeError):
                # Includes stale state, policy drift, invalid demand and substituted
                # stamps. Never downgrade a failed verification to a graph claim.
                missing_meta.append("phase2_capture_not_verified")
        elif run["status"] != "PROPOSED":
            # The original exclusions and provenance are not persisted in RC0.
            # Today's policy/stock cannot reconstruct historical capture proof.
            missing_meta.append("historical_phase2_capture_proof")
    if run["status"] in ("REJECTED", "STALE"):
        missing_meta.append("run_not_approved")

    # These are observed balances for this approved run, not proof of original
    # eligibility. Retain them even when the historical explanation is incomplete.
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

    dedup_missing = list(dict.fromkeys(missing_meta))
    if dedup_missing or ctx is None or g5_ev is None:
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
                            reserved=run_lot_reserved[s.lot_id] if run["status"] == "APPROVED" else None,
                            received=run_lot_received[s.lot_id] if run["status"] == "APPROVED" else None,
                            missing_fields=list(dedup_missing),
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
                            reserved=run_req_reserved[d.request_line_id] if run["status"] == "APPROVED" else None,
                            received=run_req_received[d.request_line_id] if run["status"] == "APPROVED" else None,
                            missing_fields=list(dedup_missing),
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

    lots_by_id = {s.lot_id: s for s in snap.items}
    reqs_by_id = {d.request_line_id: d for d in snap.requests}
    edges_by_lot: dict[int, set[int]] = defaultdict(set)
    edges_by_req: dict[int, set[int]] = defaultdict(set)
    for lid, rlid in g5_ev["edges"]:
        edges_by_lot[int(lid)].add(int(rlid))
        edges_by_req[int(rlid)].add(int(lid))

    lot_ev_map = {int(x["lot_id"]): x for x in g5_ev["supply_lots"]}
    req_ev_map = {int(x["request_line_id"]): x for x in g5_ev["demand_lines"]}

    out: list[tuple[int, str, ReasonOut]] = []

    for s in sorted(snap.items, key=lambda x: x.lot_id):
        lev = lot_ev_map[s.lot_id]
        unconfirmed = unconfirmed_functional_fields(s.item_type_id, s.attributes)
        open_dem = int(lev["open_demand"])
        elig_edges = int(lev["eligible_edges"])
        alloc_q = int(lev["proposed"])
        rem = int(lev["surplus"])
        res_q = run_lot_reserved[s.lot_id]
        rec_q = run_lot_received[s.lot_id]
        compat_reqs = edges_by_lot[s.lot_id]

        if unconfirmed:
            code: ReasonCode = "INSUFFICIENT_EVIDENCE"
            qty = rem if rem > 0 else s.quantity
            ev = ReasonEvidence(
                source="RUN_SNAPSHOT",
                evidence_complete=False,
                available_supply=s.quantity,
                open_demand=open_dem,
                eligible_edges=elig_edges,
                reserved=res_q,
                received=rec_q,
                missing_fields=list(unconfirmed),
            )
        elif rem == 0:
            miss_done: list[str] = []
            if run["status"] == "APPROVED":
                if res_q > 0:
                    code, qty = "AWAITING_CONFIRMATION", res_q
                elif rec_q > 0:
                    code, qty = "FULFILLED", rec_q
                else:
                    code, qty = "INSUFFICIENT_EVIDENCE", 0
                    miss_done = ["commitment_cancelled_or_empty"]
            elif run["status"] == "PROPOSED" and alloc_q > 0:
                code, qty = "AWAITING_CONFIRMATION", alloc_q
            else:
                code, qty = "INSUFFICIENT_EVIDENCE", s.quantity
                miss_done = ["run_not_approved"]
            ev = ReasonEvidence(
                source="RUN_SNAPSHOT",
                evidence_complete=(code != "INSUFFICIENT_EVIDENCE"),
                available_supply=s.quantity,
                open_demand=open_dem,
                eligible_edges=elig_edges,
                reserved=res_q,
                received=rec_q,
                competing_lines=0,
                competed_units=0,
                missing_fields=miss_done,
            )
        else:
            qty = rem
            if open_dem == 0:
                code = "NO_DEMAND"
                comp_lines, comp_units = 0, 0
                complete = True
            elif elig_edges == 0:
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
                    reqs_by_id[rid].quantity - alloc_by_req[rid]
                    for rid in compat_reqs
                )
                if unmet_compat == 0:
                    code = "COMPETITION" if comp_units > 0 else "NO_DEMAND"
                    complete = True
                else:
                    code = "INSUFFICIENT_EVIDENCE"
                    complete = False
            ev = ReasonEvidence(
                source="RUN_SNAPSHOT",
                evidence_complete=complete,
                available_supply=s.quantity,
                open_demand=open_dem,
                eligible_edges=elig_edges,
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

    for d in sorted(snap.requests, key=lambda x: x.request_line_id):
        dev = req_ev_map[d.request_line_id]
        avail_sup = int(dev["available_supply"])
        elig_edges = int(dev["eligible_edges"])
        alloc_q = int(dev["proposed"])
        rem = int(dev["unmet"])
        res_q = run_req_reserved[d.request_line_id]
        rec_q = run_req_received[d.request_line_id]
        compat_lots = edges_by_req[d.request_line_id]

        if rem == 0:
            miss_done_req: list[str] = []
            if run["status"] == "APPROVED":
                if res_q > 0:
                    code, qty = "AWAITING_CONFIRMATION", res_q
                elif rec_q > 0:
                    code, qty = "FULFILLED", rec_q
                else:
                    code, qty = "INSUFFICIENT_EVIDENCE", 0
                    miss_done_req = ["commitment_cancelled_or_empty"]
            elif run["status"] == "PROPOSED" and alloc_q > 0:
                code, qty = "AWAITING_CONFIRMATION", alloc_q
            else:
                code, qty = "INSUFFICIENT_EVIDENCE", d.quantity
                miss_done_req = ["run_not_approved"]
            ev = ReasonEvidence(
                source="RUN_SNAPSHOT",
                evidence_complete=(code != "INSUFFICIENT_EVIDENCE"),
                available_supply=avail_sup,
                open_demand=d.quantity,
                eligible_edges=elig_edges,
                reserved=res_q,
                received=rec_q,
                competing_lines=0,
                competed_units=0,
                missing_fields=miss_done_req,
            )
        else:
            qty = rem
            if avail_sup == 0:
                code = "NO_SUPPLY"
                comp_lines, comp_units = 0, 0
                complete = True
            elif elig_edges == 0:
                code = "INCOMPATIBLE"
                comp_lines, comp_units = 0, 0
                complete = True
            else:
                comp_units = int(dev["competed_units"])
                comp_lines = len(
                    {
                        ln.request_line_id
                        for ln in alloc_lines
                        if ln.lot_id in compat_lots and ln.request_line_id != d.request_line_id
                    }
                )
                unused_compat = sum(
                    lots_by_id[lid].quantity - alloc_by_lot[lid]
                    for lid in compat_lots
                )
                if unused_compat == 0:
                    code = "COMPETITION" if comp_units > 0 else "NO_SUPPLY"
                    complete = True
                else:
                    code = "INSUFFICIENT_EVIDENCE"
                    complete = False
            ev = ReasonEvidence(
                source="RUN_SNAPSHOT",
                evidence_complete=complete,
                available_supply=avail_sup,
                open_demand=d.quantity,
                eligible_edges=elig_edges,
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
    policy: G5Policy | None = None,
    policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
    as_of_utc: str | None = None,
) -> tuple[str, list[tuple[int, str, ReasonOut]]]:
    """Evaluate CURRENT_STATE reasons using shared G5 eligibility universe (G6-P0-03)."""
    universe = evaluate_phase2_universe(
        conn,
        policy=policy,
        policy_loader=policy_loader,
        as_of_utc=as_of_utc,
    )
    evaluated_at = universe.as_of_z
    ctx = universe.context
    local_day = parse_timestamp(evaluated_at).astimezone(VN).date()

    # Build live G5 graph_evidence across admitted free lots & valid open demands
    live_items = [
        ev.supply.model_copy(update={"quantity": ev.eligible_free})
        for ev in sorted(universe.lots.values(), key=lambda x: x.lot_id)
        if ev.eligible_free > 0 and ev.supply is not None
    ]
    live_reqs = [
        de.demand.model_copy(update={"quantity": de.remaining})
        for de in sorted(universe.demands.values(), key=lambda x: x.request_line_id)
        if de.remaining > 0 and de.exclusion_reason is None and de.demand is not None
    ]
    g5_live = graph_evidence(Snapshot(as_of=evaluated_at, items=live_items, requests=live_reqs), ctx)
    open_edges_by_lot: dict[int, set[int]] = defaultdict(set)
    open_edges_by_req: dict[int, set[int]] = defaultdict(set)
    for lid, rlid in g5_live["edges"]:
        open_edges_by_lot[int(lid)].add(int(rlid))
        open_edges_by_req[int(rlid)].add(int(lid))

    comm_rows = conn.execute(
        "SELECT lot_id, request_line_id, reserved_quantity, received_quantity "
        "FROM v_commitment_quantities "
        "WHERE reserved_quantity + received_quantity > 0"
    ).fetchall()
    comm_by_lot = [
        {
            "lot_id": int(r["lot_id"]),
            "request_line_id": int(r["request_line_id"]),
            "committed": int(r["reserved_quantity"]) + int(r["received_quantity"]),
        }
        for r in comm_rows
    ]

    lots_by_type: dict[str, list[int]] = defaultdict(list)
    for lid, ev in universe.lots.items():
        lots_by_type[ev.item_type_id].append(lid)
    reqs_by_type: dict[str, list[int]] = defaultdict(list)
    for rlid, de in universe.demands.items():
        reqs_by_type[de.item_type_id].append(rlid)

    out: list[tuple[int, str, ReasonOut]] = []

    # 1. Evaluate LOTs
    for lid in sorted(universe.lots):
        ev = universe.lots[lid]
        tid = ev.item_type_id
        same_rids = reqs_by_type[tid]
        open_valid_rids = [
            rid
            for rid in same_rids
            if universe.demands[rid].remaining > 0 and universe.demands[rid].exclusion_reason is None
        ]
        open_dem_units = sum(universe.demands[rid].remaining for rid in open_valid_rids)
        avail_type_supply = sum(universe.lots[x].eligible_free for x in lots_by_type[tid])

        if ev.phys_free == 0:
            if not ev.provenance_valid:
                code: ReasonCode = "INSUFFICIENT_EVIDENCE"
                qty = 0
                complete = False
                miss = [ev.exclusion_reason or "missing_provenance"]
            elif ev.reserved > 0:
                code = "AWAITING_CONFIRMATION"
                qty = ev.reserved
                complete = True
                miss = []
            elif ev.received > 0:
                code = "FULFILLED"
                qty = ev.received
                complete = True
                miss = []
            else:
                code = "INSUFFICIENT_EVIDENCE"
                qty = 0
                complete = False
                miss = ["withdrawn_lot"]
            out.append(
                (
                    ev.donor_id,
                    "DONOR",
                    ReasonOut(
                        entity_kind="LOT",
                        entity_id=lid,
                        item_type_id=tid,
                        quantity=qty,
                        reason_code=code,
                        evidence=ReasonEvidence(
                            source="CURRENT_STATE",
                            evidence_complete=complete,
                            available_supply=0,
                            open_demand=open_dem_units,
                            eligible_edges=0,
                            reserved=ev.reserved,
                            received=ev.received,
                            competing_lines=0,
                            competed_units=0,
                            missing_fields=miss,
                        ),
                        evaluated_at=evaluated_at,
                    ),
                )
            )
            continue

        # phys_free > 0
        qty = ev.phys_free
        if ev.exclusion_reason in MISSING_PROOF_REASONS:
            # Missing or invalid count/legacy/source/safety proof -> INSUFFICIENT_EVIDENCE (never available!)
            out.append(
                (
                    ev.donor_id,
                    "DONOR",
                    ReasonOut(
                        entity_kind="LOT",
                        entity_id=lid,
                        item_type_id=tid,
                        quantity=qty,
                        reason_code="INSUFFICIENT_EVIDENCE",
                        evidence=ReasonEvidence(
                            source="CURRENT_STATE",
                            evidence_complete=False,
                            available_supply=0,
                            open_demand=open_dem_units,
                            eligible_edges=0,
                            reserved=ev.reserved,
                            received=ev.received,
                            missing_fields=[str(ev.exclusion_reason)],
                        ),
                        evaluated_at=evaluated_at,
                    ),
                )
            )
            continue

        if ev.eligible_free == 0:
            # Excluded by signed attribute rule, expiry, inactive type, or BLOCKED status
            code = "NO_DEMAND" if open_dem_units == 0 else "INCOMPATIBLE"
            out.append(
                (
                    ev.donor_id,
                    "DONOR",
                    ReasonOut(
                        entity_kind="LOT",
                        entity_id=lid,
                        item_type_id=tid,
                        quantity=qty,
                        reason_code=code,
                        evidence=ReasonEvidence(
                            source="CURRENT_STATE",
                            evidence_complete=True,
                            available_supply=0,
                            open_demand=open_dem_units,
                            eligible_edges=0,
                            reserved=ev.reserved,
                            received=ev.received,
                            competing_lines=0,
                            competed_units=0,
                        ),
                        evaluated_at=evaluated_at,
                    ),
                )
            )
            continue

        compat_open_rids = open_edges_by_lot[lid]
        if compat_open_rids:
            code = "INSUFFICIENT_EVIDENCE"
            complete = False
            comp_lines, comp_units = 0, 0
            miss = ["pending_allocation_run"]
        else:
            assert ev.supply is not None
            compat_closed_rids = {
                rid
                for rid in same_rids
                if universe.demands[rid].demand is not None
                and universe.demands[rid].exclusion_reason is None
                and universe.demands[rid].remaining == 0
                and _matches(ev.supply, universe.demands[rid].demand, local_day, ctx).compatible
            }
            comp_other = [
                c
                for c in comm_by_lot
                if c["request_line_id"] in compat_closed_rids
                and c["lot_id"] != lid
                and universe.lots[c["lot_id"]].provenance_valid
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
                ev.donor_id,
                "DONOR",
                ReasonOut(
                    entity_kind="LOT",
                    entity_id=lid,
                    item_type_id=tid,
                    quantity=qty,
                    reason_code=code,
                    evidence=ReasonEvidence(
                        source="CURRENT_STATE",
                        evidence_complete=complete,
                        available_supply=avail_type_supply,
                        open_demand=open_dem_units,
                        eligible_edges=len(compat_open_rids),
                        reserved=ev.reserved,
                        received=ev.received,
                        competing_lines=comp_lines,
                        competed_units=comp_units,
                        missing_fields=miss,
                    ),
                    evaluated_at=evaluated_at,
                ),
            )
        )

    # 2. Evaluate REQUEST_LINEs
    for rlid in sorted(universe.demands):
        de = universe.demands[rlid]
        tid = de.item_type_id
        same_lids = lots_by_type[tid]
        avail_sup_units = sum(universe.lots[lid].eligible_free for lid in same_lids)
        open_type_demand = sum(
            universe.demands[x].remaining
            for x in reqs_by_type[tid]
            if universe.demands[x].exclusion_reason is None
        )

        if de.exclusion_reason is not None:
            out.append(
                (
                    de.recipient_id,
                    "RECIPIENT",
                    ReasonOut(
                        entity_kind="REQUEST_LINE",
                        entity_id=rlid,
                        item_type_id=tid,
                        quantity=max(0, de.remaining),
                        reason_code="INSUFFICIENT_EVIDENCE",
                        evidence=ReasonEvidence(
                            source="CURRENT_STATE",
                            evidence_complete=False,
                            available_supply=avail_sup_units,
                            open_demand=de.remaining,
                            reserved=de.reserved,
                            received=de.received,
                            missing_fields=[de.exclusion_reason],
                        ),
                        evaluated_at=evaluated_at,
                    ),
                )
            )
            continue

        if de.remaining == 0:
            if de.reserved > 0:
                code = "AWAITING_CONFIRMATION"
                qty = de.reserved
                complete = True
                miss = []
            elif de.received > 0:
                code = "FULFILLED"
                qty = de.received
                complete = True
                miss = []
            else:
                code = "INSUFFICIENT_EVIDENCE"
                qty = 0
                complete = False
                miss = ["cancelled_line"]
            out.append(
                (
                    de.recipient_id,
                    "RECIPIENT",
                    ReasonOut(
                        entity_kind="REQUEST_LINE",
                        entity_id=rlid,
                        item_type_id=tid,
                        quantity=qty,
                        reason_code=code,
                        evidence=ReasonEvidence(
                            source="CURRENT_STATE",
                            evidence_complete=complete,
                            available_supply=avail_sup_units,
                            open_demand=0,
                            eligible_edges=0,
                            reserved=de.reserved,
                            received=de.received,
                            competing_lines=0,
                            competed_units=0,
                            missing_fields=miss,
                        ),
                        evaluated_at=evaluated_at,
                    ),
                )
            )
            continue

        qty = de.remaining
        compat_open_lids = open_edges_by_req[rlid]
        if compat_open_lids:
            code = "INSUFFICIENT_EVIDENCE"
            complete = False
            comp_lines, comp_units = 0, 0
            miss = ["pending_allocation_run"]
        else:
            assert de.demand is not None
            compat_exhausted_lids = {
                lid
                for lid in same_lids
                if universe.lots[lid].provenance_valid
                and universe.lots[lid].supply is not None
                and universe.lots[lid].eligible_free == 0
                and universe.lots[lid].status == "AVAILABLE"
                and tid in ctx.active_item_ids
                and _matches(universe.lots[lid].supply, de.demand, local_day, ctx).compatible
            }
            comp_other = [
                c
                for c in comm_by_lot
                if c["lot_id"] in compat_exhausted_lids and c["request_line_id"] != rlid
            ]
            comp_units = sum(c["committed"] for c in comp_other)
            comp_lines = len({c["request_line_id"] for c in comp_other})
            # Only provenanced free stock counts as genuine incompatible supply; uncounted/corrupt stock does not
            any_provenanced_incompatible_free = any(
                universe.lots[lid].phys_free > 0
                and universe.lots[lid].exclusion_reason not in MISSING_PROOF_REASONS
                for lid in same_lids
            )
            any_missing_proof_free = any(
                universe.lots[lid].phys_free > 0
                and universe.lots[lid].exclusion_reason in MISSING_PROOF_REASONS
                for lid in same_lids
            )

            if comp_units > 0:
                code = "COMPETITION"
                complete = True
                miss = []
            elif any_provenanced_incompatible_free:
                code = "INCOMPATIBLE"
                complete = True
                miss = []
            elif any_missing_proof_free:
                code = "INSUFFICIENT_EVIDENCE"
                complete = False
                miss = ["unverified_same_type_supply"]
            else:
                code = "NO_SUPPLY"
                complete = True
                miss = []

        out.append(
            (
                de.recipient_id,
                "RECIPIENT",
                ReasonOut(
                    entity_kind="REQUEST_LINE",
                    entity_id=rlid,
                    item_type_id=tid,
                    quantity=qty,
                    reason_code=code,
                    evidence=ReasonEvidence(
                        source="CURRENT_STATE",
                        evidence_complete=complete,
                        available_supply=avail_sup_units,
                        open_demand=open_type_demand,
                        eligible_edges=len(compat_open_lids),
                        reserved=de.reserved,
                        received=de.received,
                        competing_lines=comp_lines,
                        competed_units=comp_units,
                        missing_fields=miss,
                    ),
                    evaluated_at=evaluated_at,
                ),
            )
        )

    return evaluated_at, out


def list_admin_reasons(
    conn: sqlite3.Connection,
    *,
    run_id: int | None = None,
    entity_kind: Literal["LOT", "REQUEST_LINE"] | None = None,
    item_type_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
    policy: G5Policy | None = None,
    policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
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

    if run_id is not None:
        if as_of_utc is not None:
            parse_utc_z(as_of_utc, field_path="as_of_utc")
            as_of = as_of_utc
        else:
            as_of = utc_now_z()
        raw = _evaluate_run_snapshot(
            conn,
            run_id=int(run_id),
            evaluated_at=as_of,
            policy=policy,
            policy_loader=policy_loader,
        )
    else:
        as_of, raw = _evaluate_current_state(
            conn,
            policy=policy,
            policy_loader=policy_loader,
            as_of_utc=as_of_utc,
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
    policy: G5Policy | None = None,
    policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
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

    as_of, raw = _evaluate_current_state(
        conn,
        policy=policy,
        policy_loader=policy_loader,
        as_of_utc=as_of_utc,
    )
    target_kind = "LOT" if role == "DONOR" else "REQUEST_LINE"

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
