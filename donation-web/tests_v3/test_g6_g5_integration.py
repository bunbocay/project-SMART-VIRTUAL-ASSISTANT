import pytest
from fastapi.testclient import TestClient

import app.v3.database as db_mod
from app.v3.auth import create_admin
from app.v3.database import get_db
from app.v3.result_service import reconcile_database
from main import app
from tests_v3.test_g6_allocation_handover import _seed_approved_demand, _seed_approved_lot


@pytest.fixture()
def g5_g6_env(tmp_path, monkeypatch):
    monkeypatch.setattr(db_mod, "DB_PATH", tmp_path / "test_g5_g6_integration.db")
    db_mod.initialize()
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")
        conn.execute(
            "INSERT OR REPLACE INTO settings(key, value_json) "
            "VALUES('g5_policy_version', '\"g5-spec-1.0-rc1\"')"
        )
        conn.execute(
            "INSERT OR REPLACE INTO settings(key, value_json) "
            "VALUES('min_expiry_days', '7')"
        )

    create_admin("admin_g5g6", "Admin E2E", "AdminPass123!")
    with TestClient(app) as client:
        for uname, role in [("donor_g5g6", "DONOR"), ("recip1_g5g6", "RECIPIENT"), ("recip2_g5g6", "RECIPIENT")]:
            res = client.post(
                "/api/v3/auth/register",
                json={"username": uname, "display_name": uname, "password": "Password123!", "role": role},
            )
            assert res.status_code == 201

        def login(username: str, password: str):
            res = client.post("/api/v3/auth/login", json={"username": username, "password": password})
            assert res.status_code == 200
            body = res.json()
            return {"Authorization": f"Bearer {body['access_token']}"}, int(body["user"]["id"])

        admin_hdr, admin_id = login("admin_g5g6", "AdminPass123!")
        _, donor_id = login("donor_g5g6", "Password123!")
        _, r1_id = login("recip1_g5g6", "Password123!")
        _, r2_id = login("recip2_g5g6", "Password123!")

        yield {
            "client": client,
            "admin_hdr": admin_hdr,
            "admin_id": admin_id,
            "donor_id": donor_id,
            "r1_id": r1_id,
            "r2_id": r2_id,
        }


@pytest.mark.parametrize(
    "algorithm,alpha,expected_split",
    [
        ("A", None, (4, 0)),
        ("B", None, (2, 2)),
        ("C", 0.2, (2, 2)),
        ("C", 0.5, (4, 0)),
    ],
)
def test_g6_t01_real_g5_api_proposals_approved_by_g6_for_a_b_c(g5_g6_env, algorithm, alpha, expected_split):
    """G6-T01: real POST /allocation/runs (G5) -> POST /admin/allocation/runs/{id}/decision (G6) returns 200."""
    c = g5_g6_env["client"]
    _seed_approved_lot(g5_g6_env["donor_id"], g5_g6_env["admin_id"], quantity=4)
    rl1 = _seed_approved_demand(g5_g6_env["r1_id"], g5_g6_env["admin_id"], quantity=4, approved_at="2026-11-20T07:00:00Z")
    rl2 = _seed_approved_demand(g5_g6_env["r2_id"], g5_g6_env["admin_id"], quantity=4, approved_at="2026-11-20T08:00:00Z")

    payload = {"algorithm": algorithm}
    if alpha is not None:
        payload["alpha"] = alpha

    r_prop = c.post("/api/v3/allocation/runs", json=payload, headers=g5_g6_env["admin_hdr"])
    assert r_prop.status_code == 201, r_prop.text
    run_id = r_prop.json()["id"]

    r_app = c.post(
        f"/api/v3/admin/allocation/runs/{run_id}/decision",
        json={"decision": "APPROVED", "reason": f"Approve real G5 {algorithm}"},
        headers=g5_g6_env["admin_hdr"],
    )
    assert r_app.status_code == 200, r_app.text
    assert r_app.json()["status"] == "APPROVED"

    with get_db() as conn:
        rows = conn.execute(
            "SELECT al.request_line_id, c.quantity "
            "FROM commitments c JOIN allocation_lines al ON al.id = c.allocation_line_id "
            "WHERE al.run_id = ?",
            (run_id,),
        ).fetchall()
    by_line = {int(r["request_line_id"]): int(r["quantity"]) for r in rows}
    assert (by_line.get(rl1, 0), by_line.get(rl2, 0)) == expected_split
    assert reconcile_database().ok is True


def test_g6_t03_real_g5_fifo_order_differs_from_id_order(g5_g6_env):
    """G6-T03: when request_line 2 is approved earlier than 1, G5 FIFO snapshot [2,1] still verifies and approves."""
    c = g5_g6_env["client"]
    _seed_approved_lot(g5_g6_env["donor_id"], g5_g6_env["admin_id"], quantity=4)
    rl1 = _seed_approved_demand(g5_g6_env["r1_id"], g5_g6_env["admin_id"], quantity=4, approved_at="2026-11-20T09:00:00Z")
    rl2 = _seed_approved_demand(g5_g6_env["r2_id"], g5_g6_env["admin_id"], quantity=4, approved_at="2026-11-20T07:00:00Z")

    r_prop = c.post("/api/v3/allocation/runs", json={"algorithm": "A"}, headers=g5_g6_env["admin_hdr"])
    assert r_prop.status_code == 201, r_prop.text
    run_id = r_prop.json()["id"]

    r_app = c.post(
        f"/api/v3/admin/allocation/runs/{run_id}/decision",
        json={"decision": "APPROVED", "reason": "FIFO [2,1] check"},
        headers=g5_g6_env["admin_hdr"],
    )
    assert r_app.status_code == 200, r_app.text

    with get_db() as conn:
        rows = conn.execute(
            "SELECT al.request_line_id, c.quantity "
            "FROM commitments c JOIN allocation_lines al ON al.id = c.allocation_line_id "
            "WHERE al.run_id = ?",
            (run_id,),
        ).fetchall()
    assert [(int(r["request_line_id"]), int(r["quantity"])) for r in rows] == [(rl2, 4)]
    assert rl1 != rl2
    assert reconcile_database().ok is True


@pytest.mark.parametrize("algorithm,alpha", [("A", None), ("B", None), ("C", 0.5)])
def test_g6_t08_real_g5_empty_no_demand_approved_with_zero_commitments(g5_g6_env, algorithm, alpha):
    """G6-T08: real G5 empty run (no_demand) passes strict verification with 0 commitments."""
    c = g5_g6_env["client"]
    _seed_approved_lot(g5_g6_env["donor_id"], g5_g6_env["admin_id"], quantity=4)

    payload = {"algorithm": algorithm}
    if alpha is not None:
        payload["alpha"] = alpha

    r_prop = c.post("/api/v3/allocation/runs", json=payload, headers=g5_g6_env["admin_hdr"])
    assert r_prop.status_code == 201, r_prop.text
    run_id = r_prop.json()["id"]

    r_app = c.post(
        f"/api/v3/admin/allocation/runs/{run_id}/decision",
        json={"decision": "APPROVED", "reason": "Empty operational run"},
        headers=g5_g6_env["admin_hdr"],
    )
    assert r_app.status_code == 200, r_app.text
    with get_db() as conn:
        assert conn.execute("SELECT count(*) FROM commitments").fetchone()[0] == 0
    assert reconcile_database().ok is True


def test_g6_t12_real_g5_same_batch_allows_only_one_approval(g5_g6_env):
    """G6-T12: A, B, C generated by real G5 on the same snapshot share batch_id; at most one may be approved."""
    c = g5_g6_env["client"]
    _seed_approved_lot(g5_g6_env["donor_id"], g5_g6_env["admin_id"], quantity=4)
    _seed_approved_demand(g5_g6_env["r1_id"], g5_g6_env["admin_id"], quantity=4, approved_at="2026-11-20T07:00:00Z")
    _seed_approved_demand(g5_g6_env["r2_id"], g5_g6_env["admin_id"], quantity=4, approved_at="2026-11-20T08:00:00Z")

    run_a = c.post("/api/v3/allocation/runs", json={"algorithm": "A"}, headers=g5_g6_env["admin_hdr"])
    run_b = c.post("/api/v3/allocation/runs", json={"algorithm": "B"}, headers=g5_g6_env["admin_hdr"])
    run_c = c.post("/api/v3/allocation/runs", json={"algorithm": "C", "alpha": 0.2}, headers=g5_g6_env["admin_hdr"])
    assert run_a.status_code == 201 and run_b.status_code == 201 and run_c.status_code == 201

    res_c = c.post(
        f"/api/v3/admin/allocation/runs/{run_c.json()['id']}/decision",
        json={"decision": "APPROVED", "reason": "Pick fair C"},
        headers=g5_g6_env["admin_hdr"],
    )
    assert res_c.status_code == 200, res_c.text

    for competing_id in (run_a.json()["id"], run_b.json()["id"]):
        res = c.post(
            f"/api/v3/admin/allocation/runs/{competing_id}/decision",
            json={"decision": "APPROVED", "reason": "Duplicate batch"},
            headers=g5_g6_env["admin_hdr"],
        )
        assert res.status_code == 409
        assert "BATCH_ALREADY_APPROVED" in res.json()["detail"]

    assert reconcile_database().ok is True