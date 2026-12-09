/**
 * Các màn hình và thành phần dùng chung Phase 2 (G1-05 + G3-05):
 * - Thông báo theo chủ sở hữu (GET /notices, POST /notices/{id}/read)
 * - Lý do chưa phân bổ cho chủ sở hữu (GET /me/reasons) và Admin (GET /admin/reasons)
 * - Dashboard Báo cáo cohort + Xuất CSV/JSON + Cảnh báo LOT rolling 30 ngày tách biệt + AI Usage (Admin)
 * - Khối đối chiếu kiểm đếm cho Donor (G3-05: null vs 0, tuyệt đối ẩn checked_by và note nội bộ)
 * - Bộ nhãn 5 trạng thái kho (G3-05: available, blocked_free, reserved, received, withdrawn)
 * Mọi màn hình đều có loading, empty, error, nút Thử lại và xử lý rõ 401/403/404/409/422/429/503; không giả lập thành công khi backend chưa mount.
 */
import { api, ApiError, isPhase2UnavailableError } from "./api-client.js";
import { clear, createAlert, createEmptyState, el, formatDateTimeVN, formatNumberVN } from "./dom.js";
import {
  BASE_LABELS_VI,
  formatApiErrorVi,
  tItem,
  tNoticeType,
  tAiTask,
  tReason,
  tUnit,
} from "./i18n-vi.js";
import {
  computeLotFiveStates,
  formatAiAllowanceLabel,
  formatOwnerIntakeCount,
  formatRatioVi,
  INVENTORY_FIVE_STATES,
  sanitizeOwnerIntakeOut,
} from "./phase2-rules.js";
import {
  buildVietnamDateRangeUtc,
  formatDateYmdVN,
  renderAiAllowanceBar,
  renderAiUsageChart,
  renderDonorIntakeChart,
  renderReportCohortCharts,
} from "./analytics-charts.js";

function pageHeader(title, subtitle, actions = []) {
  return el(
    "div",
    { className: "page-header" },
    el("div", {}, el("h1", {}, title), subtitle ? el("p", { className: "muted prose-limit", style: "margin:0" }, subtitle) : null),
    actions.length ? el("div", { className: "page-header-actions" }, actions) : null,
  );
}

/**
 * Hiển thị lỗi Phase 2 rõ ràng theo mã HTTP (401/403/404/409/422/429/503) kèm nút Thử lại.
 */
export function renderPhase2ErrorCard(err, { featureName = "Chức năng Phase 2", onRetry = null } = {}) {
  const status = Number(err?.status ?? 0);
  let tone = "danger";
  let title = `Không tải được ${featureName}`;
  let desc = formatApiErrorVi(err);

  if (isPhase2UnavailableError(err)) {
    tone = "warning";
    title = `${featureName} tạm thời chưa khả dụng`;
    desc =
      status === 404 || status === 501
        ? "Tính năng này hiện chưa được kích hoạt trên máy chủ đang chạy. Các luồng nghiệp vụ hiện hành vẫn hoạt động bình thường."
        : "Dịch vụ tạm thời chưa sẵn sàng. Vui lòng thử lại sau giây lát.";
  } else if (status === 401) {
    title = "Phiên đăng nhập đã hết hạn";
    desc = "Vui lòng đăng nhập lại để tiếp tục.";
  } else if (status === 403) {
    title = "Không đủ quyền truy cập";
    desc = "Tài khoản hiện tại không thuộc vai trò được phép mở chức năng này.";
  } else if (status === 409) {
    tone = "warning";
    title = "Xung đột dữ liệu hoặc trạng thái";
  } else if (status === 422) {
    title = "Tham số lọc hoặc dữ liệu chưa hợp lệ";
  } else if (status === 429) {
    tone = "warning";
    title = "Đã chạm giới hạn lượt tạm thời";
  }

  return el(
    "div",
    { className: `alert alert-${tone} stack`, role: tone === "danger" ? "alert" : "status" },
    el("div", { className: "alert-title" }, title),
    el("p", { style: "margin:0" }, desc),
    typeof onRetry === "function"
      ? el(
          "div",
          { className: "inline-row" },
          el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: onRetry }, "Thử lại"),
        )
      : null,
  );
}

/* ==================== G3-05: BỘ BADGE 5 TRẠNG THÁI KHO ==================== */
export function renderInventoryFiveStatesLegend() {
  return el(
    "div",
    { className: "sub-card stack" },
    el("strong", { className: "small" }, "5 trạng thái tồn kho được theo dõi độc lập:"),
    el(
      "div",
      { className: "inline-row" },
      INVENTORY_FIVE_STATES.map((st) =>
        el(
          "span",
          { className: st.tone === "neutral" ? "badge" : `badge badge-${st.tone}`, dataset: { inventoryState: st.key } },
          el("span", { "aria-hidden": "true" }, st.icon),
          st.label,
        ),
      ),
    ),
  );
}

export function renderLotFiveStateBadges(lot) {
  const counts = computeLotFiveStates(lot);
  return el(
    "div",
    { className: "inventory-states-grid" },
    INVENTORY_FIVE_STATES.map((st) => {
      const val = counts[st.key] ?? 0;
      const cls = st.tone === "neutral" ? "badge" : `badge badge-${st.tone}`;
      return el(
        "span",
        {
          className: `${cls} inventory-state-pill`,
          dataset: { stateKey: st.key },
        },
        el("span", { "aria-hidden": "true" }, st.icon),
        `${st.label}: ${formatNumberVN(val)}`,
      );
    }),
  );
}

/* ==================== G3-05: KHỐI ĐỐI CHIẾU KIỂM ĐẾM CHO DONOR ==================== */
export function renderOwnerIntakeTableNode(rawIntake) {
  const safe = sanitizeOwnerIntakeOut(rawIntake);
  if (!safe.lines.length) {
    return createEmptyState({
      title: "Chưa có dữ liệu kiểm đếm cho phiếu này",
      description: "Thông tin đối chiếu số lượng sẽ hiển thị ngay khi quản trị viên kiểm đếm thực tế.",
    });
  }

  const rows = safe.lines.map((ln) => {
    const countedText = formatOwnerIntakeCount(ln.counted_quantity);
    let diffText = "Chưa có dữ liệu kiểm đếm";
    let diffTone = "badge";
    if (ln.counted_quantity !== null && ln.counted_quantity !== undefined) {
      const diff = Number(ln.counted_quantity) - Number(ln.declared_quantity);
      if (diff === 0) {
        diffText = "Khớp số khai báo";
        diffTone = "badge badge-success";
      } else if (diff < 0) {
        diffText = `Thiếu ${formatNumberVN(Math.abs(diff))} so với khai báo`;
        diffTone = "badge badge-warning";
      } else {
        diffText = `Chênh +${formatNumberVN(diff)}`;
        diffTone = "badge badge-info";
      }
    }

    return el(
      "tr",
      {},
      el("td", {}, el("strong", {}, tItem(ln.item_type_id)), el("div", { className: "small muted" }, `Dòng #${ln.donation_line_id}`)),
      el("td", { className: "tabular-nums" }, formatNumberVN(ln.declared_quantity)),
      el(
        "td",
        { className: "tabular-nums" },
        ln.counted_quantity === null
          ? el("span", { className: "badge" }, countedText)
          : ln.counted_quantity === 0
            ? el("span", { className: "badge badge-warning" }, countedText)
            : el("strong", {}, countedText),
      ),
      el("td", { className: "tabular-nums" }, formatNumberVN(ln.approved_quantity)),
      el("td", {}, el("span", { className: diffTone }, diffText)),
    );
  });

  const chartNode = renderDonorIntakeChart(safe.lines);
  return el(
    "div",
    { className: "stack" },
    chartNode,
    el(
      "div",
      { className: "table-wrap" },
    el(
      "table",
      { className: "data-table" },
      el("caption", {}, `Đối chiếu kiểm đếm & phê duyệt (Phiếu #${safe.donation_id} · Phiên bản ${safe.revision})`),
      el(
        "thead",
        {},
        el(
          "tr",
          {},
          el("th", {}, "Vật phẩm"),
          el("th", {}, "Khai báo"),
          el("th", {}, "Đã kiểm đếm"),
          el("th", {}, "Đã duyệt nhập kho"),
          el("th", {}, "Chênh lệch"),
        ),
      ),
      el("tbody", {}, rows),
    ),
    ),
  );
}

export function createOwnerIntakeSection({ formId, signal }) {
  const bodyHost = el("div", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải đối chiếu kiểm đếm..."));

  async function load() {
    clear(bodyHost);
    bodyHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải đối chiếu kiểm đếm..."));
    try {
      const data = await api.getOwnerDonationIntake(formId, { signal });
      clear(bodyHost);
      bodyHost.appendChild(renderOwnerIntakeTableNode(data));
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(bodyHost);
      bodyHost.appendChild(renderPhase2ErrorCard(err, { featureName: "bảng đối chiếu kiểm đếm", onRetry: load }));
    }
  }

  load();

  return el(
    "section",
    { className: "card stack" },
    el(
      "div",
      { className: "inline-between" },
      el("h2", { style: "margin:0" }, "Đối chiếu số lượng kiểm đếm thực tế"),
      el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: load }, "Tải lại"),
    ),
    el(
      "p",
      { className: "small muted", style: "margin:0" },
      "Hiển thị số lượng khai báo, thực kiểm và đã duyệt cho các vật phẩm trong phiếu của bạn (ẩn toàn bộ ghi chú và người kiểm nội bộ).",
    ),
    bodyHost,
  );
}

/* ==================== G1-05: THẺ LƯỢT HỖ TRỢ AI (TÁCH KHỎI ĐIỂM YÊU CẦU VẬT PHẨM) ==================== */
export function createAiAllowanceCard({ signal }) {
  const host = el("section", { className: "card stack" });

  async function load() {
    clear(host);
    host.appendChild(el("h2", { style: "margin:0" }, "Lượt hỗ trợ AI điền nháp"));
    host.appendChild(el("p", { className: "muted", role: "status" }, "Đang kiểm tra lượt hỗ trợ AI..."));
    try {
      const allowance = await api.getAiAllowance({ signal });
      clear(host);
      host.appendChild(
        el("div", { className: "inline-between" }, el("h2", { style: "margin:0" }, "Lượt hỗ trợ AI điền nháp"), el("span", { className: "badge badge-info" }, formatAiAllowanceLabel(allowance))),
      );
      host.appendChild(
        el(
          "div",
          { className: "grid-3" },
          [
            ["Hạn mức AI trong ngày", allowance.limit === null ? "Chưa thiết lập hạn mức AI" : formatNumberVN(allowance.limit)],
            ["Đã dùng hôm nay", formatNumberVN(allowance.used ?? 0)],
            ["Đang xử lý", formatNumberVN(allowance.reserved ?? 0)],
            ["Còn lại", allowance.remaining === null ? "Chưa thiết lập hạn mức AI" : formatNumberVN(allowance.remaining)],
          ].map(([label, val]) =>
            el(
              "article",
              { className: "sub-card" },
              el("div", { className: "kpi-label" }, label),
              el("div", { className: "kpi-value tabular-nums", style: "font-size: 1.35rem;" }, val),
            ),
          ),
        ),
      );
      const barNode = renderAiAllowanceBar(allowance);
      if (barNode) host.appendChild(barNode);
      host.appendChild(
        el(
          "p",
          { className: "small muted", style: "margin:0" },
          "Gọi trợ lý AI điền nháp không trừ Điểm yêu cầu vật phẩm. Nhập thủ công luôn miễn phí và không tốn lượt AI.",
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(host);
      host.appendChild(el("h2", { style: "margin:0" }, "Lượt hỗ trợ AI điền nháp"));
      if (isPhase2UnavailableError(err)) {
        host.appendChild(
          createAlert(
            "info",
            "Chưa thiết lập hạn mức AI trên máy chủ hiện tại",
            "Chức năng giới hạn lượt AI hiện chưa được kích hoạt. Bạn vẫn có thể nhập thủ công và sử dụng Điểm yêu cầu vật phẩm độc lập.",
          ),
        );
      } else {
        host.appendChild(renderPhase2ErrorCard(err, { featureName: "lượt hỗ trợ AI", onRetry: load }));
      }
    }
  }

  load();
  return host;
}

/* ==================== G1-05: MÀN HÌNH THÔNG BÁO (DONOR & RECIPIENT) ==================== */
export function renderNoticesView({ signal }) {
  const PAGE_SIZE = 20;
  let offset = 0;
  let unreadOnly = false;
  let generation = 0;
  let loading = false;

  const badgeSlot = el("span", { className: "badge badge-info" }, "Chưa đọc: —");
  const filterCheckbox = el("input", { type: "checkbox" });
  const listHost = el("section", { className: "card stack" });
  const bannerBox = el("div", { className: "stack" });

  async function loadNotices() {
    const current = ++generation;
    loading = true;
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải danh sách thông báo..."));
    try {
      const page = await api.listNotices({ unread_only: unreadOnly ? "true" : "false", limit: PAGE_SIZE, offset }, { signal });
      if (current !== generation) return;
      clear(listHost);

      const unreadCount = Number(page?.unread_count ?? 0);
      badgeSlot.textContent = `Chưa đọc: ${formatNumberVN(unreadCount)}`;
      badgeSlot.className = unreadCount > 0 ? "badge badge-warning" : "badge badge-success";

      const items = Array.isArray(page?.items) ? page.items : [];
      if (items.length === 0) {
        listHost.appendChild(
          createEmptyState({
            title: unreadOnly ? "Bạn đã đọc hết thông báo" : "Chưa có thông báo nào",
            description: "Các cập nhật kiểm đếm, xét duyệt và trao nhận liên quan tới tài khoản của bạn sẽ hiển thị tại đây.",
          }),
        );
        return;
      }

      for (const n of items) {
        const isUnread = !n.read_at;
        const readBtn = isUnread
          ? el(
              "button",
              {
                type: "button",
                className: "btn btn-secondary btn-sm",
                onClick: async () => {
                  readBtn.disabled = true;
                  readBtn.textContent = "Đang cập nhật...";
                  clear(bannerBox);
                  try {
                    await api.markNoticeRead(n.id, { signal });
                    await loadNotices();
                  } catch (err) {
                    if (err instanceof ApiError && err.code === "ABORTED") return;
                    bannerBox.appendChild(renderPhase2ErrorCard(err, { featureName: "đánh dấu đã đọc" }));
                    readBtn.disabled = false;
                    readBtn.textContent = "Đánh dấu đã đọc";
                  }
                },
              },
              "Đánh dấu đã đọc",
            )
          : el("span", { className: "small muted" }, `Đã đọc lúc ${formatDateTimeVN(n.read_at)}`);

        listHost.appendChild(
          el(
            "article",
            { className: isUnread ? "sub-card notice-card notice-unread stack" : "sub-card notice-card stack" },
            el(
              "div",
              { className: "inline-between" },
              el(
                "div",
                { className: "inline-row" },
                el("span", { className: isUnread ? "badge badge-warning" : "badge" }, tNoticeType(n.type)),
                n.item_type_id ? el("strong", {}, tItem(n.item_type_id)) : null,
                n.quantity !== null && n.quantity !== undefined ? el("span", { className: "badge" }, `Số lượng: ${formatNumberVN(n.quantity)}`) : null,
              ),
              readBtn,
            ),
            el("p", { style: "margin:0" }, n.message),
            el("div", { className: "small muted" }, `Ghi nhận lúc ${formatDateTimeVN(n.created_at)}`),
          ),
        );
      }

      const prevBtn = el(
        "button",
        {
          type: "button",
          className: "btn btn-secondary btn-sm",
          disabled: offset === 0,
          onClick: () => {
            if (loading || offset === 0) return;
            offset = Math.max(0, offset - PAGE_SIZE);
            loadNotices();
          },
        },
        "← Trang trước",
      );
      const nextBtn = el(
        "button",
        {
          type: "button",
          className: "btn btn-secondary btn-sm",
          disabled: items.length < PAGE_SIZE,
          onClick: () => {
            if (loading || items.length < PAGE_SIZE) return;
            offset += PAGE_SIZE;
            loadNotices();
          },
        },
        "Trang sau →",
      );
      listHost.appendChild(
        el(
          "div",
          { className: "inline-between" },
          el("span", { className: "small muted" }, `Đang hiển thị từ mục ${offset + 1} đến ${offset + items.length}`),
          el("div", { className: "inline-row" }, prevBtn, nextBtn),
        ),
      );
    } catch (err) {
      if (current !== generation || (err instanceof ApiError && err.code === "ABORTED")) return;
      clear(listHost);
      listHost.appendChild(renderPhase2ErrorCard(err, { featureName: "thông báo", onRetry: loadNotices }));
    } finally {
      if (current === generation) loading = false;
    }
  }

  filterCheckbox.addEventListener("change", () => {
    unreadOnly = filterCheckbox.checked;
    offset = 0;
    loadNotices();
  });

  loadNotices();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Thông báo của tôi",
      "Chỉ hiển thị các sự kiện đã ghi nhận thuộc tài khoản của bạn, hoàn toàn ẩn danh thông tin cá nhân đối tác.",
      [badgeSlot, el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: loadNotices }, "Tải lại")],
    ),
    bannerBox,
    el(
      "section",
      { className: "sub-card inline-row" },
      el("label", { className: "checkbox-row" }, filterCheckbox, el("span", {}, "Chỉ hiển thị thông báo chưa đọc")),
    ),
    listHost,
  );
}

/* ==================== G1-05: LÝ DO CHƯA PHÂN BỔ (OWNER: DONOR / RECIPIENT) ==================== */
export function renderOwnerReasonsView({ signal }) {
  const PAGE_SIZE = 20;
  let offset = 0;

  const itemFilter = el(
    "select",
    { className: "select", style: "max-width: 280px;", "aria-label": "Lọc theo loại vật phẩm" },
    el("option", { value: "" }, "Tất cả 34 loại vật phẩm"),
    Object.entries(BASE_LABELS_VI.item).map(([code, name]) => el("option", { value: code }, name)),
  );

  const listHost = el("section", { className: "card stack" });

  async function loadReasons() {
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải lý do phân bổ..."));
    try {
      const page = await api.listOwnerReasons(
        { item_type_id: itemFilter.value || undefined, limit: PAGE_SIZE, offset },
        { signal },
      );
      clear(listHost);

      const items = Array.isArray(page?.items) ? page.items : [];
      if (items.length === 0) {
        listHost.appendChild(
          createEmptyState({
            title: "Chưa có ghi nhận lý do phân bổ",
            description: "Khi có lô vật phẩm hoặc nhu cầu của bạn chưa được ghép nối hoặc đang chờ xác nhận, hệ thống sẽ giải thích rõ tại đây.",
          }),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        items.map((r) =>
          el(
            "tr",
            {},
            el("td", {}, el("strong", {}, r.entity_kind === "LOT" ? `Lô #${r.entity_id}` : `Nhu cầu #${r.entity_id}`)),
            el("td", {}, tItem(r.item_type_id)),
            el("td", { className: "tabular-nums" }, formatNumberVN(r.quantity)),
            el("td", {}, el("span", { className: "badge badge-info" }, tReason(r.reason_code))),
            el("td", {}, r.message),
            el("td", { className: "small muted" }, formatDateTimeVN(r.evaluated_at)),
          ),
        ),
      );

      listHost.appendChild(
        el("div", { className: "small muted meta-lines" }, el("span", {}, `Đối chiếu lúc: ${formatDateTimeVN(page.as_of)}`), el("span", {}, `Tổng cộng: ${formatNumberVN(page.total ?? items.length)} mục`)),
      );
      listHost.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("thead", {}, el("tr", {}, el("th", {}, "Đối tượng"), el("th", {}, "Vật phẩm"), el("th", {}, "Số lượng"), el("th", {}, "Phân loại lý do"), el("th", {}, "Giải thích"), el("th", {}, "Đánh giá lúc"))),
            tbody,
          ),
        ),
      );

      const total = Number(page.total ?? items.length);
      listHost.appendChild(
        el(
          "div",
          { className: "inline-between" },
          el("span", { className: "small muted" }, `Hiển thị ${offset + 1}–${offset + items.length} / ${formatNumberVN(total)}`),
          el(
            "div",
            { className: "inline-row" },
            el("button", { type: "button", className: "btn btn-secondary btn-sm", disabled: offset === 0, onClick: () => { offset = Math.max(0, offset - PAGE_SIZE); loadReasons(); } }, "← Trang trước"),
            el("button", { type: "button", className: "btn btn-secondary btn-sm", disabled: offset + items.length >= total, onClick: () => { offset += PAGE_SIZE; loadReasons(); } }, "Trang sau →"),
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(renderPhase2ErrorCard(err, { featureName: "lý do chưa phân bổ", onRetry: loadReasons }));
    }
  }

  itemFilter.addEventListener("change", () => {
    offset = 0;
    loadReasons();
  });

  loadReasons();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Lý do chưa phân bổ",
      "Giải thích minh bạch dựa trên dữ liệu cung — cầu thực tế của riêng tài khoản bạn, không lộ thông tin cá nhân của người khác.",
      [el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: loadReasons }, "Tải lại")],
    ),
    el("section", { className: "sub-card inline-row" }, el("label", { className: "field-label" }, "Lọc vật phẩm:"), itemFilter),
    listHost,
  );
}

/* ==================== G1-05: LÝ DO CHƯA PHÂN BỔ (ADMIN) ==================== */
export function renderAdminReasonsView({ signal }) {
  const PAGE_SIZE = 25;
  let offset = 0;

  const runIdInput = el("input", { type: "number", min: "1", className: "input input-sm", placeholder: "Mã đợt (tùy chọn)", style: "width: 150px;" });
  const kindSelect = el(
    "select",
    { className: "select", style: "width: 200px;" },
    el("option", { value: "" }, "Tất cả đối tượng"),
    el("option", { value: "LOT" }, "Lô nguồn cung"),
    el("option", { value: "REQUEST_LINE" }, "Dòng nhu cầu"),
  );
  const itemSelect = el(
    "select",
    { className: "select", style: "width: 220px;" },
    el("option", { value: "" }, "Tất cả vật phẩm"),
    Object.entries(BASE_LABELS_VI.item).map(([code, name]) => el("option", { value: code }, name)),
  );
  const filterBtn = el("button", { type: "button", className: "btn btn-primary btn-sm" }, "Lọc lý do");
  const listHost = el("section", { className: "card stack" });

  function formatEvidence(ev) {
    if (!ev || typeof ev !== "object") return "—";
    const srcLabel = ev.source === "RUN_SNAPSHOT" ? "Ảnh chụp đợt phân bổ" : "Trạng thái hiện tại";
    const parts = [srcLabel, ev.evidence_complete ? "Đủ bằng chứng" : "Thiếu bằng chứng"];
    if (ev.available_supply != null) parts.push(`Cung khả dụng: ${ev.available_supply}`);
    if (ev.open_demand != null) parts.push(`Cầu mở: ${ev.open_demand}`);
    if (ev.eligible_edges != null) parts.push(`Cạnh tương thích: ${ev.eligible_edges}`);
    if (ev.reserved != null) parts.push(`Đang giữ: ${ev.reserved}`);
    if (ev.received != null) parts.push(`Đã nhận: ${ev.received}`);
    return parts.join(" · ");
  }

  async function loadReasons() {
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải phân tích lý do..."));
    try {
      const q = { limit: PAGE_SIZE, offset };
      if (runIdInput.value.trim()) q.run_id = runIdInput.value.trim();
      if (kindSelect.value) q.entity_kind = kindSelect.value;
      if (itemSelect.value) q.item_type_id = itemSelect.value;

      const page = await api.listAdminReasons(q, { signal });
      clear(listHost);

      const items = Array.isArray(page?.items) ? page.items : [];
      if (items.length === 0) {
        listHost.appendChild(
          createEmptyState({
            title: "Không có mục lý do nào khớp bộ lọc",
            description: "Thử xóa bớt điều kiện lọc hoặc chọn một đợt phân bổ khác.",
          }),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        items.map((r) =>
          el(
            "tr",
            {},
            el("td", {}, el("strong", {}, r.entity_kind === "LOT" ? `Lô #${r.entity_id}` : `Nhu cầu #${r.entity_id}`), r.run_id ? el("div", { className: "small muted" }, `Đợt #${r.run_id}`) : null),
            el("td", {}, tItem(r.item_type_id)),
            el("td", { className: "tabular-nums" }, formatNumberVN(r.quantity)),
            el("td", {}, el("span", { className: r.reason_code === "INSUFFICIENT_EVIDENCE" ? "badge badge-warning" : "badge badge-info" }, tReason(r.reason_code))),
            el("td", { className: "small" }, formatEvidence(r.evidence)),
            el("td", { className: "small muted" }, formatDateTimeVN(r.evaluated_at)),
          ),
        ),
      );

      listHost.appendChild(
        el("div", { className: "small muted meta-lines" }, el("span", {}, `Thời điểm đánh giá: ${formatDateTimeVN(page.as_of)}`), el("span", {}, `Tổng cộng: ${formatNumberVN(page.total ?? items.length)} bản ghi`)),
      );
      listHost.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("thead", {}, el("tr", {}, el("th", {}, "Đối tượng"), el("th", {}, "Vật phẩm"), el("th", {}, "SL"), el("th", {}, "Lý do"), el("th", {}, "Bằng chứng đối chiếu"), el("th", {}, "Thời điểm"))),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(renderPhase2ErrorCard(err, { featureName: "bảng lý do quản trị", onRetry: loadReasons }));
    }
  }

  filterBtn.addEventListener("click", () => {
    offset = 0;
    loadReasons();
  });

  loadReasons();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Lý do chưa phân bổ & Bằng chứng",
      "Phân biệt trạng thái hiện tại và dữ liệu tại thời điểm phân bổ.",
    ),
    el(
      "section",
      { className: "sub-card inline-row" },
      el("label", { className: "field-label" }, "Đợt:"),
      runIdInput,
      kindSelect,
      itemSelect,
      filterBtn,
    ),
    listHost,
  );
}

/* ==================== G1-05: DASHBOARD BÁO CÁO, XUẤT CSV/JSON, CẢNH BÁO 30 NGÀY & AI USAGE ==================== */
export function renderAdminReportsView({ signal }) {
  const now = new Date();
  const thirtyDaysAgo = new Date(now.getTime() - 30 * 24 * 3600 * 1000);

  const fromDateInput = el("input", { id: "rep-from", type: "date", className: "input input-sm", value: formatDateYmdVN(thirtyDaysAgo), style: "width: 170px;" });
  const toDateInput = el("input", { id: "rep-to", type: "date", className: "input input-sm", value: formatDateYmdVN(now), style: "width: 170px;" });
  const itemSelect = el(
    "select",
    { id: "rep-item", className: "select", style: "width: 220px;" },
    el("option", { value: "" }, "Tất cả 34 loại vật phẩm"),
    Object.entries(BASE_LABELS_VI.item).map(([code, name]) => el("option", { value: code }, name)),
  );

  const bannerBox = el("div", { className: "stack" });
  const dirtyNoticeBox = el("div", { className: "stack" });
  const cohortHost = el("section", { className: "card stack" });
  const alertHost = el("section", { className: "card stack" });
  const aiUsageHost = el("section", { className: "card stack" });

  const btnExportCsv = el("button", { type: "button", className: "btn btn-secondary btn-sm", disabled: true }, "Xuất CSV");
  const btnExportJson = el("button", { type: "button", className: "btn btn-secondary btn-sm", disabled: true }, "Xuất JSON");

  let lastSuccessfulReportQuery = null; // { from_utc, to_utc, item_type_id, from_vn, to_vn }
  let isFilterDirty = false;
  let filterRevision = 0;
  let reportLoading = false;
  let reportSeq = 0;
  let activeReportController = null;

  function abortActiveReport() {
    if (activeReportController) {
      activeReportController.abort();
      activeReportController = null;
    }
  }
  if (signal && typeof signal.addEventListener === "function") {
    signal.addEventListener("abort", abortActiveReport, { once: true });
  }

  function syncExportState() {
    const canExport = Boolean(lastSuccessfulReportQuery) && !isFilterDirty && !reportLoading;
    btnExportCsv.disabled = !canExport;
    btnExportJson.disabled = !canExport;
    clear(dirtyNoticeBox);
    if (isFilterDirty && lastSuccessfulReportQuery) {
      dirtyNoticeBox.appendChild(
        createAlert(
          "warning",
          null,
          "Bộ lọc báo cáo đã thay đổi — hãy bấm Xem báo cáo để cập nhật số liệu đồng bộ trước khi xuất CSV/JSON.",
        ),
      );
    }
  }

  function markFilterDirty() {
    filterRevision += 1;
    isFilterDirty = true;
    syncExportState();
  }

  fromDateInput.addEventListener("change", markFilterDirty);
  fromDateInput.addEventListener("input", markFilterDirty);
  toDateInput.addEventListener("change", markFilterDirty);
  toDateInput.addEventListener("input", markFilterDirty);
  itemSelect.addEventListener("change", markFilterDirty);

  function buildUtcRange() {
    const { from_utc, to_utc } = buildVietnamDateRangeUtc(fromDateInput.value, toDateInput.value, new Date());
    return {
      from_utc,
      to_utc,
      item_type_id: itemSelect.value || undefined,
      from_vn: fromDateInput.value,
      to_vn: toDateInput.value,
    };
  }

  async function loadReports() {
    clear(bannerBox);
    let captured;
    try {
      captured = buildUtcRange();
    } catch (valErr) {
      bannerBox.appendChild(createAlert("danger", "Khoảng thời gian chưa hợp lệ", valErr.message));
      return;
    }

    abortActiveReport();
    activeReportController = new AbortController();
    const localSignal = activeReportController.signal;
    const seq = ++reportSeq;
    const capturedFilterRevision = filterRevision;
    reportLoading = true;
    syncExportState();

    clear(cohortHost);
    clear(alertHost);
    cohortHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải số liệu báo cáo từ máy chủ..."));
    alertHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang kiểm tra cảnh báo cửa sổ 30 ngày..."));

    try {
      const apiQuery = {
        from_utc: captured.from_utc,
        to_utc: captured.to_utc,
        item_type_id: captured.item_type_id,
      };
      const report = await api.getAdminReports(apiQuery, { signal: localSignal });
      if (seq !== reportSeq || localSignal.aborted) return;

      lastSuccessfulReportQuery = { ...captured };
      isFilterDirty = capturedFilterRevision !== filterRevision;
      reportLoading = false;
      syncExportState();

      clear(cohortHost);
      clear(alertHost);

      const rows = Array.isArray(report?.rows) ? report.rows : [];
      cohortHost.appendChild(
        el(
          "div",
          { className: "inline-between" },
          el("h2", { style: "margin:0" }, "Báo cáo phân bổ theo khoảng thời gian lọc"),
          el("span", { className: "small muted" }, `Chụp lúc ${formatDateTimeVN(report.as_of)}`),
        ),
      );
      cohortHost.appendChild(
        el(
          "p",
          { className: "small muted", style: "margin:0" },
          `Cửa sổ lọc: ${formatDateTimeVN(report.window_start)} → ${formatDateTimeVN(report.window_end)}. Tách theo loại và đơn vị. Cam kết ròng = Đang giữ + Đã nhận. Tệp xuất dùng cùng khoảng lọc.`,
        ),
      );

      if (rows.length === 0) {
        cohortHost.appendChild(
          createEmptyState({
            title: "Không có lô vật phẩm nào trong khoảng lọc này",
            description: "Thử mở rộng khoảng ngày hoặc bỏ lọc theo loại vật phẩm.",
          }),
        );
      } else {
        const tbody = el(
          "tbody",
          {},
          rows.map((r) =>
            el(
              "tr",
              {},
              el("td", {}, el("strong", {}, tItem(r.item_type_id))),
              el("td", {}, tUnit(r.unit)),
              el("td", { className: "tabular-nums" }, formatNumberVN(r.lot_count)),
              el("td", { className: "tabular-nums" }, formatNumberVN(r.approved)),
              el("td", { className: "tabular-nums" }, formatNumberVN(r.available)),
              el("td", { className: "tabular-nums" }, formatNumberVN(r.blocked_free)),
              el("td", { className: "tabular-nums" }, formatNumberVN(r.reserved)),
              el("td", { className: "tabular-nums" }, formatNumberVN(r.received)),
              el("td", { className: "tabular-nums" }, formatNumberVN(r.withdrawn)),
              el("td", { className: "tabular-nums" }, formatNumberVN(r.committed_net)),
              el("td", { className: "tabular-nums" }, formatRatioVi(r.received_over_approved)),
              el("td", { className: "tabular-nums" }, formatRatioVi(r.received_over_committed)),
            ),
          ),
        );

        const chartsNode = renderReportCohortCharts(rows);
        if (chartsNode) cohortHost.appendChild(chartsNode);
        cohortHost.appendChild(
          el(
            "div",
            { className: "table-wrap" },
            el(
              "table",
              { className: "data-table" },
              el(
                "thead",
                {},
                el(
                  "tr",
                  {},
                  el("th", {}, "Vật phẩm"),
                  el("th", {}, "Đơn vị"),
                  el("th", {}, "Số lô"),
                  el("th", {}, "Đã duyệt"),
                  el("th", {}, "Khả dụng"),
                  el("th", {}, "Đang khóa"),
                  el("th", {}, "Giữ chỗ"),
                  el("th", {}, "Đã nhận"),
                  el("th", {}, "Đã rút"),
                  el("th", {}, "Cam kết ròng"),
                  el("th", {}, "Nhận / Duyệt"),
                  el("th", {}, "Nhận / Cam kết ròng"),
                ),
              ),
              tbody,
            ),
          ),
        );
      }

      // Khu vực cảnh báo TÁCH BIỆT khỏi khoảng lọc báo cáo (D2-07: LOT rolling 30 ngày)
      alertHost.appendChild(
        el(
          "div",
          { className: "inline-between" },
          el("h2", { style: "margin:0" }, "Cảnh báo tỷ lệ nhận thấp (Cửa sổ trượt 30 ngày theo LÔ)"),
          el(
            "span",
            { className: report.alert_status === "EVALUATED" ? "badge badge-info" : "badge" },
            report.alert_status === "EVALUATED" ? "Đã đánh giá" : "Chưa bật ngưỡng cảnh báo",
          ),
        ),
      );
      alertHost.appendChild(
        el(
          "p",
          { className: "small muted", style: "margin:0" },
          "Lưu ý: Cảnh báo được đánh giá độc lập trên cửa sổ trượt theo LÔ do máy chủ cấu hình và chỉ dùng để hỗ trợ rà soát, không tự động khóa tài khoản hay đổi phân bổ.",
        ),
      );

      const alerts = Array.isArray(report?.alerts) ? report.alerts : [];
      if (report.alert_status === "NOT_CONFIGURED") {
        alertHost.appendChild(
          createAlert(
            "info",
            "Ngưỡng cảnh báo chưa được kích hoạt",
            "Hệ thống chỉ kích hoạt cảnh báo tỷ lệ nhận thấp sau khi chính sách Phase 2 được phê duyệt.",
          ),
        );
      } else if (alerts.length === 0) {
        alertHost.appendChild(createAlert("success", "Không có cảnh báo tỷ lệ nhận thấp trong 30 ngày qua", "Các nhóm lô đủ quan sát đều đạt ngưỡng ổn định."));
      } else {
        for (const a of alerts) {
          alertHost.appendChild(
            createAlert(
              "warning",
              `${tItem(a.item_type_id)} (${formatNumberVN(a.cohort_count)} ${a.sample_unit === "LOT" ? "lô" : "đơn vị"}) — Tỷ lệ nhận/duyệt: ${formatRatioVi(a.received_over_approved)}`,
              a.message,
            ),
          );
        }
      }
    } catch (err) {
      if (seq !== reportSeq || (err instanceof ApiError && err.code === "ABORTED")) return;
      lastSuccessfulReportQuery = null;
      reportLoading = false;
      syncExportState();
      clear(cohortHost);
      clear(alertHost);
      cohortHost.appendChild(renderPhase2ErrorCard(err, { featureName: "báo cáo tổng hợp", onRetry: loadReports }));
      alertHost.appendChild(
        el("p", { className: "small muted", style: "margin:0" }, "Khu vực cảnh báo cửa sổ trượt 30 ngày theo LÔ sẽ hiển thị khi tải được dữ liệu báo cáo."),
      );
    }
  }

  async function handleExport(format) {
    clear(bannerBox);
    if (!lastSuccessfulReportQuery || isFilterDirty || reportLoading) {
      bannerBox.appendChild(
        createAlert(
          "warning",
          "Chưa thể xuất tệp báo cáo",
          isFilterDirty
            ? "Bộ lọc đã thay đổi sau lần xem gần nhất. Vui lòng bấm Xem báo cáo trước khi xuất."
            : "Vui lòng đợi tải xong báo cáo hợp lệ trước khi xuất tệp.",
        ),
      );
      return;
    }

    const frozen = lastSuccessfulReportQuery;
    const query = {
      from_utc: frozen.from_utc,
      to_utc: frozen.to_utc,
      item_type_id: frozen.item_type_id,
      format,
    };

    try {
      const blob = await api.exportAdminReports(query, { signal, responseType: "blob" });
      const url = URL.createObjectURL(blob);
      const itemSuffix = frozen.item_type_id ? `-${frozen.item_type_id.toLowerCase()}` : "";
      const a = el("a", {
        href: url,
        download: `baocao-phanbo-${frozen.from_vn}_${frozen.to_vn}${itemSuffix}.${format}`,
      });
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      bannerBox.appendChild(
        createAlert(
          "success",
          null,
          `Đã tải xuống tệp ${format.toUpperCase()} khớp đúng khoảng lọc ${frozen.from_vn} → ${frozen.to_vn}.`,
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      bannerBox.appendChild(renderPhase2ErrorCard(err, { featureName: `xuất tệp ${format.toUpperCase()}` }));
    }
  }

  btnExportCsv.addEventListener("click", () => handleExport("csv"));
  btnExportJson.addEventListener("click", () => handleExport("json"));

  async function loadAiUsage() {
    clear(aiUsageHost);
    aiUsageHost.appendChild(el("h2", { style: "margin:0" }, "Thống kê lượt gọi AI hôm nay (giờ Việt Nam)"));
    aiUsageHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải thống kê AI..."));
    try {
      const usage = await api.getAdminAiUsage({}, { signal });
      clear(aiUsageHost);
      aiUsageHost.appendChild(
        el("div", { className: "inline-between" }, el("h2", { style: "margin:0" }, `Thống kê AI ngày ${usage.period_local}`), el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: loadAiUsage }, "Tải lại")),
      );
      const items = Array.isArray(usage?.items) ? usage.items : [];
      if (items.length === 0) {
        aiUsageHost.appendChild(el("p", { className: "small muted", style: "margin:0" }, "Chưa có lượt gọi nhà cung cấp AI nào trong ngày."));
        return;
      }
      const usageChart = renderAiUsageChart(items);
      if (usageChart) aiUsageHost.appendChild(usageChart);
      aiUsageHost.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("thead", {}, el("tr", {}, el("th", {}, "Mô hình"), el("th", {}, "Tác vụ"), el("th", {}, "Số lượt gọi"), el("th", {}, "Đơn vị xử lý AI đầu vào"), el("th", {}, "Đơn vị xử lý AI đầu ra"), el("th", {}, "Lượt chưa đo được mức sử dụng"), el("th", {}, "Đơn vị xử lý AI ước lượng bảo lưu"))),
            el(
              "tbody",
              {},
              items.map((u) =>
                el(
                  "tr",
                  {},
                  el("td", {}, u.model),
                  el("td", {}, tAiTask(u.task)),
                  el("td", { className: "tabular-nums" }, formatNumberVN(u.attempts)),
                  el("td", { className: "tabular-nums" }, formatNumberVN(u.known_prompt_tokens)),
                  el("td", { className: "tabular-nums" }, formatNumberVN(u.known_completion_tokens)),
                  el("td", { className: "tabular-nums" }, formatNumberVN(u.unknown_usage_attempts)),
                  el("td", { className: "tabular-nums" }, formatNumberVN(u.reserved_tokens ?? 0)),
                ),
              ),
            ),
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(aiUsageHost);
      aiUsageHost.appendChild(el("h2", { style: "margin:0" }, "Thống kê lượt gọi AI (giờ Việt Nam)"));
      aiUsageHost.appendChild(renderPhase2ErrorCard(err, { featureName: "thống kê sử dụng AI", onRetry: loadAiUsage }));
    }
  }

  loadReports();
  loadAiUsage();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Báo cáo, Cảnh báo & Xuất dữ liệu",
      'Số liệu đối chiếu trực tiếp từ máy chủ; tỷ lệ có mẫu số bằng 0 hiển thị "Không áp dụng" (không ghi 0%).',
      [btnExportCsv, btnExportJson],
    ),
    bannerBox,
    el(
      "section",
      { className: "sub-card inline-row" },
      el("label", { className: "field-label", for: "rep-from" }, "Từ ngày (giờ VN):"),
      fromDateInput,
      el("label", { className: "field-label", for: "rep-to" }, "Đến ngày (giờ VN):"),
      toDateInput,
      itemSelect,
      el("button", { type: "button", className: "btn btn-primary btn-sm", onClick: loadReports }, "Xem báo cáo"),
    ),
    dirtyNoticeBox,
    cohortHost,
    alertHost,
    aiUsageHost,
  );
}
