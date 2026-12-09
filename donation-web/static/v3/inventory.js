import { formatResponseErrorVi } from "./shared/i18n-vi.js";
// G3-05 inventory standalone page for Admin (phối hợp G1).
// Hiển thị rõ 5 trạng thái kho (available, blocked_free, reserved, received, withdrawn) bằng badge tiếng Việt.
// Chỉ dùng createElement/textContent (tuyệt đối không dùng innerHTML/outerHTML/insertAdjacentHTML).
(function () {
  const API = '/api/v3';
  const KEY = 'f6u_v3_token';
  const $ = (id) => document.getElementById(id);

  const FIVE_STATES = [
    { key: 'available', label: 'Khả dụng', bg: '#EBF7F0', border: '#B3DEC6', color: '#1F6B46' },
    { key: 'blocked_free', label: 'Đang khóa / không đủ điều kiện', bg: '#FDF5E6', border: '#E9C789', color: '#875209' },
    { key: 'reserved', label: 'Đang giữ chỗ phân bổ', bg: '#EEF5FC', border: '#B9D4F2', color: '#1E4E8C' },
    { key: 'received', label: 'Đã xác nhận nhận', bg: '#EBF7F0', border: '#9BD2B4', color: '#185A3A' },
    { key: 'withdrawn', label: 'Đã rút / thu hồi', bg: '#EFEAE3', border: '#D5C9BC', color: '#4A3F38' },
  ];

  const ITEM_VI = {
    BACKPACK: 'Balo', SCHOOL_BAG: 'Cặp xách', NOTEBOOK: 'Vở', TEXTBOOK: 'Sách giáo khoa',
    REFERENCE_BOOK: 'Sách tham khảo', BALLPOINT_PEN: 'Bút bi', PENCIL: 'Bút chì', ERASER: 'Tẩy',
    RULER: 'Thước', PENCIL_CASE: 'Hộp bút', T_SHIRT: 'Áo thun', SHIRT: 'Áo sơ mi', JACKET: 'Áo khoác',
    TROUSERS: 'Quần dài', SHORTS: 'Quần ngắn', SKIRT: 'Váy', SHOES: 'Giày', SANDALS: 'Dép',
    SOCKS: 'Tất', INSTANT_NOODLES: 'Mì gói', RICE: 'Gạo đóng gói', BISCUITS: 'Bánh đóng gói',
    CANNED_FOOD: 'Đồ hộp', WATER: 'Nước đóng chai', UHT_MILK: 'Sữa tiệt trùng',
    JUICE: 'Nước trái cây đóng hộp', BLANKET: 'Chăn', PILLOW: 'Gối', MAT: 'Chiếu',
    BED_SHEET: 'Ga trải giường', TOWEL: 'Khăn', SOAP: 'Xà phòng', TOOTHBRUSH: 'Bàn chải',
    TOOTHPASTE: 'Kem đánh răng',
  };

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

  function computeFiveStates(lot) {
    const approved = Number(lot.approved_quantity || 0);
    const withdrawn = Number(lot.withdrawn_quantity || 0);
    const reserved = Number(lot.reserved_quantity || 0);
    const received = Number(lot.received_quantity != null ? lot.received_quantity : (lot.delivered_quantity || 0));
    const rawFree = Math.max(0, approved - withdrawn - reserved - received);
    let available = 0;
    let blocked_free = 0;
    if (typeof lot.blocked_free_quantity === 'number') {
      blocked_free = Math.max(0, lot.blocked_free_quantity);
      available = typeof lot.available_quantity === 'number' ? Math.max(0, lot.available_quantity) : Math.max(0, rawFree - blocked_free);
    } else if (lot.status === 'BLOCKED') {
      available = 0;
      blocked_free = rawFree;
    } else {
      available = typeof lot.available_quantity === 'number' ? Math.max(0, lot.available_quantity) : rawFree;
      blocked_free = Math.max(0, rawFree - available);
    }
    return { available, blocked_free, reserved, received, withdrawn };
  }

  function makeStateBadge(st, value) {
    const span = document.createElement('span');
    span.dataset.inventoryState = st.key;
    span.style.display = 'inline-block';
    span.style.margin = '2px 4px 2px 0';
    span.style.padding = '2px 8px';
    span.style.borderRadius = '999px';
    span.style.fontSize = '12px';
    span.style.fontWeight = '600';
    span.style.background = st.bg;
    span.style.border = '1px solid ' + st.border;
    span.style.color = st.color;
    span.textContent = st.label + ': ' + value;
    return span;
  }

  async function withdraw(lot, available) {
    const qty = Number(window.prompt('Số lượng rút (tối đa ' + available + ')', '1'));
    if (!Number.isInteger(qty) || qty < 1 || qty > available) { setText('msg', 'Số lượng không hợp lệ.'); return; }
    const reason = promptReason('Lý do rút kho');
    if (!reason) { setText('msg', 'Cần nhập lý do.'); return; }
    const r = await api('/inventory/' + lot + '/withdraw', { method: 'POST', body: JSON.stringify({ quantity: qty, reason }) });
    setText('msg', r.status === 200 ? 'Đã rút kho.' : formatResponseErrorVi(r.body, r.status));
    await loadLots();
  }

  async function detail(lot) {
    const r = await api('/inventory/' + lot);
    if (r.status !== 200) { setText('msg', formatResponseErrorVi(r.body, r.status)); return; }
    const l = r.body;
    const s = computeFiveStates(l);
    setText(
      'lot-detail',
      'Lô #' + l.id + ' (dòng nguồn ' + l.donation_line_id + '): ' + (ITEM_VI[l.item_type_id] || l.item_type_id) + ' / ' + l.subtype +
      ' | Đã duyệt: ' + l.approved_quantity +
      ' · Khả dụng: ' + s.available +
      ' · Đang khóa / không đủ điều kiện: ' + s.blocked_free +
      ' · Đang giữ chỗ phân bổ: ' + s.reserved +
      ' · Đã xác nhận nhận: ' + s.received +
      ' · Đã rút / thu hồi: ' + s.withdrawn,
    );
  }

  async function block(lot) {
    const reason = promptReason('Lý do khóa lô');
    if (!reason) { setText('msg', 'Cần nhập lý do.'); return; }
    const r = await api('/inventory/' + lot + '/block', { method: 'POST', body: JSON.stringify({ reason }) });
    setText('msg', r.status === 200 ? 'Đã khóa lô.' : formatResponseErrorVi(r.body, r.status));
    await loadLots();
  }

  async function loadLots() {
    const r = await api('/inventory');
    if (r.status === 401) { clearToken(); show(false); setText('login-msg', 'Phiên đăng nhập đã hết hạn.'); return; }
    if (r.status === 403) { setText('msg', 'Tài khoản này không phải Quản trị viên.'); return; }
    if (r.status !== 200) { setText('msg', 'Không tải được danh sách kho nguồn cung.'); return; }
    const tbody = $('rows');
    tbody.textContent = '';
    for (const lot of r.body) {
      const tr = document.createElement('tr');
      const states = computeFiveStates(lot);
      const available = states.available;
      tr.appendChild(cell(lot.id));
      tr.appendChild(cell(ITEM_VI[lot.item_type_id] || lot.item_type_id || ''));
      tr.appendChild(cell(lot.approved_quantity));
      tr.appendChild(cell(lot.withdrawn_quantity));

      const statusTd = document.createElement('td');
      FIVE_STATES.forEach((st) => statusTd.appendChild(makeStateBadge(st, states[st.key])));
      tr.appendChild(statusTd);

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
      $('login-msg').textContent = 'Trang này dành cho Quản trị viên.' + (revoked ? '' : ' Chưa xác nhận thu hồi phiên vừa tạo; hãy kiểm tra kết nối.');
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
    if (r.status !== 204 && r.status !== 401) { setText('msg', 'Chưa đăng xuất được. Hãy thử lại.'); return; }
    clearToken(); $('rows').textContent = ''; setText('lot-detail', ''); setText('who', '');
    show(false); setText('login-msg', 'Đã đăng xuất.');
  });
  show(!!state.token);
  if (state.token) loadLots();
})();
