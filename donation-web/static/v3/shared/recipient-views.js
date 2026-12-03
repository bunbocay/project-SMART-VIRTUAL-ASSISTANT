/**
 * Giao diện nghiệp vụ Recipient (G4 + G2 + G6):
 * - Tổng quan hạn mức token & phiếu yêu cầu
 * - Tạo / chỉnh sửa phiếu nhu cầu nhiều dòng + AI điền nháp + thuộc tính động + ước lượng token
 * - Danh sách phiếu, gửi duyệt (submit), thử lại khi PENDING_AI, hủy phần chưa giữ chỗ
 * - Tra cứu danh mục chuẩn & chi tiết hạn mức token
 * - Kết quả phân bổ & xác nhận đã nhận (một phần hoặc toàn bộ)
 */
import { api, ApiError } from "./api-client.js";
import { announce, clear, clearHandoverIntent, createAlert, createModal, el, formatDateTimeVN, formatNumberVN, getHandoverIntent, parseStrictInt, prepareDurableHandoverIntent, shouldRetainUncertainIntent } from "./dom.js";
import { deriveCommitmentStatus, renderStatusBadge } from "./status.js";
import { createAiDraftAssistant, createLineEditorCard, renderCatalogExplorer } from "./catalog-ai-widgets.js";

function pageHeader(title, subtitle, actions = []) {
  return el(
    "div",
    { className: "page-header" },
    el("div", {}, el("h1", {}, title), subtitle ? el("p", { className: "muted prose-limit", style: "margin:0" }, subtitle) : null),
    actions.length ? el("div", { className: "page-header-actions" }, actions) : null,
  );
}

const NOTICE_LABELS_VI = {
  INTAKE_COUNTED: "Kết quả kiểm đếm vật phẩm",
  DONATION_REVIEWED: "Kết quả xét duyệt quyên góp",
  REQUEST_REVIEWED: "Kết quả xét duyệt yêu cầu",
  ALLOCATION_APPROVED: "Đã duyệt phân bổ",
  READY: "Sẵn sàng nhận vật phẩm",
  DONOR_RECEIPT: "Người nhận đã xác nhận",
  RECIPIENT_RECEIPT: "Xác nhận nhận vật phẩm",
  CANCELLED: "Cam kết đã hủy",
};

const REASON_LABELS_VI = {
  NO_DEMAND: "Không có nhu cầu mở",
  NO_SUPPLY: "Chưa có nguồn cung phù hợp",
  INCOMPATIBLE: "Thuộc tính hoặc điều kiện chưa tương thích",
  COMPETITION: "Đang cạnh tranh nguồn cung với yêu cầu khác",
  AWAITING_CONFIRMATION: "Đang chờ xác nhận giao nhận",
  INSUFFICIENT_EVIDENCE: "Chưa đủ bằng chứng để kết luận",
  FULFILLED: "Đã được đáp ứng đủ",
};

export function renderTokenCards(t) {
  return el(
    "div",
    { className: "grid-4" },
    [
      ["Hạn mức tháng", t.allowance, `Điểm yêu cầu vật phẩm · Kỳ ${t.period || "—"}`],
      ["Điểm khả dụng", t.available, "Có thể dùng để gửi phiếu mới"],
      ["Đang tạm giữ", t.held, "Đang chờ duyệt hoặc chờ giao nhận"],
      ["Đã sử dụng", t.used, "Tính theo số lượng đã xác nhận nhận"],
    ].map(([label, val, note]) =>
      el(
        "article",
        { className: "card kpi-card" },
        el("div", { className: "kpi-label" }, label),
        el("div", { className: "kpi-value tabular-nums" }, formatNumberVN(val)),
        el("div", { className: "kpi-note" }, note),
      ),
    ),
  );
}

export function renderAiAllowancePanel({ signal }) {
  const host = el(
    "section",
    { className: "card stack" },
    el("h2", {}, "Lượt trợ lý AI hỗ trợ (tách biệt điểm yêu cầu vật phẩm)"),
    el("p", { className: "muted", role: "status" }, "Đang kiểm tra hạn mức AI..."),
  );

  function loadAllowance() {
    clear(host);
    host.appendChild(el("h2", {}, "Lượt trợ lý AI hỗ trợ (tách biệt điểm yêu cầu vật phẩm)"));
    host.appendChild(el("p", { className: "muted", role: "status" }, "Đang kiểm tra hạn mức AI..."));
    api
      .getAiAllowance({ signal })
      .then((info) => {
        clear(host);
        host.appendChild(el("h2", {}, "Lượt trợ lý AI hỗ trợ (tách biệt điểm yêu cầu vật phẩm)"));
        if (!info || info.limit === null || info.limit === undefined) {
          host.appendChild(
            createAlert(
              "info",
              "Chưa thiết lập hạn mức AI",
              "Lượt dùng AI không khấu trừ vào điểm yêu cầu vật phẩm. Bạn luôn có thể nhập và gửi phiếu thủ công.",
            ),
          );
          return;
        }
        const used = Number(info.used ?? 0);
        const reserved = Number(info.reserved ?? 0);
        const remaining = Number(info.remaining ?? 0);
        const limit = Number(info.limit);
        if (remaining === 0) {
          host.appendChild(
            createAlert(
              "warning",
              "Đã hết lượt hỗ trợ AI trong ngày",
              `Kỳ ${info.period_local || "hôm nay (VN)"}: đã dùng ${formatNumberVN(used)}/${formatNumberVN(limit)} (đang xử lý: ${formatNumberVN(reserved)}, còn lại: 0). Điểm yêu cầu vật phẩm không bị ảnh hưởng; bạn vẫn có thể nhập và gửi phiếu thủ công.`,
            ),
          );
          return;
        }
        host.appendChild(
          el(
            "p",
            { style: "margin:0" },
            `Kỳ ${info.period_local || "hôm nay (VN)"}: còn ${formatNumberVN(remaining)}/${formatNumberVN(limit)} lượt (đã dùng: ${formatNumberVN(used)}, đang xử lý: ${formatNumberVN(reserved)}). Lỗi AI hoặc hết lượt không làm trừ điểm yêu cầu vật phẩm.`,
          ),
        );
      })
      .catch((err) => {
        if (err instanceof ApiError && err.code === "ABORTED") return;
        clear(host);
        host.appendChild(el("h2", {}, "Lượt trợ lý AI hỗ trợ (tách biệt điểm yêu cầu vật phẩm)"));
        if (err instanceof ApiError && err.status === 404) {
          host.appendChild(
            el("p", { className: "small muted", style: "margin:0" }, "Hạn mức lượt AI Phase 2 chưa được kích hoạt trên máy chủ; biểu mẫu thủ công luôn hoạt động bình thường và không trừ điểm yêu cầu vật phẩm khi AI lỗi."),
          );
        } else {
          host.appendChild(
            createAlert(
              "warning",
              err?.status === 429 ? "Tạm giới hạn truy vấn hạn mức AI" : "Chưa tải được hạn mức AI",
              `${err?.message || "Bạn vẫn có thể tạo và gửi phiếu thủ công."} Điểm yêu cầu vật phẩm không bị ảnh hưởng.`,
            ),
          );
          host.appendChild(el("div", {}, el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: loadAllowance }, "Thử lại")));
        }
      });
  }

  loadAllowance();
  return host;
}

export function renderOwnerNoticesPanel({ signal, itemLabels = {} }) {
  const host = el("section", { className: "card stack" }, el("h2", {}, "Thông báo của tôi"), el("p", { className: "muted", role: "status" }, "Đang tải thông báo..."));
  const pageLimit = 10;
  let currentOffset = 0;
  let unreadOnly = false;
  let loadedItems = [];
  let isLoading = false;
  let loadSeq = 0;

  async function loadNotices(reset = true) {
    if (!reset && isLoading) return;
    const seq = ++loadSeq;
    isLoading = true;
    const nextOffset = reset ? 0 : currentOffset;
    if (reset) {
      currentOffset = 0;
      loadedItems = [];
      clear(host);
      host.appendChild(el("h2", {}, "Thông báo của tôi"));
      host.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải thông báo..."));
    }
    try {
      const page = await api.listNotices({ unread_only: unreadOnly, limit: pageLimit, offset: nextOffset }, { signal });
      if (seq !== loadSeq) return;
      const batch = Array.isArray(page?.items) ? page.items : [];
      loadedItems = reset ? batch : [...loadedItems, ...batch];
      const unreadCount = Number(page?.unread_count || 0);
      const hasMore = batch.length === pageLimit;

      clear(host);
      host.appendChild(
        el(
          "div",
          { className: "inline-between" },
          el("h2", { style: "margin:0" }, "Thông báo của tôi"),
          el(
            "div",
            { className: "inline-row" },
            el("span", { className: "badge" }, `Chưa đọc: ${formatNumberVN(unreadCount)}`),
            el(
              "button",
              {
                type: "button",
                className: "btn btn-secondary btn-sm",
                onClick: () => {
                  unreadOnly = !unreadOnly;
                  loadNotices(true);
                },
              },
              unreadOnly ? "Hiện tất cả" : "Chỉ chưa đọc",
            ),
          ),
        ),
      );
      if (loadedItems.length === 0) {
        host.appendChild(el("div", { className: "empty-state" }, unreadOnly ? "Không có thông báo chưa đọc." : "Chưa có thông báo mới."));
        return;
      }
      for (const n of loadedItems) {
        const titleVi = NOTICE_LABELS_VI[n.type] || "Thông báo hệ thống";
        const itemLabel = n.item_type_id ? (itemLabels[n.item_type_id] || n.item_type_id) : null;
        const metaParts = [formatDateTimeVN(n.created_at)];
        if (itemLabel) metaParts.push(itemLabel);
        if (n.quantity !== null && n.quantity !== undefined) metaParts.push(`SL: ${formatNumberVN(n.quantity)}`);

        const markBtn = !n.read_at
          ? el(
              "button",
              {
                type: "button",
                className: "btn btn-secondary btn-sm",
                onClick: async () => {
                  markBtn.disabled = true;
                  try {
                    await api.markNoticeRead(n.id, { signal });
                    announce("Đã đánh dấu thông báo đã đọc.");
                    await loadNotices(true);
                  } catch {
                    markBtn.disabled = false;
                  }
                },
              },
              "Đánh dấu đã đọc",
            )
          : el("span", { className: "small muted" }, `Đã đọc ${formatDateTimeVN(n.read_at)}`);
        host.appendChild(
          el(
            "article",
            { className: "sub-card inline-between" },
            el(
              "div",
              { className: "stack" },
              el("strong", {}, titleVi),
              el("p", { style: "margin:0" }, n.message),
              el("span", { className: "small muted" }, metaParts.join(" · ")),
            ),
            markBtn,
          ),
        );
      }
      if (hasMore) {
        const moreBtn = el(
          "button",
          {
            type: "button",
            className: "btn btn-secondary btn-sm",
            onClick: () => {
              if (isLoading) return;
              moreBtn.disabled = true;
              currentOffset = nextOffset + pageLimit;
              loadNotices(false);
            },
          },
          "Xem thêm thông báo",
        );
        host.appendChild(el("div", {}, moreBtn));
      }
    } catch (err) {
      if (seq !== loadSeq) return;
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(host);
      host.appendChild(el("h2", {}, "Thông báo của tôi"));
      if (err instanceof ApiError && err.status === 404) {
        host.appendChild(el("p", { className: "small muted", style: "margin:0" }, "Cổng thông báo Phase 2 chưa được kích hoạt trên máy chủ."));
      } else {
        host.appendChild(createAlert("warning", "Không tải được thông báo", err?.message || "Lỗi kết nối."));
        host.appendChild(el("div", {}, el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: () => loadNotices(true) }, "Thử lại")));
      }
    } finally {
      if (seq === loadSeq) isLoading = false;
    }
  }

  loadNotices(true);
  return host;
}

export function renderOwnerReasonsPanel({ signal, itemLabels = {} }) {
  const host = el("section", { className: "card stack" }, el("h2", {}, "Giải thích trạng thái ghép hàng (ẩn danh)"), el("p", { className: "muted", role: "status" }, "Đang tải giải thích..."));
  const pageLimit = 10;
  let currentOffset = 0;
  let loadedItems = [];
  let isLoading = false;
  let loadSeq = 0;

  async function loadReasons(reset = true) {
    if (!reset && isLoading) return;
    const seq = ++loadSeq;
    isLoading = true;
    const nextOffset = reset ? 0 : currentOffset;
    if (reset) {
      currentOffset = 0;
      loadedItems = [];
      clear(host);
      host.appendChild(el("h2", {}, "Giải thích trạng thái ghép hàng (ẩn danh)"));
      host.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải giải thích..."));
    }
    try {
      const page = await api.getMyReasons({ limit: pageLimit, offset: nextOffset }, { signal });
      if (seq !== loadSeq) return;
      const batch = Array.isArray(page?.items) ? page.items : [];
      loadedItems = reset ? batch : [...loadedItems, ...batch];
      const total = Number(page?.total ?? loadedItems.length);
      const hasMore = loadedItems.length < total && batch.length > 0;

      clear(host);
      host.appendChild(
        el(
          "div",
          { className: "inline-between" },
          el("h2", { style: "margin:0" }, "Giải thích trạng thái ghép hàng (ẩn danh)"),
          page?.as_of ? el("span", { className: "small muted" }, `Cập nhật: ${formatDateTimeVN(page.as_of)}`) : null,
        ),
      );
      if (loadedItems.length === 0) {
        host.appendChild(el("div", { className: "empty-state" }, "Chưa có lý do tồn đọng nào cho các yêu cầu của bạn."));
        return;
      }
      for (const r of loadedItems) {
        const itemLabel = itemLabels[r.item_type_id] || r.item_type_id || "Vật phẩm";
        const reasonLabel = REASON_LABELS_VI[r.reason_code] || "Trạng thái phân bổ";
        host.appendChild(
          el(
            "article",
            { className: "sub-card stack" },
            el(
              "div",
              { className: "inline-between" },
              el("strong", {}, `${itemLabel} — ${reasonLabel}`),
              el("span", { className: "small muted" }, `${r.quantity !== undefined ? `SL: ${formatNumberVN(r.quantity)} · ` : ""}${r.evaluated_at ? formatDateTimeVN(r.evaluated_at) : ""}`),
            ),
            el("p", { style: "margin:0" }, r.message),
          ),
        );
      }
      if (hasMore) {
        const moreBtn = el(
          "button",
          {
            type: "button",
            className: "btn btn-secondary btn-sm",
            onClick: () => {
              if (isLoading) return;
              moreBtn.disabled = true;
              currentOffset = nextOffset + pageLimit;
              loadReasons(false);
            },
          },
          `Xem thêm (${formatNumberVN(loadedItems.length)}/${formatNumberVN(total)})`,
        );
        host.appendChild(el("div", {}, moreBtn));
      }
    } catch (err) {
      if (seq !== loadSeq) return;
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(host);
      host.appendChild(el("h2", {}, "Giải thích trạng thái ghép hàng (ẩn danh)"));
      if (err instanceof ApiError && err.status === 404) {
        host.appendChild(el("p", { className: "small muted", style: "margin:0" }, "Chức năng giải thích lý do Phase 2 chưa được kích hoạt trên máy chủ."));
      } else {
        host.appendChild(createAlert("warning", "Không tải được giải thích trạng thái", err?.message || "Lỗi kết nối."));
        host.appendChild(el("div", {}, el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: () => loadReasons(true) }, "Thử lại")));
      }
    } finally {
      if (seq === loadSeq) isLoading = false;
    }
  }

  loadReasons(true);
  return host;
}

/* ==================== 1. RECIPIENT DASHBOARD ==================== */
function renderRecipientDashboard({ user, signal }) {
  const tokenHost = el("section", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải hạn mức hỗ trợ..."));
  const requestsHost = el("section", { className: "card stack" }, el("h2", {}, "Phiếu yêu cầu gần đây"), el("p", { className: "muted", role: "status" }, "Đang tải danh sách phiếu..."));

  api
    .getTokens({ signal })
    .then((t) => {
      clear(tokenHost);
      tokenHost.appendChild(renderTokenCards(t));
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(tokenHost);
      tokenHost.appendChild(createAlert("warning", "Chưa tải được điểm yêu cầu vật phẩm", err?.message || "Chính sách điểm yêu cầu vật phẩm có thể đang ở trạng thái DRAFT."));
    });

  api
    .listRequests({ signal })
    .then((items) => {
      clear(requestsHost);
      requestsHost.appendChild(el("h2", {}, "Phiếu yêu cầu gần đây"));
      const forms = Array.isArray(items) ? items : [];
      if (forms.length === 0) {
        requestsHost.appendChild(
          el(
            "div",
            { className: "empty-state" },
            el("p", { style: "margin-bottom: 12px;" }, "Bạn chưa có phiếu yêu cầu hỗ trợ nào."),
            el("a", { className: "btn btn-primary", href: "#/recipient/requests/new" }, "Tạo phiếu yêu cầu đầu tiên"),
          ),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        forms.slice(0, 6).map((f) =>
          el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${f.id}`), el("span", { className: "small muted" }, ` (rev ${f.revision})`)),
            el("td", {}, f.purpose),
            el("td", {}, renderStatusBadge("recipient_form", f.status)),
            el("td", {}, formatDateTimeVN(f.updated_at)),
            el("td", {}, el("a", { className: "btn btn-secondary btn-sm", href: "#/recipient/requests" }, "Quản lý phiếu")),
          ),
        ),
      );

      requestsHost.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("thead", {}, el("tr", {}, el("th", {}, "Mã"), el("th", {}, "Mục đích"), el("th", {}, "Trạng thái"), el("th", {}, "Cập nhật"), el("th", {}, "Thao tác"))),
            tbody,
          ),
        ),
      );
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(requestsHost);
      requestsHost.appendChild(el("h2", {}, "Phiếu yêu cầu gần đây"));
      requestsHost.appendChild(createAlert("danger", "Không tải được danh sách phiếu", err?.message || "Lỗi kết nối."));
    });

  const itemLabels = {};
  const noticesHost = el("div");
  const reasonsHost = el("div");
  api
    .getCatalog("", { signal })
    .then((cat) => {
      for (const item of cat?.items || []) {
        itemLabels[item.id] = item.name;
      }
    })
    .catch(() => {})
    .finally(() => {
      if (!signal?.aborted) {
        noticesHost.replaceWith(renderOwnerNoticesPanel({ signal, itemLabels }));
        reasonsHost.replaceWith(renderOwnerReasonsPanel({ signal, itemLabels }));
      }
    });

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      `Xin chào, ${user.display_name || user.username}`,
      "Tạo phiếu nhu cầu cá nhân nhiều món, theo dõi điểm yêu cầu vật phẩm và xác nhận nhận đồ trực tuyến.",
      [
        el("a", { className: "btn btn-primary", href: "#/recipient/requests/new" }, "+ Tạo phiếu yêu cầu"),
        el("a", { className: "btn btn-secondary", href: "#/recipient/catalog" }, "Danh mục vật phẩm"),
      ],
    ),
    tokenHost,
    renderAiAllowancePanel({ signal }),
    requestsHost,
    noticesHost,
    reasonsHost,
  );
}

/* ==================== 2. CREATE / EDIT REQUEST FORM ==================== */
export function renderRecipientFormEditor({ editId = null, signal, phase2Active = false }) {
  const feedbackBox = el("div", { className: "stack" });
  const formHost = el("div", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải danh mục chuẩn V3..."));

  let catalogItems = [];
  let requestSafetyYes = [];
  let presentation = null;
  let lineCards = [];

  Promise.all([
    api.getCatalog("", { signal }),
    editId ? api.getRequest(editId, { signal }) : Promise.resolve(null),
    api.getCatalogPresentation({ signal }).then(
      (data) => ({ ok: true, data, status: 200 }),
      (err) => ({ ok: false, data: null, status: err?.status ?? 0, code: err?.code, message: err?.message }),
    ),
  ])
    .then(([catData, existingForm, presRes]) => {
      if (presRes.code === "ABORTED") return;
      catalogItems = Array.isArray(catData?.items) ? catData.items : [];
      requestSafetyYes = Array.isArray(catData?.request_safety_yes) ? catData.request_safety_yes : [];
      presentation = presRes.ok && presRes.data && typeof presRes.data === "object" ? presRes.data : null;
      const runtimePhase2 = Boolean(
        phase2Active ||
          (typeof window !== "undefined" && window.__F6U_PHASE2_ACTIVE__ === true) ||
          presentation?.policy_status === "APPROVED" ||
          (!presRes.ok && presRes.status !== 404),
      );
      clear(formHost);

      if (!presRes.ok && presRes.status !== 404) {
        formHost.appendChild(
          createAlert(
            "warning",
            "Không tải được cấu hình trình bày danh mục Phase 2",
            "Biểu mẫu nhập tay vẫn hoạt động bình thường; hệ thống không tự chuyển về AI cũ để tránh lệch hạn mức.",
          ),
        );
      }

      if (catData?.policy_status && catData.policy_status !== "ACTIVE") {
        formHost.appendChild(
          createAlert(
            "warning",
            `Chính sách điểm yêu cầu vật phẩm đang ở trạng thái ${catData.policy_status}`,
            "Bạn có thể lưu bản nháp (DRAFT); thao tác gửi duyệt (submit) chỉ hoạt động khi chính sách được kích hoạt.",
          ),
        );
      }

      const purposeInput = el("textarea", {
        id: "req-purpose",
        className: "textarea",
        rows: "2",
        maxlength: "1000",
        required: true,
        placeholder: "Ví dụ: Cần vở ghi chép và balo đi học cho học kỳ mới...",
        value: existingForm?.purpose || "",
      });

      const linesContainer = el("div", { className: "stack" });
      const estimateBanner = el("div", { className: "sub-card small" }, "Ước tính điểm yêu cầu vật phẩm: 0 điểm (mức chính thức do máy chủ tính và khóa khi gửi duyệt).");

      function updateEstimate() {
        const total = lineCards.reduce((sum, c) => sum + c.getEstimatedTokens(), 0);
        estimateBanner.textContent = `Ước tính điểm yêu cầu vật phẩm theo giá tham chiếu danh mục: ${formatNumberVN(total)} điểm (máy chủ sẽ kiểm tra hạn mức và giới hạn nhóm vật phẩm khi bạn bấm Gửi duyệt).`;
      }

      function renumberCards() {
        lineCards.forEach((c, idx) => c.setLineNumber(idx + 1));
        updateEstimate();
      }

      function addLine(initialLine = null) {
        const card = createLineEditorCard({
          mode: "request",
          lineNumber: lineCards.length + 1,
          initialLine,
          catalogItems,
          requestSafetyYes,
          presentation,
          signal,
          onChange: updateEstimate,
          onRemove: (targetCard) => {
            if (lineCards.length <= 1) {
              clear(feedbackBox);
              feedbackBox.appendChild(createAlert("warning", null, "Phiếu yêu cầu cần có ít nhất 1 dòng vật phẩm."));
              return;
            }
            lineCards = lineCards.filter((c) => c !== targetCard);
            targetCard.remove();
            renumberCards();
          },
        });
        lineCards.push(card);
        linesContainer.appendChild(card);
        updateEstimate();
      }

      const aiHelper = createAiDraftAssistant({
        mode: "request",
        signal,
        usePhase2Ai: runtimePhase2,
        onApplyDraft: (draft) => {
          if (draft?.purpose && !purposeInput.value.trim()) {
            purposeInput.value = draft.purpose;
          }
          const draftLines = Array.isArray(draft?.lines) ? draft.lines : [];
          if (!draftLines.length) return;
          clear(linesContainer);
          lineCards = [];
          for (const ln of draftLines) {
            addLine(ln);
          }
          clear(feedbackBox);
          feedbackBox.appendChild(
            createAlert(
              "info",
              "Đã điền bản nháp AI vào form nhu cầu",
              "Vui lòng kiểm tra mục đích sử dụng, số lượng và yêu cầu thuộc tính trước khi lưu.",
            ),
          );
        },
      });

      const addLineBtn = el("button", { type: "button", className: "btn btn-secondary", onClick: () => addLine(null) }, "+ Thêm dòng nhu cầu");
      const saveBtn = el("button", { type: "submit", className: "btn btn-primary" }, editId ? "Lưu thay đổi phiếu" : "Lưu bản nháp (DRAFT)");

      const form = el(
        "form",
        { className: "stack", novalidate: true },
        el(
          "section",
          { className: "card field" },
          el("label", { className: "field-label", for: "req-purpose" }, "Mục đích sử dụng * (1–1000 ký tự)"),
          purposeInput,
        ),
        linesContainer,
        estimateBanner,
        el("div", { className: "inline-row" }, addLineBtn, saveBtn),
      );

      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        clear(feedbackBox);
        const purpose = purposeInput.value.trim();
        if (!purpose) {
          feedbackBox.appendChild(createAlert("danger", "Thiếu thông tin", "Vui lòng nhập mục đích sử dụng."));
          purposeInput.focus();
          return;
        }

        let linesPayload;
        try {
          linesPayload = lineCards.map((c) => c.getLineData());
        } catch (valErr) {
          feedbackBox.appendChild(createAlert("danger", "Dữ liệu dòng chưa hợp lệ", valErr.message));
          return;
        }

        saveBtn.disabled = true;
        saveBtn.textContent = "Đang lưu...";
        try {
          if (editId) {
            await api.updateRequest(editId, { purpose, lines: linesPayload }, { signal });
          } else {
            await api.createRequest({ purpose, lines: linesPayload }, { signal });
          }
          announce("Đã lưu bản nháp phiếu yêu cầu.");
          window.location.hash = "#/recipient/requests";
        } catch (err) {
          if (err instanceof ApiError && err.code === "ABORTED") return;
          feedbackBox.appendChild(createAlert("danger", "Không lưu được phiếu", err?.message || "Lỗi kiểm tra dữ liệu."));
        } finally {
          saveBtn.disabled = false;
          saveBtn.textContent = editId ? "Lưu thay đổi phiếu" : "Lưu bản nháp (DRAFT)";
        }
      });

      formHost.appendChild(aiHelper);
      formHost.appendChild(form);

      if (existingForm && Array.isArray(existingForm.lines) && existingForm.lines.length > 0) {
        for (const ln of existingForm.lines) {
          addLine(ln);
        }
      } else {
        addLine(null);
      }
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(formHost);
      formHost.appendChild(createAlert("danger", "Không tải được biểu mẫu", err?.message || "Lỗi kết nối."));
    });

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      editId ? `Chỉnh sửa phiếu yêu cầu #${editId}` : "Tạo phiếu yêu cầu hỗ trợ mới",
      "Mỗi dòng vật phẩm độc lập; bạn không cần chờ có sẵn hàng trong kho để gửi yêu cầu và không cần nộp ảnh chứng minh hoàn cảnh.",
      [el("a", { className: "btn btn-secondary", href: "#/recipient/requests" }, "Về danh sách phiếu")],
    ),
    feedbackBox,
    formHost,
  );
}

/* ==================== 3. RECIPIENT REQUESTS LIST & ACTIONS ==================== */
function renderRecipientRequestsList({ signal }) {
  const bannerBox = el("div", { className: "stack" });
  const listHost = el("section", { className: "card stack" }, el("p", { className: "muted", role: "status" }, "Đang tải danh sách phiếu..."));

  async function loadRequests() {
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải danh sách phiếu..."));
    try {
      const forms = await api.listRequests({ signal });
      clear(listHost);
      const list = Array.isArray(forms) ? forms : [];
      if (list.length === 0) {
        listHost.appendChild(
          el(
            "div",
            { className: "empty-state" },
            el("p", { style: "margin-bottom: 12px;" }, "Bạn chưa có phiếu yêu cầu nào."),
            el("a", { className: "btn btn-primary", href: "#/recipient/requests/new" }, "+ Tạo phiếu yêu cầu"),
          ),
        );
        return;
      }

      for (const f of list) {
        const actions = [];
        if (f.status === "DRAFT") {
          actions.push(el("a", { className: "btn btn-secondary btn-sm", href: `#/recipient/requests/edit/${f.id}` }, "Sửa bản nháp"));
          actions.push(
            el(
              "button",
              {
                type: "button",
                className: "btn btn-primary btn-sm",
                onClick: () => {
                  createModal({
                    title: `Gửi duyệt phiếu yêu cầu #${f.id}?`,
                    confirmLabel: "Xác nhận gửi duyệt & giữ điểm yêu cầu",
                    bodyNode: el(
                      "p",
                      { style: "margin:0" },
                      "Hệ thống sẽ kiểm tra điều kiện hợp lệ, tạm giữ điểm yêu cầu vật phẩm theo tháng và đánh giá tự động. Nếu hợp lệ và AI không cảnh báo, phiếu sẽ tự động vào hàng chờ phân bổ.",
                    ),
                    onConfirm: async ({ close }) => {
                      const updated = await api.submitRequest(f.id, { signal });
                      close();
                      clear(bannerBox);
                      const msg =
                        updated.status === "APPROVED"
                          ? `Phiếu #${f.id} đã được duyệt tự động (APPROVED) và đưa vào hàng chờ phân bổ.`
                          : `Phiếu #${f.id} đang ở trạng thái ${updated.status} (chờ Quản trị viên xem xét ngoại lệ).`;
                      bannerBox.appendChild(createAlert("success", "Đã gửi phiếu yêu cầu", msg));
                      await loadRequests();
                    },
                  });
                },
              },
              "Gửi duyệt",
            ),
          );
        } else if (f.status === "PENDING_AI") {
          actions.push(
            el(
              "button",
              {
                type: "button",
                className: "btn btn-primary btn-sm",
                onClick: async () => {
                  clear(bannerBox);
                  try {
                    const updated = await api.submitRequest(f.id, { signal });
                    bannerBox.appendChild(createAlert("info", null, `Trạng thái mới của phiếu #${f.id}: ${updated.status}`));
                    await loadRequests();
                  } catch (err) {
                    bannerBox.appendChild(createAlert("warning", null, err?.message || "Chưa thể thử lại."));
                  }
                },
              },
              "Thử lại duyệt",
            ),
          );
        }

        if (["DRAFT", "PENDING_AI", "NEEDS_REVIEW", "APPROVED"].includes(f.status)) {
          actions.push(
            el(
              "button",
              {
                type: "button",
                className: "btn btn-danger btn-sm",
                onClick: () => {
                  const warnText =
                    f.status === "APPROVED"
                      ? "Với phiếu đã được duyệt, hệ thống chỉ hủy phần số lượng chưa được ghép cam kết và hoàn lại điểm yêu cầu vật phẩm tương ứng; các cam kết đang giữ vẫn giữ nguyên."
                      : "Phiếu sẽ bị hủy và giải phóng toàn bộ điểm yêu cầu vật phẩm đang tạm giữ (nếu có).";
                  createModal({
                    title: `Hủy phiếu yêu cầu #${f.id}?`,
                    confirmLabel: "Xác nhận hủy",
                    confirmClass: "btn-danger",
                    bodyNode: el("p", { style: "margin:0" }, warnText),
                    onConfirm: async ({ close }) => {
                      const after = await api.cancelRequest(f.id, { signal });
                      close();
                      clear(bannerBox);
                      bannerBox.appendChild(
                        createAlert(
                          "info",
                          `Đã xử lý hủy trên phiếu #${f.id}`,
                          `Trạng thái hiện tại từ máy chủ: ${after.status}.`,
                        ),
                      );
                      await loadRequests();
                    },
                  });
                },
              },
              f.status === "APPROVED" ? "Hủy phần còn thiếu" : "Hủy phiếu",
            ),
          );
        }

        const lineRows = (f.lines || []).map((l) =>
          el(
            "tr",
            {},
            el("td", {}, `#${l.line_order}`),
            el("td", {}, el("strong", {}, l.item_type_id), el("div", { className: "small muted" }, `Subtype: ${l.subtype || "Bất kỳ"}`)),
            el("td", {}, renderStatusBadge("condition", l.min_condition)),
            el("td", { className: "tabular-nums" }, `${l.token_cost} điểm/đv`),
            el(
              "td",
              { className: "tabular-nums" },
              `Yêu cầu: ${l.quantity} · Duyệt: ${l.approved_quantity} · Giữ: ${l.reserved_quantity} · Nhận: ${l.received_quantity} · Còn thiếu: ${l.remaining_quantity}`,
            ),
          ),
        );

        listHost.appendChild(
          el(
            "article",
            { className: "sub-card stack" },
            el(
              "div",
              { className: "inline-between" },
              el("div", { className: "inline-row" }, el("strong", {}, `Phiếu #${f.id} · Rev ${f.revision}`), renderStatusBadge("recipient_form", f.status)),
              el("div", { className: "inline-row" }, actions),
            ),
            el("p", { style: "margin:0" }, el("strong", {}, "Mục đích: "), f.purpose),
            f.status === "APPROVED"
              ? el("p", { className: "small muted", style: "margin:0" }, "Đã duyệt vào hàng chờ phân bổ (chưa đồng nghĩa đã ghép cam kết hoặc đã nhận hàng).")
              : null,
            el(
              "p",
              { className: "small muted", style: "margin:0" },
              `Tạo lúc: ${formatDateTimeVN(f.created_at)}${f.approved_at ? ` · Duyệt lúc: ${formatDateTimeVN(f.approved_at)}` : ""}`,
            ),
            el(
              "div",
              { className: "table-wrap" },
              el(
                "table",
                { className: "data-table" },
                el("thead", {}, el("tr", {}, el("th", {}, "Dòng"), el("th", {}, "Vật phẩm"), el("th", {}, "Tình trạng tối thiểu"), el("th", {}, "Chi phí"), el("th", {}, "Tiến độ số lượng"))),
                el("tbody", {}, lineRows),
              ),
            ),
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được danh sách phiếu", err?.message || "Lỗi kết nối."));
    }
  }

  loadRequests();

  return el(
    "div",
    { className: "stack" },
    pageHeader("Phiếu yêu cầu hỗ trợ của tôi", "Theo dõi trạng thái xét duyệt và lượng còn thiếu theo từng dòng vật phẩm.", [
      el("a", { className: "btn btn-primary", href: "#/recipient/requests/new" }, "+ Tạo phiếu mới"),
    ]),
    bannerBox,
    listHost,
  );
}

/* ==================== 4. RECIPIENT TOKENS ==================== */
function renderRecipientTokens({ signal }) {
  const host = el("div", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải dữ liệu hạn mức..."));

  api
    .getTokens({ signal })
    .then((t) => {
      clear(host);
      host.appendChild(renderTokenCards(t));
      host.appendChild(renderAiAllowancePanel({ signal }));
      host.appendChild(
        el(
          "section",
          { className: "card stack" },
          el("h2", {}, "Quy tắc tính điểm yêu cầu vật phẩm"),
          el(
            "ul",
            { style: "margin:0; padding-left: 20px;" },
            el("li", {}, "Điểm yêu cầu vật phẩm là hạn mức số lượng vật phẩm được hỗ trợ theo tháng (không phải tiền tệ hay lượt gọi AI/Groq)."),
            el("li", {}, "Khi bạn gửi phiếu hợp lệ, điểm tương ứng được tạm giữ; chỉ khi bạn xác nhận đã nhận hàng trực tuyến thì điểm mới chuyển sang đã sử dụng."),
            el("li", {}, "Nếu phiếu bị từ chối hoặc bạn hủy phần nhu cầu chưa ghép cam kết, điểm yêu cầu vật phẩm được hoàn trả về số dư khả dụng. Giới hạn nhóm vật phẩm được kiểm tra riêng tại máy chủ."),
          ),
        ),
      );
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(host);
      host.appendChild(createAlert("danger", "Không tải được thông tin điểm yêu cầu vật phẩm", err?.message || "Lỗi kết nối."));
    });

  return el(
    "div",
    { className: "stack" },
    pageHeader("Điểm yêu cầu vật phẩm", "Số liệu được đồng bộ trực tiếp từ sổ cái trên máy chủ (giờ Việt Nam)."),
    host,
  );
}

/* ==================== 5. RECIPIENT RESULTS & RECEIVE ==================== */
function renderRecipientResults({ user, signal }) {
  const bannerBox = el("div", { className: "stack" });
  const listHost = el("section", { className: "card stack" }, el("p", { className: "muted", role: "status" }, "Đang tải kết quả phân bổ..."));

  async function loadResults() {
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải kết quả phân bổ..."));
    try {
      const rows = await api.getResults({ signal });
      clear(listHost);
      const list = Array.isArray(rows) ? rows : [];
      if (list.length === 0) {
        listHost.appendChild(
          el("div", { className: "empty-state" }, "Chưa có kết quả phân bổ nào cho các phiếu yêu cầu của bạn."),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        list.map((r) => {
          const derived = deriveCommitmentStatus(r);
          const scopeKey = `u${user?.id ?? "anon"}:recip-recv-${r.commitment_id}`;
          const pendingIntent = getHandoverIntent(scopeKey);
          const hasUncertain = Boolean(pendingIntent?.uncertain);
          const canReceive = (Boolean(r.ready_at) && Number(r.reserved_quantity || 0) > 0) || hasUncertain;
          const actionCell = el("td", {});

          if (canReceive) {
            const btn = el(
              "button",
              {
                type: "button",
                className: hasUncertain ? "btn btn-earth btn-sm" : "btn btn-primary btn-sm",
                onClick: () => {
                  const existingIntent = getHandoverIntent(scopeKey);
                  const isReplay = Boolean(existingIntent?.uncertain);
                  const qtyInput = el("input", {
                    type: "number",
                    className: "input",
                    min: "1",
                    max: String(isReplay ? existingIntent.payload.quantity : r.reserved_quantity),
                    value: String(isReplay ? existingIntent.payload.quantity : r.reserved_quantity),
                    disabled: isReplay,
                  });
                  const reasonInput = el("input", {
                    type: "text",
                    className: "input",
                    placeholder: "Ghi chú tiếp nhận (tùy chọn)...",
                    value: isReplay ? (existingIntent.payload.reason || "") : "",
                    disabled: isReplay,
                  });

                  createModal({
                    title: `Xác nhận đã nhận hàng — Cam kết #${r.commitment_id}`,
                    confirmLabel: isReplay ? "Đối soát / Thử lại đúng yêu cầu cũ" : "Xác nhận đã nhận",
                    signal,
                    bodyNode: el(
                      "div",
                      { className: "stack" },
                      isReplay
                        ? createAlert(
                            "warning",
                            "Yêu cầu nhận hàng trước chưa rõ kết quả",
                            `Hệ thống khóa cố định số lượng gốc (${existingIntent.payload.quantity}) và event_key cũ để tránh ghi nhận trùng. Bấm xác nhận để gửi lại đúng yêu cầu cũ lên máy chủ đối soát idempotency.`,
                          )
                        : null,
                      el(
                        "p",
                        { style: "margin:0" },
                        isReplay
                          ? `Đang đối soát lại yêu cầu nhận ${formatNumberVN(existingIntent.payload.quantity)} đơn vị ${r.item_type_id} (số lượng còn giữ hiện tại trên máy chủ: ${formatNumberVN(r.reserved_quantity)}).`
                          : `Bạn có thể xác nhận nhận một phần hoặc toàn bộ (1 đến ${formatNumberVN(r.reserved_quantity)} đơn vị ${r.item_type_id}). Hệ thống sẽ khấu trừ điểm yêu cầu vật phẩm đúng theo số lượng thực nhận.`,
                      ),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Số lượng đã nhận *"), qtyInput),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Ghi chú"), reasonInput),
                    ),
                    onConfirm: async ({ close, setError, lockModalForReplay }) => {
                      const existingBefore = getHandoverIntent(scopeKey);
                      let newPayload = null;
                      if (!existingBefore?.uncertain) {
                        let q;
                        try {
                          q = parseStrictInt(qtyInput.value, { min: 1, max: r.reserved_quantity, fieldName: "Số lượng nhận" });
                        } catch (valErr) {
                          setError(valErr.message);
                          return;
                        }
                        newPayload = { quantity: q, reason: reasonInput.value.trim() };
                      }
                      const { intent, wasAlreadyUncertain } = prepareDurableHandoverIntent(scopeKey, newPayload);
                      try {
                        await api.handoverAction(
                          r.commitment_id,
                          "receive",
                          {
                            event_key: intent.event_key,
                            quantity: intent.payload.quantity,
                            reason: intent.payload.reason,
                          },
                          { signal },
                        );
                        clearHandoverIntent(scopeKey);
                        close();
                      } catch (err) {
                        if (shouldRetainUncertainIntent(err, wasAlreadyUncertain)) {
                          qtyInput.value = String(intent.payload.quantity);
                          reasonInput.value = intent.payload.reason || "";
                          lockModalForReplay("Đối soát / Thử lại đúng yêu cầu cũ");
                        } else {
                          clearHandoverIntent(scopeKey);
                        }
                        throw err;
                      }
                      clear(bannerBox);
                      bannerBox.appendChild(
                        createAlert("success", null, `Đã xác nhận nhận ${intent.payload.quantity} đơn vị ${r.item_type_id} trên cam kết #${r.commitment_id}.`),
                      );
                      await loadResults();
                    },
                  });
                },
              },
              hasUncertain ? "Đối soát / Thử lại" : "Xác nhận đã nhận",
            );
            actionCell.appendChild(btn);
          } else if (Number(r.reserved_quantity || 0) === 0) {
            actionCell.textContent = "Đã kết thúc";
          } else {
            actionCell.textContent = "Chờ người quyên góp báo sẵn sàng";
          }

          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${r.commitment_id}`), el("div", { className: "small muted" }, `Run #${r.run_id} · Dòng YC #${r.request_line_id}`)),
            el("td", { className: "mono" }, r.item_type_id),
            el(
              "td",
              { className: "tabular-nums" },
              `Chốt: ${r.quantity} · Nhận: ${r.received_quantity} · Hủy: ${r.cancelled_quantity} · Còn giữ: ${r.reserved_quantity}`,
            ),
            el("td", {}, renderStatusBadge("commitment_derived", derived)),
            actionCell,
          );
        }),
      );

      listHost.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("caption", {}, `Kết quả phân bổ của bạn (${formatNumberVN(list.length)} mục)`),
            el(
              "thead",
              {},
              el("tr", {}, el("th", {}, "Cam kết"), el("th", {}, "Vật phẩm"), el("th", {}, "Số lượng"), el("th", {}, "Trạng thái trực tuyến"), el("th", {}, "Thao tác"))),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được kết quả", err?.message || "Lỗi kết nối."));
    }
  }

  loadResults();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Kết quả & Xác nhận tiếp nhận (Recipient)",
      "Hệ thống không chia sẻ thông tin liên hệ cá nhân giữa hai bên. Khi người quyên góp đã báo sẵn sàng, bạn có thể xác nhận nhận một phần hoặc toàn bộ.",
    ),
    bannerBox,
    listHost,
  );
}

export function renderRecipientView(route, { user, signal }) {
  if (route === "dashboard") return renderRecipientDashboard({ user, signal });
  if (route === "catalog") {
    return el(
      "div",
      { className: "stack" },
      pageHeader(
        "Danh mục vật phẩm chuẩn (34 loại)",
        "Danh mục cho biết các loại vật phẩm và thuộc tính được hỗ trợ tiếp nhận yêu cầu, không phản ánh số lượng hàng đang có trong kho.",
        [el("a", { className: "btn btn-primary", href: "#/recipient/requests/new" }, "+ Tạo phiếu yêu cầu")],
      ),
      renderCatalogExplorer({ signal, allowModeSwitch: true }),
    );
  }
  if (route === "requests/new") return renderRecipientFormEditor({ editId: null, signal });
  if (route.startsWith("requests/edit/")) {
    const id = Number.parseInt(route.slice("requests/edit/".length), 10);
    if (!Number.isInteger(id) || id <= 0) return renderRecipientRequestsList({ signal });
    return renderRecipientFormEditor({ editId: id, signal });
  }
  if (route === "requests") return renderRecipientRequestsList({ signal });
  if (route === "tokens") return renderRecipientTokens({ signal });
  if (route === "results") return renderRecipientResults({ user, signal });
  return el("section", { className: "card" }, el("h1", {}, "Không tìm thấy trang (404)"), el("p", { className: "muted" }, "Đường dẫn Recipient không hợp lệ."));
}
