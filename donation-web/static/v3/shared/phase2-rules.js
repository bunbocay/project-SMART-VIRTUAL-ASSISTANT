/**
 * Quy tắc động Phase 2 (D2-01..D2-12) cho Frontend — G1-04 / G1-05 / G3-01 / G3-05.
 * Ưu tiên đọc từ GET /api/v3/phase2/catalog/presentation khi máy chủ đã kích hoạt;
 * fallback bám sát cấu trúc contract RC1 (attribute_rules.json, catalog_overlay.json, RC1_POLICY_CANDIDATE_NOT_RUNTIME.json)
 * để không tự chế quy tắc ngoài gói thống nhất.
 * Thuần hàm (pure helpers) giúp kiểm thử trực tiếp bằng Node.js và dùng chung trên mọi màn hình.
 */
import { api, isPhase2UnavailableError } from "./api-client.js";
import { tAttrKey, tEnumValue, tItem, tSubtype } from "./i18n-vi.js";

export const CLOTHING_AGE_EXCLUSIVE_TYPES = [
  "T_SHIRT",
  "SHIRT",
  "JACKET",
  "TROUSERS",
  "SHORTS",
  "SKIRT",
];

// Cấu trúc mặc định bám sát app/v3/phase2/attribute_rules.json (RC0/RC1)
export const FALLBACK_CONDITIONAL_RULES = [
  {
    id: "P2-R01",
    status: "EXISTING",
    item_type_ids: ["NOTEBOOK"],
    modes: ["donation", "request"],
    when: { all_present: ["pages", "blank_pages"] },
    assert: { lhs: "blank_pages", op: "lte_field", rhs: "pages" },
    message_vi: "Số trang trắng không được vượt tổng số trang.",
  },
  {
    id: "P2-R02",
    status: "EXISTING",
    item_type_ids: ["BACKPACK"],
    modes: ["donation", "request"],
    when: { field: "laptop_compartment", eq: "NO" },
    assert: { forbid_non_null: ["max_laptop_inches"] },
    message_vi: "Balo không có ngăn máy tính thì không nhập cỡ máy tính tối đa.",
  },
  {
    id: "P2-R03",
    status: "PROPOSED",
    item_type_ids: [...CLOTHING_AGE_EXCLUSIVE_TYPES],
    modes: ["donation", "request"],
    when: { field: "age_group", eq: "ADULT" },
    assert: { forbid_non_null: ["child_height_cm"] },
    message_vi: "Không nhập chiều cao trẻ em cho vật phẩm người lớn.",
  },
  {
    id: "P2-R04",
    status: "PROPOSED",
    item_type_ids: [...CLOTHING_AGE_EXCLUSIVE_TYPES],
    modes: ["donation", "request"],
    when: { field: "age_group", eq: "CHILD" },
    assert: { forbid_non_null: ["size"] },
    message_vi: "Không nhập kích thước người lớn cho vật phẩm trẻ em.",
  },
  {
    id: "P2-R05",
    status: "BLOCKED_POLICY",
    item_type_ids: ["BACKPACK"],
    modes: ["donation", "request"],
    when: { all_present: ["size", "capacity_l"] },
    assert: { policy_ref: "backpack_capacity_size_ranges", op: "mode_aware_capacity_size_consistency" },
    message_vi: "Kiểm tra kích thước và dung tích theo quy ước đã thống nhất.",
  },
  {
    id: "P2-R06",
    status: "PROPOSED",
    item_type_ids: ["PENCIL"],
    modes: ["donation", "request"],
    when: { subtype: "WOOD" },
    assert: { forbid_non_null: ["lead_size_mm"] },
    message_vi: "Bút chì gỗ không dùng cỡ ruột bút chì kim.",
  },
];

// Quy ước nội bộ đề xuất RC1 (D2-03) chỉ dùng làm fallback khi server chưa công bố /catalog/presentation
export const FALLBACK_BACKPACK_RANGES = {
  SMALL: { min_l: 1, max_l: 19 },
  MEDIUM: { min_l: 20, max_l: 35 },
  LARGE: { min_l: 36, max_l: 100 },
};

// Đồng bộ với app/v3/phase2/catalog_overlay.json (D2-01 / D2-02)
export const FALLBACK_ALIAS_OVERLAY = {
  exact_alias_candidates: {
    BACKPACK: ["ba lô học sinh", "balo học sinh"],
    SCHOOL_BAG: ["cặp đi học"],
    NOTEBOOK: ["cuốn tập", "quyển tập", "cuốn vở", "vở ô ly", "vở ô li"],
    BALLPOINT_PEN: ["bút mực bi"],
    PENCIL: ["viết chì"],
    ERASER: ["cục gôm", "cục tẩy", "gôm tẩy"],
    INSTANT_NOODLES: ["mì ăn liền", "mì tôm"],
    BLANKET: ["mền"],
    SOAP: ["xà bông"],
    SHORTS: ["quần đùi"],
    BED_SHEET: ["drap giường"],
  },
  clarify: {
    "bì": ["BACKPACK", "SCHOOL_BAG"],
    "cặp": ["BACKPACK", "SCHOOL_BAG"],
    "bút": ["BALLPOINT_PEN", "PENCIL"],
    "viết": ["BALLPOINT_PEN", "PENCIL"],
    "bút mực": ["BALLPOINT_PEN"],
    tap: ["NOTEBOOK"],
    vo: ["NOTEBOOK", "SOCKS"],
  },
  unsupported_until_contract_review: ["bút mực nước", "bút máy", "áo gió"],
  negative_context_examples: [
    "tập thể dục",
    "tập chạy",
    "tập trung",
    "tập luyện",
    "viết bài",
    "mì đã nấu",
  ],
  subtype_hints: {
    "vở ô ly": "GRID",
    "vở ô li": "GRID",
    "ba lô học sinh": "SCHOOL",
    "balo học sinh": "SCHOOL",
  },
  display_groups: {
    "Bút": ["BALLPOINT_PEN", "PENCIL"],
    "Túi, cặp": ["BACKPACK", "SCHOOL_BAG"],
    "Vở, sách": ["NOTEBOOK", "TEXTBOOK", "REFERENCE_BOOK"],
  },
};

let runtimePresentation = {
  loaded: false,
  source: "fallback_rc1",
  policy_status: "UNMOUNTED",
  conditional_rules: FALLBACK_CONDITIONAL_RULES,
  backpack_capacity_size_ranges: FALLBACK_BACKPACK_RANGES,
  display_groups: FALLBACK_ALIAS_OVERLAY.display_groups,
};

let presentationInFlight = null;

export async function syncPhase2Presentation({ signal } = {}) {
  if (runtimePresentation.loaded) return runtimePresentation;
  if (presentationInFlight) return presentationInFlight;

  presentationInFlight = (async () => {
    try {
      const data = await api.getPhase2Presentation({ signal });
      if (data && typeof data === "object") {
        runtimePresentation = {
          loaded: true,
          source: "server",
          policy_status: data.policy_status || "DRAFT",
          conditional_rules:
            Array.isArray(data.conditional_rules)
              ? data.conditional_rules.filter(rule => rule.status === "EXISTING")
              : [],
          backpack_capacity_size_ranges:
            data.conditional_rules?.some(rule => rule.id === "P2-R05" && rule.status === "EXISTING") && data.backpack_capacity_size_ranges && typeof data.backpack_capacity_size_ranges === "object"
              ? data.backpack_capacity_size_ranges
              : null,
          display_groups:
            data.display_groups && typeof data.display_groups === "object"
              ? data.display_groups
              : FALLBACK_ALIAS_OVERLAY.display_groups,
        };
        return runtimePresentation;
      }
    } catch (err) {
      if (isPhase2UnavailableError(err)) {
        runtimePresentation = {
          ...runtimePresentation,
          loaded: true,
          source: "fallback_rc1",
          policy_status: "UNMOUNTED",
        };
      }
    } finally {
      presentationInFlight = null;
    }
    return runtimePresentation;
  })();

  return presentationInFlight;
}

export function getActivePresentation() {
  return runtimePresentation;
}

export function normalizeTextVi(raw) {
  return String(raw || "")
    .normalize("NFC")
    .trim()
    .toLowerCase()
    .replace(/\s+/g, " ");
}

export function stripDiacriticsVi(raw) {
  return normalizeTextVi(raw)
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g, "d");
}

function hasVal(v) {
  return v !== undefined && v !== null && String(v).trim() !== "";
}

/**
 * Xác định các trường thuộc tính cần ẩn/khóa theo quy tắc động (P2-R02, P2-R03, P2-R04, P2-R06).
 */
export function getFieldVisibility({
  itemTypeId,
  mode = "donation",
  subtype = "",
  attributes = {},
  rules = null,
} = {}) {
  const activeRules = Array.isArray(rules) ? rules : runtimePresentation.conditional_rules;
  const hiddenKeys = new Set();
  const messages = new Map();

  for (const rule of activeRules || []) {
    if (runtimePresentation.source === "server" && !rules && rule?.status !== "EXISTING") continue;
    if (!rule || !Array.isArray(rule.item_type_ids) || !rule.item_type_ids.includes(itemTypeId)) continue;
    if (Array.isArray(rule.modes) && !rule.modes.includes(mode)) continue;
    const assertion = rule.assert || rule.assertion;
    if (!assertion || !Array.isArray(assertion.forbid_non_null) || !assertion.forbid_non_null.length) continue;

    const when = rule.when || {};
    let matched = false;
    if (when.field && when.eq !== undefined) {
      matched = String(attributes?.[when.field] ?? "") === String(when.eq);
    } else if (when.subtype !== undefined) {
      matched = String(subtype ?? "") === String(when.subtype);
    }

    if (matched) {
      for (const k of assertion.forbid_non_null) {
        hiddenKeys.add(k);
        if (rule.message_vi) messages.set(k, rule.message_vi);
      }
    }
  }

  return { hiddenKeys, disabledKeys: new Set(hiddenKeys), messages };
}

/**
 * Tìm các trường đang có dữ liệu cũ nhưng nay bị cấm sau khi người dùng đổi lựa chọn điều khiển.
 */
export function findStaleFieldKeys({
  itemTypeId,
  mode = "donation",
  subtype = "",
  attributes = {},
  rules = null,
} = {}) {
  const { hiddenKeys } = getFieldVisibility({ itemTypeId, mode, subtype, attributes, rules });
  const stale = [];
  for (const key of hiddenKeys) {
    if (hasVal(attributes?.[key])) {
      stale.push(key);
    }
  }
  return stale;
}

/**
 * Loại bỏ hoàn toàn các trường không áp dụng khỏi payload trước khi gửi lên máy chủ.
 */
export function stripForbiddenFields(attributes = {}, hiddenKeys = new Set()) {
  const clean = {};
  for (const [k, v] of Object.entries(attributes || {})) {
    if (hiddenKeys && hiddenKeys.has(k)) continue;
    if (!hasVal(v)) continue;
    clean[k] = v;
  }
  return clean;
}

/**
 * D2-03: Kiểm tra ràng buộc kích thước và dung tích balo (BACKPACK) theo chế độ Donor/Recipient.
 * - Donor (supply): dung tích thực tế phải nằm trong [min_l, max_l] của size đã chọn.
 * - Recipient (demand): dung tích là tối thiểu (min); hợp lệ khi max_l của size >= min (có giao khả thi).
 * - Khi chỉ nhập dung tích, trả về suggestedSize để gợi ý trực quan (không tự chèn giá trị chưa xác nhận).
 */
export function validateBackpackSizeCapacity({
  mode = "donation",
  size = "",
  capacityL = null,
  ranges = null,
} = {}) {
  const activeRanges = ranges ?? runtimePresentation.backpack_capacity_size_ranges;
  const hasSize = hasVal(size);
  const hasCap = hasVal(capacityL);

  if (!hasCap) {
    return { ok: true, message: "", suggestedSize: null };
  }

  const cap = Number(capacityL);
  if (!Number.isInteger(cap) || cap < 1 || cap > 100) {
    return { ok: false, message: "Dung tích balo phải là số nguyên từ 1 đến 100 lít.", suggestedSize: null };
  }

  let suggestedSize = null;
  if (activeRanges) {
    for (const [sz, rng] of Object.entries(activeRanges)) {
      if (rng && cap >= rng.min_l && cap <= rng.max_l) {
        suggestedSize = sz;
        break;
      }
    }
  }

  if (!hasSize || !activeRanges || !activeRanges[size]) {
    return { ok: true, message: "", suggestedSize };
  }

  const rng = activeRanges[size];
  const sizeVi = tEnumValue(size, "size");

  if (mode === "donation") {
    if (cap < rng.min_l || cap > rng.max_l) {
      return {
        ok: false,
        message: `Với balo cỡ ${sizeVi}, dung tích thực tế cần nằm trong khoảng ${rng.min_l}–${rng.max_l} lít (bạn đang nhập ${cap} lít).`,
        suggestedSize,
      };
    }
    return { ok: true, message: "", suggestedSize };
  }

  // Recipient demand: capacity_l là dung tích tối thiểu, size là exact -> cần max_l >= cap
  if (rng.max_l < cap) {
    return {
      ok: false,
      message: `Balo cỡ ${sizeVi} có dung tích tối đa ${rng.max_l} lít, không thể đáp ứng yêu cầu tối thiểu ${cap} lít.`,
      suggestedSize,
    };
  }
  return { ok: true, message: "", suggestedSize };
}

/**
 * Kiểm tra toàn bộ quy tắc điều kiện cho 1 dòng vật phẩm trước khi gửi.
 */
export function validateConditionalLine({
  itemTypeId,
  mode = "donation",
  subtype = "",
  attributes = {},
  rules = null,
  ranges = null,
} = {}) {
  const errors = [];
  const { hiddenKeys, messages } = getFieldVisibility({ itemTypeId, mode, subtype, attributes, rules });

  for (const key of hiddenKeys) {
    if (hasVal(attributes?.[key])) {
      errors.push(messages.get(key) || `Không được nhập trường ${tAttrKey(key)} với lựa chọn hiện tại.`);
    }
  }

  // P2-R01: NOTEBOOK blank_pages <= pages
  if (itemTypeId === "NOTEBOOK" && hasVal(attributes?.pages) && hasVal(attributes?.blank_pages)) {
    const pages = Number(attributes.pages);
    const blank = Number(attributes.blank_pages);
    if (Number.isFinite(pages) && Number.isFinite(blank) && blank > pages) {
      errors.push("Số trang trắng không được vượt tổng số trang.");
    }
  }

  // P2-R05 / D2-03: BACKPACK size & capacity_l
  if (itemTypeId === "BACKPACK") {
    const bp = validateBackpackSizeCapacity({
      mode,
      size: attributes?.size,
      capacityL: attributes?.capacity_l,
      ranges,
    });
    if (!bp.ok && bp.message) {
      errors.push(bp.message);
    }
  }

  return { ok: errors.length === 0, errors, hiddenKeys };
}

/**
 * Gợi ý alias phía giao diện theo D2-01/D2-02 (phối hợp với /catalog/lookup của G2).
 * - Từ không dấu hoặc mơ hồ chỉ gợi ý & yêu cầu người dùng xác nhận, không tự ép loại/phân loại.
 * - Các món chưa hỗ trợ (bút máy, bút mực nước, áo gió) báo rõ "chưa hỗ trợ" và không map sai.
 * - Ngữ cảnh phủ định/không phải vật phẩm (tập thể dục, viết bài, mì đã nấu) không tạo gợi ý chọn vật phẩm.
 */
export function resolveAliasHint(rawQuery) {
  const norm = normalizeTextVi(rawQuery);
  if (!norm) return null;

  for (const neg of FALLBACK_ALIAS_OVERLAY.negative_context_examples) {
    if (norm === neg || norm.includes(neg)) {
      return {
        status: "NEGATIVE_CONTEXT",
        message: `"${rawQuery.trim()}" không phải vật phẩm quyên góp hợp lệ. Vui lòng nhập tên món đồ cụ thể.`,
        candidates: [],
      };
    }
  }

  for (const unsup of FALLBACK_ALIAS_OVERLAY.unsupported_until_contract_review) {
    if (norm === unsup || stripDiacriticsVi(norm) === stripDiacriticsVi(unsup)) {
      return {
        status: "UNSUPPORTED",
        message: `Hiện hệ thống chưa hỗ trợ loại "${rawQuery.trim()}" trong danh mục 34 vật phẩm chuẩn (không tự quy đổi sang loại khác).`,
        candidates: [],
      };
    }
  }

  if (Object.prototype.hasOwnProperty.call(FALLBACK_ALIAS_OVERLAY.clarify, norm)) {
    const cands = FALLBACK_ALIAS_OVERLAY.clarify[norm];
    return {
      status: "CLARIFY",
      message: `"${rawQuery.trim()}" có thể khớp nhiều vật phẩm. Hãy chọn đúng loại bạn muốn:`,
      candidates: cands.map((id) => ({ id, label: tItem(id) })),
    };
  }

  // Khớp chính xác có dấu trong overlay
  for (const [itemId, aliases] of Object.entries(FALLBACK_ALIAS_OVERLAY.exact_alias_candidates)) {
    for (const alias of aliases) {
      if (norm === normalizeTextVi(alias)) {
        const subHint = FALLBACK_ALIAS_OVERLAY.subtype_hints[norm] || null;
        return {
          status: "EXACT_ALIAS",
          itemTypeId: itemId,
          suggestedSubtype: subHint,
          message: subHint
            ? `Gợi ý khớp: ${tItem(itemId)} (gợi ý phân loại: ${tSubtype(subHint, itemId)} — bấm để áp dụng và kiểm tra lại).`
            : `Gợi ý khớp tên địa phương: ${tItem(itemId)} (bấm để chọn).`,
          candidates: [{ id: itemId, label: tItem(itemId), suggestedSubtype: subHint }],
        };
      }
    }
  }

  // Khớp không dấu: CHỈ gợi ý hỏi lại, không tự xác nhận (D2-02)
  const normNoAccent = stripDiacriticsVi(norm);
  if (Object.prototype.hasOwnProperty.call(FALLBACK_ALIAS_OVERLAY.clarify, normNoAccent)) {
    const cands = FALLBACK_ALIAS_OVERLAY.clarify[normNoAccent];
    return {
      status: "SUGGESTION",
      message: `Từ không dấu "${rawQuery.trim()}" cần bạn xác nhận đúng vật phẩm:`,
      candidates: cands.map((id) => ({ id, label: tItem(id) })),
    };
  }

  const accentFreeMatches = [];
  for (const [itemId, aliases] of Object.entries(FALLBACK_ALIAS_OVERLAY.exact_alias_candidates)) {
    for (const alias of aliases) {
      if (normNoAccent === stripDiacriticsVi(alias)) {
        accentFreeMatches.push({ id: itemId, label: tItem(itemId) });
        break;
      }
    }
  }
  if (accentFreeMatches.length > 0) {
    return {
      status: "SUGGESTION",
      message: `Gợi ý cho cụm không dấu "${rawQuery.trim()}" (chưa tự động chọn, hãy bấm xác nhận):`,
      candidates: accentFreeMatches,
    };
  }

  return null;
}

/**
 * D2-09: Định dạng nhãn Lượt hỗ trợ AI tách biệt hoàn toàn với Điểm yêu cầu vật phẩm.
 * Nếu limit là null => "Chưa thiết lập hạn mức AI" (tuyệt đối không ghi "vô hạn").
 */
export function formatAiAllowanceLabel(allowance) {
  if (!allowance || allowance.limit === null || allowance.limit === undefined) {
    return "Chưa thiết lập hạn mức AI";
  }
  const rem = allowance.remaining ?? Math.max(0, allowance.limit - (allowance.used || 0) - (allowance.reserved || 0));
  if (rem === 0) return "Đã hết lượt hỗ trợ AI trong ngày";
  const period = allowance.period_local ? ` (ngày ${allowance.period_local})` : "";
  return `Còn ${rem}/${allowance.limit} lượt hỗ trợ AI${period} · đang xử lý: ${allowance.reserved ?? 0}`;
}

/**
 * G3-05: Định dạng số lượng kiểm đếm cho chủ phiếu (Donor) — phân biệt rõ null với 0.
 */
export function formatOwnerIntakeCount(countedQuantity) {
  if (countedQuantity === null || countedQuantity === undefined) {
    return "Chưa kiểm đếm / lô lịch sử";
  }
  if (Number(countedQuantity) === 0) {
    return "0 - đã kiểm đếm";
  }
  return String(countedQuantity);
}

/**
 * G3-05: Lọc dữ liệu kiểm đếm cho Donor — tuyệt đối loại bỏ checked_by và note nội bộ của Admin.
 */
export function sanitizeOwnerIntakeOut(raw) {
  if (!raw || typeof raw !== "object") return { donation_id: null, revision: null, lines: [] };
  const rawLines = Array.isArray(raw.lines) ? raw.lines : [];
  return {
    donation_id: raw.donation_id ?? null,
    revision: raw.revision ?? null,
    lines: rawLines.map((ln) => ({
      donation_line_id: ln.donation_line_id,
      item_type_id: ln.item_type_id,
      declared_quantity: ln.declared_quantity,
      counted_quantity: ln.counted_quantity === undefined ? null : ln.counted_quantity,
      approved_quantity: ln.approved_quantity ?? 0,
    })),
  };
}

/**
 * G3-05: Phân rã 5 trạng thái kho chuẩn từ dữ liệu LotOut (available, blocked_free, reserved, received, withdrawn).
 */
export const INVENTORY_FIVE_STATES = [
  { key: "available", label: "Khả dụng", tone: "success", icon: "✓" },
  { key: "blocked_free", label: "Đang khóa / không đủ điều kiện", tone: "warning", icon: "!" },
  { key: "reserved", label: "Đang giữ chỗ phân bổ", tone: "info", icon: "•" },
  { key: "received", label: "Đã xác nhận nhận", tone: "success", icon: "★" },
  { key: "withdrawn", label: "Đã rút / thu hồi", tone: "neutral", icon: "—" },
];

export function computeLotFiveStates(lot) {
  if (!lot || typeof lot !== "object") {
    return { available: 0, blocked_free: 0, reserved: 0, received: 0, withdrawn: 0 };
  }
  const approved = Number(lot.approved_quantity ?? 0);
  const withdrawn = Number(lot.withdrawn_quantity ?? 0);
  const reserved = Number(lot.reserved_quantity ?? 0);
  const received = Number(lot.received_quantity ?? lot.delivered_quantity ?? 0);
  const rawFree = Math.max(0, approved - withdrawn - reserved - received);

  let available = 0;
  let blocked_free = 0;

  if (typeof lot.blocked_free_quantity === "number") {
    blocked_free = Math.max(0, lot.blocked_free_quantity);
    available = typeof lot.available_quantity === "number" ? Math.max(0, lot.available_quantity) : Math.max(0, rawFree - blocked_free);
  } else if (lot.status === "BLOCKED") {
    available = 0;
    blocked_free = rawFree;
  } else {
    available = typeof lot.available_quantity === "number" ? Math.max(0, lot.available_quantity) : rawFree;
    blocked_free = Math.max(0, rawFree - available);
  }

  return { available, blocked_free, reserved, received, withdrawn };
}

/**
 * D2-08: Định dạng tỷ lệ báo cáo — nếu null (mẫu số 0) bắt buộc trả về "Không áp dụng", tuyệt đối không ghi "0%".
 */
export function formatRatioVi(ratio) {
  if (ratio === null || ratio === undefined || typeof ratio !== "number" || Number.isNaN(ratio)) {
    return "Không áp dụng";
  }
  return `${(ratio * 100).toFixed(1).replace(".", ",")}%`;
}

/**
 * Chuyển đổi giá trị input datetime-local sang chuỗi UTC ISO-8601 kết thúc bằng "Z" theo contract Phase 2.
 */
export function toUtcIsoZ(localInputValue) {
  const s = String(localInputValue || "").trim();
  if (!s) return "";
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?Z$/.test(s)) return s;
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return "";
  return d.toISOString().replace(/\.\d{3}Z$/, "Z");
}

export function nowLocalDateTimeInputValue() {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}`;
}

export function generateOperationKey(prefix = "op") {
  const rand = Math.random().toString(36).slice(2, 8);
  return `${prefix}-${Date.now()}-${rand}`.replace(/[^A-Za-z0-9_.:-]/g, "").slice(0, 100);
}
