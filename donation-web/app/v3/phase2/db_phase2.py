"""Fail-closed Phase 2 SQLite connection and activation guard (G6-06 / D2-11).

Existing Phase 1 ``app.v3.database.initialize`` stays untouched so V3 refuses
``PREPARED`` v4 databases. Phase 2 runtime operations require ``user_version=4``
and ``p2_meta.state='ACTIVE'`` with a signed ``legacy_lot_policy``.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Iterator

import app.v3.database as v3_db
from app.v3.phase2 import SCHEMA_VERSION
from app.v3.phase2.errors import Phase2Error

LABELS_PATH = Path(__file__).with_name("labels_vi.json")
_LABELS_CACHE: dict[str, dict[str, str]] | None = None


def load_labels_vi() -> dict[str, dict[str, str]]:
    global _LABELS_CACHE
    if _LABELS_CACHE is None:
        _LABELS_CACHE = json.loads(LABELS_PATH.read_text(encoding="utf-8"))
    return _LABELS_CACHE


def utc_now_z() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_utc_z(value: str, *, field_path: str = "timestamp") -> datetime:
    """Strictly parse a UTC ISO-8601 timestamp ending with 'Z'."""
    if not isinstance(value, str) or not value.endswith("Z") or "T" not in value:
        raise Phase2Error(
            422,
            "INVALID_UTC_TIMESTAMP",
            "Thời gian phải theo chuẩn UTC ISO-8601 kết thúc bằng ký tự Z.",
            field_paths=[field_path],
        )
    try:
        dt = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise Phase2Error(
            422,
            "INVALID_UTC_TIMESTAMP",
            "Định dạng thời gian UTC không hợp lệ.",
            field_paths=[field_path],
        ) from exc
    if dt.utcoffset() != timezone.utc.utcoffset(dt):
        raise Phase2Error(
            422,
            "INVALID_UTC_TIMESTAMP",
            "Thời gian phải ở múi giờ UTC.",
            field_paths=[field_path],
        )
    return dt.astimezone(timezone.utc)


def normalize_db_utc_z(raw: str) -> str:
    """Normalize persisted SQLite UTC timestamps (+00:00 or Z) to canonical '...Z'."""
    s = str(raw).strip()
    if s.endswith("Z") and "T" in s:
        return s
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def has_table(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def verify_phase2_active(conn: sqlite3.Connection) -> dict[str, str]:
    """Fail closed unless the database is schema v4 and explicitly marked ACTIVE."""
    version_row = conn.execute("PRAGMA user_version").fetchone()
    version = int(version_row[0]) if version_row else 0
    if version != SCHEMA_VERSION or not has_table(conn, "p2_meta"):
        raise Phase2Error(
            503,
            "PHASE2_SCHEMA_NOT_READY",
            "Cơ sở dữ liệu chưa được nâng cấp lên cấu trúc Phase 2 hợp lệ.",
        )
    meta = conn.execute(
        "SELECT contract_version, state, prepared_at, legacy_lot_policy FROM p2_meta WHERE id = 1"
    ).fetchone()
    if meta is None:
        raise Phase2Error(
            503,
            "PHASE2_META_MISSING",
            "Thiếu bản ghi cấu hình kích hoạt Phase 2 (p2_meta).",
        )
    if meta["state"] != "ACTIVE":
        raise Phase2Error(
            503,
            "PHASE2_NOT_ACTIVE",
            "Cơ sở dữ liệu đang ở trạng thái chuẩn bị (PREPARED), chưa được kích hoạt chạy Phase 2.",
        )
    if meta["legacy_lot_policy"] not in ("GRANDFATHER", "REVERIFY"):
        raise Phase2Error(
            503,
            "PHASE2_LEGACY_POLICY_UNSIGNED",
            "Chưa thiết lập chính sách xử lý lô tồn kho lịch sử (legacy_lot_policy).",
        )
    return {
        "contract_version": str(meta["contract_version"]),
        "state": str(meta["state"]),
        "prepared_at": str(meta["prepared_at"]),
        "legacy_lot_policy": str(meta["legacy_lot_policy"]),
    }


@contextmanager
def get_phase2_db(
    *,
    write: bool = False,
    db_path: Path | None = None,
    require_active: bool = True,
) -> Iterator[sqlite3.Connection]:
    """Open a transaction on a Phase 2 v4 SQLite database without calling V3 initialize()."""
    target = Path(db_path) if db_path is not None else v3_db.DB_PATH
    if not target.is_file():
        raise Phase2Error(
            503,
            "PHASE2_DB_MISSING",
            "Không tìm thấy tệp cơ sở dữ liệu Phase 2.",
        )
    conn = sqlite3.connect(target, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if require_active:
            verify_phase2_active(conn)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
