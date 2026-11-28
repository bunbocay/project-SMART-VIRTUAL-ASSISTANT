// G3-06 donor page. DOM is built with createElement/textContent only (no HTML injection).
(function () {
  const API = '/api/v3', KEY = 'f6u_v3_token';
  const $ = (id) => document.getElementById(id);
  const state = { token: '', editing: null, rows: [], submitting: new Set(), saving: false, detailSeq: 0, previews: [] };
  try { state.token = sessionStorage.getItem(KEY) || ''; } catch (e) { /* memory only */ }

  const saveToken = (t) => { state.token = t; try { sessionStorage.setItem(KEY, t); } catch (e) { /* ignore */ } };
  const clearToken = () => { state.token = ''; try { sessionStorage.removeItem(KEY); } catch (e) { /* ignore */ } };

  async function api(path, opts = {}) {
    const requestToken = state.token;
    const headers = { ...(opts.headers || {}) };
    if (!(opts.body instanceof FormData)) headers['Content-Type'] = 'application/json';
    if (state.token) headers.Authorization = 'Bearer ' + state.token;
    try {
      const res = await fetch(API + path, { ...opts, headers });
      let body = null; try { body = await res.json(); } catch (e) { /* no json */ }
      return requestToken === state.token ? { status: res.status, body } : { status: 0, body: null };
    } catch (e) { return { status: 0, body: null }; }
  }
  const ERR = { 0: 'Không kết nối được máy chủ.', 401: 'Phiên đã hết hạn, hãy đăng nhập lại.', 403: 'Không đủ quyền.',
    404: 'Không tìm thấy.', 409: 'Xung đột trạng thái.', 422: 'Dữ liệu chưa hợp lệ.', 501: 'Chức năng chưa có.', 503: 'Dịch vụ tạm thời không dùng được.' };
  function msg(r, okText) {
    const el = $('msg'); const ok = r.status >= 200 && r.status < 300;
    let d = r.body && r.body.detail; if (d && typeof d !== 'string') d = 'Dữ liệu chưa hợp lệ.';
    el.className = ok ? 'ok' : 'err';
    el.textContent = ok ? okText : (ERR[r.status] || ('Lỗi ' + r.status)) + (d ? ' ' + d : '');
    if (r.status === 401) { clearToken(); resetView(); show(false); $('login-msg').textContent = ERR[401]; }
  }
  function el(tag, text, attrs) {
    const n = document.createElement(tag); if (text !== undefined) n.textContent = text;
    Object.entries(attrs || {}).forEach(([k, v]) => { n[k] = v; }); return n;
  }
  function show(loggedIn) { $('login-box').hidden = loggedIn; $('app-box').hidden = !loggedIn; }

  function closeDetail() {
    state.detailSeq++;
    state.previews.forEach((url) => URL.revokeObjectURL(url)); state.previews = [];
    $('detail-body').textContent = ''; $('detail').hidden = true;
  }
  function resetView() {
    closeDetail(); $('editor').hidden = true; $('lines').textContent = ''; $('rows').textContent = '';
    $('ai-text').value = ''; $('who').textContent = ''; state.rows = []; state.editing = null;
  }

  // ---------- list ----------
  async function load() {
    const r = await api('/donations');
    if (r.status !== 200) { msg(r); return; }
    state.rows = r.body; const tb = $('rows'); tb.textContent = '';
    r.body.forEach((f) => {
      const tr = el('tr');
      [f.id, f.status, f.revision, f.lines.length].forEach((v) => tr.appendChild(el('td', String(v))));
      const td = el('td');
      const btn = (t, fn) => { const b = el('button', t, { type: 'button' }); b.addEventListener('click', fn); td.appendChild(b); };
      btn('Chi tiết', () => openDetail(f.id));
      if (f.status === 'DRAFT' || f.status === 'NEEDS_REVIEW') {
        btn('Sửa', () => openEditor(f)); btn('Gửi xét duyệt', () => submit(f.id)); btn('Hủy phiếu', () => cancel(f.id));
      }
      if (f.status === 'PENDING_AI') {
        btn('Thử gửi lại', () => submit(f.id));
        td.appendChild(el('span', ' Nếu AI bị gián đoạn, thử lại sau khoảng 5 phút.', { className: 'note' }));
      }
      tr.appendChild(td); tb.appendChild(tr);
    });
  }
  async function submit(id) {
    if (state.submitting.has(id)) return;
    state.submitting.add(id);
    try {
      const r = await api('/donations/' + id + '/submit', { method: 'POST' });
      msg(r, 'Đã gửi. Trạng thái: ' + (r.body && r.body.status));
      await load();
    } finally { state.submitting.delete(id); }
  }
  async function cancel(id) {
    if (!window.confirm('Hủy phiếu này?')) return;
    const r = await api('/donations/' + id + '/cancel', { method: 'POST' }); msg(r, 'Đã hủy phiếu.'); load();
  }

  // ---------- editor ----------
  async function fieldsFor(id) {
    return api('/catalog/' + encodeURIComponent(id) + '/fields?mode=donation');
  }
  function addLine(data) {
    const box = el('fieldset'); box.dataset.type = '';
    const search = el('input', undefined, { placeholder: 'Tìm loại đồ (vd: balo, sách vở)' });
    const pick = el('select', undefined, { ariaLabel: 'Chọn loại đồ' }); const dyn = el('div');
    let lookupSeq = 0, fieldsSeq = 0;
    const placeholder = () => el('option', '-- Chọn loại đồ --', { value: '' });
    pick.appendChild(placeholder());
    function clearFields() { fieldsSeq++; box.dataset.type = ''; dyn.textContent = ''; box._sub.textContent = ''; }
    const qty = el('input', undefined, { type: 'number', min: 1, max: 100000, value: data ? (data.quantity ?? '') : 1 });
    const cond = el('select'); cond.appendChild(el('option', '-- Chọn tình trạng --', { value: '' })); ['GOOD', 'USABLE', 'UNUSABLE'].forEach((c) => cond.appendChild(el('option', c, { value: c })));
    const exp = el('input', undefined, { type: 'date' });
    const rm = el('button', 'Xóa dòng', { type: 'button' }); rm.addEventListener('click', () => box.remove());
    box._get = () => {
      const attrs = {}; dyn.querySelectorAll('[data-key]').forEach((i) => {
        if (i.value === '') return; attrs[i.dataset.key] = i.dataset.kind === 'int' ? Number(i.value) : i.value; });
      const line = { item_type_id: box.dataset.type, subtype: box._sub.value, attributes: attrs, quantity: Number(qty.value), condition: cond.value };
      if (exp.value) line.expiry_date = exp.value; return line;
    };
    box._sub = el('select');
    async function choose(id, preset) {
      clearFields();
      if (!id) return;
      const seq = fieldsSeq;
      const r = await fieldsFor(id);
      if (seq !== fieldsSeq || !box.isConnected) return;
      const f = r.body;
      if (r.status !== 200 || !f || !f.subtype || !Array.isArray(f.subtype.options) || !Array.isArray(f.fields)) {
        msg(r.status === 200 ? { status: 422, body: { detail: 'Không đọc được thuộc tính vật phẩm.' } } : r);
        return;
      }
      box._sub.appendChild(el('option', '-- Chọn phân loại --', { value: '' }));
      f.subtype.options.forEach((s) => box._sub.appendChild(el('option', s, { value: s })));
      f.fields.forEach((d) => {
        const lab = el('label', d.key + (d.required ? ' *' : '') + (d.submit_requires === 'YES' ? ' (cần xác nhận YES trước khi gửi)' : '') + ' ');
        let inp;
        if (d.kind === 'enum') { inp = el('select'); inp.appendChild(el('option', '--', { value: '' })); d.values.forEach((v) => inp.appendChild(el('option', v, { value: v }))); }
        else inp = el('input', undefined, { type: d.kind === 'int' ? 'number' : 'text' });
        inp.dataset.key = d.key; inp.dataset.kind = d.kind; if (preset && preset.attributes && preset.attributes[d.key] != null) inp.value = String(preset.attributes[d.key]);
        lab.appendChild(inp); dyn.appendChild(lab);
      });
      if (preset) { box._sub.value = preset.subtype ?? ''; cond.value = preset.condition ?? ''; exp.value = preset.expiry_date || ''; }
      else if (f.subtype.options.length === 1) box._sub.value = f.subtype.options[0];
      box.dataset.type = id; // only after current fields are ready
    }
    search.addEventListener('input', async () => {
      const seq = ++lookupSeq;
      clearFields(); pick.replaceChildren(placeholder()); pick.disabled = true;
      const query = search.value.trim();
      if (!query) { pick.disabled = false; return; }
      const r = await api('/catalog/lookup?q=' + encodeURIComponent(query));
      if (seq !== lookupSeq || !box.isConnected) return;
      pick.disabled = false;
      if (r.status !== 200) { msg(r); return; }
      ((r.body && r.body.candidates) || []).forEach((c) => { const id = c.item_type_id || c.id; if (id) pick.appendChild(el('option', c.name || id, { value: id })); });
    });
    pick.addEventListener('change', () => choose(pick.value));
    [search, pick, box._sub, dyn].forEach((n) => box.appendChild(n));
    [['Số lượng', qty], ['Tình trạng', cond], ['Hạn dùng', exp]].forEach(([t, n]) => { const l = el('label', t + ' '); l.appendChild(n); box.appendChild(l); });
    box.appendChild(rm); $('lines').appendChild(box);
    if (data) {
      search.value = data.item_type_id;
      pick.appendChild(el('option', data.item_type_id, { value: data.item_type_id }));
      pick.value = data.item_type_id; choose(data.item_type_id, data);
    }
  }
  function openEditor(form) {
    state.editing = form ? form.id : null; closeDetail(); $('editor').hidden = false; $('lines').textContent = '';
    $('editor-title').textContent = form ? 'Sửa phiếu #' + form.id : 'Phiếu mới';
    (form ? form.lines : [null]).forEach((l) => addLine(l));
  }
  async function save() {
    if (state.saving) return;
    const lines = [...$('lines').children].map((b) => b._get());
    if (lines.some(l => !l.subtype || !l.condition || !Number.isInteger(l.quantity) || l.quantity < 1)) { msg({status:422, body:{detail:'Điền phân loại, tình trạng và số lượng cho mọi dòng.'}}); return; }
    if (!lines.length || lines.some((l) => !l.item_type_id)) { msg({ status: 422, body: { detail: 'Chọn loại đồ cho mọi dòng.' } }); return; }
    state.saving = true; $('save-btn').disabled = true;
    try {
      const r = state.editing ? await api('/donations/' + state.editing, { method: 'PATCH', body: JSON.stringify({ lines }) })
                              : await api('/donations', { method: 'POST', body: JSON.stringify({ lines }) });
      msg(r, 'Đã lưu nháp. Hãy mở Chi tiết để tải ảnh cho từng dòng.'); if (r.status >= 200 && r.status < 300) { $('editor').hidden = true; await load(); }
    } finally { state.saving = false; $('save-btn').disabled = false; }
  }
  async function aiFill() {
    const r = await api('/ai/parse', { method: 'POST', body: JSON.stringify({ mode: 'donation', text: $('ai-text').value }) });
    const d = r.body && r.body.draft; const lines = d && (d.lines || []);
    if (r.status !== 200 || !['READY','NEEDS_CLARIFICATION'].includes(r.body.status) || !lines.length || lines.some(l => !l.item_type_id)) { msg({ status: r.status === 200 ? 422 : r.status, body: { detail: (r.body && r.body.message) || 'AI chưa điền được, hãy nhập tay.' } }); return; }
    if ($('lines').children.length && !window.confirm('Thay nội dung đang nhập bằng bản nháp AI?')) return;
    $('lines').textContent = ''; lines.forEach((l) => addLine(l)); msg({ status: 200 }, r.body.status === 'READY' ? 'AI chỉ điền nháp: hãy kiểm tra từng dòng trước khi lưu.' : 'AI chưa đủ thông tin. Hãy xác nhận các trường bắt buộc; không tự chọn YES. ' + (r.body.missing_fields || []).join(', '));
  }

  // ---------- detail + photos ----------
  async function openDetail(id) {
    closeDetail(); const seq = state.detailSeq;
    const r = await api('/donations/' + id); if (seq !== state.detailSeq) return;
    if (r.status !== 200) { msg(r); return; }
    const f = r.body; $('editor').hidden = true; $('detail').hidden = false;
    $('detail-title').textContent = 'Phiếu #' + f.id + ' — ' + f.status + ' (revision ' + f.revision + ')';
    const body = $('detail-body'); body.textContent = '';
    for (const ln of f.lines) {
      const box = el('fieldset'); box.appendChild(el('p', '#' + ln.line_order + ' ' + ln.item_type_id + ' / ' + ln.subtype + ' × ' + ln.quantity + ' (' + ln.condition + '), đã duyệt: ' + ln.approved_quantity));
      for (const imgId of ln.image_ids) {
        try {
          const ir = await fetch(API + '/donations/' + id + '/lines/' + ln.id + '/images/' + imgId, { headers: { Authorization: 'Bearer ' + state.token } });
          if (seq !== state.detailSeq) return;
          if (ir.status === 401) { msg({ status: 401 }); return; }
          if (ir.ok) {
            const blob = await ir.blob(); if (seq !== state.detailSeq) return;
            const url = URL.createObjectURL(blob); state.previews.push(url);
            const img = el('img', undefined, { alt: 'Ảnh minh chứng', width: 120 }); img.src = url; box.appendChild(img);
          } else box.appendChild(el('span', ' [ảnh lỗi hoặc thiếu: ' + ir.status + '] ', { className: 'err' }));
        } catch (e) {
          if (seq !== state.detailSeq) return;
          box.appendChild(el('span', ' [Không tải được ảnh. Hãy mở lại chi tiết.] ', { className: 'err' }));
        }
      }
      if (f.status === 'DRAFT' || f.status === 'NEEDS_REVIEW') {
        const file = el('input', undefined, { type: 'file', accept: 'image/jpeg,image/png,image/webp' });
        const consent = el('input', undefined, { type: 'checkbox' }); const cl = el('label', ' Tôi đồng ý cho AI (Groq) đánh giá ảnh và Admin xét duyệt (không chụp mặt/giấy tờ). '); cl.prepend(consent);
        const up = el('button', 'Tải ảnh lên', { type: 'button' });
        up.addEventListener('click', async () => {
          if (!file.files[0] || up.disabled) return; const fd = new FormData(); fd.append('file', file.files[0]); fd.append('consent', consent.checked ? 'true' : 'false'); fd.append('expected_revision', String(f.revision));
          up.disabled = true;
          try {
            const u = await api('/donations/' + id + '/lines/' + ln.id + '/images', { method: 'POST', body: fd });
            if (seq !== state.detailSeq) return;
            msg(u, 'Đã tải ảnh.'); if (u.status === 201) await openDetail(id);
          } finally { up.disabled = false; }
        });
        [file, cl, up].forEach((n) => box.appendChild(n));
      }
      body.appendChild(box);
    }
  }

  async function login() {
    const r = await api('/auth/login', { method: 'POST', body: JSON.stringify({ username: $('username').value, password: $('password').value }) });
    if (r.status !== 200) { $('login-msg').textContent = r.status === 0 ? ERR[0] : 'Không đăng nhập được (' + r.status + ').'; return; }
    if (r.body.user.role !== 'DONOR') {
      $('password').value = '';
      let revoked = false;
      try {
        const logout = await fetch(API + '/auth/logout', { method: 'POST', headers: { Authorization: 'Bearer ' + r.body.access_token } });
        revoked = logout.status === 204 || logout.status === 401;
      } catch (e) { /* do not store the rejected token */ }
      $('login-msg').textContent = 'Trang này dành cho DONOR.' + (revoked ? '' : ' Chưa xác nhận thu hồi phiên vừa tạo; hãy kiểm tra kết nối.');
      return;
    }
    resetView(); saveToken(r.body.access_token); $('password').value = ''; $('login-msg').textContent = ''; $('who').textContent = r.body.user.display_name; show(true); load();
  }
  $('login-btn').addEventListener('click', login);
  $('logout-btn').addEventListener('click', async () => {
    const r = await api('/auth/logout', { method: 'POST' });
    if (r.status !== 204 && r.status !== 401) { msg(r); return; }
    clearToken(); resetView(); show(false); $('login-msg').textContent = 'Đã đăng xuất.';
  });
  $('new-btn').addEventListener('click', () => openEditor(null));
  $('add-line').addEventListener('click', () => addLine(null));
  $('save-btn').addEventListener('click', save);
  $('ai-btn').addEventListener('click', aiFill);
  $('close-editor').addEventListener('click', () => { $('editor').hidden = true; });
  $('close-detail').addEventListener('click', closeDetail);
  if (state.token) { show(true); load(); } else show(false);
})();
