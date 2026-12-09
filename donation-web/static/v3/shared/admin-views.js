/**
 * Giao diện nghiệp vụ Quản trị viên (Admin) — G1-01/02/03 + G6/G5/G3/G4.
 * Đã sửa toàn bộ hộp thoại chi tiết (Lô kho, Ngữ cảnh Run) dùng createDetailModal đóng được bằng nút Đóng / Esc / backdrop,
 * truyền signal cho mọi modal, Việt hóa toàn diện và bảo toàn 100% các guard R04, R05, R10.
 */
import { api, ApiError, isPhase2UnavailableError } from "./api-client.js";
import {
  clear,
  clearHandoverIntent,
  createAlert,
  createDetailModal,
  createEmptyState,
  createModal,
  el,
  formatDateTimeVN,
  formatNumberVN,
  getHandoverIntent,
  parseStrictInt,
  prepareDurableHandoverIntent,
  shouldRetainUncertainIntent,
} from "./dom.js";
import { CANCEL_MODES, deriveCommitmentStatus, getStatusLabel, renderStatusBadge } from "./status.js";
import {
  BASE_LABELS_VI,
  formatApiErrorVi,
  formatAttributesVi,
  tAlgorithm,
  tAssessmentFlag,
  tAssessmentSummary,
  tCondition,
  tItem,
  tItemWithSubtype,
  tReason,
  tUnit,
} from "./i18n-vi.js";
import {
  formatOwnerIntakeCount,
  generateOperationKey,
  nowLocalDateTimeInputValue,
  toUtcIsoZ,
} from "./phase2-rules.js";
import {
  renderAdminReasonsView,
  renderAdminReportsView,
  renderInventoryFiveStatesLegend,
  renderLotFiveStateBadges,
  renderPhase2ErrorCard,
} from "./phase2-views.js";
import {
  parseValidAlpha,
  renderAlgorithmExplainerTab,
  renderAllocationStatusBanner,
  renderCompareVisualWorkspace,
  renderRunDetailTabs,
} from "./allocation-viz.js";
import { renderInventoryFiveStateChart } from "./analytics-charts.js";

function renderAssessmentText(box, assessment) {
  const summary = tAssessmentSummary(assessment.summary);
  const flags = Array.isArray(assessment.flags) ? assessment.flags : [];
  const localized = flags.map(tAssessmentFlag).filter(Boolean);
  const unknown = flags.filter((flag) => !tAssessmentFlag(flag));
  box.appendChild(el("div", { className: "inline-row" },
    renderStatusBadge("ai_assessment", assessment.status),
    el("span", {}, summary || "Có nội dung đánh giá gốc cần xem xét.")));
  if (localized.length) box.appendChild(el("div", { className: "small", style: "color:var(--warning);font-weight:700;" }, `Lưu ý: ${localized.join("; ")}`));
  if (!summary || unknown.length) {
    const disclosure = el("details", { className: "small" }, el("summary", {}, "Xem nội dung đánh giá gốc chưa có bản dịch"));
    if (!summary) disclosure.appendChild(el("p", {}, String(assessment.summary || "")));
    for (const flag of unknown) disclosure.appendChild(el("div", {}, String(flag)));
    box.appendChild(disclosure);
  }
}

function pageHeader(title, subtitle, actions = []) {
  return el(
    "div",
    { className: "page-header" },
    el("div", {}, el("h1", {}, title), subtitle ? el("p", { className: "muted prose-limit", style: "margin:0" }, subtitle) : null),
    actions.length ? el("div", { className: "page-header-actions" }, actions) : null,
  );
}

function decisionLabelVi(decision) {
  if (decision === "APPROVED") return "Phê duyệt";
  if (decision === "NEEDS_REVIEW") return "Yêu cầu bổ sung";
  if (decision === "REJECTED") return "Từ chối";
  return decision;
}

/* ==================== 1. ADMIN DASHBOARD (4 vùng độc lập — không giả số 0 khi lỗi) ==================== */
function createIndependentKpiRegion({ label, fetchFn, formatSuccess, signal }) {
  const card = el("article", { className: "card kpi-card kpi-region-card" });

  async function load() {
    clear(card);
    card.appendChild(el("div", { className: "kpi-label" }, label));
    card.appendChild(el("p", { className: "small muted", role: "status", style: "margin:0" }, "Đang tải dữ liệu..."));
    try {
      const data = await fetchFn({ signal });
      const { value, note } = formatSuccess(data);
      clear(card);
      card.appendChild(el("div", { className: "kpi-label" }, label));
      card.appendChild(el("div", { className: "kpi-value tabular-nums" }, formatNumberVN(value)));
      card.appendChild(el("div", { className: "kpi-note" }, note));
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(card);
      card.appendChild(el("div", { className: "kpi-label" }, label));
      card.appendChild(el("div", { className: "small field-error", role: "alert" }, formatApiErrorVi(err, "Không tải được chỉ số này.")));
      card.appendChild(el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: load }, "Thử lại"));
    }
  }

  load();
  return card;
}

function renderAdminDashboard({ signal }) {
  const kpiSupply = el("article", { className: "card kpi-card kpi-region-card" });
  const kpiDemand = el("article", { className: "card kpi-card kpi-region-card" });

  let snapSeq = 0;
  async function loadSnapshotPair() {
    const seq = ++snapSeq;
    for (const [card, lbl] of [
      [kpiSupply, "Lô nguồn cung khả dụng"],
      [kpiDemand, "Dòng nhu cầu trong hàng chờ"],
    ]) {
      clear(card);
      card.appendChild(el("div", { className: "kpi-label" }, lbl));
      card.appendChild(el("p", { className: "small muted", role: "status", style: "margin:0" }, "Đang tải dữ liệu..."));
    }
    try {
      const snap = await api.getSnapshot({ signal });
      if (seq !== snapSeq) return;
      const asOfNote = `Chụp lúc ${formatDateTimeVN(snap?.as_of)}`;
      const itemsCount = Array.isArray(snap?.items) ? snap.items.length : 0;
      const reqsCount = Array.isArray(snap?.requests) ? snap.requests.length : 0;

      clear(kpiSupply);
      kpiSupply.appendChild(el("div", { className: "kpi-label" }, "Lô nguồn cung khả dụng"));
      kpiSupply.appendChild(el("div", { className: "kpi-value tabular-nums" }, formatNumberVN(itemsCount)));
      kpiSupply.appendChild(el("div", { className: "kpi-note" }, asOfNote));

      clear(kpiDemand);
      kpiDemand.appendChild(el("div", { className: "kpi-label" }, "Dòng nhu cầu trong hàng chờ"));
      kpiDemand.appendChild(el("div", { className: "kpi-value tabular-nums" }, formatNumberVN(reqsCount)));
      kpiDemand.appendChild(el("div", { className: "kpi-note meta-lines" }, el("span", {}, asOfNote), el("span", {}, "Các nhu cầu đã duyệt còn thiếu")));
    } catch (err) {
      if (seq !== snapSeq || (err instanceof ApiError && err.code === "ABORTED")) return;
      const errMsg = formatApiErrorVi(err, "Không tải được ảnh chụp kho & hàng chờ.");
      for (const [card, lbl] of [
        [kpiSupply, "Lô nguồn cung khả dụng"],
        [kpiDemand, "Dòng nhu cầu trong hàng chờ"],
      ]) {
        clear(card);
        card.appendChild(el("div", { className: "kpi-label" }, lbl));
        card.appendChild(el("div", { className: "small field-error", role: "alert" }, errMsg));
        card.appendChild(el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: loadSnapshotPair }, "Thử lại"));
      }
    }
  }
  loadSnapshotPair();

  const kpiDonorRev = createIndependentKpiRegion({
    label: "Phiếu quyên góp chờ duyệt",
    fetchFn: (opts) => api.listAdminDonationReviews(opts),
    formatSuccess: (list) => ({
      value: Array.isArray(list) ? list.length : 0,
      note: "Cần kiểm đếm & duyệt trước khi tạo lô kho",
    }),
    signal,
  });

  const kpiReqRev = createIndependentKpiRegion({
    label: "Yêu cầu ngoại lệ chờ xem",
    fetchFn: (opts) => api.listAdminRequestReviews(opts),
    formatSuccess: (list) => ({
      value: Array.isArray(list) ? list.length : 0,
      note: "Các yêu cầu cần quản trị viên xét duyệt",
    }),
    signal,
  });

  const kpiHost = el("div", { className: "grid-4" }, kpiSupply, kpiDemand, kpiDonorRev, kpiReqRev);
  const reconHost = el("section", { className: "card stack" });

  async function loadRecon() {
    clear(reconHost);
    reconHost.appendChild(
      el(
        "div",
        { className: "inline-between" },
        el("h2", { style: "margin:0" }, "Trạng thái đối soát dữ liệu"),
        el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: loadRecon }, "Kiểm tra lại"),
      ),
    );
    reconHost.appendChild(el("p", { className: "muted", role: "status", style: "margin:0" }, "Đang kiểm tra toàn vẹn dữ liệu..."));
    try {
      const recon = await api.getReconciliation({ signal });
      clear(reconHost);
      reconHost.appendChild(
        el(
          "div",
          { className: "inline-between" },
          el("h2", { style: "margin:0" }, "Trạng thái đối soát dữ liệu"),
          el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: loadRecon }, "Kiểm tra lại"),
        ),
      );
      const issues = Array.isArray(recon?.issues) ? recon.issues : [];
      reconHost.appendChild(
        createAlert(
          recon?.ok ? "success" : "warning",
          recon?.ok
            ? `Hệ thống toàn vẹn (Cơ sở dữ liệu phiên bản ${recon?.schema_version ?? 4} · 0 sai lệch)`
            : `Phát hiện ${issues.length} cảnh báo đối soát (Phiên bản ${recon?.schema_version ?? 4})`,
          recon?.ok
            ? "Số dư lô kho, nhu cầu, cam kết trao nhận và sổ cái điểm yêu cầu vật phẩm đang khớp hoàn toàn."
            : "Vui lòng rà soát chi tiết cảnh báo thật từ máy chủ bên dưới.",
        ),
      );
      if (issues.length > 0) {
        reconHost.appendChild(
          el(
            "details",
            { className: "catalog-table-details", open: true },
            el("summary", {}, `Chi tiết ${issues.length} cảnh báo đối soát`),
            el(
              "ul",
              { className: "small", style: "margin: 8px 0 0; padding-left: 20px;" },
              issues.map((iss) => el("li", {}, iss)),
            ),
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(reconHost);
      reconHost.appendChild(
        el(
          "div",
          { className: "inline-between" },
          el("h2", { style: "margin:0" }, "Trạng thái đối soát dữ liệu"),
          el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: loadRecon }, "Thử lại"),
        ),
      );
      reconHost.appendChild(createAlert("danger", "Không tải được trạng thái đối soát", formatApiErrorVi(err)));
    }
  }

  loadRecon();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Tổng quan vận hành & điều phối",
      "Giám sát nguồn cung đã duyệt, hàng chờ nhu cầu, xét duyệt hồ sơ và điều phối phân bổ A/B/C.",
      [
        el("a", { className: "btn btn-primary", href: "#/admin/allocation" }, "So sánh & Phân bổ A/B/C"),
        el("a", { className: "btn btn-secondary", href: "#/admin/donations" }, "Duyệt phiếu quyên góp"),
      ],
    ),
    kpiHost,
    reconHost,
  );
}


/* ==================== G3-02: ADMIN DONATION SEARCH PANEL ==================== */
function createAdminDonationSearchSection({ signal, onSelectFormId }) {
  const PAGE_SIZE = 20;
  let offset = 0;

  const qInput = el("input", {
    type: "search",
    className: "input input-sm",
    placeholder: "Nhập mã phiếu hoặc tên người quyên góp...",
    "aria-label": "Tìm phiếu quyên góp theo mã hoặc người quyên góp",
  });
  const donorIdInput = el("input", {
    type: "number",
    min: "1",
    className: "input input-sm",
    placeholder: "ID người cho",
    "aria-label": "Lọc theo mã người quyên góp",
  });
  const itemSelect = el(
    "select",
    { className: "select", "aria-label": "Lọc theo loại vật phẩm" },
    el("option", { value: "" }, "Tất cả vật phẩm"),
    Object.entries(BASE_LABELS_VI.item).map(([code, name]) => el("option", { value: code }, name)),
  );
  const statusSelect = el(
    "select",
    { className: "select", "aria-label": "Lọc theo trạng thái phiếu" },
    el("option", { value: "" }, "Tất cả trạng thái"),
    ["DRAFT", "PENDING_AI", "PENDING_REVIEW", "NEEDS_REVIEW", "APPROVED", "REJECTED", "CANCELLED"].map((st) =>
      el("option", { value: st }, getStatusLabel("donor_form", st)),
    ),
  );
  const fromInput = el("input", { type: "date", className: "input input-sm", "aria-label": "Từ ngày" });
  const toInput = el("input", { type: "date", className: "input input-sm", "aria-label": "Đến ngày" });

  const searchBtn = el("button", { type: "submit", className: "btn btn-primary btn-sm" }, "Tìm kiếm phiếu");
  const resetBtn = el("button", { type: "button", className: "btn btn-secondary btn-sm" }, "Xóa bộ lọc");
  const resultHost = el("div", { className: "stack" });

  async function runSearch() {
    clear(resultHost);
    const query = { limit: PAGE_SIZE, offset };
    if (qInput.value.trim()) query.q = qInput.value.trim();
    if (donorIdInput.value.trim()) query.donor_id = donorIdInput.value.trim();
    if (itemSelect.value) query.item_type_id = itemSelect.value;
    if (statusSelect.value) query.status = statusSelect.value;
    if (fromInput.value) query.from_utc = `${fromInput.value}T00:00:00Z`;
    if (toInput.value) query.to_utc = `${toInput.value}T23:59:59Z`;

    if ((query.from_utc && !query.to_utc) || (!query.from_utc && query.to_utc)) {
      resultHost.appendChild(createAlert("warning", null, "Cần chọn cả Từ ngày và Đến ngày khi lọc theo khoảng thời gian."));
      return;
    }

    resultHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tìm phiếu quyên góp..."));
    try {
      const page = await api.searchAdminDonations(query, { signal });
      clear(resultHost);
      const items = Array.isArray(page?.items) ? page.items : [];
      const total = Number(page?.total ?? items.length);

      if (items.length === 0) {
        resultHost.appendChild(
          createEmptyState({
            title: "Không tìm thấy phiếu quyên góp nào khớp bộ lọc",
            description: "Thử thay đổi từ khóa, mã người quyên góp hoặc khoảng thời gian.",
          }),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        items.map((row) =>
          el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${row.donation_id}`), el("div", { className: "small muted" }, `Phiên bản ${row.revision}`)),
            el("td", {}, row.donor_display_name, el("div", { className: "small muted" }, `Mã người cho #${row.donor_id}`)),
            el("td", {}, renderStatusBadge("donor_form", row.status)),
            el("td", { className: "small" }, (row.item_type_ids || []).map((id) => tItem(id)).join(", ") || "—"),
            el("td", { className: "small muted" }, formatDateTimeVN(row.created_at)),
            el(
              "td",
              {},
              el(
                "button",
                {
                  type: "button",
                  className: "btn btn-secondary btn-sm",
                  onClick: () => {
                    if (typeof onSelectFormId === "function") onSelectFormId(row.donation_id);
                  },
                },
                "Mở kiểm đếm",
              ),
            ),
          ),
        ),
      );

      resultHost.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("caption", {}, `Kết quả tìm kiếm (${formatNumberVN(total)} phiếu)`),
            el("thead", {}, el("tr", {}, el("th", {}, "Phiếu"), el("th", {}, "Người quyên góp"), el("th", {}, "Trạng thái"), el("th", {}, "Vật phẩm"), el("th", {}, "Tạo lúc"), el("th", {}, "Thao tác"))),
            tbody,
          ),
        ),
      );

      resultHost.appendChild(
        el(
          "div",
          { className: "inline-between" },
          el("span", { className: "small muted" }, `Hiển thị ${offset + 1}–${offset + items.length} / ${formatNumberVN(total)}`),
          el(
            "div",
            { className: "inline-row" },
            el("button", { type: "button", className: "btn btn-secondary btn-sm", disabled: offset === 0, onClick: () => { offset = Math.max(0, offset - PAGE_SIZE); runSearch(); } }, "← Trang trước"),
            el("button", { type: "button", className: "btn btn-secondary btn-sm", disabled: offset + items.length >= total, onClick: () => { offset += PAGE_SIZE; runSearch(); } }, "Trang sau →"),
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(resultHost);
      resultHost.appendChild(renderPhase2ErrorCard(err, { featureName: "tìm kiếm phiếu quyên góp", onRetry: runSearch }));
    }
  }

  const formEl = el(
    "form",
    {
      className: "stack",
      onSubmit: (e) => {
        e.preventDefault();
        offset = 0;
        runSearch();
      },
    },
    el(
      "div",
      { className: "search-filter-grid" },
      el("div", { className: "field" }, el("label", { className: "field-label small" }, "Từ khóa / Mã phiếu"), qInput),
      el("div", { className: "field" }, el("label", { className: "field-label small" }, "ID người quyên góp"), donorIdInput),
      el("div", { className: "field" }, el("label", { className: "field-label small" }, "Loại vật phẩm"), itemSelect),
      el("div", { className: "field" }, el("label", { className: "field-label small" }, "Trạng thái"), statusSelect),
      el("div", { className: "field" }, el("label", { className: "field-label small" }, "Từ ngày"), fromInput),
      el("div", { className: "field" }, el("label", { className: "field-label small" }, "Đến ngày"), toInput),
    ),
    el("div", { className: "inline-row" }, searchBtn, resetBtn),
  );

  resetBtn.addEventListener("click", () => {
    qInput.value = "";
    donorIdInput.value = "";
    itemSelect.value = "";
    statusSelect.value = "";
    fromInput.value = "";
    toInput.value = "";
    offset = 0;
    clear(resultHost);
  });

  return el(
    "section",
    { className: "card stack" },
    el("h2", { style: "margin:0" }, "Tìm kiếm & lọc phiếu quyên góp"),
    el("p", { className: "small muted", style: "margin:0" }, "Tra cứu nhanh phiếu cũ theo mã số, tên hiển thị, loại vật phẩm, trạng thái hoặc thời gian tạo."),
    formEl,
    resultHost,
  );
}

/* ==================== G3-03: ADMIN INTAKE COUNT PANEL BEFORE APPROVAL ==================== */
function createAdminIntakeCountPanel({
  form,
  isReviewable,
  signal,
  onIntakeLoading = null,
  onIntakeLoaded = null,
  onIntakeError = null,
}) {
  const host = el("div", { className: "sub-card stack" });
  const feedbackBox = el("div", { className: "stack" });
  let intakeSeq = 0;

  async function loadIntake() {
    const seq = ++intakeSeq;
    if (typeof onIntakeLoading === "function") onIntakeLoading();
    clear(host);
    host.appendChild(el("strong", {}, "Kiểm đếm thực tế theo từng dòng trước khi duyệt"));
    host.appendChild(el("p", { className: "small muted", role: "status", style: "margin:0" }, "Đang tải dữ liệu kiểm đếm..."));
    try {
      const intake = await api.getAdminDonationIntake(form.id, { signal });
      if (seq !== intakeSeq) return;
      if (typeof onIntakeLoaded === "function") onIntakeLoaded(intake);
      clear(host);
      host.appendChild(
        el(
          "div",
          { className: "inline-between" },
          el("strong", {}, `Kiểm đếm thực tế (Phiếu #${intake.donation_id} · Phiên bản ${intake.revision})`),
          el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: loadIntake }, "Tải lại kiểm đếm"),
        ),
      );
      host.appendChild(feedbackBox);

      const lineById = new Map((form.lines || []).map((l) => [l.id, l]));
      const intakeLines = Array.isArray(intake?.lines) ? intake.lines : [];
      if (intakeLines.length === 0) {
        host.appendChild(el("p", { className: "small muted", style: "margin:0" }, "Không có dòng vật phẩm nào trong phiếu."));
        return;
      }

      const tbody = el(
        "tbody",
        {},
        intakeLines.map((il) => {
          const srcLine = lineById.get(il.donation_line_id);
          const itemLabel = srcLine
            ? tItemWithSubtype(srcLine.item_type_id, srcLine.subtype)
            : il.count
              ? tItemWithSubtype(il.count.item_type_id, il.count.subtype)
              : `Dòng #${il.donation_line_id}`;
          const countedVal = il.count ? il.count.counted_quantity : null;

          const countActionCell = el("td", {});
          if (il.count) {
            countActionCell.appendChild(
              el(
                "div",
                { className: "small" },
                el("div", {}, el("span", { className: "badge badge-success" }, `Đã ghi nhận: ${formatOwnerIntakeCount(countedVal)}`)),
                el("div", { className: "muted meta-lines", style: "margin-top:4px;" }, el("span", {}, `Tiếp nhận: ${formatDateTimeVN(il.count.received_at)}`), el("span", {}, `Ghi sổ: ${formatDateTimeVN(il.count.recorded_at)}`)),
                il.count.note ? el("div", { className: "muted" }, `Ghi chú nội bộ: ${il.count.note}`) : null,
                el("div", { className: "muted" }, "Bản ghi kiểm đếm bất biến (nếu đếm nhầm trước duyệt, chọn Yêu cầu bổ sung để tạo phiên bản mới)."),
              ),
            );
          } else if (isReviewable) {
            const qtyInput = el("input", {
              type: "number",
              className: "input input-sm",
              min: "0",
              max: String(il.declared_quantity),
              value: String(il.declared_quantity),
              style: "width: 96px;",
              "aria-label": `Số lượng thực kiểm dòng ${il.donation_line_id}`,
            });
            const receivedInput = el("input", {
              type: "datetime-local",
              className: "input input-sm",
              value: nowLocalDateTimeInputValue(),
              style: "width: 190px;",
              "aria-label": `Thời điểm tiếp nhận dòng ${il.donation_line_id}`,
            });
            const noteInput = el("input", {
              type: "text",
              className: "input input-sm",
              maxlength: "500",
              placeholder: "Ghi chú kiểm đếm nội bộ...",
              style: "flex: 1 1 180px;",
              "aria-label": `Ghi chú kiểm đếm dòng ${il.donation_line_id}`,
            });
            let stableKey = generateOperationKey(`count-${form.id}-${il.donation_line_id}-r${intake.revision}`);
            let lastSignature = "";

            const submitCountBtn = el("button", { type: "button", className: "btn btn-primary btn-sm" }, "Ghi nhận kiểm đếm");
            submitCountBtn.addEventListener("click", async () => {
              clear(feedbackBox);
              let counted;
              try {
                counted = parseStrictInt(qtyInput.value, {
                  min: 0,
                  max: il.declared_quantity,
                  fieldName: "Số lượng thực kiểm",
                });
              } catch (valErr) {
                feedbackBox.appendChild(createAlert("danger", "Số lượng kiểm đếm chưa hợp lệ", valErr.message));
                return;
              }
              const receivedAtUtc = toUtcIsoZ(receivedInput.value);
              if (!receivedAtUtc) {
                feedbackBox.appendChild(createAlert("danger", "Thời điểm tiếp nhận chưa hợp lệ", "Vui lòng chọn thời điểm tiếp nhận hợp lệ."));
                return;
              }
              if (new Date(receivedAtUtc).getTime() > Date.now() + 60000) {
                feedbackBox.appendChild(createAlert("danger", "Thời điểm tiếp nhận nằm ở tương lai", "Thời điểm tiếp nhận không được vượt quá hiện tại."));
                return;
              }
              const note = noteInput.value.trim();
              const sig = `${counted}|${receivedAtUtc}|${note}`;
              if (sig !== lastSignature) {
                stableKey = generateOperationKey(`count-${form.id}-${il.donation_line_id}-r${intake.revision}`);
                lastSignature = sig;
              }

              submitCountBtn.disabled = true;
              submitCountBtn.textContent = "Đang ghi nhận...";
              try {
                await api.recordIntakeCount(
                  form.id,
                  il.donation_line_id,
                  {
                    event_key: stableKey,
                    revision: intake.revision,
                    counted_quantity: counted,
                    received_at: receivedAtUtc,
                    note,
                  },
                  { signal },
                );
                clear(feedbackBox);
                feedbackBox.appendChild(createAlert("success", null, `Đã ghi nhận kiểm đếm dòng #${il.donation_line_id}: ${formatOwnerIntakeCount(counted)}.`));
                await loadIntake();
              } catch (err) {
                if (err instanceof ApiError && err.code === "ABORTED") return;
                const st = Number(err?.status ?? 0);
                if (st === 409) {
                  feedbackBox.appendChild(
                    createAlert("warning", "Xung đột kiểm đếm hoặc lệch phiên bản", formatApiErrorVi(err)),
                  );
                } else if (st === 422) {
                  feedbackBox.appendChild(
                    createAlert("danger", "Dữ liệu kiểm đếm không hợp lệ", formatApiErrorVi(err)),
                  );
                } else {
                  feedbackBox.appendChild(renderPhase2ErrorCard(err, { featureName: "ghi nhận kiểm đếm" }));
                }
              } finally {
                submitCountBtn.disabled = false;
                submitCountBtn.textContent = "Ghi nhận kiểm đếm";
              }
            });

            countActionCell.appendChild(
              el(
                "div",
                { className: "intake-inline-form" },
                el("div", { className: "field" }, el("label", { className: "small" }, `Thực kiểm (0..${il.declared_quantity})`), qtyInput),
                el("div", { className: "field" }, el("label", { className: "small" }, "Thời điểm tiếp nhận"), receivedInput),
                el("div", { className: "field", style: "flex:1 1 180px;" }, el("label", { className: "small" }, "Ghi chú nội bộ"), noteInput),
                submitCountBtn,
              ),
            );
          } else {
            countActionCell.appendChild(el("span", { className: "small muted" }, "Chỉ ghi nhận kiểm đếm khi phiếu ở trạng thái Chờ xét duyệt."));
          }

          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, itemLabel), el("div", { className: "small muted" }, `Dòng #${il.donation_line_id}`)),
            el("td", { className: "tabular-nums" }, formatNumberVN(il.declared_quantity)),
            el(
              "td",
              { className: "tabular-nums" },
              countedVal === null
                ? el("span", { className: "badge" }, "Chưa kiểm đếm")
                : el("strong", {}, formatOwnerIntakeCount(countedVal)),
            ),
            el("td", { className: "tabular-nums" }, formatNumberVN(il.approved_quantity)),
            countActionCell,
          );
        }),
      );

      host.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("thead", {}, el("tr", {}, el("th", {}, "Vật phẩm"), el("th", {}, "Khai báo"), el("th", {}, "Đã kiểm đếm"), el("th", {}, "Đã duyệt"), el("th", {}, "Nhập / Trạng thái kiểm đếm"))),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (seq !== intakeSeq || (err instanceof ApiError && err.code === "ABORTED")) return;
      if (typeof onIntakeError === "function") onIntakeError(err);
      clear(host);
      host.appendChild(el("strong", {}, "Kiểm đếm thực tế theo từng dòng"));
      host.appendChild(renderPhase2ErrorCard(err, { featureName: "kiểm đếm đầu vào", onRetry: loadIntake }));
    }
  }

  loadIntake();
  return host;
}

/* ==================== 2. ADMIN DONOR REVIEWS (G6 + G3 · P1-05 Fail-Closed Count Gate) ==================== */
function detectRuntimeMode(healthRes) {
  if (!healthRes || typeof healthRes !== "object") return "unknown";
  const ver = Number(healthRes.schema_version);
  if (ver >= 4 || healthRes.stage === "phase2-candidate") return "v4";
  if (ver === 3) return "v3";
  return "unknown";
}

function validateIntakeSnapshotForForm(form, intake) {
  if (!intake || typeof intake !== "object") {
    return { ok: false, reason: "Không đọc được dữ liệu kiểm đếm từ máy chủ.", countedByLine: new Map(), missingCount: 0 };
  }
  if (Number(intake.donation_id) !== Number(form.id) || Number(intake.revision) !== Number(form.revision)) {
    return {
      ok: false,
      reason: `Phiên bản kiểm đếm (${intake.revision ?? "?"}) không khớp phiên bản phiếu hiện tại (${form.revision}). Vui lòng tải lại.`,
      countedByLine: new Map(),
      missingCount: 0,
    };
  }
  const formLines = Array.isArray(form.lines) ? form.lines : [];
  const intakeLines = Array.isArray(intake.lines) ? intake.lines : [];
  if (formLines.length === 0 || intakeLines.length === 0) {
    return { ok: false, reason: "Dữ liệu kiểm đếm của phiếu đang rỗng.", countedByLine: new Map(), missingCount: formLines.length };
  }

  const expectedById = new Map(formLines.map((l) => [Number(l.id), l]));
  const seenIds = new Set();
  const countedByLine = new Map();
  let missingCount = 0;

  for (const il of intakeLines) {
    const lid = Number(il?.donation_line_id);
    if (!expectedById.has(lid)) {
      return { ok: false, reason: `Dữ liệu kiểm đếm chứa dòng không khớp (#${il?.donation_line_id}).`, countedByLine: new Map(), missingCount: 0 };
    }
    if (seenIds.has(lid)) {
      return { ok: false, reason: `Dữ liệu kiểm đếm bị trùng dòng #${lid}.`, countedByLine: new Map(), missingCount: 0 };
    }
    seenIds.add(lid);

    if (il.count === null || il.count === undefined) {
      missingCount += 1;
      continue;
    }
    if (typeof il.count !== "object") {
      return { ok: false, reason: `Bản ghi kiểm đếm dòng #${lid} không hợp lệ.`, countedByLine: new Map(), missingCount: 0 };
    }
    const cQty = il.count.counted_quantity;
    const srcLine = expectedById.get(lid);
    if (typeof cQty !== "number" || !Number.isInteger(cQty) || cQty < 0 || cQty > Number(srcLine.quantity)) {
      return { ok: false, reason: `Số lượng kiểm đếm dòng #${lid} nằm ngoài giới hạn 0..${srcLine.quantity}.`, countedByLine: new Map(), missingCount: 0 };
    }
    countedByLine.set(lid, cQty);
  }

  if (seenIds.size !== expectedById.size) {
    return {
      ok: false,
      reason: `Thiếu bản ghi kiểm đếm cho ${expectedById.size - seenIds.size} dòng vật phẩm của phiếu hiện tại.`,
      countedByLine,
      missingCount: expectedById.size - seenIds.size + missingCount,
    };
  }

  if (missingCount > 0) {
    return {
      ok: false,
      reason: `Chưa thể phê duyệt: Còn ${missingCount} dòng vật phẩm chưa được lưu kiểm đếm thực tế. Vui lòng hoàn tất kiểm đếm ở bảng trên trước khi bấm Duyệt.`,
      countedByLine,
      missingCount,
    };
  }

  return { ok: true, reason: "", countedByLine, missingCount: 0 };
}

function renderAdminDonationsReview({ signal }) {
  const bannerBox = el("div", { className: "stack" });
  const listHost = el("div", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải danh sách phiếu chờ duyệt..."));
  const activeBlobUrls = [];

  if (signal) {
    signal.addEventListener("abort", () => {
      while (activeBlobUrls.length) URL.revokeObjectURL(activeBlobUrls.pop());
    }, { once: true });
  }

  async function loadReviews() {
    while (activeBlobUrls.length) URL.revokeObjectURL(activeBlobUrls.pop());
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải danh sách phiếu chờ duyệt..."));

    try {
      const [forms, healthRes] = await Promise.all([
        api.listAdminDonationReviews({ signal }),
        api.health({ signal }).catch(() => null),
      ]);
      const runtimeMode = detectRuntimeMode(healthRes);
      const isV3Legacy = runtimeMode === "v3";
      const isUnknownRuntime = runtimeMode === "unknown";

      clear(listHost);
      const list = Array.isArray(forms) ? forms : [];
      if (list.length === 0) {
        listHost.appendChild(
          createEmptyState({
            title: "Không có phiếu quyên góp nào đang chờ duyệt",
            description: "Mọi phiếu quyên góp gửi lên đều đã được xử lý xong.",
          }),
        );
        return;
      }

      for (const form of list) {
        const isReviewable = form.status === "PENDING_REVIEW";
        const assessmentBox = el("div", { className: "sub-card small" }, "Đang tải đánh giá tự động cho phiên bản hiện tại...");
        let aiStatus = "UNAVAILABLE";

        api
          .getReviewAssessment("donations", form.id, { signal })
          .then((res) => {
            if (res?.revision !== form.revision) {
              assessmentBox.textContent = "Phiên bản phiếu đã thay đổi. Vui lòng tải lại danh sách.";
              return;
            }
            const a = res?.assessment;
            aiStatus = a?.status || "UNAVAILABLE";
            if (!a) {
              assessmentBox.textContent = "Chưa có đánh giá tự động cho phiên bản hiện tại.";
              return;
            }
            clear(assessmentBox);
            renderAssessmentText(assessmentBox, a);
          })
          .catch((err) => {
            if (err instanceof ApiError && err.code === "ABORTED") return;
            assessmentBox.textContent = `Không tải được đánh giá tự động: ${formatApiErrorVi(err)}`;
          });

        const countGateState = {
          status: isV3Legacy ? "v3_bypass" : isUnknownRuntime ? "unknown" : "loading",
          reason: isUnknownRuntime
            ? "Chưa xác định được phiên bản máy chủ (V3/V4); tạm khóa nút Phê duyệt để đảm bảo an toàn kiểm đếm."
            : "Đang tải dữ liệu kiểm đếm thực tế trước khi mở khóa Phê duyệt...",
          countedByLine: new Map(),
        };

        const lineLotGroups = new Map();
        const lineRows = (form.lines || []).map((line) => {
          const lotsContainer = el("div", { className: "stack" });
          const limitHint = el("div", { className: "small muted" }, "");
          const rowsList = [];
          const groupState = {
            line,
            rowsList,
            limitHint,
            maxAllowed: line.quantity,
            countedKnown: false,
            slicesEdited: false,
            addBtn: null,
          };
          lineLotGroups.set(line.id, groupState);

          function addLotSlice(defaultQty, { fromUser = false } = {}) {
            if (fromUser) groupState.slicesEdited = true;
            const qtyInput = el("input", {
              type: "number",
              className: "input input-sm",
              min: "0",
              max: String(groupState.maxAllowed),
              value: String(defaultQty),
              style: "width: 100px;",
              "aria-label": `Số lượng lô vật phẩm số ${line.line_order}`,
              disabled: !isReviewable || line.condition === "UNUSABLE" || (groupState.countedKnown && groupState.maxAllowed === 0),
            });
            const entry = { qtyInput, userEdited: false };
            qtyInput.addEventListener("input", () => {
              entry.userEdited = true;
            });
            qtyInput.addEventListener("change", () => {
              entry.userEdited = true;
            });

            const row = el(
              "div",
              { className: "inline-row" },
              qtyInput,
              el("span", { className: "small muted" }, `${tCondition(line.condition)} (giữ nguyên tình trạng gốc)`),
            );
            if (isReviewable && rowsList.length > 0) {
              const delBtn = el(
                "button",
                {
                  type: "button",
                  className: "btn btn-secondary btn-sm",
                  onClick: () => {
                    groupState.slicesEdited = true;
                    const idx = rowsList.indexOf(entry);
                    if (idx >= 0) rowsList.splice(idx, 1);
                    row.remove();
                  },
                },
                "Xóa lô",
              );
              row.appendChild(delBtn);
            }
            rowsList.push(entry);
            lotsContainer.appendChild(row);
          }

          addLotSlice(line.condition === "UNUSABLE" ? 0 : line.quantity);
          if (isReviewable && line.condition !== "UNUSABLE") {
            const addBtn = el(
              "button",
              {
                type: "button",
                className: "btn btn-secondary btn-sm",
                onClick: () => addLotSlice(0, { fromUser: true }),
              },
              "+ Tách thêm lô",
            );
            groupState.addBtn = addBtn;
            lotsContainer.appendChild(addBtn);
          }
          lotsContainer.appendChild(limitHint);

          const imgCell = el("td", {}, el("div", { className: "small muted meta-lines" }, el("span", {}, `${(line.image_ids || []).length} ảnh`), el("span", {}, `Phiên bản ${form.revision}`)));
          for (const imgId of line.image_ids || []) {
            const previewSlot = el("div", { style: "margin-top: 6px;" });
            const viewBtn = el(
              "button",
              {
                type: "button",
                className: "btn btn-secondary btn-sm",
                onClick: async () => {
                  viewBtn.disabled = true;
                  previewSlot.textContent = "Đang tải ảnh...";
                  try {
                    const blob = await api.getDonationImageBlob(form.id, line.id, imgId, { signal });
                    const url = URL.createObjectURL(blob);
                    activeBlobUrls.push(url);
                    clear(previewSlot);
                    const imgEl = el("img", { src: url, alt: `Ảnh minh chứng #${imgId}`, style: "max-width: 160px; max-height: 140px; border-radius: 8px;" });
                    imgEl.addEventListener("load", () => URL.revokeObjectURL(url), { once: true });
                    imgEl.addEventListener("error", () => URL.revokeObjectURL(url), { once: true });
                    previewSlot.appendChild(imgEl);
                  } catch (err) {
                    previewSlot.textContent = `Không tải được ảnh #${imgId}: ${formatApiErrorVi(err)}`;
                  } finally {
                    viewBtn.disabled = false;
                  }
                },
              },
              `Xem ảnh #${imgId}`,
            );
            imgCell.appendChild(viewBtn);
            imgCell.appendChild(previewSlot);
          }

          const attrsText = formatAttributesVi(line.attributes, { emptyText: "Không có" });
          return el(
            "tr",
            {},
            el("td", {}, `Mục ${line.line_order}`),
            el("td", {}, el("strong", {}, tItemWithSubtype(line.item_type_id, line.subtype))),
            el("td", { className: "small" }, el("div", { className: "meta-lines" }, el("span", {}, attrsText), line.expiry_date ? el("span", {}, `Hạn dùng: ${line.expiry_date}`) : null)),
            el("td", {}, el("div", { className: "meta-lines" }, el("strong", { className: "tabular-nums" }, formatNumberVN(line.quantity)), el("span", { className: "small muted" }, tCondition(line.condition)))),
            el("td", {}, lotsContainer),
            imgCell,
          );
        });

        const reasonInput = el("input", {
          type: "text",
          className: "input",
          placeholder: "Nhập lý do xét duyệt / ghi chú kiểm định (bắt buộc nếu từ chối hoặc yêu cầu bổ sung)...",
          style: "flex: 1 1 320px;",
        });

        const approveBtn = el(
          "button",
          {
            type: "button",
            className: "btn btn-primary",
            disabled: !isV3Legacy,
            onClick: () => handleDecision("APPROVED"),
          },
          "Duyệt & Tạo lô kho",
        );
        const countGateHint = el("div", { className: "small", role: "status" });

        function syncApproveGateUI() {
          if (!isReviewable) return;
          clear(countGateHint);
          if (countGateState.status === "v3_bypass") {
            approveBtn.disabled = false;
            return;
          }
          if (countGateState.status === "ready") {
            approveBtn.disabled = false;
            countGateHint.appendChild(
              el("p", { className: "small", style: "margin:0; color: var(--success); font-weight: 700;" }, "Đã kiểm đếm đủ tất cả các dòng — giới hạn phân lô đã khóa theo số lượng thực kiểm."),
            );
            return;
          }
          approveBtn.disabled = true;
          const tone = countGateState.status === "error" ? "danger" : countGateState.status === "loading" ? "info" : "warning";
          countGateHint.appendChild(createAlert(tone, null, countGateState.reason));
        }

        function applyCountLimitsToSlices(countedByLine) {
          let totalUsableCounted = 0;
          for (const [lid, grp] of lineLotGroups.entries()) {
            const counted = countedByLine.get(Number(lid));
            if (counted === undefined) continue;
            grp.countedKnown = true;
            grp.maxAllowed = counted;
            const isUnusable = grp.line.condition === "UNUSABLE";
            if (!isUnusable) totalUsableCounted += counted;

            let anyUserEdited = grp.slicesEdited || grp.rowsList.some((r) => r.userEdited);
            let currentSum = 0;
            for (const entry of grp.rowsList) {
              entry.qtyInput.max = String(counted);
              entry.qtyInput.disabled = !isReviewable || isUnusable || counted === 0;
              const parsed = Number(entry.qtyInput.value);
              if (Number.isFinite(parsed)) currentSum += parsed;
            }
            if (grp.addBtn) {
              grp.addBtn.disabled = !isReviewable || isUnusable || counted === 0;
            }

            if (!anyUserEdited && grp.rowsList.length === 1) {
              grp.rowsList[0].qtyInput.value = String(isUnusable ? 0 : counted);
            }

            if (counted === 0) {
              grp.limitHint.textContent = "Đã kiểm đếm = 0 (không thể tạo lô dương cho dòng này).";
              grp.limitHint.className = "small";
              grp.limitHint.style.color = "var(--warning)";
              if (!anyUserEdited && grp.rowsList.length === 1) {
                grp.rowsList[0].qtyInput.value = "0";
              }
            } else if (anyUserEdited && currentSum > counted) {
              grp.limitHint.textContent = `Số lượng bạn vừa nhập (${currentSum}) đang vượt số lượng thực kiểm (${counted}). Hãy điều chỉnh lại.`;
              grp.limitHint.className = "small field-error";
            } else {
              grp.limitHint.textContent = `Tối đa theo thực kiểm: ${formatNumberVN(counted)} (khai báo: ${formatNumberVN(grp.line.quantity)}).`;
              grp.limitHint.className = "small muted";
            }
          }
          return totalUsableCounted;
        }

        async function handleDecision(decision) {
          clear(bannerBox);
          const trimmed = reasonInput.value.trim();
          if ((decision === "NEEDS_REVIEW" || decision === "REJECTED") && !trimmed) {
            bannerBox.appendChild(createAlert("danger", null, "Vui lòng nhập lý do trước khi từ chối hoặc yêu cầu bổ sung."));
            reasonInput.focus();
            return;
          }
          if (decision === "APPROVED") {
            if (!isV3Legacy && countGateState.status !== "ready") {
              bannerBox.appendChild(createAlert("danger", "Chưa đủ điều kiện phê duyệt", countGateState.reason));
              return;
            }
            if (aiStatus === "UNAVAILABLE" && !trimmed) {
              bannerBox.appendChild(createAlert("danger", "Thiếu lý do kiểm định thủ công", "Đánh giá tự động hiện chưa khả dụng: Quản trị viên bắt buộc nhập lý do kiểm định thủ công trước khi phê duyệt."));
              reasonInput.focus();
              return;
            }
          }

          const lots = [];
          if (decision === "APPROVED") {
            for (const { line, rowsList, maxAllowed, countedKnown } of lineLotGroups.values()) {
              const cap = !isV3Legacy && countedKnown ? maxAllowed : line.quantity;
              const capLabel = !isV3Legacy && countedKnown ? "số lượng thực kiểm" : "số lượng khai báo";
              let sum = 0;
              for (const { qtyInput } of rowsList) {
                let q = 0;
                if (qtyInput.value.trim() !== "") {
                  try {
                    q = parseStrictInt(qtyInput.value, { min: 0, max: cap, fieldName: `Số lượng lô mục ${line.line_order}` });
                  } catch (valErr) {
                    bannerBox.appendChild(createAlert("danger", null, valErr.message));
                    return;
                  }
                }
                if (q > 0) {
                  sum += q;
                  lots.push({
                    donation_line_id: line.id,
                    item_type_id: line.item_type_id,
                    subtype: line.subtype,
                    attributes: line.attributes,
                    quantity: q,
                    condition: line.condition,
                    expiry_date: line.expiry_date,
                  });
                }
              }
              if (sum > cap) {
                bannerBox.appendChild(
                  createAlert("danger", null, `Mục ${line.line_order}: tổng số lượng các lô (${sum}) vượt quá ${capLabel} (${cap}).`),
                );
                return;
              }
            }
            if (lots.length === 0) {
              bannerBox.appendChild(createAlert("danger", null, "Cần ít nhất một lô có số lượng lớn hơn 0 để phê duyệt nhập kho."));
              return;
            }
          }

          const actionVi = decisionLabelVi(decision);
          createModal({
            title: `Xác nhận ${actionVi.toLowerCase()} phiếu quyên góp #${form.id}?`,
            confirmLabel: `Xác nhận ${actionVi.toLowerCase()}`,
            confirmClass: decision === "REJECTED" ? "btn-danger" : "btn-primary",
            confirmUnsaved: false,
            signal,
            bodyNode: el(
              "p",
              { style: "margin:0" },
              decision === "APPROVED"
                ? `Hệ thống sẽ phê duyệt phiếu #${form.id} (phiên bản ${form.revision}) và tạo ${lots.length} lô nguồn cung sẵn sàng phân bổ.`
                : `Hệ thống sẽ chuyển phiếu #${form.id} sang trạng thái "${getStatusLabel("donor_form", decision)}" và không tạo lô nguồn cung.`,
            ),
            onConfirm: async ({ close, setError }) => {
              try {
                await api.reviewDonation(
                  form.id,
                  {
                    decision,
                    revision: form.revision,
                    reason: reasonInput.value,
                    lots,
                  },
                  { signal },
                );
              } catch (err) {
                setError(formatApiErrorVi(err, "Chưa thể cập nhật phiếu quyên góp."));
                return;
              }
              close();
              clear(bannerBox);
              bannerBox.appendChild(createAlert("success", null, `Đã cập nhật phiếu quyên góp #${form.id} → ${getStatusLabel("donor_form", decision)}.`));
              await loadReviews();
            },
          });
        }

        const actionBar = isReviewable
          ? el(
              "div",
              { className: "stack" },
              countGateHint,
              el(
                "div",
                { className: "inline-row" },
                reasonInput,
                approveBtn,
                el("button", { type: "button", className: "btn btn-secondary", onClick: () => handleDecision("NEEDS_REVIEW") }, "Yêu cầu bổ sung"),
                el("button", { type: "button", className: "btn btn-danger", onClick: () => handleDecision("REJECTED") }, "Từ chối"),
              ),
            )
          : el("p", { className: "small muted", style: "margin:0" }, `Phiếu hiện ở trạng thái ${getStatusLabel("donor_form", form.status)} — chờ người quyên góp chỉnh sửa và gửi lại phiên bản mới.`);

        syncApproveGateUI();

        const intakePanel = !isV3Legacy
          ? createAdminIntakeCountPanel({
              form,
              isReviewable,
              signal,
              onIntakeLoading: () => {
                if (!isReviewable || isUnknownRuntime) return;
                countGateState.status = "loading";
                countGateState.reason = "Đang tải lại dữ liệu kiểm đếm thực tế — tạm khóa Phê duyệt...";
                syncApproveGateUI();
              },
              onIntakeLoaded: (intake) => {
                if (!isReviewable || isUnknownRuntime) return;
                const check = validateIntakeSnapshotForForm(form, intake);
                countGateState.countedByLine = check.countedByLine;
                const totalUsableCounted = applyCountLimitsToSlices(check.countedByLine);
                if (!check.ok) {
                  countGateState.status = "incomplete";
                  countGateState.reason = check.reason;
                } else if (totalUsableCounted <= 0) {
                  countGateState.status = "zero_counted";
                  countGateState.reason = "Tất cả các dòng đều có số lượng thực kiểm bằng 0 (hoặc không sử dụng được) nên không thể tạo lô nhập kho; vui lòng chọn Yêu cầu bổ sung hoặc Từ chối.";
                } else {
                  countGateState.status = "ready";
                  countGateState.reason = "";
                }
                syncApproveGateUI();
              },
              onIntakeError: (err) => {
                if (!isReviewable || isUnknownRuntime) return;
                countGateState.status = "error";
                countGateState.reason = `Chưa tải được dữ liệu kiểm đếm (${formatApiErrorVi(err, "lỗi kết nối")}). Tạm khóa Phê duyệt ở runtime V4 — hãy tải lại kiểm đếm.`;
                syncApproveGateUI();
              },
            })
          : null;

        listHost.appendChild(
          el(
            "section",
            { id: `admin-donation-card-${form.id}`, className: "card stack" },
            el("div", { className: "inline-between" }, el("div", { className: "stacked-title-group" }, el("h2", { style: "margin:0" }, `Phiếu quyên góp #${form.id}`), el("span", { className: "badge" }, `Phiên bản ${form.revision}`)), renderStatusBadge("donor_form", form.status)),
            assessmentBox,
            intakePanel,
            el(
              "div",
              { className: "table-wrap" },
              el(
                "table",
                { className: "data-table" },
                el("thead", {}, el("tr", {}, el("th", {}, "Mục"), el("th", {}, "Vật phẩm"), el("th", {}, "Thuộc tính / Hạn dùng"), el("th", {}, "Khai báo"), el("th", {}, "Phân lô duyệt"), el("th", {}, "Ảnh minh chứng"))),
                el("tbody", {}, lineRows),
              ),
            ),
            actionBar,
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được danh sách duyệt quyên góp", formatApiErrorVi(err)));
    }
  }

  loadReviews();

  const inspectedSlot = el("div", { className: "stack" });
  const searchSection = createAdminDonationSearchSection({
    signal,
    onSelectFormId: async (targetId) => {
      const existingCard = document.getElementById(`admin-donation-card-${targetId}`);
      if (existingCard) {
        existingCard.scrollIntoView({ behavior: "smooth", block: "start" });
        return;
      }
      clear(inspectedSlot);
      inspectedSlot.appendChild(el("p", { className: "muted", role: "status" }, `Đang mở phiếu #${targetId}...`));
      try {
        const fetched = await api.getAdminDonationReview(targetId, { signal });
        clear(inspectedSlot);
        inspectedSlot.appendChild(
          el(
            "section",
            { className: "card stack" },
            el(
              "div",
              { className: "inline-between" },
              el("div", { className: "stacked-title-group" }, el("h2", { style: "margin:0" }, `Phiếu #${fetched.id}`), el("span", { className: "badge" }, `Phiên bản ${fetched.revision}`)),
              el("div", { className: "inline-row" }, renderStatusBadge("donor_form", fetched.status), el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: () => clear(inspectedSlot) }, "× Đóng")),
            ),
            createAdminIntakeCountPanel({ form: fetched, isReviewable: fetched.status === "PENDING_REVIEW", signal }),
          ),
        );
      } catch (err) {
        if (err instanceof ApiError && err.code === "ABORTED") return;
        clear(inspectedSlot);
        inspectedSlot.appendChild(renderPhase2ErrorCard(err, { featureName: `phiếu quyên góp #${targetId}` }));
      }
    },
  });

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Tìm kiếm, Kiểm đếm & Duyệt phiếu quyên góp",
      "Tra cứu phiếu cũ, ghi nhận kiểm đếm thực tế theo dòng trước khi duyệt, kiểm tra ảnh minh chứng và tạo lô kho hợp lệ.",
    ),
    bannerBox,
    searchSection,
    inspectedSlot,
    listHost,
  );
}

/* ==================== 3. ADMIN RECIPIENT EXCEPTION REVIEWS (G6 + G4) ==================== */
function renderAdminRequestsReview({ signal }) {
  const bannerBox = el("div", { className: "stack" });
  const listHost = el("div", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải danh sách yêu cầu ngoại lệ..."));

  async function loadReviews() {
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải danh sách yêu cầu ngoại lệ..."));
    try {
      const forms = await api.listAdminRequestReviews({ signal });
      clear(listHost);
      const list = Array.isArray(forms) ? forms : [];
      if (list.length === 0) {
        listHost.appendChild(
          createEmptyState({
            title: "Không có yêu cầu ngoại lệ nào đang chờ duyệt",
            description: "Các yêu cầu hợp lệ đã được đưa vào hàng chờ phân bổ.",
          }),
        );
        return;
      }

      for (const form of list) {
        const assessmentBox = el("div", { className: "sub-card small" }, "Đang tải đánh giá tự động cho phiên bản hiện tại...");
        let aiStatus = "UNAVAILABLE";
        api
          .getReviewAssessment("requests", form.id, { signal })
          .then((res) => {
            if (res?.revision !== form.revision) {
              assessmentBox.textContent = "Phiên bản phiếu đã thay đổi. Vui lòng tải lại danh sách.";
              return;
            }
            const a = res?.assessment;
            aiStatus = a?.status || "UNAVAILABLE";
            if (!a) {
              assessmentBox.textContent = "Chưa có đánh giá tự động cho phiên bản hiện tại.";
              return;
            }
            clear(assessmentBox);
            renderAssessmentText(assessmentBox, a);
          })
          .catch(() => {
            assessmentBox.textContent = "Không tải được đánh giá tự động.";
          });

        const reasonInput = el("input", {
          type: "text",
          className: "input",
          placeholder: "Lý do duyệt ngoại lệ hoặc từ chối (bắt buộc khi từ chối hoặc chưa có đánh giá tự động)...",
          style: "flex: 1 1 320px;",
        });

        async function submitDecision(decision) {
          clear(bannerBox);
          const trimmed = reasonInput.value.trim();
          if ((decision === "REJECTED" || decision === "NEEDS_REVIEW") && !trimmed) {
            bannerBox.appendChild(createAlert("danger", null, "Vui lòng nhập lý do trước khi từ chối hoặc yêu cầu bổ sung."));
            reasonInput.focus();
            return;
          }
          if (decision === "APPROVED" && aiStatus === "UNAVAILABLE" && !trimmed) {
            bannerBox.appendChild(createAlert("danger", "Thiếu lý do kiểm định thủ công", "Đánh giá tự động hiện chưa khả dụng: Quản trị viên bắt buộc nhập lý do trước khi duyệt ngoại lệ."));
            reasonInput.focus();
            return;
          }
          const actionVi = decisionLabelVi(decision);
          createModal({
            title: `Xác nhận ${actionVi.toLowerCase()} yêu cầu #${form.id}?`,
            confirmLabel: `Xác nhận ${actionVi.toLowerCase()}`,
            confirmClass: decision === "REJECTED" ? "btn-danger" : "btn-primary",
            confirmUnsaved: false,
            signal,
            bodyNode: el(
              "p",
              { style: "margin:0" },
              decision === "APPROVED"
                ? "Hệ thống sẽ kiểm tra lại toàn bộ điều kiện hợp lệ và điểm yêu cầu vật phẩm trước khi đưa phiếu vào hàng chờ phân bổ."
                : "Hệ thống sẽ từ chối phiếu và hoàn lại điểm yêu cầu vật phẩm đang tạm giữ cho người nhận.",
            ),
            onConfirm: async ({ close, setError }) => {
              try {
                await api.reviewRequest(
                  form.id,
                  { decision, revision: form.revision, reason: reasonInput.value },
                  { signal },
                );
              } catch (err) {
                setError(formatApiErrorVi(err, "Chưa thể xử lý yêu cầu."));
                return;
              }
              close();
              clear(bannerBox);
              bannerBox.appendChild(createAlert("success", null, `Đã xử lý yêu cầu #${form.id} → ${getStatusLabel("recipient_form", decision)}.`));
              await loadReviews();
            },
          });
        }

        const lineRows = (form.lines || []).map((l) =>
          el(
            "tr",
            {},
            el("td", {}, `Mục ${l.line_order}`),
            el("td", {}, el("strong", {}, tItemWithSubtype(l.item_type_id, l.subtype))),
            el("td", { className: "tabular-nums" }, formatNumberVN(l.quantity)),
            el("td", {}, renderStatusBadge("condition", l.min_condition)),
            el("td", { className: "tabular-nums" }, `${l.token_cost} điểm/đv`),
            el("td", { className: "small" }, formatAttributesVi(l.requirements, { emptyText: "Không yêu cầu thêm" })),
          ),
        );

        listHost.appendChild(
          el(
            "section",
            { className: "card stack" },
            el("div", { className: "inline-between" }, el("div", { className: "stacked-title-group" }, el("h2", { style: "margin:0" }, `Yêu cầu #${form.id}`), el("span", { className: "badge" }, `Phiên bản ${form.revision}`)), renderStatusBadge("recipient_form", form.status)),
            el("p", { style: "margin:0" }, el("strong", {}, "Mục đích sử dụng: "), form.purpose),
            assessmentBox,
            el(
              "div",
              { className: "table-wrap" },
              el(
                "table",
                { className: "data-table" },
                el("thead", {}, el("tr", {}, el("th", {}, "Mục"), el("th", {}, "Vật phẩm"), el("th", {}, "SL"), el("th", {}, "Tình trạng tối thiểu"), el("th", {}, "Mức điểm"), el("th", {}, "Yêu cầu thuộc tính"))),
                el("tbody", {}, lineRows),
              ),
            ),
            el(
              "div",
              { className: "inline-row" },
              reasonInput,
              el("button", { type: "button", className: "btn btn-primary", onClick: () => submitDecision("APPROVED") }, "Duyệt vào hàng chờ"),
              el("button", { type: "button", className: "btn btn-danger", onClick: () => submitDecision("REJECTED") }, "Từ chối & Hoàn điểm"),
            ),
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được danh sách ngoại lệ", formatApiErrorVi(err)));
    }
  }

  loadReviews();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Duyệt yêu cầu ngoại lệ",
      "Xử lý các yêu cầu cần quản trị viên xem xét; máy chủ luôn kiểm tra lại điều kiện hợp lệ và hạn mức điểm trước khi duyệt.",
    ),
    bannerBox,
    listHost,
  );
}

/* ==================== 4. ADMIN INVENTORY MANAGEMENT (G3) ==================== */
function renderAdminInventory({ signal }) {
  const bannerBox = el("div", { className: "stack" });
  const listHost = el("section", { className: "card stack" }, el("p", { className: "muted", role: "status" }, "Đang tải danh sách lô kho..."));

  async function loadLots() {
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải danh sách lô kho..."));
    try {
      const [lots, catOutcome] = await Promise.all([
        api.listInventory({ signal }),
        api.getCatalog("", { signal }).then(
          (data) => ({ ok: true, data }),
          (err) => ({ ok: false, err }),
        ),
      ]);
      const unitByItemId = new Map();
      let catalogError = null;
      if (catOutcome.ok && Array.isArray(catOutcome.data?.items)) {
        for (const it of catOutcome.data.items) {
          if (it?.id && it?.unit) unitByItemId.set(it.id, it.unit);
        }
      } else if (!catOutcome.ok && !(catOutcome.err instanceof ApiError && catOutcome.err.code === "ABORTED")) {
        catalogError = formatApiErrorVi(catOutcome.err, "không kết nối được danh mục");
      }
      clear(listHost);
      const list = Array.isArray(lots) ? lots : [];
      if (list.length === 0) {
        listHost.appendChild(
          createEmptyState({
            title: "Kho nguồn cung hiện đang trống",
            description: "Các lô vật phẩm sau khi Quản trị viên phê duyệt sẽ xuất hiện tại đây.",
          }),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        list.map((lot) => {
          const itemLabel = tItemWithSubtype(lot.item_type_id, lot.subtype);
          const canWithdraw = lot.status === "AVAILABLE" && Number(lot.available_quantity || 0) > 0;
          const canBlock = lot.status === "AVAILABLE";

          const btnWithdraw = el(
            "button",
            {
              type: "button",
              className: "btn btn-secondary btn-sm",
              disabled: !canWithdraw,
              onClick: () => {
                const qtyInput = el("input", {
                  type: "number",
                  className: "input",
                  min: "1",
                  max: String(lot.available_quantity),
                  value: "1",
                });
                const reasonInput = el("input", {
                  type: "text",
                  className: "input",
                  maxlength: "500",
                  placeholder: "Nhập lý do rút kho tự do (bắt buộc)...",
                });
                createModal({
                  title: `Rút kho tự do — Lô #${lot.id} (${itemLabel})`,
                  confirmLabel: "Xác nhận rút kho",
                  signal,
                  bodyNode: el(
                    "div",
                    { className: "stack" },
                    el("p", { style: "margin:0" }, `Chỉ rút được phần sẵn sàng chưa giữ chỗ (tối đa ${formatNumberVN(lot.available_quantity)}).`),
                    el("div", { className: "field" }, el("label", { className: "field-label" }, "Số lượng rút *"), qtyInput),
                    el("div", { className: "field" }, el("label", { className: "field-label" }, "Lý do rút kho *"), reasonInput),
                  ),
                  onConfirm: async ({ close, setError }) => {
                    let q;
                    try {
                      q = parseStrictInt(qtyInput.value, { min: 1, max: lot.available_quantity, fieldName: "Số lượng rút" });
                    } catch (valErr) {
                      setError(valErr.message);
                      return;
                    }
                    const reason = reasonInput.value.trim();
                    if (!reason) {
                      setError("Vui lòng nhập lý do rút kho.");
                      return;
                    }
                    try {
                      await api.withdrawLot(lot.id, { quantity: q, reason }, { signal });
                    } catch (err) {
                      setError(formatApiErrorVi(err, "Chưa thể rút kho."));
                      return;
                    }
                    close();
                    clear(bannerBox);
                    bannerBox.appendChild(createAlert("success", null, `Đã rút ${q} từ lô #${lot.id}.`));
                    await loadLots();
                  },
                });
              },
            },
            "Rút kho",
          );

          const btnBlock = el(
            "button",
            {
              type: "button",
              className: "btn btn-danger btn-sm",
              disabled: !canBlock,
              onClick: () => {
                const reasonInput = el("input", {
                  type: "text",
                  className: "input",
                  maxlength: "500",
                  placeholder: "Nhập lý do khóa lô nguồn cung (bắt buộc)...",
                });
                createModal({
                  title: `Khóa lô nguồn cung #${lot.id}?`,
                  confirmLabel: "Xác nhận khóa lô",
                  confirmClass: "btn-danger",
                  signal,
                  bodyNode: el(
                    "div",
                    { className: "stack" },
                    el("p", { style: "margin:0" }, "Lô bị khóa sẽ không được đưa vào các đợt đề xuất phân bổ mới."),
                    el("div", { className: "field" }, el("label", { className: "field-label" }, "Lý do khóa lô *"), reasonInput),
                  ),
                  onConfirm: async ({ close, setError }) => {
                    const reason = reasonInput.value.trim();
                    if (!reason) {
                      setError("Vui lòng nhập lý do khóa lô.");
                      return;
                    }
                    try {
                      await api.blockLot(lot.id, { reason }, { signal });
                    } catch (err) {
                      setError(formatApiErrorVi(err, "Chưa thể khóa lô."));
                      return;
                    }
                    close();
                    clear(bannerBox);
                    bannerBox.appendChild(createAlert("warning", null, `Đã khóa lô #${lot.id}.`));
                    await loadLots();
                  },
                });
              },
            },
            "Khóa lô",
          );

          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${lot.id}`), el("div", { className: "small muted" }, `Nguồn dòng #${lot.donation_line_id}`)),
            el(
              "td",
              {},
              el("strong", {}, itemLabel),
              el("div", { className: "small muted meta-lines" }, el("span", {}, tCondition(lot.condition)), lot.expiry_date ? el("span", {}, `Hạn dùng: ${lot.expiry_date}`) : null),
            ),
            el(
              "td",
              { className: "tabular-nums" },
              el("div", { className: "small muted", style: "margin-bottom: 6px;" }, `Tổng đã duyệt: ${formatNumberVN(lot.approved_quantity)}`),
              renderLotFiveStateBadges(lot),
            ),
            el("td", {}, renderStatusBadge("lot", lot.status)),
            el(
              "td",
              {},
              el(
                "div",
                { className: "inline-row" },
                el(
                  "button",
                  {
                    type: "button",
                    className: "btn btn-secondary btn-sm",
                    onClick: async () => {
                      clear(bannerBox);
                      try {
                        const d = await api.getLot(lot.id, { signal });
                        createDetailModal({
                          title: `Chi tiết Lô #${d.id} — ${tItemWithSubtype(d.item_type_id, d.subtype)}`,
                          size: "default",
                          signal,
                          bodyNode: el(
                            "div",
                            { className: "stack" },
                            el("div", { className: "inline-row" }, renderStatusBadge("lot", d.status), renderStatusBadge("condition", d.condition)),
                            el("p", { style: "margin:0" }, el("strong", {}, "Nguồn dòng quyên góp: "), `#${d.donation_line_id}`),
                            el("p", { style: "margin:0" }, el("strong", {}, "Thuộc tính: "), formatAttributesVi(d.attributes)),
                            d.expiry_date ? el("p", { style: "margin:0" }, el("strong", {}, "Hạn sử dụng: "), d.expiry_date) : null,
                            el(
                              "div",
                              { className: "sub-card small tabular-nums" },
                              `Đã duyệt: ${d.approved_quantity} · Sẵn sàng: ${d.available_quantity} · Đã giữ chỗ: ${d.reserved_quantity} · Đã xác nhận nhận: ${d.delivered_quantity} · Đã rút: ${d.withdrawn_quantity}`,
                            ),
                            el("p", { className: "small muted", style: "margin:0" }, `Cập nhật lần cuối: ${formatDateTimeVN(d.updated_at)}`),
                          ),
                        });
                      } catch (err) {
                        bannerBox.appendChild(createAlert("danger", null, formatApiErrorVi(err, "Không tải được chi tiết lô.")));
                      }
                    },
                  },
                  "Chi tiết",
                ),
                btnWithdraw,
                btnBlock,
              ),
            ),
          );
        }),
      );

      const chartNode = renderInventoryFiveStateChart(list, { unitByItemId, catalogError, onRetryCatalog: loadLots });
      if (chartNode) listHost.appendChild(chartNode);
      listHost.appendChild(renderInventoryFiveStatesLegend());
      listHost.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("caption", {}, `Kho nguồn cung đã duyệt (${formatNumberVN(list.length)} lô)`),
            el("thead", {}, el("tr", {}, el("th", {}, "Mã lô"), el("th", {}, "Vật phẩm"), el("th", {}, "Cân đối số lượng"), el("th", {}, "Trạng thái"), el("th", {}, "Thao tác"))),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được kho nguồn cung", formatApiErrorVi(err)));
    }
  }

  loadLots();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Kho nguồn cung đã duyệt",
      "Chỉ hiển thị các lô đã được Quản trị viên phê duyệt. Thao tác rút kho chỉ áp dụng trên phần sẵn sàng chưa giữ chỗ.",
    ),
    bannerBox,
    listHost,
  );
}

/* ==================== 5. ADMIN QUEUE (G4) ==================== */
function renderAdminQueue({ signal }) {
  const listHost = el("section", { className: "card stack" }, el("p", { className: "muted", role: "status" }, "Đang tải hàng chờ nhu cầu..."));

  api
    .listQueue({ signal })
    .then((items) => {
      clear(listHost);
      const list = Array.isArray(items) ? items : [];
      if (list.length === 0) {
        listHost.appendChild(
          createEmptyState({
            title: "Hàng chờ nhu cầu đang trống",
            description: "Chưa có dòng nhu cầu đã duyệt nào còn thiếu cần phân bổ.",
          }),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        list.map((q) =>
          el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `Yêu cầu #${q.request_id}`), el("div", { className: "small muted meta-lines" }, el("span", {}, `Mục ${q.line_order}`), el("span", {}, `Mã dòng #${q.request_line_id}`))),
            el("td", {}, formatDateTimeVN(q.approved_at)),
            el("td", {}, el("strong", {}, tItemWithSubtype(q.item_type_id, q.subtype))),
            el("td", {}, renderStatusBadge("condition", q.min_condition)),
            el("td", { className: "tabular-nums" }, formatNumberVN(q.quantity)),
            el("td", { className: "small" }, formatAttributesVi(q.requirements, { emptyText: "Không yêu cầu thêm" })),
          ),
        ),
      );

      listHost.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("caption", {}, `Hàng chờ nhu cầu hợp lệ theo thứ tự duyệt (${formatNumberVN(list.length)} dòng)`),
            el("thead", {}, el("tr", {}, el("th", {}, "Phiếu / Mục"), el("th", {}, "Thời điểm duyệt"), el("th", {}, "Vật phẩm"), el("th", {}, "Tình trạng tối thiểu"), el("th", {}, "Còn thiếu"), el("th", {}, "Yêu cầu thuộc tính"))),
            tbody,
          ),
        ),
      );
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được hàng chờ", formatApiErrorVi(err)));
    });

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Hàng chờ nhu cầu",
      "Danh sách các nhu cầu đã được phê duyệt và còn số lượng thiếu đang chờ phân bổ.",
    ),
    listHost,
  );
}

/* ==================== 6. ADMIN ALLOCATION A/B/C (4-STEP ARROW NAVIGATION) ==================== */
function renderRunMetricsStack(metrics) {
  const m = metrics && typeof metrics === "object" ? metrics : {};
  const entries = ["E", "F", "G", "J"]
    .filter((k) => typeof m[k] === "number" && Number.isFinite(m[k]));
  if (entries.length === 0) {
    return el("span", { className: "muted" }, "—");
  }
  return el(
    "div",
    { className: "metric-stack tabular-nums" },
    entries.map((k) =>
      el(
        "div",
        { className: "metric-stack-row" },
        el("strong", {}, `${k} =`),
        el("span", {}, m[k].toFixed(3)),
      ),
    ),
  );
}

function renderAdminAllocation({ signal }) {
  const bannerBox = el("div", { className: "stack" });
  const stageHost = el("div", { className: "stack" });
  const compareOutput = el("div", { className: "stack" });
  const runsHost = el("div", { className: "stack" });

  let activeScreen = "home"; // "home" | "compare" | "create" | "history"
  let lastCompareData = null;
  let lastCompareAlpha = null;
  let isCompareRunning = false;

  const alphaInput = el("input", {
    id: "alloc-alpha",
    type: "number",
    className: "input",
    min: "0",
    max: "1",
    step: "0.05",
    value: "0.5",
    style: "width: 110px;",
  });

  const algoSelect = el(
    "select",
    { id: "alloc-algo", className: "select", style: "min-width: 310px; max-width: 100%;" },
    el("option", { value: "A" }, tAlgorithm("A")),
    el("option", { value: "B" }, tAlgorithm("B")),
    el("option", { value: "C" }, tAlgorithm("C")),
  );

  const runAlphaInput = el("input", {
    id: "run-alpha",
    type: "number",
    className: "input",
    min: "0",
    max: "1",
    step: "0.05",
    value: "0.5",
    disabled: true,
    style: "width: 110px;",
  });

  algoSelect.addEventListener("change", () => {
    runAlphaInput.disabled = algoSelect.value !== "C";
  });

  const btnCompare = el("button", { type: "button", className: "btn btn-earth" }, "Chạy so sánh A/B/C");
  const btnCreateRun = el("button", { type: "button", className: "btn btn-primary" }, "Tạo phương án đề xuất");

  let compareSeq = 0;
  let activeCompareController = null;
  let activeWorkspaceController = null;
  let activeWaitTimer = null;

  function clearWaitTimer() {
    if (activeWaitTimer !== null) {
      clearInterval(activeWaitTimer);
      activeWaitTimer = null;
    }
  }

  function disposeWorkspace() {
    if (activeWorkspaceController) {
      activeWorkspaceController.abort();
      activeWorkspaceController = null;
    }
  }

  function abortCompareLifecycle() {
    clearWaitTimer();
    if (activeCompareController) {
      activeCompareController.abort();
      activeCompareController = null;
    }
    disposeWorkspace();
    isCompareRunning = false;
  }

  if (signal && typeof signal.addEventListener === "function") {
    signal.addEventListener("abort", abortCompareLifecycle, { once: true });
  }

  function mountCompareWorkspaceFromCache() {
    disposeWorkspace();
    clear(compareOutput);
    if (!lastCompareData) return;
    activeWorkspaceController = new AbortController();
    compareOutput.appendChild(
      renderCompareVisualWorkspace({
        data: lastCompareData,
        alpha: lastCompareAlpha,
        signal: activeWorkspaceController.signal,
      }),
    );
  }

  function renderCurrentScreen() {
    clear(stageHost);
    if (activeScreen !== "compare") {
      disposeWorkspace();
    }

    // Bước 1: Trang đầu Phân bổ (mở đầu sinh động + thanh chạy so sánh + 3 thẻ thuật toán hover)
    if (activeScreen === "home") {
      stageHost.appendChild(
        el(
          "section",
          { className: "card stack", dataset: { allocStep: "home" } },
          el(
            "div",
            { className: "alloc-nav-bar" },
            el("strong", {}, "Bước 1: Chuẩn bị & so sánh A / B / C"),
            el(
              "div",
              { className: "inline-row" },
              lastCompareData
                ? el(
                    "button",
                    {
                      type: "button",
                      className: "btn btn-outline-brand btn-sm",
                      onClick: () => goToScreen("compare"),
                    },
                    "Xem kết quả so sánh →",
                  )
                : null,
              el(
                "button",
                {
                  type: "button",
                  className: "btn btn-secondary btn-sm",
                  dataset: { navTarget: "create" },
                  onClick: () => goToScreen("create"),
                },
                "Tạo đề xuất →",
              ),
              el(
                "button",
                {
                  type: "button",
                  className: "btn btn-secondary btn-sm",
                  dataset: { navTarget: "history" },
                  onClick: () => goToScreen("history"),
                },
                "Lịch sử & Phê duyệt →",
              ),
            ),
          ),
          el(
            "div",
            { className: "alloc-intro-hero" },
            el(
              "div",
              { className: "stack" },
              el("h2", { style: "margin:0" }, "So sánh & trực quan hóa phân bổ"),
              el("p", { className: "muted", style: "margin:0" }, "Chọn hệ số α cho phương án C và chạy so sánh trực tiếp trên dữ liệu kho hiện tại."),
              el(
                "div",
                { className: "inline-row" },
                el("label", { className: "field-label", for: "alloc-alpha" }, "Tham số α (chỉ C, 0..1):"),
                alphaInput,
                btnCompare,
              ),
            ),
            el("img", {
              src: "/static/v3/assets/alloc-intro.svg",
              alt: "Minh họa phân bổ nguồn cung tới nhu cầu",
              className: "alloc-intro-illus",
              width: "240",
              height: "132",
            }),
          ),
        ),
      );
      stageHost.appendChild(renderAlgorithmExplainerTab());
      return;
    }

    // Bước 2: Chỉ hiển thị màn hình So sánh & Trực quan hóa A/B/C
    if (activeScreen === "compare") {
      if (!isCompareRunning && lastCompareData) {
        mountCompareWorkspaceFromCache();
      }
      stageHost.appendChild(
        el(
          "section",
          { className: "card stack", dataset: { allocStep: "compare" } },
          el(
            "div",
            { className: "alloc-nav-bar" },
            el(
              "button",
              {
                type: "button",
                className: "btn btn-secondary btn-sm",
                dataset: { navTarget: "home" },
                onClick: () => goToScreen("home"),
              },
              "← Trang đầu Phân bổ",
            ),
            el("strong", {}, "So sánh & Trực quan hóa A / B / C"),
            el(
              "button",
              {
                type: "button",
                className: "btn btn-primary btn-sm",
                dataset: { navTarget: "create" },
                onClick: () => goToScreen("create"),
              },
              "Tạo đề xuất →",
            ),
          ),
          el(
            "div",
            { className: "inline-row" },
            el("label", { className: "field-label", for: "alloc-alpha" }, "Tham số α (chỉ C, 0..1):"),
            alphaInput,
            btnCompare,
          ),
          compareOutput,
        ),
      );
      return;
    }

    // Bước 3: Chỉ hiển thị màn hình Tạo đề xuất (Chưa giữ kho)
    if (activeScreen === "create") {
      stageHost.appendChild(
        el(
          "section",
          { className: "card stack", dataset: { allocStep: "create" } },
          el(
            "div",
            { className: "alloc-nav-bar" },
            el(
              "div",
              { className: "inline-row" },
              el(
                "button",
                {
                  type: "button",
                  className: "btn btn-secondary btn-sm",
                  dataset: { navTarget: "home" },
                  onClick: () => goToScreen("home"),
                },
                "← Trang đầu Phân bổ",
              ),
              lastCompareData
                ? el(
                    "button",
                    {
                      type: "button",
                      className: "btn btn-secondary btn-sm",
                      dataset: { navTarget: "compare" },
                      onClick: () => goToScreen("compare"),
                    },
                    "← So sánh A/B/C",
                  )
                : null,
            ),
            el("strong", {}, "Tạo đề xuất (Chưa giữ kho)"),
            el(
              "button",
              {
                type: "button",
                className: "btn btn-primary btn-sm",
                dataset: { navTarget: "history" },
                onClick: () => goToScreen("history"),
              },
              "Lịch sử đề xuất & Phê duyệt →",
            ),
          ),
          el(
            "div",
            { className: "inline-row" },
            el("label", { className: "field-label", for: "alloc-algo" }, "Phương án:"),
            algoSelect,
            el("label", { className: "field-label", for: "run-alpha" }, "α (chỉ C):"),
            runAlphaInput,
            btnCreateRun,
          ),
        ),
      );
      return;
    }

    // Bước 4: Chỉ hiển thị màn hình Lịch sử đề xuất & Phê duyệt
    stageHost.appendChild(
      el(
        "section",
        { className: "card stack", dataset: { allocStep: "history" } },
        el(
          "div",
          { className: "alloc-nav-bar" },
          el(
            "div",
            { className: "inline-row" },
            el(
              "button",
              {
                type: "button",
                className: "btn btn-secondary btn-sm",
                dataset: { navTarget: "home" },
                onClick: () => goToScreen("home"),
              },
              "← Trang đầu Phân bổ",
            ),
            el(
              "button",
              {
                type: "button",
                className: "btn btn-secondary btn-sm",
                dataset: { navTarget: "create" },
                onClick: () => goToScreen("create"),
              },
              "← Tạo đề xuất",
            ),
          ),
          el("strong", {}, "Lịch sử đề xuất & Phê duyệt"),
          el(
            "button",
            {
              type: "button",
              className: "btn btn-secondary btn-sm",
              onClick: loadRuns,
            },
            "Tải lại",
          ),
        ),
        runsHost,
      ),
    );
  }

  function goToScreen(nextScreen) {
    clear(bannerBox);
    activeScreen = nextScreen;
    renderCurrentScreen();
    if (nextScreen === "history") {
      loadRuns();
    }
  }

  btnCompare.addEventListener("click", async () => {
    clear(bannerBox);
    const alphaCheck = parseValidAlpha(alphaInput.value);
    if (!alphaCheck.ok) {
      bannerBox.appendChild(createAlert("danger", null, alphaCheck.error));
      alphaInput.focus();
      return;
    }
    const capturedAlpha = alphaCheck.value;

    abortCompareLifecycle();
    const mySeq = ++compareSeq;
    activeCompareController = new AbortController();
    const localSignal = activeCompareController.signal;
    isCompareRunning = true;

    activeScreen = "compare";
    renderCurrentScreen();

    btnCompare.disabled = true;
    btnCreateRun.disabled = true;
    btnCompare.textContent = "Đang tính phương án...";

    let waitSec = 0;
    const renderWaiting = () => {
      if (mySeq !== compareSeq || localSignal.aborted) return;
      clear(compareOutput);
      compareOutput.appendChild(renderAllocationStatusBanner({ state: "running", waitSeconds: waitSec }));
    };
    renderWaiting();
    activeWaitTimer = setInterval(() => {
      waitSec += 1;
      renderWaiting();
    }, 1000);

    try {
      const data = await api.compareAllocation(capturedAlpha, { signal: localSignal });
      if (mySeq !== compareSeq || localSignal.aborted) return;
      clearWaitTimer();
      isCompareRunning = false;
      lastCompareData = data;
      lastCompareAlpha = capturedAlpha;
      if (activeScreen === "compare") {
        mountCompareWorkspaceFromCache();
      }
    } catch (err) {
      if (mySeq !== compareSeq || (err instanceof ApiError && err.code === "ABORTED")) return;
      clearWaitTimer();
      isCompareRunning = false;
      lastCompareData = null;
      disposeWorkspace();
      clear(compareOutput);
      compareOutput.appendChild(renderAllocationStatusBanner({ state: "error", errorMessage: formatApiErrorVi(err) }));
      bannerBox.appendChild(createAlert("danger", "So sánh không thành công", formatApiErrorVi(err)));
    } finally {
      if (mySeq === compareSeq) {
        clearWaitTimer();
        isCompareRunning = false;
        btnCompare.disabled = false;
        btnCreateRun.disabled = false;
        btnCompare.textContent = "Chạy so sánh A/B/C";
      }
    }
  });

  btnCreateRun.addEventListener("click", async () => {
    clear(bannerBox);
    const algorithm = algoSelect.value;
    const payload = { algorithm, alpha: null };
    if (algorithm === "C") {
      const alphaCheck = parseValidAlpha(runAlphaInput.value);
      if (!alphaCheck.ok) {
        bannerBox.appendChild(createAlert("danger", null, alphaCheck.error));
        runAlphaInput.focus();
        return;
      }
      payload.alpha = alphaCheck.value;
    }

    btnCreateRun.disabled = true;
    btnCompare.disabled = true;
    btnCreateRun.textContent = "Đang tạo đề xuất...";
    try {
      const created = await api.createRun(payload, { signal });
      bannerBox.appendChild(
        el(
          "div",
          { className: `alert alert-${created.status === "PROPOSED" ? "success" : "info"} stack`, role: "status" },
          el(
            "div",
            { className: "alert-title" },
            `Đợt #${created.id} (Phương án ${created.algorithm}) — ${getStatusLabel("run", created.status)}`,
          ),
          el(
            "p",
            { style: "margin:0" },
            created.status === "PROPOSED"
              ? "Đã tạo đề xuất mới (chưa giữ kho). Chuyển sang Lịch sử đề xuất & Phê duyệt để xem chi tiết hoặc phê duyệt."
              : "Hệ thống trả về đợt phân bổ đã tồn tại trên cùng cấu hình.",
          ),
          el(
            "div",
            { className: "inline-row" },
            el(
              "button",
              {
                type: "button",
                className: "btn btn-primary btn-sm",
                onClick: () => goToScreen("history"),
              },
              "Mở Lịch sử & Phê duyệt →",
            ),
          ),
        ),
      );
      await loadRuns();
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      bannerBox.appendChild(createAlert("danger", "Không tạo được đề xuất", formatApiErrorVi(err)));
    } finally {
      btnCreateRun.disabled = false;
      btnCompare.disabled = false;
      btnCreateRun.textContent = "Tạo phương án đề xuất";
    }
  });

  async function loadRuns() {
    clear(runsHost);
    runsHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải danh sách các đợt phân bổ..."));
    try {
      const runs = await api.listRuns({ limit: 50, offset: 0 }, { signal });
      clear(runsHost);
      const list = Array.isArray(runs) ? runs : [];
      if (list.length === 0) {
        runsHost.appendChild(
          createEmptyState({
            title: "Chưa có phương án phân bổ nào",
            description: "Hãy tạo phương án đề xuất trước khi phê duyệt.",
            actionNode: el(
              "button",
              { type: "button", className: "btn btn-primary btn-sm", onClick: () => goToScreen("create") },
              "Chuyển tới Tạo đề xuất →",
            ),
          }),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        list.map((r) => {
          const btnContext = el(
            "button",
            {
              type: "button",
              className: "btn btn-secondary btn-sm",
              onClick: async () => {
                clear(bannerBox);
                try {
                  const ctx = await api.getRunContext(r.id, { signal });
                  const analysis = ctx?.analysis || null;
                  const hasDemandDetail = Boolean(analysis && Array.isArray(analysis.demand_lines));
                  const hasSupplyDetail = Boolean(analysis && Array.isArray(analysis.supply_lots));

                  const modalController = new AbortController();
                  let modalDisposed = false;
                  const disposeModal = () => {
                    if (modalDisposed) return;
                    modalDisposed = true;
                    modalController.abort();
                  };
                  if (signal && typeof signal.addEventListener === "function") {
                    signal.addEventListener("abort", disposeModal, { once: true });
                  }

                  const detailBody = el(
                    "div",
                    {
                      className: "stack",
                      dataset: {
                        hasDemandLines: String(hasDemandDetail),
                        hasSupplyLots: String(hasSupplyDetail),
                      },
                    },
                    el("div", { className: "inline-row" }, renderStatusBadge("run", r.status)),
                    renderRunDetailTabs({ run: r, ctx, signal: modalController.signal }),
                  );

                  createDetailModal({
                    title: `Chi tiết đề xuất Đợt #${r.id} (Phương án ${r.algorithm})`,
                    bodyNode: detailBody,
                    size: "xl",
                    signal,
                    onClose: disposeModal,
                  });
                } catch (err) {
                  if (err instanceof ApiError && err.code === "ABORTED") return;
                  bannerBox.appendChild(createAlert("danger", null, formatApiErrorVi(err, "Không tải được chi tiết đợt phân bổ.")));
                }
              },
            },
            "Xem đồ thị & chi tiết",
          );
          const actionCell = el("td", {});
          if (r.status === "PROPOSED") {
            const btnApprove = el(
              "button",
              {
                type: "button",
                className: "btn btn-primary btn-sm",
                onClick: () => {
                  const reasonInput = el("input", { type: "text", className: "input", placeholder: "Ghi chú phê duyệt..." });
                  createModal({
                    title: `Phê duyệt Đợt #${r.id} (Phương án ${r.algorithm})?`,
                    confirmLabel: "Phê duyệt & Tạo cam kết",
                    signal,
                    bodyNode: el(
                      "div",
                      { className: "stack" },
                      el(
                        "p",
                        { style: "margin:0" },
                        `Hệ thống sẽ đối chiếu lại tồn kho thực tế và tạo ${r.proposal?.lines?.length || 0} cam kết giữ hàng.`,
                      ),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Ghi chú quyết định"), reasonInput),
                    ),
                    onConfirm: async ({ close, setError }) => {
                      try {
                        await api.decideRun(r.id, { decision: "APPROVED", reason: reasonInput.value }, { signal });
                      } catch (err) {
                        setError(formatApiErrorVi(err, "Chưa thể phê duyệt đợt phân bổ."));
                        return;
                      }
                      close();
                      clear(bannerBox);
                      bannerBox.appendChild(createAlert("success", null, `Đã phê duyệt Đợt #${r.id} và tạo các cam kết phân bổ.`));
                      await loadRuns();
                    },
                  });
                },
              },
              "Phê duyệt",
            );

            const btnReject = el(
              "button",
              {
                type: "button",
                className: "btn btn-danger btn-sm",
                onClick: () => {
                  const reasonInput = el("input", { type: "text", className: "input", placeholder: "Lý do từ chối..." });
                  createModal({
                    title: `Từ chối Đợt #${r.id}?`,
                    confirmLabel: "Xác nhận từ chối",
                    confirmClass: "btn-danger",
                    signal,
                    bodyNode: el(
                      "div",
                      { className: "stack" },
                      el("p", { style: "margin:0" }, "Phương án sẽ chuyển sang Đã từ chối và không giữ kho."),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Lý do từ chối"), reasonInput),
                    ),
                    onConfirm: async ({ close, setError }) => {
                      try {
                        await api.decideRun(r.id, { decision: "REJECTED", reason: reasonInput.value }, { signal });
                      } catch (err) {
                        setError(formatApiErrorVi(err, "Chưa thể từ chối đợt phân bổ."));
                        return;
                      }
                      close();
                      clear(bannerBox);
                      bannerBox.appendChild(createAlert("info", null, `Đã từ chối Đợt #${r.id}.`));
                      await loadRuns();
                    },
                  });
                },
              },
              "Từ chối",
            );

            actionCell.appendChild(el("div", { className: "inline-row" }, btnContext, btnApprove, btnReject));
          } else {
            actionCell.appendChild(el("div", { className: "inline-row" }, btnContext));
          }

          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${r.id}`)),
            el("td", {}, `Phương án ${r.algorithm}`),
            el("td", {}, renderStatusBadge("run", r.status)),
            el("td", { className: "tabular-nums" }, formatNumberVN(r.proposal?.lines?.length || 0)),
            el("td", {}, renderRunMetricsStack(r.proposal?.metrics)),
            el("td", {}, formatDateTimeVN(r.created_at)),
            actionCell,
          );
        }),
      );

      runsHost.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("caption", {}, `Lịch sử các đợt đề xuất phân bổ (${formatNumberVN(list.length)} đợt)`),
            el("thead", {}, el("tr", {}, el("th", {}, "Mã đợt"), el("th", {}, "Phương án"), el("th", {}, "Trạng thái"), el("th", {}, "Số dòng"), el("th", {}, "Chỉ số"), el("th", {}, "Tạo lúc"), el("th", {}, "Thao tác"))),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(runsHost);
      runsHost.appendChild(createAlert("danger", "Không tải được danh sách đợt phân bổ", formatApiErrorVi(err)));
    }
  }

  renderCurrentScreen();

  return el(
    "div",
    { className: "stack" },
    pageHeader("Phân bổ A / B / C", null),
    bannerBox,
    stageHost,
  );
}

/* ==================== 7. ADMIN COMMITMENTS & 4-MODE CANCELLATION (G6) ==================== */
function renderAdminResults({ user, signal }) {
  const bannerBox = el("div", { className: "stack" });
  const listHost = el("section", { className: "card stack" }, el("p", { className: "muted", role: "status" }, "Đang tải danh sách cam kết..."));

  async function loadResults() {
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải danh sách cam kết..."));
    try {
      const rows = await api.getResults({ signal });
      clear(listHost);
      const list = Array.isArray(rows) ? rows : [];
      if (list.length === 0) {
        listHost.appendChild(
          createEmptyState({
            title: "Chưa có cam kết phân bổ nào",
            description: "Khi một đợt phân bổ được phê duyệt, các cam kết giữ hàng sẽ xuất hiện tại đây.",
          }),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        list.map((r) => {
          const derived = deriveCommitmentStatus(r);
          const itemLabel = tItem(r.item_type_id);
          const scopeKey = `u${user?.id ?? "anon"}:admin-cancel-${r.commitment_id}`;
          const pendingIntent = getHandoverIntent(scopeKey);
          const hasUncertain = Boolean(pendingIntent?.uncertain);
          const canCancel = Number(r.reserved_quantity || 0) > 0 || hasUncertain;
          const actionCell = el("td", {});

          if (canCancel) {
            const btn = el(
              "button",
              {
                type: "button",
                className: hasUncertain ? "btn btn-earth btn-sm" : "btn btn-danger btn-sm",
                onClick: () => {
                  const existingIntent = getHandoverIntent(scopeKey);
                  const isReplay = Boolean(existingIntent?.uncertain);
                  const modeSelect = el(
                    "select",
                    { className: "select", disabled: isReplay },
                    CANCEL_MODES.map((m) => el("option", { value: m.value }, m.label)),
                  );
                  if (isReplay && existingIntent.payload.mode) {
                    modeSelect.value = existingIntent.payload.mode;
                  }
                  const initialModeObj = CANCEL_MODES.find((m) => m.value === modeSelect.value) || CANCEL_MODES[0];
                  const modeHelp = el("p", { className: "small muted", style: "margin:0" }, initialModeObj.desc);
                  modeSelect.addEventListener("change", () => {
                    const found = CANCEL_MODES.find((m) => m.value === modeSelect.value);
                    modeHelp.textContent = found ? found.desc : "";
                  });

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
                    placeholder: "Nhập lý do hủy phần chưa giao (bắt buộc)...",
                    value: isReplay ? (existingIntent.payload.reason || "") : "",
                    disabled: isReplay,
                  });

                  createModal({
                    title: `Hủy phần chưa trao — Cam kết #${r.commitment_id}`,
                    confirmLabel: isReplay ? "Đối soát / Thử lại yêu cầu hủy cũ" : "Xác nhận hủy cam kết",
                    confirmClass: "btn-danger",
                    signal,
                    bodyNode: el(
                      "div",
                      { className: "stack" },
                      isReplay
                        ? createAlert(
                            "warning",
                            "Yêu cầu hủy trước chưa rõ kết quả",
                            `Hệ thống khóa cố định số lượng gốc (${existingIntent.payload.quantity}) để tránh hủy trùng hai lần.`,
                          )
                        : null,
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Cách xử lý khi hủy *"), modeSelect, modeHelp),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, isReplay ? "Số lượng hủy (đã khóa theo yêu cầu cũ)" : `Số lượng hủy (1..${r.reserved_quantity}) *`), qtyInput),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Lý do hủy *"), reasonInput),
                    ),
                    onConfirm: async ({ close, setError, lockModalForReplay }) => {
                      const existingBefore = getHandoverIntent(scopeKey);
                      let newPayload = null;
                      if (!existingBefore?.uncertain) {
                        let q;
                        try {
                          q = parseStrictInt(qtyInput.value, { min: 1, max: r.reserved_quantity, fieldName: "Số lượng hủy" });
                        } catch (valErr) {
                          setError(valErr.message);
                          return;
                        }
                        const reason = reasonInput.value.trim();
                        const mode = modeSelect.value;
                        if (!reason) {
                          setError("Vui lòng nhập lý do hủy.");
                          return;
                        }
                        newPayload = { quantity: q, reason, mode };
                      }
                      const { intent, wasAlreadyUncertain } = prepareDurableHandoverIntent(scopeKey, newPayload);
                      try {
                        await api.handoverAction(
                          r.commitment_id,
                          "cancel",
                          { event_key: intent.event_key, quantity: intent.payload.quantity, reason: intent.payload.reason },
                          { mode: intent.payload.mode, signal },
                        );
                        clearHandoverIntent(scopeKey);
                        close();
                      } catch (err) {
                        if (shouldRetainUncertainIntent(err, wasAlreadyUncertain)) {
                          modeSelect.value = intent.payload.mode || "REALLOCATE";
                          qtyInput.value = String(intent.payload.quantity);
                          reasonInput.value = intent.payload.reason || "";
                          lockModalForReplay("Đối soát / Thử lại yêu cầu hủy cũ");
                        } else {
                          clearHandoverIntent(scopeKey);
                        }
                        throw err;
                      }
                      clear(bannerBox);
                      const modeObj = CANCEL_MODES.find((m) => m.value === intent.payload.mode);
                      bannerBox.appendChild(createAlert("success", null, `Đã hủy ${intent.payload.quantity} ${itemLabel} trên cam kết #${r.commitment_id} (${modeObj ? modeObj.label : intent.payload.mode}).`));
                      await loadResults();
                    },
                  });
                },
              },
              hasUncertain ? "Đối soát / Thử lại" : "Hủy phần giữ",
            );
            actionCell.appendChild(btn);
          } else {
            actionCell.textContent = "Đã hoàn tất";
          }

          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${r.commitment_id}`), el("div", { className: "small muted meta-lines" }, el("span", {}, `Đợt #${r.run_id}`), el("span", {}, `Lô #${r.lot_id}`), el("span", {}, `Nhu cầu #${r.request_line_id}`))),
            el("td", {}, el("strong", {}, itemLabel)),
            el(
              "td",
              { className: "tabular-nums" },
              el(
                "div",
                { className: "meta-lines small" },
                el("span", {}, `Đã ghép: ${r.quantity}`),
                el("span", {}, `Đã nhận: ${r.received_quantity}`),
                el("span", {}, `Đã hủy: ${r.cancelled_quantity}`),
                el("span", {}, `Đang giữ: ${r.reserved_quantity}`),
              ),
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
            el("caption", {}, `Toàn bộ cam kết phân bổ (${formatNumberVN(list.length)} mục)`),
            el("thead", {}, el("tr", {}, el("th", {}, "Cam kết"), el("th", {}, "Vật phẩm"), el("th", {}, "Tiến độ số lượng"), el("th", {}, "Trạng thái"), el("th", {}, "Xử lý hủy"))),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được danh sách cam kết", formatApiErrorVi(err)));
    }
  }

  loadResults();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Cam kết phân bổ & Xử lý hủy",
      "Hỗ trợ 4 chế độ hủy có đối soát nguyên tử giữa kho nguồn cung, nhu cầu còn thiếu và điểm yêu cầu vật phẩm.",
    ),
    bannerBox,
    listHost,
  );
}

/* ==================== 8. ADMIN RECONCILIATION (G6) ==================== */
function renderAdminReconciliation({ signal }) {
  const host = el("section", { className: "card stack" }, el("p", { className: "muted", role: "status" }, "Đang chạy kiểm tra đối soát toàn vẹn..."));

  async function runCheck() {
    clear(host);
    host.appendChild(el("p", { className: "muted", role: "status" }, "Đang kiểm tra toàn vẹn cơ sở dữ liệu..."));
    try {
      const report = await api.getReconciliation({ signal });
      clear(host);
      const issues = Array.isArray(report?.issues) ? report.issues : [];
      host.appendChild(
        createAlert(
          report?.ok ? "success" : "danger",
          report?.ok
            ? `Đối soát đạt chuẩn (Cơ sở dữ liệu phiên bản ${report?.schema_version ?? 3} · 0 lỗi)`
            : `Phát hiện ${issues.length} sai lệch dữ liệu (Phiên bản ${report?.schema_version ?? 3})`,
          report?.ok
            ? "Toàn bộ số dư lô hàng, số lượng nhu cầu, sự kiện trao nhận và sổ cái điểm yêu cầu vật phẩm đều nhất quán."
            : "Vui lòng kiểm tra danh sách cảnh báo chi tiết bên dưới.",
        ),
      );
      if (issues.length > 0) {
        host.appendChild(
          el(
            "ul",
            { style: "margin:0; padding-left: 20px;" },
            issues.map((iss) => el("li", {}, iss)),
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(host);
      host.appendChild(createAlert("danger", "Không chạy được đối soát", formatApiErrorVi(err)));
    }
  }

  runCheck();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Đối soát toàn vẹn dữ liệu",
      "Kiểm tra chéo số dư kho, nhu cầu, cam kết và điểm yêu cầu vật phẩm (không tự động sửa dữ liệu).",
      [el("button", { type: "button", className: "btn btn-primary", onClick: runCheck }, "Chạy lại đối soát")],
    ),
    host,
  );
}

export function renderAdminView(route, { user, signal }) {
  if (route === "dashboard") return renderAdminDashboard({ signal });
  if (route === "donations") return renderAdminDonationsReview({ signal });
  if (route === "requests") return renderAdminRequestsReview({ signal });
  if (route === "inventory") return renderAdminInventory({ signal });
  if (route === "queue") return renderAdminQueue({ signal });
  if (route === "allocation") return renderAdminAllocation({ signal });
  if (route === "reconciliation") return renderAdminReconciliation({ signal });
  if (route === "results") return renderAdminResults({ user, signal });
  if (route === "reasons") return renderAdminReasonsView({ signal });
  if (route === "reports") return renderAdminReportsView({ signal });
  return el("section", { className: "card" }, el("h1", {}, "Không tìm thấy trang"), el("p", { className: "muted" }, "Đường dẫn quản trị không hợp lệ."));
}
