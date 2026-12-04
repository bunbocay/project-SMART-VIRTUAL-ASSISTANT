// G3-01 & G3-05 donor standalone page (phối hợp G1).
// Chỉ dùng createElement/textContent (tuyệt đối không dùng innerHTML/outerHTML/insertAdjacentHTML).
(function () {
  const API = '/api/v3', P2_API = '/api/v3/phase2', KEY = 'f6u_v3_token';
  const $ = (id) => document.getElementById(id);
  const state = {
    token: '',
    editing: null,
    rows: [],
    submitting: new Set(),
    saving: false,
    detailSeq: 0,
    previews: [],
    presentation: null,
  };
  try { state.token = sessionStorage.getItem(KEY) || ''; } catch (e) { /* memory only */ }

  const CLOTHING_TYPES = new Set(['T_SHIRT', 'SHIRT', 'JACKET', 'TROUSERS', 'SHORTS', 'SKIRT']);
  const FALLBACK_BP_RANGES = {
    SMALL: { min_l: 1, max_l: 19 },
    MEDIUM: { min_l: 20, max_l: 35 },
    LARGE: { min_l: 36, max_l: 100 },
  };
  const ALIAS_EXACT = {
    'ba lô học sinh': { id: 'BACKPACK', subtype: 'SCHOOL', label: 'Balo' },
    'balo học sinh': { id: 'BACKPACK', subtype: 'SCHOOL', label: 'Balo' },
    'cặp đi học': { id: 'SCHOOL_BAG', subtype: null, label: 'Cặp xách' },
    'cuốn tập': { id: 'NOTEBOOK', subtype: null, label: 'Vở' },
    'quyển tập': { id: 'NOTEBOOK', subtype: null, label: 'Vở' },
    'cuốn vở': { id: 'NOTEBOOK', subtype: null, label: 'Vở' },
    'vở ô ly': { id: 'NOTEBOOK', subtype: 'GRID', label: 'Vở' },
    'vở ô li': { id: 'NOTEBOOK', subtype: 'GRID', label: 'Vở' },
    'bút mực bi': { id: 'BALLPOINT_PEN', subtype: null, label: 'Bút bi' },
    'viết chì': { id: 'PENCIL', subtype: null, label: 'Bút chì' },
    'cục gôm': { id: 'ERASER', subtype: null, label: 'Tẩy' },
    'cục tẩy': { id: 'ERASER', subtype: null, label: 'Tẩy' },
    'gôm tẩy': { id: 'ERASER', subtype: null, label: 'Tẩy' },
    'mì ăn liền': { id: 'INSTANT_NOODLES', subtype: null, label: 'Mì gói' },
    'mì tôm': { id: 'INSTANT_NOODLES', subtype: null, label: 'Mì gói' },
    'mền': { id: 'BLANKET', subtype: null, label: 'Chăn' },
    'xà bông': { id: 'SOAP', subtype: null, label: 'Xà phòng' },
    'quần đùi': { id: 'SHORTS', subtype: null, label: 'Quần ngắn' },
    'drap giường': { id: 'BED_SHEET', subtype: null, label: 'Ga trải giường' },
  };
  const ALIAS_CLARIFY = {
    'bì': ['BACKPACK', 'SCHOOL_BAG'],
    'cặp': ['BACKPACK', 'SCHOOL_BAG'],
    'bút': ['BALLPOINT_PEN', 'PENCIL'],
    'viết': ['BALLPOINT_PEN', 'PENCIL'],
    'bút mực': ['BALLPOINT_PEN'],
    'tap': ['NOTEBOOK'],
    'vo': ['NOTEBOOK', 'SOCKS'],
  };
  const UNSUPPORTED = ['bút mực nước', 'bút máy', 'áo gió'];
  const NEGATIVE_CTX = ['tập thể dục', 'tập chạy', 'tập trung', 'tập luyện', 'viết bài', 'mì đã nấu'];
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

  const saveToken = (t) => { state.token = t; try { sessionStorage.setItem(KEY, t); } catch (e) { /* ignore */ } };
  const clearToken = () => { state.token = ''; try { sessionStorage.removeItem(KEY); } catch (e) { /* ignore */ } };

  async function apiRaw(base, path, opts = {}) {
    const requestToken = state.token;
    const headers = { ...(opts.headers || {}) };
    if (!(opts.body instanceof FormData)) headers['Content-Type'] = 'application/json';
    if (state.token) headers.Authorization = 'Bearer ' + state.token;
    try {
      const res = await fetch(base + path, { ...opts, headers });
      let body = null; try { body = await res.json(); } catch (e) { /* no json */ }
      return requestToken === state.token ? { status: res.status, body } : { status: 0, body: null };
    } catch (e) { return { status: 0, body: null }; }
  }
  const api = (path, opts = {}) => apiRaw(API, path, opts);
  const apiP2 = (path, opts = {}) => apiRaw(P2_API, path, opts);

  const ERR = {
    0: 'Không kết nối được máy chủ.', 401: 'Phiên đã hết hạn, hãy đăng nhập lại.', 403: 'Không đủ quyền.',
    404: 'Không tìm thấy.', 409: 'Xung đột trạng thái.', 422: 'Dữ liệu chưa hợp lệ.',
    429: 'Đã chạm giới hạn lượt tạm thời.', 501: 'Chức năng chưa được kích hoạt.', 503: 'Dịch vụ tạm thời chưa sẵn sàng.',
  };
  function msg(r, okText) {
    const elNode = $('msg'); const ok = r.status >= 200 && r.status < 300;
    let d = r.body && r.body.detail;
    if (d && typeof d === 'object' && typeof d.message === 'string') d = d.message;
    else if (d && typeof d !== 'string') d = 'Dữ liệu chưa hợp lệ.';
    elNode.className = ok ? 'ok' : 'err';
    elNode.textContent = ok ? okText : (ERR[r.status] || ('Lỗi ' + r.status)) + (d ? ' ' + d : '');
    if (r.status === 401) { clearToken(); resetView(); show(false); $('login-msg').textContent = ERR[401]; }
  }
  function el(tag, text, attrs) {
    const n = document.createElement(tag); if (text !== undefined) n.textContent = text;
    Object.entries(attrs || {}).forEach(([k, v]) => { n[k] = v; }); return n;
  }
  function show(loggedIn) { $('login-box').hidden = loggedIn; $('app-box').hidden = !loggedIn; }

  function formatOwnerCount(counted) {
    if (counted === null || counted === undefined) return 'Chưa kiểm đếm / lô lịch sử';
    if (Number(counted) === 0) return '0 - đã kiểm đếm';
    return String(counted);
  }

  function getBackpackRanges() {
    return (state.presentation && state.presentation.backpack_capacity_size_ranges) || FALLBACK_BP_RANGES;
  }

  async function loadPresentation() {
    const r = await apiP2('/catalog/presentation');
    if (r.status === 200 && r.body && typeof r.body === 'object') {
      state.presentation = r.body;
    }
  }

  let lastFocusBeforePanel = null;
  let editorDirty = false;
  function restorePanelFocus() {
    if (lastFocusBeforePanel && lastFocusBeforePanel.isConnected && typeof lastFocusBeforePanel.focus === 'function') {
      lastFocusBeforePanel.focus();
    }
    lastFocusBeforePanel = null;
  }
  function closeDetail() {
    state.detailSeq++;
    state.previews.forEach((url) => URL.revokeObjectURL(url)); state.previews = [];
    $('detail-body').textContent = ''; $('detail').hidden = true;
    restorePanelFocus();
  }
  function closeEditor() {
    if (state.saving) return;
    if (editorDirty && !window.confirm('Bạn đang nhập dở thông tin chưa lưu. Đóng ngay và bỏ thay đổi?')) return;
    editorDirty = false;
    $('editor').hidden = true;
    restorePanelFocus();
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

  // ---------- editor (G3-01: alias + D2-03/D2-04 dynamic rules) ----------
  async function fieldsFor(id) {
    return api('/catalog/' + encodeURIComponent(id) + '/fields?mode=donation');
  }
  function addLine(data) {
    const box = el('fieldset'); box.dataset.type = '';
    const search = el('input', undefined, { placeholder: 'Tìm loại đồ (vd: cục gôm, vở ô ly, balo học sinh, bì...)' });
    const aliasNote = el('div', '', { className: 'note' });
    const pick = el('select', undefined, { ariaLabel: 'Chọn loại đồ' }); const dyn = el('div');
    const ruleMsg = el('div', '', { className: 'note' });
    let lookupSeq = 0, fieldsSeq = 0;
    const placeholder = () => el('option', '-- Chọn loại đồ --', { value: '' });
    pick.appendChild(placeholder());
    function clearFields() { fieldsSeq++; box.dataset.type = ''; dyn.textContent = ''; ruleMsg.textContent = ''; box._sub.textContent = ''; }
    const qty = el('input', undefined, { type: 'number', min: 1, max: 100000, value: data ? (data.quantity ?? '') : 1 });
    const cond = el('select');
    cond.appendChild(el('option', '-- Chọn tình trạng --', { value: '' }));
    [['GOOD', 'Tốt'], ['USABLE', 'Còn sử dụng được'], ['UNUSABLE', 'Không sử dụng được']].forEach(([val, lbl]) => cond.appendChild(el('option', lbl, { value: val })));
    const exp = el('input', undefined, { type: 'date' });
    const rm = el('button', 'Xóa dòng', { type: 'button' }); rm.addEventListener('click', () => box.remove());

    function getForbiddenKeys() {
      const id = box.dataset.type;
      const hidden = new Set();
      const ageInp = dyn.querySelector('[data-key="age_group"]');
      const laptopInp = dyn.querySelector('[data-key="laptop_compartment"]');
      if (CLOTHING_TYPES.has(id) && ageInp) {
        if (ageInp.value === 'ADULT') hidden.add('child_height_cm');
        if (ageInp.value === 'CHILD') hidden.add('size');
      }
      if (id === 'PENCIL' && box._sub.value === 'WOOD') hidden.add('lead_size_mm');
      if (id === 'BACKPACK' && laptopInp && laptopInp.value === 'NO') hidden.add('max_laptop_inches');
      return hidden;
    }

    function syncDynamicRules(askConfirm) {
      const hidden = getForbiddenKeys();
      const stale = [];
      dyn.querySelectorAll('[data-key]').forEach((inp) => {
        if (hidden.has(inp.dataset.key) && inp.value !== '') stale.push(inp);
      });
      if (askConfirm && stale.length > 0) {
        const ok = window.confirm('Lựa chọn mới làm một số trường cũ không còn áp dụng. Xóa các giá trị cũ đó?');
        if (!ok) return false;
      }
      dyn.querySelectorAll('[data-key]').forEach((inp) => {
        const isHid = hidden.has(inp.dataset.key);
        inp.disabled = isHid;
        if (inp.parentElement) inp.parentElement.hidden = isHid;
        if (isHid) inp.value = '';
      });
      if (box.dataset.type === 'BACKPACK') {
        const ranges = getBackpackRanges();
        ruleMsg.textContent = 'Quy ước balo: Nhỏ ' + ranges.SMALL.min_l + '–' + ranges.SMALL.max_l + 'L, Vừa ' + ranges.MEDIUM.min_l + '–' + ranges.MEDIUM.max_l + 'L, Lớn ' + ranges.LARGE.min_l + '–' + ranges.LARGE.max_l + 'L.';
      } else {
        ruleMsg.textContent = '';
      }
      return true;
    }

    box._get = () => {
      const hidden = getForbiddenKeys();
      const attrs = {};
      dyn.querySelectorAll('[data-key]').forEach((i) => {
        if (hidden.has(i.dataset.key) || i.disabled || i.value === '') return;
        attrs[i.dataset.key] = i.dataset.kind === 'int' ? Number(i.value) : i.value;
      });
      if (box.dataset.type === 'BACKPACK' && attrs.size && attrs.capacity_l !== undefined) {
        const rng = getBackpackRanges()[attrs.size];
        if (rng && (attrs.capacity_l < rng.min_l || attrs.capacity_l > rng.max_l)) {
          throw new Error('Dung tích balo (' + attrs.capacity_l + 'L) không khớp khoảng cỡ ' + attrs.size + ' (' + rng.min_l + '–' + rng.max_l + 'L).');
        }
      }
      const line = { item_type_id: box.dataset.type, subtype: box._sub.value, attributes: attrs, quantity: Number(qty.value), condition: cond.value };
      if (exp.value) line.expiry_date = exp.value; return line;
    };
    box._sub = el('select');
    let lastSub = '';
    box._sub.addEventListener('change', () => {
      if (!syncDynamicRules(true)) box._sub.value = lastSub;
      else lastSub = box._sub.value;
    });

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
        const lab = el('label', d.key + (d.required ? ' *' : '') + (d.submit_requires === 'YES' ? ' (xác nhận Có trước khi gửi)' : '') + ' ');
        let inp;
        if (d.kind === 'enum') {
          inp = el('select');
          inp.appendChild(el('option', '--', { value: '' }));
          d.values.forEach((v) => inp.appendChild(el('option', v, { value: v })));
        } else {
          inp = el('input', undefined, { type: d.kind === 'int' ? 'number' : 'text' });
        }
        inp.dataset.key = d.key; inp.dataset.kind = d.kind;
        if (preset && preset.attributes && preset.attributes[d.key] != null) inp.value = String(preset.attributes[d.key]);
        if (d.key === 'age_group' || d.key === 'laptop_compartment') {
          let prevVal = inp.value;
          inp.addEventListener('change', () => {
            if (!syncDynamicRules(true)) inp.value = prevVal;
            else prevVal = inp.value;
          });
        }
        lab.appendChild(inp); dyn.appendChild(lab);
      });
      if (preset) { box._sub.value = preset.subtype ?? ''; cond.value = preset.condition ?? ''; exp.value = preset.expiry_date || ''; }
      else if (f.subtype.options.length === 1) box._sub.value = f.subtype.options[0];
      lastSub = box._sub.value;
      box.dataset.type = id;
      syncDynamicRules(false);
    }

    search.addEventListener('input', async () => {
      const seq = ++lookupSeq;
      aliasNote.textContent = '';
      clearFields(); pick.replaceChildren(placeholder()); pick.disabled = true;
      const query = search.value.trim();
      const norm = query.normalize('NFC').toLowerCase().replace(/\s+/g, ' ');
      if (!norm) { pick.disabled = false; return; }
      if (NEGATIVE_CTX.some((x) => norm.includes(x))) {
        pick.disabled = false;
        aliasNote.textContent = 'Cụm từ này không phải vật phẩm quyên góp hợp lệ.';
        return;
      }
      if (UNSUPPORTED.includes(norm)) {
        pick.disabled = false;
        aliasNote.textContent = 'Chưa hỗ trợ loại vật phẩm "' + query + '" trong danh mục 34 loại chuẩn.';
        return;
      }
      if (ALIAS_CLARIFY[norm]) {
        pick.disabled = false;
        aliasNote.textContent = 'Từ mơ hồ/không dấu — hãy chọn đúng loại bên dưới để xác nhận:';
        ALIAS_CLARIFY[norm].forEach((cid) => pick.appendChild(el('option', ITEM_VI[cid] || cid, { value: cid })));
        return;
      }
      if (ALIAS_EXACT[norm]) {
        pick.disabled = false;
        const m = ALIAS_EXACT[norm];
        aliasNote.textContent = 'Gợi ý tên địa phương: ' + m.label + ' (hãy chọn để xác nhận).';
        pick.appendChild(el('option', m.label, { value: m.id }));
        return;
      }

      const r = await api('/catalog/lookup?q=' + encodeURIComponent(query));
      if (seq !== lookupSeq || !box.isConnected) return;
      pick.disabled = false;
      if (r.status !== 200) { msg(r); return; }
      ((r.body && r.body.candidates) || []).forEach((c) => { const id = c.item_type_id || c.id; if (id) pick.appendChild(el('option', ITEM_VI[id] || c.name || id, { value: id })); });
    });
    pick.addEventListener('change', () => choose(pick.value));
    [search, aliasNote, pick, box._sub, ruleMsg, dyn].forEach((n) => box.appendChild(n));
    [['Số lượng', qty], ['Tình trạng', cond], ['Hạn dùng', exp]].forEach(([t, n]) => { const l = el('label', t + ' '); l.appendChild(n); box.appendChild(l); });
    box.appendChild(rm); $('lines').appendChild(box);
    if (data) {
      search.value = ITEM_VI[data.item_type_id] || data.item_type_id;
      pick.appendChild(el('option', ITEM_VI[data.item_type_id] || data.item_type_id, { value: data.item_type_id }));
      pick.value = data.item_type_id; choose(data.item_type_id, data);
    }
  }
  function openEditor(form) {
    lastFocusBeforePanel = document.activeElement; editorDirty = false;
    state.editing = form ? form.id : null; $('detail').hidden = true; $('editor').hidden = false; $('lines').textContent = '';
    $('editor-title').textContent = form ? 'Sửa phiếu #' + form.id : 'Phiếu mới';
    (form ? form.lines : [null]).forEach((l) => addLine(l));
  }
  async function save() {
    if (state.saving) return;
    let lines;
    try {
      lines = [...$('lines').children].map((b) => b._get());
    } catch (valErr) {
      msg({ status: 422, body: { detail: valErr.message } });
      return;
    }
    if (lines.some((l) => !l.subtype || !l.condition || !Number.isInteger(l.quantity) || l.quantity < 1)) {
      msg({ status: 422, body: { detail: 'Điền phân loại, tình trạng và số lượng cho mọi dòng.' } });
      return;
    }
    if (!lines.length || lines.some((l) => !l.item_type_id)) {
      msg({ status: 422, body: { detail: 'Chọn loại đồ cho mọi dòng.' } });
      return;
    }
    state.saving = true; $('save-btn').disabled = true;
    try {
      const r = state.editing ? await api('/donations/' + state.editing, { method: 'PATCH', body: JSON.stringify({ lines }) })
                              : await api('/donations', { method: 'POST', body: JSON.stringify({ lines }) });
      msg(r, 'Đã lưu nháp. Hãy mở Chi tiết để tải ảnh cho từng dòng.');
      if (r.status >= 200 && r.status < 300) { editorDirty = false; $('editor').hidden = true; restorePanelFocus(); await load(); }
    } finally { state.saving = false; $('save-btn').disabled = false; }
  }
  async function aiFill() {
    const r = await api('/ai/parse', { method: 'POST', body: JSON.stringify({ mode: 'donation', text: $('ai-text').value }) });
    const d = r.body && r.body.draft; const lines = d && (d.lines || []);
    if (r.status !== 200 || !['READY', 'NEEDS_CLARIFICATION'].includes(r.body.status) || !lines.length || lines.some((l) => !l.item_type_id)) {
      msg({ status: r.status === 200 ? 422 : r.status, body: { detail: (r.body && r.body.message) || 'AI chưa điền được, bản nháp hiện tại vẫn giữ nguyên — hãy nhập tay.' } });
      return;
    }
    if ($('lines').children.length && !window.confirm('Thay nội dung đang nhập bằng bản nháp AI?')) return;
    $('lines').textContent = ''; lines.forEach((l) => addLine(l));
    msg({ status: 200 }, r.body.status === 'READY' ? 'AI chỉ điền nháp: hãy kiểm tra từng dòng trước khi lưu.' : 'AI chưa đủ thông tin. Hãy xác nhận các trường bắt buộc.');
  }

  // ---------- detail + photos + G3-05 owner intake discrepancy ----------
  function renderOwnerIntakeBlock(intakeBody, container) {
    const sec = el('fieldset');
    sec.appendChild(el('legend', 'Đối chiếu số lượng kiểm đếm & duyệt (G3-05)'));
    const lines = (intakeBody && Array.isArray(intakeBody.lines)) ? intakeBody.lines : [];
    if (!lines.length) {
      sec.appendChild(el('p', 'Chưa có bản ghi kiểm đếm cho phiếu này.', { className: 'note' }));
      container.appendChild(sec);
      return;
    }
    const tbl = el('table');
    const thead = el('thead');
    const hr = el('tr');
    ['Vật phẩm', 'Khai báo', 'Đã kiểm đếm', 'Đã duyệt'].forEach((h) => hr.appendChild(el('th', h)));
    thead.appendChild(hr); tbl.appendChild(thead);
    const tb = el('tbody');
    lines.forEach((ln) => {
      // Tuyệt đối KHÔNG hiển thị checked_by hay note nội bộ của Admin cho Donor
      const tr = el('tr');
      tr.appendChild(el('td', ITEM_VI[ln.item_type_id] || ln.item_type_id));
      tr.appendChild(el('td', String(ln.declared_quantity)));
      tr.appendChild(el('td', formatOwnerCount(ln.counted_quantity)));
      tr.appendChild(el('td', String(ln.approved_quantity)));
      tb.appendChild(tr);
    });
    tbl.appendChild(tb);
    sec.appendChild(tbl);
    container.appendChild(sec);
  }

  async function openDetail(id) {
    lastFocusBeforePanel = document.activeElement;
    state.detailSeq++; state.previews.forEach((url) => URL.revokeObjectURL(url)); state.previews = [];
    const seq = state.detailSeq;
    const r = await api('/donations/' + id); if (seq !== state.detailSeq) return;
    if (r.status !== 200) { msg(r); return; }
    const f = r.body; $('editor').hidden = true; $('detail').hidden = false;
    $('detail-title').textContent = 'Phiếu #' + f.id + ' — ' + f.status + ' (phiên bản ' + f.revision + ')';
    const body = $('detail-body'); body.textContent = '';

    // G3-05: gọi GET /api/v3/phase2/donations/{form_id}/intake (an toàn nếu chưa mount)
    const intakeSlot = el('div');
    intakeSlot.appendChild(el('p', 'Đang tải bảng đối chiếu kiểm đếm...', { className: 'note' }));
    body.appendChild(intakeSlot);
    apiP2('/donations/' + id + '/intake').then((ir) => {
      if (seq !== state.detailSeq) return;
      intakeSlot.textContent = '';
      if (ir.status === 200 && ir.body) {
        renderOwnerIntakeBlock(ir.body, intakeSlot);
      } else if (ir.status === 404 || ir.status === 501 || ir.status === 503) {
        intakeSlot.appendChild(el('p', 'Chức năng đối chiếu kiểm đếm Phase 2 chưa được bật trên máy chủ hiện tại (HTTP ' + ir.status + ').', { className: 'note' }));
      } else {
        intakeSlot.appendChild(el('p', 'Không tải được dữ liệu kiểm đếm (HTTP ' + ir.status + ').', { className: 'err' }));
      }
    });

    for (const ln of f.lines) {
      const box = el('fieldset');
      box.appendChild(el('p', '#' + ln.line_order + ' ' + (ITEM_VI[ln.item_type_id] || ln.item_type_id) + ' / ' + ln.subtype + ' × ' + ln.quantity + ' (' + ln.condition + '), đã duyệt: ' + ln.approved_quantity));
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
        const consent = el('input', undefined, { type: 'checkbox' }); const cl = el('label', ' Tôi đồng ý cho AI đánh giá ảnh và Quản trị viên xét duyệt (không chụp mặt/giấy tờ). '); cl.prepend(consent);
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
      $('login-msg').textContent = 'Trang này dành cho Người quyên góp.' + (revoked ? '' : ' Chưa xác nhận thu hồi phiên vừa tạo; hãy kiểm tra kết nối.');
      return;
    }
    resetView(); saveToken(r.body.access_token); $('password').value = ''; $('login-msg').textContent = ''; $('who').textContent = r.body.user.display_name; show(true); loadPresentation(); load();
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
  $('editor').addEventListener('input', () => { editorDirty = true; });
  $('editor').addEventListener('change', () => { editorDirty = true; });
  $('close-editor').addEventListener('click', closeEditor);
  $('close-detail').addEventListener('click', closeDetail);
  window.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if (!$('detail').hidden) { e.preventDefault(); closeDetail(); }
    else if (!$('editor').hidden) { e.preventDefault(); closeEditor(); }
  });
  if (state.token) { show(true); loadPresentation(); load(); } else show(false);
})();
