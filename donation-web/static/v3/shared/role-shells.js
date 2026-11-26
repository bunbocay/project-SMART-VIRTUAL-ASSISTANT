/**
 * Vỏ giao diện theo vai trò + tích hợp sẵn API thật đang hoạt động (Catalog, Admin Snapshot).
 * Các route còn 501 hiển thị trạng thái trung thực và giữ container slot cho G2–G6 gắn module.
 */
import { api, ApiError } from "./api-client.js";
import { clear, el, formatDateTimeVN, formatNumberVN } from "./dom.js";
import { UNIT_LABELS } from "./status.js";

function pageHeader(title, subtitle, actionNodes = []) {
  return el(
    "div",
    { className: "page-header" },
    el("div", {}, el("h1", {}, title), subtitle ? el("p", { className: "muted prose-limit", style: "margin:0" }, subtitle) : null),
    actionNodes.length ? el("div", { className: "page-header-actions" }, actionNodes) : null,
  );
}

function honestModuleSlot({ slotId, ownerLabel, endpointHint, description }) {
  return el(
    "section",
    { className: "card module-slot", dataset: { moduleSlot: slotId } },
    el(
      "div",
      { className: "alert alert-info", role: "status" },
      el("div", { className: "alert-title" }, `Vùng tích hợp nghiệp vụ (${ownerLabel})`),
      el("p", { style: "margin-bottom: 8px;" }, description),
      endpointHint ? el("p", { className: "small muted", style: "margin:0" }, `Endpoint hợp đồng: ${endpointHint}`) : null,
    ),
  );
}

/**
 * Thử gọi API GET thật một cách trung thực:
 * - Nếu 501: hiển thị "Chức năng đang phát triển"
 * - Nếu 200: gọi renderData(data)
 * - Nếu lỗi khác: hiển thị lỗi thật, không fallback sang mock.
 */
function liveProbeSection({ title, fetcher, renderData, signal }) {
  const box = el(
    "section",
    { className: "card" },
    el("h2", {}, title),
    el("p", { className: "muted", role: "status" }, "Đang tải dữ liệu từ máy chủ..."),
  );

  fetcher({ signal })
    .then((data) => {
      clear(box);
      box.appendChild(el("h2", {}, title));
      box.appendChild(renderData(data));
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(box);
      box.appendChild(el("h2", {}, title));
      const is501 = err instanceof ApiError && err.status === 501;
      box.appendChild(
        el(
          "div",
          { className: is501 ? "alert alert-warning" : "alert alert-danger", role: "alert" },
          el("div", { className: "alert-title" }, is501 ? "Chức năng đang phát triển (HTTP 501)" : "Không thể tải dữ liệu"),
          el("p", { style: "margin:0" }, err?.message || "Lỗi không xác định."),
        ),
      );
    });

  return box;
}

/* ==================== DONOR SHELLS ==================== */
export function renderDonorView(route, { user, signal }) {
  if (route === "dashboard") {
    return el(
      "div",
      { className: "stack" },
      pageHeader(
        `Xin chào, ${user.display_name || user.username}`,
        "Theo dõi các phiếu quyên góp và tình trạng giao nhận cá nhân của bạn.",
        [el("a", { className: "btn btn-primary", href: "#/donor/donations/new" }, "Tạo phiếu quyên góp")],
      ),
      el(
        "div",
        { className: "grid-3" },
        [
          ["Phiếu chờ xét duyệt", "Chưa có dữ liệu API", "Chờ G3 nối GET /api/v3/donations"],
          ["Phiếu đã duyệt", "Chưa có dữ liệu API", "Chỉ tính lô đã được Admin phê duyệt"],
          ["Giao nhận chờ xác nhận", "Chưa có dữ liệu API", "Chờ G6 nối GET /api/v3/results"],
        ].map(([label, val, note]) =>
          el(
            "article",
            { className: "card kpi-card" },
            el("div", { className: "kpi-label" }, label),
            el("div", { className: "kpi-value", style: "font-size: 1.15rem;" }, val),
            el("div", { className: "kpi-note" }, note),
          ),
        ),
      ),
      liveProbeSection({
        title: "Phiếu quyên góp gần nhất",
        fetcher: (opts) => api.listDonations(opts),
        signal,
        renderData: (items) => {
          if (!Array.isArray(items) || items.length === 0) {
            return el(
              "div",
              { className: "empty-state" },
              el("p", { style: "margin-bottom: 12px;" }, "Bạn chưa có phiếu quyên góp nào."),
              el("a", { className: "btn btn-primary", href: "#/donor/donations/new" }, "Tạo phiếu đầu tiên"),
            );
          }
          return el("p", {}, `Đã tải ${formatNumberVN(items.length)} phiếu từ máy chủ.`);
        },
      }),
    );
  }

  if (route === "donations/new") {
    return el(
      "div",
      { className: "stack" },
      pageHeader(
        "Tạo phiếu quyên góp",
        "Khai báo từng món vật phẩm kèm ảnh minh chứng. Quản trị viên luôn là người xét duyệt cuối cùng trước khi vật phẩm vào kho.",
        [el("a", { className: "btn btn-secondary", href: "#/donor/donations" }, "Về danh sách phiếu")],
      ),
      honestModuleSlot({
        slotId: "g3-donor-form",
        ownerLabel: "G3 + G2",
        endpointHint: "POST /api/v3/donations, POST /api/v3/donations/{form_id}/lines/{line_id}/images, POST /api/v3/donations/{form_id}/submit, POST /api/v3/ai/parse",
        description:
          "Vỏ giao diện sẵn sàng cho form nhiều dòng vật phẩm, upload ảnh minh chứng theo từng dòng và tab AI hỗ trợ điền nháp (không tự submit).",
      }),
    );
  }

  if (route === "donations") {
    return el(
      "div",
      { className: "stack" },
      pageHeader("Phiếu quyên góp của tôi", "Chỉ hiển thị các phiếu thuộc tài khoản của bạn.", [
        el("a", { className: "btn btn-primary", href: "#/donor/donations/new" }, "Tạo phiếu quyên góp"),
      ]),
      liveProbeSection({
        title: "Danh sách phiếu",
        fetcher: (opts) => api.listDonations(opts),
        signal,
        renderData: (items) =>
          Array.isArray(items) && items.length === 0
            ? el("div", { className: "empty-state" }, "Bạn chưa có phiếu quyên góp nào.")
            : el("p", {}, `Số phiếu: ${Array.isArray(items) ? items.length : 0}`),
      }),
    );
  }

  return el(
    "div",
    { className: "stack" },
    pageHeader("Kết quả & giao nhận (Donor)", "Xác nhận sẵn sàng giao cho từng dòng vật phẩm đã được phê duyệt phân bổ."),
    liveProbeSection({
      title: "Các mục đã phân bổ của bạn",
      fetcher: (opts) => api.getResults(opts),
      signal,
      renderData: (items) =>
        Array.isArray(items) && items.length === 0
          ? el("div", { className: "empty-state" }, "Chưa có kết quả phân bổ nào cho phiếu của bạn.")
          : el("p", {}, `Số kết quả: ${Array.isArray(items) ? items.length : 0}`),
    }),
  );
}

/* ==================== RECIPIENT SHELLS ==================== */
function renderCatalogExplorer(signal) {
  const searchInput = el("input", {
    id: "catalog-search",
    type: "search",
    className: "input",
    placeholder: "Tìm tên vật phẩm (ví dụ: vở, balo, giày...)",
  });
  const resultsBox = el("div", { className: "stack", style: "margin-top: 16px;" });
  const policyNote = el("div", {});

  let activeController = null;

  async function loadCatalog(queryText) {
    if (activeController) activeController.abort();
    activeController = new AbortController();
    const combinedSignal = signal;
    if (combinedSignal) {
      combinedSignal.addEventListener("abort", () => activeController.abort(), { once: true });
    }

    clear(resultsBox);
    resultsBox.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải danh mục vật phẩm..."));

    try {
      const data = await api.getCatalog(queryText, { signal: activeController.signal });
      clear(resultsBox);
      clear(policyNote);

      const items = Array.isArray(data?.items) ? data.items : [];
      if (data?.policy_status && data.policy_status !== "ACTIVE") {
        policyNote.appendChild(
          el(
            "div",
            { className: "alert alert-warning", role: "status" },
            el("div", { className: "alert-title" }, `Trạng thái chính sách danh mục: ${data.policy_status}`),
            el(
              "p",
              { style: "margin:0" },
              "Hạn mức và chi phí token đang ở trạng thái bản nháp (chờ ADR01/02 chốt), không áp dụng như chính sách chính thức.",
            ),
          ),
        );
      }

      if (items.length === 0) {
        resultsBox.appendChild(
          el(
            "div",
            { className: "empty-state" },
            "Không tìm thấy loại vật phẩm phù hợp trong danh mục hỗ trợ. Hãy thử từ khóa khác.",
          ),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        items.map((item) => {
          const unit = UNIT_LABELS[item.unit] || item.unit || "—";
          const subtypes = Array.isArray(item.subtypes) && item.subtypes.length ? item.subtypes.join(", ") : "Không phân loại phụ";
          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, item.name || item.id), el("div", { className: "small muted" }, item.id)),
            el("td", {}, item.category || "—"),
            el("td", {}, unit),
            el("td", {}, subtypes),
          );
        }),
      );

      resultsBox.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("caption", {}, `Danh mục loại vật phẩm được hỗ trợ (${formatNumberVN(items.length)} loại — không phản ánh tồn kho hiện có)`),
            el(
              "thead",
              {},
              el(
                "tr",
                {},
                el("th", { scope: "col" }, "Tên vật phẩm"),
                el("th", { scope: "col" }, "Nhóm"),
                el("th", { scope: "col" }, "Đơn vị"),
                el("th", { scope: "col" }, "Loại cụ thể (Subtype)"),
              ),
            ),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(resultsBox);
      resultsBox.appendChild(
        el("div", { className: "alert alert-danger", role: "alert" }, err?.message || "Không tải được danh mục."),
      );
    }
  }

  const searchForm = el(
    "form",
    {
      className: "password-row",
      onSubmit: (e) => {
        e.preventDefault();
        loadCatalog(searchInput.value.trim());
      },
    },
    el("label", { className: "sr-only", for: "catalog-search" }, "Tìm vật phẩm trong danh mục"),
    searchInput,
    el("button", { type: "submit", className: "btn btn-primary" }, "Tìm kiếm"),
  );

  loadCatalog("");

  return el("section", { className: "card stack" }, policyNote, searchForm, resultsBox);
}

export function renderRecipientView(route, { user, signal }) {
  if (route === "dashboard") {
    return el(
      "div",
      { className: "stack" },
      pageHeader(
        `Xin chào, ${user.display_name || user.username}`,
        "Tạo phiếu yêu cầu hỗ trợ cá nhân, xem danh mục vật phẩm và theo dõi kết quả phân bổ của bạn.",
        [
          el("a", { className: "btn btn-primary", href: "#/recipient/requests/new" }, "Tạo phiếu yêu cầu"),
          el("a", { className: "btn btn-secondary", href: "#/recipient/catalog" }, "Xem danh mục"),
        ],
      ),
      liveProbeSection({
        title: "Hạn mức hỗ trợ tháng này",
        fetcher: (opts) => api.getTokens(opts),
        signal,
        renderData: (t) =>
          el(
            "div",
            { className: "grid-3" },
            [
              ["Khả dụng", t.available],
              ["Đang giữ", t.held],
              ["Đã sử dụng", t.used],
            ].map(([label, val]) =>
              el(
                "div",
                { className: "card kpi-card" },
                el("div", { className: "kpi-label" }, label),
                el("div", { className: "kpi-value tabular-nums" }, formatNumberVN(val)),
                el("div", { className: "kpi-note" }, `Kỳ ${t.period || "—"} · Token là hạn mức vật phẩm, không phải tiền.`),
              ),
            ),
          ),
      }),
      liveProbeSection({
        title: "Phiếu yêu cầu của bạn",
        fetcher: (opts) => api.listRequests(opts),
        signal,
        renderData: (items) =>
          Array.isArray(items) && items.length === 0
            ? el("div", { className: "empty-state" }, "Bạn chưa có phiếu yêu cầu hỗ trợ nào.")
            : el("p", {}, `Số phiếu: ${Array.isArray(items) ? items.length : 0}`),
      }),
    );
  }

  if (route === "catalog") {
    return el(
      "div",
      { className: "stack" },
      pageHeader(
        "Danh mục vật phẩm hỗ trợ",
        "Đây là các loại vật phẩm hệ thống hỗ trợ tiếp nhận yêu cầu, không phải danh sách hàng đang có sẵn trong kho.",
        [el("a", { className: "btn btn-primary", href: "#/recipient/requests/new" }, "Tạo phiếu yêu cầu")],
      ),
      renderCatalogExplorer(signal),
    );
  }

  if (route === "requests/new") {
    return el(
      "div",
      { className: "stack" },
      pageHeader(
        "Tạo phiếu yêu cầu hỗ trợ",
        "Nêu ngắn gọn mục đích sử dụng và chọn từng món cần hỗ trợ. Không yêu cầu ảnh chứng minh hoàn cảnh.",
        [el("a", { className: "btn btn-secondary", href: "#/recipient/requests" }, "Về danh sách phiếu")],
      ),
      honestModuleSlot({
        slotId: "g4-recipient-form",
        ownerLabel: "G4 + G2",
        endpointHint: "POST /api/v3/requests, POST /api/v3/requests/{form_id}/submit, GET /api/v3/tokens, POST /api/v3/ai/parse",
        description:
          "Vỏ giao diện sẵn sàng cho form nhu cầu nhiều dòng, card hạn mức từ backend (không dùng số DRAFT 20 làm chính sách thật) và AI điền nháp.",
      }),
    );
  }

  if (route === "tokens") {
    return el(
      "div",
      { className: "stack" },
      pageHeader("Hạn mức hỗ trợ (Token)", "Token là hạn mức số lượng vật phẩm hỗ trợ theo tháng, không phải tiền hoặc LLM token."),
      liveProbeSection({
        title: "Chi tiết hạn mức từ máy chủ",
        fetcher: (opts) => api.getTokens(opts),
        signal,
        renderData: (t) => el("p", {}, `Kỳ ${t.period}: Khả dụng ${t.available}, Đang giữ ${t.held}, Đã dùng ${t.used}.`),
      }),
    );
  }

  if (route === "requests") {
    return el(
      "div",
      { className: "stack" },
      pageHeader("Phiếu yêu cầu của tôi", "Theo dõi trạng thái xét duyệt và lượng còn thiếu theo từng dòng.", [
        el("a", { className: "btn btn-primary", href: "#/recipient/requests/new" }, "Tạo phiếu yêu cầu"),
      ]),
      liveProbeSection({
        title: "Danh sách phiếu yêu cầu",
        fetcher: (opts) => api.listRequests(opts),
        signal,
        renderData: (items) =>
          Array.isArray(items) && items.length === 0
            ? el("div", { className: "empty-state" }, "Bạn chưa có phiếu yêu cầu nào.")
            : el("p", {}, `Số phiếu: ${Array.isArray(items) ? items.length : 0}`),
      }),
    );
  }

  return el(
    "div",
    { className: "stack" },
    pageHeader("Kết quả & giao nhận (Recipient)", "Xác nhận đã nhận trực tuyến cho các món đã sẵn sàng."),
    liveProbeSection({
      title: "Kết quả phân bổ của bạn",
      fetcher: (opts) => api.getResults(opts),
      signal,
      renderData: (items) =>
        Array.isArray(items) && items.length === 0
          ? el("div", { className: "empty-state" }, "Chưa có kết quả phân bổ nào.")
          : el("p", {}, `Số kết quả: ${Array.isArray(items) ? items.length : 0}`),
    }),
  );
}

/* ==================== ADMIN SHELLS ==================== */
export function renderAdminView(route, { signal }) {
  if (route === "dashboard") {
    return el(
      "div",
      { className: "stack" },
      pageHeader(
        "Tổng quan điều phối (Admin)",
        "Theo dõi nguồn cung khả dụng, hàng chờ nhu cầu và truy cập các khu vực xét duyệt.",
        [el("a", { className: "btn btn-primary", href: "#/admin/allocation" }, "Mở màn Phân bổ A/B/C")],
      ),
      liveProbeSection({
        title: "Snapshot hiện tại (chỉ đọc từ GET /api/v3/allocation/snapshot)",
        fetcher: (opts) => api.getSnapshot(opts),
        signal,
        renderData: (snap) => {
          const supplies = Array.isArray(snap?.supplies) ? snap.supplies : [];
          const demands = Array.isArray(snap?.demands) ? snap.demands : [];
          return el(
            "div",
            { className: "grid-3" },
            el(
              "article",
              { className: "card kpi-card" },
              el("div", { className: "kpi-label" }, "Số lô khả dụng trong snapshot"),
              el("div", { className: "kpi-value tabular-nums" }, formatNumberVN(supplies.length)),
              el("div", { className: "kpi-note" }, "Đếm theo lô (không cộng gộp các đơn vị khác nhau)"),
            ),
            el(
              "article",
              { className: "card kpi-card" },
              el("div", { className: "kpi-label" }, "Số dòng nhu cầu còn thiếu"),
              el("div", { className: "kpi-value tabular-nums" }, formatNumberVN(demands.length)),
              el("div", { className: "kpi-note" }, "Chỉ tính dòng APPROVED còn remaining > 0"),
            ),
            el(
              "article",
              { className: "card kpi-card" },
              el("div", { className: "kpi-label" }, "Thời điểm chụp snapshot"),
              el("div", { className: "kpi-value", style: "font-size: 1.1rem;" }, formatDateTimeVN(snap?.as_of || snap?.captured_at)),
              el("div", { className: "kpi-note" }, "Múi giờ Asia/Ho_Chi_Minh"),
            ),
          );
        },
      }),
    );
  }

  if (route === "allocation") {
    return el(
      "div",
      { className: "stack" },
      pageHeader(
        "Phân bổ vật phẩm (A / B / C)",
        "Tạo đề xuất không giữ kho; chỉ khi Quản trị viên phê duyệt phương án thì cam kết mới được tạo nguyên tử.",
      ),
      liveProbeSection({
        title: "Dữ liệu Snapshot hiện hành",
        fetcher: (opts) => api.getSnapshot(opts),
        signal,
        renderData: (snap) => {
          const supplies = Array.isArray(snap?.supplies) ? snap.supplies : [];
          const demands = Array.isArray(snap?.demands) ? snap.demands : [];
          return el(
            "p",
            { style: "margin:0" },
            `Snapshot gồm ${formatNumberVN(supplies.length)} lô khả dụng và ${formatNumberVN(demands.length)} dòng nhu cầu mở.`,
          );
        },
      }),
      honestModuleSlot({
        slotId: "g5-g6-allocation",
        ownerLabel: "G5 + G6",
        endpointHint: "POST /api/v3/allocation/runs, GET /api/v3/allocation/runs, POST /api/v3/admin/allocation/runs/{run_id}/decision",
        description:
          "Vỏ giao diện sẵn sàng cho điều khiển A/B/C, thanh α (chỉ bật khi ADR03/04 chốt) và phê duyệt/từ chối phương án.",
      }),
    );
  }

  const adminRouteMap = {
    donations: {
      title: "Duyệt phiếu quyên góp",
      subtitle: "Xem thông tin, ảnh minh chứng bảo vệ và phân lô duyệt cuối.",
      fetcher: (opts) => api.listAdminDonationReviews(opts),
      slotId: "g6-admin-donations",
      owner: "G6 + G3",
    },
    requests: {
      title: "Duyệt nhu cầu ngoại lệ",
      subtitle: "Chỉ xử lý các phiếu NEEDS_REVIEW; không bypass hard rules hoặc hạn mức.",
      fetcher: (opts) => api.listAdminRequestReviews(opts),
      slotId: "g6-admin-requests",
      owner: "G6 + G4",
    },
    inventory: {
      title: "Kho nguồn cung đã duyệt",
      subtitle: "Chỉ gồm các lô đã được Quản trị viên phê duyệt.",
      fetcher: (opts) => api.listInventory(opts),
      slotId: "g3-admin-inventory",
      owner: "G3",
    },
    queue: {
      title: "Hàng chờ nhu cầu",
      subtitle: "Hiển thị thứ tự theo dữ liệu backend (FIFO mặc định).",
      fetcher: (opts) => api.listQueue(opts),
      slotId: "g4-admin-queue",
      owner: "G4",
    },
    results: {
      title: "Kết quả & giao nhận (Admin)",
      subtitle: "Theo dõi tiến trình các cam kết phân bổ và xử lý hủy hợp lệ.",
      fetcher: (opts) => api.getResults(opts),
      slotId: "g6-admin-results",
      owner: "G6",
    },
  };

  const cfg = adminRouteMap[route] || adminRouteMap.results;
  return el(
    "div",
    { className: "stack" },
    pageHeader(cfg.title, cfg.subtitle),
    liveProbeSection({
      title: "Dữ liệu từ máy chủ",
      fetcher: cfg.fetcher,
      signal,
      renderData: (items) =>
        Array.isArray(items) && items.length === 0
          ? el("div", { className: "empty-state" }, "Hiện chưa có bản ghi nào.")
          : el("p", {}, `Đã tải ${Array.isArray(items) ? items.length : 0} bản ghi.`),
    }),
    honestModuleSlot({
      slotId: cfg.slotId,
      ownerLabel: cfg.owner,
      endpointHint: null,
      description: "Vùng chờ gắn component chi tiết của nhóm phụ trách sau khi API và DTO đọc ổn định.",
    }),
  );
}