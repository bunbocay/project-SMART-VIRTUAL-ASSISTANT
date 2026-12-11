"""Deterministic FCFS allocation for the V2 virtual inventory (BR07–BR08)."""
from datetime import date, datetime

from app.common.contracts import (
    AllocationInput,
    AllocationLineOut,
    AllocationOutput,
    DemandLine,
)
from app.services.compatibility import is_compatible


def _fifo_key(request: DemandLine) -> tuple[datetime, int, int, int]:
    # SQLite stores UTC timestamps; also accept the contract's seconds-only form.
    # Parsing makes 10:00:00 and 10:00:00.000 equal for tie-breaking.
    fmt = "%Y-%m-%d %H:%M:%S"
    if "." in request.accepted_at:
        fmt += ".%f"
    accepted_at = datetime.strptime(request.accepted_at, fmt)
    return accepted_at, request.request_id, request.line_order, request.request_line_id


def allocate_fcfs(data: AllocationInput, *, as_of: date) -> AllocationOutput:
    """Propose allocations without modifying input, database or existing runs."""
    # Duplicate IDs cannot represent a valid DB snapshot. Fail before allocating.
    remaining_stock = {item.item_id: item.quantity for item in data.items}
    if len(remaining_stock) != len(data.items):
        raise ValueError("Duplicate item_id in allocation input")
    if len({r.request_line_id for r in data.requests}) != len(data.requests):
        raise ValueError("Duplicate request_line_id in allocation input")

    items = sorted(data.items, key=lambda item: item.item_id)
    requests = sorted(data.requests, key=_fifo_key)
    result: list[AllocationLineOut] = []

    for request in requests:
        remaining_demand = request.quantity
        for item in items:
            if remaining_demand == 0:
                break
            available = remaining_stock[item.item_id]
            if available == 0 or not is_compatible(item, request, as_of=as_of):
                continue

            quantity = min(remaining_demand, available)
            result.append(AllocationLineOut(
                item_id=item.item_id,
                request_line_id=request.request_line_id,
                allocated_quantity=quantity,
            ))
            remaining_stock[item.item_id] -= quantity
            remaining_demand -= quantity

    return AllocationOutput(lines=result)
