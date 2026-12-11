/**
 * App Shell cho Xiu Nhiều "Tráo": Header với logo chiếc gương SVG luôn quay về Trang chủ (#/),
 * RoleNav tách riêng 3 vai trò, Sidebar ẩn/mở mượt trên cả desktop và mobile/tablet
 * có quản lý focus & sidebar.inert (R07), Account Menu và Footer Dự án CSC10014 - Nhóm F6U.
 */
import { el } from "./dom.js";
import { ROLE_LABELS } from "./status.js";
import { isSessionStorageAvailable } from "./auth-state.js";
import { BRAND_NAME, BRAND_SUBLINE, FOOTER_CREDIT } from "./i18n-vi.js";

export const ROLE_MENUS = {
  DONOR: [
    { hash: "#/donor", label: "Tổng quan" },
    { hash: "#/donor/donations/new", label: "Tạo phiếu quyên góp" },
    { hash: "#/donor/donations", label: "Phiếu của tôi" },
    { hash: "#/donor/results", label: "Kết quả & trao nhận" },
    { hash: "#/donor/notices", label: "Thông báo" },
    { hash: "#/donor/reasons", label: "Lý do chưa phân bổ" },
  ],
  RECIPIENT: [
    { hash: "#/recipient", label: "Tổng quan" },
    { hash: "#/recipient/requests/new", label: "Tạo phiếu yêu cầu" },
    { hash: "#/recipient/requests", label: "Phiếu của tôi" },
    { hash: "#/recipient/catalog", label: "Danh mục vật phẩm" },
    { hash: "#/recipient/tokens", label: "Điểm yêu cầu & AI" },
    { hash: "#/recipient/results", label: "Kết quả & trao nhận" },
    { hash: "#/recipient/notices", label: "Thông báo" },
    { hash: "#/recipient/reasons", label: "Lý do chưa phân bổ" },
  ],
  ADMIN: [
    { hash: "#/admin", label: "Tổng quan" },
    { hash: "#/admin/donations", label: "Tìm kiếm, Kiểm đếm & Duyệt" },
    { hash: "#/admin/requests", label: "Duyệt yêu cầu ngoại lệ" },
    { hash: "#/admin/inventory", label: "Kho nguồn cung" },
    { hash: "#/admin/queue", label: "Hàng chờ nhu cầu" },
    { hash: "#/admin/allocation", label: "Phân bổ A/B/C" },
    { hash: "#/admin/results", label: "Cam kết & trao nhận" },
    { hash: "#/admin/reasons", label: "Lý do phân bổ" },
    { hash: "#/admin/reports", label: "Báo cáo & Xuất file" },
    { hash: "#/admin/reconciliation", label: "Đối soát dữ liệu" },
  ],
};

function renderBrandLink(href = "#/") {
  return el(
    "a",
    { className: "brand-link", href, "aria-label": `${BRAND_NAME} — Về trang chủ` },
    el("img", {
      src: "/static/v3/assets/logo-xiu-nhieu-trao.svg",
      alt: BRAND_NAME,
      className: "brand-logo-full",
      height: "52",
    }),
    el("img", {
      src: "/static/v3/assets/logo-mark.svg",
      alt: "",
      "aria-hidden": "true",
      className: "brand-logo-mark",
      width: "44",
      height: "44",
    }),
    el("span", { className: "brand-text-mobile" }, BRAND_NAME),
  );
}

export function renderPublicShell({ currentHash, user, contentNode }) {
  const roleLabel = user ? ROLE_LABELS[user.role] || user.role : "";
  const navActions = user
    ? [
        el(
          "a",
          {
            className: "btn btn-secondary",
            href: "#/catalog",
            "aria-current": currentHash === "#/catalog" ? "page" : null,
          },
          "Danh mục vật phẩm",
        ),
        el(
          "a",
          { className: "btn btn-primary", href: `#/${user.role.toLowerCase()}` },
          `Quay lại Bảng điều khiển · ${roleLabel}`,
        ),
      ]
    : [
        el(
          "a",
          {
            className: "btn btn-secondary",
            href: "#/catalog",
            "aria-current": currentHash === "#/catalog" ? "page" : null,
          },
          "Danh mục vật phẩm",
        ),
        el(
          "a",
          {
            className: "btn btn-secondary",
            href: "#/login",
            "aria-current": currentHash === "#/login" ? "page" : null,
          },
          "Đăng nhập",
        ),
        el(
          "a",
          {
            className: "btn btn-primary",
            href: "#/register",
            "aria-current": currentHash === "#/register" ? "page" : null,
          },
          "Đăng ký",
        ),
      ];

  const header = el(
    "header",
    { className: "app-header" },
    el("div", { className: "header-left" }, renderBrandLink("#/")),
    el("nav", { className: "header-right", "aria-label": "Điều hướng công khai" }, navActions),
  );

  const main = el("main", { id: "main-content", className: "public-main", tabindex: "-1" }, contentNode);

  const footer = el(
    "footer",
    { className: "public-footer" },
    el(
      "div",
      { className: "public-footer-inner" },
      el("span", {}, BRAND_SUBLINE),
      el("span", { className: "footer-credit" }, FOOTER_CREDIT),
    ),
  );

  return el("div", { className: "public-shell" }, header, main, footer);
}

export function renderAppShell({ user, currentHash, onLogout, contentNode, isMockBanner = false }) {
  const menuItems = ROLE_MENUS[user.role] || [];
  let drawerOpen = false;
  let desktopCollapsed = false;

  const sidebar = el("aside", {
    id: "role-sidebar",
    className: "app-sidebar",
    "aria-label": "Menu chức năng",
  });
  const backdrop = el("div", { className: "sidebar-backdrop" });
  const toggleBtn = el(
    "button",
    {
      id: "sidebar-open-btn",
      type: "button",
      className: "btn btn-secondary btn-sm sidebar-open-btn",
      "aria-expanded": "true",
      "aria-controls": "role-sidebar",
      "aria-label": "Mở menu điều hướng",
    },
    "☰ Mở menu",
  );

  const closeDrawerBtn = el(
    "button",
    {
      id: "sidebar-close-btn",
      type: "button",
      className: "btn btn-secondary btn-sm sidebar-close-btn",
      "aria-label": "Đóng thanh điều hướng",
    },
    "× Đóng",
  );

  const main = el("main", { id: "main-content", className: "app-main", tabindex: "-1" }, contentNode);

  const mobileMq = typeof window.matchMedia === "function" ? window.matchMedia("(max-width: 991px)") : { matches: false };

  let shell = null;

  function setBodyScrollLock(locked) {
    if (typeof document !== "undefined" && document.body && document.body.classList) {
      document.body.classList.toggle("drawer-scroll-lock", Boolean(locked));
    }
  }

  function syncSidebarInert() {
    const isMobile = Boolean(mobileMq.matches);
    const hideSidebar = isMobile ? !drawerOpen : desktopCollapsed;
    sidebar.inert = hideSidebar;
    sidebar.setAttribute("aria-hidden", String(hideSidebar));
    const isExpanded = !hideSidebar;
    toggleBtn.setAttribute("aria-expanded", String(isExpanded));
    toggleBtn.setAttribute("aria-label", isExpanded ? "Thu gọn menu điều hướng" : "Mở menu điều hướng");
    toggleBtn.hidden = !isMobile && !desktopCollapsed;
    if (shell && shell.classList) {
      shell.classList.toggle("sidebar-collapsed", !isMobile && desktopCollapsed);
    }
    if (!isMobile) {
      main.removeAttribute("inert");
      setBodyScrollLock(false);
    }
  }

  function setDrawer(open) {
    drawerOpen = Boolean(open);
    sidebar.classList.toggle("is-open", drawerOpen);
    backdrop.classList.toggle("is-open", drawerOpen);
    setBodyScrollLock(drawerOpen && Boolean(mobileMq.matches));
    syncSidebarInert();
    if (drawerOpen) {
      main.setAttribute("inert", "");
      const firstLink = sidebar.querySelector("a, button");
      if (firstLink && typeof firstLink.focus === "function") firstLink.focus();
    } else {
      main.removeAttribute("inert");
      if (typeof document !== "undefined" && document.activeElement && sidebar.contains(document.activeElement)) {
        toggleBtn.focus();
      }
    }
  }

  function setDesktopCollapsed(collapsed) {
    desktopCollapsed = Boolean(collapsed);
    syncSidebarInert();
    if (desktopCollapsed) {
      if (typeof toggleBtn.focus === "function") toggleBtn.focus();
    } else {
      const firstLink = sidebar.querySelector("a, button");
      if (firstLink && typeof firstLink.focus === "function") firstLink.focus();
    }
  }

  function handleCloseSidebar() {
    if (mobileMq.matches) {
      setDrawer(false);
    } else {
      setDesktopCollapsed(true);
    }
  }

  function handleToggleSidebar() {
    if (mobileMq.matches) {
      setDrawer(!drawerOpen);
    } else {
      setDesktopCollapsed(!desktopCollapsed);
    }
  }

  const onMqChange = () => {
    if (!mobileMq.matches && drawerOpen) {
      setDrawer(false);
    } else {
      syncSidebarInert();
    }
  };
  if (typeof mobileMq.addEventListener === "function") {
    mobileMq.addEventListener("change", onMqChange);
  }

  toggleBtn.addEventListener("click", handleToggleSidebar);
  closeDrawerBtn.addEventListener("click", handleCloseSidebar);
  backdrop.addEventListener("click", () => setDrawer(false));

  const onKeyDown = (event) => {
    if (event.key !== "Escape") return;
    const hasOpenModal = typeof document !== "undefined" && document.querySelector && document.querySelector(".modal-backdrop");
    if (hasOpenModal) return;
    if (drawerOpen) {
      event.preventDefault();
      setDrawer(false);
    }
  };
  window.addEventListener("keydown", onKeyDown);

  const navList = el(
    "ul",
    { className: "nav-list" },
    menuItems.map((item) => {
      const isExact = currentHash === item.hash;
      const isSub =
        item.hash !== `#/${user.role.toLowerCase()}` &&
        item.hash !== "#/donor/donations" &&
        item.hash !== "#/recipient/requests" &&
        currentHash.startsWith(`${item.hash}/`);
      const isActive = isExact || isSub;
      return el(
        "li",
        {},
        el(
          "a",
          {
            className: "nav-link",
            href: item.hash,
            "aria-current": isActive ? "page" : null,
            onClick: () => {
              if (drawerOpen) setDrawer(false);
            },
          },
          item.label,
        ),
      );
    }),
  );

  sidebar.appendChild(closeDrawerBtn);
  sidebar.appendChild(el("div", { className: "nav-section-label" }, ROLE_LABELS[user.role] || user.role));
  sidebar.appendChild(el("nav", { "aria-label": "Điều hướng theo vai trò" }, navList));
  sidebar.appendChild(el("div", { className: "sidebar-footer" }, FOOTER_CREDIT));

  const logoutBtn = el(
    "button",
    {
      type: "button",
      className: "btn btn-secondary btn-sm",
      onClick: async () => {
        logoutBtn.disabled = true;
        try {
          await onLogout();
        } finally {
          logoutBtn.disabled = false;
        }
      },
    },
    "Đăng xuất",
  );

  const header = el(
    "header",
    { className: "app-header" },
    el("div", { className: "header-left" }, toggleBtn, renderBrandLink("#/")),
    el(
      "div",
      { className: "header-right account-box" },
      el(
        "div",
        { className: "account-meta" },
        el("span", { className: "account-name" }, user.display_name || user.username),
        el("span", { className: "role-pill" }, ROLE_LABELS[user.role] || user.role),
      ),
      logoutBtn,
    ),
  );

  shell = el(
    "div",
    { className: "app-shell" },
    isMockBanner
      ? el("div", { className: "mock-banner", role: "status" }, "DỮ LIỆU MÔ PHỎNG – KHÔNG PHẢI KẾT QUẢ THẬT")
      : null,
    !isSessionStorageAvailable()
      ? el(
          "div",
          { className: "mock-banner", role: "status" },
          "Trình duyệt đang chặn bộ nhớ phiên: tài khoản chỉ duy trì trong thẻ trình duyệt hiện tại và sẽ cần đăng nhập lại nếu tải lại trang.",
        )
      : null,
    header,
    el("div", { className: "shell-body" }, sidebar, backdrop, main),
  );

  syncSidebarInert();

  shell._cleanup = () => {
    setBodyScrollLock(false);
    window.removeEventListener("keydown", onKeyDown);
    if (typeof mobileMq.removeEventListener === "function") {
      mobileMq.removeEventListener("change", onMqChange);
    }
  };
  return shell;
}
