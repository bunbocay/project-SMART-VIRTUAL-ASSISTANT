/**
 * Entry point & Hash Router cho Xiu Nhiều "Tráo" (G1).
 * Điều hướng tách biệt 3 vai trò (DONOR, RECIPIENT, ADMIN) và các trang công khai (#/, #/catalog, #/login, #/register).
 */
import { clear, el } from "./shared/dom.js";
import {
  getCurrentUser,
  initAuthBridge,
  logoutAndClear,
  roleHomeHash,
  verifySession,
} from "./shared/auth-state.js";
import { renderAppShell, renderPublicShell } from "./shared/layout.js";
import { renderLandingPage, renderLoginPage, renderRegisterPage } from "./auth/auth-pages.js";
import { renderCatalogExplorer } from "./shared/catalog-ai-widgets.js";
import { renderAdminView, renderDonorView, renderRecipientView } from "./shared/role-shells.js";
import { loadServerPresentation } from "./shared/i18n-vi.js";
import { syncPhase2Presentation } from "./shared/phase2-rules.js";

let currentShellCleanup = null;
let routeAbortController = null;

function parseHash(rawHash) {
  const clean = rawHash && rawHash.startsWith("#") ? rawHash : "#/";
  const [pathPart, queryPart = ""] = clean.split("?");
  const normalizedPath = pathPart === "#" || pathPart === "" ? "#/" : pathPart;
  const params = new URLSearchParams(queryPart);
  return { path: normalizedPath, params };
}

function navigate(targetHash) {
  if (window.location.hash === targetHash) {
    renderRoute();
  } else {
    window.location.hash = targetHash;
  }
}

function renderStatusCard({ title, message, user }) {
  const backHref = user ? roleHomeHash(user.role) : "#/";
  const backLabel = user ? "Quay về bảng điều khiển" : "Về trang chủ";
  return el(
    "section",
    { className: "card", style: "max-width: 640px; margin: 24px auto;" },
    el("h1", {}, title),
    el("p", { className: "muted" }, message),
    el("a", { className: "btn btn-primary", href: backHref }, backLabel),
  );
}

function parseStrictPositiveId(raw) {
  if (!/^[1-9]\d*$/.test(String(raw || ""))) return null;
  const n = Number(raw);
  return Number.isSafeInteger(n) && n > 0 ? n : null;
}

function resolveDonorSubRoute(subRoute) {
  if (subRoute === "dashboard" || subRoute === "donations" || subRoute === "donations/new" || subRoute === "results" || subRoute === "notices" || subRoute === "reasons") {
    return subRoute;
  }
  if (subRoute.startsWith("donations/edit/")) {
    const id = parseStrictPositiveId(subRoute.slice("donations/edit/".length));
    return id ? subRoute : null;
  }
  if (subRoute.startsWith("donations/")) {
    const id = parseStrictPositiveId(subRoute.slice("donations/".length));
    return id ? subRoute : null;
  }
  return null;
}

function resolveRecipientSubRoute(subRoute) {
  if (
    subRoute === "dashboard" ||
    subRoute === "requests" ||
    subRoute === "requests/new" ||
    subRoute === "catalog" ||
    subRoute === "tokens" ||
    subRoute === "results" ||
    subRoute === "notices" ||
    subRoute === "reasons"
  ) {
    return subRoute;
  }
  if (subRoute.startsWith("requests/edit/")) {
    const id = parseStrictPositiveId(subRoute.slice("requests/edit/".length));
    return id ? subRoute : null;
  }
  return null;
}

function resolveAdminSubRoute(subRoute) {
  const allowed = new Set([
    "dashboard",
    "donations",
    "requests",
    "inventory",
    "queue",
    "allocation",
    "results",
    "reasons",
    "reports",
    "reconciliation",
  ]);
  return allowed.has(subRoute) ? subRoute : null;
}

function renderRoute() {
  const root = document.getElementById("app") || document.getElementById("app-root") || document.body;
  if (typeof currentShellCleanup === "function") {
    currentShellCleanup();
    currentShellCleanup = null;
  }
  if (routeAbortController) {
    routeAbortController.abort();
  }
  routeAbortController = new AbortController();
  const signal = routeAbortController.signal;

  const user = getCurrentUser();
  const { path, params } = parseHash(window.location.hash);

  const handleLogout = async () => {
    await logoutAndClear();
    navigate("#/login");
  };

  // 1. Public routes
  if (path === "#/" || path === "#/catalog" || path === "#/login" || path === "#/register") {
    if (user && (path === "#/login" || path === "#/register")) {
      navigate(roleHomeHash(user.role));
      return;
    }

    let contentNode;
    if (path === "#/login") {
      contentNode = renderLoginPage({ navigate });
    } else if (path === "#/register") {
      contentNode = renderRegisterPage({ queryRole: params.get("role"), navigate });
    } else if (path === "#/catalog") {
      contentNode = el(
        "div",
        { className: "stack" },
        el(
          "div",
          { className: "page-header" },
          el(
            "div",
            {},
            el("h1", {}, "Danh mục 34 loại vật phẩm chuẩn"),
            el(
              "p",
              { className: "muted prose-limit", style: "margin:0" },
              "Tra cứu tên vật phẩm, từ đồng nghĩa và các thuộc tính chi tiết (không phản ánh số lượng đang có sẵn trong kho).",
            ),
          ),
        ),
        renderCatalogExplorer({ signal, allowModeSwitch: true, initialCategory: params.get("category"), defaultMode: user?.role === "RECIPIENT" ? "request" : "donation" }),
      );
    } else {
      contentNode = renderLandingPage({ user, signal });
    }

    clear(root);
    root.appendChild(renderPublicShell({ currentHash: path, user, contentNode }));
    return;
  }

  // 2. Protected routes: yêu cầu đăng nhập
  if (!user) {
    navigate("#/login");
    return;
  }

  // 3. Role guard & định tuyến theo từng vai trò + whitelist sub-routes
  let contentNode = null;

  if (path === "#/forbidden") {
    contentNode = renderStatusCard({
      title: "Không có quyền truy cập",
      message: "Tài khoản hiện tại không thuộc vai trò được phép mở trang này.",
      user,
    });
  } else if (path === "#/donor" || path.startsWith("#/donor/")) {
    if (user.role !== "DONOR") {
      navigate("#/forbidden");
      return;
    }
    const rawSub = path === "#/donor" ? "dashboard" : path.slice("#/donor/".length);
    const validSub = resolveDonorSubRoute(rawSub);
    contentNode = validSub
      ? renderDonorView(validSub, { user, signal })
      : renderStatusCard({ title: "Không tìm thấy trang", message: "Đường dẫn hoặc mã phiếu không hợp lệ.", user });
  } else if (path === "#/recipient" || path.startsWith("#/recipient/")) {
    if (user.role !== "RECIPIENT") {
      navigate("#/forbidden");
      return;
    }
    const rawSub = path === "#/recipient" ? "dashboard" : path.slice("#/recipient/".length);
    const validSub = resolveRecipientSubRoute(rawSub);
    contentNode = validSub
      ? renderRecipientView(validSub, { user, signal, queryParams: params })
      : renderStatusCard({ title: "Không tìm thấy trang", message: "Đường dẫn hoặc mã phiếu không hợp lệ.", user });
  } else if (path === "#/admin" || path.startsWith("#/admin/")) {
    if (user.role !== "ADMIN") {
      navigate("#/forbidden");
      return;
    }
    const rawSub = path === "#/admin" ? "dashboard" : path.slice("#/admin/".length);
    const validSub = resolveAdminSubRoute(rawSub);
    contentNode = validSub
      ? renderAdminView(validSub, { user, signal })
      : renderStatusCard({ title: "Không tìm thấy trang", message: "Đường dẫn quản trị không tồn tại.", user });
  } else {
    contentNode = renderStatusCard({
      title: "Không tìm thấy trang",
      message: "Đường dẫn bạn truy cập không tồn tại trong hệ thống.",
      user,
    });
  }

  const shell = renderAppShell({
    user,
    currentHash: path,
    onLogout: handleLogout,
    contentNode,
  });
  currentShellCleanup = shell._cleanup || null;
  clear(root);
  root.appendChild(shell);
}

function wireSkipLink() {
  const skip = document.querySelector(".skip-link");
  if (!skip) return;
  skip.addEventListener("click", (e) => {
    e.preventDefault();
    const target = document.getElementById("main-content");
    if (target) {
      target.focus();
      target.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  });
}

function wireLegacyToolsDrawer() {
  const details = document.getElementById("legacy-tools-details");
  if (!details) return;
  document.addEventListener("click", (e) => {
    if (details.open && !details.contains(e.target)) {
      details.open = false;
    }
  });
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && details.open && !document.querySelector(".modal-backdrop")) {
      details.open = false;
      const summary = details.querySelector("summary");
      if (summary) summary.focus();
    }
  });
}

async function bootstrap() {
  wireSkipLink();
  wireLegacyToolsDrawer();
  loadServerPresentation();
  syncPhase2Presentation();
  initAuthBridge(() => {
    navigate("#/login");
  });
  await verifySession();
  window.addEventListener("hashchange", renderRoute);
  renderRoute();
}

bootstrap();
