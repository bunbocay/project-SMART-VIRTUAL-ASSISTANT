"""G3-03/G3-05 read models for intake counts (Phase 2 RC0 contract, NOT MOUNTED).

Read-only. Depends on g3_intake_count (patch 1) for the count row mapping.
- Admin view: every current line, with the count for the CURRENT revision only.
- Owner view: quantities and counted_quantity only. Never checked_by, note or snapshot.
- Owner lookups for a form they do not own return 404 (no enumeration), as in API_CONTRACT.md.
- counted_quantity is None when no count exists for the current revision (never 0 by default).
"""
from __future__ import annotations

import sqlite3

from pydantic import ValidationError

from app.v3.phase2.contracts import IntakeFormOut, IntakeLineOut, OwnerIntakeLine, OwnerIntakeOut
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g3_intake_count import _out as count_out_from_row


def _form(conn: sqlite3.Connection, form_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT id, donor_id, revision FROM donation_forms WHERE id = ?",
        (form_id,),
    ).fetchone()
    if row is None:
        raise Phase2Error(404, "DONATION_NOT_FOUND", "Không tìm thấy phiếu quyên góp.", ["form_id"])
    return row


def _lines(conn: sqlite3.Connection, form_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, item_type_id, quantity, approved_quantity FROM donation_lines"
        " WHERE donation_id = ? ORDER BY line_order, id",
        (form_id,),
    ).fetchall()


def _current_count_row(conn: sqlite3.Connection, form_id: int, line_id: int, revision: int):
    return conn.execute(
        "SELECT * FROM p2_intake_counts WHERE donation_id = ? AND donation_line_id = ? AND revision = ?",
        (form_id, line_id, revision),
    ).fetchone()


def _inconsistent() -> Phase2Error:
    return Phase2Error(
        409,
        "INCONSISTENT_INTAKE_DATA",
        "Dữ liệu kiểm đếm không nhất quán. Cần đối soát trước khi tiếp tục.",
    )


def load_admin_intake(conn: sqlite3.Connection, *, form_id: int) -> IntakeFormOut:
    """Admin read: all current lines with the count for the current revision."""
    form = _form(conn, form_id)
    revision = int(form["revision"])
    lines: list[IntakeLineOut] = []
    for line in _lines(conn, form_id):
        row = _current_count_row(conn, form_id, int(line["id"]), revision)
        try:
            count = count_out_from_row(row) if row is not None else None
            lines.append(
                IntakeLineOut(
                    donation_line_id=int(line["id"]),
                    declared_quantity=int(line["quantity"]),
                    approved_quantity=int(line["approved_quantity"]),
                    count=count,
                )
            )
        except ValidationError as exc:
            raise _inconsistent() from exc
    return IntakeFormOut(donation_id=form_id, revision=revision, lines=lines)


def load_owner_intake(conn: sqlite3.Connection, *, owner_id: int, form_id: int) -> OwnerIntakeOut:
    """Owner read: quantities only, and only for a form this owner created."""
    form = _form(conn, form_id)
    if int(form["donor_id"]) != owner_id:
        raise Phase2Error(404, "DONATION_NOT_FOUND", "Không tìm thấy phiếu quyên góp.", ["form_id"])
    revision = int(form["revision"])
    lines: list[OwnerIntakeLine] = []
    for line in _lines(conn, form_id):
        row = _current_count_row(conn, form_id, int(line["id"]), revision)
        counted = int(row["counted_quantity"]) if row is not None else None
        try:
            lines.append(
                OwnerIntakeLine(
                    donation_line_id=int(line["id"]),
                    item_type_id=str(line["item_type_id"]),
                    declared_quantity=int(line["quantity"]),
                    counted_quantity=counted,
                    approved_quantity=int(line["approved_quantity"]),
                )
            )
        except ValidationError as exc:
            raise _inconsistent() from exc
    return OwnerIntakeOut(donation_id=form_id, revision=revision, lines=lines)
