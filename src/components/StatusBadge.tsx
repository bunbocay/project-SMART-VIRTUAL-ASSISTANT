const LABEL_MAP: Record<string, { label: string; color: string }> = {
  // Donation Ticket Status
  editable: { label: "Đang cho phép sửa", color: "bg-sky-50 text-sky-700 border-sky-200" },
  locked: { label: "Đã khóa phiếu", color: "bg-slate-100 text-slate-700 border-slate-200" },
  shipping: { label: "Đang vận chuyển", color: "bg-amber-50 text-amber-700 border-amber-200" },
  verifying: { label: "Đang xác minh kho", color: "bg-indigo-50 text-indigo-700 border-indigo-200" },
  partial_rejected: { label: "Từ chối một phần", color: "bg-orange-50 text-orange-700 border-orange-200" },
  rejected: { label: "Từ chối", color: "bg-rose-50 text-rose-700 border-rose-200" },
  warehoused: { label: "Đã nhập kho", color: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  distributed: { label: "Đã trao tay", color: "bg-teal-50 text-teal-700 border-teal-200" },
  cancelled: { label: "Đã hủy", color: "bg-slate-100 text-slate-500 border-slate-200" },

  // Warehouse Item Status
  available: { label: "Sẵn sàng phân phát", color: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  temporarily_held: { label: "Tạm giữ (Phiếu trả)", color: "bg-amber-50 text-amber-700 border-amber-200" },
  reserved: { label: "Đã ghép nối", color: "bg-indigo-50 text-indigo-700 border-indigo-200" },

  // Return Request Status
  pending_lock: { label: "Chờ khóa (24h)", color: "bg-amber-50 text-amber-700 border-amber-200" },
  cancelled_by_user: { label: "Người gửi đã hủy", color: "bg-slate-100 text-slate-600 border-slate-200" },

  // Recipient Application Status
  draft: { label: "Bản nháp", color: "bg-slate-100 text-slate-600 border-slate-200" },
  pending: { label: "Chờ duyệt", color: "bg-amber-50 text-amber-700 border-amber-200" },
  needs_more_info: { label: "Yêu cầu bổ sung", color: "bg-orange-50 text-orange-700 border-orange-200" },
  approved: { label: "Đã tiếp nhận", color: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  suspended: { label: "Tạm khóa", color: "bg-rose-50 text-rose-700 border-rose-200" },

  // Urgency
  normal: { label: "Bình thường", color: "bg-slate-100 text-slate-700 border-slate-200" },
  soon: { label: "Cần sớm", color: "bg-amber-50 text-amber-700 border-amber-200" },
  urgent: { label: "Khẩn cấp", color: "bg-rose-50 text-rose-700 border-rose-200" },
};

export function StatusBadge({ status }: { status: string }) {
  const info = LABEL_MAP[status] ?? {
    label: status,
    color: "bg-slate-100 text-slate-700 border-slate-200",
  };

  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${info.color}`}
    >
      {info.label}
    </span>
  );
}
