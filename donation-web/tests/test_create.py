import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Tạo database tạm thời riêng cho việc test Thêm mới."""
    db_path = tmp_path / "test_inventory_create.db"
    schema_path = Path(__file__).resolve().parents[1] / "app" / "db" / "schema.sql"

    # Tạo bảng từ schema.sql nhưng KHÔNG chèn dữ liệu mẫu vì đây là test Thêm mới
    with sqlite3.connect(db_path) as conn:
        conn.executescript(schema_path.read_text(encoding="utf-8"))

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

    # Tráo đổi hàm get_db trong file create.py sang hàm test_get_db giả lập
    monkeypatch.setattr(create, "get_db", test_get_db)
    
    app = FastAPI()
    app.include_router(create.router)

    with TestClient(app) as client:
        yield client, db_path


def test_create_valid_item(env):
    """Test kịch bản lý tưởng: Gửi dữ liệu chuẩn, hệ thống phải lưu và trả về mã 201."""
    client, db_path = env
    
    payload = {
        "name": "Balo hoc sinh",
        "category": "SCHOOL_SUPPLIES",
        "quantity": 50,
        "condition": "GOOD",
        "status": "AVAILABLE"
    }
    
    response = client.post("/api/items/", json=payload)
    
    # Kiểm tra API trả về mã thành công
    assert response.status_code == 201
    
    # Kiểm tra dữ liệu trả về có được cấp ID là 1 hay không
    data = response.json()
    assert data["id"] == 1
    assert data["name"] == "Balo hoc sinh"

    # Chọc thẳng vào Database giả để xem dữ liệu có thực sự được lưu không
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM items WHERE id = 1").fetchone()
        assert dict(row)["quantity"] == 50


def test_create_invalid_food_without_expiry(env):
    """Test kịch bản lỗi logic: Thêm đồ ăn nhưng không nhập hạn sử dụng."""
    client, db_path = env
    
    payload = {
        "name": "Banh my",
        "category": "PACKAGED_FOOD",
        "quantity": 10,
        "condition": "GOOD",
        "status": "AVAILABLE"
        # Cố tình không gửi expiry_date
    }
    
    response = client.post("/api/items/", json=payload)
    
    # Hệ thống phải chặn lại và báo lỗi 422
    assert response.status_code == 422
    
    # Database giả phải vẫn trống trơn, không được lưu lô đồ bị lỗi này
    with sqlite3.connect(db_path) as conn:
        row = conn.execute("SELECT count(*) as total FROM items").fetchone()
        assert row[0] == 0