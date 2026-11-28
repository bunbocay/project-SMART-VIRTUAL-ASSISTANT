let donateState = {
  tickets: [],
  handovers: [],
  qrMap: {},
  activeTab: "donate",
  trackFilter: "all",
  editingId: null,
};

function showDonateAlert(type, text) {
  const el = document.getElementById("donate-alert");
  el.className = `alert ${type === "success" ? "alert-success" : "alert-error"}`;
  el.textContent = text;
  el.classList.remove("hidden");
  el.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function buildCatalogFields(prefix, initial = null) {
  const { catalog, sizes, colors } = window.APP_CATALOG;
  const main = catalog.find((c) => c.id === (initial?.category_id || 1)) || catalog[0];
  const sub = main.subCategories.find((s) => s.items.includes(initial?.item_name || "")) || main.subCategories[0];

  const html = `
    <div class="form-group">
      <label class="form-label">Hình thức gửi hàng *</label>
      <select class="form-control" id="${prefix}-delivery">
        <option value="post_office" ${initial?.delivery_method === "post_office" ? "selected" : ""}>Gửi qua bưu điện / đơn vị vận chuyển (In mã QR)</option>
        <option value="direct" ${initial?.delivery_method === "direct" ? "selected" : ""}>Gửi trực tiếp tại trụ sở tiếp nhận</option>
      </select>
    </div>
    <div class="form-group">
      <label class="form-label">1. Danh mục món đồ chính *</label>
      <select class="form-control" id="${prefix}-cat" onchange="onDonateCatChange('${prefix}')">
        ${catalog.map((c) => `<option value="${c.id}" ${c.id === main.id ? "selected" : ""}>${c.id}. ${c.name}</option>`).join("")}
      </select>
    </div>
    <div class="form-group">
      <label class="form-label">2. Nhóm món đồ chi tiết *</label>
      <select class="form-control" id="${prefix}-sub" onchange="onDonateSubChange('${prefix}')">
        ${main.subCategories.map((s) => `<option value="${s.id}" ${s.id === sub.id ? "selected" : ""}>${s.name}</option>`).join("")}
      </select>
    </div>
    <div class="form-group autocomplete-wrap">
      <label class="form-label">3. Chọn món đồ cụ thể (gõ để tìm đề xuất) *</label>
      <input class="form-control" id="${prefix}-search" value="${initial?.item_name || ""}" placeholder="Gõ để tìm món chuẩn..." autocomplete="off"
        onfocus="showDonateSuggestions('${prefix}')" oninput="onDonateItemInput('${prefix}')"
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
        <input type="number" min="1" class="form-control" id="${prefix}-qty" value="${initial?.declared_quantity || 1}" required />
      </div>
    </div>
    <div class="form-group">
      <label class="form-label">Màu sắc</label>
      <div id="${prefix}-color-wrap"></div>
    </div>
    <div class="form-group">
      <label class="form-label">Ghi chú tình trạng</label>
      <textarea rows="2" class="form-control" id="${prefix}-cond">${initial?.condition_note || "Còn mới, sạch sẽ"}</textarea>
    </div>
    <div class="form-group">
      <label class="form-label">Hình ảnh món đồ (JPG/PNG, tối đa 5MB)</label>
      <input type="file" accept="image/*" class="form-control" id="${prefix}-img-file" onchange="onDonateImgChange('${prefix}', event)" />
      <input type="hidden" id="${prefix}-img-url" value="${initial?.image_url || ""}" />
    </div>
  `;
  document.getElementById(prefix === "d" ? "donate-form-fields" : "edit-form-fields").innerHTML = html;
  renderDonateSizeColor(prefix, sub, initial?.size, initial?.color);
}

function renderDonateSizeColor(prefix, sub, curSize = null, curColor = null) {
  const { sizes, colors } = window.APP_CATALOG;
  const sw = document.getElementById(`${prefix}-size-wrap`);
  const cw = document.getElementById(`${prefix}-color-wrap`);
  if (sub.sizeType === "none") {
    sw.innerHTML = `<div class="form-control" style="background:#f1f5f9; font-size:12px;">Không áp dụng size</div><input type="hidden" id="${prefix}-size" value="" />`;
  } else {
    sw.innerHTML = `<select class="form-control" id="${prefix}-size">${sizes[sub.sizeType].map((s) => `<option value="${s}" ${s === curSize ? "selected" : ""}>${s}</option>`).join("")}</select>`;
  }
  if (!sub.hasColor) {
    cw.innerHTML = `<div class="form-control" style="background:#f1f5f9; font-size:12px;">Không áp dụng màu sắc</div><input type="hidden" id="${prefix}-color" value="" />`;
  } else {
    cw.innerHTML = `<select class="form-control" id="${prefix}-color">${colors.map((c) => `<option value="${c}" ${c === curColor ? "selected" : ""}>${c}</option>`).join("")}</select>`;
  }
}

function getSelectedSub(prefix) {
  const catId = Number(document.getElementById(`${prefix}-cat`).value);
  const subId = document.getElementById(`${prefix}-sub`).value;
  const main = window.APP_CATALOG.catalog.find((c) => c.id === catId);
  return main.subCategories.find((s) => s.id === subId) || main.subCategories[0];
}

function onDonateCatChange(prefix) {
  const catId = Number(document.getElementById(`${prefix}-cat`).value);
  const main = window.APP_CATALOG.catalog.find((c) => c.id === catId);
  document.getElementById(`${prefix}-sub`).innerHTML = main.subCategories
    .map((s) => `<option value="${s.id}">${s.name}</option>`)
    .join("");
  onDonateSubChange(prefix);
}

function onDonateSubChange(prefix) {
  const sub = getSelectedSub(prefix);
  document.getElementById(`${prefix}-search`).value = "";
  document.getElementById(`${prefix}-item`).value = "";
  renderDonateSizeColor(prefix, sub);
}

function showDonateSuggestions(prefix) {
  onDonateItemInput(prefix);
  document.getElementById(`${prefix}-sugg`).classList.remove("hidden");
}

function onDonateItemInput(prefix) {
  const sub = getSelectedSub(prefix);
  const q = normalizeVN(document.getElementById(`${prefix}-search`).value);
  document.getElementById(`${prefix}-item`).value = "";
  const matches = sub.items.filter((i) => !q || normalizeVN(i).includes(q));
  const box = document.getElementById(`${prefix}-sugg`);
  box.innerHTML = matches.length
    ? matches.map((m) => `<button type="button" class="suggestion-item" onmousedown="pickDonateItem('${prefix}', '${m}')">${m}</button>`).join("")
    : `<div style="padding:8px 12px; font-size:12px; color:#e11d48;">Không có món phù hợp trong nhóm này</div>`;
  box.classList.remove("hidden");
}

function pickDonateItem(prefix, name) {
  document.getElementById(`${prefix}-search`).value = name;
  document.getElementById(`${prefix}-item`).value = name;
  document.getElementById(`${prefix}-sugg`).classList.add("hidden");
}

function onDonateImgChange(prefix, e) {
  const file = e.target.files?.[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    document.getElementById(`${prefix}-img-url`).value = reader.result;
  };
  reader.readAsDataURL(file);
}

function switchDonateTab(tab) {
  donateState.activeTab = tab;
  document.querySelectorAll("[data-tab]").forEach((b) => {
    b.className = "tab-btn";
    if (b.dataset.tab === tab) {
      const colorMap = { donate: "active-emerald", edit: "active-sky", tracking: "active-indigo", rejected: "active-rose", feedback: "active-teal", gratitude: "active-amber" };
      b.classList.add(colorMap[tab]);
    }
  });
  ["donate", "edit", "tracking", "rejected", "feedback", "gratitude"].forEach((t) => {
    document.getElementById(`tab-${t}`).classList.toggle("hidden", t !== tab);
  });
}

function setTrackFilter(f) {
  donateState.trackFilter = f;
  renderDonateLists();
}

function getDonateTrackingInfo(t) {
  const arrived = ["verifying", "partial_rejected", "rejected", "warehoused", "distributed"].includes(t.status);
  if (t.delivery_method === "post_office") {
    return arrived
      ? { key: "post_arrived", label: "Bưu điện: Trụ sở đã tiếp nhận", cls: "badge-warehoused" }
      : { key: "post_not_arrived", label: "Bưu điện: Chưa đến trụ sở quyên góp", cls: "badge-pending" };
  }
  return arrived
    ? { key: "direct_sent", label: "Trực tiếp: Trụ sở đã tiếp nhận", cls: "badge-warehoused" }
    : { key: "direct_not_sent", label: "Trực tiếp: Chưa gửi trực tiếp", cls: "badge-pending" };
}

function renderDonateLists() {
  const tickets = donateState.tickets;
  const editable = tickets.filter((t) => t.status === "editable" && !formatCountdown(t.edit_deadline).expired);
  const rejected = tickets.filter((t) => t.status === "rejected");
  const feedback = tickets.filter((t) => ["partial_rejected", "warehoused", "distributed"].includes(t.status));

  document.getElementById("cnt-all").textContent = tickets.length;
  document.getElementById("cnt-edit").textContent = editable.length;
  document.getElementById("cnt-rejected").textContent = rejected.length;
  document.getElementById("cnt-feedback").textContent = feedback.length;
  document.getElementById("cnt-gratitude").textContent = donateState.handovers.length;

  // Tab 1: All tickets
  document.getElementById("tickets-list").innerHTML = tickets
    .map((t) => {
      const it = t.items[0];
      const rem = formatCountdown(t.edit_deadline);
      const eff = t.status === "editable" && rem.expired ? "locked" : t.status;
      const qr = donateState.qrMap[t.ticket_code];
      return `
        <div class="card" style="display:flex; justify-content:space-between; gap:16px; flex-wrap:wrap;">
          <div style="flex:1;">
            <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
              <strong style="color:#047857; font-family:monospace;">${t.ticket_code}</strong>
              ${badgeHtml(eff)}
              <span class="badge">${t.delivery_method === "post_office" ? "Gửi bưu điện" : "Gửi trực tiếp"}</span>
            </div>
            <p style="font-size:13px; margin:8px 0;">Người gửi: <strong>${t.donor_display_name}</strong> (@${t.donor_username})</p>
            ${it ? `<div style="background:#f8fafc; padding:10px; border-radius:10px; display:flex; gap:10px; align-items:center;">
              ${it.image_url ? `<img src="${it.image_url}" style="width:52px; height:52px; object-fit:cover; border-radius:8px;" />` : ""}
              <div>
                <strong>${it.item_name} × ${it.declared_quantity}</strong>
                <div style="font-size:12px; color:#64748b;">${it.category_name} ${it.size ? "• Size: " + it.size : ""} ${it.color ? "• Màu: " + it.color : ""}</div>
              </div>
            </div>` : ""}
          </div>
          ${qr ? `<div style="text-align:center; background:#f8fafc; padding:10px; border-radius:12px; border:1px solid #e2e8f0;">
            <img src="${qr}" style="width:96px; height:96px;" />
            <div style="margin-top:6px;"><a href="${qr}" download="${t.ticket_code}-QR.png" class="btn btn-outline" style="padding:4px 8px; font-size:11px;">Tải QR (.png)</a></div>
          </div>` : ""}
        </div>`;
    })
    .join("");

  // Tab 2: Editable
  document.getElementById("editable-tickets-list").innerHTML = editable.length
    ? editable
        .map((t) => {
          const rem = formatCountdown(t.edit_deadline);
          return `<button type="button" class="card" style="text-align:left; cursor:pointer; width:100%;" onclick="startEditDonate(${t.id})">
            <div style="display:flex; justify-content:space-between;"><strong style="color:#0284c7;">${t.ticket_code}</strong>${badgeHtml(t.status)}</div>
            <div style="font-size:13px; margin-top:4px;">${t.items[0]?.item_name} × ${t.items[0]?.declared_quantity}</div>
            <div style="font-size:12px; color:#0284c7; font-weight:700; margin-top:4px;">Thời gian còn lại: ${rem.text}</div>
          </button>`;
        })
        .join("")
    : `<div class="card" style="text-align:center; color:#64748b;">Không có phiếu nào đang cho phép sửa.</div>`;

  // Tab 3: Tracking
  const trackList = tickets.filter((t) => donateState.trackFilter === "all" || getDonateTrackingInfo(t).key === donateState.trackFilter);
  document.getElementById("tracking-list").innerHTML = trackList
    .map((t) => {
      const info = getDonateTrackingInfo(t);
      const it = t.items[0];
      return `<div class="card">
        <div style="display:flex; justify-content:space-between; margin-bottom:8px;">
          <strong style="font-family:monospace; color:#047857;">${t.ticket_code}</strong>
          <span class="badge ${info.cls}">${info.label}</span>
        </div>
        ${it ? `<div style="font-size:13px;"><strong>${it.item_name} × ${it.declared_quantity}</strong></div>` : ""}
      </div>`;
    })
    .join("");

  // Tab 4: Rejected
  document.getElementById("rejected-list").innerHTML = rejected.length
    ? rejected
        .map((t) => {
          const it = t.items[0];
          return `<div class="card" style="border-color:#fecdd3;">
            <div style="display:flex; justify-content:space-between; margin-bottom:8px;">
              <strong style="color:#be123c;">${t.ticket_code}</strong>${badgeHtml(t.status)}
            </div>
            <p style="font-size:13px; margin:4px 0;"><strong>${it?.item_name} × ${it?.declared_quantity}</strong></p>
            <div class="alert alert-error" style="margin:8px 0 0;"><strong>Lý do từ chối nhập kho:</strong> ${it?.reject_reason || t.admin_note}</div>
          </div>`;
        })
        .join("")
    : `<div class="card" style="text-align:center; color:#64748b;">Chưa có phiếu nào bị từ chối.</div>`;

  // Tab 5: Feedback (left original vs right admin red/green)
  document.getElementById("feedback-list").innerHTML = feedback.length
    ? feedback
        .map((t) => {
          const it = t.items[0];
          const rows = [
            ["Danh mục", it.category_name, it.verified_category_name || it.category_name],
            ["Tên món đồ", it.item_name, it.verified_item_name || it.item_name],
            ["Số lượng", String(it.declared_quantity), String(it.received_quantity ?? it.declared_quantity)],
            ["Kích cỡ", it.size || "Không áp dụng", (it.verified_size !== undefined ? it.verified_size : it.size) || "Không áp dụng"],
            ["Màu sắc", it.color || "Không áp dụng", (it.verified_color !== undefined ? it.verified_color : it.color) || "Không áp dụng"],
            ["Tình trạng", it.condition_note || "-", it.verified_condition_note || it.condition_note || "-"],
          ];
          return `<div class="card">
            <div style="display:flex; justify-content:space-between; margin-bottom:12px;">
              <strong>${t.ticket_code}</strong>${badgeHtml(t.status)}
            </div>
            <div class="grid-2">
              <div style="background:#f8fafc; padding:12px; border-radius:10px;">
                <strong style="font-size:12px; color:#64748b;">PHIẾU QUYÊN GÓP GỐC</strong>
                ${rows.map(([l, o]) => `<div style="display:flex; justify-content:space-between; font-size:13px; margin-top:6px;"><span style="color:#64748b;">${l}:</span><span>${o}</span></div>`).join("")}
              </div>
              <div style="background:#fff; border:1px solid #e2e8f0; padding:12px; border-radius:10px;">
                <strong style="font-size:12px; color:#64748b;">PHIẾU ADMIN XÁC NHẬN</strong>
                ${rows.map(([l, o, a]) => `<div style="display:flex; justify-content:space-between; font-size:13px; margin-top:6px;"><span style="color:#64748b;">${l}:</span><span class="${a !== o ? "text-red" : "text-green"}">${a}</span></div>`).join("")}
              </div>
            </div>
          </div>`;
        })
        .join("")
    : `<div class="card" style="text-align:center; color:#64748b;">Chưa có phiếu nào được xác nhận nhập kho.</div>`;

  // Tab 6: Tấm lòng vàng
  document.getElementById("gratitude-list").innerHTML = donateState.handovers.length
    ? donateState.handovers
        .map(
          (h) => `<div class="card" style="border-color:#fde68a;">
            <div style="display:flex; justify-content:space-between; margin-bottom:6px;">
              <strong>${h.donation_ticket_code || ""}</strong>${badgeHtml("distributed")}
            </div>
            <p style="margin:4px 0; font-weight:700;">${h.item_name} × ${h.quantity}</p>
            <div class="alert alert-success" style="margin:8px 0 0;">
              Đã trao tay tới người nhận: <strong>${h.recipient_name}</strong> (${h.receive_code}). Cảm ơn tấm lòng vàng của bạn!
            </div>
          </div>`
        )
        .join("")
    : `<div class="card" style="text-align:center; color:#64748b;">Chưa có món đồ nào được trao tay.</div>`;
}

function startEditDonate(id) {
  const t = donateState.tickets.find((x) => x.id === id);
  if (!t) return;
  donateState.editingId = id;
  document.getElementById("edit-ticket-title").textContent = `Chỉnh sửa phiếu ${t.ticket_code}`;
  document.getElementById("edit-donation-form").classList.remove("hidden");
  document.getElementById("edit-placeholder").classList.add("hidden");
  buildCatalogFields("e", { ...t.items[0], delivery_method: t.delivery_method });
}

function cancelEditTicket() {
  donateState.editingId = null;
  document.getElementById("edit-donation-form").classList.add("hidden");
  document.getElementById("edit-placeholder").classList.remove("hidden");
}

async function loadDonateData() {
  const [dRes, hRes] = await Promise.all([fetch("/api/donations"), fetch("/api/handovers")]);
  const dData = await dRes.json();
  const hData = await hRes.json();
  donateState.tickets = dData.tickets || [];
  donateState.handovers = hData.handovers || [];
  for (const t of donateState.tickets) {
    if (t.qr_payload) {
      donateState.qrMap[t.ticket_code] = generateQrDataUrl(t.qr_payload, 160);
    }
  }
  renderDonateLists();
}

async function submitDonateForm(prefix, isEdit) {
  let item = document.getElementById(`${prefix}-item`).value;
  if (!item) {
    const searchVal = normalizeVN(document.getElementById(`${prefix}-search`).value);
    const sub = getSelectedSub(prefix);
    const exact = sub.items.find((i) => normalizeVN(i) === searchVal);
    if (exact) {
      item = exact;
      document.getElementById(`${prefix}-item`).value = exact;
    }
  }
  if (!item) return showDonateAlert("error", "Vui lòng chọn đúng món đồ từ danh sách đề xuất.");
  const payload = {
    ...(isEdit ? { id: donateState.editingId, action: "edit_by_donor" } : {}),
    delivery_method: document.getElementById(`${prefix}-delivery`).value,
    category_id: Number(document.getElementById(`${prefix}-cat`).value),
    sub_category_id: document.getElementById(`${prefix}-sub`).value,
    item_name: item,
    declared_quantity: Number(document.getElementById(`${prefix}-qty`).value),
    size: document.getElementById(`${prefix}-size`).value || null,
    color: document.getElementById(`${prefix}-color`).value || null,
    condition_note: document.getElementById(`${prefix}-cond`).value,
    image_url: document.getElementById(`${prefix}-img-url`).value || undefined,
  };
  const res = await fetch("/api/donations", {
    method: isEdit ? "PATCH" : "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) return showDonateAlert("error", data.error);
  showDonateAlert("success", isEdit ? `Đã cập nhật phiếu ${data.ticket.ticket_code}` : `Đã tạo phiếu ${data.ticket.ticket_code} (cho phép sửa 1 phút)`);
  if (isEdit) cancelEditTicket();
  else buildCatalogFields("d");
  await loadDonateData();
}

window.onAppReady = async function () {
  if (!checkRoleGuard("donor", "donate-guard", "donate-app")) return;
  document.getElementById("donor-subtitle").textContent = `Tài khoản: ${window.APP_USER.display_name} (@${window.APP_USER.username})`;
  buildCatalogFields("d");
  document.getElementById("create-donation-form").addEventListener("submit", (e) => {
    e.preventDefault();
    submitDonateForm("d", false);
  });
  document.getElementById("edit-donation-form").addEventListener("submit", (e) => {
    e.preventDefault();
    submitDonateForm("e", true);
  });
  try {
    await loadDonateData();
  } catch (err) {
    showDonateAlert("error", "Không thể tải dữ liệu phiếu quyên góp: " + err.message);
  }
  setInterval(() => {
    if (donateState.editingId) {
      const t = donateState.tickets.find((x) => x.id === donateState.editingId);
      if (t) {
        const rem = formatCountdown(t.edit_deadline);
        document.getElementById("edit-ticket-countdown").textContent = `Thời gian còn lại: ${rem.text}`;
        if (rem.expired) cancelEditTicket();
      }
    }
    renderDonateLists();
  }, 1000);
};
