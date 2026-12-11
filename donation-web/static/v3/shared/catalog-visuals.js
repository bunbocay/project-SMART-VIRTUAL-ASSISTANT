/**
 * Thành phần hình ảnh hóa Danh mục 34 loại vật phẩm chuẩn & 55 phân loại (G1 Đợt 1).
 * Sử dụng 100% tệp SVG cục bộ trong /static/v3/assets/catalog/ qua thẻ <img> (chống XSS tuyệt đối).
 * Mọi loại, phân loại, nhãn tiếng Việt và quy tắc thuộc tính vẫn đọc từ API/metadata của máy chủ.
 */
import { el, formatNumberVN } from "./dom.js";
import { tAttrKey, tCategory, tEnumValue, tItem, tKind, tOperator, tSubtype, tUnit } from "./i18n-vi.js";
import { CLOTHING_AGE_EXCLUSIVE_TYPES, FALLBACK_BACKPACK_RANGES } from "./phase2-rules.js";

export const CATALOG_REFERENCE_DISCLAIMER = "Hình ảnh chỉ mang tính chất tham khảo";

const DEFAULT_SUBTYPE_BY_ITEM = {
  BACKPACK: "SCHOOL",
  SCHOOL_BAG: "HAND_CARRY",
  NOTEBOOK: "GRID",
  TEXTBOOK: "GENERAL",
  REFERENCE_BOOK: "GENERAL",
  BALLPOINT_PEN: "CAPPED",
  PENCIL: "WOOD",
  ERASER: "GENERAL",
  RULER: "STRAIGHT",
  PENCIL_CASE: "HARD",
  T_SHIRT: "SHORT_SLEEVE",
  SHIRT: "SHORT_SLEEVE",
  JACKET: "LIGHT",
  TROUSERS: "FABRIC",
  SHORTS: "GENERAL",
  SKIRT: "GENERAL",
  SHOES: "SPORT",
  SANDALS: "SLIDE",
  SOCKS: "SHORT",
  INSTANT_NOODLES: "GENERAL",
  RICE: "GENERAL",
  BISCUITS: "GENERAL",
  CANNED_FOOD: "GENERAL",
  WATER: "GENERAL",
  UHT_MILK: "GENERAL",
  JUICE: "GENERAL",
  BLANKET: "LIGHT",
  PILLOW: "GENERAL",
  MAT: "GENERAL",
  BED_SHEET: "GENERAL",
  TOWEL: "FACE",
  SOAP: "GENERAL",
  TOOTHBRUSH: "GENERAL",
  TOOTHPASTE: "GENERAL",
};

const CLOTHING_SET = new Set(CLOTHING_AGE_EXCLUSIVE_TYPES);

export function getCatalogVisualPath(itemTypeId, subtype = null) {
  const id = String(itemTypeId || "").trim().toUpperCase();
  if (!id) return "/static/v3/assets/empty-state.svg";
  const resolvedSub = String(subtype || DEFAULT_SUBTYPE_BY_ITEM[id] || "GENERAL").trim().toUpperCase();
  return `/static/v3/assets/catalog/${id.toLowerCase()}__${resolvedSub.toLowerCase()}.svg`;
}

export function getScaleDiagramInfo(itemTypeId, presentation = null) {
  const id = String(itemTypeId || "").trim().toUpperCase();
  if (id === "BACKPACK") {
    const hasServerObj = presentation && typeof presentation === "object";
    const serverRanges = hasServerObj ? presentation.backpack_capacity_size_ranges : null;
    if (serverRanges && typeof serverRanges === "object") {
      const s = serverRanges.SMALL;
      const m = serverRanges.MEDIUM;
      const l = serverRanges.LARGE;
      const caption =
        s && m && l
          ? `Quy ước từ máy chủ: Nhỏ ${s.min_l}–${s.max_l} lít · Trung bình ${m.min_l}–${m.max_l} lít · Lớn ${l.min_l}–${l.max_l} lít.`
          : "Minh họa tham khảo; quy ước dung tích chính thức đọc từ cấu hình máy chủ.";
      return {
        src: "/static/v3/assets/catalog/scale_backpack_d2_03.svg",
        title: "So sánh dung tích Balo tham khảo",
        caption,
      };
    }
    if (hasServerObj && presentation.source === "server") {
      return {
        src: "/static/v3/assets/catalog/scale_backpack_d2_03.svg",
        title: "So sánh dung tích Balo tham khảo",
        caption: "Máy chủ chưa kích hoạt ngưỡng dung tích riêng (hình minh họa chỉ mang tính tham khảo).",
      };
    }
    const s = FALLBACK_BACKPACK_RANGES.SMALL;
    const m = FALLBACK_BACKPACK_RANGES.MEDIUM;
    const l = FALLBACK_BACKPACK_RANGES.LARGE;
    return {
      src: "/static/v3/assets/catalog/scale_backpack_d2_03.svg",
      title: "So sánh dung tích Balo tham khảo",
      caption: `Minh họa tham khảo: Nhỏ ${s.min_l}–${s.max_l} lít · Trung bình ${m.min_l}–${m.max_l} lít · Lớn ${l.min_l}–${l.max_l} lít (ngưỡng áp dụng thực tế đọc từ máy chủ).`,
    };
  }
  if (CLOTHING_SET.has(id)) {
    return {
      src: "/static/v3/assets/catalog/scale_clothing_age_d2_04.svg",
      title: "Hướng dẫn chọn cỡ Trẻ em và Người lớn",
      caption: "Trẻ em chỉ nhập chiều cao (50–170 cm); Người lớn chỉ chọn cỡ chữ XS đến XXL.",
    };
  }
  if (id === "NOTEBOOK") {
    return {
      src: "/static/v3/assets/catalog/scale_notebook_paper.svg",
      title: "So sánh khổ giấy vở (A5 · B5 · A4)",
      caption: "Số trang trắng không vượt quá tổng số trang.",
    };
  }
  if (id === "PENCIL") {
    return {
      src: "/static/v3/assets/catalog/scale_pencil_d2_04.svg",
      title: "Phân biệt Bút chì gỗ và Bút chì kim",
      caption: "Bút chì gỗ không dùng cỡ ngòi kim; bút chì kim hỗ trợ cỡ 0.5, 0.7 và 0.9 mm.",
    };
  }
  if (id === "BLANKET") {
    return {
      src: "/static/v3/assets/catalog/scale_blanket_size.svg",
      title: "So sánh kích thước Chăn",
      caption: "Phân theo 3 mức: Trẻ em, Chăn đơn và Chăn đôi.",
    };
  }
  if (id === "SCHOOL_BAG") {
    return {
      src: "/static/v3/assets/catalog/scale_school_bag.svg",
      title: "So sánh cỡ Cặp xách",
      caption: "Gồm 3 mức Nhỏ, Vừa và Lớn; cần đảm bảo quai đeo và khóa đóng mở tốt.",
    };
  }
  if (id === "PENCIL_CASE") {
    return {
      src: "/static/v3/assets/catalog/scale_pencil_case.svg",
      title: "So sánh cỡ Hộp bút",
      caption: "Gồm 3 mức Nhỏ, Vừa và Lớn cho cả hộp cứng và túi mềm.",
    };
  }
  if (id === "PILLOW") {
    return {
      src: "/static/v3/assets/catalog/scale_pillow_size.svg",
      title: "So sánh cỡ Gối",
      caption: "Gồm 3 mức Nhỏ, Vừa và Lớn.",
    };
  }
  return null;
}

export function createCatalogItemCard({ item, onInspect }) {
  const subtypes = Array.isArray(item.subtypes) && item.subtypes.length ? item.subtypes : ["GENERAL"];
  let activeSubtype = subtypes[0];

  const imgEl = el("img", {
    src: getCatalogVisualPath(item.id, activeSubtype),
    alt: `Minh họa ${tItem(item.id)} — ${tSubtype(activeSubtype, item.id)}`,
    className: "catalog-card-img",
    width: "380",
    height: "250",
    loading: "lazy",
  });

  const activeSubLabel = el("span", { className: "small muted catalog-card-sublabel" }, tSubtype(activeSubtype, item.id));

  const subButtons = subtypes.map((sub) => {
    const btn = el(
      "button",
      {
        type: "button",
        className: sub === activeSubtype ? "catalog-sub-chip is-active" : "catalog-sub-chip",
        "aria-pressed": String(sub === activeSubtype),
      },
      tSubtype(sub, item.id),
    );
    btn.addEventListener("click", () => {
      activeSubtype = sub;
      imgEl.src = getCatalogVisualPath(item.id, sub);
      imgEl.alt = `Minh họa ${tItem(item.id)} — ${tSubtype(sub, item.id)}`;
      activeSubLabel.textContent = tSubtype(sub, item.id);
      for (const b of subButtons) {
        const active = b === btn;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-pressed", String(active));
      }
    });
    return btn;
  });

  const inspectBtn = el(
    "button",
    {
      type: "button",
      className: "btn btn-outline-brand btn-sm catalog-card-cta",
      onClick: (e) => {
        if (typeof onInspect === "function") {
          onInspect(item, activeSubtype, e.currentTarget);
        }
      },
    },
    "Xem sơ đồ & thuộc tính",
  );

  const unit = tUnit(item.unit);
  const aliases = Array.isArray(item.aliases) && item.aliases.length ? item.aliases.join(", ") : "";

  return el(
    "article",
    { className: "catalog-visual-card", dataset: { itemId: item.id, category: item.category } },
    el(
      "div",
      { className: "catalog-card-media" },
      imgEl,
      el("div", { className: "catalog-ref-caption" }, CATALOG_REFERENCE_DISCLAIMER),
    ),
    el(
      "div",
      { className: "catalog-card-body" },
      el(
        "div",
        { className: "inline-between", style: "gap: 6px;" },
        el("span", { className: "badge" }, tCategory(item.category)),
        item.token_cost !== undefined
          ? el("span", { className: "small tabular-nums catalog-cost-pill" }, `${formatNumberVN(item.token_cost)} điểm / ${unit}`)
          : null,
      ),
      el("h3", { className: "catalog-card-title" }, tItem(item.id)),
      activeSubLabel,
      aliases ? el("div", { className: "small muted catalog-card-alias" }, `Gọi khác: ${aliases}`) : null,
      subtypes.length > 1
        ? el("div", { className: "catalog-sub-chips", role: "group", "aria-label": `Phân loại của ${tItem(item.id)}` }, subButtons)
        : null,
      el("div", { className: "catalog-card-footer" }, inspectBtn),
    ),
  );
}

function resolveInspectorFieldLabel(field, spec, isRequestMode) {
  if (field && typeof field.label === "string" && field.label.trim()) {
    return field.label.trim();
  }
  const key = field?.key;
  if (isRequestMode && (key === "min_capacity_l" || (spec?.item_type_id === "BACKPACK" && key === "capacity_l"))) {
    return "Dung tích tối thiểu (lít)";
  }
  return tAttrKey(key);
}

export function createVisualInspectorPanel({
  item,
  spec,
  mode = "donation",
  initialSubtype = null,
  presentation = null,
  onClose = null,
  embeddedInModal = false,
  onModeChange = null,
}) {
  const isRequestMode = mode === "request";
  const subtypes = Array.isArray(spec?.subtype?.options) && spec.subtype.options.length
    ? spec.subtype.options
    : Array.isArray(item?.subtypes) && item.subtypes.length
      ? item.subtypes
      : ["GENERAL"];
  let selectedSubtype = subtypes.includes(initialSubtype) ? initialSubtype : subtypes[0];

  const mainImg = el("img", {
    src: getCatalogVisualPath(spec.item_type_id, selectedSubtype),
    alt: `Sơ đồ minh họa ${tItem(spec.item_type_id)} — ${tSubtype(selectedSubtype, spec.item_type_id)}`,
    className: "catalog-inspector-img",
    width: "380",
    height: "250",
  });

  const subHeading = el("div", { className: "small muted" }, `Phân loại: ${tSubtype(selectedSubtype, spec.item_type_id)}`);

  const subTabButtons = subtypes.map((sub) => {
    const btn = el(
      "button",
      {
        type: "button",
        className: sub === selectedSubtype ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm",
        "aria-pressed": String(sub === selectedSubtype),
      },
      tSubtype(sub, spec.item_type_id),
    );
    btn.addEventListener("click", () => {
      selectedSubtype = sub;
      mainImg.src = getCatalogVisualPath(spec.item_type_id, sub);
      mainImg.alt = `Sơ đồ minh họa ${tItem(spec.item_type_id)} — ${tSubtype(sub, spec.item_type_id)}`;
      subHeading.textContent = `Phân loại: ${tSubtype(sub, spec.item_type_id)}`;
      for (const b of subTabButtons) {
        const active = b === btn;
        b.className = active ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm";
        b.setAttribute("aria-pressed", String(active));
      }
    });
    return btn;
  });

  const fields = Array.isArray(spec.fields) ? spec.fields : [];
  const attrPills = fields.length
    ? el(
        "div",
        { className: "catalog-attr-pills" },
        fields.map((f) => {
          const valPreview = Array.isArray(f.values)
            ? f.values.map((v) => tEnumValue(v, f.key)).join(" · ")
            : f.min !== undefined || f.max !== undefined
              ? `${f.min ?? 0}–${f.max ?? "..."}`
              : "Nhập ngắn";
          return el(
            "div",
            { className: f.required || f.submit_requires === "YES" ? "catalog-attr-pill is-required" : "catalog-attr-pill" },
            el("div", { className: "catalog-attr-pill-head" }, el("strong", {}, resolveInspectorFieldLabel(f, spec, isRequestMode)), el("span", { className: "small" }, f.required ? "Bắt buộc" : "Tùy chọn")),
            el("div", { className: "small muted" }, valPreview),
            f.submit_requires === "YES"
              ? el("div", { className: "small", style: "color: var(--brand); font-weight: 700;" }, "Cần xác nhận Có trước khi gửi")
              : null,
          );
        }),
      )
    : el("p", { className: "muted", style: "margin:0" }, "Loại vật phẩm này không yêu cầu thêm thuộc tính bổ sung.");

  const scaleInfo = getScaleDiagramInfo(spec.item_type_id, presentation);
  const scaleBlock = scaleInfo
    ? el(
        "div",
        { className: "catalog-scale-box stack" },
        el("h4", { style: "margin:0" }, scaleInfo.title),
        el("img", {
          src: scaleInfo.src,
          alt: scaleInfo.title,
          className: "catalog-scale-img",
          width: "820",
          height: "360",
        }),
        el("div", { className: "inline-between" }, el("span", { className: "small muted" }, scaleInfo.caption), el("span", { className: "catalog-ref-badge" }, CATALOG_REFERENCE_DISCLAIMER)),
      )
    : null;

  const fieldRows = fields.map((f) =>
    el(
      "tr",
      {},
      el(
        "td",
        {},
        el("strong", {}, resolveInspectorFieldLabel(f, spec, isRequestMode)),
        f.submit_requires === "YES"
          ? el("div", { className: "small", style: "color:var(--brand);font-weight:700;" }, 'Cần xác nhận "Có" trước khi gửi')
          : null,
      ),
      el("td", {}, tKind(f.kind)),
      el("td", {}, f.required ? "Bắt buộc" : "Tùy chọn"),
      el("td", {}, tOperator(f.operator || "eq")),
      el(
        "td",
        {},
        Array.isArray(f.values)
          ? f.values.map((v) => tEnumValue(v, f.key)).join(", ")
          : f.min !== undefined || f.max !== undefined
            ? `Từ ${f.min ?? "0"} đến ${f.max ?? "không giới hạn"}`
            : "Văn bản ngắn",
      ),
    ),
  );

  let modeSwitchBar = null;
  if (typeof onModeChange === "function") {
    const btnDonor = el(
      "button",
      {
        type: "button",
        role: "tab",
        className: !isRequestMode ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm",
        "aria-selected": String(!isRequestMode),
        dataset: { catalogMode: "donation" },
        onClick: () => { if (mode !== "donation") onModeChange("donation", selectedSubtype); },
      },
      "Thông tin quyên góp",
    );
    const btnRecip = el(
      "button",
      {
        type: "button",
        role: "tab",
        className: isRequestMode ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm",
        "aria-selected": String(isRequestMode),
        dataset: { catalogMode: "request" },
        onClick: () => { if (mode !== "request") onModeChange("request", selectedSubtype); },
      },
      "Điều kiện yêu cầu",
    );
    modeSwitchBar = el("div", { className: "mode-toggle-bar", role: "tablist", "aria-label": "Chọn chế độ xem thuộc tính" }, btnDonor, btnRecip);
  }

  const closeBtn = !embeddedInModal
    ? el(
        "button",
        {
          type: "button",
          className: "btn btn-secondary btn-sm",
          onClick: () => {
            if (typeof onClose === "function") onClose();
          },
        },
        "× Đóng chi tiết",
      )
    : null;

  const headerRow = embeddedInModal
    ? el(
        "div",
        { className: "inline-between" },
        el(
          "div",
          { className: "small muted meta-lines" },
          el("span", {}, `Đơn vị: ${spec.unit ? tUnit(spec.unit) : "Chưa có dữ liệu đơn vị"}`),
          el("span", {}, `Phân loại: ${spec.subtype?.required ? "Bắt buộc chọn" : "Tùy chọn (có thể không chỉ định)"}`),
          el("span", {}, isRequestMode ? "Chọn tình trạng tối thiểu" : "Khai báo tình trạng thực tế"),
          !isRequestMode && spec.expiry_date?.applicable
            ? el("span", {}, spec.expiry_date.required ? "Bắt buộc hạn sử dụng" : "Hạn sử dụng (nếu có)")
            : null,
        ),
        modeSwitchBar,
      )
    : el(
        "div",
        { className: "inline-between" },
        el(
          "div",
          {},
          el("h3", { style: "margin:0" }, `${tItem(spec.item_type_id)} · ${tCategory(spec.category)}`),
          el(
            "p",
            { className: "small muted", style: "margin: 4px 0 0;" },
            `Đơn vị: ${spec.unit ? tUnit(spec.unit) : "Chưa có dữ liệu đơn vị"} · Phân loại: ${spec.subtype?.required ? "Bắt buộc chọn" : "Tùy chọn (có thể không chỉ định)"} · ${isRequestMode ? "Chọn tình trạng tối thiểu" : "Khai báo tình trạng thực tế"}${!isRequestMode && spec.expiry_date?.applicable ? (spec.expiry_date.required ? " · Bắt buộc hạn sử dụng" : " · Hạn sử dụng (nếu có)") : ""}`,
          ),
        ),
        closeBtn,
      );

  const panel = el(
    "div",
    { className: embeddedInModal ? "catalog-inspector-modal-content stack" : "card catalog-inspector stack" },
    headerRow,
    subtypes.length > 1
      ? el("div", { className: "inline-row", role: "group", "aria-label": "Chọn phân loại minh họa" }, subTabButtons)
      : null,
    el(
      "div",
      { className: "catalog-inspector-grid" },
      el(
        "div",
        { className: "catalog-inspector-figure stack" },
        mainImg,
        el("div", { className: "inline-between" }, subHeading, el("span", { className: "catalog-ref-badge" }, CATALOG_REFERENCE_DISCLAIMER)),
      ),
      el(
        "div",
        { className: "stack" },
        el("h4", { style: "margin:0" }, isRequestMode ? "Điều kiện yêu cầu có thể đặt (tùy chọn theo máy chủ)" : "Thuộc tính & xác nhận an toàn khi quyên góp"),
        attrPills,
      ),
    ),
    scaleBlock,
    fieldRows.length
      ? el(
          "details",
          { className: "catalog-table-details" },
          el("summary", {}, "Xem bảng quy tắc thuộc tính đầy đủ"),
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
                  el("th", {}, "Thuộc tính"),
                  el("th", {}, "Định dạng"),
                  el("th", {}, "Mức yêu cầu"),
                  el("th", {}, "Cách so khớp"),
                  el("th", {}, "Giá trị cho phép"),
                ),
              ),
              el("tbody", {}, fieldRows),
            ),
          ),
        )
      : null,
  );

  panel._closeBtn = closeBtn;
  return panel;
}
