"""Comprehensive automated tests for G1 frontend integration & auth hardening (R01-R12)."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import shutil
import subprocess
import threading
from fastapi.testclient import TestClient

from main import app
from app.v3 import database as db
from app.v3 import auth as auth_mod
from app.v3.auth import create_admin, reset_rate_limits
from app.v3.phase1_policy import proposed_settings
from app.v3.allocation_service import put_setting


STATIC_V3 = Path(__file__).resolve().parents[1] / "static" / "v3"


def test_g1_static_assets_present_and_xss_safe():
    required_files = [
        "index.html",
        "main.js",
        "styles.css",
        "auth/auth-pages.js",
        "shared/tokens.css",
        "shared/components.css",
        "shared/dom.js",
        "shared/status.js",
        "shared/api-client.js",
        "shared/auth-state.js",
        "shared/layout.js",
        "shared/catalog-ai-widgets.js",
        "shared/donor-views.js",
        "shared/recipient-views.js",
        "shared/admin-views.js",
        "shared/role-shells.js",
    ]
    for rel in required_files:
        target = STATIC_V3 / rel
        assert target.is_file(), f"Missing G1 asset: {rel}"

    for js_file in STATIC_V3.rglob("*.js"):
        content = js_file.read_text(encoding="utf-8")
        assert not re.search(r"\.(innerHTML|outerHTML|insertAdjacentHTML)\b", content), (
            f"Unsafe DOM assignment found in {js_file.relative_to(STATIC_V3)}"
        )


def test_r01_to_r10_ui_hardening_contracts():
    # R01: Visible standalone Dev/QA bar (not sr-only hidden link trap)
    index_html = (STATIC_V3 / "index.html").read_text(encoding="utf-8")
    assert 'class="legacy-tools-bar"' in index_html
    assert '<footer class="sr-only"' not in index_html

    # R02 & R05 & R07: parseStrictInt, origDisabled WeakMap, shouldRetainUncertainIntent, lockModalForReplay, abortedWhilePending
    dom_js = (STATIC_V3 / "shared/dom.js").read_text(encoding="utf-8")
    assert "export function parseStrictInt" in dom_js
    assert "origDisabled" in dom_js
    assert "export function isUncertainApiError" in dom_js
    assert "export function shouldRetainUncertainIntent" in dom_js
    assert "lockModalForReplay" in dom_js
    assert "abortedWhilePending" in dom_js
    assert "Storage read-back mismatch" in dom_js
    assert "export function prepareDurableHandoverIntent" in dom_js

    # R03: loadSpec guards both try and catch against stale seq / removed card / changed selection
    cat_js = (STATIC_V3 / "shared/catalog-ai-widgets.js").read_text(encoding="utf-8")
    assert cat_js.count("if (seq !== loadSeq || !card.isConnected || typeSelect.value !== itemTypeId) return;") >= 2

    # R04 & R05 & R10: supply_lots rendered, actor-scoped intent, shouldRetainUncertainIntent, UNAVAILABLE reason gate
    admin_js = (STATIC_V3 / "shared/admin-views.js").read_text(encoding="utf-8")
    assert "analysis.demand_lines" in admin_js
    assert "analysis.supply_lots" in admin_js
    assert "shouldRetainUncertainIntent" in admin_js
    assert "lockModalForReplay" in admin_js
    assert "Thiếu lý do kiểm định thủ công" in admin_js

    # R06 & R07: strict positive ID, route whitelist, skip link, mobile sidebar.inert
    main_js = (STATIC_V3 / "main.js").read_text(encoding="utf-8")
    assert "parseStrictPositiveId" in main_js
    assert "wireSkipLink" in main_js
    layout_js = (STATIC_V3 / "shared/layout.js").read_text(encoding="utf-8")
    assert "sidebar.inert = hideSidebar" in layout_js

    # R09: expectShape + allowNoContent + strict ResultOut validation on handoverAction
    api_js = (STATIC_V3 / "shared/api-client.js").read_text(encoding="utf-8")
    assert "Promise.race([executeAndRead(), timeoutPromise])" in api_js
    assert 'expectShape === "array"' in api_js
    assert 'expectShape === "object"' in api_js
    assert "export function validateResultOut" in api_js
    assert "allowNoContent: true" in api_js
    assert "validateResultOut(res, commitmentId)" in api_js


def test_g1_http_static_serving_and_no_secrets():
    client = TestClient(app)
    res_root = client.get("/")
    assert res_root.status_code == 200
    assert "/static/v3/main.js" in res_root.text
    assert "/static/v3/styles.css" in res_root.text

    for path in [
        "/static/v3/main.js",
        "/static/v3/styles.css",
        "/static/v3/auth/auth-pages.js",
        "/static/v3/shared/api-client.js",
        "/static/v3/shared/donor-views.js",
        "/static/v3/shared/recipient-views.js",
        "/static/v3/shared/admin-views.js",
        "/static/v3/shared/catalog-ai-widgets.js",
    ]:
        resp = client.get(path)
        assert resp.status_code == 200, f"Failed to serve {path}"
        assert "GROQ_API_KEY" not in resp.text
        assert "gsk_" not in resp.text


def test_g1_auth_lifecycle_and_atomic_concurrent_rate_limiting_r08(tmp_path, monkeypatch):
    test_db = tmp_path / "g1_e2e.db"
    monkeypatch.setattr(db, "DB_PATH", test_db)
    reset_rate_limits()
    db.initialize()
    with db.get_db(write=True) as conn:
        for k, v in proposed_settings().items():
            put_setting(conn, k, v)
    create_admin("admin_g1", "Admin G1", "AdminPass12345")

    client = TestClient(app)

    # 1. Public register: DONOR succeeds; ADMIN rejected (422)
    r_donor = client.post(
        "/api/v3/auth/register",
        json={
            "username": "donor_g1",
            "display_name": "Donor G1",
            "password": "DonorPass12345",
            "role": "DONOR",
        },
    )
    assert r_donor.status_code == 201
    assert r_donor.json()["role"] == "DONOR"

    r_admin_pub = client.post(
        "/api/v3/auth/register",
        json={
            "username": "hacker_admin",
            "display_name": "Hacker",
            "password": "HackerPass12345",
            "role": "ADMIN",
        },
    )
    assert r_admin_pub.status_code == 422

    # 2. Login, /auth/me, role boundary (403), logout replay protection (401)
    login_donor = client.post(
        "/api/v3/auth/login",
        json={"username": "donor_g1", "password": "DonorPass12345"},
    )
    assert login_donor.status_code == 200
    donor_token = login_donor.json()["access_token"]
    donor_headers = {"Authorization": f"Bearer {donor_token}"}

    assert client.get("/api/v3/auth/me", headers=donor_headers).status_code == 200
    assert client.get("/api/v3/inventory", headers=donor_headers).status_code == 403
    assert client.get("/api/v3/admin/reconciliation", headers=donor_headers).status_code == 403
    assert client.post("/api/v3/auth/logout", headers=donor_headers).status_code == 204
    assert client.get("/api/v3/auth/me", headers=donor_headers).status_code == 401

    # 3. R08 Concurrent atomic admission: threshold=2, 5 parallel wrong logins -> exactly 2x401 and 3x429
    monkeypatch.setattr(auth_mod, "LOGIN_MAX_PER_USER", 2)
    monkeypatch.setattr(auth_mod, "LOGIN_MAX_PER_IP", 100)
    reset_rate_limits()

    barrier = threading.Barrier(2, timeout=5)
    orig_verify = auth_mod.verify_password

    def synced_verify(password, encoded):
        try:
            barrier.wait()
        except threading.BrokenBarrierError:
            pass
        return orig_verify(password, encoded)

    monkeypatch.setattr(auth_mod, "verify_password", synced_verify)

    def attempt_bad_login(_):
        with TestClient(app) as c:
            return c.post("/api/v3/auth/login", json={"username": "donor_g1", "password": "WrongPassword999"})

    with ThreadPoolExecutor(max_workers=5) as pool:
        responses = list(pool.map(attempt_bad_login, range(5)))

    statuses = sorted(r.status_code for r in responses)
    assert statuses == [401, 401, 429, 429, 429], f"Expected atomic [401,401,429,429,429], got {statuses}"
    for r in responses:
        if r.status_code == 429:
            assert "Retry-After" in r.headers

    # Recovery after reset
    reset_rate_limits()
    monkeypatch.setattr(auth_mod, "verify_password", orig_verify)
    ok_again = client.post("/api/v3/auth/login", json={"username": "donor_g1", "password": "DonorPass12345"})
    assert ok_again.status_code == 200


def test_r05_r09_executable_js_durable_storage_and_401_replay():
    """Executable Node.js behavioral regression for R05 storage fail-safe, 401 replay retention, and R09 ResultOut."""
    node_bin = shutil.which("node")
    if not node_bin:
        return

    dom_url = (STATIC_V3 / "shared" / "dom.js").resolve().as_uri()
    api_url = (STATIC_V3 / "shared" / "api-client.js").resolve().as_uri()

    script = f"""
import assert from 'node:assert/strict';

const store = new Map();
let denyWrites = true;
let mismatchReadBack = false;

globalThis.window = {{
  sessionStorage: {{
    getItem(k) {{
      if (mismatchReadBack) return '{{"corrupted":true}}';
      return store.has(k) ? store.get(k) : null;
    }},
    setItem(k, v) {{
      if (denyWrites) throw new Error('QuotaExceededError');
      store.set(k, String(v));
    }},
    removeItem(k) {{
      store.delete(k);
    }},
  }},
}};

const dom = await import('{dom_url}');
const apiMod = await import('{api_url}');

// 1. Storage denies writes: two consecutive attempts must BOTH throw and leave 0 intents
const scope = 'u42:recip-recv-10';
assert.throws(() => dom.prepareDurableHandoverIntent(scope, {{ quantity: 2, reason: 'r1' }}));
assert.equal(dom.getHandoverIntent(scope), null);
assert.throws(() => dom.prepareDurableHandoverIntent(scope, {{ quantity: 2, reason: 'r1' }}));
assert.equal(dom.getHandoverIntent(scope), null);

// 2. Read-back mismatch must also throw and block dispatch
denyWrites = false;
mismatchReadBack = true;
assert.throws(() => dom.prepareDurableHandoverIntent(scope, {{ quantity: 2, reason: 'r1' }}));
mismatchReadBack = false;
store.clear();

// 3. Storage restored: creates durable intent; 401 on replay retains intent; same key replayed
const first = dom.prepareDurableHandoverIntent(scope, {{ quantity: 2, reason: 'ok' }});
assert.equal(first.wasAlreadyUncertain, false);
assert.ok(first.intent.event_key);
assert.equal(dom.shouldRetainUncertainIntent({{ status: 0, code: 'NETWORK_ERROR' }}, false), true);

const replay = dom.prepareDurableHandoverIntent(scope, {{ quantity: 999, reason: 'changed' }});
assert.equal(replay.wasAlreadyUncertain, true);
assert.equal(replay.intent.event_key, first.intent.event_key);
assert.equal(replay.intent.payload.quantity, 2);

// Replay hits 401 (expired session): must STILL retain intent
assert.equal(dom.shouldRetainUncertainIntent({{ status: 401, code: 'HTTP_401' }}, replay.wasAlreadyUncertain), true);
assert.equal(dom.getHandoverIntent(scope).event_key, first.intent.event_key);

// 4. R09 ResultOut strict validator
assert.throws(() => apiMod.validateResultOut(null, 10));
assert.throws(() => apiMod.validateResultOut({{}}, 10));
assert.throws(() => apiMod.validateResultOut([], 10));
assert.throws(() => apiMod.validateResultOut({{
  commitment_id: 99, run_id: 1, lot_id: 1, request_line_id: 1, item_type_id: 'NOTEBOOK',
  quantity: 5, received_quantity: 2, cancelled_quantity: 0, reserved_quantity: 3, ready_at: '2026-11-29T00:00:00Z'
}}, 10));
const valid = apiMod.validateResultOut({{
  commitment_id: 10, run_id: 1, lot_id: 1, request_line_id: 1, item_type_id: 'NOTEBOOK',
  quantity: 5, received_quantity: 2, cancelled_quantity: 0, reserved_quantity: 3, ready_at: '2026-11-29T00:00:00Z'
}}, 10);
assert.equal(valid.commitment_id, 10);
"""
    proc = subprocess.run(
        [node_bin, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"Node JS behavioral test failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
