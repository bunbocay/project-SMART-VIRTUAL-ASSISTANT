"""G3-06 isolated end-to-end Phase 2 integration tests on a migrated V4 DB.

Covers:
1. Nonempty V3 -> V4 migration via scripts.phase2_prepare_db.prepare (preserving
   historical rows/values and recording p2_legacy_lots without fake counts).
2. Fail-closed invariants: Phase 1 initialize() refuses V4, and mounted Phase 2
   routers + G5 producer refuse PREPARED V4 databases.
3. Mounted G3 + G6 Phase 2 isolated app with real bearer session auth (no main.py
   modification): search -> intake read -> count (10 -> 8) + replay/conflict ->
   Admin approval -> G5 snapshot/allocation (GRANDFATHER + counted stock) ->
   G6 verify_persisted_candidate + ResultService approve -> handover ->
   lot breakdown & reconcile_phase2_database.
4. Legacy lot policy REVERIFY vs GRANDFATHER behavior on migrated legacy stock.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import functools
import hashlib
import io
import json
from pathlib import Path
import secrets
import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.v3 import allocation_service as alloc_svc
from app.v3 import database as v3_db
from app.v3 import donation_media as media
from app.v3 import donation_service as dsvc
from app.v3 import inventory_service as g3_inventory
from app.v3.auth import token_hash
from app.v3.compatibility import POLICY_VERSION, build_candidate_graph, seed_context
from app.v3.contracts import (
    Assessment,
    DecisionIn,
    DonationIn,
    DonationLineIn,
    DonationReviewIn,
    HandoverIn,
    LotIn,
    RunIn,
    Snapshot,
)
from app.v3.phase2 import CONTRACT_VERSION
from app.v3.phase2.db_phase2 import get_phase2_db
from _g3_seed import test_loader as fixture_loader
from app.v3.request_service import G4RequestService
from app.v3.phase2.g3_intake_router import build_g3_intake_router
from app.v3.phase2.g3_inventory_breakdown import load_lot_breakdowns
from app.v3.phase2.g5 import G5Policy, capture, verify_persisted_candidate
from app.v3.phase2.g6_router import build_g6_phase2_router, install_phase2_exception_handlers
from app.v3.phase2.reconcile_phase2 import reconcile_phase2_database
from app.v3.request_service import request_service as g4_request_service
from app.v3.result_service import ResultService
from app.v3.review_service import ReviewError, ReviewService
from scripts.phase2_prepare_db import prepare

T0 = "2026-12-01T08:00:00Z"
T1 = "2026-12-02T05:00:00Z"
TEST_POLICY = G5Policy(
    legacy_lot_policy="GRANDFATHER",
    adult_child_exclusive=True,
    wood_pencil_exclusive=True,
    capacity_ranges=None,
)


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (10, 10), color=(20, 100, 180)).save(buf, format="PNG")
    return buf.getvalue()


def _notebook_line(qty: int) -> DonationLineIn:
    return DonationLineIn(
        item_type_id="NOTEBOOK",
        subtype="GRID",
        attributes={"pages": 100, "blank_pages": 100},
        quantity=qty,
        condition="GOOD",
        expiry_date=None,
    )


def _notebook_lot(line_id: int, qty: int) -> LotIn:
    return LotIn(
        donation_line_id=line_id,
        item_type_id="NOTEBOOK",
        subtype="GRID",
        attributes={"pages": 100, "blank_pages": 100},
        condition="GOOD",
        expiry_date=None,
        quantity=qty,
    )


def _build_isolated_phase2_app(v4_path: Path) -> FastAPI:
    """Mount G3 + G6 Phase 2 routers on an isolated test app without editing main.py."""
    app = FastAPI(title="F6U G3+G6 Phase 2 Integration Test App", version=CONTRACT_VERSION)
    install_phase2_exception_handlers(app)
    app.include_router(
        build_g3_intake_router(
            db_factory=functools.partial(get_phase2_db, db_path=v4_path, policy_loader=fixture_loader),
            include_search=True,
        )
    )
    app.include_router(build_g6_phase2_router(include_coowned_search=False,phase2_policy_loader=fixture_loader))
    return app


def _make_v4_get_db(v4_path: Path):
    @contextmanager
    def _get_db(*, write: bool = False):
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

    return _get_db


@pytest.fixture()
def migrated_env(tmp_path: Path, monkeypatch):
    v3_path = tmp_path / "phase1_v3.db"
    v4_path = tmp_path / "phase2_v4.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(v3_db, "DB_PATH", v3_path)
    monkeypatch.setattr(media, "UPLOAD_DIR", upload_dir)
    v3_db.initialize()

    admin_tok = "adm-" + secrets.token_hex(8)
    donor_tok = "dnr-" + secrets.token_hex(8)
    rec_tok = "rec-" + secrets.token_hex(8)

    with v3_db.get_db(write=True) as conn:
        admin_id = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('admin_int', 'Quản trị tích hợp', 'x', 'ADMIN')"
            ).lastrowid
        )
        donor_id = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('donor_int', 'Nguyễn Thị Hoa', 'x', 'DONOR')"
            ).lastrowid
        )
        rec_id = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('rec_int', 'Trần Văn Nam', 'x', 'RECIPIENT')"
            ).lastrowid
        )
        for uid, tok in [(admin_id, admin_tok), (donor_id, donor_tok), (rec_id, rec_tok)]:
            conn.execute(
                "INSERT INTO sessions(token_hash, user_id, expires_at) VALUES(?, ?, '2099-01-01T00:00:00Z')",
                (token_hash(tok), uid),
            )
        conn.execute(
            "INSERT INTO settings(key, value_json, updated_at) VALUES('policy_status', '\"ACTIVE\"', ?) "
            "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
            (T0,),
        )
        conn.execute(
            "INSERT INTO settings(key, value_json, updated_at) VALUES('g5_policy_version', ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
            (json.dumps(POLICY_VERSION), T0),
        )
        conn.execute(
            "INSERT INTO settings(key, value_json, updated_at) VALUES('min_expiry_days', '7', ?) "
            "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
            (T0,),
        )

        # 1. Legacy Phase 1 approved donation + lot (5 notebooks) before migration
        legacy_form_id = dsvc.create_draft(conn, donor_id, DonationIn(lines=[_notebook_line(5)]))
        legacy_line_id = dsvc.to_out(conn, dsvc.load_form(conn, legacy_form_id)).lines[0].id
        png = _png_bytes()
        l_key, l_sha = media.store(png, "image/png")
        dsvc.add_image(conn, donor_id, legacy_form_id, legacy_line_id, "image/png", len(png), l_sha, l_key, expected_revision=1)
        rev_l, _, _, att_l = dsvc.begin_submit(conn, donor_id, legacy_form_id)
        dsvc.finish_submit(
            conn,
            donor_id,
            legacy_form_id,
            rev_l,
            Assessment(status="PASS", summary="Hợp lệ", flags=[]),
            "offline",
            "synthetic",
            att_l,
        )
        conn.execute(
            "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'Legacy Phase 1', ?)",
            (legacy_form_id, admin_id, T0),
        )
        conn.execute("UPDATE donation_lines SET approved_quantity = 5 WHERE id = ?", (legacy_line_id,))
        conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?", (T0, legacy_form_id))
        legacy_lot_id = g3_inventory.create_approved_lots(
            conn,
            legacy_form_id,
            DonationReviewIn(revision=1, decision="APPROVED", reason="Legacy", lots=[_notebook_lot(legacy_line_id, 5)]),
        )[0]

        # 2. Pending Phase 1 donation (10 notebooks) awaiting Phase 2 count & approval
        pending_form_id = dsvc.create_draft(conn, donor_id, DonationIn(lines=[_notebook_line(10)]))
        pending_line_id = dsvc.to_out(conn, dsvc.load_form(conn, pending_form_id)).lines[0].id
        p_key, p_sha = media.store(png, "image/png")
        dsvc.add_image(conn, donor_id, pending_form_id, pending_line_id, "image/png", len(png), p_sha, p_key, expected_revision=1)
        rev_p, _, _, att_p = dsvc.begin_submit(conn, donor_id, pending_form_id)
        dsvc.finish_submit(
            conn,
            donor_id,
            pending_form_id,
            rev_p,
            Assessment(status="PASS", summary="Hợp lệ", flags=[]),
            "offline",
            "synthetic",
            att_p,
        )

        # 3. Approved Recipient demand (10 notebooks)
        req_id = int(
            conn.execute(
                "INSERT INTO request_forms(recipient_id, purpose, status, revision, created_at, updated_at) "
                "VALUES(?, 'Cấp phát vở học sinh', 'NEEDS_REVIEW', 1, ?, ?)",
                (rec_id, T0, T0),
            ).lastrowid
        )
        req_line_id = int(
            conn.execute(
                "INSERT INTO request_lines(request_id, line_order, item_type_id, subtype, requirements_json, "
                "min_condition, quantity, approved_quantity, token_cost) "
                "VALUES(?, 1, 'NOTEBOOK', 'GRID', '{}', 'GOOD', 10, 10, 1)",
                (req_id,),
            ).lastrowid
        )
        conn.execute(
            "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'Đủ điều kiện', ?)",
            (req_id, admin_id, T0),
        )
        conn.execute("UPDATE request_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?", (T0, req_id))
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
            "VALUES(?, 'HOLD', 10, 'hold:req1', '2026-12', ?)",
            (req_line_id, T0),
        )

    v3_before = v3_path.read_bytes()
    prep = prepare(v3_path, v4_path)
    assert v3_path.read_bytes() == v3_before
    assert prep["state"] == "PREPARED"
    assert prep["legacy_lots"] == 1

    # Point V3 DB_PATH and allocation_service DB helper to the migrated V4 path
    monkeypatch.setattr(v3_db, "DB_PATH", v4_path)
    monkeypatch.setattr(alloc_svc.db, "get_db", _make_v4_get_db(v4_path))

    return {
        "v3_path": v3_path,
        "v4_path": v4_path,
        "upload_dir": upload_dir,
        "admin_id": admin_id,
        "donor_id": donor_id,
        "rec_id": rec_id,
        "admin_headers": {"Authorization": f"Bearer {admin_tok}"},
        "donor_headers": {"Authorization": f"Bearer {donor_tok}"},
        "rec_headers": {"Authorization": f"Bearer {rec_tok}"},
        "legacy_lot_id": legacy_lot_id,
        "pending_form_id": pending_form_id,
        "pending_line_id": pending_line_id,
        "req_line_id": req_line_id,
    }


def test_prepared_v4_refused_by_v3_init_http_and_g5_producer(migrated_env):
    v4_path: Path = migrated_env["v4_path"]

    # 1. Phase 1 V3 initializer refuses to touch V4 PREPARED DB
    with pytest.raises(RuntimeError, match="Refusing"):
        v3_db.initialize()

    # 2. Prepared DB has exact legacy lot provenance and zero fake intake counts
    with sqlite3.connect(v4_path) as raw:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 4
        assert raw.execute("SELECT lot_id FROM p2_legacy_lots").fetchall() == [(migrated_env["legacy_lot_id"],)]
        assert raw.execute("SELECT count(*) FROM p2_intake_counts").fetchone()[0] == 0

    # 3. Mounted Phase 2 HTTP routes fail closed (503 PHASE2_NOT_ACTIVE) on PREPARED DB
    app = _build_isolated_phase2_app(v4_path)
    with TestClient(app) as client:
        for method, path in [
            ("GET", "/api/v3/phase2/admin/donations/search"),
            ("GET", f"/api/v3/phase2/admin/donations/{migrated_env['pending_form_id']}/intake"),
            ("GET", f"/api/v3/phase2/donations/{migrated_env['pending_form_id']}/intake"),
            ("GET", "/api/v3/phase2/notices"),
        ]:
            resp = client.request(method, path, headers=migrated_env["admin_headers"])
            assert resp.status_code == 503
            assert resp.json()["detail"]["code"] == "PHASE2_NOT_ACTIVE"

    # 4. G5 Phase 2 producer refuses PREPARED DB even when a policy loader is supplied
    with pytest.raises(alloc_svc.PolicyNotActive):
        alloc_svc.create_run(
            RunIn(algorithm="B"),
            actor_id=migrated_env["admin_id"],
            phase2_policy_loader=lambda _c: TEST_POLICY,
        )


def test_full_v4_migration_count_approve_allocate_handover_reconcile_chain(migrated_env):
    v4_path: Path = migrated_env["v4_path"]
    upload_dir: Path = migrated_env["upload_dir"]
    admin_id: int = migrated_env["admin_id"]
    pending_form_id: int = migrated_env["pending_form_id"]
    pending_line_id: int = migrated_env["pending_line_id"]
    legacy_lot_id: int = migrated_env["legacy_lot_id"]
    req_line_id: int = migrated_env["req_line_id"]

    # Explicit test-only activation (integrator does this after RC1 sign-off in real deployment)
    with sqlite3.connect(v4_path) as raw:
        raw.execute("UPDATE p2_meta SET state = 'ACTIVE', legacy_lot_policy = 'GRANDFATHER' WHERE id = 1")
        raw.commit()

    db_factory = functools.partial(get_phase2_db, db_path=v4_path, policy_loader=fixture_loader)
    review_svc = ReviewService(
        inventory_service=g3_inventory,
        phase2_policy_loader=fixture_loader,
        request_service=G4RequestService(phase2_policy_loader=fixture_loader),
        upload_dir=upload_dir,
        db_factory=db_factory,
        clock=lambda: datetime.now(timezone.utc),
    )
    result_svc = ResultService(
        request_service=G4RequestService(phase2_policy_loader=fixture_loader),
        phase2_policy_loader=fixture_loader,
        strict_ports=True,
        db_factory=db_factory,
        clock=lambda: datetime.now(timezone.utc),
    )

    app = _build_isolated_phase2_app(v4_path)
    with TestClient(app) as client:
        # 1. Admin searches pending donation over HTTP using real session token
        search_resp = client.get(
            "/api/v3/phase2/admin/donations/search",
            params={"q": "Hoa", "status": "PENDING_REVIEW"},
            headers=migrated_env["admin_headers"],
        )
        assert search_resp.status_code == 200
        assert search_resp.json()["total"] == 1
        assert search_resp.json()["items"][0]["donation_id"] == pending_form_id

        # 2. Before count: owner sees null counted_quantity, approval fails 409, G5 admits only legacy lot (5)
        owner_before = client.get(
            f"/api/v3/phase2/donations/{pending_form_id}/intake",
            headers=migrated_env["donor_headers"],
        )
        assert owner_before.status_code == 200
        assert owner_before.json()["lines"][0]["counted_quantity"] is None

        with pytest.raises(ReviewError) as pre_exc:
            review_svc.review_donation(
                pending_form_id,
                DonationReviewIn(revision=1, decision="APPROVED", reason="ok", lots=[_notebook_lot(pending_line_id, 8)]),
                admin_id=admin_id,
            )
        assert pre_exc.value.code == "COUNT_REQUIRED"

        snap_before = alloc_svc.read_allocation_snapshot(phase2_policy_loader=lambda _c: TEST_POLICY)
        assert [(x.lot_id, x.quantity) for x in snap_before.items] == [(legacy_lot_id, 5)]

        # 3. Admin records count 10 -> 8 over HTTP; verify exact replay & conflict
        count_body = {
            "event_key": f"int-cnt-{pending_form_id}-r1",
            "revision": 1,
            "counted_quantity": 8,
            "received_at": "2026-12-03T05:00:00Z",
            "note": "Kiểm đếm thực tế tại kho: 8 quyển",
        }
        cnt_resp = client.post(
            f"/api/v3/phase2/admin/donations/{pending_form_id}/lines/{pending_line_id}/count",
            json=count_body,
            headers=migrated_env["admin_headers"],
        )
        assert cnt_resp.status_code == 200
        assert cnt_resp.json()["counted_quantity"] == 8

        replay_resp = client.post(
            f"/api/v3/phase2/admin/donations/{pending_form_id}/lines/{pending_line_id}/count",
            json=count_body,
            headers=migrated_env["admin_headers"],
        )
        assert replay_resp.status_code == 200
        assert replay_resp.json()["id"] == cnt_resp.json()["id"]

        conflict_resp = client.post(
            f"/api/v3/phase2/admin/donations/{pending_form_id}/lines/{pending_line_id}/count",
            json={**count_body, "counted_quantity": 7},
            headers=migrated_env["admin_headers"],
        )
        assert conflict_resp.status_code == 409
        assert conflict_resp.json()["detail"]["code"] == "EVENT_KEY_CONFLICT"

        # Zero new stock before Admin approval
        snap_counted = alloc_svc.read_allocation_snapshot(phase2_policy_loader=lambda _c: TEST_POLICY)
        assert [(x.lot_id, x.quantity) for x in snap_counted.items] == [(legacy_lot_id, 5)]

        # 4. Over-approval 9 > 8 fails; approving 8 (split 5 + 3) succeeds atomically
        with pytest.raises(ReviewError) as over_exc:
            review_svc.review_donation(
                pending_form_id,
                DonationReviewIn(revision=1, decision="APPROVED", reason="over", lots=[_notebook_lot(pending_line_id, 9)]),
                admin_id=admin_id,
            )
        assert over_exc.value.code == "APPROVAL_EXCEEDS_COUNT"

        approved_form = review_svc.review_donation(
            pending_form_id,
            DonationReviewIn(
                revision=1,
                decision="APPROVED",
                reason="Duyệt 8 quyển theo kiểm đếm",
                lots=[_notebook_lot(pending_line_id, 5), _notebook_lot(pending_line_id, 3)],
            ),
            admin_id=admin_id,
        )
        assert approved_form.status == "APPROVED"

        owner_after = client.get(
            f"/api/v3/phase2/donations/{pending_form_id}/intake",
            headers=migrated_env["donor_headers"],
        )
        assert owner_after.status_code == 200
        line_out = owner_after.json()["lines"][0]
        assert (line_out["declared_quantity"], line_out["counted_quantity"], line_out["approved_quantity"]) == (10, 8, 8)
        assert "Kiểm đếm thực tế" not in json.dumps(owner_after.json(), ensure_ascii=False)

    # 5. G5 Phase 2 allocation sees legacy lot (5) + 2 newly counted lots (5 + 3) = 13 units
    snap_after = alloc_svc.read_allocation_snapshot(phase2_policy_loader=lambda _c: TEST_POLICY)
    assert sum(x.quantity for x in snap_after.items) == 13
    assert len(snap_after.items) == 3

    run = alloc_svc.create_run(
        RunIn(algorithm="B"),
        actor_id=admin_id,
        phase2_policy_loader=lambda _c: TEST_POLICY,
    )
    assert run.status == "PROPOSED"
    assert sum(line.quantity for line in run.proposal.lines) == 10

    # Verify persisted candidate under G5 Phase 2 strict verifier before G6 approval
    ctx = alloc_svc.get_run_context(run.id)
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        verify_persisted_candidate(
            conn,
            Snapshot.model_validate(ctx["snapshot"]),
            run.proposal,
            ctx["config"],
            TEST_POLICY,
            triggered_by=ctx["triggered_by"],
        )

    approved_run = result_svc.decide_run(
        run.id,
        DecisionIn(decision="APPROVED", reason="Duyệt phương án B"),
        admin_id=admin_id,
    )
    assert approved_run.status == "APPROVED"

    # 6. Handover READY -> RECEIVED (partial on commitments), check breakdowns & reconciliation
    commitments = result_svc.list_results(
        # Fetch via DB for deterministic commitment IDs
        # (also verify owner-scoped list_results returns same items)
        user=type("U", (), {"id": admin_id, "role": "ADMIN"})()
    )
    assert sum(c.quantity for c in commitments) == 10
    for idx, com in enumerate(commitments, start=1):
        result_svc.mark_ready(
            com.commitment_id,
            HandoverIn(event_key=f"rdy-{idx}", quantity=com.quantity, reason="Sẵn sàng giao"),
            donor_id=migrated_env["donor_id"],
        )
        result_svc.mark_received(
            com.commitment_id,
            HandoverIn(event_key=f"rcv-{idx}", quantity=com.quantity, reason="Đã nhận đủ"),
            recipient_id=migrated_env["rec_id"],
        )

    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        breakdowns = load_lot_breakdowns(conn, item_type_id="NOTEBOOK")
        assert sum(b.approved for b in breakdowns) == 13
        assert sum(b.received for b in breakdowns) == 10
        assert sum(b.available for b in breakdowns) == 3
        assert all(b.reconciles() for b in breakdowns)

        recon = reconcile_phase2_database(conn, require_active=True, upload_dir_override=upload_dir)
        assert recon.ok, recon.issues
        # 10 tokens consumed out of 10 held for req_line_id
        held_left = conn.execute("SELECT held FROM v_token_held WHERE request_line_id = ?", (req_line_id,)).fetchone()[0]
        assert held_left == 0


def test_reverify_policy_excludes_legacy_lot_while_admitting_counted_lot(migrated_env):
    v4_path: Path = migrated_env["v4_path"]
    admin_id: int = migrated_env["admin_id"]
    pending_form_id: int = migrated_env["pending_form_id"]
    pending_line_id: int = migrated_env["pending_line_id"]
    legacy_lot_id: int = migrated_env["legacy_lot_id"]

    with sqlite3.connect(v4_path) as raw:
        raw.execute("UPDATE p2_meta SET state = 'ACTIVE', legacy_lot_policy = 'REVERIFY' WHERE id = 1")
        raw.commit()

    review_svc = ReviewService(
        inventory_service=g3_inventory,
        phase2_policy_loader=fixture_loader,
        request_service=G4RequestService(phase2_policy_loader=fixture_loader),
        upload_dir=migrated_env["upload_dir"],
        db_factory=functools.partial(get_phase2_db, db_path=v4_path, policy_loader=fixture_loader),
        clock=lambda: datetime.now(timezone.utc),
    )

    app = _build_isolated_phase2_app(v4_path)
    with TestClient(app) as client:
        resp = client.post(
            f"/api/v3/phase2/admin/donations/{pending_form_id}/lines/{pending_line_id}/count",
            json={
                "event_key": f"rev-cnt-{pending_form_id}",
                "revision": 1,
                "counted_quantity": 8,
                "received_at": "2026-12-03T05:00:00Z",
                "note": "",
            },
            headers=migrated_env["admin_headers"],
        )
        assert resp.status_code == 200

    review_svc.review_donation(
        pending_form_id,
        DonationReviewIn(revision=1, decision="APPROVED", reason="Duyệt 8", lots=[_notebook_lot(pending_line_id, 8)]),
        admin_id=admin_id,
    )

    reverify_policy = G5Policy(
        legacy_lot_policy="REVERIFY",
        adult_child_exclusive=True,
        wood_pencil_exclusive=True,
        capacity_ranges=None,
    )
    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        cap = capture(conn, reverify_policy)
        assert [(x.lot_id, x.quantity) for x in cap.snapshot.items] == [(2, 8)]
        assert cap.evidence["excluded"] == [
            {
                "lot_id": legacy_lot_id,
                "item_type_id": "NOTEBOOK",
                "quantity": 5,
                "reason": "LEGACY_REVERIFY_REQUIRED",
            }
        ]


def test_s01_fixture_through_g3_http_counts_g6_review_and_g5_allocation(tmp_path: Path, monkeypatch):
    """Run exact S-01 fixture (5 lots/11 units, 6 demands/14 units) from G3 HTTP counts -> G6 -> G5 -> handover."""
    root = Path(__file__).resolve().parents[1]
    fixture = Snapshot.model_validate_json((root / "fixtures" / "v3_c_multitype_regression.json").read_text(encoding="utf-8"))
    # Keep food expiry well beyond 7-day buffer regardless of wall-clock test date
    fixture.items[3].expiry_date = (datetime.now(timezone.utc) + timedelta(days=60)).date().isoformat()
    assert len(fixture.items) == 5 and sum(x.quantity for x in fixture.items) == 11
    assert len(fixture.requests) == 6 and sum(x.quantity for x in fixture.requests) == 14

    v3_path = tmp_path / "s01_v3.db"
    v4_path = tmp_path / "s01_v4.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(v3_db, "DB_PATH", v3_path)
    monkeypatch.setattr(media, "UPLOAD_DIR", upload_dir)
    v3_db.initialize()

    admin_tok = "s01-adm-" + secrets.token_hex(6)
    donor_tok = "s01-dnr-" + secrets.token_hex(6)
    with v3_db.get_db(write=True) as conn:
        admin_id = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('s01_adm', 'Admin S01', 'x', 'ADMIN')").lastrowid)
        donor_id = int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES('s01_dnr', 'Donor S01', 'x', 'DONOR')").lastrowid)
        rec_ids = {
            rid: int(conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES(?, ?, 'x', 'RECIPIENT')", (f"s01_r{rid}", f"Rec {rid}")).lastrowid)
            for rid in sorted({d.request_id for d in fixture.requests})
        }
        for uid, tok in [(admin_id, admin_tok), (donor_id, donor_tok)]:
            conn.execute(
                "INSERT INTO sessions(token_hash, user_id, expires_at) VALUES(?, ?, '2099-01-01T00:00:00Z')",
                (token_hash(tok), uid),
            )
        for k, v in [("policy_status", "ACTIVE"), ("g5_policy_version", POLICY_VERSION), ("min_expiry_days", 7)]:
            conn.execute(
                "INSERT INTO settings(key, value_json, updated_at) VALUES(?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (k, json.dumps(v), T0),
            )

        # Create 5-line S-01 donation via real G3 donation_service + donation_media
        s01_lines = [
            DonationLineIn(
                item_type_id=x.item_type_id,
                subtype=x.subtype,
                attributes=x.attributes,
                quantity=x.quantity,
                condition=x.condition,
                expiry_date=x.expiry_date,
            )
            for x in fixture.items
        ]
        form_id = dsvc.create_draft(conn, donor_id, DonationIn(lines=s01_lines))
        line_outs = dsvc.to_out(conn, dsvc.load_form(conn, form_id)).lines
        png = _png_bytes()
        for ln in line_outs:
            key, sha = media.store(png, "image/png")
            dsvc.add_image(conn, donor_id, form_id, ln.id, "image/png", len(png), sha, key, expected_revision=1)
        rev, _, _, attempt = dsvc.begin_submit(conn, donor_id, form_id)
        dsvc.finish_submit(
            conn,
            donor_id,
            form_id,
            rev,
            Assessment(status="PASS", summary="Đạt", flags=[]),
            "offline",
            "synthetic",
            attempt,
        )

        # Create the 3 S-01 recipient requests (6 lines, 14 units, 28 held tokens)
        from app.v3.catalog import BY_ID
        base_t = datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc)
        for rid in sorted(rec_ids):
            conn.execute(
                "INSERT INTO request_forms(id, recipient_id, purpose, status, revision, created_at, updated_at) "
                "VALUES(?, ?, 'S-01', 'NEEDS_REVIEW', 1, ?, ?)",
                (rid, rec_ids[rid], T0, T0),
            )
            for d in [x for x in fixture.requests if x.request_id == rid]:
                cost = BY_ID[d.item_type_id]["token_cost"]
                conn.execute(
                    "INSERT INTO request_lines(id, request_id, line_order, item_type_id, subtype, requirements_json, "
                    "min_condition, quantity, approved_quantity, token_cost) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        d.request_line_id,
                        rid,
                        d.line_order,
                        d.item_type_id,
                        d.subtype,
                        json.dumps(d.requirements),
                        d.min_condition,
                        d.quantity,
                        d.quantity,
                        cost,
                    ),
                )
                conn.execute(
                    "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
                    "VALUES(?, 'HOLD', ?, ?, '2026-12', ?)",
                    (d.request_line_id, d.quantity * cost, f"s01-hold-{d.request_line_id}", T0),
                )
            conn.execute(
                "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
                "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'S-01', ?)",
                (rid, admin_id, T0),
            )
            conn.execute(
                "UPDATE request_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?",
                ((base_t + timedelta(seconds=rid)).strftime("%Y-%m-%dT%H:%M:%SZ"), rid),
            )

    prepare(v3_path, v4_path)
    monkeypatch.setattr(v3_db, "DB_PATH", v4_path)
    monkeypatch.setattr(alloc_svc.db, "get_db", _make_v4_get_db(v4_path))
    with sqlite3.connect(v4_path) as raw:
        raw.execute("UPDATE p2_meta SET state = 'ACTIVE', legacy_lot_policy = 'GRANDFATHER' WHERE id = 1")
        raw.commit()

    db_factory = functools.partial(get_phase2_db, db_path=v4_path, policy_loader=fixture_loader)
    review_svc = ReviewService(
        inventory_service=g3_inventory,
        phase2_policy_loader=fixture_loader,
        request_service=G4RequestService(phase2_policy_loader=fixture_loader),
        upload_dir=upload_dir,
        db_factory=db_factory,
        clock=lambda: datetime.now(timezone.utc),
    )
    result_svc = ResultService(
        request_service=G4RequestService(phase2_policy_loader=fixture_loader),
        phase2_policy_loader=fixture_loader,
        strict_ports=True,
        db_factory=db_factory,
        clock=lambda: datetime.now(timezone.utc),
    )

    # Count all 5 S-01 lines over G3 HTTP endpoint
    app = _build_isolated_phase2_app(v4_path)
    with TestClient(app) as client:
        for ln, item in zip(line_outs, fixture.items):
            resp = client.post(
                f"/api/v3/phase2/admin/donations/{form_id}/lines/{ln.id}/count",
                json={
                    "event_key": f"s01-cnt-{ln.id}",
                    "revision": 1,
                    "counted_quantity": item.quantity,
                    "received_at": "2026-12-03T05:00:00Z",
                    "note": "",
                },
                headers={"Authorization": f"Bearer {admin_tok}"},
            )
            assert resp.status_code == 200

    # Approve via G6 + G3 inventory_service
    lots = [
        LotIn(
            donation_line_id=ln.id,
            item_type_id=item.item_type_id,
            subtype=item.subtype,
            attributes=item.attributes,
            condition=item.condition,
            expiry_date=item.expiry_date,
            quantity=item.quantity,
        )
        for ln, item in zip(line_outs, fixture.items)
    ]
    approved = review_svc.review_donation(
        form_id,
        DonationReviewIn(revision=1, decision="APPROVED", reason="S-01 approved", lots=lots),
        admin_id=admin_id,
    )
    assert approved.status == "APPROVED"

    # Compare A/B/C via G5 producer: 7 edges, A=9, B=10, C(0.5)=10
    cmp_out = alloc_svc.compare(0.5, phase2_policy_loader=lambda _c: TEST_POLICY)
    assert [sum(x["quantity"] for x in r["proposal"]["lines"]) for r in cmp_out["results"]] == [9, 10, 10]
    snap = alloc_svc.read_allocation_snapshot(phase2_policy_loader=lambda _c: TEST_POLICY)
    assert len(build_candidate_graph(snap, seed_context(min_expiry_days=7)).edges) == 7

    # Run B -> verify -> approve -> 6 commitments (10 units) -> full handover
    run_b = alloc_svc.create_run(RunIn(algorithm="B"), actor_id=admin_id, phase2_policy_loader=lambda _c: TEST_POLICY)
    assert len(run_b.proposal.lines) == 6
    assert sum(line.quantity for line in run_b.proposal.lines) == 10
    result_svc.decide_run(run_b.id, DecisionIn(decision="APPROVED", reason="S-01 B"), admin_id=admin_id)

    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        com_rows = conn.execute(
            "SELECT c.id AS cid, c.quantity, df.donor_id, rf.recipient_id "
            "FROM commitments c "
            "JOIN allocation_lines al ON al.id = c.allocation_line_id "
            "JOIN inventory_lots il ON il.id = al.lot_id "
            "JOIN donation_lines dl ON dl.id = il.donation_line_id "
            "JOIN donation_forms df ON df.id = dl.donation_id "
            "JOIN request_lines rl ON rl.id = al.request_line_id "
            "JOIN request_forms rf ON rf.id = rl.request_id "
            "ORDER BY c.id"
        ).fetchall()
    assert len(com_rows) == 6
    for row in com_rows:
        result_svc.mark_ready(
            int(row["cid"]),
            HandoverIn(event_key=f"s01-rdy-{row['cid']}", quantity=int(row["quantity"]), reason="Sẵn sàng"),
            donor_id=int(row["donor_id"]),
        )
        result_svc.mark_received(
            int(row["cid"]),
            HandoverIn(event_key=f"s01-rcv-{row['cid']}", quantity=int(row["quantity"]), reason="Đã nhận"),
            recipient_id=int(row["recipient_id"]),
        )

    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        breakdowns = load_lot_breakdowns(conn)
        assert sum(b.approved for b in breakdowns) == 11
        assert sum(b.received for b in breakdowns) == 10
        assert sum(b.available for b in breakdowns) == 1
        assert [b.item_type_id for b in breakdowns if b.available > 0] == ["INSTANT_NOODLES"]
        assert all(b.reconciles() for b in breakdowns)

        # 28 held -> 24 used (CONSUME) + 4 held remaining
        used = conn.execute("SELECT coalesce(sum(amount), 0) FROM token_events WHERE kind = 'CONSUME'").fetchone()[0]
        held = conn.execute("SELECT coalesce(sum(held), 0) FROM v_token_held").fetchone()[0]
        assert (used, held) == (24, 4)

        recon = reconcile_phase2_database(conn, require_active=True, upload_dir_override=upload_dir)
        assert recon.ok, recon.issues
