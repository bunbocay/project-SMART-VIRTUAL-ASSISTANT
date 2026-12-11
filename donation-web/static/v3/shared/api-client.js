/**
 * Shared API Client cho Xiu Nhiều "Tráo" (/api/v3 và /api/v3/phase2).
 * Bảo toàn toàn bộ endpoint Phase 1, Promise.race, validateResultOut và 3 mốc timeout 70000 / 35000 / 20000.
 * Bổ sung đủ 14 endpoint Phase 2 theo API_CONTRACT.md, xử lý rõ lỗi ErrorDetail và trạng thái chưa mount (404/501/503).
 */
const API_BASE = "/api/v3";
const PHASE2_BASE = "/api/v3/phase2";
const DEFAULT_TIMEOUT_MS = 20000;

const clientConfig = {
  getToken: () => null,
  onUnauthorized: null,
};

export class ApiError extends Error {
  constructor(messageOrOpts, options = {}) {
    const isObj = typeof messageOrOpts === "object" && messageOrOpts !== null;
    const opts = isObj ? messageOrOpts : options;
    const msg = isObj ? messageOrOpts.message || "Lỗi API" : messageOrOpts;
    super(msg);
    this.name = "ApiError";
    this.status = opts.status ?? 0;
    this.code = opts.code ?? "API_ERROR";
    this.errorCode = opts.errorCode ?? null;
    this.fieldPaths = opts.fieldPaths ?? [];
    this.detail = opts.detail ?? null;
    this.errors = opts.errors ?? [];
    this.retryAfterSec = opts.retryAfterSec ?? null;
  }
}

export function isPhase2UnavailableError(err) {
  if (!err) return false;
  const st = Number(err.status ?? 0);
  return st === 404 || st === 501 || st === 503;
}

export function configureApiClient(options = {}) {
  if (typeof options.getToken === "function") {
    clientConfig.getToken = options.getToken;
  }
  if (typeof options.onUnauthorized === "function") {
    clientConfig.onUnauthorized = options.onUnauthorized;
  }
}

function normalizePath(path) {
  if (!path) return API_BASE;
  if (path.startsWith("/api/v3")) return path;
  return `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
}

function buildUrl(path, query) {
  const base = normalizePath(path);
  if (!query || typeof query !== "object") return base;

  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== "") {
      params.set(key, String(value));
    }
  }
  const qs = params.toString();
  return qs ? `${base}?${qs}` : base;
}

function extractFastApiError(payload, status, retryAfterSec = null) {
  const errors = [];
  let message = "";
  let errorCode = null;
  let fieldPaths = [];

  if (payload && typeof payload === "object") {
    const detail = payload.detail;
    if (typeof detail === "string" && detail.trim()) {
      message = detail.trim();
    } else if (Array.isArray(detail)) {
      for (const item of detail) {
        if (item && typeof item === "object") {
          const loc = Array.isArray(item.loc)
            ? item.loc.filter((part) => part !== "body").join(".")
            : "";
          const msg = typeof item.msg === "string" ? item.msg : "Dữ liệu không hợp lệ";
          errors.push({ loc, msg, type: item.type || "" });
        } else if (typeof item === "string") {
          errors.push({ loc: "", msg: item, type: "" });
        }
      }
      if (errors.length > 0) {
        message = errors[0].loc ? `${errors[0].loc}: ${errors[0].msg}` : errors[0].msg;
      }
    } else if (detail && typeof detail === "object") {
      if (typeof detail.code === "string" && detail.code.trim()) {
        errorCode = detail.code.trim();
      }
      if (Array.isArray(detail.field_paths)) {
        fieldPaths = detail.field_paths.filter((x) => typeof x === "string");
      }
      if (typeof detail.message === "string" && detail.message.trim()) {
        message = detail.message.trim();
      }
    } else if (typeof payload.message === "string" && payload.message.trim()) {
      message = payload.message.trim();
    }
  }

  if (!message) {
    if (status === 401) message = "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.";
    else if (status === 403) message = "Bạn không có quyền thực hiện thao tác này.";
    else if (status === 404) message = "Không tìm thấy dữ liệu hoặc chức năng chưa được kích hoạt trên máy chủ.";
    else if (status === 409) message = "Dữ liệu xung đột hoặc trạng thái đã thay đổi.";
    else if (status === 413) message = "Tệp tải lên vượt quá dung lượng cho phép.";
    else if (status === 422) message = "Dữ liệu nhập chưa đúng định dạng hoặc quy tắc nghiệp vụ.";
    else if (status === 429) {
      message = retryAfterSec
        ? `Thao tác quá nhanh hoặc đã hết lượt hỗ trợ. Vui lòng thử lại sau ${retryAfterSec} giây.`
        : "Thao tác quá nhanh hoặc đã đạt giới hạn lượt trong ngày.";
    } else if (status === 501) message = "Chức năng đang phát triển, chưa được kích hoạt trên máy chủ.";
    else if (status === 503) message = "Dịch vụ tạm thời chưa sẵn sàng.";
    else if (status >= 500) message = "Lỗi máy chủ nội bộ. Vui lòng thử lại sau.";
    else message = `Yêu cầu thất bại (HTTP ${status}).`;
  }

  return { message, errors, errorCode, fieldPaths };
}

export async function apiRequest(path, options = {}) {
  const {
    method = "GET",
    query = null,
    body = undefined,
    auth = true,
    headers = {},
    timeoutMs = DEFAULT_TIMEOUT_MS,
    signal = null,
    suppressUnauthorizedHook = false,
    responseType = "json",
    expectShape = null,
    allowNoContent = false,
  } = options;

  const url = buildUrl(path, query);
  const reqHeaders = new Headers(headers);

  if (responseType === "json" && !reqHeaders.has("Accept")) {
    reqHeaders.set("Accept", "application/json");
  }

  const capturedToken = auth && clientConfig.getToken ? clientConfig.getToken() : null;
  if (capturedToken) {
    reqHeaders.set("Authorization", `Bearer ${capturedToken}`);
  }

  let fetchBody = undefined;
  if (body !== undefined && body !== null) {
    if (body instanceof FormData) {
      fetchBody = body;
      reqHeaders.delete("Content-Type");
    } else if (typeof body === "string") {
      fetchBody = body;
      if (!reqHeaders.has("Content-Type")) {
        reqHeaders.set("Content-Type", "application/json");
      }
    } else {
      fetchBody = JSON.stringify(body);
      if (!reqHeaders.has("Content-Type")) {
        reqHeaders.set("Content-Type", "application/json");
      }
    }
  }

  const controller = new AbortController();
  let timedOut = false;
  let timeoutReject = null;

  const timeoutPromise = new Promise((_, reject) => {
    timeoutReject = reject;
  });

  const timerId = setTimeout(() => {
    timedOut = true;
    controller.abort();
    if (timeoutReject) {
      timeoutReject(new ApiError("Hết thời gian chờ phản hồi từ máy chủ (bao gồm đọc dữ liệu).", { status: 0, code: "TIMEOUT" }));
    }
  }, timeoutMs);

  const onExternalAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) {
      clearTimeout(timerId);
      throw new ApiError("Yêu cầu đã bị hủy.", { status: 0, code: "ABORTED" });
    }
    signal.addEventListener("abort", onExternalAbort, { once: true });
  }

  const executeAndRead = async () => {
    const response = await fetch(url, {
      method,
      headers: reqHeaders,
      body: fetchBody,
      signal: controller.signal,
    });

    if (response.status === 401) {
      const currentToken = clientConfig.getToken ? clientConfig.getToken() : null;
      if (
        !suppressUnauthorizedHook &&
        capturedToken &&
        currentToken === capturedToken &&
        typeof clientConfig.onUnauthorized === "function"
      ) {
        clientConfig.onUnauthorized();
      }
    }

    if (response.status === 204) {
      if (allowNoContent) return null;
      throw new ApiError("Máy chủ trả về HTTP 204 không có dữ liệu kết quả hợp lệ.", {
        status: 204,
        code: "MALFORMED_JSON",
      });
    }

    if (!response.ok) {
      const retryHeader = response.headers.get("Retry-After");
      const retryAfterSec = retryHeader && /^\d+$/.test(retryHeader.trim()) ? Number.parseInt(retryHeader.trim(), 10) : null;
      let errorPayload = null;
      try {
        const contentType = response.headers.get("content-type") || "";
        if (contentType.includes("application/json")) {
          errorPayload = await response.json();
        } else {
          const text = await response.text();
          if (text) errorPayload = { detail: text.slice(0, 300) };
        }
      } catch (readErr) {
        if (timedOut) {
          throw new ApiError("Hết thời gian chờ đọc nội dung phản hồi lỗi từ máy chủ.", { status: 0, code: "TIMEOUT" });
        }
        if (readErr && readErr.name === "AbortError") {
          throw new ApiError("Yêu cầu đã bị hủy.", { status: 0, code: "ABORTED" });
        }
        errorPayload = null;
      }

      const { message, errors, errorCode, fieldPaths } = extractFastApiError(errorPayload, response.status, retryAfterSec);
      throw new ApiError(message, {
        status: response.status,
        code: `HTTP_${response.status}`,
        errorCode,
        fieldPaths,
        detail: errorPayload?.detail ?? null,
        errors,
        retryAfterSec,
      });
    }

    if (responseType === "blob") {
      return await response.blob();
    }
    if (responseType === "text") {
      return await response.text();
    }

    const rawText = await response.text();
    if (!rawText || !rawText.trim()) {
      throw new ApiError("Máy chủ trả về phản hồi rỗng không đúng định dạng JSON.", {
        status: response.status,
        code: "MALFORMED_JSON",
      });
    }

    let parsed;
    try {
      parsed = JSON.parse(rawText);
    } catch {
      throw new ApiError("Phản hồi từ máy chủ không đúng định dạng JSON.", {
        status: response.status,
        code: "MALFORMED_JSON",
      });
    }
    if (expectShape === "array" && !Array.isArray(parsed)) {
      throw new ApiError("Phản hồi danh sách từ máy chủ không đúng định dạng mảng.", {
        status: response.status,
        code: "MALFORMED_JSON",
      });
    }
    if (expectShape === "object" && (!parsed || typeof parsed !== "object" || Array.isArray(parsed))) {
      throw new ApiError("Phản hồi đối tượng từ máy chủ không đúng cấu trúc.", {
        status: response.status,
        code: "MALFORMED_JSON",
      });
    }
    return parsed;
  };

  try {
    return await Promise.race([executeAndRead(), timeoutPromise]);
  } catch (err) {
    if (err instanceof ApiError) {
      throw err;
    }
    if (timedOut) {
      throw new ApiError("Hết thời gian chờ phản hồi từ máy chủ.", { status: 0, code: "TIMEOUT" });
    }
    if (err && err.name === "AbortError") {
      throw new ApiError("Yêu cầu đã bị hủy.", { status: 0, code: "ABORTED" });
    }
    throw new ApiError("Không thể kết nối tới máy chủ. Vui lòng kiểm tra mạng.", {
      status: 0,
      code: "NETWORK_ERROR",
    });
  } finally {
    clearTimeout(timerId);
    if (signal) {
      signal.removeEventListener("abort", onExternalAbort);
    }
  }
}

export function validateResultOut(data, expectedCommitmentId = null) {
  const isPosInt = (v) => typeof v === "number" && Number.isSafeInteger(v) && v > 0;
  const isNonNegInt = (v) => typeof v === "number" && Number.isSafeInteger(v) && v >= 0;
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    throw new ApiError("Phản hồi ResultOut không phải đối tượng JSON hợp lệ.", { status: 200, code: "MALFORMED_JSON" });
  }
  if (!isPosInt(data.commitment_id)) {
    throw new ApiError("Phản hồi ResultOut thiếu commitment_id hợp lệ.", { status: 200, code: "MALFORMED_JSON" });
  }
  if (expectedCommitmentId !== null && data.commitment_id !== Number(expectedCommitmentId)) {
    throw new ApiError("Phản hồi ResultOut trả về sai commitment_id.", { status: 200, code: "MALFORMED_JSON" });
  }
  if (
    !isPosInt(data.run_id) ||
    !isPosInt(data.lot_id) ||
    !isPosInt(data.request_line_id) ||
    typeof data.item_type_id !== "string" ||
    !data.item_type_id.trim() ||
    !isPosInt(data.quantity) ||
    !isNonNegInt(data.received_quantity) ||
    !isNonNegInt(data.cancelled_quantity) ||
    !isNonNegInt(data.reserved_quantity) ||
    data.received_quantity + data.cancelled_quantity + data.reserved_quantity !== data.quantity ||
    !(data.ready_at === null || typeof data.ready_at === "string")
  ) {
    throw new ApiError("Phản hồi ResultOut không khớp schema hoặc bất biến số lượng.", {
      status: 200,
      code: "MALFORMED_JSON",
    });
  }
  return data;
}

export const api = {
  request: apiRequest,
  get: (path, options = {}) => apiRequest(path, { ...options, method: "GET" }),
  post: (path, body, options = {}) => apiRequest(path, { ...options, method: "POST", body }),
  patch: (path, body, options = {}) => apiRequest(path, { ...options, method: "PATCH", body }),

  // Health & Auth (G1)
  health: (options = {}) => apiRequest("/health", { ...options, method: "GET", auth: false }),
  register: (payload, options = {}) =>
    apiRequest("/auth/register", { ...options, method: "POST", body: payload, auth: false }),
  login: (credentials, passwordArg, options = {}) => {
    const body =
      typeof credentials === "object" && credentials !== null
        ? credentials
        : { username: credentials, password: passwordArg };
    return apiRequest("/auth/login", { ...options, method: "POST", body, auth: false });
  },
  getMe: (options = {}) => apiRequest("/auth/me", { ...options, method: "GET" }),
  logout: (options = {}) => apiRequest("/auth/logout", { ...options, method: "POST", allowNoContent: true }),

  // Catalog & AI (G2)
  getCatalog: (qOrOptions = {}, maybeOptions = {}) => {
    if (typeof qOrOptions === "string") {
      return apiRequest("/catalog", { ...maybeOptions, method: "GET", query: { q: qOrOptions }, auth: false });
    }
    const { q, ...rest } = qOrOptions || {};
    return apiRequest("/catalog", { ...rest, method: "GET", query: { q }, auth: false });
  },
  getCatalogVersion: (options = {}) =>
    apiRequest("/catalog/version", { ...options, method: "GET", auth: false }),
  lookupCatalog: (q, limit = 8, options = {}) =>
    apiRequest("/catalog/lookup", { ...options, method: "GET", query: { q, limit }, auth: false }),
  getCatalogFields: (itemTypeId, mode = "donation", options = {}) =>
    apiRequest(`/catalog/${encodeURIComponent(itemTypeId)}/fields`, {
      ...options,
      method: "GET",
      query: { mode },
      auth: false,
    }),
  aiParse: (payload, options = {}) =>
    apiRequest("/ai/parse", { ...options, method: "POST", body: payload, timeoutMs: 35000 }),

  // Donor & Inventory (G3)
  createDonation: (payload, options = {}) =>
    apiRequest("/donations", { ...options, method: "POST", body: payload }),
  listDonations: (options = {}) => apiRequest("/donations", { ...options, method: "GET", expectShape: "array" }),
  getDonation: (formId, options = {}) =>
    apiRequest(`/donations/${encodeURIComponent(formId)}`, { ...options, method: "GET" }),
  updateDonation: (formId, payload, options = {}) =>
    apiRequest(`/donations/${encodeURIComponent(formId)}`, { ...options, method: "PATCH", body: payload }),
  uploadDonationImage: (formId, lineId, file, meta = {}, options = {}) => {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("consent", meta.consent ? "true" : "false");
    if (meta.expectedRevision !== undefined && meta.expectedRevision !== null) {
      formData.append("expected_revision", String(meta.expectedRevision));
    }
    return apiRequest(
      `/donations/${encodeURIComponent(formId)}/lines/${encodeURIComponent(lineId)}/images`,
      { ...options, method: "POST", body: formData, timeoutMs: 30000 },
    );
  },
  getDonationImageBlob: (formId, lineId, imageId, options = {}) =>
    apiRequest(
      `/donations/${encodeURIComponent(formId)}/lines/${encodeURIComponent(lineId)}/images/${encodeURIComponent(imageId)}`,
      { ...options, method: "GET", responseType: "blob" },
    ),
  submitDonation: (formId, options = {}) =>
    apiRequest(`/donations/${encodeURIComponent(formId)}/submit`, {
      ...options,
      method: "POST",
      timeoutMs: 35000,
    }),
  cancelDonation: (formId, options = {}) =>
    apiRequest(`/donations/${encodeURIComponent(formId)}/cancel`, { ...options, method: "POST" }),
  listInventory: (options = {}) => apiRequest("/inventory", { ...options, method: "GET", expectShape: "array" }),
  getLot: (lotId, options = {}) =>
    apiRequest(`/inventory/${encodeURIComponent(lotId)}`, { ...options, method: "GET" }),
  withdrawLot: (lotId, payload, options = {}) =>
    apiRequest(`/inventory/${encodeURIComponent(lotId)}/withdraw`, {
      ...options,
      method: "POST",
      body: payload,
    }),
  blockLot: (lotId, payload, options = {}) =>
    apiRequest(`/inventory/${encodeURIComponent(lotId)}/block`, {
      ...options,
      method: "POST",
      body: payload,
    }),

  // Recipient, Tokens & Queue (G4)
  createRequest: (payload, options = {}) =>
    apiRequest("/requests", { ...options, method: "POST", body: payload }),
  listRequests: (options = {}) => apiRequest("/requests", { ...options, method: "GET", expectShape: "array" }),
  getRequest: (formId, options = {}) =>
    apiRequest(`/requests/${encodeURIComponent(formId)}`, { ...options, method: "GET" }),
  updateRequest: (formId, payload, options = {}) =>
    apiRequest(`/requests/${encodeURIComponent(formId)}`, { ...options, method: "PATCH", body: payload }),
  submitRequest: (formId, options = {}) =>
    apiRequest(`/requests/${encodeURIComponent(formId)}/submit`, {
      ...options,
      method: "POST",
      timeoutMs: 35000,
    }),
  cancelRequest: (formId, options = {}) =>
    apiRequest(`/requests/${encodeURIComponent(formId)}/cancel`, { ...options, method: "POST" }),
  getTokens: (options = {}) => apiRequest("/tokens", { ...options, method: "GET", expectShape: "object" }),
  listQueue: (options = {}) => apiRequest("/queue", { ...options, method: "GET", expectShape: "array" }),

  // Allocation Engine (G5)
  getSnapshot: (options = {}) =>
    apiRequest("/allocation/snapshot", { ...options, method: "GET", expectShape: "object" }),
  createRun: (payload, options = {}) =>
    apiRequest("/allocation/runs", { ...options, method: "POST", body: payload, timeoutMs: 35000 }),
  listRuns: (query = { limit: 100, offset: 0 }, options = {}) =>
    apiRequest("/allocation/runs", { ...options, method: "GET", query }),
  getRun: (runId, options = {}) =>
    apiRequest(`/allocation/runs/${encodeURIComponent(runId)}`, { ...options, method: "GET" }),
  getRunContext: (runId, options = {}) =>
    apiRequest(`/allocation/runs/${encodeURIComponent(runId)}/context`, { ...options, method: "GET" }),
  compareAllocation: (alpha = 0.5, options = {}) =>
    apiRequest("/allocation/compare", {
      ...options,
      method: "GET",
      query: { alpha },
      // B and C each have a separate 30s server solve budget. Leave room
      // for both sequential solves and response encoding; retain cancellation.
      timeoutMs: 70000,
    }),

  // Admin Review, Decision, Results, Handover & Reconciliation (G6)
  listAdminDonationReviews: (options = {}) =>
    apiRequest("/admin/reviews/donations", { ...options, method: "GET" }),
  getAdminDonationReview: (formId, options = {}) =>
    apiRequest(`/admin/reviews/donations/${encodeURIComponent(formId)}`, { ...options, method: "GET" }),
  reviewDonation: (formId, payload, options = {}) =>
    apiRequest(`/admin/reviews/donations/${encodeURIComponent(formId)}`, {
      ...options,
      method: "POST",
      body: payload,
    }),
  listAdminRequestReviews: (options = {}) =>
    apiRequest("/admin/reviews/requests", { ...options, method: "GET" }),
  getAdminRequestReview: (formId, options = {}) =>
    apiRequest(`/admin/reviews/requests/${encodeURIComponent(formId)}`, { ...options, method: "GET" }),
  reviewRequest: (formId, payload, options = {}) =>
    apiRequest(`/admin/reviews/requests/${encodeURIComponent(formId)}`, {
      ...options,
      method: "POST",
      body: payload,
    }),
  getReviewAssessment: (kind, formId, options = {}) =>
    apiRequest(`/admin/reviews/${encodeURIComponent(kind)}/${encodeURIComponent(formId)}/assessment`, {
      ...options,
      method: "GET",
    }),
  decideRun: (runId, payload, options = {}) =>
    apiRequest(`/admin/allocation/runs/${encodeURIComponent(runId)}/decision`, {
      ...options,
      method: "POST",
      body: payload,
    }),
  getResults: (options = {}) => apiRequest("/results", { ...options, method: "GET", expectShape: "array" }),
  handoverAction: async (commitmentId, action, payload, options = {}) => {
    const { mode, ...restOptions } = options;
    const path =
      action === "cancel"
        ? `/admin/commitments/${encodeURIComponent(commitmentId)}/cancel`
        : `/commitments/${encodeURIComponent(commitmentId)}/${encodeURIComponent(action)}`;
    const res = await apiRequest(path, {
      ...restOptions,
      method: "POST",
      query: action === "cancel" ? { mode: mode || "REALLOCATE" } : null,
      body: payload,
      expectShape: "object",
      allowNoContent: false,
    });
    return validateResultOut(res, commitmentId);
  },
  getReconciliation: (options = {}) =>
    apiRequest("/admin/reconciliation", { ...options, method: "GET", expectShape: "object" }),

  // ==================== PHASE 2 APIs (14 endpoints theo API_CONTRACT.md) ====================
  // 1. GET /api/v3/phase2/catalog/presentation
  getPhase2Presentation: (options = {}) =>
    apiRequest(`${PHASE2_BASE}/catalog/presentation`, {
      ...options,
      method: "GET",
      auth: false,
      expectShape: "object",
    }),

  // 2. GET /api/v3/phase2/admin/donations/search
  searchAdminDonations: (query = {}, options = {}) =>
    apiRequest(`${PHASE2_BASE}/admin/donations/search`, {
      ...options,
      method: "GET",
      query,
      expectShape: "object",
    }),

  // 3. GET /api/v3/phase2/admin/donations/{form_id}/intake
  getAdminDonationIntake: (formId, options = {}) =>
    apiRequest(`${PHASE2_BASE}/admin/donations/${encodeURIComponent(formId)}/intake`, {
      ...options,
      method: "GET",
      expectShape: "object",
    }),

  // 4. POST /api/v3/phase2/admin/donations/{form_id}/lines/{line_id}/count
  recordIntakeCount: (formId, lineId, payload, options = {}) =>
    apiRequest(
      `${PHASE2_BASE}/admin/donations/${encodeURIComponent(formId)}/lines/${encodeURIComponent(lineId)}/count`,
      {
        ...options,
        method: "POST",
        body: payload,
        expectShape: "object",
      },
    ),

  // 5. GET /api/v3/phase2/donations/{form_id}/intake
  getOwnerDonationIntake: (formId, options = {}) =>
    apiRequest(`${PHASE2_BASE}/donations/${encodeURIComponent(formId)}/intake`, {
      ...options,
      method: "GET",
      expectShape: "object",
    }),

  // 6. GET /api/v3/phase2/notices
  listNotices: (query = {}, options = {}) =>
    apiRequest(`${PHASE2_BASE}/notices`, {
      ...options,
      method: "GET",
      query,
      expectShape: "object",
    }),

  // 7. POST /api/v3/phase2/notices/{notice_id}/read
  markNoticeRead: (noticeId, options = {}) =>
    apiRequest(`${PHASE2_BASE}/notices/${encodeURIComponent(noticeId)}/read`, {
      ...options,
      method: "POST",
      expectShape: "object",
    }),

  // 8. GET /api/v3/phase2/me/reasons
  listOwnerReasons: (query = {}, options = {}) =>
    apiRequest(`${PHASE2_BASE}/me/reasons`, {
      ...options,
      method: "GET",
      query,
      expectShape: "object",
    }),

  // 9. GET /api/v3/phase2/admin/reasons
  listAdminReasons: (query = {}, options = {}) =>
    apiRequest(`${PHASE2_BASE}/admin/reasons`, {
      ...options,
      method: "GET",
      query,
      expectShape: "object",
    }),

  // 10. GET /api/v3/phase2/admin/reports
  getAdminReports: (query = {}, options = {}) =>
    apiRequest(`${PHASE2_BASE}/admin/reports`, {
      ...options,
      method: "GET",
      query,
      expectShape: "object",
    }),

  // 11. GET /api/v3/phase2/admin/reports/export
  exportAdminReports: (query = {}, options = {}) =>
    apiRequest(`${PHASE2_BASE}/admin/reports/export`, {
      ...options,
      method: "GET",
      query,
      responseType: options.responseType || "blob",
    }),

  // 12. POST /api/v3/phase2/ai/parse
  aiParsePhase2: (payload, options = {}) =>
    apiRequest(`${PHASE2_BASE}/ai/parse`, {
      ...options,
      method: "POST",
      body: payload,
      timeoutMs: 35000,
      expectShape: "object",
    }),

  // 13. GET /api/v3/phase2/ai/allowance
  getAiAllowance: (options = {}) =>
    apiRequest(`${PHASE2_BASE}/ai/allowance`, {
      ...options,
      method: "GET",
      expectShape: "object",
    }),

  // 14. GET /api/v3/phase2/admin/ai/usage
  getAdminAiUsage: (query = {}, options = {}) =>
    apiRequest(`${PHASE2_BASE}/admin/ai/usage`, {
      ...options,
      method: "GET",
      query,
      expectShape: "object",
    }),
};

export default api;
