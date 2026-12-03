"""G3-03 intake count writer (Phase 2 RC0 contract, NOT MOUNTED, NOT APPROVED).

Records one immutable count per (donation form, line, revision) in p2_intake_counts.

Rules implemented here (API_CONTRACT.md / DATA_CONTRACT.md):
- The caller owns the transaction. Open writes with BEGIN IMMEDIATE. This module never commits.
- Actor must be an active ADMIN (server-derived id, never taken from the client body).
- An exact replay (same event_key, same actor, same payload) returns the original row.
  The replay lookup runs BEFORE the form-state check, so it still works after the form moved on.
- A reused event_key with a different actor or payload is a conflict (409 EVENT_KEY_CONFLICT).
- Count must match the current revision and the form must be PENDING_REVIEW.
- 0 <= counted <= declared. received_at must not be later than recorded_at.
- Creating a count never creates inventory lots and never changes the donation status.
"""
from __future__ import annotations

import sqlite3

from app.v3.phase2.contracts import IntakeCountIn, IntakeCountOut
from app.v3.phase2.db_phase2 import parse_utc_z, utc_now_z
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.intake_gate import build_line_snapshot_json


def _out(row: sqlite3.Row) -> IntakeCountOut:
    return IntakeCountOut(
        id=int(row["id"]),
        donation_id=int(row["donation_id"]),
        donation_line_id=int(row["donation_line_id"]),
        item_type_id=str(row["item_type_id"]),
        subtype=str(row["subtype"]),
        revision=int(row["revision"]),
        declared_quantity=int(row["declared_quantity"]),
        counted_quantity=int(row["counted_quantity"]),
        checked_by=int(row["checked_by"]),
        received_at=str(row["received_at"]),
        recorded_at=str(row["recorded_at"]),
        event_key=str(row["event_key"]),
        note=str(row["note"]),
    )


def _require_active_admin(conn: sqlite3.Connection, actor_id: int) -> None:
    row = conn.execute(
        "SELECT 1 FROM users WHERE id = ? AND role = 'ADMIN' AND active = 1",
        (actor_id,),
    ).fetchone()
    if row is None:
        raise Phase2Error(403, "ROLE_NOT_PERMITTED", "Chỉ quản trị viên đang hoạt động được ghi nhận kiểm đếm.")


def _map_integrity_error(exc: sqlite3.IntegrityError) -> Phase2Error:
    msg = str(exc)
    if "P2_ADMIN_REQUIRED" in msg:
        return Phase2Error(403, "ROLE_NOT_PERMITTED", "Chỉ quản trị viên đang hoạt động được ghi nhận kiểm đếm.")
    if "P2_COUNT_WRONG_REVISION_OR_STATE" in msg:
        return Phase2Error(409, "COUNT_STATE_CONFLICT", "Phiếu hoặc dòng đã thay đổi trạng thái. Vui lòng tải lại.")
    if "event_key" in msg:
        return Phase2Error(409, "EVENT_KEY_CONFLICT", "Mã sự kiện đã được dùng cho một kiểm đếm khác.", ["event_key"])
    if "UNIQUE" in msg:
        return Phase2Error(409, "COUNT_ALREADY_RECORDED", "Dòng này đã có kiểm đếm cho revision hiện tại.")
    return Phase2Error(409, "COUNT_REJECTED", "Ghi nhận kiểm đếm bị từ chối bởi ràng buộc dữ liệu.")


def record_count(
    conn: sqlite3.Connection,
    *,
    actor_id: int,
    form_id: int,
    line_id: int,
    payload: IntakeCountIn,
    now_utc: str | None = None,
) -> IntakeCountOut:
    """Write one count, or return the original row for an exact replay. Caller commits."""
    _require_active_admin(conn, actor_id)

    # 1. Replay first: the original result must survive later state changes (D2-06).
    replay = conn.execute(
        "SELECT * FROM p2_intake_counts WHERE event_key = ?",
        (payload.event_key,),
    ).fetchone()
    if replay is not None:
        same = (
            int(replay["checked_by"]) == actor_id
            and int(replay["donation_id"]) == form_id
            and int(replay["donation_line_id"]) == line_id
            and int(replay["revision"]) == payload.revision
            and int(replay["counted_quantity"]) == payload.counted_quantity
            and str(replay["received_at"]) == payload.received_at
            and str(replay["note"]) == payload.note
        )
        if not same:
            raise Phase2Error(409, "EVENT_KEY_CONFLICT", "Mã sự kiện đã được dùng cho một kiểm đếm khác.", ["event_key"])
        return _out(replay)

    # 2. Current state of the form and the line.
    form = conn.execute(
        "SELECT id, status, revision FROM donation_forms WHERE id = ?",
        (form_id,),
    ).fetchone()
    if form is None:
        raise Phase2Error(404, "DONATION_NOT_FOUND", "Không tìm thấy phiếu quyên góp.", ["form_id"])
    if int(form["revision"]) != payload.revision:
        raise Phase2Error(409, "REVISION_MISMATCH", "Phiếu đã thay đổi. Vui lòng tải lại.", ["revision"])
    if str(form["status"]) != "PENDING_REVIEW":
        raise Phase2Error(409, "DONATION_NOT_REVIEWABLE", "Chỉ kiểm đếm phiếu đang chờ duyệt.", ["status"])

    line = conn.execute(
        "SELECT * FROM donation_lines WHERE id = ? AND donation_id = ?",
        (line_id, form_id),
    ).fetchone()
    if line is None:
        raise Phase2Error(404, "LINE_NOT_FOUND", "Không tìm thấy dòng trong phiếu.", ["line_id"])

    already = conn.execute(
        "SELECT 1 FROM p2_intake_counts WHERE donation_id = ? AND donation_line_id = ? AND revision = ?",
        (form_id, line_id, payload.revision),
    ).fetchone()
    if already is not None:
        raise Phase2Error(409, "COUNT_ALREADY_RECORDED", "Dòng này đã có kiểm đếm cho revision hiện tại.", ["donation_line_id"])

    # 3. Quantity and time checks, before any write.
    declared = int(line["quantity"])
    if payload.counted_quantity > declared:
        raise Phase2Error(422, "COUNT_EXCEEDS_DECLARED", "Số đếm không được vượt số lượng khai báo.", ["counted_quantity"])

    recorded_at = now_utc or utc_now_z()
    received_dt = parse_utc_z(payload.received_at, field_path="received_at")
    recorded_dt = parse_utc_z(recorded_at, field_path="recorded_at")
    if received_dt > recorded_dt:
        raise Phase2Error(422, "INVALID_RECEIVED_AT", "Thời điểm tiếp nhận không được ở tương lai.", ["received_at"])

    # 4. Server-derived snapshot of the line at count time (never from the client).
    snapshot = build_line_snapshot_json(line)
    try:
        cur = conn.execute(
            "INSERT INTO p2_intake_counts(donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json,"
            " revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key, note)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                form_id,
                line_id,
                line["item_type_id"],
                line["subtype"],
                snapshot,
                payload.revision,
                declared,
                payload.counted_quantity,
                actor_id,
                payload.received_at,
                recorded_at,
                payload.event_key,
                payload.note,
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise _map_integrity_error(exc) from exc

    row = conn.execute("SELECT * FROM p2_intake_counts WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _out(row)
