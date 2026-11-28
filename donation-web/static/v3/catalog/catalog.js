const modeEl = document.getElementById('g2-mode');
const queryEl = document.getElementById('g2-query');
const statusEl = document.getElementById('g2-lookup-status');
const candidatesEl = document.getElementById('g2-candidates');
const formSection = document.getElementById('g2-form-section');
const bannerEl = document.getElementById('g2-item-banner');
const subtypeEl = document.getElementById('g2-subtype');
const condLabelEl = document.getElementById('g2-condition-label');
const condEl = document.getElementById('g2-condition');
const qtyEl = document.getElementById('g2-quantity');
const expiryWrap = document.getElementById('g2-expiry-wrap');
const expiryEl = document.getElementById('g2-expiry');
const attrsContainer = document.getElementById('g2-attrs-container');
const formEl = document.getElementById('g2-dynamic-form');
const outputEl = document.getElementById('g2-output');

let currentSpec = null;
let debounceTimer = null;
let queryGeneration=0;
let fieldGeneration=0;

function clearChildren(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

async function fetchLookup(q) {
  const res = await fetch(`/api/v3/catalog/lookup?q=${encodeURIComponent(q)}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function fetchFields(itemTypeId, mode) {
  const res = await fetch(`/api/v3/catalog/${encodeURIComponent(itemTypeId)}/fields?mode=${encodeURIComponent(mode)}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

function renderCandidates(data) {
  clearChildren(candidatesEl);
  if (data.status === 'EMPTY') {
    statusEl.textContent = 'Nhập từ khóa để tra cứu danh mục chuẩn V3.';
    return;
  }
  if (data.status === 'UNSUPPORTED') {
    statusEl.textContent = 'Không tìm thấy vật phẩm phù hợp trong danh mục chuẩn V3 (không tự fallback OTHER).';
    return;
  }
  if (data.status === 'EXACT' && data.confirmed_item_type_id) {
    statusEl.textContent = `Khớp chuẩn: ${data.confirmed_item_type_id}.`;
    loadItemFields(data.confirmed_item_type_id);
    return;
  }

  statusEl.textContent =
    data.status === 'AMBIGUOUS'
      ? 'Từ khóa có nhiều lựa chọn gần nhau — vui lòng xác nhận đúng loại vật phẩm:'
      : 'Gợi ý gần nhất — vui lòng bấm "Chọn" để xác nhận canonical ID:';

  for (const cand of data.candidates) {
    const row = document.createElement('div');
    row.className = 'g2-cand';

    const info = document.createElement('div');
    const title = document.createElement('strong');
    title.textContent = cand.label;
    info.appendChild(title);

    const meta = document.createElement('div');
    meta.className = 'g2-cand-meta';
    meta.textContent = `Nhóm: ${cand.category} · Đơn vị: ${cand.unit} · Lý do: ${cand.match_reason}`;
    info.appendChild(meta);

    if (cand.distinction_note) {
      const note = document.createElement('div');
      note.className = 'g2-cand-meta';
      note.textContent = cand.distinction_note;
      info.appendChild(note);
    }

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = 'Chọn';
    btn.addEventListener('click', () => loadItemFields(cand.id));

    row.appendChild(info);
    row.appendChild(btn);
    candidatesEl.appendChild(row);
  }
}

async function loadItemFields(itemTypeId) {
  const mode = modeEl.value;
  const generation=++fieldGeneration;
  currentSpec=null; formSection.hidden=true;
  let spec;
  try { spec=await fetchFields(itemTypeId,mode); }
  catch(e){if(generation===fieldGeneration)statusEl.textContent=`Không tải được thuộc tính: ${e.message}`;return;}
  if(generation!==fieldGeneration || mode!==modeEl.value)return;
  currentSpec=spec;
  formSection.hidden = false;
  bannerEl.textContent = `${currentSpec.item_type_id} — ${currentSpec.name} | Nhóm tự suy: ${currentSpec.category} | Đơn vị: ${currentSpec.unit}`;

  clearChildren(subtypeEl);
  if (!currentSpec.subtype.allow_null) {
    const choose=document.createElement('option');choose.value='';choose.textContent='-- Chọn subtype thực tế --';subtypeEl.appendChild(choose);
  }
  subtypeEl.required=currentSpec.subtype.required;
  if (currentSpec.subtype.allow_null) {
    const anyOpt = document.createElement('option');
    anyOpt.value = '';
    anyOpt.textContent = '(Bất kỳ subtype hợp lệ)';
    subtypeEl.appendChild(anyOpt);
  }
  for (const sub of currentSpec.subtype.options) {
    const opt = document.createElement('option');
    opt.value = sub;
    opt.textContent = sub;
    subtypeEl.appendChild(opt);
  }

  condLabelEl.firstChild.textContent = mode === 'donation' ? 'Tình trạng (condition) ' : 'Tình trạng tối thiểu (min_condition) ';
  clearChildren(condEl);
  const chooseCondition=document.createElement('option');chooseCondition.value='';chooseCondition.textContent='-- Chọn tình trạng --';condEl.appendChild(chooseCondition);condEl.required=true;
  for (const c of currentSpec.condition.options) {
    const opt = document.createElement('option');
    opt.value = c;
    opt.textContent = c;
    condEl.appendChild(opt);
  }

  expiryWrap.hidden = !currentSpec.expiry_date.applicable;
  expiryEl.required = currentSpec.expiry_date.required;
  if (!currentSpec.expiry_date.applicable) expiryEl.value = '';

  clearChildren(attrsContainer);
  for (const f of currentSpec.fields) {
    const label = document.createElement('label');
    label.textContent = `${f.key}${f.required ? ' *' : ''} (${f.kind})`;

    let input;
    if (f.kind === 'enum') {
      input = document.createElement('select');
      {
        const emptyOpt = document.createElement('option');
        emptyOpt.value = '';
        emptyOpt.textContent = f.required ? '-- Chọn giá trị thực tế --' : mode === 'donation' ? '-- Không rõ (null/bỏ qua) --' : '-- Không yêu cầu --';
        input.appendChild(emptyOpt);
      }
      for (const v of f.values) {
        const opt = document.createElement('option');
        opt.value = v;
        opt.textContent = v;
        input.appendChild(opt);
      }
    } else if (f.kind === 'int') {
      input = document.createElement('input');
      input.type = 'number';
      if (f.min !== undefined) input.min = String(f.min);
      if (f.max !== undefined) input.max = String(f.max);
      input.placeholder = mode === 'donation' ? 'Để trống nếu không rõ' : 'Để trống nếu không yêu cầu';
    } else {
      input = document.createElement('input');
      input.type = 'text';
      input.maxLength = 150;
      input.placeholder = mode === 'donation' ? 'Để trống nếu không rõ' : 'Để trống nếu không yêu cầu';
    }
    input.name = f.key;
    input.dataset.kind = f.kind;
    if (f.required) input.required = true;

    label.appendChild(input);
    attrsContainer.appendChild(label);
  }
  outputEl.textContent = '{}';
}

function buildLinePayload() {
  if (!currentSpec) return null;
  const mode = modeEl.value;
  const rawAttrs = {};
  for (const el of attrsContainer.querySelectorAll('[name]')) {
    const val = el.value.trim();
    if (!val) {
      if (mode === 'donation') rawAttrs[el.name] = null;
      continue;
    }
    rawAttrs[el.name] = el.dataset.kind === 'int' ? Number(val) : val;
  }
  if (mode === 'donation') {
    return {
      item_type_id: currentSpec.item_type_id,
      subtype: subtypeEl.value,
      attributes: rawAttrs,
      quantity: Number(qtyEl.value),
      condition: condEl.value,
      expiry_date: expiryEl.value || null,
    };
  }
  return {
    item_type_id: currentSpec.item_type_id,
    subtype: subtypeEl.value || null,
    requirements: rawAttrs,
    quantity: Number(qtyEl.value),
    min_condition: condEl.value,
  };
}

queryEl.addEventListener('input', () => {
  clearTimeout(debounceTimer);
  const generation=++queryGeneration; ++fieldGeneration;currentSpec=null;formSection.hidden=true;
  clearChildren(candidatesEl);
  debounceTimer = setTimeout(async () => {
    try {
      const data = await fetchLookup(queryEl.value);
      if(generation===queryGeneration)renderCandidates(data);
    } catch (err) {
      if(generation===queryGeneration)statusEl.textContent = `Lỗi tra cứu: ${err.message}`;
    }
  }, 180);
});

modeEl.addEventListener('change', () => {
  if (currentSpec) loadItemFields(currentSpec.item_type_id);
});

formEl.addEventListener('submit', (e) => {
  e.preventDefault();
  const payload = buildLinePayload();
  if (modeEl.value === 'donation' && currentSpec && currentSpec.fields.some(f => f.submit_requires === 'YES' && payload?.attributes?.[f.key] !== 'YES')) {
    outputEl.textContent = 'Chưa đủ xác nhận an toàn để gửi phiếu; cần kiểm tra vật phẩm thực tế.'; return;
  }
  outputEl.textContent = JSON.stringify(payload, null, 2);
});
