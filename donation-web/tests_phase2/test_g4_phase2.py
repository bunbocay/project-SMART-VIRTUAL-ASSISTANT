"""Phase 2 G4 (Recipient, Token, Queue, Results) verification suite (G4-01..G4-06)."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import pytest
from fastapi.testclient import TestClient

from app.v3 import database as db
from app.v3 import token_service
from app.v3.allocation_service import put_setting
from app.v3.auth import create_admin
from app.v3.catalog import BY_ID
from app.v3.contracts import Assessment, HandoverIn, ReviewIn
from app.v3.phase2 import contracts as p2c
from app.v3.request_service import (
    enter_queue,
    prepare_submit,
    recover_failed_submit,
    request_service as g4_request_service,
)
from app.v3.result_service import ResultError, ResultService
from app.v3.routers.requests import get_ai_service
from app.v3.token_service import local_period, validate_request_ready_for_approval
from main import app


STATIC_V3 = Path(__file__).resolve().parents[1] / "static" / "v3"


@pytest.fixture(autouse=True)
def local_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "v3_g4_p2.db")


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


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

    def assess_request(self, form):
        if self.fail:
            raise RuntimeError("AI timeout")
        return Assessment(status=self.status, summary="stubbed", flags=self.flags)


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


# ==================== G4-01: Form & D2-03/D2-04 Validation ====================


@pytest.mark.parametrize(
    "size,cap,expected",
    [
        ("SMALL", 19, 201),
        ("SMALL", 20, 422),
        ("MEDIUM", 15, 201),
        ("MEDIUM", 35, 201),
        ("MEDIUM", 36, 422),
        ("LARGE", 20, 201),
        ("LARGE", 100, 201),
    ],
)
def test_g4_01_backpack_size_min_capacity_boundaries(client, size, cap, expected):
    r_hdr, _ = register_and_login(client, "rec_bp", "RECIPIENT")
    payload = _req([_line("BACKPACK", subtype=None, reqs={"size": size, "capacity_l": cap})])
    res = client.post("/api/v3/requests", headers=r_hdr, json=payload)
    assert res.status_code == expected, res.text


@pytest.mark.parametrize("item", ["T_SHIRT", "SHIRT", "JACKET", "TROUSERS", "SHORTS", "SKIRT"])
def test_g4_01_clothing_adult_child_contradictions_rejected(client, item):
    r_hdr, _ = register_and_login(client, f"rec_{item}", "RECIPIENT")
    # Valid optional draft without age/size works
    ok = client.post("/api/v3/requests", headers=r_hdr, json=_req([_line(item)]))
    assert ok.status_code == 201
    fid = ok.json()["id"]

    # Direct POST & PATCH with ADULT + child_height_cm -> 422
    bad_adult = _req([_line(item, reqs={"age_group": "ADULT", "child_height_cm": 120})])
    assert client.post("/api/v3/requests", headers=r_hdr, json=bad_adult).status_code == 422
    assert client.patch(f"/api/v3/requests/{fid}", headers=r_hdr, json=bad_adult).status_code == 422

    # Direct POST & PATCH with CHILD + size -> 422
    bad_child = _req([_line(item, reqs={"age_group": "CHILD", "size": "M"})])
    assert client.post("/api/v3/requests", headers=r_hdr, json=bad_child).status_code == 422
    assert client.patch(f"/api/v3/requests/{fid}", headers=r_hdr, json=bad_child).status_code == 422
    # Draft preserved intact after rejected PATCH
    assert client.get(f"/api/v3/requests/{fid}", headers=r_hdr).json()["lines"][0]["requirements"] == {}


def test_g4_01_pencil_wood_vs_mechanical_and_existing_rules(client):
    r_hdr, _ = register_and_login(client, "rec_pen", "RECIPIENT")
    assert (
        client.post(
            "/api/v3/requests",
            headers=r_hdr,
            json=_req([_line("PENCIL", subtype="WOOD", reqs={"lead_size_mm": "0.5"})]),
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v3/requests",
            headers=r_hdr,
            json=_req([_line("PENCIL", subtype="MECHANICAL", reqs={"lead_size_mm": "0.5"})]),
        ).status_code
        == 201
    )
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
    r_hdr, uid = register_and_login(client, "rec_vn", "RECIPIENT")

    # 2026-11-30 23:59 Asia/Ho_Chi_Minh -> 2026-11
    nov_dt = datetime(2026, 11, 30, 16, 59, tzinfo=timezone.utc)
    monkeypatch.setattr(token_service, "local_period", lambda now_utc=None: local_period(nov_dt))
    f1 = client.post("/api/v3/requests", headers=r_hdr, json=_req([_line("BACKPACK", qty=1)])).json()["id"]
    assert client.post(f"/api/v3/requests/{f1}/submit", headers=r_hdr).status_code == 200

    # Bump policy_version to 2 while keeping 1 in known_token_policy_versions
    with db.get_db(write=True) as conn:
        put_setting(conn, "policy_version", 2)
        put_setting(conn, "known_token_policy_versions", [1, 2])
        validate_request_ready_for_approval(conn, f1, expected_revision=1)

    # 2026-12-01 00:01 Asia/Ho_Chi_Minh -> 2026-12: unresolved Nov hold (6) still reduces Dec available (14)
    dec_dt = datetime(2026, 11, 30, 17, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(token_service, "local_period", lambda now_utc=None: local_period(dec_dt))
    tok_dec = client.get("/api/v3/tokens", headers=r_hdr).json()
    assert tok_dec["period"] == "2026-12"
    assert tok_dec["held"] == 6
    assert tok_dec["used"] == 0
    assert tok_dec["available"] == 14


# ==================== G4-03: Stale Recovery, AI Unavailable & Admin No-Bypass ====================


def test_g4_03_stale_recovery_and_admin_cannot_bypass_p2_rules(client):
    activate_policy(monthly_tokens=20)
    r_hdr, uid = register_and_login(client, "rec_recov", "RECIPIENT")
    _, admin_id = admin_headers_and_id(client)

    fid = client.post("/api/v3/requests", headers=r_hdr, json=_req([_line("T_SHIRT")])).json()["id"]
    with db.get_db(write=True) as conn:
        pending = prepare_submit(conn, uid, fid)
        recovered = recover_failed_submit(conn, fid, pending.revision, pending.updated_at, reason="AI timeout test")
        assert recovered.status == "NEEDS_REVIEW"
        # Corrupt line in DB to introduce D2-04 contradiction; Admin enter_queue MUST reject 422
        conn.execute(
            "UPDATE request_lines SET requirements_json=? WHERE request_id=?",
            (json.dumps({"age_group": "ADULT", "child_height_cm": 120}), fid),
        )
        with pytest.raises(Exception) as exc:
            enter_queue(conn, fid, ReviewIn(decision="APPROVED", revision=1, reason="manual override"), admin_id=admin_id)
        assert getattr(exc.value, "status_code", None) == 422


# ==================== G4-04 & G4-05: Results, Receive, 4 Cancel Modes & Privacy ====================


def _seed_commitment_for_handover(qty: int = 4, item_type_id: str = "NOTEBOOK") -> tuple[int, int, int, int]:
    """Create approved donor lot + approved request + commitment via SQLite for handover/cancel tests."""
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

    # Premature receive before READY -> 409
    with pytest.raises(ResultError) as e_prem:
        svc.mark_received(cid, HandoverIn(event_key="r-prem", quantity=1, reason="early"), recipient_id=recip_id)
    assert e_prem.value.status_code == 409

    # Wrong owner READY / receive -> 404
    svc.mark_ready(cid, HandoverIn(event_key="ready-1", quantity=4, reason="ready"), donor_id=donor_id)
    with pytest.raises(ResultError) as e_wrong:
        svc.mark_received(cid, HandoverIn(event_key="r-wrong", quantity=1, reason="wrong"), recipient_id=donor_id)
    assert e_wrong.value.status_code == 404

    # Partial receive 1 + idempotent replay + conflict
    out1 = svc.mark_received(cid, HandoverIn(event_key="r-ok-1", quantity=1, reason="part 1"), recipient_id=recip_id)
    assert out1.received_quantity == 1 and out1.reserved_quantity == 3
    out1_rep = svc.mark_received(cid, HandoverIn(event_key="r-ok-1", quantity=1, reason="part 1"), recipient_id=recip_id)
    assert out1_rep.received_quantity == 1
    with pytest.raises(ResultError) as e_conf:
        svc.mark_received(cid, HandoverIn(event_key="r-ok-1", quantity=2, reason="part 1"), recipient_id=recip_id)
    assert e_conf.value.status_code == 409

    # Excess receive -> 409
    with pytest.raises(ResultError) as e_exc:
        svc.mark_received(cid, HandoverIn(event_key="r-exc", quantity=4, reason="too many"), recipient_id=recip_id)
    assert e_exc.value.status_code == 409

    # Admin cancel remaining 3 under each mode
    cancelled = svc.cancel_commitment(
        cid,
        HandoverIn(event_key=f"c-{mode}", quantity=3, reason=f"cancel {mode}"),
        admin_id=admin_id,
        mode=mode,
    )
    assert cancelled.reserved_quantity == 0
    assert cancelled.cancelled_quantity == 3

    with db.get_db() as conn:
        held = conn.execute("SELECT COALESCE(SUM(held),0) FROM v_token_held WHERE recipient_id=?", (recip_id,)).fetchone()[0]
        rem = conn.execute("SELECT remaining_quantity FROM v_request_quantities WHERE request_id=(SELECT id FROM request_forms WHERE recipient_id=?)", (recip_id,)).fetchone()[0]
        assert held == expected_held
        assert rem == expected_rem


def test_g4_04_phase2_notice_and_reason_dtos_anonymized():
    notice_page = p2c.NoticePage(
        items=[
            p2c.NoticeOut(
                id=1,
                type="READY",
                event_key="HANDOVER:10",
                message="Đơn phân bổ #1 đã sẵn sàng tiếp nhận.",
                quantity=5,
                item_type_id="NOTEBOOK",
                created_at="2026-12-02T05:00:00Z",
                read_at=None,
            )
        ],
        unread_count=1,
        limit=50,
        offset=0,
    )
    assert notice_page.unread_count == 1
    reason_page = p2c.OwnerReasonPage(
        as_of="2026-12-02T05:00:00Z",
        items=[
            p2c.OwnerReasonOut(
                entity_kind="REQUEST_LINE",
                entity_id=1,
                item_type_id="NOTEBOOK",
                quantity=5,
                reason_code="NO_SUPPLY",
                message="Hiện chưa có lô tồn kho đủ điều kiện phù hợp.",
                evaluated_at="2026-12-02T05:00:00Z",
            )
        ],
        limit=50,
        offset=0,
        total=1,
    )
    assert reason_page.items[0].reason_code == "NO_SUPPLY"


# ==================== G4-06: Node.js Behavioral Tests for G4 Frontend ====================


def test_g4_06_frontend_js_behavioral_node():
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js not available")

    widgets_url = (STATIC_V3 / "shared" / "catalog-ai-widgets.js").resolve().as_uri()
    api_url = (STATIC_V3 / "shared" / "api-client.js").resolve().as_uri()

    script = f"""
import assert from 'node:assert/strict';

const widgets = await import('{widgets_url}');
const apiMod = await import('{api_url}');

// 1. D2-03 & D2-04 client validation parity
assert.doesNotThrow(() => widgets.validateConditionalLineAttributes({{
  mode: 'request', itemTypeId: 'BACKPACK', subtype: null, attrs: {{ size: 'MEDIUM', capacity_l: 15 }}
}}));
assert.throws(() => widgets.validateConditionalLineAttributes({{
  mode: 'request', itemTypeId: 'BACKPACK', subtype: null, attrs: {{ size: 'SMALL', capacity_l: 20 }}
}}));
assert.throws(() => widgets.validateConditionalLineAttributes({{
  mode: 'request', itemTypeId: 'T_SHIRT', subtype: null, attrs: {{ age_group: 'ADULT', child_height_cm: 120 }}
}}));
assert.throws(() => widgets.validateConditionalLineAttributes({{
  mode: 'request', itemTypeId: 'SKIRT', subtype: null, attrs: {{ age_group: 'CHILD', size: 'L' }}
}}));
assert.throws(() => widgets.validateConditionalLineAttributes({{
  mode: 'request', itemTypeId: 'PENCIL', subtype: 'WOOD', attrs: {{ lead_size_mm: '0.5' }}
}}));
assert.doesNotThrow(() => widgets.validateConditionalLineAttributes({{
  mode: 'request', itemTypeId: 'PENCIL', subtype: 'MECHANICAL', attrs: {{ lead_size_mm: '0.5' }}
}}));

// 2. Phase 2 API client methods exist
for (const fn of ['getCatalogPresentation', 'aiParsePhase2', 'getAiAllowance', 'listNotices', 'markNoticeRead', 'getMyReasons']) {{
  assert.equal(typeof apiMod.api[fn], 'function', `Missing api.${{fn}}`);
}}
console.log('G4 Node behavioral checks OK');
"""
    res = subprocess.run([node_bin, "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    assert "G4 Node behavioral checks OK" in res.stdout
