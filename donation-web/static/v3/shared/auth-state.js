/**
 * Quản lý phiên làm việc G1.
 * Chờ ADR10 chốt cơ chế lưu token: mặc định lưu IN-MEMORY (an toàn hơn localStorage, không ghi URL/console).
 */
import { api, configureApiClient } from "./api-client.js";

const state = {
  token: null,
  user: null,
  notice: null,
};

const listeners = new Set();

function emit() {
  for (const fn of listeners) {
    fn({ user: state.user, isAuthenticated: Boolean(state.token && state.user) });
  }
}

export function subscribeAuth(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function getAccessToken() {
  return state.token;
}

export function getCurrentUser() {
  return state.user;
}

export function consumeNotice() {
  const current = state.notice;
  state.notice = null;
  return current;
}

export function setNotice(type, text) {
  state.notice = { type, text };
}

export function setSession(token, user) {
  state.token = token || null;
  state.user = user || null;
  emit();
}

export function clearSession() {
  state.token = null;
  state.user = null;
  emit();
}

export function roleHomeHash(role) {
  if (role === "DONOR") return "#/donor";
  if (role === "RECIPIENT") return "#/recipient";
  if (role === "ADMIN") return "#/admin";
  return "#/";
}

export async function verifySession() {
  if (!state.token) {
    state.user = null;
    return null;
  }
  try {
    const user = await api.getMe({ suppressUnauthorizedHook: true });
    state.user = user;
    emit();
    return user;
  } catch {
    clearSession();
    return null;
  }
}

export async function logoutAndClear() {
  const hadToken = Boolean(state.token);
  let revokedOnServer = false;

  if (hadToken) {
    try {
      await api.logout();
      revokedOnServer = true;
    } catch {
      revokedOnServer = false;
    }
  }

  clearSession();
  if (!hadToken) {
    setNotice("info", "Bạn đã đăng xuất.");
  } else if (revokedOnServer) {
    setNotice("success", "Đã đăng xuất và thu hồi phiên trên máy chủ.");
  } else {
    setNotice(
      "warning",
      "Đã xóa phiên trên trình duyệt, nhưng chưa xác nhận thu hồi được trên máy chủ do lỗi kết nối.",
    );
  }
}

export function initAuthBridge(onSessionExpired) {
  configureApiClient({
    getToken: () => state.token,
    onUnauthorized: () => {
      const wasLoggedIn = Boolean(state.token || state.user);
      clearSession();
      if (wasLoggedIn) {
        setNotice("warning", "Phiên đăng nhập đã hết hạn hoặc bị thu hồi. Vui lòng đăng nhập lại.");
        if (typeof onSessionExpired === "function") {
          onSessionExpired();
        }
      }
    },
  });
}