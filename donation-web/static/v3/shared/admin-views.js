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

/* ==================== 1. ADMIN DASHBOARD ==================== */
function renderAdminDashboard({ signal }) {
  const kpiHost = el("div", { className: "grid-4" });
  const reconHost = el("section", { className: "card stack" }, el("h2", {}, "Trạng thái đối soát dữ liệu"), el("p", { className: "muted", role: "status" }, "Đang kiểm tra..."));

  Promise.all([
    api.getSnapshot({ signal }),
    api.listAdminDonationReviews({ signal }),
    api.listAdminRequestReviews({ signal }),
    api.getReconciliation({ signal }),
  ])
    .then(([snap, donorReviews, reqReviews, recon]) => {
      const items = Array.isArray(snap?.items) ? snap.items : [];
      const requests = Array.isArray(snap?.requests) ? snap.requests : [];
      const dCount = Array.isArray(donorReviews) ? donorReviews.length : 0;
      const rCount = Array.isArray(reqReviews) ? reqReviews.length : 0;

      clear(kpiHost);
      [
        ["Lô nguồn cung khả dụng", items.length, `Chụp lúc ${formatDateTimeVN(snap?.as_of)}`],
        ["Dòng nhu cầu trong hàng chờ", requests.length, "Các nhu cầu đã duyệt còn thiếu"],
        ["Phiếu quyên góp chờ duyệt", dCount, "Cần kiểm tra trước khi tạo lô kho"],
        ["Yêu cầu ngoại lệ chờ xem", rCount, "Các yêu cầu cần quản trị viên xét duyệt"],
      ].forEach(([label, val, note]) => {
        kpiHost.appendChild(
          el(
            "article",
            { className: "card kpi-card" },
            el("div", { className: "kpi-label" }, label),
            el("div", { className: "kpi-value tabular-nums" }, formatNumberVN(val)),
            el("div", { className: "kpi-note" }, note),
          ),
        );
      });

      clear(reconHost);
      reconHost.appendChild(el("h2", {}, "Trạng thái đối soát dữ liệu"));
      const issues = Array.isArray(recon?.issues) ? recon.issues : [];
      reconHost.appendChild(
        createAlert(
          recon?.ok ? "success" : "warning",
          recon?.ok
            ? `Hệ thống toàn vẹn (Cơ sở dữ liệu phiên bản ${recon?.schema_version ?? 3} · 0 sai lệch)`
            : `Phát hiện ${issues.length} cảnh báo đối soát (Phiên bản ${recon?.schema_version ?? 3})`,
          recon?.ok
            ? "Số dư lô kho, nhu cầu, cam kết trao nhận và sổ cái điểm yêu cầu vật phẩm đang khớp hoàn toàn."
            : issues.join(" | "),
        ),
      );
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(reconHost);
      reconHost.appendChild(createAlert("danger", "Không tải được tổng quan vận hành", formatApiErrorVi(err)));
    });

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
    placeholder: "Mã phiếu (VD: 10), tên hiển thị hoặc username...",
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
      resultHost.appendChild(renderPhase2ErrorCard(err, { featureName: "tìm kiếm phiếu quyên góp (G3-02)", onRetry: runSearch }));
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
      el("div", { className: "field" }, el("label", { className: "field-label small" }, "Từ ngày (UTC)"), fromInput),
      el("div", { className: "field" }, el("label", { className: "field-label small" }, "Đến ngày (UTC)"), toInput),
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
    el("h2", { style: "margin:0" }, "Tìm kiếm & lọc phiếu quyên góp (G3-02)"),
    el("p", { className: "small muted", style: "margin:0" }, "Tra cứu nhanh phiếu cũ theo mã số, tên hiển thị, loại vật phẩm, trạng thái hoặc thời gian tạo."),
    formEl,
    resultHost,
  );
}

/* ==================== G3-03: ADMIN INTAKE COUNT PANEL BEFORE APPROVAL ==================== */
function createAdminIntakeCountPanel({ form, isReviewable, signal, onIntakeLoaded = null }) {
  const host = el("div", { className: "sub-card stack" });
  const feedbackBox = el("div", { className: "stack" });

  async function loadIntake() {
    clear(host);
    host.appendChild(el("strong", {}, "Kiểm đếm thực tế theo từng dòng trước khi duyệt (G3-03)"));
    host.appendChild(el("p", { className: "small muted", role: "status", style: "margin:0" }, "Đang tải dữ liệu kiểm đếm..."));
    try {
      const intake = await api.getAdminDonationIntake(form.id, { signal });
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
                el("div", { className: "muted", style: "margin-top:4px;" }, `Tiếp nhận: ${formatDateTimeVN(il.count.received_at)} · Ghi sổ: ${formatDateTimeVN(il.count.recorded_at)}`),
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
              placeholder: "Ghi chú kiểm đếm nội bộ (ẩn với Donor)...",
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
                feedbackBox.appendChild(createAlert("danger", "Số lượng kiểm đếm chưa hợp lệ (422)", valErr.message));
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
                    createAlert("warning", "Xung đột kiểm đếm hoặc lệch phiên bản (409)", formatApiErrorVi(err)),
                  );
                } else if (st === 422) {
                  feedbackBox.appendChild(
                    createAlert("danger", "Dữ liệu kiểm đếm không hợp lệ (422)", formatApiErrorVi(err)),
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
                el("div", { className: "field" }, el("label", { className: "small" }, "Nhận lúc (chuyển UTC Z)"), receivedInput),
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
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(host);
      host.appendChild(el("strong", {}, "Kiểm đếm thực tế theo từng dòng (G3-03)"));
      host.appendChild(renderPhase2ErrorCard(err, { featureName: "kiểm đếm đầu vào", onRetry: loadIntake }));
    }
  }

  loadIntake();
  return host;
}

/* ==================== 2. ADMIN DONOR REVIEWS (G6 + G3) ==================== */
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
      const forms = await api.listAdminDonationReviews({ signal });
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
            assessmentBox.appendChild(
              el(
                "div",
                { className: "inline-row" },
                renderStatusBadge("ai_assessment", a.status),
                el("span", {}, a.summary),
              ),
            );
            if (Array.isArray(a.flags) && a.flags.length > 0) {
              assessmentBox.appendChild(
                el("div", { className: "small", style: "margin-top: 4px; color: var(--warning); font-weight: 700;" }, `Lưu ý cần kiểm tra: ${a.flags.join(", ")}`),
              );
            }
          })
          .catch((err) => {
            if (err instanceof ApiError && err.code === "ABORTED") return;
            assessmentBox.textContent = `Không tải được đánh giá tự động: ${formatApiErrorVi(err)}`;
          });

        const lineLotGroups = new Map();
        const lineRows = (form.lines || []).map((line) => {
          const lotsContainer = el("div", { className: "stack" });
          const rowsList = [];
          lineLotGroups.set(line.id, { line, rowsList });

          function addLotSlice(defaultQty) {
            const qtyInput = el("input", {
              type: "number",
              className: "input input-sm",
              min: "0",
              max: String(line.quantity),
              value: String(defaultQty),
              style: "width: 100px;",
              "aria-label": `Số lượng lô vật phẩm số ${line.line_order}`,
              disabled: !isReviewable || line.condition === "UNUSABLE",
            });
            const row = el(
              "div",
              { className: "inline-row" },
              qtyInput,
              el("span", { className: "small muted" }, `${tCondition(line.condition)} (giữ nguyên tình trạng gốc)`),
            );
            const entry = { qtyInput };
            if (isReviewable && rowsList.length > 0) {
              const delBtn = el(
                "button",
                {
                  type: "button",
                  className: "btn btn-secondary btn-sm",
                  onClick: () => {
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
            lotsContainer.appendChild(
              el(
                "button",
                {
                  type: "button",
                  className: "btn btn-secondary btn-sm",
                  onClick: () => addLotSlice(0),
                },
                "+ Tách thêm lô",
              ),
            );
          }

          const imgCell = el("td", {}, el("div", { className: "small muted" }, `${(line.image_ids || []).length} ảnh · Phiên bản ${form.revision}`));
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
            el("td", { className: "small" }, `${attrsText}${line.expiry_date ? ` · Hạn dùng: ${line.expiry_date}` : ""}`),
            el("td", {}, `${formatNumberVN(line.quantity)} · ${tCondition(line.condition)}`),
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

        async function handleDecision(decision) {
          clear(bannerBox);
          const trimmed = reasonInput.value.trim();
          if ((decision === "NEEDS_REVIEW" || decision === "REJECTED") && !trimmed) {
            bannerBox.appendChild(createAlert("danger", null, "Vui lòng nhập lý do trước khi từ chối hoặc yêu cầu bổ sung."));
            reasonInput.focus();
            return;
          }
          if (decision === "APPROVED" && aiStatus === "UNAVAILABLE" && !trimmed) {
            bannerBox.appendChild(createAlert("danger", "Thiếu lý do kiểm định thủ công", "Đánh giá tự động hiện chưa khả dụng: Quản trị viên bắt buộc nhập lý do kiểm định thủ công trước khi phê duyệt."));
            reasonInput.focus();
            return;
          }

          const lots = [];
          if (decision === "APPROVED") {
            for (const { line, rowsList } of lineLotGroups.values()) {
              let sum = 0;
              for (const { qtyInput } of rowsList) {
                let q = 0;
                if (qtyInput.value.trim() !== "") {
                  try {
                    q = parseStrictInt(qtyInput.value, { min: 0, max: line.quantity, fieldName: `Số lượng lô mục ${line.line_order}` });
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
              if (sum > line.quantity) {
                bannerBox.appendChild(
                  createAlert("danger", null, `Mục ${line.line_order}: tổng số lượng các lô (${sum}) vượt quá số lượng khai báo (${line.quantity}).`),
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
            onConfirm: async ({ close }) => {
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
              { className: "inline-row" },
              reasonInput,
              el("button", { type: "button", className: "btn btn-primary", onClick: () => handleDecision("APPROVED") }, "Duyệt & Tạo lô kho"),
              el("button", { type: "button", className: "btn btn-secondary", onClick: () => handleDecision("NEEDS_REVIEW") }, "Yêu cầu bổ sung"),
              el("button", { type: "button", className: "btn btn-danger", onClick: () => handleDecision("REJECTED") }, "Từ chối"),
            )
          : el("p", { className: "small muted", style: "margin:0" }, `Phiếu hiện ở trạng thái ${getStatusLabel("donor_form", form.status)} — chờ người quyên góp chỉnh sửa và gửi lại phiên bản mới.`);

        const intakePanel = createAdminIntakeCountPanel({ form, isReviewable, signal });

        listHost.appendChild(
          el(
            "section",
            { id: `admin-donation-card-${form.id}`, className: "card stack" },
            el("div", { className: "inline-between" }, el("h2", { style: "margin:0" }, `Phiếu quyên góp #${form.id} · Phiên bản ${form.revision}`), renderStatusBadge("donor_form", form.status)),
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
              el("h2", { style: "margin:0" }, `Kiểm đếm phiếu tìm thấy #${fetched.id} · Phiên bản ${fetched.revision}`),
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
            assessmentBox.appendChild(
              el(
                "div",
                { className: "inline-row" },
                renderStatusBadge("ai_assessment", a.status),
                el("span", {}, a.summary),
              ),
            );
            if (Array.isArray(a.flags) && a.flags.length) {
              assessmentBox.appendChild(el("div", { className: "small", style: "color:var(--warning);font-weight:700;" }, `Lưu ý cần kiểm tra: ${a.flags.join(", ")}`));
            }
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
            onConfirm: async ({ close }) => {
              await api.reviewRequest(
                form.id,
                { decision, revision: form.revision, reason: reasonInput.value },
                { signal },
              );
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
            el("div", { className: "inline-between" }, el("h2", { style: "margin:0" }, `Yêu cầu #${form.id} · Phiên bản ${form.revision}`), renderStatusBadge("recipient_form", form.status)),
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
      const lots = await api.listInventory({ signal });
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
                    await api.withdrawLot(lot.id, { quantity: q, reason }, { signal });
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
                    await api.blockLot(lot.id, { reason }, { signal });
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
              el("div", { className: "small muted" }, `${tCondition(lot.condition)}${lot.expiry_date ? ` · Hạn dùng ${lot.expiry_date}` : ""}`),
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
            el("td", {}, el("strong", {}, `Yêu cầu #${q.request_id}`), el("div", { className: "small muted" }, `Mục ${q.line_order} (ID #${q.request_line_id})`)),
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

/* ==================== 6. ADMIN ALLOCATION A/B/C COMPARE, RUNS & DECISION (G5 + G6) ==================== */
function renderAdminAllocation({ signal }) {
  const bannerBox = el("div", { className: "stack" });
  const compareOutput = el("div", { className: "stack" });
  const runsHost = el("div", { className: "stack" });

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
    { id: "alloc-algo", className: "select", style: "width: 280px;" },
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

  const btnCompare = el("button", { type: "button", className: "btn btn-earth" }, "So sánh A / B / C (Chỉ đọc)");
  const btnCreateRun = el("button", { type: "button", className: "btn btn-primary" }, "Tạo phương án đề xuất");

  btnCompare.addEventListener("click", async () => {
    clear(bannerBox);
    clear(compareOutput);
    const alpha = Number(alphaInput.value);
    if (!Number.isFinite(alpha) || alpha < 0 || alpha > 1) {
      bannerBox.appendChild(createAlert("danger", null, "Tham số α phải nằm trong đoạn [0, 1]."));
      return;
    }

    btnCompare.disabled = true;
    btnCompare.textContent = "Đang chạy so sánh...";
    try {
      const data = await api.compareAllocation(alpha, { signal });
      clear(compareOutput);

      const results = Array.isArray(data?.results) ? data.results : [];
      const summaryRows = results.map((entry) => {
        const m = entry.proposal?.metrics || {};
        const fmt = (v) => (typeof v === "number" && Number.isFinite(v) ? v.toFixed(4) : "—");
        return el(
          "tr",
          {},
          el("td", {}, el("strong", {}, `Phương án ${entry.algorithm}`)),
          el("td", { className: "tabular-nums" }, fmt(m.E)),
          el("td", { className: "tabular-nums" }, fmt(m.F)),
          el("td", { className: "tabular-nums" }, fmt(m.G)),
          el("td", { className: "tabular-nums" }, entry.algorithm === "C" ? fmt(m.J) : "—"),
          el("td", { className: "tabular-nums" }, formatNumberVN(entry.proposal?.lines?.length || 0)),
          el("td", {}, entry.error || entry.metadata?.solver_status || "Hoàn tất"),
        );
      });

      compareOutput.appendChild(
        createAlert(
          "info",
          `Kết quả so sánh chỉ đọc (Chụp lúc ${formatDateTimeVN(data?.snapshot?.as_of)})`,
          "Chế độ so sánh không giữ kho và không tạo cam kết. Để phê duyệt chính thức, hãy tạo phương án đề xuất ở mục bên dưới.",
        ),
      );

      compareOutput.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("caption", {}, `Bảng đối chiếu chỉ số A / B / C (α = ${alpha} áp dụng cho C)`),
            el(
              "thead",
              {},
              el("tr", {}, el("th", {}, "Thuật toán"), el("th", {}, "E (Đáp ứng đủ)"), el("th", {}, "F (Công bằng)"), el("th", {}, "G (TB lấp đầy)"), el("th", {}, "J (Mục tiêu C)"), el("th", {}, "Số dòng"), el("th", {}, "Trạng thái"))),
            el("tbody", {}, summaryRows),
          ),
        ),
      );

      for (const entry of results) {
        if (entry.error) {
          compareOutput.appendChild(createAlert("warning", `Phương án ${entry.algorithm} gặp lỗi`, entry.error));
          continue;
        }
        const perTypeEntries = Object.entries(entry.analysis?.per_type || {});
        const typeRows = perTypeEntries.map(([id, v]) =>
          el(
            "tr",
            {},
            el("td", {}, tItem(id)),
            el("td", {}, tUnit(v.unit)),
            el("td", { className: "tabular-nums" }, formatNumberVN(v.supply)),
            el("td", { className: "tabular-nums" }, formatNumberVN(v.demand)),
            el("td", { className: "tabular-nums" }, formatNumberVN(v.allocated)),
            el("td", { className: "tabular-nums" }, formatNumberVN(v.shortage)),
          ),
        );

        compareOutput.appendChild(
          el(
            "details",
            { className: "sub-card" },
            el("summary", { style: "cursor:pointer; font-weight:700;" }, `Chi tiết phân bổ theo loại vật phẩm — Phương án ${entry.algorithm}`),
            typeRows.length
              ? el(
                  "div",
                  { className: "table-wrap", style: "margin-top: 10px;" },
                  el(
                    "table",
                    { className: "data-table" },
                    el("thead", {}, el("tr", {}, el("th", {}, "Vật phẩm"), el("th", {}, "Đơn vị"), el("th", {}, "Cung"), el("th", {}, "Nhu cầu"), el("th", {}, "Đề xuất"), el("th", {}, "Còn thiếu"))),
                    el("tbody", {}, typeRows),
                  ),
                )
              : el("p", { className: "small muted", style: "margin-top: 8px;" }, "Không có dữ liệu phân bổ."),
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      bannerBox.appendChild(createAlert("danger", "So sánh không thành công", formatApiErrorVi(err)));
    } finally {
      btnCompare.disabled = false;
      btnCompare.textContent = "So sánh A / B / C (Chỉ đọc)";
    }
  });

  btnCreateRun.addEventListener("click", async () => {
    clear(bannerBox);
    const algorithm = algoSelect.value;
    const payload = { algorithm, alpha: null };
    if (algorithm === "C") {
      const a = Number(runAlphaInput.value);
      if (!Number.isFinite(a) || a < 0 || a > 1) {
        bannerBox.appendChild(createAlert("danger", null, "Tham số α cho phương án C phải từ 0 đến 1."));
        return;
      }
      payload.alpha = a;
    }

    btnCreateRun.disabled = true;
    btnCreateRun.textContent = "Đang tạo đề xuất...";
    try {
      const created = await api.createRun(payload, { signal });
      bannerBox.appendChild(
        createAlert(
          created.status === "PROPOSED" ? "success" : "info",
          `Đợt #${created.id} (Phương án ${created.algorithm}) · ${getStatusLabel("run", created.status)}`,
          created.status === "PROPOSED"
            ? "Đã tạo đề xuất mới (chưa giữ kho). Bạn có thể xem chi tiết và bấm Phê duyệt ở bảng bên dưới."
            : "Hệ thống trả về đợt phân bổ đã tồn tại trên cùng cấu hình.",
        ),
      );
      await loadRuns();
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      bannerBox.appendChild(createAlert("danger", "Không tạo được đề xuất", formatApiErrorVi(err)));
    } finally {
      btnCreateRun.disabled = false;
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
            description: "Hãy chạy so sánh hoặc tạo phương án đề xuất ở phần trên.",
          }),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        list.map((r) => {
          const m = r.proposal?.metrics || {};
          const metricStr = ["E", "F", "G", "J"]
            .filter((k) => typeof m[k] === "number" && Number.isFinite(m[k]))
            .map((k) => `${k}=${m[k].toFixed(3)}`)
            .join(" · ");

          const btnContext = el(
            "button",
            {
              type: "button",
              className: "btn btn-secondary btn-sm",
              onClick: async () => {
                clear(bannerBox);
                try {
                  const ctx = await api.getRunContext(r.id, { signal });
                  const cfg = ctx?.config || {};
                  const snap = ctx?.snapshot || {};
                  const lotMap = new Map((snap.items || []).map((it) => [it.lot_id, it]));
                  const reqMap = new Map((snap.requests || []).map((rq) => [rq.request_line_id, rq]));
                  const lines = r.proposal?.lines || [];
                  const alphaText = cfg.alpha !== undefined && cfg.alpha !== null ? String(cfg.alpha) : "—";

                  const detailBody = el(
                    "div",
                    { className: "stack" },
                    el(
                      "p",
                      { className: "small muted", style: "margin:0" },
                      `Phương án ${r.algorithm} · ${getStatusLabel("run", r.status)} · α: ${alphaText} · Ảnh chụp kho: ${formatDateTimeVN(snap.as_of)} (${(snap.items || []).length} lô, ${(snap.requests || []).length} dòng nhu cầu)`,
                    ),
                  );

                  if (lines.length > 0) {
                    const pRows = lines.map((l) => {
                      const lot = lotMap.get(l.lot_id);
                      const req = reqMap.get(l.request_line_id);
                      const lotMeta = lot
                        ? `${tItemWithSubtype(lot.item_type_id, lot.subtype)} · ${tCondition(lot.condition)} · ${formatAttributesVi(lot.attributes, { emptyText: "" })}`
                        : "";
                      const reqMeta = req
                        ? `Phiếu #${req.request_id} · cần ${req.quantity} · tối thiểu ${tCondition(req.min_condition)}`
                        : "";
                      return el(
                        "tr",
                        {},
                        el("td", {}, el("strong", {}, `Lô #${l.lot_id}`), lotMeta ? el("div", { className: "small muted" }, lotMeta) : null),
                        el("td", {}, el("strong", {}, `Nhu cầu #${l.request_line_id}`), reqMeta ? el("div", { className: "small muted" }, reqMeta) : null),
                        el("td", { className: "tabular-nums" }, formatNumberVN(l.quantity)),
                      );
                    });
                    detailBody.appendChild(
                      el(
                        "div",
                        { className: "table-wrap" },
                        el(
                          "table",
                          { className: "data-table" },
                          el("caption", {}, "Các dòng đề xuất phân bổ"),
                          el("thead", {}, el("tr", {}, el("th", {}, "Lô nguồn cung"), el("th", {}, "Dòng nhu cầu"), el("th", {}, "Số lượng đề xuất"))),
                          el("tbody", {}, pRows),
                        ),
                      ),
                    );
                  } else {
                    detailBody.appendChild(el("p", { className: "small muted", style: "margin:0" }, "Phương án này không có dòng phân bổ nào."));
                  }

                  const analysis = ctx?.analysis;
                  if (analysis && Array.isArray(analysis.demand_lines) && analysis.demand_lines.length > 0) {
                    const dRows = analysis.demand_lines.map((d) =>
                      el(
                        "tr",
                        {},
                        el("td", {}, `Yêu cầu #${d.request_id} / Dòng #${d.request_line_id}`),
                        el("td", {}, `${tItem(d.item_type_id)} (${tUnit(d.unit)})`),
                        el("td", { className: "tabular-nums" }, `${d.allocated} / ${d.requested} (còn thiếu ${d.remaining})`),
                        el("td", { className: "small" }, d.reason ? tReason(d.reason) : "—"),
                      ),
                    );
                    detailBody.appendChild(
                      el(
                        "div",
                        { className: "table-wrap" },
                        el(
                          "table",
                          { className: "data-table" },
                          el("caption", {}, "Phân tích đáp ứng nhu cầu & phần còn thiếu"),
                          el("thead", {}, el("tr", {}, el("th", {}, "Dòng nhu cầu"), el("th", {}, "Vật phẩm"), el("th", {}, "Đề xuất / Cần"), el("th", {}, "Lý do / Trạng thái"))),
                          el("tbody", {}, dRows),
                        ),
                      ),
                    );
                  } else {
                    detailBody.appendChild(el("p", { className: "small muted", style: "margin:0" }, "Chưa có dữ liệu phân tích nhu cầu chi tiết."));
                  }

                  if (analysis && Array.isArray(analysis.supply_lots) && analysis.supply_lots.length > 0) {
                    const sRows = analysis.supply_lots.map((s) =>
                      el(
                        "tr",
                        {},
                        el("td", {}, `Lô #${s.lot_id}`),
                        el("td", {}, `${tItem(s.item_type_id)} (${tUnit(s.unit)})`),
                        el("td", { className: "tabular-nums" }, formatNumberVN(s.available)),
                        el("td", { className: "tabular-nums" }, formatNumberVN(s.allocated)),
                        el("td", { className: "tabular-nums" }, formatNumberVN(s.unallocated)),
                      ),
                    );
                    detailBody.appendChild(
                      el(
                        "div",
                        { className: "table-wrap" },
                        el(
                          "table",
                          { className: "data-table" },
                          el("caption", {}, "Phân tích sử dụng nguồn cung & tồn dư chưa phân bổ"),
                          el("thead", {}, el("tr", {}, el("th", {}, "Lô nguồn cung"), el("th", {}, "Vật phẩm"), el("th", {}, "Sẵn sàng"), el("th", {}, "Đề xuất dùng"), el("th", {}, "Chưa phân bổ"))),
                          el("tbody", {}, sRows),
                        ),
                      ),
                    );
                  }

                  createDetailModal({
                    title: `Chi tiết đề xuất Đợt #${r.id} (Phương án ${r.algorithm})`,
                    bodyNode: detailBody,
                    size: "lg",
                    signal,
                  });
                } catch (err) {
                  bannerBox.appendChild(createAlert("danger", null, formatApiErrorVi(err, "Không tải được chi tiết đợt phân bổ.")));
                }
              },
            },
            "Chi tiết",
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
                        `Hệ thống sẽ kiểm chứng độc lập, đối chiếu lại tồn kho thực tế và tạo ${r.proposal?.lines?.length || 0} cam kết giữ hàng.`,
                      ),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Ghi chú quyết định"), reasonInput),
                    ),
                    onConfirm: async ({ close }) => {
                      await api.decideRun(r.id, { decision: "APPROVED", reason: reasonInput.value }, { signal });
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
                    onConfirm: async ({ close }) => {
                      await api.decideRun(r.id, { decision: "REJECTED", reason: reasonInput.value }, { signal });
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
            el("td", { className: "small tabular-nums" }, metricStr || "—"),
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

  loadRuns();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Điều phối phân bổ A / B / C",
      "So sánh các phương án trên cùng ảnh chụp dữ liệu, tạo đề xuất (chưa giữ kho) và phê duyệt chính thức sau kiểm chứng độc lập.",
    ),
    bannerBox,
    el(
      "section",
      { className: "card stack" },
      el("h2", {}, "1. So sánh phương án A / B / C (Chỉ đọc)"),
      el(
        "div",
        { className: "inline-row" },
        el("label", { className: "field-label", for: "alloc-alpha" }, "Tham số α cho C (0..1):"),
        alphaInput,
        btnCompare,
      ),
      compareOutput,
    ),
    el(
      "section",
      { className: "card stack" },
      el("h2", {}, "2. Tạo phương án đề xuất mới (Chưa giữ kho)"),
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
    el("section", { className: "card stack" }, el("h2", {}, "3. Danh sách đề xuất & Phê duyệt chính thức"), runsHost),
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
            el("td", {}, el("strong", {}, `#${r.commitment_id}`), el("div", { className: "small muted" }, `Đợt #${r.run_id} · Lô #${r.lot_id} · Nhu cầu #${r.request_line_id}`)),
            el("td", {}, el("strong", {}, itemLabel)),
            el(
              "td",
              { className: "tabular-nums" },
              `Đã ghép: ${r.quantity} · Đã nhận: ${r.received_quantity} · Đã hủy: ${r.cancelled_quantity} · Đang giữ: ${r.reserved_quantity}`,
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
      "Đối soát toàn vẹn dữ liệu (Chỉ đọc)",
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
