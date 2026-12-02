"""G6-04, G6-05, G6-06 & S-01 full end-to-end Phase 2 integration tests.

Verifies:
  - Full S-01 scenario (5 lots/11 units, 6 demand lines/14 units, 7 edges, B -> 6 commitments/10 units,
    10 received, 1 noodle free, 4 notebooks unmet, 28 held -> 24 used + 4 held, 23 S-01 subset notices,
    100/100/75/100% cohort ratios, CSV/JSON roundtrip equivalence, reconcile_phase2_database OK).
  - Cohort report edge cases: partial cancel modes, BLOCKED & expired lots -> blocked_free,
    zero denominators -> null/blank, invalid/future/>366d windows -> 422 ErrorDetail.
  - Rolling 30d cohort alerts (D2-07): NOT_CONFIGURED default, <25% triggers, ==25%/9 lots/<7d age/0 denom
    do NOT trigger, rolling window independent of query window, CSV formula-injection escaping.
  - Admin AI usage aggregate (D2-09): known vs unknown/reserved tokens, zero coupling to token_events.
  - Startup/activation guard (G6-06): PREPARED v4 DB refuses Phase 2 HTTP routes with 503 PHASE2_NOT_ACTIVE.
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
from pathlib import Path
import secrets
import sqlite3

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.v3 import database as v3_db, inventory_service as g3_inventory
from app.v3.allocation_engine import solve
from app.v3.allocation_service import canonical, context_json, digest, state_hash
from app.v3.auth import token_hash
from app.v3.compatibility import MIN_NUMERIC, POLICY_VERSION, build_candidate_graph, seed_context
from app.v3.contracts import (
    DecisionIn,
    DonationReviewIn,
    HandoverIn,
    LotIn,
    RunIn,
    Snapshot,
)
from app.v3.phase2.db_phase2 import get_phase2_db
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g6_router import create_g6_phase2_test_app
from app.v3.phase2.intake_gate import build_line_snapshot_json
from app.v3.phase2.notices_service import (
    REPORT_S01_NOTICE_TYPES,
    configure_notice_cutover,
    project_notices,
)
from app.v3.phase2.reasons_service import list_admin_reasons
from app.v3.phase2.reconcile_phase2 import reconcile_phase2_database
from app.v3.phase2.reports_service import (
    ALERT_POLICY_SETTING_KEY,
    build_cohort_report,
    export_report_csv,
    get_admin_ai_usage,
    load_csv_columns,
)
from app.v3.result_service import ResultService
from app.v3.review_service import ReviewService
from scripts.phase2_prepare_db import prepare

ROOT = Path(__file__).resolve().parents[1]


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (6, 6), color=(20, 140, 80)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def s01_env(tmp_path, monkeypatch):
    v3_path = tmp_path / "s01_v3.db"
    v4_path = tmp_path / "s01_v4.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(v3_db, "DB_PATH", v3_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("AI_VISION_MODEL", raising=False)
    v3_db.initialize()

    t_base = "2026-11-30T08:00:00Z"
    with v3_db.get_db(write=True) as conn:
        admin = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('admin_s01', 'Admin S01', 'x', 'ADMIN')").lastrowid)
        donor = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('donor_s01', 'Donor S01', 'x', 'DONOR')").lastrowid)
        r1 = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('rec1_s01', 'Rec 1', 'x', 'RECIPIENT')").lastrowid)
        r2 = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('rec2_s01', 'Rec 2', 'x', 'RECIPIENT')").lastrowid)
        r3 = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('rec3_s01', 'Rec 3', 'x', 'RECIPIENT')").lastrowid)
        for k, v in [
            ("policy_status", "ACTIVE"),
            ("g5_policy_version", POLICY_VERSION),
            ("min_expiry_days", 7),
        ]:
            conn.execute(
                "INSERT INTO settings(key, value_json, updated_at) VALUES(?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (k, json.dumps(v), t_base),
            )

    prepare(v3_path, v4_path)
    monkeypatch.setattr(v3_db, "DB_PATH", v4_path)

    # First keep state = PREPARED so tests can also check the startup guard
    with sqlite3.connect(v4_path) as raw:
        admin_tok = "tok-admin-" + secrets.token_hex(6)
        raw.execute(
            "INSERT INTO sessions(token_hash, user_id, expires_at) VALUES(?, ?, '2099-01-01T00:00:00Z')",
            (token_hash(admin_tok), admin),
        )
        raw.commit()

    return {
        "v4_path": v4_path,
        "upload_dir": upload_dir,
        "admin": admin,
        "donor": donor,
        "recs": (r1, r2, r3),
        "admin_tok": admin_tok,
    }


def test_prepared_v4_db_refused_by_phase2_routes_and_reconcile_active_guard(s01_env):
    """G6-06: PREPARED v4 DB must not serve runtime Phase 2 endpoints before activation."""
    app = create_g6_phase2_test_app()
    with TestClient(app) as client:
        resp = client.get(
            "/api/v3/phase2/admin/ai/usage",
            headers={"Authorization": f"Bearer {s01_env['admin_tok']}"},
        )
        assert resp.status_code == 503
        assert resp.json()["detail"]["code"] == "PHASE2_NOT_ACTIVE"

    with get_phase2_db(require_active=False) as conn:
        rep_prep = reconcile_phase2_database(conn, require_active=False)
        assert rep_prep.ok
        rep_req_active = reconcile_phase2_database(conn, require_active=True)
        assert not rep_req_active.ok
        assert any("expected 'ACTIVE'" in x for x in rep_req_active.issues)


def test_full_s01_end_to_end_counts_allocation_handover_23_notices_reasons_and_reports(s01_env):
    """Full S-01 fixture verification across G6-01..G6-06."""
    upload_dir: Path = s01_env["upload_dir"]
    admin = s01_env["admin"]
    donor = s01_env["donor"]
    r1, r2, r3 = s01_env["recs"]

    # Activate Phase 2 DB with GRANDFATHER policy & S-01 23-notice subset cutover
    t_cut = "2026-11-30T09:00:00Z"
    t_intake = "2026-11-30T09:10:00Z"
    with sqlite3.connect(s01_env["v4_path"]) as raw:
        raw.execute("UPDATE p2_meta SET state = 'ACTIVE', legacy_lot_policy = 'GRANDFATHER' WHERE id = 1")
        raw.commit()

    fixture = Snapshot.model_validate_json((ROOT / "fixtures" / "v3_c_multitype_regression.json").read_text(encoding="utf-8"))
    assert len(fixture.items) == 5 and sum(x.quantity for x in fixture.items) == 11
    assert len(fixture.requests) == 6 and sum(x.quantity for x in fixture.requests) == 14

    raw_png = _png_bytes()
    png_sha = hashlib.sha256(raw_png).hexdigest()

    review_svc = ReviewService(
        inventory_service=g3_inventory,
        upload_dir=upload_dir,
        db_factory=get_phase2_db,
        clock=lambda: datetime(2026, 11, 30, 9, 30, 0, tzinfo=timezone.utc),
    )

    # 1. Create 5 donation lines on form #1, count all 5 lines, and approve via ReviewService (G6-01)
    with get_phase2_db(write=True) as conn:
        configure_notice_cutover(conn, cutoff_utc=t_cut, enabled_types=REPORT_S01_NOTICE_TYPES)
        conn.execute(
            "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
            "VALUES(1, ?, 'PENDING_REVIEW', 1, ?, ?)",
            (donor, t_intake, t_intake),
        )
        for idx, item in enumerate(fixture.items, start=1):
            conn.execute(
                "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, expiry_date, quantity) "
                "VALUES(?, 1, ?, ?, ?, ?, ?, ?, ?)",
                (
                    idx,
                    idx,
                    item.item_type_id,
                    item.subtype,
                    json.dumps(item.attributes),
                    item.condition,
                    item.expiry_date,
                    item.quantity,
                ),
            )
            key = f"s01_line_{idx}.png"
            (upload_dir / key).write_bytes(raw_png)
            conn.execute(
                "INSERT INTO donation_images(donation_line_id, revision, storage_key, mime_type, byte_size, sha256, created_at) "
                "VALUES(?, 1, ?, 'image/png', ?, ?, ?)",
                (idx, key, len(raw_png), png_sha, t_intake),
            )
            lrow = conn.execute("SELECT * FROM donation_lines WHERE id = ?", (idx,)).fetchone()
            conn.execute(
                "INSERT INTO p2_intake_counts("
                "donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json, "
                "revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key"
                ") VALUES(1, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)",
                (
                    idx,
                    item.item_type_id,
                    item.subtype,
                    build_line_snapshot_json(lrow),
                    item.quantity,
                    item.quantity,
                    admin,
                    t_intake,
                    t_intake,
                    f"s01-count-{idx}",
                ),
            )
        conn.execute(
            "INSERT INTO ai_assessments(donation_id, revision, status, provider, model, result_json, created_at) "
            "VALUES(1, 1, 'PASS', 'offline', 'synthetic', '{\"status\":\"PASS\",\"summary\":\"OK\",\"flags\":[]}', ?)",
            (t_intake,),
        )

    approved_form = review_svc.review_donation(
        1,
        DonationReviewIn(
            revision=1,
            decision="APPROVED",
            reason="S-01 intake verified",
            lots=[
                LotIn(
                    donation_line_id=idx,
                    item_type_id=item.item_type_id,
                    subtype=item.subtype,
                    attributes=item.attributes,
                    condition=item.condition,
                    expiry_date=item.expiry_date,
                    quantity=item.quantity,
                )
                for idx, item in enumerate(fixture.items, start=1)
            ],
        ),
        admin_id=admin,
    )
    assert approved_form.status == "APPROVED"

    # Normalize lot created_at to deterministic UTC within report window [09:00Z, 10:00Z)
    t_lot = "2026-11-30T09:30:00Z"
    with get_phase2_db(write=True) as conn:
        conn.execute("UPDATE inventory_lots SET created_at = ?, updated_at = ?", (t_lot, t_lot))

        # 2. Seed 3 approved requests (6 request_lines, 14 units, 28 held tokens) matching S-01
        req_owners = {1: r1, 2: r2, 3: r3}
        seen_forms: set[int] = set()
        for req in fixture.requests:
            if req.request_id not in seen_forms:
                seen_forms.add(req.request_id)
                conn.execute(
                    "INSERT INTO request_forms(id, recipient_id, purpose, status, revision, created_at, updated_at) "
                    "VALUES(?, ?, 'S-01 fixture', 'NEEDS_REVIEW', 1, ?, ?)",
                    (req.request_id, req_owners[req.request_id], req.approved_at, req.approved_at),
                )
                conn.execute(
                    "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
                    "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'S-01 approved', ?)",
                    (req.request_id, admin, req.approved_at),
                )
                conn.execute(
                    "UPDATE request_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?",
                    (req.approved_at, req.request_id),
                )
            tcost = int(conn.execute("SELECT token_cost FROM item_types WHERE id = ?", (req.item_type_id,)).fetchone()[0])
            conn.execute(
                "INSERT INTO request_lines(id, request_id, line_order, item_type_id, subtype, requirements_json, min_condition, quantity, approved_quantity, token_cost) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    req.request_line_id,
                    req.request_id,
                    req.line_order,
                    req.item_type_id,
                    req.subtype,
                    json.dumps(req.requirements),
                    req.min_condition,
                    req.quantity,
                    req.quantity,
                    tcost,
                ),
            )
            conn.execute(
                "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
                "VALUES(?, 'HOLD', ?, ?, '2026-11', ?)",
                (req.request_line_id, req.quantity * tcost, f"s01-hold:{req.request_line_id}", req.approved_at),
            )

        total_held_initial = int(conn.execute("SELECT sum(held) FROM v_token_held").fetchone()[0])
        assert total_held_initial == 28

        # 3. Solve S-01 with Algorithm A (=9), B (=10, 6 lines), C (=10 at alpha=0.5), persist & approve B!
        ctx = seed_context(min_expiry_days=7)
        assert len(build_candidate_graph(fixture, ctx).edges) == 7
        res_a = solve(fixture, RunIn(algorithm="A"), ctx)
        res_b = solve(fixture, RunIn(algorithm="B"), ctx)
        res_c = solve(fixture, RunIn(algorithm="C", alpha=0.5), ctx)
        assert sum(x.quantity for x in res_a.proposal.lines) == 9
        assert sum(x.quantity for x in res_b.proposal.lines) == 10 and len(res_b.proposal.lines) == 6
        assert sum(x.quantity for x in res_c.proposal.lines) == 10

        sh = state_hash(fixture, ctx)
        batch_b = "g5:" + sh
        meta_b = {
            **RunIn(algorithm="B").model_dump(),
            **context_json(ctx),
            **res_b.metadata,
            "matching_version": POLICY_VERSION,
            "objective_version": POLICY_VERSION,
            "batch_id": batch_b,
            "trigger_key": "manual:" + digest([batch_b, "B", None]),
            "state_hash": sh,
            "snapshot_hash": digest(fixture.model_dump()),
            "tie_policy": "J,G,FIFO_LINE,PAIR_LEX",
            "attribute_operators": {k: "gte" for k in sorted(MIN_NUMERIC - {"max_laptop_inches"})},
            "matching_rules": {"max_laptop_inches": "numeric_gte", "water_resistance": "ordered_gte", "text": "normalized_eq"},
            "catalog_context": json.loads(ctx.catalog_json),
        }
        meta_b["config_hash"] = digest(meta_b)
        conn.execute(
            "INSERT INTO allocation_runs(id, algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by, created_at, updated_at) "
            "VALUES(1, 'B', 'PROPOSED', ?, ?, ?, 'MANUAL', ?, '2026-11-30T09:40:00Z', '2026-11-30T09:40:00Z')",
            (fixture.model_dump_json(), canonical(meta_b), canonical(res_b.proposal.metrics), admin),
        )
        for ln in res_b.proposal.lines:
            conn.execute(
                "INSERT INTO allocation_lines(run_id, lot_id, request_line_id, quantity) VALUES(1, ?, ?, ?)",
                (ln.lot_id, ln.request_line_id, ln.quantity),
            )

    result_svc = ResultService(
        db_factory=get_phase2_db,
        clock=lambda: datetime(2026, 11, 30, 9, 45, 0, tzinfo=timezone.utc),
    )
    decided = result_svc.decide_run(1, DecisionIn(decision="APPROVED", reason="Approve S-01 B"), admin_id=admin)
    assert decided.status == "APPROVED"

    # 4. Mark all 6 commitments READY then RECEIVED
    with get_phase2_db() as conn:
        comms = conn.execute(
            "SELECT c.id, c.quantity, rf.recipient_id "
            "FROM v_commitment_quantities c "
            "JOIN request_lines rl ON rl.id = c.request_line_id "
            "JOIN request_forms rf ON rf.id = rl.request_id "
            "ORDER BY c.id"
        ).fetchall()
    assert len(comms) == 6

    for c_row in comms:
        cid = int(c_row["id"])
        qty = int(c_row["quantity"])
        rec_uid = int(c_row["recipient_id"])
        result_svc.mark_ready(cid, HandoverIn(event_key=f"s01-rdy-{cid}", quantity=qty, reason="ok"), donor_id=donor)
        result_svc.mark_received(cid, HandoverIn(event_key=f"s01-rec-{cid}", quantity=qty, reason="ok"), recipient_id=rec_uid)

    # 5. Project notices & verify exact S-01 numbers
    with get_phase2_db(write=True) as conn:
        inserted_notices = project_notices(conn)
        assert inserted_notices == 23  # 5 count + 6 READY + 6 donor receipt + 6 recipient receipt!
        assert project_notices(conn) == 0  # idempotent replay

        held_after = int(conn.execute("SELECT sum(held) FROM v_token_held").fetchone()[0])
        consumed_after = int(conn.execute("SELECT sum(amount) FROM token_events WHERE kind = 'CONSUME'").fetchone()[0])
        assert (consumed_after, held_after) == (24, 4)

        # Reasons verification: 1 noodle free (NO_DEMAND) + 4 notebooks unmet (2 + 2 COMPETITION)
        reasons = list_admin_reasons(conn, as_of_utc="2026-11-30T10:00:00Z")
        rmap = {(r.entity_kind, r.entity_id): r for r in reasons.items}
        assert rmap[("LOT", 4)].reason_code == "NO_DEMAND" and rmap[("LOT", 4)].quantity == 1
        assert rmap[("REQUEST_LINE", 2)].reason_code == "COMPETITION" and rmap[("REQUEST_LINE", 2)].quantity == 2
        assert rmap[("REQUEST_LINE", 4)].reason_code == "COMPETITION" and rmap[("REQUEST_LINE", 4)].quantity == 2

        # Cohort report & CSV roundtrip verification (100%, 75%, 100%, 100%)
        report = build_cohort_report(
            conn,
            from_utc="2026-11-30T09:00:00Z",
            to_utc="2026-11-30T10:00:00Z",
            as_of_utc="2026-11-30T10:05:00Z",
        )
        assert report.alert_status == "NOT_CONFIGURED"
        assert report.alerts == []
        row_map = {r.item_type_id: r for r in report.rows}
        assert set(row_map) == {"BACKPACK", "INSTANT_NOODLES", "JACKET", "NOTEBOOK"}
        assert sum(r.approved for r in report.rows) == 11
        assert sum(r.received for r in report.rows) == 10
        assert row_map["BACKPACK"].received_over_approved == 1.0
        assert row_map["NOTEBOOK"].received_over_approved == 1.0
        assert row_map["INSTANT_NOODLES"].received_over_approved == 0.75
        assert row_map["INSTANT_NOODLES"].received_over_committed == 1.0
        assert row_map["INSTANT_NOODLES"].available == 1
        assert row_map["JACKET"].received_over_approved == 1.0

        csv_text = export_report_csv(report)
        parsed_csv = list(csv.DictReader(io.StringIO(csv_text)))
        assert list(parsed_csv[0].keys()) == load_csv_columns()
        assert parsed_csv[0]["record_type"] == "META"
        assert parsed_csv[0]["as_of"] == report.as_of
        cohort_csv = [x for x in parsed_csv if x["record_type"] == "COHORT"]
        assert len(cohort_csv) == 4
        for crow, rmodel in zip(cohort_csv, report.rows):
            assert crow["item_type_id"] == rmodel.item_type_id
            assert int(crow["approved"]) == rmodel.approved
            assert int(crow["received"]) == rmodel.received
            assert float(crow["received_over_approved"]) == pytest.approx(rmodel.received_over_approved)

        rec_report = reconcile_phase2_database(conn, require_active=True, upload_dir_override=upload_dir)
        assert rec_report.ok, rec_report.issues


def test_alert_boundaries_d2_07_csv_formula_escape_window_validation_and_ai_usage(s01_env):
    """Test D2-07 alert boundaries (<25% vs ==25%, 9 vs 10 lots, <7d vs >=7d), CSV escaping & D2-09 AI usage."""
    admin = s01_env["admin"]
    donor = s01_env["donor"]
    r1, _, _ = s01_env["recs"]

    with sqlite3.connect(s01_env["v4_path"]) as raw:
        raw.execute("UPDATE p2_meta SET state = 'ACTIVE', legacy_lot_policy = 'GRANDFATHER' WHERE id = 1")
        raw.commit()

    as_of_dt = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    as_of_str = "2026-12-20T12:00:00Z"
    t_mature = "2026-12-05T12:00:00Z"  # 15 days old (in 30d window, >= 7d age)
    t_young = "2026-12-16T12:00:00Z"   # 4 days old (< 7d age)

    def _seed_counted_lot(conn, idx: int, item_id: str, qty: int, created_utc: str, status: str = "AVAILABLE"):
        conn.execute(
            "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
            "VALUES(?, ?, 'PENDING_REVIEW', 1, ?, ?)",
            (100 + idx, donor, created_utc, created_utc),
        )
        conn.execute(
            "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity) "
            "VALUES(?, ?, 1, ?, 'GENERAL', '{}', 'GOOD', ?)",
            (100 + idx, 100 + idx, item_id, qty),
        )
        lrow = conn.execute("SELECT * FROM donation_lines WHERE id = ?", (100 + idx,)).fetchone()
        conn.execute(
            "INSERT INTO p2_intake_counts("
            "donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json, "
            "revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key"
            ") VALUES(?, ?, ?, 'GENERAL', ?, 1, ?, ?, ?, ?, ?, ?)",
            (100 + idx, 100 + idx, item_id, build_line_snapshot_json(lrow), qty, qty, admin, created_utc, created_utc, f"al-cnt-{idx}"),
        )
        conn.execute(
            "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'ok', ?)",
            (100 + idx, admin, created_utc),
        )
        conn.execute("UPDATE donation_lines SET approved_quantity = ? WHERE id = ?", (qty, 100 + idx))
        conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?", (created_utc, 100 + idx))
        conn.execute(
            "INSERT INTO inventory_lots(id, donation_line_id, item_type_id, subtype, attributes_json, condition, approved_quantity, status, created_at, updated_at) "
            "VALUES(?, ?, ?, 'GENERAL', '{}', 'GOOD', ?, ?, ?, ?)",
            (100 + idx, 100 + idx, item_id, qty, status, created_utc, created_utc),
        )

    with get_phase2_db(write=True) as conn:
        # Group A (ERASER): 10 matured lots x 2 = 20 approved, 4 received (20% < 25%) -> TRIGGERS ALERT!
        # Also mark 1 ERASER lot BLOCKED to verify blocked_free reconciliation + inclusion in cohort!
        for i in range(1, 11):
            _seed_counted_lot(conn, i, "ERASER", 2, t_mature, status="BLOCKED" if i == 10 else "AVAILABLE")

        # Group B (SOAP): 10 matured lots x 2 = 20 approved, 5 received (exactly 25% == 0.25) -> NO ALERT!
        for i in range(11, 21):
            _seed_counted_lot(conn, i, "SOAP", 2, t_mature)

        # Group C (TOOTHBRUSH): 9 matured lots + 2 young lots (<7d) = 11 total but only 9 matured (<10) with 0% received -> NO ALERT!
        for i in range(21, 30):
            _seed_counted_lot(conn, i, "TOOTHBRUSH", 1, t_mature)
        for i in range(30, 32):
            _seed_counted_lot(conn, i, "TOOTHBRUSH", 1, t_young)

        # Record receipts: 4 units on ERASER (lots 101..102) and 5 units on SOAP (lots 111..113)
        conn.execute(
            "INSERT INTO request_forms(id, recipient_id, purpose, status, revision, created_at, updated_at) "
            "VALUES(500, ?, 'Test', 'NEEDS_REVIEW', 1, ?, ?)",
            (r1, t_mature, t_mature),
        )
        conn.execute(
            "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(500, 1, ?, 'ADMIN', 'APPROVED', 'ok', ?)",
            (admin, t_mature),
        )
        conn.execute("UPDATE request_forms SET status = 'APPROVED', approved_at = ? WHERE id = 500", (t_mature,))
        conn.execute(
            "INSERT INTO request_lines(id, request_id, line_order, item_type_id, requirements_json, min_condition, quantity, approved_quantity, token_cost) "
            "VALUES(501, 500, 1, 'ERASER', '{}', 'USABLE', 4, 4, 1), "
            "(502, 500, 2, 'SOAP', '{}', 'USABLE', 5, 5, 1)"
        )
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) VALUES"
            "(501, 'HOLD', 4, 'h501', '2026-12', ?), (502, 'HOLD', 5, 'h502', '2026-12', ?)",
            (t_mature, t_mature),
        )
        conn.execute(
            "INSERT INTO allocation_runs(id, algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by, created_at, updated_at) "
            "VALUES(500, 'A', 'PROPOSED', '{}', '{}', '{}', 'MANUAL', ?, ?, ?)",
            (admin, t_mature, t_mature),
        )
        al_specs = [(101, 501, 2), (102, 501, 2), (111, 502, 2), (112, 502, 2), (113, 502, 1)]
        c_ids: list[tuple[int, int]] = []
        for lid, rlid, q in al_specs:
            alid = int(
                conn.execute(
                    "INSERT INTO allocation_lines(run_id, lot_id, request_line_id, quantity) VALUES(500, ?, ?, ?)",
                    (lid, rlid, q),
                ).lastrowid
            )
            c_ids.append((alid, q))
        conn.execute("UPDATE allocation_runs SET status = 'APPROVED', approved_by = ?, approved_at = ? WHERE id = 500", (admin, t_mature))
        for idx_c, (alid, q) in enumerate(c_ids, start=1):
            conn.execute(
                "INSERT INTO commitments(id, allocation_line_id, quantity, created_at, updated_at) "
                "VALUES(?, ?, ?, ?, ?)",
                (600 + idx_c, alid, q, t_mature, t_mature),
            )
            conn.execute(
                "UPDATE commitments SET ready_at = ?, received_quantity = ? WHERE id = ?",
                (t_mature, q, 600 + idx_c),
            )
            conn.execute(
                "INSERT INTO handover_events(commitment_id, actor_id, kind, quantity, event_key, reason, created_at) VALUES"
                "(?, ?, 'READY', ?, ?, 'ok', ?), (?, ?, 'RECEIVED', ?, ?, 'ok', ?)",
                (600 + idx_c, donor, q, f"rdy-{idx_c}", t_mature, 600 + idx_c, r1, q, f"rec-{idx_c}", t_mature),
            )
            rlid = 501 if idx_c <= 2 else 502
            conn.execute(
                "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
                "VALUES(?, 'CONSUME', ?, ?, '2026-12', ?)",
                (rlid, q, f"handover-receive:rec-{idx_c}", t_mature),
            )

        # Configure signed alert policy in settings
        signed_alert = {
            "enabled": True,
            "sample_unit": "LOT",
            "sample_min": 10,
            "minimum_age_days": 7,
            "window_days": 30,
            "receipt_rate_lt": 0.25,
        }
        conn.execute(
            "INSERT INTO settings(key, value_json, updated_at) VALUES(?, ?, ?)",
            (ALERT_POLICY_SETTING_KEY, json.dumps(signed_alert), t_mature),
        )

        # Also seed AI operations & attempts for D2-09 AI usage testing
        conn.execute(
            "INSERT INTO p2_ai_operations(id, user_id, operation_key, task, payload_hmac, period_local, status, draft_slot, created_at) "
            "VALUES(1, ?, 'op-draft-1', 'DRAFT_DONATION', ?, '2026-12-20', 'SUCCEEDED', 1, ?), "
            "(2, ?, 'op-draft-2', 'DRAFT_DONATION', ?, '2026-12-20', 'UNKNOWN', 1, ?)",
            (donor, "a" * 64, as_of_str, donor, "b" * 64, as_of_str),
        )
        conn.execute(
            "INSERT INTO p2_ai_attempts(operation_id, attempt_no, model, reserved_tokens, status, prompt_tokens, completion_tokens, started_at) "
            "VALUES(1, 1, 'llama-3.3-70b', 800, 'SUCCEEDED', 150, 90, ?), "
            "(2, 1, 'llama-3.3-70b', 800, 'RESERVED', NULL, NULL, ?)",
            (as_of_str, as_of_str),
        )

    with get_phase2_db() as conn:
        # Query a narrow 1-day window [Dec 19, Dec 20) where rows == [], yet rolling 30d alert STILL fires for ERASER!
        rep_narrow = build_cohort_report(
            conn,
            from_utc="2026-12-19T00:00:00Z",
            to_utc="2026-12-20T00:00:00Z",
            as_of_utc=as_of_str,
        )
        assert rep_narrow.rows == []
        assert rep_narrow.alert_status == "EVALUATED"
        assert len(rep_narrow.alerts) == 1
        alert = rep_narrow.alerts[0]
        assert alert.item_type_id == "ERASER"
        assert alert.sample_unit == "LOT"
        assert alert.cohort_count == 10
        assert alert.received_over_approved == pytest.approx(0.2)

        # Full window [Dec 1, Dec 20) verifies blocked_free on ERASER (1 blocked lot x 2 = 2 blocked_free)
        # and zero committed_net -> None received_over_committed on TOOTHBRUSH
        rep_full = build_cohort_report(
            conn,
            from_utc="2026-12-01T00:00:00Z",
            to_utc="2026-12-20T00:00:00Z",
            as_of_utc=as_of_str,
        )
        rmap = {r.item_type_id: r for r in rep_full.rows}
        assert rmap["ERASER"].approved == 20
        assert rmap["ERASER"].received == 4
        assert rmap["ERASER"].blocked_free == 2
        assert rmap["ERASER"].available == 14
        assert rmap["TOOTHBRUSH"].committed_net == 0
        assert rmap["TOOTHBRUSH"].received_over_committed is None

        # CSV formula injection sanitization test
        injected = rep_full.model_copy(
            update={
                "alerts": [
                    alert.model_copy(update={"message": "=CMD|' /C calc'!A0"})
                ]
            }
        )
        csv_out = export_report_csv(injected)
        alert_csv_row = next(r for r in csv.DictReader(io.StringIO(csv_out)) if r["record_type"] == "ALERT")
        assert alert_csv_row["message"].startswith("'=CMD")

        # Window validation negative tests -> 422
        for f_utc, t_utc, expected_code in [
            ("2026-12-10T00:00:00Z", "2026-12-10T00:00:00Z", "INVALID_REPORT_WINDOW"),
            ("2025-01-01T00:00:00Z", "2026-12-10T00:00:00Z", "REPORT_WINDOW_TOO_LARGE"),
            ("2026-12-01T00:00:00Z", "2026-12-25T00:00:00Z", "FUTURE_REPORT_WINDOW"),
            ("2026-12-01T07:00:00+07:00", "2026-12-10T00:00:00Z", "INVALID_UTC_TIMESTAMP"),
        ]:
            with pytest.raises(Phase2Error) as w_exc:
                build_cohort_report(conn, from_utc=f_utc, to_utc=t_utc, as_of_utc=as_of_str)
            assert w_exc.value.status_code == 422
            assert w_exc.value.code == expected_code

        # D2-09 Admin AI usage verification
        usage = get_admin_ai_usage(conn, period_local="2026-12-20")
        assert usage.period_local == "2026-12-20"
        assert len(usage.items) == 1
        u = usage.items[0]
        assert u.model == "llama-3.3-70b" and u.task == "DRAFT_DONATION"
        assert u.attempts == 2
        assert (u.known_prompt_tokens, u.known_completion_tokens) == (150, 90)
        assert u.unknown_usage_attempts == 1
        assert u.reserved_tokens == 800
        # Business token_events completely unaffected by AI operations
        assert conn.execute("SELECT count(*) FROM token_events WHERE event_key LIKE 'op-%'").fetchone()[0] == 0


def test_http_reports_export_cancel_modes_expiry_buffer_and_reconcile_tamper_detection(s01_env):
    """HTTP /admin/reports + /admin/reports/export + 4 cancel modes + food expiry buffer + tamper detection."""
    admin = s01_env["admin"]
    donor = s01_env["donor"]
    r1, _, _ = s01_env["recs"]
    admin_tok = s01_env["admin_tok"]

    with sqlite3.connect(s01_env["v4_path"]) as raw:
        raw.execute("UPDATE p2_meta SET state = 'ACTIVE', legacy_lot_policy = 'GRANDFATHER' WHERE id = 1")
        raw.commit()

    t0 = "2026-12-01T10:00:00Z"
    with get_phase2_db(write=True) as conn:
        # 1. Lot #10 (TOWEL qty=10) + Lot #11 (BISCUITS expiring too soon -> blocked_free!)
        conn.execute(
            "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
            "VALUES(10, ?, 'PENDING_REVIEW', 1, ?, ?)",
            (donor, t0, t0),
        )
        conn.execute(
            "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, expiry_date, quantity) VALUES"
            "(10, 10, 1, 'TOWEL', 'BATH', '{}', 'GOOD', NULL, 10), "
            "(11, 10, 2, 'BISCUITS', 'GENERAL', '{\"net_g\":\"200\",\"sealed\":\"YES\"}', 'GOOD', '2026-12-04', 3)"
        )
        for lid, item_id, sub, qty in [(10, "TOWEL", "BATH", 10), (11, "BISCUITS", "GENERAL", 3)]:
            lrow = conn.execute("SELECT * FROM donation_lines WHERE id = ?", (lid,)).fetchone()
            conn.execute(
                "INSERT INTO p2_intake_counts("
                "donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json, "
                "revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key"
                ") VALUES(10, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)",
                (lid, item_id, sub, build_line_snapshot_json(lrow), qty, qty, admin, t0, t0, f"cnt-c-{lid}"),
            )
        conn.execute(
            "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(10, 1, ?, 'ADMIN', 'APPROVED', 'ok', ?)",
            (admin, t0),
        )
        conn.execute("UPDATE donation_lines SET approved_quantity = quantity WHERE donation_id = 10")
        conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = 10", (t0,))
        conn.execute(
            "INSERT INTO inventory_lots(id, donation_line_id, item_type_id, subtype, attributes_json, condition, expiry_date, approved_quantity, created_at, updated_at) VALUES"
            "(10, 10, 'TOWEL', 'BATH', '{}', 'GOOD', NULL, 10, ?, ?), "
            "(11, 11, 'BISCUITS', 'GENERAL', '{\"net_g\":\"200\",\"sealed\":\"YES\"}', 'GOOD', '2026-12-04', 3, ?, ?)",
            (t0, t0, t0, t0),
        )

        # Request #20 for 8 TOWELs -> commit 8, receive 3, cancel 2 REALLOCATE, cancel 2 SUPPLY_WITHDRAWN -> 1 stays reserved!
        conn.execute(
            "INSERT INTO request_forms(id, recipient_id, purpose, status, revision, created_at, updated_at) "
            "VALUES(20, ?, 'Sinh hoạt', 'NEEDS_REVIEW', 1, ?, ?)",
            (r1, t0, t0),
        )
        conn.execute(
            "INSERT INTO request_lines(id, request_id, line_order, item_type_id, requirements_json, min_condition, quantity, approved_quantity, token_cost) "
            "VALUES(20, 20, 1, 'TOWEL', '{}', 'USABLE', 8, 8, 2)"
        )
        conn.execute(
            "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(20, 1, ?, 'ADMIN', 'APPROVED', 'ok', ?)",
            (admin, t0),
        )
        conn.execute("UPDATE request_forms SET status = 'APPROVED', approved_at = ? WHERE id = 20", (t0,))
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
            "VALUES(20, 'HOLD', 16, 'hold:20', '2026-12', ?)",
            (t0,),
        )
        conn.execute(
            "INSERT INTO allocation_runs(id, algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by, created_at, updated_at) "
            "VALUES(20, 'A', 'PROPOSED', '{}', '{}', '{}', 'MANUAL', ?, ?, ?)",
            (admin, t0, t0),
        )
        alid = int(conn.execute("INSERT INTO allocation_lines(run_id, lot_id, request_line_id, quantity) VALUES(20, 10, 20, 8)").lastrowid)
        conn.execute("UPDATE allocation_runs SET status = 'APPROVED', approved_by = ?, approved_at = ? WHERE id = 20", (admin, t0))
        conn.execute("INSERT INTO commitments(id, allocation_line_id, quantity, created_at, updated_at) VALUES(20, ?, 8, ?, ?)", (alid, t0, t0))

    res_svc = ResultService(db_factory=get_phase2_db)
    res_svc.mark_ready(20, HandoverIn(event_key="c-rdy", quantity=8, reason="ok"), donor_id=donor)
    res_svc.mark_received(20, HandoverIn(event_key="c-rec", quantity=3, reason="ok"), recipient_id=r1)
    res_svc.cancel_commitment(20, HandoverIn(event_key="c-can1", quantity=2, reason="reallocate"), admin_id=admin, mode="REALLOCATE")
    res_svc.cancel_commitment(20, HandoverIn(event_key="c-can2", quantity=2, reason="withdrawn"), admin_id=admin, mode="BOTH_WITHDRAWN")

    # Verify CohortRow reconciliation via HTTP JSON and CSV export:
    # TOWEL: approved=10, received=3, reserved=1, withdrawn=2, available=4 (2 unallocated + 2 REALLOCATE), blocked_free=0, committed_net=4!
    # BISCUITS (expiry 2026-12-04 < 7 days from Dec 2): approved=3, available=0, blocked_free=3!
    with get_phase2_db() as conn:
        rep = build_cohort_report(
            conn,
            from_utc="2026-12-01T00:00:00Z",
            to_utc="2026-12-02T00:00:00Z",
            as_of_utc="2026-12-02T12:00:00Z",
        )
        rm = {r.item_type_id: r for r in rep.rows}
        assert (
            rm["TOWEL"].approved,
            rm["TOWEL"].available,
            rm["TOWEL"].blocked_free,
            rm["TOWEL"].reserved,
            rm["TOWEL"].received,
            rm["TOWEL"].withdrawn,
            rm["TOWEL"].committed_net,
        ) == (10, 4, 0, 1, 3, 2, 4)
        assert rm["TOWEL"].received_over_approved == pytest.approx(0.3)
        assert rm["TOWEL"].received_over_committed == pytest.approx(0.75)
        assert (rm["BISCUITS"].approved, rm["BISCUITS"].available, rm["BISCUITS"].blocked_free) == (3, 0, 3)

    app = create_g6_phase2_test_app()
    with TestClient(app) as client:
        r_json = client.get(
            "/api/v3/phase2/admin/reports",
            params={"from_utc": "2026-12-01T00:00:00Z", "to_utc": "2026-12-02T00:00:00Z"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_json.status_code == 200

        r_csv = client.get(
            "/api/v3/phase2/admin/reports/export",
            params={"from_utc": "2026-12-01T00:00:00Z", "to_utc": "2026-12-02T00:00:00Z", "format": "csv"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_csv.status_code == 200
        assert "text/csv" in r_csv.headers["content-type"]
        rows_csv = list(csv.DictReader(io.StringIO(r_csv.text)))
        assert rows_csv[0]["record_type"] == "META"

        # Invalid format -> 422 structured ErrorDetail
        r_bad_fmt = client.get(
            "/api/v3/phase2/admin/reports/export",
            params={"from_utc": "2026-12-01T00:00:00Z", "to_utc": "2026-12-02T00:00:00Z", "format": "xml"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_bad_fmt.status_code == 422
        assert "field_paths" in r_bad_fmt.json()["detail"]

        # Invalid AI usage period_local -> 422 ErrorDetail
        r_bad_ai = client.get(
            "/api/v3/phase2/admin/ai/usage",
            params={"period_local": "2026-99-99"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_bad_ai.status_code == 422
        assert r_bad_ai.json()["detail"]["code"] == "INVALID_PERIOD_LOCAL"

    # Tamper test for reconcile_phase2_database: coupling p2_ai_operations.operation_key to token_events.event_key is caught!
    with get_phase2_db(write=True) as conn:
        conn.execute(
            "INSERT INTO p2_ai_operations(user_id, operation_key, task, payload_hmac, period_local, status, draft_slot, created_at) "
            "VALUES(?, 'hold:20', 'DRAFT_REQUEST', ?, '2026-12-02', 'OFFLINE', 0, ?)",
            (r1, "f" * 64, t0),
        )
    with get_phase2_db() as conn:
        tampered = reconcile_phase2_database(conn, require_active=True)
        assert not tampered.ok
        assert any("coupled to p2_ai_operations" in msg for msg in tampered.issues)
