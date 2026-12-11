"""Fail-closed Phase 2 SQLite connection and activation guard (G6-06 / R2-01 / R2-02 / D2-11).

Existing Phase 1 ``app.v3.database.initialize`` stays untouched so V3 refuses
``PREPARED`` v4 databases. Phase 2 runtime operations require:
  - ``user_version == 4`` and exact V3 + Phase 2 schema shape (tables, columns,
    foreign keys, views, triggers, and explicit indexes matching canonical DDL)
  - ``PRAGMA foreign_keys = ON`` and empty ``PRAGMA foreign_key_check``
  - ``p2_meta.contract_version == CONTRACT_VERSION``
  - ``p2_meta.state == 'ACTIVE'`` and signed ``legacy_lot_policy``
  - Verified catalog seed/DB sync fingerprint and active V3 policy settings
  - Mandatory trusted server ``policy_loader`` returning a valid ``G5Policy``
    whose ``legacy_lot_policy`` matches ``p2_meta.legacy_lot_policy``
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Callable, Iterator

from app.v3.allocation_service import PolicyNotActive, canonical, context_from_connection
from app.v3.catalog import BY_ID
import app.v3.database as v3_db
from app.v3.phase2 import CONTRACT_VERSION, SCHEMA_VERSION
from app.v3.phase2.errors import Phase2Error

LABELS_PATH = Path(__file__).with_name("labels_vi.json")
BASELINE_CATALOG_PATH = Path(__file__).with_name("baseline_catalog.json")
V3_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schema.sql"
P2_SCHEMA_PATH = Path(__file__).with_name("schema.sql")
SCHEMA_INVENTORY_PATH = Path(__file__).resolve().parents[3] / "docs" / "phase2" / "SCHEMA_INVENTORY.json"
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


def _norm_sql(sql: str | None) -> str:
    if not sql:
        return ""
    no_comments = re.sub(r"--[^\n]*", "", sql)
    return re.sub(r"\s+", " ", no_comments).strip().rstrip(";").strip()


def _extract_table_columns(conn: sqlite3.Connection, table_name: str) -> list[tuple[Any, ...]]:
    rows = conn.execute(f'PRAGMA table_info("{table_name}")').fetchall()
    return [
        (
            str(r[1]),
            str(r[2]).upper(),
            int(r[3]),
            None if r[4] is None else _norm_sql(str(r[4])),
            int(r[5]),
        )
        for r in rows
    ]


def _extract_table_fks(conn: sqlite3.Connection, table_name: str) -> list[tuple[Any, ...]]:
    rows = conn.execute(f'PRAGMA foreign_key_list("{table_name}")').fetchall()
    return sorted(
        (str(r[2]), str(r[3]), str(r[4]), str(r[5]).upper(), str(r[6]).upper())
        for r in rows
    )


@lru_cache(maxsize=1)
def _expected_phase2_schema_contract() -> dict[str, Any]:
    """Build canonical V3 + Phase 2 schema contract (tables, columns, FKs, views, triggers, indexes)."""
    mem = sqlite3.connect(":memory:")
    try:
        mem.execute("PRAGMA foreign_keys = ON")
        mem.executescript(V3_SCHEMA_PATH.read_text(encoding="utf-8"))
        mem.executescript(P2_SCHEMA_PATH.read_text(encoding="utf-8"))

        tables: dict[str, dict[str, Any]] = {}
        views: dict[str, str] = {}
        triggers: dict[str, tuple[str, str]] = {}
        indexes: dict[str, tuple[str, str]] = {}

        rows = mem.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' AND sql IS NOT NULL "
            "ORDER BY type, name"
        ).fetchall()
        for obj_type, name, tbl_name, sql in rows:
            norm = _norm_sql(sql)
            if obj_type == "table":
                tables[name] = {
                    "sql_norm": norm,
                    "columns": _extract_table_columns(mem, name),
                    "foreign_keys": _extract_table_fks(mem, name),
                }
            elif obj_type == "view":
                views[name] = norm
            elif obj_type == "trigger":
                triggers[name] = (str(tbl_name), norm)
            elif obj_type == "index":
                indexes[name] = (str(tbl_name), norm)

        if SCHEMA_INVENTORY_PATH.is_file():
            inventory = json.loads(SCHEMA_INVENTORY_PATH.read_text(encoding="utf-8"))
            inv_tables = {k for k, v in inventory.items() if v.get("kind") == "table"}
            inv_views = {k for k, v in inventory.items() if v.get("kind") == "view"}
            if inv_tables != set(tables) or inv_views != set(views):
                raise RuntimeError("Canonical schema.sql diverges from SCHEMA_INVENTORY.json")

        return {
            "tables": tables,
            "views": views,
            "triggers": triggers,
            "indexes": indexes,
        }
    finally:
        mem.close()


def audit_phase2_schema_integrity(conn: sqlite3.Connection) -> tuple[list[str], str | None]:
    """Audit live V4 DB schema against canonical RC0 V3 + Phase 2 DDL without mutating anything.

    Returns ``(issues, error_code_hint)`` where ``issues`` is empty iff the schema matches.
    """
    issues: list[str] = []
    error_hint: str | None = None

    def _add(msg: str, hint: str) -> None:
        nonlocal error_hint
        issues.append(msg)
        if error_hint is None:
            error_hint = hint

    try:
        fk_enabled = int(conn.execute("PRAGMA foreign_keys").fetchone()[0])
        if fk_enabled != 1:
            _add("PRAGMA foreign_keys is disabled (expected ON)", "PHASE2_FOREIGN_KEY_VIOLATION")

        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if version != SCHEMA_VERSION:
            _add(
                f"Expected PRAGMA user_version={SCHEMA_VERSION}, got {version}",
                "PHASE2_SCHEMA_NOT_READY",
            )
            return issues, error_hint

        expected = _expected_phase2_schema_contract()
        live_rows = conn.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' AND sql IS NOT NULL"
        ).fetchall()

        live_tables: dict[str, str] = {}
        live_views: dict[str, str] = {}
        live_triggers: dict[str, tuple[str, str]] = {}
        live_indexes: dict[str, tuple[str, str]] = {}
        for row in live_rows:
            obj_type, name, tbl_name, sql = str(row[0]), str(row[1]), str(row[2]), _norm_sql(str(row[3]))
            if obj_type == "table":
                live_tables[name] = sql
            elif obj_type == "view":
                live_views[name] = sql
            elif obj_type == "trigger":
                live_triggers[name] = (tbl_name, sql)
            elif obj_type == "index":
                live_indexes[name] = (tbl_name, sql)

        # 1. Tables, columns, foreign keys, and table DDL
        for tname, tspec in sorted(expected["tables"].items()):
            if tname not in live_tables:
                _add(f"Missing required table {tname!r}", "PHASE2_SCHEMA_INCOMPLETE")
                continue
            live_cols = _extract_table_columns(conn, tname)
            if live_cols != tspec["columns"]:
                _add(f"Table {tname!r} column layout diverges from canonical schema", "PHASE2_SCHEMA_INVALID")
            live_fks = _extract_table_fks(conn, tname)
            if live_fks != tspec["foreign_keys"]:
                _add(f"Table {tname!r} foreign keys diverge from canonical schema", "PHASE2_SCHEMA_INVALID")
            if live_tables[tname] != tspec["sql_norm"]:
                _add(f"Table {tname!r} SQL definition/constraints diverge from canonical schema", "PHASE2_SCHEMA_INVALID")

        # 2. Views
        for vname, vsql in sorted(expected["views"].items()):
            if vname not in live_views:
                _add(f"Missing required view {vname!r}", "PHASE2_SCHEMA_INCOMPLETE")
            elif live_views[vname] != vsql:
                _add(f"View {vname!r} SQL definition diverges from canonical schema", "PHASE2_SCHEMA_INVALID")

        # 3. Triggers (all V3 + Phase 2 defense-in-depth triggers; catches DROP or no-op replacement)
        for tr_name, (tr_tbl, tr_sql) in sorted(expected["triggers"].items()):
            if tr_name not in live_triggers:
                _add(f"Missing required trigger {tr_name!r} on table {tr_tbl!r}", "PHASE2_SCHEMA_INCOMPLETE")
            else:
                live_tbl, live_sql = live_triggers[tr_name]
                if live_tbl != tr_tbl or live_sql != tr_sql:
                    _add(
                        f"Trigger {tr_name!r} definition diverges from canonical schema",
                        "PHASE2_SCHEMA_INVALID",
                    )

        # 4. Explicit indexes
        for ix_name, (ix_tbl, ix_sql) in sorted(expected["indexes"].items()):
            if ix_name not in live_indexes:
                _add(f"Missing required index {ix_name!r} on table {ix_tbl!r}", "PHASE2_SCHEMA_INCOMPLETE")
            else:
                live_tbl, live_sql = live_indexes[ix_name]
                if live_tbl != ix_tbl or live_sql != ix_sql:
                    _add(
                        f"Index {ix_name!r} definition diverges from canonical schema",
                        "PHASE2_SCHEMA_INVALID",
                    )

        # 5. Foreign key data integrity check (only when tables exist so SQLite doesn't fail on missing table)
        if not issues:
            fk_violations = conn.execute("PRAGMA foreign_key_check").fetchall()
            if fk_violations:
                _add(
                    f"PRAGMA foreign_key_check returned {len(fk_violations)} violation(s)",
                    "PHASE2_FOREIGN_KEY_VIOLATION",
                )
    except sqlite3.Error as exc:
        _add(f"SQLite schema inspection error: {exc}", "PHASE2_SCHEMA_INVALID")

    return issues, error_hint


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
    """Fail closed unless DB is schema v4, intact (tables/views/triggers/indexes/FKs), ACTIVE, and policy-verified."""
    if not conn.in_transaction or conn.row_factory is not sqlite3.Row:
        raise Phase2Error(
            503,
            "PHASE2_TRANSACTION_REQUIRED",
            "Kết nối kiểm chứng Phase 2 bắt buộc mở trong giao dịch chuẩn.",
        )

    _verify_seed_catalog_fingerprint()

    schema_issues, hint = audit_phase2_schema_integrity(conn)
    if schema_issues:
        code = hint or "PHASE2_SCHEMA_INVALID"
        msg_map = {
            "PHASE2_SCHEMA_NOT_READY": "Cơ sở dữ liệu chưa được nâng cấp lên cấu trúc Phase 2 (v4).",
            "PHASE2_SCHEMA_INCOMPLETE": "Cấu trúc bảng, khung nhìn, trigger hoặc chỉ mục Phase 2 bị thiếu.",
            "PHASE2_FOREIGN_KEY_VIOLATION": "Phát hiện lỗi toàn vẹn khóa ngoại trong cơ sở dữ liệu.",
            "PHASE2_SCHEMA_INVALID": "Cấu trúc hoặc định nghĩa cơ sở dữ liệu Phase 2 không khớp hợp đồng RC0.",
        }
        raise Phase2Error(503, code, msg_map.get(code, msg_map["PHASE2_SCHEMA_INVALID"]))

    try:
        meta = conn.execute(
            "SELECT contract_version, state, prepared_at, legacy_lot_policy "
            "FROM p2_meta WHERE id = 1"
        ).fetchone()
    except sqlite3.Error as exc:
        raise Phase2Error(
            503,
            "PHASE2_SCHEMA_INVALID",
            "Không thể đọc cấu hình kích hoạt Phase 2 (p2_meta).",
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

    # R2-01: Mandatory trusted server policy loader on all ACTIVE Phase 2 runtime paths
    if policy_loader is None:
        raise Phase2Error(
            503,
            "PHASE2_POLICY_UNSIGNED",
            "Chưa cung cấp bộ tải chính sách Phase 2 đã được phê duyệt trên máy chủ.",
        )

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
    try:
        checked_policy = loaded.checked()
    except Exception as exc:
        raise Phase2Error(
            503,
            "PHASE2_POLICY_INVALID",
            "Đối tượng cấu hình G5Policy không hợp lệ.",
        ) from exc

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
    """Open a guarded transaction on an ACTIVE Phase 2 v4 SQLite database with mandatory policy verification."""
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


def make_phase2_db_factory(
    policy_loader: Callable[[sqlite3.Connection], Any] | None,
    *,
    db_path: Path | None = None,
) -> Callable[..., Any]:
    """Bind a trusted server ``policy_loader`` into a reusable ``db_factory(*, write=False)``."""

    @contextmanager
    def _db_factory(*, write: bool = False) -> Iterator[sqlite3.Connection]:
        with get_phase2_db(write=write, db_path=db_path, policy_loader=policy_loader) as conn:
            yield conn

    return _db_factory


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
