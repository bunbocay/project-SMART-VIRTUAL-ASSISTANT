"""TV3 tests: compatibility first, then the FCFS engine."""
from datetime import date
import json
from collections import Counter
from pathlib import Path
from random import Random

import pytest

from app.common.contracts import AllocationInput, AllocationOutput, DemandLine, InventoryLot
from app.services.allocation_engine import allocate_fcfs
from app.services.compatibility import is_compatible

AS_OF = date(2026, 11, 17)


def make_item(**changes):
    fields = dict(
        item_id=1, name="Balo", category="SCHOOL_SUPPLIES",
        quantity=5, condition="GOOD", status="AVAILABLE",
        is_active=1, expiry_date=None,
    )
    fields.update(changes)
    return InventoryLot(**fields)


def make_request(**changes):
    fields = dict(
        request_id=1, request_line_id=1, line_order=1,
        accepted_at="2026-11-17 00:00:00.000",
        name="Balo", category="SCHOOL_SUPPLIES",
        quantity=3, min_condition="GOOD",
    )
    fields.update(changes)
    return DemandLine(**fields)


@pytest.mark.parametrize("condition,minimum,expected", [
    ("GOOD", "GOOD", True),
    ("GOOD", "USABLE", True),
    ("USABLE", "GOOD", False),
    ("USABLE", "USABLE", True),
    ("NEEDS_REVIEW", "GOOD", False),
    ("NEEDS_REVIEW", "USABLE", False),
    ("UNUSABLE", "GOOD", False),
    ("UNUSABLE", "USABLE", False),
])
def test_condition_compatibility(condition, minimum, expected):
    item = make_item(condition=condition)
    request = make_request(min_condition=minimum)
    assert is_compatible(item, request, as_of=AS_OF) is expected


@pytest.mark.parametrize("changes", [
    {"quantity": 0}, {"is_active": 0}, {"status": "BLOCKED"},
    {"category": "OTHER"}, {"name": "Vở"},
])
def test_ineligible_or_mismatched_item(changes):
    assert not is_compatible(make_item(**changes), make_request(), as_of=AS_OF)


@pytest.mark.parametrize("category,name,expiry", [
    ("SCHOOL_SUPPLIES", "Balo", None),
    ("CLOTHING", "Áo", None),
    ("PACKAGED_FOOD", "Mì gói", "2026-11-18"),
    ("BEVERAGE", "Nước uống", "2026-11-18"),
    ("OTHER", "Chăn", None),
])
def test_all_five_categories(category, name, expiry):
    item = make_item(category=category, name=name, expiry_date=expiry)
    request = make_request(category=category, name=name)
    assert is_compatible(item, request, as_of=AS_OF)


@pytest.mark.parametrize("category", ["PACKAGED_FOOD", "BEVERAGE"])
@pytest.mark.parametrize("expiry,expected", [
    (None, False), ("2026-11-16", False),
    ("2026-11-17", True), ("2026-11-18", True),
    ("2026-02-30", False), ("17/11/2026", False),
])
def test_food_and_drink_expiry(category, expiry, expected):
    item = make_item(category=category, expiry_date=expiry)
    request = make_request(category=category)
    assert is_compatible(item, request, as_of=AS_OF) is expected


@pytest.mark.parametrize("item_name,request_name,expected", [
    ("  BALO  ", "balo", True),
    ("A\u0301o   khoa\u0301c", "áo khoác", True),
    ("Áo khoác", "Ao khoac", False),
    ("Balo", "Cặp sách", False),
])
def test_name_normalization(item_name, request_name, expected):
    item = make_item(name=item_name)
    request = make_request(name=request_name)
    assert is_compatible(item, request, as_of=AS_OF) is expected


def test_other_is_not_wildcard():
    item = make_item(category="OTHER", name="Chăn")
    request = make_request(category="OTHER", name="Gối")
    assert not is_compatible(item, request, as_of=AS_OF)


def test_non_food_ignores_expiry():
    assert is_compatible(make_item(expiry_date="2020-01-01"), make_request(), as_of=AS_OF)


def test_partial_supply_can_still_be_compatible():
    item = make_item(quantity=2)
    request = make_request(quantity=10)
    assert is_compatible(item, request, as_of=AS_OF)


def test_does_not_mutate_input():
    item = make_item(name="  BALO  ")
    request = make_request()
    before = (item.model_dump(), request.model_dump())
    assert is_compatible(item, request, as_of=AS_OF)
    assert (item.model_dump(), request.model_dump()) == before


# FCFS engine: explicit expected allocations and independent invariants.
FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "mvp_examples.json"


def run_engine(items, requests, *, as_of=AS_OF):
    return allocate_fcfs(AllocationInput(items=items, requests=requests), as_of=as_of)


def triples(output):
    return [(x.item_id, x.request_line_id, x.allocated_quantity) for x in output.lines]


def test_fcfs_shared_basic_fixture():
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    data = AllocationInput.model_validate(fixture["allocation_input"])
    result = allocate_fcfs(data, as_of=date(2026, 11, 16))
    assert result == AllocationOutput.model_validate(fixture["allocation_output"])


def test_fcfs_shared_all_categories_fixture():
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))["all_categories_fixture"]
    data = AllocationInput.model_validate(fixture["allocation_input"])
    result = allocate_fcfs(data, as_of=date.fromisoformat(fixture["as_of"]))
    assert result == AllocationOutput.model_validate(fixture["expected_allocation_output"])


def test_fcfs_expiry_is_fixed_per_run():
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))["all_categories_fixture"]
    data = AllocationInput.model_validate(fixture["allocation_input"])
    assert triples(allocate_fcfs(data, as_of=date(2026, 11, 17))) == [
        (1, 1, 5), (2, 2, 3), (3, 3, 8), (5, 5, 3),
    ]


@pytest.mark.parametrize("supply,demand,expected", [
    (10, 3, [(1, 1, 3)]), (3, 10, [(1, 1, 3)]),
    (3, 3, [(1, 1, 3)]), (0, 10, []),
])
def test_fcfs_single_line(supply, demand, expected):
    assert triples(run_engine([make_item(quantity=supply)], [make_request(quantity=demand)])) == expected


@pytest.mark.parametrize("empty_items,empty_requests", [(True, False), (False, True), (True, True)])
def test_fcfs_empty_inputs(empty_items, empty_requests):
    items = [] if empty_items else [make_item()]
    requests = [] if empty_requests else [make_request()]
    assert run_engine(items, requests).lines == []


def test_fcfs_multiple_lots_and_forms():
    items = [make_item(item_id=2, quantity=5, condition="USABLE"),
             make_item(item_id=1, quantity=10),
             make_item(item_id=3, name="Áo", category="CLOTHING", quantity=8)]
    requests = [make_request(request_id=2, request_line_id=3, line_order=2,
                             name="Áo", category="CLOTHING", quantity=5,
                             accepted_at="2026-11-17 00:01:00.000"),
                make_request(request_id=2, request_line_id=2, quantity=10, min_condition="USABLE",
                             accepted_at="2026-11-17 00:01:00.000"),
                make_request(quantity=7)]
    assert triples(run_engine(items, requests)) == [(1, 1, 7), (1, 2, 3), (2, 2, 5), (3, 3, 5)]


def test_fcfs_time_precedes_id():
    older = make_request(request_id=9, request_line_id=9, quantity=4,
                         accepted_at="2026-11-16 23:59:59.999")
    newer = make_request(request_id=1, request_line_id=1, quantity=4)
    assert triples(run_engine([make_item()], [newer, older])) == [(1, 9, 4), (1, 1, 1)]


def test_fcfs_same_time_request_id_breaks_tie():
    a = make_request(request_id=2, request_line_id=1, quantity=4)
    b = make_request(request_id=1, request_line_id=2, quantity=4)
    assert triples(run_engine([make_item()], [a, b])) == [(1, 2, 4), (1, 1, 1)]


def test_fcfs_seconds_and_fractional_zero_are_equal():
    a = make_request(request_id=2, request_line_id=1, quantity=4, accepted_at="2026-11-17 00:00:00")
    b = make_request(request_id=1, request_line_id=2, quantity=4)
    assert triples(run_engine([make_item()], [a, b])) == [(1, 2, 4), (1, 1, 1)]


def test_fcfs_line_order_precedes_line_id():
    a = make_request(request_line_id=1, line_order=2, quantity=4)
    b = make_request(request_line_id=2, line_order=1, quantity=4)
    assert triples(run_engine([make_item()], [a, b])) == [(1, 2, 4), (1, 1, 1)]


def test_fcfs_line_id_final_tie_break_synthetic():
    # SQL normally prevents equal line_order within a form; exercise final tie-break.
    a = make_request(request_line_id=2, quantity=4)
    b = make_request(request_line_id=1, quantity=4)
    assert triples(run_engine([make_item()], [a, b])) == [(1, 1, 4), (1, 2, 1)]


def test_fcfs_lot_id_order_not_quality_or_input_order():
    items = [make_item(item_id=4, quantity=5, condition="USABLE"), make_item(item_id=2, quantity=2)]
    assert triples(run_engine(items, [make_request(quantity=3, min_condition="USABLE")])) == [(2, 1, 2), (4, 1, 1)]


def test_fcfs_skips_ineligible_lots_and_mismatches():
    items = [make_item(item_id=1, condition="USABLE"), make_item(item_id=2, status="BLOCKED"),
             make_item(item_id=3, is_active=0), make_item(item_id=4, name="Vở"),
             make_item(item_id=5, category="OTHER"), make_item(item_id=6, quantity=0),
             make_item(item_id=7, condition="UNUSABLE"), make_item(item_id=8, quantity=2)]
    assert triples(run_engine(items, [make_request(quantity=9)])) == [(8, 1, 2)]


def test_fcfs_unmatched_line_does_not_block_next_line():
    requests = [make_request(name="Vở"), make_request(request_line_id=2, line_order=2)]
    assert triples(run_engine([make_item()], requests)) == [(1, 2, 3)]


def test_fcfs_no_all_or_nothing_rule():
    requests = [make_request(quantity=50), make_request(name="Áo", category="CLOTHING", request_line_id=2, line_order=2)]
    items = [make_item(quantity=1), make_item(item_id=2, name="Áo", category="CLOTHING", quantity=3)]
    assert triples(run_engine(items, requests)) == [(1, 1, 1), (2, 2, 3)]


def test_fcfs_does_not_reorder_for_global_maximum():
    # Deliberate baseline limitation: early USABLE request consumes GOOD lot #1.
    items = [make_item(item_id=1, quantity=3), make_item(item_id=2, quantity=3, condition="USABLE")]
    requests = [make_request(min_condition="USABLE"), make_request(request_id=2, request_line_id=2)]
    assert triples(run_engine(items, requests)) == [(1, 1, 3)]


def test_fcfs_repeatability_and_no_input_mutation():
    data = AllocationInput(items=[make_item(item_id=2), make_item()], requests=[make_request(quantity=9)])
    before = data.model_dump()
    result = allocate_fcfs(data, as_of=AS_OF)
    assert result == allocate_fcfs(data, as_of=AS_OF)
    assert data.model_dump() == before
    # Recompute from all original stock, not from a previous reservation.
    assert triples(result) == [(1, 1, 5), (2, 1, 4)]


@pytest.mark.parametrize("duplicate", ["item", "request"])
def test_fcfs_rejects_duplicate_ids(duplicate):
    items = [make_item(), make_item()] if duplicate == "item" else [make_item()]
    requests = [make_request(), make_request()] if duplicate == "request" else [make_request()]
    with pytest.raises(ValueError, match="Duplicate"):
        run_engine(items, requests)


def test_fcfs_rejects_invalid_timestamp():
    with pytest.raises(ValueError):
        run_engine([make_item()], [make_request(accepted_at="not-a-date")])


def test_fcfs_serializable_output_for_verifier():
    result = run_engine([make_item()], [make_request()])
    assert json.loads(result.model_dump_json()) == {"lines": [
        {"item_id": 1, "request_line_id": 1, "allocated_quantity": 3}
    ]}


def test_fcfs_randomized_supply_demand_invariants_and_order():
    # Fixed seed; independent per-ID counters for conservation and unique pairs.
    rng = Random(25127030)
    for _ in range(50):
        items = [make_item(item_id=i, name=rng.choice(["Balo", "Vở"]),
                           condition=rng.choice(["GOOD", "USABLE", "UNUSABLE"]),
                           quantity=rng.randrange(12)) for i in range(1, 9)]
        requests = [make_request(request_id=i, request_line_id=i,
                                 name=rng.choice(["Balo", "Vở"]),
                                 min_condition=rng.choice(["GOOD", "USABLE"]),
                                 quantity=rng.randrange(1, 12)) for i in range(1, 10)]
        result = run_engine(items, requests)
        used, given = Counter(), Counter()
        pairs = set()
        by_item = {x.item_id: x for x in items}
        by_request = {x.request_line_id: x for x in requests}
        for x in result.lines:
            pair = (x.item_id, x.request_line_id)
            assert pair not in pairs and x.allocated_quantity > 0
            pairs.add(pair)
            item, req = by_item[x.item_id], by_request[x.request_line_id]
            assert item.name == req.name
            assert item.condition == "GOOD" or (item.condition == "USABLE" and req.min_condition == "USABLE")
            used[x.item_id] += x.allocated_quantity
            given[x.request_line_id] += x.allocated_quantity
        assert all(used[x.item_id] <= x.quantity for x in items)
        assert all(given[x.request_line_id] <= x.quantity for x in requests)
        # Input list order cannot alter the proposal.
        rng.shuffle(items)
        rng.shuffle(requests)
        assert run_engine(items, requests) == result
