const ADMIN_TOKEN_KEY = 'f6u_v3_token';

const getToken = () => sessionStorage.getItem(ADMIN_TOKEN_KEY) || sessionStorage.getItem('f6u_v3_admin_token') || '';
const setToken = (t) => {
  sessionStorage.removeItem('f6u_v3_admin_token');
  if (t) sessionStorage.setItem(ADMIN_TOKEN_KEY, t);
  else sessionStorage.removeItem(ADMIN_TOKEN_KEY);
};

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.body && !headers['Content-Type']) headers['Content-Type'] = 'application/json';
  const res = await fetch(path, { ...options, headers });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

async function refreshQueue() {
  const el = document.getElementById('queue-container');
  if (!getToken()) {
    el.textContent = 'Đăng nhập Admin để xem hàng đợi.';
    return;
  }
  try {
    const items = await api('/api/v3/queue');
    if (!items.length) {
      el.textContent = 'Hàng đợi hiện trống.';
      return;
    }
    const table = document.createElement('table');
    table.innerHTML = '<thead><tr><th>Request / Line</th><th>Approved At (UTC)</th><th>Item</th><th>Subtype</th><th>Min Cond</th><th>Remaining</th><th>Requirements</th></tr></thead><tbody></tbody>';
    const tbody = table.querySelector('tbody');
    for (const q of items) {
      const tr = document.createElement('tr');
      tr.innerHTML = `
        <td>#${q.request_id} / line ${q.line_order} (#${q.request_line_id})</td>
        <td>${escapeHtml(q.approved_at)}</td>
        <td><b>${escapeHtml(q.item_type_id)}</b></td>
        <td>${escapeHtml(q.subtype || 'ANY')}</td>
        <td>${escapeHtml(q.min_condition)}</td>
        <td>${q.quantity}</td>
        <td><code>${escapeHtml(JSON.stringify(q.requirements || {}))}</code></td>
      `;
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
    if (window.F6U && window.F6U.initHeader) await window.F6U.initHeader({ activeId: 'queue', user: null });
    return;
  }
  try {
    const me = await api('/api/v3/auth/me');
    statusEl.textContent = `Đã đăng nhập: ${me.display_name} (${me.role})`;
    logoutBtn.hidden = false;
    if (window.F6U && window.F6U.initHeader) await window.F6U.initHeader({ activeId: 'queue', user: me });
  } catch {
    setToken('');
    statusEl.textContent = 'Phiên đăng nhập hết hạn.';
    logoutBtn.hidden = true;
    if (window.F6U && window.F6U.initHeader) await window.F6U.initHeader({ activeId: 'queue', user: null });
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
    await refreshQueue();
  } catch (err) {
    document.getElementById('auth-status').textContent = err.message;
  }
});

document.getElementById('logout-btn').addEventListener('click', async () => {
  try { await api('/api/v3/auth/logout', { method: 'POST' }); } catch {}
  setToken('');
  await syncAuth();
  await refreshQueue();
});

document.getElementById('refresh-queue').addEventListener('click', refreshQueue);

(async function init() {
  await syncAuth();
  await refreshQueue();
})();
