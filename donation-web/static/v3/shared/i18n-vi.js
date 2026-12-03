/**
 * Bộ trợ giúp Việt hóa toàn diện cho Xiu Nhiều "Tráo" (G1-03).
 * Đồng bộ 34 loại vật phẩm, phân loại theo ngữ cảnh (khắc phục lỗi lệch 1 dòng của subtype trong RC0 labels_vi.json),
 * thuộc tính, enum, trạng thái tách theo miền, dịch lỗi & field_paths, và tải metadata từ
 * GET /api/v3/phase2/catalog/presentation khi máy chủ đã bật Phase 2 (fallback an toàn khi chưa mount).
 * Tuyệt đối không dùng DOM không an toàn; chỉ tạo phần tử bằng createElement/textContent.
 */
import { clear, el } from "./dom.js";

export const BRAND_NAME = 'Xiu Nhiều "Tráo"';
export const BRAND_TAGLINE = "Vẻ ngoài hơi ngầu, lòng giàu tia nắng — Xiu nhiều 'tráo' nhẹ, chia sẻ thêm vui!";
export const BRAND_SUBLINE = 'Xiu Nhiều "Tráo" · Chuyền tay món lành, nối nhịp yêu thương';
export const FOOTER_CREDIT = "Dự án CSC10014 - Nhóm F6U";

export const BASE_LABELS_VI = {
  item: {
    BACKPACK: "Balo",
    SCHOOL_BAG: "Cặp xách",
    NOTEBOOK: "Vở",
    TEXTBOOK: "Sách giáo khoa",
    REFERENCE_BOOK: "Sách tham khảo",
    BALLPOINT_PEN: "Bút bi",
    PENCIL: "Bút chì",
    ERASER: "Tẩy",
    RULER: "Thước",
    PENCIL_CASE: "Hộp bút",
    T_SHIRT: "Áo thun",
    SHIRT: "Áo sơ mi",
    JACKET: "Áo khoác",
    TROUSERS: "Quần dài",
    SHORTS: "Quần ngắn",
    SKIRT: "Váy",
    SHOES: "Giày",
    SANDALS: "Dép",
    SOCKS: "Tất",
    INSTANT_NOODLES: "Mì gói",
    RICE: "Gạo đóng gói",
    BISCUITS: "Bánh đóng gói",
    CANNED_FOOD: "Đồ hộp",
    WATER: "Nước đóng chai",
    UHT_MILK: "Sữa tiệt trùng",
    JUICE: "Nước trái cây đóng hộp",
    BLANKET: "Chăn",
    PILLOW: "Gối",
    MAT: "Chiếu",
    BED_SHEET: "Ga trải giường",
    TOWEL: "Khăn",
    SOAP: "Xà phòng",
    TOOTHBRUSH: "Bàn chải",
    TOOTHPASTE: "Kem đánh răng",
  },
  category: {
    SCHOOL_SUPPLIES: "Đồ dùng học tập",
    CLOTHING: "Quần áo & giày dép",
    PACKAGED_FOOD: "Thực phẩm đóng gói",
    BEVERAGE: "Đồ uống",
    OTHER: "Đồ dùng sinh hoạt khác",
  },
  unit: {
    BOOK: "quyển",
    PACK: "gói/đơn vị đóng gói",
    PAIR: "đôi",
    PIECE: "món",
    BOTTLE: "chai",
    BOX: "hộp",
    SET: "bộ",
  },
  attribute: {
    age_group: "Đối tượng sử dụng",
    allergens: "Thành phần gây dị ứng",
    blank_pages: "Số trang trắng",
    capacity_l: "Dung tích (lít)",
    child_height_cm: "Chiều cao trẻ em (cm)",
    closure_works: "Bộ phận đóng mở hoạt động",
    complete_pair: "Đủ đôi",
    edition: "Ấn bản",
    grade: "Khối lớp",
    ink_color: "Màu mực",
    laptop_compartment: "Có ngăn máy tính",
    lead_grade: "Độ cứng ruột bút",
    lead_size_mm: "Cỡ ruột bút (mm)",
    length_cm: "Chiều dài (cm)",
    material: "Chất liệu",
    max_laptop_inches: "Cỡ máy tính tối đa (inch)",
    net_g: "Khối lượng tịnh (g)",
    pages: "Tổng số trang",
    paper_size: "Khổ giấy",
    product: "Tên sản phẩm",
    sealed: "Bao bì còn nguyên",
    size: "Kích thước",
    size_eu: "Cỡ giày/dép EU",
    strap_intact: "Quai đeo nguyên vẹn",
    straps_intact: "Các quai đeo nguyên vẹn",
    subject: "Môn học",
    title: "Tên sách",
    volume_ml: "Dung tích (ml)",
    water_resistance: "Khả năng chống nước",
    width_cm: "Chiều rộng (cm)",
    works: "Hoạt động tốt",
    zipper_works: "Khóa kéo hoạt động",
  },
  // Bản đã sửa chính xác từng mã subtype (RC0 labels_vi.json bị lệch 1 dòng từ HAND_CARRY trở đi)
  subtype: {
    BATH: "Khăn tắm",
    CAPPED: "Có nắp",
    FABRIC: "Vải",
    FACE: "Khăn mặt",
    GENERAL: "Thông dụng",
    GRID: "Ô ly",
    HAND_CARRY: "Xách tay",
    HARD: "Hộp cứng",
    JEANS: "Bò (jean)",
    KIDS: "Trẻ em",
    LAPTOP: "Đựng máy tính",
    LIGHT: "Mỏng nhẹ",
    LINED: "Kẻ ngang",
    LONG: "Dài",
    LONG_SLEEVE: "Tay dài",
    MECHANICAL: "Bút chì kim",
    PLAIN: "Không kẻ",
    POUCH: "Túi mềm",
    RETRACTABLE: "Bấm",
    SANDAL: "Dép có quai",
    SCHOOL: "Học sinh",
    SET: "Bộ",
    SHORT: "Ngắn",
    SHORT_SLEEVE: "Tay ngắn",
    SHOULDER: "Đeo vai",
    SLIDE: "Dép lê",
    SPORT: "Thể thao",
    STRAIGHT: "Thẳng",
    WARM: "Giữ ấm",
    WOOD: "Gỗ",
  },
  contextualSubtype: {
    "BACKPACK/KIDS": "Balo trẻ em",
    "BACKPACK/SCHOOL": "Balo học sinh",
    "BACKPACK/GENERAL": "Balo thông dụng",
    "BACKPACK/LAPTOP": "Balo đựng máy tính",
    "SCHOOL_BAG/HAND_CARRY": "Cặp xách tay",
    "SCHOOL_BAG/SHOULDER": "Cặp đeo vai",
    "NOTEBOOK/GRID": "Vở ô ly",
    "NOTEBOOK/LINED": "Vở kẻ ngang",
    "NOTEBOOK/PLAIN": "Vở không kẻ",
    "TEXTBOOK/GENERAL": "Sách giáo khoa",
    "REFERENCE_BOOK/GENERAL": "Sách tham khảo",
    "BALLPOINT_PEN/CAPPED": "Bút bi có nắp",
    "BALLPOINT_PEN/RETRACTABLE": "Bút bi bấm",
    "PENCIL/WOOD": "Bút chì gỗ",
    "PENCIL/MECHANICAL": "Bút chì kim",
    "ERASER/GENERAL": "Tẩy thông dụng",
    "RULER/STRAIGHT": "Thước thẳng",
    "RULER/SET": "Bộ thước",
    "PENCIL_CASE/HARD": "Hộp bút cứng",
    "PENCIL_CASE/POUCH": "Túi bút mềm",
    "T_SHIRT/SHORT_SLEEVE": "Áo thun tay ngắn",
    "T_SHIRT/LONG_SLEEVE": "Áo thun tay dài",
    "SHIRT/SHORT_SLEEVE": "Áo sơ mi tay ngắn",
    "SHIRT/LONG_SLEEVE": "Áo sơ mi tay dài",
    "JACKET/LIGHT": "Áo khoác mỏng nhẹ",
    "JACKET/WARM": "Áo khoác giữ ấm",
    "TROUSERS/FABRIC": "Quần dài vải",
    "TROUSERS/JEANS": "Quần dài bò (jean)",
    "TROUSERS/SPORT": "Quần dài thể thao",
    "SHORTS/GENERAL": "Quần ngắn thông dụng",
    "SHORTS/SPORT": "Quần ngắn thể thao",
    "SKIRT/GENERAL": "Váy thông dụng",
    "SHOES/SPORT": "Giày thể thao",
    "SHOES/GENERAL": "Giày thông dụng",
    "SANDALS/SLIDE": "Dép lê",
    "SANDALS/SANDAL": "Dép có quai",
    "SOCKS/SHORT": "Tất cổ ngắn",
    "SOCKS/LONG": "Tất cổ dài",
    "INSTANT_NOODLES/GENERAL": "Mì gói",
    "RICE/GENERAL": "Gạo đóng gói",
    "BISCUITS/GENERAL": "Bánh đóng gói",
    "CANNED_FOOD/GENERAL": "Đồ hộp",
    "WATER/GENERAL": "Nước đóng chai",
    "UHT_MILK/GENERAL": "Sữa tiệt trùng",
    "JUICE/GENERAL": "Nước trái cây đóng hộp",
    "BLANKET/LIGHT": "Chăn mỏng",
    "BLANKET/WARM": "Chăn ấm",
    "PILLOW/GENERAL": "Gối thông dụng",
    "MAT/GENERAL": "Chiếu thông dụng",
    "BED_SHEET/GENERAL": "Ga trải giường",
    "TOWEL/FACE": "Khăn mặt",
    "TOWEL/BATH": "Khăn tắm",
    "SOAP/GENERAL": "Xà phòng",
    "TOOTHBRUSH/GENERAL": "Bàn chải đánh răng",
    "TOOTHPASTE/GENERAL": "Kem đánh răng",
  },
  enum: {
    ADULT: "Người lớn",
    CHILD: "Trẻ em",
    YES: "Có",
    NO: "Không",
    SMALL: "Nhỏ",
    MEDIUM: "Vừa",
    LARGE: "Lớn",
    SINGLE: "Đơn",
    DOUBLE: "Đôi",
    KIDS: "Trẻ em",
    BLUE: "Xanh dương",
    BLACK: "Đen",
    RED: "Đỏ",
    OTHER: "Khác",
    WATERPROOF: "Chống nước",
    RESISTANT: "Kháng nước",
    NONE: "Không chống nước",
    "13": "13 inch",
    "14": "14 inch",
    "15.6": "15.6 inch",
    "17": "17 inch",
    A4: "Khổ A4",
    A5: "Khổ A5",
    B5: "Khổ B5",
    "0.5": "0.5 mm",
    "0.7": "0.7 mm",
    "0.9": "0.9 mm",
    XS: "Cỡ XS",
    S: "Cỡ S",
    M: "Cỡ M",
    L: "Cỡ L",
    XL: "Cỡ XL",
    XXL: "Cỡ XXL",
    "65": "65 g",
    "75": "75 g",
    "100": "100 g",
    "150": "150 g",
    "180": "180 ml",
    "200": "200 ml",
    "400": "400 g",
    "500": "500 ml",
    "1000": "1.000 g",
  },
  kind: {
    enum: "Danh sách chọn",
    int: "Số nguyên",
    text: "Văn bản ngắn",
  },
  operator: {
    eq: "Khớp chính xác",
    gte: "Lớn hơn hoặc bằng",
    lte: "Nhỏ hơn hoặc bằng",
    text_eq: "Khớp văn bản (không phân biệt hoa thường)",
  },
  field: {
    item_type_id: "Loại vật phẩm",
    subtype: "Phân loại vật phẩm",
    quantity: "Số lượng",
    min_condition: "Tình trạng tối thiểu",
    condition: "Tình trạng vật phẩm",
    expiry_date: "Hạn sử dụng",
    purpose: "Mục đích sử dụng",
    revision: "Phiên bản phiếu",
    event_key: "Mã thao tác",
    counted_quantity: "Số lượng thực kiểm",
    received_at: "Thời điểm tiếp nhận",
    attributes: "Thuộc tính vật phẩm",
    requirements: "Yêu cầu thuộc tính",
    lines: "Danh sách vật phẩm",
    note: "Ghi chú",
    reason: "Lý do",
    lots: "Danh sách lô duyệt",
  },
  condition: {
    GOOD: "Tốt",
    USABLE: "Còn sử dụng được",
    UNUSABLE: "Không sử dụng được",
  },
  role: {
    DONOR: "Người quyên góp",
    RECIPIENT: "Người nhận hỗ trợ",
    ADMIN: "Quản trị viên",
  },
  reason: {
    NO_DEMAND: "Chưa có nhu cầu phù hợp",
    NO_SUPPLY: "Chưa có nguồn cung phù hợp",
    INCOMPATIBLE: "Chưa khớp điều kiện thuộc tính",
    COMPETITION: "Đang ưu tiên cho nhu cầu khác cùng đợt",
    AWAITING_CONFIRMATION: "Đang chờ xác nhận giao nhận",
    INSUFFICIENT_EVIDENCE: "Chưa đủ bằng chứng để kết luận",
    FULFILLED: "Đã được đáp ứng",
  },
  notice: {
    INTAKE_COUNTED: "Kết quả kiểm đếm",
    DONATION_REVIEWED: "Kết quả xét duyệt quyên góp",
    REQUEST_REVIEWED: "Kết quả xét duyệt yêu cầu",
    ALLOCATION_APPROVED: "Đã duyệt phân bổ",
    READY: "Sẵn sàng nhận vật phẩm",
    DONOR_RECEIPT: "Người nhận đã xác nhận",
    RECIPIENT_RECEIPT: "Xác nhận nhận vật phẩm",
    CANCELLED: "Cam kết đã hủy",
  },
  inventoryState: {
    available: "Sẵn sàng phân bổ",
    blocked_free: "Đang khóa / chưa đủ điều kiện",
    reserved: "Đã giữ chỗ",
    received: "Đã xác nhận nhận",
    withdrawn: "Đã rút khỏi kho",
  },
  algorithm: {
    A: "Phương án A — Thứ tự gửi trước (FIFO)",
    B: "Phương án B — Cân bằng công bằng theo ràng buộc",
    C: "Phương án C — Tối ưu hóa có trọng số (MILP)",
  },
  errorCode: {
    REVISION_MISMATCH: "Phiếu đã được cập nhật phiên bản mới. Vui lòng tải lại trang.",
    COUNT_ALREADY_RECORDED: "Dòng vật phẩm này đã được ghi nhận kiểm đếm ở phiên bản hiện tại.",
    EVENT_KEY_CONFLICT: "Mã thao tác bị trùng với dữ liệu khác. Vui lòng tải lại và thử lại.",
    DONATION_NOT_REVIEWABLE: "Phiếu quyên góp hiện không ở trạng thái chờ xét duyệt.",
    COUNT_EXCEEDS_DECLARED: "Số lượng thực kiểm không được lớn hơn số lượng người quyên góp đã khai báo.",
    INVALID_RECEIVED_AT: "Thời điểm tiếp nhận không hợp lệ hoặc nằm ở tương lai.",
    COUNT_REQUIRED: "Cần hoàn tất kiểm đếm thực tế cho tất cả các dòng trước khi phê duyệt nhập kho.",
    APPROVAL_EXCEEDS_COUNT: "Tổng số lượng duyệt không được vượt quá số lượng thực kiểm.",
    CATALOG_DRIFT: "Danh mục vật phẩm trên máy chủ đã thay đổi. Vui lòng tải lại.",
    LOT_CONDITION_MISMATCH: "Tình trạng lô phải khớp nguyên bản với dòng quyên góp gốc.",
    LOT_SOURCE_MISMATCH: "Thông tin lô phải khớp với dòng quyên góp nguồn.",
    ALREADY_PROCESSED: "Yêu cầu này đã được xử lý trước đó. Bản nháp hiện tại của bạn vẫn được giữ nguyên.",
  },
};

let serverPresentationCache = null;
let serverPresentationPromise = null;

/**
 * Chủ động đọc GET /api/v3/phase2/catalog/presentation khi endpoint đã mount.
 * Nếu chưa mount (404/501/503) hoặc mất mạng, trả về fallback đồng bộ cục bộ mà không gây lỗi Phase 1.
 */
export async function loadServerPresentation({ signal } = {}) {
  if (serverPresentationCache) return serverPresentationCache;
  if (serverPresentationPromise) return serverPresentationPromise;

  serverPresentationPromise = (async () => {
    try {
      const res = await fetch("/api/v3/phase2/catalog/presentation", {
        method: "GET",
        headers: { Accept: "application/json" },
        signal,
      });
      if (!res.ok) {
        return { source: "local_fallback", available: false, policy_status: "UNMOUNTED", data: null };
      }
      const data = await res.json();
      if (data && typeof data === "object") {
        // Chỉ hợp nhất các nhóm nhãn an toàn (giữ bảng subtype/contextual đã sửa của G1 làm ưu tiên nếu trùng)
        if (data.labels && typeof data.labels === "object") {
          for (const group of ["item", "category", "unit", "attribute", "enum", "field", "reason", "notice", "role"]) {
            if (data.labels[group] && typeof data.labels[group] === "object") {
              Object.assign(BASE_LABELS_VI[group], data.labels[group]);
            }
          }
        }
        serverPresentationCache = {
          source: "server",
          available: true,
          policy_status: data.policy_status || "DRAFT",
          data,
        };
        return serverPresentationCache;
      }
    } catch {
      // Im lặng chuyển về fallback cục bộ khi chưa mount hoặc offline
    } finally {
      serverPresentationPromise = null;
    }
    return { source: "local_fallback", available: false, policy_status: "UNMOUNTED", data: null };
  })();

  return serverPresentationPromise;
}

export function getCachedPresentation() {
  return serverPresentationCache;
}

export function tItem(code) {
  if (!code) return "Chưa chọn vật phẩm";
  return BASE_LABELS_VI.item[code] || "Vật phẩm chưa có nhãn";
}

export function tCategory(code) {
  if (!code) return "Khác";
  return BASE_LABELS_VI.category[code] || "Nhóm khác";
}

export function tUnit(code) {
  if (!code) return "đơn vị";
  return BASE_LABELS_VI.unit[code] || "đơn vị";
}

export function tSubtype(subtypeCode, itemTypeId = null) {
  if (!subtypeCode) return "Bất kỳ phân loại nào";
  if (itemTypeId) {
    const ctxKey = `${itemTypeId}/${subtypeCode}`;
    if (BASE_LABELS_VI.contextualSubtype[ctxKey]) {
      return BASE_LABELS_VI.contextualSubtype[ctxKey];
    }
  }
  return BASE_LABELS_VI.subtype[subtypeCode] || "Phân loại khác";
}

export function tItemWithSubtype(itemTypeId, subtypeCode = null) {
  if (!itemTypeId) return "Chưa chọn vật phẩm";
  if (subtypeCode) {
    const ctxKey = `${itemTypeId}/${subtypeCode}`;
    if (BASE_LABELS_VI.contextualSubtype[ctxKey]) {
      return BASE_LABELS_VI.contextualSubtype[ctxKey];
    }
    const subLabel = BASE_LABELS_VI.subtype[subtypeCode];
    if (subLabel) return `${tItem(itemTypeId)} — ${subLabel}`;
  }
  return tItem(itemTypeId);
}

export function tAttrKey(key) {
  if (!key) return "Thuộc tính";
  return BASE_LABELS_VI.attribute[key] || BASE_LABELS_VI.field[key] || "Thuộc tính bổ sung";
}

export function tEnumValue(val, attrKey = null) {
  if (val === null || val === undefined || val === "") return "Chưa rõ";
  const s = String(val);
  if (attrKey === "capacity_l") return `${s} lít`;
  if (attrKey === "child_height_cm" || attrKey === "length_cm" || attrKey === "width_cm") return `${s} cm`;
  if (attrKey === "pages" || attrKey === "blank_pages") return `${s} trang`;
  if (attrKey === "grade") return `Lớp ${s}`;
  if (attrKey === "size_eu") return `Cỡ ${s}`;
  if (attrKey === "max_laptop_inches") return `${s} inch`;
  if (attrKey === "lead_size_mm") return `${s} mm`;
  if (attrKey === "net_g") return `${s} g`;
  if (attrKey === "volume_ml") return `${s} ml`;
  if (Object.prototype.hasOwnProperty.call(BASE_LABELS_VI.enum, s)) {
    return BASE_LABELS_VI.enum[s];
  }
  return s;
}

export function tCondition(code) {
  if (!code) return "Chưa rõ tình trạng";
  return BASE_LABELS_VI.condition[code] || "Tình trạng chưa xác định";
}

export function tKind(kind) {
  return BASE_LABELS_VI.kind[kind] || "Dữ liệu";
}

export function tOperator(op) {
  return BASE_LABELS_VI.operator[op] || "So khớp chuẩn";
}

export function tReason(code) {
  if (!code) return "Chưa có lý do cụ thể";
  return BASE_LABELS_VI.reason[code] || "Trạng thái khác";
}

export function tNoticeType(code) {
  if (!code) return "Thông báo";
  return BASE_LABELS_VI.notice[code] || "Thông báo hệ thống";
}

export function tInventoryState(stateKey) {
  return BASE_LABELS_VI.inventoryState[stateKey] || "Trạng thái khác";
}

export function tAlgorithm(code) {
  return BASE_LABELS_VI.algorithm[code] || `Phương án ${code || ""}`.trim();
}

export function formatAttributesVi(attrs, { emptyText = "Không có thuộc tính bổ sung" } = {}) {
  if (!attrs || typeof attrs !== "object") return emptyText;
  const entries = Object.entries(attrs).filter(([, v]) => v !== null && v !== undefined && v !== "");
  if (entries.length === 0) return emptyText;
  return entries.map(([k, v]) => `${tAttrKey(k)}: ${tEnumValue(v, k)}`).join(" · ");
}

/**
 * Dịch đường dẫn kỹ thuật (VD: "lines.0.subtype", "lines.1.attributes.straps_intact")
 * sang câu tiếng Việt tự nhiên cho người dùng phổ thông.
 */
export function translateFieldPath(rawPath, { actionHint = null } = {}) {
  const path = String(rawPath || "").trim();
  if (!path) return "";

  const mAttr = /^lines\.(\d+)\.(?:attributes|requirements)\.([a-zA-Z0-9_]+)$/.exec(path);
  if (mAttr) {
    const idx = Number(mAttr[1]) + 1;
    const attrLabel = tAttrKey(mAttr[2]);
    if (actionHint === "missing") {
      return `Vật phẩm số ${idx} cần bổ sung hoặc xác nhận: ${attrLabel}`;
    }
    return `Vật phẩm số ${idx} — ${attrLabel}`;
  }

  const mLineField = /^lines\.(\d+)\.([a-zA-Z0-9_]+)$/.exec(path);
  if (mLineField) {
    const idx = Number(mLineField[1]) + 1;
    const fieldKey = mLineField[2];
    if (actionHint === "missing") {
      if (fieldKey === "subtype") return `Vật phẩm số ${idx} chưa chọn phân loại`;
      if (fieldKey === "item_type_id") return `Vật phẩm số ${idx} chưa chọn loại vật phẩm`;
      if (fieldKey === "condition" || fieldKey === "min_condition") return `Vật phẩm số ${idx} chưa chọn tình trạng`;
      if (fieldKey === "quantity") return `Vật phẩm số ${idx} chưa nhập số lượng hợp lệ`;
      if (fieldKey === "expiry_date") return `Vật phẩm số ${idx} chưa nhập hạn sử dụng`;
      return `Vật phẩm số ${idx} còn thiếu: ${BASE_LABELS_VI.field[fieldKey] || tAttrKey(fieldKey)}`;
    }
    const label = BASE_LABELS_VI.field[fieldKey] || tAttrKey(fieldKey);
    return `Vật phẩm số ${idx} — ${label}`;
  }

  const mTop = /^(?:body\.)?([a-zA-Z0-9_]+)$/.exec(path);
  if (mTop) {
    const key = mTop[1];
    return BASE_LABELS_VI.field[key] || tAttrKey(key);
  }

  return "Thông tin nhập liệu";
}

function stripTechnicalNoise(text) {
  const raw = String(text || "").trim();
  if (!raw) return "";
  if (/Traceback \(most recent call last\)|File ".*", line \d+/i.test(raw)) {
    return "Máy chủ gặp sự cố kỹ thuật tạm thời. Vui lòng thử lại sau.";
  }
  return raw;
}

/**
 * Dịch lỗi API (Phase 1 string/array detail hoặc Phase 2 ErrorDetail {code, message, field_paths})
 * thành thông báo tiếng Việt thân thiện, không lộ đường dẫn kỹ thuật hay traceback.
 */
export function formatApiErrorVi(err, fallback = "Không thể thực hiện thao tác. Vui lòng kiểm tra lại và thử lại.") {
  if (!err) return fallback;

  // Phase 2 structured ErrorDetail: { code, message, field_paths }
  const detail = err.detail;
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const codeMsg = detail.code && BASE_LABELS_VI.errorCode[detail.code];
    const baseMsg = stripTechnicalNoise(detail.message) || codeMsg;
    const paths = Array.isArray(detail.field_paths)
      ? detail.field_paths.map((p) => translateFieldPath(p)).filter(Boolean)
      : [];
    if (baseMsg && paths.length > 0) {
      return `${baseMsg} (${paths.join("; ")})`;
    }
    if (baseMsg) return baseMsg;
  }

  // FastAPI Pydantic validation array errors
  if (Array.isArray(err.errors) && err.errors.length > 0) {
    const first = err.errors[0];
    const rawMsg = String(first.msg || "");
    const loc = String(first.loc || "");
    if (loc) {
      if (/field required|missing/i.test(rawMsg)) {
        return translateFieldPath(loc, { actionHint: "missing" }) + ".";
      }
      const friendlyLoc = translateFieldPath(loc);
      const translatedTail = translateCommonEnglishError(rawMsg);
      return `${friendlyLoc}: ${translatedTail}`;
    }
    return translateCommonEnglishError(rawMsg);
  }

  const rawText = stripTechnicalNoise(typeof err === "string" ? err : err.message);
  if (!rawText) return fallback;

  // Map known backend error codes embedded in strings
  for (const [code, viMsg] of Object.entries(BASE_LABELS_VI.errorCode)) {
    if (rawText.includes(code)) return viMsg;
  }

  // Replace leading "lines.0.subtype: ..." patterns
  const pathPrefix = /^(lines\.\d+(?:\.[a-zA-Z0-9_]+)+)\s*:\s*(.+)$/.exec(rawText);
  if (pathPrefix) {
    const [, p, rest] = pathPrefix;
    if (/field required|missing|none is not an allowed/i.test(rest)) {
      return translateFieldPath(p, { actionHint: "missing" }) + ".";
    }
    return `${translateFieldPath(p)}: ${translateCommonEnglishError(rest)}`;
  }

  return translateCommonEnglishError(rawText);
}

function translateCommonEnglishError(msg) {
  const s = stripTechnicalNoise(msg);
  if (!s) return "Dữ liệu chưa đúng quy định.";
  if (/^Field required$/i.test(s)) return "Trường này là bắt buộc.";
  if (/Input should be a valid integer/i.test(s)) return "Giá trị phải là số nguyên hợp lệ.";
  if (/Input should be greater than or equal to (\d+)/i.test(s)) {
    return `Giá trị phải lớn hơn hoặc bằng ${RegExp.$1}.`;
  }
  if (/Input should be less than or equal to (\d+)/i.test(s)) {
    return `Giá trị không được vượt quá ${RegExp.$1}.`;
  }
  if (/String should have at least (\d+) character/i.test(s)) {
    return `Cần nhập tối thiểu ${RegExp.$1} ký tự.`;
  }
  if (/String should have at most (\d+) character/i.test(s)) {
    return `Chỉ được nhập tối đa ${RegExp.$1} ký tự.`;
  }
  if (/Value error,\s*/i.test(s)) {
    return s.replace(/Value error,\s*/i, "").trim();
  }
  return s;
}

/**
 * Bộ chọn tệp ảnh bằng tiếng Việt thân thiện & đạt chuẩn Accessibility (thay cho input[type=file] tiếng Anh mặc định).
 */
export function createViFilePicker({
  id,
  accept = "image/jpeg,image/png,image/webp",
  buttonText = "Chọn ảnh từ máy",
  emptyText = "Chưa chọn ảnh nào (hỗ trợ JPG, PNG, WebP · tối đa 5 MB)",
  ariaLabel = "Chọn tệp ảnh minh chứng",
  onFileChange = null,
} = {}) {
  const inputId = id || `vi-file-${Math.random().toString(36).slice(2, 8)}`;
  const statusId = `${inputId}-status`;
  let previewUrl = null;

  const nativeInput = el("input", {
    id: inputId,
    type: "file",
    accept,
    className: "sr-only",
    "aria-label": ariaLabel,
    "aria-describedby": statusId,
  });

  const triggerLabel = el(
    "label",
    {
      className: "btn btn-secondary btn-sm file-picker-trigger",
      for: inputId,
    },
    buttonText,
  );

  const fileNameSpan = el("span", { id: statusId, className: "small muted file-picker-name" }, emptyText);
  const previewBox = el("div", { className: "file-picker-preview", hidden: true });

  function revokePreview() {
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
      previewUrl = null;
    }
  }

  nativeInput.addEventListener("change", () => {
    revokePreview();
    clear(previewBox);
    const file = nativeInput.files && nativeInput.files[0] ? nativeInput.files[0] : null;
    if (!file) {
      fileNameSpan.textContent = emptyText;
      previewBox.hidden = true;
    } else {
      const kb = Math.max(1, Math.round(file.size / 1024));
      const sizeText = kb >= 1024 ? `${(kb / 1024).toFixed(1)} MB` : `${kb} KB`;
      fileNameSpan.textContent = `Đã chọn: ${file.name} (${sizeText})`;
      if (file.type && file.type.startsWith("image/")) {
        previewUrl = URL.createObjectURL(file);
        const img = el("img", {
          src: previewUrl,
          alt: `Xem trước ${file.name}`,
          className: "file-picker-thumb",
        });
        previewBox.appendChild(img);
        previewBox.hidden = false;
      }
    }
    if (typeof onFileChange === "function") {
      onFileChange(file);
    }
  });

  const wrapper = el(
    "div",
    { className: "file-picker stack" },
    el("div", { className: "file-picker-row" }, nativeInput, triggerLabel, fileNameSpan),
    previewBox,
  );

  return {
    root: wrapper,
    input: nativeInput,
    getFile: () => (nativeInput.files && nativeInput.files[0]) || null,
    reset: () => {
      revokePreview();
      nativeInput.value = "";
      fileNameSpan.textContent = emptyText;
      clear(previewBox);
      previewBox.hidden = true;
    },
    cleanup: revokePreview,
  };
}
