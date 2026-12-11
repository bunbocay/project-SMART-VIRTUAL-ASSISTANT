"""G6-02 & G6-03 tests: durable 8-type notices, privacy/cutover/replay, and 7 reason codes."""
from __future__ import annotations

import json
from pathlib import Path
import secrets
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.v3 import database as v3_db
from app.v3.allocation_engine import solve
from app.v3.allocation_service import canonical, context_json, digest, state_hash
from app.v3.auth import token_hash
from app.v3.compatibility import MIN_NUMERIC, POLICY_VERSION, seed_context
from app.v3.contracts import Demand, HandoverIn, RunIn, Snapshot, Supply
from app.v3.phase2.db_phase2 import make_phase2_db_factory
from app.v3.phase2.g5 import G5Policy
from app.v3.phase2.g6_router import create_g6_phase2_test_app
from app.v3.phase2.intake_gate import build_line_snapshot_json
from app.v3.phase2.notices_service import (
    ALL_D2_10_NOTICE_TYPES,
    configure_notice_cutover,
    list_notices,
    mark_notice_read,
    project_notices,
)
from app.v3.phase2.reasons_service import list_admin_reasons, list_owner_reasons
from app.v3.result_service import ResultService
from scripts.phase2_prepare_db import prepare

T_PRE = "2026-11-28T08:00:00Z"
T_CUTOFF = "2026-12-01T00:00:00Z"
T_ACT = "2026-12-02T05:00:00Z"
T_HAND = "2026-12-02T06:00:00Z"
P_GF = G5Policy(legacy_lot_policy="GRANDFATHER", adult_child_exclusive=True, wood_pencil_exclusive=True)
P_GF_LOADER = lambda _c: P_GF
p2_db = make_phase2_db_factory(P_GF_LOADER)


@pytest.fixture
def p2_env(tmp_path, monkeypatch):
    v3_path = tmp_path / "base_v3.db"
    v4_path = tmp_path / "base_v4.db"
    monkeypatch.setattr(v3_db, "DB_PATH", v3_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    v3_db.initialize()

    with v3_db.get_db(write=True) as conn:
        admin = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('admin_secret', 'Admin Nội Bộ', 'x', 'ADMIN')"
            ).lastrowid
        )
        donor1 = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('donor_one_secret', 'Lê Hoàng Donor1', 'x', 'DONOR')"
            ).lastrowid
        )
        donor2 = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('donor_two_secret', 'Phạm Minh Donor2', 'x', 'DONOR')"
            ).lastrowid
        )
        rec1 = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('rec_one_secret', 'Võ Thị Recipient1', 'x', 'RECIPIENT')"
            ).lastrowid
        )
        rec2 = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('rec_two_secret', 'Đặng Văn Recipient2', 'x', 'RECIPIENT')"
            ).lastrowid
        )
        for k, v in [
            ("policy_status", "ACTIVE"),
            ("g5_policy_version", POLICY_VERSION),
            ("min_expiry_days", 7),
        ]:
            conn.execute(
                "INSERT INTO settings(key, value_json, updated_at) VALUES(?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (k, json.dumps(v), T_PRE),
            )

        # Historical pre-cutoff donation review (MUST NOT be backfilled when cutoff = T_CUTOFF)
        conn.execute(
            "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
            "VALUES(1, ?, 'PENDING_REVIEW', 1, ?, ?)",
            (donor1, T_PRE, T_PRE),
        )
        conn.execute(
            "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity, approved_quantity) "
            "VALUES(1, 1, 1, 'ERASER', 'GENERAL', '{}', 'GOOD', 3, 3)"
        )
        conn.execute(
            "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(1, 1, ?, 'ADMIN', 'APPROVED', 'Ghi chú nội bộ cũ nhạy cảm', ?)",
            (admin, T_PRE),
        )
        conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = 1", (T_PRE,))
        conn.execute(
            "INSERT INTO inventory_lots(id, donation_line_id, item_type_id, subtype, attributes_json, condition, approved_quantity, created_at, updated_at) "
            "VALUES(1, 1, 'ERASER', 'GENERAL', '{}', 'GOOD', 3, ?, ?)",
            (T_PRE, T_PRE),
        )

    prepare(v3_path, v4_path)
    monkeypatch.setattr(v3_db, "DB_PATH", v4_path)
    with sqlite3.connect(v4_path) as raw:
        raw.execute("UPDATE p2_meta SET state = 'ACTIVE', legacy_lot_policy = 'GRANDFATHER' WHERE id = 1")
        raw.commit()

    tokens: dict[str, str] = {}
    with p2_db(write=True) as conn:
        for label, uid in [
            ("admin", admin),
            ("donor1", donor1),
            ("donor2", donor2),
            ("rec1", rec1),
            ("rec2", rec2),
        ]:
            tok = f"tok-{label}-{secrets.token_hex(6)}"
            tokens[label] = tok
            conn.execute(
                "INSERT INTO sessions(token_hash, user_id, expires_at) VALUES(?, ?, '2099-01-01T00:00:00Z')",
                (token_hash(tok), uid),
            )

    return {
        "admin": admin,
        "donor1": donor1,
        "donor2": donor2,
        "rec1": rec1,
        "rec2": rec2,
        "tokens": tokens,
    }


def test_all_eight_notice_types_cutover_privacy_idempotency_and_read(p2_env):
    admin = p2_env["admin"]
    donor1 = p2_env["donor1"]
    donor2 = p2_env["donor2"]
    rec1 = p2_env["rec1"]
    tokens = p2_env["tokens"]

    with p2_db(write=True) as conn:
        # Without cutoff configured, project_notices must emit 0 notices (no historical spam)
        assert project_notices(conn) == 0

        # Configure cutover at T_CUTOFF -> pre-cutoff donation #1 review at T_PRE stays ignored!
        configure_notice_cutover(conn, cutoff_utc=T_CUTOFF, enabled_types=ALL_D2_10_NOTICE_TYPES)
        assert project_notices(conn) == 0

        # Create post-cutoff donation #10 (donor1), count, approve, allocate, READY, partial RECEIVED, partial CANCELLED
        conn.execute(
            "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
            "VALUES(10, ?, 'PENDING_REVIEW', 1, ?, ?)",
            (donor1, T_ACT, T_ACT),
        )
        conn.execute(
            "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity) "
            "VALUES(10, 10, 1, 'NOTEBOOK', 'GRID', '{\"pages\":100,\"blank_pages\":100}', 'GOOD', 5)"
        )
        line10 = conn.execute("SELECT * FROM donation_lines WHERE id = 10").fetchone()
        conn.execute(
            "INSERT INTO p2_intake_counts("
            "donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json, "
            "revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key, note"
            ") VALUES(10, 10, 'NOTEBOOK', 'GRID', ?, 1, 5, 4, ?, ?, ?, 'cnt-10', 'NOTE_NOI_BO_KHONG_LO')",
            (build_line_snapshot_json(line10), admin, T_ACT, T_ACT),
        )
        conn.execute(
            "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(10, 1, ?, 'ADMIN', 'APPROVED', 'LY_DO_ADMIN_BI_MAT', ?)",
            (admin, T_ACT),
        )
        conn.execute("UPDATE donation_lines SET approved_quantity = 4 WHERE id = 10")
        conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = 10", (T_ACT,))
        conn.execute(
            "INSERT INTO inventory_lots(id, donation_line_id, item_type_id, subtype, attributes_json, condition, approved_quantity, created_at, updated_at) "
            "VALUES(10, 10, 'NOTEBOOK', 'GRID', '{\"pages\":100,\"blank_pages\":100}', 'GOOD', 4, ?, ?)",
            (T_ACT, T_ACT),
        )

        # Request #20 for rec1 reviewed by Admin
        conn.execute(
            "INSERT INTO request_forms(id, recipient_id, purpose, status, revision, created_at, updated_at) "
            "VALUES(20, ?, 'Học tập', 'NEEDS_REVIEW', 1, ?, ?)",
            (rec1, T_ACT, T_ACT),
        )
        conn.execute(
            "INSERT INTO request_lines(id, request_id, line_order, item_type_id, requirements_json, min_condition, quantity, approved_quantity, token_cost) "
            "VALUES(20, 20, 1, 'NOTEBOOK', '{}', 'USABLE', 4, 4, 1)"
        )
        conn.execute(
            "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(20, 1, ?, 'ADMIN', 'APPROVED', 'LY_DO_REQ_BI_MAT', ?)",
            (admin, T_ACT),
        )
        conn.execute("UPDATE request_forms SET status = 'APPROVED', approved_at = ? WHERE id = 20", (T_ACT,))
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
            "VALUES(20, 'HOLD', 4, 'hold:20', '2026-12', ?)",
            (T_ACT,),
        )

        # Unapproved PROPOSED run #99 MUST NOT emit any ALLOCATION_APPROVED notice!
        conn.execute(
            "INSERT INTO allocation_runs(id, algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by, created_at, updated_at) "
            "VALUES(99, 'A', 'PROPOSED', '{}', '{}', '{}', 'MANUAL', ?, ?, ?)",
            (admin, T_ACT, T_ACT),
        )
        conn.execute("INSERT INTO allocation_lines(run_id, lot_id, request_line_id, quantity) VALUES(99, 10, 20, 2)")

        # Approved run #100 with commitment #50 (qty 4)
        conn.execute(
            "INSERT INTO allocation_runs(id, algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by, created_at, updated_at) "
            "VALUES(100, 'A', 'PROPOSED', '{}', '{}', '{}', 'MANUAL', ?, ?, ?)",
            (admin, T_ACT, T_ACT),
        )
        alloc_line_id = int(
            conn.execute(
                "INSERT INTO allocation_lines(run_id, lot_id, request_line_id, quantity) VALUES(100, 10, 20, 4)"
            ).lastrowid
        )
        conn.execute(
            "UPDATE allocation_runs SET status = 'APPROVED', approved_by = ?, approved_at = ? WHERE id = 100",
            (admin, T_ACT),
        )
        conn.execute(
            "INSERT INTO commitments(id, allocation_line_id, quantity, created_at, updated_at) "
            "VALUES(50, ?, 4, ?, ?)",
            (alloc_line_id, T_ACT, T_ACT),
        )

    res_svc = ResultService(db_factory=p2_db)
    res_svc.mark_ready(50, HandoverIn(event_key="rdy-50", quantity=4, reason="GHI_CHU_DONOR_RIENG"), donor_id=donor1)
    res_svc.mark_received(50, HandoverIn(event_key="rec-50", quantity=3, reason="GHI_CHU_REC_RIENG"), recipient_id=rec1)
    res_svc.cancel_commitment(
        50,
        HandoverIn(event_key="can-50", quantity=1, reason="GHI_CHU_HUY_NOI_BO"),
        admin_id=admin,
        mode="BOTH_WITHDRAWN",
    )

    # Simulate omitted post-commit call -> GET /api/v3/phase2/notices recovers all 9 notices idempotently!
    # Expected 9 notices:
    # donor1: INTAKE_COUNTED, DONATION_REVIEWED, DONOR_RECEIPT, CANCELLED (4)
    # rec1: REQUEST_REVIEWED, ALLOCATION_APPROVED (HANDOVER/ALLOCATION:50!), READY, RECIPIENT_RECEIPT, CANCELLED (5)
    app = create_g6_phase2_test_app(phase2_policy_loader=P_GF_LOADER)
    with TestClient(app) as client:
        # Pagination test: limit=2 on donor1 still returns unread_count == 4 (total for owner!)
        d_resp = client.get(
            "/api/v3/phase2/notices",
            params={"limit": 2, "offset": 0},
            headers={"Authorization": f"Bearer {tokens['donor1']}"},
        )
        assert d_resp.status_code == 200
        d_page = d_resp.json()
        assert d_page["unread_count"] == 4
        assert len(d_page["items"]) == 2
        assert d_page["items"][0]["id"] > d_page["items"][1]["id"]

        d_all = client.get(
            "/api/v3/phase2/notices",
            headers={"Authorization": f"Bearer {tokens['donor1']}"},
        ).json()
        assert {x["type"] for x in d_all["items"]} == {
            "INTAKE_COUNTED",
            "DONATION_REVIEWED",
            "DONOR_RECEIPT",
            "CANCELLED",
        }

        r_all = client.get(
            "/api/v3/phase2/notices",
            headers={"Authorization": f"Bearer {tokens['rec1']}"},
        ).json()
        assert r_all["unread_count"] == 5
        assert {x["type"] for x in r_all["items"]} == {
            "REQUEST_REVIEWED",
            "ALLOCATION_APPROVED",
            "READY",
            "RECIPIENT_RECEIPT",
            "CANCELLED",
        }
        alloc_notice = next(x for x in r_all["items"] if x["type"] == "ALLOCATION_APPROVED")
        assert alloc_notice["event_key"] == "ALLOCATION:50"  # commitments.id, NOT run_id 100!

        # Donor2 has 0 notices
        d2_all = client.get(
            "/api/v3/phase2/notices",
            headers={"Authorization": f"Bearer {tokens['donor2']}"},
        ).json()
        assert d2_all["items"] == [] and d2_all["unread_count"] == 0

        # Privacy check across all messages: zero counterpart names/usernames and zero raw notes/reasons
        forbidden_substrings = [
            "donor_one_secret",
            "Lê Hoàng Donor1",
            "rec_one_secret",
            "Võ Thị Recipient1",
            "Admin Nội Bộ",
            "NOTE_NOI_BO_KHONG_LO",
            "LY_DO_ADMIN_BI_MAT",
            "LY_DO_REQ_BI_MAT",
            "GHI_CHU_DONOR_RIENG",
            "GHI_CHU_REC_RIENG",
            "GHI_CHU_HUY_NOI_BO",
            "Ghi chú nội bộ cũ nhạy cảm",
        ]
        for n in d_all["items"] + r_all["items"]:
            for bad in forbidden_substrings:
                assert bad not in n["message"]

        # Re-running projection is 100% idempotent (0 duplicates)
        with p2_db(write=True) as conn:
            assert project_notices(conn) == 0

        # Wrong owner reading donor1's notice -> 404 (not 403, prevents enumeration)
        target_nid = d_all["items"][0]["id"]
        wrong_owner = client.post(
            f"/api/v3/phase2/notices/{target_nid}/read",
            headers={"Authorization": f"Bearer {tokens['rec1']}"},
        )
        assert wrong_owner.status_code == 404

        # Admin role not permitted on owner notice endpoint -> 403
        adm_forbidden = client.get(
            "/api/v3/phase2/notices",
            headers={"Authorization": f"Bearer {tokens['admin']}"},
        )
        assert adm_forbidden.status_code == 403

        # Mark read once + replay returns exact same read_at
        read1 = client.post(
            f"/api/v3/phase2/notices/{target_nid}/read",
            headers={"Authorization": f"Bearer {tokens['donor1']}"},
        )
        assert read1.status_code == 200
        ts1 = read1.json()["read_at"]
        assert ts1 is not None and ts1.endswith("Z")

        read2 = client.post(
            f"/api/v3/phase2/notices/{target_nid}/read",
            headers={"Authorization": f"Bearer {tokens['donor1']}"},
        )
        assert read2.status_code == 200
        assert read2.json()["read_at"] == ts1

        unread_after = client.get(
            "/api/v3/phase2/notices",
            params={"unread_only": True},
            headers={"Authorization": f"Bearer {tokens['donor1']}"},
        ).json()
        assert unread_after["unread_count"] == 3
        assert len(unread_after["items"]) == 3


def test_all_seven_reason_codes_current_and_run_snapshot_and_owner_privacy(p2_env):
    """Verify all 7 ReasonCodes + negative competition proof + owner isolation."""
    admin = p2_env["admin"]
    donor1 = p2_env["donor1"]
    donor2 = p2_env["donor2"]
    rec1 = p2_env["rec1"]
    rec2 = p2_env["rec2"]
    tokens = p2_env["tokens"]

    # Seed lots & requests covering all 7 reason codes:
    # - Lot 1 (already seeded ERASER qty=3, donor1): 0 demand for ERASER -> NO_DEMAND
    # - Request line 101 (rec1, RULER qty=2): 0 supply for RULER -> NO_SUPPLY
    # - Lot 2 (donor1, SHOES size_eu=42 qty=1) vs Request line 102 (rec1, SHOES size_eu=38 qty=1) -> INCOMPATIBLE on both!
    # - Lot 3 (donor1, NOTEBOOK qty=2) allocated to Request line 103 (rec1, NOTEBOOK qty=2, RECEIVED=2) -> FULFILLED on both;
    #   and Request line 104 (rec2, NOTEBOOK qty=2, unmet) -> COMPETITION!
    # - Lot 4 (donor2, TOWEL qty=2) allocated to Request line 105 (rec2, TOWEL qty=2, reserved=2) -> AWAITING_CONFIRMATION!
    # - Lot 5 (donor2, BALLPOINT_PEN works=YES qty=2) + Request line 106 (rec1, BALLPOINT_PEN qty=2) sitting OPEN unallocated -> INSUFFICIENT_EVIDENCE (never falsely called COMPETITION)!
    with p2_db(write=True) as conn:
        for fid, did, lid, item_id, sub, attrs, qty in [
            (2, donor1, 2, "SHOES", "SPORT", {"size_eu": 42, "complete_pair": "YES"}, 1),
            (3, donor1, 3, "NOTEBOOK", "GRID", {"pages": 100, "blank_pages": 100}, 2),
            (4, donor2, 4, "TOWEL", "BATH", {}, 2),
            (5, donor2, 5, "BALLPOINT_PEN", "CAPPED", {"works": "YES", "ink_color": "BLUE"}, 2),
        ]:
            conn.execute(
                "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
                "VALUES(?, ?, 'PENDING_REVIEW', 1, ?, ?)",
                (fid, did, T_ACT, T_ACT),
            )
            conn.execute(
                "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity) "
                "VALUES(?, ?, 1, ?, ?, ?, 'GOOD', ?)",
                (lid, fid, item_id, sub, json.dumps(attrs), qty),
            )
            lrow = conn.execute("SELECT * FROM donation_lines WHERE id = ?", (lid,)).fetchone()
            conn.execute(
                "INSERT INTO p2_intake_counts("
                "donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json, "
                "revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key"
                ") VALUES(?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)",
                (fid, lid, item_id, sub, build_line_snapshot_json(lrow), qty, qty, admin, T_ACT, T_ACT, f"cnt-{lid}"),
            )
            conn.execute(
                "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
                "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'ok', ?)",
                (fid, admin, T_ACT),
            )
            conn.execute("UPDATE donation_lines SET approved_quantity = ? WHERE id = ?", (qty, lid))
            conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?", (T_ACT, fid))
            conn.execute(
                "INSERT INTO inventory_lots(id, donation_line_id, item_type_id, subtype, attributes_json, condition, approved_quantity, created_at, updated_at) "
                "VALUES(?, ?, ?, ?, ?, 'GOOD', ?, ?, ?)",
                (lid, lid, item_id, sub, json.dumps(attrs), qty, T_ACT, T_ACT),
            )

        for rfid, rid, rlid, item_id, reqs, qty, cost in [
            (101, rec1, 101, "RULER", {}, 2, 1),
            (102, rec1, 102, "SHOES", {"size_eu": 38}, 1, 4),
            (103, rec1, 103, "NOTEBOOK", {}, 2, 1),
            (104, rec2, 104, "NOTEBOOK", {}, 2, 1),
            (105, rec2, 105, "TOWEL", {}, 2, 2),
            (106, rec1, 106, "BALLPOINT_PEN", {}, 2, 1),
        ]:
            conn.execute(
                "INSERT INTO request_forms(id, recipient_id, purpose, status, revision, created_at, updated_at) "
                "VALUES(?, ?, 'Nhu cầu học tập', 'NEEDS_REVIEW', 1, ?, ?)",
                (rfid, rid, T_ACT, T_ACT),
            )
            conn.execute(
                "INSERT INTO request_lines(id, request_id, line_order, item_type_id, requirements_json, min_condition, quantity, approved_quantity, token_cost) "
                "VALUES(?, ?, 1, ?, ?, 'USABLE', ?, ?, ?)",
                (rlid, rfid, item_id, json.dumps(reqs), qty, qty, cost),
            )
            conn.execute(
                "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
                "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'ok', ?)",
                (rfid, admin, T_ACT),
            )
            conn.execute(
                "UPDATE request_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?",
                (T_ACT, rfid),
            )
            conn.execute(
                "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
                "VALUES(?, 'HOLD', ?, ?, '2026-12', ?)",
                (rlid, qty * cost, f"hold:{rlid}", T_ACT),
            )

        # Build & approve Run #10 covering Lot 1..4 and Req 101..105 (leaving Lot 5 & Req 106 open!)
        ctx = seed_context(min_expiry_days=7)
        snap = Snapshot(
            as_of=T_HAND,
            items=[
                Supply(lot_id=1, item_type_id="ERASER", subtype="GENERAL", attributes={}, condition="GOOD", expiry_date=None, quantity=3),
                Supply(lot_id=2, item_type_id="SHOES", subtype="SPORT", attributes={"size_eu": 42, "complete_pair": "YES"}, condition="GOOD", expiry_date=None, quantity=1),
                Supply(lot_id=3, item_type_id="NOTEBOOK", subtype="GRID", attributes={"pages": 100, "blank_pages": 100}, condition="GOOD", expiry_date=None, quantity=2),
                Supply(lot_id=4, item_type_id="TOWEL", subtype="BATH", attributes={}, condition="GOOD", expiry_date=None, quantity=2),
            ],
            requests=[
                Demand(request_id=101, request_line_id=101, line_order=1, approved_at=T_ACT, item_type_id="RULER", subtype=None, requirements={}, min_condition="USABLE", quantity=2),
                Demand(request_id=102, request_line_id=102, line_order=1, approved_at=T_ACT, item_type_id="SHOES", subtype=None, requirements={"size_eu": 38}, min_condition="USABLE", quantity=1),
                Demand(request_id=103, request_line_id=103, line_order=1, approved_at=T_ACT, item_type_id="NOTEBOOK", subtype=None, requirements={}, min_condition="USABLE", quantity=2),
                Demand(request_id=104, request_line_id=104, line_order=1, approved_at=T_ACT, item_type_id="NOTEBOOK", subtype=None, requirements={}, min_condition="USABLE", quantity=2),
                Demand(request_id=105, request_line_id=105, line_order=1, approved_at=T_ACT, item_type_id="TOWEL", subtype=None, requirements={}, min_condition="USABLE", quantity=2),
            ],
        )
        solved = solve(snap, RunIn(algorithm="A"), ctx)
        sh = state_hash(snap, ctx)
        batch_id = "g5:" + sh
        meta = {
            **RunIn(algorithm="A").model_dump(),
            **context_json(ctx),
            **solved.metadata,
            "matching_version": POLICY_VERSION,
            "objective_version": POLICY_VERSION,
            "batch_id": batch_id,
            "trigger_key": "manual:" + digest([batch_id, "A", None]),
            "state_hash": sh,
            "snapshot_hash": digest(snap.model_dump()),
            "tie_policy": "J,G,FIFO_LINE,PAIR_LEX",
            "attribute_operators": {k: "gte" for k in sorted(MIN_NUMERIC - {"max_laptop_inches"})},
            "matching_rules": {"max_laptop_inches": "numeric_gte", "water_resistance": "ordered_gte", "text": "normalized_eq"},
            "catalog_context": json.loads(ctx.catalog_json),
        }
        meta["config_hash"] = digest(meta)
        conn.execute(
            "INSERT INTO allocation_runs(id, algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by, created_at, updated_at) "
            "VALUES(10, 'A', 'PROPOSED', ?, ?, ?, 'MANUAL', ?, ?, ?)",
            (snap.model_dump_json(), canonical(meta), canonical(solved.proposal.metrics), admin, T_HAND, T_HAND),
        )
        al_nb = int(conn.execute("INSERT INTO allocation_lines(run_id, lot_id, request_line_id, quantity) VALUES(10, 3, 103, 2)").lastrowid)
        al_tw = int(conn.execute("INSERT INTO allocation_lines(run_id, lot_id, request_line_id, quantity) VALUES(10, 4, 105, 2)").lastrowid)
        conn.execute("UPDATE allocation_runs SET status = 'APPROVED', approved_by = ?, approved_at = ? WHERE id = 10", (admin, T_HAND))
        conn.execute("INSERT INTO commitments(id, allocation_line_id, quantity, created_at, updated_at) VALUES(1, ?, 2, ?, ?)", (al_nb, T_HAND, T_HAND))
        conn.execute("INSERT INTO commitments(id, allocation_line_id, quantity, created_at, updated_at) VALUES(2, ?, 2, ?, ?)", (al_tw, T_HAND, T_HAND))

    # Complete handover on commitment #1 (NOTEBOOK -> FULFILLED), leave commitment #2 (TOWEL) reserved -> AWAITING_CONFIRMATION
    res_svc = ResultService(db_factory=p2_db)
    res_svc.mark_ready(1, HandoverIn(event_key="rdy-1", quantity=2, reason="ok"), donor_id=donor1)
    res_svc.mark_received(1, HandoverIn(event_key="rec-1", quantity=2, reason="ok"), recipient_id=rec1)

    with p2_db() as conn:
        cur_page = list_admin_reasons(conn, policy=P_GF, as_of_utc="2026-12-02T07:00:00Z")
        by_key = {(r.entity_kind, r.entity_id): r for r in cur_page.items}

        assert by_key[("LOT", 1)].reason_code == "NO_DEMAND"
        assert by_key[("LOT", 2)].reason_code == "INCOMPATIBLE"
        assert by_key[("LOT", 3)].reason_code == "FULFILLED"
        assert by_key[("LOT", 4)].reason_code == "AWAITING_CONFIRMATION"
        assert by_key[("LOT", 5)].reason_code == "INSUFFICIENT_EVIDENCE"  # Open compatible edge, NOT competition!

        assert by_key[("REQUEST_LINE", 101)].reason_code == "NO_SUPPLY"
        assert by_key[("REQUEST_LINE", 102)].reason_code == "INCOMPATIBLE"
        assert by_key[("REQUEST_LINE", 103)].reason_code == "FULFILLED"
        assert by_key[("REQUEST_LINE", 104)].reason_code == "COMPETITION"
        assert by_key[("REQUEST_LINE", 104)].evidence.competing_lines == 1
        assert by_key[("REQUEST_LINE", 104)].evidence.competed_units == 2
        assert by_key[("REQUEST_LINE", 105)].reason_code == "AWAITING_CONFIRMATION"
        assert by_key[("REQUEST_LINE", 106)].reason_code == "INSUFFICIENT_EVIDENCE"

        # All 7 ReasonCodes are observed!
        observed_codes = {r.reason_code for r in cur_page.items}
        assert observed_codes == {
            "NO_DEMAND",
            "NO_SUPPLY",
            "INCOMPATIBLE",
            "COMPETITION",
            "AWAITING_CONFIRMATION",
            "INSUFFICIENT_EVIDENCE",
            "FULFILLED",
        }

        # Evaluate RUN_SNAPSHOT for run_id=10
        run_page = list_admin_reasons(conn, run_id=10, policy=P_GF, as_of_utc="2026-12-02T07:00:00Z")
        run_map = {(r.entity_kind, r.entity_id): r for r in run_page.items}
        assert run_map[("LOT", 1)].reason_code == "NO_DEMAND"
        assert run_map[("LOT", 2)].reason_code == "INCOMPATIBLE"
        assert run_map[("LOT", 3)].reason_code == "FULFILLED"
        assert run_map[("LOT", 4)].reason_code == "AWAITING_CONFIRMATION"
        assert run_map[("REQUEST_LINE", 101)].reason_code == "NO_SUPPLY"
        assert run_map[("REQUEST_LINE", 102)].reason_code == "INCOMPATIBLE"
        assert run_map[("REQUEST_LINE", 103)].reason_code == "FULFILLED"
        assert run_map[("REQUEST_LINE", 104)].reason_code == "COMPETITION"
        assert run_map[("REQUEST_LINE", 105)].reason_code == "AWAITING_CONFIRMATION"

    # Owner HTTP endpoints verify strict owner scoping and zero counterpart evidence leaks
    app = create_g6_phase2_test_app(phase2_policy_loader=P_GF_LOADER)
    with TestClient(app) as client:
        d1_reasons = client.get(
            "/api/v3/phase2/me/reasons",
            headers={"Authorization": f"Bearer {tokens['donor1']}"},
        )
        assert d1_reasons.status_code == 200
        d1_items = d1_reasons.json()["items"]
        assert [(x["entity_kind"], x["entity_id"]) for x in d1_items] == [
            ("LOT", 1),
            ("LOT", 2),
            ("LOT", 3),
        ]
        for item in d1_items:
            assert "evidence" not in item
            assert "Donor2" not in item["message"] and "Recipient" not in item["message"]

        r2_reasons = client.get(
            "/api/v3/phase2/me/reasons",
            headers={"Authorization": f"Bearer {tokens['rec2']}"},
        )
        assert r2_reasons.status_code == 200
        r2_items = r2_reasons.json()["items"]
        assert [(x["entity_kind"], x["entity_id"], x["reason_code"]) for x in r2_items] == [
            ("REQUEST_LINE", 104, "COMPETITION"),
            ("REQUEST_LINE", 105, "AWAITING_CONFIRMATION"),
        ]


def test_supply_lot_competition_and_incomplete_run_snapshot_insufficient_evidence(p2_env):
    """Prove LOT-side COMPETITION when another compatible lot satisfies demand, plus INSUFFICIENT_EVIDENCE on legacy run."""
    admin = p2_env["admin"]
    donor1 = p2_env["donor1"]
    donor2 = p2_env["donor2"]
    rec1 = p2_env["rec1"]
    tokens = p2_env["tokens"]

    with p2_db(write=True) as conn:
        # Two compatible PENCIL lots (Lot 21 from donor1 qty=3, Lot 22 from donor2 qty=3), only 1 demand line #201 qty=3!
        for fid, did, lid in [(21, donor1, 21), (22, donor2, 22)]:
            conn.execute(
                "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
                "VALUES(?, ?, 'PENDING_REVIEW', 1, ?, ?)",
                (fid, did, T_ACT, T_ACT),
            )
            conn.execute(
                "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity) "
                "VALUES(?, ?, 1, 'PENCIL', 'WOOD', '{\"lead_grade\":\"2B\"}', 'GOOD', 3)",
                (lid, fid),
            )
            lrow = conn.execute("SELECT * FROM donation_lines WHERE id = ?", (lid,)).fetchone()
            conn.execute(
                "INSERT INTO p2_intake_counts("
                "donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json, "
                "revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key"
                ") VALUES(?, ?, 'PENCIL', 'WOOD', ?, 1, 3, 3, ?, ?, ?, ?)",
                (fid, lid, build_line_snapshot_json(lrow), admin, T_ACT, T_ACT, f"cnt-p-{lid}"),
            )
            conn.execute(
                "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
                "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'ok', ?)",
                (fid, admin, T_ACT),
            )
            conn.execute("UPDATE donation_lines SET approved_quantity = 3 WHERE id = ?", (lid,))
            conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?", (T_ACT, fid))
            conn.execute(
                "INSERT INTO inventory_lots(id, donation_line_id, item_type_id, subtype, attributes_json, condition, approved_quantity, created_at, updated_at) "
                "VALUES(?, ?, 'PENCIL', 'WOOD', '{\"lead_grade\":\"2B\"}', 'GOOD', 3, ?, ?)",
                (lid, lid, T_ACT, T_ACT),
            )

        conn.execute(
            "INSERT INTO request_forms(id, recipient_id, purpose, status, revision, created_at, updated_at) "
            "VALUES(201, ?, 'Vẽ kỹ thuật', 'NEEDS_REVIEW', 1, ?, ?)",
            (rec1, T_ACT, T_ACT),
        )
        conn.execute(
            "INSERT INTO request_lines(id, request_id, line_order, item_type_id, requirements_json, min_condition, quantity, approved_quantity, token_cost) "
            "VALUES(201, 201, 1, 'PENCIL', '{\"lead_grade\":\"2B\"}', 'USABLE', 3, 3, 1)"
        )
        conn.execute(
            "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(201, 1, ?, 'ADMIN', 'APPROVED', 'ok', ?)",
            (admin, T_ACT),
        )
        conn.execute("UPDATE request_forms SET status = 'APPROVED', approved_at = ? WHERE id = 201", (T_ACT,))
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
            "VALUES(201, 'HOLD', 3, 'hold:201', '2026-12', ?)",
            (T_ACT,),
        )

        # Lot 21 fulfills Req 201 -> Lot 22 has 3 remaining due to LOT-side COMPETITION!
        ctx = seed_context(min_expiry_days=7)
        snap = Snapshot(
            as_of=T_HAND,
            items=[
                Supply(lot_id=21, item_type_id="PENCIL", subtype="WOOD", attributes={"lead_grade": "2B"}, condition="GOOD", expiry_date=None, quantity=3),
                Supply(lot_id=22, item_type_id="PENCIL", subtype="WOOD", attributes={"lead_grade": "2B"}, condition="GOOD", expiry_date=None, quantity=3),
            ],
            requests=[
                Demand(request_id=201, request_line_id=201, line_order=1, approved_at=T_ACT, item_type_id="PENCIL", subtype=None, requirements={"lead_grade": "2B"}, min_condition="USABLE", quantity=3),
            ],
        )
        solved = solve(snap, RunIn(algorithm="A"), ctx)
        sh = state_hash(snap, ctx)
        batch_id = "g5:" + sh
        meta = {
            **RunIn(algorithm="A").model_dump(),
            **context_json(ctx),
            **solved.metadata,
            "matching_version": POLICY_VERSION,
            "objective_version": POLICY_VERSION,
            "batch_id": batch_id,
            "trigger_key": "manual:" + digest([batch_id, "A", None]),
            "state_hash": sh,
            "snapshot_hash": digest(snap.model_dump()),
            "tie_policy": "J,G,FIFO_LINE,PAIR_LEX",
            "attribute_operators": {k: "gte" for k in sorted(MIN_NUMERIC - {"max_laptop_inches"})},
            "matching_rules": {"max_laptop_inches": "numeric_gte", "water_resistance": "ordered_gte", "text": "normalized_eq"},
            "catalog_context": json.loads(ctx.catalog_json),
        }
        meta["config_hash"] = digest(meta)
        conn.execute(
            "INSERT INTO allocation_runs(id, algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by, created_at, updated_at) "
            "VALUES(30, 'A', 'PROPOSED', ?, ?, ?, 'MANUAL', ?, ?, ?)",
            (snap.model_dump_json(), canonical(meta), canonical(solved.proposal.metrics), admin, T_HAND, T_HAND),
        )
        al_id = int(conn.execute("INSERT INTO allocation_lines(run_id, lot_id, request_line_id, quantity) VALUES(30, 21, 201, 3)").lastrowid)
        conn.execute("UPDATE allocation_runs SET status = 'APPROVED', approved_by = ?, approved_at = ? WHERE id = 30", (admin, T_HAND))
        conn.execute("INSERT INTO commitments(id, allocation_line_id, quantity, created_at, updated_at) VALUES(30, ?, 3, ?, ?)", (al_id, T_HAND, T_HAND))

        # Historical run #31 with missing config_json provenance -> INSUFFICIENT_EVIDENCE (evidence_complete=False)
        conn.execute(
            "INSERT INTO allocation_runs(id, algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by, created_at, updated_at) "
            "VALUES(31, 'A', 'PROPOSED', ?, '{}', '{}', 'MANUAL', ?, ?, ?)",
            (snap.model_dump_json(), admin, T_HAND, T_HAND),
        )

    app = create_g6_phase2_test_app(phase2_policy_loader=P_GF_LOADER)
    with TestClient(app) as client:
        cur_p = client.get(
            "/api/v3/phase2/admin/reasons",
            params={"item_type_id": "PENCIL"},
            headers={"Authorization": f"Bearer {tokens['admin']}"},
        )
        assert cur_p.status_code == 200
        by_id = {(x["entity_kind"], x["entity_id"]): x for x in cur_p.json()["items"]}
        assert by_id[("LOT", 21)]["reason_code"] == "AWAITING_CONFIRMATION"
        assert by_id[("LOT", 22)]["reason_code"] == "COMPETITION"
        assert by_id[("LOT", 22)]["evidence"]["competing_lines"] == 1
        assert by_id[("LOT", 22)]["evidence"]["competed_units"] == 3

        run_p = client.get(
            "/api/v3/phase2/admin/reasons",
            params={"run_id": 30, "entity_kind": "LOT"},
            headers={"Authorization": f"Bearer {tokens['admin']}"},
        ).json()
        run_by_id = {x["entity_id"]: x for x in run_p["items"]}
        assert run_by_id[22]["reason_code"] == "COMPETITION"

        inc_p = client.get(
            "/api/v3/phase2/admin/reasons",
            params={"run_id": 31},
            headers={"Authorization": f"Bearer {tokens['admin']}"},
        ).json()
        assert all(
            x["reason_code"] == "INSUFFICIENT_EVIDENCE" and x["evidence"]["evidence_complete"] is False
            for x in inc_p["items"]
        )

        # Missing run -> 404 ErrorDetail
        r404 = client.get(
            "/api/v3/phase2/admin/reasons",
            params={"run_id": 9999},
            headers={"Authorization": f"Bearer {tokens['admin']}"},
        )
        assert r404.status_code == 404
        assert r404.json()["detail"]["code"] == "RUN_NOT_FOUND"
