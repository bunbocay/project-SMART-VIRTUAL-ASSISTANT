"""G3-03/G3-05 intake read models on a temporary synthetic SQLite database.

Depends on patch 1 (app/v3/phase2/g3_intake_count.py) to create count rows.
No route is mounted. Schema is read as UTF-8 explicitly.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from app.v3.phase2.contracts import IntakeCountIn
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g3_intake_count import record_count
from app.v3.phase2.g3_intake_read import load_admin_intake, load_owner_intake

ROOT = Path(__file__).resolve().parents[1]
V3_SCHEMA = ROOT / "app" / "v3" / "schema.sql"
P2_SCHEMA = ROOT / "app" / "v3" / "phase2" / "schema.sql"

T0 = "2026-12-02T05:00:00.000000Z"
NOW = "2026-12-03T06:00:00.000000Z"
ADMIN = 1
DONOR = 2
OTHER_DONOR = 4
FORM = 10
LINE_A = 100
LINE_B = 101
SECRET_NOTE = "ghi-chu-noi-bo-khong-duoc-lo"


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
            (OTHER_DONOR, "donor2", "Donor 2", "x", "DONOR"),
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
    conn.executemany(
        "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, "
        "condition, expiry_date, quantity) VALUES (?, ?, ?, 'NOTEBOOK', 'GRID', '{}', 'GOOD', NULL, ?)",
        [(LINE_A, FORM, 1, 10), (LINE_B, FORM, 2, 4)],
    )
    conn.commit()
    return conn


def _count(conn, *, line=LINE_A, counted=8, event_key="count-a-r1", note="", revision=1):
    return record_count(
        conn,
        actor_id=ADMIN,
        form_id=FORM,
        line_id=line,
        payload=IntakeCountIn(
            event_key=event_key,
            revision=revision,
            counted_quantity=counted,
            received_at="2026-12-02T05:00:00Z",
            note=note,
        ),
        now_utc=NOW,
    )


# ---- admin view -------------------------------------------------------------

def test_admin_intake_shows_count_for_counted_line_and_none_for_uncounted():
    conn = _db()
    _count(conn)
    intake = load_admin_intake(conn, form_id=FORM)
    assert intake.revision == 1
    by_line = {line.donation_line_id: line for line in intake.lines}
    assert by_line[LINE_A].declared_quantity == 10
    assert by_line[LINE_A].count is not None
    assert by_line[LINE_A].count.counted_quantity == 8
    assert by_line[LINE_B].count is None


def test_admin_intake_missing_form_is_404():
    conn = _db()
    with pytest.raises(Phase2Error) as exc:
        load_admin_intake(conn, form_id=999)
    assert exc.value.status_code == 404


def test_old_revision_count_is_not_shown_after_revision_bump():
    conn = _db()
    _count(conn)
    conn.execute("UPDATE donation_forms SET revision = 2 WHERE id = ?", (FORM,))
    intake = load_admin_intake(conn, form_id=FORM)
    assert intake.revision == 2
    assert all(line.count is None for line in intake.lines)


def test_inconsistent_approved_above_counted_fails_closed():
    conn = _db()
    _count(conn, counted=8)
    # Direct DB edit simulates a broken state: approved 9 while counted 8.
    conn.execute("UPDATE donation_lines SET approved_quantity = 9 WHERE id = ?", (LINE_A,))
    with pytest.raises(Phase2Error) as exc:
        load_admin_intake(conn, form_id=FORM)
    assert exc.value.status_code == 409
    assert exc.value.code == "INCONSISTENT_INTAKE_DATA"


# ---- owner view -------------------------------------------------------------

def test_owner_sees_counted_quantity_and_null_for_uncounted_line():
    conn = _db()
    _count(conn, counted=8)
    owner = load_owner_intake(conn, owner_id=DONOR, form_id=FORM)
    by_line = {line.donation_line_id: line for line in owner.lines}
    assert by_line[LINE_A].counted_quantity == 8
    assert by_line[LINE_A].declared_quantity == 10
    assert by_line[LINE_B].counted_quantity is None


def test_owner_distinguishes_zero_count_from_no_count():
    conn = _db()
    _count(conn, line=LINE_B, counted=0, event_key="count-b-r1")
    owner = load_owner_intake(conn, owner_id=DONOR, form_id=FORM)
    by_line = {line.donation_line_id: line for line in owner.lines}
    assert by_line[LINE_B].counted_quantity == 0
    assert by_line[LINE_A].counted_quantity is None


def test_owner_payload_never_contains_checker_identity_note_or_snapshot():
    conn = _db()
    _count(conn, note=SECRET_NOTE)
    owner = load_owner_intake(conn, owner_id=DONOR, form_id=FORM)
    dumped = json.dumps(owner.model_dump())
    assert SECRET_NOTE not in dumped
    assert "checked_by" not in dumped
    assert "line_snapshot_json" not in dumped
    for line in owner.lines:
        assert set(line.model_dump()) == {
            "donation_line_id",
            "item_type_id",
            "declared_quantity",
            "counted_quantity",
            "approved_quantity",
        }


def test_other_donor_gets_404_not_the_form():
    conn = _db()
    _count(conn)
    with pytest.raises(Phase2Error) as exc:
        load_owner_intake(conn, owner_id=OTHER_DONOR, form_id=FORM)
    assert exc.value.status_code == 404


def test_admin_id_is_not_treated_as_owner():
    conn = _db()
    with pytest.raises(Phase2Error) as exc:
        load_owner_intake(conn, owner_id=ADMIN, form_id=FORM)
    assert exc.value.status_code == 404


def test_owner_view_is_read_only():
    conn = _db()
    _count(conn)
    before = conn.execute("SELECT count(*) FROM p2_intake_counts").fetchone()[0]
    load_owner_intake(conn, owner_id=DONOR, form_id=FORM)
    load_admin_intake(conn, form_id=FORM)
    after = conn.execute("SELECT count(*) FROM p2_intake_counts").fetchone()[0]
    assert before == after == 1
