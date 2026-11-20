window.ApiClient = (function () {
  /**
   * CÔNG TẮC NỐI BACKEND THEO TỪNG CỤM:
   * Đã bật toàn bộ các cụm sang chế độ live.
   */
  const LIVE_MODULES = {
    items: true,
    donations: true,
    requests: true,
    allocations: true,
    ai: true,
  };

  // Chỉ áp dụng timeout cho AI parse (không lưu dữ liệu xuống DB)
  const AI_PARSE_TIMEOUT_MS = 25000;

  class ApiError extends Error {
    constructor(status, message, detail = null) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.detail = detail;
    }
  }

  /**
   * Kiểm tra chặt schema phản hồi danh sách:
   * - Phải là object thuần (không null, không phải mảng)
   * - data.items phải là mảng (Array.isArray)
   * - data.total phải là số nguyên không âm hợp lệ
   * Không dùng `|| []` để che lỗi schema; ném lỗi rõ để UI hiển thị.
   */
  function requireItems(data, source = "") {
    const isPlainObject =
      data !== null && typeof data === "object" && !Array.isArray(data);
    const hasValidItems = isPlainObject && Array.isArray(data.items);
    const hasValidTotal =
      isPlainObject &&
      typeof data.total === "number" &&
      Number.isInteger(data.total) &&
      data.total >= 0;

    if (!isPlainObject || !hasValidItems || !hasValidTotal) {
      const label = source ? ` (${source})` : "";
      throw new ApiError(
        500,
        "Không tải được danh sách dữ liệu.",
        { code: "INVALID_LIST_SCHEMA", source: source || null }
      );
    }

    return data;
  }

  /**
   * Gửi HTTP request chung:
   * - Không mặc định áp dụng timeout hay auto-retry (đặc biệt cho POST tạo phiếu/chạy phân bổ vì request có thể đã commit).
   * - Chỉ kích hoạt AbortController/timeout khi caller truyền `timeoutMs` (ví dụ: AI parse).
   */
  async function request(path, options = {}) {
    const {
      timeoutMs = null,
      signal: externalSignal,
      headers,
      ...restOptions
    } = options;

    let controller = null;
    let timerId = null;
    let timedOut = false;
    let onExternalAbort = null;

    if (typeof timeoutMs === "number" && timeoutMs > 0) {
      controller = new AbortController();
      timerId = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, timeoutMs);

      if (externalSignal) {
        if (externalSignal.aborted) {
          controller.abort();
        } else {
          onExternalAbort = () => controller.abort();
          externalSignal.addEventListener("abort", onExternalAbort, {
            once: true,
          });
        }
      }
    }

    const config = {
      ...restOptions,
      headers: { "Content-Type": "application/json", ...(headers || {}) },
      signal: controller ? controller.signal : externalSignal,
    };

    let response;
    let rawText = "";
    try {
      response = await fetch(path, config);

      // HTTP 204 (DELETE mềm): không có thân JSON -> tuyệt đối không gọi .json()
      if (response.status === 204) {
        return { status: 204, data: null };
      }

      rawText = await response.text();
    } catch (err) {
      if (err && err.name === "AbortError") {
        if (timedOut) {
          throw new ApiError(
            408,
            "Yêu cầu xử lý quá thời gian chờ. Dữ liệu trên biểu mẫu vẫn được giữ nguyên.",
            { code: "TIMEOUT", aborted: true }
          );
        }
        throw new ApiError(
          0,
          "Yêu cầu đã bị hủy. Dữ liệu trên biểu mẫu vẫn được giữ nguyên.",
          { code: "ABORTED", aborted: true }
        );
      }
      throw new ApiError(
        0,
        "Không thể kết nối máy chủ. Dữ liệu trên biểu mẫu vẫn được giữ nguyên.",
        { code: "NETWORK_ERROR" }
      );
    } finally {
      if (timerId !== null) clearTimeout(timerId);
      if (externalSignal && onExternalAbort) {
        externalSignal.removeEventListener("abort", onExternalAbort);
      }
    }

    let payload = null;
    let isValidJson = false;
    if (rawText.trim() !== "") {
      try {
        payload = JSON.parse(rawText);
        isValidJson = true;
      } catch {
        isValidJson = false;
      }
    }

    if (!response.ok) {
      const serverMsg =
        (isValidJson &&
          payload &&
          typeof payload === "object" &&
          typeof payload.detail === "string" &&
          payload.detail) ||
        (isValidJson &&
          payload &&
          typeof payload === "object" &&
          typeof payload.message === "string" &&
          payload.message) ||
        defaultErrorMessage(response.status);
      throw new ApiError(
        response.status,
        serverMsg,
        isValidJson && payload && typeof payload === "object"
          ? payload.detail ?? null
          : null
      );
    }

    // Kiểm tra response JSON hợp lệ cho mọi API có body (ngoài 204)
    if (!isValidJson || payload === null) {
      throw new ApiError(
        response.status,
        "Không đọc được dữ liệu từ máy chủ.",
        { code: "INVALID_JSON" }
      );
    }

    return { status: response.status, data: payload };
  }

  function defaultErrorMessage(status) {
    if (status === 404) return "Không tìm thấy dữ liệu yêu cầu.";
    if (status === 409)
      return "Lô đồ đang thuộc phương án phân bổ hiện hành.";
    if (status === 422)
      return "Dữ liệu nhập chưa hợp lệ. Vui lòng kiểm tra các trường được đánh dấu.";
    if (status >= 500)
      return "Hệ thống đang gặp sự cố tạm thời. Vui lòng thử lại sau.";
    return "Không thực hiện được yêu cầu. Vui lòng thử lại.";
  }

  function notConnectedError(moduleName) {
    return new ApiError(
      0,
      "Chức năng này tạm thời chưa khả dụng."
    );
  }

  return {
    LIVE_MODULES,
    AI_PARSE_TIMEOUT_MS,
    ApiError,
    requireItems,

    // --- KHO ĐỒ ẢO (Items) ---
    async listItems(params = {}) {
      if (!LIVE_MODULES.items) throw notConnectedError("items");
      const qs = new URLSearchParams();
      Object.entries(params).forEach(([k, v]) => {
        if (v !== undefined && v !== null && String(v).trim() !== "") {
          qs.set(k, v);
        }
      });
      const query = qs.toString() ? `?${qs.toString()}` : "";
      const res = await request(`/api/items/${query}`);
      return { status: res.status, data: requireItems(res.data, "/api/items/") };
    },
    async createItem(body) {
      if (!LIVE_MODULES.items) throw notConnectedError("items");
      return request("/api/items/", {
        method: "POST",
        body: JSON.stringify(body),
      });
    },
    async updateItem(itemId, body) {
      if (!LIVE_MODULES.items) throw notConnectedError("items");
      return request(`/api/items/${encodeURIComponent(itemId)}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      });
    },
    async deleteItem(itemId) {
      if (!LIVE_MODULES.items) throw notConnectedError("items");
      return request(`/api/items/${encodeURIComponent(itemId)}`, {
        method: "DELETE",
      });
    },

    // --- PHIẾU QUYÊN GÓP (TV1) ---
    async listDonations() {
      if (!LIVE_MODULES.donations) throw notConnectedError("donations");
      const res = await request("/api/donations/");
      return {
        status: res.status,
        data: requireItems(res.data, "/api/donations/"),
      };
    },
    async getDonation(id) {
      if (!LIVE_MODULES.donations) throw notConnectedError("donations");
      return request(`/api/donations/${encodeURIComponent(id)}`);
    },
    async createDonation(body) {
      if (!LIVE_MODULES.donations) throw notConnectedError("donations");
      return request("/api/donations/", {
        method: "POST",
        body: JSON.stringify(body),
      });
    },

    // --- PHIẾU YÊU CẦU (TV2) ---
    async listRequests() {
      if (!LIVE_MODULES.requests) throw notConnectedError("requests");
      const res = await request("/api/requests/");
      return {
        status: res.status,
        data: requireItems(res.data, "/api/requests/"),
      };
    },
    async getRequest(id) {
      if (!LIVE_MODULES.requests) throw notConnectedError("requests");
      return request(`/api/requests/${encodeURIComponent(id)}`);
    },
    async createRequest(body) {
      if (!LIVE_MODULES.requests) throw notConnectedError("requests");
      return request("/api/requests/", {
        method: "POST",
        body: JSON.stringify(body),
      });
    },

    // --- PHÂN BỔ FCFS & LỊCH SỬ (TV4 + TV3) ---
    async getCurrentAllocation() {
      if (!LIVE_MODULES.allocations) throw notConnectedError("allocations");
      return request("/api/allocations/current");
    },
    async runAllocation() {
      if (!LIVE_MODULES.allocations) throw notConnectedError("allocations");
      return request("/api/allocations/run", {
        method: "POST",
        body: JSON.stringify({ algorithm: "FCFS" }),
      });
    },
    async listAllocationRuns() {
      if (!LIVE_MODULES.allocations) throw notConnectedError("allocations");
      const res = await request("/api/allocations/runs");
      return {
        status: res.status,
        data: requireItems(res.data, "/api/allocations/runs"),
      };
    },
    async getAllocationRun(id) {
      if (!LIVE_MODULES.allocations) throw notConnectedError("allocations");
      return request(`/api/allocations/runs/${encodeURIComponent(id)}`);
    },

    // --- TRỢ LÝ AI NHẬP LIỆU (TV5) ---
    async parseWithAI(mode, text, options = {}) {
      if (!LIVE_MODULES.ai) throw notConnectedError("ai");
      return request("/api/ai/parse", {
        method: "POST",
        body: JSON.stringify({ mode, text }),
        timeoutMs: options.timeoutMs ?? AI_PARSE_TIMEOUT_MS,
        signal: options.signal,
      });
    },
  };
})();