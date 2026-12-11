"""Test TV1 Donor API: POST/GET /api/donations/ (V2 contract)."""
import re
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import app.api.donations as donations_module
from app.common.contracts import InventoryLot, is_allocatable_lot, vietnam_today
from app.db import database as db
from legacy_main import app

TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(\.\d+)?$")


@pytest.fixture
def local_db(tmp_path, monkeypatch):
    """DB riêng cho từng test, không đụng data/inventory.db."""
    path = tmp_path / "test_donations.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    db._init_database()
    return path


@pytest.fixture
def client(local_db):
    return TestClient(app)


def line(**overrides):
    base = {
        "name": "Balo",
        "category": "SCHOOL_SUPPLIES",
        "quantity": 5,
        "condition": "GOOD",
        "expiry_date": None,
    }
    base.update(overrides)
    return base


def donation(*lines, donor_name="Nguyễn Văn A"):
    return {"donor_name": donor_name, "lines": list(lines) or [line()]}


def count(table):
    with db.get_db() as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def counts():
    return (count("donation_forms"), count("donation_lines"), count("items"))


def day(offset=0):
    return (vietnam_today() + timedelta(days=offset)).isoformat()


# ---------------------------------------------------------------- POST: thành công


def test_valid_two_line_donation_creates_form_lines_and_lots(client):
    payload = donation(
        line(name="Balo", quantity=10, condition="GOOD"),
        line(name="Áo", category="CLOTHING", quantity=5, condition="USABLE"),
    )
    resp = client.post("/api/donations/", json=payload)

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["id"] == 1
    assert body["donor_name"] == "Nguyễn Văn A"
    assert TIMESTAMP_RE.match(body["accepted_at"])
    assert [l["line_order"] for l in body["lines"]] == [1, 2]
    assert [l["name"] for l in body["lines"]] == ["Balo", "Áo"]
    assert [l["quantity"] for l in body["lines"]] == [10, 5]
    assert set(body["lines"][0]) == {
        "id", "line_order", "name", "category", "quantity",
        "condition", "expiry_date", "item_id",
    }

    # 1 form, 2 lines, 2 lots
    assert counts() == (1, 2, 2)
    with db.get_db() as conn:
        rows = conn.execute(
            """SELECT i.id AS item_id, i.name, i.quantity, i.condition, i.status,
                      i.is_active, i.donation_line_id, l.id AS line_id, l.donation_id
               FROM items i JOIN donation_lines l ON l.id = i.donation_line_id
               ORDER BY l.line_order"""
        ).fetchall()
    assert len(rows) == 2
    for api_line, row in zip(body["lines"], rows):
        assert api_line["item_id"] == row["item_id"]
        assert api_line["id"] == row["line_id"]
        assert row["donation_id"] == body["id"]
        assert row["is_active"] == 1
        assert row["status"] == "AVAILABLE"
    assert [r["quantity"] for r in rows] == [10, 5]


def test_post_response_matches_get_detail(client):
    posted = client.post("/api/donations/", json=donation(line(), line(name="Vở", quantity=20))).json()
    fetched = client.get(f"/api/donations/{posted['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == posted


def test_names_are_normalised_and_diacritics_kept(client):
    resp = client.post(
        "/api/donations/",
        json=donation(line(name="  Vở   học  sinh "), donor_name="  Nguyễn   Văn A  "),
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["donor_name"] == "Nguyễn Văn A"
    assert body["lines"][0]["name"] == "Vở học sinh"


def test_same_item_in_one_form_makes_separate_lots(client):
    """Mỗi dòng một lô riêng, không gộp theo tên."""
    resp = client.post("/api/donations/", json=donation(line(quantity=3), line(quantity=4)))
    assert resp.status_code == 201
    ids = [l["item_id"] for l in resp.json()["lines"]]
    assert len(set(ids)) == 2
    assert counts() == (1, 2, 2)


def test_two_donations_get_distinct_ids(client):
    a = client.post("/api/donations/", json=donation()).json()
    b = client.post("/api/donations/", json=donation()).json()
    assert a["id"] != b["id"]
    assert a["lines"][0]["item_id"] != b["lines"][0]["item_id"]
    assert counts() == (2, 2, 2)


# ---------------------------------------------------------------- POST: lỗi và rollback


def _bad_lines():
    return {
        "quantity 0": line(quantity=0),
        "quantity âm": line(quantity=-1),
        "quantity chuỗi": line(quantity="5"),
        "quantity thập phân": line(quantity=5.5),
        "quantity boolean": line(quantity=True),
        "category lạ": line(category="TOYS"),
        "condition lạ": line(condition="PERFECT"),
        "ngày không có thật": line(category="PACKAGED_FOOD", expiry_date="2026-02-30"),
        "ngày sai định dạng": line(category="PACKAGED_FOOD", expiry_date="17/11/2026"),
        "tên rỗng": line(name="   "),
        "tên quá 100 ký tự": line(name="a" * 101),
        "thiếu category": {k: v for k, v in line().items() if k != "category"},
        "trường lạ": line(status="AVAILABLE"),
    }


@pytest.mark.parametrize("case", list(_bad_lines()))
def test_invalid_second_line_returns_422_and_saves_nothing(client, case):
    bad = _bad_lines()[case]
    resp = client.post("/api/donations/", json=donation(line(), bad))
    assert resp.status_code == 422, resp.text
    assert counts() == (0, 0, 0)


@pytest.mark.parametrize(
    "payload",
    [
        {"donor_name": "A", "lines": []},
        {"donor_name": "A"},
        {"lines": [line()]},
        {"donor_name": "   ", "lines": [line()]},
        {"donor_name": "A" * 101, "lines": [line()]},
        {"donor_name": 123, "lines": [line()]},
    ],
)
def test_invalid_form_level_returns_422(client, payload):
    assert client.post("/api/donations/", json=payload).status_code == 422
    assert counts() == (0, 0, 0)


@pytest.mark.parametrize(
    "extra",
    [{"id": 99}, {"accepted_at": "2000-01-01 00:00:00"}, {"status": "AVAILABLE"}, {"items": []}],
)
def test_client_cannot_send_server_managed_fields(client, extra):
    payload = donation()
    payload.update(extra)
    assert client.post("/api/donations/", json=payload).status_code == 422
    assert counts() == (0, 0, 0)


def test_client_cannot_send_item_id_or_line_id(client):
    for key in ("item_id", "id", "line_order"):
        payload = donation(line(**{key: 1}))
        assert client.post("/api/donations/", json=payload).status_code == 422
    assert counts() == (0, 0, 0)


def test_failure_after_first_line_rolls_back_whole_form(local_db, monkeypatch):
    """Lỗi xảy ra SAU khi đã insert form + dòng 1: toàn bộ phải rollback."""
    calls = {"n": 0}
    real = donations_module.derive_item_status

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("Simulated failure on second line")
        return real(*args, **kwargs)

    monkeypatch.setattr(donations_module, "derive_item_status", flaky)
    safe_client = TestClient(app, raise_server_exceptions=False)
    resp = safe_client.post("/api/donations/", json=donation(line(), line(name="Vở")))

    assert resp.status_code == 500
    assert calls["n"] == 2
    assert counts() == (0, 0, 0)

    # Sau lỗi hệ thống vẫn nhận phiếu bình thường.
    monkeypatch.setattr(donations_module, "derive_item_status", real)
    assert safe_client.post("/api/donations/", json=donation()).status_code == 201
    assert counts() == (1, 1, 1)


def test_db_constraint_failure_rolls_back(local_db, monkeypatch):
    """CHECK của DB từ chối dòng 2 (status AVAILABLE nhưng hàng hỏng) -> không còn bản ghi dở."""
    monkeypatch.setattr(donations_module, "derive_item_status", lambda *a, **k: "AVAILABLE")
    safe_client = TestClient(app, raise_server_exceptions=False)
    resp = safe_client.post(
        "/api/donations/", json=donation(line(), line(name="Áo hỏng", category="CLOTHING", condition="UNUSABLE"))
    )
    assert resp.status_code == 500
    assert counts() == (0, 0, 0)


# ---------------------------------------------------------------- Chính sách status lô


@pytest.mark.parametrize(
    "overrides, expected",
    [
        ({}, "AVAILABLE"),
        ({"condition": "USABLE"}, "AVAILABLE"),
        ({"condition": "NEEDS_REVIEW"}, "BLOCKED"),
        ({"condition": "UNUSABLE"}, "BLOCKED"),
        ({"category": "PACKAGED_FOOD", "expiry_date": None}, "BLOCKED"),
        ({"category": "BEVERAGE", "expiry_date": None}, "BLOCKED"),
        ({"category": "PACKAGED_FOOD", "expiry_date": day(-1)}, "BLOCKED"),
        ({"category": "PACKAGED_FOOD", "expiry_date": day(0)}, "AVAILABLE"),
        ({"category": "BEVERAGE", "expiry_date": day(30)}, "AVAILABLE"),
        ({"category": "PACKAGED_FOOD", "condition": "UNUSABLE", "expiry_date": day(30)}, "BLOCKED"),
        ({"category": "CLOTHING", "expiry_date": day(-5)}, "AVAILABLE"),  # non-food không xét hạn
        ({"category": "OTHER", "name": "Chăn"}, "AVAILABLE"),
    ],
)
def test_lot_status_is_derived_by_server(client, overrides, expected):
    resp = client.post("/api/donations/", json=donation(line(**overrides)))
    assert resp.status_code == 201, resp.text
    item_id = resp.json()["lines"][0]["item_id"]
    with db.get_db() as conn:
        row = conn.execute("SELECT status, quantity FROM items WHERE id=?", (item_id,)).fetchone()
    assert row["status"] == expected


def test_blocked_donation_is_saved_but_lot_is_not_allocatable(client):
    payload = donation(
        line(name="Balo", condition="GOOD"),
        line(name="Áo rách", category="CLOTHING", condition="UNUSABLE", quantity=9),
        line(name="Mì gói", category="PACKAGED_FOOD", expiry_date=None, quantity=7),
    )
    resp = client.post("/api/donations/", json=payload)
    assert resp.status_code == 201
    assert counts() == (1, 3, 3)  # phiếu vẫn được lưu đủ, không từ chối

    with db.get_db() as conn:
        rows = conn.execute(
            """SELECT id AS item_id, name, category, quantity, condition, status, is_active, expiry_date
               FROM items ORDER BY id"""
        ).fetchall()
    eligible = [
        r["name"]
        for r in rows
        if is_allocatable_lot(InventoryLot(**dict(r)), as_of=vietnam_today())
    ]
    assert eligible == ["Balo"]


# ---------------------------------------------------------------- Kho ảo và lịch sử


def test_new_lots_appear_in_inventory_view(client):
    client.post("/api/donations/", json=donation(line(quantity=10), line(name="Vở", quantity=20)))
    with db.get_db() as conn:
        rows = conn.execute(
            "SELECT name, quantity, reserved_quantity, available_quantity "
            "FROM v_inventory_quantities ORDER BY id"
        ).fetchall()
    assert [tuple(r) for r in rows] == [("Balo", 10, 0, 10), ("Vở", 20, 0, 20)]


def test_donor_history_is_not_changed_by_later_inventory_edit(client):
    posted = client.post("/api/donations/", json=donation(line(quantity=10))).json()
    item_id = posted["lines"][0]["item_id"]
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE items SET quantity = 3 WHERE id = ?", (item_id,))

    fetched = client.get(f"/api/donations/{posted['id']}").json()
    assert fetched["lines"][0]["quantity"] == 10  # khai báo gốc giữ nguyên
    with db.get_db() as conn:
        assert conn.execute("SELECT quantity FROM items WHERE id=?", (item_id,)).fetchone()[0] == 3


def test_donation_is_read_only_no_update_or_delete_routes(client):
    posted = client.post("/api/donations/", json=donation()).json()
    url = f"/api/donations/{posted['id']}"
    assert client.patch(url, json={"donor_name": "X"}).status_code == 405
    assert client.put(url, json=donation()).status_code == 405
    assert client.delete(url).status_code == 405


# ---------------------------------------------------------------- GET


def test_list_empty(client):
    resp = client.get("/api/donations/")
    assert resp.status_code == 200
    assert resp.json() == {"items": [], "total": 0}


def test_list_returns_items_total_newest_first_with_lines(client):
    first = client.post("/api/donations/", json=donation(line(), line(name="Vở"), donor_name="A")).json()
    second = client.post("/api/donations/", json=donation(line(name="Áo", category="CLOTHING"), donor_name="B")).json()

    resp = client.get("/api/donations/")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert [f["id"] for f in body["items"]] == [second["id"], first["id"]]
    assert body["items"][0] == second
    assert body["items"][1] == first
    assert [l["line_order"] for l in body["items"][1]["lines"]] == [1, 2]


def test_get_detail_not_found_returns_404(client):
    assert client.get("/api/donations/999").status_code == 404


@pytest.mark.parametrize("bad_id", ["0", "-1", "abc"])
def test_get_detail_invalid_id_returns_422(client, bad_id):
    assert client.get(f"/api/donations/{bad_id}").status_code == 422


def test_collection_url_keeps_trailing_slash(client):
    """Contract: /api/donations/ có dấu / cuối (không được đổi tên/path)."""
    assert client.post("/api/donations/", json=donation()).status_code == 201
    assert client.get("/api/donations/").status_code == 200
