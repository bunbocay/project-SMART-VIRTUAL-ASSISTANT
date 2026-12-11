"""Unit tests for TV4 independent verifier (V01-V17, including FCFS priority checks)."""
from datetime import date
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.common.contracts import (
    AllocationInput,
    AllocationLineOut,
    AllocationOutput,
    DemandLine,
    InventoryLot,
)
from app.services.allocation_engine import allocate_fcfs
from app.services.verification import AllocationVerificationError, verify_allocation

AS_OF = date(2026, 11, 17)


def _sample_snapshot() -> AllocationInput:
    return AllocationInput(
        items=[
            InventoryLot(
                item_id=1,
                name="Balo",
                category="SCHOOL_SUPPLIES",
                quantity=5,
                condition="GOOD",
                status="AVAILABLE",
                is_active=1,
                expiry_date=None,
            ),
            InventoryLot(
                item_id=2,
                name="Balo",
                category="SCHOOL_SUPPLIES",
                quantity=4,
                condition="USABLE",
                status="AVAILABLE",
                is_active=1,
                expiry_date=None,
            ),
            InventoryLot(
                item_id=3,
                name="Mì gói",
                category="PACKAGED_FOOD",
                quantity=10,
                condition="GOOD",
                status="BLOCKED",
                is_active=1,
                expiry_date="2026-11-15",
            ),
        ],
        requests=[
            DemandLine(
                request_id=1,
                request_line_id=1,
                line_order=1,
                accepted_at="2026-11-16 10:00:00.000",
                name="Balo",
                category="SCHOOL_SUPPLIES",
                quantity=6,
                min_condition="USABLE",
            ),
            DemandLine(
                request_id=2,
                request_line_id=2,
                line_order=1,
                accepted_at="2026-11-16 10:01:00.000",
                name="Balo",
                category="SCHOOL_SUPPLIES",
                quantity=5,
                min_condition="GOOD",
            ),
            DemandLine(
                request_id=2,
                request_line_id=3,
                line_order=2,
                accepted_at="2026-11-16 10:01:00.000",
                name="Mì gói",
                category="PACKAGED_FOOD",
                quantity=2,
                min_condition="USABLE",
            ),
        ],
    )


def test_v01_empty_allocation_output_passes_when_no_compatible_supply():
    data = AllocationInput(
        items=[
            InventoryLot(
                item_id=3,
                name="Mì gói",
                category="PACKAGED_FOOD",
                quantity=10,
                condition="GOOD",
                status="BLOCKED",
                is_active=1,
                expiry_date="2026-11-15",
            )
        ],
        requests=[
            DemandLine(
                request_id=2,
                request_line_id=3,
                line_order=2,
                accepted_at="2026-11-16 10:01:00.000",
                name="Mì gói",
                category="PACKAGED_FOOD",
                quantity=2,
                min_condition="USABLE",
            )
        ],
    )
    result = AllocationOutput(lines=[])
    assert verify_allocation(data, result, as_of=AS_OF) is None


def test_v02_duplicate_pair_rejected():
    data = _sample_snapshot()
    result = AllocationOutput(
        lines=[
            AllocationLineOut(item_id=1, request_line_id=1, allocated_quantity=2),
            AllocationLineOut(item_id=1, request_line_id=1, allocated_quantity=1),
        ]
    )
    with pytest.raises(AllocationVerificationError, match="Duplicate allocation pair"):
        verify_allocation(data, result, as_of=AS_OF)


@pytest.mark.parametrize("bad_qty", [0, -1, 1.5, True])
def test_v03_non_positive_or_non_int_quantity_rejected(bad_qty):
    with pytest.raises(ValidationError):
        AllocationLineOut(item_id=1, request_line_id=1, allocated_quantity=bad_qty)

    data = _sample_snapshot()
    line = AllocationLineOut.model_construct(
        item_id=1, request_line_id=1, allocated_quantity=bad_qty
    )
    result = AllocationOutput.model_construct(lines=[line])
    with pytest.raises(AllocationVerificationError, match="positive integer"):
        verify_allocation(data, result, as_of=AS_OF)


def test_v04_unknown_item_id_rejected():
    data = _sample_snapshot()
    result = AllocationOutput(
        lines=[AllocationLineOut(item_id=999, request_line_id=1, allocated_quantity=1)]
    )
    with pytest.raises(AllocationVerificationError, match="Unknown item_id"):
        verify_allocation(data, result, as_of=AS_OF)


def test_v05_unknown_request_line_id_rejected():
    data = _sample_snapshot()
    result = AllocationOutput(
        lines=[AllocationLineOut(item_id=1, request_line_id=999, allocated_quantity=1)]
    )
    with pytest.raises(AllocationVerificationError, match="Unknown request_line_id"):
        verify_allocation(data, result, as_of=AS_OF)


def test_v06_oversupply_across_multiple_lines_rejected():
    data = _sample_snapshot()
    result = AllocationOutput(
        lines=[
            AllocationLineOut(item_id=1, request_line_id=1, allocated_quantity=3),
            AllocationLineOut(item_id=1, request_line_id=2, allocated_quantity=3),
        ]
    )
    with pytest.raises(AllocationVerificationError, match="Oversupply"):
        verify_allocation(data, result, as_of=AS_OF)


def test_v07_over_demand_across_multiple_lots_rejected():
    data = _sample_snapshot()
    result = AllocationOutput(
        lines=[
            AllocationLineOut(item_id=1, request_line_id=1, allocated_quantity=4),
            AllocationLineOut(item_id=2, request_line_id=1, allocated_quantity=3),
        ]
    )
    with pytest.raises(AllocationVerificationError, match="Over-demand"):
        verify_allocation(data, result, as_of=AS_OF)


def test_v08_incompatible_category_or_name_rejected():
    data = AllocationInput(
        items=[
            InventoryLot(
                item_id=1,
                name="Áo khoác",
                category="CLOTHING",
                quantity=5,
                condition="GOOD",
                status="AVAILABLE",
                is_active=1,
            ),
            InventoryLot(
                item_id=2,
                name="Vở",
                category="SCHOOL_SUPPLIES",
                quantity=5,
                condition="GOOD",
                status="AVAILABLE",
                is_active=1,
            ),
        ],
        requests=[
            DemandLine(
                request_id=1,
                request_line_id=1,
                line_order=1,
                accepted_at="2026-11-16 10:00:00",
                name="Balo",
                category="SCHOOL_SUPPLIES",
                quantity=2,
                min_condition="USABLE",
            )
        ],
    )
    for bad_item_id in (1, 2):
        res = AllocationOutput(
            lines=[
                AllocationLineOut(
                    item_id=bad_item_id, request_line_id=1, allocated_quantity=1
                )
            ]
        )
        with pytest.raises(AllocationVerificationError, match="Incompatible"):
            verify_allocation(data, res, as_of=AS_OF)


def test_v09_good_request_using_usable_lot_rejected():
    data = _sample_snapshot()
    result = AllocationOutput(
        lines=[AllocationLineOut(item_id=2, request_line_id=2, allocated_quantity=1)]
    )
    with pytest.raises(AllocationVerificationError, match="Incompatible"):
        verify_allocation(data, result, as_of=AS_OF)


@pytest.mark.parametrize(
    "lot_changes",
    [
        {"status": "BLOCKED"},
        {"is_active": 0},
        {"condition": "NEEDS_REVIEW"},
        {"condition": "UNUSABLE"},
    ],
)
def test_v10_ineligible_lot_status_or_condition_rejected(lot_changes):
    base_lot = InventoryLot(
        item_id=1,
        name="Balo",
        category="SCHOOL_SUPPLIES",
        quantity=5,
        condition="GOOD",
        status="AVAILABLE",
        is_active=1,
    ).model_copy(update=lot_changes)
    data = AllocationInput(
        items=[base_lot],
        requests=[
            DemandLine(
                request_id=1,
                request_line_id=1,
                line_order=1,
                accepted_at="2026-11-16 10:00:00",
                name="Balo",
                category="SCHOOL_SUPPLIES",
                quantity=2,
                min_condition="USABLE",
            )
        ],
    )
    result = AllocationOutput(
        lines=[AllocationLineOut(item_id=1, request_line_id=1, allocated_quantity=1)]
    )
    with pytest.raises(AllocationVerificationError, match="Incompatible"):
        verify_allocation(data, result, as_of=AS_OF)


@pytest.mark.parametrize("bad_expiry", [None, "2026-11-16"])
def test_v11_food_beverage_expired_or_missing_expiry_rejected(bad_expiry):
    data = AllocationInput(
        items=[
            InventoryLot(
                item_id=1,
                name="Sữa hộp",
                category="BEVERAGE",
                quantity=10,
                condition="GOOD",
                status="AVAILABLE",
                is_active=1,
                expiry_date=bad_expiry,
            )
        ],
        requests=[
            DemandLine(
                request_id=1,
                request_line_id=1,
                line_order=1,
                accepted_at="2026-11-16 10:00:00",
                name="Sữa hộp",
                category="BEVERAGE",
                quantity=5,
                min_condition="USABLE",
            )
        ],
    )
    result = AllocationOutput(
        lines=[AllocationLineOut(item_id=1, request_line_id=1, allocated_quantity=2)]
    )
    with pytest.raises(AllocationVerificationError, match="Incompatible"):
        verify_allocation(data, result, as_of=AS_OF)


def test_v12_duplicate_ids_in_snapshot_rejected():
    lot = InventoryLot(
        item_id=1,
        name="Balo",
        category="SCHOOL_SUPPLIES",
        quantity=5,
        condition="GOOD",
        status="AVAILABLE",
        is_active=1,
    )
    req = DemandLine(
        request_id=1,
        request_line_id=1,
        line_order=1,
        accepted_at="2026-11-16 10:00:00",
        name="Balo",
        category="SCHOOL_SUPPLIES",
        quantity=2,
        min_condition="USABLE",
    )
    dup_items = AllocationInput(items=[lot, lot], requests=[req])
    with pytest.raises(AllocationVerificationError, match="Duplicate item_id"):
        verify_allocation(dup_items, AllocationOutput(lines=[]), as_of=AS_OF)

    dup_reqs = AllocationInput(items=[lot], requests=[req, req])
    with pytest.raises(AllocationVerificationError, match="Duplicate request_line_id"):
        verify_allocation(dup_reqs, AllocationOutput(lines=[]), as_of=AS_OF)


def test_v13_partial_multi_lot_valid_allocation_passes():
    data = _sample_snapshot()
    result = AllocationOutput(
        lines=[
            AllocationLineOut(item_id=1, request_line_id=1, allocated_quantity=5),
            AllocationLineOut(item_id=2, request_line_id=1, allocated_quantity=1),
        ]
    )
    assert verify_allocation(data, result, as_of=AS_OF) is None


def test_v14_deterministic_engine_and_verifier_on_all_categories_fixture():
    fixture_path = Path(__file__).resolve().parents[1] / "fixtures" / "mvp_examples.json"
    raw = json.loads(fixture_path.read_text(encoding="utf-8"))["all_categories_fixture"]
    data = AllocationInput.model_validate(raw["allocation_input"])
    day = date.fromisoformat(raw["as_of"])
    expected = AllocationOutput.model_validate(raw["expected_allocation_output"])

    actual = allocate_fcfs(data, as_of=day)
    assert actual == expected
    assert verify_allocation(data, actual, as_of=day) is None


def test_v15_fcfs_priority_inversion_p1_before_p2_short_stock_rejected():
    """Regression test: P1 arrives before P2, stock is insufficient (5 < 4 + 4).
    Giving P2 more at the expense of P1 must be rejected by verify_allocation.
    """
    data = AllocationInput(
        items=[
            InventoryLot(
                item_id=1,
                name="Balo",
                category="SCHOOL_SUPPLIES",
                quantity=5,
                condition="GOOD",
                status="AVAILABLE",
                is_active=1,
            )
        ],
        requests=[
            DemandLine(
                request_id=1,
                request_line_id=1,
                line_order=1,
                accepted_at="2026-11-16 10:00:00.000",
                name="Balo",
                category="SCHOOL_SUPPLIES",
                quantity=4,
                min_condition="USABLE",
            ),
            DemandLine(
                request_id=2,
                request_line_id=2,
                line_order=1,
                accepted_at="2026-11-16 10:05:00.000",
                name="Balo",
                category="SCHOOL_SUPPLIES",
                quantity=4,
                min_condition="USABLE",
            ),
        ],
    )
    wrong_fcfs = AllocationOutput(
        lines=[
            AllocationLineOut(item_id=1, request_line_id=1, allocated_quantity=1),
            AllocationLineOut(item_id=1, request_line_id=2, allocated_quantity=4),
        ]
    )
    with pytest.raises(AllocationVerificationError, match="FCFS priority violation"):
        verify_allocation(data, wrong_fcfs, as_of=AS_OF)

    correct_fcfs = AllocationOutput(
        lines=[
            AllocationLineOut(item_id=1, request_line_id=1, allocated_quantity=4),
            AllocationLineOut(item_id=1, request_line_id=2, allocated_quantity=1),
        ]
    )
    assert verify_allocation(data, correct_fcfs, as_of=AS_OF) is None


def test_v16_unfulfilled_demand_when_compatible_stock_remains_rejected():
    """Verifier must reject under-allocation when compatible supply is still available."""
    data = _sample_snapshot()
    under_allocated = AllocationOutput(
        lines=[
            AllocationLineOut(item_id=1, request_line_id=1, allocated_quantity=5),
        ]
    )
    with pytest.raises(AllocationVerificationError, match="Unfulfilled demand"):
        verify_allocation(data, under_allocated, as_of=AS_OF)


def test_v17_wrong_lot_id_order_rejected():
    """Verifier must reject skipping a lower compatible item_id in favor of a higher item_id."""
    data = AllocationInput(
        items=[
            InventoryLot(
                item_id=1,
                name="Balo",
                category="SCHOOL_SUPPLIES",
                quantity=5,
                condition="GOOD",
                status="AVAILABLE",
                is_active=1,
            ),
            InventoryLot(
                item_id=2,
                name="Balo",
                category="SCHOOL_SUPPLIES",
                quantity=5,
                condition="GOOD",
                status="AVAILABLE",
                is_active=1,
            ),
        ],
        requests=[
            DemandLine(
                request_id=1,
                request_line_id=1,
                line_order=1,
                accepted_at="2026-11-16 10:00:00",
                name="Balo",
                category="SCHOOL_SUPPLIES",
                quantity=3,
                min_condition="GOOD",
            )
        ],
    )
    wrong_lot = AllocationOutput(
        lines=[AllocationLineOut(item_id=2, request_line_id=1, allocated_quantity=3)]
    )
    with pytest.raises(AllocationVerificationError, match="Lot order violation"):
        verify_allocation(data, wrong_lot, as_of=AS_OF)