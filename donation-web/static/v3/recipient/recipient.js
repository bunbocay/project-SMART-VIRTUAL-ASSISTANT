import { formatResponseErrorVi } from "../shared/i18n-vi.js";
const TOKEN_KEY = 'f6u_v3_token';
let catalogItems = [];
let requestSafetyYes = new Set();
let presentationData = null;
let presentationStatus = 0;

const getToken = () => sessionStorage.getItem(TOKEN_KEY) || '';
const setToken = (t) => (t ? sessionStorage.setItem(TOKEN_KEY, t) : sessionStorage.removeItem(TOKEN_KEY));

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.body && !headers['Content-Type']) headers['Content-Type'] = 'application/json';
  const res = await fetch(path, { ...options, headers });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(formatResponseErrorVi(data, res.status));
    err.status = res.status;
    throw err;
  }
  return data;
}

function node(tag, text = '', className = '') {
  const el = document.createElement(tag);
  el.textContent = String(text ?? '');
  if (className) el.className = className;
  return el;
}
function tableWithHeaders(labels) {
  const table = node('table'), head = node('thead'), row = node('tr'), body = node('tbody');
  row.append(...labels.map(x => node('th', x))); head.append(row); table.append(head,body);
  return [table,body];
}
function actionButton(label, cls) {
  const b=node('button',label,cls); b.type='button'; return b;
}

async function loadCatalog() {
  const res = await api('/api/v3/catalog');
  catalogItems = res.items || [];
  requestSafetyYes = new Set(res.request_safety_yes || []);
}

async function loadPresentation() {
  try {
    presentationData = await api('/api/v3/phase2/catalog/presentation');
    presentationStatus = 200;
  } catch (err) {
    presentationData = null;
    presentationStatus = err?.status ?? 503;
  }
}

function populateSubtypes(itemSelect, subtypeSelect, selectedSubtype = '') {
  const item = catalogItems.find((x) => x.id === itemSelect.value);
  const any = node("option", "Bất kỳ phân loại nào"); any.value=""; subtypeSelect.replaceChildren(any);
  if (item) {
    for (const sub of item.subtypes) {
      const opt = document.createElement('option');
      opt.value = sub;
      opt.textContent = sub;
      if (sub === selectedSubtype) opt.selected = true;
      subtypeSelect.appendChild(opt);
    }
  }
}

function getForbiddenKeys(itemTypeId, subtype, attrsContainer) {
  const forbidden = new Set();
  if (itemTypeId === 'BACKPACK') {
    const lap = attrsContainer.querySelector('[data-attr-key="laptop_compartment"]');
    if (lap && lap.value === 'NO') forbidden.add('max_laptop_inches');
  }
  if (presentationData?.policy_status === 'APPROVED' && Array.isArray(presentationData.conditional_rules)) {
    for (const rule of presentationData.conditional_rules) {
      if (rule.status === 'BLOCKED_POLICY') continue;
      if (Array.isArray(rule.modes) && !rule.modes.includes('request')) continue;
      if (Array.isArray(rule.item_type_ids) && !rule.item_type_ids.includes(itemTypeId)) continue;
      const w = rule.when || {};
      if (w.subtype && subtype !== w.subtype) continue;
      if (w.field) {
        const el = attrsContainer.querySelector(`[data-attr-key="${w.field}"]`);
        if (!el || el.value !== w.eq) continue;
      }
      for (const k of rule.assert?.forbid_non_null || []) forbidden.add(k);
    }
  }
  return forbidden;
}

function syncStandaloneConditionals(itemTypeId, subtypeSelect, attrsContainer, controllingEl = null, confirmClear = false) {
  const forbidden = getForbiddenKeys(itemTypeId, subtypeSelect.value, attrsContainer);
  const conflicts = [...forbidden]
    .map((k) => attrsContainer.querySelector(`[data-attr-key="${k}"]`))
    .filter((inp) => inp && inp.value.trim() !== '');
  if (confirmClear && conflicts.length > 0 && controllingEl) {
    if (!window.confirm('Thay đổi lựa chọn này sẽ xóa giá trị ở trường không tương thích. Tiếp tục?')) {
      controllingEl.value = controllingEl.dataset.prevValue || '';
      return false;
    }
  }
  attrsContainer.querySelectorAll('.attr-conflict-warn').forEach((n) => n.remove());
  for (const inp of attrsContainer.querySelectorAll('[data-attr-key]')) {
    const isForbidden = forbidden.has(inp.dataset.attrKey);
    const hasVal = inp.value.trim() !== '';
    if (isForbidden && !confirmClear && hasVal) {
      inp.disabled = false;
      if (inp.parentElement) inp.parentElement.hidden = false;
      const warn = node('span', `Trường ${inp.dataset.attrKey} xung đột với lựa chọn hiện tại — hãy kiểm tra trước khi lưu. `, 'muted attr-conflict-warn');
      const clr = actionButton('Xóa giá trị cũ', 'secondary');
      clr.addEventListener('click', () => {
        inp.value = '';
        syncStandaloneConditionals(itemTypeId, subtypeSelect, attrsContainer, null, false);
      });
      warn.append(clr);
      attrsContainer.appendChild(warn);
      continue;
    }
    inp.disabled = isForbidden;
    if (isForbidden) inp.value = '';
    if (inp.parentElement) inp.parentElement.hidden = isForbidden;
  }
  if (controllingEl) controllingEl.dataset.prevValue = controllingEl.value;
  return true;
}

function renderAttributes(itemSelect, subtypeSelect, attrsContainer, initialReqs = {}) {
  attrsContainer.replaceChildren();
  const item = catalogItems.find((x) => x.id === itemSelect.value);
  const attrs = item?.attributes || {};
  const keys = Object.keys(attrs);
  if (!keys.length) {
    const empty = document.createElement('span');
    empty.className = 'muted';
    empty.textContent = 'Không có thuộc tính bổ sung.';
    attrsContainer.appendChild(empty);
    return;
  }
  for (const key of keys) {
    const spec = attrs[key];
    const wrap = document.createElement('label');
    wrap.className = 'muted';
    wrap.style.display = 'inline-flex';
    wrap.style.flexDirection = 'column';
    wrap.style.gap = '.2rem';
    wrap.textContent = key;

    let control;
    const currentVal = initialReqs[key];
    if (spec.kind === 'enum') {
      control = document.createElement('select');
      const blank = document.createElement('option');
      blank.value = '';
      blank.textContent = '(Bất kỳ)';
      control.appendChild(blank);
      const values = requestSafetyYes.has(key) ? (spec.values || []).filter(v => v === "YES") : (spec.values || []);
      for (const v of values) {
        const opt = document.createElement('option');
        opt.value = v;
        opt.textContent = v;
        if (currentVal === v) opt.selected = true;
        control.appendChild(opt);
      }
      if (currentVal != null && currentVal !== '' && !values.includes(currentVal)) {
        const invalid = node('option', `${currentVal} (không hợp lệ — cần sửa)`);
        invalid.value = currentVal;
        invalid.selected = true;
        control.appendChild(invalid);
      }
    } else if (spec.kind === 'int') {
      control = document.createElement('input');
      control.type = 'number';
      if (spec.min != null) control.min = String(spec.min);
      if (spec.max != null) control.max = String(spec.max);
      control.placeholder = `${spec.min ?? ''}..${spec.max ?? ''}`;
      if (currentVal != null) control.value = String(currentVal);
      control.style.width = '110px';
    } else {
      control = document.createElement('input');
      control.type = 'text';
      control.placeholder = 'Tùy chọn';
      if (currentVal != null) control.value = String(currentVal);
    }
    control.dataset.attrKey = key;
    control.dataset.attrKind = spec.kind;
    control.dataset.prevValue = control.value;
    control.addEventListener('change', () => {
      syncStandaloneConditionals(itemSelect.value, subtypeSelect, attrsContainer, control, true);
    });
    wrap.appendChild(control);
    attrsContainer.appendChild(wrap);
  }
  subtypeSelect.dataset.prevValue = subtypeSelect.value;
  syncStandaloneConditionals(itemSelect.value, subtypeSelect, attrsContainer, null, false);
}

function addLineRow(line = null) {
  const container = document.getElementById('lines-container');
  const card = document.createElement('div');
  card.className = 'line-card stack';
  const row = node('div','','row');
  const itemSelect = node('select','','item-type'); itemSelect.setAttribute('aria-label','Vật phẩm');
  const subtypeSelect = node('select','','subtype'); subtypeSelect.setAttribute('aria-label','Subtype');
  const condSelect = node('select','','min-condition'); condSelect.setAttribute('aria-label','Tình trạng tối thiểu');
  for(const c of ['USABLE','GOOD']) {const o=node('option',c);o.value=c;condSelect.append(o);}
  const quantity=node('input','','quantity'); quantity.type='number';quantity.min='1';quantity.max='100000';quantity.step='1';quantity.required=true;quantity.value=line?.quantity ?? '';quantity.setAttribute('aria-label','Số lượng');
  const remove=actionButton('Xóa','secondary remove-line');
  row.append(itemSelect,subtypeSelect,condSelect,quantity,remove);
  const attrsContainer=node('div','','attrs-container row');card.append(row,attrsContainer);
  for (const item of catalogItems) {
    const opt = document.createElement('option');
    opt.value = item.id;
    opt.textContent = item.name;
    if (line && line.item_type_id === item.id) opt.selected = true;
    itemSelect.appendChild(opt);
  }
  if (line) condSelect.value = line.min_condition;
  populateSubtypes(itemSelect, subtypeSelect, line?.subtype || '');
  renderAttributes(itemSelect, subtypeSelect, attrsContainer, line?.requirements || {});
  subtypeSelect.addEventListener('change', () => {
    syncStandaloneConditionals(itemSelect.value, subtypeSelect, attrsContainer, subtypeSelect, true);
  });
  itemSelect.addEventListener('change', () => {
    populateSubtypes(itemSelect, subtypeSelect);
    renderAttributes(itemSelect, subtypeSelect, attrsContainer, {});
  });
  card.querySelector('.remove-line').addEventListener('click', () => {
    if (container.children.length > 1) card.remove();
  });
  container.appendChild(card);
}

function resetForm() {
  document.getElementById('editing-form-id').value = '';
  document.getElementById('form-title').textContent = 'Tạo phiếu yêu cầu mới';
  document.getElementById('cancel-edit-btn').hidden = true;
  document.getElementById('purpose').value = '';
  document.getElementById('lines-container').replaceChildren();
  addLineRow();
}

function collectPayload() {
  const purpose = document.getElementById('purpose').value;
  const cards = [...document.querySelectorAll('#lines-container .line-card')];
  const lines = cards.map((card) => {
    const requirements = {};
    for (const input of card.querySelectorAll('[data-attr-key]')) {
      if (input.disabled) continue;
      const raw = input.value.trim();
      if (!raw) continue;
      requirements[input.dataset.attrKey] = input.dataset.attrKind === 'int' ? Number(raw) : raw;
    }
    const itemTypeId = card.querySelector('.item-type').value;
    const subtypeVal = card.querySelector('.subtype').value;
    const ranges = presentationData?.policy_status === 'APPROVED' ? presentationData?.backpack_capacity_size_ranges : null;
    if (itemTypeId === 'BACKPACK' && ranges && requirements.size && requirements.capacity_l !== undefined) {
      const r = ranges[requirements.size];
      if (r && r.max_l != null && requirements.capacity_l > r.max_l) {
        throw new Error(`Dung tích tối thiểu ${requirements.capacity_l}L vượt quá khoảng cho balo cỡ ${requirements.size} (tối đa ${r.max_l}L).`);
      }
    }
    return {
      item_type_id: itemTypeId,
      subtype: subtypeVal || null,
      requirements,
      quantity: Number(card.querySelector('.quantity').value),
      min_condition: card.querySelector('.min-condition').value,
    };
  });
  return { purpose, lines };
}

async function refreshTokens() {
  const el = document.getElementById('token-info');
  if (!getToken()) {
    el.textContent = 'Đăng nhập để xem số dư token.';
    return;
  }
  try {
    const t = await api('/api/v3/tokens');
    el.textContent = `Kỳ ${t.period} • Hạn mức: ${t.allowance} • Đang giữ: ${t.held} • Đã dùng: ${t.used} • Khả dụng: ${t.available}`;
  } catch (err) {
    el.textContent = err.message;
  }
}

async function refreshRequests() {
  const el = document.getElementById('requests-container');
  if (!getToken()) {
    el.textContent = 'Đăng nhập để xem danh sách phiếu.';
    return;
  }
  try {
    const forms = await api('/api/v3/requests');
    if (!forms.length) {
      el.textContent = 'Chưa có phiếu nhu cầu nào.';
      return;
    }
    const [table,tbody] = tableWithHeaders(['ID','Trạng thái','Mục đích','Chi tiết dòng','Thao tác']);
    for (const f of forms) {
      const tr=node('tr');
      const id=node('td',`#${f.id} · Phiên bản ${f.revision}`);
      const status=node('td');status.append(node('span',f.status,'badge'));
      const purpose=node('td',f.purpose), lines=node('td'), actions=node('td','','row');
      for(const l of f.lines) lines.append(node('div',`#${l.line_order} ${l.item_type_id} (${l.subtype || 'ANY'}) × ${l.quantity} | duyệt: ${l.approved_quantity}, giữ: ${l.reserved_quantity}, nhận: ${l.received_quantity}, còn: ${l.remaining_quantity}`));
      if(f.status==='DRAFT') actions.append(actionButton('Sửa','secondary edit-btn'),actionButton('Gửi duyệt','submit-btn'));
      else if(f.status==='PENDING_AI') actions.append(actionButton('Thử lại duyệt','submit-btn'),actionButton('Làm mới','secondary refresh-btn'));
      if(['DRAFT','PENDING_AI','NEEDS_REVIEW','APPROVED'].includes(f.status)) actions.append(actionButton(f.status==='NEEDS_REVIEW'?'Hủy & tạo mới':'Hủy','danger cancel-btn'));
      tr.append(id,status,purpose,lines,actions);
      const setRowBusy = (busy) => {
        for (const b of tr.querySelectorAll('button')) b.disabled = busy;
      };
      const handleActionError = async (err) => {
        if (err.status === 401) {
          setToken('');
          await syncAuth();
          alert('Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại.');
          return;
        }
        alert(err.message);
      };
      tr.querySelector('.edit-btn')?.addEventListener('click', () => {
        document.getElementById('editing-form-id').value = f.id;
        document.getElementById('form-title').textContent = `Chỉnh sửa phiếu #${f.id}`;
        document.getElementById('cancel-edit-btn').hidden = false;
        document.getElementById('purpose').value = f.purpose;
        document.getElementById('lines-container').replaceChildren();
        for (const l of f.lines) addLineRow(l);
      });
      tr.querySelector('.submit-btn')?.addEventListener('click', async () => {
        setRowBusy(true);
        try {
          const updated = await api(`/api/v3/requests/${f.id}/submit`, { method: 'POST' });
          await Promise.all([refreshRequests(), refreshTokens()]);
          if (f.status === 'PENDING_AI' && updated?.status === 'NEEDS_REVIEW') {
            document.getElementById('form-msg').textContent = `Phiếu #${f.id} đang chờ quản trị viên xem xét hoặc bạn có thể hủy.`;
          }
        } catch (err) {
          await handleActionError(err);
        } finally {
          setRowBusy(false);
        }
      });
      tr.querySelector('.refresh-btn')?.addEventListener('click', async () => {
        setRowBusy(true);
        try {
          await Promise.all([refreshRequests(), refreshTokens()]);
        } catch (err) {
          await handleActionError(err);
        } finally {
          setRowBusy(false);
        }
      });
      tr.querySelector('.cancel-btn')?.addEventListener('click', async () => {
        setRowBusy(true);
        try {
          await api(`/api/v3/requests/${f.id}/cancel`, { method: 'POST' });
          await Promise.all([refreshRequests(), refreshTokens()]);
        } catch (err) {
          await handleActionError(err);
        } finally {
          setRowBusy(false);
        }
      });
      tbody.appendChild(tr);
    }
    el.replaceChildren(table);
  } catch (err) {
    el.textContent = err.message;
  }
}

async function syncAuth() {
  const statusEl = document.getElementById('auth-status');
  const logoutBtn = document.getElementById('logout-btn');
  if (!getToken()) {
    statusEl.textContent = 'Chưa đăng nhập.';
    logoutBtn.hidden = true;
    return;
  }
  try {
    const me = await api('/api/v3/auth/me');
    statusEl.textContent = `Đã đăng nhập: ${me.display_name}`;
    logoutBtn.hidden = false;
  } catch {
    setToken('');
    statusEl.textContent = 'Phiên đăng nhập hết hạn.';
    logoutBtn.hidden = true;
  }
}

document.getElementById('login-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  try {
    const res = await api('/api/v3/auth/login', {
      method: 'POST',
      body: JSON.stringify({
        username: document.getElementById('username').value.trim(),
        password: document.getElementById('password').value,
      }),
    });
    if (res.user.role !== "RECIPIENT") {
      await fetch("/api/v3/auth/logout", {method:"POST",headers:{Authorization:`Bearer ${res.access_token}`}});
      throw new Error("Cần tài khoản Recipient.");
    }
    setToken(res.access_token);
    document.getElementById('password').value = '';
    await syncAuth();
    await Promise.all([refreshTokens(), refreshRequests()]);
  } catch (err) {
    document.getElementById('auth-status').textContent = err.message;
  }
});

document.getElementById('logout-btn').addEventListener('click', async () => {
  try { await api('/api/v3/auth/logout', { method: 'POST' }); } catch {}
  setToken('');
  await syncAuth();
  await Promise.all([refreshTokens(), refreshRequests()]);
});

document.getElementById('add-line-btn').addEventListener('click', () => addLineRow());
document.getElementById('cancel-edit-btn').addEventListener('click', resetForm);
document.getElementById('refresh-tokens').addEventListener('click', refreshTokens);
document.getElementById('refresh-requests').addEventListener('click', refreshRequests);

document.getElementById('request-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const msg = document.getElementById('form-msg');
  try {
    const payload = collectPayload();
    const editId = document.getElementById('editing-form-id').value;
    if (editId) {
      await api(`/api/v3/requests/${editId}`, { method: 'PATCH', body: JSON.stringify(payload) });
      msg.textContent = `Đã cập nhật phiếu #${editId}.`;
    } else {
      const created = await api('/api/v3/requests', { method: 'POST', body: JSON.stringify(payload) });
      msg.textContent = `Đã lưu bản nháp phiếu #${created.id}.`;
    }
    resetForm();
    await refreshRequests();
  } catch (err) {
    msg.textContent = err.message;
  }
});


let pendingAiOpKey = null;
let pendingAiOpText = null;
document.getElementById('ai-request-text').addEventListener('input', () => {
  if (document.getElementById('ai-request-text').value.trim() !== pendingAiOpText) {
    pendingAiOpKey = null;
    pendingAiOpText = null;
  }
});

document.getElementById('parse-request-btn').addEventListener('click', async () => {
  const btn=document.getElementById('parse-request-btn'), msg=document.getElementById('ai-request-msg');
  const text=document.getElementById('ai-request-text').value.trim();
  if(!text || !getToken()) {msg.textContent='Nhập mô tả và đăng nhập Recipient trước.';return;}
  const usePhase2Ai = Boolean(
    presentationData?.policy_status === 'APPROVED' ||
    (presentationStatus !== 404 && presentationStatus !== 0) ||
    window.__F6U_PHASE2_ACTIVE__ === true
  );
  if (usePhase2Ai && (!pendingAiOpKey || pendingAiOpText !== text)) {
    pendingAiOpKey = (window.crypto?.randomUUID ? `op-rec-${window.crypto.randomUUID().slice(0, 20)}` : `op-rec-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`);
    pendingAiOpText = text;
  }
  btn.disabled=true;
  try {
    const raw = usePhase2Ai
      ? await api('/api/v3/phase2/ai/parse',{method:'POST',body:JSON.stringify({mode:'request',text,operation_key:pendingAiOpKey})})
      : await api('/api/v3/ai/parse',{method:'POST',body:JSON.stringify({mode:'request',text})});
    const data = usePhase2Ai && raw?.result ? raw.result : raw;
    if (usePhase2Ai && ['SUCCEEDED', 'FAILED', 'LIMITED', 'OFFLINE'].includes(raw?.usage_status)) {
      pendingAiOpKey = null;
      pendingAiOpText = null;
    }
    msg.textContent=`${data.status}: ${data.message} ${(data.missing_fields || []).join(', ')}`;
    if(data.status!=='READY') return;
    if(!window.confirm('Dùng bản nháp AI để thay nội dung form hiện tại? Chưa lưu hoặc gửi duyệt.')) return;
    await loadCatalog();
    if(data.draft.lines.some(l=>!catalogItems.some(i=>i.id===l.item_type_id))) throw Error('Danh mục đã thay đổi; hãy nhập lại.');
    resetForm();document.getElementById('purpose').value=data.draft.purpose;
    document.getElementById('lines-container').replaceChildren();
    for(const l of data.draft.lines) addLineRow(l);
    msg.textContent='Đã điền bản nháp. Hãy kiểm tra kỹ từng dòng trước khi bấm Lưu bản nháp.';
  } catch(e) {msg.textContent=e.message;} finally {btn.disabled=false;}
});

(async function init() {
  try {
    await Promise.all([loadCatalog(), loadPresentation()]); resetForm(); await syncAuth();
    await Promise.all([refreshTokens(), refreshRequests()]);
  } catch(err) { document.getElementById("form-msg").textContent = err.message; }
})();
