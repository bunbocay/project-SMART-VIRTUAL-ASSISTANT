/**
 * Tra cứu 34 loại vật phẩm chuẩn, Bộ tạo dòng vật phẩm động (D2-01..D2-04) & Trợ lý AI/Thủ công (D2-09).
 * - Đọc nhãn & quy tắc từ GET /api/v3/phase2/catalog/presentation (fallback cấu trúc RC1 khi chưa mount).
 * - Gợi ý alias G2: từ không dấu/mơ hồ chỉ gợi ý & hỏi xác nhận, không tự ép loại/phân loại; món chưa hỗ trợ báo rõ.
 * - Quy tắc động D2-03 (balo Donor actual vs Recipient min) & D2-04 (ADULT/CHILD trên 6 loại quần áo, PENCIL/WOOD).
 * - Đổi lựa chọn điều khiển gây thừa giá trị cũ -> hỏi xác nhận trước khi xóa & lược bỏ khỏi payload.
 * - Chuyển qua lại giữa Trợ lý AI và Nhập thủ công luôn giữ nguyên bản nháp; xử lý 429/503 và hiển thị Lượt hỗ trợ AI tách biệt.
 * - Giữ nguyên guard chống stale async (R03) và tuyệt đối không mặc định Có (YES) cho trường an toàn.
 */
import { api, ApiError, isPhase2UnavailableError } from "./api-client.js";
import { announce, clear, createAlert, createEmptyState, createModal, el, formatNumberVN, parseStrictInt } from "./dom.js";
import {
  formatApiErrorVi,
  tAttrKey,
  tCategory,
  tEnumValue,
  tItem,
  tKind,
  tOperator,
  tSubtype,
  tUnit,
  translateFieldPath,
} from "./i18n-vi.js";
import {
  CATALOG_REFERENCE_DISCLAIMER,
  createCatalogItemCard,
  createVisualInspectorPanel,
} from "./catalog-visuals.js";
import {
  findStaleFieldKeys,
  formatAiAllowanceLabel,
  generateOperationKey,
  getActivePresentation,
  getFieldVisibility,
  resolveAliasHint,
  stripForbiddenFields,
  syncPhase2Presentation,
  validateBackpackSizeCapacity,
  validateConditionalLine,
} from "./phase2-rules.js";

const VALID_CATALOG_CATEGORIES = new Set([
  "ALL",
  "SCHOOL_SUPPLIES",
  "CLOTHING",
  "PACKAGED_FOOD",
  "BEVERAGE",
  "OTHER",
]);

export function renderCatalogExplorer({
  signal,
  allowModeSwitch = true,
  initialCategory = null,
  defaultMode = "donation",
}) {
  const searchInput = el("input", {
    id: "catalog-search-input",
    type: "search",
    className: "input",
    placeholder: "Tìm tên vật phẩm hoặc cách gọi địa phương: cục gôm, cuốn tập, mì tôm, balo học sinh...",
  });

  const policyBox = el("div", { className: "stack" });
  const aliasHintBox = el("div", { className: "stack" });
  const categoryBar = el("div", { className: "catalog-category-bar", role: "group", "aria-label": "Lọc theo nhóm vật phẩm" });
  const resultsBox = el("div", { className: "stack" });

  let activeController = null;
  let catalogLoadSeq = 0;
  let allFetchedItems = [];
  let activeSearchQuery = "";
  const normalizedInitCat = String(initialCategory || "ALL").trim().toUpperCase();
  let selectedCategory = VALID_CATALOG_CATEGORIES.has(normalizedInitCat) ? normalizedInitCat : "ALL";
  const initialRoleMode = defaultMode === "request" ? "request" : "donation";

  const CATEGORIES = [
    ["ALL", "Tất cả"],
    ["SCHOOL_SUPPLIES", tCategory("SCHOOL_SUPPLIES")],
    ["CLOTHING", tCategory("CLOTHING")],
    ["PACKAGED_FOOD", tCategory("PACKAGED_FOOD")],
    ["BEVERAGE", tCategory("BEVERAGE")],
    ["OTHER", tCategory("OTHER")],
  ];

  function setBodyModalLock(locked) {
    if (typeof document !== "undefined" && document.body && document.body.classList) {
      document.body.classList.toggle("modal-scroll-lock", Boolean(locked));
    }
  }

  if (signal && typeof signal.addEventListener === "function") {
    signal.addEventListener("abort", () => {
      if (activeController) activeController.abort();
      setBodyModalLock(false);
    }, { once: true });
  }

  function syncCategoryButtons() {
    for (const btn of catButtons) {
      const active = btn.dataset.catCode === selectedCategory;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
    }
  }

  const catButtons = CATEGORIES.map(([code, label]) => {
    const btn = el(
      "button",
      {
        type: "button",
        className: code === selectedCategory ? "catalog-cat-btn is-active" : "catalog-cat-btn",
        "aria-pressed": String(code === selectedCategory),
        dataset: { catCode: code },
      },
      label,
    );
    btn.addEventListener("click", () => {
      selectedCategory = code;
      syncCategoryButtons();
      renderFilteredItems();
    });
    return btn;
  });
  categoryBar.append(...catButtons);

  function openItemDetailModal(item, initialSubtype = null) {
    const modalBody = el("div", { className: "stack" });
    setBodyModalLock(true);

    const modalController = new AbortController();
    let reqController = null;
    let modalSeq = 0;
    let currentMode = initialRoleMode;
    let currentSubtype = initialSubtype;
    let closed = false;

    const cleanupModal = () => {
      if (closed) return;
      closed = true;
      modalSeq++;
      if (reqController) {
        reqController.abort();
        reqController = null;
      }
      modalController.abort();
      setBodyModalLock(false);
    };

    if (signal && typeof signal.addEventListener === "function") {
      signal.addEventListener("abort", cleanupModal, { once: true });
    }

    async function loadSpecIntoModal(viewMode, activeSub) {
      if (closed) return;
      currentMode = viewMode === "request" ? "request" : "donation";
      currentSubtype = activeSub;
      if (reqController) reqController.abort();
      reqController = new AbortController();
      const localSignal = reqController.signal;
      const seq = ++modalSeq;

      clear(modalBody);
      modalBody.appendChild(
        el(
          "div",
          { className: "sub-card", role: "status" },
          el(
            "p",
            { className: "muted", style: "margin:0" },
            `Đang tải ${currentMode === "request" ? "điều kiện yêu cầu" : "thông tin quyên góp"} của ${tItem(item.id)}...`,
          ),
        ),
      );
      try {
        const [spec] = await Promise.all([
          api.getCatalogFields(item.id, currentMode, { signal: localSignal }),
          syncPhase2Presentation({ signal: localSignal }),
        ]);
        if (closed || seq !== modalSeq) return;
        const validSubs = Array.isArray(spec?.subtype?.options) ? spec.subtype.options : [];
        const resolvedSub = validSubs.includes(currentSubtype) ? currentSubtype : (validSubs[0] || currentSubtype);
        clear(modalBody);
        modalBody.appendChild(
          createVisualInspectorPanel({
            item,
            spec,
            mode: currentMode,
            initialSubtype: resolvedSub,
            presentation: getActivePresentation(),
            embeddedInModal: true,
            onModeChange: allowModeSwitch
              ? (nextMode, selectedSub) => loadSpecIntoModal(nextMode, selectedSub)
              : null,
          }),
        );
      } catch (err) {
        if (closed || seq !== modalSeq || (err instanceof ApiError && err.code === "ABORTED")) return;
        clear(modalBody);
        modalBody.appendChild(
          el(
            "div",
            { className: "stack" },
            createAlert("danger", "Không tải được chi tiết thuộc tính", formatApiErrorVi(err)),
            el(
              "div",
              { className: "inline-row" },
              el(
                "button",
                {
                  type: "button",
                  className: "btn btn-secondary btn-sm",
                  onClick: () => loadSpecIntoModal(currentMode, currentSubtype),
                },
                "Thử lại",
              ),
            ),
          ),
        );
      }
    }

    createModal({
      title: `${tItem(item.id)} · ${tCategory(item.category)}`,
      bodyNode: modalBody,
      closeLabel: "Đóng chi tiết",
      showConfirm: false,
      confirmUnsaved: false,
      size: "xl",
      signal,
      onClose: cleanupModal,
    });

    loadSpecIntoModal(currentMode, currentSubtype);
  }

  function resetAllFiltersAndReload() {
    selectedCategory = "ALL";
    activeSearchQuery = "";
    searchInput.value = "";
    clear(aliasHintBox);
    syncCategoryButtons();
    if (typeof window !== "undefined" && window.location && window.location.hash.includes("?category=")) {
      const basePath = window.location.hash.split("?")[0];
      if (window.history && typeof window.history.replaceState === "function") {
        window.history.replaceState(null, "", basePath);
      }
    }
    loadCatalog("");
  }

  function renderFilteredItems() {
    clear(resultsBox);
    const items = selectedCategory === "ALL"
      ? allFetchedItems
      : allFetchedItems.filter((it) => it.category === selectedCategory);

    if (selectedCategory !== "ALL" || activeSearchQuery !== "") {
      const resetAllBtn = el(
        "button",
        {
          type: "button",
          className: "btn btn-outline-brand btn-sm",
          onClick: resetAllFiltersAndReload,
        },
        "Xem tất cả 34 vật phẩm",
      );
      const filterDescParts = [];
      if (selectedCategory !== "ALL") filterDescParts.push(`nhóm ${tCategory(selectedCategory)}`);
      if (activeSearchQuery) filterDescParts.push(`từ khóa "${activeSearchQuery}"`);

      resultsBox.appendChild(
        el(
          "div",
          { className: "catalog-active-filter inline-between", role: "status" },
          el(
            "span",
            { className: "small" },
            "Đang lọc theo ",
            el("strong", {}, filterDescParts.join(" · ")),
            ` (${formatNumberVN(items.length)} loại)`,
          ),
          resetAllBtn,
        ),
      );
    }

    if (items.length === 0) {
      resultsBox.appendChild(
        createEmptyState({
          title: "Không tìm thấy vật phẩm phù hợp",
          description: "Thử tìm bằng tên quen thuộc hơn như vở ô ly, balo học sinh, áo khoác, mì gói hoặc đặt lại bộ lọc. Hệ thống hỗ trợ 34 loại vật phẩm chuẩn.",
        }),
      );
      return;
    }

    resultsBox.appendChild(
      el(
        "div",
        { className: "inline-between" },
        el(
          "p",
          { className: "small muted", style: "margin:0" },
          `Đang hiển thị ${formatNumberVN(items.length)} loại vật phẩm · Danh mục không phản ánh số lượng tồn kho hiện tại.`,
        ),
        el("span", { className: "catalog-ref-badge" }, CATALOG_REFERENCE_DISCLAIMER),
      ),
    );

    const grid = el(
      "div",
      { className: "catalog-visual-grid" },
      items.map((item) =>
        createCatalogItemCard({
          item,
          onInspect: (targetItem, activeSub) => openItemDetailModal(targetItem, activeSub),
        }),
      ),
    );
    resultsBox.appendChild(grid);

    const compactRows = items.map((item) => {
      const unit = tUnit(item.unit);
      const subtypes = Array.isArray(item.subtypes) && item.subtypes.length
        ? item.subtypes.map((s) => tSubtype(s, item.id)).join(", ")
        : "Thông dụng";
      return el(
        "tr",
        {},
        el("td", {}, el("strong", {}, tItem(item.id))),
        el("td", {}, tCategory(item.category)),
        el("td", {}, unit),
        el("td", {}, subtypes),
        el(
          "td",
          { className: "tabular-nums" },
          item.token_cost !== undefined ? `${formatNumberVN(item.token_cost)} điểm / ${unit}` : "—",
        ),
        el(
          "td",
          {},
          el(
            "button",
            {
              type: "button",
              className: "btn btn-secondary btn-sm",
              onClick: () => openItemDetailModal(item, null),
            },
            "Xem sơ đồ",
          ),
        ),
      );
    });

    resultsBox.appendChild(
      el(
        "details",
        { className: "catalog-table-details" },
        el("summary", {}, `Xem dạng bảng đối chiếu rút gọn · ${formatNumberVN(items.length)} loại`),
        el(
          "div",
          { className: "table-wrap", style: "margin-top: 10px;" },
          el(
            "table",
            { className: "data-table" },
            el(
              "thead",
              {},
              el(
                "tr",
                {},
                el("th", { scope: "col" }, "Tên vật phẩm"),
                el("th", { scope: "col" }, "Nhóm"),
                el("th", { scope: "col" }, "Đơn vị"),
                el("th", { scope: "col" }, "Phân loại"),
                el("th", { scope: "col" }, "Điểm yêu cầu"),
                el("th", { scope: "col" }, "Chi tiết"),
              ),
            ),
            el("tbody", {}, compactRows),
          ),
        ),
      ),
    );
  }

  async function loadCatalog(queryText) {
    if (activeController) activeController.abort();
    activeController = new AbortController();
    const localSignal = activeController.signal;
    const mySeq = ++catalogLoadSeq;
    activeSearchQuery = String(queryText || "").trim();

    clear(aliasHintBox);
    const aliasHint = resolveAliasHint(activeSearchQuery);
    if (aliasHint) {
      const tone = aliasHint.status === "UNSUPPORTED" || aliasHint.status === "NEGATIVE_CONTEXT" ? "warning" : "info";
      aliasHintBox.appendChild(createAlert(tone, null, aliasHint.message));
    }

    clear(resultsBox);
    resultsBox.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải danh mục vật phẩm..."));

    try {
      const data = await api.getCatalog(activeSearchQuery, { signal: localSignal });
      if (mySeq !== catalogLoadSeq) return;
      clear(policyBox);

      allFetchedItems = Array.isArray(data?.items) ? data.items : [];
      if (data?.policy_status && data.policy_status !== "ACTIVE") {
        policyBox.appendChild(
          createAlert(
            "warning",
            "Chính sách hạn mức đang ở chế độ dự thảo",
            "Điểm yêu cầu vật phẩm hiển thị dưới đây là mức tham chiếu ban đầu và chỉ áp dụng vận hành khi quản trị viên kích hoạt chính sách.",
          ),
        );
      }
      renderFilteredItems();
    } catch (err) {
      if (mySeq !== catalogLoadSeq || (err instanceof ApiError && err.code === "ABORTED")) return;
      clear(resultsBox);
      resultsBox.appendChild(createAlert("danger", "Không tải được danh mục", formatApiErrorVi(err)));
    }
  }

  const controlsRow = el(
    "form",
    {
      className: "inline-row",
      onSubmit: (e) => {
        e.preventDefault();
        loadCatalog(searchInput.value.trim());
      },
    },
    el("div", { style: "flex: 1 1 280px;" }, el("label", { className: "sr-only", for: "catalog-search-input" }, "Tìm vật phẩm"), searchInput),
    el("button", { type: "submit", className: "btn btn-primary" }, "Tìm kiếm"),
  );

  loadCatalog("");

  return el("section", { className: "card stack" }, policyBox, controlsRow, categoryBar, aliasHintBox, resultsBox);
}

/**
 * Trợ lý AI điền nháp (POST /api/v3/phase2/ai/parse có fallback /api/v3/ai/parse) + Chuyển đổi AI/Thủ công giữ nguyên bản nháp.
 * Hiển thị tách bạch Lượt hỗ trợ AI từ GET /api/v3/phase2/ai/allowance (limit === null -> "Chưa thiết lập hạn mức AI").
 */
export function createAiDraftAssistant({ mode, onApplyDraft, signal }) {
  let activeTab = "ai";
  let lastText = "";
  let currentOpKey = null;

  const allowanceBadge = el("span", { className: "badge badge-info" }, "Đang kiểm tra lượt hỗ trợ AI...");
  const btnTabAi = el("button", { type: "button", className: "btn btn-primary btn-sm", "aria-pressed": "true" }, "Trợ lý AI điền nháp");
  const btnTabManual = el("button", { type: "button", className: "btn btn-secondary btn-sm", "aria-pressed": "false" }, "Nhập thủ công");

  const textarea = el("textarea", {
    id: `ai-draft-text-${mode}`,
    className: "textarea",
    rows: "3",
    maxlength: "4000",
    placeholder:
      mode === "donation"
        ? "Ví dụ: Mình muốn gửi tặng 5 cuốn tập ô ly khổ A5 100 trang còn mới và 1 balo học sinh cỡ vừa..."
        : "Ví dụ: Mình cần 3 quyển vở A5 và 1 balo học sinh dung tích tối thiểu 20 lít...",
  });

  const parseBtn = el("button", { type: "button", className: "btn btn-earth" }, "Gợi ý điền nháp bằng AI");
  const feedbackBox = el("div", { className: "stack" });

  const aiPanel = el(
    "div",
    { className: "stack" },
    el(
      "p",
      { className: "small muted", style: "margin:0" },
      "Nhập mô tả tự nhiên để trợ lý gợi ý các dòng vật phẩm. AI không tự lưu, không tự xác nhận an toàn và không trừ Điểm yêu cầu vật phẩm.",
    ),
    el("div", { className: "field" }, el("label", { className: "field-label", for: `ai-draft-text-${mode}` }, "Mô tả nhanh các món đồ"), textarea),
    el("div", { className: "inline-row" }, parseBtn),
    feedbackBox,
  );

  const manualHintPanel = el(
    "div",
    { className: "alert alert-info", hidden: true, role: "status" },
    el("div", { className: "alert-title" }, "Đang ở chế độ nhập thủ công"),
    el("p", { style: "margin:0" }, "Mọi dòng vật phẩm bạn đang nhập bên dưới đều được giữ nguyên và không tiêu tốn lượt hỗ trợ AI. Bạn có thể chuyển lại tab Trợ lý AI bất cứ lúc nào."),
  );

  function setMode(nextMode) {
    activeTab = nextMode;
    const isAi = nextMode === "ai";
    aiPanel.hidden = !isAi;
    manualHintPanel.hidden = isAi;
    btnTabAi.className = isAi ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm";
    btnTabAi.setAttribute("aria-pressed", String(isAi));
    btnTabManual.className = !isAi ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm";
    btnTabManual.setAttribute("aria-pressed", String(!isAi));
  }

  btnTabAi.addEventListener("click", () => setMode("ai"));
  btnTabManual.addEventListener("click", () => setMode("manual"));

  async function refreshAllowance() {
    try {
      const data = await api.getAiAllowance({ signal });
      allowanceBadge.textContent = formatAiAllowanceLabel(data);
      allowanceBadge.className = data?.remaining === 0 ? "badge badge-warning" : "badge badge-info";
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      allowanceBadge.textContent = "Chưa thiết lập hạn mức AI";
      allowanceBadge.className = "badge";
    }
  }

  refreshAllowance();

  parseBtn.addEventListener("click", async () => {
    if (parseBtn.disabled) return;
    const text = textarea.value.trim();
    clear(feedbackBox);
    if (!text) {
      feedbackBox.appendChild(createAlert("warning", null, "Hãy nhập vài dòng mô tả món đồ trước khi nhờ trợ lý AI gợi ý."));
      textarea.focus();
      return;
    }

    if (text !== lastText || !currentOpKey) {
      lastText = text;
      currentOpKey = generateOperationKey(`draft-${mode}`);
    }

    parseBtn.disabled = true;
    parseBtn.textContent = "Đang phân tích mô tả...";
    try {
      let draftOut = null;
      let phase2Meta = null;

      try {
        const p2Res = await api.aiParsePhase2({ mode, text, operation_key: currentOpKey }, { signal });
        draftOut = p2Res?.result || null;
        phase2Meta = p2Res;
        if (p2Res && p2Res.remaining_draft_calls !== undefined) {
          if (p2Res.remaining_draft_calls === null) {
            allowanceBadge.textContent = "Chưa thiết lập hạn mức AI";
          } else {
            allowanceBadge.textContent = `Còn ${p2Res.remaining_draft_calls} lượt hỗ trợ AI hôm nay`;
          }
        }
      } catch (p2Err) {
        if (p2Err instanceof ApiError && p2Err.code === "ABORTED") throw p2Err;
        if (p2Err instanceof ApiError && (p2Err.status === 404 || p2Err.status === 501)) {
          // Backend chưa mount /api/v3/phase2/ai/parse -> gọi endpoint Phase 1 ổn định
          draftOut = await api.aiParse({ mode, text }, { signal });
        } else {
          throw p2Err;
        }
      }

      clear(feedbackBox);
      const status = draftOut?.status || "UNAVAILABLE";
      const missing = Array.isArray(draftOut?.missing_fields) ? draftOut.missing_fields : [];
      const draftLines = Array.isArray(draftOut?.draft?.lines) ? draftOut.draft.lines : [];

      if (status === "UNAVAILABLE") {
        feedbackBox.appendChild(
          el(
            "div",
            { className: "alert alert-warning stack", role: "status" },
            el("div", { className: "alert-title" }, "Trợ lý AI tạm thời chưa khả dụng"),
            el("p", { style: "margin:0" }, "Mọi dòng bạn đang nhập bên dưới vẫn được giữ nguyên. Bạn có thể chuyển sang nhập thủ công ngay."),
            el("div", { className: "inline-row" }, el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: () => setMode("manual") }, "Chuyển sang nhập thủ công")),
          ),
        );
        return;
      }

      const tone = status === "READY" ? "success" : "warning";
      const title =
        status === "READY"
          ? "Đã tạo xong bản nháp gợi ý — chưa lưu vào hệ thống"
          : "Cần bạn kiểm tra và bổ sung thêm vài thông tin";

      const detailNodes = [
        el(
          "p",
          { style: "margin-bottom: 8px;" },
          draftOut?.message || "Hãy kiểm tra kỹ phân loại, số lượng và các mục xác nhận an toàn trước khi lưu.",
        ),
      ];

      if (phase2Meta?.source === "OFFLINE") {
        detailNodes.push(el("p", { className: "small muted", style: "margin-bottom: 8px;" }, "Phân tích bằng bộ nhận diện cục bộ, không tiêu tốn lượt hỗ trợ AI."));
      }

      if (missing.length > 0) {
        detailNodes.push(
          el("div", { className: "small", style: "font-weight: 700; margin-bottom: 4px;" }, "Thông tin còn thiếu hoặc cần bạn xác nhận:"),
          el(
            "ul",
            { className: "small", style: "margin: 0 0 10px 0; padding-left: 20px;" },
            missing.map((m) => el("li", {}, translateFieldPath(m, { actionHint: "missing" }))),
          ),
        );
      }

      if (draftLines.length > 0) {
        const applyBtn = el(
          "button",
          {
            type: "button",
            className: "btn btn-primary btn-sm",
            onClick: () => {
              onApplyDraft(draftOut.draft);
              announce("Đã điền bản nháp AI vào biểu mẫu. Vui lòng kiểm tra lại từng dòng trước khi lưu.");
            },
          },
          `Áp dụng ${draftLines.length} vật phẩm vào biểu mẫu`,
        );
        detailNodes.push(applyBtn);
      }

      feedbackBox.appendChild(
        el("div", { className: `alert alert-${tone}`, role: "status" }, el("div", { className: "alert-title" }, title), detailNodes),
      );
      currentOpKey = null;
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(feedbackBox);
      const st = Number(err?.status ?? 0);
      if (st === 429) {
        feedbackBox.appendChild(
          el(
            "div",
            { className: "alert alert-warning stack", role: "status" },
            el("div", { className: "alert-title" }, "Bạn đã dùng hết lượt hỗ trợ AI hôm nay"),
            el("p", { style: "margin:0" }, "Bản nháp hiện tại của bạn vẫn được giữ nguyên. Hết lượt AI không ảnh hưởng tới Điểm yêu cầu vật phẩm — bạn có thể tiếp tục nhập thủ công bình thường."),
            el("div", { className: "inline-row" }, el("button", { type: "button", className: "btn btn-primary btn-sm", onClick: () => setMode("manual") }, "Chuyển sang nhập thủ công")),
          ),
        );
      } else if (st === 503) {
        feedbackBox.appendChild(
          el(
            "div",
            { className: "alert alert-warning stack", role: "status" },
            el("div", { className: "alert-title" }, "Dịch vụ AI hiện tạm chưa sẵn sàng"),
            el("p", { style: "margin:0" }, "Mọi dòng vật phẩm bạn đang nhập bên dưới vẫn được giữ nguyên. Hãy tiếp tục nhập thủ công."),
            el("div", { className: "inline-row" }, el("button", { type: "button", className: "btn btn-primary btn-sm", onClick: () => setMode("manual") }, "Chuyển sang nhập thủ công")),
          ),
        );
      } else if (st === 409) {
        feedbackBox.appendChild(
          createAlert("info", "Thao tác này đã được xử lý trước đó", "Bản nháp hiện tại của bạn vẫn được giữ nguyên, không bị trừ thêm lượt AI."),
        );
        currentOpKey = null;
      } else {
        feedbackBox.appendChild(
          createAlert("danger", "Không gọi được trợ lý AI", formatApiErrorVi(err, "Bạn vẫn có thể nhập thủ công ở biểu mẫu bên dưới.")),
        );
      }
    } finally {
      parseBtn.disabled = false;
      parseBtn.textContent = "Gợi ý điền nháp bằng AI";
    }
  });

  return el(
    "section",
    { className: "sub-card stack" },
    el(
      "div",
      { className: "inline-between" },
      el("div", { className: "mode-toggle-bar", role: "group", "aria-label": "Chọn cách nhập liệu" }, btnTabAi, btnTabManual),
      allowanceBadge,
    ),
    aiPanel,
    manualHintPanel,
  );
}

/**
 * Thẻ nhập liệu động cho 1 dòng vật phẩm (Donor hoặc Recipient) với D2-01..D2-04.
 * Giữ nguyên guard chống stale async (R03).
 */
export function createLineEditorCard({
  mode,
  lineNumber,
  initialLine = null,
  catalogItems = [],
  requestSafetyYes = [],
  onRemove,
  onChange,
  signal,
}) {
  const isSupply = mode === "donation";
  const safetySet = new Set(requestSafetyYes);

  let currentSpec = null;
  let loadSeq = 0;
  let lookupSeq = 0;
  let specLoadError = null;
  let lastSubtypeValue = "";

  const fieldWrappers = new Map(); // attrKey -> { wrapper, input, hintNode }
  const lastControlValues = new Map();

  syncPhase2Presentation({ signal });

  const lookupInput = el("input", {
    type: "search",
    className: "input input-sm",
    placeholder: "Tìm nhanh (VD: cục gôm, vở ô ly, balo học sinh, bì, áo gió...)",
    "aria-label": `Tìm nhanh loại vật phẩm số ${lineNumber}`,
  });

  const typeSelect = el(
    "select",
    { className: "select", required: true, "aria-label": `Loại vật phẩm số ${lineNumber}` },
    el("option", { value: "" }, "-- Chọn loại vật phẩm --"),
    catalogItems.map((item) =>
      el(
        "option",
        { value: item.id },
        `${tItem(item.id)} (${tUnit(item.unit)}${!isSupply && item.token_cost ? ` · ~${item.token_cost} điểm` : ""})`,
      ),
    ),
  );

  const lookupHint = el("div", { className: "alias-suggestions" });
  const specBanner = el("div", { className: "small muted" });
  const dynamicRuleAlert = el("div", { className: "stack" });

  const subtypeSelect = el(
    "select",
    { className: "select", "aria-label": `Phân loại vật phẩm số ${lineNumber}` },
    el("option", { value: "" }, isSupply ? "-- Chọn phân loại --" : "(Không yêu cầu phân loại cụ thể)"),
  );

  const condSelect = el(
    "select",
    { className: "select", required: true, "aria-label": `Tình trạng vật phẩm số ${lineNumber}` },
    el("option", { value: "" }, "-- Chọn tình trạng --"),
    isSupply
      ? [
          el("option", { value: "GOOD" }, "Tốt — Còn mới hoặc gần như mới"),
          el("option", { value: "USABLE" }, "Còn sử dụng được — Đã qua sử dụng nhưng dùng tốt"),
          el("option", { value: "UNUSABLE" }, "Không sử dụng được (sẽ không được nhập kho)"),
        ]
      : [
          el("option", { value: "USABLE" }, "Còn sử dụng được trở lên"),
          el("option", { value: "GOOD" }, "Chỉ nhận đồ ở tình trạng tốt"),
        ],
  );

  const qtyInput = el("input", {
    type: "number",
    className: "input",
    min: "1",
    max: "100000",
    step: "1",
    required: true,
    value: initialLine?.quantity ? String(initialLine.quantity) : "1",
    "aria-label": `Số lượng vật phẩm số ${lineNumber}`,
  });

  const expiryInput = el("input", {
    type: "date",
    className: "input",
    "aria-label": `Hạn sử dụng vật phẩm số ${lineNumber}`,
  });
  const expiryField = el(
    "div",
    { className: "field", hidden: true },
    el("label", { className: "field-label" }, "Hạn sử dụng"),
    expiryInput,
  );

  const attrsGrid = el("div", { className: "attrs-grid" });
  const attrsSection = el(
    "div",
    { className: "field", hidden: true },
    el("div", { className: "field-label" }, isSupply ? "Thuộc tính chi tiết & xác nhận an toàn" : "Yêu cầu thuộc tính (không bắt buộc)"),
    dynamicRuleAlert,
    attrsGrid,
  );

  function collectRawAttrs() {
    const out = {};
    for (const [key, entry] of fieldWrappers.entries()) {
      const raw = entry.input.value.trim();
      if (raw !== "") {
        out[key] = entry.input.dataset.attrKind === "int" && /^-?\d+$/.test(raw) ? Number(raw) : raw;
      }
    }
    return out;
  }

  function applyDynamicVisibility({ clearForbidden = false } = {}) {
    const itemTypeId = typeSelect.value;
    if (!itemTypeId) return;
    const rawAttrs = collectRawAttrs();
    const pres = getActivePresentation();
    const { hiddenKeys, messages } = getFieldVisibility({
      itemTypeId,
      mode,
      subtype: subtypeSelect.value,
      attributes: rawAttrs,
      rules: pres.conditional_rules,
    });

    for (const [key, entry] of fieldWrappers.entries()) {
      const shouldHide = hiddenKeys.has(key);
      const stale = shouldHide && entry.input.value.trim() !== "" && !clearForbidden;
      entry.wrapper.hidden = shouldHide && !stale;
      entry.input.disabled = shouldHide && !stale;
      if (shouldHide && clearForbidden) {
        entry.input.value = "";
      }
    }

    // D2-03 Backpack hint & live check
    clear(dynamicRuleAlert);
    const staleKeys = [...hiddenKeys].filter(k => fieldWrappers.get(k)?.input.value.trim());
    if (staleKeys.length) {
      dynamicRuleAlert.appendChild(createAlert("warning", "Giá trị cũ không còn phù hợp", staleKeys.map(tAttrKey).join(", ") + ". Hãy xác nhận trước khi lưu."));
      dynamicRuleAlert.appendChild(el("button", {type:"button",className:"btn btn-secondary btn-sm",onClick:()=>{applyDynamicVisibility({clearForbidden:true}); if (typeof onChange === "function") onChange();}}, "Xóa giá trị cũ"));
    }
    if (itemTypeId === "BACKPACK") {
      const ranges = pres.backpack_capacity_size_ranges;
      const bpCheck = validateBackpackSizeCapacity({
        mode,
        size: rawAttrs.size,
        capacityL: rawAttrs.capacity_l,
        ranges,
      });
      if (!bpCheck.ok && bpCheck.message) {
        dynamicRuleAlert.appendChild(createAlert("danger", "Kiểm tra kích thước & dung tích balo", bpCheck.message));
      } else if (bpCheck.suggestedSize && !rawAttrs.size) {
        dynamicRuleAlert.appendChild(
          el(
            "p",
            { className: "small muted", style: "margin:0" },
            `Gợi ý theo dung tích ${rawAttrs.capacity_l} lít: cỡ ${tEnumValue(bpCheck.suggestedSize, "size")} (bạn có thể chọn nếu muốn, hệ thống không tự ép).`,
          ),
        );
      } else if (ranges) {
        const rangeText = `Quy ước balo: Nhỏ ${ranges.SMALL.min_l}–${ranges.SMALL.max_l} L · Vừa ${ranges.MEDIUM.min_l}–${ranges.MEDIUM.max_l} L · Lớn ${ranges.LARGE.min_l}–${ranges.LARGE.max_l} L.`;
        dynamicRuleAlert.appendChild(
          el(
            "p",
            { className: "small muted", style: "margin:0" },
            isSupply
              ? `${rangeText} Nhập dung tích thực tế khớp với cỡ đã chọn.`
              : `${rangeText} Dung tích là mức tối thiểu mong muốn (cỡ chọn phải chứa được mức tối thiểu).`,
          ),
        );
      }
    } else if (messages.size > 0) {
      const uniqueMsgs = [...new Set(messages.values())];
      dynamicRuleAlert.appendChild(el("p", { className: "small muted", style: "margin:0" }, uniqueMsgs.join(" ")));
    }
  }

  function handleControllingFieldChange({ controlName, getCurrentVal, setVal, prevVal, onCommitPrev }) {
    const itemTypeId = typeSelect.value;
    if (!itemTypeId) {
      onCommitPrev(getCurrentVal());
      return;
    }
    const pres = getActivePresentation();
    const staleKeys = findStaleFieldKeys({
      itemTypeId,
      mode,
      subtype: subtypeSelect.value,
      attributes: collectRawAttrs(),
      rules: pres.conditional_rules,
    });

    if (staleKeys.length === 0) {
      onCommitPrev(getCurrentVal());
      applyDynamicVisibility({ clearForbidden: true });
      if (typeof onChange === "function") onChange();
      return;
    }

    const staleLabels = staleKeys.map((k) => tAttrKey(k)).join(", ");
    createModal({
      title: "Xác nhận xóa giá trị không còn áp dụng",
      confirmLabel: "Đồng ý đổi & xóa trường cũ",
      confirmClass: "btn-primary",
      confirmUnsaved: false,
      signal,
      bodyNode: el(
        "p",
        { style: "margin:0" },
        `Khi thay đổi ${controlName}, các trường sau không còn áp dụng theo quy tắc dữ liệu: ${staleLabels}. Hệ thống sẽ xóa giá trị cũ của các trường này và không gửi lên máy chủ.`,
      ),
      onConfirm: ({ close }) => {
        onCommitPrev(getCurrentVal());
        applyDynamicVisibility({ clearForbidden: true });
        if (typeof onChange === "function") onChange();
        close();
      },
      onClose: () => {
        // Nếu người dùng bấm Hủy/Đóng mà chưa confirm -> khôi phục giá trị điều khiển cũ
        const stillStale = findStaleFieldKeys({
          itemTypeId,
          mode,
          subtype: subtypeSelect.value,
          attributes: collectRawAttrs(),
          rules: pres.conditional_rules,
        });
        if (stillStale.length > 0) {
          setVal(prevVal);
          applyDynamicVisibility({ clearForbidden: false });
        }
      },
    });
  }

  function renderAliasHintBox(hint, fallbackLookupRes = null) {
    clear(lookupHint);
    if (hint) {
      const msgEl = el(
        "div",
        {
          className: hint.status === "UNSUPPORTED" || hint.status === "NEGATIVE_CONTEXT" ? "small field-error" : "field-hint",
        },
        hint.message,
      );
      lookupHint.appendChild(msgEl);
      if (Array.isArray(hint.candidates) && hint.candidates.length > 0) {
        const chips = el(
          "div",
          { className: "alias-chip-row" },
          hint.candidates.map((cand) =>
            el(
              "button",
              {
                type: "button",
                className: "btn btn-secondary btn-sm",
                onClick: async () => {
                  typeSelect.value = cand.id;
                  await loadSpec(cand.id, cand.suggestedSubtype ? { subtype: cand.suggestedSubtype } : null);
                  clear(lookupHint);
                  lookupHint.appendChild(
                    el(
                      "div",
                      { className: "field-hint" },
                      cand.suggestedSubtype
                        ? `Đã chọn ${tItem(cand.id)} và gợi ý phân loại ${tSubtype(cand.suggestedSubtype, cand.id)} — vui lòng kiểm tra lại.`
                        : `Đã chọn: ${tItem(cand.id)}.`,
                    ),
                  );
                },
              },
              cand.suggestedSubtype ? `${cand.label} (${tSubtype(cand.suggestedSubtype, cand.id)})` : cand.label,
            ),
          ),
        );
        lookupHint.appendChild(chips);
      }
      return;
    }

    if (fallbackLookupRes) {
      if (fallbackLookupRes.status === "EXACT" && fallbackLookupRes.confirmed_item_type_id) {
        const id = fallbackLookupRes.confirmed_item_type_id;
        lookupHint.appendChild(
          el(
            "div",
            { className: "alias-chip-row" },
            el("span", { className: "field-hint" }, `Gợi ý khớp chuẩn:`),
            el(
              "button",
              {
                type: "button",
                className: "btn btn-secondary btn-sm",
                onClick: async () => {
                  typeSelect.value = id;
                  await loadSpec(id, null);
                },
              },
              tItem(id),
            ),
          ),
        );
      } else if (Array.isArray(fallbackLookupRes.candidates) && fallbackLookupRes.candidates.length > 0) {
        lookupHint.appendChild(el("div", { className: "field-hint" }, "Gợi ý phù hợp (bấm để chọn):"));
        lookupHint.appendChild(
          el(
            "div",
            { className: "alias-chip-row" },
            fallbackLookupRes.candidates.map((c) => {
              const cid = c.id || c.item_type_id;
              return el(
                "button",
                {
                  type: "button",
                  className: "btn btn-secondary btn-sm",
                  onClick: async () => {
                    typeSelect.value = cid;
                    await loadSpec(cid, null);
                  },
                },
                tItem(cid),
              );
            }),
          ),
        );
      } else {
        lookupHint.appendChild(el("div", { className: "field-hint" }, "Chưa có trong danh mục 34 loại vật phẩm được hỗ trợ."));
      }
    }
  }

  let lookupTimer = null;
  let lookupController = null;
  function cancelPendingLookup() {
    lookupSeq++;
    clearTimeout(lookupTimer);
    if (lookupController) {
      lookupController.abort();
      lookupController = null;
    }
  }
  if (signal) {
    signal.addEventListener("abort", cancelPendingLookup, { once: true });
  }
  lookupInput.addEventListener("input", () => {
    cancelPendingLookup();
    const mySeq = lookupSeq;
    const q = lookupInput.value.trim();
    if (!q) {
      clear(lookupHint);
      return;
    }

    // Kiểm tra ngay quy tắc alias/clarify/unsupported theo overlay G2
    const localHint = resolveAliasHint(q);
    if (localHint) {
      renderAliasHintBox(localHint, null);
      if (localHint.status === "NEGATIVE_CONTEXT" || localHint.status === "UNSUPPORTED") {
        return;
      }
    }

    lookupTimer = setTimeout(async () => {
      lookupController = new AbortController();
      try {
        const res = await api.lookupCatalog(q, 5, { signal: lookupController.signal });
        if (mySeq !== lookupSeq || !card.isConnected || lookupInput.value.trim() !== q) return;
        if (!localHint) {
          renderAliasHintBox(null, res);
        }
      } catch {
        // Bỏ qua lỗi tìm nhanh hoặc abort
      }
    }, 220);
  });

  async function loadSpec(itemTypeId, presetLine = null) {
    const seq = ++loadSeq;
    currentSpec = null;
    specLoadError = null;
    fieldWrappers.clear();
    lastControlValues.clear();
    clear(attrsGrid);
    clear(dynamicRuleAlert);
    attrsSection.hidden = true;
    expiryField.hidden = true;
    expiryInput.required = false;
    specBanner.textContent = "";

    clear(subtypeSelect);
    subtypeSelect.appendChild(
      el("option", { value: "" }, isSupply ? "-- Chọn phân loại --" : "(Không yêu cầu phân loại cụ thể)"),
    );
    lastSubtypeValue = "";

    if (!itemTypeId) {
      if (typeof onChange === "function") onChange();
      return;
    }

    specBanner.textContent = "Đang tải thuộc tính chi tiết...";
    try {
      const spec = await api.getCatalogFields(itemTypeId, mode, { signal });
      if (seq !== loadSeq || !card.isConnected || typeSelect.value !== itemTypeId) return;
      await syncPhase2Presentation({signal});
      if (seq !== loadSeq || !card.isConnected || typeSelect.value !== itemTypeId) return;
      currentSpec = spec;

      specBanner.textContent = `Nhóm: ${tCategory(spec.category)} · Đơn vị tính: ${tUnit(spec.unit)}`;

      subtypeSelect.required = Boolean(spec.subtype?.required);
      for (const sub of spec.subtype?.options || []) {
        subtypeSelect.appendChild(el("option", { value: sub }, tSubtype(sub, itemTypeId)));
      }
      if (presetLine && presetLine.subtype) {
        subtypeSelect.value = presetLine.subtype;
      } else if (isSupply && Array.isArray(spec.subtype?.options) && spec.subtype.options.length === 1) {
        subtypeSelect.value = spec.subtype.options[0];
      }
      lastSubtypeValue = subtypeSelect.value;

      if (presetLine) {
        const condVal = isSupply ? presetLine.condition : presetLine.min_condition;
        if (condVal) condSelect.value = condVal;
      } else if (!condSelect.value) {
        condSelect.value = isSupply ? "GOOD" : "USABLE";
      }

      if (spec.expiry_date?.applicable) {
        expiryField.hidden = false;
        expiryInput.required = Boolean(spec.expiry_date.required);
        expiryField.querySelector(".field-label").textContent = spec.expiry_date.required
          ? "Hạn sử dụng * (bắt buộc với thực phẩm và đồ uống)"
          : "Hạn sử dụng (nếu có)";
        expiryInput.value = presetLine?.expiry_date || "";
      } else {
        expiryInput.value = "";
      }

      const presetAttrs = (isSupply ? presetLine?.attributes : presetLine?.requirements) || {};
      const fields = Array.isArray(spec.fields) ? spec.fields : [];

      if (fields.length > 0) {
        attrsSection.hidden = false;
        for (const f of fields) {
          const isSafetyYes = f.submit_requires === "YES" || (!isSupply && safetySet.has(f.key));
          const friendlyAttr =
            !isSupply && itemTypeId === "BACKPACK" && f.key === "capacity_l"
              ? "Dung tích tối thiểu (lít)"
              : tAttrKey(f.key);
          const labelText = `${friendlyAttr}${f.required ? " *" : ""}${f.submit_requires === "YES" ? " (xác nhận an toàn)" : ""}`;
          let inputNode;

          if (f.kind === "enum") {
            const values = !isSupply && safetySet.has(f.key) ? (f.values || []).filter((v) => v === "YES") : f.values || [];
            inputNode = el(
              "select",
              { className: "select", required: Boolean(f.required) },
              el(
                "option",
                { value: "" },
                f.required
                  ? "-- Chọn giá trị thực tế --"
                  : isSupply
                    ? "-- Chưa rõ (bỏ qua) --"
                    : "-- Không yêu cầu --",
              ),
              values.map((v) => el("option", { value: v }, tEnumValue(v, f.key))),
            );
          } else if (f.kind === "int") {
            inputNode = el("input", {
              type: "number",
              className: "input",
              min: f.min !== undefined ? String(f.min) : null,
              max: f.max !== undefined ? String(f.max) : null,
              step: "1",
              required: Boolean(f.required),
              placeholder:
                !isSupply && f.key === "capacity_l"
                  ? "Dung tích tối thiểu (1–100 lít)"
                  : f.min !== undefined && f.max !== undefined
                    ? `Từ ${f.min} đến ${f.max}`
                    : "Nhập số nguyên",
            });
          } else {
            inputNode = el("input", {
              type: "text",
              className: "input",
              maxlength: "150",
              required: Boolean(f.required),
              placeholder: isSupply ? "Nhập mô tả ngắn..." : "Tùy chọn",
            });
          }

          inputNode.dataset.attrKey = f.key;
          inputNode.dataset.attrKind = f.kind;
          if (f.submit_requires) inputNode.dataset.submitRequires = f.submit_requires;

          // Chỉ điền giá trị có sẵn từ preset (tuyệt đối không tự chọn YES mặc định)
          if (presetAttrs[f.key] !== undefined && presetAttrs[f.key] !== null) {
            inputNode.value = String(presetAttrs[f.key]);
          }
          lastControlValues.set(f.key, inputNode.value);

          const isControllingAttr = f.key === "age_group" || f.key === "laptop_compartment";
          inputNode.addEventListener("change", () => {
            if (isControllingAttr) {
              const prev = lastControlValues.get(f.key) ?? "";
              handleControllingFieldChange({
                controlName: tAttrKey(f.key),
                getCurrentVal: () => inputNode.value,
                setVal: (v) => {
                  inputNode.value = v;
                },
                prevVal: prev,
                onCommitPrev: (v) => lastControlValues.set(f.key, v),
              });
            } else {
              applyDynamicVisibility({ clearForbidden: false });
              if (typeof onChange === "function") onChange();
            }
          });
          if (f.key === "capacity_l") {
            inputNode.addEventListener("input", () => applyDynamicVisibility({ clearForbidden: false }));
          }

          const wrapper = el(
            "div",
            { className: "field", dataset: { fieldKey: f.key } },
            el("label", { className: "field-label small" }, labelText),
            isSafetyYes && isSupply
              ? el("div", { className: "field-hint" }, "Chỉ chọn \"Có\" khi món đồ thực sự đảm bảo điều kiện này.")
              : null,
            inputNode,
          );
          fieldWrappers.set(f.key, { wrapper, input: inputNode });
          attrsGrid.appendChild(wrapper);
        }

        applyDynamicVisibility({ clearForbidden: false });
      }

      if (typeof onChange === "function") onChange();
    } catch (err) {
      if (seq !== loadSeq || !card.isConnected || typeSelect.value !== itemTypeId) return;
      if (err instanceof ApiError && err.code === "ABORTED") return;
      specLoadError = formatApiErrorVi(err, "Không tải được thuộc tính vật phẩm");
      specBanner.textContent = `Lỗi tải thuộc tính: ${specLoadError}`;
    }
  }

  subtypeSelect.addEventListener("change", () => {
    const prev = lastSubtypeValue;
    handleControllingFieldChange({
      controlName: "phân loại vật phẩm",
      getCurrentVal: () => subtypeSelect.value,
      setVal: (v) => {
        subtypeSelect.value = v;
      },
      prevVal: prev,
      onCommitPrev: (v) => {
        lastSubtypeValue = v;
      },
    });
  });

  typeSelect.addEventListener("change", () => {
    cancelPendingLookup();
    loadSpec(typeSelect.value, null);
  });
  qtyInput.addEventListener("input", () => {
    if (typeof onChange === "function") onChange();
  });

  const removeBtn = el(
    "button",
    {
      type: "button",
      className: "btn btn-secondary btn-sm",
      onClick: () => onRemove(card),
    },
    "Xóa vật phẩm này",
  );

  const titleEl = el("strong", {}, `Vật phẩm số ${lineNumber}`);

  const card = el(
    "fieldset",
    { className: "line-item-card stack" },
    el("div", { className: "inline-between" }, titleEl, removeBtn),
    el(
      "div",
      { className: "grid-2" },
      el("div", { className: "field" }, el("label", { className: "field-label" }, "Tìm nhanh theo tên / từ địa phương"), lookupInput, lookupHint),
      el("div", { className: "field" }, el("label", { className: "field-label" }, "Loại vật phẩm *"), typeSelect, specBanner),
    ),
    el(
      "div",
      { className: "grid-3" },
      el("div", { className: "field" }, el("label", { className: "field-label" }, isSupply ? "Phân loại *" : "Phân loại (tùy chọn)"), subtypeSelect),
      el("div", { className: "field" }, el("label", { className: "field-label" }, isSupply ? "Tình trạng món đồ *" : "Tình trạng tối thiểu *"), condSelect),
      el("div", { className: "field" }, el("label", { className: "field-label" }, "Số lượng *"), qtyInput),
    ),
    expiryField,
    attrsSection,
  );

  card.setLineNumber = (num) => {
    titleEl.textContent = `Vật phẩm số ${num}`;
  };

  card.getLineData = () => {
    const itemTypeId = typeSelect.value;
    if (!itemTypeId) {
      throw new Error("Vui lòng chọn loại vật phẩm cho tất cả các dòng.");
    }
    const itemName = tItem(itemTypeId);
    if (specLoadError) {
      throw new Error(`Không thể lưu ${itemName} do lỗi tải thuộc tính: ${specLoadError}`);
    }
    if (!currentSpec || currentSpec.item_type_id !== itemTypeId) {
      throw new Error(`Đang tải thuộc tính của ${itemName}, vui lòng đợi giây lát rồi thử lại.`);
    }
    const quantity = parseStrictInt(qtyInput.value, { min: 1, max: 100000, fieldName: `Số lượng của ${itemName}` });
    const cond = condSelect.value;
    if (!cond) {
      throw new Error(`Vui lòng chọn tình trạng cho ${itemName}.`);
    }

    const pres = getActivePresentation();
    const rawPreview = collectRawAttrs();
    const { hiddenKeys } = getFieldVisibility({
      itemTypeId,
      mode,
      subtype: subtypeSelect.value,
      attributes: rawPreview,
      rules: pres.conditional_rules,
    });

    if ([...hiddenKeys].some(key => rawPreview[key] !== undefined)) throw new Error("Xác nhận xóa giá trị cũ không còn áp dụng trước khi lưu.");
    const attrs = {};
    for (const [key, entry] of fieldWrappers.entries()) {
      if (hiddenKeys.has(key) || entry.input.disabled) continue;
      const kind = entry.input.dataset.attrKind;
      const raw = entry.input.value.trim();
      if (!raw) continue;
      if (kind === "int") {
        const minV = entry.input.min !== "" ? Number(entry.input.min) : 0;
        const maxV = entry.input.max !== "" ? Number(entry.input.max) : 100000;
        attrs[key] = parseStrictInt(raw, { min: minV, max: maxV, fieldName: `${tAttrKey(key)} của ${itemName}` });
      } else {
        attrs[key] = raw;
      }
    }

    const cleanAttrs = stripForbiddenFields(attrs, hiddenKeys);
    const check = validateConditionalLine({
      itemTypeId,
      mode,
      subtype: subtypeSelect.value,
      attributes: cleanAttrs,
      rules: pres.conditional_rules,
      ranges: pres.backpack_capacity_size_ranges,
    });
    if (!check.ok) {
      throw new Error(`${itemName}: ${check.errors[0]}`);
    }

    if (isSupply) {
      const subtype = subtypeSelect.value;
      if (!subtype) {
        throw new Error(`Vui lòng chọn phân loại cho ${itemName}.`);
      }
      if (currentSpec?.expiry_date?.required && !expiryInput.value) {
        throw new Error(`Vui lòng nhập hạn sử dụng cho ${itemName}.`);
      }
      return {
        item_type_id: itemTypeId,
        subtype,
        attributes: cleanAttrs,
        quantity,
        condition: cond,
        expiry_date: expiryInput.value || null,
      };
    }

    return {
      item_type_id: itemTypeId,
      subtype: subtypeSelect.value || null,
      requirements: cleanAttrs,
      quantity,
      min_condition: cond,
    };
  };

  card.getEstimatedTokens = () => {
    const item = catalogItems.find((x) => x.id === typeSelect.value);
    const raw = String(qtyInput.value ?? "").trim();
    const qty = /^\d+$/.test(raw) ? Number(raw) : 0;
    return item && typeof item.token_cost === "number" ? item.token_cost * qty : 0;
  };

  if (initialLine && initialLine.item_type_id) {
    typeSelect.value = initialLine.item_type_id;
    loadSpec(initialLine.item_type_id, initialLine);
  }

  return card;
}
