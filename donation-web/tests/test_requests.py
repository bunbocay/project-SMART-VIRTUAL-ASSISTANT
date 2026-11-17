import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import requests as requests_api


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Database tạm thời riêng cho test Recipient; không đụng inventory.db thật."""
    db_path = tmp_path / "test_requests.db"
    schema_path = Path(__file__).resolve().parents[1] / "app" / "db" / "schema.sql"

    with sqlite3.connect(db_path) as conn:
        conn.executescript(schema_path.read_text(encoding="utf-8"))

    @contextmanager
    def test_get_db(*, write=False):
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        if write:
            conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    monkeypatch.setattr(requests_api, "get_db", test_get_db)
    app = FastAPI()
    app.include_router(requests_api.router)

    with TestClient(app) as client:
        yield client, db_path


def valid_payload():
    return {
        "recipient_name": "Đại diện B",
        "organization": "Mái ấm B",
        "lines": [
            {"name": "Balo", "category": "SCHOOL_SUPPLIES", "quantity": 6, "min_condition": "GOOD"},
            {"name": "Áo", "category": "CLOTHING", "quantity": 3, "min_condition": "USABLE"},
        ],
    }


def test_create_request_returns_pending_and_keeps_stock_untouched(env):
    """Phiếu hợp lệ được nhận với PENDING, kể cả khi kho trống; không sinh lô kho."""
    client, db_path = env

    response = client.post("/api/requests/", json=valid_payload())

    assert response.status_code == 201
    data = response.json()
    assert data["id"] == 1
    assert data["recipient_name"] == "Đại diện B"
    assert data["organization"] == "Mái ấm B"
    assert data["accepted_at"]
    assert data["fulfillment_status"] == "PENDING"
    assert [(l["id"], l["line_order"], l["remaining_quantity"], l["allocated_quantity"], l["fulfillment_status"])
            for l in data["lines"]] == [(1, 1, 6, 0, "PENDING"), (2, 2, 3, 0, "PENDING")]
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0


def test_create_request_rejects_invalid_min_condition_and_rolls_back(env):
    """min_condition chỉ GOOD/USABLE; phiếu sai không được lưu một phần."""
    client, db_path = env
    payload = valid_payload()
    payload["lines"][1]["min_condition"] = "NEEDS_REVIEW"

    response = client.post("/api/requests/", json=payload)

    assert response.status_code == 422
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM request_forms").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM request_lines").fetchone()[0] == 0


def test_create_request_rejects_client_supplied_server_fields(env):
    """Frontend không được gửi id hoặc accepted_at; schema strict từ chối."""
    client, _ = env
    payload = valid_payload()
    payload["accepted_at"] = "2026-01-01 00:00:00.000"

    assert client.post("/api/requests/", json=payload).status_code == 422


def test_list_and_detail_return_form_shape(env):
    client, _ = env
    client.post("/api/requests/", json=valid_payload())
    client.post("/api/requests/", json=valid_payload())

    listing = client.get("/api/requests/")
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == [2, 1]

    detail = client.get("/api/requests/1")
    assert detail.status_code == 200
    assert detail.json()["id"] == 1
    assert len(detail.json()["lines"]) == 2


def test_detail_not_found_returns_404(env):
    client, _ = env

    assert client.get("/api/requests/999").status_code == 404
    assert client.get("/api/requests/0").status_code == 422



def test_fulfillment_status_follows_current_run_snapshot(env):
    """Dòng ngoài snapshot = PENDING; trong snapshot cấp 0 = UNFULFILLED; cấp một phần = PARTIAL."""
    client, db_path = env
    client.post("/api/requests/", json=valid_payload())  # request 1: lines 1, 2
    client.post("/api/requests/", json=valid_payload())  # request 2: lines 3, 4

    snapshot = {"as_of": "2026-11-17", "data": {"items": [], "requests": [
        {"request_id": 1, "request_line_id": 1, "line_order": 1, "accepted_at": "2026-11-17 03:01:00.000",
         "name": "Balo", "category": "SCHOOL_SUPPLIES", "quantity": 6, "min_condition": "GOOD"},
        {"request_id": 1, "request_line_id": 2, "line_order": 2, "accepted_at": "2026-11-17 03:01:00.000",
         "name": "Áo", "category": "CLOTHING", "quantity": 3, "min_condition": "USABLE"},
    ]}}
    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO donation_forms(id, donor_name) VALUES (1, 'Donor test')")
        conn.execute(
            "INSERT INTO donation_lines(id, donation_id, line_order, name, category, quantity, condition) "
            "VALUES (1, 1, 1, 'Balo', 'SCHOOL_SUPPLIES', 10, 'GOOD')"
        )
        conn.execute(
            "INSERT INTO items(id, name, category, quantity, condition, status, donation_line_id) "
            "VALUES (1, 'Balo', 'SCHOOL_SUPPLIES', 10, 'GOOD', 'AVAILABLE', 1)"
        )
        conn.execute(
            "INSERT INTO allocation_runs(id, algorithm, is_current, input_snapshot_json) VALUES (1, 'FCFS', 1, ?)",
            (json.dumps(snapshot),),
        )
        conn.execute(
            "INSERT INTO allocation_lines(run_id, item_id, request_line_id, allocated_quantity) VALUES (1, 1, 1, 4)"
        )

    form1 = client.get("/api/requests/1").json()
    assert form1["fulfillment_status"] == "PARTIAL"
    line1, line2 = form1["lines"]
    assert (line1["allocated_quantity"], line1["remaining_quantity"], line1["fulfillment_status"]) == (4, 2, "PARTIAL")
    assert (line2["allocated_quantity"], line2["remaining_quantity"], line2["fulfillment_status"]) == (0, 3, "UNFULFILLED")

    form2 = client.get("/api/requests/2").json()
    assert form2["fulfillment_status"] == "PENDING"
    assert all(line["fulfillment_status"] == "PENDING" for line in form2["lines"])
