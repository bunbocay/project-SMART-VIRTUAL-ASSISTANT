/**
 * Domain-separated status & enum display mapping.
 * Không gộp enum giữa các domain; NEEDS_REVIEW không bao giờ là Condition.
 * Dùng ký hiệu + chữ, không truyền trạng thái chỉ bằng màu.
 */
import { el } from "./dom.js";

const DOMAIN_MAPS = {
  donor_form: {
    DRAFT: { label: "Bản nháp", tone: "neutral", icon: "○" },
    PENDING_AI: { label: "Đang kiểm tra bằng AI", tone: "info", icon: "…" },
    PENDING_REVIEW: { label: "Chờ Admin xét duyệt", tone: "warning", icon: "!" },
    NEEDS_REVIEW: { label: "Cần bổ sung / xem xét", tone: "warning", icon: "!" },
    APPROVED: { label: "Đã duyệt phiếu", tone: "success", icon: "✓" },
    REJECTED: { label: "Từ chối", tone: "danger", icon: "×" },
    CANCELLED: { label: "Đã hủy", tone: "neutral", icon: "—" },
  },
  recipient_form: {
    DRAFT: { label: "Bản nháp", tone: "neutral", icon: "○" },
    PENDING_AI: { label: "Đang kiểm tra bằng AI", tone: "info", icon: "…" },
    NEEDS_REVIEW: { label: "Cần Admin xem xét", tone: "warning", icon: "!" },
    APPROVED: { label: "Đã duyệt nhu cầu", tone: "success", icon: "✓" },
    REJECTED: { label: "Từ chối", tone: "danger", icon: "×" },
    CANCELLED: { label: "Đã hủy", tone: "neutral", icon: "—" },
    CLOSED: { label: "Đã đóng", tone: "neutral", icon: "•" },
  },
  ai_draft: {
    READY: { label: "Có bản nháp", tone: "info", icon: "i" },
    NEEDS_CLARIFICATION: { label: "Cần làm rõ", tone: "warning", icon: "!" },
    UNAVAILABLE: { label: "AI chưa khả dụng", tone: "neutral", icon: "—" },
  },
  ai_assessment: {
    PASS: { label: "AI không cảnh báo", tone: "success", icon: "✓" },
    NEEDS_REVIEW: { label: "Cần xem xét", tone: "warning", icon: "!" },
    UNAVAILABLE: { label: "AI chưa khả dụng", tone: "neutral", icon: "—" },
  },
  lot: {
    AVAILABLE: { label: "Có thể xét phân bổ", tone: "success", icon: "✓" },
    BLOCKED: { label: "Tạm khóa", tone: "warning", icon: "!" },
    CLOSED: { label: "Đã đóng", tone: "neutral", icon: "—" },
  },
  run: {
    PROPOSED: { label: "Đề xuất (chưa giữ kho)", tone: "info", icon: "i" },
    APPROVED: { label: "Đã duyệt", tone: "success", icon: "✓" },
    REJECTED: { label: "Từ chối", tone: "danger", icon: "×" },
    STALE: { label: "Dữ liệu đã thay đổi", tone: "warning", icon: "!" },
  },
  condition: {
    GOOD: { label: "Tốt (GOOD)", tone: "success", icon: "✓" },
    USABLE: { label: "Còn sử dụng được (USABLE)", tone: "info", icon: "•" },
    UNUSABLE: { label: "Không sử dụng được (UNUSABLE)", tone: "danger", icon: "×" },
  },
  commitment_derived: {
    MATCHED: { label: "Đã phân bổ (chờ sẵn sàng)", tone: "info", icon: "i" },
    READY_FOR_PICKUP: { label: "Sẵn sàng giao nhận", tone: "warning", icon: "!" },
    PARTIALLY_RECEIVED: { label: "Đã nhận một phần", tone: "warning", icon: "•" },
    RECEIVED: { label: "Đã nhận đủ (xác nhận trực tuyến)", tone: "success", icon: "✓" },
    COMPLETED_PARTIAL: { label: "Hoàn tất một phần", tone: "success", icon: "✓" },
    CANCELLED: { label: "Đã hủy phân bổ", tone: "neutral", icon: "—" },
  },
};

export const ROLE_LABELS = {
  DONOR: "Người quyên góp",
  RECIPIENT: "Người nhận hỗ trợ",
  ADMIN: "Quản trị viên",
};

export const CATEGORY_LABELS = {
  SCHOOL_SUPPLIES: "Dụng cụ học tập",
  CLOTHING: "Quần áo & giày dép",
  PACKAGED_FOOD: "Thực phẩm đóng gói",
  BEVERAGE: "Đồ uống đóng chai/hộp",
  OTHER: "Đồ dùng sinh hoạt khác",
};

export const UNIT_LABELS = {
  PIECE: "cái",
  BOOK: "quyển",
  PAIR: "đôi",
  PACK: "gói",
  BOTTLE: "chai",
  BOX: "hộp",
  SET: "bộ",
};

export const CANCEL_MODES = [
  {
    value: "REALLOCATE",
    label: "REALLOCATE — Hủy để phân bổ lại",
    desc: "Trả phần đang giữ về kho khả dụng và khôi phục phần nhu cầu còn thiếu; giữ nguyên token HOLD của người nhận.",
  },
  {
    value: "SUPPLY_WITHDRAWN",
    label: "SUPPLY_WITHDRAWN — Rút nguồn cung",
    desc: "Rút phần nguồn cung tương ứng khỏi lô, khôi phục phần nhu cầu còn thiếu; giữ nguyên token HOLD của người nhận.",
  },
  {
    value: "DEMAND_WITHDRAWN",
    label: "DEMAND_WITHDRAWN — Người nhận hủy nhu cầu",
    desc: "Trả phần giữ về kho khả dụng, hủy phần nhu cầu tương ứng và giải phóng (RELEASE) token cho người nhận.",
  },
  {
    value: "BOTH_WITHDRAWN",
    label: "BOTH_WITHDRAWN — Hủy cả nguồn cung và nhu cầu",
    desc: "Rút phần nguồn cung khỏi lô, hủy phần nhu cầu tương ứng và giải phóng (RELEASE) token cho người nhận.",
  },
];

export function deriveCommitmentStatus(result) {
  if (!result || typeof result !== "object") return "UNKNOWN";
  const qty = Number(result.quantity ?? 0);
  const received = Number(result.received_quantity ?? 0);
  const cancelled = Number(result.cancelled_quantity ?? 0);
  const reserved = Number(result.reserved_quantity ?? 0);

  if (reserved > 0) {
    if (received > 0) return "PARTIALLY_RECEIVED";
    return result.ready_at ? "READY_FOR_PICKUP" : "MATCHED";
  }
  if (received >= qty && qty > 0 && cancelled === 0) return "RECEIVED";
  if (received === 0 && cancelled > 0) return "CANCELLED";
  if (received > 0 && cancelled > 0) return "COMPLETED_PARTIAL";
  return "UNKNOWN";
}

export function renderStatusBadge(domain, rawCode) {
  const domainMap = DOMAIN_MAPS[domain] || {};
  const entry = domainMap[rawCode];
  if (!entry) {
    return el(
      "span",
      { className: "badge", title: `Mã gốc: ${String(rawCode ?? "")}` },
      el("span", { "aria-hidden": "true" }, "?"),
      String(rawCode || "Trạng thái chưa xác định"),
    );
  }
  const toneClass = entry.tone === "neutral" ? "badge" : `badge badge-${entry.tone}`;
  return el(
    "span",
    { className: toneClass },
    el("span", { "aria-hidden": "true" }, entry.icon),
    entry.label,
  );
}
