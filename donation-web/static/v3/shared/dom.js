/**
 * Safe DOM helpers — chỉ sử dụng createElement và textContent để chống XSS.
 * Bao gồm parseStrictInt (R02), Modal có nút Đóng luôn phản hồi khi idle, xác nhận khi đang nhập dở,
 * focus trap, khóa đóng khi đang gửi & tự mở lại sau lỗi/timeout, dọn khi đổi route (R05/R07),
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

export function createEmptyState({
  title = "Chưa có dữ liệu",
  description = "",
  actionNode = null,
  imageSrc = "/static/v3/assets/empty-state.svg",
  imageAlt = "",
} = {}) {
  return el(
    "div",
    { className: "empty-state empty-state-illustrated" },
    imageSrc ? el("img", { src: imageSrc, alt: imageAlt, className: "empty-state-img", width: "164", height: "112" }) : null,
    el("h3", { className: "empty-state-title" }, title),
    description ? el("p", { className: "muted prose-limit empty-state-desc" }, description) : null,
    actionNode ? el("div", { className: "empty-state-actions" }, actionNode) : null,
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
 * G1-01 + R05 & R07:
 * Modal chuẩn truy cập:
 * - Có nút "× Đóng" ở góc trên bên phải và nút "Hủy"/"Đóng" ở chân hộp thoại.
 * - Hỗ trợ phím Esc, bấm nền tối backdrop, focus trap (Tab/Shift+Tab) và trả focus về nút mở khi đóng.
 * - Tự nhận diện dữ liệu đang nhập dở (dirty) hoặc nhận callback hasUnsavedChanges để hỏi xác nhận
 *   trực tiếp ngay trong hộp thoại trước khi đóng.
 * - Giữ nguyên cơ chế khóa khi đang gửi (isPending) để chống bấm đúp, bảo toàn origDisabled (WeakMap),
 *   hỗ trợ lockModalForReplay, và luôn giải phóng khóa trong khối finally khi lỗi hoặc timeout để không bao giờ kẹt nút Đóng.
 */
export function createModal({
  title,
  bodyNode,
  confirmLabel = "Xác nhận",
  confirmClass = "btn-primary",
  closeLabel = null,
  showConfirm = true,
  confirmUnsaved = true,
  hasUnsavedChanges = null,
  onConfirm = null,
  onClose = null,
  signal = null,
  size = "default",
}) {
  const prevFocus = typeof document !== "undefined" ? document.activeElement : null;
  const resolvedCloseLabel = closeLabel || (showConfirm ? "Hủy" : "Đóng");

  const headerCloseBtn = el(
    "button",
    {
      type: "button",
      className: "btn btn-secondary btn-sm modal-close-icon",
      "aria-label": "Đóng hộp thoại",
    },
    "× Đóng",
  );
  const closeBtn = el("button", { type: "button", className: "btn btn-secondary" }, resolvedCloseLabel);
  const confirmBtn = showConfirm
    ? el("button", { type: "button", className: `btn ${confirmClass}` }, confirmLabel)
    : null;

  const errorBox = el("div", { className: "stack" });
  const unsavedBox = el("div", { className: "stack", hidden: true });

  let isPending = false;
  let abortedWhilePending = false;
  let isClosed = false;
  let isDirty = false;
  let awaitingDiscardConfirm = false;
  const origDisabled = new WeakMap();

  const onBodyEdited = (event) => {
    if (!confirmUnsaved || isPending) return;
    const t = event.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT")) {
      isDirty = true;
    }
  };

  if (bodyNode && typeof bodyNode.addEventListener === "function") {
    bodyNode.addEventListener("input", onBodyEdited);
    bodyNode.addEventListener("change", onBodyEdited);
  }

  const footerActions = el(
    "div",
    { className: "modal-footer inline-row" },
    closeBtn,
    confirmBtn,
  );

  const dialogClasses = size === "xl" ? "modal-dialog modal-dialog-xl" : size === "lg" ? "modal-dialog modal-dialog-lg" : "modal-dialog";
  const dialog = el(
    "div",
    { className: dialogClasses, role: "dialog", "aria-modal": "true", "aria-label": title },
    el(
      "div",
      { className: "modal-header" },
      el("h2", { className: "modal-title" }, title),
      headerCloseBtn,
    ),
    errorBox,
    unsavedBox,
    el("div", { className: "modal-body" }, bodyNode),
    footerActions,
  );

  const backdrop = el("div", { className: "modal-backdrop" }, dialog);

  function setControlsDisabled(disabled) {
    if (confirmBtn) {
      confirmBtn.disabled = disabled;
      confirmBtn.setAttribute("aria-busy", String(disabled));
    }
    closeBtn.disabled = disabled;
    headerCloseBtn.disabled = disabled;
    if (bodyNode && typeof bodyNode.querySelectorAll === "function") {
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
  }

  function lockModalForReplay(newConfirmLabel) {
    if (confirmBtn && newConfirmLabel) {
      confirmBtn.textContent = newConfirmLabel;
    }
    if (bodyNode && typeof bodyNode.querySelectorAll === "function") {
      for (const ctrl of bodyNode.querySelectorAll("input, select, textarea")) {
        origDisabled.set(ctrl, true);
        ctrl.disabled = true;
      }
    }
  }

  function hideDiscardConfirm() {
    awaitingDiscardConfirm = false;
    clear(unsavedBox);
    unsavedBox.hidden = true;
  }

  function hasUnsavedData() {
    if (!confirmUnsaved) return false;
    if (typeof hasUnsavedChanges === "function") {
      try {
        return Boolean(hasUnsavedChanges());
      } catch {
        return isDirty;
      }
    }
    return isDirty;
  }

  function forceCleanup({ restoreFocus = true } = {}) {
    if (isClosed) return;
    isClosed = true;
    window.removeEventListener("keydown", onKeyDown);
    if (bodyNode && typeof bodyNode.removeEventListener === "function") {
      bodyNode.removeEventListener("input", onBodyEdited);
      bodyNode.removeEventListener("change", onBodyEdited);
    }
    if (backdrop.isConnected) {
      backdrop.remove();
    }
    if (restoreFocus && prevFocus && prevFocus.isConnected && typeof prevFocus.focus === "function") {
      prevFocus.focus();
    }
    if (typeof onClose === "function") {
      try {
        onClose();
      } catch {
        // ignore callback cleanup errors
      }
    }
  }

  function requestClose({ force = false } = {}) {
    if (isPending || isClosed) return;
    if (!force && hasUnsavedData()) {
      if (awaitingDiscardConfirm) {
        forceCleanup({ restoreFocus: true });
        return;
      }
      awaitingDiscardConfirm = true;
      clear(unsavedBox);
      unsavedBox.hidden = false;
      const keepEditingBtn = el(
        "button",
        {
          type: "button",
          className: "btn btn-secondary btn-sm",
          onClick: () => {
            hideDiscardConfirm();
            const firstInput = bodyNode && bodyNode.querySelector && bodyNode.querySelector("input:not([disabled]), textarea:not([disabled]), select:not([disabled])");
            if (firstInput) firstInput.focus();
          },
        },
        "Tiếp tục nhập",
      );
      const discardBtn = el(
        "button",
        {
          type: "button",
          className: "btn btn-danger btn-sm",
          onClick: () => forceCleanup({ restoreFocus: true }),
        },
        "Đóng và bỏ thay đổi",
      );
      unsavedBox.appendChild(
        el(
          "div",
          { className: "alert alert-warning", role: "alert" },
          el("div", { className: "alert-title" }, "Bạn đang nhập dở thông tin"),
          el("p", { style: "margin: 0 0 10px 0;" }, "Nếu đóng hộp thoại ngay bây giờ, các nội dung bạn vừa nhập sẽ không được lưu."),
          el("div", { className: "inline-row" }, keepEditingBtn, discardBtn),
        ),
      );
      keepEditingBtn.focus();
      return;
    }
    forceCleanup({ restoreFocus: true });
  }

  function close() {
    requestClose({ force: false });
  }

  function onKeyDown(e) {
    if (e.key === "Escape") {
      e.preventDefault();
      if (!isPending) requestClose({ force: false });
      return;
    }
    if (e.key === "Tab") {
      const focusables = [
        ...dialog.querySelectorAll(
          'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      ].filter((node) => !node.closest("[hidden]"));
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

  headerCloseBtn.addEventListener("click", () => requestClose({ force: false }));
  closeBtn.addEventListener("click", () => requestClose({ force: false }));
  backdrop.addEventListener("click", (e) => {
    if (e.target === backdrop && !isPending) {
      requestClose({ force: false });
    }
  });

  if (confirmBtn && typeof onConfirm === "function") {
    confirmBtn.addEventListener("click", async () => {
      if (isPending || isClosed) return;
      hideDiscardConfirm();
      clear(errorBox);
      isPending = true;
      setControlsDisabled(true);
      try {
        await onConfirm({
          close: () => {
            isPending = false;
            isDirty = false;
            forceCleanup({ restoreFocus: !abortedWhilePending });
          },
          setError: (msg) => {
            if (!abortedWhilePending && backdrop.isConnected) {
              clear(errorBox);
              errorBox.appendChild(createAlert("danger", null, msg));
            }
          },
          lockModalForReplay,
        });
      } catch (err) {
        if (!abortedWhilePending && backdrop.isConnected) {
          clear(errorBox);
          errorBox.appendChild(createAlert("danger", null, err?.message || "Thao tác chưa thành công. Bạn có thể thử lại hoặc bấm Đóng."));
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
  }

  if (signal) {
    if (signal.aborted) {
      return { close: () => {}, forceClose: () => {} };
    }
    signal.addEventListener(
      "abort",
      () => {
        if (isPending) {
          abortedWhilePending = true;
        } else {
          forceCleanup({ restoreFocus: false });
        }
      },
      { once: true },
    );
  }

  window.addEventListener("keydown", onKeyDown);
  document.body.appendChild(backdrop);
  if (confirmBtn) {
    confirmBtn.focus();
  } else {
    headerCloseBtn.focus();
  }
  return {
    close,
    forceClose: () => {
      isPending = false;
      forceCleanup({ restoreFocus: true });
    },
  };
}

/**
 * Hộp thoại xem chi tiết chỉ đọc (có sẵn nút × Đóng, nút Đóng phía dưới, Esc, backdrop và focus return).
 */
export function createDetailModal({ title, bodyNode, closeLabel = "Đóng", signal = null, size = "lg", onClose = null }) {
  return createModal({
    title,
    bodyNode,
    closeLabel,
    showConfirm: false,
    confirmUnsaved: false,
    onClose,
    signal,
    size,
  });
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
