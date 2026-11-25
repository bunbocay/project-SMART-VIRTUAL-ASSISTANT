import concurrent.futures
import json
import threading

import pytest
from fastapi.testclient import TestClient

import app.v3.database as db_mod
from app.v3.auth import create_admin, utc
from app.v3.contracts import DecisionIn, HandoverIn
from app.v3.database import get_db
from app.v3.result_service import ResultError, ResultService
from app.v3.snapshot import read_snapshot
from main import app


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db_mod, "DB_PATH", tmp_path / "test_g6_handover.db")
    db_mod.initialize()
    create_admin("admin1", "Admin One", "AdminPass123!")
    create_admin("admin2", "Admin Two", "AdminPass123!")
    client = TestClient(app)

    users = {}
    for uname, role in [
        ("donor1", "DONOR"),
        ("donor2", "DONOR"),
        ("recip1", "RECIPIENT"),
        ("recip2", "RECIPIENT"),
    ]:
        r = client.post(
            "/api/v3/auth/register",
            json={"username": uname, "display_name": uname.title(), "password": "Password123!", "role": role},
        )
        assert r.status_code == 201

    for uname, pwd in [
        ("admin1", "AdminPass123!"),
        ("admin2", "AdminPass123!"),
        ("donor1", "Password123!"),
        ("donor2", "Password123!"),
        ("recip1", "Password123!"),
        ("recip2", "Password123!"),
    ]:
        res = client.post("/api/v3/auth/login", json={"username": uname, "password": pwd})
        assert res.status_code == 200
        users[uname] = {
            "id": res.json()["user"]["id"],
            "hdr": {"Authorization": f"Bearer {res.json()['access_token']}"},
        }

    return {"client": client, "users": users}


def _seed_approved_lot(
    donor_id: int,
    admin_id: int,
    *,
    item_type_id: str = "NOTEBOOK",
    subtype: str = "GRID",
    attributes: dict | None = None,
    condition: str = "GOOD",
    expiry_date: str | None = None,
    quantity: int = 5,
) -> int:
    now = utc()
    attrs = attributes if attributes is not None else {"pages": 100, "blank_pages": 100, "paper_size": "A5"}
    with get_db(write=True) as conn:
        fid = int(
            conn.execute(
                "INSERT INTO donation_forms(donor_id, status, revision) VALUES(?, 'PENDING_REVIEW', 1)",
                (donor_id,),
            ).lastrowid
        )
        dlid = int(
            conn.execute(
                "INSERT INTO donation_lines("
                "donation_id, line_order, item_type_id, subtype, attributes_json, condition, expiry_date, quantity, approved_quantity"
                ") VALUES(?, 1, ?, ?, ?, ?, ?, ?, ?)",
                (fid, item_type_id, subtype, json.dumps(attrs), condition, expiry_date, quantity, quantity),
            ).lastrowid
        )
        conn.execute(
            "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason) "
            "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'verified')",
            (fid, admin_id),
        )
        conn.execute(
            "UPDATE donation_forms SET status = 'APPROVED', approved_at = ?, updated_at = ? WHERE id = ?",
            (now, now, fid),
        )
        lot_id = int(
            conn.execute(
                "INSERT INTO inventory_lots("
                "donation_line_id, item_type_id, subtype, attributes_json, condition, expiry_date, approved_quantity"
                ") VALUES(?, ?, ?, ?, ?, ?, ?)",
                (dlid, item_type_id, subtype, json.dumps(attrs), condition, expiry_date, quantity),
            ).lastrowid
        )
    return lot_id


def _seed_approved_demand(
    recipient_id: int,
    admin_id: int,
    *,
    item_type_id: str = "NOTEBOOK",
    subtype: str | None = "GRID",
    requirements: dict | None = None,
    min_condition: str = "USABLE",
    quantity: int = 5,
    token_cost: int = 1,
) -> int:
    now = utc()
    reqs = requirements if requirements is not None else {}
    with get_db(write=True) as conn:
        fid = int(
            conn.execute(
                "INSERT INTO request_forms(recipient_id, purpose, status, revision) VALUES(?, 'Study', 'NEEDS_REVIEW', 1)",
                (recipient_id,),
            ).lastrowid
        )
        rlid = int(
            conn.execute(
                "INSERT INTO request_lines("
                "request_id, line_order, item_type_id, subtype, requirements_json, min_condition, quantity, approved_quantity, token_cost"
                ") VALUES(?, 1, ?, ?, ?, ?, ?, ?, ?)",
                (fid, item_type_id, subtype, json.dumps(reqs), min_condition, quantity, quantity, token_cost),
            ).lastrowid
        )
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period) "
            "VALUES(?, 'HOLD', ?, ?, '2026-11')",
            (rlid, quantity * token_cost, f"seed-hold:{fid}:{rlid}"),
        )
        conn.execute(
            "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason) "
            "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'verified')",
            (fid, admin_id),
        )
        conn.execute(
            "UPDATE request_forms SET status = 'APPROVED', approved_at = ?, updated_at = ? WHERE id = ?",
            (now, now, fid),
        )
    return rlid


def _seed_proposed_run(
    admin_id: int,
    lines: list[tuple[int, int, int]],
    *,
    algorithm: str = "A",
    triggered_by: str = "MANUAL",
    config: dict | None = None,
    metrics: dict | None = None,
    snapshot_override: dict | None = None,
) -> int:
    snap = snapshot_override if snapshot_override is not None else read_snapshot().model_dump()
    with get_db(write=True) as conn:
        run_id = int(
            conn.execute(
                "INSERT INTO allocation_runs("
                "algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by"
                ") VALUES(?, 'PROPOSED', ?, ?, ?, ?, ?)",
                (
                    algorithm,
                    json.dumps(snap),
                    json.dumps(config or {"algorithm": algorithm}),
                    json.dumps(metrics or {}),
                    triggered_by,
                    admin_id,
                ),
            ).lastrowid
        )
        for lot_id, req_line_id, qty in lines:
            conn.execute(
                "INSERT INTO allocation_lines(run_id, lot_id, request_line_id, quantity) VALUES(?, ?, ?, ?)",
                (run_id, lot_id, req_line_id, qty),
            )
    return run_id


def test_deterministic_arithmetic_and_multi_run_handover_flow(env):
    """Matches 05_KE_HOACH_TEST_NGHIEM_THU.md arithmetic example (T22 + T23)."""
    c = env["client"]
    u = env["users"]
    lot_id = _seed_approved_lot(u["donor1"]["id"], u["admin1"]["id"], quantity=5)
    req_line_id = _seed_approved_demand(u["recip1"]["id"], u["admin1"]["id"], quantity=5, token_cost=1)

    # Proposal 3: before approval, available=5 and remaining=5
    run1 = _seed_proposed_run(u["admin1"]["id"], [(lot_id, req_line_id, 3)])
    with get_db() as conn:
        assert conn.execute("SELECT available_quantity FROM v_inventory_quantities WHERE id=?", (lot_id,)).fetchone()[0] == 5
        assert conn.execute("SELECT remaining_quantity FROM v_request_quantities WHERE id=?", (req_line_id,)).fetchone()[0] == 5

    # Approve 3 -> reserved=3, available=2, remaining=2
    r_app = c.post(
        f"/api/v3/admin/allocation/runs/{run1}/decision",
        json={"decision": "APPROVED", "reason": "ok"},
        headers=u["admin1"]["hdr"],
    )
    assert r_app.status_code == 200
    assert r_app.json()["status"] == "APPROVED"

    with get_db() as conn:
        assert conn.execute("SELECT available_quantity FROM v_inventory_quantities WHERE id=?", (lot_id,)).fetchone()[0] == 2
        assert conn.execute("SELECT remaining_quantity FROM v_request_quantities WHERE id=?", (req_line_id,)).fetchone()[0] == 2

    # Results visibility scoped strictly by owner (no PII leak)
    d1_res = c.get("/api/v3/results", headers=u["donor1"]["hdr"]).json()
    d2_res = c.get("/api/v3/results", headers=u["donor2"]["hdr"]).json()
    r1_res = c.get("/api/v3/results", headers=u["recip1"]["hdr"]).json()
    r2_res = c.get("/api/v3/results", headers=u["recip2"]["hdr"]).json()
    assert len(d1_res) == 1 and len(r1_res) == 1
    assert d2_res == [] and r2_res == []
    cid = d1_res[0]["commitment_id"]

    # Receive before ready -> 409
    early_recv = c.post(
        f"/api/v3/commitments/{cid}/receive",
        json={"event_key": "recv-early", "quantity": 1, "reason": ""},
        headers=u["recip1"]["hdr"],
    )
    assert early_recv.status_code == 409

    # Wrong donor/recipient -> 404 anti-IDOR
    assert (
        c.post(
            f"/api/v3/commitments/{cid}/ready",
            json={"event_key": "wrong-d", "quantity": 3, "reason": ""},
            headers=u["donor2"]["hdr"],
        ).status_code
        == 404
    )
    assert (
        c.post(
            f"/api/v3/commitments/{cid}/receive",
            json={"event_key": "wrong-r", "quantity": 1, "reason": ""},
            headers=u["recip2"]["hdr"],
        ).status_code
        == 404
    )

    # Partial ready blocked until ADR09 (422), full ready succeeds (200)
    assert (
        c.post(
            f"/api/v3/commitments/{cid}/ready",
            json={"event_key": "partial-ready", "quantity": 1, "reason": ""},
            headers=u["donor1"]["hdr"],
        ).status_code
        == 422
    )
    ok_ready = c.post(
        f"/api/v3/commitments/{cid}/ready",
        json={"event_key": "ready-1", "quantity": 3, "reason": "Packed"},
        headers=u["donor1"]["hdr"],
    )
    assert ok_ready.status_code == 200 and ok_ready.json()["ready_at"] is not None

    # Idempotent retry of ready returns 200; same event_key with different qty -> 409
    assert (
        c.post(
            f"/api/v3/commitments/{cid}/ready",
            json={"event_key": "ready-1", "quantity": 3, "reason": "Packed"},
            headers=u["donor1"]["hdr"],
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"/api/v3/commitments/{cid}/ready",
            json={"event_key": "ready-1", "quantity": 2, "reason": "Packed"},
            headers=u["donor1"]["hdr"],
        ).status_code
        == 409
    )

    # Receive 1 -> reserved=2, received=1, available=2, remaining=2, token held 5 -> 4
    recv1 = c.post(
        f"/api/v3/commitments/{cid}/receive",
        json={"event_key": "recv-1", "quantity": 1, "reason": "Got 1"},
        headers=u["recip1"]["hdr"],
    )
    assert recv1.status_code == 200
    assert recv1.json()["received_quantity"] == 1
    assert recv1.json()["reserved_quantity"] == 2

    # Idempotent retry of receive does NOT double-settle tokens
    recv1_retry = c.post(
        f"/api/v3/commitments/{cid}/receive",
        json={"event_key": "recv-1", "quantity": 1, "reason": "Got 1"},
        headers=u["recip1"]["hdr"],
    )
    assert recv1_retry.status_code == 200
    with get_db() as conn:
        assert conn.execute("SELECT held FROM v_token_held WHERE request_line_id=?", (req_line_id,)).fetchone()[0] == 4
        assert conn.execute("SELECT available_quantity FROM v_inventory_quantities WHERE id=?", (lot_id,)).fetchone()[0] == 2
        assert conn.execute("SELECT remaining_quantity FROM v_request_quantities WHERE id=?", (req_line_id,)).fetchone()[0] == 2

    # Cancel 1 with both supply & demand open -> reserved=1, received=1, available=3, remaining=3; token still held (4)
    canc1 = c.post(
        f"/api/v3/admin/commitments/{cid}/cancel",
        json={"event_key": "canc-1", "quantity": 1, "reason": "Reschedule 1 unit"},
        headers=u["admin1"]["hdr"],
    )
    assert canc1.status_code == 200
    assert canc1.json()["cancelled_quantity"] == 1
    assert canc1.json()["reserved_quantity"] == 1
    with get_db() as conn:
        assert conn.execute("SELECT available_quantity FROM v_inventory_quantities WHERE id=?", (lot_id,)).fetchone()[0] == 3
        assert conn.execute("SELECT remaining_quantity FROM v_request_quantities WHERE id=?", (req_line_id,)).fetchone()[0] == 3
        assert conn.execute("SELECT held FROM v_token_held WHERE request_line_id=?", (req_line_id,)).fetchone()[0] == 4

    # Run 2 allocates the remaining 3 without losing Run 1 history
    run2 = _seed_proposed_run(u["admin1"]["id"], [(lot_id, req_line_id, 3)])
    r_app2 = c.post(
        f"/api/v3/admin/allocation/runs/{run2}/decision",
        json={"decision": "APPROVED"},
        headers=u["admin1"]["hdr"],
    )
    assert r_app2.status_code == 200
    assert len(c.get("/api/v3/results", headers=u["admin1"]["hdr"]).json()) == 2


def test_benchmark_run_and_batch_alternatives_blocked(env):
    c = env["client"]
    u = env["users"]
    lot_id = _seed_approved_lot(u["donor1"]["id"], u["admin1"]["id"], quantity=5)
    req_line_id = _seed_approved_demand(u["recip1"]["id"], u["admin1"]["id"], quantity=5)

    bench = _seed_proposed_run(u["admin1"]["id"], [(lot_id, req_line_id, 2)], triggered_by="BENCHMARK")
    res_b = c.post(
        f"/api/v3/admin/allocation/runs/{bench}/decision",
        json={"decision": "APPROVED"},
        headers=u["admin1"]["hdr"],
    )
    assert res_b.status_code == 409
    assert "BENCHMARK_NOT_APPROVABLE" in res_b.json()["detail"]

    # Two competing proposals from the same batch_id
    run_a = _seed_proposed_run(
        u["admin1"]["id"], [(lot_id, req_line_id, 2)], algorithm="A", config={"algorithm": "A", "batch_id": "2026-11-25T18:00"}
    )
    run_b = _seed_proposed_run(
        u["admin1"]["id"], [(lot_id, req_line_id, 2)], algorithm="B", config={"algorithm": "B", "batch_id": "2026-11-25T18:00"}
    )
    assert (
        c.post(
            f"/api/v3/admin/allocation/runs/{run_a}/decision",
            json={"decision": "APPROVED"},
            headers=u["admin1"]["hdr"],
        ).status_code
        == 200
    )
    res_second = c.post(
        f"/api/v3/admin/allocation/runs/{run_b}/decision",
        json={"decision": "APPROVED"},
        headers=u["admin1"]["hdr"],
    )
    assert res_second.status_code == 409
    assert "BATCH_ALREADY_APPROVED" in res_second.json()["detail"]
    with get_db() as conn:
        assert conn.execute("SELECT status FROM allocation_runs WHERE id=?", (run_b,)).fetchone()[0] == "STALE"


def test_stale_inventory_between_propose_and_approve_marks_stale_and_creates_no_commitments(env):
    c = env["client"]
    u = env["users"]
    lot_id = _seed_approved_lot(u["donor1"]["id"], u["admin1"]["id"], quantity=5)
    req_line_id = _seed_approved_demand(u["recip1"]["id"], u["admin1"]["id"], quantity=5)
    run_id = _seed_proposed_run(u["admin1"]["id"], [(lot_id, req_line_id, 4)])

    # Withdraw 3 units before Admin approves -> only 2 left live
    with get_db(write=True) as conn:
        conn.execute("UPDATE inventory_lots SET withdrawn_quantity = 3 WHERE id = ?", (lot_id,))

    res = c.post(
        f"/api/v3/admin/allocation/runs/{run_id}/decision",
        json={"decision": "APPROVED"},
        headers=u["admin1"]["hdr"],
    )
    assert res.status_code == 409
    assert "STALE_SUPPLY" in res.json()["detail"]

    with get_db() as conn:
        assert conn.execute("SELECT status FROM allocation_runs WHERE id=?", (run_id,)).fetchone()[0] == "STALE"
        assert conn.execute("SELECT count(*) FROM commitments").fetchone()[0] == 0


def test_concurrent_admin_approvals_and_rollback_on_later_line_failure(env):
    u = env["users"]
    lot1 = _seed_approved_lot(u["donor1"]["id"], u["admin1"]["id"], quantity=5)
    lot2 = _seed_approved_lot(u["donor2"]["id"], u["admin1"]["id"], quantity=5)
    req1 = _seed_approved_demand(u["recip1"]["id"], u["admin1"]["id"], quantity=4)
    req2 = _seed_approved_demand(u["recip2"]["id"], u["admin1"]["id"], quantity=4)

    # 1. Atomic rollback when inserting the 2nd commitment fails
    run_fail = _seed_proposed_run(u["admin1"]["id"], [(lot1, req1, 2), (lot2, req2, 2)])

    class FailingSecondCommitment(ResultService):
        def _insert_commitments(self, conn, line_rows, now):
            first = line_rows[0]
            conn.execute(
                "INSERT INTO commitments(allocation_line_id, quantity, created_at, updated_at) VALUES(?, ?, ?, ?)",
                (int(first["id"]), int(first["quantity"]), now, now),
            )
            raise RuntimeError("Simulated failure on 2nd commitment")

    with pytest.raises(RuntimeError, match="Simulated failure"):
        FailingSecondCommitment().decide_run(run_fail, DecisionIn(decision="APPROVED"), admin_id=u["admin1"]["id"])

    with get_db() as conn:
        assert conn.execute("SELECT status FROM allocation_runs WHERE id=?", (run_fail,)).fetchone()[0] == "PROPOSED"
        assert conn.execute("SELECT count(*) FROM commitments").fetchone()[0] == 0

    # 2. Two Admins concurrently approving two runs competing for the SAME lot1 (qty 5)
    run_c1 = _seed_proposed_run(u["admin1"]["id"], [(lot1, req1, 4)])
    run_c2 = _seed_proposed_run(u["admin2"]["id"], [(lot1, req2, 4)])

    svc = ResultService()
    barrier = threading.Barrier(2)

    def attempt(rid: int, aid: int):
        barrier.wait()
        try:
            out = svc.decide_run(rid, DecisionIn(decision="APPROVED"), admin_id=aid)
            return ("OK", out.status)
        except ResultError as exc:
            return ("ERR", exc.code)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(attempt, run_c1, u["admin1"]["id"])
        f2 = pool.submit(attempt, run_c2, u["admin2"]["id"])
        outcomes = sorted([f1.result(), f2.result()])

    assert outcomes == [("ERR", "STALE_SUPPLY"), ("OK", "APPROVED")]
    with get_db() as conn:
        assert conn.execute("SELECT count(*) FROM commitments").fetchone()[0] == 1
        assert conn.execute("SELECT available_quantity FROM v_inventory_quantities WHERE id=?", (lot1,)).fetchone()[0] == 1


def test_cancel_with_demand_cancellation_releases_tokens_atomically(env):
    u = env["users"]
    lot_id = _seed_approved_lot(u["donor1"]["id"], u["admin1"]["id"], quantity=5)
    req_line_id = _seed_approved_demand(u["recip1"]["id"], u["admin1"]["id"], quantity=3, token_cost=2)
    run_id = _seed_proposed_run(u["admin1"]["id"], [(lot_id, req_line_id, 3)])

    svc = ResultService()
    svc.decide_run(run_id, DecisionIn(decision="APPROVED"), admin_id=u["admin1"]["id"])
    cid = svc.list_results(
        type("U", (), {"id": u["admin1"]["id"], "role": "ADMIN"})()  # simple role stub
    )[0].commitment_id

    # Cancel 2 units AND cancel demand -> releases 2 * 2 = 4 held tokens (6 -> 2)
    res = svc.cancel_commitment(
        cid,
        HandoverIn(event_key="canc-dem-1", quantity=2, reason="Recipient withdrew demand"),
        admin_id=u["admin1"]["id"],
        cancel_demand=True,
    )
    assert res.cancelled_quantity == 2
    assert res.reserved_quantity == 1
    with get_db() as conn:
        assert conn.execute("SELECT held FROM v_token_held WHERE request_line_id=?", (req_line_id,)).fetchone()[0] == 2
        assert conn.execute("SELECT remaining_quantity FROM v_request_quantities WHERE id=?", (req_line_id,)).fetchone()[0] == 0
        assert conn.execute("SELECT available_quantity FROM v_inventory_quantities WHERE id=?", (lot_id,)).fetchone()[0] == 4