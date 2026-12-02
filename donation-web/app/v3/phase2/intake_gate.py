"""G6-01 intake count approval gate and co-owned Admin donation search read model."""
from __future__ import annotations

import json
import sqlite3
from typing import Mapping

from app.v3.catalog import BY_ID
from app.v3.phase2.contracts import DonationSearchOut, DonationSearchRow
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


def load_verified_line_counts(
    conn: sqlite3.Connection,
    *,
    form_id: int,
    revision: int,
    lines_by_id: Mapping[int, sqlite3.Row],
) -> dict[int, int] | None:
    """Return verified ``{line_id: counted_quantity}`` when ``p2_intake_counts`` exists.

    Returns ``None`` on Phase 1 V3 databases (where ``p2_intake_counts`` is absent).
    Raises `` LookupError`` / ``ValueError`` details via caller or returns missing IDs.
    """
    if not has_table(conn, "p2_intake_counts"):
        return None

    counted_by_line: dict[int, int] = {}
    for line_id, src in lines_by_id.items():
        row = conn.execute(
            "SELECT id, item_type_id, subtype, revision, declared_quantity, counted_quantity "
            "FROM p2_intake_counts "
            "WHERE donation_id = ? AND donation_line_id = ? AND revision = ?",
            (form_id, line_id, revision),
        ).fetchone()
        if (
            row is None
            or row["item_type_id"] != src["item_type_id"]
            or row["subtype"] != src["subtype"]
            or int(row["declared_quantity"]) != int(src["quantity"])
        ):
            raise KeyError(line_id)
        counted_by_line[line_id] = int(row["counted_quantity"])
    return counted_by_line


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
    from_dt = to_dt = None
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
        # Preserve canonical unique list sorted deterministically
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


def build_line_snapshot_json(line_row: sqlite3.Row) -> str:
    """Canonical server-derived snapshot JSON for p2_intake_counts (never trusts client)."""
    snapshot = {
        "id": int(line_row["id"]),
        "line_order": int(line_row["line_order"]),
        "item_type_id": str(line_row["item_type_id"]),
        "subtype": str(line_row["subtype"]),
        "attributes": json.loads(line_row["attributes_json"]),
        "condition": str(line_row["condition"]),
        "expiry_date": line_row["expiry_date"],
        "quantity": int(line_row["quantity"]),
    }
    return json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
