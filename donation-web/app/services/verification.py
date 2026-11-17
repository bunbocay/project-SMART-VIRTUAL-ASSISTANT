"""Independent verification boundary for TV4 allocation runs (BR06-BR10)."""
from collections import defaultdict
from datetime import date, datetime

from app.common.contracts import (
    AllocationInput,
    AllocationLineOut,
    AllocationOutput,
    DemandLine,
)
from app.services.compatibility import is_compatible


class AllocationVerificationError(ValueError):
    """Raised when an allocation input snapshot or output proposal violates V2 invariants."""


def _parse_accepted_at(accepted_at_str: str) -> datetime:
    """Parse SQLite UTC timestamp independently for FCFS priority verification."""
    fmt = "%Y-%m-%d %H:%M:%S"
    if "." in accepted_at_str:
        fmt += ".%f"
    try:
        return datetime.strptime(accepted_at_str, fmt)
    except ValueError as exc:
        raise AllocationVerificationError(
            f"Invalid accepted_at timestamp in snapshot: {accepted_at_str!r}"
        ) from exc


def _fifo_rank(req: DemandLine) -> tuple[datetime, int, int, int]:
    """Return deterministic FCFS priority tuple (accepted_at, request_id, line_order, request_line_id)."""
    return (
        _parse_accepted_at(req.accepted_at),
        req.request_id,
        req.line_order,
        req.request_line_id,
    )


def verify_allocation(
    data: AllocationInput, result: AllocationOutput, *, as_of: date
) -> None:
    """Validate input snapshot integrity, output constraints, and FCFS priority independently.

    Raises AllocationVerificationError (a subclass of ValueError) if any constraint fails.
    Returns None when valid.
    """
    if not isinstance(data, AllocationInput):
        raise AllocationVerificationError("data must be an AllocationInput instance")
    if not isinstance(result, AllocationOutput):
        raise AllocationVerificationError("result must be an AllocationOutput instance")
    if not isinstance(as_of, date) or isinstance(as_of, bool):
        raise AllocationVerificationError("as_of must be a valid datetime.date")

    item_map = {}
    for item in data.items:
        if item.item_id in item_map:
            raise AllocationVerificationError(
                f"Duplicate item_id in snapshot: {item.item_id}"
            )
        item_map[item.item_id] = item

    request_map = {}
    request_ranks = {}
    for req in data.requests:
        if req.request_line_id in request_map:
            raise AllocationVerificationError(
                f"Duplicate request_line_id in snapshot: {req.request_line_id}"
            )
        request_map[req.request_line_id] = req
        request_ranks[req.request_line_id] = _fifo_rank(req)

    seen_pairs: set[tuple[int, int]] = set()
    allocated_by_item: dict[int, int] = defaultdict(int)
    allocated_by_request: dict[int, int] = defaultdict(int)
    allocations_for_item: dict[int, list[tuple[int, int]]] = defaultdict(list)

    prev_line_order_key: tuple[tuple[datetime, int, int, int], int] | None = None

    for line in result.lines:
        if not isinstance(line, AllocationLineOut):
            raise AllocationVerificationError(
                "Each line in result.lines must be an AllocationLineOut instance"
            )
        if (
            isinstance(line.allocated_quantity, bool)
            or not isinstance(line.allocated_quantity, int)
            or line.allocated_quantity <= 0
        ):
            raise AllocationVerificationError(
                f"allocated_quantity must be a positive integer, got {line.allocated_quantity!r}"
            )

        if line.item_id not in item_map:
            raise AllocationVerificationError(
                f"Unknown item_id in allocation output: {line.item_id}"
            )
        if line.request_line_id not in request_map:
            raise AllocationVerificationError(
                f"Unknown request_line_id in allocation output: {line.request_line_id}"
            )

        pair = (line.item_id, line.request_line_id)
        if pair in seen_pairs:
            raise AllocationVerificationError(
                f"Duplicate allocation pair (item_id={line.item_id}, request_line_id={line.request_line_id})"
            )
        seen_pairs.add(pair)

        item = item_map[line.item_id]
        req = request_map[line.request_line_id]

        if not is_compatible(item, req, as_of=as_of):
            raise AllocationVerificationError(
                f"Incompatible allocation between item_id={line.item_id} and request_line_id={line.request_line_id}"
            )

        allocated_by_item[line.item_id] += line.allocated_quantity
        if allocated_by_item[line.item_id] > item.quantity:
            raise AllocationVerificationError(
                f"Oversupply on item_id={line.item_id}: allocated {allocated_by_item[line.item_id]} > stock {item.quantity}"
            )

        allocated_by_request[line.request_line_id] += line.allocated_quantity
        if allocated_by_request[line.request_line_id] > req.quantity:
            raise AllocationVerificationError(
                f"Over-demand on request_line_id={line.request_line_id}: allocated {allocated_by_request[line.request_line_id]} > demand {req.quantity}"
            )

        current_order_key = (request_ranks[line.request_line_id], line.item_id)
        if prev_line_order_key is not None and current_order_key < prev_line_order_key:
            raise AllocationVerificationError(
                "Output lines are not ordered by FCFS request priority and ascending item_id"
            )
        prev_line_order_key = current_order_key
        allocations_for_item[line.item_id].append(
            (line.request_line_id, line.allocated_quantity)
        )

    # Check FCFS Priority & Lot Order Invariants (BR07):
    for req in data.requests:
        rem_demand = req.quantity - allocated_by_request[req.request_line_id]
        req_rank = request_ranks[req.request_line_id]

        for item in data.items:
            if not is_compatible(item, req, as_of=as_of):
                continue

            rem_stock = item.quantity - allocated_by_item[item.item_id]

            # 1. Maximal fulfillment invariant: cannot leave demand unmet while compatible stock remains
            if rem_demand > 0 and rem_stock > 0:
                raise AllocationVerificationError(
                    f"Unfulfilled demand on request_line_id={req.request_line_id} while compatible item_id={item.item_id} still has {rem_stock} remaining stock"
                )

            # 2. FCFS request priority invariant: if an earlier request still has unmet demand,
            # no later request may take stock from a lot compatible with the earlier request.
            if rem_demand > 0:
                for other_req_id, qty in allocations_for_item[item.item_id]:
                    if qty > 0 and request_ranks[other_req_id] > req_rank:
                        raise AllocationVerificationError(
                            f"FCFS priority violation: later request_line_id={other_req_id} received stock from item_id={item.item_id} ahead of unmet earlier request_line_id={req.request_line_id}"
                        )

            # 3. Ascending item_id priority invariant: if request used a higher item_id while
            # an earlier compatible item_id had remaining stock or was given to a later request.
            for used_item_id, used_req_id in seen_pairs:
                if used_req_id == req.request_line_id and used_item_id > item.item_id:
                    if rem_stock > 0:
                        raise AllocationVerificationError(
                            f"Lot order violation: request_line_id={req.request_line_id} used item_id={used_item_id} while lower compatible item_id={item.item_id} still has remaining stock"
                        )
                    for other_req_id, qty in allocations_for_item[item.item_id]:
                        if qty > 0 and request_ranks[other_req_id] > req_rank:
                            raise AllocationVerificationError(
                                f"Lot order violation: lower compatible item_id={item.item_id} was allocated to later request_line_id={other_req_id} instead of earlier request_line_id={req.request_line_id}"
                            )