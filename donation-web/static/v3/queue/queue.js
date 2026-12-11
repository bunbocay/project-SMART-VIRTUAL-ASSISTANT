import { formatResponseErrorVi } from "../shared/i18n-vi.js";
const TOKEN_KEY = 'f6u_v3_token';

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
  if (!res.ok) throw new Error(formatResponseErrorVi(data, res.status));
  return data;
}

function node(tag,text='') { const el=document.createElement(tag);el.textContent=String(text);return el; }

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
    const table=node('table'), head=node('thead'), header=node('tr'), tbody=node('tbody');
    header.append(...['Phiếu / Mục','Thời điểm duyệt','Vật phẩm','Phân loại','Tình trạng tối thiểu','Còn thiếu','Yêu cầu thuộc tính'].map(x=>node('th',x)));
    head.append(header);table.append(head,tbody);
    for(const q of items) {
      const tr=node('tr');tr.append(...[`#${q.request_id} / line ${q.line_order} (#${q.request_line_id})`,q.approved_at,q.item_type_id,q.subtype || 'ANY',q.min_condition,q.quantity,JSON.stringify(q.requirements || {})].map(x=>node('td',x)));tbody.append(tr);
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
    if (res.user.role !== "ADMIN") {
      await fetch("/api/v3/auth/logout", {method:"POST",headers:{Authorization:`Bearer ${res.access_token}`}});
      throw new Error("Cần tài khoản Admin.");
    }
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
