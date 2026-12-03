/**
 * Domain-separated status & enum display mapping (Việt hóa 100%, không lộ mã kỹ thuật).
 * Không gộp enum giữa các domain; GOOD là tình trạng vật phẩm, không phải trạng thái duyệt.
 * Dùng ký hiệu + chữ, không truyền trạng thái chỉ bằng màu.
 */
import { el } from "./dom.js";
import { BASE_LABELS_VI } from "./i18n-vi.js";

const DOMAIN_MAPS = {
  donor_form: {
    DRAFT: { label: "Bản nháp", tone: "neutral", icon: "○" },
    PENDING_AI: { label: "Đang kiểm tra tự động", tone: "info", icon: "…" },
    PENDING_REVIEW: { label: "Chờ quản trị viên xét duyệt", tone: "warning", icon: "!" },
    NEEDS_REVIEW: { label: "Cần bổ sung thông tin", tone: "warning", icon: "!" },
    APPROVED: { label: "Đã duyệt nhập kho", tone: "success", icon: "✓" },
    REJECTED: { label: "Không được duyệt", tone: "danger", icon: "×" },
    CANCELLED: { label: "Đã hủy phiếu", tone: "neutral", icon: "—" },
  },
  recipient_form: {
    DRAFT: { label: "Bản nháp", tone: "neutral", icon: "○" },
    PENDING_AI: { label: "Đang kiểm tra tự động", tone: "info", icon: "…" },
    NEEDS_REVIEW: { label: "Chờ quản trị viên xem xét", tone: "warning", icon: "!" },
    APPROVED: { label: "Đã duyệt vào hàng chờ", tone: "success", icon: "✓" },
    REJECTED: { label: "Không được duyệt", tone: "danger", icon: "×" },
    CANCELLED: { label: "Đã hủy phiếu", tone: "neutral", icon: "—" },
    CLOSED: { label: "Đã hoàn tất", tone: "neutral", icon: "•" },
  },
  ai_draft: {
    READY: { label: "Đã tạo bản nháp", tone: "info", icon: "i" },
    NEEDS_CLARIFICATION: { label: "Cần bổ sung thêm thông tin", tone: "warning", icon: "!" },
    UNAVAILABLE: { label: "Trợ lý AI tạm chưa sẵn sàng", tone: "neutral", icon: "—" },
  },
  ai_assessment: {
    PASS: { label: "Kiểm tra tự động đạt", tone: "success", icon: "✓" },
    NEEDS_REVIEW: { label: "Cần quản trị viên kiểm tra kỹ", tone: "warning", icon: "!" },
    UNAVAILABLE: { label: "Chưa có đánh giá tự động", tone: "neutral", icon: "—" },
  },
  lot: {
    AVAILABLE: { label: "Sẵn sàng phân bổ", tone: "success", icon: "✓" },
    BLOCKED: { label: "Đang khóa / chưa đủ điều kiện", tone: "warning", icon: "!" },
    CLOSED: { label: "Đã kết thúc lô", tone: "neutral", icon: "—" },
  },
  inventory_state: {
    available: { label: "Sẵn sàng phân bổ", tone: "success", icon: "✓" },
    blocked_free: { label: "Đang khóa / không đủ điều kiện", tone: "warning", icon: "!" },
    reserved: { label: "Đã giữ chỗ", tone: "info", icon: "•" },
    received: { label: "Đã xác nhận nhận", tone: "success", icon: "✓" },
    withdrawn: { label: "Đã rút khỏi kho", tone: "neutral", icon: "—" },
  },
  run: {
    PROPOSED: { label: "Đề xuất (chưa giữ kho)", tone: "info", icon: "i" },
    APPROVED: { label: "Đã phê duyệt", tone: "success", icon: "✓" },
    REJECTED: { label: "Đã từ chối", tone: "danger", icon: "×" },
    STALE: { label: "Dữ liệu đã thay đổi", tone: "warning", icon: "!" },
  },
  condition: {
    GOOD: { label: "Tình trạng: Tốt", tone: "success", icon: "✓" },
    USABLE: { label: "Tình trạng: Còn sử dụng được", tone: "info", icon: "•" },
    UNUSABLE: { label: "Tình trạng: Không sử dụng được", tone: "danger", icon: "×" },
  },
  commitment_derived: {
    MATCHED: { label: "Đã ghép nối (chờ sẵn sàng)", tone: "info", icon: "i" },
    READY_FOR_PICKUP: { label: "Sẵn sàng trao nhận", tone: "warning", icon: "!" },
    PARTIALLY_RECEIVED: { label: "Đã xác nhận nhận một phần", tone: "warning", icon: "•" },
    RECEIVED: { label: "Đã xác nhận nhận đủ", tone: "success", icon: "✓" },
    COMPLETED_PARTIAL: { label: "Hoàn tất một phần", tone: "success", icon: "✓" },
    CANCELLED: { label: "Đã hủy cam kết", tone: "neutral", icon: "—" },
  },
};

export const ROLE_LABELS = { ...BASE_LABELS_VI.role };

export const CATEGORY_LABELS = { ...BASE_LABELS_VI.category };

export const UNIT_LABELS = { ...BASE_LABELS_VI.unit };

export const CANCEL_MODES = [
  {
    value: "REALLOCATE",
    label: "Hủy để phân bổ lại cho lượt sau",
    desc: "Trả phần đang giữ về kho sẵn sàng và khôi phục phần nhu cầu còn thiếu; giữ nguyên điểm yêu cầu vật phẩm đang tạm giữ của người nhận.",
  },
  {
    value: "SUPPLY_WITHDRAWN",
    label: "Rút nguồn cung khỏi kho",
    desc: "Rút phần nguồn cung tương ứng khỏi lô, khôi phục phần nhu cầu còn thiếu; giữ nguyên điểm yêu cầu vật phẩm đang tạm giữ của người nhận.",
  },
  {
    value: "DEMAND_WITHDRAWN",
    label: "Người nhận hủy phần nhu cầu này",
    desc: "Trả phần giữ về kho sẵn sàng, hủy phần nhu cầu tương ứng và hoàn lại điểm yêu cầu vật phẩm cho người nhận.",
  },
  {
    value: "BOTH_WITHDRAWN",
    label: "Hủy cả nguồn cung và nhu cầu",
    desc: "Rút phần nguồn cung khỏi lô, hủy phần nhu cầu tương ứng và hoàn lại điểm yêu cầu vật phẩm cho người nhận.",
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

export function getStatusLabel(domain, rawCode) {
  const domainMap = DOMAIN_MAPS[domain] || {};
  const entry = domainMap[rawCode];
  return entry ? entry.label : "Trạng thái chưa xác định";
}

export function renderStatusBadge(domain, rawCode) {
  const domainMap = DOMAIN_MAPS[domain] || {};
  const entry = domainMap[rawCode];
  if (!entry) {
    return el(
      "span",
      { className: "badge" },
      el("span", { "aria-hidden": "true" }, "?"),
      "Trạng thái chưa xác định",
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
