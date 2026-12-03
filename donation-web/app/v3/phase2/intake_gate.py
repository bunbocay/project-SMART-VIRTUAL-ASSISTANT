"""G6-01 / G6-P0-04 intake count approval gate and co-owned Admin donation search read model.

Enforces full canonical ``line_snapshot_json``, timestamp order
(``received_at <= recorded_at <= approval_now_utc``), ``ADMIN`` actor provenance,
and ``0 <= approved <= counted <= declared`` parity with ``app.v3.phase2.g5._count_proof``.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Mapping

from app.v3.allocation_service import canonical
from app.v3.catalog import BY_ID
from app.v3.compatibility import parse_timestamp
from app.v3.phase2.contracts import DonationSearchOut, DonationSearchRow, utc_text
from app.v3.phase2.db_phase2 import has_table, normalize_db_utc_z, parse_utc_z
from app.v3.phase2.errors import Phase2Error

VALID_DONATION_STATUSES = frozenset(
    {
        "DRAFT",
        "PENDING_AI",
        "PENDING_REVIEW",
        "NEEDS_REVIEW",
        "APPROVED",
        "REJECTED",
        "CANCELLED",
    }
)


def canonical_line_snapshot_dict(line_row: sqlite3.Row) -> dict[str, object]:
    """Canonical 8-field line snapshot dictionary matching ``g5._line_snapshot``."""
    return {
        "id": int(line_row["id"]),
        "line_order": int(line_row["line_order"]),
        "item_type_id": str(line_row["item_type_id"]),
        "subtype": str(line_row["subtype"]),
        "quantity": int(line_row["quantity"]),
        "condition": str(line_row["condition"]),
        "attributes": json.loads(line_row["attributes_json"]),
        "expiry_date": line_row["expiry_date"],
    }


def build_line_snapshot_json(line_row: sqlite3.Row) -> str:
    """Canonical server-derived snapshot JSON for ``p2_intake_counts`` (never trusts client)."""
    return canonical(canonical_line_snapshot_dict(line_row))


def verify_form_counts_for_approval(
    conn: sqlite3.Connection,
    *,
    form_id: int,
    revision: int,
    lines_by_id: Mapping[int, sqlite3.Row],
    approval_now_utc: str,
) -> dict[int, int] | None:
    """Validate full G5-compatible count provenance for every current line before APPROVED.

    Returns ``None`` on Phase 1 V3 databases (where ``p2_intake_counts`` is absent).
    Raises ``(status_code, code, message)`` via ``CountGateError`` on any provenance defect.
    """
    if not has_table(conn, "p2_intake_counts"):
        return None

    approval_dt = parse_timestamp(approval_now_utc)
    counted_by_line: dict[int, int] = {}

    for line_id, src in lines_by_id.items():
        rows = conn.execute(
            "SELECT * FROM p2_intake_counts "
            "WHERE donation_id = ? AND donation_line_id = ? AND revision = ?",
            (form_id, line_id, revision),
        ).fetchall()
        if len(rows) != 1:
            raise CountGateError(
                409,
                "COUNT_REQUIRED",
                f"Donation line {line_id} requires physical intake count for revision {revision}",
            )

        cnt = rows[0]
        declared = canonical_line_snapshot_dict(src)
        try:
            actual = json.loads(cnt["line_snapshot_json"])
        except Exception as exc:
            raise CountGateError(
                409,
                "COUNT_SOURCE_MISMATCH",
                f"Intake count snapshot JSON is malformed for line {line_id}",
            ) from exc

        if (
            not isinstance(actual, dict)
            or any(k not in actual for k in declared)
            or canonical({k: actual[k] for k in declared}) != canonical(declared)
            or cnt["item_type_id"] != declared["item_type_id"]
            or cnt["subtype"] != declared["subtype"]
            or int(cnt["declared_quantity"]) != int(declared["quantity"])
        ):
            raise CountGateError(
                409,
                "COUNT_SOURCE_MISMATCH",
                f"Intake count snapshot for line {line_id} does not match current donation line",
            )

        counted_qty = int(cnt["counted_quantity"])
        declared_qty = int(declared["quantity"])
        if not (0 <= counted_qty <= declared_qty):
            raise CountGateError(
                422,
                "COUNT_QUANTITY_MISMATCH",
                f"Counted quantity {counted_qty} out of bounds 0..{declared_qty} for line {line_id}",
            )

        try:
            rec_in_str = utc_text(str(cnt["received_at"]))
            rec_at_str = utc_text(str(cnt["recorded_at"]))
            rec_in_dt = parse_timestamp(rec_in_str)
            rec_at_dt = parse_timestamp(rec_at_str)
        except Exception as exc:
            raise CountGateError(
                422,
                "COUNT_TIME_MISMATCH",
                f"Intake count timestamps on line {line_id} must be valid UTC ending with Z",
            ) from exc

        if not (rec_in_dt <= rec_at_dt <= approval_dt):
            raise CountGateError(
                422,
                "COUNT_TIME_MISMATCH",
                f"Intake count timestamp ordering invalid or in the future on line {line_id}",
            )

        actor = conn.execute(
            "SELECT role FROM users WHERE id = ?",
            (cnt["checked_by"],),
        ).fetchone()
        if actor is None or actor["role"] != "ADMIN":
            raise CountGateError(
                409,
                "COUNT_ACTOR_MISMATCH",
                f"Intake count on line {line_id} lacks valid ADMIN actor provenance",
            )

        counted_by_line[line_id] = counted_qty

    return counted_by_line


class CountGateError(Exception):
    """Internal gate exception translated cleanly to ``ReviewError``."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(f"[{code}] {message}")


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_admin_donations(
    conn: sqlite3.Connection,
    *,
    q: str | None = None,
    donor_id: int | None = None,
    item_type_id: str | None = None,
    status: str | None = None,
    from_utc: str | None = None,
    to_utc: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> DonationSearchOut:
    """Read-only Admin donation search (API_CONTRACT.md: G3/G6)."""
    if not (1 <= int(limit) <= 100):
        raise Phase2Error(422, "INVALID_PAGINATION", "Tham số limit phải nằm trong khoảng 1..100.", ["limit"])
    if int(offset) < 0:
        raise Phase2Error(422, "INVALID_PAGINATION", "Tham số offset không được âm.", ["offset"])
    if donor_id is not None and int(donor_id) <= 0:
        raise Phase2Error(422, "INVALID_DONOR_ID", "Mã người cho phải là số nguyên dương.", ["donor_id"])
    if item_type_id is not None and item_type_id not in BY_ID:
        raise Phase2Error(422, "UNKNOWN_ITEM_TYPE", "Loại vật phẩm không nằm trong danh mục chuẩn.", ["item_type_id"])
    if status is not None and status not in VALID_DONATION_STATUSES:
        raise Phase2Error(422, "INVALID_DONATION_STATUS", "Trạng thái phiếu quyên góp không hợp lệ.", ["status"])

    if (from_utc is None) != (to_utc is None):
        raise Phase2Error(
            422,
            "UNPAIRED_DATE_FILTER",
            "Cần truyền đồng thời cả from_utc và to_utc khi lọc theo khoảng thời gian.",
            ["from_utc", "to_utc"],
        )
    if from_utc is not None and to_utc is not None:
        from_dt = parse_utc_z(from_utc, field_path="from_utc")
        to_dt = parse_utc_z(to_utc, field_path="to_utc")
        if from_dt >= to_dt:
            raise Phase2Error(
                422,
                "INVALID_DATE_WINDOW",
                "Thời điểm bắt đầu phải nhỏ hơn thời điểm kết thúc.",
                ["from_utc", "to_utc"],
            )

    where_clauses: list[str] = []
    params: list[object] = []

    if donor_id is not None:
        where_clauses.append("df.donor_id = ?")
        params.append(int(donor_id))
    if status is not None:
        where_clauses.append("df.status = ?")
        params.append(status)
    if item_type_id is not None:
        where_clauses.append(
            "EXISTS (SELECT 1 FROM donation_lines dl WHERE dl.donation_id = df.id AND dl.item_type_id = ?)"
        )
        params.append(item_type_id)
    if from_utc is not None and to_utc is not None:
        where_clauses.append("(julianday(df.created_at) >= julianday(?) AND julianday(df.created_at) < julianday(?))")
        params.extend([from_utc, to_utc])

    if q is not None and q.strip():
        clean_q = q.strip()
        if clean_q.isdigit():
            exact_id = int(clean_q)
            escaped = f"%{_escape_like(clean_q)}%"
            where_clauses.append(
                "(df.id = ? OR df.donor_id = ? OR u.username LIKE ? ESCAPE '\\' OR u.display_name LIKE ? ESCAPE '\\')"
            )
            params.extend([exact_id, exact_id, escaped, escaped])
        else:
            escaped = f"%{_escape_like(clean_q)}%"
            where_clauses.append(
                "(u.username LIKE ? ESCAPE '\\' OR u.display_name LIKE ? ESCAPE '\\')"
            )
            params.extend([escaped, escaped])

    where_sql = (" WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
    total = int(
        conn.execute(
            "SELECT count(*) FROM donation_forms df JOIN users u ON u.id = df.donor_id" + where_sql,
            params,
        ).fetchone()[0]
    )

    rows = conn.execute(
        "SELECT df.id AS donation_id, df.donor_id, u.display_name AS donor_display_name, "
        "df.revision, df.status, df.created_at "
        "FROM donation_forms df "
        "JOIN users u ON u.id = df.donor_id"
        + where_sql
        + " ORDER BY julianday(df.created_at) DESC, df.id DESC LIMIT ? OFFSET ?",
        [*params, int(limit), int(offset)],
    ).fetchall()

    items: list[DonationSearchRow] = []
    for row in rows:
        type_rows = conn.execute(
            "SELECT DISTINCT item_type_id FROM donation_lines WHERE donation_id = ? ORDER BY line_order, id",
            (row["donation_id"],),
        ).fetchall()
        seen: list[str] = []
        for tr in type_rows:
            tid = str(tr["item_type_id"])
            if tid not in seen:
                seen.append(tid)
        items.append(
            DonationSearchRow(
                donation_id=int(row["donation_id"]),
                donor_id=int(row["donor_id"]),
                donor_display_name=str(row["donor_display_name"]),
                revision=int(row["revision"]),
                status=str(row["status"]),
                created_at=normalize_db_utc_z(str(row["created_at"])),
                item_type_ids=seen,
            )
        )

    return DonationSearchOut(
        items=items,
        limit=int(limit),
        offset=int(offset),
        total=total,
    )
