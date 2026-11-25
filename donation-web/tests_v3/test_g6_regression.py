import json

import pytest
from fastapi.testclient import TestClient

import app.v3.database as db_mod
from app.v3.auth import create_admin, utc
from app.v3.contracts import AllocationLine, DecisionIn, Demand, Proposal, Snapshot, Supply
from app.v3.database import get_db
from app.v3.result_service import ResultService, reconcile_database
from app.v3.review_service import ReviewService
from app.v3.verification import AllocationVerifier, VerificationError
from main import app
from tests_v3.test_g6_allocation_handover import (
    _seed_approved_demand,
    _seed_approved_lot,
    _seed_proposed_run,
)
from tests_v3.test_g6_reviews import _seed_donation, _seed_request


@pytest.fixture()
def reg_env(tmp_path, monkeypatch):
    monkeypatch.setattr(db_mod, "DB_PATH", tmp_path / "test_g6_regression.db")
    db_mod.initialize()
    create_admin("admin_reg", "Admin Reg", "AdminPass123!")
    client = TestClient(app)

    for uname, role in [("donor_reg", "DONOR"), ("recip_reg", "RECIPIENT")]:
        r = client.post(
            "/api/v3/auth/register",
            json={"username": uname, "display_name": uname.title(), "password": "Password123!", "role": role},
        )
        assert r.status_code == 201

    def login(username, password):
        res = client.post("/api/v3/auth/login", json={"username": username, "password": password})
        assert res.status_code == 200
        return {"Authorization": f"Bearer {res.json()['access_token']}"}, res.json()["user"]["id"]

    admin_hdr, admin_id = login("admin_reg", "AdminPass123!")
    donor_hdr, donor_id = login("donor_reg", "Password123!")
    recip_hdr, recip_id = login("recip_reg", "Password123!")
    return {
        "client": client,
        "admin_hdr": admin_hdr,
        "admin_id": admin_id,
        "donor_hdr": donor_hdr,
        "donor_id": donor_id,
        "recip_hdr": recip_hdr,
        "recip_id": recip_id,
    }


def test_r01_r02_rejects_underheld_and_over_quota_recipient_requests(reg_env):
    """P0-01 regression: qty=30 * cost=2 requires 60 held tokens and sufficient allowance."""
    c = reg_env["client"]
    req_id, [line_id] = _seed_request(
        reg_env["recip_id"],
        lines=[{"item_type_id": "NOTEBOOK", "subtype": "GRID", "quantity": 30, "token_cost": 2}],
        hold_tokens=False,
    )
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")
        # Seed only 1 held token instead of 60
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period) "
            "VALUES(?, 'HOLD', 1, 'underhold-r01', '2026-11')",
            (line_id,),
        )

    res = c.post(
        f"/api/v3/admin/reviews/requests/{req_id}",
        json={"decision": "APPROVED", "revision": 1, "reason": "try approve"},
        headers=reg_env["admin_hdr"],
    )
    assert res.status_code == 409
    assert "INSUFFICIENT_TOKEN_HOLD" in res.json()["detail"]

    # Even if 60 tokens are held, default allowance=20 must still block approval (R02)
    with get_db(write=True) as conn:
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period) "
            "VALUES(?, 'HOLD', 59, 'topup-r01', '2026-11')",
            (line_id,),
        )
    res_quota = c.post(
        f"/api/v3/admin/reviews/requests/{req_id}",
        json={"decision": "APPROVED", "revision": 1, "reason": "try over allowance"},
        headers=reg_env["admin_hdr"],
    )
    assert res_quota.status_code == 409
    assert "QUOTA_EXCEEDED" in res_quota.json()["detail"]

    with get_db() as conn:
        assert conn.execute("SELECT status FROM request_forms WHERE id = ?", (req_id,)).fetchone()[0] == "NEEDS_REVIEW"
        assert conn.execute("SELECT count(*) FROM review_records WHERE request_id = ?", (req_id,)).fetchone()[0] == 0


def test_r06_r08_receive_and_cancel_fail_closed_and_rollback_on_underhold(reg_env):
    """P0-02 regression: receive 3 at cost 2 requires 6 held tokens; underhold must rollback all."""
    c = reg_env["client"]
    lot_id = _seed_approved_lot(reg_env["donor_id"], reg_env["admin_id"], quantity=5)
    req_line_id = _seed_approved_demand(reg_env["recip_id"], reg_env["admin_id"], quantity=3, token_cost=2)
    run_id = _seed_proposed_run(reg_env["admin_id"], [(lot_id, req_line_id, 3)])

    assert (
        c.post(
            f"/api/v3/admin/allocation/runs/{run_id}/decision",
            json={"decision": "APPROVED"},
            headers=reg_env["admin_hdr"],
        ).status_code
        == 200
    )
    cid = c.get("/api/v3/results", headers=reg_env["admin_hdr"]).json()[0]["commitment_id"]
    assert (
        c.post(
            f"/api/v3/commitments/{cid}/ready",
            json={"event_key": "r06-ready", "quantity": 3, "reason": ""},
            headers=reg_env["donor_hdr"],
        ).status_code
        == 200
    )

    # Simulate corrupted underhold (only 1 token left instead of 6)
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period) "
            "VALUES(?, 'RELEASE', 5, 'corrupt-rel-5', '2026-11')",
            (req_line_id,),
        )

    # Reconcile must detect the underhold immediately (R25)
    rep_before = reconcile_database()
    assert rep_before.ok is False
    assert any("Token hold mismatch" in issue for issue in rep_before.issues)

    # Attempting to receive 3 units must fail with 409 and leave received_quantity == 0
    recv_res = c.post(
        f"/api/v3/commitments/{cid}/receive",
        json={"event_key": "r06-recv", "quantity": 3, "reason": ""},
        headers=reg_env["recip_hdr"],
    )
    assert recv_res.status_code == 409
    assert "INSUFFICIENT_TOKEN_HOLD" in recv_res.json()["detail"]

    with get_db() as conn:
        comm = conn.execute("SELECT received_quantity FROM commitments WHERE id = ?", (cid,)).fetchone()
        assert int(comm["received_quantity"]) == 0
        assert conn.execute("SELECT count(*) FROM handover_events WHERE commitment_id = ?", (cid,)).fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM token_events WHERE kind = 'CONSUME'").fetchone()[0] == 0


def test_r09_r24_cancel_modes_via_api_and_mixed_closed_state(reg_env):
    """P1-02 & P1-06 regression: all cancel modes via API + receive 1 + cancel 2 of 3."""
    c = reg_env["client"]
    lot_id = _seed_approved_lot(reg_env["donor_id"], reg_env["admin_id"], quantity=5)
    req_line_id = _seed_approved_demand(reg_env["recip_id"], reg_env["admin_id"], quantity=3, token_cost=2)
    run_id = _seed_proposed_run(reg_env["admin_id"], [(lot_id, req_line_id, 3)])

    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")

    c.post(
        f"/api/v3/admin/allocation/runs/{run_id}/decision",
        json={"decision": "APPROVED"},
        headers=reg_env["admin_hdr"],
    )
    cid = c.get("/api/v3/results", headers=reg_env["admin_hdr"]).json()[0]["commitment_id"]
    c.post(
        f"/api/v3/commitments/{cid}/ready",
        json={"event_key": "r24-ready", "quantity": 3, "reason": ""},
        headers=reg_env["donor_hdr"],
    )

    # Receive 1 -> held 6 -> 4
    r1 = c.post(
        f"/api/v3/commitments/{cid}/receive",
        json={"event_key": "r24-recv-1", "quantity": 1, "reason": "partial"},
        headers=reg_env["recip_hdr"],
    )
    assert r1.status_code == 200

    # Cancel 2 with DEMAND_WITHDRAWN -> releases 2 * 2 = 4 tokens (held -> 0), reserved -> 0 (R24 mixed closed)
    r2 = c.post(
        f"/api/v3/admin/commitments/{cid}/cancel?mode=DEMAND_WITHDRAWN",
        json={"event_key": "r24-canc-2", "quantity": 2, "reason": "Recipient cancelled rest"},
        headers=reg_env["admin_hdr"],
    )
    assert r2.status_code == 200
    body = r2.json()
    assert body["received_quantity"] == 1
    assert body["cancelled_quantity"] == 2
    assert body["reserved_quantity"] == 0

    # Reusing same event_key with different mode must conflict (409)
    r_conflict = c.post(
        f"/api/v3/admin/commitments/{cid}/cancel?mode=REALLOCATE",
        json={"event_key": "r24-canc-2", "quantity": 2, "reason": "Recipient cancelled rest"},
        headers=reg_env["admin_hdr"],
    )
    assert r_conflict.status_code == 409

    with get_db() as conn:
        assert conn.execute("SELECT held FROM v_token_held WHERE request_line_id = ?", (req_line_id,)).fetchone()[0] == 0
        assert conn.execute("SELECT remaining_quantity FROM v_request_quantities WHERE id = ?", (req_line_id,)).fetchone()[0] == 0
        assert conn.execute("SELECT available_quantity FROM v_inventory_quantities WHERE id = ?", (lot_id,)).fetchone()[0] == 4
    assert reconcile_database().ok is True


def test_r11_donor_rejects_inactive_catalog_item(reg_env):
    """P1-01 regression: inactive item_types row must block Donor approval."""
    c = reg_env["client"]
    form_id, [line_id] = _seed_donation(
        reg_env["donor_id"],
        lines=[{"item_type_id": "ERASER", "subtype": "GENERAL", "condition": "GOOD", "quantity": 3}],
    )
    with get_db(write=True) as conn:
        conn.execute("UPDATE item_types SET active = 0 WHERE id = 'ERASER'")

    res = c.post(
        f"/api/v3/admin/reviews/donations/{form_id}",
        json={
            "decision": "APPROVED",
            "revision": 1,
            "reason": "approve inactive",
            "lots": [
                {
                    "donation_line_id": line_id,
                    "item_type_id": "ERASER",
                    "subtype": "GENERAL",
                    "attributes": {},
                    "quantity": 3,
                    "condition": "GOOD",
                    "expiry_date": None,
                }
            ],
        },
        headers=reg_env["admin_hdr"],
    )
    assert res.status_code == 422
    assert "INACTIVE_ITEM_TYPE" in res.json()["detail"]
    with get_db() as conn:
        assert conn.execute("SELECT count(*) FROM inventory_lots").fetchone()[0] == 0


def test_r15_r17_verifier_policy_work_conserving_and_non_finite_metrics():
    """P1-03 regression: empty proposal rejected when policy_version set & match exists; allowed on no-match."""
    snap_match = Snapshot(
        as_of="2026-11-25T10:00:00Z",
        items=[
            Supply(
                lot_id=1,
                item_type_id="NOTEBOOK",
                subtype="GRID",
                attributes={"pages": 100, "blank_pages": 100, "paper_size": "A5"},
                condition="GOOD",
                expiry_date=None,
                quantity=5,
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
                requirements={},
                min_condition="USABLE",
                quantity=5,
            )
        ],
    )
    with pytest.raises(VerificationError) as exc1:
        AllocationVerifier().verify_with_config(
            snap_match,
            Proposal(algorithm="A", lines=[]),
            config={"algorithm": "A", "policy_version": "v1"},
        )
    assert exc1.value.code == "POLICY_WORK_CONSERVING_VIOLATION"

    # Empty proposal IS valid under policy_version when no compatible pair exists
    snap_no_match = Snapshot(
        as_of="2026-11-25T10:00:00Z",
        items=snap_match.items,
        requests=[
            Demand(
                request_id=2,
                request_line_id=20,
                line_order=1,
                approved_at="2026-11-25T08:00:00Z",
                item_type_id="ERASER",
                subtype=None,
                requirements={},
                min_condition="USABLE",
                quantity=5,
            )
        ],
    )
    m = AllocationVerifier().verify_with_config(
        snap_no_match,
        Proposal(algorithm="A", lines=[]),
        config={"algorithm": "A", "policy_version": "v1"},
    )
    assert m.compatible_pairs == 0
    assert m.total_allocated == 0

    # Non-finite metric (NaN) rejected (R17)
    with pytest.raises(VerificationError) as exc2:
        AllocationVerifier().verify_with_config(
            snap_no_match,
            Proposal(algorithm="A", lines=[], metrics={"score": float("nan")}),
            config={"algorithm": "A"},
        )
    assert exc2.value.code == "INVALID_METRIC_VALUE"


def test_strict_ports_fail_closed():
    """P0-03 regression: strict_ports=True refuses silent local adapter fallback."""
    with pytest.raises(RuntimeError, match="strict_ports=True"):
        ReviewService(strict_ports=True)
    with pytest.raises(RuntimeError, match="strict_ports=True"):
        ResultService(strict_ports=True)