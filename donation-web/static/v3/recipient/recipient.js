const TOKEN_KEY = 'f6u_v3_token';
let catalogItems = [];

const getToken = () => sessionStorage.getItem(TOKEN_KEY) || sessionStorage.getItem('f6u_v3_recipient_token') || '';
const setToken = (t) => {
  sessionStorage.removeItem('f6u_v3_recipient_token');
  if (t) sessionStorage.setItem(TOKEN_KEY, t);
  else sessionStorage.removeItem(TOKEN_KEY);
};

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.body && !headers['Content-Type']) headers['Content-Type'] = 'application/json';
  const res = await fetch(path, { ...options, headers });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.detail || `HTTP ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

async function loadCatalog() {
  const res = await api('/api/v3/catalog');
  catalogItems = res.items || [];
}

function populateSubtypes(itemSelect, subtypeSelect, selectedSubtype = '') {
  const item = catalogItems.find((x) => x.id === itemSelect.value);
  subtypeSelect.innerHTML = '<option value="">Bất kỳ subtype (null)</option>';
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

function renderAttributes(itemSelect, attrsContainer, initialReqs = {}) {
  attrsContainer.innerHTML = '';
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
      for (const v of spec.values || []) {
        const opt = document.createElement('option');
        opt.value = v;
        opt.textContent = v;
        if (currentVal === v) opt.selected = true;
        control.appendChild(opt);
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
    wrap.appendChild(control);
    attrsContainer.appendChild(wrap);
  }
}

function addLineRow(line = null) {
  const container = document.getElementById('lines-container');
  const card = document.createElement('div');
  card.className = 'line-card stack';
  card.innerHTML = `
    <div class="row">
      <select class="item-type"></select>
      <select class="subtype"></select>
      <select class="min-condition">
        <option value="USABLE">USABLE</option>
        <option value="GOOD">GOOD</option>
      </select>
      <input class="quantity" type="number" min="1" max="100000" value="${line ? line.quantity : 1}" style="width:90px" title="Số lượng">
      <button type="button" class="secondary remove-line">Xóa</button>
    </div>
    <div class="attrs-container row"></div>
  `;
  const itemSelect = card.querySelector('.item-type');
  const subtypeSelect = card.querySelector('.subtype');
  const condSelect = card.querySelector('.min-condition');
  const attrsContainer = card.querySelector('.attrs-container');
  for (const item of catalogItems) {
    const opt = document.createElement('option');
    opt.value = item.id;
    opt.textContent = `${item.name} (${item.id} • ${item.unit})`;
    if (line && line.item_type_id === item.id) opt.selected = true;
    itemSelect.appendChild(opt);
  }
  if (line) condSelect.value = line.min_condition;
  populateSubtypes(itemSelect, subtypeSelect, line?.subtype || '');
  renderAttributes(itemSelect, attrsContainer, line?.requirements || {});
  itemSelect.addEventListener('change', () => {
    populateSubtypes(itemSelect, subtypeSelect);
    renderAttributes(itemSelect, attrsContainer, {});
  });
  card.querySelector('.remove-line').addEventListener('click', () => {
    if (container.children.length > 1) card.remove();
  });
  container.appendChild(card);
}

function resetForm() {
  document.getElementById('editing-form-id').value = '';
  document.getElementById('form-title').textContent = 'Tạo phiếu nhu cầu (DRAFT)';
  document.getElementById('cancel-edit-btn').hidden = true;
  document.getElementById('purpose').value = '';
  document.getElementById('lines-container').innerHTML = '';
  addLineRow();
}

function collectPayload() {
  const purpose = document.getElementById('purpose').value;
  const cards = [...document.querySelectorAll('#lines-container .line-card')];
  const lines = cards.map((card) => {
    const requirements = {};
    for (const input of card.querySelectorAll('[data-attr-key]')) {
      const raw = input.value.trim();
      if (!raw) continue;
      requirements[input.dataset.attrKey] = input.dataset.attrKind === 'int' ? Number(raw) : raw;
    }
    const subtypeVal = card.querySelector('.subtype').value;
    return {
      item_type_id: card.querySelector('.item-type').value,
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
    const table = document.createElement('table');
    table.innerHTML = '<thead><tr><th>ID</th><th>Trạng thái</th><th>Mục đích</th><th>Chi tiết dòng</th><th>Thao tác</th></tr></thead><tbody></tbody>';
    const tbody = table.querySelector('tbody');
    for (const f of forms) {
      const tr = document.createElement('tr');
      const linesHtml = f.lines.map((l) => (
        `<div>#${l.line_order} <b>${escapeHtml(l.item_type_id)}</b> (${escapeHtml(l.subtype || 'ANY')}) × ${l.quantity} `
        + `| duyệt: ${l.approved_quantity}, giữ: ${l.reserved_quantity}, nhận: ${l.received_quantity}, còn: ${l.remaining_quantity}</div>`
      )).join('');
      const actions = [];
      if (f.status === 'DRAFT') {
        actions.push(`<button type="button" class="secondary edit-btn" data-id="${f.id}">Sửa</button>`);
        actions.push(`<button type="button" class="submit-btn" data-id="${f.id}">Gửi duyệt</button>`);
      } else if (f.status === 'PENDING_AI') {
        actions.push(`<button type="button" class="submit-btn" data-id="${f.id}">Thử lại duyệt</button>`);
        actions.push(`<button type="button" class="secondary refresh-btn" data-id="${f.id}">Làm mới</button>`);
      }
      if (['DRAFT', 'PENDING_AI', 'NEEDS_REVIEW', 'APPROVED'].includes(f.status)) {
        const cancelLabel = f.status === 'NEEDS_REVIEW' ? 'Hủy & tạo mới' : 'Hủy';
        actions.push(`<button type="button" class="danger cancel-btn" data-id="${f.id}">${cancelLabel}</button>`);
      }
      tr.innerHTML = `
        <td>#${f.id}<br><span class="muted">rev ${f.revision}</span></td>
        <td><span class="badge">${escapeHtml(f.status)}</span></td>
        <td>${escapeHtml(f.purpose)}</td>
        <td>${linesHtml}</td>
        <td class="row">${actions.join('')}</td>
      `;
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
        document.getElementById('lines-container').innerHTML = '';
        for (const l of f.lines) addLineRow(l);
      });
      tr.querySelector('.submit-btn')?.addEventListener('click', async () => {
        setRowBusy(true);
        try {
          const updated = await api(`/api/v3/requests/${f.id}/submit`, { method: 'POST' });
          await Promise.all([refreshRequests(), refreshTokens()]);
          if (f.status === 'PENDING_AI' && updated?.status === 'NEEDS_REVIEW') {
            document.getElementById('form-msg').textContent = `Phiếu #${f.id} đã chuyển sang NEEDS_REVIEW để Admin xem xét hoặc bạn có thể hủy.`;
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
    el.innerHTML = '';
    el.appendChild(table);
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
    if (window.F6U && window.F6U.initHeader) await window.F6U.initHeader({ activeId: 'recipient', user: null });
    return;
  }
  try {
    const me = await api('/api/v3/auth/me');
    statusEl.textContent = `Đã đăng nhập: ${me.display_name} (${me.role})`;
    logoutBtn.hidden = false;
    if (window.F6U && window.F6U.initHeader) await window.F6U.initHeader({ activeId: 'recipient', user: me });
  } catch {
    setToken('');
    statusEl.textContent = 'Phiên đăng nhập hết hạn.';
    logoutBtn.hidden = true;
    if (window.F6U && window.F6U.initHeader) await window.F6U.initHeader({ activeId: 'recipient', user: null });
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
      msg.textContent = `Đã tạo DRAFT #${created.id}.`;
    }
    resetForm();
    await refreshRequests();
  } catch (err) {
    msg.textContent = err.message;
  }
});

(async function init() {
  await loadCatalog();
  resetForm();
  await syncAuth();
  await Promise.all([refreshTokens(), refreshRequests()]);
})();
