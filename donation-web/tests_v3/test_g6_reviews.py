import hashlib
import json
import struct
import zlib

import pytest


def _make_valid_png() -> bytes:
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\xff\xff")
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


_MINIMAL_PNG = _make_valid_png()
from fastapi.testclient import TestClient

import app.v3.database as db_mod
from app.v3.auth import create_admin, utc
from app.v3.contracts import DonationReviewIn, LotIn
from app.v3.database import get_db
from app.v3.review_service import LocalInventoryPortAdapter, ReviewService
from main import app


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setattr(db_mod, "DB_PATH", tmp_path / "test_g6_reviews.db")
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("F6U_V3_UPLOAD_DIR", str(upload_dir))
    try:
        import app.v3.donation_media as media_mod
        monkeypatch.setattr(media_mod, "UPLOAD_DIR", upload_dir)
    except ImportError:
        pass
    db_mod.initialize()
    create_admin("admin_g6", "Admin G6", "AdminPass123!")

    from app.v3.request_service import request_service as g4_request_service
    from app.v3.routers.admin import configure_g6_services, get_review_service

    prev_review_svc = get_review_service()
    configure_g6_services(
        review_service=ReviewService(
            inventory_service=LocalInventoryPortAdapter(),
            request_service=g4_request_service,
            upload_dir=upload_dir,
        )
    )
    try:
        with TestClient(app) as client:
            r_d = client.post(
                "/api/v3/auth/register",
                json={"username": "donor_g6", "display_name": "Donor G6", "password": "DonorPass123!", "role": "DONOR"},
            )
            assert r_d.status_code == 201
            r_r = client.post(
                "/api/v3/auth/register",
                json={
                    "username": "recip_g6",
                    "display_name": "Recipient G6",
                    "password": "RecipPass123!",
                    "role": "RECIPIENT",
                },
            )
            assert r_r.status_code == 201

            def login(username, password):
                res = client.post("/api/v3/auth/login", json={"username": username, "password": password})
                assert res.status_code == 200
                return {"Authorization": f"Bearer {res.json()['access_token']}"}, res.json()["user"]["id"]

            admin_hdr, admin_id = login("admin_g6", "AdminPass123!")
            donor_hdr, donor_id = login("donor_g6", "DonorPass123!")
            recip_hdr, recip_id = login("recip_g6", "RecipPass123!")

            yield {
                "client": client,
                "admin_hdr": admin_hdr,
                "admin_id": admin_id,
                "donor_hdr": donor_hdr,
                "donor_id": donor_id,
                "recip_hdr": recip_hdr,
                "recip_id": recip_id,
            }
    finally:
        configure_g6_services(review_service=prev_review_svc)


def _seed_donation(
    donor_id: int,
    *,
    status: str = "PENDING_REVIEW",
    revision: int = 1,
    lines: list[dict],
    assessment_status: str | None = "PASS",
    attach_images: bool = True,
) -> tuple[int, list[int]]:
    with get_db(write=True) as conn:
        form_id = int(
            conn.execute(
                "INSERT INTO donation_forms(donor_id, status, revision) VALUES(?, ?, ?)",
                (donor_id, status, revision),
            ).lastrowid
        )
        line_ids = []
        for idx, line in enumerate(lines, start=1):
            lid = int(
                conn.execute(
                    "INSERT INTO donation_lines("
                    "donation_id, line_order, item_type_id, subtype, attributes_json, condition, expiry_date, quantity"
                    ") VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        form_id,
                        idx,
                        line["item_type_id"],
                        line["subtype"],
                        json.dumps(line.get("attributes", {})),
                        line["condition"],
                        line.get("expiry_date"),
                        line["quantity"],
                    ),
                ).lastrowid
            )
            line_ids.append(lid)
            if attach_images:
                storage_key = f"dev/{form_id}_{lid}_r{revision}.png"
                img_path = db_mod.DB_PATH.parent / "uploads" / storage_key
                img_path.parent.mkdir(parents=True, exist_ok=True)
                img_path.write_bytes(_MINIMAL_PNG)
                digest = hashlib.sha256(_MINIMAL_PNG).hexdigest()
                conn.execute(
                    "INSERT INTO donation_images(donation_line_id, revision, storage_key, mime_type, byte_size, sha256) "
                    "VALUES(?, ?, ?, 'image/png', ?, ?)",
                    (lid, revision, storage_key, len(_MINIMAL_PNG), digest),
                )
        if assessment_status is not None:
            conn.execute(
                "INSERT INTO ai_assessments(donation_id, revision, status, provider, model, result_json) "
                "VALUES(?, ?, ?, 'mock', 'test-v1', ?)",
                (form_id, revision, assessment_status, json.dumps({"summary": "ok", "flags": []})),
            )
    return form_id, line_ids


def _seed_request(
    recipient_id: int,
    *,
    status: str = "NEEDS_REVIEW",
    revision: int = 1,
    lines: list[dict],
    hold_tokens: bool = True,
    assessment_status: str | None = "NEEDS_REVIEW",
) -> tuple[int, list[int]]:
    with get_db(write=True) as conn:
        form_id = int(
            conn.execute(
                "INSERT INTO request_forms(recipient_id, purpose, status, revision) VALUES(?, ?, ?, ?)",
                (recipient_id, "Do dung hoc tap ca nhan", status, revision),
            ).lastrowid
        )
        line_ids = []
        for idx, line in enumerate(lines, start=1):
            cost = (
                int(line["token_cost"])
                if "token_cost" in line
                else int(
                    conn.execute(
                        "SELECT token_cost FROM item_types WHERE id = ?",
                        (line["item_type_id"],),
                    ).fetchone()[0]
                )
            )
            lid = int(
                conn.execute(
                    "INSERT INTO request_lines("
                    "request_id, line_order, item_type_id, subtype, requirements_json, min_condition, quantity, token_cost"
                    ") VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        form_id,
                        idx,
                        line["item_type_id"],
                        line.get("subtype"),
                        json.dumps(line.get("requirements", {})),
                        line.get("min_condition", "USABLE"),
                        line["quantity"],
                        cost,
                    ),
                ).lastrowid
            )
            line_ids.append(lid)
            if hold_tokens:
                conn.execute(
                    "INSERT INTO token_events(request_line_id, kind, amount, event_key, period) "
                    "VALUES(?, 'HOLD', ?, ?, '2026-11')",
                    (lid, line["quantity"] * cost, f"seed-hold:{form_id}:{lid}"),
                )
        if assessment_status is not None:
            conn.execute(
                "INSERT INTO ai_assessments(request_id, revision, status, provider, model, result_json) "
                "VALUES(?, ?, ?, 'mock', 'test-v1', ?)",
                (
                    form_id,
                    revision,
                    assessment_status,
                    json.dumps({"summary": "Exception review required", "flags": ["MANUAL_CHECK"]}),
                ),
            )
    return form_id, line_ids


def test_review_endpoints_enforce_admin_role(isolated_env):
    c = isolated_env["client"]
    assert c.get("/api/v3/admin/reviews/donations").status_code == 401
    assert c.get("/api/v3/admin/reviews/donations", headers=isolated_env["donor_hdr"]).status_code == 403
    assert c.get("/api/v3/admin/reviews/requests", headers=isolated_env["recip_hdr"]).status_code == 403
    assert c.get("/api/v3/admin/reviews/donations", headers=isolated_env["admin_hdr"]).status_code == 200


def test_donor_partial_approval_split_lots_and_duplicate_blocked(isolated_env):
    c = isolated_env["client"]
    form_id, [line_id] = _seed_donation(
        isolated_env["donor_id"],
        lines=[
            {
                "item_type_id": "NOTEBOOK",
                "subtype": "GRID",
                "attributes": {"pages": 100, "blank_pages": 100, "paper_size": "A5"},
                "condition": "GOOD",
                "quantity": 5,
            }
        ],
    )

    q = c.get("/api/v3/admin/reviews/donations", headers=isolated_env["admin_hdr"])
    assert q.status_code == 200
    assert [f["id"] for f in q.json()] == [form_id]
    assert len(q.json()[0]["lines"][0]["image_ids"]) == 1

    payload = {
        "decision": "APPROVED",
        "revision": 1,
        "reason": "Checked photos; 1 notebook damaged",
        "lots": [
            {
                "donation_line_id": line_id,
                "item_type_id": "NOTEBOOK",
                "subtype": "GRID",
                "attributes": {"pages": 100, "blank_pages": 100, "paper_size": "A5"},
                "quantity": 2,
                "condition": "GOOD",
                "expiry_date": None,
            },
            {
                "donation_line_id": line_id,
                "item_type_id": "NOTEBOOK",
                "subtype": "GRID",
                "attributes": {"pages": 100, "blank_pages": 80, "paper_size": "A5"},
                "quantity": 2,
                "condition": "USABLE",
                "expiry_date": None,
            },
        ],
    }
    res = c.post(f"/api/v3/admin/reviews/donations/{form_id}", json=payload, headers=isolated_env["admin_hdr"])
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "APPROVED"
    assert body["approved_at"] is not None
    assert body["lines"][0]["approved_quantity"] == 4

    with get_db() as conn:
        lots = conn.execute(
            "SELECT * FROM inventory_lots WHERE donation_line_id = ? ORDER BY id",
            (line_id,),
        ).fetchall()
        assert len(lots) == 2
        assert sum(int(x["approved_quantity"]) for x in lots) == 4
        audits = conn.execute(
            "SELECT * FROM audit_events WHERE entity_type = 'donation_form' AND entity_id = ?",
            (form_id,),
        ).fetchall()
        assert len(audits) == 1

    dup = c.post(f"/api/v3/admin/reviews/donations/{form_id}", json=payload, headers=isolated_env["admin_hdr"])
    assert dup.status_code == 409


def test_donor_reject_and_needs_review_create_no_lots(isolated_env):
    c = isolated_env["client"]
    form_id, [line_id] = _seed_donation(
        isolated_env["donor_id"],
        lines=[{"item_type_id": "ERASER", "subtype": "GENERAL", "condition": "GOOD", "quantity": 3}],
    )
    bad = c.post(
        f"/api/v3/admin/reviews/donations/{form_id}",
        json={"decision": "REJECTED", "revision": 1, "reason": "   ", "lots": []},
        headers=isolated_env["admin_hdr"],
    )
    assert bad.status_code == 422

    ok = c.post(
        f"/api/v3/admin/reviews/donations/{form_id}",
        json={"decision": "REJECTED", "revision": 1, "reason": "Blurry photo", "lots": []},
        headers=isolated_env["admin_hdr"],
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "REJECTED"
    with get_db() as conn:
        assert conn.execute("SELECT count(*) FROM inventory_lots").fetchone()[0] == 0


def test_donor_blocks_stale_revision_missing_image_unusable_and_expired(isolated_env):
    c = isolated_env["client"]
    f_no_img, [l_no_img] = _seed_donation(
        isolated_env["donor_id"],
        lines=[{"item_type_id": "ERASER", "subtype": "GENERAL", "condition": "GOOD", "quantity": 2}],
        attach_images=False,
    )
    r1 = c.post(
        f"/api/v3/admin/reviews/donations/{f_no_img}",
        json={
            "decision": "APPROVED",
            "revision": 1,
            "reason": "ok",
            "lots": [
                {
                    "donation_line_id": l_no_img,
                    "item_type_id": "ERASER",
                    "subtype": "GENERAL",
                    "attributes": {},
                    "quantity": 2,
                    "condition": "GOOD",
                    "expiry_date": None,
                }
            ],
        },
        headers=isolated_env["admin_hdr"],
    )
    assert r1.status_code == 422
    assert "CURRENT_REVISION_IMAGE_REQUIRED" in r1.json()["detail"]

    r_stale = c.post(
        f"/api/v3/admin/reviews/donations/{f_no_img}",
        json={"decision": "REJECTED", "revision": 2, "reason": "old"},
        headers=isolated_env["admin_hdr"],
    )
    assert r_stale.status_code == 409

    f_bad, [l_unusable, l_food] = _seed_donation(
        isolated_env["donor_id"],
        lines=[
            {"item_type_id": "ERASER", "subtype": "GENERAL", "condition": "UNUSABLE", "quantity": 2},
            {
                "item_type_id": "INSTANT_NOODLES",
                "subtype": "GENERAL",
                "attributes": {"net_g": "75", "sealed": "YES"},
                "condition": "GOOD",
                "expiry_date": "2020-01-01",
                "quantity": 4,
            },
        ],
    )
    r_unusable = c.post(
        f"/api/v3/admin/reviews/donations/{f_bad}",
        json={
            "decision": "APPROVED",
            "revision": 1,
            "reason": "try",
            "lots": [
                {
                    "donation_line_id": l_unusable,
                    "item_type_id": "ERASER",
                    "subtype": "GENERAL",
                    "attributes": {},
                    "quantity": 1,
                    "condition": "USABLE",
                    "expiry_date": None,
                }
            ],
        },
        headers=isolated_env["admin_hdr"],
    )
    assert r_unusable.status_code == 422
    assert "UNUSABLE_SOURCE_LINE" in r_unusable.json()["detail"]

    r_expired = c.post(
        f"/api/v3/admin/reviews/donations/{f_bad}",
        json={
            "decision": "APPROVED",
            "revision": 1,
            "reason": "try",
            "lots": [
                {
                    "donation_line_id": l_food,
                    "item_type_id": "INSTANT_NOODLES",
                    "subtype": "GENERAL",
                    "attributes": {"net_g": "75", "sealed": "YES"},
                    "quantity": 2,
                    "condition": "GOOD",
                    "expiry_date": "2020-01-01",
                }
            ],
        },
        headers=isolated_env["admin_hdr"],
    )
    assert r_expired.status_code == 422
    assert "EXPIRED_SUPPLY" in r_expired.json()["detail"]


def test_donor_approval_rolls_back_atomically_on_second_lot_failure(isolated_env):
    form_id, [line_id] = _seed_donation(
        isolated_env["donor_id"],
        lines=[{"item_type_id": "ERASER", "subtype": "GENERAL", "condition": "GOOD", "quantity": 4}],
    )

    class FailingSecondLotInventory(LocalInventoryPortAdapter):
        def create_approved_lots(self, conn, donation_id, payload):
            first = payload.lots[0]
            now = utc()
            conn.execute(
                "INSERT INTO inventory_lots("
                "donation_line_id, item_type_id, subtype, attributes_json, condition, "
                "expiry_date, approved_quantity, created_at, updated_at"
                ") VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    first.donation_line_id,
                    first.item_type_id,
                    first.subtype,
                    json.dumps(first.attributes),
                    first.condition,
                    first.expiry_date,
                    first.quantity,
                    now,
                    now,
                ),
            )
            raise RuntimeError("Simulated crash on 2nd lot")

    svc = ReviewService(inventory_service=FailingSecondLotInventory())
    payload = DonationReviewIn(
        decision="APPROVED",
        revision=1,
        reason="Split 2+2",
        lots=[
            LotIn(
                donation_line_id=line_id,
                item_type_id="ERASER",
                subtype="GENERAL",
                attributes={},
                quantity=2,
                condition="GOOD",
                expiry_date=None,
            ),
            LotIn(
                donation_line_id=line_id,
                item_type_id="ERASER",
                subtype="GENERAL",
                attributes={},
                quantity=2,
                condition="USABLE",
                expiry_date=None,
            ),
        ],
    )
    with pytest.raises(RuntimeError, match="Simulated crash"):
        svc.review_donation(form_id, payload, admin_id=isolated_env["admin_id"])

    with get_db() as conn:
        assert conn.execute("SELECT status FROM donation_forms WHERE id = ?", (form_id,)).fetchone()["status"] == "PENDING_REVIEW"
        assert conn.execute("SELECT approved_quantity FROM donation_lines WHERE id = ?", (line_id,)).fetchone()["approved_quantity"] == 0
        assert conn.execute("SELECT count(*) FROM inventory_lots").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM review_records").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM audit_events").fetchone()[0] == 0


def test_recipient_exception_approval_blocks_draft_policy_and_missing_hold(isolated_env):
    c = isolated_env["client"]
    req_id, [line_id] = _seed_request(
        isolated_env["recip_id"],
        lines=[{"item_type_id": "NOTEBOOK", "subtype": "GRID", "quantity": 3}],
        hold_tokens=True,
    )

    # Default policy_status in DB seed is 'DRAFT' -> must fail closed (409)
    blocked = c.post(
        f"/api/v3/admin/reviews/requests/{req_id}",
        json={"decision": "APPROVED", "revision": 1, "reason": "valid exception"},
        headers=isolated_env["admin_hdr"],
    )
    assert blocked.status_code == 409
    assert "POLICY_NOT_ACTIVE" in blocked.json()["detail"]

    # Activate test policy
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")

    # Request without token hold cannot be bypassed by Admin
    req_no_hold, _ = _seed_request(
        isolated_env["recip_id"],
        lines=[{"item_type_id": "ERASER", "subtype": None, "quantity": 2}],
        hold_tokens=False,
    )
    no_hold_res = c.post(
        f"/api/v3/admin/reviews/requests/{req_no_hold}",
        json={"decision": "APPROVED", "revision": 1, "reason": "bypass"},
        headers=isolated_env["admin_hdr"],
    )
    assert no_hold_res.status_code == 409
    assert "INSUFFICIENT_TOKEN_HOLD" in no_hold_res.json()["detail"]

    # Valid exception approval enters queue with remaining_quantity == quantity
    ok = c.post(
        f"/api/v3/admin/reviews/requests/{req_id}",
        json={"decision": "APPROVED", "revision": 1, "reason": "Verified exception"},
        headers=isolated_env["admin_hdr"],
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["status"] == "APPROVED"
    assert body["approved_at"] is not None
    assert body["lines"][0]["approved_quantity"] == 3
    assert body["lines"][0]["remaining_quantity"] == 3


def test_recipient_exception_rejection_releases_held_tokens(isolated_env):
    c = isolated_env["client"]
    req_id, [line_id] = _seed_request(
        isolated_env["recip_id"],
        lines=[{"item_type_id": "NOTEBOOK", "subtype": None, "quantity": 4}],
        hold_tokens=True,
    )

    res = c.post(
        f"/api/v3/admin/reviews/requests/{req_id}",
        json={"decision": "REJECTED", "revision": 1, "reason": "Insufficient justification"},
        headers=isolated_env["admin_hdr"],
    )
    assert res.status_code == 200
    assert res.json()["status"] == "REJECTED"

    with get_db() as conn:
        nb_cost = int(conn.execute("SELECT token_cost FROM item_types WHERE id = 'NOTEBOOK'").fetchone()[0])
        held = conn.execute("SELECT held FROM v_token_held WHERE request_line_id = ?", (line_id,)).fetchone()["held"]
        assert held == 0
        events = conn.execute(
            "SELECT kind, amount FROM token_events WHERE request_line_id = ? ORDER BY id",
            (line_id,),
        ).fetchall()
        assert [(e["kind"], int(e["amount"])) for e in events] == [
            ("HOLD", 4 * nb_cost),
            ("RELEASE", 4 * nb_cost),
        ]

    again = c.post(
        f"/api/v3/admin/reviews/requests/{req_id}",
        json={"decision": "REJECTED", "revision": 1, "reason": "retry"},
        headers=isolated_env["admin_hdr"],
    )
    assert again.status_code == 409