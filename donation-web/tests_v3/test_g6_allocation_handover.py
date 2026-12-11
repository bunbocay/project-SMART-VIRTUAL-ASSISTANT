import itertools
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import app.v3.database as db_mod
from app.v3.auth import create_admin, utc
from app.v3.contracts import AllocationLine, DecisionIn, Proposal, Snapshot
from app.v3.database import get_db
from app.v3.result_service import ResultService, reconcile_database
from app.v3.snapshot import read_snapshot
from app.v3.verification import (
    build_compatibility_graph,
    build_strict_run_config,
    compute_independent_metrics,
    parse_vn_date,
)
from main import app

_BATCH_SEQ = itertools.count(1)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db_mod, "DB_PATH", tmp_path / "test_g6_alloc.db")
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

    create_admin("admin1", "Admin One", "AdminPass123!")
    create_admin("admin2", "Admin Two", "AdminPass123!")

    with TestClient(app) as client:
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

        def login(username, password):
            res = client.post("/api/v3/auth/login", json={"username": username, "password": password})
            assert res.status_code == 200
            return {"Authorization": f"Bearer {res.json()['access_token']}"}, res.json()["user"]["id"]

        a1_hdr, a1_id = login("admin1", "AdminPass123!")
        a2_hdr, a2_id = login("admin2", "AdminPass123!")
        d1_hdr, d1_id = login("donor1", "Password123!")
        d2_hdr, d2_id = login("donor2", "Password123!")
        r1_hdr, r1_id = login("recip1", "Password123!")
        r2_hdr, r2_id = login("recip2", "Password123!")

        yield {
            "client": client,
            "a1_hdr": a1_hdr,
            "a1_id": a1_id,
            "a2_hdr": a2_hdr,
            "a2_id": a2_id,
            "d1_hdr": d1_hdr,
            "d1_id": d1_id,
            "d2_hdr": d2_hdr,
            "d2_id": d2_id,
            "r1_hdr": r1_hdr,
            "r1_id": r1_id,
            "r2_hdr": r2_hdr,
            "r2_id": r2_id,
        }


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
    attrs = attributes if attributes is not None else (
        {"pages": 100, "blank_pages": 100, "paper_size": "A5"} if item_type_id == "NOTEBOOK" else {}
    )
    now = utc()
    with get_db(write=True) as conn:
        df_id = int(
            conn.execute(
                "INSERT INTO donation_forms(donor_id, status, revision) VALUES(?, 'PENDING_REVIEW', 1)",
                (donor_id,),
            ).lastrowid
        )
        dl_id = int(
            conn.execute(
                "INSERT INTO donation_lines("
                "donation_id, line_order, item_type_id, subtype, attributes_json, condition, expiry_date, quantity, approved_quantity"
                ") VALUES(?, 1, ?, ?, ?, ?, ?, ?, ?)",
                (df_id, item_type_id, subtype, json.dumps(attrs), condition, expiry_date, quantity, quantity),
            ).lastrowid
        )
        conn.execute(
            "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason) "
            "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'seed')",
            (df_id, admin_id),
        )
        conn.execute(
            "UPDATE donation_forms SET status='APPROVED', approved_at=?, updated_at=? WHERE id=?",
            (now, now, df_id),
        )
        lot_id = int(
            conn.execute(
                "INSERT INTO inventory_lots("
                "donation_line_id, item_type_id, subtype, attributes_json, condition, expiry_date, approved_quantity"
                ") VALUES(?, ?, ?, ?, ?, ?, ?)",
                (dl_id, item_type_id, subtype, json.dumps(attrs), condition, expiry_date, quantity),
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
    quantity: int = 3,
    token_cost: int | None = None,
    approved_at: str = "2026-11-20T08:00:00Z",
) -> int:
    reqs = requirements or {}
    now = utc()
    with get_db(write=True) as conn:
        cost = (
            int(token_cost)
            if token_cost is not None
            else int(conn.execute("SELECT token_cost FROM item_types WHERE id = ?", (item_type_id,)).fetchone()[0])
        )
        rf_id = int(
            conn.execute(
                "INSERT INTO request_forms(recipient_id, purpose, status, revision) VALUES(?, 'Hoc tap', 'NEEDS_REVIEW', 1)",
                (recipient_id,),
            ).lastrowid
        )
        rl_id = int(
            conn.execute(
                "INSERT INTO request_lines("
                "request_id, line_order, item_type_id, subtype, requirements_json, min_condition, quantity, approved_quantity, token_cost"
                ") VALUES(?, 1, ?, ?, ?, ?, ?, ?, ?)",
                (rf_id, item_type_id, subtype, json.dumps(reqs), min_condition, quantity, quantity, cost),
            ).lastrowid
        )
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period) "
            "VALUES(?, 'HOLD', ?, ?, '2026-11')",
            (rl_id, quantity * cost, f"seed-hold:req:{rf_id}:line:{rl_id}"),
        )
        conn.execute(
            "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason) "
            "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'seed')",
            (rf_id, admin_id),
        )
        conn.execute(
            "UPDATE request_forms SET status='APPROVED', approved_at=?, updated_at=? WHERE id=?",
            (approved_at, now, rf_id),
        )
    return rl_id


def _seed_proposed_run(
    admin_id: int,
    pairs: list[tuple[int, int, int]],
    *,
    algorithm: str = "A",
    batch_id: str | None = None,
    alpha: float | None = None,
    triggered_by: str = "MANUAL",
    solver_override: dict | None = None,
    config_override: dict | None = None,
    metrics_override: dict | None = None,
    snapshot_override: Snapshot | None = None,
    min_expiry_days: int = 7,
) -> int:
    snap = snapshot_override or read_snapshot()
    proposal = Proposal(
        algorithm=algorithm,
        lines=[AllocationLine(lot_id=l, request_line_id=r, quantity=q) for l, r, q in pairs],
    )
    lots_for_line, _ = build_compatibility_graph(snap, parse_vn_date(snap.as_of), min_expiry_days=min_expiry_days)
    comp_pairs = sum(len(v) for v in lots_for_line.values())
    unmatched = sum(1 for v in lots_for_line.values() if not v)

    computed = compute_independent_metrics(
        snap,
        proposal,
        compatible_pairs=comp_pairs,
        unmatched_line_count=unmatched,
        alpha=alpha,
    )
    metrics_dict = metrics_override if metrics_override is not None else computed.to_reported_dict()

    if config_override is not None:
        cfg = config_override
    else:
        cfg = build_strict_run_config(
            snap,
            algorithm=algorithm,
            alpha=alpha,
            min_expiry_days=min_expiry_days,
            metrics=metrics_dict,
            triggered_by=triggered_by if triggered_by in ("MANUAL", "SCHEDULED") else "MANUAL",
            solver_override=solver_override,
        )

    with get_db(write=True) as conn:
        run_id = int(
            conn.execute(
                "INSERT INTO allocation_runs("
                "algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by"
                ") VALUES(?, 'PROPOSED', ?, ?, ?, ?, ?)",
                (algorithm, json.dumps(snap.model_dump()), json.dumps(cfg), json.dumps(metrics_dict), triggered_by, admin_id),
            ).lastrowid
        )
        for lot_id, req_line_id, qty in pairs:
            conn.execute(
                "INSERT INTO allocation_lines(run_id, lot_id, request_line_id, quantity) VALUES(?, ?, ?, ?)",
                (run_id, lot_id, req_line_id, qty),
            )
    return run_id


def test_proposal_does_not_reserve_and_multi_run_preserves_commitments(env):
    """ADR S6 & multi-run invariant: PROPOSED reserves 0; approved commitments persist across runs."""
    c = env["client"]
    lot1 = _seed_approved_lot(env["d1_id"], env["a1_id"], quantity=3)
    req_line = _seed_approved_demand(env["r1_id"], env["a1_id"], quantity=5, token_cost=2)

    run1 = _seed_proposed_run(env["a1_id"], [(lot1, req_line, 3)], algorithm="A")

    # PROPOSED run must NOT reserve supply or demand
    with get_db() as conn:
        assert conn.execute("SELECT available_quantity FROM v_inventory_quantities WHERE id = ?", (lot1,)).fetchone()[0] == 3
        assert conn.execute("SELECT remaining_quantity FROM v_request_quantities WHERE id = ?", (req_line,)).fetchone()[0] == 5

    # Approve Run 1 -> reserves 3 (lot1 avail=0, req remaining=2)
    r_app1 = c.post(
        f"/api/v3/admin/allocation/runs/{run1}/decision",
        json={"decision": "APPROVED", "reason": "Approve wave 1"},
        headers=env["a1_hdr"],
    )
    assert r_app1.status_code == 200
    assert r_app1.json()["status"] == "APPROVED"

    cid1 = c.get("/api/v3/results", headers=env["a1_hdr"]).json()[0]["commitment_id"]
    assert c.post(
        f"/api/v3/commitments/{cid1}/ready",
        json={"event_key": "mrun-ready-1", "quantity": 3, "reason": "ready"},
        headers=env["d1_hdr"],
    ).status_code == 200
    assert c.post(
        f"/api/v3/commitments/{cid1}/receive",
        json={"event_key": "mrun-recv-1", "quantity": 1, "reason": "partial"},
        headers=env["r1_hdr"],
    ).status_code == 200
    assert c.post(
        f"/api/v3/admin/commitments/{cid1}/cancel?mode=REALLOCATE",
        json={"event_key": "mrun-canc-1", "quantity": 1, "reason": "reallocate 1"},
        headers=env["a1_hdr"],
    ).status_code == 200

    # After receive 1 + cancel 1 REALLOCATE: lot1 avail=1, req remaining=3, reserved=1, held=8
    with get_db() as conn:
        assert conn.execute("SELECT available_quantity FROM v_inventory_quantities WHERE id = ?", (lot1,)).fetchone()[0] == 1
        assert conn.execute("SELECT remaining_quantity FROM v_request_quantities WHERE id = ?", (req_line,)).fetchone()[0] == 3
        assert conn.execute("SELECT held FROM v_token_held WHERE request_line_id = ?", (req_line,)).fetchone()[0] == 8

    # Wave 2: new lot2 qty 2 arrives -> Algorithm A allocates lot1(1) + lot2(2) = 3 remaining
    lot2 = _seed_approved_lot(env["d1_id"], env["a1_id"], quantity=2)
    run2 = _seed_proposed_run(env["a1_id"], [(lot1, req_line, 1), (lot2, req_line, 2)], algorithm="A")
    r_app2 = c.post(
        f"/api/v3/admin/allocation/runs/{run2}/decision",
        json={"decision": "APPROVED", "reason": "Approve wave 2"},
        headers=env["a1_hdr"],
    )
    assert r_app2.status_code == 200

    # Commitments from Run 1 and Run 2 both coexist; remaining == 0, held still == 8
    with get_db() as conn:
        assert conn.execute("SELECT remaining_quantity FROM v_request_quantities WHERE id = ?", (req_line,)).fetchone()[0] == 0
        assert conn.execute("SELECT reserved_quantity FROM v_request_quantities WHERE id = ?", (req_line,)).fetchone()[0] == 4
        assert conn.execute("SELECT held FROM v_token_held WHERE request_line_id = ?", (req_line,)).fetchone()[0] == 8
    assert reconcile_database().ok is True


def test_competing_same_batch_alternatives_and_benchmark_blocked(env):
    """ADR S10: only one alternative per batch_id may be approved; BENCHMARK never approvable."""
    c = env["client"]
    lot_id = _seed_approved_lot(env["d1_id"], env["a1_id"], quantity=4)
    rl1 = _seed_approved_demand(env["r1_id"], env["a1_id"], quantity=4, approved_at="2026-11-20T07:00:00Z")
    rl2 = _seed_approved_demand(env["r2_id"], env["a1_id"], quantity=4, approved_at="2026-11-20T08:00:00Z")

    snap = read_snapshot()
    run_a = _seed_proposed_run(env["a1_id"], [(lot_id, rl1, 4)], algorithm="A", batch_id="batch-s10", snapshot_override=snap)
    run_b = _seed_proposed_run(env["a1_id"], [(lot_id, rl1, 2), (lot_id, rl2, 2)], algorithm="B", batch_id="batch-s10", snapshot_override=snap)
    run_bench = _seed_proposed_run(env["a1_id"], [(lot_id, rl1, 4)], algorithm="A", triggered_by="BENCHMARK", snapshot_override=snap)

    # Benchmark blocked
    r_bench = c.post(
        f"/api/v3/admin/allocation/runs/{run_bench}/decision",
        json={"decision": "APPROVED"},
        headers=env["a1_hdr"],
    )
    assert r_bench.status_code == 409
    assert "BENCHMARK_NOT_APPROVABLE" in r_bench.json()["detail"]

    # Approve A -> 200; approving B in same batch -> 409 STALE
    assert c.post(f"/api/v3/admin/allocation/runs/{run_a}/decision", json={"decision": "APPROVED"}, headers=env["a1_hdr"]).status_code == 200
    r_b = c.post(f"/api/v3/admin/allocation/runs/{run_b}/decision", json={"decision": "APPROVED"}, headers=env["a1_hdr"])
    assert r_b.status_code == 409
    assert "BATCH_ALREADY_APPROVED" in r_b.json()["detail"]
    with get_db() as conn:
        assert conn.execute("SELECT status FROM allocation_runs WHERE id = ?", (run_b,)).fetchone()[0] == "STALE"


def test_concurrent_admin_approvals_prevent_oversell(env):
    """Two Admins concurrently approving competing batches cannot oversell supply."""
    lot_id = _seed_approved_lot(env["d1_id"], env["a1_id"], quantity=4)
    rl_id = _seed_approved_demand(env["r1_id"], env["a1_id"], quantity=4)
    snap = read_snapshot()
    run1 = _seed_proposed_run(env["a1_id"], [(lot_id, rl_id, 4)], algorithm="A", snapshot_override=snap)
    run2 = _seed_proposed_run(env["a2_id"], [(lot_id, rl_id, 4)], algorithm="A", snapshot_override=snap)

    def approve_one(run_id, admin_id):
        try:
            ResultService().decide_run(run_id, DecisionIn(decision="APPROVED"), admin_id=admin_id)
            return "APPROVED"
        except Exception as exc:
            return f"ERR:{exc}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(approve_one, run1, env["a1_id"])
        f2 = pool.submit(approve_one, run2, env["a2_id"])
        outcomes = [f1.result(), f2.result()]

    assert outcomes.count("APPROVED") == 1
    assert sum(1 for o in outcomes if o.startswith("ERR:")) == 1
    assert reconcile_database().ok is True


def test_commitment_insert_failure_rolls_back_atomically(env):
    """If inserting a commitment fails mid-way, run stays PROPOSED and zero commitments persist."""
    lot_id = _seed_approved_lot(env["d1_id"], env["a1_id"], quantity=4)
    rl1 = _seed_approved_demand(env["r1_id"], env["a1_id"], quantity=2, approved_at="2026-11-20T07:00:00Z")
    rl2 = _seed_approved_demand(env["r2_id"], env["a1_id"], quantity=2, approved_at="2026-11-20T08:00:00Z")
    run_id = _seed_proposed_run(env["a1_id"], [(lot_id, rl1, 2), (lot_id, rl2, 2)], algorithm="A")

    class FailingCommitService(ResultService):
        def _insert_commitments(self, conn, line_rows, now):
            first = line_rows[0]
            conn.execute(
                "INSERT INTO commitments(allocation_line_id, quantity, created_at, updated_at) VALUES(?, ?, ?, ?)",
                (int(first["id"]), int(first["quantity"]), now, now),
            )
            raise RuntimeError("Simulated DB crash on 2nd commitment")

    with pytest.raises(RuntimeError, match="Simulated DB crash"):
        FailingCommitService().decide_run(run_id, DecisionIn(decision="APPROVED"), admin_id=env["a1_id"])

    with get_db() as conn:
        assert conn.execute("SELECT status FROM allocation_runs WHERE id = ?", (run_id,)).fetchone()[0] == "PROPOSED"
        assert conn.execute("SELECT count(*) FROM commitments").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM audit_events").fetchone()[0] == 0


def test_owner_scoped_results_anti_idor_and_handover_idempotency(env):
    c = env["client"]
    lot_id = _seed_approved_lot(env["d1_id"], env["a1_id"], quantity=3)
    rl_id = _seed_approved_demand(env["r1_id"], env["a1_id"], quantity=3, token_cost=2)
    run_id = _seed_proposed_run(env["a1_id"], [(lot_id, rl_id, 3)], algorithm="A")
    assert c.post(f"/api/v3/admin/allocation/runs/{run_id}/decision", json={"decision": "APPROVED"}, headers=env["a1_hdr"]).status_code == 200

    # Owner filtering: d1/r1/a1 see commitment; d2/r2 see empty list
    assert len(c.get("/api/v3/results", headers=env["d1_hdr"]).json()) == 1
    assert len(c.get("/api/v3/results", headers=env["r1_hdr"]).json()) == 1
    assert c.get("/api/v3/results", headers=env["d2_hdr"]).json() == []
    assert c.get("/api/v3/results", headers=env["r2_hdr"]).json() == []

    cid = c.get("/api/v3/results", headers=env["a1_hdr"]).json()[0]["commitment_id"]

    # Wrong owner gets 404 (anti-IDOR)
    assert c.post(f"/api/v3/commitments/{cid}/ready", json={"event_key": "k1", "quantity": 3, "reason": ""}, headers=env["d2_hdr"]).status_code == 404
    # Receive before READY -> 409
    assert c.post(f"/api/v3/commitments/{cid}/receive", json={"event_key": "k2", "quantity": 1, "reason": ""}, headers=env["r1_hdr"]).status_code == 409

    # Ready exact retry is idempotent; conflicting payload -> 409
    assert c.post(f"/api/v3/commitments/{cid}/ready", json={"event_key": "k-ready", "quantity": 3, "reason": "packed"}, headers=env["d1_hdr"]).status_code == 200
    assert c.post(f"/api/v3/commitments/{cid}/ready", json={"event_key": "k-ready", "quantity": 3, "reason": "packed"}, headers=env["d1_hdr"]).status_code == 200
    assert c.post(f"/api/v3/commitments/{cid}/ready", json={"event_key": "k-ready", "quantity": 3, "reason": "different"}, headers=env["d1_hdr"]).status_code == 409

    # Partial receive 1 then 2; exact retry does not double-consume tokens
    r1 = c.post(f"/api/v3/commitments/{cid}/receive", json={"event_key": "k-recv-1", "quantity": 1, "reason": "p1"}, headers=env["r1_hdr"])
    assert r1.status_code == 200 and r1.json()["received_quantity"] == 1
    r1_dup = c.post(f"/api/v3/commitments/{cid}/receive", json={"event_key": "k-recv-1", "quantity": 1, "reason": "p1"}, headers=env["r1_hdr"])
    assert r1_dup.status_code == 200 and r1_dup.json()["received_quantity"] == 1
    r2 = c.post(f"/api/v3/commitments/{cid}/receive", json={"event_key": "k-recv-2", "quantity": 2, "reason": "p2"}, headers=env["r1_hdr"])
    assert r2.status_code == 200 and r2.json()["received_quantity"] == 3 and r2.json()["reserved_quantity"] == 0

    with get_db() as conn:
        assert conn.execute("SELECT held FROM v_token_held WHERE request_line_id = ?", (rl_id,)).fetchone()[0] == 0
    assert reconcile_database().ok is True