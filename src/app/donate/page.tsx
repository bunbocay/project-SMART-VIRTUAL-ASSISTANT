"use client";

import { useEffect, useMemo, useState } from "react";
import QRCode from "qrcode";
import {
  QrCode,
  PackagePlus,
  CheckCircle2,
  AlertCircle,
  Search,
  X,
  Download,
  ImagePlus,
  Pencil,
  Truck,
  Clock,
  GitCompare,
  XCircle,
  HeartHandshake,
} from "lucide-react";
import { StatusBadge } from "@/components/StatusBadge";
import { RoleGuard } from "@/components/RoleGuard";
import { useAuth } from "@/components/AuthProvider";
import { DonationTicket, HandoverRecord } from "@/types/donation";
import {
  COLOR_OPTIONS,
  DONATION_CATALOG,
  normalizeVietnamese,
  SIZE_OPTIONS,
} from "@/lib/catalog";

type DonateTab = "donate" | "edit" | "tracking" | "feedback" | "rejected" | "gratitude";
type TrackingFilter =
  | "all"
  | "post_arrived"
  | "post_not_arrived"
  | "direct_sent"
  | "direct_not_sent";

const ARRIVED_STATUSES = new Set([
  "verifying",
  "partial_rejected",
  "rejected",
  "warehoused",
  "distributed",
]);

const CONFIRMED_FEEDBACK_STATUSES = new Set([
  "partial_rejected",
  "warehoused",
  "distributed",
]);

function getTrackingInfo(ticket: DonationTicket): {
  key: Exclude<TrackingFilter, "all">;
  label: string;
  badgeClass: string;
} {
  const arrived = ARRIVED_STATUSES.has(ticket.status);
  if (ticket.delivery_method === "post_office") {
    return arrived
      ? {
          key: "post_arrived",
          label: "Bưu điện: Trụ sở đã tiếp nhận",
          badgeClass: "bg-emerald-50 text-emerald-700 border-emerald-200",
        }
      : {
          key: "post_not_arrived",
          label: "Bưu điện: Chưa đến trụ sở quyên góp",
          badgeClass: "bg-amber-50 text-amber-700 border-amber-200",
        };
  }
  return arrived
    ? {
        key: "direct_sent",
        label: "Trực tiếp: Trụ sở đã tiếp nhận",
        badgeClass: "bg-emerald-50 text-emerald-700 border-emerald-200",
      }
    : {
        key: "direct_not_sent",
        label: "Trực tiếp: Chưa gửi trực tiếp",
        badgeClass: "bg-amber-50 text-amber-700 border-amber-200",
      };
}

function formatRemainingTime(deadlineIso: string | null, nowMs: number): {
  expired: boolean;
  text: string;
} {
  if (!deadlineIso) return { expired: false, text: "Không giới hạn" };
  const diffSec = Math.max(0, Math.floor((new Date(deadlineIso).getTime() - nowMs) / 1000));
  if (diffSec <= 0) return { expired: true, text: "00:00 (Đã hết hạn)" };

  const hours = Math.floor(diffSec / 3600);
  const mins = Math.floor((diffSec % 3600) / 60);
  const secs = diffSec % 60;
  const pad = (n: number) => String(n).padStart(2, "0");

  return {
    expired: false,
    text: hours > 0 ? `${hours}g ${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`,
  };
}

function TicketDetailCard({
  ticket,
  qrUrl,
  nowMs,
  onEditClick,
}: {
  ticket: DonationTicket;
  qrUrl?: string;
  nowMs: number;
  onEditClick?: () => void;
}) {
  const remaining = formatRemainingTime(ticket.edit_deadline, nowMs);
  const effectiveStatus =
    ticket.status === "editable" && remaining.expired ? "locked" : ticket.status;

  return (
    <div className="flex flex-col justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs sm:flex-row">
      <div className="flex-1 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-sm font-bold text-emerald-700">{ticket.ticket_code}</span>
          <StatusBadge status={effectiveStatus} />
          <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
            {ticket.delivery_method === "post_office" ? "Gửi bưu điện" : "Gửi trực tiếp"}
          </span>
          {onEditClick && effectiveStatus === "editable" && (
            <button
              type="button"
              onClick={onEditClick}
              className="inline-flex items-center gap-1 rounded-lg border border-sky-200 bg-sky-50 px-2.5 py-0.5 text-xs font-medium text-sky-700 hover:bg-sky-100"
            >
              <Pencil className="h-3 w-3" />
              Chỉnh sửa
            </button>
          )}
        </div>
        <p className="text-sm text-slate-600">
          Người gửi: <strong className="text-slate-900">{ticket.donor_display_name}</strong>{" "}
          <span className="text-xs text-slate-400">(@{ticket.donor_username})</span>
        </p>
        {ticket.items.map((item) => (
          <div key={item.id} className="flex items-start gap-3 rounded-xl bg-slate-50 p-3 text-sm">
            {item.image_url && (
              <img
                src={item.image_url}
                alt={item.item_name}
                className="h-14 w-14 shrink-0 rounded-lg border border-slate-200 object-cover"
              />
            )}
            <div>
              <p className="font-semibold text-slate-800">
                {item.item_name} &times; {item.declared_quantity}
                {item.received_quantity !== null && (
                  <span className="ml-2 text-xs font-normal text-indigo-700">
                    (Thực nhận tại kho: {item.received_quantity})
                  </span>
                )}
              </p>
              <p className="mt-0.5 text-xs text-slate-500">
                {item.category_name} {item.size ? `• Size: ${item.size}` : ""}{" "}
                {item.color ? `• Màu: ${item.color}` : ""}
              </p>
              {item.condition_note && (
                <p className="mt-0.5 text-xs text-slate-400">Tình trạng: {item.condition_note}</p>
              )}
            </div>
          </div>
        ))}
        {ticket.admin_note && <p className="text-xs text-amber-700">Ghi chú kho: {ticket.admin_note}</p>}
      </div>

      {qrUrl && (
        <div className="flex shrink-0 flex-col items-center justify-center rounded-xl border border-slate-200 bg-slate-50 p-3">
          <img src={qrUrl} alt={ticket.ticket_code} className="h-24 w-24" />
          <span className="mt-1 flex items-center gap-1 text-[11px] font-medium text-slate-500">
            <QrCode className="h-3 w-3" /> QR dán kiện hàng
          </span>
          <a
            href={qrUrl}
            download={`${ticket.ticket_code}-QR.png`}
            className="mt-2 inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-emerald-700 transition hover:bg-emerald-50"
          >
            <Download className="h-3 w-3" />
            Tải QR (.png)
          </a>
        </div>
      )}
    </div>
  );
}

export default function DonatePage() {
  return (
    <RoleGuard allowedRole="donor">
      <DonateContent />
    </RoleGuard>
  );
}

function DonateContent() {
  const { user } = useAuth();
  const [tickets, setTickets] = useState<DonationTicket[]>([]);
  const [handovers, setHandovers] = useState<HandoverRecord[]>([]);
  const [qrMap, setQrMap] = useState<Record<string, string>>({});
  const [activeTab, setActiveTab] = useState<DonateTab>("donate");
  const [message, setMessage] = useState<{ type: "success" | "error"; text: string } | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Form tạo / sửa phiếu quyên góp
  const [editingTicketId, setEditingTicketId] = useState<number | null>(null);
  const [deliveryMethod, setDeliveryMethod] = useState<"post_office" | "direct">("post_office");
  const [categoryId, setCategoryId] = useState<number>(DONATION_CATALOG[0].id);
  const [subCategoryId, setSubCategoryId] = useState<string>(DONATION_CATALOG[0].subCategories[0].id);
  const [itemSearch, setItemSearch] = useState("");
  const [selectedItemName, setSelectedItemName] = useState("");
  const [showSuggestions, setShowSuggestions] = useState(false);
  const [size, setSize] = useState<string>(SIZE_OPTIONS.clothing[5]); // M
  const [quantity, setQuantity] = useState(1);
  const [color, setColor] = useState<string>(COLOR_OPTIONS[0]);
  const [conditionNote, setConditionNote] = useState("Còn mới, sạch sẽ");
  const [imageUrl, setImageUrl] = useState<string>("");

  // Lọc tình trạng món đồ & đồng hồ đếm ngược 1 giây
  const [trackingFilter, setTrackingFilter] = useState<TrackingFilter>("all");
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    const timer = setInterval(() => {
      setNowMs(Date.now());
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  const editableTickets = useMemo(
    () =>
      tickets.filter(
        (t) =>
          t.status === "editable" &&
          (!t.edit_deadline || new Date(t.edit_deadline).getTime() > nowMs)
      ),
    [tickets, nowMs]
  );

  const editingTicket = useMemo(() => {
    const found = tickets.find((t) => t.id === editingTicketId) ?? null;
    if (!found) return null;
    if (
      found.status !== "editable" ||
      (found.edit_deadline && new Date(found.edit_deadline).getTime() <= nowMs)
    ) {
      return null;
    }
    return found;
  }, [tickets, editingTicketId, nowMs]);

  const selectedMain = useMemo(
    () => DONATION_CATALOG.find((c) => c.id === categoryId) ?? DONATION_CATALOG[0],
    [categoryId]
  );

  const selectedSub = useMemo(
    () =>
      selectedMain.subCategories.find((s) => s.id === subCategoryId) ??
      selectedMain.subCategories[0],
    [selectedMain, subCategoryId]
  );

  const availableSizes = useMemo(
    () => (selectedSub.sizeType === "none" ? [] : SIZE_OPTIONS[selectedSub.sizeType]),
    [selectedSub]
  );

  const suggestedItems = useMemo(() => {
    const q = normalizeVietnamese(itemSearch);
    if (!q) return selectedSub.items;
    return selectedSub.items.filter((item) => normalizeVietnamese(item).includes(q));
  }, [selectedSub, itemSearch]);

  const filteredTrackingTickets = useMemo(() => {
    if (trackingFilter === "all") return tickets;
    return tickets.filter((t) => getTrackingInfo(t).key === trackingFilter);
  }, [tickets, trackingFilter]);

  const receivedTickets = useMemo(
    () => tickets.filter((t) => CONFIRMED_FEEDBACK_STATUSES.has(t.status)),
    [tickets]
  );

  const rejectedTickets = useMemo(
    () => tickets.filter((t) => t.status === "rejected"),
    [tickets]
  );

  function handleMainCategoryChange(newId: number) {
    const nextMain = DONATION_CATALOG.find((c) => c.id === newId) ?? DONATION_CATALOG[0];
    const nextSub = nextMain.subCategories[0];
    setCategoryId(newId);
    setSubCategoryId(nextSub.id);
    setItemSearch("");
    setSelectedItemName("");
    setSize(nextSub.sizeType === "none" ? "" : SIZE_OPTIONS[nextSub.sizeType][0]);
    setColor(nextSub.hasColor ? COLOR_OPTIONS[0] : "");
  }

  function handleSubCategoryChange(newSubId: string) {
    const nextSub =
      selectedMain.subCategories.find((s) => s.id === newSubId) ?? selectedMain.subCategories[0];
    setSubCategoryId(nextSub.id);
    setItemSearch("");
    setSelectedItemName("");
    setSize(nextSub.sizeType === "none" ? "" : SIZE_OPTIONS[nextSub.sizeType][0]);
    setColor(nextSub.hasColor ? COLOR_OPTIONS[0] : "");
  }

  function handleImageUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) {
      setMessage({ type: "error", text: "Ảnh tải lên không được vượt quá 5MB." });
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setImageUrl(reader.result);
      }
    };
    reader.readAsDataURL(file);
  }

  function startEditTicket(ticket: DonationTicket) {
    if (ticket.status !== "editable") {
      setMessage({ type: "error", text: "Chỉ có thể chỉnh sửa phiếu ở trạng thái Đang cho phép sửa." });
      return;
    }
    const item = ticket.items[0];
    const main = DONATION_CATALOG.find((c) => c.id === item?.category_id) ?? DONATION_CATALOG[0];
    const sub =
      main.subCategories.find((s) => s.items.includes(item?.item_name ?? "")) ??
      main.subCategories[0];

    setEditingTicketId(ticket.id);
    setDeliveryMethod(ticket.delivery_method);
    setCategoryId(main.id);
    setSubCategoryId(sub.id);
    setSelectedItemName(item?.item_name ?? "");
    setItemSearch(item?.item_name ?? "");
    setQuantity(item?.declared_quantity ?? 1);
    setSize(sub.sizeType === "none" ? "" : item?.size || SIZE_OPTIONS[sub.sizeType][0]);
    setColor(sub.hasColor ? item?.color || COLOR_OPTIONS[0] : "");
    setConditionNote(item?.condition_note ?? "");
    setImageUrl(item?.image_url ?? "");
    setActiveTab("edit");
    setMessage(null);
  }

  async function loadData() {
    const [dRes, hRes] = await Promise.all([fetch("/api/donations"), fetch("/api/handovers")]);
    const dData = await dRes.json();
    const hData = await hRes.json();
    const loadedTickets: DonationTicket[] = dData.tickets ?? [];
    setTickets(loadedTickets);
    setHandovers(hData.handovers ?? []);

    const qrs: Record<string, string> = {};
    for (const t of loadedTickets) {
      if (t.qr_payload) {
        qrs[t.ticket_code] = await QRCode.toDataURL(t.qr_payload, { width: 180, margin: 1 });
      }
    }
    setQrMap(qrs);
  }

  useEffect(() => {
    loadData();
  }, []);

  async function submitTicketForm(isEditMode: boolean) {
    setMessage(null);

    if (!selectedItemName || !selectedSub.items.includes(selectedItemName)) {
      setMessage({
        type: "error",
        text: "Vui lòng chọn chính xác 1 món đồ từ danh sách đề xuất (không tự gõ tên tùy ý).",
      });
      return;
    }

    if (selectedSub.sizeType !== "none" && !availableSizes.includes(size)) {
      setMessage({ type: "error", text: "Vui lòng chọn kích cỡ (size) chuẩn từ danh sách." });
      return;
    }

    if (selectedSub.hasColor && !COLOR_OPTIONS.includes(color)) {
      setMessage({ type: "error", text: "Vui lòng chọn màu sắc chuẩn từ danh sách." });
      return;
    }

    setSubmitting(true);
    try {
      const res = await fetch("/api/donations", {
        method: isEditMode ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...(isEditMode ? { id: editingTicketId, action: "edit_by_donor" } : {}),
          delivery_method: deliveryMethod,
          category_id: categoryId,
          sub_category_id: selectedSub.id,
          item_name: selectedItemName,
          declared_quantity: quantity,
          size: selectedSub.sizeType === "none" ? null : size,
          color: selectedSub.hasColor ? color : null,
          condition_note: conditionNote,
          image_url: imageUrl || undefined,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Thao tác thất bại");

      setMessage({
        type: "success",
        text: isEditMode
          ? `Đã cập nhật thành công phiếu ${data.ticket.ticket_code}.`
          : `Đã tạo phiếu ${data.ticket.ticket_code}. Bạn có thể chỉnh sửa trong vòng 1 phút trước khi khóa tự động.`,
      });
      setItemSearch("");
      setSelectedItemName("");
      setImageUrl("");
      if (isEditMode) setEditingTicketId(null);
      await loadData();
    } catch (err) {
      setMessage({ type: "error", text: (err as Error).message });
    } finally {
      setSubmitting(false);
    }
  }

  function renderCatalogFields() {
    return (
      <>
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">Hình thức gửi hàng *</label>
          <select
            value={deliveryMethod}
            onChange={(e) => setDeliveryMethod(e.target.value as "post_office" | "direct")}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
          >
            <option value="post_office">Gửi qua bưu điện / đơn vị vận chuyển (In mã QR)</option>
            <option value="direct">Gửi trực tiếp tại trụ sở tiếp nhận</option>
          </select>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">1. Danh mục món đồ chính *</label>
          <select
            value={categoryId}
            onChange={(e) => handleMainCategoryChange(Number(e.target.value))}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
          >
            {DONATION_CATALOG.map((c) => (
              <option key={c.id} value={c.id}>
                {c.id}. {c.name}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">2. Nhóm món đồ chi tiết *</label>
          <select
            value={selectedSub.id}
            onChange={(e) => handleSubCategoryChange(e.target.value)}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
          >
            {selectedMain.subCategories.map((sub) => (
              <option key={sub.id} value={sub.id}>
                {sub.name}
              </option>
            ))}
          </select>
        </div>

        <div className="relative">
          <label className="mb-1 block text-xs font-medium text-slate-700">
            3. Chọn món đồ cụ thể (gõ để tìm đề xuất) *
          </label>
          {selectedItemName ? (
            <div className="flex items-center justify-between rounded-lg border border-emerald-500 bg-emerald-50 px-3 py-2 text-sm font-medium text-emerald-900">
              <span>{selectedItemName}</span>
              <button
                type="button"
                onClick={() => {
                  setSelectedItemName("");
                  setItemSearch("");
                  setShowSuggestions(true);
                }}
                className="rounded p-0.5 text-emerald-700 hover:bg-emerald-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          ) : (
            <>
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  value={itemSearch}
                  onFocus={() => setShowSuggestions(true)}
                  onBlur={() => setTimeout(() => setShowSuggestions(false), 150)}
                  onChange={(e) => {
                    setItemSearch(e.target.value);
                    setShowSuggestions(true);
                  }}
                  placeholder={`VD: gõ để tìm trong "${selectedSub.name}"...`}
                  className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-emerald-500 focus:outline-none"
                />
              </div>
              <p className="mt-1 text-[11px] text-slate-500">
                Bắt buộc chọn từ danh sách đề xuất chuẩn, không tự nhập tên sai quy cách.
              </p>
              {showSuggestions && (
                <div className="absolute z-20 mt-1 max-h-48 w-full overflow-y-auto rounded-xl border border-slate-200 bg-white py-1 shadow-lg">
                  {suggestedItems.length > 0 ? (
                    suggestedItems.map((item) => (
                      <button
                        key={item}
                        type="button"
                        onMouseDown={() => {
                          setSelectedItemName(item);
                          setItemSearch(item);
                          setShowSuggestions(false);
                        }}
                        className="block w-full px-3.5 py-2 text-left text-sm text-slate-700 hover:bg-emerald-50 hover:text-emerald-800"
                      >
                        {item}
                      </button>
                    ))
                  ) : (
                    <div className="px-3.5 py-2 text-xs text-rose-600">
                      Không có món phù hợp trong nhóm &ldquo;{selectedSub.name}&rdquo;.
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">
              Kích cỡ (Size) {selectedSub.sizeType !== "none" ? "*" : ""}
            </label>
            {selectedSub.sizeType !== "none" ? (
              <select
                required
                value={size}
                onChange={(e) => setSize(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
              >
                {availableSizes.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            ) : (
              <div className="rounded-lg border border-slate-200 bg-slate-100 px-3 py-2 text-xs text-slate-500">
                Không áp dụng size
              </div>
            )}
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">Số lượng *</label>
            <input
              type="number"
              min={1}
              required
              value={quantity}
              onChange={(e) => setQuantity(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
            />
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">
            Màu sắc {selectedSub.hasColor ? "*" : ""}
          </label>
          {selectedSub.hasColor ? (
            <select
              required
              value={color}
              onChange={(e) => setColor(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
            >
              {COLOR_OPTIONS.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          ) : (
            <div className="rounded-lg border border-slate-200 bg-slate-100 px-3 py-2 text-xs text-slate-500">
              Không áp dụng màu sắc
            </div>
          )}
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">Ghi chú tình trạng</label>
          <textarea
            rows={2}
            value={conditionNote}
            onChange={(e) => setConditionNote(e.target.value)}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
          />
        </div>

        {/* Mục tải hình ảnh món đồ ở cuối phiếu */}
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">
            Hình ảnh thực tế món đồ (JPG/PNG, tối đa 5MB)
          </label>
          <label className="flex cursor-pointer items-center justify-center gap-2 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-3 text-xs font-medium text-slate-600 transition hover:border-emerald-400 hover:bg-emerald-50/50">
            <ImagePlus className="h-4 w-4 text-emerald-600" />
            <span>{imageUrl ? "Chọn ảnh khác để thay thế" : "Tải lên hình ảnh món đồ"}</span>
            <input type="file" accept="image/*" onChange={handleImageUpload} className="hidden" />
          </label>
          {imageUrl && (
            <div className="mt-2 flex items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 p-2">
              <img
                src={imageUrl}
                alt="Xem trước món đồ"
                className="h-14 w-14 rounded-lg object-cover"
              />
              <span className="flex-1 text-xs text-slate-600">Đã đính kèm ảnh món đồ</span>
              <button
                type="button"
                onClick={() => setImageUrl("")}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>
      </>
    );
  }

  return (
    <div className="space-y-8">
      <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-center">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Cổng Quyên góp</h1>
          <p className="text-sm text-slate-500">
            Tài khoản: <strong>{user?.display_name}</strong> (@{user?.username}) &bull; Chỉ hiển thị các phiếu của chính bạn.
          </p>
        </div>

        <div className="grid grid-cols-3 gap-1.5 rounded-xl border border-slate-200 bg-white p-1.5">
          {/* Hàng 1: Phiếu quyên góp - Chỉnh sửa phiếu - Tình trạng món đồ */}
          <button
            type="button"
            onClick={() => {
              setActiveTab("donate");
              setEditingTicketId(null);
            }}
            className={`flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "donate" ? "bg-emerald-600 text-white" : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <PackagePlus className="h-4 w-4 shrink-0" />
            Phiếu quyên góp
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("edit")}
            className={`flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "edit" ? "bg-sky-600 text-white" : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <Pencil className="h-4 w-4 shrink-0" />
            Chỉnh sửa phiếu ({editableTickets.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("tracking")}
            className={`flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "tracking" ? "bg-indigo-600 text-white" : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <Truck className="h-4 w-4 shrink-0" />
            Tình trạng món đồ
          </button>

          {/* Hàng 2: Từ chối phiếu - Phản hồi phiếu - Tấm lòng vàng */}
          <button
            type="button"
            onClick={() => setActiveTab("rejected")}
            className={`flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "rejected" ? "bg-rose-600 text-white" : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <XCircle className="h-4 w-4 shrink-0" />
            Từ chối phiếu ({rejectedTickets.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("feedback")}
            className={`flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "feedback" ? "bg-teal-600 text-white" : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <GitCompare className="h-4 w-4 shrink-0" />
            Phản hồi phiếu ({receivedTickets.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("gratitude")}
            className={`flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "gratitude" ? "bg-amber-500 text-white" : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <HeartHandshake className="h-4 w-4 shrink-0" />
            Tấm lòng vàng ({handovers.length})
          </button>
        </div>
      </div>

      {message && (
        <div
          className={`flex items-center gap-2 rounded-xl border px-4 py-3 text-sm ${
            message.type === "success"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
              : "border-rose-200 bg-rose-50 text-rose-800"
          }`}
        >
          {message.type === "success" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="h-4 w-4 shrink-0" />
          )}
          {message.text}
        </div>
      )}

      {/* TAB 1: PHIẾU QUYÊN GÓP */}
      {activeTab === "donate" && (
        <div className="grid gap-8 lg:grid-cols-5">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              submitTicketForm(false);
            }}
            className="space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs lg:col-span-2"
          >
            <h2 className="text-lg font-bold text-slate-900">Tạo Phiếu Quyên Góp Mới</h2>
            {renderCatalogFields()}
            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-50"
            >
              {submitting ? "Đang tạo phiếu..." : "Xác nhận & Sinh mã QR"}
            </button>
          </form>

          <div className="space-y-4 lg:col-span-3">
            <h2 className="text-lg font-bold text-slate-900">
              Phiếu Quyên Góp của bạn ({tickets.length})
            </h2>
            {tickets.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
                Bạn chưa có phiếu quyên góp nào. Hãy tạo phiếu mới ở biểu mẫu bên cạnh.
              </div>
            ) : (
              <div className="space-y-4">
                {tickets.map((t) => (
                  <TicketDetailCard
                    key={t.id}
                    ticket={t}
                    qrUrl={qrMap[t.ticket_code]}
                    nowMs={nowMs}
                    onEditClick={() => startEditTicket(t)}
                  />
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: CHỈNH SỬA PHIẾU (CHỈ KHI STATUS = EDITABLE) */}
      {activeTab === "edit" && (
        <div className="grid gap-8 lg:grid-cols-5">
          <div className="space-y-4 lg:col-span-2">
            <h2 className="text-lg font-bold text-slate-900">
              Chọn phiếu Đang cho phép sửa ({editableTickets.length})
            </h2>
            <p className="text-xs text-slate-500">
              Chỉ các phiếu ở trạng thái <strong>Đang cho phép sửa</strong> mới được phép chỉnh sửa thông tin.
            </p>
            {editableTickets.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-500">
                Hiện bạn không có phiếu nào ở trạng thái Đang cho phép sửa.
              </div>
            ) : (
              <div className="space-y-3">
                {editableTickets.map((t) => {
                  const rem = formatRemainingTime(t.edit_deadline, nowMs);
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => startEditTicket(t)}
                      className={`w-full rounded-2xl border p-4 text-left transition ${
                        editingTicketId === t.id
                          ? "border-sky-600 bg-sky-50/70 ring-2 ring-sky-500/20"
                          : "border-slate-200 bg-white hover:border-sky-300"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-sm font-bold text-sky-700">{t.ticket_code}</span>
                        <StatusBadge status={t.status} />
                      </div>
                      <p className="mt-1 text-sm font-medium text-slate-800">
                        {t.items[0]?.item_name} &times; {t.items[0]?.declared_quantity}
                      </p>
                      <p className="mt-1.5 inline-flex items-center gap-1 text-xs font-semibold text-sky-700">
                        <Clock className="h-3.5 w-3.5" />
                        Thời gian còn lại: {rem.text}
                      </p>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div className="lg:col-span-3">
            {editingTicket ? (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  submitTicketForm(true);
                }}
                className="space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">
                      Chỉnh sửa phiếu {editingTicket.ticket_code}
                    </h2>
                    <p className="mt-0.5 inline-flex items-center gap-1 text-xs font-semibold text-sky-700">
                      <Clock className="h-3.5 w-3.5" />
                      Thời gian còn lại: {formatRemainingTime(editingTicket.edit_deadline, nowMs).text}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setEditingTicketId(null)}
                    className="text-xs font-medium text-slate-500 hover:text-slate-800"
                  >
                    Hủy chọn
                  </button>
                </div>
                {formatRemainingTime(editingTicket.edit_deadline, nowMs).expired ? (
                  <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
                    Phiếu này đã hết thời gian cho phép chỉnh sửa và đã tự động khóa.
                  </div>
                ) : (
                  <>
                    {renderCatalogFields()}
                    <button
                      type="submit"
                      disabled={submitting}
                      className="w-full rounded-xl bg-sky-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-sky-700 disabled:opacity-50"
                    >
                      {submitting ? "Đang lưu thay đổi..." : "Lưu chỉnh sửa phiếu"}
                    </button>
                  </>
                )}
              </form>
            ) : (
              <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center text-sm text-slate-500">
                Chọn một phiếu ở cột bên trái để chỉnh sửa thông tin món đồ.
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: TÌNH TRẠNG MÓN ĐỒ THEO HÌNH THỨC GỬI */}
      {activeTab === "tracking" && (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-bold text-slate-900">Theo dõi Tình trạng Món đồ</h2>
              <p className="text-xs text-slate-500">
                Phân loại theo từng trường hợp gửi qua bưu điện hoặc gửi trực tiếp tại trụ sở.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              {[
                { id: "all", label: "Tất cả" },
                { id: "post_arrived", label: "Bưu điện: Đã đến trụ sở" },
                { id: "post_not_arrived", label: "Bưu điện: Chưa đến trụ sở" },
                { id: "direct_sent", label: "Trực tiếp: Đã gửi trực tiếp" },
                { id: "direct_not_sent", label: "Trực tiếp: Chưa gửi trực tiếp" },
              ].map((f) => (
                <button
                  key={f.id}
                  type="button"
                  onClick={() => setTrackingFilter(f.id as TrackingFilter)}
                  className={`rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                    trackingFilter === f.id
                      ? "border-indigo-600 bg-indigo-50 text-indigo-700"
                      : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  {f.label}
                </button>
              ))}
            </div>
          </div>

          {filteredTrackingTickets.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
              Không có món đồ nào thuộc trường hợp đang chọn.
            </div>
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              {filteredTrackingTickets.map((t) => {
                const track = getTrackingInfo(t);
                const item = t.items[0];
                return (
                  <div key={t.id} className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono text-sm font-bold text-emerald-700">{t.ticket_code}</span>
                      <span
                        className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${track.badgeClass}`}
                      >
                        {track.label}
                      </span>
                    </div>
                    {item && (
                      <div className="flex items-center gap-3 rounded-xl bg-slate-50 p-3">
                        {item.image_url && (
                          <img
                            src={item.image_url}
                            alt={item.item_name}
                            className="h-12 w-12 rounded-lg object-cover"
                          />
                        )}
                        <div className="text-sm">
                          <p className="font-semibold text-slate-900">
                            {item.item_name} &times; {item.declared_quantity}
                          </p>
                          <p className="text-xs text-slate-500">
                            {item.category_name} {item.size ? `• Size: ${item.size}` : ""}{" "}
                            {item.color ? `• Màu: ${item.color}` : ""}
                          </p>
                        </div>
                      </div>
                    )}
                    <div className="flex items-center justify-between text-xs text-slate-500">
                      <span>Trạng thái phiếu:</span>
                      <StatusBadge
                        status={
                          t.status === "editable" && formatRemainingTime(t.edit_deadline, nowMs).expired
                            ? "locked"
                            : t.status
                        }
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* TAB 5: PHẢN HỒI MÓN ĐỒ (SO SÁNH PHIẾU GỐC VÀ PHIẾU ADMIN CHỈNH SỬA) */}
      {activeTab === "feedback" && (
        <div className="space-y-5">
          <div>
            <h2 className="text-lg font-bold text-slate-900">
              Phản hồi món đồ — Đối chiếu phiếu tại trụ sở ({receivedTickets.length})
            </h2>
            <p className="text-xs text-slate-500">
              Chỉ hiển thị các phiếu có tình trạng{" "}
              <strong>Trực tiếp: Trụ sở đã tiếp nhận</strong> hoặc{" "}
              <strong>Bưu điện: Trụ sở đã tiếp nhận</strong>.{" "}
              <span className="font-semibold text-rose-600">Chữ đỏ</span> là thông tin Admin đã chỉnh sửa;{" "}
              <span className="font-semibold text-emerald-600">chữ xanh lá</span> là thông tin giữ nguyên từ phiếu của bạn.
            </p>
          </div>

          {receivedTickets.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
              Chưa có phiếu nào được trụ sở tiếp nhận để hiển thị phản hồi đối chiếu.
            </div>
          ) : (
            <div className="space-y-5">
              {receivedTickets.map((t) => {
                const item = t.items[0];
                if (!item) return null;

                const origCategory = item.category_name || "Chưa phân loại";
                const adminCategory = item.verified_category_name ?? origCategory;

                const origName = item.item_name;
                const adminName = item.verified_item_name ?? origName;

                const origQty = String(item.declared_quantity);
                const adminQty = String(item.received_quantity ?? item.declared_quantity);

                const origSize = item.size || "Không áp dụng";
                const adminSize =
                  (item.verified_size !== undefined ? item.verified_size : item.size) ||
                  "Không áp dụng";

                const origColor = item.color || "Không áp dụng";
                const adminColor =
                  (item.verified_color !== undefined ? item.verified_color : item.color) ||
                  "Không áp dụng";

                const origCond = item.condition_note || "Không có";
                const adminCond = item.verified_condition_note ?? origCond;

                const rows = [
                  { label: "Danh mục", orig: origCategory, admin: adminCategory },
                  { label: "Tên món đồ", orig: origName, admin: adminName },
                  { label: "Số lượng", orig: origQty, admin: adminQty },
                  { label: "Kích cỡ (Size)", orig: origSize, admin: adminSize },
                  { label: "Màu sắc", orig: origColor, admin: adminColor },
                  { label: "Tình trạng", orig: origCond, admin: adminCond },
                ];

                const deliveryBadge =
                  t.delivery_method === "post_office"
                    ? "Bưu điện: Trụ sở đã tiếp nhận"
                    : "Trực tiếp: Trụ sở đã tiếp nhận";

                return (
                  <div
                    key={t.id}
                    className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-sm font-bold text-emerald-700">
                          {t.ticket_code}
                        </span>
                        <span className="inline-flex items-center rounded-full border border-teal-200 bg-teal-50 px-2.5 py-0.5 text-xs font-semibold text-teal-800">
                          {deliveryBadge}
                        </span>
                      </div>
                      <StatusBadge status={t.status} />
                    </div>

                    <div className="grid gap-4 md:grid-cols-2">
                      {/* Bên trái: Phiếu gốc */}
                      <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
                        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                          Phiếu quyên góp gốc của bạn
                        </h3>
                        <dl className="space-y-2 text-sm">
                          {rows.map((row) => (
                            <div key={row.label} className="flex justify-between gap-3">
                              <dt className="text-xs text-slate-500">{row.label}:</dt>
                              <dd className="text-right font-medium text-slate-800">{row.orig}</dd>
                            </div>
                          ))}
                        </dl>
                        {item.image_url && (
                          <div>
                            <p className="mb-1 text-xs text-slate-500">Hình ảnh món đồ bạn gửi:</p>
                            <img
                              src={item.image_url}
                              alt="Ảnh gốc"
                              className="h-20 w-20 rounded-lg border border-slate-200 object-cover"
                            />
                          </div>
                        )}
                      </div>

                      {/* Bên phải: Phiếu Admin đã chỉnh sửa */}
                      <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
                        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                          Phiếu Admin đã xác nhận / chỉnh sửa
                        </h3>
                        <dl className="space-y-2 text-sm">
                          {rows.map((row) => {
                            const changed = row.admin !== row.orig;
                            return (
                              <div key={row.label} className="flex justify-between gap-3">
                                <dt className="text-xs text-slate-500">{row.label}:</dt>
                                <dd
                                  className={`text-right ${
                                    changed
                                      ? "font-semibold text-rose-600"
                                      : "font-medium text-emerald-600"
                                  }`}
                                >
                                  {row.admin}
                                </dd>
                              </div>
                            );
                          })}
                        </dl>
                        {item.arrival_image_url && (
                          <div>
                            <p className="mb-1 text-xs text-slate-500">
                              Hình ảnh đã tiếp nhận tại trụ sở:
                            </p>
                            <img
                              src={item.arrival_image_url}
                              alt="Ảnh đã tiếp nhận tại trụ sở"
                              className="h-20 w-20 rounded-lg border border-slate-200 object-cover"
                            />
                          </div>
                        )}
                      </div>
                    </div>

                    {t.admin_note && (
                      <p className="rounded-xl bg-slate-50 px-3.5 py-2 text-xs text-slate-600">
                        <strong>Ghi chú từ Admin:</strong> {t.admin_note}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* TAB 5: TỪ CHỐI PHIẾU */}
      {activeTab === "rejected" && (
        <div className="space-y-5">
          <div>
            <h2 className="text-lg font-bold text-slate-900">
              Từ chối phiếu ({rejectedTickets.length})
            </h2>
            <p className="text-xs text-slate-500">
              Hiển thị thông tin các phiếu bị từ chối nhập kho kèm lý do cụ thể từ Admin.
            </p>
          </div>

          {rejectedTickets.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
              Bạn chưa có phiếu nào bị từ chối nhập kho.
            </div>
          ) : (
            <div className="space-y-4">
              {rejectedTickets.map((t) => {
                const item = t.items[0];
                const reason = item?.reject_reason || t.admin_note || "Không đạt yêu cầu tiếp nhận.";
                return (
                  <div
                    key={t.id}
                    className="space-y-3 rounded-2xl border border-rose-200 bg-white p-5 shadow-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rose-100 pb-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-sm font-bold text-rose-700">
                          {t.ticket_code}
                        </span>
                        <StatusBadge status={t.status} />
                        <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                          {t.delivery_method === "post_office" ? "Gửi bưu điện" : "Gửi trực tiếp"}
                        </span>
                      </div>
                    </div>

                    {item && (
                      <div className="flex flex-wrap items-start gap-4 rounded-xl bg-slate-50 p-3.5 text-sm">
                        {item.image_url && (
                          <img
                            src={item.image_url}
                            alt={item.item_name}
                            className="h-16 w-16 shrink-0 rounded-lg border border-slate-200 object-cover"
                          />
                        )}
                        <div className="flex-1">
                          <p className="font-semibold text-slate-900">
                            {item.item_name} &times; {item.declared_quantity}
                          </p>
                          <p className="mt-0.5 text-xs text-slate-500">
                            {item.category_name} {item.size ? `• Size: ${item.size}` : ""}{" "}
                            {item.color ? `• Màu: ${item.color}` : ""}
                          </p>
                        </div>
                        {item.arrival_image_url && (
                          <div className="text-right">
                            <p className="mb-1 text-[11px] font-medium text-slate-500">
                              Ảnh tiếp nhận tại trụ sở:
                            </p>
                            <img
                              src={item.arrival_image_url}
                              alt="Ảnh tại trụ sở"
                              className="ml-auto h-16 w-16 rounded-lg border border-slate-200 object-cover"
                            />
                          </div>
                        )}
                      </div>
                    )}

                    <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
                      <strong>Lý do từ chối nhập kho:</strong> {reason}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* TAB 6: TẤM LÒNG VÀNG (XEM MÓN ĐỒ CỦA MÌNH ĐÃ TRAO TAY TỚI NGƯỜI NÀO) */}
      {activeTab === "gratitude" && (
        <div className="space-y-5">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900">
              <HeartHandshake className="h-5 w-5 text-amber-500" />
              Tấm lòng vàng ({handovers.length})
            </h2>
            <p className="text-xs text-slate-500">
              Ghi nhận những món đồ bạn đã quyên góp và được trao tay trực tiếp tới người cần hỗ trợ.
            </p>
          </div>

          {handovers.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
              Chưa có món đồ nào của bạn được trao tay tới người nhận.
            </div>
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              {handovers.map((h) => (
                <div
                  key={h.id}
                  className="space-y-2.5 rounded-2xl border border-amber-200 bg-white p-5 shadow-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-sm font-bold text-emerald-700">
                      {h.donation_ticket_code || `PT-${h.id}`}
                    </span>
                    <StatusBadge status="distributed" />
                  </div>
                  <p className="text-sm font-semibold text-slate-900">
                    {h.item_name} &times; {h.quantity}
                  </p>
                  <p className="text-xs text-slate-500">
                    {h.category_name}
                    {h.size ? ` • Size: ${h.size}` : ""}
                    {h.color ? ` • Màu: ${h.color}` : ""}
                  </p>
                  <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-900">
                    <p>
                      Món đồ của bạn đã được <strong>trao tay tới người nhận</strong>:{" "}
                      <strong>{h.recipient_name}</strong> (Mã phiếu nhận: {h.receive_code}).
                    </p>
                    <p className="mt-1 font-medium text-emerald-700">
                      Cảm ơn tấm lòng vàng của bạn!
                    </p>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
