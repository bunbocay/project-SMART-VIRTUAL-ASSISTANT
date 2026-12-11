window.UI = (function () {
  const NAV_ITEMS = [
    { id: "dashboard",   label: "Tổng quan",       href: "index.html" },
    { id: "inventory",   label: "Kho đồ ảo",       href: "inventory.html" },
    { id: "donations",   label: "Phiếu quyên góp", href: "donations.html" },
    { id: "requests",    label: "Phiếu yêu cầu",   href: "requests.html" },
    { id: "allocations", label: "Phân bổ FCFS",    href: "allocations.html" },
    { id: "history",     label: "Lịch sử phân bổ", href: "history.html" },
  ];

  function escapeHtml(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  /**
   * Định dạng timestamp SQLite UTC không có offset hoặc chuỗi ISO đã có offset
   * sang giờ Việt Nam (Asia/Ho_Chi_Minh), không cộng 7 giờ hai lần.
   */
  function formatDateTime(value) {
    if (typeof value !== "string" || !value.trim()) return "-";
    let s = value.trim().replace(" ", "T");
    if (!/(Z|[+-]\d{2}:?\d{2})$/i.test(s)) s += "Z";
    const dt = new Date(s);
    return Number.isNaN(dt.getTime())
      ? "-"
      : dt.toLocaleString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh" });
  }

  /**
   * Trả về ngày hiện tại theo múi giờ Việt Nam dạng chuỗi YYYY-MM-DD
   * để so sánh trực tiếp với hạn dùng (expiry_date không timezone).
   */
  function todayVN() {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Ho_Chi_Minh",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(new Date());
    return ["year", "month", "day"]
      .map((t) => parts.find((p) => p.type === t).value)
      .join("-");
  }

  function initShell() {
    const activePage = document.body.dataset.page || "";
    const header = document.getElementById("app-header");
    const sidebar = document.getElementById("app-sidebar");

    if (header) {
      header.className = "app-header";
      header.innerHTML = `
        <div class="header-left">
          <button type="button" class="menu-toggle" id="sidebar-toggle" aria-label="Mở menu">☰</button>
          <span class="brand-title">F6U &nbsp;|&nbsp; Donation Allocation Assistant</span>
        </div>
        <span class="operator-badge">DEMO OPERATOR</span>
      `;
    }

    if (sidebar) {
      sidebar.className = "app-sidebar";
      sidebar.innerHTML = `
        <nav aria-label="Điều hướng chính">
          <ul class="nav-list">
            ${NAV_ITEMS.map(
              (item) => `
              <li>
                <a class="nav-link ${item.id === activePage ? "active" : ""}" href="${item.href}">
                  ${item.label}
                </a>
              </li>`
            ).join("")}
          </ul>
        </nav>
      `;
    }

    const toggleBtn = document.getElementById("sidebar-toggle");
    if (toggleBtn && sidebar) {
      toggleBtn.addEventListener("click", () => sidebar.classList.toggle("open"));
    }

    if (!document.getElementById("toast-container")) {
      const tc = document.createElement("div");
      tc.id = "toast-container";
      tc.className = "toast-container";
      document.body.appendChild(tc);
    }
  }

  function toast(message, type = "info") {
    const container = document.getElementById("toast-container");
    if (!container) return;
    const el = document.createElement("div");
    el.className = `toast toast-${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => el.remove(), 4000);
  }

  function setButtonLoading(btn, isLoading, loadingText = "Đang xử lý...") {
    if (!btn) return;
    if (isLoading) {
      btn.dataset.originalText = btn.textContent;
      btn.textContent = loadingText;
      btn.disabled = true;
    } else {
      btn.textContent = btn.dataset.originalText || btn.textContent;
      btn.disabled = false;
    }
  }

  function confirmDialog({ title, message, confirmLabel = "Xác nhận", onConfirm }) {
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop";
    backdrop.innerHTML = `
      <div class="modal-box" role="dialog" aria-modal="true">
        <h3 style="margin-bottom:10px;">${escapeHtml(title)}</h3>
        <p class="muted" style="margin-bottom:18px; color:var(--text);">${escapeHtml(message)}</p>
        <div class="btn-group" style="justify-content:flex-end;">
          <button type="button" class="btn" data-action="cancel">Hủy</button>
          <button type="button" class="btn btn-primary" data-action="ok">${escapeHtml(confirmLabel)}</button>
        </div>
      </div>
    `;
    const close = () => backdrop.remove();
    backdrop.querySelector('[data-action="cancel"]').addEventListener("click", close);
    backdrop.querySelector('[data-action="ok"]').addEventListener("click", () => {
      close();
      if (typeof onConfirm === "function") onConfirm();
    });
    document.body.appendChild(backdrop);
  }

  document.addEventListener("DOMContentLoaded", initShell);

  return { escapeHtml, formatDateTime, todayVN, toast, setButtonLoading, confirmDialog };
})();