"""Round-2 review acceptance suite (R2-01..R2-04) + independent A/B/C positive chain.

Converts all 5 reproductions from ``F6U_G6_Rereview_2026-12-03`` into strict
expected-behavior acceptance assertions (zero broken-state assertions retained).
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import io
import json
import sqlite3

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.v3 import (
    allocation_service as g5_alloc,
    database as v3_db,
    inventory_service as g3_inventory,
    request_service as g4_req_mod,
)
from app.v3.allocation_engine import solve
from app.v3.compatibility import MIN_NUMERIC, POLICY_VERSION, seed_context
from app.v3.contracts import (
    DecisionIn,
    Demand,
    DonationReviewIn,
    HandoverIn,
    LotIn,
    ReviewIn,
    RunIn,
    Snapshot,
    Supply,
)
from app.v3.phase2.db_phase2 import (
    get_phase2_db,
    make_phase2_db_factory,
    open_phase2_readonly_inspection,
)
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g5 import CapacityRange, G5Policy
from app.v3.phase2.g6_router import create_g6_phase2_test_app
from app.v3.phase2.intake_gate import build_line_snapshot_json
from app.v3.phase2.notices_service import (
    REPORT_S01_NOTICE_TYPES,
    configure_notice_cutover,
    project_notices,
)
from app.v3.phase2.reasons_service import list_admin_reasons
from app.v3.phase2.reconcile_phase2 import reconcile_phase2_database
from app.v3.phase2.reports_service import _validate_signed_alert_policy, build_cohort_report
from app.v3.result_service import ResultService
from app.v3.review_service import ReviewError, ReviewService
from test_g6_review_count_gate import (
    P_GF,
    P_GF_LOADER,
    T0,
    T1,
    _notebook_lot,
    _record_count,
    _write_evidence,
    active_v4_env,
    p2_db,
)
from test_g6_reviewer_p0_p1 import _build_active_s01_v4, _recompute_config_hash


def _raw_v4_db_factory(v4_path):
    """Test-only unguarded V4 connection factory to verify service-layer R2-01 fail-closed checks."""

    @contextmanager
    def _raw(*, write: bool = False):
        conn = sqlite3.connect(v4_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    return _raw


def test_r2_01_v4_review_service_requires_policy_loader_and_enforces_signed_rules(active_v4_env):
    """R2-01 acceptance: V4 ReviewService without trusted policy loader fails closed; signed attribute rules enforced."""
    admin_id = active_v4_env["admin_id"]
    donor_id = active_v4_env["donor_id"]
    rec_id = active_v4_env["recipient_id"]
    v4_path = active_v4_env["v4_path"]
    upload_dir = active_v4_env["upload_dir"]

    with p2_db(write=True) as conn:
        _record_count(conn, form_id=10, line_id=10, counted_quantity=8, admin_id=admin_id)

    # 1. Direct ReviewService on V4 DB WITHOUT phase2_policy_loader -> MUST FAIL CLOSED 409 (0 lots, 0 review)
    raw_factory = _raw_v4_db_factory(v4_path)
    no_loader_svc = ReviewService(
        inventory_service=g3_inventory,
        request_service=g4_req_mod.request_service,
        strict_ports=True,
        upload_dir=upload_dir,
        db_factory=raw_factory,
        clock=lambda: datetime(2026, 12, 2, 6, 0, 0, tzinfo=timezone.utc),
    )
    with pytest.raises(ReviewError) as exc_nl:
        no_loader_svc.review_donation(
            10,
            DonationReviewIn(revision=1, decision="APPROVED", reason="no loader", lots=[_notebook_lot(10, 8)]),
            admin_id=admin_id,
        )
    assert exc_nl.value.status_code == 409
    assert exc_nl.value.code == "PHASE2_POLICY_UNSIGNED"

    with p2_db() as conn:
        assert conn.execute("SELECT status FROM donation_forms WHERE id = 10").fetchone()[0] == "PENDING_REVIEW"
        assert conn.execute("SELECT count(*) FROM inventory_lots WHERE donation_line_id = 10").fetchone()[0] == 0

    # 2. Invalid / non-G5Policy / mismatched loader / failing .checked() -> controlled ReviewError (no traceback)
    for bad_loader, expected_code in [
        (lambda _c: {"legacy_lot_policy": "GRANDFATHER"}, "PHASE2_POLICY_UNSIGNED"),
        (
            lambda _c: G5Policy(legacy_lot_policy="REVERIFY", adult_child_exclusive=True, wood_pencil_exclusive=True),
            "PHASE2_POLICY_MISMATCH",
        ),
        (lambda _c: (_ for _ in ()).throw(RuntimeError("boom")), "PHASE2_POLICY_LOADER_FAILED"),
    ]:
        with pytest.raises(ReviewError) as exc_bad:
            no_loader_svc.review_donation(
                10,
                DonationReviewIn(revision=1, decision="APPROVED", reason="bad loader", lots=[_notebook_lot(10, 8)]),
                admin_id=admin_id,
                phase2_policy_loader=bad_loader,
            )
        assert exc_bad.value.status_code == 409
        assert exc_bad.value.code == expected_code

    # 3. Signed attribute rules (capacity 19L vs MEDIUM=20..30, wood pencil lead_size_mm, adult+child_height_cm)
    #    MUST reject inside ReviewService.review_donation & review_request before creating lots or queue!
    cap_policy = G5Policy(
        legacy_lot_policy="GRANDFATHER",
        adult_child_exclusive=True,
        wood_pencil_exclusive=True,
        capacity_ranges={
            "SMALL": CapacityRange(low=1, high=19),
            "MEDIUM": CapacityRange(low=20, high=30),
            "LARGE": CapacityRange(low=31, high=100),
        },
    )
    cap_loader = lambda _c: cap_policy

    with p2_db(write=True) as conn:
        for fid, item_id, subtype, attrs in [
            (21, "BACKPACK", "SCHOOL", {"size": "MEDIUM", "capacity_l": 19, "straps_intact": "YES", "zipper_works": "YES"}),
            (22, "PENCIL", "WOOD", {"lead_grade": "2B", "lead_size_mm": "0.5"}),
            (23, "JACKET", "WARM", {"age_group": "ADULT", "size": "M", "child_height_cm": 120}),
        ]:
            conn.execute(
                "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
                "VALUES(?, ?, 'PENDING_REVIEW', 1, ?, ?)",
                (fid, donor_id, T1, T1),
            )
            conn.execute(
                "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity) "
                "VALUES(?, ?, 1, ?, ?, ?, 'GOOD', 2)",
                (fid, fid, item_id, subtype, json.dumps(attrs)),
            )
            _write_evidence(conn, upload_dir, line_id=fid, revision=1)
            _record_count(conn, form_id=fid, line_id=fid, counted_quantity=2, admin_id=admin_id)
            conn.execute(
                "INSERT INTO ai_assessments(donation_id, revision, status, provider, model, result_json, created_at) "
                "VALUES(?, 1, 'PASS', 'offline', 'synthetic', '{\"status\":\"PASS\",\"summary\":\"OK\",\"flags\":[]}', ?)",
                (fid, T1),
            )

        # Recipient exception review request violating adult+child_height_cm
        conn.execute(
            "INSERT INTO request_forms(id, recipient_id, purpose, status, revision, created_at, updated_at) "
            "VALUES(31, ?, 'Học tập', 'NEEDS_REVIEW', 1, ?, ?)",
            (rec_id, T1, T1),
        )
        conn.execute(
            "INSERT INTO request_lines(id, request_id, line_order, item_type_id, requirements_json, min_condition, quantity, token_cost) "
            "VALUES(31, 31, 1, 'JACKET', '{\"age_group\":\"ADULT\",\"child_height_cm\":120}', 'USABLE', 1, 5)"
        )
        conn.execute(
            "INSERT INTO ai_assessments(request_id, revision, status, provider, model, result_json, created_at) "
            "VALUES(31, 1, 'NEEDS_REVIEW', 'offline', 'synthetic', '{\"status\":\"NEEDS_REVIEW\",\"summary\":\"Check\",\"flags\":[]}', ?)",
            (T1,),
        )
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
            "VALUES(31, 'HOLD', 5, 'hold-r2-31', '2026-12', ?)",
            (T1,),
        )

    strict_svc = ReviewService(
        inventory_service=g3_inventory,
        request_service=g4_req_mod.request_service,
        strict_ports=True,
        upload_dir=upload_dir,
        db_factory=make_phase2_db_factory(cap_loader),
        phase2_policy_loader=cap_loader,
        clock=lambda: datetime(2026, 12, 2, 6, 0, 0, tzinfo=timezone.utc),
    )

    for fid, item_id, subtype, attrs in [
        (21, "BACKPACK", "SCHOOL", {"size": "MEDIUM", "capacity_l": 19, "straps_intact": "YES", "zipper_works": "YES"}),
        (22, "PENCIL", "WOOD", {"lead_grade": "2B", "lead_size_mm": "0.5"}),
        (23, "JACKET", "WARM", {"age_group": "ADULT", "size": "M", "child_height_cm": 120}),
    ]:
        with pytest.raises(ReviewError) as exc_attr:
            strict_svc.review_donation(
                fid,
                DonationReviewIn(
                    revision=1,
                    decision="APPROVED",
                    reason="check signed attr",
                    lots=[
                        LotIn(
                            donation_line_id=fid,
                            item_type_id=item_id,
                            subtype=subtype,
                            attributes=attrs,
                            condition="GOOD",
                            expiry_date=None,
                            quantity=2,
                        )
                    ],
                ),
                admin_id=admin_id,
            )
        assert exc_attr.value.status_code == 422
        assert exc_attr.value.code == "ATTRIBUTE_RULE_VIOLATION"

    # V4 review_request without loader fails closed 409; with loader rejects adult+child rule 422
    with pytest.raises(ReviewError) as exc_req_nl:
        no_loader_svc.review_request(
            31,
            ReviewIn(revision=1, decision="APPROVED", reason="no loader"),
            admin_id=admin_id,
        )
    assert exc_req_nl.value.status_code == 409 and exc_req_nl.value.code == "PHASE2_POLICY_UNSIGNED"

    with pytest.raises(ReviewError) as exc_req_attr:
        strict_svc.review_request(
            31,
            ReviewIn(revision=1, decision="APPROVED", reason="invalid attrs"),
            admin_id=admin_id,
        )
    assert exc_req_attr.value.status_code == 422 and exc_req_attr.value.code == "ATTRIBUTE_RULE_VIOLATION"

    # Valid count + valid loader approves form #10 cleanly
    approved = strict_svc.review_donation(
        10,
        DonationReviewIn(revision=1, decision="APPROVED", reason="valid policy", lots=[_notebook_lot(10, 8)]),
        admin_id=admin_id,
    )
    assert approved.status == "APPROVED"


def test_r2_01_isolated_router_without_policy_loader_fails_closed_all_endpoints(tmp_path, monkeypatch):
    """R2-01 acceptance: Unconfigured router/DB without policy_loader rejects ALL endpoints 503 with 0 notices written."""
    env = _build_active_s01_v4(tmp_path, monkeypatch)
    with p2_db(write=True) as conn:
        configure_notice_cutover(conn, cutoff_utc="2026-11-30T09:00:00Z", enabled_types=REPORT_S01_NOTICE_TYPES)

    # Direct get_phase2_db() without policy_loader fails closed 503 PHASE2_POLICY_UNSIGNED
    with pytest.raises(Phase2Error) as exc_db:
        with get_phase2_db():
            pass
    assert exc_db.value.status_code == 503 and exc_db.value.code == "PHASE2_POLICY_UNSIGNED"

    # Isolated app WITHOUT phase2_policy_loader -> every endpoint returns 503 PHASE2_POLICY_UNSIGNED, 0 notices projected!
    app_unconfigured = create_g6_phase2_test_app(include_coowned_search=True, phase2_policy_loader=None)
    donor_hdr = {"Authorization": f"Bearer {env['donor_tok']}"}
    admin_hdr = {"Authorization": f"Bearer {env['admin_tok']}"}

    with TestClient(app_unconfigured) as client:
        for method, path, headers, params in [
            ("GET", "/api/v3/phase2/notices", donor_hdr, None),
            ("POST", "/api/v3/phase2/notices/1/read", donor_hdr, None),
            ("GET", "/api/v3/phase2/me/reasons", donor_hdr, None),
            ("GET", "/api/v3/phase2/admin/reasons", admin_hdr, None),
            ("GET", "/api/v3/phase2/admin/reports", admin_hdr, {"from_utc": "2026-11-30T09:00:00Z", "to_utc": "2026-11-30T10:00:00Z"}),
            ("GET", "/api/v3/phase2/admin/ai/usage", admin_hdr, None),
            ("GET", "/api/v3/phase2/admin/donations/search", admin_hdr, None),
        ]:
            resp = client.request(method, path, headers=headers, params=params)
            assert resp.status_code == 503, f"{method} {path} returned {resp.status_code}"
            assert resp.json()["detail"]["code"] == "PHASE2_POLICY_UNSIGNED"

    with p2_db() as conn:
        assert conn.execute("SELECT count(*) FROM p2_notices").fetchone()[0] == 0


def test_r2_02_schema_guard_and_reconcile_reject_missing_noop_trigger_index_and_column(active_v4_env):
    """R2-02 acceptance: Dropped trigger, no-op trigger, dropped index, and altered column all fail closed 503 & reconcile."""
    v4_path = active_v4_env["v4_path"]

    # Save exact original trigger/index SQL so we can test each schema defect independently
    with open_phase2_readonly_inspection() as conn:
        orig_trigger_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = 'p2_form_count_guard'"
        ).fetchone()[0]
        orig_index_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = 'ix_p2_notice_owner'"
        ).fetchone()[0]
        # Verify offline inspection connection is strictly read-only
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("UPDATE p2_meta SET state = 'PREPARED' WHERE id = 1")

    # 1. Dropped trigger (converted from test_reproduction_guard_missing_trigger) -> 503 + reconcile fail
    with sqlite3.connect(v4_path) as raw:
        raw.execute("DROP TRIGGER p2_form_count_guard")
        raw.commit()
    with pytest.raises(Phase2Error) as exc_drop_tr:
        with get_phase2_db(policy_loader=P_GF_LOADER):
            pass
    assert exc_drop_tr.value.status_code == 503
    assert exc_drop_tr.value.code == "PHASE2_SCHEMA_INCOMPLETE"
    with open_phase2_readonly_inspection() as conn:
        rec = reconcile_phase2_database(conn, require_active=True)
        assert not rec.ok
        assert any("p2_form_count_guard" in x for x in rec.issues)

    # 2. Trigger replaced with no-op -> 503 PHASE2_SCHEMA_INVALID + reconcile fail
    with sqlite3.connect(v4_path) as raw:
        raw.execute(
            "CREATE TRIGGER p2_form_count_guard BEFORE UPDATE OF status ON donation_forms BEGIN SELECT 1; END"
        )
        raw.commit()
    with pytest.raises(Phase2Error) as exc_noop_tr:
        with get_phase2_db(policy_loader=P_GF_LOADER):
            pass
    assert exc_noop_tr.value.status_code == 503
    assert exc_noop_tr.value.code == "PHASE2_SCHEMA_INVALID"
    with open_phase2_readonly_inspection() as conn:
        rec = reconcile_phase2_database(conn, require_active=True)
        assert not rec.ok
        assert any("p2_form_count_guard" in x for x in rec.issues)

    # Restore trigger, drop required index -> 503 PHASE2_SCHEMA_INCOMPLETE + reconcile fail
    with sqlite3.connect(v4_path) as raw:
        raw.execute("DROP TRIGGER p2_form_count_guard")
        raw.execute(orig_trigger_sql)
        raw.execute("DROP INDEX ix_p2_notice_owner")
        raw.commit()
    with pytest.raises(Phase2Error) as exc_ix:
        with get_phase2_db(policy_loader=P_GF_LOADER):
            pass
    assert exc_ix.value.status_code == 503
    assert exc_ix.value.code == "PHASE2_SCHEMA_INCOMPLETE"
    with open_phase2_readonly_inspection() as conn:
        rec = reconcile_phase2_database(conn, require_active=True)
        assert not rec.ok
        assert any("ix_p2_notice_owner" in x for x in rec.issues)

    # Restore index, alter table columns -> 503 PHASE2_SCHEMA_INVALID + reconcile fail
    with sqlite3.connect(v4_path) as raw:
        raw.execute(orig_index_sql)
        raw.execute("ALTER TABLE p2_notices ADD COLUMN unexpected_col TEXT")
        raw.commit()
    with pytest.raises(Phase2Error) as exc_col:
        with get_phase2_db(policy_loader=P_GF_LOADER):
            pass
    assert exc_col.value.status_code == 503
    assert exc_col.value.code == "PHASE2_SCHEMA_INVALID"
    with open_phase2_readonly_inspection() as conn:
        rec = reconcile_phase2_database(conn, require_active=True)
        assert not rec.ok
        assert any("p2_notices" in x for x in rec.issues)


def test_r2_03_alert_policy_strict_bool_no_example_defaults_and_approved_unit_boundary(tmp_path, monkeypatch):
    """R2-03 acceptance: Partial alert config, string 'false', unknown keys rejected; APPROVED_UNIT boundary verified."""
    # 1. Default absent / explicit False -> disabled (NOT_CONFIGURED)
    assert _validate_signed_alert_policy(None) == {"enabled": False}
    assert _validate_signed_alert_policy({"enabled": False}) == {"enabled": False}

    # 2. Partial config (converted from test_reproduction_alert_partial_policy) -> 503 INVALID_ALERT_POLICY
    for bad_cfg in [
        {"enabled": True, "sample_unit": "LOT"},
        {"enabled": "false", "sample_unit": "LOT"},
        {"enabled": "true", "sample_unit": "LOT", "sample_min": 10, "minimum_age_days": 7, "window_days": 30, "receipt_rate_lt": 0.25},
        {"enabled": 1, "sample_unit": "LOT", "sample_min": 10, "minimum_age_days": 7, "window_days": 30, "receipt_rate_lt": 0.25},
        {"enabled": False, "unexpected_key": 123},
        {"enabled": True, "sample_unit": "LOT", "sample_min": 10, "minimum_age_days": 14, "window_days": 7, "receipt_rate_lt": 0.25},
        {"enabled": True, "sample_unit": "LOT", "sample_min": 10, "minimum_age_days": 7, "window_days": 30, "receipt_rate_lt": 0.0},
        {"enabled": True, "sample_unit": "LOT", "sample_min": 10, "minimum_age_days": 7, "window_days": 30, "receipt_rate_lt": float("nan")},
    ]:
        with pytest.raises(Phase2Error) as exc_bad:
            _validate_signed_alert_policy(bad_cfg)
        assert exc_bad.value.status_code == 503
        assert exc_bad.value.code == "INVALID_ALERT_POLICY"

    # 3. Full explicit APPROVED_UNIT config evaluated on matured lots (1 lot x 10 approved units, 2 received = 20% < 25%)
    env = _build_active_s01_v4(tmp_path, monkeypatch)
    admin = env["admin"]
    donor = env["donor"]
    t_old = "2026-11-10T10:00:00Z"
    as_of = "2026-11-30T10:00:00Z"

    with p2_db(write=True) as conn:
        conn.execute(
            "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
            "VALUES(80, ?, 'PENDING_REVIEW', 1, ?, ?)",
            (donor, t_old, t_old),
        )
        conn.execute(
            "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity, approved_quantity) "
            "VALUES(80, 80, 1, 'ERASER', 'GENERAL', '{}', 'GOOD', 10, 10)"
        )
        lrow = conn.execute("SELECT * FROM donation_lines WHERE id = 80").fetchone()
        conn.execute(
            "INSERT INTO p2_intake_counts("
            "donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json, "
            "revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key"
            ") VALUES(80, 80, 'ERASER', 'GENERAL', ?, 1, 10, 10, ?, ?, ?, 'cnt-au-80')",
            (build_line_snapshot_json(lrow), admin, t_old, t_old),
        )
        conn.execute(
            "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(80, 1, ?, 'ADMIN', 'APPROVED', 'ok', ?)",
            (admin, t_old),
        )
        conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = 80", (t_old,))
        conn.execute(
            "INSERT INTO inventory_lots(id, donation_line_id, item_type_id, subtype, attributes_json, condition, approved_quantity, created_at, updated_at) "
            "VALUES(80, 80, 'ERASER', 'GENERAL', '{}', 'GOOD', 10, ?, ?)",
            (t_old, t_old),
        )

    approved_unit_policy = {
        "enabled": True,
        "sample_unit": "APPROVED_UNIT",
        "sample_min": 10,
        "minimum_age_days": 7,
        "window_days": 30,
        "receipt_rate_lt": 0.25,
    }
    with p2_db() as conn:
        rep_au = build_cohort_report(
            conn,
            from_utc="2026-11-01T00:00:00Z",
            to_utc=as_of,
            policy=P_GF,
            alert_policy=approved_unit_policy,
            as_of_utc=as_of,
        )
        assert rep_au.alert_status == "EVALUATED"
        eraser_alerts = [a for a in rep_au.alerts if a.item_type_id == "ERASER"]
        assert len(eraser_alerts) == 1
        assert eraser_alerts[0].sample_unit == "APPROVED_UNIT"
        assert eraser_alerts[0].cohort_count == 10
        assert eraser_alerts[0].received_over_approved == 0.0


def test_r2_04_historical_reason_strict_provenance_tamper_legacy_v3_and_post_receipt_policy_change(tmp_path, monkeypatch):
    """R2-04 acceptance: Corrupted hash/missing stamp yields evidence_complete=False; historical facts survive without overstating original V4 provenance."""
    env = _build_active_s01_v4(tmp_path, monkeypatch)
    admin = env["admin"]
    donor = env["donor"]

    # 1. Create genuine G5 B run, then corrupt config_hash AND strip phase2_stamp (converted from reviewer repro!)
    run_corrupt = g5_alloc.create_run(RunIn(algorithm="B"), actor_id=admin, phase2_policy_loader=P_GF_LOADER)
    with p2_db(write=True) as conn:
        orig_cfg = json.loads(conn.execute("SELECT config_json FROM allocation_runs WHERE id = ?", (run_corrupt.id,)).fetchone()[0])
        tampered = dict(orig_cfg)
        tampered["config_hash"] = "0" * 64
        tampered.pop("phase2_stamp", None)
        conn.execute("UPDATE allocation_runs SET config_json = ? WHERE id = ?", (json.dumps(tampered), run_corrupt.id))

    with p2_db() as conn:
        reasons = list_admin_reasons(conn, run_id=run_corrupt.id, policy_loader=P_GF_LOADER)
        assert len(reasons.items) == 11
        assert all(r.reason_code == "INSUFFICIENT_EVIDENCE" for r in reasons.items)
        assert all(r.evidence.evidence_complete is False for r in reasons.items)
        assert all("phase2_stamp" in r.evidence.missing_fields and "CONFIG_HASH_MISMATCH" in r.evidence.missing_fields for r in reasons.items)

        # Even if attacker recomputes config_hash after stripping phase2_stamp on a V4 run -> still evidence_complete=False!
        stripped_rehash = {k: v for k, v in orig_cfg.items() if k != "phase2_stamp"}
        stripped_rehash["config_hash"] = _recompute_config_hash(stripped_rehash)

    with p2_db(write=True) as conn:
        conn.execute("UPDATE allocation_runs SET config_json = ? WHERE id = ?", (g5_alloc.canonical(stripped_rehash), run_corrupt.id))
    with p2_db() as conn:
        reasons2 = list_admin_reasons(conn, run_id=run_corrupt.id, policy_loader=P_GF_LOADER)
        assert all(r.reason_code == "INSUFFICIENT_EVIDENCE" and r.evidence.evidence_complete is False for r in reasons2.items)
        assert all("phase2_stamp" in r.evidence.missing_fields for r in reasons2.items)

    # 2. Fresh V4 DB: Approve genuine run B, complete all receipts, THEN change current policy -> historical reasons stay valid!
    sub_dir = tmp_path / "post_receipt_history"
    sub_dir.mkdir()
    env2 = _build_active_s01_v4(sub_dir, monkeypatch)
    admin2, donor2 = env2["admin"], env2["donor"]
    run_ok = g5_alloc.create_run(RunIn(algorithm="B"), actor_id=admin2, phase2_policy_loader=P_GF_LOADER)
    res_svc = ResultService(
        request_service=g4_req_mod.request_service,
        strict_ports=True,
        db_factory=p2_db,
        phase2_policy_loader=P_GF_LOADER,
    )
    assert res_svc.decide_run(run_ok.id, DecisionIn(decision="APPROVED", reason="ok"), admin_id=admin2).status == "APPROVED"
    with p2_db() as conn:
        comms = conn.execute(
            "SELECT c.id, c.quantity, rf.recipient_id "
            "FROM v_commitment_quantities c "
            "JOIN request_lines rl ON rl.id = c.request_line_id "
            "JOIN request_forms rf ON rf.id = rl.request_id ORDER BY c.id"
        ).fetchall()
    for row in comms:
        res_svc.mark_ready(int(row["id"]), HandoverIn(event_key=f"h-rdy-{row['id']}", quantity=int(row["quantity"]), reason="ok"), donor_id=donor2)
        res_svc.mark_received(int(row["id"]), HandoverIn(event_key=f"h-rec-{row['id']}", quantity=int(row["quantity"]), reason="ok"), recipient_id=int(row["recipient_id"]))

    # Flip today's live policy: original capture proof is not persisted in RC0.
    # Keep observed receipt facts, but never reconstruct historic eligibility from current policy.
    flipped_policy = P_GF.model_copy(update={"wood_pencil_exclusive": False})
    with get_phase2_db(policy_loader=lambda _c: flipped_policy) as conn:
        hist = list_admin_reasons(conn, run_id=run_ok.id, policy=flipped_policy)
        hmap = {(r.entity_kind, r.entity_id): r for r in hist.items}
        assert all(r.reason_code == "INSUFFICIENT_EVIDENCE" for r in hist.items)
        assert all(not r.evidence.evidence_complete for r in hist.items)
        assert all("historical_phase2_capture_proof" in r.evidence.missing_fields for r in hist.items)
        assert hmap[("LOT", 1)].evidence.received == 1
        assert hmap[("LOT", 1)].evidence.reserved == 0
        assert hmap[("LOT", 4)].evidence.received == 3
        assert hmap[("REQUEST_LINE", 2)].evidence.received == 2
        assert sum(r.evidence.received for r in hist.items if r.entity_kind == "LOT") == 10
        assert sum(r.evidence.received for r in hist.items if r.entity_kind == "REQUEST_LINE") == 10
        assert all(r.evidence.eligible_edges is None for r in hist.items)

    # 3. Genuine pre-migration legacy V3 run (created_at < p2_meta.prepared_at, valid V3 hashes, no phase2_stamp)
    with p2_db(write=True) as conn:
        ctx = seed_context(min_expiry_days=7)
        snap = Snapshot(
            as_of="2026-11-29T08:00:00Z",
            items=[Supply(lot_id=1, item_type_id="BACKPACK", subtype="SCHOOL", attributes={"capacity_l": 25, "straps_intact": "YES", "zipper_works": "YES"}, condition="GOOD", expiry_date=None, quantity=1)],
            requests=[Demand(request_id=1, request_line_id=1, line_order=1, approved_at="2026-11-29T07:00:00Z", item_type_id="BACKPACK", subtype=None, requirements={}, min_condition="USABLE", quantity=1)],
        )
        solved = solve(snap, RunIn(algorithm="A"), ctx)
        sh = g5_alloc.state_hash(snap, ctx)
        bid = "g5:" + sh
        v3_cfg = {
            **RunIn(algorithm="A").model_dump(),
            **g5_alloc.context_json(ctx),
            **solved.metadata,
            "matching_version": POLICY_VERSION,
            "objective_version": POLICY_VERSION,
            "batch_id": bid,
            "trigger_key": "manual:" + g5_alloc.digest([bid, "A", None]),
            "state_hash": sh,
            "snapshot_hash": g5_alloc.digest(snap.model_dump()),
            "tie_policy": "J,G,FIFO_LINE,PAIR_LEX",
            "attribute_operators": {k: "gte" for k in sorted(MIN_NUMERIC - {"max_laptop_inches"})},
            "matching_rules": {"max_laptop_inches": "numeric_gte", "water_resistance": "ordered_gte", "text": "normalized_eq"},
            "catalog_context": json.loads(ctx.catalog_json),
        }
        v3_cfg["config_hash"] = g5_alloc.digest(v3_cfg)
        conn.execute(
            "INSERT INTO allocation_runs(id, algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by, created_at, updated_at) "
            "VALUES(900, 'A', 'PROPOSED', ?, ?, ?, 'MANUAL', ?, '2026-11-29T08:00:00Z', '2026-11-29T08:00:00Z')",
            (snap.model_dump_json(), g5_alloc.canonical(v3_cfg), g5_alloc.canonical(solved.proposal.metrics), admin2),
        )
        conn.execute("INSERT INTO allocation_lines(run_id, lot_id, request_line_id, quantity) VALUES(900, 1, 1, 1)")

    with p2_db() as conn:
        leg_reasons = list_admin_reasons(conn, run_id=900, policy=P_GF)
        assert all(r.reason_code == "AWAITING_CONFIRMATION" and r.evidence.evidence_complete is True for r in leg_reasons.items)

    # REJECTED run must NEVER report AWAITING_CONFIRMATION or FULFILLED
    with p2_db(write=True) as conn:
        conn.execute("UPDATE allocation_runs SET status = 'REJECTED' WHERE id = 900")
    with p2_db() as conn:
        rej_reasons = list_admin_reasons(conn, run_id=900, policy=P_GF)
        assert all(r.reason_code == "INSUFFICIENT_EVIDENCE" and r.evidence.evidence_complete is False for r in rej_reasons.items)


@pytest.mark.parametrize(
    "algorithm,units,lines,expected_consumed,expected_held",
    [
        ("A", 9, 4, 18, 10),
        ("B", 10, 6, 24, 4),
        ("C", 10, 5, 24, 4),
    ],
)
def test_r2_positive_chain_all_three_algorithms_a_b_c(
    tmp_path,
    monkeypatch,
    algorithm,
    units,
    lines,
    expected_consumed,
    expected_held,
):
    """Independent positive end-to-end chain across A, B, and C (alpha=0.5) using real G5 producer + G6 + G4 strict ports."""
    env = _build_active_s01_v4(tmp_path, monkeypatch)
    with p2_db(write=True) as conn:
        configure_notice_cutover(conn, cutoff_utc="2026-11-30T09:00:00Z", enabled_types=REPORT_S01_NOTICE_TYPES)
        assert conn.execute("SELECT count(*) FROM commitments").fetchone()[0] == 0
        assert conn.execute("SELECT sum(held) FROM v_token_held").fetchone()[0] == 28

    run_in = RunIn(algorithm=algorithm, **({"alpha": 0.5} if algorithm == "C" else {}))
    run = g5_alloc.create_run(run_in, actor_id=env["admin"], phase2_policy_loader=P_GF_LOADER)
    assert len(run.proposal.lines) == lines
    assert sum(x.quantity for x in run.proposal.lines) == units

    with p2_db() as conn:
        assert conn.execute("SELECT count(*) FROM commitments").fetchone()[0] == 0
        assert conn.execute("SELECT sum(held) FROM v_token_held").fetchone()[0] == 28

    svc = ResultService(
        request_service=g4_req_mod.request_service,
        strict_ports=True,
        db_factory=p2_db,
        phase2_policy_loader=P_GF_LOADER,
    )
    assert svc.decide_run(run.id, DecisionIn(decision="APPROVED", reason=f"approve {algorithm}"), admin_id=env["admin"]).status == "APPROVED"

    with p2_db() as conn:
        rows = conn.execute(
            "SELECT c.id, c.quantity, rf.recipient_id "
            "FROM v_commitment_quantities c "
            "JOIN request_lines rl ON rl.id = c.request_line_id "
            "JOIN request_forms rf ON rf.id = rl.request_id "
            "ORDER BY c.id"
        ).fetchall()
    assert len(rows) == lines

    for row in rows:
        cid, qty, recipient = int(row["id"]), int(row["quantity"]), int(row["recipient_id"])
        svc.mark_ready(cid, HandoverIn(event_key=f"r2-rdy-{algorithm}-{cid}", quantity=qty, reason="ok"), donor_id=env["donor"])
        svc.mark_received(cid, HandoverIn(event_key=f"r2-rec-{algorithm}-{cid}", quantity=qty, reason="ok"), recipient_id=recipient)

    with p2_db(write=True) as conn:
        assert project_notices(conn) == 5 + 3 * lines
        assert project_notices(conn) == 0
        consumed = int(conn.execute("SELECT sum(amount) FROM token_events WHERE kind = 'CONSUME'").fetchone()[0])
        held = int(conn.execute("SELECT sum(held) FROM v_token_held").fetchone()[0])
        assert (consumed, held) == (expected_consumed, expected_held)
        assert int(conn.execute("SELECT sum(received_quantity) FROM v_commitment_quantities").fetchone()[0]) == units
        rep = reconcile_phase2_database(conn, require_active=True, g5_policy=P_GF, upload_dir_override=env["upload_dir"])
        assert rep.ok, rep.issues
