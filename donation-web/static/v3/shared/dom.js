/**
 * Safe DOM helpers — chỉ sử dụng createElement và textContent để chống XSS.
 * Bao gồm parseStrictInt (R02), Modal có focus trap, khóa đóng khi đang gửi & dọn khi đổi route (R05/R07),
 * và bộ lưu intent giao nhận bền vững fail-safe (R05).
 */

export function clear(node) {
  while (node && node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "className") {
      node.className = String(value);
    } else if (key === "dataset" && typeof value === "object") {
      for (const [dKey, dVal] of Object.entries(value)) {
        if (dVal !== undefined && dVal !== null) {
          node.dataset[dKey] = String(dVal);
        }
      }
    } else if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (value === true) {
      node.setAttribute(key, "");
    } else {
      node.setAttribute(key, String(value));
    }
  }

  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    if (child instanceof Node) {
      node.appendChild(child);
    } else {
      node.appendChild(document.createTextNode(String(child)));
    }
  }
  return node;
}

/**
 * R02: Strict integer parser — từ chối mọi chuỗi thập phân (2.9), khoa học (1e2), chữ cái (12abc), rỗng.
 */
export function parseStrictInt(raw, { min = 0, max = Number.MAX_SAFE_INTEGER, fieldName = "Giá trị" } = {}) {
  const s = String(raw ?? "").trim();
  if (!/^-?\d+$/.test(s)) {
    throw new Error(`${fieldName} phải là số nguyên hợp lệ (không chấp nhận số thập phân hoặc ký tự lạ).`);
  }
  const n = Number(s);
  if (!Number.isSafeInteger(n) || n < min || n > max) {
    throw new Error(`${fieldName} phải là số nguyên trong khoảng ${min}..${max}.`);
  }
  return n;
}

export function createAlert(type, title, message) {
  return el(
    "div",
    { className: `alert alert-${type}`, role: type === "danger" ? "alert" : "status" },
    title ? el("div", { className: "alert-title" }, title) : null,
    message ? el("p", { style: "margin:0" }, message) : null,
  );
}

export function announce(message) {
  const live = document.getElementById("live-announcer");
  if (!live) return;
  live.textContent = "";
  window.requestAnimationFrame(() => {
    live.textContent = String(message || "");
  });
}

const VN_DATETIME_FMT = new Intl.DateTimeFormat("vi-VN", {
  timeZone: "Asia/Ho_Chi_Minh",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
});

export function formatDateTimeVN(isoString) {
  if (!isoString) return "—";
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) return String(isoString);
  return VN_DATETIME_FMT.format(parsed);
}

export function formatNumberVN(value, maxDecimals = 2) {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  return new Intl.NumberFormat("vi-VN", { maximumFractionDigits: maxDecimals }).format(value);
}

/**
 * R05 & R07: Modal có focus trap (Tab/Shift+Tab), khóa Escape & backdrop khi mutation đang pending,
 * bảo toàn trạng thái disabled gốc của từng input, hỗ trợ khóa cứng modal sang chế độ replay khi gặp lỗi mơ hồ,
 * và tự dọn sạch dialog nếu route bị abort trong lúc đang pending.
 */
export function createModal({ title, bodyNode, confirmLabel = "Xác nhận", confirmClass = "btn-primary", onConfirm, signal = null }) {
  const prevFocus = document.activeElement;
  const closeBtn = el("button", { type: "button", className: "btn btn-secondary" }, "Hủy");
  const confirmBtn = el("button", { type: "button", className: `btn ${confirmClass}` }, confirmLabel);
  const errorBox = el("div", { className: "stack" });
  let isPending = false;
  let abortedWhilePending = false;
  const origDisabled = new WeakMap();

  const dialog = el(
    "div",
    { className: "modal-dialog", role: "dialog", "aria-modal": "true", "aria-label": title },
    el("h2", {}, title),
    errorBox,
    bodyNode,
    el("div", { className: "inline-row", style: "margin-top: 20px; justify-content: flex-end;" }, closeBtn, confirmBtn),
  );

  const backdrop = el("div", { className: "modal-backdrop" }, dialog);

  function setControlsDisabled(disabled) {
    confirmBtn.disabled = disabled;
    closeBtn.disabled = disabled;
    for (const ctrl of bodyNode.querySelectorAll("input, select, textarea, button")) {
      if (disabled) {
        if (!origDisabled.has(ctrl)) {
          origDisabled.set(ctrl, Boolean(ctrl.disabled));
        }
        ctrl.disabled = true;
      } else {
        const wasDisabled = origDisabled.get(ctrl) ?? false;
        ctrl.disabled = wasDisabled;
      }
    }
  }

  function lockModalForReplay(newConfirmLabel) {
    if (newConfirmLabel) {
      confirmBtn.textContent = newConfirmLabel;
    }
    for (const ctrl of bodyNode.querySelectorAll("input, select, textarea")) {
      origDisabled.set(ctrl, true);
      ctrl.disabled = true;
    }
  }

  function forceCleanup({ restoreFocus = true } = {}) {
    window.removeEventListener("keydown", onKeyDown);
    if (backdrop.isConnected) {
      backdrop.remove();
    }
    if (restoreFocus && prevFocus && prevFocus.isConnected && typeof prevFocus.focus === "function") {
      prevFocus.focus();
    }
  }

  function close() {
    if (isPending) return;
    forceCleanup({ restoreFocus: true });
  }

  function onKeyDown(e) {
    if (e.key === "Escape") {
      e.preventDefault();
      if (!isPending) close();
      return;
    }
    if (e.key === "Tab") {
      const focusables = [...dialog.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])')];
      if (!focusables.length) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  }

  closeBtn.addEventListener("click", close);
  backdrop.addEventListener("click", (e) => {
    if (e.target === backdrop && !isPending) close();
  });

  confirmBtn.addEventListener("click", async () => {
    if (isPending) return;
    clear(errorBox);
    isPending = true;
    setControlsDisabled(true);
    try {
      await onConfirm({
        close: () => {
          isPending = false;
          forceCleanup({ restoreFocus: !abortedWhilePending });
        },
        setError: (msg) => {
          if (!abortedWhilePending && backdrop.isConnected) {
            errorBox.appendChild(createAlert("danger", null, msg));
          }
        },
        lockModalForReplay,
      });
    } catch (err) {
      if (!abortedWhilePending && backdrop.isConnected) {
        errorBox.appendChild(createAlert("danger", null, err?.message || "Thao tác thất bại."));
      }
    } finally {
      isPending = false;
      if (abortedWhilePending) {
        forceCleanup({ restoreFocus: false });
      } else if (backdrop.isConnected) {
        setControlsDisabled(false);
      }
    }
  });

  if (signal) {
    signal.addEventListener("abort", () => {
      if (isPending) {
        abortedWhilePending = true;
      } else {
        forceCleanup({ restoreFocus: false });
      }
    }, { once: true });
  }

  window.addEventListener("keydown", onKeyDown);
  document.body.appendChild(backdrop);
  confirmBtn.focus();
  return { close };
}

/* ==================== R05: Persistent Handover Intent Store (Strict Durable Guard) ==================== */
const PENDING_STORAGE_KEY = "f6u_v3_pending_handover_intents";

export function isUncertainApiError(err) {
  if (!err) return true;
  if (err.code === "MALFORMED_JSON" || err.code === "TIMEOUT" || err.code === "ABORTED" || err.code === "NETWORK_ERROR") {
    return true;
  }
  const st = Number(err.status ?? 0);
  return st === 0 || st >= 500;
}

/**
 * R05: Nếu intent ĐÃ từng rơi vào trạng thái chưa rõ kết quả (wasAlreadyUncertain),
 * mọi lỗi phát sinh ở lần replay (kể cả 401 hết phiên, 403, 429, 409) đều KHÔNG được xóa intent cũ.
 * Chỉ xóa khi là lần gửi ĐẦU TIÊN và máy chủ từ chối dứt khoát (400/401/403/404/422).
 */
export function shouldRetainUncertainIntent(err, wasAlreadyUncertain) {
  if (wasAlreadyUncertain) return true;
  if (isUncertainApiError(err)) return true;
  const st = Number(err?.status ?? 0);
  return st === 409 || st === 429;
}

function isValidIntentRecord(rec) {
  return (
    Boolean(rec) &&
    typeof rec === "object" &&
    !Array.isArray(rec) &&
    typeof rec.event_key === "string" &&
    rec.event_key.trim().length > 0 &&
    Boolean(rec.payload) &&
    typeof rec.payload === "object" &&
    !Array.isArray(rec.payload) &&
    typeof rec.uncertain === "boolean"
  );
}

function readDurableIntentMap({ throwOnReadError = false } = {}) {
  try {
    const raw = window.sessionStorage.getItem(PENDING_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return {};
    }
    const clean = {};
    for (const [k, v] of Object.entries(parsed)) {
      if (isValidIntentRecord(v)) clean[k] = v;
    }
    return clean;
  } catch (err) {
    if (throwOnReadError) {
      throw new Error(
        "Không thể đọc trạng thái giao dịch an toàn từ sessionStorage. Vui lòng khôi phục bộ nhớ trình duyệt rồi thử lại.",
      );
    }
    return {};
  }
}

function writeDurableIntentMap(map) {
  const serialized = JSON.stringify(map);
  try {
    window.sessionStorage.setItem(PENDING_STORAGE_KEY, serialized);
    const verify = window.sessionStorage.getItem(PENDING_STORAGE_KEY);
    if (verify !== serialized) {
      throw new Error("Storage read-back mismatch");
    }
  } catch {
    throw new Error(
      "Không thể lưu và xác minh trạng thái giao dịch an toàn trong sessionStorage (trình duyệt đang chặn hoặc đầy bộ nhớ). Hệ thống dừng gửi thao tác để tránh ghi nhận trùng; vui lòng khôi phục bộ nhớ trình duyệt rồi thử lại.",
    );
  }
}

/**
 * R05 Pre-Dispatch Guard dùng chung cho ready / receive / cancel:
 * Trước MỌI lần gửi mạng (kể cả replay), luôn xác minh ghi bền vững + read-back trong sessionStorage.
 * Không bao giờ hạ cấp âm thầm xuống bộ nhớ RAM khi storage lỗi.
 */
export function prepareDurableHandoverIntent(scopeKey, newPayload) {
  const map = readDurableIntentMap({ throwOnReadError: true });
  const existing = map[scopeKey];
  if (isValidIntentRecord(existing)) {
    // Replay: vẫn xác minh storage đang ghi/đọc bình thường trước khi gửi mạng, giữ nguyên key & payload gốc.
    existing.uncertain = true;
    map[scopeKey] = existing;
    writeDurableIntentMap(map);
    return { intent: existing, wasAlreadyUncertain: true };
  }
  const rand = Math.random().toString(36).slice(2, 8);
  const created = {
    event_key: `${scopeKey}-${Date.now()}-${rand}`,
    payload: { ...newPayload },
    uncertain: true,
    created_at: new Date().toISOString(),
  };
  map[scopeKey] = created;
  writeDurableIntentMap(map);
  return { intent: created, wasAlreadyUncertain: false };
}

export function getHandoverIntent(scopeKey) {
  const map = readDurableIntentMap({ throwOnReadError: false });
  const rec = map[scopeKey];
  return isValidIntentRecord(rec) ? rec : null;
}

export function clearHandoverIntent(scopeKey) {
  try {
    const map = readDurableIntentMap({ throwOnReadError: false });
    if (scopeKey in map) {
      delete map[scopeKey];
      window.sessionStorage.setItem(PENDING_STORAGE_KEY, JSON.stringify(map));
    }
  } catch {
    // Best-effort clear after server already confirmed 200 ResultOut
  }
}

export function clearAllHandoverIntents() {
  try {
    window.sessionStorage.removeItem(PENDING_STORAGE_KEY);
  } catch {
    // ignore
  }
}
