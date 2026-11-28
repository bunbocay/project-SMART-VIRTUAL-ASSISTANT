let recState = {
  warehouse: [],
  tickets: [],
  handovers: [],
  qrMap: {},
  activeTab: "create",
  editingId: null,
  supplementId: null,
};

const CIRCUMSTANCE_LIST = [
  ["serious_illness", "Bệnh hiểm nghèo"],
  ["natural_disaster", "Thiên tai, hỏa hoạn"],
  ["orphan_disabled", "Trẻ mồ côi, khuyết tật"],
  ["lonely_elderly", "Người già neo đơn"],
  ["poor_student", "Học sinh nghèo hiếu học"],
  ["poor_household", "Hộ nghèo, cận nghèo"],
  ["other", "Khác"],
];

function showRecAlert(type, text) {
  const el = document.getElementById("recipient-alert");
  el.className = `alert ${type === "success" ? "alert-success" : "alert-error"}`;
  el.textContent = text;
  el.classList.remove("hidden");
  el.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function resolveWhCatalog(w) {
  const main = window.APP_CATALOG.catalog.find((c) => c.id === w.category_id) || window.APP_CATALOG.catalog[0];
  const sub =
    main.subCategories.find((s) => s.items.includes(w.item_name)) ||
    main.subCategories.find((s) => w.category_name.includes(s.name)) ||
    main.subCategories[0];
  return { ...w, subCategoryId: sub.id, subCategoryName: sub.name };
}

function buildReceiveFields(prefix, initial = null) {
  const targetId =
    prefix === "rc" ? "receive-create-fields" : prefix === "re" ? "receive-edit-fields" : "receive-supp-fields";
  const groups = initial?.circumstance_groups || ["poor_household"];
  const imgs = initial?.situation_images || [];
  const mainIds = new Set(recState.warehouse.map((w) => w.category_id));
  const availMain = window.APP_CATALOG.catalog.filter((c) => mainIds.has(c.id));
  const curCatId = initial?.category_id || availMain[0]?.id || 1;

  document.getElementById(targetId).innerHTML = `
    <div style="margin-bottom:14px;">
      <strong style="font-size:13px;">1. Hoàn cảnh, Ảnh &amp; Video</strong>
      <div style="display:flex; flex-wrap:wrap; gap:6px; margin:8px 0;">
        ${CIRCUMSTANCE_LIST.map(
          ([id, lbl]) => `<button type="button" class="btn btn-outline ${groups.includes(id) ? "active-emerald" : ""}" style="padding:4px 10px; font-size:11px; ${groups.includes(id) ? "background:#ecfdf5; border-color:#059669; color:#047857;" : ""}" onclick="toggleRecCirc(this, '${prefix}', '${id}')">${lbl}</button>`
        ).join("")}
      </div>
      <input type="hidden" id="${prefix}-groups" value='${JSON.stringify(groups)}' />
      <div class="form-group">
        <label class="form-label">Mô tả hoàn cảnh (tối thiểu 200 ký tự) *</label>
        <textarea rows="4" class="form-control" id="${prefix}-desc" required oninput="updateDescCount('${prefix}')">${initial?.circumstance_description || ""}</textarea>
        <div id="${prefix}-desc-cnt" style="font-size:11px; color:#64748b; text-align:right;">0 / 200 ký tự</div>
      </div>
      <div class="form-group">
        <label class="form-label">Hình ảnh hoàn cảnh (tối đa 10 ảnh)</label>
        <input type="file" accept="image/*" multiple class="form-control" onchange="onRecImgsChange('${prefix}', event)" />
        <input type="hidden" id="${prefix}-imgs" value='${JSON.stringify(imgs)}' />
        <div id="${prefix}-imgs-preview" style="display:flex; flex-wrap:wrap; gap:6px; margin-top:6px;"></div>
      </div>
      <div class="form-group">
        <label class="form-label">Video giới thiệu (Liên kết)</label>
        <input class="form-control" id="${prefix}-video" value="${initial?.intro_video_url || ""}" placeholder="https://..." />
      </div>
    </div>

    <div>
      <strong style="font-size:13px;">2. Chọn món đồ cần nhận từ Kho</strong>
      <div class="form-group" style="margin-top:8px;">
        <label class="form-label">1. Danh mục món đồ chính *</label>
        <select class="form-control" id="${prefix}-cat" onchange="onRecCatChange('${prefix}')">
          ${availMain.map((c) => `<option value="${c.id}" ${c.id === curCatId ? "selected" : ""}>${c.id}. ${c.name}</option>`).join("")}
        </select>
      </div>
      <div class="form-group">
        <label class="form-label">2. Nhóm món đồ chi tiết *</label>
        <select class="form-control" id="${prefix}-sub" onchange="onRecSubChange('${prefix}')"></select>
      </div>
      <div class="form-group autocomplete-wrap">
        <label class="form-label">3. Chọn món đồ cụ thể *</label>
        <input class="form-control" id="${prefix}-search" value="${initial?.item_name || ""}" autocomplete="off"
          onfocus="onRecItemInput('${prefix}')" oninput="onRecItemInput('${prefix}')"
          onblur="setTimeout(() => document.getElementById('${prefix}-sugg')?.classList.add('hidden'), 150)" />
        <input type="hidden" id="${prefix}-item" value="${initial?.item_name || ""}" />
        <div id="${prefix}-sugg" class="suggestions-box hidden"></div>
      </div>
      <div class="grid-2">
        <div class="form-group">
          <label class="form-label">Kích cỡ (Size)</label>
          <div id="${prefix}-size-wrap"></div>
        </div>
        <div class="form-group">
          <label class="form-label">Số lượng *</label>
          <input type="number" min="1" class="form-control" id="${prefix}-qty" value="${initial?.quantity || 1}" required />
        </div>
      </div>
      <div class="form-group">
        <label class="form-label">Màu sắc</label>
        <div id="${prefix}-color-wrap"></div>
      </div>
      <div class="form-group">
        <label class="form-label">Ghi chú thêm</label>
        <input class="form-control" id="${prefix}-note" value="${initial?.note || ""}" />
      </div>
    </div>
  `;
  updateDescCount(prefix);
  renderRecImgsPreview(prefix);
  populateRecSub(prefix, initial?.sub_category_id);
  if (initial?.item_name) {
    pickRecItem(prefix, initial.item_name, initial.size, initial.color);
  }
}

function updateDescCount(prefix) {
  const len = (document.getElementById(`${prefix}-desc`).value || "").trim().length;
  document.getElementById(`${prefix}-desc-cnt`).textContent = `${len} / 200 ký tự`;
}

function toggleRecCirc(btn, prefix, id) {
  const input = document.getElementById(`${prefix}-groups`);
  let arr = JSON.parse(input.value || "[]");
  arr = arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id];
  input.value = JSON.stringify(arr);
  const active = arr.includes(id);
  btn.style.background = active ? "#ecfdf5" : "#fff";
  btn.style.borderColor = active ? "#059669" : "#cbd5e1";
  btn.style.color = active ? "#047857" : "#334155";
}

function onRecImgsChange(prefix, e) {
  const files = Array.from(e.target.files || []);
  const input = document.getElementById(`${prefix}-imgs`);
  let arr = JSON.parse(input.value || "[]");
  files.slice(0, 10 - arr.length).forEach((f) => {
    const r = new FileReader();
    r.onload = () => {
      arr = JSON.parse(input.value || "[]");
      if (arr.length < 10) {
        arr.push(r.result);
        input.value = JSON.stringify(arr);
        renderRecImgsPreview(prefix);
      }
    };
    r.readAsDataURL(f);
  });
}

function renderRecImgsPreview(prefix) {
  const arr = JSON.parse(document.getElementById(`${prefix}-imgs`).value || "[]");
  document.getElementById(`${prefix}-imgs-preview`).innerHTML = arr
    .map((src) => `<img src="${src}" style="width:48px; height:48px; object-fit:cover; border-radius:6px; border:1px solid #cbd5e1;" />`)
    .join("");
}

function populateRecSub(prefix, initSubId = null) {
  const catId = Number(document.getElementById(`${prefix}-cat`).value);
  const subs = new Map();
  recState.warehouse.forEach((w) => {
    if (w.category_id === catId) subs.set(w.subCategoryId, w.subCategoryName);
  });
  const sel = document.getElementById(`${prefix}-sub`);
  sel.innerHTML = Array.from(subs.entries())
    .map(([id, name]) => `<option value="${id}" ${id === initSubId ? "selected" : ""}>${name}</option>`)
    .join("");
  if (!initSubId) {
    document.getElementById(`${prefix}-search`).value = "";
    document.getElementById(`${prefix}-item`).value = "";
    renderRecSizeColor(prefix);
  }
}

function onRecCatChange(prefix) { populateRecSub(prefix); }
function onRecSubChange(prefix) {
  document.getElementById(`${prefix}-search`).value = "";
  document.getElementById(`${prefix}-item`).value = "";
  renderRecSizeColor(prefix);
}

function onRecItemInput(prefix) {
  const catId = Number(document.getElementById(`${prefix}-cat`).value);
  const subId = document.getElementById(`${prefix}-sub`).value;
  const q = normalizeVN(document.getElementById(`${prefix}-search`).value);
  const names = Array.from(new Set(recState.warehouse.filter((w) => w.category_id === catId && w.subCategoryId === subId).map((w) => w.item_name)));
  const matches = names.filter((n) => !q || normalizeVN(n).includes(q));
  const box = document.getElementById(`${prefix}-sugg`);
  box.innerHTML = matches.length
    ? matches.map((m) => `<button type="button" class="suggestion-item" onmousedown="pickRecItem('${prefix}', '${m}')">${m}</button>`).join("")
    : `<div style="padding:8px 12px; font-size:12px; color:#e11d48;">Không có món phù hợp trong kho</div>`;
  box.classList.remove("hidden");
}

function pickRecItem(prefix, name, initSize = null, initColor = null) {
  document.getElementById(`${prefix}-search`).value = name;
  document.getElementById(`${prefix}-item`).value = name;
  document.getElementById(`${prefix}-sugg`).classList.add("hidden");
  renderRecSizeColor(prefix, initSize, initColor);
}

function renderRecSizeColor(prefix, initSize = null, initColor = null) {
  const catId = Number(document.getElementById(`${prefix}-cat`).value);
  const subId = document.getElementById(`${prefix}-sub`).value;
  const itemName = document.getElementById(`${prefix}-item`).value;
  const matching = recState.warehouse.filter((w) => w.category_id === catId && w.subCategoryId === subId && w.item_name === itemName);
  const sizes = Array.from(new Set(matching.map((w) => w.size).filter(Boolean)));
  const sw = document.getElementById(`${prefix}-size-wrap`);
  if (sizes.length === 0) {
    sw.innerHTML = `<div class="form-control" style="background:#f1f5f9; font-size:12px;">Không áp dụng size</div><input type="hidden" id="${prefix}-size" value="" />`;
  } else {
    const curSize = initSize || sizes[0];
    sw.innerHTML = `<select class="form-control" id="${prefix}-size" onchange="renderRecColorOnly('${prefix}')">${sizes.map((s) => `<option value="${s}" ${s === curSize ? "selected" : ""}>${s}</option>`).join("")}</select>`;
  }
  renderRecColorOnly(prefix, initColor);
}

function renderRecColorOnly(prefix, initColor = null) {
  const catId = Number(document.getElementById(`${prefix}-cat`).value);
  const subId = document.getElementById(`${prefix}-sub`).value;
  const itemName = document.getElementById(`${prefix}-item`).value;
  const curSize = document.getElementById(`${prefix}-size`)?.value || "";
  const matching = recState.warehouse.filter((w) => w.category_id === catId && w.subCategoryId === subId && w.item_name === itemName && (!curSize || w.size === curSize));
  const colors = Array.from(new Set(matching.map((w) => w.color).filter(Boolean)));
  const cw = document.getElementById(`${prefix}-color-wrap`);
  if (colors.length === 0) {
    cw.innerHTML = `<div class="form-control" style="background:#f1f5f9; font-size:12px;">Không áp dụng màu sắc</div><input type="hidden" id="${prefix}-color" value="" />`;
  } else {
    cw.innerHTML = `<select class="form-control" id="${prefix}-color">${colors.map((c) => `<option value="${c}" ${c === initColor ? "selected" : ""}>${c}</option>`).join("")}</select>`;
  }
}

function switchReceiveTab(tab) {
  recState.activeTab = tab;
  document.querySelectorAll("[data-tab]").forEach((b) => {
    b.className = "tab-btn";
    if (b.dataset.tab === tab) {
      const m = { create: "active-indigo", edit: "active-sky", status: "active-emerald", rejected: "active-rose", accepted: "active-teal", gratitude: "active-amber" };
      b.classList.add(m[tab]);
    }
  });
  ["create", "edit", "status", "rejected", "accepted", "gratitude"].forEach((t) => {
    document.getElementById(`rtab-${t}`).classList.toggle("hidden", t !== tab);
  });
}

function renderRecipientLists() {
  const tickets = recState.tickets;
  const editable = tickets.filter((t) => t.status === "editable" && !formatCountdown(t.edit_deadline).expired);
  const statusList = tickets.filter((t) => {
    const eff = t.status === "editable" && formatCountdown(t.edit_deadline).expired ? "pending" : t.status;
    return eff === "pending" || eff === "needs_more_info";
  });
  const rejected = tickets.filter((t) => t.status === "rejected");
  const accepted = tickets.filter((t) => t.status === "approved");

  document.getElementById("r-cnt-edit").textContent = editable.length;
  document.getElementById("r-cnt-status").textContent = statusList.length;
  document.getElementById("r-cnt-rejected").textContent = rejected.length;
  document.getElementById("r-cnt-accepted").textContent = accepted.length;
  document.getElementById("r-cnt-gratitude").textContent = recState.handovers.length;
  document.getElementById("r-wh-count").textContent = recState.warehouse.length;

  // Warehouse right column
  document.getElementById("recipient-warehouse-list").innerHTML = recState.warehouse
    .map(
      (w) => `<div class="card">
        <div style="display:flex; justify-content:space-between;">
          <div><strong>${w.item_name}</strong><div style="font-size:12px; color:#64748b;">${w.category_name}</div></div>
          ${badgeHtml(w.status)}
        </div>
        <div style="font-size:12px; margin:6px 0;">
          ${w.size ? `Size: <strong>${w.size}</strong> ` : ""}${w.color ? `• Màu: <strong>${w.color}</strong>` : ""}
        </div>
        <button type="button" class="btn btn-outline" style="width:100%; font-size:12px; border-color:#c7d2fe; color:#4338ca; background:#eef2ff;"
          onclick='quickPickWarehouse(${JSON.stringify(w).replace(/'/g, "&#39;")})'>Chọn nhận món này</button>
      </div>`
    )
    .join("");

  // Tab 2: Editable
  document.getElementById("r-editable-list").innerHTML = editable.length
    ? editable
        .map(
          (t) => `<button type="button" class="card" style="text-align:left; cursor:pointer; width:100%;" onclick="startRecEdit(${t.id})">
            <div style="display:flex; justify-content:space-between;"><strong style="color:#0284c7;">${t.receive_code}</strong>${badgeHtml(t.status)}</div>
            <div style="font-size:13px; margin-top:4px;">${t.item_name} × ${t.quantity}</div>
            <div style="font-size:12px; color:#0284c7; font-weight:700; margin-top:4px;">Thời gian còn lại: ${formatCountdown(t.edit_deadline).text}</div>
          </button>`
        )
        .join("")
    : `<div class="card" style="text-align:center; color:#64748b;">Không có phiếu nào đang cho phép sửa.</div>`;

  // Tab 3: Status (pending & needs_more_info)
  document.getElementById("r-status-list").innerHTML = statusList.length
    ? statusList
        .map((rt) => {
          const eff = rt.status === "editable" && formatCountdown(rt.edit_deadline).expired ? "pending" : rt.status;
          const isSupp = eff === "needs_more_info";
          return `<div class="card" style="${isSupp ? "border-color:#fdba74; cursor:pointer;" : ""}" ${isSupp ? `onclick="startRecSupplement(${rt.id})"` : ""}>
            <div style="display:flex; justify-content:space-between; margin-bottom:6px;">
              <strong style="color:#4338ca;">${rt.receive_code}</strong>${badgeHtml(eff)}
            </div>
            <p style="margin:4px 0; font-weight:700;">${rt.item_name} × ${rt.quantity}</p>
            <div class="alert ${isSupp ? "alert-warn" : "alert-success"}" style="margin:8px 0 0;">
              ${isSupp ? `<div>Admin yêu cầu bổ sung thông tin.</div><div><strong>Lý do yêu cầu bổ sung:</strong> ${rt.admin_note || ""}</div>` : "Đang chờ Admin xem xét và tiếp nhận phiếu."}
            </div>
            ${isSupp ? `<button type="button" class="btn" style="width:100%; margin-top:8px; background:#ea580c; color:#fff;">Bổ sung thông tin phiếu</button>` : ""}
          </div>`;
        })
        .join("")
    : `<div class="card" style="text-align:center; color:#64748b;">Không có phiếu nào đang Chờ duyệt hoặc Yêu cầu bổ sung.</div>`;

  // Tab 4: Rejected
  document.getElementById("r-rejected-list").innerHTML = rejected.length
    ? rejected
        .map(
          (rt) => `<div class="card" style="border-color:#fecdd3;">
            <div style="display:flex; justify-content:space-between; margin-bottom:6px;">
              <strong style="color:#be123c;">${rt.receive_code}</strong>${badgeHtml(rt.status)}
            </div>
            <p style="margin:4px 0; font-weight:700;">${rt.item_name} × ${rt.quantity}</p>
            <div class="alert alert-error" style="margin:8px 0 0;"><strong>Lý do từ chối phiếu:</strong> ${rt.reject_reason || ""}</div>
          </div>`
        )
        .join("")
    : `<div class="card" style="text-align:center; color:#64748b;">Chưa có phiếu nào bị từ chối.</div>`;

  // Tab 5: Accepted (QR Code)
  document.getElementById("r-accepted-list").innerHTML = accepted.length
    ? accepted
        .map((rt) => {
          const qr = recState.qrMap[rt.receive_code];
          return `<div class="card" style="display:flex; justify-content:space-between; gap:14px; border-color:#a7f3d0;">
            <div>
              <div style="display:flex; gap:8px; align-items:center;"><strong style="color:#047857;">${rt.receive_code}</strong>${badgeHtml(rt.status)}</div>
              <p style="margin:8px 0 4px; font-weight:700;">${rt.item_name} × ${rt.quantity}</p>
              <div style="font-size:12px; color:#64748b;">${rt.category_name} › ${rt.sub_category_name} ${rt.size ? "• Size: " + rt.size : ""} ${rt.color ? "• Màu: " + rt.color : ""}</div>
            </div>
            ${qr ? `<div style="text-align:center; background:#f8fafc; padding:10px; border-radius:10px; border:1px solid #e2e8f0;">
              <img src="${qr}" style="width:96px; height:96px;" />
              <div style="margin-top:6px;"><a href="${qr}" download="${rt.receive_code}-QR.png" class="btn btn-outline" style="padding:4px 8px; font-size:11px;">Tải QR (.png)</a></div>
            </div>` : ""}
          </div>`;
        })
        .join("")
    : `<div class="card" style="text-align:center; color:#64748b;">Chưa có phiếu nào ở trạng thái Đã tiếp nhận.</div>`;

  // Tab 6: Tấm lòng vàng
  document.getElementById("r-gratitude-list").innerHTML = recState.handovers.length
    ? recState.handovers
        .map(
          (h) => `<div class="card" style="border-color:#fde68a;">
            <div style="display:flex; justify-content:space-between; margin-bottom:6px;">
              <strong>${h.receive_code}</strong>${badgeHtml("distributed")}
            </div>
            <p style="margin:4px 0; font-weight:700;">${h.item_name} × ${h.quantity}</p>
            <div class="alert alert-warn" style="margin:8px 0 0;">
              <strong>Nhận từ người quyên góp:</strong> ${h.donor_display_name} (@${h.donor_username})
              ${h.donation_ticket_code ? `<div style="font-size:11px;">Mã phiếu quyên góp: ${h.donation_ticket_code}</div>` : ""}
            </div>
          </div>`
        )
        .join("")
    : `<div class="card" style="text-align:center; color:#64748b;">Chưa có món đồ nào được trao tay.</div>`;
}

function quickPickWarehouse(w) {
  document.getElementById("rc-cat").value = w.category_id;
  populateRecSub("rc", w.subCategoryId);
  pickRecItem("rc", w.item_name, w.size, w.color);
}

function startRecEdit(id) {
  const t = recState.tickets.find((x) => x.id === id);
  if (!t) return;
  recState.editingId = id;
  document.getElementById("r-edit-title").textContent = `Chỉnh sửa phiếu ${t.receive_code}`;
  document.getElementById("edit-receive-form").classList.remove("hidden");
  document.getElementById("r-edit-placeholder").classList.add("hidden");
  buildReceiveFields("re", t);
}

function cancelReceiveEdit() {
  recState.editingId = null;
  document.getElementById("edit-receive-form").classList.add("hidden");
  document.getElementById("r-edit-placeholder").classList.remove("hidden");
}

function startRecSupplement(id) {
  const t = recState.tickets.find((x) => x.id === id);
  if (!t) return;
  recState.supplementId = id;
  document.getElementById("r-supp-title").textContent = `Bổ sung thông tin phiếu ${t.receive_code}`;
  document.getElementById("supplement-receive-form").classList.remove("hidden");
  buildReceiveFields("rs", t);
}

function cancelSupplement() {
  recState.supplementId = null;
  document.getElementById("supplement-receive-form").classList.add("hidden");
}

async function loadRecipientData() {
  const [wRes, rtRes, hRes] = await Promise.all([
    fetch("/api/warehouse/available"),
    fetch("/api/receive-tickets"),
    fetch("/api/handovers"),
  ]);
  const wData = await wRes.json();
  const rtData = await rtRes.json();
  const hData = await hRes.json();
  recState.warehouse = (wData.items || []).map(resolveWhCatalog);
  recState.tickets = rtData.receiveTickets || [];
  recState.handovers = hData.handovers || [];
  for (const rt of recState.tickets) {
    if (rt.status === "approved") {
      recState.qrMap[rt.receive_code] = generateQrDataUrl(
        JSON.stringify({ receiveTicket: rt.receive_code }),
        160
      );
    }
  }
  renderRecipientLists();
}

async function submitReceiveForm(prefix, mode) {
  let item = document.getElementById(`${prefix}-item`).value;
  const catId = Number(document.getElementById(`${prefix}-cat`).value);
  const subSel = document.getElementById(`${prefix}-sub`);
  if (!item) {
    const searchVal = normalizeVN(document.getElementById(`${prefix}-search`).value);
    const match = recState.warehouse.find(
      (w) => w.category_id === catId && w.subCategoryId === subSel.value && normalizeVN(w.item_name) === searchVal
    );
    if (match) {
      item = match.item_name;
      pickRecItem(prefix, match.item_name);
    }
  }
  if (!item) return showRecAlert("error", "Vui lòng chọn món đồ từ danh sách kho.");
  const desc = document.getElementById(`${prefix}-desc`).value || "";
  if (desc.trim().length < 200) {
    return showRecAlert("error", `Mô tả hoàn cảnh cần tối thiểu 200 ký tự (hiện tại: ${desc.trim().length} ký tự).`);
  }
  const catObj = window.APP_CATALOG.catalog.find((c) => c.id === catId);
  const payload = {
    ...(mode === "edit" ? { id: recState.editingId, action: "edit_by_recipient" } : {}),
    ...(mode === "supplement" ? { id: recState.supplementId, action: "supplement_by_recipient" } : {}),
    category_id: catId,
    category_name: catObj?.name || "",
    sub_category_id: subSel.value,
    sub_category_name: subSel.options[subSel.selectedIndex]?.text || "",
    item_name: item,
    size: document.getElementById(`${prefix}-size`)?.value || null,
    color: document.getElementById(`${prefix}-color`)?.value || null,
    quantity: Number(document.getElementById(`${prefix}-qty`).value),
    note: document.getElementById(`${prefix}-note`).value,
    circumstance_groups: JSON.parse(document.getElementById(`${prefix}-groups`).value || "[]"),
    circumstance_description: desc,
    situation_images: JSON.parse(document.getElementById(`${prefix}-imgs`).value || "[]"),
    intro_video_url: document.getElementById(`${prefix}-video`).value || null,
  };
  const res = await fetch("/api/receive-tickets", {
    method: mode === "create" ? "POST" : "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) return showRecAlert("error", data.error);
  showRecAlert("success", `Đã xử lý thành công phiếu ${data.receiveTicket.receive_code}`);
  if (mode === "edit") cancelReceiveEdit();
  if (mode === "supplement") cancelSupplement();
  await loadRecipientData();
  if (mode === "create") buildReceiveFields("rc");
}

window.onAppReady = async function () {
  if (!checkRoleGuard("recipient", "recipient-guard", "recipient-app")) return;
  document.getElementById("recipient-subtitle").textContent = `Tài khoản: ${window.APP_USER.display_name} (@${window.APP_USER.username})`;
  document.getElementById("create-receive-form").addEventListener("submit", (e) => {
    e.preventDefault();
    submitReceiveForm("rc", "create");
  });
  document.getElementById("edit-receive-form").addEventListener("submit", (e) => {
    e.preventDefault();
    submitReceiveForm("re", "edit");
  });
  document.getElementById("supplement-receive-form").addEventListener("submit", (e) => {
    e.preventDefault();
    submitReceiveForm("rs", "supplement");
  });
  try {
    await loadRecipientData();
    buildReceiveFields("rc");
  } catch (err) {
    showRecAlert("error", "Không thể tải dữ liệu phiếu nhận: " + err.message);
  }
  setInterval(() => {
    if (recState.editingId) {
      const t = recState.tickets.find((x) => x.id === recState.editingId);
      if (t) {
        const rem = formatCountdown(t.edit_deadline);
        document.getElementById("r-edit-countdown").textContent = `Thời gian còn lại: ${rem.text}`;
        if (rem.expired) cancelReceiveEdit();
      }
    }
    renderRecipientLists();
  }, 1000);
};
