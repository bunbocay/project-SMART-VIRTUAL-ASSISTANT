import hashlib
import struct
import zlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.v3.database as db_mod
from app.v3.auth import create_admin, utc
from app.v3.contracts import AllocationLine, DecisionIn, Proposal
from app.v3.database import get_db
from app.v3.result_service import ResultService, reconcile_database
from app.v3.snapshot import read_snapshot
from app.v3.verification import (
    build_compatibility_graph,
    build_strict_run_config,
    compute_independent_metrics,
    parse_vn_date,
)
from main import app

def _make_valid_png() -> bytes:
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\xff\xff")
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


_VALID_PNG = _make_valid_png()


def test_fresh_and_existing_db_initialization_and_reconciliation(tmp_path, monkeypatch):
    db_file = tmp_path / "v3_reconcile.db"
    monkeypatch.setattr(db_mod, "DB_PATH", db_file)

    # 1. Fresh initialization passes reconciliation
    db_mod.initialize()
    rep_fresh = reconcile_database()
    assert rep_fresh.ok is True
    assert rep_fresh.schema_version == 3
    assert rep_fresh.issues == []

    # Activate test token policy in isolated DB
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")
        conn.execute(
            "INSERT OR REPLACE INTO settings(key, value_json) "
            "VALUES('g5_policy_version', '\"g5-spec-1.0-rc1\"')"
        )
        conn.execute("INSERT OR REPLACE INTO settings(key, value_json) VALUES('min_expiry_days', '7')")

    # 2. Populate realistic end-to-end records
    create_admin("admin_rec", "Admin Rec", "AdminPass123!")
    with TestClient(app) as client:
        client.post(
            "/api/v3/auth/register",
            json={"username": "donor_rec", "display_name": "Donor Secret Name", "password": "Password123!", "role": "DONOR"},
        )
        client.post(
            "/api/v3/auth/register",
            json={"username": "recip_rec", "display_name": "Recip Secret Name", "password": "Password123!", "role": "RECIPIENT"},
        )

        d_login = client.post("/api/v3/auth/login", json={"username": "donor_rec", "password": "Password123!"}).json()
        r_login = client.post("/api/v3/auth/login", json={"username": "recip_rec", "password": "Password123!"}).json()
        a_login = client.post("/api/v3/auth/login", json={"username": "admin_rec", "password": "AdminPass123!"}).json()

        now = utc()
        with get_db(write=True) as conn:
            eraser_cost = int(conn.execute("SELECT token_cost FROM item_types WHERE id = 'ERASER'").fetchone()[0])
            df_id = int(
                conn.execute(
                    "INSERT INTO donation_forms(donor_id, status, revision) VALUES(?, 'PENDING_REVIEW', 1)",
                    (d_login["user"]["id"],),
                ).lastrowid
            )
            dl_id = int(
                conn.execute(
                    "INSERT INTO donation_lines("
                    "donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity, approved_quantity"
                    ") VALUES(?, 1, 'ERASER', 'GENERAL', '{}', 'GOOD', 5, 5)",
                    (df_id,),
                ).lastrowid
            )
            conn.execute(
                "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason) "
                "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'ok')",
                (df_id, a_login["user"]["id"]),
            )
            conn.execute(
                "UPDATE donation_forms SET status='APPROVED', approved_at=?, updated_at=? WHERE id=?",
                (now, now, df_id),
            )
            lot_id = int(
                conn.execute(
                    "INSERT INTO inventory_lots("
                    "donation_line_id, item_type_id, subtype, attributes_json, condition, approved_quantity"
                    ") VALUES(?, 'ERASER', 'GENERAL', '{}', 'GOOD', 5)",
                    (dl_id,),
                ).lastrowid
            )

            rf_id = int(
                conn.execute(
                    "INSERT INTO request_forms(recipient_id, purpose, status, revision) VALUES(?, 'Study', 'NEEDS_REVIEW', 1)",
                    (r_login["user"]["id"],),
                ).lastrowid
            )
            rl_id = int(
                conn.execute(
                    "INSERT INTO request_lines("
                    "request_id, line_order, item_type_id, subtype, requirements_json, min_condition, quantity, approved_quantity, token_cost"
                    ") VALUES(?, 1, 'ERASER', NULL, '{}', 'USABLE', 3, 3, ?)",
                    (rf_id, eraser_cost),
                ).lastrowid
            )
            conn.execute(
                "INSERT INTO token_events(request_line_id, kind, amount, event_key, period) "
                "VALUES(?, 'HOLD', ?, 'hold-rec-1', '2026-11')",
                (rl_id, 3 * eraser_cost),
            )
            conn.execute(
                "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason) "
                "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'ok')",
                (rf_id, a_login["user"]["id"]),
            )
            conn.execute(
                "UPDATE request_forms SET status='APPROVED', approved_at='2026-11-20T08:00:00Z', updated_at=? WHERE id=?",
                (now, rf_id),
            )

        # Read snapshot outside write lock and build strict config/metrics
        snap = read_snapshot()
        proposal = Proposal(algorithm="A", lines=[AllocationLine(lot_id=lot_id, request_line_id=rl_id, quantity=3)])
        lots_for_line, _ = build_compatibility_graph(snap, parse_vn_date(snap.as_of))
        metrics = compute_independent_metrics(
            snap,
            proposal,
            compatible_pairs=sum(len(v) for v in lots_for_line.values()),
            unmatched_line_count=sum(1 for v in lots_for_line.values() if not v),
        ).to_reported_dict()
        cfg = build_strict_run_config(snap, algorithm="A", min_expiry_days=7, metrics=metrics)

        with get_db(write=True) as conn:
            run_id = int(
                conn.execute(
                    "INSERT INTO allocation_runs("
                    "algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by"
                    ") VALUES('A', 'PROPOSED', ?, ?, ?, 'MANUAL', ?)",
                    (json.dumps(snap.model_dump()), json.dumps(cfg), json.dumps(metrics), a_login["user"]["id"]),
                ).lastrowid
            )
            conn.execute(
                "INSERT INTO allocation_lines(run_id, lot_id, request_line_id, quantity) VALUES(?, ?, ?, 3)",
                (run_id, lot_id, rl_id),
            )

        ResultService().decide_run(run_id, DecisionIn(decision="APPROVED"), admin_id=a_login["user"]["id"])

        # 3. Re-running initialize() on existing V3 DB preserves all data
        db_mod.initialize()
        rep_existing = reconcile_database()
        assert rep_existing.ok is True
        assert rep_existing.issues == []

        # 4. Verify /results leaks zero counterpart identity/PII fields
        res_donor = client.get(
            "/api/v3/results", headers={"Authorization": f"Bearer {d_login['access_token']}"}
        )
        assert res_donor.status_code == 200
        raw_json = res_donor.text
        assert "Recip Secret Name" not in raw_json
        assert "recip_rec" not in raw_json
        assert set(res_donor.json()[0].keys()) == {
            "commitment_id",
            "run_id",
            "lot_id",
            "request_line_id",
            "item_type_id",
            "quantity",
            "received_quantity",
            "cancelled_quantity",
            "reserved_quantity",
            "ready_at",
        }


def test_initialize_refuses_to_overwrite_non_v3_database(tmp_path, monkeypatch):
    foreign_db = tmp_path / "legacy_or_foreign.db"
    c = sqlite3.connect(foreign_db)
    c.execute("CREATE TABLE legacy_table(id INTEGER PRIMARY KEY)")
    c.commit()
    c.close()

    monkeypatch.setattr(db_mod, "DB_PATH", foreign_db)
    with pytest.raises(RuntimeError, match="Refusing to overwrite"):
        db_mod.initialize()


def test_reconciliation_detects_broken_foreign_keys(tmp_path, monkeypatch):
    db_file = tmp_path / "corrupt_v3.db"
    monkeypatch.setattr(db_mod, "DB_PATH", db_file)
    db_mod.initialize()

    raw = sqlite3.connect(db_file)
    raw.execute("PRAGMA foreign_keys = OFF")
    raw.execute(
        "INSERT INTO audit_events(actor_id, entity_type, entity_id, event) VALUES(99999, 'test', 1, 'ORPHAN_ACTOR')"
    )
    raw.commit()
    raw.close()

    rep = reconcile_database()
    assert rep.ok is False
    assert any("foreign_key_check" in issue for issue in rep.issues)


def test_reconciliation_detects_missing_provenance_and_corrupt_evidence_readonly(tmp_path, monkeypatch):
    """G6-07: read-only reconciliation reports missing provenance and missing/corrupt evidence without mutating DB."""
    db_file = tmp_path / "reconcile_r5.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(db_mod, "DB_PATH", db_file)
    monkeypatch.setenv("F6U_V3_UPLOAD_DIR", str(upload_dir))
    try:
        import app.v3.donation_media as media_mod

        monkeypatch.setattr(media_mod, "UPLOAD_DIR", upload_dir)
    except ImportError:
        pass

    db_mod.initialize()
    create_admin("admin_r5rec", "Admin R5", "AdminPass123!")

    with TestClient(app) as client:
        r_d = client.post(
            "/api/v3/auth/register",
            json={"username": "donor_r5rec", "display_name": "Donor R5", "password": "Password123!", "role": "DONOR"},
        )
        assert r_d.status_code == 201
        admin_id = client.post("/api/v3/auth/login", json={"username": "admin_r5rec", "password": "AdminPass123!"}).json()["user"]["id"]
        donor_id = client.post("/api/v3/auth/login", json={"username": "donor_r5rec", "password": "Password123!"}).json()["user"]["id"]

    now = utc()
    storage_key = "dev/rec_r5_valid.png"
    img_path = upload_dir / storage_key
    img_path.parent.mkdir(parents=True, exist_ok=True)
    img_path.write_bytes(_VALID_PNG)

    with get_db(write=True) as conn:
        df_id = int(
            conn.execute(
                "INSERT INTO donation_forms(donor_id, status, revision) VALUES(?, 'PENDING_REVIEW', 1)",
                (donor_id,),
            ).lastrowid
        )
        dl_id = int(
            conn.execute(
                "INSERT INTO donation_lines("
                "donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity, approved_quantity"
                ") VALUES(?, 1, 'ERASER', 'GENERAL', '{}', 'GOOD', 2, 2)",
                (df_id,),
            ).lastrowid
        )
        conn.execute(
            "INSERT INTO donation_images(donation_line_id, revision, storage_key, mime_type, byte_size, sha256) "
            "VALUES(?, 1, ?, 'image/png', ?, ?)",
            (dl_id, storage_key, len(_VALID_PNG), hashlib.sha256(_VALID_PNG).hexdigest()),
        )
        conn.execute(
            "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason) "
            "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'ok')",
            (df_id, admin_id),
        )
        conn.execute(
            "UPDATE donation_forms SET status='APPROVED', approved_at=?, updated_at=? WHERE id=?",
            (now, now, df_id),
        )
        conn.execute(
            "INSERT INTO inventory_lots("
            "donation_line_id, item_type_id, subtype, attributes_json, condition, approved_quantity"
            ") VALUES(?, 'ERASER', 'GENERAL', '{}', 'GOOD', 2)",
            (dl_id,),
        )

    assert reconcile_database().ok is True

    # Inject missing evidence file on disk + approved run with stripped provenance
    img_path.unlink()
    with get_db(write=True) as conn:
        run_id = int(
            conn.execute(
                "INSERT INTO allocation_runs("
                "algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by"
                ") VALUES('A', 'PROPOSED', ?, ?, '{}', 'MANUAL', ?)",
                (
                    json.dumps({"as_of": now, "items": [], "requests": []}),
                    json.dumps({"algorithm": "A"}),
                    admin_id,
                ),
            ).lastrowid
        )
        conn.execute(
            "UPDATE allocation_runs SET status = 'APPROVED', approved_by = ?, approved_at = ? WHERE id = ?",
            (admin_id, now, run_id),
        )
    rep = reconcile_database()
    assert rep.ok is False
    assert any("Approved evidence image" in issue for issue in rep.issues)
    assert any("missing provenance fields" in issue for issue in rep.issues)

    # Read-only guarantee: reconcile_database must not auto-repair or mutate DB state
    with get_db() as conn:
        assert conn.execute("SELECT status FROM allocation_runs WHERE id = ?", (run_id,)).fetchone()[0] == "APPROVED"
        assert conn.execute("SELECT status FROM donation_forms WHERE id = ?", (df_id,)).fetchone()[0] == "APPROVED"


def test_g6_static_frontend_assets_exist_and_avoid_unsafe_innerhtml():
    base = Path(__file__).resolve().parents[1] / "static" / "v3"
    expected_files = [
        base / "admin" / "index.html",
        base / "admin" / "admin.js",
        base / "results" / "index.html",
        base / "results" / "results.js",
    ]
    for path in expected_files:
        assert path.is_file(), f"Missing G6 static asset: {path}"
        content = path.read_text(encoding="utf-8")
        assert "innerHTML" not in content, f"Unsafe innerHTML usage found in {path}"