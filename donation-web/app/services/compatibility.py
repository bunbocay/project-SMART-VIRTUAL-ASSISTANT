"""Check whether a virtual inventory lot can satisfy one request line."""
from datetime import date

from app.common.contracts import (
    DemandLine,
    InventoryLot,
    is_allocatable_lot,
    normalize_name,
)


def is_compatible(
    item: InventoryLot, request: DemandLine, *, as_of: date
) -> bool:
    """Return compatibility under V2 BR05-BR06 for a fixed run date."""
    if not is_allocatable_lot(item, as_of=as_of):
        return False

    if item.category != request.category:
        return False

    if normalize_name(item.name) != normalize_name(request.name):
        return False

    # GOOD meets either minimum; USABLE meets only USABLE.
    if request.min_condition == "GOOD":
        return item.condition == "GOOD"

    return request.min_condition == "USABLE" and item.condition in ("GOOD", "USABLE")