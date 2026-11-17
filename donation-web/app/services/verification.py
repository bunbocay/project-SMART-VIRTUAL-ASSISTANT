"""Independent verification boundary for TV4 allocation runs (BR06-BR10)."""
from collections import defaultdict
from datetime import date

from app.common.contracts import (
    AllocationInput,
    AllocationLineOut,
    AllocationOutput,
)
from app.services.compatibility import is_compatible


class AllocationVerificationError(ValueError):
    """Raised when an allocation input snapshot or output proposal violates V2 invariants."""


def verify_allocation(
    data: AllocationInput, result: AllocationOutput, *, as_of: date
) -> None:
    """Validate input snapshot integrity and output allocation constraints independently.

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
    for req in data.requests:
        if req.request_line_id in request_map:
            raise AllocationVerificationError(
                f"Duplicate request_line_id in snapshot: {req.request_line_id}"
            )
        request_map[req.request_line_id] = req

    seen_pairs: set[tuple[int, int]] = set()
    allocated_by_item: dict[int, int] = defaultdict(int)
    allocated_by_request: dict[int, int] = defaultdict(int)

    for line in result.lines:
        if not isinstance(line, AllocationLineOut):
            raise AllocationVerificationError(
                "Each line in result.lines must be an AllocationLineOut instance"
            )
        if isinstance(line.allocated_quantity, bool) or not isinstance(
            line.allocated_quantity, int
        ) or line.allocated_quantity <= 0:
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