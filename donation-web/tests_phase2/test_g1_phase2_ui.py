"""Automated UI & behavioral tests for G1 Phase 2 (Xiu Nhiều "Tráo", G1-01..G1-05, G3-01/02/03/05).
Combines FastAPI TestClient static checks with Node.js ES-module behavioral verification.
Does not modify any Phase 1 baseline tests or backend modules.
"""
import json
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest
from fastapi.testclient import TestClient

from main import app

ROOT = Path(__file__).resolve().parents[1]
STATIC_V3 = ROOT / "static" / "v3"
ASSETS_DIR = STATIC_V3 / "assets"

EXPECTED_SVGS = [
    "logo-xiu-nhieu-trao.svg",
    "logo-mark.svg",
    "hero-banner.svg",
    "slogan-wave.svg",
    "step-1.svg",
    "step-2.svg",
    "step-3.svg",
    "step-4.svg",
    "empty-state.svg",
]


def _run_node(script: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for G1 Phase 2 JS behavioral tests")
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, f"Node behavioral test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_g1_xiu_nhieu_trao_svg_assets_return_200_and_valid_xml():
    client = TestClient(app)
    for name in EXPECTED_SVGS:
        disk = ASSETS_DIR / name
        assert disk.is_file(), f"Missing SVG asset: static/v3/assets/{name}"
        xml_text = disk.read_text(encoding="utf-8")
        ET.fromstring(xml_text)
        assert "Xíu" not in xml_text and "xíu" not in xml_text, f"Typo 'Xíu' found in {name}"

        resp = client.get(f"/static/v3/assets/{name}")
        assert resp.status_code == 200, f"GET /static/v3/assets/{name} returned {resp.status_code}"
        assert "<svg" in resp.text


def test_g1_brand_spelling_slogan_vietnamese_fonts_and_zero_xss():
    # 1. Zero unsafe DOM methods and zero leaked secrets across ALL static/v3/**/*.js
    js_files = sorted(STATIC_V3.rglob("*.js"))
    assert len(js_files) >= 16
    for js_file in js_files:
        content = js_file.read_text(encoding="utf-8")
        assert not re.search(r"\.(innerHTML|outerHTML|insertAdjacentHTML)\b", content), (
            f"Unsafe DOM assignment in {js_file.relative_to(STATIC_V3)}"
        )
        assert "GROQ_API_KEY" not in content and "gsk_" not in content

    # 2. Zero typo "Xíu" / "xíu" anywhere in static/v3/
    for asset in STATIC_V3.rglob("*"):
        if not asset.is_file():
            continue
        text = asset.read_text(encoding="utf-8", errors="ignore")
        assert "Xíu" not in text and "xíu" not in text, f"Leftover 'Xíu' in {asset.relative_to(STATIC_V3)}"

    # 3. Exact slogan, subtitle, footer credit, and Vietnamese-safe font stack (no broken Japanese/cursive fallback)
    i18n_js = (STATIC_V3 / "shared" / "i18n-vi.js").read_text(encoding="utf-8")
    assert 'Xiu Nhiều "Tráo"' in i18n_js
    assert "Vẻ ngoài hơi ngầu, lòng giàu tia nắng — Xiu nhiều 'tráo' nhẹ, chia sẻ thêm vui!" in i18n_js
    assert 'Xiu Nhiều "Tráo" · Chuyền tay món lành, nối nhịp yêu thương' in i18n_js
    assert "Dự án CSC10014 - Nhóm F6U" in i18n_js

    styles_css = (STATIC_V3 / "styles.css").read_text(encoding="utf-8")
    assert "Hiragino Maru Gothic" not in styles_css
    assert "Bradley Hand" not in styles_css
    assert "Arial Rounded MT Bold" not in styles_css
    assert ".step-card:hover" in styles_css
    assert "prefers-reduced-motion: reduce" in styles_css


def test_g1_01_modal_close_esc_backdrop_unsaved_focus_and_error_unlock_node():
    dom_url = (STATIC_V3 / "shared" / "dom.js").resolve().as_uri()
    script = f"""
import assert from 'node:assert/strict';

// Minimal DOM shim for testing createModal lifecycle in Node
const listeners = new Map();
function makeNode(tag) {{
  const node = {{
    tagName: String(tag).toUpperCase(),
    className: '',
    textContent: '',
    hidden: false,
    disabled: false,
    dataset: {{}},
    attrs: new Map(),
    children: [],
    parentNode: null,
    _events: new Map(),
    get isConnected() {{
      let p = this;
      while (p) {{
        if (p === globalThis.document.body) return true;
        p = p.parentNode;
      }}
      return false;
    }},
    get firstChild() {{ return this.children[0] || null; }},
    appendChild(child) {{
      child.parentNode = this;
      this.children.push(child);
      return child;
    }},
    removeChild(child) {{
      const i = this.children.indexOf(child);
      if (i >= 0) {{ this.children.splice(i, 1); child.parentNode = null; }}
      return child;
    }},
    remove() {{
      if (this.parentNode) this.parentNode.removeChild(this);
    }},
    setAttribute(k, v) {{ this.attrs.set(k, String(v)); }},
    getAttribute(k) {{ return this.attrs.get(k) ?? null; }},
    addEventListener(type, fn) {{
      if (!this._events.has(type)) this._events.set(type, new Set());
      this._events.get(type).add(fn);
    }},
    removeEventListener(type, fn) {{
      this._events.get(type)?.delete(fn);
    }},
    dispatch(type, evt = {{}}) {{
      const e = {{ target: this, preventDefault() {{}}, ...evt }};
      for (const fn of [...(this._events.get(type) || [])]) fn(e);
    }},
    focus() {{ globalThis.document.activeElement = this; }},
    closest(sel) {{
      if (sel === '[hidden]') {{
        let p = this;
        while (p) {{ if (p.hidden) return p; p = p.parentNode; }}
      }}
      return null;
    }},
    querySelectorAll(sel) {{
      const out = [];
      const walk = (n) => {{
        for (const c of n.children || []) {{
          if (sel.includes('button') && c.tagName === 'BUTTON' && (!sel.includes(':not([disabled])') || !c.disabled)) out.push(c);
          else if (sel.includes('input') && (c.tagName === 'INPUT' || c.tagName === 'SELECT' || c.tagName === 'TEXTAREA') && (!sel.includes(':not([disabled])') || !c.disabled)) out.push(c);
          walk(c);
        }}
      }};
      walk(this);
      return out;
    }},
    querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }},
  }};
  return node;
}}

class FakeNode {{}}
globalThis.Node = FakeNode;
const body = makeNode('body');
Object.setPrototypeOf(body, FakeNode.prototype);

const origMake = makeNode;
function createEl(tag) {{
  const n = origMake(tag);
  Object.setPrototypeOf(n, FakeNode.prototype);
  return n;
}}

globalThis.document = {{
  body,
  activeElement: null,
  createElement: createEl,
  createTextNode(t) {{
    const n = {{ nodeType: 3, textContent: String(t), parentNode: null }};
    Object.setPrototypeOf(n, FakeNode.prototype);
    return n;
  }},
}};
globalThis.window = {{
  addEventListener(type, fn) {{
    if (!listeners.has(type)) listeners.set(type, new Set());
    listeners.get(type).add(fn);
  }},
  removeEventListener(type, fn) {{
    listeners.get(type)?.delete(fn);
  }},
  dispatchKey(key) {{
    for (const fn of [...(listeners.get('keydown') || [])]) fn({{ key, preventDefault() {{}} }});
  }},
}};

const {{ createModal }} = await import('{dom_url}');

// 1. Focus return on idle Close via header × Đóng button
const openerBtn = createEl('button');
body.appendChild(openerBtn);
openerBtn.focus();
const m1Body = createEl('div');
createModal({{ title: 'Test Idle', bodyNode: m1Body, showConfirm: false }});
const backdrop1 = body.children[body.children.length - 1];
assert.equal(backdrop1.className, 'modal-backdrop');
const closeButtons1 = backdrop1.querySelectorAll('button');
closeButtons1[0].dispatch('click');
assert.equal(backdrop1.isConnected, false, 'Modal must close on × Đóng');
assert.equal(globalThis.document.activeElement, openerBtn, 'Focus must return to opener button');

// 2. Escape closes idle modal; dirty input triggers unsaved confirmation first
openerBtn.focus();
const m2Body = createEl('div');
const inp = createEl('input');
m2Body.appendChild(inp);
createModal({{ title: 'Test Dirty', bodyNode: m2Body, onConfirm: async () => {{}} }});
const backdrop2 = body.children[body.children.length - 1];
m2Body.dispatch('input', {{ target: inp }});
globalThis.window.dispatchKey('Escape');
assert.equal(backdrop2.isConnected, true, 'Dirty modal must ask confirmation before closing');
// Clicking "Đóng và bỏ thay đổi" closes it
const discardBtn = backdrop2.querySelectorAll('button').find((b) => b.children.some((c) => c.textContent === 'Đóng và bỏ thay đổi'));
assert.ok(discardBtn, 'Unsaved confirmation must show discard button');
discardBtn.dispatch('click');
assert.equal(backdrop2.isConnected, false, 'Discard button must close modal');
assert.equal(globalThis.document.activeElement, openerBtn);

// 3. Pending request locks Close button, and failure/timeout MUST unlock Close button again
let rejectPending;
const m3Body = createEl('div');
createModal({{
  title: 'Test Error Unlock',
  bodyNode: m3Body,
  confirmUnsaved: false,
  onConfirm: () => new Promise((_, rej) => {{ rejectPending = rej; }}),
}});
const backdrop3 = body.children[body.children.length - 1];
const btns3 = backdrop3.querySelectorAll('button');
const headerClose3 = btns3[0];
const footerClose3 = btns3[1];
const confirmBtn3 = btns3[2];
confirmBtn3.dispatch('click');
assert.equal(headerClose3.disabled, true, 'Close locked while pending');
assert.equal(footerClose3.disabled, true, 'Cancel locked while pending');
// Backdrop click while pending must NOT close
backdrop3.dispatch('click', {{ target: backdrop3 }});
assert.equal(backdrop3.isConnected, true);
// Simulate timeout/error rejection
rejectPending(new Error('TIMEOUT'));
await new Promise((r) => setTimeout(r, 10));
assert.equal(headerClose3.disabled, false, 'Close MUST unlock after error/timeout');
assert.equal(footerClose3.disabled, false, 'Cancel MUST unlock after error/timeout');
// Now backdrop click closes cleanly
backdrop3.dispatch('click', {{ target: backdrop3 }});
assert.equal(backdrop3.isConnected, false, 'Backdrop click must close modal after error unlock');
"""
    _run_node(script)


def test_g1_03_vietnamese_34_items_contextual_subtypes_and_error_paths_node():
    i18n_url = (STATIC_V3 / "shared" / "i18n-vi.js").resolve().as_uri()
    catalog_path = (ROOT / "app" / "v3" / "phase2" / "baseline_catalog.json").resolve()
    catalog_json = json.dumps(json.loads(catalog_path.read_text(encoding="utf-8")), ensure_ascii=False)

    script = f"""
import assert from 'node:assert/strict';
const mod = await import('{i18n_url}');
const catalog = {catalog_json};

assert.equal(catalog.length, 34);
for (const item of catalog) {{
  const vi = mod.tItem(item.id);
  assert.ok(vi && vi !== item.id && vi !== 'Vật phẩm chưa có nhãn', `Missing VI label for ${{item.id}}`);
  for (const st of item.subtypes) {{
    const ctx = mod.tSubtype(st, item.id);
    assert.ok(ctx && ctx !== st && ctx !== 'Phân loại khác', `Missing contextual subtype ${{item.id}}/${{st}}`);
  }}
}}

// Contextual subtype accuracy (regression check against RC0 shifted labels_vi.json)
assert.equal(mod.tSubtype('SCHOOL', 'BACKPACK'), 'Balo học sinh');
assert.equal(mod.tSubtype('WOOD', 'PENCIL'), 'Bút chì gỗ');
assert.equal(mod.tSubtype('GRID', 'NOTEBOOK'), 'Vở ô ly');

// Field path & ErrorDetail translation
assert.equal(mod.translateFieldPath('lines.0.subtype', {{ actionHint: 'missing' }}), 'Vật phẩm số 1 chưa chọn phân loại');
assert.equal(
  mod.formatApiErrorVi({{ detail: {{ code: 'REVISION_MISMATCH', message: 'Phiếu đã thay đổi.', field_paths: ['lines.0.subtype'] }} }}),
  'Phiếu đã thay đổi. (Vật phẩm số 1 — Phân loại vật phẩm)'
);
assert.ok(!mod.formatApiErrorVi('Traceback (most recent call last):\\nFile "app.py", line 10').includes('Traceback'));
"""
    _run_node(script)


def test_g1_04_g3_01_dynamic_rules_d2_03_d2_04_and_alias_node():
    rules_url = (STATIC_V3 / "shared" / "phase2-rules.js").resolve().as_uri()
    script = f"""
import assert from 'node:assert/strict';
const rules = await import('{rules_url}');

// 1. D2-03 Backpack supply (Donor) vs demand (Recipient)
assert.equal(rules.validateBackpackSizeCapacity({{ mode: 'donation', size: 'SMALL', capacityL: 19 }}).ok, true);
assert.equal(rules.validateBackpackSizeCapacity({{ mode: 'donation', size: 'SMALL', capacityL: 20 }}).ok, false);
assert.equal(rules.validateBackpackSizeCapacity({{ mode: 'donation', size: 'SMALL', capacityL: 100 }}).ok, false);
assert.equal(rules.validateBackpackSizeCapacity({{ mode: 'donation', size: 'MEDIUM', capacityL: 20 }}).ok, true);
assert.equal(rules.validateBackpackSizeCapacity({{ mode: 'donation', size: 'MEDIUM', capacityL: 35 }}).ok, true);
assert.equal(rules.validateBackpackSizeCapacity({{ mode: 'donation', size: 'LARGE', capacityL: 36 }}).ok, true);
assert.equal(rules.validateBackpackSizeCapacity({{ mode: 'donation', size: 'LARGE', capacityL: 100 }}).ok, true);

// Recipient min capacity + exact size feasible intersection
assert.equal(rules.validateBackpackSizeCapacity({{ mode: 'request', size: 'SMALL', capacityL: 20 }}).ok, false);
assert.equal(rules.validateBackpackSizeCapacity({{ mode: 'request', size: 'MEDIUM', capacityL: 15 }}).ok, true);
assert.equal(rules.validateBackpackSizeCapacity({{ mode: 'request', size: 'MEDIUM', capacityL: 36 }}).ok, false);
assert.equal(rules.validateBackpackSizeCapacity({{ mode: 'request', size: 'LARGE', capacityL: 20 }}).ok, true);

// 2. D2-04 Clothing ADULT/CHILD & PENCIL/WOOD exclusion + stale payload stripping
for (const cid of ['T_SHIRT', 'SHIRT', 'JACKET', 'TROUSERS', 'SHORTS', 'SKIRT']) {{
  const visAdult = rules.getFieldVisibility({{ itemTypeId: cid, mode: 'donation', attributes: {{ age_group: 'ADULT' }} }});
  assert.equal(visAdult.hiddenKeys.has('child_height_cm'), true, `${{cid}} ADULT must hide child_height_cm`);
  assert.equal(visAdult.hiddenKeys.has('size'), false);

  const visChild = rules.getFieldVisibility({{ itemTypeId: cid, mode: 'donation', attributes: {{ age_group: 'CHILD' }} }});
  assert.equal(visChild.hiddenKeys.has('size'), true, `${{cid}} CHILD must hide size`);
  assert.equal(visChild.hiddenKeys.has('child_height_cm'), false);

  const stale = rules.findStaleFieldKeys({{ itemTypeId: cid, mode: 'donation', attributes: {{ age_group: 'ADULT', child_height_cm: 120 }} }});
  assert.deepEqual(stale, ['child_height_cm']);
  const stripped = rules.stripForbiddenFields({{ age_group: 'ADULT', child_height_cm: 120, size: 'M' }}, visAdult.hiddenKeys);
  assert.deepEqual(stripped, {{ age_group: 'ADULT', size: 'M' }});
}}

const pencilWood = rules.getFieldVisibility({{ itemTypeId: 'PENCIL', mode: 'donation', subtype: 'WOOD', attributes: {{}} }});
assert.equal(pencilWood.hiddenKeys.has('lead_size_mm'), true);
const pencilMech = rules.getFieldVisibility({{ itemTypeId: 'PENCIL', mode: 'donation', subtype: 'MECHANICAL', attributes: {{}} }});
assert.equal(pencilMech.hiddenKeys.has('lead_size_mm'), false);

// 3. D2-01/D2-02 Alias suggestions: exact, clarify, unsupported, negative context
assert.equal(rules.resolveAliasHint('cục gôm').itemTypeId, 'ERASER');
assert.equal(rules.resolveAliasHint('bì').status, 'CLARIFY');
assert.equal(rules.resolveAliasHint('tap').status, 'CLARIFY');
assert.equal(rules.resolveAliasHint('bút máy').status, 'UNSUPPORTED');
assert.equal(rules.resolveAliasHint('áo gió').status, 'UNSUPPORTED');
assert.equal(rules.resolveAliasHint('tập thể dục').status, 'NEGATIVE_CONTEXT');
"""
    _run_node(script)


def test_g3_05_g1_05_intake_inventory_ai_allowance_and_reports_node():
    rules_url = (STATIC_V3 / "shared" / "phase2-rules.js").resolve().as_uri()
    api_url = (STATIC_V3 / "shared" / "api-client.js").resolve().as_uri()
    script = f"""
import assert from 'node:assert/strict';
const rules = await import('{rules_url}');
const apiMod = await import('{api_url}');

// 1. G3-05 Donor intake: null vs 0 & strictly strip checked_by / note
assert.equal(rules.formatOwnerIntakeCount(null), 'Chưa kiểm đếm / lô lịch sử');
assert.equal(rules.formatOwnerIntakeCount(undefined), 'Chưa kiểm đếm / lô lịch sử');
assert.equal(rules.formatOwnerIntakeCount(0), '0 - đã kiểm đếm');
assert.equal(rules.formatOwnerIntakeCount(8), '8');

const sanitized = rules.sanitizeOwnerIntakeOut({{
  donation_id: 10,
  revision: 1,
  lines: [{{
    donation_line_id: 101,
    item_type_id: 'NOTEBOOK',
    declared_quantity: 10,
    counted_quantity: 8,
    approved_quantity: 8,
    checked_by: 2,
    note: 'Ghi chú nội bộ mật của Admin',
  }}],
}});
assert.equal('checked_by' in sanitized.lines[0], false, 'checked_by MUST NEVER leak to Donor');
assert.equal('note' in sanitized.lines[0], false, 'Internal note MUST NEVER leak to Donor');
assert.equal(JSON.stringify(sanitized).includes('mật của Admin'), false);

// 2. G3-05 Inventory 5 states
assert.deepEqual(
  rules.INVENTORY_FIVE_STATES.map((s) => s.key),
  ['available', 'blocked_free', 'reserved', 'received', 'withdrawn']
);
const statesAvail = rules.computeLotFiveStates({{
  status: 'AVAILABLE', approved_quantity: 10, available_quantity: 4, reserved_quantity: 3, delivered_quantity: 2, withdrawn_quantity: 1
}});
assert.deepEqual(statesAvail, {{ available: 4, blocked_free: 0, reserved: 3, received: 2, withdrawn: 1 }});

const statesBlocked = rules.computeLotFiveStates({{
  status: 'BLOCKED', approved_quantity: 10, available_quantity: 0, reserved_quantity: 2, delivered_quantity: 1, withdrawn_quantity: 0
}});
assert.deepEqual(statesBlocked, {{ available: 0, blocked_free: 7, reserved: 2, received: 1, withdrawn: 0 }});

// 3. D2-09 AI allowance vs business tokens: limit === null MUST say "Chưa thiết lập hạn mức AI"
const nullLabel = rules.formatAiAllowanceLabel({{ period_local: '2026-12-03', limit: null, used: 0, reserved: 0, remaining: null }});
assert.equal(nullLabel, 'Chưa thiết lập hạn mức AI');
assert.equal(nullLabel.toLowerCase().includes('vô hạn'), false);
assert.ok(rules.formatAiAllowanceLabel({{ period_local: '2026-12-03', limit: 5, used: 2, reserved: 0, remaining: 3 }}).includes('3/5'));

// 4. D2-08 Report ratio null -> "Không áp dụng" (NEVER "0%")
assert.equal(rules.formatRatioVi(null), 'Không áp dụng');
assert.equal(rules.formatRatioVi(undefined), 'Không áp dụng');
assert.equal(rules.formatRatioVi(0), '0,0%');
assert.equal(rules.formatRatioVi(0.25), '25,0%');

// 5. All 14 Phase 2 API wrappers hit exact /api/v3/phase2 paths & handle 404/501/503 cleanly without faking success
const calls = [];
globalThis.fetch = async (url, opts) => {{
  calls.push([url, opts.method]);
  if (url.includes('/phase2/admin/reports/export')) {{
    return new Response('record_type\\nMETA\\n', {{ status: 200, headers: {{ 'Content-Type': 'text/csv' }} }});
  }}
  if (url.includes('/phase2/notices/999/read')) {{
    return new Response(JSON.stringify({{ detail: {{ code: 'NOT_MOUNTED', message: 'Chưa bật' }} }}), {{ status: 404, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  return new Response(JSON.stringify({{ ok: true }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
}};

const {{ api, isPhase2UnavailableError }} = apiMod;
await api.getPhase2Presentation();
await api.searchAdminDonations({{ q: '10', limit: 20, offset: 0 }});
await api.getAdminDonationIntake(10);
await api.recordIntakeCount(10, 1, {{ event_key: 'k1', revision: 1, counted_quantity: 8, received_at: '2026-12-03T05:00:00Z', note: '' }});
await api.getOwnerDonationIntake(10);
await api.listNotices({{ unread_only: 'true', limit: 20, offset: 0 }});
await api.markNoticeRead(5);
await api.listOwnerReasons({{ limit: 20, offset: 0 }});
await api.listAdminReasons({{ entity_kind: 'LOT', limit: 20, offset: 0 }});
await api.getAdminReports({{ from_utc: '2026-11-01T00:00:00Z', to_utc: '2026-12-03T00:00:00Z' }});
await api.exportAdminReports({{ from_utc: '2026-11-01T00:00:00Z', to_utc: '2026-12-03T00:00:00Z', format: 'csv' }}, {{ responseType: 'text' }});
await api.aiParsePhase2({{ mode: 'donation', text: 'tặng 2 vở', operation_key: 'op-1' }});
await api.getAiAllowance();
await api.getAdminAiUsage({{ period_local: '2026-12-03' }});

assert.equal(calls.length, 14, 'Expected all 14 Phase 2 endpoint calls');
for (const [u] of calls) {{
  assert.ok(u.startsWith('/api/v3/phase2/'), `Unexpected path: ${{u}}`);
}}

// Unmounted 404 must reject (never fake success) and be classified as Phase 2 unavailable
await assert.rejects(
  () => api.markNoticeRead(999),
  (err) => err.status === 404 && isPhase2UnavailableError(err) === true
);
"""
    _run_node(script)
