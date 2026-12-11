/**
 * Giao diện Người nhận hỗ trợ (Recipient) — G1-01/02/03 + G4/G2/G6.
 * Việt hóa hoàn toàn, dùng thuật ngữ "Điểm yêu cầu vật phẩm" (tách biệt với lượt hỗ trợ AI),
 * truyền signal vào tất cả modal và dùng trạng thái rỗng có minh họa SVG.
 */
import { api, ApiError } from "./api-client.js";
import {
  announce,
  clear,
  clearHandoverIntent,
  createAlert,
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
import { deriveCommitmentStatus, getStatusLabel, renderStatusBadge } from "./status.js";
import { createAiDraftAssistant, createLineEditorCard, renderCatalogExplorer } from "./catalog-ai-widgets.js";
import { formatApiErrorVi, tItem, tItemWithSubtype } from "./i18n-vi.js";
import { createAiAllowanceCard, renderNoticesView, renderOwnerReasonsView } from "./phase2-views.js";
import { renderHandoverProgressBar, renderRecipientQuotaBars } from "./analytics-charts.js";

function pageHeader(title, subtitle, actions = []) {
  return el(
    "div",
    { className: "page-header" },
    el("div", {}, el("h1", {}, title), subtitle ? el("p", { className: "muted prose-limit", style: "margin:0" }, subtitle) : null),
    actions.length ? el("div", { className: "page-header-actions" }, actions) : null,
  );
}

function renderTokenCards(t) {
  const barNode = renderRecipientQuotaBars(t);
  return el(
    "div",
    { className: "stack" },
    barNode,
    el(
      "div",
      { className: "grid-4" },
    [
      ["Điểm yêu cầu trong tháng", t.allowance, `Kỳ ${t.period || "hiện tại"}`],
      ["Điểm còn lại", t.available, "Có thể dùng để gửi yêu cầu mới"],
      ["Điểm đang tạm giữ", t.held, "Đang chờ duyệt hoặc chờ trao nhận"],
      ["Điểm đã sử dụng", t.used, "Tính theo số lượng đã xác nhận nhận"],
    ].map(([label, val, note]) =>
      el(
        "article",
        { className: "card kpi-card" },
        el("div", { className: "kpi-label" }, label),
        el("div", { className: "kpi-value tabular-nums" }, formatNumberVN(val)),
        el("div", { className: "kpi-note" }, note),
      ),
    ),
    ),
  );
}

/* ==================== 1. RECIPIENT DASHBOARD ==================== */
function renderRecipientDashboard({ user, signal }) {
  const tokenHost = el("section", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải điểm yêu cầu vật phẩm..."));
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
      tokenHost.appendChild(createAlert("warning", "Chưa tải được điểm yêu cầu vật phẩm", formatApiErrorVi(err, "Chính sách hạn mức có thể chưa được kích hoạt.")));
    });

  api
    .listRequests({ signal })
    .then((items) => {
      clear(requestsHost);
      requestsHost.appendChild(el("h2", {}, "Phiếu yêu cầu gần đây"));
      const forms = Array.isArray(items) ? items : [];
      if (forms.length === 0) {
        requestsHost.appendChild(
          createEmptyState({
            title: "Bạn chưa có phiếu yêu cầu hỗ trợ nào",
            description: "Hãy tạo phiếu nhu cầu với các món đồ bạn thực sự cần — không cần nộp ảnh chứng minh hoàn cảnh.",
            actionNode: el("a", { className: "btn btn-primary", href: "#/recipient/requests/new" }, "+ Tạo phiếu yêu cầu đầu tiên"),
          }),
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
            el("td", {}, el("div", { className: "meta-lines" }, el("strong", {}, `Phiếu #${f.id}`), el("span", { className: "small muted" }, `Phiên bản ${f.revision}`))),
            el("td", {}, f.purpose),
            el("td", {}, renderStatusBadge("recipient_form", f.status)),
            el("td", {}, formatDateTimeVN(f.updated_at)),
            el("td", {}, el("a", { className: "btn btn-secondary btn-sm", href: "#/recipient/requests" }, "Xem phiếu")),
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
      requestsHost.appendChild(createAlert("danger", "Không tải được danh sách phiếu", formatApiErrorVi(err)));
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
    createAiAllowanceCard({ signal }),
    requestsHost,
  );
}

/* ==================== 2. CREATE / EDIT REQUEST FORM ==================== */
export function renderRecipientFormEditor({ editId = null, signal }) {
  const feedbackBox = el("div", { className: "stack" });
  const formHost = el("div", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải danh mục vật phẩm..."));

  let catalogItems = [];
  let requestSafetyYes = [];
  let lineCards = [];

  Promise.all([
    api.getCatalog("", { signal }),
    editId ? api.getRequest(editId, { signal }) : Promise.resolve(null),
  ])
    .then(([catData, existingForm]) => {
      catalogItems = Array.isArray(catData?.items) ? catData.items : [];
      requestSafetyYes = Array.isArray(catData?.request_safety_yes) ? catData.request_safety_yes : [];
      clear(formHost);

      if (catData?.policy_status && catData.policy_status !== "ACTIVE") {
        formHost.appendChild(
          createAlert(
            "warning",
            "Chính sách hạn mức đang ở chế độ dự thảo",
            "Bạn có thể lưu bản nháp trước; thao tác gửi duyệt sẽ hoạt động khi chính sách hạn mức được kích hoạt.",
          ),
        );
      }

      const purposeInput = el("textarea", {
        id: "req-purpose",
        className: "textarea",
        rows: "2",
        maxlength: "1000",
        required: true,
        placeholder: "Ví dụ: Cần vở ghi chép và balo học sinh cho học kỳ mới...",
        value: existingForm?.purpose || "",
      });

      const linesContainer = el("div", { className: "stack" });
      const estimateBanner = el("div", { className: "sub-card small" }, "Ước tính điểm yêu cầu vật phẩm: 0 điểm (mức chính thức do máy chủ tính khi gửi duyệt).");

      function updateEstimate() {
        const total = lineCards.reduce((sum, c) => sum + c.getEstimatedTokens(), 0);
        estimateBanner.textContent = `Ước tính điểm yêu cầu vật phẩm: ${formatNumberVN(total)} điểm (máy chủ sẽ kiểm tra hạn mức tháng và giới hạn theo nhóm vật phẩm khi bạn bấm Gửi duyệt).`;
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
          signal,
          onChange: updateEstimate,
          onRemove: (targetCard) => {
            if (lineCards.length <= 1) {
              clear(feedbackBox);
              feedbackBox.appendChild(createAlert("warning", null, "Phiếu yêu cầu cần có ít nhất 1 vật phẩm."));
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
              "Đã điền bản nháp AI vào biểu mẫu nhu cầu",
              "Hãy kiểm tra lại mục đích sử dụng, số lượng và yêu cầu thuộc tính trước khi lưu.",
            ),
          );
        },
      });

      const addLineBtn = el("button", { type: "button", className: "btn btn-secondary", onClick: () => addLine(null) }, "+ Thêm vật phẩm cần hỗ trợ");
      const saveBtn = el("button", { type: "submit", className: "btn btn-primary" }, editId ? "Lưu chỉnh sửa phiếu" : "Lưu bản nháp");

      const form = el(
        "form",
        { className: "stack", novalidate: true },
        el(
          "section",
          { className: "card field" },
          el("label", { className: "field-label", for: "req-purpose" }, "Mục đích sử dụng *"),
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
          feedbackBox.appendChild(createAlert("danger", "Thông tin vật phẩm chưa hợp lệ", valErr.message));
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
          feedbackBox.appendChild(createAlert("danger", "Không lưu được phiếu", formatApiErrorVi(err)));
        } finally {
          saveBtn.disabled = false;
          saveBtn.textContent = editId ? "Lưu chỉnh sửa phiếu" : "Lưu bản nháp";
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
      formHost.appendChild(createAlert("danger", "Không tải được biểu mẫu", formatApiErrorVi(err)));
    });

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      editId ? `Chỉnh sửa phiếu yêu cầu #${editId}` : "Tạo phiếu yêu cầu hỗ trợ mới",
      "Mỗi vật phẩm độc lập; bạn không cần chờ có sẵn hàng trong kho để gửi nhu cầu và không cần nộp ảnh chứng minh hoàn cảnh.",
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
          createEmptyState({
            title: "Bạn chưa có phiếu yêu cầu nào",
            description: "Tạo phiếu mới để gửi các vật phẩm bạn đang cần hỗ trợ.",
            actionNode: el("a", { className: "btn btn-primary", href: "#/recipient/requests/new" }, "+ Tạo phiếu yêu cầu"),
          }),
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
                    confirmLabel: "Xác nhận gửi & tạm giữ điểm",
                    confirmUnsaved: false,
                    signal,
                    bodyNode: el(
                      "p",
                      { style: "margin:0" },
                      "Hệ thống sẽ kiểm tra điều kiện hợp lệ, tạm giữ điểm yêu cầu vật phẩm tương ứng và chạy kiểm tra tự động. Nếu đạt hết điều kiện, phiếu sẽ vào hàng chờ phân bổ ngay.",
                    ),
                    onConfirm: async ({ close }) => {
                      let updated; try { updated = await api.submitRequest(f.id, { signal }); } catch (err) { throw new Error(formatApiErrorVi(err)); }
                      close();
                      clear(bannerBox);
                      const msg =
                        updated.status === "APPROVED"
                          ? `Phiếu #${f.id} đã được duyệt tự động và đưa vào hàng chờ phân bổ.`
                          : `Phiếu #${f.id} hiện ở trạng thái: ${getStatusLabel("recipient_form", updated.status)}.`;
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
                    let updated; try { updated = await api.submitRequest(f.id, { signal }); } catch (err) { throw new Error(formatApiErrorVi(err)); }
                    bannerBox.appendChild(createAlert("info", null, `Trạng thái mới của phiếu #${f.id}: ${getStatusLabel("recipient_form", updated.status)}.`));
                    await loadRequests();
                  } catch (err) {
                    bannerBox.appendChild(createAlert("warning", null, formatApiErrorVi(err, "Chưa thể thử lại lúc này.")));
                  }
                },
              },
              "Thử gửi lại",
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
                      ? "Với phiếu đã duyệt vào hàng chờ, hệ thống chỉ hủy phần số lượng chưa được ghép và hoàn lại điểm yêu cầu vật phẩm tương ứng; các lượt đã ghép vẫn giữ nguyên."
                      : "Phiếu sẽ bị hủy và hoàn lại toàn bộ điểm yêu cầu vật phẩm đang tạm giữ (nếu có).";
                  createModal({
                    title: `Hủy phiếu yêu cầu #${f.id}?`,
                    confirmLabel: "Xác nhận hủy",
                    confirmClass: "btn-danger",
                    confirmUnsaved: false,
                    signal,
                    bodyNode: el("p", { style: "margin:0" }, warnText),
                    onConfirm: async ({ close }) => {
                      let after; try { after = await api.cancelRequest(f.id, { signal }); } catch (err) { throw new Error(formatApiErrorVi(err)); }
                      close();
                      clear(bannerBox);
                      bannerBox.appendChild(
                        createAlert(
                          "info",
                          `Đã xử lý hủy trên phiếu #${f.id}`,
                          `Trạng thái hiện tại: ${getStatusLabel("recipient_form", after.status)}.`,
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
            el("td", {}, `Vật phẩm ${l.line_order}`),
            el("td", {}, el("strong", {}, tItemWithSubtype(l.item_type_id, l.subtype))),
            el("td", {}, renderStatusBadge("condition", l.min_condition)),
            el("td", { className: "tabular-nums" }, `${l.token_cost} điểm/đv`),
            el(
              "td",
              { className: "tabular-nums small" },
              el(
                "div",
                { className: "meta-lines" },
                el("span", {}, `Cần: ${l.quantity}`),
                el("span", {}, `Duyệt: ${l.approved_quantity}`),
                el("span", {}, `Đã ghép: ${l.reserved_quantity}`),
                el("span", {}, `Đã nhận: ${l.received_quantity}`),
                el("span", {}, `Còn thiếu: ${l.remaining_quantity}`),
              ),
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
              el("div", { className: "inline-row" }, el("strong", {}, `Phiếu #${f.id}`), el("span", { className: "badge" }, `Phiên bản ${f.revision}`), renderStatusBadge("recipient_form", f.status)),
              el("div", { className: "inline-row" }, actions),
            ),
            el("p", { style: "margin:0" }, el("strong", {}, "Mục đích: "), f.purpose),
            el(
              "div",
              { className: "small muted meta-lines" },
              el("span", {}, `Tạo lúc: ${formatDateTimeVN(f.created_at)}`),
              f.approved_at ? el("span", {}, `Duyệt lúc: ${formatDateTimeVN(f.approved_at)}`) : null,
            ),
            el(
              "div",
              { className: "table-wrap" },
              el(
                "table",
                { className: "data-table" },
                el("thead", {}, el("tr", {}, el("th", {}, "Mục"), el("th", {}, "Vật phẩm"), el("th", {}, "Tình trạng tối thiểu"), el("th", {}, "Mức điểm"), el("th", {}, "Tiến độ số lượng"))),
                el("tbody", {}, lineRows),
              ),
            ),
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được danh sách phiếu", formatApiErrorVi(err)));
    }
  }

  loadRequests();

  return el(
    "div",
    { className: "stack" },
    pageHeader("Phiếu yêu cầu hỗ trợ của tôi", "Theo dõi trạng thái xét duyệt và lượng còn thiếu theo từng vật phẩm.", [
      el("a", { className: "btn btn-primary", href: "#/recipient/requests/new" }, "+ Tạo phiếu mới"),
    ]),
    bannerBox,
    listHost,
  );
}

/* ==================== 4. RECIPIENT TOKENS (ĐIỂM YÊU CẦU VẬT PHẨM) ==================== */
function renderRecipientTokens({ signal }) {
  const host = el("div", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải dữ liệu điểm yêu cầu vật phẩm..."));

  api
    .getTokens({ signal })
    .then((t) => {
      clear(host);
      host.appendChild(renderTokenCards(t));
      host.appendChild(
        el(
          "section",
          { className: "card stack" },
          el("h2", {}, "Cách tính Điểm yêu cầu vật phẩm"),
          el(
            "ul",
            { style: "margin:0; padding-left: 20px;" },
            el("li", {}, "Điểm yêu cầu vật phẩm là hạn mức hỗ trợ theo tháng dành cho từng cá nhân (không phải tiền tệ và hoàn toàn tách biệt với lượt hỗ trợ AI)."),
            el("li", {}, "Khi bạn gửi phiếu hợp lệ, số điểm tương ứng được tạm giữ; chỉ khi bạn xác nhận đã nhận đồ trực tuyến thì điểm mới tính là đã sử dụng."),
            el("li", {}, "Nếu phiếu không được duyệt hoặc bạn hủy phần nhu cầu chưa được ghép, điểm tạm giữ sẽ được hoàn lại về số dư khả dụng."),
          ),
        ),
      );
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(host);
      host.appendChild(createAlert("danger", "Không tải được thông tin điểm yêu cầu", formatApiErrorVi(err)));
    });

  return el(
    "div",
    { className: "stack" },
    pageHeader("Điểm yêu cầu vật phẩm & Lượt hỗ trợ AI", "Điểm yêu cầu vật phẩm tách biệt hoàn toàn với lượt gọi trợ lý AI điền nháp."),
    host,
    createAiAllowanceCard({ signal }),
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
          createEmptyState({
            title: "Chưa có kết quả phân bổ nào",
            description: "Khi nhu cầu của bạn được ghép với nguồn cung phù hợp, thông tin trao nhận sẽ hiển thị tại đây.",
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
                    title: `Xác nhận đã nhận đồ — Cam kết #${r.commitment_id}`,
                    confirmLabel: isReplay ? "Đối soát / Thử lại yêu cầu cũ" : "Xác nhận đã nhận",
                    signal,
                    bodyNode: el(
                      "div",
                      { className: "stack" },
                      isReplay
                        ? createAlert(
                            "warning",
                            "Yêu cầu nhận đồ trước chưa rõ kết quả",
                            `Hệ thống khóa cố định số lượng gốc (${existingIntent.payload.quantity}) để tránh ghi nhận trùng. Bấm xác nhận để gửi lại đúng yêu cầu cũ.`,
                          )
                        : null,
                      el(
                        "p",
                        { style: "margin:0" },
                        isReplay
                          ? `Đang đối soát lại yêu cầu nhận ${formatNumberVN(existingIntent.payload.quantity)} ${itemLabel} (số lượng còn giữ hiện tại: ${formatNumberVN(r.reserved_quantity)}).`
                          : `Bạn có thể xác nhận nhận một phần hoặc toàn bộ (từ 1 đến ${formatNumberVN(r.reserved_quantity)} ${itemLabel}). Hệ thống sẽ ghi nhận điểm đã sử dụng đúng theo số lượng thực nhận.`,
                      ),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Số lượng đã nhận *"), qtyInput),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Ghi chú tiếp nhận"), reasonInput),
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
                          lockModalForReplay("Đối soát / Thử lại yêu cầu cũ");
                        } else {
                          clearHandoverIntent(scopeKey);
                        }
                        throw err;
                      }
                      clear(bannerBox);
                      bannerBox.appendChild(
                        createAlert("success", null, `Đã xác nhận nhận ${intent.payload.quantity} ${itemLabel} trên cam kết #${r.commitment_id}.`),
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
            actionCell.textContent = "Đã hoàn tất";
          } else {
            actionCell.textContent = "Chờ người quyên góp báo sẵn sàng";
          }

          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${r.commitment_id}`), el("div", { className: "small muted meta-lines" }, el("span", {}, `Đợt #${r.run_id}`), el("span", {}, `Dòng yêu cầu #${r.request_line_id}`))),
            el("td", {}, el("strong", {}, itemLabel)),
            el(
              "td",
              { className: "tabular-nums" },
              el("div", { className: "meta-lines small" }, el("span", {}, `Đã ghép: ${r.quantity}`), el("span", {}, `Đã nhận: ${r.received_quantity}`), el("span", {}, `Đã hủy: ${r.cancelled_quantity}`), el("span", {}, `Đang giữ: ${r.reserved_quantity}`)),
              renderHandoverProgressBar(r),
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
              el("tr", {}, el("th", {}, "Cam kết"), el("th", {}, "Vật phẩm"), el("th", {}, "Tiến độ số lượng"), el("th", {}, "Trạng thái"), el("th", {}, "Thao tác"))),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được kết quả", formatApiErrorVi(err)));
    }
  }

  loadResults();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Kết quả & Xác nhận tiếp nhận",
      "Hệ thống bảo mật thông tin liên hệ cá nhân giữa hai bên. Khi người quyên góp đã báo sẵn sàng, bạn có thể xác nhận nhận một phần hoặc toàn bộ.",
    ),
    bannerBox,
    listHost,
  );
}

export function renderRecipientView(route, { user, signal, queryParams = null }) {
  if (route === "dashboard") return renderRecipientDashboard({ user, signal });
  if (route === "catalog") {
    return el(
      "div",
      { className: "stack" },
      pageHeader(
        "Danh mục 34 loại vật phẩm chuẩn",
        "Danh mục cho biết các loại vật phẩm và thuộc tính được hỗ trợ tiếp nhận yêu cầu, không phản ánh số lượng đang có trong kho.",
        [el("a", { className: "btn btn-primary", href: "#/recipient/requests/new" }, "+ Tạo phiếu yêu cầu")],
      ),
      renderCatalogExplorer({ signal, allowModeSwitch: true, initialCategory: queryParams?.get?.("category") || null, defaultMode: "request" }),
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
  if (route === "notices") return renderNoticesView({ signal });
  if (route === "reasons") return renderOwnerReasonsView({ signal });
  return el("section", { className: "card" }, el("h1", {}, "Không tìm thấy trang"), el("p", { className: "muted" }, "Đường dẫn không hợp lệ."));
}
