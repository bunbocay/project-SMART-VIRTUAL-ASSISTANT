let adminState = {
  tickets: [],
  warehouse: [],
  receiveTickets: [],
  activeTab: "donations",
  activeDonationId: null,
  selectedRecId: null,
  recFilter: "all",
  whFilter: "all",
  pendingRecAction: null,
};

function showAdminAlert(type, text) {
  const el = document.getElementById("admin-alert");
  el.className = `alert ${type === "success" ? "alert-success" : "alert-error"}`;
  el.textContent = text;
  el.classList.remove("hidden");
}

function switchAdminTab(tab) {
  adminState.activeTab = tab;
  document.querySelectorAll("[data-tab]").forEach((b) => {
    b.className = "tab-btn";
    if (b.dataset.tab === tab) {
      const m = { donations: "active-emerald", recipients: "active-amber", warehouse: "active-indigo" };
      b.classList.add(m[tab]);
    }
  });
  ["donations", "recipients", "warehouse"].forEach((t) => {
    document.getElementById(`atab-${t}`).classList.toggle("hidden", t !== tab);
  });
}

function setAdminRecFilter(f) { adminState.recFilter = f; renderAdmin(); }
function setAdminWhFilter(f) { adminState.whFilter = f; renderAdmin(); }

async function loadAdminAll() {
  const [dRes, rtRes] = await Promise.all([fetch("/api/donations"), fetch("/api/receive-tickets")]);
  const dData = await dRes.json();
  const rtData = await rtRes.json();
  adminState.tickets = dData.tickets || [];
  adminState.warehouse = dData.warehouse || [];
  adminState.receiveTickets = rtData.receiveTickets || [];
  renderAdmin();
}

function renderAdmin() {
  const scanned = adminState.tickets.filter((t) => ["verifying", "warehoused", "rejected"].includes(t.status));
  const nonEditableRec = adminState.receiveTickets.filter((rt) => rt.status !== "editable");
  const recList = adminState.recFilter === "all" ? nonEditableRec : nonEditableRec.filter((r) => r.status === adminState.recFilter);
  const whList = adminState.whFilter === "all" ? adminState.warehouse : adminState.warehouse.filter((w) => w.status === adminState.whFilter);

  document.getElementById("a-scanned-cnt").textContent = scanned.length;
  document.getElementById("a-cnt-rec").textContent = nonEditableRec.length;
  document.getElementById("a-rec-cnt").textContent = recList.length;
  document.getElementById("a-cnt-wh").textContent = adminState.warehouse.length;
  document.getElementById("a-wh-cnt").textContent = whList.length;

  // Tab 1: Scanned donation tickets
  document.getElementById("a-scanned-list").innerHTML = scanned.length
    ? scanned
        .map(
          (t) => `<button type="button" class="card" style="text-align:left; cursor:pointer; width:100%; ${adminState.activeDonationId === t.id ? "border-color:#059669; background:#ecfdf5;" : ""}" onclick="selectAdminDonation(${t.id})">
            <div style="display:flex; justify-content:space-between;"><strong style="color:#047857;">${t.ticket_code}</strong>${badgeHtml(t.status)}</div>
            <div style="font-size:12px; margin-top:4px;">${t.delivery_method === "post_office" ? "Bưu điện: Trụ sở đã tiếp nhận" : "Trực tiếp: Trụ sở đã tiếp nhận"}</div>
            <div style="font-size:12px; color:#64748b;">${t.items[0]?.item_name} • ${t.donor_display_name}</div>
          </button>`
        )
        .join("")
    : `<div class="card" style="text-align:center; color:#64748b;">Chưa có phiếu nào được quét QR.</div>`;

  renderAdminDonationDetail();

  // Tab 2: Receive tickets list + read-only detail
  document.getElementById("a-rec-list").innerHTML = recList.length
    ? recList
        .map(
          (rt) => `<button type="button" class="card" style="text-align:left; cursor:pointer; width:100%; ${adminState.selectedRecId === rt.id ? "border-color:#d97706; background:#fffbeb;" : ""}" onclick="selectAdminRec(${rt.id})">
            <div style="display:flex; justify-content:space-between;"><strong style="color:#4338ca;">${rt.receive_code}</strong>${badgeHtml(rt.status)}</div>
            <div style="font-size:13px; font-weight:600; margin-top:4px;">${rt.item_name} × ${rt.quantity}</div>
            <div style="font-size:12px; color:#64748b;">Người nhận: ${rt.recipient_name}</div>
          </button>`
        )
        .join("")
    : `<div class="card" style="text-align:center; color:#64748b;">Chưa có phiếu nhận nào sẵn sàng xét duyệt.</div>`;

  renderAdminRecDetail();

  // Tab 3: Warehouse table
  document.getElementById("a-wh-tbody").innerHTML = whList
    .map(
      (w) => `<tr>
        <td style="font-family:monospace; color:#64748b;">#${w.id}</td>
        <td><strong>${w.item_name}</strong></td>
        <td>${w.category_name}</td>
        <td><strong>${w.quantity}</strong></td>
        <td>${w.size || "Không áp dụng"}</td>
        <td>${w.color || "Không áp dụng"}</td>
        <td>${w.material || "-"}</td>
        <td>${w.condition_note || "-"}</td>
        <td>${badgeHtml(w.status)}</td>
      </tr>`
    )
    .join("");
}

function selectAdminDonation(id) {
  adminState.activeDonationId = id;
  renderAdmin();
}

function renderAdminDonationDetail() {
  const wrap = document.getElementById("a-donation-detail");
  const t = adminState.tickets.find((x) => x.id === adminState.activeDonationId);
  if (!t) {
    wrap.innerHTML = `<div class="card" style="text-align:center; color:#64748b;">Vui lòng tải ảnh mã QR phiếu quyên góp ở cột bên trái để xem và xác minh phiếu.</div>`;
    return;
  }
  const it = t.items[0];
  if (["warehoused", "distributed", "rejected"].includes(t.status)) {
    wrap.innerHTML = `<div class="card">
      <div style="display:flex; justify-content:space-between; border-bottom:1px solid #e2e8f0; padding-bottom:10px; margin-bottom:14px;">
        <div><h3 style="margin:0;">Phiếu ${t.ticket_code}</h3><div style="font-size:12px; color:#64748b;">${t.donor_display_name} (@${t.donor_username})</div></div>
        ${badgeHtml(t.status)}
      </div>
      <div class="alert alert-success">Phiếu này đã nhập kho (hoặc đã xử lý xong), không cần xác minh nữa.</div>
      <div style="background:#f8fafc; padding:12px; border-radius:10px; font-size:13px;">
        <strong>${it?.verified_item_name || it?.item_name} × ${it?.received_quantity ?? it?.declared_quantity}</strong>
        <div style="color:#64748b; margin-top:4px;">${it?.verified_category_name || it?.category_name}</div>
      </div>
    </div>`;
    return;
  }

  const { catalog, sizes, colors } = window.APP_CATALOG;
  const main = catalog.find((c) => c.id === it.category_id) || catalog[0];
  const sub = main.subCategories.find((s) => s.items.includes(it.item_name)) || main.subCategories[0];

  wrap.innerHTML = `<form id="admin-verify-form" class="card" onsubmit="submitAdminVerify(event)">
    <div style="display:flex; justify-content:space-between; border-bottom:1px solid #e2e8f0; padding-bottom:10px; margin-bottom:14px;">
      <div><h3 style="margin:0;">Xác minh phiếu ${t.ticket_code}</h3><div style="font-size:12px; color:#64748b;">${t.donor_display_name} (@${t.donor_username})</div></div>
      ${badgeHtml(t.status)}
    </div>
    <div class="form-group">
      <label class="form-label">1. Danh mục chính</label>
      <select class="form-control" id="av-cat">${catalog.map((c) => `<option value="${c.id}" ${c.id === main.id ? "selected" : ""}>${c.id}. ${c.name}</option>`).join("")}</select>
    </div>
    <div class="form-group">
      <label class="form-label">2. Nhóm chi tiết</label>
      <select class="form-control" id="av-sub">${main.subCategories.map((s) => `<option value="${s.id}" ${s.id === sub.id ? "selected" : ""}>${s.name}</option>`).join("")}</select>
    </div>
    <div class="form-group">
      <label class="form-label">3. Món đồ cụ thể</label>
      <select class="form-control" id="av-item">${sub.items.map((m) => `<option value="${m}" ${m === it.item_name ? "selected" : ""}>${m}</option>`).join("")}</select>
    </div>
    <div class="grid-2">
      <div class="form-group">
        <label class="form-label">Kích cỡ (Size)</label>
        ${sub.sizeType === "none" ? `<input class="form-control" id="av-size" value="" readonly placeholder="Không áp dụng" />` : `<select class="form-control" id="av-size">${sizes[sub.sizeType].map((s) => `<option value="${s}" ${s === it.size ? "selected" : ""}>${s}</option>`).join("")}</select>`}
      </div>
      <div class="form-group">
        <label class="form-label">Số lượng thực nhận (Khai báo: ${it.declared_quantity}) *</label>
        <input type="number" min="0" class="form-control" id="av-qty" value="${it.received_quantity ?? it.declared_quantity}" required />
      </div>
    </div>
    <div class="form-group">
      <label class="form-label">Màu sắc</label>
      ${!sub.hasColor ? `<input class="form-control" id="av-color" value="" readonly placeholder="Không áp dụng" />` : `<select class="form-control" id="av-color">${colors.map((c) => `<option value="${c}" ${c === it.color ? "selected" : ""}>${c}</option>`).join("")}</select>`}
    </div>
    <div class="form-group">
      <label class="form-label">Hình ảnh đã tiếp nhận tại trụ sở</label>
      <input type="file" accept="image/*" class="form-control" onchange="onAdminArrivalImg(event)" />
      <input type="hidden" id="av-arrival-img" value="${it.arrival_image_url || ""}" />
    </div>
    <div class="form-group">
      <label class="form-label">Ghi chú của Admin</label>
      <input class="form-control" id="av-note" value="${t.admin_note || ""}" placeholder="Nhập ghi chú hoặc lý do từ chối..." />
    </div>
    <div style="display:flex; gap:10px;">
      <button type="submit" class="btn btn-primary" style="flex:1;">Xác nhận phiếu</button>
      <button type="button" class="btn btn-rose" onclick="rejectAdminDonation(${t.id})">Từ chối phiếu</button>
    </div>
  </form>`;
}

function onAdminArrivalImg(e) {
  const f = e.target.files?.[0];
  if (!f) return;
  const r = new FileReader();
  r.onload = () => { document.getElementById("av-arrival-img").value = r.result; };
  r.readAsDataURL(f);
}

async function handleAdminDonationQr(e) {
  const f = e.target.files?.[0];
  if (!f) return;
  try {
    const code = await decodeQrFile(f);
    const res = await fetch("/api/donations", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "scan_qr", ticket_code: code }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error);
    adminState.activeDonationId = data.ticket.id;
    showAdminAlert("success", `Đã mở phiếu ${data.ticket.ticket_code} (Đang xác minh).`);
    await loadAdminAll();
  } catch (err) {
    showAdminAlert("error", err.message);
  } finally {
    e.target.value = "";
  }
}

async function submitAdminVerify(e) {
  e.preventDefault();
  const res = await fetch("/api/donations", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      id: adminState.activeDonationId,
      action: "verify_and_warehouse",
      verified_category_id: Number(document.getElementById("av-cat").value),
      verified_sub_category_id: document.getElementById("av-sub").value,
      verified_item_name: document.getElementById("av-item").value,
      received_quantity: Number(document.getElementById("av-qty").value),
      verified_size: document.getElementById("av-size").value || null,
      verified_color: document.getElementById("av-color").value || null,
      arrival_image_url: document.getElementById("av-arrival-img").value || undefined,
      admin_note: document.getElementById("av-note").value,
    }),
  });
  const data = await res.json();
  if (!res.ok) return showAdminAlert("error", data.error);
  showAdminAlert("success", `Đã xác nhận & nhập kho phiếu ${data.ticket.ticket_code}.`);
  await loadAdminAll();
}

async function rejectAdminDonation(id) {
  const res = await fetch("/api/donations", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      id,
      action: "reject_ticket",
      arrival_image_url: document.getElementById("av-arrival-img").value || undefined,
      admin_note: document.getElementById("av-note").value || "Món đồ không đạt yêu cầu tiếp nhận.",
    }),
  });
  const data = await res.json();
  if (!res.ok) return showAdminAlert("error", data.error);
  showAdminAlert("success", `Đã từ chối phiếu ${data.ticket.ticket_code}.`);
  await loadAdminAll();
}

function selectAdminRec(id) {
  adminState.selectedRecId = id;
  adminState.pendingRecAction = null;
  renderAdmin();
}

function renderAdminRecDetail() {
  const wrap = document.getElementById("a-rec-detail");
  const rt = adminState.receiveTickets.find((x) => x.id === adminState.selectedRecId);
  if (!rt) {
    wrap.innerHTML = `<div class="card" style="text-align:center; color:#64748b;">Bấm vào một phiếu nhận quyên góp ở cột bên trái để xem chi tiết.</div>`;
    return;
  }
  const gLabel = rt.creator_gender === "female" ? "Nữ" : rt.creator_gender === "male" ? "Nam" : rt.creator_gender === "other" ? "Khác" : "Chưa cập nhật";

  let actionBlock = "";
  if (rt.status === "pending") {
    if (adminState.pendingRecAction) {
      const isSupp = adminState.pendingRecAction === "needs_more_info";
      actionBlock = `<div style="background:#f8fafc; border:1px solid #e2e8f0; padding:14px; border-radius:12px; margin-top:16px;">
        <label class="form-label">${isSupp ? "Lý do yêu cầu bổ sung *" : "Lý do từ chối phiếu *"}</label>
        <input class="form-control" id="a-rec-reason" placeholder="Nhập lý do..." style="margin-bottom:10px;" />
        <div style="display:flex; gap:8px;">
          <button type="button" class="btn ${isSupp ? "btn-orange" : "btn-rose"}" style="flex:1;" onclick="submitAdminRecDecision(${rt.id}, '${adminState.pendingRecAction}')">${isSupp ? "Xác nhận yêu cầu bổ sung" : "Xác nhận từ chối phiếu"}</button>
          <button type="button" class="btn btn-outline" onclick="adminState.pendingRecAction=null; renderAdminRecDetail();">Hủy</button>
        </div>
      </div>`;
    } else {
      actionBlock = `<div style="display:flex; gap:10px; flex-wrap:wrap; margin-top:16px;">
        <button type="button" class="btn btn-primary" style="flex:1;" onclick="submitAdminRecDecision(${rt.id}, 'approved')">Tiếp nhận phiếu</button>
        <button type="button" class="btn btn-orange" onclick="adminState.pendingRecAction='needs_more_info'; renderAdminRecDetail();">Yêu cầu bổ sung</button>
        <button type="button" class="btn btn-rose" onclick="adminState.pendingRecAction='rejected'; renderAdminRecDetail();">Từ chối phiếu</button>
      </div>`;
    }
  } else {
    actionBlock = `<div class="alert alert-warn" style="margin-top:16px;">
      <strong>Phiếu đã được xử lý (không thể chọn lại tình trạng).</strong>
      ${rt.status === "needs_more_info" && rt.admin_note ? `<div>Lý do yêu cầu bổ sung: ${rt.admin_note}</div>` : ""}
      ${rt.status === "rejected" && rt.reject_reason ? `<div>Lý do từ chối phiếu: ${rt.reject_reason}</div>` : ""}
    </div>`;
  }

  wrap.innerHTML = `<div class="card">
    <div style="display:flex; justify-content:space-between; border-bottom:1px solid #e2e8f0; padding-bottom:10px; margin-bottom:14px;">
      <div><h3 style="margin:0;">Chi tiết phiếu ${rt.receive_code}</h3><div style="font-size:12px; color:#64748b;">Chế độ chỉ xem (không chỉnh sửa)</div></div>
      ${badgeHtml(rt.status)}
    </div>
    <div style="background:#f8fafc; border:1px solid #e2e8f0; border-radius:12px; padding:12px; margin-bottom:14px;">
      <strong style="font-size:11px; color:#64748b;">THÔNG TIN NGƯỜI TẠO PHIẾU</strong>
      <div class="grid-2" style="margin-top:8px;">
        <div><label class="form-label">Họ và tên</label><input class="form-control" readonly value="${rt.creator_full_name || rt.recipient_name}" /></div>
        <div><label class="form-label">Số CCCD/CMND</label><input class="form-control" readonly value="${rt.creator_id_card_number || "Chưa cập nhật"}" /></div>
        <div><label class="form-label">Ngày tháng năm sinh</label><input class="form-control" readonly value="${rt.creator_date_of_birth || "Chưa cập nhật"}" /></div>
        <div><label class="form-label">Giới tính</label><input class="form-control" readonly value="${gLabel}" /></div>
      </div>
    </div>
    <div class="form-group"><label class="form-label">Mô tả hoàn cảnh</label><textarea rows="3" class="form-control" readonly>${rt.circumstance_description || ""}</textarea></div>
    <div class="grid-3">
      <div class="form-group"><label class="form-label">Món đồ</label><input class="form-control" readonly value="${rt.item_name}" /></div>
      <div class="form-group"><label class="form-label">Kích cỡ</label><input class="form-control" readonly value="${rt.size || "Không áp dụng"}" /></div>
      <div class="form-group"><label class="form-label">Số lượng</label><input class="form-control" readonly value="${rt.quantity}" /></div>
    </div>
    <div class="grid-2">
      <div class="form-group"><label class="form-label">Màu sắc</label><input class="form-control" readonly value="${rt.color || "Không áp dụng"}" /></div>
      <div class="form-group"><label class="form-label">Ghi chú</label><input class="form-control" readonly value="${rt.note || "Không có"}" /></div>
    </div>
    ${actionBlock}
  </div>`;
}

async function submitAdminRecDecision(id, status) {
  let reason = "";
  if (status === "needs_more_info" || status === "rejected") {
    reason = document.getElementById("a-rec-reason")?.value?.trim() || "";
    if (!reason) return showAdminAlert("error", "Vui lòng nhập lý do.");
  }
  const res = await fetch("/api/receive-tickets", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      id,
      status,
      admin_note: status === "needs_more_info" ? reason : undefined,
      reject_reason: status === "rejected" ? reason : undefined,
    }),
  });
  const data = await res.json();
  if (!res.ok) return showAdminAlert("error", data.error);
  adminState.pendingRecAction = null;
  showAdminAlert("success", "Đã cập nhật trạng thái phiếu nhận quyên góp.");
  await loadAdminAll();
}

async function handleAdminWarehouseQr(e) {
  const files = Array.from(e.target.files || []);
  if (!files.length) return;
  const ok = [], errs = [];
  for (const f of files) {
    try {
      const code = await decodeQrFile(f);
      const res = await fetch("/api/receive-tickets", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "handover_by_qr", receive_code: code }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error);
      ok.push(`${data.receiveTicket.receive_code} (${data.receiveTicket.quantity} ${data.receiveTicket.item_name})`);
    } catch (err) {
      errs.push(`${f.name}: ${err.message}`);
    }
  }
  await loadAdminAll();
  showAdminAlert(errs.length && !ok.length ? "error" : "success", ok.length ? `Đã xuất kho & trao tay ${ok.length} phiếu: ${ok.join(", ")}` : errs.join(" | "));
  e.target.value = "";
}

window.onAppReady = async function () {
  if (!checkRoleGuard("admin", "admin-guard", "admin-app")) return;
  await loadAdminAll();
};
