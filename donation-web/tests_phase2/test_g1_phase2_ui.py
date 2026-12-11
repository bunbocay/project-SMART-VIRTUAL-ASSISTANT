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
  getElementById: () => null,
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


def test_g1_batch1_catalog_svgs_cover_all_34_types_and_subtypes():
    catalog_path = (ROOT / "app" / "v3" / "phase2" / "baseline_catalog.json").resolve()
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert len(catalog) == 34

    catalog_svg_dir = ASSETS_DIR / "catalog"
    assert catalog_svg_dir.is_dir(), "Missing static/v3/assets/catalog directory"

    expected_scale_svgs = [
        "scale_backpack_d2_03.svg",
        "scale_clothing_age_d2_04.svg",
        "scale_notebook_paper.svg",
        "scale_pencil_d2_04.svg",
        "scale_blanket_size.svg",
        "scale_school_bag.svg",
        "scale_pencil_case.svg",
        "scale_pillow_size.svg",
    ]

    client = TestClient(app)
    checked_files = []
    for item in catalog:
        for sub in item["subtypes"]:
            fname = f"{item['id'].lower()}__{sub.lower()}.svg"
            svg_path = catalog_svg_dir / fname
            assert svg_path.is_file(), f"Missing catalog SVG: {fname}"
            xml_text = svg_path.read_text(encoding="utf-8")
            ET.fromstring(xml_text)
            assert "Xíu" not in xml_text and "xíu" not in xml_text
            resp = client.get(f"/static/v3/assets/catalog/{fname}")
            assert resp.status_code == 200
            assert "<svg" in resp.text
            checked_files.append(fname)

    assert len(checked_files) == 55
    for fname in expected_scale_svgs:
        svg_path = catalog_svg_dir / fname
        assert svg_path.is_file(), f"Missing scale diagram SVG: {fname}"
        xml_text = svg_path.read_text(encoding="utf-8")
        ET.fromstring(xml_text)
        assert "Xíu" not in xml_text and "xíu" not in xml_text
        resp = client.get(f"/static/v3/assets/catalog/{fname}")
        assert resp.status_code == 200

    visuals_url = (STATIC_V3 / "shared" / "catalog-visuals.js").resolve().as_uri()
    catalog_json = json.dumps(catalog, ensure_ascii=False)
    script = f"""
import assert from 'node:assert/strict';
const mod = await import('{visuals_url}');
const catalog = {catalog_json};
assert.equal(mod.CATALOG_REFERENCE_DISCLAIMER, 'Hình ảnh chỉ mang tính chất tham khảo');
for (const item of catalog) {{
  for (const sub of item.subtypes) {{
    const p = mod.getCatalogVisualPath(item.id, sub);
    assert.equal(p, `/static/v3/assets/catalog/${{item.id.toLowerCase()}}__${{sub.toLowerCase()}}.svg`);
  }}
}}
const bpScale = mod.getScaleDiagramInfo('BACKPACK', null);
assert.ok(bpScale && bpScale.src.endsWith('scale_backpack_d2_03.svg'));
assert.ok(bpScale.caption.includes('1–19') && bpScale.caption.includes('20–35') && bpScale.caption.includes('36–100'));
"""
    _run_node(script)


def test_g1_batch1_sidebar_collapse_logo_home_and_clean_labels():
    ai_html = (STATIC_V3 / "ai" / "index.html").read_text(encoding="utf-8")
    assert "F6 UNLIMITED / G2 AI DRAFT PARSER" not in ai_html
    assert "POST /api/v3/ai/parse" not in ai_html
    assert "không lưu localStorage" not in ai_html
    assert "Donor (donation)" not in ai_html
    assert 'href="/#/"' in ai_html

    auth_js = (STATIC_V3 / "auth" / "auth-pages.js").read_text(encoding="utf-8")
    assert "Chỉ dùng để kiểm tra khớp trên trình duyệt." not in auth_js
    assert "Quản trị viên" in auth_js

    p2_views = (STATIC_V3 / "shared" / "phase2-views.js").read_text(encoding="utf-8")
    assert "/api/v3/phase2/..." not in p2_views
    assert "/api/v3/phase2/ai/allowance" not in p2_views

    layout_url = (STATIC_V3 / "shared" / "layout.js").resolve().as_uri()
    script = f"""
import assert from 'node:assert/strict';

function makeClassList(node) {{
  const set = new Set();
  const sync = () => {{ node._className = [...set].join(' '); }};
  return {{
    add(...cls) {{ cls.filter(Boolean).forEach((c) => set.add(c)); sync(); }},
    remove(...cls) {{ cls.forEach((c) => set.delete(c)); sync(); }},
    contains(c) {{ return set.has(c); }},
    toggle(c, force) {{
      if (force === undefined) {{
        if (set.has(c)) {{ set.delete(c); sync(); return false; }}
        set.add(c); sync(); return true;
      }}
      if (force) set.add(c); else set.delete(c);
      sync();
      return Boolean(force);
    }},
    _setFromString(s) {{
      set.clear();
      String(s || '').trim().split(' ').filter(Boolean).forEach((c) => set.add(c));
      sync();
    }},
  }};
}}

class FakeNode {{}}
globalThis.Node = FakeNode;

function createEl(tag) {{
  const node = {{
    tagName: String(tag).toUpperCase(),
    _className: '',
    hidden: false,
    disabled: false,
    inert: false,
    dataset: {{}},
    attrs: new Map(),
    children: [],
    parentNode: null,
    _events: new Map(),
    get className() {{ return this._className; }},
    set className(v) {{ this.classList._setFromString(v); }},
    get firstChild() {{ return this.children[0] || null; }},
    appendChild(child) {{ child.parentNode = this; this.children.push(child); return child; }},
    removeChild(child) {{
      const i = this.children.indexOf(child);
      if (i >= 0) {{ this.children.splice(i, 1); child.parentNode = null; }}
      return child;
    }},
    setAttribute(k, v) {{ this.attrs.set(k, String(v)); }},
    getAttribute(k) {{ return this.attrs.get(k) ?? null; }},
    removeAttribute(k) {{ this.attrs.delete(k); }},
    addEventListener(type, fn) {{
      if (!this._events.has(type)) this._events.set(type, new Set());
      this._events.get(type).add(fn);
    }},
    removeEventListener(type, fn) {{ this._events.get(type)?.delete(fn); }},
    dispatch(type, evt = {{}}) {{
      const e = {{ target: this, preventDefault() {{}}, ...evt }};
      for (const fn of [...(this._events.get(type) || [])]) fn(e);
    }},
    focus() {{ globalThis.document.activeElement = this; }},
    contains(other) {{
      let p = other;
      while (p) {{ if (p === this) return true; p = p.parentNode; }}
      return false;
    }},
    querySelectorAll(sel) {{
      const out = [];
      const walk = (n) => {{
        if (!n || !Array.isArray(n.children)) return;
        for (const c of n.children) {{
          if (!c || typeof c.getAttribute !== 'function') continue;
          if (sel === 'a, button' && (c.tagName === 'A' || c.tagName === 'BUTTON')) out.push(c);
          else if (sel.startsWith('#') && c.getAttribute('id') === sel.slice(1)) out.push(c);
          else if (sel.startsWith('.') && c.classList && c.classList.contains(sel.slice(1))) out.push(c);
          walk(c);
        }}
      }};
      walk(this);
      return out;
    }},
    querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }},
  }};
  node.classList = makeClassList(node);
  Object.setPrototypeOf(node, FakeNode.prototype);
  return node;
}}

let mockIsMobile = false;
const mqListeners = new Set();
const winListeners = new Map();
const body = createEl('body');

globalThis.document = {{
  body,
  activeElement: null,
  createElement: createEl,
  createTextNode(t) {{
    const n = {{ nodeType: 3, textContent: String(t), parentNode: null }};
    Object.setPrototypeOf(n, FakeNode.prototype);
    return n;
  }},
  querySelector() {{ return null; }},
}};

globalThis.window = {{
  sessionStorage: {{ getItem() {{ return null; }}, setItem() {{}}, removeItem() {{}} }},
  localStorage: {{ removeItem() {{}} }},
  matchMedia() {{
    return {{
      get matches() {{ return mockIsMobile; }},
      addEventListener(_, fn) {{ mqListeners.add(fn); }},
      removeEventListener(_, fn) {{ mqListeners.delete(fn); }},
    }};
  }},
  addEventListener(type, fn) {{
    if (!winListeners.has(type)) winListeners.set(type, new Set());
    winListeners.get(type).add(fn);
  }},
  removeEventListener(type, fn) {{ winListeners.get(type)?.delete(fn); }},
}};

const {{ renderAppShell }} = await import('{layout_url}');

for (const role of ['DONOR', 'RECIPIENT', 'ADMIN']) {{
  const shell = renderAppShell({{
    user: {{ role, username: 'u1', display_name: 'User 1' }},
    currentHash: `#/${{role.toLowerCase()}}`,
    onLogout: async () => {{}},
    contentNode: createEl('div'),
  }});
  const brandLink = shell.querySelector('.brand-link');
  assert.ok(brandLink, `Missing brand link for ${{role}}`);
  assert.equal(brandLink.getAttribute('href'), '#/', `Logo must navigate to #/ for ${{role}}`);
  shell._cleanup();
}}

mockIsMobile = false;
const deskShell = renderAppShell({{
  user: {{ role: 'ADMIN', username: 'admin', display_name: 'Admin' }},
  currentHash: '#/admin',
  onLogout: async () => {{}},
  contentNode: createEl('div'),
}});
const sidebar = deskShell.querySelector('#role-sidebar');
const openBtn = deskShell.querySelector('#sidebar-open-btn');
const closeBtn = deskShell.querySelector('#sidebar-close-btn');
assert.equal(sidebar.inert, false);
assert.equal(openBtn.hidden, true);
closeBtn.dispatch('click');
assert.equal(deskShell.classList.contains('sidebar-collapsed'), true);
assert.equal(sidebar.inert, true);
assert.equal(openBtn.hidden, false);
assert.equal(openBtn.getAttribute('aria-expanded'), 'false');
openBtn.dispatch('click');
assert.equal(deskShell.classList.contains('sidebar-collapsed'), false);
assert.equal(sidebar.inert, false);
assert.equal(openBtn.hidden, true);
assert.equal(openBtn.getAttribute('aria-expanded'), 'true');
deskShell._cleanup();

mockIsMobile = true;
const mobShell = renderAppShell({{
  user: {{ role: 'DONOR', username: 'donor', display_name: 'Donor' }},
  currentHash: '#/donor',
  onLogout: async () => {{}},
  contentNode: createEl('div'),
}});
const mSidebar = mobShell.querySelector('#role-sidebar');
const mOpen = mobShell.querySelector('#sidebar-open-btn');
const mClose = mobShell.querySelector('#sidebar-close-btn');
assert.equal(mSidebar.inert, true);
assert.equal(mOpen.hidden, false);
mOpen.dispatch('click');
assert.equal(mSidebar.inert, false);
assert.equal(mSidebar.classList.contains('is-open'), true);
mClose.dispatch('click');
assert.equal(mSidebar.inert, true);
assert.equal(mSidebar.classList.contains('is-open'), false);
mobShell._cleanup();
"""
    _run_node(script)


def test_g1_batch1_polish_landing_assets_distinct_subtypes_and_floating_tools():
    client = TestClient(app)

    # 1. All 11 new landing carousel, category illustration, and trust commitment SVGs exist & return 200
    new_landing_svgs = [
        "hero-slide-proverb.svg",
        "hero-slide-community.svg",
        "hero-slide-metrics.svg",
        "cat-school-supplies.svg",
        "cat-clothing.svg",
        "cat-packaged-food.svg",
        "cat-beverage.svg",
        "cat-other.svg",
        "trust-individual.svg",
        "trust-verified.svg",
        "trust-privacy.svg",
        "alloc-intro.svg",
        "algo-a.svg",
        "algo-b.svg",
        "algo-c.svg",
    ]
    for name in new_landing_svgs:
        disk = ASSETS_DIR / name
        assert disk.is_file(), f"Missing landing SVG: {name}"
        xml_text = disk.read_text(encoding="utf-8")
        ET.fromstring(xml_text)
        assert "Xíu" not in xml_text and "xíu" not in xml_text
        resp = client.get(f"/static/v3/assets/{name}")
        assert resp.status_code == 200 and "<svg" in resp.text

    # 2. Every multi-subtype item in catalog must have distinct SVG drawings per subtype
    catalog_path = (ROOT / "app" / "v3" / "phase2" / "baseline_catalog.json").resolve()
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    for item in catalog:
        subs = item["subtypes"]
        if len(subs) > 1:
            svg_contents = [
                (ASSETS_DIR / "catalog" / f"{item['id'].lower()}__{s.lower()}.svg").read_text(encoding="utf-8")
                for s in subs
            ]
            assert len(set(svg_contents)) == len(subs), f"Duplicate subtype SVGs found for {item['id']}"

    # 3. index.html retains id="legacy-tools-bar", class="legacy-tools-bar", and all 9 standalone URLs
    index_html = (STATIC_V3 / "index.html").read_text(encoding="utf-8")
    assert 'id="legacy-tools-bar"' in index_html
    assert 'class="legacy-tools-bar"' in index_html
    for href in [
        "/static/v3/catalog/index.html",
        "/static/v3/ai/index.html",
        "/static/v3/donor.html",
        "/static/v3/inventory.html",
        "/static/v3/recipient/index.html",
        "/static/v3/queue/index.html",
        "/static/v3/allocation/index.html",
        "/static/v3/admin/index.html",
        "/static/v3/results/index.html",
    ]:
        assert href in index_html


def test_g1_batch1_polish_carousel_category_filter_and_detail_modal_node():
    auth_url = (STATIC_V3 / "auth" / "auth-pages.js").resolve().as_uri()
    widgets_url = (STATIC_V3 / "shared" / "catalog-ai-widgets.js").resolve().as_uri()

    script = f"""
import assert from 'node:assert/strict';

function makeClassList(node) {{
  const set = new Set();
  const sync = () => {{ node._className = [...set].join(' '); }};
  return {{
    add(...cls) {{ cls.filter(Boolean).forEach((c) => set.add(c)); sync(); }},
    remove(...cls) {{ cls.forEach((c) => set.delete(c)); sync(); }},
    contains(c) {{ return set.has(c); }},
    toggle(c, force) {{
      if (force === undefined) {{
        if (set.has(c)) {{ set.delete(c); sync(); return false; }}
        set.add(c); sync(); return true;
      }}
      if (force) set.add(c); else set.delete(c);
      sync();
      return Boolean(force);
    }},
    _setFromString(s) {{
      set.clear();
      String(s || '').trim().split(' ').filter(Boolean).forEach((c) => set.add(c));
      sync();
    }},
  }};
}}

class FakeNode {{}}
globalThis.Node = FakeNode;

function createEl(tag) {{
  const node = {{
    tagName: String(tag).toUpperCase(),
    _className: '',
    _value: null,
    dataset: {{}},
    attrs: new Map(),
    children: [],
    parentNode: null,
    _events: new Map(),
    get className() {{ return this._className; }},
    set className(v) {{ this.classList._setFromString(v); }},
    get hidden() {{ return this.attrs.has('hidden'); }},
    set hidden(v) {{ if (v) this.attrs.set('hidden', ''); else this.attrs.delete('hidden'); }},
    get disabled() {{ return this.attrs.has('disabled'); }},
    set disabled(v) {{ if (v) this.attrs.set('disabled', ''); else this.attrs.delete('disabled'); }},
    get value() {{
      if (this._value !== null) return this._value;
      if (this.tagName === 'SELECT') {{
        const firstOpt = this.children.find((c) => c && c.tagName === 'OPTION');
        if (firstOpt) return firstOpt.getAttribute('value') ?? firstOpt.textContent ?? '';
      }}
      return this.attrs.get('value') ?? '';
    }},
    set value(v) {{ this._value = String(v ?? ''); }},
    get firstChild() {{ return this.children[0] || null; }},
    get isConnected() {{
      let p = this;
      while (p) {{
        if (p === globalThis.document.body) return true;
        p = p.parentNode;
      }}
      return false;
    }},
    get textContent() {{
      return this.children.map((c) => c.textContent || '').join('');
    }},
    set textContent(v) {{
      this.children = [];
      if (v !== '' && v !== null && v !== undefined) {{
        this.appendChild(globalThis.document.createTextNode(String(v)));
      }}
    }},
    appendChild(child) {{ child.parentNode = this; this.children.push(child); return child; }},
    append(...items) {{ items.forEach((it) => {{ if (it) this.appendChild(it); }}); }},
    removeChild(child) {{
      const i = this.children.indexOf(child);
      if (i >= 0) {{ this.children.splice(i, 1); child.parentNode = null; }}
      return child;
    }},
    remove() {{ if (this.parentNode) this.parentNode.removeChild(this); }},
    setAttribute(k, v) {{ this.attrs.set(k, String(v)); }},
    getAttribute(k) {{ return this.attrs.get(k) ?? null; }},
    hasAttribute(k) {{ return this.attrs.has(k); }},
    removeAttribute(k) {{ this.attrs.delete(k); }},
    addEventListener(type, fn) {{
      if (!this._events.has(type)) this._events.set(type, new Set());
      this._events.get(type).add(fn);
    }},
    removeEventListener(type, fn) {{ this._events.get(type)?.delete(fn); }},
    dispatch(type, evt = {{}}) {{
      const e = {{ target: this, currentTarget: this, preventDefault() {{}}, ...evt }};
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
        if (!n || !Array.isArray(n.children)) return;
        for (const c of n.children) {{
          if (!c || typeof c.getAttribute !== 'function') continue;
          if (sel.startsWith('.') && c.classList && c.classList.contains(sel.slice(1))) out.push(c);
          else if (sel.includes('button') && c.tagName === 'BUTTON' && (!sel.includes(':not([disabled])') || !c.disabled)) out.push(c);
          else if (sel === 'a' && c.tagName === 'A') out.push(c);
          walk(c);
        }}
      }};
      walk(this);
      return out;
    }},
    querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }},
  }};
  node.classList = makeClassList(node);
  Object.setPrototypeOf(node, FakeNode.prototype);
  return node;
}}

const body = createEl('body');
const winListeners = new Map();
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
  location: {{ hash: '#/catalog?category=SCHOOL_SUPPLIES' }},
  history: {{ replaceState() {{}} }},
  sessionStorage: {{ getItem() {{ return null; }}, setItem() {{}}, removeItem() {{}} }},
  localStorage: {{ removeItem() {{}} }},
  matchMedia() {{ return {{ matches: true }}; }},
  addEventListener(type, fn) {{
    if (!winListeners.has(type)) winListeners.set(type, new Set());
    winListeners.get(type).add(fn);
  }},
  removeEventListener(type, fn) {{ winListeners.get(type)?.delete(fn); }},
  dispatchKey(key) {{
    for (const fn of [...(winListeners.get('keydown') || [])]) fn({{ key, preventDefault() {{}} }});
  }},
}};

globalThis.fetch = async (url) => {{
  if (String(url).includes('/health')) {{
    return new Response(JSON.stringify({{ ok: true }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (String(url).includes('/catalog/BACKPACK/fields')) {{
    return new Response(JSON.stringify({{
      item_type_id: 'BACKPACK', category: 'SCHOOL_SUPPLIES', unit: 'PIECE',
      subtype: {{ required: true, options: ['KIDS', 'SCHOOL', 'GENERAL', 'LAPTOP'] }},
      fields: [{{ key: 'size', kind: 'enum', required: false, values: ['SMALL', 'MEDIUM', 'LARGE'] }}],
      expiry_date: {{ applicable: false, required: false }},
    }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (String(url).includes('/catalog/presentation')) {{
    return new Response(JSON.stringify({{ policy_status: 'ACTIVE', conditional_rules: [] }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (String(url).includes('/catalog')) {{
    return new Response(JSON.stringify({{
      policy_status: 'ACTIVE',
      items: [
        {{ id: 'BACKPACK', category: 'SCHOOL_SUPPLIES', unit: 'PIECE', token_cost: 6, subtypes: ['KIDS', 'SCHOOL', 'GENERAL', 'LAPTOP'], aliases: ['ba lô'] }},
        {{ id: 'T_SHIRT', category: 'CLOTHING', unit: 'PIECE', token_cost: 3, subtypes: ['SHORT_SLEEVE', 'LONG_SLEEVE'], aliases: [] }},
      ],
    }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  return new Response(JSON.stringify({{}}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
}};

// 1. Landing carousel (4 slides, manual-only arrow/dot/keyboard, NO pause button) & 5 category filter links
const {{ renderLandingPage }} = await import('{auth_url}');
const ac1 = new AbortController();
const landing = renderLandingPage({{ user: null, signal: ac1.signal }});
const slides = landing.querySelectorAll('.hero-slide');
assert.equal(slides.length, 4, 'Carousel must have 4 slides');
assert.equal(landing.querySelector('.hero-pause-btn'), null, 'Manual-only carousel must NOT render pause button');
assert.equal(slides[0].hidden, false);
assert.equal(slides[1].hidden, true);
landing.querySelector('.hero-arrow-next').dispatch('click');
assert.equal(slides[0].hidden, true);
assert.equal(slides[1].hidden, false);
landing.querySelector('.hero-arrow-prev').dispatch('click');
assert.equal(slides[0].hidden, false);
landing.querySelector('.hero-carousel').dispatch('keydown', {{ key: 'ArrowRight' }});
assert.equal(slides[1].hidden, false);
landing.querySelector('.hero-carousel').dispatch('keydown', {{ key: 'ArrowLeft' }});
assert.equal(slides[0].hidden, false);
const catCards = landing.querySelectorAll('.category-pill-card');
assert.equal(catCards.length, 5, 'Landing must have 5 illustrated category cards');
assert.equal(catCards[0].getAttribute('href'), '#/catalog?category=SCHOOL_SUPPLIES');
assert.equal(catCards[1].getAttribute('href'), '#/catalog?category=CLOTHING');
ac1.abort();

// 2. Catalog pre-filtered by initialCategory + floating detail modal with scroll lock & Escape close
const {{ renderCatalogExplorer }} = await import('{widgets_url}');
const ac2 = new AbortController();
const explorer = renderCatalogExplorer({{ signal: ac2.signal, allowModeSwitch: true, initialCategory: 'SCHOOL_SUPPLIES' }});
body.appendChild(explorer);
await new Promise((r) => setTimeout(r, 20));
const visibleCards = explorer.querySelectorAll('.catalog-visual-card');
assert.equal(visibleCards.length, 1, 'Pre-filtered SCHOOL_SUPPLIES should show only matching category');
assert.equal(visibleCards[0].dataset.itemId, 'BACKPACK');

// Click "Xem sơ đồ & thuộc tính" -> opens centered modal and locks background scroll
const inspectBtn = visibleCards[0].querySelector('.catalog-card-cta');
inspectBtn.focus();
inspectBtn.dispatch('click');
await new Promise((r) => setTimeout(r, 20));
const modalBackdrop = body.querySelector('.modal-backdrop');
assert.ok(modalBackdrop, 'Clicking inspect must open modal dialog');
assert.ok(modalBackdrop.querySelector('.modal-dialog-xl'), 'Item detail modal must use enlarged XL dialog class');
assert.equal(body.classList.contains('modal-scroll-lock'), true, 'Modal must lock background scroll');
const closeDetailBtn = modalBackdrop.querySelectorAll('button').find((b) => b.textContent === 'Đóng chi tiết');
assert.ok(closeDetailBtn, 'Modal must display Đóng chi tiết button');

// Close via Escape -> removes modal, unlocks scroll, restores focus
globalThis.window.dispatchKey('Escape');
assert.equal(body.querySelector('.modal-backdrop'), null, 'Escape must close catalog detail modal');
assert.equal(body.classList.contains('modal-scroll-lock'), false, 'Closing modal must unlock background scroll');
assert.equal(globalThis.document.activeElement, inspectBtn, 'Focus must return to clicked inspect button');
ac2.abort();
"""
    _run_node(script)


def test_g1_batch2_vietnam_date_boundaries_and_analytics_charts_node():
    # Static CSS check for uniform hero slide dimensions and enlarged XL modal
    styles_css = (STATIC_V3 / "styles.css").read_text(encoding="utf-8")
    assert "height: 468px;" in styles_css
    assert ".hero-pause-btn" not in styles_css
    comp_css = (STATIC_V3 / "shared" / "components.css").read_text(encoding="utf-8")
    assert ".modal-dialog-xl" in comp_css
    assert "1160px" in comp_css

    charts_url = (STATIC_V3 / "shared" / "analytics-charts.js").resolve().as_uri()
    script = f"""
import assert from 'node:assert/strict';

class FakeNode {{}}
globalThis.Node = FakeNode;
function createEl(tag) {{
  const node = {{
    tagName: String(tag).toUpperCase(),
    className: '',
    attrs: new Map(),
    dataset: {{}},
    children: [],
    parentNode: null,
    _events: new Map(),
    get firstChild() {{ return this.children[0] || null; }},
    get textContent() {{ return this.children.map((c) => c.textContent || '').join(''); }},
    set textContent(v) {{ this.children = [globalThis.document.createTextNode(String(v))]; }},
    appendChild(child) {{ child.parentNode = this; this.children.push(child); return child; }},
    removeChild(child) {{ const i = this.children.indexOf(child); if (i >= 0) this.children.splice(i, 1); return child; }},
    setAttribute(k, v) {{ this.attrs.set(k, String(v)); }},
    getAttribute(k) {{ return this.attrs.get(k) ?? null; }},
    addEventListener(type, fn) {{
      if (!this._events.has(type)) this._events.set(type, new Set());
      this._events.get(type).add(fn);
    }},
  }};
  Object.setPrototypeOf(node, FakeNode.prototype);
  return node;
}}
globalThis.document = {{
  createElement: createEl,
  createTextNode(t) {{
    const n = {{ nodeType: 3, textContent: String(t), parentNode: null }};
    Object.setPrototypeOf(n, FakeNode.prototype);
    return n;
  }},
}};

const charts = await import('{charts_url}');

// 1. Vietnam Asia/Ho_Chi_Minh (+07:00) half-open [from, to) UTC boundary tests
// 2026-12-01 00:00:00+07:00 == 2026-11-30T17:00:00Z
// 2026-12-01 23:59:59+07:00 -> next day 00:00:00+07:00 == 2026-12-01T17:00:00Z
const fixedNow = new Date('2026-12-08T05:00:00Z'); // 12:00 VN
const singleDay = charts.buildVietnamDateRangeUtc('2026-12-01', '2026-12-01', fixedNow);
assert.equal(singleDay.from_utc, '2026-11-30T17:00:00Z');
assert.equal(singleDay.to_utc, '2026-12-01T17:00:00Z');
assert.equal(singleDay.clamped, false);

// Today VN (2026-12-08) must clamp to_utc to fixedNow (not future)
const clampedToday = charts.buildVietnamDateRangeUtc('2026-12-01', '2026-12-08', fixedNow);
assert.equal(clampedToday.from_utc, '2026-11-30T17:00:00Z');
assert.equal(clampedToday.to_utc, '2026-12-08T05:00:00Z');
assert.equal(clampedToday.clamped, true);

assert.throws(() => charts.buildVietnamDateRangeUtc('2026-12-01', '2026-12-09', fixedNow), /Ngày kết thúc/);

// > 366 days must throw
assert.throws(() => charts.buildVietnamDateRangeUtc('2025-01-01', '2026-12-01', fixedNow));
// Reversed range must throw
assert.throws(() => charts.buildVietnamDateRangeUtc('2026-12-05', '2026-12-01', fixedNow));

// 2. Inventory 5-state aggregation via lotBuckets detects inconsistent lots (never forces negative to 0)
const agg = charts.aggregateInventoryBuckets([
  {{ id: 1, item_type_id: 'ERASER', unit: 'PIECE', approved_quantity: 10, available_quantity: 4, reserved_quantity: 3, delivered_quantity: 2, withdrawn_quantity: 1 }},
  {{ id: 2, item_type_id: 'ERASER', unit: 'PIECE', approved_quantity: 5, available_quantity: 6, reserved_quantity: 0, delivered_quantity: 0, withdrawn_quantity: 0 }},
]);
assert.equal(agg.inconsistentLots.length, 1);
assert.equal(agg.inconsistentLots[0].lot_id, 2);
assert.equal(agg.groups[0].consistent, false);

// 3. Report cohort ratios: null denominator MUST render "Không áp dụng"
const repNode = charts.renderReportCohortCharts([{{
  item_type_id: 'NOTEBOOK', unit: 'BOOK', lot_count: 1,
  approved: 5, available: 5, blocked_free: 0, reserved: 0, received: 0, withdrawn: 0,
  committed_net: 0, received_over_approved: 0, received_over_committed: null,
}}]);
assert.ok(repNode.textContent.includes('Không áp dụng'));

// 4. AI usage chart separates attempts, unknown_usage_attempts, and reserved_tokens
const usageNode = charts.renderAiUsageChart([{{
  model: 'llama-test', task: 'DRAFT_DONATION', attempts: 4,
  known_prompt_tokens: 320, known_completion_tokens: 180,
  unknown_usage_attempts: 1, reserved_tokens: 500,
}}]);
assert.ok(usageNode.textContent.includes('500'));
assert.ok(usageNode.textContent.includes('320'));

// 5. Recipient AI allowance null vs 0; Donor intake null vs 0
const aiNull = charts.renderAiAllowanceBar({{ period_local: '2026-12-08', limit: null, used: 0, reserved: 0, remaining: null }});
assert.ok(aiNull.textContent.includes('Chưa thiết lập hạn mức AI'));
const aiZero = charts.renderAiAllowanceBar({{ period_local: '2026-12-08', limit: 5, used: 5, reserved: 0, remaining: 0 }});
assert.ok(aiZero.textContent.includes('Đã hết lượt hỗ trợ AI'));

const donorChart = charts.renderDonorIntakeChart([
  {{ donation_line_id: 1, item_type_id: 'ERASER', declared_quantity: 5, counted_quantity: null, approved_quantity: 0 }},
  {{ donation_line_id: 2, item_type_id: 'NOTEBOOK', declared_quantity: 4, counted_quantity: 0, approved_quantity: 0 }},
]);
assert.ok(donorChart.textContent.includes('Chưa kiểm đếm'));
assert.ok(donorChart.textContent.includes('0 - đã kiểm đếm'));
"""
    _run_node(script)


def test_g1_batch2_allocation_viz_bipartite_replay_no_post_and_dashboard_node():
    """T01, T02, T03, T04, T09, T10: Tiered A/B/C compare workspace, P1-02 status/alpha, P2-01/02/03/07."""
    viz_url = (STATIC_V3 / "shared" / "allocation-viz.js").resolve().as_uri()
    admin_url = (STATIC_V3 / "shared" / "admin-views.js").resolve().as_uri()
    i18n_url = (STATIC_V3 / "shared" / "i18n-vi.js").resolve().as_uri()

    script = f"""
import assert from 'node:assert/strict';

function makeClassList(node) {{
  const set = new Set();
  const sync = () => {{ node._className = [...set].join(' '); }};
  return {{
    add(...cls) {{ cls.filter(Boolean).forEach((c) => set.add(c)); sync(); }},
    remove(...cls) {{ cls.forEach((c) => set.delete(c)); sync(); }},
    contains(c) {{ return set.has(c); }},
    toggle(c, force) {{
      if (force === undefined) {{ if (set.has(c)) {{ set.delete(c); sync(); return false; }} set.add(c); sync(); return true; }}
      if (force) set.add(c); else set.delete(c); sync(); return Boolean(force);
    }},
    _setFromString(s) {{ set.clear(); String(s || '').trim().split(' ').filter(Boolean).forEach((c) => set.add(c)); sync(); }},
  }};
}}

class FakeNode {{}}
globalThis.Node = FakeNode;

function createEl(tag, ns = null) {{
  const node = {{
    nodeType: 1,
    namespaceURI: ns,
    tagName: String(tag).toUpperCase(),
    _className: '',
    _value: null,
    checked: false,
    style: {{}},
    dataset: {{}},
    attrs: new Map(),
    children: [],
    parentNode: null,
    _events: new Map(),
    get className() {{ return this._className; }},
    set className(v) {{ this.classList._setFromString(v); }},
    get hidden() {{ return this.attrs.has('hidden'); }},
    set hidden(v) {{ if (v) this.attrs.set('hidden', ''); else this.attrs.delete('hidden'); }},
    get disabled() {{ return this.attrs.has('disabled'); }},
    set disabled(v) {{ if (v) this.attrs.set('disabled', ''); else this.attrs.delete('disabled'); }},
    get value() {{
      if (this._value !== null) return this._value;
      if (this.tagName === 'SELECT') {{
        const firstOpt = this.children.find((c) => c && c.tagName === 'OPTION');
        if (firstOpt) return firstOpt.getAttribute('value') ?? firstOpt.textContent ?? '';
      }}
      return this.attrs.get('value') ?? '';
    }},
    set value(v) {{ this._value = String(v ?? ''); }},
    get firstChild() {{ return this.children[0] || null; }},
    get isConnected() {{
      let p = this;
      while (p) {{ if (p === globalThis.document.body) return true; p = p.parentNode; }}
      return false;
    }},
    get textContent() {{ return this.children.map((c) => c.textContent || '').join(''); }},
    set textContent(v) {{ this.children = [globalThis.document.createTextNode(String(v))]; }},
    appendChild(child) {{ child.parentNode = this; this.children.push(child); return child; }},
    append(...items) {{ items.forEach((it) => {{ if (it) this.appendChild(it); }}); }},
    removeChild(child) {{ const i = this.children.indexOf(child); if (i >= 0) {{ this.children.splice(i, 1); child.parentNode = null; }} return child; }},
    remove() {{ if (this.parentNode) this.parentNode.removeChild(this); }},
    setAttribute(k, v) {{ this.attrs.set(k, String(v)); if (k === 'class') this.className = v; }},
    getAttribute(k) {{ return this.attrs.get(k) ?? null; }},
    hasAttribute(k) {{ return this.attrs.has(k); }},
    removeAttribute(k) {{ this.attrs.delete(k); }},
    addEventListener(type, fn) {{
      if (!this._events.has(type)) this._events.set(type, new Set());
      this._events.get(type).add(fn);
    }},
    removeEventListener(type, fn) {{ this._events.get(type)?.delete(fn); }},
    dispatch(type, evt = {{}}) {{
      const e = {{ target: this, currentTarget: this, preventDefault() {{}}, ...evt }};
      for (const fn of [...(this._events.get(type) || [])]) fn(e);
    }},
    focus() {{ globalThis.document.activeElement = this; }},
    closest(sel) {{
      if (sel === '[hidden]') {{ let p = this; while (p) {{ if (p.hidden) return p; p = p.parentNode; }} }}
      return null;
    }},
    querySelectorAll(sel) {{
      const out = [];
      const walk = (n) => {{
        if (!n || !Array.isArray(n.children)) return;
        for (const c of n.children) {{
          if (!c || typeof c.getAttribute !== 'function') continue;
          if (sel.startsWith('.') && c.classList && c.classList.contains(sel.slice(1))) out.push(c);
          else if (sel.startsWith('#') && c.getAttribute('id') === sel.slice(1)) out.push(c);
          else if (sel === 'svg' && c.tagName === 'SVG') out.push(c);
          else if (sel === 'button' && c.tagName === 'BUTTON') out.push(c);
          else if (sel === 'table' && c.tagName === 'TABLE') out.push(c);
          else if (sel === 'details' && c.tagName === 'DETAILS') out.push(c);
          else if (sel.includes('button') && c.tagName === 'BUTTON' && (!sel.includes(':not([disabled])') || !c.disabled)) out.push(c);
          walk(c);
        }}
      }};
      walk(this);
      return out;
    }},
    querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }},
  }};
  node.classList = makeClassList(node);
  Object.setPrototypeOf(node, FakeNode.prototype);
  return node;
}}

const body = createEl('body');
const winListeners = new Map();
globalThis.document = {{
  body,
  activeElement: null,
  getElementById: () => null,
  createElement: (t) => createEl(t, null),
  createElementNS: (ns, t) => createEl(t, ns),
  createTextNode(t) {{
    const n = {{ nodeType: 3, textContent: String(t), parentNode: null }};
    Object.setPrototypeOf(n, FakeNode.prototype);
    return n;
  }},
}};
globalThis.window = {{
  location: {{ hash: '#/admin/allocation' }},
  history: {{ replaceState() {{}} }},
  matchMedia() {{ return {{ matches: false }}; }},
  sessionStorage: {{ getItem() {{ return null; }}, setItem() {{}}, removeItem() {{}} }},
  localStorage: {{ removeItem() {{}} }},
  addEventListener(type, fn) {{
    if (!winListeners.has(type)) winListeners.set(type, new Set());
    winListeners.get(type).add(fn);
  }},
  removeEventListener(type, fn) {{ winListeners.get(type)?.delete(fn); }},
}};

// Track active intervals to verify P2-02 & P2-03 timer cleanup (zero leaked intervals!)
const origSetInterval = globalThis.setInterval;
const origClearInterval = globalThis.clearInterval;
const activeTimers = new Set();
globalThis.setInterval = (fn, ms) => {{
  const id = origSetInterval(fn, ms);
  activeTimers.add(id);
  return id;
}};
globalThis.clearInterval = (id) => {{
  activeTimers.delete(id);
  return origClearInterval(id);
}};

let fetchCalls = [];
let snapshotCallCount = 0;
globalThis.fetch = async (url, opts = {{}}) => {{
  const u = String(url);
  fetchCalls.push([u, opts.method || 'GET']);
  if (u.includes('/health')) {{
    return new Response(JSON.stringify({{ status: 'ok', schema_version: 4, stage: 'phase2-candidate' }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (u.includes('/allocation/snapshot')) {{
    snapshotCallCount += 1;
    return new Response(JSON.stringify({{ as_of: '2026-12-08T05:00:00Z', items: [{{ lot_id: 1 }}], requests: [{{ request_line_id: 10 }}, {{ request_line_id: 11 }}] }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (u.includes('/admin/reviews/donations')) {{
    return new Response(JSON.stringify({{ detail: 'Simulated 503 failure' }}), {{ status: 503, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (u.includes('/admin/reviews/requests')) {{
    return new Response(JSON.stringify([]), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (u.includes('/admin/reconciliation')) {{
    return new Response(JSON.stringify({{ ok: false, schema_version: 4, issues: ['Real test issue'] }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (u.includes('/allocation/runs/77/context')) {{
    return new Response(JSON.stringify({{
      triggered_by: 'MANUAL',
      config: {{ alpha: 0.5 }},
      snapshot: {{
        as_of: '2026-12-08T05:00:00Z',
        items: [{{ lot_id: 11, item_type_id: 'NOTEBOOK', subtype: 'LINED', quantity: 4, condition: 'GOOD' }}],
        requests: [{{ request_line_id: 21, request_id: 7, item_type_id: 'NOTEBOOK', subtype: null, quantity: 4, min_condition: 'USABLE' }}],
      }},
      analysis: null,
    }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (u.includes('/allocation/runs')) {{
    return new Response(JSON.stringify([{{
      id: 77, algorithm: 'A', status: 'PROPOSED', created_at: '2026-12-08T05:00:00Z',
      proposal: {{ algorithm: 'A', lines: [{{ lot_id: 11, request_line_id: 21, quantity: 4 }}], metrics: {{ E: 1, F: 1, G: 1 }} }},
    }}]), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  return new Response(JSON.stringify({{}}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
}};

const viz = await import('{viz_url}');
const i18n = await import('{i18n_url}');

// --- T04: parseValidAlpha & classifyCompareResults (3/3, 2/3, 1/3, 0/3, empty/dup/malformed, 0-line proposal) ---
assert.equal(viz.parseValidAlpha('').ok, false);
assert.equal(viz.parseValidAlpha('   ').ok, false);
assert.equal(viz.parseValidAlpha('abc').ok, false);
assert.equal(viz.parseValidAlpha('-0.1').ok, false);
assert.equal(viz.parseValidAlpha('1.01').ok, false);
assert.equal(viz.parseValidAlpha('0').ok, true);
assert.equal(viz.parseValidAlpha('0').value, 0);
assert.equal(viz.parseValidAlpha('1').ok, true);
assert.equal(viz.parseValidAlpha('1').value, 1);

const mkOk = (algo, lines = [], metrics = {{ E: 0.5, F: 0.5, G: 0.5 }}) => ({{
  algorithm: algo,
  proposal: {{ algorithm: algo, lines, metrics }},
  metadata: {{ runtime_seconds: 0.002, edge_count: lines.length, solver_status: algo === 'C' ? 'OPTIMAL' : 'HEURISTIC' }},
  analysis: {{ per_type: {{}}, demand_lines: [], supply_lots: [] }},
}});

assert.equal(viz.classifyCompareResults({{ results: [mkOk('A'), mkOk('B'), mkOk('C')] }}).status, 'full');
assert.equal(viz.classifyCompareResults({{ results: [mkOk('A'), mkOk('B'), mkOk('C')] }}).headline, 'Hoàn thành 3/3 phương án');
const partial2 = viz.classifyCompareResults({{ results: [mkOk('A'), mkOk('B'), {{ algorithm: 'C', error: 'Solver timeout' }}] }});
assert.equal(partial2.status, 'partial');
assert.ok(partial2.headline.includes('Hoàn thành một phần: 2/3') && partial2.headline.includes('C'));
const partial1 = viz.classifyCompareResults({{ results: [{{ algorithm: 'A', error: 'err' }}, {{ algorithm: 'B', error: 'err' }}, mkOk('C')] }});
assert.equal(partial1.status, 'partial');
assert.ok(partial1.headline.includes('Hoàn thành một phần: 1/3'));
const allFail = viz.classifyCompareResults({{ results: [{{ algorithm: 'A', error: 'e1' }}, {{ algorithm: 'B', error: 'e2' }}, {{ algorithm: 'C', error: 'e3' }}] }});
assert.equal(allFail.status, 'failed');
assert.equal(allFail.headline, 'Không hoàn thành');
assert.equal(viz.classifyCompareResults({{ results: [] }}).status, 'invalid');
assert.equal(viz.classifyCompareResults({{ results: [mkOk('A'), mkOk('A'), mkOk('B')] }}).status, 'partial');

// --- T01, T02, T03: Tiered A/B/C Workspace (metrics table, 3 sub-tabs, C stage_trace, multi-unit per_type, reasons) ---
const ac = new AbortController();
const comparePayload = {{
  benchmark_only: true,
  snapshot_hash: 'abcdef1234567890fedcba',
  snapshot: {{
    as_of: '2026-12-08T05:00:00Z',
    items: [
      {{ lot_id: 11, item_type_id: 'NOTEBOOK', subtype: 'LINED', quantity: 4, condition: 'GOOD' }},
      {{ lot_id: 12, item_type_id: 'ERASER', subtype: 'GENERAL', quantity: 2, condition: 'GOOD' }},
    ],
    requests: [
      {{ request_line_id: 21, request_id: 7, item_type_id: 'NOTEBOOK', subtype: null, quantity: 4, min_condition: 'USABLE' }},
      {{ request_line_id: 22, request_id: 8, item_type_id: 'NOTEBOOK', subtype: null, quantity: 4, min_condition: 'USABLE' }},
      {{ request_line_id: 23, request_id: 9, item_type_id: 'ERASER', subtype: null, quantity: 2, min_condition: 'GOOD' }},
    ],
  }},
  rejected_same_type: [{{ lot_id: 11, request_line_id: 22, reason: 'ATTRIBUTE_MISMATCH', attribute: 'paper_size' }}],
  results: [
    {{
      algorithm: 'A',
      proposal: {{ algorithm: 'A', lines: [{{ lot_id: 11, request_line_id: 21, quantity: 4 }}], metrics: {{ E: 0.5, F: 0.5, G: 0.5 }} }},
      metadata: {{ runtime_seconds: 0.002, edge_count: 2, solver_status: 'HEURISTIC', phase2_stamp: 'v4-ok' }},
      analysis: {{
        per_type: {{
          NOTEBOOK: {{ unit: 'BOOK', supply: 4, demand: 8, allocated: 4, shortage: 4 }},
          ERASER: {{ unit: 'PIECE', supply: 2, demand: 2, allocated: 0, shortage: 2 }},
        }},
        demand_lines: [
          {{ request_id: 7, request_line_id: 21, item_type_id: 'NOTEBOOK', unit: 'BOOK', requested: 4, allocated: 4, remaining: 0, reason: 'FULFILLED' }},
          {{ request_id: 8, request_line_id: 22, item_type_id: 'NOTEBOOK', unit: 'BOOK', requested: 4, allocated: 0, remaining: 4, reason: 'NOT_FULLY_ALLOCATED' }},
        ],
        supply_lots: [{{ lot_id: 11, item_type_id: 'NOTEBOOK', unit: 'BOOK', available: 4, allocated: 4, unallocated: 0 }}],
      }},
    }},
    {{
      algorithm: 'B',
      proposal: {{ algorithm: 'B', lines: [{{ lot_id: 11, request_line_id: 21, quantity: 2 }}, {{ lot_id: 11, request_line_id: 22, quantity: 2 }}], metrics: {{ E: 0, F: 0.7, G: 0.5 }} }},
      metadata: {{ runtime_seconds: 0.003, edge_count: 2, solver_status: 'HEURISTIC' }},
      analysis: {{ per_type: {{ NOTEBOOK: {{ unit: 'BOOK', supply: 4, demand: 8, allocated: 4, shortage: 4 }} }}, demand_lines: [], supply_lots: [] }},
    }},
    {{
      algorithm: 'C',
      proposal: {{ algorithm: 'C', lines: [{{ lot_id: 11, request_line_id: 22, quantity: 4 }}], metrics: {{ E: 0.5, F: 0.5, G: 0.5, J: 0.5 }} }},
      metadata: {{
        runtime_seconds: 0.015, edge_count: 2, solver_status: 'OPTIMAL',
        stage_trace: [
          {{ stage: 'J', value: 0.5, bound: 0.5, gap: 0.0 }},
          {{ stage: 'G', value: 0.5, bound: 0.5, gap: 0.0 }},
          {{ stage: 'lines', value: 1, bound: 1, gap: 0.0 }},
        ],
        presolve_recovery_stages: ['stage-1-ok'],
      }},
      analysis: {{ per_type: {{ NOTEBOOK: {{ unit: 'BOOK', supply: 4, demand: 8, allocated: 4, shortage: 4 }} }}, demand_lines: [], supply_lots: [] }},
    }},
  ],
}};

const ws = viz.renderCompareVisualWorkspace({{ data: comparePayload, alpha: 0.25, isV4Verified: true, signal: ac.signal }});
// Single comparison table with E/F/G/J & captured alpha=0.25
assert.ok(ws.querySelector('.alloc-metrics-table'), 'Single A/B/C comparison table must render');
assert.ok(ws.textContent.includes('α = 0.25'), 'Captured alpha from completed run must display');
assert.ok(ws.textContent.includes('Hoàn thành 3/3 phương án'));
// Default tab is Graph; Supply-Demand and Detail panels are NOT shown simultaneously
assert.ok(ws.querySelector('.bipartite-svg'), 'Graph tab must be open by default');
assert.equal(ws.textContent.includes('Tồn dư nguồn cung chưa phân bổ'), false, 'Detail tab must be hidden by default');
// Technical disclosure block MUST be completely removed from Allocation UI
assert.equal(ws.querySelector('.alloc-tech-disclosure'), null, 'Technical disclosure block must be removed');
assert.equal(ws.textContent.includes('Chi tiết kỹ thuật'), false, 'No Chi tiết kỹ thuật heading on Allocation UI');
assert.equal(ws.textContent.includes('Heuristic'), false, '100% Vietnamese: no raw English Heuristic label');
assert.equal(ws.textContent.includes('TRIVIAL'), false, '100% Vietnamese: no raw English TRIVIAL label');
assert.ok(ws.textContent.includes('Giải nhanh (Tham lam)'), 'Localized solver status must render in Vietnamese');
// Bipartite SVG node cards must use multi-line layout without middle-dot separator
assert.equal(ws.querySelector('.bipartite-svg').textContent.includes(' · '), false, 'Bipartite SVG must not use middle-dot chains');

// Switch to Supply-Demand tab -> shows separate units (quyển & món)
const supplyTabBtn = ws.querySelectorAll('button').find((b) => b.dataset.subTab === 'supply');
supplyTabBtn.dispatch('click');
assert.ok(ws.textContent.includes('Vở (quyển)') && ws.textContent.includes('Tẩy (món)'));
assert.equal(ws.querySelector('.bipartite-svg'), null, 'Switching to Supply tab hides Graph');

// Switch to Detail tab -> shows demand_lines (with Vietnamese reason) & supply_lots
const detailTabBtn = ws.querySelectorAll('button').find((b) => b.dataset.subTab === 'details');
detailTabBtn.dispatch('click');
assert.ok(ws.textContent.includes('Tồn dư nguồn cung chưa phân bổ'));
assert.ok(ws.textContent.includes('Chưa được phân bổ đủ do giới hạn nguồn cung'));

// Switch back to Graph, switch A -> B -> C
const graphTabBtn = ws.querySelectorAll('button').find((b) => b.dataset.subTab === 'graph');
graphTabBtn.dispatch('click');
const btnB = ws.querySelectorAll('button').find((b) => b.dataset.algoCode === 'B');
btnB.dispatch('click');
assert.ok(ws.querySelector('.bipartite-svg').textContent.includes('×2'), 'B splits 2-2');
const btnC = ws.querySelectorAll('button').find((b) => b.dataset.algoCode === 'C');
btnC.dispatch('click');
assert.ok(ws.querySelector('.bipartite-svg').textContent.includes('Phương án C (1/1 cạnh)'));
assert.equal(ws.querySelector('.alloc-tech-disclosure'), null, 'Technical disclosure remains absent on Algorithm C');

// --- T10: Replay timer cleanup + zero-fetch on Play/Step/tab-switch/abort ---
fetchCalls = [];
const playBtn = ws.querySelectorAll('button').find((b) => b.textContent.includes('▶ Phát'));
playBtn.dispatch('click');
assert.ok(activeTimers.size >= 1, 'Play must start replay timer');
// Switching sub-tab MUST immediately stop replay timer!
supplyTabBtn.dispatch('click');
assert.equal(activeTimers.size, 0, 'Switching sub-tab must stop replay timer immediately');
assert.equal(fetchCalls.length, 0, 'Replay & tab switching must NEVER trigger fetch/POST');
graphTabBtn.dispatch('click');
const guide = ws.querySelectorAll('button').find(b => b.textContent === 'Cách thuật toán hoạt động');
const real = ws.querySelectorAll('button').find(b => b.textContent === 'Kết quả thật');
const preGuidePlay = ws.querySelectorAll('button').find(b => b.textContent === '▶ Phát');
preGuidePlay.dispatch('click');
assert.ok(activeTimers.size >= 1);
guide.dispatch('click');
assert.equal(activeTimers.size, 0, 'Explainer must dispose the old timer');
real.dispatch('click');
const backPlay = ws.querySelectorAll('button').find(b => b.textContent === '▶ Phát');
assert.equal(backPlay.disabled, false, 'Replay restored when returning to results');
assert.ok(ws.querySelector('.bipartite-svg').textContent.includes('Phương án C'), 'Keep selected algorithm');
backPlay.dispatch('click');
assert.equal(activeTimers.size, 1, 'Only one timer after restoring graph');
assert.equal(fetchCalls.length, 0, 'Returning to results must not issue an API request');
ac.abort();
assert.equal(activeTimers.size, 0, 'Route abort stops restored graph timer');

// --- P2-07: Unknown reason code fallback for Admin includes raw code ---
assert.equal(i18n.formatReasonForAdmin('CUSTOM_FUTURE_CODE'), 'Chưa có diễn giải chi tiết (CUSTOM_FUTURE_CODE)');
assert.ok(i18n.formatReasonForAdmin('ATTRIBUTE_MISMATCH', {{ attribute: 'paper_size' }}).includes('Khổ giấy'));
assert.equal(
  i18n.formatApiErrorVi({{ message: 'COUNT_REQUIRED: Donation line 1 requires physical intake count for revision 1' }}),
  'Chưa thể phê duyệt: Dòng vật phẩm số 1 chưa được kiểm đếm thực tế.'
);

// --- T09 (P2-01): Dashboard calls api.getSnapshot ONCE for BOTH KPI cards & isolates 503 ---
const {{ renderAdminView }} = await import('{admin_url}');
snapshotCallCount = 0;
const ac2 = new AbortController();
const dash = renderAdminView('dashboard', {{ user: {{ id: 1, role: 'ADMIN' }}, signal: ac2.signal }});
await new Promise((r) => setTimeout(r, 30));
assert.equal(snapshotCallCount, 1, 'Admin Dashboard must call api.getSnapshot ONCE for both supply & demand KPIs');
assert.ok(dash.textContent.includes('Thử lại'));
assert.ok(dash.textContent.includes('Real test issue'));
assert.ok(dash.textContent.includes('Lô nguồn cung khả dụng'));
ac2.abort();

// --- 4-Step Arrow Navigation + Vertical Metrics + Run Detail Modal timer disposal ---
const ac3 = new AbortController();
const allocView = renderAdminView('allocation', {{ user: {{ id: 1, role: 'ADMIN' }}, signal: ac3.signal }});
body.appendChild(allocView);
// Step 1 (Home): shows 3 illustrated algorithm cards; Create & History screens are NOT stacked on the same page
assert.ok(allocView.textContent.includes('Cách 3 thuật toán A / B / C hoạt động'), 'Step 1 must show algorithm explainer cards');
assert.equal(allocView.textContent.includes('Tạo phương án đề xuất'), false, 'Step 1 must NOT stack Create Proposal form');
assert.equal(allocView.textContent.includes('Xem đồ thị & chi tiết'), false, 'Step 1 must NOT stack History table');

// Navigate via arrow button -> Step 3 (Create Proposal)
const toCreateBtn = allocView.querySelectorAll('button').find((b) => b.dataset.navTarget === 'create');
assert.ok(toCreateBtn, 'Step 1 must provide arrow button to Create Proposal');
toCreateBtn.dispatch('click');
assert.ok(allocView.textContent.includes('Tạo phương án đề xuất'), 'Step 3 must show Create Proposal card');
assert.equal(allocView.textContent.includes('Xem đồ thị & chi tiết'), false, 'Step 3 must NOT stack History table');

// Navigate via arrow button -> Step 4 (History & Approval)
const toHistoryBtn = allocView.querySelectorAll('button').find((b) => b.dataset.navTarget === 'history');
assert.ok(toHistoryBtn, 'Step 3 must provide arrow button to History & Approval');
toHistoryBtn.dispatch('click');
await new Promise((r) => setTimeout(r, 30));
assert.ok(allocView.querySelector('.metric-stack'), 'History table must render vertical stacked metrics');
assert.equal(allocView.textContent.includes('E=1.000 · F=1.000'), false, 'History metrics must NOT be joined horizontally by middle dot');
const openRunBtn = allocView.querySelectorAll('button').find((b) => b.textContent.includes('Xem đồ thị & chi tiết'));
assert.ok(openRunBtn, 'Run detail button must render on Step 4 History screen');
openRunBtn.dispatch('click');
await new Promise((r) => setTimeout(r, 30));
const runModal = body.querySelector('.modal-backdrop');
assert.ok(runModal, 'Run detail modal must open');
const modalPlayBtn = runModal.querySelectorAll('button').find((b) => b.textContent.includes('▶ Phát'));
modalPlayBtn.dispatch('click');
assert.ok(activeTimers.size >= 1, 'Replay timer running inside Run Detail Modal');
// Close modal -> MUST immediately clear replay timer!
const modalCloseBtn = runModal.querySelectorAll('button').find((b) => b.textContent.includes('Đóng'));
modalCloseBtn.dispatch('click');
assert.equal(activeTimers.size, 0, 'Closing Run Detail Modal must dispose replay timer immediately');
const backHomeBtn = allocView.querySelectorAll('button').find((b) => b.dataset.navTarget === 'home');
assert.ok(backHomeBtn, 'Step 4 must provide arrow button back to Allocation Home');
backHomeBtn.dispatch('click');
assert.ok(allocView.textContent.includes('Cách 3 thuật toán A / B / C hoạt động'), 'Returning home must restore Step 1');
ac3.abort();
"""
    _run_node(script)


def test_g1_final_hardening_t05_t06_t07_t08_t11_t12_node():
    """T05 (P1-03/P2-06/P2-09), T06 (P1-04), T07 (P1-05), T08 (P1-06/P2-04), T11 (P2-05), T12 (P2-08)."""
    # T12: Zero <script>, <foreignObject>, or inline on* handlers in any SVG, and 0 trailing whitespace in modified static/v3 files
    for svg_path in sorted(ASSETS_DIR.rglob("*.svg")):
        raw = svg_path.read_text(encoding="utf-8")
        ET.fromstring(raw)
        assert "<script" not in raw.lower(), f"Unsafe script tag in {svg_path.name}"
        assert "<foreignobject" not in raw.lower(), f"Unsafe foreignObject in {svg_path.name}"
        assert not re.search(r"\son[a-z]+\s*=", raw, re.IGNORECASE), f"Inline event handler in {svg_path.name}"

    widgets_url = (STATIC_V3 / "shared" / "catalog-ai-widgets.js").resolve().as_uri()
    visuals_url = (STATIC_V3 / "shared" / "catalog-visuals.js").resolve().as_uri()
    charts_url = (STATIC_V3 / "shared" / "analytics-charts.js").resolve().as_uri()
    admin_url = (STATIC_V3 / "shared" / "admin-views.js").resolve().as_uri()
    p2_views_url = (STATIC_V3 / "shared" / "phase2-views.js").resolve().as_uri()

    script = f"""
import assert from 'node:assert/strict';

function makeClassList(node) {{
  const set = new Set();
  const sync = () => {{ node._className = [...set].join(' '); }};
  return {{
    add(...cls) {{ cls.filter(Boolean).forEach((c) => set.add(c)); sync(); }},
    remove(...cls) {{ cls.forEach((c) => set.delete(c)); sync(); }},
    contains(c) {{ return set.has(c); }},
    toggle(c, force) {{
      if (force === undefined) {{ if (set.has(c)) {{ set.delete(c); sync(); return false; }} set.add(c); sync(); return true; }}
      if (force) set.add(c); else set.delete(c); sync(); return Boolean(force);
    }},
    _setFromString(s) {{ set.clear(); String(s || '').trim().split(' ').filter(Boolean).forEach((c) => set.add(c)); sync(); }},
  }};
}}

class FakeNode {{}}
globalThis.Node = FakeNode;

function createEl(tag) {{
  const node = {{
    nodeType: 1,
    tagName: String(tag).toUpperCase(),
    _className: '',
    _value: null,
    checked: false,
    style: {{}},
    dataset: {{}},
    attrs: new Map(),
    children: [],
    parentNode: null,
    _events: new Map(),
    get className() {{ return this._className; }},
    set className(v) {{ this.classList._setFromString(v); }},
    get hidden() {{ return this.attrs.has('hidden'); }},
    set hidden(v) {{ if (v) this.attrs.set('hidden', ''); else this.attrs.delete('hidden'); }},
    get disabled() {{ return this.attrs.has('disabled'); }},
    set disabled(v) {{ if (v) this.attrs.set('disabled', ''); else this.attrs.delete('disabled'); }},
    get max() {{ return this.attrs.get('max') ?? ''; }},
    set max(v) {{ this.attrs.set('max', String(v)); }},
    get value() {{
      if (this._value !== null) return this._value;
      if (this.tagName === 'SELECT') {{
        const firstOpt = this.children.find((c) => c && c.tagName === 'OPTION');
        if (firstOpt) return firstOpt.getAttribute('value') ?? firstOpt.textContent ?? '';
      }}
      return this.attrs.get('value') ?? '';
    }},
    set value(v) {{ this._value = String(v ?? ''); }},
    get firstChild() {{ return this.children[0] || null; }},
    get isConnected() {{
      let p = this;
      while (p) {{ if (p === globalThis.document.body) return true; p = p.parentNode; }}
      return false;
    }},
    get textContent() {{ return this.children.map((c) => c.textContent || '').join(''); }},
    set textContent(v) {{ this.children = [globalThis.document.createTextNode(String(v))]; }},
    appendChild(child) {{ child.parentNode = this; this.children.push(child); return child; }},
    append(...items) {{ items.forEach((it) => {{ if (it) this.appendChild(it); }}); }},
    removeChild(child) {{ const i = this.children.indexOf(child); if (i >= 0) {{ this.children.splice(i, 1); child.parentNode = null; }} return child; }},
    remove() {{ if (this.parentNode) this.parentNode.removeChild(this); }},
    click() {{ this.dispatch('click'); }},
    setAttribute(k, v) {{ this.attrs.set(k, String(v)); if (k === 'class') this.className = v; }},
    getAttribute(k) {{ return this.attrs.get(k) ?? null; }},
    hasAttribute(k) {{ return this.attrs.has(k); }},
    removeAttribute(k) {{ this.attrs.delete(k); }},
    addEventListener(type, fn) {{
      if (!this._events.has(type)) this._events.set(type, new Set());
      this._events.get(type).add(fn);
    }},
    removeEventListener(type, fn) {{ this._events.get(type)?.delete(fn); }},
    dispatch(type, evt = {{}}) {{
      const e = {{ target: this, currentTarget: this, preventDefault() {{}}, ...evt }};
      for (const fn of [...(this._events.get(type) || [])]) fn(e);
    }},
    focus() {{ globalThis.document.activeElement = this; }},
    closest(sel) {{
      if (sel === '[hidden]') {{ let p = this; while (p) {{ if (p.hidden) return p; p = p.parentNode; }} }}
      return null;
    }},
    querySelectorAll(sel) {{
      const out = [];
      const walk = (n) => {{
        if (!n || !Array.isArray(n.children)) return;
        for (const c of n.children) {{
          if (!c || typeof c.getAttribute !== 'function') continue;
          if (sel.startsWith('.') && c.classList && c.classList.contains(sel.slice(1))) out.push(c);
          else if (sel.startsWith('#') && c.getAttribute('id') === sel.slice(1)) out.push(c);
          else if (sel === 'button' && c.tagName === 'BUTTON') out.push(c);
          else if (sel === 'select' && c.tagName === 'SELECT') out.push(c);
          else if (sel === 'input' && c.tagName === 'INPUT') out.push(c);
          else if (sel === 'a' && c.tagName === 'A') out.push(c);
          else if (sel === 'form' && c.tagName === 'FORM') out.push(c);
          walk(c);
        }}
      }};
      walk(this);
      return out;
    }},
    querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }},
  }};
  node.classList = makeClassList(node);
  Object.setPrototypeOf(node, FakeNode.prototype);
  return node;
}}

const body = createEl('body');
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
globalThis.URL = {{
  createObjectURL: () => 'blob:mock-url',
  revokeObjectURL: () => {{}},
}};
globalThis.window = {{
  location: {{ hash: '#/catalog?category=SCHOOL_SUPPLIES' }},
  history: {{ replaceState(_s, _t, u) {{ globalThis.window.location.hash = u; }} }},
  matchMedia() {{ return {{ matches: false }}; }},
  sessionStorage: {{ getItem() {{ return null; }}, setItem() {{}}, removeItem() {{}} }},
  localStorage: {{ removeItem() {{}} }},
  addEventListener() {{}},
  removeEventListener() {{}},
}};

// --- T08 (P2-04): Strict Gregorian calendar date validation ---
const charts = await import('{charts_url}');
const fixedNow = new Date('2028-03-10T05:00:00Z');
assert.throws(() => charts.buildVietnamDateRangeUtc('2026-02-30', '2026-03-01', fixedNow));
assert.throws(() => charts.buildVietnamDateRangeUtc('2026-04-31', '2026-05-01', fixedNow));
assert.throws(() => charts.buildVietnamDateRangeUtc('2026-02-29', '2026-03-01', fixedNow));
const leapOk = charts.buildVietnamDateRangeUtc('2028-02-29', '2028-02-29', fixedNow);
assert.equal(leapOk.from_utc, '2028-02-28T17:00:00Z');
assert.equal(leapOk.to_utc, '2028-02-29T17:00:00Z');

// --- T11 (P2-05): AI usage reserved_tokens accurate wording ---
const aiChart = charts.renderAiUsageChart([{{
  model: 'llama-test', task: 'DRAFT_DONATION', attempts: 2,
  known_prompt_tokens: 100, known_completion_tokens: 50,
  unknown_usage_attempts: 1, reserved_tokens: 400,
}}]);
assert.ok(aiChart.textContent.includes('Đơn vị xử lý AI ước lượng bảo lưu'));
assert.ok(aiChart.textContent.includes('không thất bại'));

// --- T06 (P1-04): Realistic LotOut WITHOUT unit + catalog enrichment + catalog 503 resilience ---
const rawLotsNoUnit = [
  {{ id: 1, donation_line_id: 10, item_type_id: 'ERASER', subtype: 'GENERAL', status: 'AVAILABLE', condition: 'GOOD', approved_quantity: 4, available_quantity: 4, reserved_quantity: 0, delivered_quantity: 0, withdrawn_quantity: 0 }},
  {{ id: 2, donation_line_id: 11, item_type_id: 'NOTEBOOK', subtype: 'LINED', status: 'AVAILABLE', condition: 'GOOD', approved_quantity: 5, available_quantity: 3, reserved_quantity: 2, delivered_quantity: 0, withdrawn_quantity: 0 }},
];
const unitMap = new Map([['ERASER', 'PIECE'], ['NOTEBOOK', 'BOOK']]);
const aggOk = charts.aggregateInventoryBuckets(rawLotsNoUnit, {{ unitByItemId: unitMap }});
assert.equal(aggOk.groups.find((g) => g.item_type_id === 'ERASER').unit, 'PIECE');
assert.equal(aggOk.groups.find((g) => g.item_type_id === 'NOTEBOOK').unit, 'BOOK');
const chartWithUnits = charts.renderInventoryFiveStateChart(rawLotsNoUnit, {{ unitByItemId: unitMap }});
assert.ok(chartWithUnits.textContent.includes('Tẩy (món)') && chartWithUnits.textContent.includes('Vở (quyển)'));
assert.ok(chartWithUnits.textContent.includes('Tất cả đơn vị tính'), 'Inventory unit dropdown must use clean non-truncated label');
assert.equal(chartWithUnits.textContent.includes(' · '), false, 'Inventory chart must not join title/stats with middle dots');
const chartMissingUnit = charts.renderInventoryFiveStateChart(rawLotsNoUnit, {{ unitByItemId: new Map(), catalogError: 'HTTP 503' }});
assert.ok(chartMissingUnit.textContent.includes('Chưa xác định đơn vị'));

// --- T05 (P1-03 + P2-06 + P2-09): Catalog modal 2 tabs (Recipient request vs Donor donation) & full reset ---
const visuals = await import('{visuals_url}');
const noServerRangeScale = visuals.getScaleDiagramInfo('BACKPACK', {{ source: 'server', backpack_capacity_size_ranges: null }});
assert.ok(noServerRangeScale.caption.includes('chưa kích hoạt ngưỡng'));

const catalogFieldsCalls = [];
const catalogListCalls = [];
globalThis.fetch = async (url) => {{
  const u = String(url);
  if (u.includes('/catalog/BACKPACK/fields')) {{
    catalogFieldsCalls.push(u);
    const isReq = u.includes('mode=request');
    return new Response(JSON.stringify({{
      item_type_id: 'BACKPACK', category: 'SCHOOL_SUPPLIES', unit: 'PIECE',
      subtype: {{ required: !isReq, allow_null: isReq, options: ['KIDS', 'SCHOOL'] }},
      fields: [{{ key: 'capacity_l', kind: 'int', required: false, min: 1, max: 100 }}],
      expiry_date: {{ applicable: false, required: false }},
    }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (u.includes('/catalog/presentation')) {{
    return new Response(JSON.stringify({{ policy_status: 'APPROVED', conditional_rules: [] }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (u.includes('/catalog')) {{
    catalogListCalls.push(u);
    const allItems = [
      {{ id: 'BACKPACK', category: 'SCHOOL_SUPPLIES', unit: 'PIECE', token_cost: 6, subtypes: ['KIDS', 'SCHOOL'], aliases: ['ba lô'] }},
      {{ id: 'T_SHIRT', category: 'CLOTHING', unit: 'PIECE', token_cost: 3, subtypes: ['SHORT_SLEEVE'], aliases: [] }},
    ];
    const items = u.includes('q=balo') ? [allItems[0]] : allItems;
    return new Response(JSON.stringify({{ policy_status: 'ACTIVE', items }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  return new Response(JSON.stringify({{}}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
}};

const widgets = await import('{widgets_url}');
const acCat = new AbortController();
const recExplorer = widgets.renderCatalogExplorer({{ signal: acCat.signal, allowModeSwitch: true, initialCategory: 'SCHOOL_SUPPLIES', defaultMode: 'request' }});
body.appendChild(recExplorer);
await new Promise((r) => setTimeout(r, 25));
assert.equal(recExplorer.querySelectorAll('select').length, 0, 'Catalog main list stays dropdown-free');

// Open modal -> defaults to Recipient request mode, can switch to donation tab
recExplorer.querySelector('.catalog-card-cta').dispatch('click');
await new Promise((r) => setTimeout(r, 25));
assert.ok(catalogFieldsCalls[0].includes('mode=request'), 'Recipient catalog modal must default to mode=request');
const modal = body.querySelector('.modal-backdrop');
assert.equal(modal.textContent.includes('Không tải được chi tiết thuộc tính'), false, 'Catalog modal must render inspector without runtime error');
assert.ok(modal.textContent.includes('Dung tích tối thiểu (lít)'), 'Recipient mode must show minimum capacity label');
const donorTab = modal.querySelectorAll('button').find((b) => b.dataset.catalogMode === 'donation');
assert.ok(donorTab, 'Modal must expose Thông tin quyên góp tab');
donorTab.dispatch('click');
await new Promise((r) => setTimeout(r, 25));
assert.ok(catalogFieldsCalls[1].includes('mode=donation'), 'Clicking Donor tab must fetch mode=donation');
assert.equal(modal.textContent.includes('Dung tích tối thiểu (lít)'), false, 'Donor mode must switch away from minimum capacity label');
assert.ok(modal.textContent.includes('Dung tích (lít)'), 'Donor mode must show actual capacity label');
modal.querySelectorAll('button').find((b) => b.textContent === 'Đóng chi tiết').dispatch('click');

// P2-06: Search + category then click reset -> must clear searchInput, category, URL and refetch unfiltered catalog
const sInp = recExplorer.querySelector('#catalog-search-input');
sInp.value = 'balo';
recExplorer.querySelector('form').dispatch('submit');
await new Promise((r) => setTimeout(r, 25));
const resetBtn = recExplorer.querySelectorAll('button').find((b) => b.textContent.includes('Xem tất cả'));
assert.ok(resetBtn);
resetBtn.dispatch('click');
await new Promise((r) => setTimeout(r, 25));
assert.equal(sInp.value, '', 'Reset button must clear search input');
assert.equal(recExplorer.querySelectorAll('.catalog-visual-card').length, 2, 'Reset button must reload full unfiltered catalog');
acCat.abort();

// --- T07 (P1-05): Count gate fail-closed in V4 + counted_quantity cap/default + V3 bypass ---
const adminMod = await import('{admin_url}');
let reviewPostCalls = 0;
let mockRuntime = 'v4';
let mockIntakeMode = 'error503';
globalThis.fetch = async (url, opts = {{}}) => {{
  const u = String(url);
  if (u.includes('/health')) {{
    return new Response(JSON.stringify(mockRuntime === 'v4' ? {{ status: 'ok', schema_version: 4, stage: 'phase2-candidate' }} : {{ status: 'ok', schema_version: 3, stage: 'integration' }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (u.includes('/admin/reviews/donations') && opts.method === 'POST') {{
    reviewPostCalls += 1;
    return new Response(JSON.stringify({{ id: 1, status: 'APPROVED' }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (u.includes('/admin/reviews/donations/1/assessment')) {{
    return new Response(JSON.stringify({{ revision: 1, assessment: {{ status: 'PASS', summary: 'OK', flags: [] }} }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (u.includes('/admin/reviews/donations')) {{
    return new Response(JSON.stringify([{{
      id: 1, revision: 1, status: 'PENDING_REVIEW',
      lines: [{{ id: 101, line_order: 1, item_type_id: 'ERASER', subtype: 'GENERAL', quantity: 5, condition: 'GOOD', attributes: {{}}, expiry_date: null, image_ids: [] }}],
    }}]), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (u.includes('/phase2/admin/donations/1/intake')) {{
    if (mockIntakeMode === 'error503') {{
      return new Response(JSON.stringify({{ detail: 'Service Unavailable' }}), {{ status: 503, headers: {{ 'Content-Type': 'application/json' }} }});
    }}
    if (mockIntakeMode === 'counted4') {{
      return new Response(JSON.stringify({{
        donation_id: 1, revision: 1,
        lines: [{{ donation_line_id: 101, declared_quantity: 5, approved_quantity: 0, count: {{ counted_quantity: 4, received_at: '2026-12-08T04:00:00Z', recorded_at: '2026-12-08T04:01:00Z', note: '' }} }}],
      }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
    }}
    if (mockIntakeMode === 'counted0') {{
      return new Response(JSON.stringify({{
        donation_id: 1, revision: 1,
        lines: [{{ donation_line_id: 101, declared_quantity: 5, approved_quantity: 0, count: {{ counted_quantity: 0, received_at: '2026-12-08T04:00:00Z', recorded_at: '2026-12-08T04:01:00Z', note: '' }} }}],
      }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
    }}
  }}
  return new Response(JSON.stringify({{}}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
}};

// Case 1: V4 + intake 503 -> Approve MUST remain disabled (fail closed)
const acRev1 = new AbortController();
const revV4Err = adminMod.renderAdminView('donations', {{ user: {{ id: 1, role: 'ADMIN' }}, signal: acRev1.signal }});
await new Promise((r) => setTimeout(r, 30));
const approveBtn1 = revV4Err.querySelectorAll('button').find((b) => b.textContent === 'Duyệt & Tạo lô kho');
assert.equal(approveBtn1.disabled, true, 'V4 intake 503 MUST keep Approve disabled (fail closed)');
approveBtn1.dispatch('click');
assert.equal(reviewPostCalls, 0, 'Handler guard must prevent POST when gate not ready');
acRev1.abort();

// Case 2: V4 + counted 4 (declared 5) -> Approve enabled, default lot qty is 4 & max is 4
mockIntakeMode = 'counted4';
const acRev2 = new AbortController();
const revV4Ok = adminMod.renderAdminView('donations', {{ user: {{ id: 1, role: 'ADMIN' }}, signal: acRev2.signal }});
await new Promise((r) => setTimeout(r, 30));
const approveBtn2 = revV4Ok.querySelectorAll('button').find((b) => b.textContent === 'Duyệt & Tạo lô kho');
assert.equal(approveBtn2.disabled, false, 'V4 fully counted must enable Approve');
const sliceInput = revV4Ok.querySelectorAll('input').find((inp) => (inp.getAttribute('aria-label') || '').includes('Số lượng lô'));
assert.equal(sliceInput.value, '4', 'Default lot slice qty must equal counted_quantity (4), not declared (5)');
assert.equal(sliceInput.max, '4', 'Lot slice max must be capped at counted_quantity (4)');
// Manual edit preserved on reload
sliceInput.value = '3';
sliceInput.dispatch('input');
const reloadIntakeBtn = revV4Ok.querySelectorAll('button').find((b) => b.textContent === 'Tải lại kiểm đếm');
reloadIntakeBtn.dispatch('click');
await new Promise((r) => setTimeout(r, 30));
assert.equal(sliceInput.value, '3', 'Reloading intake must NOT overwrite manual Admin input');
acRev2.abort();

// Case 3: V4 + counted 0 -> Approve remains disabled with zero-counted explanation
mockIntakeMode = 'counted0';
const acRev3 = new AbortController();
const revV4Zero = adminMod.renderAdminView('donations', {{ user: {{ id: 1, role: 'ADMIN' }}, signal: acRev3.signal }});
await new Promise((r) => setTimeout(r, 30));
const approveBtn3 = revV4Zero.querySelectorAll('button').find((b) => b.textContent === 'Duyệt & Tạo lô kho');
assert.equal(approveBtn3.disabled, true, 'All counted=0 must keep Approve disabled');
acRev3.abort();

// Case 4: V3 legacy -> Approve enabled without requiring Phase 2 intake
mockRuntime = 'v3';
const acRev4 = new AbortController();
const revV3 = adminMod.renderAdminView('donations', {{ user: {{ id: 1, role: 'ADMIN' }}, signal: acRev4.signal }});
await new Promise((r) => setTimeout(r, 30));
const approveBtn4 = revV3.querySelectorAll('button').find((b) => b.textContent === 'Duyệt & Tạo lô kho');
assert.equal(approveBtn4.disabled, false, 'V3 Phase 1 runtime must preserve legacy approval without intake gate');
acRev4.abort();

// --- T08 (P1-06): Reports & Export query consistency, dirty block, and concurrent race protection ---
const p2Mod = await import('{p2_views_url}');
let reportUrls = [];
let exportUrls = [];
let resolveSlowReport;
let reportCallNum = 0;
globalThis.fetch = async (url) => {{
  const u = String(url);
  if (u.includes('/phase2/admin/reports/export')) {{
    exportUrls.push(u);
    return new Response('record_type\\nMETA\\n', {{ status: 200, headers: {{ 'Content-Type': 'text/csv' }} }});
  }}
  if (u.includes('/phase2/admin/reports')) {{
    reportUrls.push(u);
    reportCallNum += 1;
    if (reportCallNum === 2 || reportCallNum === 4) {{
      // Slow request A
      await new Promise((res) => {{ resolveSlowReport = res; }});
      return new Response(JSON.stringify({{ as_of: '2026-12-08T01:00:00Z', window_start: '2026-11-30T17:00:00Z', window_end: '2026-12-01T17:00:00Z', rows: [{{ item_type_id: 'ERASER', unit: 'PIECE', lot_count: 99, approved: 99, available: 99, blocked_free: 0, reserved: 0, received: 0, withdrawn: 0, committed_net: 0, received_over_approved: 0, received_over_committed: null }}], alerts: [], alert_status: 'NOT_CONFIGURED' }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
    }}
    return new Response(JSON.stringify({{ as_of: '2026-12-08T05:00:00Z', window_start: '2026-11-30T17:00:00Z', window_end: '2026-12-08T05:00:00Z', rows: [{{ item_type_id: 'NOTEBOOK', unit: 'BOOK', lot_count: 1, approved: 5, available: 5, blocked_free: 0, reserved: 0, received: 0, withdrawn: 0, committed_net: 0, received_over_approved: 0, received_over_committed: null }}], alerts: [], alert_status: 'NOT_CONFIGURED' }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  if (u.includes('/phase2/admin/ai/usage')) {{
    return new Response(JSON.stringify({{ period_local: '2026-12-08', items: [] }}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
  }}
  return new Response(JSON.stringify({{}}), {{ status: 200, headers: {{ 'Content-Type': 'application/json' }} }});
}};

const acRep = new AbortController();
const repView = p2Mod.renderAdminReportsView({{ signal: acRep.signal }});
body.appendChild(repView);
await new Promise((r) => setTimeout(r, 30));
const csvBtn = repView.querySelectorAll('button').find((b) => b.textContent === 'Xuất CSV');
assert.equal(csvBtn.disabled, false, 'Export enabled after report loads');
// Export uses exact same from_utc & to_utc as initial successful report
csvBtn.dispatch('click');
await new Promise((r) => setTimeout(r, 20));
assert.equal(exportUrls.length, 1);
const firstRepQs = reportUrls[0].split('?')[1];
assert.ok(exportUrls[0].includes(firstRepQs), 'Export query MUST match exact lastSuccessfulReportQuery');

// Changing filter marks dirty & disables export without triggering export call
const repFrom = repView.querySelector('#rep-from');
repFrom.value = charts.formatDateYmdVN(new Date(Date.now() - 7 * 24 * 3600 * 1000));
repFrom.dispatch('change');
assert.equal(csvBtn.disabled, true, 'Editing filter before clicking Xem báo cáo MUST disable export');
csvBtn.dispatch('click');
assert.equal(exportUrls.length, 1, 'Dirty filter MUST block export');

// Race condition: slow request #2 followed by fast request #3 -> #2 must NOT overwrite #3
const viewBtn = repView.querySelectorAll('button').find((b) => b.textContent === 'Xem báo cáo');
viewBtn.dispatch('click'); // triggers slow #2
viewBtn.dispatch('click'); // triggers fast #3
await new Promise((r) => setTimeout(r, 25));
if (resolveSlowReport) resolveSlowReport();
await new Promise((r) => setTimeout(r, 25));
assert.equal(reportCallNum, 3, 'Both slow #2 and fast #3 report requests must have executed');
assert.equal(csvBtn.disabled, false, 'Export must re-enable after latest report #3 succeeds');
assert.equal(repView.textContent.includes('99'), false, 'Slow stale report response MUST NOT overwrite latest report');
viewBtn.dispatch('click'); // slow #4
repFrom.value = charts.formatDateYmdVN(new Date(Date.now() - 6 * 24 * 3600 * 1000));
repFrom.dispatch('change');
if (resolveSlowReport) resolveSlowReport();
await new Promise(r=>setTimeout(r,40));
assert.equal(csvBtn.disabled, true, 'Filter edited while loading remains dirty');
csvBtn.dispatch('click');
assert.equal(exportUrls.length, 1, 'No export for dirty filter');
viewBtn.dispatch('click'); // new current filter #5
await new Promise(r=>setTimeout(r,40));
assert.equal(csvBtn.disabled, false, 'Current filter report enables export');
csvBtn.dispatch('click');
await new Promise(r=>setTimeout(r,20));
assert.equal(exportUrls.length, 2);
assert.ok(exportUrls[1].includes(reportUrls[4].split('?')[1]), 'Export matches latest loaded report');
acRep.abort();
"""
    _run_node(script)


def test_g1_final_vietnamese_errors_preserve_revision_and_counts():
    i18n_url = (STATIC_V3 / "shared" / "i18n-vi.js").resolve().as_uri()
    script = f"""
import assert from 'node:assert/strict';
const {{ formatApiErrorVi, formatResponseErrorVi, tAiTask, tAssessmentFlag, tAssessmentSummary }} = await import('{i18n_url}');
const raw = 'Line 1 needs 1-3 photos at revision 1';
const original = {{ message: raw, status: 422 }};
assert.equal(formatApiErrorVi(original), 'Vật phẩm số 1 cần từ 1 đến 3 ảnh minh chứng ở phiên bản 1. Vui lòng bổ sung ảnh trước khi gửi.');
assert.equal(original.message, raw, 'Do not mutate API errors');
assert.ok(formatApiErrorVi({{ detail: {{ code: 'PHOTO_COUNT', message: 'Line 7 needs 1-3 photos at revision 4' }} }}).includes('Vật phẩm số 7 cần từ 1 đến 3 ảnh minh chứng ở phiên bản 4'));
assert.ok(formatApiErrorVi('Line already has 3 photos at this revision').includes('3 ảnh'));
assert.ok(formatApiErrorVi('Image exceeds the 5 MB limit').includes('5 MB'));
assert.ok(formatApiErrorVi('Insufficient tokens: need 12, available 3').includes('cần 12 điểm, còn 3 điểm'));
assert.equal(formatApiErrorVi('Invalid credentials'), 'Tên đăng nhập hoặc mật khẩu không đúng.');
assert.ok(!formatApiErrorVi('Unrecognized internal English exception').includes('exception'));
assert.equal(formatApiErrorVi('Phiếu chưa đủ điều kiện.'), 'Phiếu chưa đủ điều kiện.');
assert.equal(tAiTask('DRAFT_REQUEST'), 'Tạo bản nháp yêu cầu');
assert.equal(formatResponseErrorVi({{detail: raw}}, 422), formatApiErrorVi(raw));
assert.ok(formatApiErrorVi('Form cannot be submitted: line 1: item must be sealed in original packaging; line 2: pair is incomplete').includes('Vật phẩm số 2: không đủ đôi'));
assert.ok(formatApiErrorVi('Form cannot be submitted: line 1: item is expired or below minimum expiry buffer').includes('đã hết hạn'));
assert.equal(tAssessmentFlag('IMAGE_DECODE_INVALID_0'), 'Ảnh số 1: không giải mã được');
assert.equal(tAssessmentFlag('PURPOSE_AMBIGUOUS'), 'Mục đích sử dụng chưa rõ');
assert.equal(tAssessmentFlag('UNKNOWN_FUTURE_FLAG'), null);
assert.equal(tAssessmentSummary('AI assessment failed or timed out'), 'Đánh giá tự động thất bại hoặc quá thời gian chờ.');
assert.equal(tAssessmentSummary('Unknown provider text'), null);
"""
    _run_node(script)
