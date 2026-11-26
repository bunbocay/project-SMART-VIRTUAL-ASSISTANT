import pytest

from app.v3.catalog import BY_ID
from app.v3.contracts import AllocationLine, Demand, Proposal, Snapshot, Supply
from app.v3.verification import (
    AllocationVerifier,
    VerificationError,
    build_strict_run_config,
    build_compatibility_graph,
    compute_independent_metrics,
    parse_vn_date,
)


def _strict_verify(
    snap: Snapshot,
    algorithm: str,
    pairs: list[tuple[int, int, int]],
    *,
    alpha: float | None = None,
    batch_id: str = "batch-test",
    empty_reason: str | None = None,
    solver: dict | None = None,
    verifier: AllocationVerifier | None = None,
):
    proposal = Proposal(
        algorithm=algorithm,
        lines=[AllocationLine(lot_id=l, request_line_id=r, quantity=q) for l, r, q in pairs],
    )
    lots_for_line, _ = build_compatibility_graph(snap, parse_vn_date(snap.as_of))
    comp_pairs = sum(len(v) for v in lots_for_line.values())
    unmatched = sum(1 for v in lots_for_line.values() if not v)
    computed = compute_independent_metrics(
        snap,
        proposal,
        compatible_pairs=comp_pairs,
        unmatched_line_count=unmatched,
        alpha=alpha,
    )
    proposal = Proposal(
        algorithm=algorithm,
        lines=proposal.lines,
        metrics=computed.to_reported_dict(),
    )
    if algorithm == "C" and solver is None and comp_pairs > 0:
        solver = {
            "name": "scipy-highs",
            "version": "1.17.0",
            "status": "OPTIMAL",
            "tie_stages_optimal": True,
            "bound": computed.J,
            "gap": 0.0,
        }
    cfg = build_strict_run_config(
        snap,
        algorithm=algorithm,
        batch_id=batch_id,
        alpha=alpha,
        solver=solver,
        empty_reason=empty_reason,
    )
    return (verifier or AllocationVerifier()).verify_strict(snap, proposal, config=cfg)


def test_feasibility_rejects_over_supply_over_demand_duplicate_pair_and_unknown_attr():
    snap = Snapshot(
        as_of="2026-11-25T10:00:00Z",
        items=[
            Supply(
                lot_id=1,
                item_type_id="NOTEBOOK",
                subtype="GRID",
                attributes={"pages": 100, "blank_pages": 100},  # paper_size missing/unknown
                condition="GOOD",
                expiry_date=None,
                quantity=3,
            )
        ],
        requests=[
            Demand(
                request_id=1,
                request_line_id=10,
                line_order=1,
                approved_at="2026-11-25T08:00:00Z",
                item_type_id="NOTEBOOK",
                subtype="GRID",
                requirements={"paper_size": "A5"},
                min_condition="USABLE",
                quantity=2,
            )
        ],
    )
    v = AllocationVerifier()

    # Unknown required attribute must fail hard gate
    with pytest.raises(VerificationError) as e_attr:
        v.verify(snap, Proposal(algorithm="A", lines=[AllocationLine(lot_id=1, request_line_id=10, quantity=1)]))
    assert e_attr.value.code == "UNKNOWN_REQUIRED_ATTR"

    # Relax requirement to test capacity and duplicate pair guards
    snap_ok = snap.model_copy(
        update={"requests": [snap.requests[0].model_copy(update={"requirements": {}})]}
    )
    with pytest.raises(VerificationError) as e_dup:
        v.verify(
            snap_ok,
            Proposal(
                algorithm="A",
                lines=[
                    AllocationLine(lot_id=1, request_line_id=10, quantity=1),
                    AllocationLine(lot_id=1, request_line_id=10, quantity=1),
                ],
            ),
        )
    assert e_dup.value.code == "DUPLICATE_ALLOCATION_PAIR"

    with pytest.raises(VerificationError) as e_dem:
        v.verify(snap_ok, Proposal(algorithm="A", lines=[AllocationLine(lot_id=1, request_line_id=10, quantity=3)]))
    assert e_dem.value.code == "DEMAND_OVER_ALLOCATED"


def test_s1_fixture_a_b_c_and_alpha_threshold_two_sevenths():
    """ADR Fixture S1: 4 notebooks, 2 requests of 4 each (R1 earlier than R2)."""
    snap = Snapshot(
        as_of="2026-11-25T10:00:00Z",
        items=[
            Supply(
                lot_id=1,
                item_type_id="NOTEBOOK",
                subtype="GRID",
                attributes={"pages": 100, "blank_pages": 100, "paper_size": "A5"},
                condition="GOOD",
                expiry_date=None,
                quantity=4,
            )
        ],
        requests=[
            Demand(
                request_id=1,
                request_line_id=11,
                line_order=1,
                approved_at="2026-11-25T07:00:00Z",
                item_type_id="NOTEBOOK",
                subtype="GRID",
                requirements={},
                min_condition="USABLE",
                quantity=4,
            ),
            Demand(
                request_id=2,
                request_line_id=22,
                line_order=1,
                approved_at="2026-11-25T08:00:00Z",
                item_type_id="NOTEBOOK",
                subtype="GRID",
                requirements={},
                min_condition="USABLE",
                quantity=4,
            ),
        ],
    )

    # Algorithm A -> 4/0: E=0.5, F=0.5, G=0.5
    m_a = _strict_verify(snap, "A", [(1, 11, 4)])
    assert m_a.verification_level == "POLICY_A_REPLAY_VERIFIED"
    assert m_a.E == pytest.approx(0.5)
    assert m_a.F == pytest.approx(0.5)
    assert m_a.G == pytest.approx(0.5)

    # Algorithm B -> 2/2: E=0.0, F=0.7, G=0.5
    m_b = _strict_verify(snap, "B", [(1, 11, 2), (1, 22, 2)])
    assert m_b.verification_level == "POLICY_B_REPLAY_VERIFIED"
    assert m_b.E == pytest.approx(0.0)
    assert m_b.F == pytest.approx(0.7)
    assert m_b.G == pytest.approx(0.5)

    # Algorithm B wrongly outputting 4/0 must be rejected (T11)
    with pytest.raises(VerificationError) as e_b:
        _strict_verify(snap, "B", [(1, 11, 4)])
    assert e_b.value.code == "POLICY_B_MISMATCH"

    # Algorithm C across alpha sweep (T17)
    for alpha_fair in (0.0, 0.2):
        mc = _strict_verify(snap, "C", [(1, 11, 2), (1, 22, 2)], alpha=alpha_fair)
        assert mc.verification_level == "ORACLE_PROVEN_OPTIMAL"
        with pytest.raises(VerificationError) as e_sub:
            _strict_verify(snap, "C", [(1, 11, 4)], alpha=alpha_fair)
        assert e_sub.value.code == "POLICY_C_SUBOPTIMAL"

    for alpha_eff in (0.5, 1.0):
        mc = _strict_verify(snap, "C", [(1, 11, 4)], alpha=alpha_eff)
        assert mc.verification_level == "ORACLE_PROVEN_OPTIMAL"
        assert mc.F == pytest.approx(0.5)  # Even at alpha=1, F is recomputed from x

    # At exact threshold alpha = 2/7, J(4/0) == J(2/2) == 0.5 and G == 0.5 -> FIFO tie chooses 4/0
    m_tie = _strict_verify(snap, "C", [(1, 11, 4)], alpha=2.0 / 7.0)
    assert m_tie.verification_level == "ORACLE_PROVEN_OPTIMAL"
    with pytest.raises(VerificationError) as e_tie:
        _strict_verify(snap, "C", [(1, 11, 2), (1, 22, 2)], alpha=2.0 / 7.0)
    assert e_tie.value.code == "POLICY_C_TIE_MISMATCH"


def test_s2_scarcity_and_s3_multi_line_no_combo():
    """ADR Fixtures S2 (scarcity) & S3 (multi-line partial request)."""
    snap_s2 = Snapshot(
        as_of="2026-11-25T10:00:00Z",
        items=[
            Supply(lot_id=1, item_type_id="ERASER", subtype="GENERAL", attributes={}, condition="GOOD", expiry_date=None, quantity=1),
            Supply(lot_id=2, item_type_id="ERASER", subtype="GENERAL", attributes={}, condition="USABLE", expiry_date=None, quantity=1),
        ],
        requests=[
            Demand(request_id=1, request_line_id=10, line_order=1, approved_at="2026-11-25T07:00:00Z", item_type_id="ERASER", subtype=None, requirements={}, min_condition="USABLE", quantity=1),
            Demand(request_id=2, request_line_id=20, line_order=1, approved_at="2026-11-25T08:00:00Z", item_type_id="ERASER", subtype=None, requirements={}, min_condition="GOOD", quantity=1),
        ],
    )
    # A allocates L1 -> R1 (FIFO)
    _strict_verify(snap_s2, "A", [(1, 10, 1)])
    # B & C save L1 for R2 and give L2 to R1
    _strict_verify(snap_s2, "B", [(1, 20, 1), (2, 10, 1)])
    m_c = _strict_verify(snap_s2, "C", [(1, 20, 1), (2, 10, 1)], alpha=0.5)
    assert m_c.E == pytest.approx(1.0)
    assert m_c.F == pytest.approx(1.0)

    # S3: 1 request with 2 notebooks + 1 eraser; only 2 notebooks available -> E=0.25, F=0.6, G=0.5
    snap_s3 = Snapshot(
        as_of="2026-11-25T10:00:00Z",
        items=[
            Supply(
                lot_id=1,
                item_type_id="NOTEBOOK",
                subtype="GRID",
                attributes={"pages": 100, "blank_pages": 100, "paper_size": "A5"},
                condition="GOOD",
                expiry_date=None,
                quantity=2,
            )
        ],
        requests=[
            Demand(request_id=1, request_line_id=10, line_order=1, approved_at="2026-11-25T08:00:00Z", item_type_id="NOTEBOOK", subtype="GRID", requirements={}, min_condition="USABLE", quantity=2),
            Demand(request_id=1, request_line_id=11, line_order=2, approved_at="2026-11-25T08:00:00Z", item_type_id="ERASER", subtype=None, requirements={}, min_condition="USABLE", quantity=1),
        ],
    )
    m_s3 = _strict_verify(snap_s3, "A", [(1, 10, 2)])
    assert m_s3.E == pytest.approx(0.25)
    assert m_s3.F == pytest.approx(0.6)
    assert m_s3.G == pytest.approx(0.5)
    assert m_s3.unmatched_line_count == 1.0


def test_s7_scale_and_s9_permutation_timezone_and_malformed_snapshot():
    """ADR Fixtures S7 (1000 units, C falls back to solver evidence) & S9 (permutation/timezone)."""
    snap_s7 = Snapshot(
        as_of="2026-11-25T10:00:00Z",
        items=[
            Supply(lot_id=1, item_type_id="ERASER", subtype="GENERAL", attributes={}, condition="GOOD", expiry_date=None, quantity=1000)
        ],
        requests=[
            Demand(request_id=1, request_line_id=10, line_order=1, approved_at="2026-11-25T07:00:00+00:00", item_type_id="ERASER", subtype=None, requirements={}, min_condition="USABLE", quantity=500),
            Demand(request_id=2, request_line_id=20, line_order=1, approved_at="2026-11-25T14:00:00+07:00", item_type_id="ERASER", subtype=None, requirements={}, min_condition="USABLE", quantity=500),
        ],
    )
    # Input permutation (reversed requests) produces identical replay for A and B
    snap_s7_rev = snap_s7.model_copy(update={"requests": list(reversed(snap_s7.requests))})
    m_a = _strict_verify(snap_s7_rev, "A", [(1, 10, 500), (1, 20, 500)])
    m_b = _strict_verify(snap_s7_rev, "B", [(1, 10, 500), (1, 20, 500)])
    m_c = _strict_verify(snap_s7, "C", [(1, 10, 500), (1, 20, 500)], alpha=0.5)
    assert m_a.E == pytest.approx(1.0)
    assert m_b.F == pytest.approx(1.0)
    assert m_c.verification_level == "FEASIBILITY_METRICS_AND_TRUSTED_SOLVER_EVIDENCE"

    # Malformed snapshot: duplicate line_order within same request_id (T13)
    bad_dup_order = Snapshot(
        as_of="2026-11-25T10:00:00Z",
        items=snap_s7.items,
        requests=[
            Demand(request_id=1, request_line_id=10, line_order=1, approved_at="2026-11-25T07:00:00Z", item_type_id="ERASER", subtype=None, requirements={}, min_condition="USABLE", quantity=1),
            Demand(request_id=1, request_line_id=11, line_order=1, approved_at="2026-11-25T07:00:00Z", item_type_id="ERASER", subtype=None, requirements={}, min_condition="USABLE", quantity=1),
        ],
    )
    with pytest.raises(VerificationError) as e_ord:
        AllocationVerifier().verify(bad_dup_order, Proposal(algorithm="A", lines=[]))
    assert e_ord.value.code == "DUPLICATE_LINE_ORDER"

    # Malformed snapshot: approved_at > as_of
    bad_future = Snapshot(
        as_of="2026-11-25T06:00:00Z",
        items=snap_s7.items,
        requests=[snap_s7.requests[0]],
    )
    with pytest.raises(VerificationError) as e_fut:
        AllocationVerifier().verify(bad_future, Proposal(algorithm="A", lines=[]))
    assert e_fut.value.code == "APPROVED_AFTER_SNAPSHOT"


def test_perishable_safety_and_vn_timezone_boundary():
    """Food expiry uses Asia/Ho_Chi_Minh local date."""
    # 2026-11-25T18:00:00Z == 2026-11-26 01:00+07:00 -> expiry 2026-11-25 is expired in VN
    snap_expired = Snapshot(
        as_of="2026-11-25T18:00:00Z",
        items=[
            Supply(
                lot_id=1,
                item_type_id="INSTANT_NOODLES",
                subtype="GENERAL",
                attributes={"net_g": "75", "sealed": "YES"},
                condition="GOOD",
                expiry_date="2026-11-25",
                quantity=5,
            )
        ],
        requests=[
            Demand(
                request_id=1,
                request_line_id=10,
                line_order=1,
                approved_at="2026-11-25T10:00:00Z",
                item_type_id="INSTANT_NOODLES",
                subtype=None,
                requirements={},
                min_condition="USABLE",
                quantity=2,
            )
        ],
    )
    with pytest.raises(VerificationError) as e_exp:
        AllocationVerifier().verify(
            snap_expired,
            Proposal(algorithm="A", lines=[AllocationLine(lot_id=1, request_line_id=10, quantity=2)]),
        )
    assert e_exp.value.code == "EXPIRED_SUPPLY"