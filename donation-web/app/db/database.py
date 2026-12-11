"""Shared SQLite access; non-destructive v0/v1 -> v2 migration."""
import os
import sqlite3
from pathlib import Path
from contextlib import contextmanager

BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.environ.get("F6U_DB_PATH", str(BASE_DIR / "data" / "inventory.db"))).expanduser().resolve()
SCHEMA_PATH = Path(__file__).with_name("schema.sql")
SCHEMA_VERSION = 2
OLD_COLUMNS = {"id", "name", "category", "quantity", "condition", "status", "expiry_date", "is_active", "created_at", "updated_at"}
TABLES = {"items", "donation_forms", "donation_lines", "request_forms", "request_lines", "allocation_runs", "allocation_lines"}


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _execute_schema(conn):
    # executescript() implicitly commits; execute individual complete statements
    # instead, so ALTER + CREATE + version change are one transaction.
    statement = ""
    for line in SCHEMA_PATH.read_text(encoding="utf-8").splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            conn.execute(statement)
            statement = ""
    if any(line.strip() and not line.lstrip().startswith("--") for line in statement.splitlines()):
        raise RuntimeError("Incomplete schema statement")


def _init_database():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = _connect()
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            return
        if version not in (0, 1):
            raise RuntimeError(f"Unsupported database version {version}; expected 0, 1 or {SCHEMA_VERSION}")
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            conn.commit()
            return
        if version not in (0, 1):
            raise RuntimeError(f"Unsupported database version {version}")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if version == 1 and (tables != TABLES or {r[1] for r in conn.execute("PRAGMA table_info(items)")} != OLD_COLUMNS | {"donation_line_id"}):
            raise RuntimeError("V1 schema differs; stop and review before migration")
        if tables == {"items"}:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(items)")}
            if cols != OLD_COLUMNS:
                raise RuntimeError("Legacy items schema differs; stop and review before migration")
            # SQLite allows a nullable FK to be added before the parent is created.
            conn.execute("ALTER TABLE items ADD COLUMN donation_line_id INTEGER REFERENCES donation_lines(id) ON DELETE RESTRICT")
        elif tables:
            # Accept schema.sql applied manually to a fresh database; reject partial/unknown layouts.
            if tables != TABLES or {r[1] for r in conn.execute("PRAGMA table_info(items)")} != OLD_COLUMNS | {"donation_line_id"}:
                raise RuntimeError("Unknown/partial schema; stop and review before migration")
        # Replace legacy view even when a V1 database already has it.
        conn.execute("DROP VIEW IF EXISTS v_inventory_quantities")
        _execute_schema(conn)
        if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise RuntimeError("Foreign key violations; migration rolled back")
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def get_db(*, write=False):
    """One connection/transaction. Use write=True for multi-step writes; never nest."""
    _init_database()
    conn = _connect()
    try:
        if write:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    _init_database()
    with get_db() as conn:
        print(f"SQLite schema v{conn.execute('PRAGMA user_version').fetchone()[0]}: {DB_PATH}")
        print("Integrity:", conn.execute("PRAGMA integrity_check").fetchone()[0])
