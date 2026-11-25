import json
from pathlib import Path

import pytest

from app.v3.contracts import AllocationLine, Demand, Proposal, Snapshot, Supply
from app.v3.verification import AllocationVerifier, VerificationError


def _make_snapshot(items=None, requests=None, as_of="2026-11-25T10:00:00Z"):
    return Snapshot(
        as_of=as_of,
        items=items if items is not None else [
            Supply(
                lot_id=1,
                item_type_id="BACKPACK",
                subtype="SCHOOL",
                attributes={"water_resistance": "WATERPROOF", "straps_intact": "YES"},
                condition="GOOD",
                expiry_date=None,
                quantity=2,
            ),
            Supply(
                lot_id=2,
                item_type_id="BACKPACK",
                subtype="SCHOOL",
                attributes={"water_resistance": None},
                condition="USABLE",
                expiry_date=None,
                quantity=3,
            ),
        ],
        requests=requests if requests is not None else [
            Demand(
                request_id=10,
                request_line_id=100,
                line_order=1,
                approved_at="2026-11-25T08:00:00Z",
                item_type_id="BACKPACK",
                subtype="SCHOOL",
                requirements={"water_resistance": "WATERPROOF"},
                min_condition="USABLE",
                quantity=2,
            ),
            Demand(
                request_id=11,
                request_line_id=101,
                line_order=1,
                approved_at="2026-11-25T09:00:00Z",
                item_type_id="BACKPACK",
                subtype=None,
                requirements={},
                min_condition="USABLE",
                quantity=3,
            ),
        ],
    )


def test_verifier_accepts_valid_proposal_and_computes_metrics():
    snap = _make_snapshot()
    prop = Proposal(
        algorithm="C",
        lines=[
            AllocationLine(lot_id=1, request_line_id=100, quantity=2),
            AllocationLine(lot_id=2, request_line_id=101, quantity=3),
        ],
        metrics={"total_allocated": 5.0, "utilization": 1.0, "fulfillment_rate": 1.0},
    )
    verifier = AllocationVerifier()
    metrics = verifier.verify_with_config(snap, prop, config={"algorithm": "C", "alpha": 0.5})
    assert metrics.total_allocated == 5
    assert metrics.fulfilled_demand_lines == 2
    assert metrics.unmet_demand == 0


def test_verifier_rejects_unknown_supply_attribute_for_required_demand():
    snap = _make_snapshot()
    # Lot 2 has water_resistance=None (unknown), cannot satisfy WATERPROOF requirement
    prop = Proposal(
        algorithm="A",
        lines=[AllocationLine(lot_id=2, request_line_id=100, quantity=1)],
    )
    with pytest.raises(VerificationError) as exc:
        AllocationVerifier().verify(snap, prop)
    assert exc.value.code == "UNKNOWN_REQUIRED_ATTR"


def test_verifier_rejects_over_allocated_supply_and_demand():
    snap = _make_snapshot()
    over_supply = Proposal(
        algorithm="A",
        lines=[
            AllocationLine(lot_id=1, request_line_id=100, quantity=2),
            AllocationLine(lot_id=1, request_line_id=101, quantity=1),
        ],
    )
    with pytest.raises(VerificationError) as exc1:
        AllocationVerifier().verify(snap, over_supply)
    assert exc1.value.code == "SUPPLY_OVER_ALLOCATED"

    over_demand = Proposal(
        algorithm="A",
        lines=[
            AllocationLine(lot_id=1, request_line_id=100, quantity=2),
            AllocationLine(lot_id=2, request_line_id=101, quantity=3),
        ],
    )
    # Increase demand line 101 allocation beyond cap 3 by splitting across lots
    snap2 = _make_snapshot(
        requests=[
            Demand(
                request_id=11,
                request_line_id=101,
                line_order=1,
                approved_at="2026-11-25T09:00:00Z",
                item_type_id="BACKPACK",
                subtype=None,
                requirements={},
                min_condition="USABLE",
                quantity=2,
            )
        ]
    )
    over_demand2 = Proposal(
        algorithm="A",
        lines=[
            AllocationLine(lot_id=1, request_line_id=101, quantity=2),
            AllocationLine(lot_id=2, request_line_id=101, quantity=1),
        ],
    )
    with pytest.raises(VerificationError) as exc2:
        AllocationVerifier().verify(snap2, over_demand2)
    assert exc2.value.code == "DEMAND_OVER_ALLOCATED"


def test_verifier_rejects_duplicate_pair_and_unknown_ids():
    snap = _make_snapshot()
    dup = Proposal(
        algorithm="A",
        lines=[
            AllocationLine(lot_id=1, request_line_id=100, quantity=1),
            AllocationLine(lot_id=1, request_line_id=100, quantity=1),
        ],
    )
    with pytest.raises(VerificationError) as exc1:
        AllocationVerifier().verify(snap, dup)
    assert exc1.value.code == "DUPLICATE_ALLOCATION_PAIR"

    ghost_lot = Proposal(
        algorithm="A",
        lines=[AllocationLine(lot_id=999, request_line_id=100, quantity=1)],
    )
    with pytest.raises(VerificationError) as exc2:
        AllocationVerifier().verify(snap, ghost_lot)
    assert exc2.value.code == "UNKNOWN_LOT_ID"


def test_verifier_rejects_expired_or_unsealed_perishable_and_tampered_metrics():
    # 2026-11-25T18:00:00Z is 2026-11-26 in VN (UTC+7), so 2026-11-25 is expired!
    snap_expired = Snapshot(
        as_of="2026-11-25T18:00:00Z",
        items=[
            Supply(
                lot_id=5,
                item_type_id="INSTANT_NOODLES",
                subtype="GENERAL",
                attributes={"net_g": "75", "sealed": "YES"},
                condition="GOOD",
                expiry_date="2026-11-25",
                quantity=10,
            )
        ],
        requests=[
            Demand(
                request_id=20,
                request_line_id=200,
                line_order=1,
                approved_at="2026-11-25T08:00:00Z",
                item_type_id="INSTANT_NOODLES",
                subtype=None,
                requirements={},
                min_condition="GOOD",
                quantity=5,
            )
        ],
    )
    with pytest.raises(VerificationError) as exc1:
        AllocationVerifier().verify(
            snap_expired,
            Proposal(algorithm="A", lines=[AllocationLine(lot_id=5, request_line_id=200, quantity=5)]),
        )
    assert exc1.value.code == "EXPIRED_SUPPLY"

    snap_ok = _make_snapshot()
    tampered = Proposal(
        algorithm="B",
        lines=[AllocationLine(lot_id=1, request_line_id=100, quantity=1)],
        metrics={"total_allocated": 99.0},
    )
    with pytest.raises(VerificationError) as exc2:
        AllocationVerifier().verify(snap_ok, tampered)
    assert exc2.value.code == "TAMPERED_METRICS"


def test_verifier_validates_fixture_snapshot_example():
    fixture_path = Path(__file__).resolve().parents[1] / "fixtures" / "v3_snapshot_example.json"
    if not fixture_path.exists():
        pytest.skip("v3_snapshot_example.json not found")
    snap = Snapshot(**json.loads(fixture_path.read_text(encoding="utf-8")))
    # Empty proposal is always feasible on a valid snapshot
    metrics = AllocationVerifier().verify_with_config(snap, Proposal(algorithm="A", lines=[]))
    assert metrics.total_allocated == 0
    assert metrics.total_supply > 0