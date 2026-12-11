window.APP_CONSTANTS = {
  CATEGORIES: [
    { value: "SCHOOL_SUPPLIES", label: "Đồ học tập" },
    { value: "CLOTHING", label: "Quần áo" },
    { value: "PACKAGED_FOOD", label: "Thực phẩm đóng gói" },
    { value: "BEVERAGE", label: "Thức uống" },
    { value: "OTHER", label: "Khác" },
  ],

  DONATION_CONDITIONS: [
    { value: "GOOD", label: "Tốt" },
    { value: "USABLE", label: "Dùng được" },
    { value: "NEEDS_REVIEW", label: "Cần xem lại" },
    { value: "UNUSABLE", label: "Không dùng được" },
  ],

  // Phiếu yêu cầu chỉ cho phép GOOD hoặc USABLE theo đặc tả V2
  REQUEST_MIN_CONDITIONS: [
    { value: "GOOD", label: "Tốt" },
    { value: "USABLE", label: "Dùng được" },
  ],

  // Đã bỏ ARCHIVED: chỉ giữ các trạng thái vận hành hợp lệ cho bộ lọc và modal lô đồ
  ITEM_STATUSES: [
    { value: "AVAILABLE", label: "Khả dụng", badge: "badge-success" },
    { value: "BLOCKED", label: "Không đủ điều kiện (BLOCKED)", badge: "badge-danger" },
  ],

  FULFILLMENT_STATUSES: {
    PENDING:     { label: "Chưa được xét trong lần chạy hiện hành", badge: "badge-neutral" },
    UNFULFILLED: { label: "Đã xét, chưa đáp ứng", badge: "badge-danger" },
    PARTIAL:     { label: "Đáp ứng một phần", badge: "badge-warning" },
    FULFILLED:   { label: "Đáp ứng đầy đủ", badge: "badge-success" },
  },

  PERISHABLE_CATEGORIES: ["PACKAGED_FOOD", "BEVERAGE"],

  labelOf(list, value) {
    const found = list.find((item) => item.value === value);
    return found ? found.label : value || "—";
  },

  renderFulfillmentBadge(status) {
    const isKnown =
      typeof status === "string" &&
      Object.prototype.hasOwnProperty.call(this.FULFILLMENT_STATUSES, status);
    if (!isKnown) {
      return `<span class="badge badge-neutral" title="Không xác định">—</span>`;
    }
    const meta = this.FULFILLMENT_STATUSES[status];
    const esc = (s) => (window.UI && UI.escapeHtml ? UI.escapeHtml(s) : String(s));
    return `<span class="badge ${esc(meta.badge)}" title="${esc(meta.label)}">${esc(status)} · ${esc(meta.label)}</span>`;
  },
};