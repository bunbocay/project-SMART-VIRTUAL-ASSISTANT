"""G3-03 intake count writer: service-level tests on a temporary synthetic SQLite database.

No route is mounted and no live provider is called. Schema is read as UTF-8 explicitly.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.v3.phase2.contracts import IntakeCountIn
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g3_intake_count import record_count
from app.v3.phase2.intake_gate import build_line_snapshot_json

ROOT = Path(__file__).resolve().parents[1]
V3_SCHEMA = ROOT / "app" / "v3" / "schema.sql"
P2_SCHEMA = ROOT / "app" / "v3" / "phase2" / "schema.sql"

T0 = "2026-12-02T05:00:00.000000Z"
NOW = "2026-12-03T06:00:00.000000Z"
ADMIN = 1
ADMIN_2 = 3
DONOR = 2
FORM = 10
LINE = 100


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(V3_SCHEMA.read_text(encoding="utf-8"))
    conn.executescript(P2_SCHEMA.read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT INTO users(id, username, display_name, password_hash, role, active) VALUES (?,?,?,?,?,1)",
        [
            (ADMIN, "admin", "Admin", "x", "ADMIN"),
            (DONOR, "donor", "Donor", "x", "DONOR"),
            (ADMIN_2, "admin2", "Admin 2", "x", "ADMIN"),
        ],
    )
    conn.execute(
        "INSERT INTO item_types(id, name, category, unit, token_cost, definition_json, active) "
        "VALUES ('NOTEBOOK', 'Vở', 'SCHOOL_SUPPLIES', 'PIECE', 1, '{}', 1)"
    )
    conn.execute(
        "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
        "VALUES (?, ?, 'PENDING_REVIEW', 1, ?, ?)",
        (FORM, DONOR, T0, T0),
    )
    conn.execute(
        "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, "
        "condition, expiry_date, quantity) VALUES (?, ?, 1, 'NOTEBOOK', 'GRID', '{}', 'GOOD', NULL, 10)",
        (LINE, FORM),
    )
    conn.commit()
    return conn


def _payload(**overrides) -> IntakeCountIn:
    data = {
        "event_key": "count-100-1-r1",
        "revision": 1,
        "counted_quantity": 8,
        "received_at": "2026-12-02T05:00:00Z",
        "note": "",
    }
    data.update(overrides)
    return IntakeCountIn(**data)


def _count_rows(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT count(*) FROM p2_intake_counts").fetchone()[0])


def _lot_rows(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT count(*) FROM inventory_lots").fetchone()[0])


def _record(conn, *, actor=ADMIN, line=LINE, form=FORM, payload=None, now=NOW):
    return record_count(
        conn,
        actor_id=actor,
        form_id=form,
        line_id=line,
        payload=payload or _payload(),
        now_utc=now,
    )


# ---- happy path -------------------------------------------------------------

def test_count_below_declared_is_recorded_with_server_snapshot_and_no_lot():
    conn = _db()
    out = _record(conn)
    assert out.declared_quantity == 10
    assert out.counted_quantity == 8
    assert out.checked_by == ADMIN
    assert out.recorded_at == NOW
    row = conn.execute("SELECT * FROM p2_intake_counts WHERE id = ?", (out.id,)).fetchone()
    line = conn.execute("SELECT * FROM donation_lines WHERE id = ?", (LINE,)).fetchone()
    assert json.loads(row["line_snapshot_json"]) == json.loads(build_line_snapshot_json(line))
    assert _lot_rows(conn) == 0


def test_zero_count_is_a_valid_record():
    conn = _db()
    out = _record(conn, payload=_payload(event_key="count-100-1-zero", counted_quantity=0))
    assert out.counted_quantity == 0
    assert _count_rows(conn) == 1
    assert _lot_rows(conn) == 0


def test_count_equal_to_declared_is_valid():
    conn = _db()
    out = _record(conn, payload=_payload(event_key="count-100-1-full", counted_quantity=10))
    assert out.counted_quantity == 10


# ---- validation rejected before any write ----------------------------------

def test_count_above_declared_is_rejected():
    conn = _db()
    with pytest.raises(Phase2Error) as exc:
        _record(conn, payload=_payload(counted_quantity=11))
    assert exc.value.status_code == 422
    assert exc.value.code == "COUNT_EXCEEDS_DECLARED"
    assert _count_rows(conn) == 0


def test_negative_count_is_rejected_by_contract():
    with pytest.raises(ValidationError):
        _payload(counted_quantity=-1)


def test_received_at_without_utc_suffix_is_rejected_by_contract():
    with pytest.raises(ValidationError):
        _payload(received_at="2026-12-02T05:00:00")


def test_received_in_the_future_is_rejected():
    conn = _db()
    with pytest.raises(Phase2Error) as exc:
        _record(conn, payload=_payload(received_at="2026-12-03T07:00:00Z"))
    assert exc.value.status_code == 422
    assert exc.value.code == "INVALID_RECEIVED_AT"
    assert _count_rows(conn) == 0


# ---- actor, revision, state, line -----------------------------------------

def test_non_admin_actor_is_rejected():
    conn = _db()
    with pytest.raises(Phase2Error) as exc:
        _record(conn, actor=DONOR)
    assert exc.value.status_code == 403
    assert _count_rows(conn) == 0


def test_stale_revision_is_rejected():
    conn = _db()
    with pytest.raises(Phase2Error) as exc:
        _record(conn, payload=_payload(revision=2))
    assert exc.value.status_code == 409
    assert exc.value.code == "REVISION_MISMATCH"
    assert _count_rows(conn) == 0


def test_form_not_pending_review_is_rejected():
    conn = _db()
    conn.execute("UPDATE donation_forms SET status = 'NEEDS_REVIEW' WHERE id = ?", (FORM,))
    with pytest.raises(Phase2Error) as exc:
        _record(conn)
    assert exc.value.status_code == 409
    assert exc.value.code == "DONATION_NOT_REVIEWABLE"
    assert _count_rows(conn) == 0


def test_line_that_is_not_in_the_form_is_not_found():
    conn = _db()
    with pytest.raises(Phase2Error) as exc:
        _record(conn, line=999)
    assert exc.value.status_code == 404
    assert exc.value.code == "LINE_NOT_FOUND"


def test_second_count_for_same_line_and_revision_is_rejected():
    conn = _db()
    _record(conn)
    with pytest.raises(Phase2Error) as exc:
        _record(conn, payload=_payload(event_key="count-100-1-r1b", counted_quantity=7))
    assert exc.value.status_code == 409
    assert exc.value.code == "COUNT_ALREADY_RECORDED"
    assert _count_rows(conn) == 1


# ---- replay and conflict ----------------------------------------------------

def test_exact_replay_returns_original_even_after_form_state_changed():
    conn = _db()
    first = _record(conn)
    conn.execute("UPDATE donation_forms SET status = 'NEEDS_REVIEW' WHERE id = ?", (FORM,))
    again = _record(conn, now="2026-12-03T09:00:00.000000Z")
    assert again.id == first.id
    assert again.recorded_at == first.recorded_at
    assert _count_rows(conn) == 1


def test_replay_with_different_counted_quantity_is_a_conflict():
    conn = _db()
    _record(conn)
    with pytest.raises(Phase2Error) as exc:
        _record(conn, payload=_payload(counted_quantity=5))
    assert exc.value.status_code == 409
    assert exc.value.code == "EVENT_KEY_CONFLICT"
    assert _count_rows(conn) == 1


def test_replay_by_a_different_admin_is_a_conflict():
    conn = _db()
    _record(conn)
    with pytest.raises(Phase2Error) as exc:
        _record(conn, actor=ADMIN_2)
    assert exc.value.status_code == 409
    assert exc.value.code == "EVENT_KEY_CONFLICT"


# ---- immutability enforced by the database itself --------------------------

def test_count_history_cannot_be_updated_or_deleted():
    conn = _db()
    out = _record(conn)
    with pytest.raises(sqlite3.IntegrityError, match="P2_KEEP_COUNT_HISTORY"):
        conn.execute("UPDATE p2_intake_counts SET counted_quantity = 9 WHERE id = ?", (out.id,))
    with pytest.raises(sqlite3.IntegrityError, match="P2_KEEP_COUNT_HISTORY"):
        conn.execute("DELETE FROM p2_intake_counts WHERE id = ?", (out.id,))


def test_database_guard_rejects_non_admin_checked_by_even_without_service():
    conn = _db()
    with pytest.raises(sqlite3.IntegrityError, match="P2_ADMIN_REQUIRED"):
        conn.execute(
            "INSERT INTO p2_intake_counts(donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json,"
            " revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key, note)"
            " VALUES (?, ?, 'NOTEBOOK', 'GRID', '{}', 1, 10, 8, ?, ?, ?, 'raw-1', '')",
            (FORM, LINE, DONOR, "2026-12-02T05:00:00Z", NOW),
        )
