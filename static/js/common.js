window.APP_USER = null;
window.APP_FULL_ACCESS = false;
window.APP_CATALOG = null;

const ROLE_LABELS = {
  donor: "Người quyên góp",
  recipient: "Người nhận quyên góp",
  admin: "Admin",
};

const STATUS_LABELS = {
  editable: "Đang cho phép sửa",
  locked: "Đã khóa phiếu",
  shipping: "Đang vận chuyển",
  verifying: "Đang xác minh kho",
  partial_rejected: "Từ chối một phần",
  rejected: "Từ chối",
  warehoused: "Đã nhập kho",
  distributed: "Đã trao tay",
  cancelled: "Đã hủy",
  available: "Sẵn sàng phân phát",
  temporarily_held: "Tạm giữ",
  reserved: "Đã ghép nối",
  pending: "Chờ duyệt",
  needs_more_info: "Yêu cầu bổ sung",
  approved: "Đã tiếp nhận",
};

function badgeHtml(status) {
  const label = STATUS_LABELS[status] || status;
  return `<span class="badge badge-${status}">${label}</span>`;
}

function normalizeVN(text) {
  return String(text || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g, "d")
    .trim();
}

function formatCountdown(deadlineIso) {
  if (!deadlineIso) return { expired: false, text: "Không giới hạn" };
  const diffSec = Math.max(0, Math.floor((new Date(deadlineIso).getTime() - Date.now()) / 1000));
  if (diffSec <= 0) return { expired: true, text: "00:00" };
  const m = String(Math.floor(diffSec / 60)).padStart(2, "0");
  const s = String(diffSec % 60).padStart(2, "0");
  return { expired: false, text: `${m}:${s}` };
}

function showDeniedToast(label) {
  const el = document.getElementById("nav-denied-toast");
  el.innerHTML = `<strong>Không có quyền truy cập</strong><div style="margin-top:4px;">Chỉ có quyền tư cách khác mới được truy cập mục "${label}".</div>`;
  el.classList.remove("hidden");
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => el.classList.add("hidden"), 3500);
}

function toggleFullAccess() {
  window.APP_FULL_ACCESS = !window.APP_FULL_ACCESS;
  localStorage.setItem("admin_edit_mode", String(window.APP_FULL_ACCESS));
  window.location.reload();
}

async function logoutUser() {
  await fetch("/api/auth/logout", { method: "POST" });
  localStorage.removeItem("admin_edit_mode");
  window.location.href = "/auth";
}

function renderNavbar() {
  const nav = document.getElementById("main-nav");
  const actions = document.getElementById("nav-actions");
  const user = window.APP_USER;
  const full = user && user.role === "admin" && window.APP_FULL_ACCESS;
  const path = window.location.pathname;

  const items = [
    { href: "/", label: "Trang chủ Sự kiện", roles: "all" },
    { href: "/donate", label: "Quyên góp", roles: ["donor"] },
    { href: "/recipient", label: "Phiếu nhận quyên góp", roles: ["recipient"] },
    { href: "/admin", label: "Quản trị & Kho", roles: ["admin"] },
  ];

  nav.innerHTML = items
    .map((it) => {
      const allowed = it.roles === "all" || (user && (full || it.roles.includes(user.role)));
      const active = path === it.href ? "active" : "";
      if (!allowed) {
        return `<button type="button" class="nav-link dimmed" onclick="showDeniedToast('${it.label}')">${it.label}</button>`;
      }
      return `<a href="${it.href}" class="nav-link ${active}">${it.label}</a>`;
    })
    .join("");

  let actionsHtml = "";
  if (user && user.role === "admin") {
    actionsHtml += `<button type="button" class="btn-full-access ${full ? "on" : ""}" onclick="toggleFullAccess()">Full Access: ${full ? "On" : "Off"}</button>`;
  }
  if (user) {
    actionsHtml += `<span style="font-size:12px; font-weight:600;">${user.display_name} (${ROLE_LABELS[user.role]})</span>`;
    actionsHtml += `<button type="button" class="btn btn-outline" style="padding:6px 10px; font-size:12px;" onclick="logoutUser()">Đăng xuất</button>`;
  } else {
    actionsHtml += `<a href="/auth" class="btn btn-primary" style="padding:7px 14px; font-size:12px;">Đăng ký / Đăng nhập</a>`;
  }
  actions.innerHTML = actionsHtml;
}

function checkRoleGuard(allowedRole, guardId, appId) {
  const user = window.APP_USER;
  const isFullAdmin = user && user.role === "admin" && window.APP_FULL_ACCESS && allowedRole !== "admin";
  const guardEl = document.getElementById(guardId);
  const appEl = document.getElementById(appId);

  if (!user || (user.role !== allowedRole && !isFullAdmin)) {
    guardEl.classList.remove("hidden");
    guardEl.innerHTML = `
      <div class="card" style="max-width:520px; margin:40px auto; text-align:center;">
        <h2>Chỉ có quyền tư cách khác mới được truy cập</h2>
        <p style="font-size:14px; color:#64748b;">Mục này chỉ dành cho quyền <strong>${ROLE_LABELS[allowedRole]}</strong>.</p>
        <div style="display:flex; gap:10px; justify-content:center; margin-top:16px;">
          <a href="/" class="btn btn-outline">Về Trang chủ</a>
          <a href="/auth" class="btn btn-primary">Đăng ký / Đổi tài khoản</a>
        </div>
      </div>`;
    return false;
  }

  if (isFullAdmin) {
    const banner = document.getElementById("full-access-banner");
    banner.textContent = `Bạn đang truy cập mục ${ROLE_LABELS[allowedRole]} bằng chế độ Full Access (Admin) để quan sát toàn bộ dữ liệu hệ thống.`;
    banner.classList.remove("hidden");
  }
  appEl.classList.remove("hidden");
  return true;
}

function generateQrDataUrl(text, size = 160) {
  try {
    if (typeof window.qrcode !== "function") return "";
    const qr = window.qrcode(0, "M");
    qr.addData(String(text || ""));
    qr.make();
    const count = qr.getModuleCount();
    const margin = 4;
    const cell = Math.max(2, Math.floor(size / (count + margin * 2)));
    const dim = cell * (count + margin * 2);
    const canvas = document.createElement("canvas");
    canvas.width = dim;
    canvas.height = dim;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, dim, dim);
    ctx.fillStyle = "#000000";
    for (let r = 0; r < count; r++) {
      for (let c = 0; c < count; c++) {
        if (qr.isDark(r, c)) {
          ctx.fillRect((c + margin) * cell, (r + margin) * cell, cell, cell);
        }
      }
    }
    return canvas.toDataURL("image/png");
  } catch (err) {
    console.warn("QR generate error:", err);
    return "";
  }
}

async function decodeQrFile(file) {
  const dataUrl = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error("Không thể đọc ảnh QR"));
    reader.readAsDataURL(file);
  });
  const img = await new Promise((resolve, reject) => {
    const el = new Image();
    el.onload = () => resolve(el);
    el.onerror = () => reject(new Error("Ảnh QR không hợp lệ"));
    el.src = dataUrl;
  });
  const canvas = document.createElement("canvas");
  canvas.width = img.width;
  canvas.height = img.height;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(img, 0, 0);
  const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const res = jsQR(imgData.data, imgData.width, imgData.height);
  if (!res || !res.data) throw new Error("Không nhận diện được mã QR từ ảnh này.");
  try {
    const parsed = JSON.parse(res.data);
    if (parsed.receiveTicket) return parsed.receiveTicket;
    if (parsed.ticket) return parsed.ticket;
  } catch {}
  return res.data.trim();
}

async function initAppShell() {
  const [meRes, catRes] = await Promise.all([
    fetch("/api/auth/me"),
    fetch("/api/catalog"),
  ]);
  const meData = await meRes.json();
  window.APP_USER = meData.user || null;
  window.APP_FULL_ACCESS = window.APP_USER?.role === "admin" && localStorage.getItem("admin_edit_mode") === "true";
  window.APP_CATALOG = await catRes.json();
  renderNavbar();
  if (typeof window.onAppReady === "function") {
    window.onAppReady();
  }
}

document.addEventListener("DOMContentLoaded", initAppShell);
