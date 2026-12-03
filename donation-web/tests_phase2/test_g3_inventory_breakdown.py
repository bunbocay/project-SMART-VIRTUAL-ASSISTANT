"""G3-05 inventory breakdown per lot on a synthetic database.

Builds the real approval chain: count every line, approve the form, create the lot.
Each lot must reconcile: approved = available + blocked_free + reserved + received + withdrawn.
"""
from __future__ import annotations

import pytest

from _g3_seed import ADMIN, FORM, LINE_A, LINE_B, RECIPIENT, T0, make_memory_db
from app.v3.phase2.contracts import IntakeCountIn
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g3_intake_count import record_count
from app.v3.phase2.g3_inventory_breakdown import load_lot_breakdowns

NOW = "2026-12-03T06:00:00.000000Z"


def _approve_with_lot(conn, *, approved_a: int = 8, counted_a: int = 8) -> int:
    """Count both lines, approve the form, create one lot for line A. Returns lot id."""
    record_count(
        conn, actor_id=ADMIN, form_id=FORM, line_id=LINE_A, now_utc=NOW,
        payload=IntakeCountIn(event_key="cnt-a", revision=1, counted_quantity=counted_a,
                              received_at="2026-12-02T05:00:00Z", note=""),
    )
    record_count(
        conn, actor_id=ADMIN, form_id=FORM, line_id=LINE_B, now_utc=NOW,
        payload=IntakeCountIn(event_key="cnt-b", revision=1, counted_quantity=4,
                              received_at="2026-12-02T05:00:00Z", note=""),
    )
    conn.execute("UPDATE donation_lines SET approved_quantity = ? WHERE id = ?", (approved_a, LINE_A))
    # Approval needs a current-revision ADMIN APPROVED review first (donor_approval_guard).
    conn.execute(
        "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at)"
        " VALUES (?, 1, ?, 'ADMIN', 'APPROVED', 'synthetic', ?)",
        (FORM, ADMIN, NOW),
    )
    conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?", (NOW, FORM))
    cur = conn.execute(
        "INSERT INTO inventory_lots(donation_line_id, item_type_id, subtype, attributes_json, condition,"
        " expiry_date, approved_quantity, withdrawn_quantity, status, created_at, updated_at)"
        " VALUES (?, 'NOTEBOOK', 'GRID', '{}', 'GOOD', NULL, ?, 0, 'AVAILABLE', ?, ?)",
        (LINE_A, approved_a, T0, T0),
    )
    return int(cur.lastrowid)


def _only_lot(conn):
    rows = load_lot_breakdowns(conn)
    assert len(rows) == 1
    return rows[0]


def test_plain_lot_is_fully_available_and_reconciles():
    conn = make_memory_db()
    lot_id = _approve_with_lot(conn)
    lot = _only_lot(conn)
    assert lot.lot_id == lot_id
    assert (lot.approved, lot.available, lot.reserved, lot.received, lot.withdrawn, lot.blocked_free) == (8, 8, 0, 0, 0, 0)
    assert lot.reconciles()


def test_withdrawn_stock_leaves_available_and_is_its_own_bucket():
    conn = make_memory_db()
    _approve_with_lot(conn)
    conn.execute("UPDATE inventory_lots SET withdrawn_quantity = 3")
    lot = _only_lot(conn)
    assert (lot.available, lot.withdrawn, lot.blocked_free) == (5, 3, 0)
    assert lot.reconciles()


def test_blocked_lot_is_free_but_not_available():
    conn = make_memory_db()
    _approve_with_lot(conn)
    conn.execute("UPDATE inventory_lots SET status = 'BLOCKED'")
    lot = _only_lot(conn)
    assert lot.available == 0
    assert lot.blocked_free == 8
    assert lot.reconciles()


def test_reserved_and_received_come_from_commitments_and_reconcile():
    conn = make_memory_db()
    lot_id = _approve_with_lot(conn)
    conn.execute(
        "INSERT INTO request_forms(id, recipient_id, purpose, status, revision, created_at, updated_at)"
        " VALUES (20, ?, 'synthetic', 'DRAFT', 1, ?, ?)",
        (RECIPIENT, T0, T0),
    )
    # v_request_quantities.remaining is 0 unless the request is APPROVED, which needs a review first.
    conn.execute(
        "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at)"
        " VALUES (20, 1, ?, 'ADMIN', 'APPROVED', 'synthetic', ?)",
        (ADMIN, NOW),
    )
    conn.execute(
        "UPDATE request_forms SET status = 'APPROVED', approved_at = ? WHERE id = 20", (NOW,)
    )
    conn.execute(
        "INSERT INTO request_lines(id, request_id, line_order, item_type_id, subtype, requirements_json,"
        " min_condition, quantity, approved_quantity, token_cost)"
        " VALUES (30, 20, 1, 'NOTEBOOK', 'GRID', '{}', 'GOOD', 4, 4, 1)"
    )
    conn.execute(
        "INSERT INTO allocation_runs(id, algorithm, status, snapshot_json, triggered_by, created_by)"
        " VALUES (40, 'B', 'PROPOSED', '{}', 'MANUAL', ?)",
        (ADMIN,),
    )
    conn.execute(
        "INSERT INTO allocation_lines(id, run_id, lot_id, request_line_id, quantity) VALUES (50, 40, ?, 30, 4)",
        (lot_id,),
    )
    conn.execute(
        "UPDATE allocation_runs SET status = 'APPROVED', approved_by = ?, approved_at = ? WHERE id = 40",
        (ADMIN, NOW),
    )
    # Commitments must start open (received=0, cancelled=0); deliveries are recorded afterwards.
    conn.execute(
        "INSERT INTO commitments(id, allocation_line_id, quantity, received_quantity, cancelled_quantity)"
        " VALUES (60, 50, 4, 0, 0)"
    )
    conn.execute("UPDATE commitments SET received_quantity = 1 WHERE id = 60")
    lot = _only_lot(conn)
    assert lot.reserved == 3
    assert lot.received == 1
    assert lot.available == 4
    assert lot.reconciles()


def test_inconsistent_negative_remainder_fails_closed():
    conn = make_memory_db()
    _approve_with_lot(conn)
    # Withdrawn more than available stock can explain is only possible with a bad direct edit.
    # Keep approved intact, then force the view inputs to disagree with the lot.
    conn.execute("DROP VIEW v_inventory_quantities")
    conn.execute(
        "CREATE VIEW v_inventory_quantities AS SELECT l.*, 0 AS reserved_quantity, 0 AS delivered_quantity,"
        " 9 AS available_quantity FROM inventory_lots l"
    )
    with pytest.raises(Phase2Error) as exc:
        load_lot_breakdowns(conn)
    assert exc.value.status_code == 409
    assert exc.value.code == "INCONSISTENT_INVENTORY"


def test_item_type_filter_limits_rows():
    conn = make_memory_db()
    _approve_with_lot(conn)
    assert len(load_lot_breakdowns(conn, item_type_id="NOTEBOOK")) == 1
    assert load_lot_breakdowns(conn, item_type_id="BAG") == []
