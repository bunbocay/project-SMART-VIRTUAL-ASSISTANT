"""Shared G5/G6 Phase 2 lot & demand eligibility evaluation (G6-P0-03).

Wraps ``app.v3.phase2.g5`` (`capture`, `_source_rows`, `_count_proof`,
`attribute_violations`, `_check_catalog`) so G6 cohort reports, reason
diagnostics, and reconciliation use the exact same eligibility universe and
fail-closed configuration checks as G5 allocation capture.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
import sqlite3
from typing import Any, Callable

from app.v3.allocation_service import PolicyNotActive, canonical, context_from_connection
from app.v3.catalog import (
    BY_ID,
    donation_unconfirmed_fields,
    validate_attributes,
    validate_request_requirements,
)
from app.v3.compatibility import MatchingContext, VN, parse_timestamp
from app.v3.contracts import Demand, Supply
from app.v3.phase2.db_phase2 import normalize_db_utc_z, parse_utc_z, verify_phase2_active
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g5 import (
    G5Phase2Error,
    G5Policy,
    _check_catalog,
    _count_proof,
    _source_rows,
    attribute_violations,
    capture as g5_capture,
)

MISSING_PROOF_REASONS = frozenset(
    {
        "SOURCE_NOT_APPROVED",
        "COUNT_REQUIRED",
        "COUNT_SOURCE_MISMATCH",
        "COUNT_QUANTITY_MISMATCH",
        "COUNT_TIME_MISMATCH",
        "COUNT_ACTOR_MISMATCH",
        "LEGACY_REVERIFY_REQUIRED",
        "LEGACY_PROVENANCE_INVALID",
        "LOT_SOURCE_MISMATCH",
        "ATTRIBUTES_CORRUPT",
        "SAFETY_UNCONFIRMED",
    }
)


@dataclass(frozen=True)
class LotEvaluation:
    lot_id: int
    donor_id: int
    donation_id: int
    donation_line_id: int
    item_type_id: str
    subtype: str
    unit: str
    status: str
    created_at_z: str
    approved: int
    withdrawn: int
    reserved: int
    received: int
    phys_free: int
    eligible_free: int
    blocked_free: int
    provenance_valid: bool
    exclusion_reason: str | None
    supply: Supply | None


@dataclass(frozen=True)
class DemandEvaluation:
    request_line_id: int
    request_id: int
    recipient_id: int
    item_type_id: str
    approved: int
    cancelled: int
    reserved: int
    received: int
    remaining: int
    exclusion_reason: str | None
    demand: Demand | None


@dataclass(frozen=True)
class UniverseEvaluation:
    as_of_z: str
    context: MatchingContext
    policy: G5Policy
    lots: dict[int, LotEvaluation]
    demands: dict[int, DemandEvaluation]


def resolve_g5_policy(
    conn: sqlite3.Connection,
    *,
    policy: G5Policy | None = None,
    policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
) -> tuple[G5Policy, MatchingContext, dict[str, Any]]:
    """Fail-closed verification of V4 ACTIVE contract, DB context, and G5Policy."""
    if policy is not None and policy_loader is not None:
        raise ValueError("Specify at most one of policy or policy_loader")
    loader = (lambda _c: policy) if policy is not None else policy_loader
    if loader is None:
        raise Phase2Error(
            503,
            "PHASE2_POLICY_UNSIGNED",
            "Chưa cấu hình chính sách Phase 2 đã được phê duyệt trên máy chủ.",
        )
    verified = verify_phase2_active(conn, policy_loader=loader)
    return verified["g5_policy"], verified["context"], verified


def _check_raw_nonnegative_balances(conn: sqlite3.Connection) -> None:
    neg = conn.execute(
        "SELECT 1 FROM v_inventory_quantities "
        "WHERE approved_quantity - withdrawn_quantity - reserved_quantity - delivered_quantity < 0 "
        "UNION ALL "
        "SELECT 1 FROM v_request_quantities "
        "WHERE approved_quantity - cancelled_quantity - reserved_quantity - received_quantity < 0 "
        "LIMIT 1"
    ).fetchone()
    if neg is not None:
        raise Phase2Error(
            409,
            "NEGATIVE_BALANCE",
            "Phát hiện số dư vật phẩm âm; cần đối soát trước khi truy vấn.",
        )


def evaluate_phase2_universe(
    conn: sqlite3.Connection,
    *,
    policy: G5Policy | None = None,
    policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
    as_of_utc: str | None = None,
) -> UniverseEvaluation:
    """Evaluate all lots and approved request lines under G5's exact Phase 2 rules."""
    g5_pol, ctx, verified_meta = resolve_g5_policy(
        conn,
        policy=policy,
        policy_loader=policy_loader,
    )
    try:
        _check_catalog()
        ctx = context_from_connection(conn)
    except (G5Phase2Error, PolicyNotActive) as exc:
        raise Phase2Error(
            503,
            "PHASE2_POLICY_NOT_ACTIVE",
            f"Cấu hình danh mục hoặc hạn sử dụng không hợp lệ: {exc}",
        ) from exc

    _check_raw_nonnegative_balances(conn)

    # When as_of_utc is None, attempt live G5 capture directly so as_of and admitted lots
    # are 1:1 with G5's producer capture when demands have no admission violations.
    live_g5_admitted: dict[int, int] | None = None
    if as_of_utc is not None:
        parse_utc_z(as_of_utc, field_path="as_of_utc")
        effective_as_of = as_of_utc
    else:
        try:
            cap = g5_capture(conn, g5_pol)
            effective_as_of = normalize_db_utc_z(cap.snapshot.as_of)
            live_g5_admitted = {s.lot_id: s.quantity for s in cap.snapshot.items}
        except G5Phase2Error as exc:
            msg = str(exc)
            if not msg.startswith("DEMAND_REQUIRES_REVIEW:"):
                raise Phase2Error(503, "PHASE2_CAPTURE_FAILED", msg) from exc
            from app.v3.phase2.db_phase2 import utc_now_z

            effective_as_of = utc_now_z()

    local_day = parse_timestamp(effective_as_of).astimezone(VN).date()
    prepared_at = str(verified_meta["prepared_at"])

    src_rows = _source_rows(conn)
    legacy_map = {
        int(r["lot_id"]): str(r["captured_at"])
        for r in conn.execute("SELECT lot_id, captured_at FROM p2_legacy_lots").fetchall()
    }

    lot_rows = conn.execute(
        "SELECT v.*, dl.donation_id, df.donor_id, df.status AS form_status, "
        "df.revision AS form_revision, t.unit AS item_unit, t.active AS item_active "
        "FROM v_inventory_quantities v "
        "JOIN donation_lines dl ON dl.id = v.donation_line_id "
        "JOIN donation_forms df ON df.id = dl.donation_id "
        "JOIN item_types t ON t.id = v.item_type_id "
        "ORDER BY v.id"
    ).fetchall()

    lots_out: dict[int, LotEvaluation] = {}
    for row in lot_rows:
        lid = int(row["id"])
        tid = str(row["item_type_id"])
        subtype = str(row["subtype"])
        approved = int(row["approved_quantity"])
        withdrawn = int(row["withdrawn_quantity"])
        reserved = int(row["reserved_quantity"])
        received = int(row["delivered_quantity"])
        phys_free = approved - withdrawn - reserved - received
        created_z = normalize_db_utc_z(str(row["created_at"]))

        src = src_rows[lid]
        prov_reason: str | None = None
        if row["form_status"] != "APPROVED":
            prov_reason = "SOURCE_NOT_APPROVED"
        elif lid in legacy_map:
            if g5_pol.legacy_lot_policy == "REVERIFY":
                prov_reason = "LEGACY_REVERIFY_REQUIRED"
            elif (
                parse_timestamp(src["lot_created"]) > parse_timestamp(legacy_map[lid])
                or parse_timestamp(legacy_map[lid]) > parse_timestamp(prepared_at)
            ):
                prov_reason = "LEGACY_PROVENANCE_INVALID"
        else:
            _, p_err = _count_proof(conn, src, effective_as_of)
            if p_err is not None:
                prov_reason = p_err

        attrs: dict[str, Any] | None = None
        if prov_reason is None:
            try:
                attrs = json.loads(row["attributes_json"])
                src_attrs = json.loads(src["source_attributes"])
                if not isinstance(attrs, dict) or not isinstance(src_attrs, dict):
                    raise ValueError("Attributes must be JSON object")
                validate_attributes(tid, subtype, attrs, supply=True)
            except Exception:
                prov_reason = "ATTRIBUTES_CORRUPT"
                attrs = None
            else:
                if (
                    tid != src["source_type"]
                    or subtype != src["source_subtype"]
                    or canonical(attrs) != canonical(src_attrs)
                    or row["condition"] != src["source_condition"]
                    or row["expiry_date"] != src["source_expiry"]
                ):
                    prov_reason = "LOT_SOURCE_MISMATCH"

        rule_reason: str | None = None
        if prov_reason is None and attrs is not None:
            violations = attribute_violations(tid, subtype, attrs, supply=True, policy=g5_pol)
            if violations:
                rule_reason = "ATTRIBUTE_RULE:" + ",".join(violations)
            elif donation_unconfirmed_fields(tid, attrs):
                rule_reason = "SAFETY_UNCONFIRMED"

        # Alert provenance requires valid source/count/legacy proof + valid attributes + confirmed safety
        provenance_valid = (prov_reason is None and rule_reason is None)

        exclusion_reason: str | None = prov_reason or rule_reason
        if exclusion_reason is None:
            if row["status"] != "AVAILABLE":
                exclusion_reason = "LOT_NOT_AVAILABLE"
            elif tid not in ctx.active_item_ids or int(row["item_active"]) != 1:
                exclusion_reason = "INACTIVE_TYPE"
            elif BY_ID[tid]["category"] in ("PACKAGED_FOOD", "BEVERAGE") and (
                row["condition"] != "GOOD" or row["expiry_date"] is None
            ):
                exclusion_reason = "FOOD_SAFETY_INELIGIBLE"
            elif row["expiry_date"] is not None:
                days = (date.fromisoformat(str(row["expiry_date"])) - local_day).days
                if days < 0 or (
                    BY_ID[tid]["category"] in ("PACKAGED_FOOD", "BEVERAGE")
                    and days < ctx.min_expiry_days
                ):
                    exclusion_reason = "EXPIRY_INELIGIBLE"
            if (
                exclusion_reason is None
                and as_of_utc is None
                and phys_free > 0
                and int(row["available_quantity"]) != phys_free
            ):
                exclusion_reason = "EXPIRY_INELIGIBLE"

        supply_obj: Supply | None = None
        if attrs is not None and prov_reason != "ATTRIBUTES_CORRUPT":
            try:
                supply_obj = Supply(
                    lot_id=lid,
                    item_type_id=tid,
                    subtype=subtype,
                    attributes=attrs,
                    condition=row["condition"],
                    expiry_date=row["expiry_date"],
                    quantity=max(1, phys_free if phys_free > 0 else approved),
                )
            except Exception:
                supply_obj = None
                if exclusion_reason is None:
                    exclusion_reason = "ATTRIBUTES_CORRUPT"

        if phys_free > 0 and exclusion_reason is None:
            eligible_free = phys_free
            blocked_free = 0
        else:
            eligible_free = 0
            blocked_free = phys_free

        lots_out[lid] = LotEvaluation(
            lot_id=lid,
            donor_id=int(row["donor_id"]),
            donation_id=int(row["donation_id"]),
            donation_line_id=int(row["donation_line_id"]),
            item_type_id=tid,
            subtype=subtype,
            unit=str(row["item_unit"]),
            status=str(row["status"]),
            created_at_z=created_z,
            approved=approved,
            withdrawn=withdrawn,
            reserved=reserved,
            received=received,
            phys_free=phys_free,
            eligible_free=eligible_free,
            blocked_free=blocked_free,
            provenance_valid=provenance_valid,
            exclusion_reason=exclusion_reason,
            supply=supply_obj,
        )

    if live_g5_admitted is not None:
        computed_admitted = {
            lid: ev.eligible_free for lid, ev in lots_out.items() if ev.eligible_free > 0
        }
        if computed_admitted != live_g5_admitted:
            raise Phase2Error(
                503,
                "G5_ELIGIBILITY_PARITY_MISMATCH",
                "Kết quả đối chiếu nguồn cung khả dụng không đồng nhất với G5 capture.",
            )

    req_rows = conn.execute(
        "SELECT v.*, t.active AS item_active "
        "FROM v_request_quantities v "
        "JOIN item_types t ON t.id = v.item_type_id "
        "WHERE v.form_status IN ('APPROVED', 'CLOSED') AND v.approved_quantity > 0 "
        "ORDER BY v.id"
    ).fetchall()

    demands_out: dict[int, DemandEvaluation] = {}
    for rr in req_rows:
        rlid = int(rr["id"])
        tid = str(rr["item_type_id"])
        rem = int(rr["remaining_quantity"])
        res = int(rr["reserved_quantity"])
        rec = int(rr["received_quantity"])
        d_reason: str | None = None
        demand_obj: Demand | None = None
        try:
            reqs_dict = json.loads(rr["requirements_json"])
            if not isinstance(reqs_dict, dict):
                raise ValueError("requirements_json must be object")
            validate_attributes(tid, rr["subtype"], reqs_dict, supply=False)
            validate_request_requirements(tid, rr["subtype"], reqs_dict)
            d_violations = attribute_violations(tid, rr["subtype"], reqs_dict, supply=False, policy=g5_pol)
            if d_violations:
                d_reason = "DEMAND_REQUIRES_REVIEW:" + ",".join(d_violations)
            elif rr["approved_at"] is None:
                d_reason = "MISSING_APPROVED_AT"
            elif parse_timestamp(str(rr["approved_at"])) > parse_timestamp(effective_as_of):
                d_reason = "DEMAND_AFTER_AS_OF"
            else:
                demand_obj = Demand(
                    request_id=int(rr["request_id"]),
                    request_line_id=rlid,
                    line_order=int(rr["line_order"]),
                    approved_at=str(rr["approved_at"]),
                    item_type_id=tid,
                    subtype=rr["subtype"],
                    requirements=reqs_dict,
                    min_condition=rr["min_condition"],
                    quantity=max(1, rem if rem > 0 else int(rr["approved_quantity"])),
                )
        except Exception:
            d_reason = "INVALID_DEMAND_REQUIREMENTS"

        demands_out[rlid] = DemandEvaluation(
            request_line_id=rlid,
            request_id=int(rr["request_id"]),
            recipient_id=int(rr["recipient_id"]),
            item_type_id=tid,
            approved=int(rr["approved_quantity"]),
            cancelled=int(rr["cancelled_quantity"]),
            reserved=res,
            received=rec,
            remaining=rem,
            exclusion_reason=d_reason,
            demand=demand_obj,
        )

    return UniverseEvaluation(
        as_of_z=effective_as_of,
        context=ctx,
        policy=g5_pol,
        lots=lots_out,
        demands=demands_out,
    )
