"""Shared synthetic seed for G3 Phase 2 tests.

Underscore name: pytest does not collect this file as a test module.
All data is synthetic. The Phase 2 metadata row uses a TEST legacy policy value, not a signed policy.
"""
from __future__ import annotations

import sqlite3
import json
from app.v3.catalog import CATALOG
from app.v3.phase1_policy import proposed_settings
from app.v3.phase2 import CONTRACT_VERSION
from app.v3.phase2.g5 import G5Policy
from app.v3.allocation_service import put_setting
from app.v3.auth import token_hash

def seed_policy(conn):
    for key,value in proposed_settings().items(): put_setting(conn,key,value)

def test_loader(conn):
    # Only for isolated test fixtures, never imported by runtime.
    policy=conn.execute("SELECT legacy_lot_policy FROM p2_meta WHERE id=1").fetchone()[0]
    return G5Policy(legacy_lot_policy=policy,adult_child_exclusive=True,wood_pencil_exclusive=True,capacity_ranges=None)

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V3_SCHEMA = ROOT / "app" / "v3" / "schema.sql"
P2_SCHEMA = ROOT / "app" / "v3" / "phase2" / "schema.sql"

T0 = "2026-12-02T05:00:00.000000Z"
NOW = "2026-12-03T06:00:00.000000Z"
ADMIN = 1
DONOR = 2
ADMIN_2 = 3
OTHER_DONOR = 4
RECIPIENT = 5
FORM = 10
LINE_A = 100
LINE_B = 101
SCHEMA_VERSION_TEST = 4


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(V3_SCHEMA.read_text(encoding="utf-8"))
    conn.executescript(P2_SCHEMA.read_text(encoding="utf-8"))


def seed(conn: sqlite3.Connection, *, phase2_active: bool = True) -> None:
    conn.executemany(
        "INSERT INTO users(id, username, display_name, password_hash, role, active) VALUES (?,?,?,?,?,1)",
        [
            (ADMIN, "admin", "Admin", "x", "ADMIN"),
            (DONOR, "donor", "Donor", "x", "DONOR"),
            (ADMIN_2, "admin2", "Admin 2", "x", "ADMIN"),
            (OTHER_DONOR, "donor2", "Donor 2", "x", "DONOR"),
            (RECIPIENT, "recipient", "Recipient", "x", "RECIPIENT"),
        ],
    )
    conn.executemany("INSERT INTO item_types(id,name,category,unit,token_cost,definition_json,active) VALUES(?,?,?,?,?,?,1)",[(i['id'],i['name'],i['category'],i['unit'],i['token_cost'],json.dumps(i,ensure_ascii=False)) for i in CATALOG])
    seed_policy(conn)
    conn.execute(
        "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
        "VALUES (?, ?, 'PENDING_REVIEW', 1, ?, ?)",
        (FORM, DONOR, T0, T0),
    )
    conn.executemany(
        "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, "
        "condition, expiry_date, quantity) VALUES (?, ?, ?, 'NOTEBOOK', 'GRID', '{}', 'GOOD', NULL, ?)",
        [(LINE_A, FORM, 1, 10), (LINE_B, FORM, 2, 4)],
    )
    if phase2_active:
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION_TEST}")
        conn.execute(
            "INSERT INTO p2_meta(id, contract_version, state, prepared_at, legacy_lot_policy) "
            "VALUES (1, ?, 'ACTIVE', ?, 'GRANDFATHER')",
            (CONTRACT_VERSION,T0,),
        )
    conn.commit()


def make_file_db(path: Path, *, phase2_active: bool = True) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        create_schema(conn)
        seed(conn, phase2_active=phase2_active)
    finally:
        conn.close()


def make_memory_db(*, phase2_active: bool = True) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    create_schema(conn)
    seed(conn, phase2_active=phase2_active)
    return conn
