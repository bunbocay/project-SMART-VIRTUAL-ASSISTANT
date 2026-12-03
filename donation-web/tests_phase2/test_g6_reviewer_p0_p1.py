"""G6 Reviewer P0-01..05 & P1 acceptance/regression suite + real G4/G5/G6 service chain.

Every reproduction from the 03/12/2026 review is converted into a strict
acceptance test asserting the hardened rejection/consistency behavior (never
keeping broken-state assertions).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import inspect
import io
import json
from pathlib import Path
import secrets
import sqlite3
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import BaseModel, field_validator
import pytest

from app.v3 import (
    allocation_service as g5_alloc,
    database as v3_db,
    inventory_service as g3_inventory,
    request_service as g4_req_mod,
    scheduler as g5_scheduler,
)
from app.v3.auth import token_hash
from app.v3.compatibility import POLICY_VERSION
from app.v3.contracts import (
    Assessment,
    DecisionIn,
    DonationReviewIn,
    HandoverIn,
    LotIn,
    RequestIn,
    RequestLineIn,
    ReviewIn,
    RunIn,
    Snapshot,
)
from app.v3.phase2 import CONTRACT_VERSION
from app.v3.phase2.db_phase2 import (
    get_phase2_db,
    open_phase2_readonly_inspection,
    verify_phase2_active,
)
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g5 import CapacityRange, G5Policy, capture as g5_capture
from app.v3.phase2.g6_router import (
    create_g6_phase2_test_app,
    install_phase2_exception_handlers,
)
from app.v3.phase2.intake_gate import build_line_snapshot_json
from app.v3.phase2.notices_service import (
    NOTICE_CUTOFF_SETTING_KEY,
    REPORT_S01_NOTICE_TYPES,
    configure_notice_cutover,
    project_notices,
)
from app.v3.phase2.reasons_service import list_admin_reasons
from app.v3.phase2.reconcile_phase2 import reconcile_phase2_database
from app.v3.phase2.reports_service import build_cohort_report
from app.v3.result_service import ResultError, ResultService
from app.v3.review_service import ReviewError, ReviewService
from scripts.phase2_prepare_db import prepare

ROOT = Path(__file__).resolve().parents[1]
_ORIG_V3_GET_DB = v3_db.get_db
P_GF = G5Policy(legacy_lot_policy="GRANDFATHER", adult_child_exclusive=True, wood_pencil_exclusive=True)
P_GF_LOADER = lambda _c: P_GF
T_BASE = "2026-11-30T08:00:00Z"
T_INTAKE = "2026-11-30T09:10:00Z"
T_LOT = "2026-11-30T09:30:00Z"


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=(40, 120, 190)).save(buf, format="PNG")
    return buf.getvalue()


def _build_active_s01_v4(tmp_path: Path, monkeypatch, *, corrupt_lot1_count: bool = False):
    """Build a disposable ACTIVE V4 database seeded with the S-01 universe via real ReviewService."""
    v3_path = tmp_path / "p0_v3.db"
    v4_path = tmp_path / "p0_v4.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(v3_db, "DB_PATH", v3_path)
    monkeypatch.setattr(v3_db, "get_db", _ORIG_V3_GET_DB)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    v3_db.initialize()

    with _ORIG_V3_GET_DB(write=True) as conn:
        admin = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('admin_p0', 'Admin P0', 'x', 'ADMIN')"
            ).lastrowid
        )
        donor = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('donor_p0', 'Donor P0', 'x', 'DONOR')"
            ).lastrowid
        )
        r1 = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('rec1_p0', 'Rec 1', 'x', 'RECIPIENT')"
            ).lastrowid
        )
        r2 = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('rec2_p0', 'Rec 2', 'x', 'RECIPIENT')"
            ).lastrowid
        )
        r3 = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('rec3_p0', 'Rec 3', 'x', 'RECIPIENT')"
            ).lastrowid
        )
        for k, v in [
            ("policy_status", "ACTIVE"),
            ("g5_policy_version", POLICY_VERSION),
            ("min_expiry_days", 7),
            ("schedule_local", "18:00"),
            ("scheduled_algorithm", "B"),
        ]:
            conn.execute(
                "INSERT INTO settings(key, value_json, updated_at) VALUES(?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (k, json.dumps(v), T_BASE),
            )

    prepare(v3_path, v4_path)
    monkeypatch.setattr(v3_db, "DB_PATH", v4_path)
    monkeypatch.setattr(v3_db, "get_db", get_phase2_db)
    monkeypatch.setattr(g5_scheduler, "get_db", get_phase2_db)

    with sqlite3.connect(v4_path) as raw:
        raw.execute("UPDATE p2_meta SET state = 'ACTIVE', legacy_lot_policy = 'GRANDFATHER' WHERE id = 1")
        raw.commit()

    fixture = Snapshot.model_validate_json(
        (ROOT / "fixtures" / "v3_c_multitype_regression.json").read_text(encoding="utf-8")
    )
    raw_png = _png_bytes()
    png_sha = hashlib.sha256(raw_png).hexdigest()
    admin_tok = "tok-adm-" + secrets.token_hex(6)
    donor_tok = "tok-don-" + secrets.token_hex(6)

    with get_phase2_db(write=True) as conn:
        conn.execute(
            "INSERT INTO sessions(token_hash, user_id, expires_at) VALUES(?, ?, '2099-01-01T00:00:00Z')",
            (token_hash(admin_tok), admin),
        )
        conn.execute(
            "INSERT INTO sessions(token_hash, user_id, expires_at) VALUES(?, ?, '2099-01-01T00:00:00Z')",
            (token_hash(donor_tok), donor),
        )
        conn.execute(
            "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
            "VALUES(1, ?, 'PENDING_REVIEW', 1, ?, ?)",
            (donor, T_INTAKE, T_INTAKE),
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
            key = f"p0_line_{idx}.png"
            (upload_dir / key).write_bytes(raw_png)
            conn.execute(
                "INSERT INTO donation_images(donation_line_id, revision, storage_key, mime_type, byte_size, sha256, created_at) "
                "VALUES(?, 1, ?, 'image/png', ?, ?, ?)",
                (idx, key, len(raw_png), png_sha, T_INTAKE),
            )
            lrow = conn.execute("SELECT * FROM donation_lines WHERE id = ?", (idx,)).fetchone()
            snap_json = (
                json.dumps({"id": 1, "tampered": True})
                if (corrupt_lot1_count and idx == 1)
                else build_line_snapshot_json(lrow)
            )
            conn.execute(
                "INSERT INTO p2_intake_counts("
                "donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json, "
                "revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key"
                ") VALUES(1, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)",
                (
                    idx,
                    item.item_type_id,
                    item.subtype,
                    snap_json,
                    item.quantity,
                    item.quantity,
                    admin,
                    T_INTAKE,
                    T_INTAKE,
                    f"p0-cnt-{idx}",
                ),
            )
        conn.execute(
            "INSERT INTO ai_assessments(donation_id, revision, status, provider, model, result_json, created_at) "
            "VALUES(1, 1, 'PASS', 'offline', 'synthetic', '{\"status\":\"PASS\",\"summary\":\"OK\",\"flags\":[]}', ?)",
            (T_INTAKE,),
        )

    if corrupt_lot1_count:
        # Insert lots directly to simulate a persisted DB where a count snapshot was corrupted (matching G5 fixture)
        with get_phase2_db(write=True) as conn:
            conn.execute(
                "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
                "VALUES(1, 1, ?, 'ADMIN', 'APPROVED', 'S-01 approved', ?)",
                (admin, T_LOT),
            )
            conn.execute("UPDATE donation_lines SET approved_quantity = quantity WHERE donation_id = 1")
            conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = 1", (T_LOT,))
            for idx, item in enumerate(fixture.items, start=1):
                conn.execute(
                    "INSERT INTO inventory_lots(id, donation_line_id, item_type_id, subtype, attributes_json, condition, expiry_date, approved_quantity, created_at, updated_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        idx,
                        idx,
                        item.item_type_id,
                        item.subtype,
                        json.dumps(item.attributes),
                        item.condition,
                        item.expiry_date,
                        item.quantity,
                        T_LOT,
                        T_LOT,
                    ),
                )
    else:
        review_svc = ReviewService(
            inventory_service=g3_inventory,
            request_service=g4_req_mod.request_service,
            strict_ports=True,
            upload_dir=upload_dir,
            db_factory=get_phase2_db,
            clock=lambda: datetime(2026, 11, 30, 9, 30, 0, tzinfo=timezone.utc),
        )
        review_svc.review_donation(
            1,
            DonationReviewIn(
                revision=1,
                decision="APPROVED",
                reason="S-01 approved",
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

    with get_phase2_db(write=True) as conn:
        conn.execute("UPDATE inventory_lots SET created_at = ?, updated_at = ?", (T_LOT, T_LOT))

        req_owners = {1: r1, 2: r2, 3: r3}
        seen_forms: set[int] = set()
        for req in fixture.requests:
            if req.request_id not in seen_forms:
                seen_forms.add(req.request_id)
                conn.execute(
                    "INSERT INTO request_forms(id, recipient_id, purpose, status, revision, created_at, updated_at) "
                    "VALUES(?, ?, 'S-01 req', 'NEEDS_REVIEW', 1, ?, ?)",
                    (req.request_id, req_owners[req.request_id], req.approved_at, req.approved_at),
                )
                conn.execute(
                    "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
                    "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'ok', ?)",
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
                (req.request_line_id, req.quantity * tcost, f"p0-hold:{req.request_line_id}", req.approved_at),
            )

    return {
        "v4_path": v4_path,
        "upload_dir": upload_dir,
        "admin": admin,
        "donor": donor,
        "recs": (r1, r2, r3),
        "admin_tok": admin_tok,
        "donor_tok": donor_tok,
        "fixture": fixture,
    }


def _recompute_config_hash(cfg: dict) -> str:
    payload = {k: v for k, v in cfg.items() if k != "config_hash"}
    return g5_alloc.digest(payload)


def test_g6_p0_01_approval_stamp_verification_stale_scheduled_actor_and_concurrency(tmp_path, monkeypatch):
    """G6-P0-01: Mandatory G5 stamp verification, tamper rejection, stale/policy drift, scheduled receipt, actor, concurrency."""
    env = _build_active_s01_v4(tmp_path, monkeypatch)
    admin = env["admin"]
    donor = env["donor"]

    # 1. Genuine G5 B run created via real producer
    run_b = g5_alloc.create_run(RunIn(algorithm="B"), actor_id=admin, phase2_policy_loader=P_GF_LOADER)
    assert run_b.status == "PROPOSED" and len(run_b.proposal.lines) == 6

    res_svc = ResultService(
        request_service=g4_req_mod.request_service,
        strict_ports=True,
        db_factory=get_phase2_db,
        phase2_policy_loader=P_GF_LOADER,
    )

    # 1a. Missing policy_loader on V4 DB -> fails closed 409 POLICY_NOT_ACTIVE, 0 writes
    no_loader_svc = ResultService(
        request_service=g4_req_mod.request_service,
        strict_ports=True,
        db_factory=get_phase2_db,
    )
    with pytest.raises(ResultError) as exc_nl:
        no_loader_svc.decide_run(run_b.id, DecisionIn(decision="APPROVED", reason="no loader"), admin_id=admin)
    assert exc_nl.value.status_code == 409 and exc_nl.value.code == "POLICY_NOT_ACTIVE"

    # 1b. Wrong actor (DONOR) -> 403 ROLE_NOT_PERMITTED, 0 writes
    with pytest.raises(ResultError) as exc_role:
        res_svc.decide_run(run_b.id, DecisionIn(decision="APPROVED", reason="wrong actor"), admin_id=donor)
    assert exc_role.value.status_code == 403 and exc_role.value.code == "ROLE_NOT_PERMITTED"

    # Save original config_json for clean tamper permutations
    with get_phase2_db() as conn:
        orig_cfg_json = conn.execute("SELECT config_json FROM allocation_runs WHERE id = ?", (run_b.id,)).fetchone()[0]
    orig_cfg = json.loads(orig_cfg_json)
    assert "phase2_stamp" in orig_cfg

    # 2. Reviewer exact reproduction: strip phase2_stamp AND recompute config_hash -> MUST REJECT 409 PHASE2_UNSTAMPED_RUN!
    stripped = {k: v for k, v in orig_cfg.items() if k != "phase2_stamp"}
    stripped["config_hash"] = _recompute_config_hash(stripped)
    with get_phase2_db(write=True) as conn:
        conn.execute("UPDATE allocation_runs SET config_json = ? WHERE id = ?", (g5_alloc.canonical(stripped), run_b.id))
    with pytest.raises(ResultError) as exc_unstamped:
        res_svc.decide_run(run_b.id, DecisionIn(decision="APPROVED", reason="bypass test"), admin_id=admin)
    assert exc_unstamped.value.status_code == 409
    assert exc_unstamped.value.code == "PHASE2_UNSTAMPED_RUN"
    with get_phase2_db() as conn:
        # Zero commitments and run history preserved (still PROPOSED)
        assert conn.execute("SELECT count(*) FROM commitments").fetchone()[0] == 0
        assert conn.execute("SELECT status FROM allocation_runs WHERE id = ?", (run_b.id,)).fetchone()[0] == "PROPOSED"

    # 3. Modify phase2_stamp WITHOUT recomputing config_hash -> 422 CONFIG_HASH_MISMATCH, 0 writes
    bad_hash_cfg = dict(orig_cfg)
    bad_hash_cfg["phase2_stamp"] = "0" * 64
    with get_phase2_db(write=True) as conn:
        conn.execute("UPDATE allocation_runs SET config_json = ? WHERE id = ?", (g5_alloc.canonical(bad_hash_cfg), run_b.id))
    with pytest.raises(ResultError) as exc_cfg_hash:
        res_svc.decide_run(run_b.id, DecisionIn(decision="APPROVED", reason="bad hash"), admin_id=admin)
    assert exc_cfg_hash.value.status_code == 422
    with get_phase2_db() as conn:
        assert conn.execute("SELECT count(*) FROM commitments").fetchone()[0] == 0
        assert conn.execute("SELECT status FROM allocation_runs WHERE id = ?", (run_b.id,)).fetchone()[0] == "PROPOSED"

    # 4. Modify phase2_stamp ('0'*64) AND recompute config_hash -> 409 PHASE2_STALE_CAPTURE, marked STALE, 0 commitments
    forged_stamp = dict(orig_cfg)
    forged_stamp["phase2_stamp"] = "0" * 64
    forged_stamp["config_hash"] = _recompute_config_hash(forged_stamp)
    with get_phase2_db(write=True) as conn:
        conn.execute("UPDATE allocation_runs SET config_json = ? WHERE id = ?", (g5_alloc.canonical(forged_stamp), run_b.id))
    with pytest.raises(ResultError) as exc_forged:
        res_svc.decide_run(run_b.id, DecisionIn(decision="APPROVED", reason="forged stamp"), admin_id=admin)
    assert exc_forged.value.status_code == 409
    assert exc_forged.value.code == "PHASE2_STALE_CAPTURE"
    with get_phase2_db() as conn:
        assert conn.execute("SELECT count(*) FROM commitments").fetchone()[0] == 0
        assert conn.execute("SELECT status FROM allocation_runs WHERE id = ?", (run_b.id,)).fetchone()[0] == "STALE"

    # 5. Fresh V4 DB for policy drift & stock drift
    live_dir = tmp_path / "live_p0_01"
    live_dir.mkdir()
    env_live = _build_active_s01_v4(live_dir, monkeypatch)
    admin = env_live["admin"]
    donor = env_live["donor"]
    res_svc = ResultService(
        request_service=g4_req_mod.request_service,
        strict_ports=True,
        db_factory=get_phase2_db,
        phase2_policy_loader=P_GF_LOADER,
    )

    # 5a. Policy drift on a fresh PROPOSED run (algorithm C) -> 409 PHASE2_STALE_CAPTURE, marked STALE
    run_c = g5_alloc.create_run(RunIn(algorithm="C", alpha=0.5), actor_id=admin, phase2_policy_loader=P_GF_LOADER)
    alt_policy = P_GF.model_copy(update={"wood_pencil_exclusive": not P_GF.wood_pencil_exclusive})
    with pytest.raises(ResultError) as exc_pol:
        res_svc.decide_run(
            run_c.id,
            DecisionIn(decision="APPROVED", reason="policy drift"),
            admin_id=admin,
            phase2_policy_loader=lambda _c: alt_policy,
        )
    assert exc_pol.value.status_code == 409 and exc_pol.value.code == "PHASE2_STALE_CAPTURE"

    # 6. Stock drift on a fresh PROPOSED run (algorithm A) -> 409 PHASE2_STALE_CAPTURE, marked STALE
    run_a_stale = g5_alloc.create_run(RunIn(algorithm="A"), actor_id=admin, phase2_policy_loader=P_GF_LOADER)
    with get_phase2_db(write=True) as conn:
        conn.execute("UPDATE inventory_lots SET withdrawn_quantity = 1 WHERE id = 4")
    with pytest.raises(ResultError) as exc_stk:
        res_svc.decide_run(run_a_stale.id, DecisionIn(decision="APPROVED", reason="stock drift"), admin_id=admin)
    assert exc_stk.value.status_code == 409 and exc_stk.value.code == "PHASE2_STALE_CAPTURE"
    with get_phase2_db(write=True) as conn:
        conn.execute("UPDATE inventory_lots SET withdrawn_quantity = 0 WHERE id = 4")

    # 7. Scheduled run receipt & actor verification via real g5_scheduler.tick (fresh DB so algorithm A/B batch is clean)
    sched_dir = tmp_path / "sched_p0_01"
    sched_dir.mkdir()
    env_sched = _build_active_s01_v4(sched_dir, monkeypatch)
    admin = env_sched["admin"]
    donor = env_sched["donor"]
    res_svc = ResultService(
        request_service=g4_req_mod.request_service,
        strict_ports=True,
        db_factory=get_phase2_db,
        phase2_policy_loader=P_GF_LOADER,
    )
    slot_now = datetime(2026, 12, 3, 11, 0, 0, tzinfo=timezone.utc)  # 18:00 Asia/Ho_Chi_Minh
    sched_run = g5_scheduler.tick(slot_now, phase2_policy_loader=P_GF_LOADER)
    assert sched_run is not None and sched_run.status == "PROPOSED"
    # Tamper created_by on scheduled run -> 422 INVALID_SCHEDULED_ACTOR
    with get_phase2_db(write=True) as conn:
        conn.execute("UPDATE allocation_runs SET created_by = ? WHERE id = ?", (admin, sched_run.id))
    with pytest.raises(ResultError) as exc_sact:
        res_svc.decide_run(sched_run.id, DecisionIn(decision="APPROVED", reason="bad actor"), admin_id=admin)
    assert exc_sact.value.status_code == 422 and exc_sact.value.code == "INVALID_SCHEDULED_ACTOR"
    # Restore created_by=None, remove receipt -> 422 MISSING_SCHEDULED_RECEIPT
    with get_phase2_db(write=True) as conn:
        conn.execute("UPDATE allocation_runs SET created_by = NULL WHERE id = ?", (sched_run.id,))
        receipt_key = "g5_receipt:schedule:2026-12-03:18:00"
        saved_receipt = conn.execute("SELECT value_json FROM settings WHERE key = ?", (receipt_key,)).fetchone()[0]
        conn.execute("DELETE FROM settings WHERE key = ?", (receipt_key,))
    with pytest.raises(ResultError) as exc_srec:
        res_svc.decide_run(sched_run.id, DecisionIn(decision="APPROVED", reason="no receipt"), admin_id=admin)
    assert exc_srec.value.status_code == 422 and exc_srec.value.code == "MISSING_SCHEDULED_RECEIPT"
    with get_phase2_db(write=True) as conn:
        conn.execute(
            "INSERT INTO settings(key, value_json, updated_at) VALUES(?, ?, ?)",
            (receipt_key, saved_receipt, T_LOT),
        )

    # 8. Concurrent approval of two alternatives (A and scheduled B) from same batch -> exactly 1 APPROVED, 1 409!
    run_a = g5_alloc.create_run(RunIn(algorithm="A"), actor_id=admin, phase2_policy_loader=P_GF_LOADER)
    assert run_a.id != sched_run.id

    def _try_approve(rid: int):
        try:
            out = res_svc.decide_run(rid, DecisionIn(decision="APPROVED", reason=f"approve {rid}"), admin_id=admin)
            return ("OK", out.id)
        except ResultError as exc:
            return ("ERR", exc.status_code, exc.code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_try_approve, sched_run.id)
        f2 = pool.submit(_try_approve, run_a.id)
        outcomes = [f1.result(), f2.result()]

    oks = [x for x in outcomes if x[0] == "OK"]
    errs = [x for x in outcomes if x[0] == "ERR"]
    assert len(oks) == 1 and len(errs) == 1
    assert errs[0][1] == 409

    # Wrong actor on cancel_commitment -> 403 ROLE_NOT_PERMITTED
    with get_phase2_db() as conn:
        cid = int(conn.execute("SELECT id FROM commitments ORDER BY id LIMIT 1").fetchone()[0])
    with pytest.raises(ResultError) as exc_can_role:
        res_svc.cancel_commitment(
            cid,
            HandoverIn(event_key="bad-can", quantity=1, reason="nope"),
            admin_id=donor,
        )
    assert exc_can_role.value.status_code == 403 and exc_can_role.value.code == "ROLE_NOT_PERMITTED"

    with get_phase2_db() as conn:
        rep = reconcile_phase2_database(conn, require_active=True, g5_policy=P_GF, upload_dir_override=env_sched["upload_dir"])
        assert rep.ok, rep.issues


def test_g6_p0_02_v4_guard_contract_version_schema_integrity_and_policy(tmp_path, monkeypatch):
    """G6-P0-02: Wrong contract_version, missing schema objects, inactive policy, and policy mismatch fail closed with 503."""
    assert "require_active" not in inspect.signature(get_phase2_db).parameters

    env = _build_active_s01_v4(tmp_path, monkeypatch)
    admin = env["admin"]
    admin_tok = env["admin_tok"]

    # 1. Mismatched G5Policy.legacy_lot_policy -> 503 PHASE2_POLICY_MISMATCH
    with pytest.raises(Phase2Error) as exc_pm:
        with get_phase2_db(policy_loader=lambda _c: G5Policy(legacy_lot_policy="REVERIFY", adult_child_exclusive=True, wood_pencil_exclusive=True)):
            pass
    assert exc_pm.value.status_code == 503 and exc_pm.value.code == "PHASE2_POLICY_MISMATCH"

    # 2. Reviewer reproduction: p2_meta.contract_version = 'WRONG' -> rejected everywhere!
    with sqlite3.connect(env["v4_path"]) as raw:
        raw.execute("UPDATE p2_meta SET contract_version = 'WRONG' WHERE id = 1")
        raw.commit()

    with pytest.raises(Phase2Error) as exc_cv:
        with get_phase2_db():
            pass
    assert exc_cv.value.status_code == 503 and exc_cv.value.code == "PHASE2_CONTRACT_MISMATCH"

    app = create_g6_phase2_test_app(phase2_policy_loader=P_GF_LOADER)
    with TestClient(app) as client:
        r503 = client.get(
            "/api/v3/phase2/admin/ai/usage",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r503.status_code == 503
        assert r503.json()["detail"]["code"] == "PHASE2_CONTRACT_MISMATCH"

    with open_phase2_readonly_inspection() as conn:
        rec = reconcile_phase2_database(conn, require_active=True)
        assert not rec.ok
        assert any("contract_version" in msg for msg in rec.issues)

    # Restore contract_version, break policy_status -> 503 PHASE2_POLICY_NOT_ACTIVE
    with sqlite3.connect(env["v4_path"]) as raw:
        raw.execute("UPDATE p2_meta SET contract_version = ? WHERE id = 1", (CONTRACT_VERSION,))
        raw.execute("UPDATE settings SET value_json = '\"DRAFT\"' WHERE key = 'policy_status'")
        raw.commit()
    with pytest.raises(Phase2Error) as exc_ps:
        with get_phase2_db():
            pass
    assert exc_ps.value.status_code == 503 and exc_ps.value.code == "PHASE2_POLICY_NOT_ACTIVE"

    # Restore policy_status, drop a required table -> controlled 503 PHASE2_SCHEMA_INCOMPLETE (never raw sqlite3 error)
    with sqlite3.connect(env["v4_path"]) as raw:
        raw.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")
        raw.execute("DROP TABLE p2_notices")
        raw.commit()
    with pytest.raises(Phase2Error) as exc_sc:
        with get_phase2_db():
            pass
    assert exc_sc.value.status_code == 503 and exc_sc.value.code == "PHASE2_SCHEMA_INCOMPLETE"


def test_g6_p0_03_report_reason_g5_parity_corrupt_count_attr_rules_and_fail_closed(tmp_path, monkeypatch):
    """G6-P0-03: Corrupt count snapshot, signed attribute bounds (19/20/21L), REVERIFY, and fail-closed missing config."""
    # 1. Exact reviewer reproduction: S-01 with corrupted count snapshot on Lot 1 (BACKPACK qty=1)
    env = _build_active_s01_v4(tmp_path, monkeypatch, corrupt_lot1_count=True)

    with get_phase2_db() as conn:
        cap = g5_capture(conn, P_GF)
        assert len(cap.snapshot.items) == 4
        assert sum(s.quantity for s in cap.snapshot.items) == 10
        assert any(e["lot_id"] == 1 and e["reason"] == "COUNT_SOURCE_MISMATCH" for e in cap.evidence["excluded"])

        rep = build_cohort_report(
            conn,
            from_utc="2026-11-30T09:00:00Z",
            to_utc="2026-11-30T10:00:00Z",
            policy=P_GF,
        )
        assert sum(r.available for r in rep.rows) == 10  # Exact parity with G5 capture (NOT 11!)
        rmap = {r.item_type_id: r for r in rep.rows}
        assert (rmap["BACKPACK"].approved, rmap["BACKPACK"].available, rmap["BACKPACK"].blocked_free) == (2, 1, 1)

        reasons = list_admin_reasons(conn, policy=P_GF)
        lot1_reason = next(x for x in reasons.items if x.entity_kind == "LOT" and x.entity_id == 1)
        assert lot1_reason.reason_code == "INSUFFICIENT_EVIDENCE"
        assert lot1_reason.evidence.available_supply == 0
        assert "COUNT_SOURCE_MISMATCH" in lot1_reason.evidence.missing_fields

        # Reconcile catches corrupt count snapshot!
        rec = reconcile_phase2_database(conn, require_active=True, upload_dir_override=env["upload_dir"])
        assert not rec.ok
        assert any("COUNT_SOURCE_MISMATCH" in msg for msg in rec.issues)

        # Missing policy/loader fails closed 503 PHASE2_POLICY_UNSIGNED (never silently assumes defaults)
        with pytest.raises(Phase2Error) as exc_up:
            build_cohort_report(conn, from_utc="2026-11-30T09:00:00Z", to_utc="2026-11-30T10:00:00Z")
        assert exc_up.value.status_code == 503 and exc_up.value.code == "PHASE2_POLICY_UNSIGNED"

        with pytest.raises(Phase2Error) as exc_ur:
            list_admin_reasons(conn)
        assert exc_ur.value.status_code == 503 and exc_ur.value.code == "PHASE2_POLICY_UNSIGNED"

    # 2. Signed attribute range boundary test (19L excluded, 20L & 21L eligible) -> exact parity with G5 capture!
    env2_dir = tmp_path / "cap_bounds"
    env2_dir.mkdir()
    env2 = _build_active_s01_v4(env2_dir, monkeypatch, corrupt_lot1_count=False)
    admin = env2["admin"]
    donor = env2["donor"]
    with get_phase2_db(write=True) as conn:
        # Add 3 SCHOOL backpacks with capacity_l = 19, 20, 21 on form #50
        conn.execute(
            "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
            "VALUES(50, ?, 'PENDING_REVIEW', 1, ?, ?)",
            (donor, T_INTAKE, T_INTAKE),
        )
        for offset, cap_l in enumerate([19, 20, 21], start=1):
            lid = 50 + offset
            attrs = {"size": "MEDIUM", "capacity_l": cap_l, "straps_intact": "YES", "zipper_works": "YES"}
            conn.execute(
                "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity, approved_quantity) "
                "VALUES(?, 50, ?, 'BACKPACK', 'SCHOOL', ?, 'GOOD', 1, 1)",
                (lid, offset, json.dumps(attrs)),
            )
            lrow = conn.execute("SELECT * FROM donation_lines WHERE id = ?", (lid,)).fetchone()
            conn.execute(
                "INSERT INTO p2_intake_counts("
                "donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json, "
                "revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key"
                ") VALUES(50, ?, 'BACKPACK', 'SCHOOL', ?, 1, 1, 1, ?, ?, ?, ?)",
                (lid, build_line_snapshot_json(lrow), admin, T_INTAKE, T_INTAKE, f"cap-cnt-{lid}"),
            )
        conn.execute(
            "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(50, 1, ?, 'ADMIN', 'APPROVED', 'ok', ?)",
            (admin, T_LOT),
        )
        conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = 50", (T_LOT,))
        for offset, cap_l in enumerate([19, 20, 21], start=1):
            lid = 50 + offset
            attrs = {"size": "MEDIUM", "capacity_l": cap_l, "straps_intact": "YES", "zipper_works": "YES"}
            conn.execute(
                "INSERT INTO inventory_lots(id, donation_line_id, item_type_id, subtype, attributes_json, condition, approved_quantity, created_at, updated_at) "
                "VALUES(?, ?, 'BACKPACK', 'SCHOOL', ?, 'GOOD', 1, ?, ?)",
                (lid, lid, json.dumps(attrs), T_LOT, T_LOT),
            )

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
    with get_phase2_db() as conn:
        cap2 = g5_capture(conn, cap_policy)
        admitted_bp = {s.lot_id for s in cap2.snapshot.items if s.item_type_id == "BACKPACK"}
        # Lot 1 (25L), Lot 2 (15L, no size), Lot 52 (MEDIUM 20L), Lot 53 (MEDIUM 21L) admitted; Lot 51 (MEDIUM 19L) excluded!
        assert admitted_bp == {1, 2, 52, 53}

        rep2 = build_cohort_report(
            conn,
            from_utc="2026-11-30T09:00:00Z",
            to_utc="2026-11-30T10:00:00Z",
            item_type_id="BACKPACK",
            policy=cap_policy,
        )
        bp_row = rep2.rows[0]
        assert (bp_row.approved, bp_row.available, bp_row.blocked_free) == (5, 4, 1)

    # 3. Corrupt min_expiry_days fails closed (never silently defaults to 0!)
    with sqlite3.connect(env2["v4_path"]) as raw:
        raw.execute("UPDATE settings SET value_json = '\"bad\"' WHERE key = 'min_expiry_days'")
        raw.commit()
    with pytest.raises(Phase2Error) as exc_exp:
        with get_phase2_db():
            pass
    assert exc_exp.value.status_code == 503 and exc_exp.value.code == "PHASE2_POLICY_NOT_ACTIVE"


def test_g6_p0_04_count_gate_forged_snapshot_future_timestamp_non_admin_and_replay(tmp_path, monkeypatch):
    """G6-P0-04: Forged line_snapshot_json, future recorded_at, non-ADMIN count actor, and request review role check."""
    v3_path = tmp_path / "p04_v3.db"
    v4_path = tmp_path / "p04_v4.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(v3_db, "DB_PATH", v3_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    v3_db.initialize()

    with _ORIG_V3_GET_DB(write=True) as conn:
        admin = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('adm4', 'Adm4', 'x', 'ADMIN')").lastrowid)
        admin_demoted = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('adm4_dem', 'Adm4 Dem', 'x', 'ADMIN')").lastrowid)
        donor = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('don4', 'Don4', 'x', 'DONOR')").lastrowid)
        rec = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('rec4', 'Rec4', 'x', 'RECIPIENT')").lastrowid)
        for k, v in [("policy_status", "ACTIVE"), ("g5_policy_version", POLICY_VERSION), ("min_expiry_days", 7)]:
            conn.execute(
                "INSERT INTO settings(key, value_json, updated_at) VALUES(?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (k, json.dumps(v), T_BASE),
            )

    prepare(v3_path, v4_path)
    monkeypatch.setattr(v3_db, "DB_PATH", v4_path)
    with sqlite3.connect(v4_path) as raw:
        raw.execute("UPDATE p2_meta SET state = 'ACTIVE', legacy_lot_policy = 'GRANDFATHER' WHERE id = 1")
        raw.commit()

    raw_png = _png_bytes()
    png_sha = hashlib.sha256(raw_png).hexdigest()

    def _seed_pending_form(
        conn,
        fid: int,
        snap_override: dict | None,
        recorded_at: str,
        checked_by: int,
        *,
        received_at: str = T_INTAKE,
    ):
        img_key = f"l{fid}.png"
        (upload_dir / img_key).write_bytes(raw_png)
        conn.execute(
            "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
            "VALUES(?, ?, 'PENDING_REVIEW', 1, ?, ?)",
            (fid, donor, T_INTAKE, T_INTAKE),
        )
        conn.execute(
            "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity) "
            "VALUES(?, ?, 1, 'NOTEBOOK', 'GRID', '{\"pages\":100,\"blank_pages\":100}', 'GOOD', 5)",
            (fid, fid),
        )
        conn.execute(
            "INSERT INTO donation_images(donation_line_id, revision, storage_key, mime_type, byte_size, sha256, created_at) "
            "VALUES(?, 1, ?, 'image/png', ?, ?, ?)",
            (fid, img_key, len(raw_png), png_sha, T_INTAKE),
        )
        conn.execute(
            "INSERT INTO ai_assessments(donation_id, revision, status, provider, model, result_json, created_at) "
            "VALUES(?, 1, 'PASS', 'offline', 'synthetic', '{\"status\":\"PASS\",\"summary\":\"OK\",\"flags\":[]}', ?)",
            (fid, T_INTAKE),
        )
        lrow = conn.execute("SELECT * FROM donation_lines WHERE id = ?", (fid,)).fetchone()
        snap_str = json.dumps(snap_override) if snap_override is not None else build_line_snapshot_json(lrow)
        conn.execute(
            "INSERT INTO p2_intake_counts("
            "donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json, "
            "revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key"
            ") VALUES(?, ?, 'NOTEBOOK', 'GRID', ?, 1, 5, 5, ?, ?, ?, ?)",
            (fid, fid, snap_str, checked_by, received_at, recorded_at, f"cnt-p04-{fid}"),
        )

    forged_snap = {
        "id": 10,
        "line_order": 1,
        "item_type_id": "NOTEBOOK",
        "subtype": "GRID",
        "quantity": 5,
        "condition": "GOOD",
        "attributes": {"pages": 200, "blank_pages": 100},
        "expiry_date": None,
    }
    forged_cond_snap = {
        "id": 12,
        "line_order": 1,
        "item_type_id": "NOTEBOOK",
        "subtype": "GRID",
        "quantity": 5,
        "condition": "USABLE",
        "attributes": {"pages": 100, "blank_pages": 100},
        "expiry_date": None,
    }
    with get_phase2_db(write=True) as conn:
        # Form 10: forged attributes in line_snapshot_json (despite declared_quantity == 5)
        _seed_pending_form(conn, 10, forged_snap, T_INTAKE, admin)
        # Form 11: future recorded_at (10:00Z > approval clock 09:30Z)
        _seed_pending_form(conn, 11, None, "2026-11-30T10:00:00Z", admin)
        # Form 12: forged condition in line_snapshot_json (USABLE vs GOOD)
        _seed_pending_form(conn, 12, forged_cond_snap, T_INTAKE, admin)
        # Form 13: clean valid count
        _seed_pending_form(conn, 13, None, T_INTAKE, admin)

    # Inverted received_at > recorded_at and non-Z timestamps are blocked at DB CHECK constraint boundary
    with pytest.raises(sqlite3.IntegrityError):
        with get_phase2_db(write=True) as conn:
            _seed_pending_form(conn, 15, None, "2026-11-30T09:10:00Z", admin, received_at="2026-11-30T09:15:00Z")
    with pytest.raises(sqlite3.IntegrityError):
        with get_phase2_db(write=True) as conn:
            _seed_pending_form(conn, 16, None, "2026-11-30T09:10:00+00:00", admin)

    # Non-ADMIN checked_by is rejected immediately at DB trigger boundary (P2_ADMIN_REQUIRED)
    with pytest.raises(sqlite3.IntegrityError, match="P2_ADMIN_REQUIRED"):
        with get_phase2_db(write=True) as conn:
            _seed_pending_form(conn, 14, None, T_INTAKE, donor)

    review_svc = ReviewService(
        inventory_service=g3_inventory,
        request_service=g4_req_mod.request_service,
        strict_ports=True,
        upload_dir=upload_dir,
        db_factory=get_phase2_db,
        clock=lambda: datetime(2026, 11, 30, 9, 30, 0, tzinfo=timezone.utc),
    )

    def _lot(fid: int) -> LotIn:
        return LotIn(
            donation_line_id=fid,
            item_type_id="NOTEBOOK",
            subtype="GRID",
            attributes={"pages": 100, "blank_pages": 100},
            condition="GOOD",
            expiry_date=None,
            quantity=5,
        )

    # 1. Forged snapshot JSON -> 409 COUNT_SOURCE_MISMATCH, 0 lots
    with pytest.raises(ReviewError) as exc_forge:
        review_svc.review_donation(10, DonationReviewIn(revision=1, decision="APPROVED", reason="ok", lots=[_lot(10)]), admin_id=admin)
    assert exc_forge.value.status_code == 409 and exc_forge.value.code == "COUNT_SOURCE_MISMATCH"

    # 2. Future recorded_at -> 422 COUNT_TIME_MISMATCH, 0 lots
    with pytest.raises(ReviewError) as exc_fut:
        review_svc.review_donation(11, DonationReviewIn(revision=1, decision="APPROVED", reason="ok", lots=[_lot(11)]), admin_id=admin)
    assert exc_fut.value.status_code == 422 and exc_fut.value.code == "COUNT_TIME_MISMATCH"

    # 3. Forged condition in line_snapshot_json -> 409 COUNT_SOURCE_MISMATCH, 0 lots
    with pytest.raises(ReviewError) as exc_cond:
        review_svc.review_donation(12, DonationReviewIn(revision=1, decision="APPROVED", reason="ok", lots=[_lot(12)]), admin_id=admin)
    assert exc_cond.value.status_code == 409 and exc_cond.value.code == "COUNT_SOURCE_MISMATCH"

    with get_phase2_db() as conn:
        assert conn.execute("SELECT count(*) FROM inventory_lots").fetchone()[0] == 0

    # 4. Clean count on form 13 -> approves cleanly, and same-revision replay fails 409 DONATION_NOT_REVIEWABLE
    approved = review_svc.review_donation(13, DonationReviewIn(revision=1, decision="APPROVED", reason="ok", lots=[_lot(13)]), admin_id=admin)
    assert approved.status == "APPROVED"
    with pytest.raises(ReviewError) as exc_rep:
        review_svc.review_donation(13, DonationReviewIn(revision=1, decision="APPROVED", reason="replay", lots=[_lot(13)]), admin_id=admin)
    assert exc_rep.value.status_code == 409 and exc_rep.value.code == "DONATION_NOT_REVIEWABLE"

    # 5. Request review enforces active ADMIN actor -> 403 ROLE_NOT_PERMITTED
    with pytest.raises(ReviewError) as exc_req_role:
        review_svc.review_request(999, ReviewIn(revision=1, decision="REJECTED", reason="no"), admin_id=rec)
    assert exc_req_role.value.status_code == 403 and exc_req_role.value.code == "ROLE_NOT_PERMITTED"


def test_g6_p0_05_notice_cutover_without_explicit_types_fails_closed_no_extras(tmp_path, monkeypatch):
    """G6-P0-05: Cutover setting alone without explicit p2_notice_enabled_types projects ZERO notices."""
    env = _build_active_s01_v4(tmp_path, monkeypatch)
    donor_tok = env["donor_tok"]

    # Exact reviewer reproduction: ONLY set p2_notice_cutoff_utc, leave p2_notice_enabled_types ABSENT!
    with get_phase2_db(write=True) as conn:
        conn.execute(
            "INSERT INTO settings(key, value_json, updated_at) VALUES(?, ?, ?)",
            (NOTICE_CUTOFF_SETTING_KEY, json.dumps("2026-11-30T09:00:00Z"), T_LOT),
        )
        assert project_notices(conn) == 0
        assert conn.execute("SELECT count(*) FROM p2_notices").fetchone()[0] == 0

    app = create_g6_phase2_test_app(phase2_policy_loader=P_GF_LOADER)
    with TestClient(app) as client:
        resp = client.get(
            "/api/v3/phase2/notices",
            headers={"Authorization": f"Bearer {donor_tok}"},
        )
        assert resp.status_code == 200
        assert resp.json()["items"] == [] and resp.json()["unread_count"] == 0

    # Now configure ONLY REPORT_S01_NOTICE_TYPES -> emits ONLY the 5 INTAKE_COUNTED notices (0 review/allocation extras!)
    with get_phase2_db(write=True) as conn:
        configure_notice_cutover(conn, cutoff_utc="2026-11-30T09:00:00Z", enabled_types=REPORT_S01_NOTICE_TYPES)
        inserted = project_notices(conn)
        assert inserted == 5
        types_present = {r[0] for r in conn.execute("SELECT DISTINCT type FROM p2_notices").fetchall()}
        assert types_present == {"INTAKE_COUNTED"}
        # Idempotent replay
        assert project_notices(conn) == 0


def test_g6_p1_non_phase2_validation_handler_and_real_g4_g5_g6_service_chain(tmp_path, monkeypatch):
    """P1: Non-Phase2 RequestValidationError with ValueError ctx + default search exclusion + real G4+G5+G6 S-01 chain."""
    # 1. Non-Phase2 route with non-JSON-serializable ValueError in Pydantic validator ctx does NOT crash
    app_val = FastAPI()
    install_phase2_exception_handlers(app_val)

    class _ItemIn(BaseModel):
        qty: int

        @field_validator("qty")
        @classmethod
        def _positive(cls, v: int) -> int:
            if v <= 0:
                raise ValueError("qty must be > 0")
            return v

    @app_val.post("/api/v3/non-phase2-probe")
    def _probe(body: _ItemIn):
        return {"ok": body.qty}

    with TestClient(app_val) as client:
        r422 = client.post("/api/v3/non-phase2-probe", json={"qty": -1})
        assert r422.status_code == 422
        assert isinstance(r422.json()["detail"], list)

    # 2. Default isolated G6 app keeps co-owned search off (G3 owns search) & guards positive notice_id
    default_app = create_g6_phase2_test_app(phase2_policy_loader=P_GF_LOADER)
    assert "/api/v3/phase2/admin/donations/search" not in {r.path for r in default_app.routes}

    # 3. Full service-level G4 + G3 + G5 + G6 chain on S-01 (strict_ports=True, real RequestService & InventoryService)
    v3_path = tmp_path / "chain_v3.db"
    v4_path = tmp_path / "chain_v4.db"
    upload_dir = tmp_path / "chain_uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(v3_db, "DB_PATH", v3_path)
    monkeypatch.setattr(v3_db, "get_db", _ORIG_V3_GET_DB)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    v3_db.initialize()

    with _ORIG_V3_GET_DB(write=True) as conn:
        admin = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('adm_c', 'Adm C', 'x', 'ADMIN')").lastrowid)
        donor = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('don_c', 'Don C', 'x', 'DONOR')").lastrowid)
        r1 = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('r1_c', 'R1', 'x', 'RECIPIENT')").lastrowid)
        r2 = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('r2_c', 'R2', 'x', 'RECIPIENT')").lastrowid)
        r3 = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('r3_c', 'R3', 'x', 'RECIPIENT')").lastrowid)
        for k, v in [
            ("policy_status", "ACTIVE"),
            ("g5_policy_version", POLICY_VERSION),
            ("min_expiry_days", 7),
        ]:
            conn.execute(
                "INSERT INTO settings(key, value_json, updated_at) VALUES(?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (k, json.dumps(v), T_BASE),
            )

    prepare(v3_path, v4_path)
    monkeypatch.setattr(v3_db, "DB_PATH", v4_path)
    monkeypatch.setattr(v3_db, "get_db", get_phase2_db)
    with sqlite3.connect(v4_path) as raw:
        raw.execute("UPDATE p2_meta SET state = 'ACTIVE', legacy_lot_policy = 'GRANDFATHER' WHERE id = 1")
        raw.commit()

    fixture = Snapshot.model_validate_json(
        (ROOT / "fixtures" / "v3_c_multitype_regression.json").read_text(encoding="utf-8")
    )
    raw_png = _png_bytes()
    png_sha = hashlib.sha256(raw_png).hexdigest()

    # Seed Donor form + counts, then approve through real ReviewService + G3 InventoryService
    with get_phase2_db(write=True) as conn:
        configure_notice_cutover(conn, cutoff_utc="2026-11-30T09:00:00Z", enabled_types=REPORT_S01_NOTICE_TYPES)
        conn.execute(
            "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
            "VALUES(1, ?, 'PENDING_REVIEW', 1, ?, ?)",
            (donor, T_INTAKE, T_INTAKE),
        )
        for idx, item in enumerate(fixture.items, start=1):
            conn.execute(
                "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, expiry_date, quantity) "
                "VALUES(?, 1, ?, ?, ?, ?, ?, ?, ?)",
                (idx, idx, item.item_type_id, item.subtype, json.dumps(item.attributes), item.condition, item.expiry_date, item.quantity),
            )
            key = f"chain_{idx}.png"
            (upload_dir / key).write_bytes(raw_png)
            conn.execute(
                "INSERT INTO donation_images(donation_line_id, revision, storage_key, mime_type, byte_size, sha256, created_at) "
                "VALUES(?, 1, ?, 'image/png', ?, ?, ?)",
                (idx, key, len(raw_png), png_sha, T_INTAKE),
            )
            lrow = conn.execute("SELECT * FROM donation_lines WHERE id = ?", (idx,)).fetchone()
            conn.execute(
                "INSERT INTO p2_intake_counts("
                "donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json, "
                "revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key"
                ") VALUES(1, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)",
                (idx, item.item_type_id, item.subtype, build_line_snapshot_json(lrow), item.quantity, item.quantity, admin, T_INTAKE, T_INTAKE, f"ch-cnt-{idx}"),
            )
        conn.execute(
            "INSERT INTO ai_assessments(donation_id, revision, status, provider, model, result_json, created_at) "
            "VALUES(1, 1, 'PASS', 'offline', 'synthetic', '{\"status\":\"PASS\",\"summary\":\"OK\",\"flags\":[]}', ?)",
            (T_INTAKE,),
        )

    review_svc = ReviewService(
        inventory_service=g3_inventory,
        request_service=g4_req_mod.request_service,
        strict_ports=True,
        upload_dir=upload_dir,
        db_factory=get_phase2_db,
        clock=lambda: datetime(2026, 11, 30, 9, 30, 0, tzinfo=timezone.utc),
    )
    review_svc.review_donation(
        1,
        DonationReviewIn(
            revision=1,
            decision="APPROVED",
            reason="Real G3/G6 approval",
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

    # Create and submit all 3 Recipient requests through REAL G4 request_service (offline stub AI)
    class _PassAI:
        def assess_request(self, form):
            return Assessment(status="PASS", summary="Offline deterministic PASS", flags=[])

    with get_phase2_db(write=True) as conn:
        for uid, req_lines in [
            (
                r1,
                [
                    RequestLineIn(item_type_id="BACKPACK", requirements={}, min_condition="USABLE", quantity=1),
                    RequestLineIn(item_type_id="NOTEBOOK", requirements={"blank_pages": 50}, min_condition="USABLE", quantity=4),
                ],
            ),
            (
                r2,
                [
                    RequestLineIn(item_type_id="BACKPACK", requirements={"capacity_l": 20}, min_condition="USABLE", quantity=1),
                    RequestLineIn(item_type_id="NOTEBOOK", requirements={"blank_pages": 50}, min_condition="USABLE", quantity=4),
                ],
            ),
            (
                r3,
                [
                    RequestLineIn(item_type_id="INSTANT_NOODLES", requirements={"net_g": "75"}, min_condition="USABLE", quantity=3),
                    RequestLineIn(item_type_id="JACKET", requirements={"size": "M"}, min_condition="USABLE", quantity=1),
                ],
            ),
        ]:
            draft = g4_req_mod.create_request(
                conn,
                uid,
                RequestIn(purpose="Hỗ trợ học tập và sinh hoạt", lines=req_lines),
            )
            pending = g4_req_mod.prepare_submit(conn, uid, draft.id)
            assessment, prov, mdl = g4_req_mod.run_ai_outside_lock(pending, _PassAI())
            sub = g4_req_mod.finalize_ai_assessment(
                conn,
                pending.id,
                pending.revision,
                assessment,
                provider=prov,
                model=mdl,
            )
            assert sub.status == "APPROVED"

        assert int(conn.execute("SELECT sum(held) FROM v_token_held").fetchone()[0]) == 28
        max_approved_raw = conn.execute("SELECT max(approved_at) FROM request_forms").fetchone()[0]

    # G4 _next_attempt_timestamp may advance approved_at by +1us on the same Windows clock tick;
    # wait until wall UTC advances past max(approved_at) before live G5 snapshot_from_connection.
    max_approved_dt = datetime.fromisoformat(str(max_approved_raw).replace("Z", "+00:00"))
    while datetime.now(timezone.utc) <= max_approved_dt:
        time.sleep(0.002)

    # Run REAL G5 producer + REAL G6 ResultService (strict_ports=True) + full handover
    run_b = g5_alloc.create_run(RunIn(algorithm="B"), actor_id=admin, phase2_policy_loader=P_GF_LOADER)
    assert len(run_b.proposal.lines) == 6 and sum(x.quantity for x in run_b.proposal.lines) == 10

    result_svc = ResultService(
        request_service=g4_req_mod.request_service,
        strict_ports=True,
        db_factory=get_phase2_db,
        phase2_policy_loader=P_GF_LOADER,
    )
    decided = result_svc.decide_run(run_b.id, DecisionIn(decision="APPROVED", reason="Real chain B"), admin_id=admin)
    assert decided.status == "APPROVED"

    with get_phase2_db() as conn:
        comms = conn.execute(
            "SELECT c.id, c.quantity, rf.recipient_id "
            "FROM v_commitment_quantities c "
            "JOIN request_lines rl ON rl.id = c.request_line_id "
            "JOIN request_forms rf ON rf.id = rl.request_id "
            "ORDER BY c.id"
        ).fetchall()
    assert len(comms) == 6
    for row in comms:
        cid, qty, ruid = int(row["id"]), int(row["quantity"]), int(row["recipient_id"])
        result_svc.mark_ready(cid, HandoverIn(event_key=f"ch-rdy-{cid}", quantity=qty, reason="ok"), donor_id=donor)
        result_svc.mark_received(cid, HandoverIn(event_key=f"ch-rec-{cid}", quantity=qty, reason="ok"), recipient_id=ruid)

    with get_phase2_db(write=True) as conn:
        assert project_notices(conn) == 23
        held_after = int(conn.execute("SELECT sum(held) FROM v_token_held").fetchone()[0])
        consumed_after = int(conn.execute("SELECT sum(amount) FROM token_events WHERE kind = 'CONSUME'").fetchone()[0])
        assert (consumed_after, held_after) == (24, 4)
        rec = reconcile_phase2_database(conn, require_active=True, g5_policy=P_GF, upload_dir_override=upload_dir)
        assert rec.ok, rec.issues
