"""G3-03/G3-05 HTTP routes on a temporary file database with synthetic data.

Authentication is overridden per test (role only). The database layer is the real
get_phase2_db pointed at a temporary file, so BEGIN IMMEDIATE, commit and rollback are real.
"""
from __future__ import annotations

import functools
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from _g3_seed import ADMIN, DONOR, FORM, LINE_A, OTHER_DONOR, make_file_db
from app.v3.contracts import UserOut
from app.v3.phase2.db_phase2 import get_phase2_db
from _g3_seed import seed_policy, test_loader as fixture_loader
from app.v3.auth import token_hash
from app.v3.phase2 import CONTRACT_VERSION
from app.v3.phase2.g3_intake_router import build_g3_intake_router
from app.v3.phase2.g6_router import current_phase2_user, install_phase2_exception_handlers

EVENT = "count-100-1-r1"
COUNT_URL = f"/api/v3/phase2/admin/donations/{FORM}/lines/{LINE_A}/count"
ADMIN_INTAKE_URL = f"/api/v3/phase2/admin/donations/{FORM}/intake"
OWNER_INTAKE_URL = f"/api/v3/phase2/donations/{FORM}/intake"


def _user(user_id: int, role: str, name: str) -> UserOut:
    return UserOut(id=user_id, username=name, display_name=name, role=role)


def _client(db_path: Path, user: UserOut | None) -> TestClient:
    app = FastAPI()
    install_phase2_exception_handlers(app)
    app.include_router(build_g3_intake_router(db_factory=functools.partial(get_phase2_db, db_path=db_path, policy_loader=fixture_loader), phase2_policy_loader=fixture_loader))
    client=TestClient(app)
    if user is not None:
        token=f'test-g3-{user.id}'
        with sqlite3.connect(db_path) as c:
            c.execute("INSERT OR IGNORE INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,'2099-01-01T00:00:00Z')",(token_hash(token),user.id))
        client.headers['Authorization']='Bearer '+token
    return client


def _body(**overrides) -> dict:
    data = {
        "event_key": EVENT,
        "revision": 1,
        "counted_quantity": 8,
        "received_at": "2026-12-02T05:00:00Z",
        "note": "",
    }
    data.update(overrides)
    return data


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "phase2_synthetic.db"
    make_file_db(path)
    return path


def _count_rows(path: Path) -> int:
    conn = sqlite3.connect(path)
    try:
        return int(conn.execute("SELECT count(*) FROM p2_intake_counts").fetchone()[0])
    finally:
        conn.close()


# ---- POST count -------------------------------------------------------------

def test_admin_post_count_returns_200_and_commits(db_path):
    client = _client(db_path, _user(ADMIN, "ADMIN", "admin"))
    resp = client.post(COUNT_URL, json=_body())
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["counted_quantity"] == 8
    assert data["declared_quantity"] == 10
    assert data["checked_by"] == ADMIN
    assert _count_rows(db_path) == 1


def test_post_count_rejects_unknown_fields(db_path):
    client = _client(db_path, _user(ADMIN, "ADMIN", "admin"))
    resp = client.post(COUNT_URL, json=_body(checked_by=99))
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "VALIDATION_ERROR"
    assert _count_rows(db_path) == 0


def test_post_count_above_declared_returns_structured_422_and_no_row(db_path):
    client = _client(db_path, _user(ADMIN, "ADMIN", "admin"))
    resp = client.post(COUNT_URL, json=_body(counted_quantity=11))
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "COUNT_EXCEEDS_DECLARED"
    assert _count_rows(db_path) == 0


def test_donor_cannot_post_count(db_path):
    client = _client(db_path, _user(DONOR, "DONOR", "donor"))
    resp = client.post(COUNT_URL, json=_body())
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "ROLE_NOT_PERMITTED"
    assert _count_rows(db_path) == 0


def test_exact_replay_over_http_returns_original(db_path):
    client = _client(db_path, _user(ADMIN, "ADMIN", "admin"))
    first = client.post(COUNT_URL, json=_body()).json()
    again = client.post(COUNT_URL, json=_body())
    assert again.status_code == 200
    assert again.json()["id"] == first["id"]
    assert _count_rows(db_path) == 1


def test_conflicting_replay_over_http_returns_409(db_path):
    client = _client(db_path, _user(ADMIN, "ADMIN", "admin"))
    client.post(COUNT_URL, json=_body())
    resp = client.post(COUNT_URL, json=_body(counted_quantity=5))
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "EVENT_KEY_CONFLICT"
    assert _count_rows(db_path) == 1


# ---- GET intake -------------------------------------------------------------

def test_admin_get_intake_shows_recorded_count(db_path):
    admin = _client(db_path, _user(ADMIN, "ADMIN", "admin"))
    admin.post(COUNT_URL, json=_body())
    resp = admin.get(ADMIN_INTAKE_URL)
    assert resp.status_code == 200
    lines = {line["donation_line_id"]: line for line in resp.json()["lines"]}
    assert lines[LINE_A]["count"]["counted_quantity"] == 8


def test_donor_cannot_read_admin_intake(db_path):
    client = _client(db_path, _user(DONOR, "DONOR", "donor"))
    assert client.get(ADMIN_INTAKE_URL).status_code == 403


def test_owner_get_intake_hides_checker_identity_and_notes(db_path):
    admin = _client(db_path, _user(ADMIN, "ADMIN", "admin"))
    admin.post(COUNT_URL, json=_body(note="ghi-chu-noi-bo"))
    owner = _client(db_path, _user(DONOR, "DONOR", "donor"))
    resp = owner.get(OWNER_INTAKE_URL)
    assert resp.status_code == 200
    text = json.dumps(resp.json())
    assert "ghi-chu-noi-bo" not in text
    assert "checked_by" not in text
    lines = {line["donation_line_id"]: line for line in resp.json()["lines"]}
    assert lines[LINE_A]["counted_quantity"] == 8


def test_other_donor_gets_404_for_owner_intake(db_path):
    client = _client(db_path, _user(OTHER_DONOR, "DONOR", "donor2"))
    resp = client.get(OWNER_INTAKE_URL)
    assert resp.status_code == 404


def test_admin_cannot_use_owner_intake_route(db_path):
    client = _client(db_path, _user(ADMIN, "ADMIN", "admin"))
    assert client.get(OWNER_INTAKE_URL).status_code == 403


# ---- authentication and fail-closed database --------------------------------

def test_missing_bearer_token_is_401_before_any_database_work(db_path):
    client = _client(db_path, None)
    resp = client.post(COUNT_URL, json=_body())
    assert resp.status_code == 401
    assert resp.json()["detail"]["code"] == "AUTH_REQUIRED"


def test_database_without_version_4_fails_closed(tmp_path):
    path = tmp_path / "no_version.db"
    make_file_db(path, phase2_active=False)
    client = _client(path, _user(ADMIN, "ADMIN", "admin"))
    resp = client.get(ADMIN_INTAKE_URL)
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "PHASE2_SCHEMA_NOT_READY"


def test_prepared_state_with_version_4_is_not_served(tmp_path):
    path = tmp_path / "prepared.db"
    make_file_db(path)
    conn = sqlite3.connect(path)
    conn.execute("UPDATE p2_meta SET state = 'PREPARED' WHERE id = 1")
    conn.commit()
    conn.close()
    client = _client(path, _user(ADMIN, "ADMIN", "admin"))
    resp = client.get(ADMIN_INTAKE_URL)
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "PHASE2_NOT_ACTIVE"
