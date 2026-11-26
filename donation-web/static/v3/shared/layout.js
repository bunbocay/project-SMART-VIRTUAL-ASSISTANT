/**
 * App Shell: Header, RoleNav (tách riêng 3 role), Mobile Drawer, Account Menu.
 * Không có tính năng đổi role giả hoặc tạo Admin từ UI.
 */
import { el } from "./dom.js";
import { ROLE_LABELS } from "./status.js";

export const ROLE_MENUS = {
  DONOR: [
    { hash: "#/donor", label: "Tổng quan" },
    { hash: "#/donor/donations/new", label: "Tạo phiếu quyên góp" },
    { hash: "#/donor/donations", label: "Phiếu của tôi" },
    { hash: "#/donor/results", label: "Kết quả & giao nhận" },
  ],
  RECIPIENT: [
    { hash: "#/recipient", label: "Tổng quan" },
    { hash: "#/recipient/requests/new", label: "Tạo phiếu yêu cầu" },
    { hash: "#/recipient/requests", label: "Phiếu của tôi" },
    { hash: "#/recipient/catalog", label: "Danh mục vật phẩm" },
    { hash: "#/recipient/tokens", label: "Hạn mức hỗ trợ" },
    { hash: "#/recipient/results", label: "Kết quả & giao nhận" },
  ],
  ADMIN: [
    { hash: "#/admin", label: "Tổng quan" },
    { hash: "#/admin/donations", label: "Duyệt quyên góp" },
    { hash: "#/admin/requests", label: "Duyệt nhu cầu ngoại lệ" },
    { hash: "#/admin/inventory", label: "Kho nguồn cung đã duyệt" },
    { hash: "#/admin/queue", label: "Hàng chờ nhu cầu" },
    { hash: "#/admin/allocation", label: "Phân bổ A/B/C" },
    { hash: "#/admin/results", label: "Kết quả & giao nhận" },
  ],
};

export function renderPublicShell({ currentHash, user, contentNode }) {
  const navActions = user
    ? [
        el("a", { className: "btn btn-primary", href: `#/${user.role.toLowerCase()}` }, "Vào không gian của tôi"),
      ]
    : [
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
    el(
      "div",
      { className: "header-left" },
      el(
        "a",
        { className: "brand-link", href: "#/" },
        el("span", { className: "brand-mark", "aria-hidden": "true" }, "F6U"),
        el("span", {}, "F6U "),
        el("span", { className: "brand-sub" }, "· Kết nối sẻ chia"),
      ),
    ),
    el("nav", { className: "header-right", "aria-label": "Điều hướng công khai" }, navActions),
  );

  const main = el("main", { id: "main-content", className: "public-main", tabindex: "-1" }, contentNode);

  const footer = el(
    "footer",
    { className: "public-footer" },
    el(
      "div",
      { className: "public-footer-inner" },
      el("span", {}, "F6U · CSC10014 · Intelligent Donation Allocation Assistant"),
      el(
        "span",
        {},
        "Hệ thống hỗ trợ điều phối trực tuyến; không thay thế việc kiểm đếm và giao nhận vật lý ngoài đời.",
      ),
    ),
  );

  return el("div", { className: "public-shell" }, header, main, footer);
}

export function renderAppShell({ user, currentHash, onLogout, contentNode, isMockBanner = false }) {
  const menuItems = ROLE_MENUS[user.role] || [];
  let drawerOpen = false;

  const sidebar = el("aside", {
    id: "role-sidebar",
    className: "app-sidebar",
    "aria-label": "Menu chức năng",
  });
  const backdrop = el("div", { className: "sidebar-backdrop" });
  const toggleBtn = el(
    "button",
    {
      type: "button",
      className: "menu-toggle",
      "aria-expanded": "false",
      "aria-controls": "role-sidebar",
    },
    "☰ Menu",
  );

  function setDrawer(open) {
    drawerOpen = open;
    sidebar.classList.toggle("is-open", open);
    backdrop.classList.toggle("is-open", open);
    toggleBtn.setAttribute("aria-expanded", String(open));
    if (!open) {
      toggleBtn.focus();
    }
  }

  toggleBtn.addEventListener("click", () => setDrawer(!drawerOpen));
  backdrop.addEventListener("click", () => setDrawer(false));

  const onKeyDown = (event) => {
    if (event.key === "Escape" && drawerOpen) {
      setDrawer(false);
    }
  };
  window.addEventListener("keydown", onKeyDown);

  const navList = el(
    "ul",
    { className: "nav-list" },
    menuItems.map((item) => {
      const isActive =
        currentHash === item.hash ||
        (item.hash !== `#/${user.role.toLowerCase()}` && currentHash.startsWith(`${item.hash}/`));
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

  sidebar.appendChild(el("div", { className: "nav-section-label" }, ROLE_LABELS[user.role] || user.role));
  sidebar.appendChild(el("nav", { "aria-label": "Điều hướng theo vai trò" }, navList));

  const logoutBtn = el(
    "button",
    {
      type: "button",
      className: "btn btn-secondary",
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
    el(
      "div",
      { className: "header-left" },
      toggleBtn,
      el(
        "a",
        { className: "brand-link", href: `#/${user.role.toLowerCase()}` },
        el("span", { className: "brand-mark", "aria-hidden": "true" }, "F6U"),
        el("span", {}, "F6U"),
        el("span", { className: "brand-sub" }, "· Kết nối sẻ chia"),
      ),
    ),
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

  const main = el("main", { id: "main-content", className: "app-main", tabindex: "-1" }, contentNode);

  const shell = el(
    "div",
    { className: "app-shell" },
    isMockBanner
      ? el("div", { className: "mock-banner", role: "status" }, "DỮ LIỆU MÔ PHỎNG – KHÔNG PHẢI KẾT QUẢ THẬT")
      : null,
    header,
    el("div", { className: "shell-body" }, sidebar, backdrop, main),
  );

  shell._cleanup = () => {
    window.removeEventListener("keydown", onKeyDown);
  };
  return shell;
}