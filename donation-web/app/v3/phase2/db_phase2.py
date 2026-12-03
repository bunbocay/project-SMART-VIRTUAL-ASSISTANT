"""Fail-closed Phase 2 SQLite connection and activation guard (G6-06 / G6-P0-02 / D2-11).

Existing Phase 1 ``app.v3.database.initialize`` stays untouched so V3 refuses
``PREPARED`` v4 databases. Phase 2 runtime operations require:
  - ``user_version == 4`` and complete V3 + Phase 2 schema objects
  - ``p2_meta.contract_version == CONTRACT_VERSION``
  - ``p2_meta.state == 'ACTIVE'`` and signed ``legacy_lot_policy``
  - Verified catalog seed/DB sync fingerprint and active V3 policy settings
  - Matching reviewed ``G5Policy`` when a server policy loader is supplied
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Callable, Iterator

from app.v3.allocation_service import PolicyNotActive, canonical, context_from_connection
from app.v3.catalog import BY_ID
import app.v3.database as v3_db
from app.v3.phase2 import CONTRACT_VERSION, SCHEMA_VERSION
from app.v3.phase2.errors import Phase2Error

LABELS_PATH = Path(__file__).with_name("labels_vi.json")
BASELINE_CATALOG_PATH = Path(__file__).with_name("baseline_catalog.json")
_LABELS_CACHE: dict[str, dict[str, str]] | None = None

REQUIRED_V3_SCHEMA_OBJECTS = frozenset(
    {
        "users",
        "sessions",
        "item_types",
        "settings",
        "donation_forms",
        "donation_lines",
        "donation_images",
        "request_forms",
        "request_lines",
        "ai_assessments",
        "review_records",
        "inventory_lots",
        "allocation_runs",
        "allocation_lines",
        "commitments",
        "token_events",
        "handover_events",
        "audit_events",
        "v_commitment_quantities",
        "v_inventory_quantities",
        "v_request_quantities",
        "v_token_held",
    }
)

REQUIRED_P2_SCHEMA_OBJECTS = frozenset(
    {
        "p2_meta",
        "p2_legacy_lots",
        "p2_intake_counts",
        "p2_notices",
        "p2_ai_operations",
        "p2_ai_attempts",
    }
)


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
    try:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table_name,),
        ).fetchone()
        return row is not None
    except sqlite3.Error:
        return False


def _verify_seed_catalog_fingerprint() -> None:
    baseline = {
        x["id"]: x
        for x in json.loads(BASELINE_CATALOG_PATH.read_text(encoding="utf-8"))
    }
    if canonical(baseline) != canonical(BY_ID):
        raise Phase2Error(
            503,
            "PHASE2_CATALOG_SEED_MISMATCH",
            "Danh mục vật phẩm nền tảng không khớp bản chuẩn RC0.",
        )


def verify_phase2_active(
    conn: sqlite3.Connection,
    *,
    policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
) -> dict[str, Any]:
    """Fail closed unless DB is schema v4, contract-matched, ACTIVE, and policy-verified."""
    if not conn.in_transaction or conn.row_factory is not sqlite3.Row:
        raise Phase2Error(
            503,
            "PHASE2_TRANSACTION_REQUIRED",
            "Kết nối kiểm chứng Phase 2 bắt buộc mở trong giao dịch chuẩn.",
        )

    _verify_seed_catalog_fingerprint()

    try:
        version_row = conn.execute("PRAGMA user_version").fetchone()
        version = int(version_row[0]) if version_row else 0
        if version != SCHEMA_VERSION:
            raise Phase2Error(
                503,
                "PHASE2_SCHEMA_NOT_READY",
                "Cơ sở dữ liệu chưa được nâng cấp lên cấu trúc Phase 2 (v4).",
            )

        present_objects = {
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
            ).fetchall()
        }
        required_all = REQUIRED_V3_SCHEMA_OBJECTS | REQUIRED_P2_SCHEMA_OBJECTS
        if not required_all.issubset(present_objects):
            raise Phase2Error(
                503,
                "PHASE2_SCHEMA_INCOMPLETE",
                "Cấu trúc bảng hoặc khung nhìn Phase 2 bị thiếu hoặc không đồng bộ.",
            )

        if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise Phase2Error(
                503,
                "PHASE2_FOREIGN_KEY_VIOLATION",
                "Phát hiện lỗi toàn vẹn khóa ngoại trong cơ sở dữ liệu.",
            )

        meta = conn.execute(
            "SELECT contract_version, state, prepared_at, legacy_lot_policy "
            "FROM p2_meta WHERE id = 1"
        ).fetchone()
    except Phase2Error:
        raise
    except sqlite3.Error as exc:
        raise Phase2Error(
            503,
            "PHASE2_SCHEMA_INVALID",
            "Không thể đọc cấu trúc cơ sở dữ liệu Phase 2 hợp lệ.",
        ) from exc

    if meta is None:
        raise Phase2Error(
            503,
            "PHASE2_META_MISSING",
            "Thiếu bản ghi cấu hình kích hoạt Phase 2 (p2_meta).",
        )
    if meta["contract_version"] != CONTRACT_VERSION:
        raise Phase2Error(
            503,
            "PHASE2_CONTRACT_MISMATCH",
            "Phiên bản hợp đồng dữ liệu Phase 2 không khớp bản được hỗ trợ.",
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

    try:
        ctx = context_from_connection(conn)
    except PolicyNotActive as exc:
        raise Phase2Error(
            503,
            "PHASE2_POLICY_NOT_ACTIVE",
            "Chính sách vận hành/danh mục chưa được kích hoạt hoặc không đồng bộ.",
        ) from exc

    checked_policy = None
    if policy_loader is not None:
        from app.v3.phase2.g5 import G5Policy

        try:
            loaded = policy_loader(conn)
        except Phase2Error:
            raise
        except Exception as exc:
            raise Phase2Error(
                503,
                "PHASE2_POLICY_LOADER_FAILED",
                "Không thể tải cấu hình chính sách Phase 2 đã phê duyệt.",
            ) from exc
        if not isinstance(loaded, G5Policy):
            raise Phase2Error(
                503,
                "PHASE2_POLICY_UNSIGNED",
                "Chưa cung cấp đối tượng G5Policy hợp lệ từ máy chủ.",
            )
        checked_policy = loaded.checked()
        if checked_policy.legacy_lot_policy != meta["legacy_lot_policy"]:
            raise Phase2Error(
                503,
                "PHASE2_POLICY_MISMATCH",
                "Chính sách lô lịch sử trong G5Policy không khớp p2_meta.legacy_lot_policy.",
            )

    return {
        "contract_version": str(meta["contract_version"]),
        "state": str(meta["state"]),
        "prepared_at": str(meta["prepared_at"]),
        "legacy_lot_policy": str(meta["legacy_lot_policy"]),
        "context": ctx,
        "g5_policy": checked_policy,
    }


@contextmanager
def get_phase2_db(
    *,
    write: bool = False,
    db_path: Path | None = None,
    policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
) -> Iterator[sqlite3.Connection]:
    """Open a guarded transaction on an ACTIVE Phase 2 v4 SQLite database."""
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
        verify_phase2_active(conn, policy_loader=policy_loader)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def open_phase2_readonly_inspection(
    db_path: Path | None = None,
) -> Iterator[sqlite3.Connection]:
    """Read-only offline inspection helper for migration/reconcile checks (never writes)."""
    target = Path(db_path) if db_path is not None else v3_db.DB_PATH
    if not target.is_file():
        raise Phase2Error(503, "PHASE2_DB_MISSING", "Không tìm thấy tệp cơ sở dữ liệu.")
    conn = sqlite3.connect(target, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA query_only = ON")
    try:
        conn.execute("BEGIN")
        yield conn
        conn.rollback()
    finally:
        conn.close()
