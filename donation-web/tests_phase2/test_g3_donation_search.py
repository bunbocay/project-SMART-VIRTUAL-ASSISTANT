"""G3-02 Admin donation search tests (service + G3 HTTP router on isolated v4 DB)."""
from __future__ import annotations

import functools
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.v3.catalog import CATALOG
from app.v3.contracts import UserOut
from app.v3.phase2.db_phase2 import get_phase2_db
from _g3_seed import seed_policy, test_loader as fixture_loader
from app.v3.auth import token_hash
from app.v3.phase2 import CONTRACT_VERSION
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g3_intake_router import build_g3_intake_router
from app.v3.phase2.g6_router import current_phase2_user, install_phase2_exception_handlers
from app.v3.phase2.intake_gate import search_admin_donations

ROOT = Path(__file__).resolve().parents[1]
V3_SCHEMA = ROOT / "app" / "v3" / "schema.sql"
P2_SCHEMA = ROOT / "app" / "v3" / "phase2" / "schema.sql"
SEARCH_URL = "/api/v3/phase2/admin/donations/search"

ADMIN = 1
DONOR_1 = 2
DONOR_2 = 3
RECIPIENT = 4


def _seed_search_db(path: Path, *, active: bool = True, version: int = 4) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(V3_SCHEMA.read_text(encoding="utf-8"))
        conn.executescript(P2_SCHEMA.read_text(encoding="utf-8"))
        conn.executemany(
            "INSERT INTO users(id, username, display_name, password_hash, role, active) VALUES (?,?,?,?,?,1)",
            [
                (ADMIN, "admin_g3", "Quản trị G3", "x", "ADMIN"),
                (DONOR_1, "donor_anh", "Nguyễn Văn Ánh", "x", "DONOR"),
                (DONOR_2, "donor_binh_50%", "Trần_Bình", "x", "DONOR"),
                (RECIPIENT, "rec_chi", "Lê Thị Chi", "x", "RECIPIENT"),
            ],
        )
        for item in CATALOG:
            conn.execute(
                "INSERT INTO item_types(id, name, category, unit, token_cost, definition_json, active) "
                "VALUES (?,?,?,?,?,?,1)",
                (
                    item["id"],
                    item["name"],
                    item["category"],
                    item["unit"],
                    item["token_cost"],
                    json.dumps(item, ensure_ascii=False),
                ),
            )
        # Forms across different timestamps, donors, statuses, and item types
        conn.executemany(
            "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at, approved_at) "
            "VALUES (?,?,?,?,?,?,?)",
            [
                (101, DONOR_1, "DRAFT", 1, "2026-12-01T08:00:00Z", "2026-12-01T08:00:00Z", None),
                (102, DONOR_1, "PENDING_REVIEW", 2, "2026-12-02T09:00:00Z", "2026-12-02T09:00:00Z", None),
                (103, DONOR_2, "PENDING_REVIEW", 1, "2026-12-02T09:00:00Z", "2026-12-02T10:00:00Z", None),
                (104, DONOR_2, "NEEDS_REVIEW", 1, "2026-12-03T10:00:00Z", "2026-12-03T10:00:00Z", None),
            ],
        )
        conn.executemany(
            "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, "
            "condition, expiry_date, quantity, approved_quantity) VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                (1001, 101, 1, "NOTEBOOK", "GRID", "{}", "GOOD", None, 5, 0),
                (1002, 102, 1, "BACKPACK", "SCHOOL", "{}", "GOOD", None, 2, 0),
                (1003, 102, 2, "NOTEBOOK", "LINED", "{}", "GOOD", None, 4, 0),
                (1004, 102, 3, "NOTEBOOK", "PLAIN", "{}", "GOOD", None, 6, 0),
                (1005, 103, 1, "ERASER", "GENERAL", "{}", "GOOD", None, 10, 10),
                (1006, 104, 1, "RULER", "STRAIGHT", "{}", "USABLE", None, 3, 0),
            ],
        )
        conn.execute(
            "INSERT INTO p2_intake_counts(donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json, "
            "revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key, note) "
            "VALUES(103, 1005, 'ERASER', 'GENERAL', '{}', 1, 10, 10, ?, '2026-12-02T09:30:00Z', '2026-12-02T09:30:00Z', 'seed-103', '')",
            (ADMIN,),
        )
        conn.execute(
            "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(103, 1, ?, 'ADMIN', 'APPROVED', 'seed', '2026-12-02T10:00:00Z')",
            (ADMIN,),
        )
        conn.execute(
            "UPDATE donation_forms SET status = 'APPROVED', approved_at = '2026-12-02T10:00:00Z' WHERE id = 103"
        )
        conn.execute(f"PRAGMA user_version = {version}")
        conn.execute(
            "INSERT INTO p2_meta(id, contract_version, state, prepared_at, legacy_lot_policy) "
            "VALUES (1, ?, ?, '2026-12-01T00:00:00Z', 'GRANDFATHER')",
            (CONTRACT_VERSION,"ACTIVE" if active else "PREPARED",),
        )
        seed_policy(conn)
        conn.commit()
    finally:
        conn.close()


def _client(db_path: Path, user: UserOut | None, *, include_search: bool = True) -> TestClient:
    app = FastAPI()
    install_phase2_exception_handlers(app)
    app.include_router(
        build_g3_intake_router(
            db_factory=functools.partial(get_phase2_db, db_path=db_path, policy_loader=fixture_loader), phase2_policy_loader=fixture_loader,
            include_search=include_search,
        )
    )
    client=TestClient(app)
    if user is not None:
        token=f'test-g3-{user.id}'
        with sqlite3.connect(db_path) as c:
            c.execute("INSERT OR IGNORE INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,'2099-01-01T00:00:00Z')",(token_hash(token),user.id))
        client.headers['Authorization']='Bearer '+token
    return client


def _user(uid: int, role: str, name: str) -> UserOut:
    return UserOut(id=uid, username=name, display_name=name, role=role)


@pytest.fixture()
def search_db(tmp_path: Path) -> Path:
    path = tmp_path / "search_v4.db"
    _seed_search_db(path)
    return path


def test_search_auth_and_role_guards(search_db: Path):
    assert _client(search_db, None).get(SEARCH_URL).status_code == 401
    for uid, role, name in [(DONOR_1, "DONOR", "donor_anh"), (RECIPIENT, "RECIPIENT", "rec_chi")]:
        resp = _client(search_db, _user(uid, role, name)).get(SEARCH_URL)
        assert resp.status_code == 403
        assert resp.json()["detail"]["code"] == "ROLE_NOT_PERMITTED"


def test_search_stable_order_pagination_and_unique_item_types(search_db: Path):
    admin = _client(search_db, _user(ADMIN, "ADMIN", "admin_g3"))
    page1 = admin.get(SEARCH_URL, params={"limit": 2, "offset": 0})
    assert page1.status_code == 200
    body1 = page1.json()
    assert body1["total"] == 4
    # 104 (Dec 3), then tie at Dec 2 09:00 broken by id DESC -> 103 before 102
    assert [r["donation_id"] for r in body1["items"]] == [104, 103]

    page2 = admin.get(SEARCH_URL, params={"limit": 2, "offset": 2})
    assert page2.status_code == 200
    body2 = page2.json()
    assert body2["total"] == 4
    assert [r["donation_id"] for r in body2["items"]] == [102, 101]
    assert body2["items"][0]["item_type_ids"] == ["BACKPACK", "NOTEBOOK"]


def test_search_q_numeric_vietnamese_name_and_wildcard_escape(search_db: Path):
    admin = _client(search_db, _user(ADMIN, "ADMIN", "admin_g3"))

    # Exact form ID
    by_id = admin.get(SEARCH_URL, params={"q": "102"}).json()
    assert [r["donation_id"] for r in by_id["items"]] == [102]

    # Exact donor ID
    by_donor_id = admin.get(SEARCH_URL, params={"q": str(DONOR_2)}).json()
    assert [r["donation_id"] for r in by_donor_id["items"]] == [104, 103]

    # Vietnamese display_name substring
    by_vn = admin.get(SEARCH_URL, params={"q": "Ánh"}).json()
    assert [r["donation_id"] for r in by_vn["items"]] == [102, 101]

    # Literal '%' and '_' must be escaped, never acting as SQL LIKE wildcards
    pct = admin.get(SEARCH_URL, params={"q": "50%"}).json()
    assert [r["donation_id"] for r in pct["items"]] == [104, 103]

    underscore = admin.get(SEARCH_URL, params={"q": "Trần_Bình"}).json()
    assert [r["donation_id"] for r in underscore["items"]] == [104, 103]

    only_pct = admin.get(SEARCH_URL, params={"q": "%"}).json()
    assert [r["donation_id"] for r in only_pct["items"]] == [104, 103]

    # SQL injection payload treated as literal text
    inj = admin.get(SEARCH_URL, params={"q": "' OR 1=1 --"}).json()
    assert inj["total"] == 0
    assert inj["items"] == []


def test_search_combined_filters_and_half_open_date_window(search_db: Path):
    admin = _client(search_db, _user(ADMIN, "ADMIN", "admin_g3"))

    # Half-open [2026-12-02T09:00:00Z, 2026-12-03T10:00:00Z) includes 102 & 103, excludes 104
    win = admin.get(
        SEARCH_URL,
        params={
            "from_utc": "2026-12-02T09:00:00Z",
            "to_utc": "2026-12-03T10:00:00Z",
        },
    ).json()
    assert win["total"] == 2
    assert [r["donation_id"] for r in win["items"]] == [103, 102]

    # Combined donor_id + item_type_id + status
    combo = admin.get(
        SEARCH_URL,
        params={
            "donor_id": DONOR_1,
            "item_type_id": "NOTEBOOK",
            "status": "PENDING_REVIEW",
        },
    ).json()
    assert combo["total"] == 1
    assert combo["items"][0]["donation_id"] == 102


@pytest.mark.parametrize(
    ("params", "expected_code"),
    [
        ({"from_utc": "2026-12-01T00:00:00Z"}, "UNPAIRED_DATE_FILTER"),
        ({"to_utc": "2026-12-02T00:00:00Z"}, "UNPAIRED_DATE_FILTER"),
        (
            {"from_utc": "2026-12-02T00:00:00Z", "to_utc": "2026-12-02T00:00:00Z"},
            "INVALID_DATE_WINDOW",
        ),
        (
            {"from_utc": "2026-12-02T00:00:00", "to_utc": "2026-12-03T00:00:00Z"},
            "INVALID_UTC_TIMESTAMP",
        ),
        ({"item_type_id": "UNKNOWN_TYPE"}, "UNKNOWN_ITEM_TYPE"),
        ({"status": "NON_EXISTENT"}, "INVALID_DONATION_STATUS"),
        ({"limit": 0}, "VALIDATION_ERROR"),
        ({"limit": 101}, "VALIDATION_ERROR"),
        ({"offset": -1}, "VALIDATION_ERROR"),
        ({"donor_id": 0}, "VALIDATION_ERROR"),
    ],
)
def test_search_validation_errors_return_structured_422(search_db: Path, params: dict, expected_code: str):
    admin = _client(search_db, _user(ADMIN, "ADMIN", "admin_g3"))
    resp = admin.get(SEARCH_URL, params=params)
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == expected_code


def test_search_fails_closed_when_phase2_prepared_and_can_toggle_route(tmp_path: Path):
    prep_db = tmp_path / "prepared.db"
    _seed_search_db(prep_db, active=False)
    admin = _client(prep_db, _user(ADMIN, "ADMIN", "admin_g3"))
    resp = admin.get(SEARCH_URL)
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "PHASE2_NOT_ACTIVE"

    # When integrator mounts search via G6 router instead, include_search=False omits it cleanly
    _seed_search_db(tmp_path / "other.db")
    no_search_client = _client(tmp_path / "other.db", _user(ADMIN, "ADMIN", "admin_g3"), include_search=False)
    assert no_search_client.get(SEARCH_URL).status_code == 404

    # Service-level pagination error check
    with sqlite3.connect(prep_db) as conn:
        conn.row_factory = sqlite3.Row
        with pytest.raises(Phase2Error) as exc:
            search_admin_donations(conn, limit=0)
        assert exc.value.status_code == 422
