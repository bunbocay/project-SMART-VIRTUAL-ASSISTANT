"""G3-04 inventory count gate, G6 ReviewService coordination, and D2-06 revision/recount flow."""
from __future__ import annotations

import functools
import io
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image
import pytest

from app.v3 import database as v3_db
from app.v3 import donation_media as media
from app.v3 import donation_service as dsvc
from app.v3 import inventory_service as isvc
from app.v3.compatibility import POLICY_VERSION
from app.v3.contracts import Assessment, DonationIn, DonationLineIn, DonationReviewIn, LotIn
from app.v3.phase2.contracts import IntakeCountIn
from app.v3.phase2.db_phase2 import get_phase2_db
from _g3_seed import test_loader as fixture_loader
from app.v3.request_service import G4RequestService
from app.v3.phase2.g3_intake_count import record_count
from app.v3.phase2.g3_intake_read import load_admin_intake, load_owner_intake
from app.v3.phase2.g3_inventory_breakdown import load_lot_breakdowns
from app.v3.phase2.reconcile_phase2 import reconcile_phase2_database
from app.v3.review_service import ReviewError, ReviewService
from app.v3.service_errors import ServiceError
from scripts.phase2_prepare_db import prepare

T0 = "2026-12-01T08:00:00Z"
NOW_COUNT = "2026-12-03T06:00:00.000000Z"


def _make_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (12, 12), color=(40, 140, 90)).save(buf, format="PNG")
    return buf.getvalue()


def _notebook_line(qty: int = 10, subtype: str = "GRID") -> DonationLineIn:
    return DonationLineIn(
        item_type_id="NOTEBOOK",
        subtype=subtype,
        attributes={"pages": 100, "blank_pages": 100},
        quantity=qty,
        condition="GOOD",
        expiry_date=None,
    )


def _eraser_line(qty: int = 5) -> DonationLineIn:
    return DonationLineIn(
        item_type_id="ERASER",
        subtype="GENERAL",
        attributes={},
        quantity=qty,
        condition="GOOD",
        expiry_date=None,
    )


def _notebook_lot(line_id: int, qty: int, subtype: str = "GRID") -> LotIn:
    return LotIn(
        donation_line_id=line_id,
        item_type_id="NOTEBOOK",
        subtype=subtype,
        attributes={"pages": 100, "blank_pages": 100},
        condition="GOOD",
        expiry_date=None,
        quantity=qty,
    )


def _upload_and_submit(v4_path: Path, donor_id: int, form_id: int) -> None:
    png = _make_png()
    mime = media.detect_mime(png)
    media.verify_image(png, mime)
    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        form = dsvc.load_form(conn, form_id, donor_id)
        line_ids = [ln.id for ln in dsvc.to_out(conn, form).lines]
        revision = form["revision"]
    for lid in line_ids:
        key, sha = media.store(png, mime)
        with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
            dsvc.add_image(conn, donor_id, form_id, lid, mime, len(png), sha, key, expected_revision=revision)

    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        rev, _, _, attempt = dsvc.begin_submit(conn, donor_id, form_id)
    assessment = Assessment(status="PASS", summary="Hợp lệ", flags=[])
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        dsvc.finish_submit(conn, donor_id, form_id, rev, assessment, "offline", "synthetic", attempt)


@pytest.fixture()
def v4_env(tmp_path: Path, monkeypatch):
    v3_path = tmp_path / "source_v3.db"
    v4_path = tmp_path / "active_v4.db"
    upload_dir = tmp_path / "uploads"

    monkeypatch.setattr(v3_db, "DB_PATH", v3_path)
    monkeypatch.setattr(media, "UPLOAD_DIR", upload_dir)
    v3_db.initialize()

    with v3_db.get_db(write=True) as conn:
        admin_id = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('admin_g3', 'Quản trị G3', 'x', 'ADMIN')"
            ).lastrowid
        )
        donor_id = int(
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, role) "
                "VALUES('donor_g3', 'Người cho G3', 'x', 'DONOR')"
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

    prep = prepare(v3_path, v4_path)
    assert prep["state"] == "PREPARED"

    monkeypatch.setattr(v3_db, "DB_PATH", v4_path)
    with sqlite3.connect(v4_path) as conn:
        conn.execute("UPDATE p2_meta SET state = 'ACTIVE', legacy_lot_policy = 'GRANDFATHER' WHERE id = 1")
        conn.commit()

    db_factory = functools.partial(get_phase2_db, db_path=v4_path, policy_loader=fixture_loader)
    review_svc = ReviewService(
        inventory_service=isvc,
        phase2_policy_loader=fixture_loader,
        request_service=G4RequestService(phase2_policy_loader=fixture_loader),
        upload_dir=upload_dir,
        db_factory=db_factory,
        clock=lambda: datetime(2026, 12, 3, 6, 0, 0, tzinfo=timezone.utc),
    )
    return {
        "v4_path": v4_path,
        "upload_dir": upload_dir,
        "admin_id": admin_id,
        "donor_id": donor_id,
        "review_svc": review_svc,
    }


def _create_pending_form(v4_path: Path, donor_id: int, lines: list[DonationLineIn]) -> tuple[int, list[int]]:
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        form_id = dsvc.create_draft(conn, donor_id, DonationIn(lines=lines))
    _upload_and_submit(v4_path, donor_id, form_id)
    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        out = dsvc.to_out(conn, dsvc.load_form(conn, form_id))
        return form_id, [ln.id for ln in out.lines]


def test_direct_inventory_port_enforces_count_gate_and_partial_approval(v4_env):
    v4_path = v4_env["v4_path"]
    admin_id = v4_env["admin_id"]
    donor_id = v4_env["donor_id"]

    form_id, (line_id,) = _create_pending_form(v4_path, donor_id, [_notebook_line(10)])

    # Even if p2_form_count_guard were absent/bypassed, inventory_service itself refuses uncounted APPROVED form (409)
    with pytest.raises(ServiceError) as no_count_exc:
        with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
            conn.execute("DROP TRIGGER p2_form_count_guard")
            conn.execute(
                "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason) "
                "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'direct-test')",
                (form_id, admin_id),
            )
            conn.execute("UPDATE donation_lines SET approved_quantity = 8 WHERE id = ?", (line_id,))
            conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?", (NOW_COUNT, form_id))
            isvc.create_approved_lots(
                conn,
                form_id,
                DonationReviewIn(revision=1, decision="APPROVED", reason="ok", lots=[_notebook_lot(line_id, 8)]),
            )
    assert no_count_exc.value.status == 409

    # Record count = 8
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        record_count(
            conn,
            actor_id=admin_id,
            form_id=form_id,
            line_id=line_id,
            payload=IntakeCountIn(
                event_key=f"cnt-{form_id}-{line_id}-r1",
                revision=1,
                counted_quantity=8,
                received_at="2026-12-03T05:00:00Z",
                note="",
            ),
            now_utc=NOW_COUNT,
        )

    # Direct port rejects lot quantity 9 > counted 8 (even when form/line approved_quantity is 8 <= counted)
    with pytest.raises(ServiceError) as over_exc:
        with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
            conn.execute(
                "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason) "
                "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'direct-over')",
                (form_id, admin_id),
            )
            conn.execute("UPDATE donation_lines SET approved_quantity = 8 WHERE id = ?", (line_id,))
            conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?", (NOW_COUNT, form_id))
            isvc.create_approved_lots(
                conn,
                form_id,
                DonationReviewIn(revision=1, decision="APPROVED", reason="over", lots=[_notebook_lot(line_id, 9)]),
            )
    assert over_exc.value.status == 422

    # Direct port accepts approving LESS than count (6 <= 8) split across 2 lots (4 + 2)
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        conn.execute(
            "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason) "
            "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'direct-partial')",
            (form_id, admin_id),
        )
        conn.execute("UPDATE donation_lines SET approved_quantity = 6 WHERE id = ?", (line_id,))
        conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?", (NOW_COUNT, form_id))
        lot_ids = isvc.create_approved_lots(
            conn,
            form_id,
            DonationReviewIn(
                revision=1,
                decision="APPROVED",
                reason="Duyệt 6/8 sau kiểm tra chất lượng",
                lots=[_notebook_lot(line_id, 4), _notebook_lot(line_id, 2)],
            ),
        )
    assert len(lot_ids) == 2

    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        breakdowns = load_lot_breakdowns(conn)
        assert sum(b.approved for b in breakdowns) == 6
        assert sum(b.available for b in breakdowns) == 6
        assert all(b.reconciles() for b in breakdowns)


def test_direct_inventory_port_rejects_empty_lots_when_counted_zero(v4_env):
    v4_path = v4_env["v4_path"]
    admin_id = v4_env["admin_id"]
    donor_id = v4_env["donor_id"]

    form_id, (line_id,) = _create_pending_form(v4_path, donor_id, [_notebook_line(10)])
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        record_count(
            conn,
            actor_id=admin_id,
            form_id=form_id,
            line_id=line_id,
            payload=IntakeCountIn(
                event_key=f"cnt-{form_id}-{line_id}-zero",
                revision=1,
                counted_quantity=0,
                received_at="2026-12-03T05:00:00Z",
                note="Không nhận được hàng",
            ),
            now_utc=NOW_COUNT,
        )

    with pytest.raises(ServiceError) as empty_exc:
        with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
            conn.execute(
                "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason) "
                "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'empty')",
                (form_id, admin_id),
            )
            conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?", (NOW_COUNT, form_id))
            isvc.create_approved_lots(
                conn,
                form_id,
                DonationReviewIn(revision=1, decision="APPROVED", reason="empty", lots=[]),
            )
    assert empty_exc.value.status == 422


def test_d2_06_needs_review_revise_remove_line_resubmit_recount_and_approve(v4_env):
    """Full D2-06 flow using real donation_service + record_count + ReviewService + inventory_service."""
    v4_path = v4_env["v4_path"]
    admin_id = v4_env["admin_id"]
    donor_id = v4_env["donor_id"]
    review_svc: ReviewService = v4_env["review_svc"]

    # 1. Donor submits 2-line form at rev 1: 10 notebooks + 5 erasers
    form_id, (line_nb, line_er) = _create_pending_form(
        v4_path, donor_id, [_notebook_line(10), _eraser_line(5)]
    )

    # 2. Admin records rev 1 counts (8 notebooks, 0 erasers)
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        c1 = record_count(
            conn,
            actor_id=admin_id,
            form_id=form_id,
            line_id=line_nb,
            payload=IntakeCountIn(
                event_key="d206-r1-nb",
                revision=1,
                counted_quantity=8,
                received_at="2026-12-03T04:00:00Z",
                note="Thiếu 2 quyển",
            ),
            now_utc=NOW_COUNT,
        )
        c2 = record_count(
            conn,
            actor_id=admin_id,
            form_id=form_id,
            line_id=line_er,
            payload=IntakeCountIn(
                event_key="d206-r1-er",
                revision=1,
                counted_quantity=0,
                received_at="2026-12-03T04:00:00Z",
                note="Không mang tẩy",
            ),
            now_utc=NOW_COUNT,
        )
    assert (c1.counted_quantity, c2.counted_quantity) == (8, 0)

    # 3. Admin sends back to NEEDS_REVIEW per D2-06 (count records preserved, 0 lots created)
    reviewed = review_svc.review_donation(
        form_id,
        DonationReviewIn(
            revision=1,
            decision="NEEDS_REVIEW",
            reason="Cập nhật lại số lượng thực tế và bỏ dòng không mang",
            lots=[],
        ),
        admin_id=admin_id,
    )
    assert reviewed.status == "NEEDS_REVIEW"

    # 4. Donor tries to drop line 2 (which already has photos) -> 409; keeps 1 line only when without photos?
    # Note: G3-R1-03 keeps lines with photos, so Donor updates line 2? Wait: revise to 1 line is blocked
    # if line 2 has photos, so Donor updates quantities on both lines (8 notebooks, 3 erasers) -> rev 2.
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        dsvc.revise_draft(
            conn,
            donor_id,
            form_id,
            DonationIn(lines=[_notebook_line(8), _eraser_line(3)]),
        )
    _upload_and_submit(v4_path, donor_id, form_id)

    # 5. At rev 2, old rev 1 counts MUST NOT appear on admin/owner intake or pass approval gate
    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        admin_view = load_admin_intake(conn, form_id=form_id)
        owner_view = load_owner_intake(conn, owner_id=donor_id, form_id=form_id)
        assert admin_view.revision == 2
        assert all(ln.count is None for ln in admin_view.lines)
        assert owner_view.revision == 2
        assert all(ln.counted_quantity is None for ln in owner_view.lines)
        # Historical rev 1 counts remain immutable in p2_intake_counts
        assert (
            conn.execute(
                "SELECT count(*) FROM p2_intake_counts WHERE donation_id = ? AND revision = 1",
                (form_id,),
            ).fetchone()[0]
            == 2
        )

    with pytest.raises(ReviewError) as uncounted_r2:
        review_svc.review_donation(
            form_id,
            DonationReviewIn(revision=2, decision="APPROVED", reason="ok", lots=[_notebook_lot(line_nb, 8)]),
            admin_id=admin_id,
        )
    assert uncounted_r2.value.status_code == 409
    assert uncounted_r2.value.code == "COUNT_REQUIRED"

    # 6. Admin recounts rev 2 (8 notebooks, 3 erasers), then approves 7 notebooks + 0 erasers (approved <= count)
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        record_count(
            conn,
            actor_id=admin_id,
            form_id=form_id,
            line_id=line_nb,
            payload=IntakeCountIn(
                event_key="d206-r2-nb",
                revision=2,
                counted_quantity=8,
                received_at="2026-12-03T05:30:00Z",
                note="Đủ 8 quyển",
            ),
            now_utc=NOW_COUNT,
        )
        record_count(
            conn,
            actor_id=admin_id,
            form_id=form_id,
            line_id=line_er,
            payload=IntakeCountIn(
                event_key="d206-r2-er",
                revision=2,
                counted_quantity=3,
                received_at="2026-12-03T05:30:00Z",
                note="Đủ 3 cục tẩy",
            ),
            now_utc=NOW_COUNT,
        )

    # Approve 7 notebooks (< counted 8) across 2 lots (4 + 3) and 0 erasers (< counted 3)
    approved = review_svc.review_donation(
        form_id,
        DonationReviewIn(
            revision=2,
            decision="APPROVED",
            reason="Duyệt sau kiểm đếm lại revision 2",
            lots=[_notebook_lot(line_nb, 4), _notebook_lot(line_nb, 3)],
        ),
        admin_id=admin_id,
    )
    assert approved.status == "APPROVED"
    assert [(ln.id, ln.approved_quantity) for ln in approved.lines] == [(line_nb, 7), (line_er, 0)]

    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        owner_after = load_owner_intake(conn, owner_id=donor_id, form_id=form_id)
        by_id = {ln.donation_line_id: ln for ln in owner_after.lines}
        assert (by_id[line_nb].declared_quantity, by_id[line_nb].counted_quantity, by_id[line_nb].approved_quantity) == (8, 8, 7)
        assert (by_id[line_er].declared_quantity, by_id[line_er].counted_quantity, by_id[line_er].approved_quantity) == (3, 3, 0)
        breakdowns = load_lot_breakdowns(conn)
        assert len(breakdowns) == 2
        assert sum(b.available for b in breakdowns) == 7
        rep = reconcile_phase2_database(conn, require_active=True, upload_dir_override=v4_env["upload_dir"])
        assert rep.ok, rep.issues


def test_review_rejection_preserves_count_record_with_zero_lots(v4_env):
    v4_path = v4_env["v4_path"]
    admin_id = v4_env["admin_id"]
    donor_id = v4_env["donor_id"]
    review_svc: ReviewService = v4_env["review_svc"]

    form_id, (line_id,) = _create_pending_form(v4_path, donor_id, [_notebook_line(10)])
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        record_count(
            conn,
            actor_id=admin_id,
            form_id=form_id,
            line_id=line_id,
            payload=IntakeCountIn(
                event_key=f"cnt-rej-{form_id}",
                revision=1,
                counted_quantity=0,
                received_at="2026-12-03T05:00:00Z",
                note="Hàng hỏng toàn bộ",
            ),
            now_utc=NOW_COUNT,
        )

    rejected = review_svc.review_donation(
        form_id,
        DonationReviewIn(revision=1, decision="REJECTED", reason="Toàn bộ hàng không đạt chuẩn", lots=[]),
        admin_id=admin_id,
    )
    assert rejected.status == "REJECTED"
    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        assert conn.execute("SELECT count(*) FROM inventory_lots WHERE donation_line_id = ?", (line_id,)).fetchone()[0] == 0
        row = conn.execute("SELECT counted_quantity, revision FROM p2_intake_counts WHERE donation_id = ?", (form_id,)).fetchone()
        assert tuple(row) == (0, 1)


def test_d2_06_revise_draft_line_removal_guard_and_count_history_preservation(v4_env):
    """Verify G3-R1-03 photo guard on line drop and immutable count snapshot when an unphotographed line is removed."""
    v4_path = v4_env["v4_path"]
    admin_id = v4_env["admin_id"]
    donor_id = v4_env["donor_id"]

    # Part A: when line 2 has photos (submitted flow), revise_draft refuses dropping it (409)
    form_a, (line_a1, line_a2) = _create_pending_form(v4_path, donor_id, [_notebook_line(10), _eraser_line(5)])
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        record_count(
            conn,
            actor_id=admin_id,
            form_id=form_a,
            line_id=line_a2,
            payload=IntakeCountIn(
                event_key="guard-drop-a2",
                revision=1,
                counted_quantity=0,
                received_at="2026-12-03T05:00:00Z",
                note="",
            ),
            now_utc=NOW_COUNT,
        )
        conn.execute("UPDATE donation_forms SET status = 'NEEDS_REVIEW' WHERE id = ?", (form_a,))
    with pytest.raises(ServiceError) as drop_exc:
        with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
            dsvc.revise_draft(conn, donor_id, form_a, DonationIn(lines=[_notebook_line(8)]))
    assert drop_exc.value.status == 409

    # Part B: a counted line without photos (synthetic transition) dropped via revise_draft
    # removes the live donation_lines row while keeping p2_intake_counts + snapshot intact.
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        form_b = dsvc.create_draft(conn, donor_id, DonationIn(lines=[_notebook_line(10), _eraser_line(5)]))
        lines_b = dsvc.to_out(conn, dsvc.load_form(conn, form_b)).lines
        line_b1, line_b2 = lines_b[0].id, lines_b[1].id
        conn.execute("UPDATE donation_forms SET status = 'PENDING_REVIEW' WHERE id = ?", (form_b,))
        record_count(
            conn,
            actor_id=admin_id,
            form_id=form_b,
            line_id=line_b1,
            payload=IntakeCountIn(
                event_key="drop-b1-r1",
                revision=1,
                counted_quantity=8,
                received_at="2026-12-03T05:00:00Z",
                note="",
            ),
            now_utc=NOW_COUNT,
        )
        record_count(
            conn,
            actor_id=admin_id,
            form_id=form_b,
            line_id=line_b2,
            payload=IntakeCountIn(
                event_key="drop-b2-r1",
                revision=1,
                counted_quantity=0,
                received_at="2026-12-03T05:00:00Z",
                note="Bỏ dòng tẩy",
            ),
            now_utc=NOW_COUNT,
        )
        conn.execute("UPDATE donation_forms SET status = 'NEEDS_REVIEW' WHERE id = ?", (form_b,))
        dsvc.revise_draft(conn, donor_id, form_b, DonationIn(lines=[_notebook_line(8)]))

    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        assert conn.execute("SELECT id FROM donation_lines WHERE id = ?", (line_b2,)).fetchone() is None
        hist = conn.execute(
            "SELECT donation_line_id, declared_quantity, counted_quantity, line_snapshot_json "
            "FROM p2_intake_counts WHERE donation_id = ? AND revision = 1 ORDER BY donation_line_id",
            (form_b,),
        ).fetchall()
        assert len(hist) == 2
        assert hist[1]["donation_line_id"] == line_b2
        assert (hist[1]["declared_quantity"], hist[1]["counted_quantity"]) == (5, 0)
        assert json.loads(hist[1]["line_snapshot_json"])["item_type_id"] == "ERASER"

        admin_r2 = load_admin_intake(conn, form_id=form_b)
        owner_r2 = load_owner_intake(conn, owner_id=donor_id, form_id=form_b)
        assert admin_r2.revision == 2 and len(admin_r2.lines) == 1 and admin_r2.lines[0].count is None
        assert owner_r2.revision == 2 and len(owner_r2.lines) == 1 and owner_r2.lines[0].counted_quantity is None


# ---- G3-04 rollback: a failed approval writes no lot and no review (same transaction) ----

def _record_count_rb(v4_path: Path, admin_id: int, form_id: int, line_id: int, counted: int) -> None:
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        record_count(
            conn,
            actor_id=admin_id,
            form_id=form_id,
            line_id=line_id,
            payload=IntakeCountIn(
                event_key=f"cnt-rb-{form_id}-{line_id}",
                revision=1,
                counted_quantity=counted,
                received_at="2026-12-03T05:00:00Z",
                note="",
            ),
            now_utc=NOW_COUNT,
        )


def _approve_in_open_txn(conn, admin_id: int, form_id: int, line_id: int, approved: int) -> None:
    conn.execute(
        "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason) "
        "VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'rollback-test')",
        (form_id, admin_id),
    )
    conn.execute("UPDATE donation_lines SET approved_quantity = ? WHERE id = ?", (approved, line_id))
    conn.execute("UPDATE donation_forms SET status = 'APPROVED', approved_at = ? WHERE id = ?", (NOW_COUNT, form_id))


def _leftovers(v4_path: Path, form_id: int) -> tuple[int, int, str]:
    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        lots = conn.execute(
            "SELECT count(*) FROM inventory_lots l JOIN donation_lines d ON d.id = l.donation_line_id "
            "WHERE d.donation_id = ?",
            (form_id,),
        ).fetchone()[0]
        reviews = conn.execute(
            "SELECT count(*) FROM review_records WHERE donation_id = ? AND decision = 'APPROVED'",
            (form_id,),
        ).fetchone()[0]
        status = conn.execute("SELECT status FROM donation_forms WHERE id = ?", (form_id,)).fetchone()[0]
    return int(lots), int(reviews), str(status)


def test_lot_split_mismatch_refuses_before_any_write_and_rolls_back_review(v4_env):
    v4_path = v4_env["v4_path"]
    admin_id = v4_env["admin_id"]
    donor_id = v4_env["donor_id"]
    form_id, (line_id,) = _create_pending_form(v4_path, donor_id, [_notebook_line(10)])
    _record_count_rb(v4_path, admin_id, form_id, line_id, counted=8)

    # Lots 4 + 5 = 9 do not match approved 8: refused before any lot row is inserted.
    with pytest.raises(ServiceError) as exc:
        with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
            _approve_in_open_txn(conn, admin_id, form_id, line_id, approved=8)
            isvc.create_approved_lots(
                conn,
                form_id,
                DonationReviewIn(
                    revision=1,
                    decision="APPROVED",
                    reason="split-mismatch",
                    lots=[_notebook_lot(line_id, 4), _notebook_lot(line_id, 5)],
                ),
            )
    assert exc.value.status == 422
    # Review, status change and line quantity from the same transaction are all gone.
    assert _leftovers(v4_path, form_id) == (0, 0, "PENDING_REVIEW")

    # The same approval succeeds afterwards: nothing was left behind to conflict with it.
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        _approve_in_open_txn(conn, admin_id, form_id, line_id, approved=8)
        lot_ids = isvc.create_approved_lots(
            conn,
            form_id,
            DonationReviewIn(
                revision=1,
                decision="APPROVED",
                reason="retry",
                lots=[_notebook_lot(line_id, 4), _notebook_lot(line_id, 4)],
            ),
        )
    assert len(lot_ids) == 2


def test_database_failure_between_lot_inserts_rolls_back_every_lot(v4_env):
    v4_path = v4_env["v4_path"]
    admin_id = v4_env["admin_id"]
    donor_id = v4_env["donor_id"]
    form_id, (line_id,) = _create_pending_form(v4_path, donor_id, [_notebook_line(10)])
    _record_count_rb(v4_path, admin_id, form_id, line_id, counted=8)

    # Synthetic fault: the second lot insert aborts after the first one has been written.
    # inventory_service wraps DB rejections as ServiceError 409.
    with pytest.raises(ServiceError) as exc:
        with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
            conn.execute(
                "CREATE TRIGGER g3_test_fail_second_lot BEFORE INSERT ON inventory_lots "
                "WHEN (SELECT count(*) FROM inventory_lots) >= 1 "
                "BEGIN SELECT RAISE(ABORT, 'SYNTHETIC_SECOND_LOT'); END"
            )
            _approve_in_open_txn(conn, admin_id, form_id, line_id, approved=8)
            isvc.create_approved_lots(
                conn,
                form_id,
                DonationReviewIn(
                    revision=1,
                    decision="APPROVED",
                    reason="mid-insert-fault",
                    lots=[_notebook_lot(line_id, 4), _notebook_lot(line_id, 4)],
                ),
            )
    assert exc.value.status == 409
    # The first lot, the review, the status change and the fault trigger are all rolled back.
    assert _leftovers(v4_path, form_id) == (0, 0, "PENDING_REVIEW")
    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        triggers = conn.execute(
            "SELECT count(*) FROM sqlite_master WHERE type = 'trigger' AND name = 'g3_test_fail_second_lot'"
        ).fetchone()[0]
    assert triggers == 0

    # Retry without the fault: both lots are created and the inventory reconciles.
    with get_phase2_db(write=True, db_path=v4_path, policy_loader=fixture_loader) as conn:
        _approve_in_open_txn(conn, admin_id, form_id, line_id, approved=8)
        lot_ids = isvc.create_approved_lots(
            conn,
            form_id,
            DonationReviewIn(
                revision=1,
                decision="APPROVED",
                reason="retry",
                lots=[_notebook_lot(line_id, 4), _notebook_lot(line_id, 4)],
            ),
        )
    assert len(lot_ids) == 2
    with get_phase2_db(db_path=v4_path, policy_loader=fixture_loader) as conn:
        breakdowns = load_lot_breakdowns(conn)
    assert sum(b.approved for b in breakdowns) == 8
    assert all(b.reconciles() for b in breakdowns)
