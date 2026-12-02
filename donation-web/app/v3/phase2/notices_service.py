"""G6-02 durable event notice projection, owner-scoped listing, and idempotent read (D2-10).

All notices are projected strictly from committed rows in:
  - ``p2_intake_counts`` -> ``INTAKE_COUNTED`` (donor)
  - ``review_records`` -> ``DONATION_REVIEWED`` (donor), ``REQUEST_REVIEWED`` (recipient)
  - ``commitments`` (of ``APPROVED`` runs) -> ``ALLOCATION_APPROVED`` (recipient; source_id = commitments.id)
  - ``handover_events`` -> ``READY`` (recipient), ``DONOR_RECEIPT`` (donor),
    ``RECIPIENT_RECEIPT`` (recipient), ``CANCELLED`` (both affected donor & recipient)

Messages use localized Vietnamese labels from ``labels_vi.json`` and never include
counterpart identities, contact details, raw Admin/Donor/Recipient notes, or AI prompts.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import sqlite3
from typing import Collection, Iterable

from app.v3.catalog import BY_ID
from app.v3.phase2.contracts import NoticeOut, NoticePage, NoticeType
from app.v3.phase2.db_phase2 import (
    has_table,
    load_labels_vi,
    normalize_db_utc_z,
    parse_utc_z,
    utc_now_z,
)
from app.v3.phase2.errors import Phase2Error

REPORT_S01_NOTICE_TYPES: frozenset[str] = frozenset(
    {
        "INTAKE_COUNTED",
        "READY",
        "DONOR_RECEIPT",
        "RECIPIENT_RECEIPT",
    }
)

ALL_D2_10_NOTICE_TYPES: frozenset[str] = frozenset(
    {
        "INTAKE_COUNTED",
        "DONATION_REVIEWED",
        "REQUEST_REVIEWED",
        "ALLOCATION_APPROVED",
        "READY",
        "DONOR_RECEIPT",
        "RECIPIENT_RECEIPT",
        "CANCELLED",
    }
)

NOTICE_CUTOFF_SETTING_KEY = "p2_notice_cutoff_utc"
NOTICE_TYPES_SETTING_KEY = "p2_notice_enabled_types"

_SOURCE_ORDER: dict[str, int] = {
    "INTAKE": 1,
    "REVIEW": 2,
    "ALLOCATION": 3,
    "HANDOVER": 4,
}

_TYPE_ORDER: dict[str, int] = {
    "INTAKE_COUNTED": 1,
    "DONATION_REVIEWED": 2,
    "REQUEST_REVIEWED": 3,
    "ALLOCATION_APPROVED": 4,
    "READY": 5,
    "DONOR_RECEIPT": 6,
    "RECIPIENT_RECEIPT": 7,
    "CANCELLED": 8,
}


@dataclass(frozen=True)
class _NoticeCandidate:
    created_dt: datetime
    created_at_z: str
    source_kind: str
    source_id: int
    notice_type: str
    user_id: int
    item_type_id: str | None
    quantity: int | None
    message: str


def _item_vi(item_type_id: str) -> str:
    labels = load_labels_vi()
    return labels["item"].get(item_type_id, BY_ID[item_type_id]["name"])


def _unit_vi(item_type_id: str) -> str:
    labels = load_labels_vi()
    unit_code = BY_ID[item_type_id]["unit"]
    return labels["unit"].get(unit_code, unit_code)


def _status_vi(status_code: str) -> str:
    labels = load_labels_vi()
    return labels["status"].get(status_code, status_code)


def _read_json_setting(conn: sqlite3.Connection, key: str) -> object | None:
    row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None:
        return None
    return json.loads(row["value_json"])


def configure_notice_cutover(
    conn: sqlite3.Connection,
    *,
    cutoff_utc: str,
    enabled_types: Iterable[NoticeType] | None = None,
) -> None:
    """Persist durable notice cutover timestamp (and optional enabled notice type set) in settings."""
    parse_utc_z(cutoff_utc, field_path="cutoff_utc")
    now = utc_now_z()
    conn.execute(
        "INSERT INTO settings(key, value_json, updated_at) VALUES(?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at",
        (NOTICE_CUTOFF_SETTING_KEY, json.dumps(cutoff_utc), now),
    )
    if enabled_types is not None:
        normalized = sorted(set(enabled_types))
        unknown = set(normalized) - ALL_D2_10_NOTICE_TYPES
        if unknown:
            raise Phase2Error(
                422,
                "INVALID_NOTICE_TYPES",
                f"Loại thông báo không hợp lệ: {', '.join(sorted(unknown))}",
                ["enabled_types"],
            )
        conn.execute(
            "INSERT INTO settings(key, value_json, updated_at) VALUES(?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at",
            (NOTICE_TYPES_SETTING_KEY, json.dumps(normalized), now),
        )


def _resolve_cutoff_and_types(
    conn: sqlite3.Connection,
    *,
    cutoff_utc: str | None,
    notice_types: Collection[str] | None,
) -> tuple[datetime | None, frozenset[str]]:
    raw_cutoff = cutoff_utc
    if raw_cutoff is None:
        cfg_cutoff = _read_json_setting(conn, NOTICE_CUTOFF_SETTING_KEY)
        if isinstance(cfg_cutoff, str):
            raw_cutoff = cfg_cutoff
    if raw_cutoff is None:
        # Fail closed against historical spam when no explicit cutover is configured.
        return None, frozenset()

    cutoff_dt = parse_utc_z(raw_cutoff, field_path="cutoff_utc")

    if notice_types is not None:
        types_set = frozenset(notice_types)
    else:
        cfg_types = _read_json_setting(conn, NOTICE_TYPES_SETTING_KEY)
        if isinstance(cfg_types, list) and all(isinstance(x, str) for x in cfg_types):
            types_set = frozenset(cfg_types)
        else:
            types_set = ALL_D2_10_NOTICE_TYPES

    unknown = types_set - ALL_D2_10_NOTICE_TYPES
    if unknown:
        raise Phase2Error(
            422,
            "INVALID_NOTICE_TYPES",
            f"Loại thông báo không được hỗ trợ: {', '.join(sorted(unknown))}",
            ["notice_types"],
        )
    return cutoff_dt, types_set


def project_notices(
    conn: sqlite3.Connection,
    *,
    cutoff_utc: str | None = None,
    notice_types: Collection[NoticeType | str] | None = None,
) -> int:
    """Idempotently project committed business events after ``cutoff_utc`` into ``p2_notices``.

    Returns the number of newly inserted notice rows (0 on exact replay or when no cutoff is set).
    """
    if not has_table(conn, "p2_notices"):
        return 0

    cutoff_dt, enabled = _resolve_cutoff_and_types(
        conn,
        cutoff_utc=cutoff_utc,
        notice_types=notice_types,
    )
    if cutoff_dt is None or not enabled:
        return 0

    candidates: list[_NoticeCandidate] = []

    # 1. INTAKE_COUNTED -> Donor
    if "INTAKE_COUNTED" in enabled and has_table(conn, "p2_intake_counts"):
        intake_rows = conn.execute(
            "SELECT c.id, c.donation_id, c.item_type_id, c.revision, "
            "c.declared_quantity, c.counted_quantity, c.recorded_at, f.donor_id "
            "FROM p2_intake_counts c "
            "JOIN donation_forms f ON f.id = c.donation_id "
            "ORDER BY c.id"
        ).fetchall()
        for r in intake_rows:
            ts_z = normalize_db_utc_z(str(r["recorded_at"]))
            dt = parse_utc_z(ts_z)
            if dt < cutoff_dt:
                continue
            item_id = str(r["item_type_id"])
            counted_q = int(r["counted_quantity"])
            declared_q = int(r["declared_quantity"])
            msg = (
                f"Phiếu quyên góp #{r['donation_id']} (phiên bản {r['revision']}): "
                f"Đã kiểm đếm {counted_q}/{declared_q} {_unit_vi(item_id)} {_item_vi(item_id)}."
            )
            candidates.append(
                _NoticeCandidate(
                    created_dt=dt,
                    created_at_z=ts_z,
                    source_kind="INTAKE",
                    source_id=int(r["id"]),
                    notice_type="INTAKE_COUNTED",
                    user_id=int(r["donor_id"]),
                    item_type_id=item_id,
                    quantity=counted_q,
                    message=msg,
                )
            )

    # 2. DONATION_REVIEWED -> Donor
    if "DONATION_REVIEWED" in enabled:
        don_reviews = conn.execute(
            "SELECT r.id, r.donation_id, r.revision, r.decision, r.created_at, "
            "d.donor_id, d.revision AS live_revision "
            "FROM review_records r "
            "JOIN donation_forms d ON d.id = r.donation_id "
            "WHERE r.donation_id IS NOT NULL "
            "ORDER BY r.id"
        ).fetchall()
        for r in don_reviews:
            ts_z = normalize_db_utc_z(str(r["created_at"]))
            dt = parse_utc_z(ts_z)
            if dt < cutoff_dt:
                continue
            don_id = int(r["donation_id"])
            line_summary = conn.execute(
                "SELECT count(DISTINCT item_type_id) AS n_types, min(item_type_id) AS only_type, "
                "coalesce(sum(approved_quantity), 0) AS total_approved "
                "FROM donation_lines WHERE donation_id = ?",
                (don_id,),
            ).fetchone()
            item_id = (
                str(line_summary["only_type"])
                if line_summary is not None and int(line_summary["n_types"]) == 1
                else None
            )
            qty = (
                int(line_summary["total_approved"])
                if (
                    r["decision"] == "APPROVED"
                    and int(r["revision"]) == int(r["live_revision"])
                    and line_summary is not None
                )
                else None
            )
            msg = (
                f"Phiếu quyên góp #{don_id} (phiên bản {r['revision']}): "
                f"Kết quả xét duyệt — {_status_vi(str(r['decision']))}."
            )
            candidates.append(
                _NoticeCandidate(
                    created_dt=dt,
                    created_at_z=ts_z,
                    source_kind="REVIEW",
                    source_id=int(r["id"]),
                    notice_type="DONATION_REVIEWED",
                    user_id=int(r["donor_id"]),
                    item_type_id=item_id,
                    quantity=qty,
                    message=msg,
                )
            )

    # 3. REQUEST_REVIEWED -> Recipient
    if "REQUEST_REVIEWED" in enabled:
        req_reviews = conn.execute(
            "SELECT r.id, r.request_id, r.revision, r.decision, r.created_at, "
            "q.recipient_id, q.revision AS live_revision "
            "FROM review_records r "
            "JOIN request_forms q ON q.id = r.request_id "
            "WHERE r.request_id IS NOT NULL "
            "ORDER BY r.id"
        ).fetchall()
        for r in req_reviews:
            ts_z = normalize_db_utc_z(str(r["created_at"]))
            dt = parse_utc_z(ts_z)
            if dt < cutoff_dt:
                continue
            req_id = int(r["request_id"])
            line_summary = conn.execute(
                "SELECT count(DISTINCT item_type_id) AS n_types, min(item_type_id) AS only_type, "
                "coalesce(sum(approved_quantity), 0) AS total_approved "
                "FROM request_lines WHERE request_id = ?",
                (req_id,),
            ).fetchone()
            item_id = (
                str(line_summary["only_type"])
                if line_summary is not None and int(line_summary["n_types"]) == 1
                else None
            )
            qty = (
                int(line_summary["total_approved"])
                if (
                    r["decision"] == "APPROVED"
                    and int(r["revision"]) == int(r["live_revision"])
                    and line_summary is not None
                )
                else None
            )
            msg = (
                f"Phiếu yêu cầu #{req_id} (phiên bản {r['revision']}): "
                f"Kết quả xét duyệt — {_status_vi(str(r['decision']))}."
            )
            candidates.append(
                _NoticeCandidate(
                    created_dt=dt,
                    created_at_z=ts_z,
                    source_kind="REVIEW",
                    source_id=int(r["id"]),
                    notice_type="REQUEST_REVIEWED",
                    user_id=int(r["recipient_id"]),
                    item_type_id=item_id,
                    quantity=qty,
                    message=msg,
                )
            )

    # 4. ALLOCATION_APPROVED -> Recipient (source_id MUST be commitments.id, APPROVED runs only)
    if "ALLOCATION_APPROVED" in enabled:
        alloc_rows = conn.execute(
            "SELECT c.id AS commitment_id, c.quantity, c.created_at, "
            "l.item_type_id, f.id AS request_id, f.recipient_id "
            "FROM commitments c "
            "JOIN allocation_lines a ON a.id = c.allocation_line_id "
            "JOIN allocation_runs r ON r.id = a.run_id "
            "JOIN request_lines l ON l.id = a.request_line_id "
            "JOIN request_forms f ON f.id = l.request_id "
            "WHERE r.status = 'APPROVED' "
            "ORDER BY c.id"
        ).fetchall()
        for r in alloc_rows:
            ts_z = normalize_db_utc_z(str(r["created_at"]))
            dt = parse_utc_z(ts_z)
            if dt < cutoff_dt:
                continue
            cid = int(r["commitment_id"])
            qty = int(r["quantity"])
            item_id = str(r["item_type_id"])
            msg = (
                f"Cam kết #{cid}: Đã duyệt phân bổ {qty} {_unit_vi(item_id)} "
                f"{_item_vi(item_id)} cho phiếu yêu cầu #{r['request_id']}."
            )
            candidates.append(
                _NoticeCandidate(
                    created_dt=dt,
                    created_at_z=ts_z,
                    source_kind="ALLOCATION",
                    source_id=cid,
                    notice_type="ALLOCATION_APPROVED",
                    user_id=int(r["recipient_id"]),
                    item_type_id=item_id,
                    quantity=qty,
                    message=msg,
                )
            )

    # 5. HANDOVER events -> READY, DONOR_RECEIPT, RECIPIENT_RECEIPT, CANCELLED
    if enabled & {"READY", "DONOR_RECEIPT", "RECIPIENT_RECEIPT", "CANCELLED"}:
        handover_rows = conn.execute(
            "SELECT e.id AS event_id, e.commitment_id, e.kind, e.quantity, e.created_at, "
            "i.item_type_id, df.donor_id, rf.recipient_id "
            "FROM handover_events e "
            "JOIN commitments c ON c.id = e.commitment_id "
            "JOIN allocation_lines a ON a.id = c.allocation_line_id "
            "JOIN inventory_lots i ON i.id = a.lot_id "
            "JOIN donation_lines d ON d.id = i.donation_line_id "
            "JOIN donation_forms df ON df.id = d.donation_id "
            "JOIN request_lines q ON q.id = a.request_line_id "
            "JOIN request_forms rf ON rf.id = q.request_id "
            "ORDER BY e.id"
        ).fetchall()
        for r in handover_rows:
            ts_z = normalize_db_utc_z(str(r["created_at"]))
            dt = parse_utc_z(ts_z)
            if dt < cutoff_dt:
                continue
            eid = int(r["event_id"])
            cid = int(r["commitment_id"])
            kind = str(r["kind"])
            qty = int(r["quantity"])
            item_id = str(r["item_type_id"])
            donor_id = int(r["donor_id"])
            recipient_id = int(r["recipient_id"])

            if kind == "READY" and "READY" in enabled:
                candidates.append(
                    _NoticeCandidate(
                        created_dt=dt,
                        created_at_z=ts_z,
                        source_kind="HANDOVER",
                        source_id=eid,
                        notice_type="READY",
                        user_id=recipient_id,
                        item_type_id=item_id,
                        quantity=qty,
                        message=(
                            f"Cam kết #{cid}: {qty} {_unit_vi(item_id)} "
                            f"{_item_vi(item_id)} đã sẵn sàng để nhận."
                        ),
                    )
                )
            elif kind == "RECEIVED":
                if "DONOR_RECEIPT" in enabled:
                    candidates.append(
                        _NoticeCandidate(
                            created_dt=dt,
                            created_at_z=ts_z,
                            source_kind="HANDOVER",
                            source_id=eid,
                            notice_type="DONOR_RECEIPT",
                            user_id=donor_id,
                            item_type_id=item_id,
                            quantity=qty,
                            message=(
                                f"Cam kết #{cid}: Hệ thống ghi nhận đã bàn giao thành công "
                                f"{qty} {_unit_vi(item_id)} {_item_vi(item_id)}."
                            ),
                        )
                    )
                if "RECIPIENT_RECEIPT" in enabled:
                    candidates.append(
                        _NoticeCandidate(
                            created_dt=dt,
                            created_at_z=ts_z,
                            source_kind="HANDOVER",
                            source_id=eid,
                            notice_type="RECIPIENT_RECEIPT",
                            user_id=recipient_id,
                            item_type_id=item_id,
                            quantity=qty,
                            message=(
                                f"Cam kết #{cid}: Đã xác nhận nhận "
                                f"{qty} {_unit_vi(item_id)} {_item_vi(item_id)}."
                            ),
                        )
                    )
            elif kind == "CANCELLED" and "CANCELLED" in enabled:
                cancel_msg = (
                    f"Cam kết #{cid}: Đã hủy {qty} {_unit_vi(item_id)} "
                    f"{_item_vi(item_id)} trong cam kết bàn giao."
                )
                for affected_uid in (donor_id, recipient_id):
                    candidates.append(
                        _NoticeCandidate(
                            created_dt=dt,
                            created_at_z=ts_z,
                            source_kind="HANDOVER",
                            source_id=eid,
                            notice_type="CANCELLED",
                            user_id=affected_uid,
                            item_type_id=item_id,
                            quantity=qty,
                            message=cancel_msg,
                        )
                    )

    candidates.sort(
        key=lambda c: (
            c.created_dt,
            _SOURCE_ORDER[c.source_kind],
            c.source_id,
            _TYPE_ORDER[c.notice_type],
            c.user_id,
        )
    )

    inserted = 0
    for c in candidates:
        event_key = f"{c.source_kind}:{c.source_id}"
        cur = conn.execute(
            "INSERT OR IGNORE INTO p2_notices("
            "user_id, event_key, type, source_kind, source_id, "
            "item_type_id, quantity, message, created_at"
            ") VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                c.user_id,
                event_key,
                c.notice_type,
                c.source_kind,
                c.source_id,
                c.item_type_id,
                c.quantity,
                c.message,
                c.created_at_z,
            ),
        )
        if cur.rowcount == 1:
            inserted += 1
    return inserted


def _row_to_notice_out(row: sqlite3.Row) -> NoticeOut:
    read_raw = row["read_at"]
    return NoticeOut(
        id=int(row["id"]),
        type=row["type"],
        event_key=str(row["event_key"]),
        message=str(row["message"]),
        quantity=int(row["quantity"]) if row["quantity"] is not None else None,
        item_type_id=str(row["item_type_id"]) if row["item_type_id"] is not None else None,
        created_at=normalize_db_utc_z(str(row["created_at"])),
        read_at=normalize_db_utc_z(str(read_raw)) if read_raw is not None else None,
    )


def list_notices(
    conn: sqlite3.Connection,
    user_id: int,
    *,
    unread_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> NoticePage:
    """Owner-scoped read-only notice pagination (owner filter applied BEFORE pagination)."""
    if not (1 <= int(limit) <= 100):
        raise Phase2Error(422, "INVALID_PAGINATION", "Tham số limit phải nằm trong khoảng 1..100.", ["limit"])
    if int(offset) < 0:
        raise Phase2Error(422, "INVALID_PAGINATION", "Tham số offset không được âm.", ["offset"])

    unread_count = int(
        conn.execute(
            "SELECT count(*) FROM p2_notices WHERE user_id = ? AND read_at IS NULL",
            (int(user_id),),
        ).fetchone()[0]
    )

    if unread_only:
        rows = conn.execute(
            "SELECT * FROM p2_notices "
            "WHERE user_id = ? AND read_at IS NULL "
            "ORDER BY id DESC LIMIT ? OFFSET ?",
            (int(user_id), int(limit), int(offset)),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM p2_notices "
            "WHERE user_id = ? "
            "ORDER BY id DESC LIMIT ? OFFSET ?",
            (int(user_id), int(limit), int(offset)),
        ).fetchall()

    return NoticePage(
        items=[_row_to_notice_out(r) for r in rows],
        unread_count=unread_count,
        limit=int(limit),
        offset=int(offset),
    )


def mark_notice_read(
    conn: sqlite3.Connection,
    user_id: int,
    notice_id: int,
    *,
    now_utc: str | None = None,
) -> NoticeOut:
    """Mark a notice read once for its exact owner; wrong owner or missing returns 404."""
    if int(notice_id) < 1:
        raise Phase2Error(422, "INVALID_NOTICE_ID", "Mã thông báo phải là số nguyên dương.", ["notice_id"])

    row = conn.execute(
        "SELECT * FROM p2_notices WHERE id = ? AND user_id = ?",
        (int(notice_id), int(user_id)),
    ).fetchone()
    if row is None:
        raise Phase2Error(404, "NOTICE_NOT_FOUND", "Không tìm thấy thông báo.")

    if row["read_at"] is not None:
        return _row_to_notice_out(row)

    created_z = normalize_db_utc_z(str(row["created_at"]))
    created_dt = parse_utc_z(created_z)
    if now_utc is not None:
        read_dt = parse_utc_z(now_utc, field_path="now_utc")
        if read_dt < created_dt:
            raise Phase2Error(
                422,
                "INVALID_READ_TIMESTAMP",
                "Thời điểm đánh dấu đã đọc không thể sớm hơn thời điểm tạo thông báo.",
                ["now_utc"],
            )
        read_ts = now_utc
    else:
        wall_dt = datetime.now(timezone.utc)
        effective_dt = wall_dt if wall_dt >= created_dt else created_dt
        read_ts = effective_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    conn.execute(
        "UPDATE p2_notices SET read_at = ? WHERE id = ? AND user_id = ? AND read_at IS NULL",
        (read_ts, int(notice_id), int(user_id)),
    )
    updated = conn.execute(
        "SELECT * FROM p2_notices WHERE id = ? AND user_id = ?",
        (int(notice_id), int(user_id)),
    ).fetchone()
    assert updated is not None
    return _row_to_notice_out(updated)
