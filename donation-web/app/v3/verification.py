"""Independent V3 allocation proposal verifier (G6-04).

Pure deterministic checker: never writes to SQLite and never invokes the
allocation engine to validate itself. Conforms to ``app.v3.ports.Verifier``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping

from app.v3.catalog import BY_ID, validate_attributes
from app.v3.contracts import AllocationLine, Demand, Proposal, Snapshot, Supply

VN_TZ = timezone(timedelta(hours=7))
CONDITION_RANK: dict[str, int] = {"USABLE": 1, "GOOD": 2}
PERISHABLE_CATEGORIES = frozenset({"PACKAGED_FOOD", "BEVERAGE"})


class VerificationError(ValueError):
    """Raised when a snapshot/proposal violates any V3 hard invariant."""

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


def parse_vn_date(iso_timestamp: str) -> date:
    """Convert a UTC ISO-8601 timestamp (e.g. Snapshot.as_of) to VN local date."""
    if not isinstance(iso_timestamp, str) or not iso_timestamp.strip():
        raise VerificationError("INVALID_AS_OF", "Snapshot.as_of must be an ISO-8601 UTC timestamp")
    normalized = iso_timestamp.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise VerificationError("INVALID_AS_OF", f"Invalid Snapshot.as_of: {iso_timestamp}") from exc
    if dt.tzinfo is None:
        raise VerificationError("INVALID_AS_OF", "Snapshot.as_of must include timezone offset or 'Z'")
    return dt.astimezone(VN_TZ).date()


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


def check_supply_safety(
    supply: Supply,
    as_of_vn_date: date,
    *,
    min_expiry_days: int = 0,
) -> None:
    """Verify catalog validity and hard safety predicates for a supply lot."""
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

    if item["category"] in PERISHABLE_CATEGORIES:
        if supply.condition != "GOOD":
            raise VerificationError(
                "PERISHABLE_NOT_GOOD",
                f"Perishable lot {supply.lot_id} must have condition='GOOD'",
            )
        expiry = parse_iso_date(supply.expiry_date)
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


def check_pair_compatibility(
    supply: Supply,
    demand: Demand,
    as_of_vn_date: date,
    *,
    min_expiry_days: int = 0,
    attribute_operators: Mapping[str, str] | None = None,
) -> None:
    """Hard compatibility gate between one Supply lot and one Demand line."""
    check_supply_safety(supply, as_of_vn_date, min_expiry_days=min_expiry_days)

    try:
        validate_attributes(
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

    ops = attribute_operators or {}
    for key, required_value in demand.requirements.items():
        if key not in supply.attributes or supply.attributes[key] is None:
            raise VerificationError(
                "UNKNOWN_REQUIRED_ATTR",
                f"Lot {supply.lot_id} has unknown/missing attribute {key!r} required by request line {demand.request_line_id}",
            )
        actual_value = supply.attributes[key]
        op = ops.get(key, "eq")
        if op == "eq":
            matched = actual_value == required_value
        elif op == "gte" and isinstance(actual_value, int) and isinstance(required_value, int):
            matched = actual_value >= required_value
        elif op == "lte" and isinstance(actual_value, int) and isinstance(required_value, int):
            matched = actual_value <= required_value
        else:
            raise VerificationError("UNSUPPORTED_OPERATOR", f"Unsupported operator {op!r} for {key!r}")

        if not matched:
            raise VerificationError(
                "ATTRIBUTE_MISMATCH",
                f"Lot {supply.lot_id} attribute {key!r}={actual_value!r} does not satisfy {op} {required_value!r}",
            )


def count_compatible_pairs(
    snapshot: Snapshot,
    as_of_vn_date: date,
    *,
    min_expiry_days: int = 0,
    attribute_operators: Mapping[str, str] | None = None,
) -> int:
    """Count feasible (supply, demand) pairs in snapshot."""
    count = 0
    for supply in snapshot.items:
        if supply.quantity <= 0:
            continue
        for demand in snapshot.requests:
            if demand.quantity <= 0:
                continue
            try:
                check_pair_compatibility(
                    supply,
                    demand,
                    as_of_vn_date,
                    min_expiry_days=min_expiry_days,
                    attribute_operators=attribute_operators,
                )
                count += 1
            except VerificationError:
                continue
    return count


def compute_independent_metrics(
    snapshot: Snapshot,
    proposal: Proposal,
    *,
    compatible_pairs: int = 0,
) -> IndependentMetrics:
    """Compute core feasibility/fulfillment metrics independently of engine output."""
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
    return IndependentMetrics(
        total_supply=total_supply,
        total_demand=total_demand,
        total_allocated=total_allocated,
        fulfilled_demand_lines=fulfilled_lines,
        unmet_demand=unmet_demand,
        utilization=utilization,
        fulfillment_rate=fulfillment_rate,
        compatible_pairs=compatible_pairs,
    )


class AllocationVerifier:
    """Concrete V3 implementation of ``app.v3.ports.Verifier``."""

    def __init__(
        self,
        *,
        min_expiry_days: int = 0,
        attribute_operators: Mapping[str, str] | None = None,
    ) -> None:
        if min_expiry_days < 0:
            raise ValueError("min_expiry_days must be >= 0")
        self.min_expiry_days = min_expiry_days
        self.attribute_operators = dict(attribute_operators or {})

    def verify(self, snapshot: Snapshot, proposal: Proposal) -> None:
        """Protocol-compliant entry point: verifies feasibility and raises on violation."""
        self.verify_with_config(snapshot, proposal, config=None)

    def verify_with_config(
        self,
        snapshot: Snapshot,
        proposal: Proposal,
        config: Mapping[str, Any] | None = None,
    ) -> IndependentMetrics:
        """Full independent verification including run config, policy checks, and metric sanity."""
        as_of_vn_date = parse_vn_date(snapshot.as_of)

        effective_min_expiry = self.min_expiry_days
        effective_ops = dict(self.attribute_operators)
        policy_version: str | None = None

        if config is not None:
            if not isinstance(config, Mapping):
                raise VerificationError("INVALID_CONFIG", "Run config must be a JSON object")
            cfg_algo = config.get("algorithm")
            if cfg_algo is not None and cfg_algo != proposal.algorithm:
                raise VerificationError(
                    "ALGORITHM_MISMATCH",
                    f"Proposal algorithm {proposal.algorithm!r} != config algorithm {cfg_algo!r}",
                )
            if "alpha" in config and config["alpha"] is not None:
                alpha = config["alpha"]
                if isinstance(alpha, bool) or not isinstance(alpha, (int, float)):
                    raise VerificationError("INVALID_ALPHA", f"Config alpha must be numeric: {alpha!r}")
                alpha_f = float(alpha)
                if not math.isfinite(alpha_f) or not (0.0 <= alpha_f <= 1.0):
                    raise VerificationError("INVALID_ALPHA", f"Config alpha out of [0, 1]: {alpha!r}")
            if "min_expiry_days" in config and config["min_expiry_days"] is not None:
                cfg_expiry = config["min_expiry_days"]
                if type(cfg_expiry) is not int or cfg_expiry < 0:
                    raise VerificationError("INVALID_CONFIG", f"Invalid min_expiry_days: {cfg_expiry!r}")
                effective_min_expiry = max(effective_min_expiry, cfg_expiry)
            if "policy_version" in config and config["policy_version"] is not None:
                pv = config["policy_version"]
                if not isinstance(pv, str) or not pv.strip():
                    raise VerificationError("INVALID_CONFIG", "policy_version must be a non-empty string")
                policy_version = pv.strip()
            if "attribute_operators" in config and config["attribute_operators"] is not None:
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

        supply_by_id: dict[int, Supply] = {}
        for s in snapshot.items:
            if s.lot_id in supply_by_id:
                raise VerificationError("DUPLICATE_LOT_ID", f"Duplicate lot_id in snapshot: {s.lot_id}")
            if s.item_type_id not in BY_ID:
                raise VerificationError("UNKNOWN_ITEM_TYPE", f"Unknown item_type_id: {s.item_type_id}")
            supply_by_id[s.lot_id] = s

        demand_by_id: dict[int, Demand] = {}
        for d in snapshot.requests:
            if d.request_line_id in demand_by_id:
                raise VerificationError(
                    "DUPLICATE_REQUEST_LINE_ID",
                    f"Duplicate request_line_id in snapshot: {d.request_line_id}",
                )
            if d.item_type_id not in BY_ID:
                raise VerificationError("UNKNOWN_ITEM_TYPE", f"Unknown item_type_id: {d.item_type_id}")
            demand_by_id[d.request_line_id] = d

        seen_pairs: set[tuple[int, int]] = set()
        used_supply: dict[int, int] = {}
        used_demand: dict[int, int] = {}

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

        compatible_pairs = count_compatible_pairs(
            snapshot,
            as_of_vn_date,
            min_expiry_days=effective_min_expiry,
            attribute_operators=effective_ops,
        )

        # Policy work-conserving check when policy_version is explicitly configured:
        # An empty proposal is valid if and only if no compatible supply-demand pair exists.
        if policy_version is not None and not proposal.lines and compatible_pairs > 0:
            raise VerificationError(
                "POLICY_WORK_CONSERVING_VIOLATION",
                f"Empty proposal rejected under policy_version={policy_version!r} because "
                f"{compatible_pairs} compatible supply-demand pair(s) exist",
            )

        metrics = compute_independent_metrics(snapshot, proposal, compatible_pairs=compatible_pairs)
        self._check_metrics_tampering(proposal.metrics, metrics)
        return metrics

    @staticmethod
    def _check_metrics_tampering(reported: Mapping[str, float], actual: IndependentMetrics) -> None:
        """Reject proposals whose reported core metrics contradict actual lines."""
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