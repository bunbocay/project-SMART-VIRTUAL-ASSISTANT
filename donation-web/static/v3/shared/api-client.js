/**
 * Shared API Client cho F6U V3 (/api/v3).
 */
const API_BASE = "/api/v3";
const DEFAULT_TIMEOUT_MS = 15000;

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
    this.detail = opts.detail ?? null;
    this.errors = opts.errors ?? [];
  }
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

function extractFastApiError(payload, status) {
  const errors = [];
  let message = "";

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
    } else if (detail && typeof detail === "object" && typeof detail.message === "string") {
      message = detail.message;
    } else if (typeof payload.message === "string" && payload.message.trim()) {
      message = payload.message.trim();
    }
  }

  if (!message) {
    if (status === 401) message = "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.";
    else if (status === 403) message = "Bạn không có quyền thực hiện thao tác này.";
    else if (status === 404) message = "Không tìm thấy dữ liệu yêu cầu.";
    else if (status === 409) message = "Dữ liệu xung đột hoặc trạng thái đã thay đổi.";
    else if (status === 422) message = "Dữ liệu nhập chưa đúng định dạng yêu cầu.";
    else if (status === 429) message = "Thao tác quá nhanh. Vui lòng thử lại sau ít phút.";
    else if (status === 501) message = "Chức năng đang phát triển, chưa thể sử dụng.";
    else if (status >= 500) message = "Lỗi máy chủ nội bộ. Vui lòng thử lại sau.";
    else message = `Yêu cầu thất bại (HTTP ${status}).`;
  }

  return { message, errors };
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
  } = options;

  const url = buildUrl(path, query);
  const reqHeaders = new Headers(headers);

  if (responseType === "json" && !reqHeaders.has("Accept")) {
    reqHeaders.set("Accept", "application/json");
  }

  if (auth) {
    const token = clientConfig.getToken ? clientConfig.getToken() : null;
    if (token) {
      reqHeaders.set("Authorization", `Bearer ${token}`);
    }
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
  const timerId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const onExternalAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) {
      clearTimeout(timerId);
      throw new ApiError("Yêu cầu đã bị hủy.", { status: 0, code: "ABORTED" });
    }
    signal.addEventListener("abort", onExternalAbort, { once: true });
  }

  let response;
  try {
    response = await fetch(url, {
      method,
      headers: reqHeaders,
      body: fetchBody,
      signal: controller.signal,
    });
  } catch (err) {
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

  if (response.status === 401 && !suppressUnauthorizedHook && typeof clientConfig.onUnauthorized === "function") {
    clientConfig.onUnauthorized();
  }

  if (response.status === 204) {
    return null;
  }

  if (!response.ok) {
    let errorPayload = null;
    try {
      const contentType = response.headers.get("content-type") || "";
      if (contentType.includes("application/json")) {
        errorPayload = await response.json();
      } else {
        const text = await response.text();
        if (text) errorPayload = { detail: text.slice(0, 300) };
      }
    } catch {
      errorPayload = null;
    }

    const { message, errors } = extractFastApiError(errorPayload, response.status);
    throw new ApiError(message, {
      status: response.status,
      code: `HTTP_${response.status}`,
      detail: errorPayload?.detail ?? null,
      errors,
    });
  }

  if (responseType === "blob") {
    return response.blob();
  }

  const rawText = await response.text();
  if (!rawText) {
    return null;
  }

  try {
    return JSON.parse(rawText);
  } catch {
    throw new ApiError("Phản hồi từ máy chủ không đúng định dạng JSON.", {
      status: response.status,
      code: "MALFORMED_JSON",
    });
  }
}

export const api = {
  request: apiRequest,
  get: (path, options = {}) => apiRequest(path, { ...options, method: "GET" }),
  post: (path, body, options = {}) => apiRequest(path, { ...options, method: "POST", body }),
  patch: (path, body, options = {}) => apiRequest(path, { ...options, method: "PATCH", body }),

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
  logout: (options = {}) => apiRequest("/auth/logout", { ...options, method: "POST" }),

  getCatalog: (qOrOptions = {}, maybeOptions = {}) => {
    if (typeof qOrOptions === "string") {
      return apiRequest("/catalog", { ...maybeOptions, method: "GET", query: { q: qOrOptions }, auth: false });
    }
    const { q, ...rest } = qOrOptions || {};
    return apiRequest("/catalog", { ...rest, method: "GET", query: { q }, auth: false });
  },
  aiParse: (payload, options = {}) =>
    apiRequest("/ai/parse", { ...options, method: "POST", body: payload }),

  createDonation: (payload, options = {}) =>
    apiRequest("/donations", { ...options, method: "POST", body: payload }),
  listDonations: (options = {}) => apiRequest("/donations", { ...options, method: "GET" }),
  getDonation: (formId, options = {}) =>
    apiRequest(`/donations/${encodeURIComponent(formId)}`, { ...options, method: "GET" }),
  updateDonation: (formId, payload, options = {}) =>
    apiRequest(`/donations/${encodeURIComponent(formId)}`, { ...options, method: "PATCH", body: payload }),
  uploadDonationImage: (formId, lineId, file, options = {}) => {
    const formData = new FormData();
    formData.append("file", file);
    return apiRequest(
      `/donations/${encodeURIComponent(formId)}/lines/${encodeURIComponent(lineId)}/images`,
      { ...options, method: "POST", body: formData },
    );
  },
  getDonationImageBlob: (formId, lineId, imageId, options = {}) =>
    apiRequest(
      `/donations/${encodeURIComponent(formId)}/lines/${encodeURIComponent(lineId)}/images/${encodeURIComponent(imageId)}`,
      { ...options, method: "GET", responseType: "blob" },
    ),
  submitDonation: (formId, options = {}) =>
    apiRequest(`/donations/${encodeURIComponent(formId)}/submit`, { ...options, method: "POST" }),
  cancelDonation: (formId, options = {}) =>
    apiRequest(`/donations/${encodeURIComponent(formId)}/cancel`, { ...options, method: "POST" }),
  listInventory: (options = {}) => apiRequest("/inventory", { ...options, method: "GET" }),
  getLot: (lotId, options = {}) =>
    apiRequest(`/inventory/${encodeURIComponent(lotId)}`, { ...options, method: "GET" }),

  createRequest: (payload, options = {}) =>
    apiRequest("/requests", { ...options, method: "POST", body: payload }),
  listRequests: (options = {}) => apiRequest("/requests", { ...options, method: "GET" }),
  getRequest: (formId, options = {}) =>
    apiRequest(`/requests/${encodeURIComponent(formId)}`, { ...options, method: "GET" }),
  updateRequest: (formId, payload, options = {}) =>
    apiRequest(`/requests/${encodeURIComponent(formId)}`, { ...options, method: "PATCH", body: payload }),
  submitRequest: (formId, options = {}) =>
    apiRequest(`/requests/${encodeURIComponent(formId)}/submit`, { ...options, method: "POST" }),
  cancelRequest: (formId, options = {}) =>
    apiRequest(`/requests/${encodeURIComponent(formId)}/cancel`, { ...options, method: "POST" }),
  getTokens: (options = {}) => apiRequest("/tokens", { ...options, method: "GET" }),
  listQueue: (options = {}) => apiRequest("/queue", { ...options, method: "GET" }),

  getSnapshot: (options = {}) =>
    apiRequest("/allocation/snapshot", { ...options, method: "GET" }),
  createRun: (payload, options = {}) =>
    apiRequest("/allocation/runs", { ...options, method: "POST", body: payload }),
  listRuns: (options = {}) => apiRequest("/allocation/runs", { ...options, method: "GET" }),
  getRun: (runId, options = {}) =>
    apiRequest(`/allocation/runs/${encodeURIComponent(runId)}`, { ...options, method: "GET" }),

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
  decideRun: (runId, payload, options = {}) =>
    apiRequest(`/admin/allocation/runs/${encodeURIComponent(runId)}/decision`, {
      ...options,
      method: "POST",
      body: payload,
    }),
  getResults: (options = {}) => apiRequest("/results", { ...options, method: "GET" }),
  handoverAction: (commitmentId, action, payload, options = {}) => {
    const endpoint =
      action === "cancel"
        ? `/admin/commitments/${encodeURIComponent(commitmentId)}/cancel`
        : `/commitments/${encodeURIComponent(commitmentId)}/${encodeURIComponent(action)}`;
    return apiRequest(endpoint, { ...options, method: "POST", body: payload });
  },
};

export default api;