// G3-06 donor page (temporary). Uses textContent only; the token lives in sessionStorage when available.
(function () {
  const API = '/api/v3';
  const KEY = 'f6u_v3_token';

  const $ = (id) => document.getElementById(id);

  function loadToken() {
    try { return sessionStorage.getItem(KEY) || ''; } catch (e) { return ''; }
  }
  function saveToken(t) {
    try { sessionStorage.setItem(KEY, t); } catch (e) { /* private mode: keep in memory only */ }
    state.token = t;
  }
  function clearToken() {
    try { sessionStorage.removeItem(KEY); } catch (e) { /* ignore */ }
    state.token = '';
  }

  const state = { token: loadToken() };

  async function api(path, opts = {}) {
    const headers = { 'Content-Type': 'application/json' };
    if (state.token) headers['Authorization'] = 'Bearer ' + state.token;
    const res = await fetch(API + path, { ...opts, headers });
    let body = null;
    try { body = await res.json(); } catch (e) { body = null; }
    return { status: res.status, body };
  }

  function show(loggedIn) {
    $('login-box').hidden = loggedIn;
    $('app-box').hidden = !loggedIn;
  }

  function setText(id, text) { $(id).textContent = text || ''; }

  function cell(text) {
    const td = document.createElement('td');
    td.textContent = String(text);
    return td;
  }

  async function loadForms() {
    setText('msg', '');
    const r = await api('/donations');
    if (r.status === 401) { clearToken(); show(false); setText('login-msg', 'Phiên đăng nhập đã hết hạn.'); return; }
    if (r.status !== 200) { setText('msg', 'Không tải được danh sách (' + r.status + ').'); return; }
    const tbody = $('rows');
    tbody.textContent = '';
    for (const f of r.body) {
      const tr = document.createElement('tr');
      tr.appendChild(cell(f.id));
      tr.appendChild(cell(f.status));
      tr.appendChild(cell(f.revision));
      tr.appendChild(cell(f.lines ? f.lines.length : 0));
      const td = document.createElement('td');
      if (f.status === 'DRAFT' || f.status === 'NEEDS_REVIEW') {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.textContent = 'Gửi xét duyệt';
        btn.addEventListener('click', () => submitForm(f.id));
        td.appendChild(btn);
      }
      tr.appendChild(td);
      tbody.appendChild(tr);
    }
  }

  async function submitForm(id) {
    setText('msg', 'Đang gửi và đánh giá ảnh...');
    const r = await api('/donations/' + id + '/submit', { method: 'POST' });
    if (r.status === 200) { setText('msg', 'Đã gửi. Trạng thái: ' + r.body.status); }
    else if (r.body && r.body.detail) { setText('msg', String(r.body.detail)); }
    else { setText('msg', 'Gửi thất bại (' + r.status + ').'); }
    await loadForms();
  }

  async function login() {
    setText('login-msg', '');
    const r = await api('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username: $('username').value, password: $('password').value }),
    });
    if (r.status !== 200) { setText('login-msg', 'Sai tài khoản hoặc mật khẩu.'); return; }
    saveToken(r.body.access_token);
    $('password').value = '';
    setText('who', $('username').value);
    show(true);
    await loadForms();
  }

  function logout() {
    clearToken();
    show(false);
  }

  $('login-btn').addEventListener('click', login);
  $('logout-btn').addEventListener('click', logout);
  show(!!state.token);
  if (state.token) loadForms();
})();
