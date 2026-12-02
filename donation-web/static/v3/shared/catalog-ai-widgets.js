/**
 * G2 Catalog Explorer, Dynamic Attribute Form Builder & AI Draft Helper.
 * Kết nối GET /api/v3/catalog, /catalog/version, /catalog/lookup, /catalog/{id}/fields, POST /api/v3/ai/parse.
 * Tuyệt đối không mặc định YES cho các trường an toàn và không tự submit/ghi DB từ AI.
 */
import { api, ApiError } from "./api-client.js";
import { announce, clear, createAlert, el, formatNumberVN, parseStrictInt } from "./dom.js";
import { CATEGORY_LABELS, UNIT_LABELS } from "./status.js";

export function renderCatalogExplorer({ signal, allowModeSwitch = true }) {
  const searchInput = el("input", {
    id: "catalog-search-input",
    type: "search",
    className: "input",
    placeholder: "Tìm tên vật phẩm hoặc từ đồng nghĩa (ví dụ: vở ô ly, balo, cặp sách, giày, mì gói...)",
  });
  const modeSelect = el(
    "select",
    { className: "select", "aria-label": "Chế độ xem thuộc tính" },
    el("option", { value: "donation" }, "Chế độ Donor (Nguồn cung)"),
    el("option", { value: "request" }, "Chế độ Recipient (Nhu cầu)"),
  );

  const policyBox = el("div", { className: "stack" });
  const resultsBox = el("div", { className: "stack" });
  const inspectorBox = el("div", { className: "stack" });

  let activeController = null;

  async function inspectItemFields(item) {
    clear(inspectorBox);
    inspectorBox.appendChild(
      el("section", { className: "sub-card", role: "status" }, el("p", { className: "muted", style: "margin:0" }, `Đang tải schema thuộc tính cho ${item.name}...`)),
    );
    try {
      const mode = modeSelect.value;
      const spec = await api.getCatalogFields(item.id, mode, { signal });
      clear(inspectorBox);

      const fieldRows = (spec.fields || []).map((f) =>
        el(
          "tr",
          {},
          el("td", {}, el("strong", {}, f.key), f.submit_requires === "YES" ? el("div", { className: "small", style: "color:var(--brand);font-weight:600;" }, "Bắt buộc xác nhận YES khi gửi") : null),
          el("td", {}, f.kind),
          el("td", {}, f.required ? "Bắt buộc" : "Tùy chọn"),
          el("td", { className: "mono" }, f.operator || "eq"),
          el(
            "td",
            {},
            Array.isArray(f.values)
              ? f.values.join(", ")
              : f.min !== undefined || f.max !== undefined
                ? `${f.min ?? ""} .. ${f.max ?? ""}`
                : "Văn bản ngắn (1–150 ký tự)",
          ),
        ),
      );

      inspectorBox.appendChild(
        el(
          "section",
          { className: "sub-card stack" },
          el(
            "div",
            { className: "inline-between" },
            el("h3", { style: "margin:0" }, `Schema thuộc tính: ${spec.name} (${spec.item_type_id})`),
            el(
              "button",
              {
                type: "button",
                className: "btn btn-secondary btn-sm",
                onClick: () => clear(inspectorBox),
              },
              "Đóng chi tiết",
            ),
          ),
          el(
            "p",
            { className: "small muted", style: "margin:0" },
            `Nhóm tự suy: ${CATEGORY_LABELS[spec.category] || spec.category} · Đơn vị: ${UNIT_LABELS[spec.unit] || spec.unit} · Family quota: ${spec.family} · Subtype (${spec.subtype?.required ? "bắt buộc" : "tùy chọn"}): ${(spec.subtype?.options || []).join(", ")}`,
          ),
          fieldRows.length
            ? el(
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
                      el("th", {}, "Thuộc tính"),
                      el("th", {}, "Kiểu"),
                      el("th", {}, "Yêu cầu"),
                      el("th", {}, "Toán tử khớp"),
                      el("th", {}, "Giá trị hợp lệ"),
                    ),
                  ),
                  el("tbody", {}, fieldRows),
                ),
              )
            : el("p", { className: "muted", style: "margin:0" }, "Loại vật phẩm này không có thuộc tính bổ sung."),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(inspectorBox);
      inspectorBox.appendChild(createAlert("danger", "Không tải được schema thuộc tính", err?.message || "Lỗi không xác định."));
    }
  }

  async function loadCatalog(queryText) {
    if (activeController) activeController.abort();
    activeController = new AbortController();
    const localSignal = activeController.signal;
    if (signal) {
      signal.addEventListener("abort", () => activeController.abort(), { once: true });
    }

    clear(resultsBox);
    resultsBox.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải danh mục vật phẩm chuẩn..."));

    try {
      const data = await api.getCatalog(queryText, { signal: localSignal });
      clear(resultsBox);
      clear(policyBox);

      const items = Array.isArray(data?.items) ? data.items : [];
      if (data?.policy_status && data.policy_status !== "ACTIVE") {
        policyBox.appendChild(
          createAlert(
            "warning",
            `Trạng thái chính sách danh mục: ${data.policy_status} (phiên bản ${data.catalog_version || "—"})`,
            "Các mức token_cost hiển thị dưới đây là giá trị khởi tạo từ catalog, chỉ có hiệu lực vận hành khi chính sách chuyển sang ACTIVE.",
          ),
        );
      } else if (data?.catalog_version) {
        policyBox.appendChild(
          el(
            "p",
            { className: "small muted", style: "margin:0" },
            `Phiên bản danh mục: ${data.catalog_version} · Trạng thái chính sách: ${data.policy_status || "ACTIVE"}`,
          ),
        );
      }

      if (items.length === 0) {
        resultsBox.appendChild(
          el(
            "div",
            { className: "empty-state" },
            "Không tìm thấy loại vật phẩm phù hợp trong danh mục 34 loại chuẩn V3 (hệ thống không tự quy về OTHER).",
          ),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        items.map((item) => {
          const unit = UNIT_LABELS[item.unit] || item.unit || "—";
          const cat = CATEGORY_LABELS[item.category] || item.category || "—";
          const subtypes = Array.isArray(item.subtypes) && item.subtypes.length ? item.subtypes.join(", ") : "—";
          const aliases = Array.isArray(item.aliases) && item.aliases.length ? `Từ đồng nghĩa: ${item.aliases.join(", ")}` : "";
          const inspectBtn = el(
            "button",
            {
              type: "button",
              className: "btn btn-secondary btn-sm",
              onClick: () => inspectItemFields(item),
            },
            "Xem thuộc tính",
          );
          return el(
            "tr",
            {},
            el(
              "td",
              {},
              el("strong", {}, item.name || item.id),
              el("div", { className: "small mono muted" }, item.id),
              aliases ? el("div", { className: "small muted" }, aliases) : null,
            ),
            el("td", {}, cat),
            el("td", {}, unit),
            el("td", {}, subtypes),
            el("td", { className: "tabular-nums" }, item.token_cost !== undefined ? `${formatNumberVN(item.token_cost)} token` : "—"),
            el("td", {}, inspectBtn),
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
            el("caption", {}, `Danh mục chuẩn (${formatNumberVN(items.length)} loại — không phản ánh tồn kho thực tế)`),
            el(
              "thead",
              {},
              el(
                "tr",
                {},
                el("th", { scope: "col" }, "Tên & Mã chuẩn"),
                el("th", { scope: "col" }, "Nhóm"),
                el("th", { scope: "col" }, "Đơn vị"),
                el("th", { scope: "col" }, "Phân loại phụ"),
                el("th", { scope: "col" }, "Mức token/đơn vị"),
                el("th", { scope: "col" }, "Schema động"),
              ),
            ),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(resultsBox);
      resultsBox.appendChild(createAlert("danger", "Không tải được danh mục", err?.message || "Lỗi kết nối."));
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
    allowModeSwitch ? el("div", { style: "flex: 0 1 250px;" }, modeSelect) : null,
    el("button", { type: "submit", className: "btn btn-primary" }, "Tìm kiếm"),
  );

  loadCatalog("");

  return el("section", { className: "card stack" }, policyBox, controlsRow, inspectorBox, resultsBox);
}

/**
 * G2 AI Draft Assistant (POST /api/v3/ai/parse).
 * Chỉ tạo bản nháp để người dùng kiểm tra; tuyệt đối không tự lưu hoặc tự submit.
 */
export function createAiDraftAssistant({ mode, onApplyDraft, signal }) {
  const textarea = el("textarea", {
    id: `ai-draft-text-${mode}`,
    className: "textarea",
    rows: "3",
    maxlength: "4000",
    placeholder:
      mode === "donation"
        ? "Ví dụ: Tôi muốn tặng 5 quyển vở ô ly A5 100 trang còn mới và 1 balo đi học cỡ vừa..."
        : "Ví dụ: Cần 3 quyển vở A5 và 1 balo đi học cho năm học mới...",
  });

  const parseBtn = el("button", { type: "button", className: "btn btn-earth" }, "Phân tích bản nháp bằng AI");
  const feedbackBox = el("div", { className: "stack" });

  parseBtn.addEventListener("click", async () => {
    const text = textarea.value.trim();
    clear(feedbackBox);
    if (!text) {
      feedbackBox.appendChild(createAlert("warning", null, "Vui lòng nhập mô tả vật phẩm trước khi gọi trợ lý AI."));
      textarea.focus();
      return;
    }

    parseBtn.disabled = true;
    parseBtn.textContent = "Đang phân tích...";
    try {
      const res = await api.aiParse({ mode, text }, { signal });
      clear(feedbackBox);

      const status = res?.status || "UNAVAILABLE";
      const missing = Array.isArray(res?.missing_fields) ? res.missing_fields : [];
      const draftLines = Array.isArray(res?.draft?.lines) ? res.draft.lines : [];

      if (status === "UNAVAILABLE") {
        feedbackBox.appendChild(
          createAlert(
            "warning",
            "Trợ lý AI hiện chưa khả dụng (UNAVAILABLE)",
            res?.message || "Dịch vụ AI chưa cấu hình hoặc tạm gián đoạn. Bạn vẫn có thể nhập tay đầy đủ các dòng bên dưới.",
          ),
        );
        return;
      }

      const tone = status === "READY" ? "success" : "warning";
      const title =
        status === "READY"
          ? "AI đã chuẩn hóa bản nháp (chưa lưu vào hệ thống)"
          : "AI cần bạn bổ sung hoặc xác nhận thêm thông tin";

      const detailNodes = [
        el("p", { style: "margin-bottom: 8px;" }, res?.message || "Vui lòng kiểm tra kỹ từng dòng và thuộc tính trước khi lưu."),
      ];

      if (missing.length > 0) {
        detailNodes.push(
          el("div", { className: "small", style: "font-weight: 600; margin-bottom: 4px;" }, "Trường còn thiếu / cần xác nhận:"),
          el(
            "ul",
            { className: "small", style: "margin: 0 0 10px 0; padding-left: 20px;" },
            missing.map((m) => el("li", { className: "mono" }, m)),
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
              onApplyDraft(res.draft);
              announce("Đã điền bản nháp AI vào form. Vui lòng kiểm tra từng dòng trước khi lưu.");
            },
          },
          `Điền ${draftLines.length} dòng từ bản nháp vào form`,
        );
        detailNodes.push(applyBtn);
      }

      feedbackBox.appendChild(
        el("div", { className: `alert alert-${tone}`, role: "status" }, el("div", { className: "alert-title" }, title), detailNodes),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(feedbackBox);
      if (err instanceof ApiError && err.status === 409) {
        feedbackBox.appendChild(
          createAlert(
            "warning",
            "Yêu cầu AI đã được xử lý trước đó hoặc xung đột",
            `${err.message} Bản nháp hiện tại trong form của bạn vẫn được giữ nguyên.`,
          ),
        );
      } else {
        feedbackBox.appendChild(createAlert("danger", "Không gọi được trợ lý AI", err?.message || "Vui lòng nhập tay bên dưới."));
      }
    } finally {
      parseBtn.disabled = false;
      parseBtn.textContent = "Phân tích bản nháp bằng AI";
    }
  });

  return el(
    "section",
    { className: "sub-card stack" },
    el("h3", { style: "margin:0" }, "Trợ lý AI hỗ trợ điền nháp nhanh (tùy chọn)"),
    el(
      "p",
      { className: "small muted", style: "margin:0" },
      "AI chỉ giúp tách các món và thuộc tính từ mô tả tự nhiên để điền vào form; không tự lưu, không tự xác nhận an toàn và không thay thế kiểm duyệt.",
    ),
    el("div", { className: "field" }, el("label", { className: "field-label", for: `ai-draft-text-${mode}` }, "Mô tả tự nhiên"), textarea),
    el("div", { className: "inline-row" }, parseBtn),
    feedbackBox,
  );
}

/**
 * Quy tắc thuộc tính có điều kiện (P2-R01..P2-R06, D2-03/D2-04).
 */
const CLOTHING_AGE_ITEMS = new Set(["T_SHIRT", "SHIRT", "JACKET", "TROUSERS", "SHORTS", "SKIRT"]);
const BACKPACK_SIZE_RANGES = {
  SMALL: { min: 1, max: 19 },
  MEDIUM: { min: 20, max: 35 },
  LARGE: { min: 36, max: 100 },
};

export function validateConditionalLineAttributes({ mode, itemTypeId, subtype, attrs }) {
  if (!attrs || typeof attrs !== "object") return;
  const isSupply = mode === "donation";

  if (itemTypeId === "NOTEBOOK" && attrs.pages !== undefined && attrs.blank_pages !== undefined) {
    if (Number(attrs.blank_pages) > Number(attrs.pages)) {
      throw new Error("Số trang trắng (blank_pages) không được vượt tổng số trang (pages).");
    }
  }
  if (itemTypeId === "BACKPACK") {
    if (attrs.laptop_compartment === "NO" && attrs.max_laptop_inches !== undefined) {
      throw new Error("Balo không có ngăn máy tính (NO) thì không nhập cỡ máy tính tối đa.");
    }
    if (attrs.size && attrs.capacity_l !== undefined) {
      const range = BACKPACK_SIZE_RANGES[attrs.size];
      const cap = Number(attrs.capacity_l);
      if (range && Number.isFinite(cap)) {
        if (isSupply && (cap < range.min || cap > range.max)) {
          throw new Error(`Balo cỡ ${attrs.size} cần dung tích thực tế trong khoảng ${range.min}–${range.max}L.`);
        }
        if (!isSupply && cap > range.max) {
          throw new Error(`Dung tích tối thiểu ${cap}L vượt quá khoảng của balo cỡ ${attrs.size} (tối đa ${range.max}L).`);
        }
      }
    }
  }
  if (CLOTHING_AGE_ITEMS.has(itemTypeId)) {
    if (attrs.age_group === "ADULT" && attrs.child_height_cm !== undefined) {
      throw new Error("Không nhập chiều cao trẻ em cho vật phẩm người lớn (ADULT).");
    }
    if (attrs.age_group === "CHILD" && attrs.size !== undefined) {
      throw new Error("Không nhập kích thước người lớn cho vật phẩm trẻ em (CHILD).");
    }
  }
  if (itemTypeId === "PENCIL" && subtype === "WOOD" && attrs.lead_size_mm !== undefined) {
    throw new Error("Bút chì gỗ (WOOD) không dùng cỡ ruột bút chì kim (lead_size_mm).");
  }
}

function getForbiddenKeysForLine(itemTypeId, subtype, inputsMap) {
  const forbidden = new Set();
  if (itemTypeId === "BACKPACK" && inputsMap.get("laptop_compartment")?.value === "NO") {
    forbidden.add("max_laptop_inches");
  }
  if (CLOTHING_AGE_ITEMS.has(itemTypeId)) {
    const age = inputsMap.get("age_group")?.value;
    if (age === "ADULT") forbidden.add("child_height_cm");
    else if (age === "CHILD") forbidden.add("size");
  }
  if (itemTypeId === "PENCIL" && subtype === "WOOD") {
    forbidden.add("lead_size_mm");
  }
  return forbidden;
}

/**
 * Thẻ nhập liệu động cho 1 dòng vật phẩm (Donor hoặc Recipient).
 * Tự động tải schema từ GET /api/v3/catalog/{id}/fields?mode=...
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
  let inputsMap = new Map();
  let fieldWrapsMap = new Map();

  function applyConditionalControls(controllingEl = null, confirmClear = false) {
    const itemTypeId = typeSelect.value;
    const forbidden = getForbiddenKeysForLine(itemTypeId, subtypeSelect.value, inputsMap);
    const conflictInputs = [...forbidden]
      .map((k) => inputsMap.get(k))
      .filter((inp) => inp && inp.value.trim() !== "");

    if (confirmClear && conflictInputs.length > 0 && controllingEl) {
      const msg = "Thay đổi lựa chọn này sẽ xóa giá trị đã nhập ở trường không tương thích. Bạn có muốn tiếp tục?";
      if (typeof window !== "undefined" && typeof window.confirm === "function" && !window.confirm(msg)) {
        controllingEl.value = controllingEl.dataset.prevValue ?? "";
        return false;
      }
    }

    for (const [k, inp] of inputsMap.entries()) {
      const isHidden = forbidden.has(k);
      inp.disabled = isHidden;
      if (isHidden) inp.value = "";
      const wrap = fieldWrapsMap.get(k);
      if (wrap) wrap.hidden = isHidden;
    }
    if (controllingEl) controllingEl.dataset.prevValue = controllingEl.value;
    return true;
  }

  const lookupInput = el("input", {
    type: "search",
    className: "input input-sm",
    placeholder: "Tìm nhanh theo tên/alias (VD: vở, balo, giày...)",
    "aria-label": `Tìm nhanh loại vật phẩm dòng ${lineNumber}`,
  });

  const typeSelect = el(
    "select",
    { className: "select", required: true, "aria-label": `Loại vật phẩm chuẩn dòng ${lineNumber}` },
    el("option", { value: "" }, "-- Chọn loại vật phẩm chuẩn --"),
    catalogItems.map((item) =>
      el(
        "option",
        { value: item.id },
        `${item.name} (${item.id} · ${UNIT_LABELS[item.unit] || item.unit}${!isSupply && item.token_cost ? ` · ~${item.token_cost} token` : ""})`,
      ),
    ),
  );

  const lookupHint = el("div", { className: "field-hint" });
  const specBanner = el("div", { className: "small muted" });

  const subtypeSelect = el(
    "select",
    { className: "select", "aria-label": `Phân loại phụ dòng ${lineNumber}` },
    el("option", { value: "" }, isSupply ? "-- Chọn phân loại phụ --" : "(Bất kỳ phân loại phụ hợp lệ)"),
  );

  const condSelect = el(
    "select",
    { className: "select", required: true, "aria-label": `Tình trạng dòng ${lineNumber}` },
    el("option", { value: "" }, "-- Chọn tình trạng --"),
    isSupply
      ? [
          el("option", { value: "GOOD" }, "GOOD — Tốt"),
          el("option", { value: "USABLE" }, "USABLE — Còn sử dụng được"),
          el("option", { value: "UNUSABLE" }, "UNUSABLE — Không sử dụng được (không nhập kho)"),
        ]
      : [
          el("option", { value: "USABLE" }, "USABLE — Còn sử dụng được trở lên"),
          el("option", { value: "GOOD" }, "GOOD — Chỉ nhận đồ tốt"),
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
    "aria-label": `Số lượng dòng ${lineNumber}`,
  });

  const expiryInput = el("input", {
    type: "date",
    className: "input",
    "aria-label": `Hạn sử dụng dòng ${lineNumber}`,
  });
  const expiryField = el(
    "div",
    { className: "field", hidden: true },
    el("label", { className: "field-label" }, "Hạn sử dụng (YYYY-MM-DD)"),
    expiryInput,
  );

  const attrsGrid = el("div", { className: "attrs-grid" });
  const attrsSection = el(
    "div",
    { className: "field", hidden: true },
    el("div", { className: "field-label" }, isSupply ? "Thuộc tính chi tiết & xác nhận an toàn" : "Yêu cầu thuộc tính (tùy chọn)"),
    attrsGrid,
  );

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
      lookupHint.textContent = "";
      return;
    }
    lookupTimer = setTimeout(async () => {
      lookupController = new AbortController();
      try {
        const res = await api.lookupCatalog(q, 5, { signal: lookupController.signal });
        if (mySeq !== lookupSeq || !card.isConnected || lookupInput.value.trim() !== q) return;
        if (res?.status === "EXACT" && res.confirmed_item_type_id) {
          lookupHint.textContent = `Khớp chuẩn: ${res.confirmed_item_type_id}`;
          if (typeSelect.value !== res.confirmed_item_type_id) {
            typeSelect.value = res.confirmed_item_type_id;
            await loadSpec(res.confirmed_item_type_id, null);
          }
        } else if (Array.isArray(res?.candidates) && res.candidates.length > 0) {
          lookupHint.textContent = `Gợi ý: ${res.candidates.map((c) => `${c.name} (${c.id})`).join(" · ")}`;
        } else {
          lookupHint.textContent = "Không tìm thấy trong danh mục 34 loại chuẩn.";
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
    inputsMap = new Map();
    fieldWrapsMap = new Map();
    clear(attrsGrid);
    attrsSection.hidden = true;
    expiryField.hidden = true;
    expiryInput.required = false;
    specBanner.textContent = "";

    clear(subtypeSelect);
    subtypeSelect.appendChild(
      el("option", { value: "" }, isSupply ? "-- Chọn phân loại phụ --" : "(Bất kỳ phân loại phụ hợp lệ)"),
    );

    if (!itemTypeId) {
      if (typeof onChange === "function") onChange();
      return;
    }

    specBanner.textContent = "Đang tải schema thuộc tính...";
    try {
      const spec = await api.getCatalogFields(itemTypeId, mode, { signal });
      if (seq !== loadSeq || !card.isConnected || typeSelect.value !== itemTypeId) return;
      currentSpec = spec;

      specBanner.textContent = `Nhóm: ${CATEGORY_LABELS[spec.category] || spec.category} · Đơn vị: ${UNIT_LABELS[spec.unit] || spec.unit}`;

      subtypeSelect.required = Boolean(spec.subtype?.required);
      for (const sub of spec.subtype?.options || []) {
        subtypeSelect.appendChild(el("option", { value: sub }, sub));
      }
      if (presetLine && presetLine.subtype) {
        subtypeSelect.value = presetLine.subtype;
      } else if (isSupply && Array.isArray(spec.subtype?.options) && spec.subtype.options.length === 1) {
        subtypeSelect.value = spec.subtype.options[0];
      }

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
          ? "Hạn sử dụng * (bắt buộc với thực phẩm/đồ uống)"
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
          const labelText = `${f.key}${f.required ? " *" : ""}${f.submit_requires === "YES" ? " (xác nhận an toàn)" : ""}`;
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
                    ? "-- Không rõ (bỏ qua) --"
                    : "-- Không yêu cầu --",
              ),
              values.map((v) => el("option", { value: v }, v)),
            );
          } else if (f.kind === "int") {
            inputNode = el("input", {
              type: "number",
              className: "input",
              min: f.min !== undefined ? String(f.min) : null,
              max: f.max !== undefined ? String(f.max) : null,
              step: "1",
              required: Boolean(f.required),
              placeholder: f.min !== undefined && f.max !== undefined ? `${f.min}..${f.max}` : "Số nguyên",
            });
          } else {
            inputNode = el("input", {
              type: "text",
              className: "input",
              maxlength: "150",
              required: Boolean(f.required),
              placeholder: isSupply ? "Nhập thông tin..." : "Tùy chọn",
            });
          }

          inputNode.dataset.attrKey = f.key;
          inputNode.dataset.attrKind = f.kind;
          if (f.submit_requires) inputNode.dataset.submitRequires = f.submit_requires;

          // Chỉ điền giá trị có sẵn từ preset (tuyệt đối không tự chọn YES mặc định)
          if (presetAttrs[f.key] !== undefined && presetAttrs[f.key] !== null) {
            inputNode.value = String(presetAttrs[f.key]);
          }
          inputNode.dataset.prevValue = inputNode.value;

          const fieldWrap = el(
            "div",
            { className: "field" },
            el("label", { className: "field-label small" }, labelText),
            isSafetyYes && isSupply
              ? el("div", { className: "field-hint" }, "Chỉ chọn YES khi món đồ thực sự đạt điều kiện này.")
              : null,
            inputNode,
          );
          inputsMap.set(f.key, inputNode);
          fieldWrapsMap.set(f.key, fieldWrap);

          inputNode.addEventListener("change", () => {
            applyConditionalControls(inputNode, true);
            if (typeof onChange === "function") onChange();
          });

          attrsGrid.appendChild(fieldWrap);
        }
      }

      subtypeSelect.dataset.prevValue = subtypeSelect.value;
      applyConditionalControls(null, false);
      if (typeof onChange === "function") onChange();
    } catch (err) {
      if (seq !== loadSeq || !card.isConnected || typeSelect.value !== itemTypeId) return;
      if (err instanceof ApiError && err.code === "ABORTED") return;
      specLoadError = err?.message || "Không tải được schema thuộc tính";
      specBanner.textContent = `Lỗi tải thuộc tính: ${specLoadError}`;
    }
  }

  typeSelect.addEventListener("change", () => {
    cancelPendingLookup();
    loadSpec(typeSelect.value, null);
  });
  subtypeSelect.addEventListener("change", () => {
    applyConditionalControls(subtypeSelect, true);
    if (typeof onChange === "function") onChange();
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
    "Xóa dòng",
  );

  const titleEl = el("strong", {}, `Dòng #${lineNumber}`);

  const card = el(
    "fieldset",
    { className: "line-item-card stack" },
    el("div", { className: "inline-between" }, titleEl, removeBtn),
    el(
      "div",
      { className: "grid-2" },
      el("div", { className: "field" }, el("label", { className: "field-label" }, "Tìm nhanh vật phẩm"), lookupInput, lookupHint),
      el("div", { className: "field" }, el("label", { className: "field-label" }, "Loại vật phẩm chuẩn *"), typeSelect, specBanner),
    ),
    el(
      "div",
      { className: "grid-3" },
      el("div", { className: "field" }, el("label", { className: "field-label" }, isSupply ? "Phân loại phụ *" : "Phân loại phụ"), subtypeSelect),
      el("div", { className: "field" }, el("label", { className: "field-label" }, isSupply ? "Tình trạng hiện tại *" : "Tình trạng tối thiểu *"), condSelect),
      el("div", { className: "field" }, el("label", { className: "field-label" }, "Số lượng *"), qtyInput),
    ),
    expiryField,
    attrsSection,
  );

  card.setLineNumber = (num) => {
    titleEl.textContent = `Dòng #${num}`;
  };

  card.getLineData = () => {
    const itemTypeId = typeSelect.value;
    if (!itemTypeId) {
      throw new Error("Vui lòng chọn loại vật phẩm chuẩn cho tất cả các dòng.");
    }
    if (specLoadError) {
      throw new Error(`Không thể lưu ${itemTypeId} do lỗi tải schema thuộc tính: ${specLoadError}`);
    }
    if (!currentSpec || currentSpec.item_type_id !== itemTypeId) {
      throw new Error(`Schema thuộc tính của ${itemTypeId} đang tải, vui lòng đợi giây lát rồi thử lại.`);
    }
    const quantity = parseStrictInt(qtyInput.value, { min: 1, max: 100000, fieldName: `Số lượng của ${itemTypeId}` });
    const cond = condSelect.value;
    if (!cond) {
      throw new Error(`Vui lòng chọn tình trạng cho ${itemTypeId}.`);
    }

    const attrs = {};
    for (const inp of attrsGrid.querySelectorAll("[data-attr-key]")) {
      if (inp.disabled) continue;
      const key = inp.dataset.attrKey;
      const kind = inp.dataset.attrKind;
      const raw = inp.value.trim();
      if (!raw) continue;
      if (kind === "int") {
        const minV = inp.min !== "" ? Number(inp.min) : 0;
        const maxV = inp.max !== "" ? Number(inp.max) : 100000;
        attrs[key] = parseStrictInt(raw, { min: minV, max: maxV, fieldName: `Thuộc tính ${key} của ${itemTypeId}` });
      } else {
        attrs[key] = raw;
      }
    }

    validateConditionalLineAttributes({
      mode,
      itemTypeId,
      subtype: subtypeSelect.value || null,
      attrs,
    });

    if (isSupply) {
      const subtype = subtypeSelect.value;
      if (!subtype) {
        throw new Error(`Vui lòng chọn phân loại phụ (subtype) cho ${itemTypeId}.`);
      }
      if (currentSpec?.expiry_date?.required && !expiryInput.value) {
        throw new Error(`Vui lòng nhập hạn sử dụng cho ${itemTypeId}.`);
      }
      return {
        item_type_id: itemTypeId,
        subtype,
        attributes: attrs,
        quantity,
        condition: cond,
        expiry_date: expiryInput.value || null,
      };
    }

    return {
      item_type_id: itemTypeId,
      subtype: subtypeSelect.value || null,
      requirements: attrs,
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
