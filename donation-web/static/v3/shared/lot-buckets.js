/**
 * Phân rã số lượng một lô kho nguồn cung (G3-05). Chỉ đọc, không gọi API.
 * Khớp với app/v3/phase2/g3_inventory_breakdown.py:
 *   approved = available + blocked + reserved + delivered + withdrawn
 * blocked = phần đã duyệt nhưng không khả dụng vì lô bị khóa hoặc không đủ điều kiện
 * và không đang giữ chỗ hay đã giao. Số âm nghĩa là dữ liệu lô và cam kết lệch nhau.
 */
export function lotBuckets(lot) {
  const num = (value) => Number(value ?? 0);
  const approved = num(lot.approved_quantity);
  const withdrawn = num(lot.withdrawn_quantity);
  const reserved = num(lot.reserved_quantity);
  const delivered = num(lot.delivered_quantity);
  const available = num(lot.available_quantity);
  const blocked = approved - withdrawn - reserved - delivered - available;
  return { approved, withdrawn, reserved, delivered, available, blocked, consistent: blocked >= 0 };
}
