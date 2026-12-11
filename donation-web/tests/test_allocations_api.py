"""Integration tests for TV4 Allocation Run & Storage API (API01-API16)."""
from datetime import date
import json
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.common.contracts import AllocationInput
from app.db import database as db
import app.api.allocations as allocations_module
from app.services.verification import AllocationVerificationError
from legacy_main import app


@pytest.fixture
def local_db(tmp_path, monkeypatch):
    path = tmp_path / "test_tv4.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    db._init_database()
    return path


def _seed_sample_data(conn: sqlite3.Connection, *, as_of_str: str = "2026-11-17"):
    conn.execute("INSERT INTO donation_forms(id, donor_name) VALUES (1, 'Donor A')")
    items = [
        (1, 1, 1, "Balo", "SCHOOL_SUPPLIES", 5, "GOOD", "AVAILABLE", None, 1),
        (2, 1, 2, "Balo", "SCHOOL_SUPPLIES", 4, "USABLE", "AVAILABLE", None, 1),
        (3, 1, 3, "Mì gói", "PACKAGED_FOOD", 10, "GOOD", "BLOCKED", "2026-11-15", 1),
        (4, 1, 4, "Nước suối", "BEVERAGE", 6, "GOOD", "AVAILABLE", as_of_str, 1),
        (5, 1, 5, "Áo ấm", "CLOTHING", 3, "GOOD", "AVAILABLE", None, 1),
    ]
    for item_id, don_id, order, name, cat, qty, cond, status, exp, active in items:
        conn.execute(
            """
            INSERT INTO donation_lines(id, donation_id, line_order, name, category, quantity, condition, expiry_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (item_id, don_id, order, name, cat, qty, cond, exp),
        )
        conn.execute(
            """
            INSERT INTO items(id, name, category, quantity, condition, status, expiry_date, is_active, donation_line_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (item_id, name, cat, qty, cond, status, exp, active, item_id),
        )

    conn.execute(
        "INSERT INTO request_forms(id, recipient_name, organization, accepted_at) VALUES (1, 'Rep 1', 'Org 1', '2026-11-16 10:00:00.000')"
    )
    conn.execute(
        "INSERT INTO request_forms(id, recipient_name, organization, accepted_at) VALUES (2, 'Rep 2', 'Org 2', '2026-11-16 10:01:00.000')"
    )
    requests = [
        (1, 1, 1, "Balo", "SCHOOL_SUPPLIES", 6, "USABLE"),
        (2, 2, 1, "Balo", "SCHOOL_SUPPLIES", 5, "GOOD"),
        (3, 2, 2, "Mì gói", "PACKAGED_FOOD", 2, "USABLE"),
    ]
    for rl_id, req_id, order, name, cat, qty, min_cond in requests:
        conn.execute(
            """
            INSERT INTO request_lines(id, request_id, line_order, name, category, quantity, min_condition)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (rl_id, req_id, order, name, cat, qty, min_cond),
        )


def test_api01_get_current_before_any_run(local_db):
    client = TestClient(app)
    resp = client.get("/api/allocations/current")
    assert resp.status_code == 200
    assert resp.json() == {"run": None}


def test_api02_and_api15_and_api16_post_run_and_snapshot_format(local_db, monkeypatch):
    monkeypatch.setattr(allocations_module, "vietnam_today", lambda: date(2026, 11, 17))
    with db.get_db(write=True) as conn:
        _seed_sample_data(conn)

    client = TestClient(app)
    resp = client.post("/api/allocations/run", json={"algorithm": "FCFS"})
    assert resp.status_code == 201
    run = resp.json()["run"]
    assert run["id"] == 1
    assert run["algorithm"] == "FCFS"
    assert run["is_current"] == 1
    assert run["lines"] == [
        {"item_id": 1, "request_line_id": 1, "allocated_quantity": 5},
        {"item_id": 2, "request_line_id": 1, "allocated_quantity": 1},
    ]
    assert run["totals"] == {
        "requested_quantity": 13,
        "allocated_quantity": 6,
        "remaining_quantity": 7,
    }
    statuses = {r["request_line_id"]: r["fulfillment_status"] for r in run["requests"]}
    assert statuses == {1: "FULFILLED", 2: "UNFULFILLED", 3: "UNFULFILLED"}

    with db.get_db() as conn:
        raw_json = conn.execute(
            "SELECT input_snapshot_json FROM allocation_runs WHERE id = 1"
        ).fetchone()[0]
        wrapper = json.loads(raw_json)
        assert wrapper["as_of"] == "2026-11-17"
        assert isinstance(wrapper["data"], dict)
        validated = AllocationInput.model_validate(wrapper["data"])
        assert len(validated.items) == 5
        assert len(validated.requests) == 3


def test_api03_rerun_same_snapshot_preserves_history_and_single_current(
    local_db, monkeypatch
):
    monkeypatch.setattr(allocations_module, "vietnam_today", lambda: date(2026, 11, 17))
    with db.get_db(write=True) as conn:
        _seed_sample_data(conn)

    client = TestClient(app)
    r1 = client.post("/api/allocations/run", json={"algorithm": "FCFS"}).json()["run"]
    r2 = client.post("/api/allocations/run", json={"algorithm": "FCFS"}).json()["run"]

    assert r1["id"] == 1 and r2["id"] == 2
    assert r1["totals"] == r2["totals"]
    assert r1["lines"] == r2["lines"]

    inv = client.get("/api/items/").json()["items"]
    by_id = {row["id"]: row for row in inv}
    assert (by_id[1]["quantity"], by_id[1]["reserved_quantity"], by_id[1]["available_quantity"]) == (5, 5, 0)
    assert (by_id[2]["quantity"], by_id[2]["reserved_quantity"], by_id[2]["available_quantity"]) == (4, 1, 3)

    runs_resp = client.get("/api/allocations/runs").json()
    assert runs_resp["total"] == 2
    currents = [r["is_current"] for r in runs_resp["items"]]
    assert currents == [1, 0]


def test_api04_and_api08_history_isolated_from_new_requests(local_db, monkeypatch):
    monkeypatch.setattr(allocations_module, "vietnam_today", lambda: date(2026, 11, 17))
    with db.get_db(write=True) as conn:
        _seed_sample_data(conn)

    client = TestClient(app)
    client.post("/api/allocations/run", json={"algorithm": "FCFS"})

    with db.get_db(write=True) as conn:
        conn.execute(
            "INSERT INTO request_forms(id, recipient_name, organization, accepted_at) VALUES (3, 'Rep 3', 'Org 3', '2026-11-17 09:00:00.000')"
        )
        conn.execute(
            "INSERT INTO request_lines(id, request_id, line_order, name, category, quantity, min_condition) VALUES (4, 3, 1, 'Áo ấm', 'CLOTHING', 2, 'GOOD')"
        )

    current = client.get("/api/allocations/current").json()["run"]
    assert len(current["requests"]) == 3
    assert current["totals"]["requested_quantity"] == 13

    run2 = client.post("/api/allocations/run", json={"algorithm": "FCFS"}).json()["run"]
    assert len(run2["requests"]) == 4
    assert run2["totals"]["requested_quantity"] == 15

    hist1 = client.get("/api/allocations/runs/1").json()["run"]
    assert hist1["id"] == 1
    assert hist1["is_current"] == 0
    assert len(hist1["requests"]) == 3
    assert hist1["totals"]["requested_quantity"] == 13


def test_api05_zero_allocation_run_succeeds(local_db, monkeypatch):
    monkeypatch.setattr(allocations_module, "vietnam_today", lambda: date(2026, 11, 17))
    with db.get_db(write=True) as conn:
        conn.execute(
            "INSERT INTO request_forms(id, recipient_name, organization, accepted_at) VALUES (1, 'Rep', 'Org', '2026-11-16 10:00:00')"
        )
        conn.execute(
            "INSERT INTO request_lines(id, request_id, line_order, name, category, quantity, min_condition) VALUES (1, 1, 1, 'Chăn ấm', 'OTHER', 5, 'GOOD')"
        )

    client = TestClient(app)
    resp = client.post("/api/allocations/run", json={"algorithm": "FCFS"})
    assert resp.status_code == 201
    run = resp.json()["run"]
    assert run["lines"] == []
    assert len(run["requests"]) == 1
    assert run["requests"][0]["fulfillment_status"] == "UNFULFILLED"
    assert run["totals"] == {
        "requested_quantity": 5,
        "allocated_quantity": 0,
        "remaining_quantity": 5,
    }


def test_api06_and_api07_rollback_on_verifier_or_db_error(local_db, monkeypatch):
    monkeypatch.setattr(allocations_module, "vietnam_today", lambda: date(2026, 11, 17))
    with db.get_db(write=True) as conn:
        _seed_sample_data(conn)

    client = TestClient(app)
    first_run = client.post("/api/allocations/run", json={"algorithm": "FCFS"}).json()["run"]
    assert first_run["id"] == 1

    def _broken_verifier(*args, **kwargs):
        raise AllocationVerificationError("Simulated verification failure")

    monkeypatch.setattr(allocations_module, "verify_allocation", _broken_verifier)
    bad_resp = client.post("/api/allocations/run", json={"algorithm": "FCFS"})
    assert bad_resp.status_code == 422

    runs = client.get("/api/allocations/runs").json()
    assert runs["total"] == 1
    assert runs["items"][0]["id"] == 1
    assert runs["items"][0]["is_current"] == 1


def test_api09_and_api10_not_found_and_validation_errors(local_db):
    client = TestClient(app)
    assert client.get("/api/allocations/runs/999").status_code == 404
    assert client.post("/api/allocations/run", json={"algorithm": "GREEDY"}).status_code == 422
    assert (
        client.post(
            "/api/allocations/run", json={"algorithm": "FCFS", "extra": 123}
        ).status_code
        == 422
    )


def test_api11_expiry_boundary_on_as_of_date(local_db, monkeypatch):
    with db.get_db(write=True) as conn:
        conn.execute(
            "INSERT INTO items(id, name, category, quantity, condition, status, expiry_date, is_active) VALUES (1, 'Sữa tươi', 'BEVERAGE', 5, 'GOOD', 'AVAILABLE', '2026-11-17', 1)"
        )
        conn.execute(
            "INSERT INTO request_forms(id, recipient_name, organization, accepted_at) VALUES (1, 'Rep', 'Org', '2026-11-16 10:00:00')"
        )
        conn.execute(
            "INSERT INTO request_lines(id, request_id, line_order, name, category, quantity, min_condition) VALUES (1, 1, 1, 'Sữa tươi', 'BEVERAGE', 3, 'USABLE')"
        )

    client = TestClient(app)
    monkeypatch.setattr(allocations_module, "vietnam_today", lambda: date(2026, 11, 17))
    r_valid = client.post("/api/allocations/run", json={"algorithm": "FCFS"}).json()["run"]
    assert r_valid["totals"]["allocated_quantity"] == 3

    monkeypatch.setattr(allocations_module, "vietnam_today", lambda: date(2026, 11, 18))
    r_expired = client.post("/api/allocations/run", json={"algorithm": "FCFS"}).json()["run"]
    assert r_expired["totals"]["allocated_quantity"] == 0


def test_api13_patch_and_delete_frozen_lot_returns_409(local_db, monkeypatch):
    monkeypatch.setattr(allocations_module, "vietnam_today", lambda: date(2026, 11, 17))
    with db.get_db(write=True) as conn:
        _seed_sample_data(conn)

    client = TestClient(app)
    client.post("/api/allocations/run", json={"algorithm": "FCFS"})

    assert client.patch("/api/items/1", json={"quantity": 10}).status_code == 409
    assert client.delete("/api/items/1").status_code == 409

    assert client.patch("/api/items/5", json={"quantity": 10}).status_code == 200