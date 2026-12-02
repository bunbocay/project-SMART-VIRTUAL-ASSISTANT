"""G6-01 & D2-05/D2-06 tests: Admin intake count gate, atomic rollback, legacy policy & search."""
from __future__ import annotations

from datetime import datetime, timezone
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
from app.v3.auth import token_hash
from app.v3.compatibility import POLICY_VERSION
from app.v3.contracts import DecisionIn, DonationReviewIn, LotIn
from app.v3.phase2.db_phase2 import get_phase2_db
from app.v3.phase2.g6_router import create_g6_phase2_test_app
from app.v3.phase2.intake_gate import build_line_snapshot_json
from app.v3.phase2.reconcile_phase2 import reconcile_phase2_database
from app.v3.result_service import ResultError, ResultService
from app.v3.review_service import ReviewError, ReviewService
from scripts.phase2_prepare_db import prepare

T0 = "2026-12-01T08:00:00Z"
T1 = "2026-12-02T05:00:00Z"


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=(32, 120, 200)).save(buf, format="PNG")
    return buf.getvalue()


def _write_evidence(conn: sqlite3.Connection, upload_dir: Path, line_id: int, revision: int = 1) -> None:
    upload_dir.mkdir(parents=True, exist_ok=True)
    raw = _make_png_bytes()
    key = f"line_{line_id}_r{revision}.png"
    (upload_dir / key).write_bytes(raw)
    conn.execute(
        "INSERT INTO donation_images(donation_line_id, revision, storage_key, mime_type, byte_size, sha256, created_at) "
        "VALUES(?, ?, ?, 'image/png', ?, ?, ?)",
        (line_id, revision, key, len(raw), hashlib.sha256(raw).hexdigest(), T0),
    )


def _record_count(
    conn: sqlite3.Connection,
    *,
    form_id: int,
    line_id: int,
    counted_quantity: int,
    admin_id: int,
    revision: int = 1,
    event_key: str | None = None,
    received_at: str = T1,
    recorded_at: str = T1,
    note: str = "Kiểm đếm tại kho",
) -> int:
    line = conn.execute("SELECT * FROM donation_lines WHERE id = ?", (line_id,)).fetchone()
    assert line is not None
    cur = conn.execute(
        "INSERT INTO p2_intake_counts("
        "donation_id, donation_line_id, item_type_id, subtype, line_snapshot_json, "
        "revision, declared_quantity, counted_quantity, checked_by, received_at, recorded_at, event_key, note"
        ") VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            form_id,
            line_id,
            line["item_type_id"],
            line["subtype"],
            build_line_snapshot_json(line),
            revision,
            int(line["quantity"]),
            counted_quantity,
            admin_id,
            received_at,
            recorded_at,
            event_key or f"cnt:{form_id}:{line_id}:r{revision}",
            note,
        ),
    )
    assert cur.lastrowid is not None
    return int(cur.lastrowid)


@pytest.fixture
def active_v4_env(tmp_path, monkeypatch):
    """Create a Phase 1 V3 DB with 1 legacy lot + 1 pending form, migrate via phase2_prepare_db, and activate."""
    v3_path = tmp_path / "source_v3.db"
    v4_path = tmp_path / "active_v4.db"
    upload_dir = tmp_path / "uploads"

    monkeypatch.setattr(v3_db, "DB_PATH", v3_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    v3_db.initialize()

    with v3_db.get_db(write=True) as conn:
        admin_id = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('admin_g6', 'Quản trị G6', 'synthetic-disabled', 'ADMIN')"
            ).lastrowid
        )
        donor_id = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('donor_alpha', 'Nguyễn Văn A', 'synthetic-disabled', 'DONOR')"
            ).lastrowid
        )
        rec_id = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('recipient_beta', 'Trần Thị B', 'synthetic-disabled', 'RECIPIENT')"
            ).lastrowid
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

        # Legacy approved donation + lot in Phase 1 before migration
        conn.execute(
            "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
            "VALUES(1, ?, 'PENDING_REVIEW', 1, ?, ?)",
            (donor_id, T0, T0),
        )
        conn.execute(
            "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity, approved_quantity) "
            "VALUES(1, 1, 1, 'NOTEBOOK', 'GRID', '{\"pages\":100,\"blank_pages\":100}', 'GOOD', 5, 5)"
        )
        _write_evidence(conn, upload_dir, line_id=1, revision=1)
        conn.execute(
            "INSERT INTO ai_assessments(donation_id, revision, status, provider, model, result_json, created_at) "
            "VALUES(1, 1, 'PASS', 'offline', 'synthetic', '{\"status\":\"PASS\",\"summary\":\"OK\",\"flags\":[]}', ?)",
            (T0,),
        )
        conn.execute(
            "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(1, 1, ?, 'ADMIN', 'APPROVED', 'Legacy Phase 1 approval', ?)",
            (admin_id, T0),
        )
        conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = 1", (T0,))
        conn.execute(
            "INSERT INTO inventory_lots(id, donation_line_id, item_type_id, subtype, attributes_json, condition, approved_quantity, created_at, updated_at) "
            "VALUES(1, 1, 'NOTEBOOK', 'GRID', '{\"pages\":100,\"blank_pages\":100}', 'GOOD', 5, ?, ?)",
            (T0, T0),
        )

        # Pending donation form #10 (declared 10 notebooks) for Phase 2 count gate testing
        conn.execute(
            "INSERT INTO donation_forms(id, donor_id, status, revision, created_at, updated_at) "
            "VALUES(10, ?, 'PENDING_REVIEW', 1, ?, ?)",
            (donor_id, T1, T1),
        )
        conn.execute(
            "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity) "
            "VALUES(10, 10, 1, 'NOTEBOOK', 'GRID', '{\"pages\":100,\"blank_pages\":100}', 'GOOD', 10)"
        )
        _write_evidence(conn, upload_dir, line_id=10, revision=1)
        conn.execute(
            "INSERT INTO ai_assessments(donation_id, revision, status, provider, model, result_json, created_at) "
            "VALUES(10, 1, 'PASS', 'offline', 'synthetic', '{\"status\":\"PASS\",\"summary\":\"OK\",\"flags\":[]}', ?)",
            (T1,),
        )

    prep = prepare(v3_path, v4_path)
    assert prep["legacy_lots"] == 1

    monkeypatch.setattr(v3_db, "DB_PATH", v4_path)
    with sqlite3.connect(v4_path) as raw_conn:
        raw_conn.execute(
            "UPDATE p2_meta SET state = 'ACTIVE', legacy_lot_policy = 'GRANDFATHER' WHERE id = 1"
        )
        raw_conn.commit()

    review_svc = ReviewService(
        inventory_service=g3_inventory,
        upload_dir=upload_dir,
        db_factory=get_phase2_db,
        clock=lambda: datetime(2026, 12, 2, 6, 0, 0, tzinfo=timezone.utc),
    )
    return {
        "v4_path": v4_path,
        "upload_dir": upload_dir,
        "admin_id": admin_id,
        "donor_id": donor_id,
        "recipient_id": rec_id,
        "review_svc": review_svc,
    }


def _notebook_lot(line_id: int = 10, qty: int = 8) -> LotIn:
    return LotIn(
        donation_line_id=line_id,
        item_type_id="NOTEBOOK",
        subtype="GRID",
        attributes={"pages": 100, "blank_pages": 100},
        condition="GOOD",
        expiry_date=None,
        quantity=qty,
    )


def test_approval_rejected_before_count_and_multi_line_partial_count(active_v4_env):
    svc: ReviewService = active_v4_env["review_svc"]
    admin_id = active_v4_env["admin_id"]
    donor_id = active_v4_env["donor_id"]

    # Non-admin actor rejected 403
    with pytest.raises(ReviewError) as role_exc:
        svc.review_donation(
            10,
            DonationReviewIn(revision=1, decision="APPROVED", reason="ok", lots=[_notebook_lot(10, 8)]),
            admin_id=donor_id,
        )
    assert role_exc.value.status_code == 403
    assert role_exc.value.code == "ROLE_NOT_PERMITTED"

    # Uncounted form rejected 409 COUNT_REQUIRED
    with pytest.raises(ReviewError) as uncounted_exc:
        svc.review_donation(
            10,
            DonationReviewIn(revision=1, decision="APPROVED", reason="ok", lots=[_notebook_lot(10, 8)]),
            admin_id=admin_id,
        )
    assert uncounted_exc.value.status_code == 409
    assert uncounted_exc.value.code == "COUNT_REQUIRED"

    # Add second line #11, count only line #10 -> still 409 COUNT_REQUIRED!
    with get_phase2_db(write=True) as conn:
        conn.execute(
            "INSERT INTO donation_lines(id, donation_id, line_order, item_type_id, subtype, attributes_json, condition, quantity) "
            "VALUES(11, 10, 2, 'ERASER', 'GENERAL', '{}', 'GOOD', 5)"
        )
        _write_evidence(conn, active_v4_env["upload_dir"], line_id=11, revision=1)
        _record_count(conn, form_id=10, line_id=10, counted_quantity=8, admin_id=admin_id)

    with pytest.raises(ReviewError) as partial_exc:
        svc.review_donation(
            10,
            DonationReviewIn(revision=1, decision="APPROVED", reason="ok", lots=[_notebook_lot(10, 8)]),
            admin_id=admin_id,
        )
    assert partial_exc.value.status_code == 409
    assert partial_exc.value.code == "COUNT_REQUIRED"

    # Count second line as 0 -> now approving 8 on line #10 and 0 on line #11 succeeds!
    with get_phase2_db(write=True) as conn:
        _record_count(conn, form_id=10, line_id=11, counted_quantity=0, admin_id=admin_id)

    approved = svc.review_donation(
        10,
        DonationReviewIn(revision=1, decision="APPROVED", reason="Chấp nhận phần đạt kiểm đếm", lots=[_notebook_lot(10, 8)]),
        admin_id=admin_id,
    )
    assert approved.status == "APPROVED"
    assert [(ln.id, ln.approved_quantity) for ln in approved.lines] == [(10, 8), (11, 0)]

    with get_phase2_db() as conn:
        avail = conn.execute(
            "SELECT sum(available_quantity) FROM v_inventory_quantities WHERE donation_line_id IN (10, 11)"
        ).fetchone()[0]
        assert avail == 8
        rep = reconcile_phase2_database(conn, require_active=True, upload_dir_override=active_v4_env["upload_dir"])
        assert rep.ok, rep.issues


def test_count_10_to_8_overapproval_zero_count_and_multi_lot_rollback(active_v4_env):
    svc: ReviewService = active_v4_env["review_svc"]
    admin_id = active_v4_env["admin_id"]

    with get_phase2_db(write=True) as conn:
        _record_count(conn, form_id=10, line_id=10, counted_quantity=8, admin_id=admin_id)

    # Approve 9 (> counted 8, <= declared 10) -> 422 APPROVAL_EXCEEDS_COUNT
    with pytest.raises(ReviewError) as over_exc:
        svc.review_donation(
            10,
            DonationReviewIn(revision=1, decision="APPROVED", reason="over", lots=[_notebook_lot(10, 9)]),
            admin_id=admin_id,
        )
    assert over_exc.value.status_code == 422
    assert over_exc.value.code == "APPROVAL_EXCEEDS_COUNT"

    # Multi-lot split summing to 9 (5 + 4 > 8) -> 422 APPROVAL_EXCEEDS_COUNT, zero lots created
    with pytest.raises(ReviewError) as split_over_exc:
        svc.review_donation(
            10,
            DonationReviewIn(
                revision=1,
                decision="APPROVED",
                reason="split over",
                lots=[_notebook_lot(10, 5), _notebook_lot(10, 4)],
            ),
            admin_id=admin_id,
        )
    assert split_over_exc.value.status_code == 422
    assert split_over_exc.value.code == "APPROVAL_EXCEEDS_COUNT"

    # Force port failure after review/form write to prove full transaction rollback while preserving count
    class FailingInventoryPort:
        def create_approved_lots(self, conn, donation_id, payload):
            conn.execute(
                "INSERT INTO inventory_lots(donation_line_id, item_type_id, subtype, attributes_json, condition, approved_quantity) "
                "VALUES(10, 'NOTEBOOK', 'GRID', '{\"pages\":100,\"blank_pages\":100}', 'GOOD', 5)"
            )
            raise RuntimeError("Simulated mid-split failure")

    failing_svc = ReviewService(
        inventory_service=FailingInventoryPort(),
        upload_dir=active_v4_env["upload_dir"],
        db_factory=get_phase2_db,
    )
    with pytest.raises(RuntimeError, match="Simulated mid-split failure"):
        failing_svc.review_donation(
            10,
            DonationReviewIn(
                revision=1,
                decision="APPROVED",
                reason="ok",
                lots=[_notebook_lot(10, 5), _notebook_lot(10, 3)],
            ),
            admin_id=admin_id,
        )

    with get_phase2_db() as conn:
        assert conn.execute("SELECT status FROM donation_forms WHERE id = 10").fetchone()[0] == "PENDING_REVIEW"
        assert conn.execute("SELECT count(*) FROM inventory_lots WHERE donation_line_id = 10").fetchone()[0] == 0
        assert conn.execute("SELECT counted_quantity FROM p2_intake_counts WHERE donation_id = 10").fetchone()[0] == 8

    # Valid multi-lot split 5 + 3 == 8 succeeds cleanly
    res = svc.review_donation(
        10,
        DonationReviewIn(
            revision=1,
            decision="APPROVED",
            reason="Chia 2 lô hợp lệ",
            lots=[_notebook_lot(10, 5), _notebook_lot(10, 3)],
        ),
        admin_id=admin_id,
    )
    assert res.status == "APPROVED"
    assert res.lines[0].approved_quantity == 8


def test_zero_count_and_needs_review_resubmit_requires_new_count(active_v4_env):
    svc: ReviewService = active_v4_env["review_svc"]
    admin_id = active_v4_env["admin_id"]

    with get_phase2_db(write=True) as conn:
        _record_count(conn, form_id=10, line_id=10, counted_quantity=0, admin_id=admin_id)

    # Zero count cannot APPROVED empty lots (422 LOTS_REQUIRED) or 1 lot (422 APPROVAL_EXCEEDS_COUNT)
    with pytest.raises(ReviewError) as empty_exc:
        svc.review_donation(
            10,
            DonationReviewIn(revision=1, decision="APPROVED", reason="empty", lots=[]),
            admin_id=admin_id,
        )
    assert empty_exc.value.status_code == 422
    assert empty_exc.value.code == "LOTS_REQUIRED"

    with pytest.raises(ReviewError) as one_exc:
        svc.review_donation(
            10,
            DonationReviewIn(revision=1, decision="APPROVED", reason="one", lots=[_notebook_lot(10, 1)]),
            admin_id=admin_id,
        )
    assert one_exc.value.status_code == 422
    assert one_exc.value.code == "APPROVAL_EXCEEDS_COUNT"

    # Admin marks NEEDS_REVIEW (D2-06); count history at rev 1 stays preserved
    reviewed = svc.review_donation(
        10,
        DonationReviewIn(revision=1, decision="NEEDS_REVIEW", reason="Sai lệch kiểm đếm, đề nghị chỉnh phiếu", lots=[]),
        admin_id=admin_id,
    )
    assert reviewed.status == "NEEDS_REVIEW"

    # Donor revises to revision 2 and resubmits -> rev 1 count MUST NOT satisfy rev 2!
    with get_phase2_db(write=True) as conn:
        conn.execute("UPDATE donation_forms SET revision = 2, status = 'PENDING_REVIEW' WHERE id = 10")
        _write_evidence(conn, active_v4_env["upload_dir"], line_id=10, revision=2)
        conn.execute(
            "INSERT INTO ai_assessments(donation_id, revision, status, provider, model, result_json, created_at) "
            "VALUES(10, 2, 'PASS', 'offline', 'synthetic', '{\"status\":\"PASS\",\"summary\":\"OK\",\"flags\":[]}', ?)",
            (T1,),
        )
        assert conn.execute("SELECT count(*) FROM p2_intake_counts WHERE donation_id = 10 AND revision = 1").fetchone()[0] == 1

    with pytest.raises(ReviewError) as rev2_exc:
        svc.review_donation(
            10,
            DonationReviewIn(revision=2, decision="APPROVED", reason="ok", lots=[_notebook_lot(10, 5)]),
            admin_id=admin_id,
        )
    assert rev2_exc.value.status_code == 409
    assert rev2_exc.value.code == "COUNT_REQUIRED"


def test_legacy_lot_policy_grandfather_vs_reverify_and_admin_search_http(active_v4_env):
    admin_id = active_v4_env["admin_id"]
    donor_id = active_v4_env["donor_id"]
    recipient_id = active_v4_env["recipient_id"]

    # Create valid sessions for Admin & Donor and test HTTP search + ErrorDetail envelope
    admin_tok = "admin-token-" + secrets.token_hex(8)
    donor_tok = "donor-token-" + secrets.token_hex(8)
    with get_phase2_db(write=True) as conn:
        conn.execute(
            "INSERT INTO sessions(token_hash, user_id, expires_at) VALUES(?, ?, '2099-01-01T00:00:00Z')",
            (token_hash(admin_tok), admin_id),
        )
        conn.execute(
            "INSERT INTO sessions(token_hash, user_id, expires_at) VALUES(?, ?, '2099-01-01T00:00:00Z')",
            (token_hash(donor_tok), donor_id),
        )

    app = create_g6_phase2_test_app(include_coowned_search=True)
    with TestClient(app) as client:
        # Unauthenticated -> 401 ErrorDetail
        r401 = client.get("/api/v3/phase2/admin/donations/search")
        assert r401.status_code == 401
        assert set(r401.json()["detail"]) == {"code", "message", "field_paths"}

        # Wrong role -> 403 ErrorDetail
        r403 = client.get(
            "/api/v3/phase2/admin/donations/search",
            headers={"Authorization": f"Bearer {donor_tok}"},
        )
        assert r403.status_code == 403
        assert r403.json()["detail"]["code"] == "ROLE_NOT_PERMITTED"

        # Exact ID search & wildcard-escape search
        r200 = client.get(
            "/api/v3/phase2/admin/donations/search",
            params={"q": "10", "status": "PENDING_REVIEW"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r200.status_code == 200
        body = r200.json()
        assert body["total"] == 1
        assert body["items"][0]["donation_id"] == 10
        assert body["items"][0]["item_type_ids"] == ["NOTEBOOK"]

        # Wildcard injection '%' in q does not match everything when name lacks literal '%'
        r_wild = client.get(
            "/api/v3/phase2/admin/donations/search",
            params={"q": "%"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_wild.status_code == 200
        assert r_wild.json()["total"] == 0

        # Unpaired date filter -> 422 ErrorDetail
        r422 = client.get(
            "/api/v3/phase2/admin/donations/search",
            params={"from_utc": T0},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r422.status_code == 422
        assert r422.json()["detail"]["code"] == "UNPAIRED_DATE_FILTER"

    # Verify REVERIFY blocks legacy lot #1 during ResultService.decide_run
    from app.v3.allocation_engine import solve
    from app.v3.allocation_service import canonical, context_json, digest, state_hash
    from app.v3.compatibility import MIN_NUMERIC, seed_context
    from app.v3.contracts import Demand, RunIn, Snapshot, Supply

    ctx = seed_context(min_expiry_days=7)
    snap = Snapshot(
        as_of="2026-12-02T05:00:00Z",
        items=[
            Supply(
                lot_id=1,
                item_type_id="NOTEBOOK",
                subtype="GRID",
                attributes={"pages": 100, "blank_pages": 100},
                condition="GOOD",
                expiry_date=None,
                quantity=5,
            )
        ],
        requests=[
            Demand(
                request_id=1,
                request_line_id=1,
                line_order=1,
                approved_at=T0,
                item_type_id="NOTEBOOK",
                subtype=None,
                requirements={},
                min_condition="USABLE",
                quantity=2,
            )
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

    with get_phase2_db(write=True) as conn:
        conn.execute(
            "INSERT INTO request_forms(id, recipient_id, purpose, status, revision, created_at, updated_at) "
            "VALUES(1, ?, 'Học tập', 'NEEDS_REVIEW', 1, ?, ?)",
            (recipient_id, T0, T0),
        )
        conn.execute(
            "INSERT INTO request_lines(id, request_id, line_order, item_type_id, requirements_json, min_condition, quantity, approved_quantity, token_cost) "
            "VALUES(1, 1, 1, 'NOTEBOOK', '{}', 'USABLE', 2, 2, 1)"
        )
        conn.execute(
            "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
            "VALUES(1, 1, ?, 'ADMIN', 'APPROVED', 'ok', ?)",
            (admin_id, T0),
        )
        conn.execute(
            "UPDATE request_forms SET status = 'APPROVED', approved_at = ? WHERE id = 1",
            (T0,),
        )
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
            "VALUES(1, 'HOLD', 2, 'hold:1', '2026-12', ?)",
            (T0,),
        )
        conn.execute(
            "INSERT INTO allocation_runs(id, algorithm, status, snapshot_json, config_json, metrics_json, triggered_by, created_by, created_at, updated_at) "
            "VALUES(1, 'A', 'PROPOSED', ?, ?, ?, 'MANUAL', ?, ?, ?)",
            (snap.model_dump_json(), canonical(meta), canonical(solved.proposal.metrics), admin_id, T1, T1),
        )
        conn.execute(
            "INSERT INTO allocation_lines(run_id, lot_id, request_line_id, quantity) VALUES(1, 1, 1, 2)"
        )
        conn.execute("UPDATE p2_meta SET legacy_lot_policy = 'REVERIFY' WHERE id = 1")

    res_svc = ResultService(
        db_factory=get_phase2_db,
        clock=lambda: datetime(2026, 12, 2, 6, 0, 0, tzinfo=timezone.utc),
    )
    with pytest.raises(ResultError) as stale_exc:
        res_svc.decide_run(1, DecisionIn(decision="APPROVED", reason="test reverify"), admin_id=admin_id)
    assert stale_exc.value.status_code == 409
    assert stale_exc.value.code == "STALE_SUPPLY"
    with get_phase2_db() as conn:
        assert conn.execute("SELECT status FROM allocation_runs WHERE id = 1").fetchone()[0] == "STALE"
