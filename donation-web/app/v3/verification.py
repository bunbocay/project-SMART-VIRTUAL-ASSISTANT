"""Independent V3 allocation proposal verifier (G6-04, g5-spec-1.0-rc1).

Pure deterministic checker: never writes to SQLite and never invokes the G5
allocation engine. Provides:
  - ``verify(snapshot, proposal)``: protocol-compliant feasibility check.
  - ``verify_with_config(...)``: configurable check (feasibility + optional policy).
  - ``verify_strict(...)``: fail-closed approval check with trusted metadata,
    exact E/F/G/J metrics, independent A/B replay, and C solver + small oracle.
"""
from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Any, Iterable, Mapping

from app.v3.catalog import BY_ID, validate_attributes
from app.v3.contracts import AllocationLine, Demand, Proposal, Snapshot, Supply

VN_TZ = timezone(timedelta(hours=7))
CONDITION_RANK: dict[str, int] = {"USABLE": 1, "GOOD": 2}
PERISHABLE_CATEGORIES = frozenset({"PACKAGED_FOOD", "BEVERAGE"})

# ADR06 server-owned hard-gate constants (untrusted config cannot override these rules)
GTE_NUMERIC_ATTRS = frozenset({"capacity_l", "pages", "blank_pages", "max_laptop_inches"})
WATER_RESISTANCE_RANK: dict[str, int] = {"NONE": 0, "RESISTANT": 1, "WATERPROOF": 2}
FUNCTIONAL_SAFETY_FIELDS = frozenset({"straps_intact", "zipper_works", "closure_works", "strap_intact", "works"})

CANONICAL_ATTRIBUTE_OPERATORS: dict[str, frozenset[str]] = {
    "blank_pages": frozenset({"gte", ">=", "gte_num"}),
    "capacity_l": frozenset({"gte", ">=", "gte_num"}),
    "pages": frozenset({"gte", ">=", "gte_num"}),
    "max_laptop_inches": frozenset({"gte", ">=", "gte_num", "numeric_gte"}),
    "water_resistance": frozenset({"ordered_gte", "ordinal_water", "ordinal"}),
}
CANONICAL_MATCHING_RULES: dict[str, frozenset[str]] = {
    "max_laptop_inches": frozenset({"numeric_gte", "gte", "gte_num"}),
    "text": frozenset({"normalized_eq", "text_eq"}),
    "water_resistance": frozenset({"ordered_gte", "ordinal_water"}),
}

# Unified canonical policy registry & tolerances (G5/G6 Round 3 agreement)
CANONICAL_POLICY_VERSION = "g5-spec-1.0-rc1"
SUPPORTED_POLICY_VERSIONS = frozenset({CANONICAL_POLICY_VERSION})
METRIC_TOL = 1e-8
BOUND_TOL = 1e-6
REQUIRED_METRICS_COMMON = (
    "E",
    "F",
    "G",
    "full_line_rate",
    "full_request_rate",
    "coverage_any_line",
    "coverage_any_request",
    "mean_line_fill",
    "mean_request_fill",
    "unmatched_line_count",
)
TRUSTED_SOLVER_NAMES = frozenset({"scipy-highs", "highs", "scipy.optimize.milp", "highs via scipy"})


class VerificationError(ValueError):
    """Raised when a snapshot, config, or proposal violates a V3 invariant."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"[{code}] {message}")


@dataclass(frozen=True)
class IndependentMetrics:
    total_supply: int
    total_demand: int
    total_allocated: int
    fulfilled_demand_lines: int
    unmet_demand: int
    utilization: float
    fulfillment_rate: float
    compatible_pairs: int
    # ADR04 shared metrics
    E: float = 0.0
    F: float = 0.0
    G: float = 0.0
    J: float | None = None
    full_line_rate: float = 0.0
    full_request_rate: float = 0.0
    coverage_any_line: float = 0.0
    coverage_any_request: float = 0.0
    mean_line_fill: float = 0.0
    mean_request_fill: float = 0.0
    unmatched_line_count: float = 0.0
    verification_level: str = "FEASIBILITY_ONLY"

    def to_reported_dict(self) -> dict[str, float]:
        out: dict[str, float] = {
            "E": self.E,
            "F": self.F,
            "G": self.G,
            "full_line_rate": self.full_line_rate,
            "full_request_rate": self.full_request_rate,
            "coverage_any_line": self.coverage_any_line,
            "coverage_any_request": self.coverage_any_request,
            "mean_line_fill": self.mean_line_fill,
            "mean_request_fill": self.mean_request_fill,
            "unmatched_line_count": self.unmatched_line_count,
        }
        if self.J is not None:
            out["J"] = self.J
        return out


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest_canonical(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def compute_catalog_hash() -> str:
    """Canonical SHA-256 hash of server-owned BY_ID catalog (matches G5)."""
    return _digest_canonical(BY_ID)


def parse_utc_timestamp(iso_timestamp: str, *, field_name: str = "timestamp") -> datetime:
    if not isinstance(iso_timestamp, str) or not iso_timestamp.strip():
        raise VerificationError("INVALID_TIMESTAMP", f"{field_name} must be an ISO-8601 UTC timestamp")
    normalized = iso_timestamp.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise VerificationError("INVALID_TIMESTAMP", f"Invalid {field_name}: {iso_timestamp}") from exc
    if dt.tzinfo is None:
        raise VerificationError("INVALID_TIMESTAMP", f"{field_name} must include timezone offset or 'Z'")
    return dt.astimezone(timezone.utc)


def parse_vn_date(iso_timestamp: str) -> date:
    """Convert a UTC ISO-8601 timestamp (e.g. Snapshot.as_of) to VN local date."""
    try:
        dt_utc = parse_utc_timestamp(iso_timestamp, field_name="Snapshot.as_of")
    except VerificationError as exc:
        raise VerificationError("INVALID_AS_OF", str(exc)) from exc
    return dt_utc.astimezone(VN_TZ).date()


def parse_iso_date(raw: str | None) -> date | None:
    if raw is None:
        return None
    try:
        parsed = date.fromisoformat(raw)
    except (TypeError, ValueError) as exc:
        raise VerificationError("INVALID_EXPIRY", f"Invalid ISO date: {raw}") from exc
    if parsed.isoformat() != raw:
        raise VerificationError("INVALID_EXPIRY", f"Non-canonical ISO date: {raw}")
    return parsed


def compute_snapshot_hash(snapshot: Snapshot) -> str:
    """Canonical SHA-256 hash of snapshot contents sorted by lot_id / request_line_id."""
    payload = {
        "as_of": parse_utc_timestamp(snapshot.as_of, field_name="Snapshot.as_of").isoformat(),
        "items": [
            s.model_dump()
            for s in sorted(snapshot.items, key=lambda x: x.lot_id)
        ],
        "requests": [
            d.model_dump()
            for d in sorted(snapshot.requests, key=lambda x: x.request_line_id)
        ],
    }
    return _digest_canonical(payload)


def compute_snapshot_hash_raw_order(snapshot: Snapshot) -> str:
    """Exact SHA-256 hash preserving snapshot list order (compatibility with G5 871fc37)."""
    return _digest_canonical(snapshot.model_dump())


def compute_state_hash(
    snapshot: Snapshot,
    *,
    policy_version: str,
    min_expiry_days: int,
    active_item_ids: Iterable[str],
    catalog_hash: str | None = None,
) -> str:
    """Canonical state hash for G5 batch_id = 'g5:' + state_hash."""
    d = snapshot.model_dump()
    d.pop("as_of", None)
    d["items"].sort(key=lambda x: x["lot_id"])
    d["requests"].sort(key=lambda x: x["request_line_id"])
    day_vn = parse_utc_timestamp(snapshot.as_of, field_name="Snapshot.as_of").astimezone(VN_TZ).date().isoformat()
    ctx_obj = {
        "policy_version": policy_version,
        "catalog_hash": catalog_hash if catalog_hash is not None else compute_catalog_hash(),
        "active_item_ids": sorted(active_item_ids),
        "min_expiry_days": min_expiry_days,
    }
    return _digest_canonical({"state": d, "day": day_vn, "context": ctx_obj})


def _normalize_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def _parse_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError):
        return None
    if not dec.is_finite():
        return None
    return dec


def _utility_fraction(r: Fraction) -> Fraction:
    """Exact piecewise-linear concave utility U(r) from ADR04."""
    return min(
        Fraction(8, 5) * r,
        Fraction(6, 5) * r + Fraction(1, 10),
        Fraction(4, 5) * r + Fraction(3, 10),
        Fraction(2, 5) * r + Fraction(3, 5),
    )


def _validate_advisory_operators(cfg_ops: Any) -> None:
    """Allow G5 to record the exact approved ADR06 operator map; reject any override."""
    if not isinstance(cfg_ops, Mapping):
        raise VerificationError("INVALID_CONFIG", "attribute_operators must be a JSON object")
    for key, op in cfg_ops.items():
        if key not in CANONICAL_ATTRIBUTE_OPERATORS:
            raise VerificationError(
                "UNTRUSTED_OPERATOR_OVERRIDE",
                f"Attribute operator override on {key!r} is not permitted by server-owned ADR06 rules",
            )
        if not isinstance(op, str) or op.strip().lower() not in CANONICAL_ATTRIBUTE_OPERATORS[key]:
            raise VerificationError(
                "UNTRUSTED_OPERATOR_OVERRIDE",
                f"Attribute operator {key!r}={op!r} violates server-owned ADR06 rules",
            )


def _validate_advisory_matching_rules(cfg_rules: Any) -> None:
    """Allow G5 to record the exact approved ADR06 matching_rules; reject any override."""
    if not isinstance(cfg_rules, Mapping):
        raise VerificationError("INVALID_CONFIG", "matching_rules must be a JSON object")
    for key, rule in cfg_rules.items():
        if key not in CANONICAL_MATCHING_RULES:
            raise VerificationError(
                "UNTRUSTED_OPERATOR_OVERRIDE",
                f"Unknown matching_rules key {key!r} is not permitted",
            )
        if not isinstance(rule, str) or rule.strip().lower() not in CANONICAL_MATCHING_RULES[key]:
            raise VerificationError(
                "UNTRUSTED_OPERATOR_OVERRIDE",
                f"matching_rules {key!r}={rule!r} violates server-owned ADR06 rules",
            )


def _normalize_empty_reason(config: Mapping[str, Any]) -> str | None:
    """Accept canonical ``empty_reason`` or G5's ``reason`` field for empty graphs."""
    raw = config.get("empty_reason")
    if raw is None:
        raw = config.get("reason")
    if not isinstance(raw, str) or not raw.strip():
        return None
    norm = raw.strip().upper()
    if norm == "NO_DEMAND":
        return "NO_DEMAND"
    if norm in ("NO_COMPATIBLE_EDGES", "NO_COMPATIBLE_EDGE", "NO_EDGES"):
        return "NO_COMPATIBLE_EDGES"
    return norm


def validate_snapshot_structure(
    snapshot: Snapshot,
    *,
    active_item_types: frozenset[str] | None = None,
) -> tuple[datetime, date, dict[int, Supply], dict[int, Demand], dict[int, datetime]]:
    """Validate snapshot schema/structural invariants independently of edge compatibility."""
    as_of_utc = parse_utc_timestamp(snapshot.as_of, field_name="Snapshot.as_of")
    as_of_vn = as_of_utc.astimezone(VN_TZ).date()

    supply_by_id: dict[int, Supply] = {}
    for s in snapshot.items:
        if s.lot_id in supply_by_id:
            raise VerificationError("DUPLICATE_LOT_ID", f"Duplicate lot_id in snapshot: {s.lot_id}")
        if type(s.quantity) is not int or s.quantity <= 0:
            raise VerificationError("INVALID_SUPPLY", f"Lot {s.lot_id} has non-positive quantity {s.quantity}")
        if s.item_type_id not in BY_ID:
            raise VerificationError("UNKNOWN_ITEM_TYPE", f"Unknown item_type_id: {s.item_type_id}")
        try:
            validate_attributes(s.item_type_id, s.subtype, s.attributes, supply=True)
        except ValueError as exc:
            raise VerificationError("INVALID_SUPPLY", f"Lot {s.lot_id} invalid attributes: {exc}") from exc
        if s.expiry_date is not None:
            parse_iso_date(s.expiry_date)
        supply_by_id[s.lot_id] = s

    demand_by_id: dict[int, Demand] = {}
    demand_approved_utc: dict[int, datetime] = {}
    req_approved_time: dict[int, datetime] = {}
    req_line_orders: dict[int, set[int]] = {}

    for d in snapshot.requests:
        if d.request_line_id in demand_by_id:
            raise VerificationError(
                "DUPLICATE_REQUEST_LINE_ID",
                f"Duplicate request_line_id in snapshot: {d.request_line_id}",
            )
        if type(d.quantity) is not int or d.quantity <= 0:
            raise VerificationError("INVALID_DEMAND", f"Request line {d.request_line_id} non-positive quantity")
        if d.item_type_id not in BY_ID:
            raise VerificationError("UNKNOWN_ITEM_TYPE", f"Unknown item_type_id: {d.item_type_id}")
        for k, v in d.requirements.items():
            if v is None:
                raise VerificationError(
                    "INVALID_DEMAND",
                    f"Request line {d.request_line_id} has null requirement for key {k!r}",
                )
        try:
            validate_attributes(d.item_type_id, d.subtype, d.requirements, supply=False)
        except ValueError as exc:
            raise VerificationError("INVALID_DEMAND", f"Request line {d.request_line_id} invalid attrs: {exc}") from exc

        app_utc = parse_utc_timestamp(d.approved_at, field_name=f"Demand({d.request_line_id}).approved_at")
        if app_utc > as_of_utc:
            raise VerificationError(
                "APPROVED_AFTER_SNAPSHOT",
                f"Request line {d.request_line_id} approved_at {d.approved_at} > Snapshot.as_of {snapshot.as_of}",
            )

        if d.request_id in req_approved_time:
            if req_approved_time[d.request_id] != app_utc:
                raise VerificationError(
                    "INCONSISTENT_REQUEST_APPROVED_AT",
                    f"Request {d.request_id} has mismatched approved_at across lines",
                )
        else:
            req_approved_time[d.request_id] = app_utc
            req_line_orders[d.request_id] = set()

        if d.line_order in req_line_orders[d.request_id]:
            raise VerificationError(
                "DUPLICATE_LINE_ORDER",
                f"Request {d.request_id} has duplicate line_order {d.line_order}",
            )
        req_line_orders[d.request_id].add(d.line_order)

        demand_by_id[d.request_line_id] = d
        demand_approved_utc[d.request_line_id] = app_utc

    return as_of_utc, as_of_vn, supply_by_id, demand_by_id, demand_approved_utc


def check_supply_safety(
    supply: Supply,
    as_of_vn_date: date,
    *,
    min_expiry_days: int = 0,
    active_item_types: frozenset[str] | None = None,
) -> None:
    """Verify catalog validity and hard safety predicates for a supply lot (ADR06)."""
    if active_item_types is not None and supply.item_type_id not in active_item_types:
        raise VerificationError("INACTIVE_TYPE", f"Lot {supply.lot_id} item_type {supply.item_type_id!r} is inactive")

    try:
        item = validate_attributes(
            supply.item_type_id,
            supply.subtype,
            supply.attributes,
            supply=True,
        )
    except ValueError as exc:
        raise VerificationError(
            "INVALID_SUPPLY",
            f"Lot {supply.lot_id} failed catalog validation: {exc}",
        ) from exc

    if supply.condition not in CONDITION_RANK:
        raise VerificationError(
            "UNSAFE_CONDITION",
            f"Lot {supply.lot_id} has non-allocatable condition {supply.condition!r}",
        )

    if "sealed" in item["required"] and supply.attributes.get("sealed") != "YES":
        raise VerificationError(
            "UNSEALED_SUPPLY",
            f"Lot {supply.lot_id} ({supply.item_type_id}) must have sealed='YES'",
        )
    if "complete_pair" in item["required"] and supply.attributes.get("complete_pair") != "YES":
        raise VerificationError(
            "INCOMPLETE_PAIR",
            f"Lot {supply.lot_id} ({supply.item_type_id}) must have complete_pair='YES'",
        )

    for func_field in FUNCTIONAL_SAFETY_FIELDS:
        if supply.attributes.get(func_field) == "NO":
            raise VerificationError(
                "UNSAFE_FUNCTIONAL_DEFECT",
                f"Lot {supply.lot_id} has defective functional field {func_field}='NO'",
            )

    expiry = parse_iso_date(supply.expiry_date)
    if item["category"] in PERISHABLE_CATEGORIES:
        if supply.condition != "GOOD":
            raise VerificationError(
                "PERISHABLE_NOT_GOOD",
                f"Perishable lot {supply.lot_id} must have condition='GOOD'",
            )
        if expiry is None:
            raise VerificationError(
                "MISSING_EXPIRY",
                f"Perishable lot {supply.lot_id} is missing expiry_date",
            )
        min_allowed = as_of_vn_date + timedelta(days=min_expiry_days)
        if expiry < min_allowed:
            raise VerificationError(
                "EXPIRED_SUPPLY",
                f"Lot {supply.lot_id} expiry {expiry.isoformat()} is before {min_allowed.isoformat()}",
            )
    elif expiry is not None and expiry < as_of_vn_date:
        raise VerificationError(
            "EXPIRED_SUPPLY",
            f"Non-food lot {supply.lot_id} expiry {expiry.isoformat()} is before {as_of_vn_date.isoformat()}",
        )


def check_pair_compatibility(
    supply: Supply,
    demand: Demand,
    as_of_vn_date: date,
    *,
    min_expiry_days: int = 0,
    attribute_operators: Mapping[str, str] | None = None,
    active_item_types: frozenset[str] | None = None,
) -> None:
    """Hard compatibility gate between one Supply lot and one Demand line (ADR06)."""
    check_supply_safety(
        supply,
        as_of_vn_date,
        min_expiry_days=min_expiry_days,
        active_item_types=active_item_types,
    )

    if active_item_types is not None and demand.item_type_id not in active_item_types:
        raise VerificationError(
            "INACTIVE_TYPE",
            f"Request line {demand.request_line_id} item_type {demand.item_type_id!r} is inactive",
        )

    for k, v in demand.requirements.items():
        if v is None:
            raise VerificationError("INVALID_DEMAND", f"Request line {demand.request_line_id} has null requirement {k!r}")

    try:
        item_spec = validate_attributes(
            demand.item_type_id,
            demand.subtype,
            demand.requirements,
            supply=False,
        )
    except ValueError as exc:
        raise VerificationError(
            "INVALID_DEMAND",
            f"Request line {demand.request_line_id} failed catalog validation: {exc}",
        ) from exc

    if supply.item_type_id != demand.item_type_id:
        raise VerificationError(
            "ITEM_TYPE_MISMATCH",
            f"Lot {supply.lot_id} ({supply.item_type_id}) != request line "
            f"{demand.request_line_id} ({demand.item_type_id})",
        )

    if demand.subtype is not None and supply.subtype != demand.subtype:
        raise VerificationError(
            "SUBTYPE_MISMATCH",
            f"Lot {supply.lot_id} subtype {supply.subtype!r} != required {demand.subtype!r}",
        )

    if CONDITION_RANK[supply.condition] < CONDITION_RANK[demand.min_condition]:
        raise VerificationError(
            "CONDITION_BELOW_MIN",
            f"Lot {supply.lot_id} condition {supply.condition} < min_condition {demand.min_condition}",
        )

    attr_specs = item_spec.get("attributes", {})
    explicit_ops = attribute_operators or {}

    for key, required_value in demand.requirements.items():
        if key not in supply.attributes or supply.attributes[key] is None:
            raise VerificationError(
                "UNKNOWN_REQUIRED_ATTR",
                f"Lot {supply.lot_id} has unknown/missing attribute {key!r} required by request line {demand.request_line_id}",
            )
        actual_value = supply.attributes[key]

        if key in explicit_ops:
            op = explicit_ops[key]
        elif key in GTE_NUMERIC_ATTRS:
            op = "gte_num"
        elif key == "water_resistance":
            op = "ordinal_water"
        elif attr_specs.get(key, {}).get("kind") == "text":
            op = "text_eq"
        else:
            op = "eq"

        if op == "eq":
            matched = actual_value == required_value
        elif op == "text_eq":
            matched = (
                isinstance(actual_value, str)
                and isinstance(required_value, str)
                and _normalize_text(actual_value) == _normalize_text(required_value)
            )
        elif op in ("gte", "gte_num", "numeric_gte"):
            a_dec = _parse_decimal(actual_value)
            r_dec = _parse_decimal(required_value)
            matched = a_dec is not None and r_dec is not None and a_dec >= r_dec
        elif op == "lte":
            a_dec = _parse_decimal(actual_value)
            r_dec = _parse_decimal(required_value)
            matched = a_dec is not None and r_dec is not None and a_dec <= r_dec
        elif op in ("ordinal_water", "ordered_gte"):
            matched = (
                actual_value in WATER_RESISTANCE_RANK
                and required_value in WATER_RESISTANCE_RANK
                and WATER_RESISTANCE_RANK[actual_value] >= WATER_RESISTANCE_RANK[required_value]
            )
        else:
            raise VerificationError("UNSUPPORTED_OPERATOR", f"Unsupported operator {op!r} for {key!r}")

        if not matched:
            raise VerificationError(
                "ATTRIBUTE_MISMATCH",
                f"Lot {supply.lot_id} attribute {key!r}={actual_value!r} does not satisfy {op} {required_value!r}",
            )


def build_compatibility_graph(
    snapshot: Snapshot,
    as_of_vn_date: date,
    *,
    min_expiry_days: int = 0,
    attribute_operators: Mapping[str, str] | None = None,
    active_item_types: frozenset[str] | None = None,
) -> tuple[dict[int, list[int]], dict[int, list[int]]]:
    """Return (lots_for_line, lines_for_lot) sorted by IDs for all compatible edges."""
    lots_by_type: dict[str, list[Supply]] = {}
    for s in sorted(snapshot.items, key=lambda x: x.lot_id):
        lots_by_type.setdefault(s.item_type_id, []).append(s)

    lots_for_line: dict[int, list[int]] = {d.request_line_id: [] for d in snapshot.requests}
    lines_for_lot: dict[int, list[int]] = {s.lot_id: [] for s in snapshot.items}

    for d in sorted(snapshot.requests, key=lambda x: x.request_line_id):
        for s in lots_by_type.get(d.item_type_id, ()):
            try:
                check_pair_compatibility(
                    s,
                    d,
                    as_of_vn_date,
                    min_expiry_days=min_expiry_days,
                    attribute_operators=attribute_operators,
                    active_item_types=active_item_types,
                )
            except VerificationError as exc:
                if exc.code in ("INVALID_SUPPLY", "INVALID_DEMAND", "UNKNOWN_ITEM_TYPE", "UNSUPPORTED_OPERATOR"):
                    raise
                continue
            lots_for_line[d.request_line_id].append(s.lot_id)
            lines_for_lot[s.lot_id].append(d.request_line_id)

    return lots_for_line, lines_for_lot


def count_compatible_pairs(
    snapshot: Snapshot,
    as_of_vn_date: date,
    *,
    min_expiry_days: int = 0,
    attribute_operators: Mapping[str, str] | None = None,
    active_item_types: frozenset[str] | None = None,
) -> int:
    lots_for_line, _ = build_compatibility_graph(
        snapshot,
        as_of_vn_date,
        min_expiry_days=min_expiry_days,
        attribute_operators=attribute_operators,
        active_item_types=active_item_types,
    )
    return sum(len(v) for v in lots_for_line.values())


def compute_independent_metrics(
    snapshot: Snapshot,
    proposal: Proposal,
    *,
    compatible_pairs: int = 0,
    unmatched_line_count: int = 0,
    alpha: float | None = None,
    verification_level: str = "FEASIBILITY_ONLY",
) -> IndependentMetrics:
    """Compute both legacy core metrics and ADR04 E/F/G/J metrics independently."""
    total_supply = sum(item.quantity for item in snapshot.items)
    total_demand = sum(req.quantity for req in snapshot.requests)
    allocated_by_req: dict[int, int] = {}
    total_allocated = 0
    for line in proposal.lines:
        total_allocated += line.quantity
        allocated_by_req[line.request_line_id] = allocated_by_req.get(line.request_line_id, 0) + line.quantity

    fulfilled_lines = sum(
        1 for req in snapshot.requests if allocated_by_req.get(req.request_line_id, 0) == req.quantity
    )
    unmet_demand = total_demand - total_allocated
    utilization = (total_allocated / total_supply) if total_supply > 0 else 0.0
    fulfillment_rate = (total_allocated / total_demand) if total_demand > 0 else 0.0

    q_count = len(snapshot.requests)
    if q_count == 0:
        E = F = G = 0.0
        full_line_rate = full_request_rate = coverage_any_line = coverage_any_request = 0.0
        mean_line_fill = mean_request_fill = 0.0
        J = 0.0 if (proposal.algorithm == "C" and alpha is not None) else None
    else:
        lines_by_request: dict[int, list[Demand]] = {}
        r_q_map: dict[int, Fraction] = {}
        for req in snapshot.requests:
            lines_by_request.setdefault(req.request_id, []).append(req)
            y_q = allocated_by_req.get(req.request_line_id, 0)
            r_q_map[req.request_line_id] = Fraction(y_q, req.quantity)

        r_count = len(lines_by_request)
        full_line_frac = Fraction(fulfilled_lines, q_count)
        full_req_count = sum(
            1
            for req_lines in lines_by_request.values()
            if all(allocated_by_req.get(rl.request_line_id, 0) == rl.quantity for rl in req_lines)
        )
        full_req_frac = Fraction(full_req_count, r_count)
        E_frac = (full_line_frac + full_req_frac) / 2

        cov_line_count = sum(1 for req in snapshot.requests if allocated_by_req.get(req.request_line_id, 0) > 0)
        cov_req_count = sum(
            1
            for req_lines in lines_by_request.values()
            if any(allocated_by_req.get(rl.request_line_id, 0) > 0 for rl in req_lines)
        )

        mean_line_fill_frac = sum(r_q_map.values(), Fraction(0)) / q_count
        req_fill_map = {
            rid: sum((r_q_map[rl.request_line_id] for rl in req_lines), Fraction(0)) / len(req_lines)
            for rid, req_lines in lines_by_request.items()
        }
        mean_req_fill_frac = sum(req_fill_map.values(), Fraction(0)) / r_count

        mean_u_line = sum((_utility_fraction(r) for r in r_q_map.values()), Fraction(0)) / q_count
        mean_u_req = sum((_utility_fraction(r) for r in req_fill_map.values()), Fraction(0)) / r_count
        F_frac = (mean_u_line + mean_u_req) / 2

        E = float(E_frac)
        F = float(F_frac)
        G = float(mean_line_fill_frac)
        full_line_rate = float(full_line_frac)
        full_request_rate = float(full_req_frac)
        coverage_any_line = float(Fraction(cov_line_count, q_count))
        coverage_any_request = float(Fraction(cov_req_count, r_count))
        mean_line_fill = float(mean_line_fill_frac)
        mean_request_fill = float(mean_req_fill_frac)
        J = (alpha * E + (1.0 - alpha) * F) if (proposal.algorithm == "C" and alpha is not None) else None

    return IndependentMetrics(
        total_supply=total_supply,
        total_demand=total_demand,
        total_allocated=total_allocated,
        fulfilled_demand_lines=fulfilled_lines,
        unmet_demand=unmet_demand,
        utilization=utilization,
        fulfillment_rate=fulfillment_rate,
        compatible_pairs=compatible_pairs,
        E=E,
        F=F,
        G=G,
        J=J,
        full_line_rate=full_line_rate,
        full_request_rate=full_request_rate,
        coverage_any_line=coverage_any_line,
        coverage_any_request=coverage_any_request,
        mean_line_fill=mean_line_fill,
        mean_request_fill=mean_request_fill,
        unmatched_line_count=float(unmatched_line_count),
        verification_level=verification_level,
    )


# ----------------------------------------------------------------------
# Independent Policy Replays (A, B) and Small Exact Oracle (C)
# ----------------------------------------------------------------------
def replay_algorithm_a(
    snapshot: Snapshot,
    demand_approved_utc: Mapping[int, datetime],
    lots_for_line: Mapping[int, list[int]],
) -> dict[tuple[int, int], int]:
    """Independent ADR03 Algorithm A (FIFO Greedy) replay."""
    rem_s = {s.lot_id: s.quantity for s in snapshot.items}
    rem_d = {d.request_line_id: d.quantity for d in snapshot.requests}
    ordered_demands = sorted(
        snapshot.requests,
        key=lambda d: (demand_approved_utc[d.request_line_id], d.request_id, d.line_order, d.request_line_id),
    )
    out: dict[tuple[int, int], int] = {}
    for d in ordered_demands:
        rlid = d.request_line_id
        for lid in lots_for_line[rlid]:
            if rem_d[rlid] <= 0:
                break
            avail = rem_s[lid]
            if avail <= 0:
                continue
            take = min(avail, rem_d[rlid])
            rem_s[lid] -= take
            rem_d[rlid] -= take
            out[(lid, rlid)] = out.get((lid, rlid), 0) + take
    return out


def replay_algorithm_b(
    snapshot: Snapshot,
    demand_approved_utc: Mapping[int, datetime],
    lots_for_line: Mapping[int, list[int]],
    lines_for_lot: Mapping[int, list[int]],
    *,
    max_steps: int = 50_000,
) -> dict[tuple[int, int], int]:
    """Independent ADR03 Algorithm B (Constraint-Aware Fair Greedy) replay with exact Fractions."""
    rem_s = {s.lot_id: s.quantity for s in snapshot.items}
    rem_d = {d.request_line_id: d.quantity for d in snapshot.requests}
    orig_d = {d.request_line_id: d.quantity for d in snapshot.requests}
    alloc_d = {d.request_line_id: 0 for d in snapshot.requests}
    demand_by_id = {d.request_line_id: d for d in snapshot.requests}

    lines_by_req: dict[int, list[Demand]] = {}
    req_approved_utc: dict[int, datetime] = {}
    for d in snapshot.requests:
        lines_by_req.setdefault(d.request_id, []).append(d)
        req_approved_utc[d.request_id] = demand_approved_utc[d.request_line_id]

    out: dict[tuple[int, int], int] = {}
    steps = 0

    while True:
        active_lines: set[int] = set()
        feasible_lots_per_line: dict[int, list[int]] = {}
        for rlid, rem in rem_d.items():
            if rem <= 0:
                continue
            flots = [lid for lid in lots_for_line[rlid] if rem_s[lid] > 0]
            if flots:
                active_lines.add(rlid)
                feasible_lots_per_line[rlid] = flots

        if not active_lines:
            break

        steps += 1
        if steps > max_steps:
            raise VerificationError(
                "REPLAY_BUDGET_EXCEEDED",
                f"Algorithm B independent replay exceeded max_steps={max_steps}",
            )

        best_req_id: int | None = None
        best_req_key: tuple[Fraction, int, datetime, int] | None = None
        active_lines_by_req: dict[int, list[int]] = {}
        for rlid in active_lines:
            rid = demand_by_id[rlid].request_id
            active_lines_by_req.setdefault(rid, []).append(rlid)

        for rid, req_active_lines in active_lines_by_req.items():
            all_lines = lines_by_req[rid]
            r_i = sum((Fraction(alloc_d[rl.request_line_id], orig_d[rl.request_line_id]) for rl in all_lines), Fraction(0)) / len(all_lines)
            distinct_lots: set[int] = set()
            for rlid in req_active_lines:
                distinct_lots.update(feasible_lots_per_line[rlid])
            key = (r_i, len(distinct_lots), req_approved_utc[rid], rid)
            if best_req_key is None or key < best_req_key:
                best_req_key = key
                best_req_id = rid

        assert best_req_id is not None

        chosen_rlid = min(
            active_lines_by_req[best_req_id],
            key=lambda rlid: (
                Fraction(alloc_d[rlid], orig_d[rlid]),
                len(feasible_lots_per_line[rlid]),
                demand_by_id[rlid].line_order,
                rlid,
            ),
        )

        chosen_lid = min(
            feasible_lots_per_line[chosen_rlid],
            key=lambda lid: (
                sum(1 for other_rlid in lines_for_lot[lid] if other_rlid != chosen_rlid and other_rlid in active_lines),
                lid,
            ),
        )

        rem_s[chosen_lid] -= 1
        rem_d[chosen_rlid] -= 1
        alloc_d[chosen_rlid] += 1
        out[(chosen_lid, chosen_rlid)] = out.get((chosen_lid, chosen_rlid), 0) + 1

    return out


def _enumerate_c_small_oracle(
    snapshot: Snapshot,
    demand_approved_utc: Mapping[int, datetime],
    lots_for_line: Mapping[int, list[int]],
    alpha: float,
    *,
    max_states: int = 2_000,
) -> tuple[float, float, dict[tuple[int, int], int]] | None:
    """Exact integer enumeration oracle for small C instances (ADR04 tie-break)."""
    fifo_demands = sorted(
        snapshot.requests,
        key=lambda d: (demand_approved_utc[d.request_line_id], d.request_id, d.line_order, d.request_line_id),
    )
    supply_cap = {s.lot_id: s.quantity for s in snapshot.items}
    demand_cap = {d.request_line_id: d.quantity for d in snapshot.requests}

    edges: list[tuple[int, int]] = []
    est_states = 1
    for d in fifo_demands:
        rlid = d.request_line_id
        for lid in lots_for_line[rlid]:
            edges.append((lid, rlid))
            est_states *= min(supply_cap[lid], demand_cap[rlid]) + 1
            if est_states > max_states:
                return None

    if not edges:
        return (0.0, 0.0, {})

    fifo_rlids = [d.request_line_id for d in fifo_demands]
    lines_by_req: dict[int, list[Demand]] = {}
    for d in snapshot.requests:
        lines_by_req.setdefault(d.request_id, []).append(d)
    q_count = len(snapshot.requests)
    r_count = len(lines_by_req)

    rem_s = dict(supply_cap)
    rem_d = dict(demand_cap)
    cur_x = [0] * len(edges)
    candidates: list[tuple[float, float, tuple[int, ...], tuple[int, ...], dict[tuple[int, int], int]]] = []

    def dfs(idx: int) -> None:
        if idx == len(edges):
            alloc_d = {rlid: 0 for rlid in fifo_rlids}
            pair_map: dict[tuple[int, int], int] = {}
            for (lid, rlid), qty in zip(edges, cur_x):
                if qty > 0:
                    alloc_d[rlid] += qty
                    pair_map[(lid, rlid)] = qty

            r_q = {rlid: Fraction(alloc_d[rlid], demand_cap[rlid]) for rlid in fifo_rlids}
            full_lines = sum(1 for rlid in fifo_rlids if alloc_d[rlid] == demand_cap[rlid])
            full_reqs = sum(
                1
                for req_lines in lines_by_req.values()
                if all(alloc_d[rl.request_line_id] == rl.quantity for rl in req_lines)
            )
            E_val = float((Fraction(full_lines, q_count) + Fraction(full_reqs, r_count)) / 2)
            mean_u_line = sum((_utility_fraction(r_q[rlid]) for rlid in fifo_rlids), Fraction(0)) / q_count
            mean_u_req = (
                sum(
                    (
                        _utility_fraction(
                            sum((r_q[rl.request_line_id] for rl in req_lines), Fraction(0)) / len(req_lines)
                        )
                        for req_lines in lines_by_req.values()
                    ),
                    Fraction(0),
                )
                / r_count
            )
            F_val = float((mean_u_line + mean_u_req) / 2)
            G_val = float(sum(r_q.values(), Fraction(0)) / q_count)
            J_val = alpha * E_val + (1.0 - alpha) * F_val
            y_vec = tuple(alloc_d[rlid] for rlid in fifo_rlids)
            x_vec = tuple(cur_x)
            candidates.append((J_val, G_val, y_vec, x_vec, pair_map))
            return

        lid, rlid = edges[idx]
        ub = min(rem_s[lid], rem_d[rlid])
        for qty in range(ub + 1):
            cur_x[idx] = qty
            rem_s[lid] -= qty
            rem_d[rlid] -= qty
            dfs(idx + 1)
            rem_s[lid] += qty
            rem_d[rlid] += qty
        cur_x[idx] = 0

    dfs(0)
    best_J = max(c[0] for c in candidates)
    j_ties = [c for c in candidates if c[0] >= best_J - METRIC_TOL]
    best_G = max(c[1] for c in j_ties)
    g_ties = [c for c in j_ties if c[1] >= best_G - METRIC_TOL]
    winner = max(g_ties, key=lambda c: (c[2], c[3]))
    return (winner[0], winner[1], winner[4])


def build_strict_run_config(
    snapshot: Snapshot,
    *,
    algorithm: str,
    batch_id: str,
    policy_version: str = CANONICAL_POLICY_VERSION,
    alpha: float | None = None,
    min_expiry_days: int = 0,
    solver: dict[str, Any] | None = None,
    empty_reason: str | None = None,
) -> dict[str, Any]:
    """Helper for building canonical trusted run metadata matching g5-spec-1.0-rc1."""
    cfg: dict[str, Any] = {
        "algorithm": algorithm,
        "policy_version": policy_version,
        "batch_id": batch_id,
        "snapshot_hash": compute_snapshot_hash(snapshot),
        "min_expiry_days": min_expiry_days,
    }
    if algorithm == "C":
        cfg["alpha"] = alpha
        if solver is not None:
            cfg["solver"] = solver
    if empty_reason is not None:
        cfg["empty_reason"] = empty_reason
    return cfg


class AllocationVerifier:
    """Concrete V3 implementation of ``app.v3.ports.Verifier``."""

    def __init__(
        self,
        *,
        min_expiry_days: int = 0,
        attribute_operators: Mapping[str, str] | None = None,
        max_b_replay_steps: int = 50_000,
        oracle_max_states: int = 2_000,
    ) -> None:
        if min_expiry_days < 0:
            raise ValueError("min_expiry_days must be >= 0")
        self.min_expiry_days = min_expiry_days
        self.attribute_operators = dict(attribute_operators or {})
        self.max_b_replay_steps = max_b_replay_steps
        self.oracle_max_states = oracle_max_states

    def verify(self, snapshot: Snapshot, proposal: Proposal) -> None:
        """Protocol-compliant entry point: feasibility-only verification."""
        self.verify_with_config(snapshot, proposal, config=None, strict=False)

    def verify_strict(
        self,
        snapshot: Snapshot,
        proposal: Proposal,
        config: Mapping[str, Any] | None,
        *,
        active_policy_version: str | None = None,
        active_item_types: frozenset[str] | None = None,
    ) -> IndependentMetrics:
        """Fail-closed policy & metadata verification required before approving any run."""
        return self.verify_with_config(
            snapshot,
            proposal,
            config=config,
            strict=True,
            active_policy_version=active_policy_version,
            active_item_types=active_item_types,
        )

    def verify_with_config(
        self,
        snapshot: Snapshot,
        proposal: Proposal,
        config: Mapping[str, Any] | None = None,
        *,
        strict: bool = False,
        active_policy_version: str | None = None,
        active_item_types: frozenset[str] | None = None,
    ) -> IndependentMetrics:
        """Verify snapshot structure, hard gate feasibility, metrics, and (when strict/policy set) A/B/C policy."""
        _, as_of_vn_date, supply_by_id, demand_by_id, demand_approved_utc = validate_snapshot_structure(
            snapshot,
            active_item_types=active_item_types,
        )

        effective_min_expiry = self.min_expiry_days
        effective_ops = dict(self.attribute_operators)
        policy_version: str | None = None
        alpha_f: float | None = None

        if strict and config is None:
            raise VerificationError("MISSING_RUN_CONFIG", "Strict approval requires trusted run config metadata")

        if config is not None:
            if not isinstance(config, Mapping):
                raise VerificationError("INVALID_CONFIG", "Run config must be a JSON object")

            cfg_algo = config.get("algorithm")
            if strict and cfg_algo is None:
                raise VerificationError("INVALID_CONFIG", "Run config must specify algorithm")
            if cfg_algo is not None and cfg_algo != proposal.algorithm:
                raise VerificationError(
                    "ALGORITHM_MISMATCH",
                    f"Proposal algorithm {proposal.algorithm!r} != config algorithm {cfg_algo!r}",
                )

            if "alpha" in config and config["alpha"] is not None:
                if proposal.algorithm in ("A", "B"):
                    raise VerificationError(
                        "ALPHA_NOT_ALLOWED",
                        f"Algorithm {proposal.algorithm} must not specify non-null alpha",
                    )
                alpha = config["alpha"]
                if isinstance(alpha, bool) or not isinstance(alpha, (int, float)):
                    raise VerificationError("INVALID_ALPHA", f"Config alpha must be numeric: {alpha!r}")
                alpha_f = float(alpha)
                if not math.isfinite(alpha_f) or not (0.0 <= alpha_f <= 1.0):
                    raise VerificationError("INVALID_ALPHA", f"Config alpha out of [0, 1]: {alpha!r}")
            elif strict and proposal.algorithm == "C":
                raise VerificationError("MISSING_ALPHA", "Algorithm C requires finite alpha in [0, 1]")

            if "min_expiry_days" in config and config["min_expiry_days"] is not None:
                cfg_expiry = config["min_expiry_days"]
                if type(cfg_expiry) is not int or cfg_expiry < 0:
                    raise VerificationError("INVALID_CONFIG", f"Invalid min_expiry_days: {cfg_expiry!r}")
                effective_min_expiry = max(effective_min_expiry, cfg_expiry)

            if "policy_version" in config and config["policy_version"] is not None:
                pv = config["policy_version"]
                if not isinstance(pv, str) or not pv.strip():
                    raise VerificationError("INVALID_POLICY_VERSION", "policy_version must be a non-empty string")
                policy_version = pv.strip()
                if strict and policy_version not in SUPPORTED_POLICY_VERSIONS:
                    raise VerificationError(
                        "UNKNOWN_POLICY_VERSION",
                        f"Policy version {policy_version!r} is not in supported registry {sorted(SUPPORTED_POLICY_VERSIONS)}",
                    )
                if active_policy_version is not None:
                    if not isinstance(active_policy_version, str) or not active_policy_version.strip():
                        raise VerificationError(
                            "INVALID_ACTIVE_POLICY_VERSION",
                            "Active policy version must be a non-empty string",
                        )
                    if policy_version != active_policy_version:
                        raise VerificationError(
                            "OBSOLETE_POLICY_VERSION",
                            f"Run policy_version {policy_version!r} != active {active_policy_version!r}",
                        )
            elif strict:
                raise VerificationError("MISSING_POLICY_VERSION", "Strict approval requires policy_version")

            if strict:
                for sub_ver_key in ("matching_version", "objective_version"):
                    if sub_ver_key in config and config[sub_ver_key] is not None:
                        if config[sub_ver_key] != policy_version:
                            raise VerificationError(
                                "POLICY_VERSION_MISMATCH",
                                f"{sub_ver_key}={config[sub_ver_key]!r} != policy_version={policy_version!r}",
                            )

                batch_id = config.get("batch_id")
                if not isinstance(batch_id, str) or not batch_id.strip():
                    raise VerificationError("MISSING_BATCH_ID", "Strict approval requires non-empty string batch_id")

                snap_hash = config.get("snapshot_hash")
                canonical_hash = compute_snapshot_hash(snapshot)
                raw_order_hash = compute_snapshot_hash_raw_order(snapshot)
                if not isinstance(snap_hash, str) or snap_hash not in (canonical_hash, raw_order_hash):
                    raise VerificationError(
                        "SNAPSHOT_HASH_MISMATCH",
                        "Run config snapshot_hash is missing or does not match persisted snapshot",
                    )

                if "active_item_ids" in config and config["active_item_ids"] is not None:
                    cfg_active = config["active_item_ids"]
                    if not isinstance(cfg_active, list) or not all(isinstance(x, str) for x in cfg_active):
                        raise VerificationError("INVALID_CONFIG", "active_item_ids must be a list of strings")
                    if active_item_types is not None and frozenset(cfg_active) != active_item_types:
                        raise VerificationError(
                            "CATALOG_ACTIVE_MISMATCH",
                            "Run active_item_ids does not match current active catalog",
                        )

                # Tamper-evident provenance verification (config_hash, catalog_hash, catalog_context, state_hash, batch_id)
                expected_cat_hash = compute_catalog_hash()
                if "config_hash" in config:
                    cfg_hash = config.get("config_hash")
                    if not isinstance(cfg_hash, str) or len(cfg_hash) != 64:
                        raise VerificationError("CONFIG_HASH_MISMATCH", "Run config_hash is missing or malformed")
                    meta_without_hash = {k: v for k, v in config.items() if k != "config_hash"}
                    try:
                        expected_cfg_hash = _digest_canonical(meta_without_hash)
                    except (TypeError, ValueError) as exc:
                        raise VerificationError("CONFIG_HASH_MISMATCH", f"Non-canonical config_json: {exc}") from exc
                    if cfg_hash != expected_cfg_hash:
                        raise VerificationError(
                            "CONFIG_HASH_MISMATCH",
                            "Run config_hash does not match persisted config_json contents",
                        )

                if "catalog_hash" in config:
                    cat_hash = config.get("catalog_hash")
                    if not isinstance(cat_hash, str) or cat_hash != expected_cat_hash:
                        raise VerificationError(
                            "CATALOG_HASH_MISMATCH",
                            "Run catalog_hash does not match canonical server catalog",
                        )

                if "catalog_context" in config and config["catalog_context"] is not None:
                    if not isinstance(config["catalog_context"], Mapping):
                        raise VerificationError("CATALOG_CONTEXT_MISMATCH", "catalog_context must be a JSON object")
                    if _digest_canonical(config["catalog_context"]) != expected_cat_hash:
                        raise VerificationError(
                            "CATALOG_CONTEXT_MISMATCH",
                            "Run catalog_context does not match canonical server catalog",
                        )

                is_g5_provenance = (
                    "state_hash" in config
                    or "config_hash" in config
                    or "catalog_hash" in config
                    or "trigger_key" in config
                    or batch_id.startswith("g5:")
                )
                if is_g5_provenance:
                    assert policy_version is not None
                    ctx_active_ids = (
                        config["active_item_ids"]
                        if "active_item_ids" in config and config["active_item_ids"] is not None
                        else (sorted(active_item_types) if active_item_types is not None else sorted(BY_ID))
                    )
                    ctx_min_exp = config.get("min_expiry_days")
                    if type(ctx_min_exp) is not int or ctx_min_exp < 0:
                        raise VerificationError(
                            "INVALID_CONFIG",
                            "G5 provenance run requires non-negative integer min_expiry_days",
                        )
                    expected_state = compute_state_hash(
                        snapshot,
                        policy_version=policy_version,
                        min_expiry_days=ctx_min_exp,
                        active_item_ids=ctx_active_ids,
                        catalog_hash=expected_cat_hash,
                    )
                    if "state_hash" in config:
                        if not isinstance(config.get("state_hash"), str) or config["state_hash"] != expected_state:
                            raise VerificationError(
                                "STATE_HASH_MISMATCH",
                                "Run state_hash does not match snapshot and policy context",
                            )
                    expected_batch = f"g5:{expected_state}"
                    if batch_id != expected_batch:
                        raise VerificationError(
                            "BATCH_ID_MISMATCH",
                            f"Run batch_id {batch_id!r} does not match canonical state batch {expected_batch!r}",
                        )
                    trigger_key = config.get("trigger_key")
                    if isinstance(trigger_key, str) and trigger_key.startswith("manual:"):
                        expected_tk = "manual:" + _digest_canonical(
                            [expected_batch, proposal.algorithm, config.get("alpha")]
                        )
                        if trigger_key != expected_tk:
                            raise VerificationError(
                                "TRIGGER_KEY_MISMATCH",
                                "Run trigger_key does not match batch_id, algorithm, and alpha",
                            )

                if "attribute_operators" in config and config["attribute_operators"] is not None:
                    _validate_advisory_operators(config["attribute_operators"])
                if "matching_rules" in config and config["matching_rules"] is not None:
                    _validate_advisory_matching_rules(config["matching_rules"])
            elif "attribute_operators" in config and config["attribute_operators"] is not None:
                cfg_ops = config["attribute_operators"]
                if not isinstance(cfg_ops, Mapping):
                    raise VerificationError("INVALID_CONFIG", "attribute_operators must be an object")
                effective_ops.update(cfg_ops)

        # Validate all reported metric values are finite numbers
        for m_key, m_val in proposal.metrics.items():
            if isinstance(m_val, bool) or not isinstance(m_val, (int, float)) or not math.isfinite(float(m_val)):
                raise VerificationError(
                    "INVALID_METRIC_VALUE",
                    f"Metric {m_key!r} has non-finite or non-numeric value {m_val!r}",
                )

        # Feasibility verification of every proposed allocation line
        seen_pairs: set[tuple[int, int]] = set()
        used_supply: dict[int, int] = {}
        used_demand: dict[int, int] = {}
        proposal_pair_map: dict[tuple[int, int], int] = {}

        for idx, line in enumerate(proposal.lines):
            if not isinstance(line, AllocationLine):
                raise VerificationError("INVALID_LINE", f"Line #{idx} is not an AllocationLine")
            if type(line.quantity) is not int or line.quantity <= 0:
                raise VerificationError("INVALID_QUANTITY", f"Line #{idx} has non-positive quantity {line.quantity}")

            pair = (line.lot_id, line.request_line_id)
            if pair in seen_pairs:
                raise VerificationError(
                    "DUPLICATE_ALLOCATION_PAIR",
                    f"Duplicate (lot_id={line.lot_id}, request_line_id={line.request_line_id}) in proposal",
                )
            seen_pairs.add(pair)
            proposal_pair_map[pair] = line.quantity

            supply = supply_by_id.get(line.lot_id)
            if supply is None:
                raise VerificationError("UNKNOWN_LOT_ID", f"Proposal references lot_id={line.lot_id} not in snapshot")

            demand = demand_by_id.get(line.request_line_id)
            if demand is None:
                raise VerificationError(
                    "UNKNOWN_REQUEST_LINE_ID",
                    f"Proposal references request_line_id={line.request_line_id} not in snapshot",
                )

            check_pair_compatibility(
                supply,
                demand,
                as_of_vn_date,
                min_expiry_days=effective_min_expiry,
                attribute_operators=effective_ops,
                active_item_types=active_item_types,
            )

            used_supply[line.lot_id] = used_supply.get(line.lot_id, 0) + line.quantity
            used_demand[line.request_line_id] = used_demand.get(line.request_line_id, 0) + line.quantity

        for lot_id, total in used_supply.items():
            cap = supply_by_id[lot_id].quantity
            if total > cap:
                raise VerificationError(
                    "SUPPLY_OVER_ALLOCATED",
                    f"Lot {lot_id} allocated {total} > available {cap}",
                )

        for req_line_id, total in used_demand.items():
            cap = demand_by_id[req_line_id].quantity
            if total > cap:
                raise VerificationError(
                    "DEMAND_OVER_ALLOCATED",
                    f"Request line {req_line_id} allocated {total} > remaining {cap}",
                )

        lots_for_line, lines_for_lot = build_compatibility_graph(
            snapshot,
            as_of_vn_date,
            min_expiry_days=effective_min_expiry,
            attribute_operators=effective_ops,
            active_item_types=active_item_types,
        )
        compatible_pairs = sum(len(v) for v in lots_for_line.values())
        unmatched_line_count = sum(1 for v in lots_for_line.values() if not v)

        if strict and config is not None and config.get("edge_count") is not None:
            if type(config["edge_count"]) is not int or config["edge_count"] != compatible_pairs:
                raise VerificationError(
                    "EDGE_COUNT_MISMATCH",
                    f"Reported edge_count={config['edge_count']!r} != actual {compatible_pairs}",
                )

        verification_level = "FEASIBILITY_ONLY"
        run_policy_check = strict or (policy_version in SUPPORTED_POLICY_VERSIONS)

        if run_policy_check:
            if compatible_pairs == 0:
                if proposal_pair_map:
                    raise VerificationError("INVALID_NON_EMPTY_PROPOSAL", "Proposal must be empty when no compatible edges exist")
                if strict:
                    expected_reason = "NO_DEMAND" if not snapshot.requests else "NO_COMPATIBLE_EDGES"
                    empty_reason = _normalize_empty_reason(config or {})
                    if empty_reason != expected_reason:
                        raise VerificationError(
                            "MISSING_EMPTY_REASON",
                            f"Empty graph proposal must specify empty_reason/reason={expected_reason!r}, got {empty_reason!r}",
                        )
                    if config and config.get("solver_status") is not None:
                        allowed_empty_statuses = (
                            ("TRIVIAL", "NOT_RUN", "HEURISTIC")
                            if proposal.algorithm in ("A", "B")
                            else ("TRIVIAL", "NOT_RUN", "OPTIMAL")
                        )
                        if config["solver_status"] not in allowed_empty_statuses:
                            raise VerificationError(
                                "SOLVER_NOT_OPTIMAL",
                                f"Invalid solver_status {config['solver_status']!r} for empty {proposal.algorithm} graph",
                            )
                verification_level = "EMPTY_GRAPH_VERIFIED"
            elif proposal.algorithm == "A":
                expected_map = replay_algorithm_a(snapshot, demand_approved_utc, lots_for_line)
                if proposal_pair_map != expected_map:
                    raise VerificationError(
                        "POLICY_A_MISMATCH",
                        f"Algorithm A proposal {proposal_pair_map} != independent FIFO replay {expected_map}",
                    )
                verification_level = "POLICY_A_REPLAY_VERIFIED"
            elif proposal.algorithm == "B":
                expected_map = replay_algorithm_b(
                    snapshot,
                    demand_approved_utc,
                    lots_for_line,
                    lines_for_lot,
                    max_steps=self.max_b_replay_steps,
                )
                if proposal_pair_map != expected_map:
                    raise VerificationError(
                        "POLICY_B_MISMATCH",
                        f"Algorithm B proposal {proposal_pair_map} != independent fair-greedy replay {expected_map}",
                    )
                verification_level = "POLICY_B_REPLAY_VERIFIED"
            elif proposal.algorithm == "C":
                if alpha_f is None:
                    raise VerificationError("MISSING_ALPHA", "Algorithm C requires finite alpha in [0, 1]")
                verification_level = self._verify_algorithm_c(
                    snapshot=snapshot,
                    proposal=proposal,
                    proposal_pair_map=proposal_pair_map,
                    demand_approved_utc=demand_approved_utc,
                    lots_for_line=lots_for_line,
                    config=config or {},
                    alpha=alpha_f,
                    compatible_pairs=compatible_pairs,
                    unmatched_line_count=unmatched_line_count,
                    strict=strict,
                )
        elif policy_version is not None and not proposal.lines and compatible_pairs > 0:
            raise VerificationError(
                "POLICY_WORK_CONSERVING_VIOLATION",
                f"Empty proposal rejected under policy_version={policy_version!r} because "
                f"{compatible_pairs} compatible supply-demand pair(s) exist",
            )

        metrics = compute_independent_metrics(
            snapshot,
            proposal,
            compatible_pairs=compatible_pairs,
            unmatched_line_count=unmatched_line_count,
            alpha=alpha_f,
            verification_level=verification_level,
        )
        self._check_metrics_tampering(proposal.metrics, metrics, strict=strict, algorithm=proposal.algorithm)
        return metrics

    @staticmethod
    def _validate_c_solver_metadata(config: Mapping[str, Any], recomputed: IndependentMetrics) -> None:
        """Strictly validate Algorithm C solver metadata (both nested object and G5 flat format)."""
        assert recomputed.J is not None
        solver_field = config.get("solver")

        if isinstance(solver_field, Mapping):
            solver_name = solver_field.get("name")
            solver_ver = solver_field.get("version")
            solver_status = solver_field.get("status")
            bound = solver_field.get("bound")
            gap = solver_field.get("gap")
            tie_stages_optimal = solver_field.get("tie_stages_optimal")
            stage_trace = solver_field.get("stage_trace")
        elif isinstance(solver_field, str):
            solver_name = solver_field
            solver_ver = config.get("solver_version")
            solver_status = config.get("solver_status")
            bound = config.get("objective_bound")
            gap = config.get("mip_gap")
            stage_trace = config.get("stage_trace")
            solve_stages = config.get("solve_stages")

            if "tie_policy" in config and config["tie_policy"] != "J,G,FIFO_LINE,PAIR_LEX":
                raise VerificationError(
                    "INVALID_TIE_POLICY",
                    f"Unsupported C tie_policy={config['tie_policy']!r}",
                )
            if "primary_objective" in config:
                po = config["primary_objective"]
                if isinstance(po, bool) or not isinstance(po, (int, float)) or not math.isfinite(float(po)):
                    raise VerificationError("INVALID_SOLVER_METADATA", "primary_objective must be finite")
                if abs(float(po) - recomputed.J) > BOUND_TOL:
                    raise VerificationError("SOLVER_BOUND_MISMATCH", f"primary_objective={po} != J={recomputed.J}")
            if "secondary_objective" in config:
                so = config["secondary_objective"]
                if isinstance(so, bool) or not isinstance(so, (int, float)) or not math.isfinite(float(so)):
                    raise VerificationError("INVALID_SOLVER_METADATA", "secondary_objective must be finite")
                if abs(float(so) - recomputed.G) > BOUND_TOL:
                    raise VerificationError("SOLVER_BOUND_MISMATCH", f"secondary_objective={so} != G={recomputed.G}")

            if not isinstance(stage_trace, list) or len(stage_trace) < 2:
                raise VerificationError(
                    "MISSING_SOLVER_METADATA",
                    "G5 flat C metadata requires stage_trace with at least J and G stages",
                )
            if solve_stages is not None and (type(solve_stages) is not int or solve_stages != len(stage_trace)):
                raise VerificationError(
                    "INVALID_SOLVER_METADATA",
                    f"solve_stages={solve_stages!r} != len(stage_trace)={len(stage_trace)}",
                )
            for idx, st in enumerate(stage_trace):
                if not isinstance(st, Mapping):
                    raise VerificationError("INVALID_SOLVER_METADATA", f"stage_trace[{idx}] must be an object")
                st_bound = st.get("bound")
                st_val = st.get("value")
                st_gap = st.get("gap")
                for fname, fval in (("bound", st_bound), ("value", st_val), ("gap", st_gap)):
                    if isinstance(fval, bool) or not isinstance(fval, (int, float)) or not math.isfinite(float(fval)):
                        raise VerificationError(
                            "INVALID_SOLVER_METADATA",
                            f"stage_trace[{idx}].{fname} must be a finite number",
                        )
                if float(st_gap) < 0.0 or float(st_gap) > METRIC_TOL:
                    raise VerificationError(
                        "TIE_STAGE_NOT_OPTIMAL",
                        f"stage_trace[{idx}] ({st.get('stage')}) gap {st_gap} exceeds tolerance {METRIC_TOL}",
                    )
                st_name = st.get("stage")
                stage_tol = BOUND_TOL if st_name in ("J", "G") else max(1e-5, 1e-5 * abs(float(st_val)))
                if abs(float(st_bound) - float(st_val)) > stage_tol:
                    raise VerificationError(
                        "TIE_STAGE_NOT_OPTIMAL",
                        f"stage_trace[{idx}] ({st_name}) bound {st_bound} != value {st_val}",
                    )

            if stage_trace[0].get("stage") != "J" or abs(float(stage_trace[0]["value"]) - recomputed.J) > BOUND_TOL:
                raise VerificationError("SOLVER_BOUND_MISMATCH", "stage_trace[0] must be optimal stage 'J'")
            if stage_trace[1].get("stage") != "G" or abs(float(stage_trace[1]["value"]) - recomputed.G) > BOUND_TOL:
                raise VerificationError("SOLVER_BOUND_MISMATCH", "stage_trace[1] must be optimal stage 'G'")
            tie_stages_optimal = True
        else:
            raise VerificationError("MISSING_SOLVER_METADATA", "Algorithm C requires solver metadata")

        if not isinstance(solver_name, str) or solver_name.strip().lower() not in TRUSTED_SOLVER_NAMES:
            raise VerificationError("UNTRUSTED_SOLVER", f"Untrusted or missing C solver name: {solver_name!r}")
        if not isinstance(solver_ver, str) or not solver_ver.strip():
            raise VerificationError("MISSING_SOLVER_METADATA", "Solver version is required")
        if solver_status != "OPTIMAL":
            raise VerificationError(
                "SOLVER_NOT_OPTIMAL",
                f"Algorithm C solver status must be 'OPTIMAL', got {solver_status!r}",
            )
        if tie_stages_optimal is not True:
            raise VerificationError(
                "TIE_STAGE_NOT_OPTIMAL",
                "Algorithm C requires tie_stages_optimal=True for operational approval",
            )
        if isinstance(bound, bool) or not isinstance(bound, (int, float)) or not math.isfinite(float(bound)):
            raise VerificationError("MISSING_SOLVER_BOUND", "Solver bound must be a finite number")
        if isinstance(gap, bool) or not isinstance(gap, (int, float)) or not math.isfinite(float(gap)):
            raise VerificationError("MISSING_SOLVER_GAP", "Solver gap must be a finite number")
        if float(gap) < 0.0 or float(gap) > METRIC_TOL:
            raise VerificationError("SOLVER_GAP_EXCEEDED", f"Solver gap {gap} exceeds tolerance {METRIC_TOL}")
        if abs(float(bound) - recomputed.J) > BOUND_TOL:
            raise VerificationError(
                "SOLVER_BOUND_MISMATCH",
                f"Solver bound {bound} contradicts recomputed J={recomputed.J}",
            )
        if isinstance(solver_field, Mapping) and stage_trace is not None:
            if not isinstance(stage_trace, list) or not stage_trace:
                raise VerificationError("INVALID_SOLVER_METADATA", "Nested solver.stage_trace must be non-empty list")

    def _verify_algorithm_c(
        self,
        *,
        snapshot: Snapshot,
        proposal: Proposal,
        proposal_pair_map: dict[tuple[int, int], int],
        demand_approved_utc: Mapping[int, datetime],
        lots_for_line: Mapping[int, list[int]],
        config: Mapping[str, Any],
        alpha: float,
        compatible_pairs: int,
        unmatched_line_count: int,
        strict: bool,
    ) -> str:
        temp_metrics = compute_independent_metrics(
            snapshot,
            proposal,
            compatible_pairs=compatible_pairs,
            unmatched_line_count=unmatched_line_count,
            alpha=alpha,
        )
        assert temp_metrics.J is not None

        if strict:
            self._validate_c_solver_metadata(config, temp_metrics)

        oracle = _enumerate_c_small_oracle(
            snapshot,
            demand_approved_utc,
            lots_for_line,
            alpha,
            max_states=self.oracle_max_states,
        )
        if oracle is not None:
            best_J, best_G, optimal_map = oracle
            if temp_metrics.J < best_J - METRIC_TOL:
                raise VerificationError(
                    "POLICY_C_SUBOPTIMAL",
                    f"Proposal J={temp_metrics.J:.8f} is suboptimal vs exact oracle J={best_J:.8f}",
                )
            if temp_metrics.G < best_G - METRIC_TOL:
                raise VerificationError(
                    "POLICY_C_TIE_MISMATCH",
                    f"Proposal G={temp_metrics.G:.8f} fails tie-break vs exact oracle G={best_G:.8f}",
                )
            if proposal_pair_map != optimal_map:
                raise VerificationError(
                    "POLICY_C_TIE_MISMATCH",
                    f"Proposal {proposal_pair_map} fails exact lexicographic tie-break vs oracle {optimal_map}",
                )
            return "ORACLE_PROVEN_OPTIMAL"

        return "FEASIBILITY_METRICS_AND_TRUSTED_SOLVER_EVIDENCE"

    @staticmethod
    def _check_metrics_tampering(
        reported: Mapping[str, float],
        actual: IndependentMetrics,
        *,
        strict: bool,
        algorithm: str,
    ) -> None:
        """Reject missing required metrics (in strict mode) or tampered values."""
        expected_map = actual.to_reported_dict()

        if strict:
            required_keys = list(REQUIRED_METRICS_COMMON)
            if algorithm == "C":
                required_keys.append("J")
            for req_key in required_keys:
                if req_key not in reported:
                    raise VerificationError("MISSING_REQUIRED_METRIC", f"Missing required metric {req_key!r}")

        for key, expected_val in expected_map.items():
            if key in reported and abs(float(reported[key]) - expected_val) > METRIC_TOL:
                raise VerificationError(
                    "TAMPERED_METRICS",
                    f"Reported {key}={reported[key]} != actual {expected_val}",
                )

        for key in ("total_allocated", "allocated_quantity"):
            if key in reported and abs(float(reported[key]) - actual.total_allocated) > 1e-6:
                raise VerificationError(
                    "TAMPERED_METRICS",
                    f"Reported {key}={reported[key]} != actual {actual.total_allocated}",
                )
        if "unmet_demand" in reported and abs(float(reported["unmet_demand"]) - actual.unmet_demand) > 1e-6:
            raise VerificationError(
                "TAMPERED_METRICS",
                f"Reported unmet_demand={reported['unmet_demand']} != actual {actual.unmet_demand}",
            )
        if "utilization" in reported and abs(float(reported["utilization"]) - actual.utilization) > 1e-6:
            raise VerificationError(
                "TAMPERED_METRICS",
                f"Reported utilization={reported['utilization']} != actual {actual.utilization}",
            )
        if "fulfillment_rate" in reported and abs(float(reported["fulfillment_rate"]) - actual.fulfillment_rate) > 1e-6:
            raise VerificationError(
                "TAMPERED_METRICS",
                f"Reported fulfillment_rate={reported['fulfillment_rate']} != actual {actual.fulfillment_rate}",
            )