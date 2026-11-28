// G3-06 inventory page for Admin (temporary). textContent only; token in sessionStorage when available.
(function () {
  const API = '/api/v3';
  const KEY = 'f6u_v3_token';
  const $ = (id) => document.getElementById(id);

  const state = { token: '' };
  try { state.token = sessionStorage.getItem(KEY) || ''; } catch (e) { state.token = ''; }

  function saveToken(t) {
    state.token = t;
    try { sessionStorage.setItem(KEY, t); } catch (e) { /* keep in memory only */ }
  }
  function clearToken() {
    state.token = '';
    try { sessionStorage.removeItem(KEY); } catch (e) { /* ignore */ }
  }

  async function api(path, opts = {}) {
    const requestToken = state.token;
    const headers = { 'Content-Type': 'application/json' };
    if (state.token) headers['Authorization'] = 'Bearer ' + state.token;
    try {
      const res = await fetch(API + path, { ...opts, headers });
      let body = null;
      try { body = await res.json(); } catch (e) { body = null; }
      return requestToken === state.token ? { status: res.status, body } : { status: 0, body: null };
    } catch (e) { return { status: 0, body: null }; }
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
  function promptReason(label) {
    const reason = window.prompt(label);
    return reason && reason.trim() ? reason.trim() : null;
  }

  async function withdraw(lot, available) {
    const qty = Number(window.prompt('Số lượng rút (tối đa ' + available + ')', '1'));
    if (!Number.isInteger(qty) || qty < 1 || qty > available) { setText('msg', 'Số lượng không hợp lệ.'); return; }
    const reason = promptReason('Lý do rút kho');
    if (!reason) { setText('msg', 'Cần nhập lý do.'); return; }
    const r = await api('/inventory/' + lot + '/withdraw', { method: 'POST', body: JSON.stringify({ quantity: qty, reason }) });
    setText('msg', r.status === 200 ? 'Đã rút kho.' : (r.body && r.body.detail) || ('Lỗi ' + r.status));
    await loadLots();
  }

  async function detail(lot) {
    const r = await api('/inventory/' + lot);
    if (r.status !== 200) { setText('msg', (r.body && r.body.detail) || ('Lỗi ' + r.status)); return; }
    const l = r.body;
    setText('lot-detail', 'Lot #' + l.id + ' (dòng nguồn ' + l.donation_line_id + '): ' + l.item_type_id + ' / ' + l.subtype +
      ' | duyệt ' + l.approved_quantity + ', rút ' + l.withdrawn_quantity + ', giữ ' + l.reserved_quantity +
      ', đã giao ' + l.delivered_quantity + ', còn tự do ' + l.available_quantity + ' | ' + l.status +
      ' | tạo ' + l.created_at + ' | cập nhật ' + l.updated_at);
  }

  async function block(lot) {
    const reason = promptReason('Lý do khóa lot');
    if (!reason) { setText('msg', 'Cần nhập lý do.'); return; }
    const r = await api('/inventory/' + lot + '/block', { method: 'POST', body: JSON.stringify({ reason }) });
    setText('msg', r.status === 200 ? 'Đã khóa lot.' : (r.body && r.body.detail) || ('Lỗi ' + r.status));
    await loadLots();
  }

  async function loadLots() {
    const r = await api('/inventory');
    if (r.status === 401) { clearToken(); show(false); setText('login-msg', 'Phiên đăng nhập đã hết hạn.'); return; }
    if (r.status === 403) { setText('msg', 'Tài khoản này không phải Admin.'); return; }
    if (r.status !== 200) { setText('msg', 'Không tải được kho (' + r.status + ').'); return; }
    const tbody = $('rows');
    tbody.textContent = '';
    for (const lot of r.body) {
      const tr = document.createElement('tr');
      const available = lot.available_quantity;
      tr.appendChild(cell(lot.id));
      tr.appendChild(cell(lot.item_type_id || ''));
      tr.appendChild(cell(lot.approved_quantity));
      tr.appendChild(cell(lot.withdrawn_quantity));
      tr.appendChild(cell(lot.status));
      const wd = document.createElement('td');
      const wb = document.createElement('button');
      wb.type = 'button';
      wb.textContent = 'Rút';
      wb.disabled = lot.status !== 'AVAILABLE' || !(available > 0);
      wb.addEventListener('click', () => withdraw(lot.id, available));
      wd.appendChild(wb);
      tr.appendChild(wd);
      const bd = document.createElement('td');
      const bb = document.createElement('button');
      bb.type = 'button';
      bb.textContent = 'Khóa';
      bb.disabled = lot.status !== 'AVAILABLE';
      bb.addEventListener('click', () => block(lot.id));
      bd.appendChild(bb);
      const db = document.createElement('button');
      db.type = 'button';
      db.textContent = 'Chi tiết';
      db.addEventListener('click', () => detail(lot.id));
      bd.appendChild(db);
      tr.appendChild(bd);
      tbody.appendChild(tr);
    }
  }

  async function login() {
    setText('login-msg', '');
    const r = await api('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username: $('username').value, password: $('password').value }),
    });
    if (r.status !== 200) { setText('login-msg', 'Sai tài khoản hoặc mật khẩu.'); return; }
    if (r.body.user.role !== 'ADMIN') {
      $('password').value = '';
      let revoked = false;
      try {
        const logout = await fetch(API + '/auth/logout', { method: 'POST', headers: { Authorization: 'Bearer ' + r.body.access_token } });
        revoked = logout.status === 204 || logout.status === 401;
      } catch (e) { /* do not store the rejected token */ }
      $('login-msg').textContent = 'Trang này dành cho ADMIN.' + (revoked ? '' : ' Chưa xác nhận thu hồi phiên vừa tạo; hãy kiểm tra kết nối.');
      return;
    }
    saveToken(r.body.access_token);
    $('password').value = '';
    setText('who', $('username').value);
    show(true);
    await loadLots();
  }

  $('login-btn').addEventListener('click', login);
  $('logout-btn').addEventListener('click', async () => {
    const r = await api('/auth/logout', { method: 'POST' });
    if (r.status !== 204 && r.status !== 401) { setText('msg', 'Chưa đăng xuất được (' + r.status + '). Hãy thử lại.'); return; }
    clearToken(); $('rows').textContent = ''; setText('lot-detail', ''); setText('who', '');
    show(false); setText('login-msg', 'Đã đăng xuất.');
  });
  show(!!state.token);
  if (state.token) loadLots();
})();
