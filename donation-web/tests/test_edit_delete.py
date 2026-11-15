import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import edit_delete


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Database riêng cho mỗi bài test: không đụng inventory.db thật."""
    db_path = tmp_path / "test_inventory.db"
    schema_path = Path(__file__).resolve().parents[1] / "app" / "db" / "schema.sql"

    with sqlite3.connect(db_path) as conn:
        conn.executescript(schema_path.read_text(encoding="utf-8"))
        conn.executemany(
            """INSERT INTO items
               (name, category, quantity, condition, status)
               VALUES (?, ?, ?, ?, ?)""",
            [
                ("Quyen vo test", "SCHOOL_SUPPLIES", 20, "GOOD", "AVAILABLE"),
                ("Ao khoac test", "CLOTHING", 10, "USABLE", "AVAILABLE"),
            ],
        )

    @contextmanager
    def test_get_db():
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # Chỉ thay hàm kết nối trong lúc chạy test này.
    monkeypatch.setattr(edit_delete, "get_db", test_get_db)
    app = FastAPI()
    app.include_router(edit_delete.router)

    with TestClient(app) as client:
        yield client, db_path


def read_item(db_path, item_id):
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return dict(row) if row else None


def test_edit_valid_quantity(env):
    client, db_path = env
    response = client.patch("/api/items/1", json={"quantity": 25})
    assert response.status_code == 200
    assert response.json()["quantity"] == 25
    assert response.json()["name"] == "Quyen vo test"
    assert read_item(db_path, 1)["quantity"] == 25
    assert read_item(db_path, 2)["quantity"] == 10


def test_edit_name_trim(env):
    client, db_path = env
    response = client.patch("/api/items/1", json={"name": "  Vo moi  "})
    assert response.status_code == 200
    assert read_item(db_path, 1)["name"] == "Vo moi"
    assert read_item(db_path, 1)["quantity"] == 20


@pytest.mark.parametrize("quantity", [-5, 2.5, "abc", True])
def test_edit_invalid_quantity(env, quantity):
    client, db_path = env
    response = client.patch("/api/items/1", json={"quantity": quantity})
    assert response.status_code == 422
    assert read_item(db_path, 1)["quantity"] == 20


@pytest.mark.parametrize("payload", [{}, {"id": 999}, {"is_active": 0}, {"quantity": None}, {"name": "  "}])
def test_edit_disallowed_payload(env, payload):
    client, db_path = env
    response = client.patch("/api/items/1", json=payload)
    assert response.status_code == 422
    assert read_item(db_path, 1)["quantity"] == 20


def test_edit_missing_item(env):
    client, db_path = env
    response = client.patch("/api/items/99999", json={"quantity": 25})
    assert response.status_code == 404
    assert read_item(db_path, 1)["quantity"] == 20


@pytest.mark.parametrize("payload", [
    {"condition": "UNUSABLE"},
    {"category": "PACKAGED_FOOD"},
    {"expiry_date": "2030-02-30"},
    {"status": "NOT_A_STATUS"},
    {"category": "PACKAGED_FOOD", "expiry_date": "2000-01-01"},
])
def test_edit_invalid_business_rules(env, payload):
    client, db_path = env
    response = client.patch("/api/items/1", json=payload)
    assert response.status_code == 422
    assert read_item(db_path, 1)["category"] == "SCHOOL_SUPPLIES"


def test_soft_delete_and_cannot_edit_deleted(env):
    client, db_path = env
    response = client.delete("/api/items/1")
    assert response.status_code == 204
    assert response.content == b""
    assert read_item(db_path, 1)["is_active"] == 0
    assert read_item(db_path, 2)["is_active"] == 1
    assert client.delete("/api/items/1").status_code == 404
    assert client.patch("/api/items/1", json={"quantity": 30}).status_code == 404
    assert read_item(db_path, 1)["quantity"] == 20
