"""Phase 2 G4 (Recipient, Token, Queue, Results) verification suite (G4-01..G4-06)."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.v3 import database as db
from app.v3 import donation_media
from app.v3 import token_service
from app.v3.ai_provider import get_donation_ai
from app.v3.allocation_service import POLICY_VERSION, put_setting
from app.v3.auth import create_admin
from app.v3.catalog import BY_ID, CATALOG
from app.v3.contracts import Assessment, HandoverIn, RequestIn, ReviewIn
from app.v3.phase2 import CONTRACT_VERSION
from app.v3.phase2.g5 import G5Policy, CapacityRange
from app.v3.request_service import (
    G4RequestService,
    create_request,
    enter_queue,
    finalize_ai_assessment,
    prepare_submit,
    recover_failed_submit,
    request_service as g4_request_service,
    revise_request,
)
from app.v3.result_service import ResultError, ResultService
from app.v3.routers.requests import get_ai_service, get_phase2_policy_loader
from app.v3.token_service import local_period, validate_request_ready_for_approval
from main import app


ROOT = Path(__file__).resolve().parents[1]
STATIC_V3 = ROOT / "static" / "v3"
ATTR_RULES_PATH = ROOT / "app" / "v3" / "phase2" / "attribute_rules.json"


@dataclass(frozen=True)
class FakeCapacityRange:
    low: int
    high: int


@dataclass(frozen=True)
class FakeG5Policy:
    legacy_lot_policy: str = "GRANDFATHER"
    adult_child_exclusive: bool = True
    wood_pencil_exclusive: bool = True
    capacity_ranges: dict | None = None


DEFAULT_G5_RANGES = {
    "SMALL": CapacityRange(low=1, high=19),
    "MEDIUM": CapacityRange(low=20, high=35),
    "LARGE": CapacityRange(low=36, high=100),
}
DEFAULT_TRUSTED_POLICY = G5Policy(
    legacy_lot_policy="GRANDFATHER",
    adult_child_exclusive=True,
    wood_pencil_exclusive=True,
    capacity_ranges=DEFAULT_G5_RANGES,
)


@pytest.fixture(autouse=True)
def local_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "v3_g4_p2.db")
    monkeypatch.setattr(donation_media, "UPLOAD_DIR", tmp_path / "uploads_v3")


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _create_disposable_v4_db(
    db_path: Path,
    *,
    state: str = "ACTIVE",
    contract_version: str = CONTRACT_VERSION,
    insert_meta_row: bool = True,
) -> tuple[int, int]:
    """Build a disposable V4 DB (V3 schema + additive Phase 2 schema, user_version=4) without altering repo schema."""
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript((ROOT / "app" / "v3" / "schema.sql").read_text(encoding="utf-8"))
        conn.executescript((ROOT / "app" / "v3" / "phase2" / "schema.sql").read_text(encoding="utf-8"))
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA user_version=4")
        for item in CATALOG:
            conn.execute(
                "INSERT INTO item_types(id,name,category,unit,token_cost,definition_json) VALUES(?,?,?,?,?,?)",
                (
                    item["id"],
                    item["name"],
                    item["category"],
                    item["unit"],
                    item["token_cost"],
                    json.dumps(item, ensure_ascii=False),
                ),
            )
        put_setting(conn, "policy_status", "ACTIVE")
        put_setting(conn, "g5_policy_version", POLICY_VERSION)
        put_setting(conn, "min_expiry_days", 7)
        put_setting(conn, "monthly_tokens", 100)
        put_setting(conn, "family_caps", {})
        put_setting(conn, "policy_version", 1)
        if insert_meta_row:
            conn.execute(
                "INSERT INTO p2_meta(id, contract_version, state, prepared_at, legacy_lot_policy) VALUES(1, ?, ?, '2026-12-03T00:00:00Z', 'GRANDFATHER')",
                (contract_version, state),
            )
        rec_id = conn.execute(
            "INSERT INTO users(username,display_name,password_hash,role,active) VALUES('v4rec','V4 Rec','h','RECIPIENT',1)"
        ).lastrowid
        adm_id = conn.execute(
            "INSERT INTO users(username,display_name,password_hash,role,active) VALUES('v4adm','V4 Admin','h','ADMIN',1)"
        ).lastrowid
        conn.commit()
    return rec_id, adm_id


def register_and_login(client: TestClient, username: str, role: str) -> tuple[dict[str, str], int]:
    reg = client.post(
        "/api/v3/auth/register",
        json={
            "username": username,
            "display_name": username,
            "password": "local-test-pass-123",
            "role": role,
        },
    )
    assert reg.status_code == 201
    uid = reg.json()["id"]
    res = client.post(
        "/api/v3/auth/login",
        json={"username": username, "password": "local-test-pass-123"},
    )
    assert res.status_code == 200
    return {"Authorization": "Bearer " + res.json()["access_token"]}, uid


def admin_headers_and_id(client: TestClient, username: str = "g4p2admin") -> tuple[dict[str, str], int]:
    create_admin(username, "G4 P2 Admin", "local-test-pass-123")
    res = client.post(
        "/api/v3/auth/login",
        json={"username": username, "password": "local-test-pass-123"},
    )
    assert res.status_code == 200
    body = res.json()
    return {"Authorization": "Bearer " + body["access_token"]}, body["user"]["id"]


def activate_policy(monthly_tokens: int = 20, family_caps: dict | None = None, policy_version: int = 1) -> None:
    with db.get_db(write=True) as conn:
        put_setting(conn, "policy_status", "ACTIVE")
        put_setting(conn, "monthly_tokens", monthly_tokens)
        put_setting(conn, "policy_version", policy_version)
        if family_caps is not None:
            put_setting(conn, "family_caps", family_caps)


class StubAI:
    def __init__(self, status: str = "PASS", flags: list[str] | None = None, fail: bool = False):
        self.status = status
        self.flags = flags or []
        self.fail = fail
        self.provider = "test-ai"
        self.model = "stub-v1"

    def assess_donation(self, form):
        return Assessment(status=self.status, summary="stubbed donation ok", flags=self.flags)

    def assess_request(self, form):
        if self.fail:
            raise RuntimeError("AI timeout")
        return Assessment(status=self.status, summary="stubbed request ok", flags=self.flags)


def _req(lines: list[dict], purpose: str = "G4 Phase 2 synthetic test") -> dict:
    return {"purpose": purpose, "lines": lines}


def _line(item_type_id: str, *, subtype=None, reqs=None, qty: int = 1, cond: str = "USABLE") -> dict:
    return {
        "item_type_id": item_type_id,
        "subtype": subtype,
        "requirements": reqs or {},
        "quantity": qty,
        "min_condition": cond,
    }


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "navy").save(buf, format="PNG")
    return buf.getvalue()


# ==================== G4-01 & G4-R2-01: V3 Parity vs V4 Fail-Closed Trusted Policy ====================


def test_g4_01_v3_baseline_unaffected_even_with_stray_settings(client):
    r_hdr, _ = register_and_login(client, "rec_p1_base", "RECIPIENT")
    # Even if an unapproved/arbitrary setting exists on V3, V3 schema must preserve Phase 1 baseline behavior
    with db.get_db(write=True) as conn:
        put_setting(conn, "phase2_signed_attribute_policy", {"policy_status": "APPROVED", "wood_pencil_exclusive": True})
    for payload in [
        _req([_line("BACKPACK", reqs={"size": "SMALL", "capacity_l": 20})]),
        _req([_line("T_SHIRT", reqs={"age_group": "ADULT", "child_height_cm": 120})]),
        _req([_line("SKIRT", reqs={"age_group": "CHILD", "size": "L"})]),
        _req([_line("PENCIL", subtype="WOOD", reqs={"lead_size_mm": "0.5"})]),
    ]:
        res = client.post("/api/v3/requests", headers=r_hdr, json=payload)
        assert res.status_code == 201, res.text

    # Existing Phase 1 rules always reject regardless of policy state
    assert (
        client.post(
            "/api/v3/requests",
            headers=r_hdr,
            json=_req([_line("BACKPACK", reqs={"laptop_compartment": "NO", "max_laptop_inches": "14"})]),
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v3/requests",
            headers=r_hdr,
            json=_req([_line("NOTEBOOK", reqs={"pages": 100, "blank_pages": 101})]),
        ).status_code
        == 422
    )


def test_g4_r2_01_v4_fail_closed_on_prepared_missing_loader_and_invalid_policy(tmp_path):
    # 1. V4 in PREPARED state must reject admissions without side effects
    prep_path = tmp_path / "v4_prep.db"
    rec_id, _ = _create_disposable_v4_db(prep_path, state="PREPARED")
    with sqlite3.connect(prep_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        with pytest.raises(Exception) as exc_prep:
            create_request(
                conn,
                rec_id,
                RequestIn(purpose="Test", lines=[_line("NOTEBOOK")]),
                phase2_policy_loader=lambda _c: DEFAULT_TRUSTED_POLICY,
            )
        assert getattr(exc_prep.value, "status_code", None) == 409
        assert conn.execute("SELECT COUNT(*) FROM request_forms").fetchone()[0] == 0

    # 2. V4 ACTIVE without trusted loader must fail closed (cannot admit & poison G5 capture)
    act_path = tmp_path / "v4_active.db"
    rec_id, adm_id = _create_disposable_v4_db(act_path, state="ACTIVE")
    with sqlite3.connect(act_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        with pytest.raises(Exception) as exc_noloader:
            create_request(
                conn,
                rec_id,
                RequestIn(purpose="Test", lines=[_line("PENCIL", subtype="WOOD", reqs={"lead_size_mm": "0.5"})]),
                phase2_policy_loader=None,
            )
        assert getattr(exc_noloader.value, "status_code", None) == 409
        assert conn.execute("SELECT COUNT(*) FROM request_forms").fetchone()[0] == 0

    # 3. Bad contract_version or missing row -> 409
    bad_ver_path = tmp_path / "v4_bad_ver.db"
    rec_bad, _ = _create_disposable_v4_db(bad_ver_path, state="ACTIVE", contract_version="wrong-version")
    with sqlite3.connect(bad_ver_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        with pytest.raises(Exception) as exc_ver:
            create_request(
                conn,
                rec_bad,
                RequestIn(purpose="Test", lines=[_line("NOTEBOOK")]),
                phase2_policy_loader=lambda _c: DEFAULT_TRUSTED_POLICY,
            )
        assert getattr(exc_ver.value, "status_code", None) == 409

    # 4. Strict validation of loader result: invalid bool, partial ranges, non-partition ranges -> 409
    bad_policies = [
        None,
        FakeG5Policy(adult_child_exclusive=1),  # type: ignore[arg-type]
        FakeG5Policy(wood_pencil_exclusive="yes"),  # type: ignore[arg-type]
        FakeG5Policy(capacity_ranges={"SMALL": FakeCapacityRange(1, 19)}),  # partial
        FakeG5Policy(
            capacity_ranges={
                "SMALL": FakeCapacityRange(1, 20),
                "MEDIUM": FakeCapacityRange(20, 35),  # overlapping non-partition
                "LARGE": FakeCapacityRange(36, 100),
            }
        ),
    ]
    with sqlite3.connect(act_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        for bad_pol in bad_policies:
            with pytest.raises(Exception) as exc_bad:
                create_request(
                    conn,
                    rec_id,
                    RequestIn(purpose="Test", lines=[_line("NOTEBOOK")]),
                    phase2_policy_loader=lambda _c,p=bad_pol: p,
                )
            assert getattr(exc_bad.value, "status_code", None) == 409

        # Admin queue port without loader also fails closed when V4 ACTIVE
        assert adm_id > 0
        form = create_request(
            conn,
            rec_id,
            RequestIn(purpose="Manual", lines=[_line("NOTEBOOK")]),
            phase2_policy_loader=lambda _c: DEFAULT_TRUSTED_POLICY,
        )
        pending = prepare_submit(conn, rec_id, form.id, phase2_policy_loader=lambda _c: DEFAULT_TRUSTED_POLICY)
        needs = finalize_ai_assessment(
            conn,
            form.id,
            pending.revision,
            Assessment(status="UNAVAILABLE", summary="offline", flags=["ai_unavailable"]),
            phase2_policy_loader=lambda _c: DEFAULT_TRUSTED_POLICY,
        )
        assert needs.status == "NEEDS_REVIEW"
        with pytest.raises(Exception) as exc_adm:
            G4RequestService(phase2_policy_loader=None).enter_queue(
                conn, form.id, ReviewIn(decision="APPROVED", revision=1, reason="override"), admin_id=adm_id
            )
        assert getattr(exc_adm.value, "status_code", None) == 409


@pytest.mark.parametrize(
    "size,cap,expected",
    [
        ("SMALL", 1, 201),
        ("SMALL", 19, 201),
        ("SMALL", 20, 422),
        ("MEDIUM", 15, 201),
        ("MEDIUM", 20, 201),
        ("MEDIUM", 35, 201),
        ("MEDIUM", 36, 422),
        ("LARGE", 20, 201),
        ("LARGE", 36, 201),
        ("LARGE", 100, 201),
    ],
)
def test_g4_01_v4_http_backpack_boundaries_via_trusted_loader(tmp_path, monkeypatch, size, cap, expected):
    v4_path = tmp_path / "v4_http_bp.db"
    _create_disposable_v4_db(v4_path, state="ACTIVE")
    monkeypatch.setattr(db, "DB_PATH", v4_path)
    monkeypatch.setattr(db, "initialize", lambda: None)
    monkeypatch.setattr("main.initialize", lambda: None)
    app.dependency_overrides[get_phase2_policy_loader] = lambda: (lambda _c: DEFAULT_TRUSTED_POLICY)
    try:
        with TestClient(app) as c:
            r_hdr, _ = register_and_login(c, "rec_v4_bp", "RECIPIENT")
            res = c.post(
                "/api/v3/requests",
                headers=r_hdr,
                json=_req([_line("BACKPACK", reqs={"size": size, "capacity_l": cap})]),
            )
            assert res.status_code == expected, res.text
    finally:
        app.dependency_overrides.clear()


def test_g4_01_v4_exclusions_null_ranges_and_inflight_policy_change(tmp_path):
    v4_path = tmp_path / "v4_rules.db"
    rec_id, adm_id = _create_disposable_v4_db(v4_path, state="ACTIVE")
    null_ranges_policy = G5Policy(legacy_lot_policy="GRANDFATHER",
        adult_child_exclusive=True,
        wood_pencil_exclusive=True,
        capacity_ranges=None,
    )
    permissive_policy = G5Policy(legacy_lot_policy="GRANDFATHER",
        adult_child_exclusive=False,
        wood_pencil_exclusive=False,
        capacity_ranges=None,
    )

    with sqlite3.connect(v4_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        loader_null = lambda _c: null_ranges_policy
        # Signed policy with ranges=None keeps backpack unrestricted while enforcing clothing & pencil exclusions
        ok_bp = create_request(
            conn,
            rec_id,
            RequestIn(purpose="Backpack", lines=[_line("BACKPACK", reqs={"size": "SMALL", "capacity_l": 20})]),
            phase2_policy_loader=loader_null,
        )
        assert ok_bp.status == "DRAFT"

        for item in ("T_SHIRT", "SHIRT", "JACKET", "TROUSERS", "SHORTS", "SKIRT"):
            draft = create_request(conn, rec_id, RequestIn(purpose=item, lines=[_line(item)]), phase2_policy_loader=loader_null)
            with pytest.raises(Exception) as e1:
                revise_request(
                    conn,
                    rec_id,
                    draft.id,
                    RequestIn(purpose=item, lines=[_line(item, reqs={"age_group": "ADULT", "child_height_cm": 120})]),
                    phase2_policy_loader=loader_null,
                )
            assert getattr(e1.value, "status_code", None) == 422
            with pytest.raises(Exception) as e2:
                revise_request(
                    conn,
                    rec_id,
                    draft.id,
                    RequestIn(purpose=item, lines=[_line(item, reqs={"age_group": "CHILD", "size": "M"})]),
                    phase2_policy_loader=loader_null,
                )
            assert getattr(e2.value, "status_code", None) == 422

        with pytest.raises(Exception) as e_wood:
            create_request(
                conn,
                rec_id,
                RequestIn(purpose="Pencil", lines=[_line("PENCIL", subtype="WOOD", reqs={"lead_size_mm": "0.5"})]),
                phase2_policy_loader=loader_null,
            )
        assert getattr(e_wood.value, "status_code", None) == 422
        assert (
            create_request(
                conn,
                rec_id,
                RequestIn(purpose="Mech Pencil", lines=[_line("PENCIL", subtype="MECHANICAL", reqs={"lead_size_mm": "0.5"})]),
                phase2_policy_loader=loader_null,
            ).status
            == "DRAFT"
        )

        # In-flight policy tightening: created/submitted under permissive policy, finalized under strict policy
        form = create_request(
            conn,
            rec_id,
            RequestIn(purpose="In-flight", lines=[_line("PENCIL", subtype="WOOD", reqs={"lead_size_mm": "0.5"})]),
            phase2_policy_loader=lambda _c: permissive_policy,
        )
        pending = prepare_submit(conn, rec_id, form.id, phase2_policy_loader=lambda _c: permissive_policy)
        # Policy tightens during AI assessment -> MUST NOT auto-approve even on clean PASS; routes to NEEDS_REVIEW
        finalized = finalize_ai_assessment(
            conn,
            form.id,
            pending.revision,
            Assessment(status="PASS", summary="clean", flags=[]),
            phase2_policy_loader=lambda _c: DEFAULT_TRUSTED_POLICY,
        )
        assert finalized.status == "NEEDS_REVIEW"
        # Admin port enter_queue also rejects approval with 422 under strict trusted policy
        svc = G4RequestService(phase2_policy_loader=lambda _c: DEFAULT_TRUSTED_POLICY)
        with pytest.raises(Exception) as e_adm:
            svc.enter_queue(
                conn,
                form.id,
                ReviewIn(decision="APPROVED", revision=1, reason="force"),
                admin_id=adm_id,
            )
        assert getattr(e_adm.value, "status_code", None) == 422


# ==================== G4-02: Token Boundaries, Concurrency & Period Carry-over ====================


def test_g4_02_concurrent_submit_no_double_hold_or_negative_balance(client):
    activate_policy(monthly_tokens=10, family_caps={"NOTEBOOK": 20})
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status="PASS")
    r_hdr, _ = register_and_login(client, "rec_conc", "RECIPIENT")

    f1 = client.post("/api/v3/requests", headers=r_hdr, json=_req([_line("NOTEBOOK", qty=6)])).json()["id"]
    f2 = client.post("/api/v3/requests", headers=r_hdr, json=_req([_line("NOTEBOOK", qty=6)])).json()["id"]

    def do_submit(fid: int) -> int:
        with TestClient(app) as c:
            app.dependency_overrides[get_ai_service] = lambda: StubAI(status="PASS")
            return c.post(f"/api/v3/requests/{fid}/submit", headers=r_hdr).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(do_submit, [f1, f2]))

    assert statuses == [200, 409]
    tok = client.get("/api/v3/tokens", headers=r_hdr).json()
    assert tok["held"] == 6
    assert tok["available"] == 4


def test_g4_02_cross_month_vn_carryover_and_policy_version_lock(client, monkeypatch):
    activate_policy(monthly_tokens=20, family_caps={"BAG": 2}, policy_version=1)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status="PASS")
    r_hdr, _ = register_and_login(client, "rec_vn", "RECIPIENT")

    nov_dt = datetime(2026, 11, 30, 16, 59, tzinfo=timezone.utc)
    monkeypatch.setattr(token_service, "local_period", lambda now_utc=None: local_period(nov_dt))
    f1 = client.post("/api/v3/requests", headers=r_hdr, json=_req([_line("BACKPACK", qty=1)])).json()["id"]
    assert client.post(f"/api/v3/requests/{f1}/submit", headers=r_hdr).status_code == 200

    with db.get_db(write=True) as conn:
        put_setting(conn, "policy_version", 2)
        put_setting(conn, "known_token_policy_versions", [1, 2])
        validate_request_ready_for_approval(conn, f1, expected_revision=1)

    dec_dt = datetime(2026, 11, 30, 17, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(token_service, "local_period", lambda now_utc=None: local_period(dec_dt))
    tok_dec = client.get("/api/v3/tokens", headers=r_hdr).json()
    assert tok_dec["period"] == "2026-12"
    assert tok_dec["held"] == 6
    assert tok_dec["used"] == 0
    assert tok_dec["available"] == 14


# ==================== G4-03: Stale Recovery & Admin HTTP No-Bypass ====================


def test_g4_03_stale_recovery_and_admin_http_review_cannot_bypass(client):
    activate_policy(monthly_tokens=20)
    r_hdr, uid = register_and_login(client, "rec_recov", "RECIPIENT")
    a_hdr, admin_id = admin_headers_and_id(client)

    fid = client.post("/api/v3/requests", headers=r_hdr, json=_req([_line("T_SHIRT")])).json()["id"]
    with db.get_db(write=True) as conn:
        pending = prepare_submit(conn, uid, fid)
        recovered = recover_failed_submit(conn, fid, pending.revision, pending.updated_at, reason="AI timeout test")
        assert recovered.status == "NEEDS_REVIEW"
        # Violate Phase 1 BACKPACK rule directly in DB -> both enter_queue and HTTP Admin Review must reject 422
        conn.execute(
            "UPDATE request_lines SET item_type_id='BACKPACK', requirements_json=? WHERE request_id=?",
            (json.dumps({"laptop_compartment": "NO", "max_laptop_inches": "14"}), fid),
        )
        with pytest.raises(Exception) as exc:
            enter_queue(conn, fid, ReviewIn(decision="APPROVED", revision=1, reason="manual override"), admin_id=admin_id)
        assert getattr(exc.value, "status_code", None) == 422

    rev_res = client.post(
        f"/api/v3/admin/reviews/requests/{fid}",
        headers=a_hdr,
        json={"decision": "APPROVED", "revision": 1, "reason": "admin http bypass check"},
    )
    assert rev_res.status_code == 422


# ==================== G4-04 & G4-05: Full HTTP E2E (G4 -> G6 -> G4) & Cancel Modes ====================


def test_g4_g6_g4_http_end_to_end_handover_cancel_and_reconciliation(client):
    activate_policy(monthly_tokens=20, family_caps={"NOTEBOOK": 20})
    with db.get_db(write=True) as conn:
        put_setting(conn, "g5_policy_version", POLICY_VERSION)
        put_setting(conn, "min_expiry_days", 30)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status="PASS")
    app.dependency_overrides[get_donation_ai] = lambda: StubAI(status="PASS")

    d_hdr, _ = register_and_login(client, "donor_e2e", "DONOR")
    r_hdr, _ = register_and_login(client, "recip_e2e", "RECIPIENT")
    a_hdr, _ = admin_headers_and_id(client, "admin_e2e")

    df = client.post(
        "/api/v3/donations",
        headers=d_hdr,
        json={"lines": [{"item_type_id": "NOTEBOOK", "subtype": "GRID", "attributes": {}, "condition": "GOOD", "quantity": 4}]},
    )
    assert df.status_code == 201, df.text
    df_id = df.json()["id"]
    dl_id = df.json()["lines"][0]["id"]
    up = client.post(
        f"/api/v3/donations/{df_id}/lines/{dl_id}/images",
        headers=d_hdr,
        data={"consent": "true"},
        files={"file": ("proof.png", _png_bytes(), "image/png")},
    )
    assert up.status_code == 201, up.text
    assert client.post(f"/api/v3/donations/{df_id}/submit", headers=d_hdr).status_code == 200
    assert (
        client.post(
            f"/api/v3/admin/reviews/donations/{df_id}",
            headers=a_hdr,
            json={
                "decision": "APPROVED",
                "revision": 1,
                "reason": "Verified lot",
                "lots": [
                    {
                        "donation_line_id": dl_id,
                        "item_type_id": "NOTEBOOK",
                        "subtype": "GRID",
                        "attributes": {},
                        "condition": "GOOD",
                        "quantity": 4,
                    }
                ],
            },
        ).status_code
        == 200
    )

    rf = client.post("/api/v3/requests", headers=r_hdr, json=_req([_line("NOTEBOOK", qty=4)])).json()
    rf_id = rf["id"]
    assert client.post(f"/api/v3/requests/{rf_id}/submit", headers=r_hdr).status_code == 200
    assert client.get("/api/v3/tokens", headers=r_hdr).json()["held"] == 4

    run = client.post("/api/v3/allocation/runs", headers=a_hdr, json={"algorithm": "B"})
    assert run.status_code == 201, run.text
    run_id = run.json()["id"]
    dec = client.post(
        f"/api/v3/admin/allocation/runs/{run_id}/decision",
        headers=a_hdr,
        json={"decision": "APPROVED", "reason": "Approve matched run"},
    )
    assert dec.status_code == 200, dec.text

    res_list = client.get("/api/v3/results", headers=r_hdr)
    assert res_list.status_code == 200
    results = res_list.json()
    assert len(results) == 1
    cid = results[0]["commitment_id"]
    assert results[0]["reserved_quantity"] == 4

    assert (
        client.post(
            f"/api/v3/commitments/{cid}/ready",
            headers=d_hdr,
            json={"event_key": "http-ready-1", "quantity": 4, "reason": "Packed for handover"},
        ).status_code
        == 200
    )
    rec1 = client.post(
        f"/api/v3/commitments/{cid}/receive",
        headers=r_hdr,
        json={"event_key": "http-recv-1", "quantity": 1, "reason": "Received first notebook"},
    )
    assert rec1.status_code == 200 and rec1.json()["received_quantity"] == 1
    rec1_rep = client.post(
        f"/api/v3/commitments/{cid}/receive",
        headers=r_hdr,
        json={"event_key": "http-recv-1", "quantity": 1, "reason": "Received first notebook"},
    )
    assert rec1_rep.status_code == 200 and rec1_rep.json()["received_quantity"] == 1

    canc = client.post(
        f"/api/v3/admin/commitments/{cid}/cancel?mode=DEMAND_WITHDRAWN",
        headers=a_hdr,
        json={"event_key": "http-canc-1", "quantity": 3, "reason": "Remaining no longer needed"},
    )
    assert canc.status_code == 200 and canc.json()["cancelled_quantity"] == 3 and canc.json()["reserved_quantity"] == 0

    tok = client.get("/api/v3/tokens", headers=r_hdr).json()
    assert tok["used"] == 1 and tok["held"] == 0 and tok["available"] == 19

    recon = client.get("/api/v3/admin/reconciliation", headers=a_hdr)
    assert recon.status_code == 200
    assert recon.json()["ok"] is True, recon.json()


def _seed_commitment_for_handover(qty: int = 4, item_type_id: str = "NOTEBOOK") -> tuple[int, int, int, int]:
    ts = "2026-12-01T00:00:00.000Z"
    with db.get_db(write=True) as conn:
        donor_id = conn.execute(
            "INSERT INTO users(username,display_name,password_hash,role) VALUES('d_g4','Donor Hidden','h','DONOR')"
        ).lastrowid
        recip_id = conn.execute(
            "INSERT INTO users(username,display_name,password_hash,role) VALUES('r_g4','Recip G4','h','RECIPIENT')"
        ).lastrowid
        admin_id = conn.execute(
            "INSERT INTO users(username,display_name,password_hash,role) VALUES('a_g4','Admin G4','h','ADMIN')"
        ).lastrowid
        df_id = conn.execute(
            "INSERT INTO donation_forms(donor_id,status,revision) VALUES(?,'PENDING_REVIEW',1)",
            (donor_id,),
        ).lastrowid
        dl_id = conn.execute(
            "INSERT INTO donation_lines(donation_id,line_order,item_type_id,subtype,attributes_json,condition,quantity,approved_quantity) VALUES(?,1,?,'GRID','{}','GOOD',?,?)",
            (df_id, item_type_id, qty, qty),
        ).lastrowid
        conn.execute(
            "INSERT INTO review_records(donation_id,revision,admin_id,source,decision,created_at) VALUES(?,1,?,'ADMIN','APPROVED',?)",
            (df_id, admin_id, ts),
        )
        conn.execute("UPDATE donation_forms SET status='APPROVED', approved_at=? WHERE id=?", (ts, df_id))
        lot_id = conn.execute(
            "INSERT INTO inventory_lots(donation_line_id,item_type_id,subtype,attributes_json,condition,approved_quantity) VALUES(?,?,'GRID','{}','GOOD',?)",
            (dl_id, item_type_id, qty),
        ).lastrowid

        rf_id = conn.execute(
            "INSERT INTO request_forms(recipient_id,purpose,status,revision) VALUES(?,'Need items','PENDING_AI',1)",
            (recip_id,),
        ).lastrowid
        cost = BY_ID[item_type_id]["token_cost"]
        rl_id = conn.execute(
            "INSERT INTO request_lines(request_id,line_order,item_type_id,subtype,requirements_json,min_condition,quantity,approved_quantity,token_cost) VALUES(?,1,?,NULL,'{}','USABLE',?,?,?)",
            (rf_id, item_type_id, qty, qty, cost),
        ).lastrowid
        conn.execute(
            "INSERT INTO ai_assessments(request_id,revision,status,provider,model,result_json) VALUES(?,1,'PASS','test','test','{}')",
            (rf_id,),
        )
        conn.execute(
            "INSERT INTO review_records(request_id,revision,source,decision,created_at) VALUES(?,1,'AUTO','APPROVED',?)",
            (rf_id, ts),
        )
        conn.execute("UPDATE request_forms SET status='APPROVED', approved_at=? WHERE id=?", (ts, rf_id))
        conn.execute(
            "INSERT INTO token_events(request_line_id,kind,amount,event_key,period) VALUES(?,'HOLD',?,?, '2026-12')",
            (rl_id, qty * cost, f"seed-hold-{rl_id}"),
        )
        run_id = conn.execute(
            "INSERT INTO allocation_runs(algorithm,status,snapshot_json,triggered_by,created_by) VALUES('B','PROPOSED','{}','MANUAL',?)",
            (admin_id,),
        ).lastrowid
        al_id = conn.execute(
            "INSERT INTO allocation_lines(run_id,lot_id,request_line_id,quantity) VALUES(?,?,?,?)",
            (run_id, lot_id, rl_id, qty),
        ).lastrowid
        conn.execute(
            "UPDATE allocation_runs SET status='APPROVED', approved_by=?, approved_at=? WHERE id=?",
            (admin_id, ts, run_id),
        )
        cid = conn.execute(
            "INSERT INTO commitments(allocation_line_id,quantity) VALUES(?,?)",
            (al_id, qty),
        ).lastrowid
        return cid, donor_id, recip_id, admin_id


@pytest.mark.parametrize(
    "mode,expected_held,expected_rem",
    [
        ("REALLOCATE", 3, 3),
        ("SUPPLY_WITHDRAWN", 3, 3),
        ("DEMAND_WITHDRAWN", 0, 0),
        ("BOTH_WITHDRAWN", 0, 0),
    ],
)
def test_g4_05_partial_receive_and_four_cancel_modes(mode, expected_held, expected_rem):
    db.initialize()
    svc = ResultService(request_service=g4_request_service)
    cid, donor_id, recip_id, admin_id = _seed_commitment_for_handover(qty=4)

    with pytest.raises(ResultError) as e_prem:
        svc.mark_received(cid, HandoverIn(event_key="r-prem", quantity=1, reason="early"), recipient_id=recip_id)
    assert e_prem.value.status_code == 409

    svc.mark_ready(cid, HandoverIn(event_key="ready-1", quantity=4, reason="ready"), donor_id=donor_id)
    with pytest.raises(ResultError) as e_wrong:
        svc.mark_received(cid, HandoverIn(event_key="r-wrong", quantity=1, reason="wrong"), recipient_id=donor_id)
    assert e_wrong.value.status_code == 404

    out1 = svc.mark_received(cid, HandoverIn(event_key="r-ok-1", quantity=1, reason="part 1"), recipient_id=recip_id)
    assert out1.received_quantity == 1 and out1.reserved_quantity == 3
    out1_rep = svc.mark_received(cid, HandoverIn(event_key="r-ok-1", quantity=1, reason="part 1"), recipient_id=recip_id)
    assert out1_rep.received_quantity == 1
    with pytest.raises(ResultError) as e_conf:
        svc.mark_received(cid, HandoverIn(event_key="r-ok-1", quantity=2, reason="part 1"), recipient_id=recip_id)
    assert e_conf.value.status_code == 409

    with pytest.raises(ResultError) as e_exc:
        svc.mark_received(cid, HandoverIn(event_key="r-exc", quantity=4, reason="too many"), recipient_id=recip_id)
    assert e_exc.value.status_code == 409

    cancelled = svc.cancel_commitment(
        cid,
        HandoverIn(event_key=f"c-{mode}", quantity=3, reason=f"cancel {mode}"),
        admin_id=admin_id,
        mode=mode,
    )
    assert cancelled.reserved_quantity == 0 and cancelled.cancelled_quantity == 3

    with db.get_db() as conn:
        held = conn.execute("SELECT COALESCE(SUM(held),0) FROM v_token_held WHERE recipient_id=?", (recip_id,)).fetchone()[0]
        rem = conn.execute("SELECT remaining_quantity FROM v_request_quantities WHERE request_id=(SELECT id FROM request_forms WHERE recipient_id=?)", (recip_id,)).fetchone()[0]
        assert held == expected_held and rem == expected_rem


# ==================== G4-06 & G4-R2-02/03: Node.js DOM, Race & Raw Metadata Tests ====================


def test_g4_06_frontend_dom_races_and_raw_metadata_node():
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js not available")

    widgets_url = (STATIC_V3 / "shared" / "catalog-ai-widgets.js").resolve().as_uri()
    views_url = (STATIC_V3 / "shared" / "recipient-views.js").resolve().as_uri()
    api_url = (STATIC_V3 / "shared" / "api-client.js").resolve().as_uri()
    raw_rules_json = json.dumps(json.loads(ATTR_RULES_PATH.read_text(encoding="utf-8")))
    rules_url=(STATIC_V3 / "shared" / "phase2-rules.js").resolve().as_uri()
    p2views_url=(STATIC_V3 / "shared" / "phase2-views.js").resolve().as_uri()

    script = f"""
import assert from 'node:assert/strict';

const byId = new Map();
function matchesPart(el, part) {{
  if (!(el instanceof MiniEl)) return false;
  let rest = part.trim();
  if (!rest) return false;
  const tagMatch = rest.match(/^[a-zA-Z0-9_-]+/);
  if (tagMatch) {{
    if (el.tagName !== tagMatch[0].toUpperCase()) return false;
    rest = rest.slice(tagMatch[0].length);
  }}
  while (rest) {{
    if (rest.startsWith('#')) {{
      const m = rest.slice(1).match(/^[^.#\\[]+/);
      if (el.id !== m[0]) return false;
      rest = rest.slice(1 + m[0].length);
    }} else if (rest.startsWith('.')) {{
      const m = rest.slice(1).match(/^[^.#\\[]+/);
      if (!el.classList.contains(m[0])) return false;
      rest = rest.slice(1 + m[0].length);
    }} else if (rest.startsWith('[')) {{
      const end = rest.indexOf(']');
      const expr = rest.slice(1, end);
      const eq = expr.indexOf('=');
      if (eq === -1) {{
        if (!el.hasAttribute(expr)) return false;
      }} else {{
        const k = expr.slice(0, eq).trim();
        const v = expr.slice(eq + 1).trim().replace(/^["']|["']$/g, '');
        if (el.getAttribute(k) !== v) return false;
      }}
      rest = rest.slice(end + 1);
    }} else {{
      return false;
    }}
  }}
  return true;
}}
function walk(root, out = []) {{
  for (const ch of root.children) {{
    out.push(ch);
    walk(ch, out);
  }}
  return out;
}}
class MiniNode {{
  constructor() {{
    this.parentElement = null;
    this.children = [];
  }}
  remove() {{
    if (!this.parentElement) return;
    this.parentElement.children = this.parentElement.children.filter((c) => c !== this);
    this.parentElement = null;
  }}
}}
class MiniText extends MiniNode {{
  constructor(t) {{ super(); this._text = String(t ?? ''); }}
  get textContent() {{ return this._text; }}
}}
class MiniEl extends MiniNode {{
  constructor(tag) {{
    super();
    this.tagName = String(tag).toUpperCase();
    this.attrs = new Map();
    this.listeners = new Map();
    this.style = {{}};
    this.hidden = false;
    this.disabled = false;
    this.checked = false;
    this.selected = false;
    this._value = undefined;
    this._text = '';
    this.dataset = new Proxy({{}}, {{
      get: (_, p) => this.attrs.get('data-' + String(p).replace(/[A-Z]/g, (m) => '-' + m.toLowerCase())),
      set: (_, p, v) => {{
        this.attrs.set('data-' + String(p).replace(/[A-Z]/g, (m) => '-' + m.toLowerCase()), String(v));
        return true;
      }},
    }});
    this.classList = {{
      add: (...c) => {{
        const s = new Set((this.className || '').split(/\\s+/).filter(Boolean));
        c.forEach((x) => s.add(x));
        this.className = [...s].join(' ');
      }},
      remove: (...c) => {{
        const s = new Set((this.className || '').split(/\\s+/).filter(Boolean));
        c.forEach((x) => s.delete(x));
        this.className = [...s].join(' ');
      }},
      contains: (x) => (this.className || '').split(/\\s+/).includes(x),
      toggle: (x, f) => (f === undefined ? !this.classList.contains(x) : f) ? this.classList.add(x) : this.classList.remove(x),
    }};
  }}
  get id() {{ return this.attrs.get('id') || ''; }}
  set id(v) {{ if (this.id) byId.delete(this.id); this.attrs.set('id', String(v)); if (v) byId.set(String(v), this); }}
  get className() {{ return this.attrs.get('class') || ''; }}
  set className(v) {{ this.attrs.set('class', String(v)); }}
  get textContent() {{
    return this._text + this.children.map((c) => c.textContent).join('');
  }}
  set textContent(v) {{
    this.children = [];
    this._text = String(v ?? '');
  }}
  get value() {{
    if (this.tagName === 'SELECT') {{
      const sel = this.children.find((o) => o.selected);
      if (sel) return sel.value;
      if (this._value !== undefined) return this._value;
      return this.children[0]?.value ?? '';
    }}
    return this._value ?? '';
  }}
  set value(v) {{
    const s = String(v ?? '');
    this._value = s;
    if (this.tagName === 'SELECT') {{
      for (const o of this.children) o.selected = o.value === s;
    }}
  }}
  get options() {{ return this.children; }}
  get isConnected() {{
    let cur = this;
    while (cur) {{
      if (cur === globalThis.document.body) return true;
      cur = cur.parentElement;
    }}
    return false;
  }}
  get firstChild() {{ return this.children[0] || null; }}
  get nextElementSibling() {{
    if (!this.parentElement) return null;
    const i = this.parentElement.children.indexOf(this);
    return this.parentElement.children[i + 1] || null;
  }}
  setAttribute(k, v) {{
    if (k === 'id') this.id = v;
    else this.attrs.set(k, String(v));
  }}
  getAttribute(k) {{ return this.attrs.get(k) ?? null; }}
  hasAttribute(k) {{ return this.attrs.has(k); }}
  removeAttribute(k) {{ this.attrs.delete(k); }}
  appendChild(n) {{
    if (typeof n === 'string') n = new MiniText(n);
    if (n.parentElement) n.remove();
    n.parentElement = this;
    this.children.push(n);
    return n;
  }}
  removeChild(n) {{
    if (n && n.parentElement === this) n.remove();
    return n;
  }}
  append(...nodes) {{ for (const n of nodes) this.appendChild(n); }}
  replaceChildren(...nodes) {{
    for (const c of this.children) c.parentElement = null;
    this.children = [];
    this._text = '';
    this.append(...nodes);
  }}
  addEventListener(t, fn) {{
    const arr = this.listeners.get(t) || [];
    arr.push(fn);
    this.listeners.set(t, arr);
  }}
  dispatchEvent(evt) {{
    evt.target = evt.target || this;
    for (const fn of this.listeners.get(evt.type) || []) fn(evt);
  }}
  click() {{ if (!this.disabled) this.dispatchEvent({{ type: 'click', preventDefault() {{}} }}); }}
  focus() {{ globalThis.document.activeElement = this; }}
  closest(sel) {{
    let cur = this;
    while (cur) {{
      if (matchesPart(cur, sel)) return cur;
      cur = cur.parentElement;
    }}
    return null;
  }}
  querySelectorAll(sel) {{
    const parts = sel.trim().split(/\\s+/);
    let pool = walk(this);
    if (parts.length === 1) return pool.filter((e) => matchesPart(e, parts[0]));
    return pool.filter((el) => {{
      if (!matchesPart(el, parts[parts.length - 1])) return false;
      let cur = el.parentElement;
      for (let i = parts.length - 2; i >= 0; i--) {{
        while (cur && !matchesPart(cur, parts[i])) cur = cur.parentElement;
        if (!cur) return false;
        cur = cur.parentElement;
      }}
      return true;
    }});
  }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
}}

const store = new Map();
globalThis.sessionStorage = {{
  getItem: (k) => store.get(k) ?? null,
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
}};
globalThis.Node = MiniNode;
globalThis.document = {{
  activeElement: null,
  body: new MiniEl('body'),
  createElement: (t) => new MiniEl(t),
  createTextNode: (t) => new MiniText(t),
  getElementById: (id) => byId.get(id) || null,
}};
let confirmAnswer = true;
globalThis.window = {{
  confirm: () => confirmAnswer,
  location: {{ pathname: '/v3/recipient' }},
  addEventListener: () => {{}},
  removeEventListener: () => {{}},
}};

const fetchLog = [];
let mockFetchImpl = async () => ({{ status: 200, ok: true, json: async () => ({{}}) }});
globalThis.fetch = async (url, init = {{}}) => {{
  fetchLog.push({{ url, method: init.method || 'GET', body: init.body ? JSON.parse(init.body) : null }});
  const r = await mockFetchImpl(url, init);
  const body = r.json ? await r.json() : {{}};
  return {{
    status: r.status ?? 200,
    ok: r.ok ?? true,
    headers: {{ get: (k) => (String(k).toLowerCase() === 'content-type' ? 'application/json' : null) }},
    json: async () => body,
    text: async () => JSON.stringify(body),
  }};
}};

const widgets = await import('{widgets_url}');
const views = await import('{views_url}');
await import('{api_url}');

// 1. Raw metadata must not activate unsigned rules; effective server metadata marks enforced rules EXISTING.
const rules = await import('{rules_url}');
const p2views = await import('{p2views_url}');
const rawRules = {raw_rules_json};
const rawApprovedPres = {{ policy_status: 'APPROVED', conditional_rules: rawRules.map(r => ({{...r,status:'EXISTING'}})), backpack_capacity_size_ranges: {{SMALL:{{min_l:1,max_l:19}},MEDIUM:{{min_l:20,max_l:35}},LARGE:{{min_l:36,max_l:100}}}} }};
mockFetchImpl = async () => ({{status:200,ok:true,json:async()=>rawApprovedPres}});
await rules.syncPhase2Presentation();
assert.equal(rules.validateConditionalLine({{mode:'request',itemTypeId:'T_SHIRT',attributes:{{age_group:'ADULT',child_height_cm:120}}}}).ok,false);
assert.equal(rules.validateConditionalLine({{mode:'request',itemTypeId:'PENCIL',subtype:'WOOD',attributes:{{lead_size_mm:'0.5'}}}}).ok,false);
assert.equal(rules.validateConditionalLine({{mode:'request',itemTypeId:'BACKPACK',attributes:{{size:'SMALL',capacity_l:20}}}}).ok,false);
assert.equal(rules.validateConditionalLine({{mode:'donation',itemTypeId:'BACKPACK',attributes:{{size:'MEDIUM',capacity_l:15}}}}).ok,false);
assert.equal(rules.validateConditionalLine({{mode:'request',itemTypeId:'BACKPACK',attributes:{{size:'MEDIUM',capacity_l:15}}}}).ok,true);

// 2. Preset loading non-destructive + confirm cancel restores previous value in both request & donation modes
const CATALOG = [
  {{ id: 'T_SHIRT', name: 'Áo thun', unit: 'chiếc', subtypes: ['COTTON'], attributes: {{}} }},
];
mockFetchImpl = async (url) => {{
  if (url.includes('/api/v3/catalog/T_SHIRT/fields')) {{
    return {{
      status: 200, ok: true,
      json: async () => ({{
        item_type_id: 'T_SHIRT', name: 'Áo thun', category: 'CLOTHING', unit: 'chiếc', family: 'CLOTHING',
        subtype: {{ required: false, options: ['COTTON'] }}, expiry_date: {{ applicable: false, required: false }},
        fields: [
          {{ key: 'age_group', kind: 'enum', required: false, operator: 'eq', values: ['ADULT', 'CHILD'] }},
          {{ key: 'size', kind: 'enum', required: false, operator: 'eq', values: ['S', 'M', 'L'] }},
          {{ key: 'child_height_cm', kind: 'int', required: false, operator: 'gte', min: 70, max: 170 }},
        ],
      }}),
    }};
  }}
  return {{ status: 200, ok: true, json: async () => ({{}}) }};
}};
for (const mode of ['request', 'donation']) {{
  const card = widgets.createLineEditorCard({{
    mode,
    lineNumber: 1,
    catalogItems: CATALOG,
    presentation: rawApprovedPres,
    initialLine: {{
      item_type_id: 'T_SHIRT', subtype: 'COTTON', quantity: 2, min_condition: 'USABLE', condition: 'GOOD',
      requirements: {{ age_group: 'ADULT', child_height_cm: 125 }}, attributes: {{ age_group: 'ADULT', child_height_cm: 125 }},
    }},
  }});
  globalThis.document.body.appendChild(card);
  await new Promise((r) => setTimeout(r, 15));
  const hInp = card.querySelector('[data-attr-key="child_height_cm"]');
  assert.equal(hInp.value, '125');
  assert.equal(hInp.disabled, false);
  const clrBtn = card.querySelectorAll('button').find((b) => b.textContent.includes('Xóa giá trị cũ'));
  assert.ok(clrBtn);
  clrBtn.click();
  assert.equal(hInp.value, '');

  // Test confirm Cancel restores controlling select value & preserves non-empty conflicting field
  const ageSel = card.querySelector('[data-attr-key="age_group"]');
  const szSel = card.querySelector('[data-attr-key="size"]');
  ageSel.value = 'ADULT';
  ageSel.dispatchEvent({{ type: 'change' }});
  szSel.value = 'M';
  ageSel.value = 'CHILD';
  ageSel.dispatchEvent({{ type: 'change' }});
  const cancel = document.body.querySelectorAll("button").find(b=>b.textContent === "Hủy");
  assert.ok(cancel); cancel.click();
  assert.equal(ageSel.value, 'ADULT', `${{mode}}: cancel confirm should revert age_group`);
  assert.equal(szSel.value, 'M', `${{mode}}: cancel confirm should keep size`);
  confirmAnswer = true;
  card.remove();
}}

// 3. Notices & Reasons: double-click Xem them lock + in-flight filter race + unknown label fallback
fetchLog.length = 0;
let slowResolve = null;
mockFetchImpl = async (url) => {{
  if (url.includes('unread_only=true')) {{
    return {{
      status: 200, ok: true,
      json: async () => ({{ items: [{{ id: 99, type: 'UNKNOWN_TYPE', event_key: 'K99', message: 'Chưa đọc.', quantity: 1, item_type_id: 'NOTEBOOK', created_at: '2026-12-03T10:00:00Z', read_at: null }}], unread_count: 1, limit: 10, offset: 0 }}),
    }};
  }}
  if (url.includes('offset=20')) {{
    return new Promise((res) => {{ slowResolve = res; }});
  }}
  return {{
    status: 200, ok: true,
    json: async () => ({{
      items: Array.from({{ length: 20 }}, (_, i) => ({{
        id: i + 1, type: 'READY', event_key: 'K' + i, message: 'Sẵn sàng.', quantity: 2, item_type_id: 'NOTEBOOK', created_at: '2026-12-03T10:00:00Z', read_at: null,
      }})),
      unread_count: 10, limit: 10, offset: 0,
    }}),
  }};
}};
const noticeHost = p2views.renderNoticesView({{ itemLabels: {{ NOTEBOOK: 'Vở ghi' }} }});
await new Promise((r) => setTimeout(r, 15));
const moreBtn = noticeHost.querySelectorAll('button').find((b) => b.textContent.includes('Trang sau'));
const filterBtn = noticeHost.querySelector('input[type="checkbox"]');
moreBtn.click();
moreBtn.click(); // second click while disabled/in-flight must NOT trigger second fetch
const offsetCalls = fetchLog.filter((f) => f.url.includes('offset=20')).length;
assert.equal(offsetCalls, 1, 'Double click Xem them must send only 1 request');
// Filter change while slow offset=20 is in-flight; when slow resolves late, stale data MUST be discarded
filterBtn.checked=true; filterBtn.dispatchEvent({{type:"change"}});
await new Promise((r) => setTimeout(r, 15));
slowResolve({{
  status: 200, ok: true,
  json: async () => ({{ items: [{{ id: 777, type: 'CANCELLED', event_key: 'STALE', message: 'Cũ.', quantity: 1, item_type_id: 'PENCIL', created_at: '2026-12-03T10:00:00Z', read_at: null }}], unread_count: 1, limit: 10, offset: 10 }}),
}});
await new Promise((r) => setTimeout(r, 15));
assert.ok(!noticeHost.textContent.includes('STALE') && !noticeHost.textContent.includes('Cũ.'), 'Stale in-flight page must not overwrite newer filter');
assert.match(noticeHost.textContent, /Thông báo hệ thống/); // safe fallback label, not raw UNKNOWN_TYPE
assert.ok(!noticeHost.textContent.includes('UNKNOWN_TYPE'));

// 4. renderRecipientFormEditor: transient presentation 503 error must NOT fallback AI calls to legacy /api/v3/ai/parse
fetchLog.length = 0;
mockFetchImpl = async (url) => {{
  if (url.includes('/api/v3/phase2/catalog/presentation')) return {{ status: 503, ok: false, json: async () => ({{ detail: 'Busy' }}) }};
  if (url.includes('/api/v3/catalog')) return {{ status: 200, ok: true, json: async () => ({{ items: CATALOG, request_safety_yes: [], policy_status: 'ACTIVE' }}) }};
  if (url.includes('/api/v3/phase2/ai/parse')) {{
    return {{ status: 503, ok: false, json: async () => ({{ detail: 'AI unavailable' }}) }};
  }}
  throw new Error('Unexpected URL called: ' + url);
}};
const formView = views.renderRecipientFormEditor({{}});
await new Promise((r) => setTimeout(r, 20));
const aiTa = formView.querySelector('#ai-draft-text-request');
const aiBtn = formView.querySelectorAll('button').find((b) => b.textContent.includes('Gợi ý điền nháp'));
aiTa.value = 'Cần áo thun';
aiBtn.click();
await new Promise((r) => setTimeout(r, 20));
assert.ok(fetchLog.some((f) => f.url.includes('/api/v3/phase2/ai/parse')), 'Transient presentation error must keep Phase 2 AI path');
assert.ok(!fetchLog.some((f) => f.url.endsWith('/api/v3/ai/parse')), 'Must NEVER silently downgrade to legacy /api/v3/ai/parse on 503 presentation');

// 4b. renderAiAllowancePanel (AIAllowanceOut DTO, null, 0, 429, 404) & renderOwnerReasonsPanel
mockFetchImpl = async () => ({{ status: 200, ok: true, json: async () => ({{ period_local: '2026-12-03', limit: 5, used: 2, reserved: 1, remaining: 2 }}) }});
const allowOk = p2views.createAiAllowanceCard({{}});
await new Promise((r) => setTimeout(r, 15));
assert.match(allowOk.textContent, /Còn 2\\/5 lượt.*đang xử lý: 1/);

mockFetchImpl = async () => ({{ status: 200, ok: true, json: async () => ({{ period_local: '2026-12-03', limit: null, used: 0, reserved: 0, remaining: null }}) }});
const allowNull = p2views.createAiAllowanceCard({{}});
await new Promise((r) => setTimeout(r, 15));
assert.match(allowNull.textContent, /Chưa thiết lập hạn mức AI/);

mockFetchImpl = async () => ({{ status: 200, ok: true, json: async () => ({{ period_local: '2026-12-03', limit: 5, used: 4, reserved: 1, remaining: 0 }}) }});
const allowZero = p2views.createAiAllowanceCard({{}});
await new Promise((r) => setTimeout(r, 15));
assert.match(allowZero.textContent, /Đã hết lượt hỗ trợ AI trong ngày/);

mockFetchImpl = async () => ({{ status: 429, ok: false, json: async () => ({{ detail: 'Quá giới hạn' }}) }});
const allow429 = p2views.createAiAllowanceCard({{}});
await new Promise((r) => setTimeout(r, 15));
assert.ok(allow429.querySelector('button'));

mockFetchImpl = async () => ({{ status: 200, ok: true, json: async () => ({{ as_of: '2026-12-03T10:00:00Z', items: [{{ entity_kind: 'REQUEST_LINE', entity_id: 1, item_type_id: 'NOTEBOOK', quantity: 3, reason_code: 'NO_SUPPLY', message: 'Thiếu hàng.', evaluated_at: '2026-12-03T10:00:00Z' }}], limit: 10, offset: 0, total: 1 }}) }});
const reasonHost = p2views.renderOwnerReasonsView({{ itemLabels: {{ NOTEBOOK: 'Vở ghi' }} }});
await new Promise((r) => setTimeout(r, 15));
assert.match(reasonHost.textContent, /Vở.*Chưa có nguồn cung phù hợp/);

// 5. createAiDraftAssistant Phase 2: stable operation_key + 409 retention
fetchLog.length = 0;
let aiTry = 0;
mockFetchImpl = async (url) => {{
  if (url.includes('/ai/allowance')) return {{status:200,ok:true,json:async()=>({{limit:5,used:1,reserved:0,remaining:4}})}};
  assert.ok(url.includes('/api/v3/phase2/ai/parse'));
  aiTry += 1;
  if (aiTry === 1) return {{ status: 429, ok: false, json: async () => ({{ detail: 'Busy' }}) }};
  return {{ status: 200, ok: true, json: async () => ({{ result: {{ status: 'READY', message: 'OK', missing_fields: [], draft: {{ purpose: 'Học tập', lines: [{{ item_type_id: 'NOTEBOOK', quantity: 2 }}] }} }}, source: 'OFFLINE', usage_status: 'RESERVED', remaining_draft_calls: 4 }}) }};
}};
const aiWidget = widgets.createAiDraftAssistant({{ mode: 'request', usePhase2Ai: true, onApplyDraft: () => {{}} }});
const ta2 = aiWidget.querySelector('textarea');
const btn2 = aiWidget.querySelectorAll('button').find((b) => b.textContent.includes('Gợi ý điền nháp'));
ta2.value = 'Cần 2 quyển vở';
btn2.click();
await new Promise((r) => setTimeout(r, 15));
btn2.click();
await new Promise((r) => setTimeout(r, 15));
const aiCalls=fetchLog.filter(x=>x.url.includes("/ai/parse"));
assert.equal(aiCalls[0].body.operation_key, aiCalls[1].body.operation_key);
assert.match(aiWidget.textContent, /Còn 4(?:\\/5)? lượt hỗ trợ AI/);

console.log('G4 Node R2 behavioral & metadata checks OK');
"""
    res = subprocess.run([node_bin, "--input-type=module", "-e", script], capture_output=True, text=True)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "G4 Node R2 behavioral & metadata checks OK" in res.stdout
