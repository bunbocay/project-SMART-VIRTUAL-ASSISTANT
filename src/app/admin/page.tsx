"use client";

import { useEffect, useMemo, useState } from "react";
import jsQR from "jsqr";
import {
  ShieldCheck,
  Warehouse,
  PackageCheck,
  UserCheck,
  CheckCircle2,
  AlertCircle,
  QrCode,
  ImagePlus,
  Search,
  X,
} from "lucide-react";
import { StatusBadge } from "@/components/StatusBadge";
import { RoleGuard } from "@/components/RoleGuard";
import { DonationTicket, ReceiveTicket, RecipientApplication, WarehouseItem } from "@/types/donation";
import {
  COLOR_OPTIONS,
  DONATION_CATALOG,
  normalizeVietnamese,
  SIZE_OPTIONS,
} from "@/lib/catalog";

type AdminTab = "donations" | "recipients" | "warehouse";

async function decodeQrFromFile(file: File): Promise<string> {
  const dataUrl = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("Không thể đọc tệp ảnh QR"));
    reader.readAsDataURL(file);
  });

  const img = await new Promise<HTMLImageElement>((resolve, reject) => {
    const el = new Image();
    el.onload = () => resolve(el);
    el.onerror = () => reject(new Error("Ảnh QR không hợp lệ"));
    el.src = dataUrl;
  });

  const canvas = document.createElement("canvas");
  canvas.width = img.width;
  canvas.height = img.height;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("Không thể khởi tạo bộ giải mã QR");

  ctx.drawImage(img, 0, 0);
  const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const result = jsQR(imageData.data, imageData.width, imageData.height);
  if (!result?.data) {
    throw new Error("Không nhận diện được mã QR từ hình ảnh này. Vui lòng chọn ảnh QR rõ nét.");
  }

  try {
    const parsed = JSON.parse(result.data) as { ticket?: string; receiveTicket?: string };
    if (parsed?.receiveTicket) return parsed.receiveTicket;
    if (parsed?.ticket) return parsed.ticket;
  } catch {
    // plain string ticket code
  }
  return result.data.trim();
}

export default function AdminPage() {
  return (
    <RoleGuard allowedRole="admin">
      <AdminContent />
    </RoleGuard>
  );
}

function AdminContent() {
  const [activeTab, setActiveTab] = useState<AdminTab>("donations");
  const [tickets, setTickets] = useState<DonationTicket[]>([]);
  const [warehouse, setWarehouse] = useState<WarehouseItem[]>([]);
  const [recipients, setRecipients] = useState<RecipientApplication[]>([]);
  const [receiveTickets, setReceiveTickets] = useState<ReceiveTicket[]>([]);
  const [selectedReceiveTicketId, setSelectedReceiveTicketId] = useState<number | null>(null);
  const [receiveFilter, setReceiveFilter] = useState<
    "all" | "pending" | "needs_more_info" | "approved" | "rejected"
  >("all");
  const [pendingActionMode, setPendingActionMode] = useState<
    null | "needs_more_info" | "rejected"
  >(null);
  const [actionReasonInput, setActionReasonInput] = useState("");
  const [warehouseFilter, setWarehouseFilter] = useState<"all" | "available" | "distributed">(
    "all"
  );
  const [toast, setToast] = useState<{ type: "success" | "error"; text: string } | null>(null);

  // Phiếu đang được Admin quét QR & xác minh
  const [activeTicketId, setActiveTicketId] = useState<number | null>(null);
  const [categoryId, setCategoryId] = useState<number>(DONATION_CATALOG[0].id);
  const [subCategoryId, setSubCategoryId] = useState<string>(DONATION_CATALOG[0].subCategories[0].id);
  const [itemSearch, setItemSearch] = useState("");
  const [selectedItemName, setSelectedItemName] = useState("");
  const [showSuggestions, setShowSuggestions] = useState(false);
  const [receivedQty, setReceivedQty] = useState(1);
  const [size, setSize] = useState("");
  const [color, setColor] = useState("");
  const [conditionNote, setConditionNote] = useState("");
  const [arrivalImageUrl, setArrivalImageUrl] = useState("");
  const [adminNote, setAdminNote] = useState("");

  // Chỉ hiển thị các phiếu đã được quét QR (verifying / warehoused / rejected)
  const scannedTickets = useMemo(
    () =>
      tickets.filter(
        (t) => t.status === "verifying" || t.status === "warehoused" || t.status === "rejected"
      ),
    [tickets]
  );

  // Chỉ hiển thị phiếu nhận quyên góp không ở trạng thái đang chỉnh sửa (editable)
  const submittedReceiveTickets = useMemo(() => {
    const nonEditable = receiveTickets.filter((rt) => rt.status !== "editable");
    if (receiveFilter === "all") return nonEditable;
    return nonEditable.filter((rt) => rt.status === receiveFilter);
  }, [receiveTickets, receiveFilter]);

  const selectedReceiveTicket = useMemo(
    () => submittedReceiveTickets.find((rt) => rt.id === selectedReceiveTicketId) ?? null,
    [submittedReceiveTickets, selectedReceiveTicketId]
  );

  const filteredWarehouse = useMemo(() => {
    if (warehouseFilter === "all") return warehouse;
    return warehouse.filter((w) => w.status === warehouseFilter);
  }, [warehouse, warehouseFilter]);

  const activeTicket = useMemo(
    () => scannedTickets.find((t) => t.id === activeTicketId) ?? null,
    [scannedTickets, activeTicketId]
  );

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

  function populateFormFromTicket(t: DonationTicket) {
    const item = t.items[0];
    const main =
      DONATION_CATALOG.find((c) => c.id === (item?.verified_category_id ?? item?.category_id)) ??
      DONATION_CATALOG[0];
    const targetName = item?.verified_item_name ?? item?.item_name ?? "";
    const sub =
      main.subCategories.find((s) => s.items.includes(targetName)) ?? main.subCategories[0];

    setActiveTicketId(t.id);
    setCategoryId(main.id);
    setSubCategoryId(sub.id);
    setSelectedItemName(targetName);
    setItemSearch(targetName);
    setReceivedQty(item?.received_quantity ?? item?.declared_quantity ?? 1);
    setSize(
      sub.sizeType === "none"
        ? ""
        : (item?.verified_size !== undefined ? item.verified_size : item?.size) ||
            SIZE_OPTIONS[sub.sizeType][0]
    );
    setColor(
      sub.hasColor
        ? (item?.verified_color !== undefined ? item.verified_color : item?.color) ||
            COLOR_OPTIONS[0]
        : ""
    );
    setConditionNote(item?.verified_condition_note ?? item?.condition_note ?? "");
    setArrivalImageUrl(item?.arrival_image_url ?? "");
    setAdminNote(t.admin_note ?? "");
  }

  async function loadAll() {
    const [dRes, rRes, rtRes] = await Promise.all([
      fetch("/api/donations"),
      fetch("/api/recipients"),
      fetch("/api/receive-tickets"),
    ]);
    const dData = await dRes.json();
    const rData = await rRes.json();
    const rtData = await rtRes.json();
    setTickets(dData.tickets ?? []);
    setWarehouse(dData.warehouse ?? []);
    setRecipients(rData.recipients ?? []);
    setReceiveTickets(rtData.receiveTickets ?? []);
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function handleQrImageUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setToast(null);
    try {
      const code = await decodeQrFromFile(file);
      const res = await fetch("/api/donations", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "scan_qr", ticket_code: code }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Không tìm thấy phiếu");

      await loadAll();
      populateFormFromTicket(data.ticket);
      const deliveryLabel =
        data.ticket.delivery_method === "post_office"
          ? "Bưu điện: Trụ sở đã tiếp nhận"
          : "Trực tiếp: Trụ sở đã tiếp nhận";
      setToast({
        type: "success",
        text:
          data.ticket.status === "warehoused" || data.ticket.status === "distributed"
            ? `Phiếu ${data.ticket.ticket_code} đã nhập kho trước đó, không cần xác minh nữa.`
            : `Đã quét QR phiếu ${data.ticket.ticket_code}. Trạng thái chuyển sang Đang xác minh (${deliveryLabel}).`,
      });
    } catch (err) {
      setToast({ type: "error", text: (err as Error).message });
    } finally {
      e.target.value = "";
    }
  }

  function handleArrivalImageUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) {
      setToast({ type: "error", text: "Ảnh tiếp nhận không được vượt quá 5MB." });
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setArrivalImageUrl(reader.result);
      }
    };
    reader.readAsDataURL(file);
  }

  async function handleConfirmVerification(e: React.FormEvent) {
    e.preventDefault();
    if (!activeTicket) return;
    setToast(null);

    const resolvedItemName =
      selectedItemName && selectedSub.items.includes(selectedItemName)
        ? selectedItemName
        : selectedSub.items.find(
            (i) => normalizeVietnamese(i) === normalizeVietnamese(itemSearch)
          ) ?? "";

    if (!resolvedItemName) {
      setToast({
        type: "error",
        text: "Vui lòng bấm chọn đúng tên món đồ từ danh sách đề xuất ở mục 3 (chưa chọn món đồ chuẩn).",
      });
      return;
    }

    const res = await fetch("/api/donations", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id: activeTicket.id,
        action: "verify_and_warehouse",
        verified_category_id: categoryId,
        verified_sub_category_id: selectedSub.id,
        verified_item_name: resolvedItemName,
        received_quantity: receivedQty,
        verified_size: selectedSub.sizeType === "none" ? null : size,
        verified_color: selectedSub.hasColor ? color : null,
        verified_condition_note: conditionNote,
        arrival_image_url: arrivalImageUrl || undefined,
        admin_note: adminNote || "Đã xác minh đối chiếu tại trụ sở.",
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setToast({ type: "error", text: data.error || "Không thể xác nhận phiếu" });
      return;
    }

    setToast({
      type: "success",
      text: `Đã xác nhận phiếu ${activeTicket.ticket_code}. Phiếu đã được chuyển sang mục Phản hồi món đồ cho người quyên góp.`,
    });
    await loadAll();
  }

  async function handleRejectTicket() {
    if (!activeTicket) return;
    setToast(null);

    const res = await fetch("/api/donations", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id: activeTicket.id,
        action: "reject_ticket",
        arrival_image_url: arrivalImageUrl || undefined,
        admin_note:
          adminNote.trim() || "Món đồ không đạt yêu cầu tiếp nhận hoặc không đúng mô tả.",
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setToast({ type: "error", text: data.error || "Không thể từ chối phiếu" });
      return;
    }

    setToast({
      type: "success",
      text: `Đã từ chối nhập kho phiếu ${activeTicket.ticket_code}. Thông tin từ chối đã gửi sang mục Từ chối phiếu của người quyên góp.`,
    });
    await loadAll();
  }

  async function handleRecipientDecision(
    id: number,
    status: "approved" | "needs_more_info" | "rejected"
  ) {
    const res = await fetch("/api/recipients", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id,
        status,
        verification_note:
          status === "approved"
            ? "Admin đã đối chiếu CCCD và xác minh hoàn cảnh hợp lệ."
            : status === "needs_more_info"
            ? "Vui lòng bổ sung giấy xác nhận của chính quyền địa phương."
            : "Hồ sơ chưa đạt yêu cầu xác minh.",
      }),
    });
    if (res.ok) {
      setToast({ type: "success", text: "Đã cập nhật trạng thái hồ sơ người nhận." });
      await loadAll();
    }
  }

  async function handleReceiveTicketDecision(
    id: number,
    status: "approved" | "needs_more_info" | "rejected"
  ) {
    if ((status === "needs_more_info" || status === "rejected") && !actionReasonInput.trim()) {
      setToast({
        type: "error",
        text:
          status === "needs_more_info"
            ? "Vui lòng nhập lý do yêu cầu bổ sung."
            : "Vui lòng nhập lý do từ chối phiếu.",
      });
      return;
    }

    const res = await fetch("/api/receive-tickets", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id,
        status,
        admin_note: status === "needs_more_info" ? actionReasonInput.trim() : undefined,
        reject_reason: status === "rejected" ? actionReasonInput.trim() : undefined,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setToast({ type: "error", text: data.error || "Không thể xử lý phiếu" });
      return;
    }

    setPendingActionMode(null);
    setActionReasonInput("");
    setToast({
      type: "success",
      text:
        status === "approved"
          ? "Đã tiếp nhận phiếu nhận quyên góp."
          : status === "needs_more_info"
          ? "Đã chuyển phiếu sang trạng thái Yêu cầu bổ sung."
          : "Đã từ chối phiếu nhận quyên góp.",
    });
    await loadAll();
  }

  async function handleWarehouseQrHandover(e: React.ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files ?? []);
    if (files.length === 0) return;
    setToast(null);

    const successes: string[] = [];
    const errors: string[] = [];

    for (const file of files) {
      try {
        const code = await decodeQrFromFile(file);
        const res = await fetch("/api/receive-tickets", {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action: "handover_by_qr", receive_code: code }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Không thể đối chiếu mã QR xuất kho");

        successes.push(
          `${data.receiveTicket.receive_code} (${data.receiveTicket.quantity} ${data.receiveTicket.item_name})`
        );
      } catch (err) {
        errors.push(`${file.name}: ${(err as Error).message}`);
      }
    }

    await loadAll();

    if (errors.length === 0) {
      setToast({
        type: "success",
        text: `Đã xuất kho & trao tay thành công ${successes.length} phiếu: ${successes.join(", ")}.`,
      });
    } else if (successes.length > 0) {
      setToast({
        type: "success",
        text: `Thành công ${successes.length} phiếu (${successes.join(", ")}). Lỗi ${errors.length} ảnh: ${errors.join(" | ")}`,
      });
    } else {
      setToast({
        type: "error",
        text: errors.join(" | "),
      });
    }

    e.target.value = "";
  }

  return (
    <div className="space-y-8">
      <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-center">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-slate-900">
            <ShieldCheck className="h-6 w-6 text-emerald-600" />
            Quản trị &amp; Kho
          </h1>
          <p className="text-sm text-slate-500">
            Quét hình ảnh mã QR để tiếp nhận phiếu quyên góp, thẩm định hồ sơ nhận đồ và theo dõi tồn kho.
          </p>
        </div>

        <div className="flex flex-wrap rounded-xl border border-slate-200 bg-white p-1">
          <button
            type="button"
            onClick={() => setActiveTab("donations")}
            className={`flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "donations"
                ? "bg-emerald-600 text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <PackageCheck className="h-4 w-4" />
            Quản trị phiếu quyên góp
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("recipients")}
            className={`flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "recipients"
                ? "bg-amber-600 text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <UserCheck className="h-4 w-4" />
            Quản trị phiếu nhận đồ ({submittedReceiveTickets.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("warehouse")}
            className={`flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "warehouse"
                ? "bg-indigo-600 text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <Warehouse className="h-4 w-4" />
            Kho ({warehouse.length})
          </button>
        </div>
      </div>

      {toast && (
        <div
          className={`flex items-center gap-2 rounded-xl border px-4 py-3 text-sm ${
            toast.type === "success"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
              : "border-rose-200 bg-rose-50 text-rose-800"
          }`}
        >
          {toast.type === "success" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="h-4 w-4 shrink-0" />
          )}
          {toast.text}
        </div>
      )}

      {/* MỤC 1: QUẢN TRỊ PHIẾU QUYÊN GÓP (CHỈ HIỆN KHI CÓ MÃ QR) */}
      {activeTab === "donations" && (
        <section className="grid gap-8 lg:grid-cols-5">
          {/* Cột trái: Nhập ảnh mã QR + Danh sách phiếu đã quét QR */}
          <div className="space-y-5 lg:col-span-2">
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
              <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
                <QrCode className="h-5 w-5 text-emerald-600" />
                Nhập hình ảnh mã QR phiếu quyên góp
              </h2>
              <p className="mt-1 text-xs text-slate-500">
                Chỉ những phiếu có mã QR được tải lên tại đây mới hiển thị để xác minh và chuyển sang{" "}
                <strong>Đang xác minh</strong> (Trụ sở đã tiếp nhận).
              </p>

              <label className="mt-4 flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-emerald-300 bg-emerald-50/50 px-4 py-6 text-center transition hover:bg-emerald-50">
                <QrCode className="h-8 w-8 text-emerald-600" />
                <span className="text-sm font-semibold text-emerald-800">
                  Chọn ảnh mã QR (.png / .jpg) để mở phiếu
                </span>
                <span className="text-xs text-slate-500">
                  Hệ thống tự động giải mã QR từ kiện hàng
                </span>
                <input
                  type="file"
                  accept="image/*"
                  onChange={handleQrImageUpload}
                  className="hidden"
                />
              </label>
            </div>

            <div className="space-y-3">
              <h3 className="text-sm font-bold text-slate-800">
                Phiếu đã tiếp nhận qua QR ({scannedTickets.length})
              </h3>
              {scannedTickets.length === 0 ? (
                <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-6 text-center text-xs text-slate-500">
                  Chưa có phiếu nào được quét QR. Hãy tải ảnh mã QR ở trên để mở phiếu.
                </div>
              ) : (
                scannedTickets.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => populateFormFromTicket(t)}
                    className={`w-full rounded-2xl border p-4 text-left transition ${
                      activeTicketId === t.id
                        ? "border-emerald-600 bg-emerald-50/60 ring-2 ring-emerald-500/20"
                        : "border-slate-200 bg-white hover:border-emerald-300"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-sm font-bold text-emerald-700">
                        {t.ticket_code}
                      </span>
                      <StatusBadge status={t.status} />
                    </div>
                    <p className="mt-1 text-xs font-medium text-slate-700">
                      {t.delivery_method === "post_office"
                        ? "Bưu điện: Trụ sở đã tiếp nhận"
                        : "Trực tiếp: Trụ sở đã tiếp nhận"}
                    </p>
                    <p className="mt-0.5 text-xs text-slate-500">
                      {t.items[0]?.item_name} &bull; Người gửi: {t.donor_display_name}
                    </p>
                  </button>
                ))
              )}
            </div>
          </div>

          {/* Cột phải: Form phiếu quyên góp điền sẵn cho Admin đối chiếu */}
          <div className="lg:col-span-3">
            {activeTicket ? (
              activeTicket.status === "warehoused" ||
              activeTicket.status === "distributed" ||
              activeTicket.status === "rejected" ? (
                <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                    <div>
                      <h2 className="text-lg font-bold text-slate-900">
                        Phiếu {activeTicket.ticket_code}
                      </h2>
                      <p className="text-xs text-slate-500">
                        Người quyên góp: <strong>{activeTicket.donor_display_name}</strong> (@
                        {activeTicket.donor_username})
                      </p>
                    </div>
                    <StatusBadge status={activeTicket.status} />
                  </div>

                  <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
                    <CheckCircle2 className="h-4 w-4 shrink-0" />
                    Phiếu này đã nhập kho (hoặc đã hoàn tất xử lý), không cần xác minh nữa.
                  </div>

                  {activeTicket.items[0] && (
                    <div className="space-y-2 rounded-xl bg-slate-50 p-4 text-sm">
                      <p className="font-semibold text-slate-900">
                        {activeTicket.items[0].verified_item_name ?? activeTicket.items[0].item_name}{" "}
                        &times;{" "}
                        {activeTicket.items[0].received_quantity ??
                          activeTicket.items[0].declared_quantity}
                      </p>
                      <p className="text-xs text-slate-500">
                        {activeTicket.items[0].verified_category_name ??
                          activeTicket.items[0].category_name}
                        {(activeTicket.items[0].verified_size ?? activeTicket.items[0].size)
                          ? ` • Size: ${activeTicket.items[0].verified_size ?? activeTicket.items[0].size}`
                          : ""}
                        {(activeTicket.items[0].verified_color ?? activeTicket.items[0].color)
                          ? ` • Màu: ${activeTicket.items[0].verified_color ?? activeTicket.items[0].color}`
                          : ""}
                      </p>
                      {activeTicket.admin_note && (
                        <p className="text-xs text-slate-600">
                          Ghi chú Admin: {activeTicket.admin_note}
                        </p>
                      )}
                    </div>
                  )}
                </div>
              ) : (
                <form
                  onSubmit={handleConfirmVerification}
                  className="space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
                >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">
                      Xác minh phiếu {activeTicket.ticket_code}
                    </h2>
                    <p className="text-xs text-slate-500">
                      Người quyên góp: <strong>{activeTicket.donor_display_name}</strong> (@
                      {activeTicket.donor_username}) &bull;{" "}
                      <span className="font-semibold text-emerald-700">
                        {activeTicket.delivery_method === "post_office"
                          ? "Bưu điện: Trụ sở đã tiếp nhận"
                          : "Trực tiếp: Trụ sở đã tiếp nhận"}
                      </span>
                    </p>
                  </div>
                  <StatusBadge status={activeTicket.status} />
                </div>

                {/* Cấu trúc giống phiếu quyên góp */}
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    Hình thức gửi hàng
                  </label>
                  <input
                    disabled
                    value={
                      activeTicket.delivery_method === "post_office"
                        ? "Gửi qua bưu điện / đơn vị vận chuyển"
                        : "Gửi trực tiếp tại trụ sở tiếp nhận"
                    }
                    className="w-full rounded-lg border border-slate-200 bg-slate-100 px-3 py-2 text-sm text-slate-600"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    1. Danh mục món đồ chính *
                  </label>
                  <select
                    value={categoryId}
                    onChange={(e) => {
                      const nextId = Number(e.target.value);
                      const nextMain = DONATION_CATALOG.find((c) => c.id === nextId) ?? DONATION_CATALOG[0];
                      const nextSub = nextMain.subCategories[0];
                      setCategoryId(nextId);
                      setSubCategoryId(nextSub.id);
                      setSelectedItemName("");
                      setItemSearch("");
                      setSize(nextSub.sizeType === "none" ? "" : SIZE_OPTIONS[nextSub.sizeType][0]);
                      setColor(nextSub.hasColor ? COLOR_OPTIONS[0] : "");
                    }}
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
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    2. Nhóm món đồ chi tiết *
                  </label>
                  <select
                    value={selectedSub.id}
                    onChange={(e) => {
                      const nextSub =
                        selectedMain.subCategories.find((s) => s.id === e.target.value) ??
                        selectedMain.subCategories[0];
                      setSubCategoryId(nextSub.id);
                      setSelectedItemName("");
                      setItemSearch("");
                      setSize(nextSub.sizeType === "none" ? "" : SIZE_OPTIONS[nextSub.sizeType][0]);
                      setColor(nextSub.hasColor ? COLOR_OPTIONS[0] : "");
                    }}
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
                    3. Món đồ cụ thể (đối chiếu thực tế) *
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
                          className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-emerald-500 focus:outline-none"
                        />
                      </div>
                      {showSuggestions && (
                        <div className="absolute z-20 mt-1 max-h-44 w-full overflow-y-auto rounded-xl border border-slate-200 bg-white py-1 shadow-lg">
                          {suggestedItems.map((item) => (
                            <button
                              key={item}
                              type="button"
                              onMouseDown={() => {
                                setSelectedItemName(item);
                                setItemSearch(item);
                                setShowSuggestions(false);
                              }}
                              className="block w-full px-3.5 py-2 text-left text-sm text-slate-700 hover:bg-emerald-50"
                            >
                              {item}
                            </button>
                          ))}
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
                        value={size}
                        onChange={(e) => setSize(e.target.value)}
                        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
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
                    <label className="mb-1 block text-xs font-medium text-slate-700">
                      Số lượng thực nhận (Khai báo: {activeTicket.items[0]?.declared_quantity}) *
                    </label>
                    <input
                      type="number"
                      min={0}
                      required
                      value={receivedQty}
                      onChange={(e) => setReceivedQty(Number(e.target.value))}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                </div>

                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    Màu sắc {selectedSub.hasColor ? "*" : ""}
                  </label>
                  {selectedSub.hasColor ? (
                    <select
                      value={color}
                      onChange={(e) => setColor(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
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
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    Ghi chú tình trạng thực tế
                  </label>
                  <textarea
                    rows={2}
                    value={conditionNote}
                    onChange={(e) => setConditionNote(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>

                {activeTicket.items[0]?.image_url && (
                  <div>
                    <p className="mb-1 text-xs font-medium text-slate-700">
                      Hình ảnh người quyên góp khai báo:
                    </p>
                    <img
                      src={activeTicket.items[0].image_url}
                      alt="Ảnh khai báo"
                      className="h-24 w-24 rounded-xl border border-slate-200 object-cover"
                    />
                  </div>
                )}

                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    Hình ảnh đã tiếp nhận tại trụ sở (Admin chụp đối chiếu)
                  </label>
                  <label className="flex cursor-pointer items-center justify-center gap-2 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-3 text-xs font-medium text-slate-600 hover:border-emerald-400 hover:bg-emerald-50/50">
                    <ImagePlus className="h-4 w-4 text-emerald-600" />
                    <span>
                      {arrivalImageUrl
                        ? "Thay đổi hình ảnh đã tiếp nhận tại trụ sở"
                        : "Thêm hình ảnh món đồ đã nhận tại trụ sở"}
                    </span>
                    <input
                      type="file"
                      accept="image/*"
                      onChange={handleArrivalImageUpload}
                      className="hidden"
                    />
                  </label>
                  {arrivalImageUrl && (
                    <div className="mt-2 flex items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 p-2">
                      <img
                        src={arrivalImageUrl}
                        alt="Ảnh đã tiếp nhận tại trụ sở"
                        className="h-16 w-16 rounded-lg object-cover"
                      />
                      <span className="flex-1 text-xs text-slate-600">
                        Hình ảnh đã tiếp nhận tại trụ sở
                      </span>
                      <button
                        type="button"
                        onClick={() => setArrivalImageUrl("")}
                        className="rounded-lg p-1 text-slate-400 hover:bg-slate-200"
                      >
                        <X className="h-4 w-4" />
                      </button>
                    </div>
                  )}
                </div>

                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    Ghi chú của Admin gửi người quyên góp
                  </label>
                  <input
                    value={adminNote}
                    onChange={(e) => setAdminNote(e.target.value)}
                    placeholder="VD: Đã tiếp nhận đủ và nhập kho..."
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>

                <div className="flex flex-wrap gap-3">
                  <button
                    type="submit"
                    className="flex-1 rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-emerald-700"
                  >
                    Xác nhận phiếu
                  </button>
                  <button
                    type="button"
                    onClick={handleRejectTicket}
                    className="rounded-xl border border-rose-300 bg-rose-50 px-5 py-2.5 text-sm font-semibold text-rose-700 transition hover:bg-rose-100"
                  >
                    Từ chối phiếu
                  </button>
                </div>
              </form>
              )
            ) : (
              <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center text-sm text-slate-500">
                Vui lòng tải lên hình ảnh mã QR của phiếu quyên góp ở cột bên trái để xem và xác minh phiếu.
              </div>
            )}
          </div>
        </section>
      )}

      {/* MỤC 2: QUẢN TRỊ PHIẾU NHẬN ĐỒ (CHỈ HIỆN PHIẾU KHÔNG CÒN Ở TRẠNG THÁI EDITABLE, CHỈ ĐƯỢC XEM) */}
      {activeTab === "recipients" && (
        <section className="space-y-8">
          <div className="grid gap-8 lg:grid-cols-5">
            {/* Cột trái: Danh sách phiếu nhận quyên góp */}
            <div className="space-y-3 lg:col-span-2">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900">
                <UserCheck className="h-5 w-5 text-amber-600" />
                Phiếu nhận quyên góp ({submittedReceiveTickets.length})
              </h2>
              <p className="text-xs text-slate-500">
                Chỉ hiển thị các phiếu đã hết thời gian chỉnh sửa. Bấm vào phiếu để xem chi tiết (chỉ xem, không chỉnh sửa).
              </p>
              <div className="flex flex-wrap gap-1.5">
                {[
                  { id: "all", label: "Tất cả" },
                  { id: "pending", label: "Chờ duyệt" },
                  { id: "needs_more_info", label: "Yêu cầu bổ sung" },
                  { id: "approved", label: "Đã tiếp nhận" },
                  { id: "rejected", label: "Từ chối" },
                ].map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() =>
                      setReceiveFilter(
                        f.id as "all" | "pending" | "needs_more_info" | "approved" | "rejected"
                      )
                    }
                    className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold transition ${
                      receiveFilter === f.id
                        ? "border-amber-600 bg-amber-50 text-amber-800"
                        : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>

              {submittedReceiveTickets.length === 0 ? (
                <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-6 text-center text-xs text-slate-500">
                  Chưa có phiếu nhận quyên góp nào sẵn sàng xét duyệt.
                </div>
              ) : (
                <div className="space-y-3">
                  {submittedReceiveTickets.map((rt) => (
                    <button
                      key={rt.id}
                      type="button"
                      onClick={() => {
                        setSelectedReceiveTicketId(rt.id);
                        setPendingActionMode(null);
                        setActionReasonInput("");
                      }}
                      className={`w-full rounded-2xl border p-4 text-left transition ${
                        selectedReceiveTicketId === rt.id
                          ? "border-amber-600 bg-amber-50/70 ring-2 ring-amber-500/20"
                          : "border-slate-200 bg-white hover:border-amber-300"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-sm font-bold text-indigo-700">
                          {rt.receive_code}
                        </span>
                        <StatusBadge status={rt.status} />
                      </div>
                      <p className="mt-1 text-sm font-semibold text-slate-900">
                        {rt.item_name} &times; {rt.quantity}
                      </p>
                      <p className="mt-0.5 text-xs text-slate-500">
                        Người nhận: {rt.recipient_name}
                      </p>
                    </button>
                  ))}
                </div>
              )}
            </div>

            {/* Cột phải: Chi tiết phiếu nhận quyên góp (Chế độ chỉ xem) */}
            <div className="lg:col-span-3">
              {selectedReceiveTicket ? (
                <div className="space-y-5 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                    <div>
                      <h3 className="text-lg font-bold text-slate-900">
                        Chi tiết phiếu {selectedReceiveTicket.receive_code}
                      </h3>
                      <p className="text-xs text-slate-500">
                        Người nhận: <strong>{selectedReceiveTicket.recipient_name}</strong> &bull; Chế độ chỉ xem (không chỉnh sửa)
                      </p>
                    </div>
                    <StatusBadge status={selectedReceiveTicket.status} />
                  </div>

                  {/* Thông tin người tạo phiếu (Người đại diện) */}
                  <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
                    <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                      Thông tin Người tạo phiếu
                    </h4>
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div>
                        <label className="mb-1 block text-xs font-medium text-slate-600">
                          Họ và tên
                        </label>
                        <input
                          readOnly
                          value={
                            selectedReceiveTicket.creator_full_name ||
                            selectedReceiveTicket.recipient_name
                          }
                          className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-800"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-xs font-medium text-slate-600">
                          Số CCCD/CMND
                        </label>
                        <input
                          readOnly
                          value={selectedReceiveTicket.creator_id_card_number || "Chưa cập nhật"}
                          className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-xs font-medium text-slate-600">
                          Ngày tháng năm sinh
                        </label>
                        <input
                          readOnly
                          value={selectedReceiveTicket.creator_date_of_birth || "Chưa cập nhật"}
                          className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-xs font-medium text-slate-600">
                          Giới tính
                        </label>
                        <input
                          readOnly
                          value={
                            selectedReceiveTicket.creator_gender === "female"
                              ? "Nữ"
                              : selectedReceiveTicket.creator_gender === "male"
                              ? "Nam"
                              : selectedReceiveTicket.creator_gender === "other"
                              ? "Khác"
                              : "Chưa cập nhật"
                          }
                          className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700"
                        />
                      </div>
                    </div>
                  </div>

                  {/* Thông tin hoàn cảnh, ảnh & video */}
                  <div className="space-y-3">
                    <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                      1. Hoàn cảnh, Ảnh &amp; Video
                    </h4>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">
                        Mô tả hoàn cảnh
                      </label>
                      <textarea
                        readOnly
                        rows={4}
                        value={selectedReceiveTicket.circumstance_description ?? ""}
                        className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700"
                      />
                    </div>
                    {selectedReceiveTicket.situation_images &&
                      selectedReceiveTicket.situation_images.length > 0 && (
                        <div>
                          <p className="mb-1 text-xs font-medium text-slate-700">
                            Hình ảnh thực tế hoàn cảnh:
                          </p>
                          <div className="flex flex-wrap gap-2">
                            {selectedReceiveTicket.situation_images.map((img, i) => (
                              <img
                                key={i}
                                src={img}
                                alt={`Ảnh hoàn cảnh ${i + 1}`}
                                className="h-20 w-20 rounded-lg border border-slate-200 object-cover"
                              />
                            ))}
                          </div>
                        </div>
                      )}
                    {selectedReceiveTicket.intro_video_url && (
                      <div>
                        <label className="mb-1 block text-xs font-medium text-slate-700">
                          Video giới thiệu
                        </label>
                        <input
                          readOnly
                          value={selectedReceiveTicket.intro_video_url}
                          className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-sky-700"
                        />
                      </div>
                    )}
                  </div>

                  {/* Thông tin món đồ yêu cầu nhận */}
                  <div className="space-y-3">
                    <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                      2. Thông tin món đồ đăng ký nhận
                    </h4>
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div>
                        <label className="mb-1 block text-xs font-medium text-slate-700">
                          Danh mục chính
                        </label>
                        <input
                          readOnly
                          value={selectedReceiveTicket.category_name}
                          className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-xs font-medium text-slate-700">
                          Nhóm chi tiết
                        </label>
                        <input
                          readOnly
                          value={selectedReceiveTicket.sub_category_name}
                          className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700"
                        />
                      </div>
                    </div>
                    <div className="grid gap-3 sm:grid-cols-3">
                      <div>
                        <label className="mb-1 block text-xs font-medium text-slate-700">
                          Món đồ cụ thể
                        </label>
                        <input
                          readOnly
                          value={selectedReceiveTicket.item_name}
                          className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm font-medium text-slate-800"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-xs font-medium text-slate-700">
                          Kích cỡ (Size)
                        </label>
                        <input
                          readOnly
                          value={selectedReceiveTicket.size || "Không áp dụng"}
                          className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-xs font-medium text-slate-700">
                          Số lượng
                        </label>
                        <input
                          readOnly
                          value={selectedReceiveTicket.quantity}
                          className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700"
                        />
                      </div>
                    </div>
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div>
                        <label className="mb-1 block text-xs font-medium text-slate-700">
                          Màu sắc
                        </label>
                        <input
                          readOnly
                          value={selectedReceiveTicket.color || "Không áp dụng"}
                          className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-xs font-medium text-slate-700">
                          Ghi chú của người nhận
                        </label>
                        <input
                          readOnly
                          value={selectedReceiveTicket.note || "Không có"}
                          className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700"
                        />
                      </div>
                    </div>
                  </div>

                  {/* Xét duyệt Admin: Chỉ cho phép chọn tình trạng khi phiếu đang ở trạng thái Chờ duyệt */}
                  {selectedReceiveTicket.status === "pending" ? (
                    <div className="space-y-3 border-t border-slate-100 pt-4">
                      {pendingActionMode === "needs_more_info" ||
                      pendingActionMode === "rejected" ? (
                        <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
                          <label className="block text-xs font-semibold text-slate-800">
                            {pendingActionMode === "needs_more_info"
                              ? "Lý do yêu cầu bổ sung *"
                              : "Lý do từ chối phiếu *"}
                          </label>
                          <input
                            autoFocus
                            value={actionReasonInput}
                            onChange={(e) => setActionReasonInput(e.target.value)}
                            placeholder={
                              pendingActionMode === "needs_more_info"
                                ? "Nhập thông tin/ảnh mà người nhận cần bổ sung..."
                                : "Nhập lý do từ chối phiếu nhận quyên góp..."
                            }
                            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
                          />
                          <div className="flex gap-2">
                            <button
                              type="button"
                              onClick={() =>
                                handleReceiveTicketDecision(
                                  selectedReceiveTicket.id,
                                  pendingActionMode
                                )
                              }
                              className={`flex-1 rounded-xl px-4 py-2 text-xs font-semibold text-white ${
                                pendingActionMode === "needs_more_info"
                                  ? "bg-orange-600 hover:bg-orange-700"
                                  : "bg-rose-600 hover:bg-rose-700"
                              }`}
                            >
                              {pendingActionMode === "needs_more_info"
                                ? "Xác nhận yêu cầu bổ sung"
                                : "Xác nhận từ chối phiếu"}
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setPendingActionMode(null);
                                setActionReasonInput("");
                              }}
                              className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100"
                            >
                              Hủy
                            </button>
                          </div>
                        </div>
                      ) : (
                        <div className="flex flex-wrap gap-3">
                          <button
                            type="button"
                            onClick={() =>
                              handleReceiveTicketDecision(selectedReceiveTicket.id, "approved")
                            }
                            className="flex-1 rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700"
                          >
                            Tiếp nhận phiếu
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setPendingActionMode("needs_more_info");
                              setActionReasonInput("");
                            }}
                            className="rounded-xl border border-orange-300 bg-orange-50 px-4 py-2.5 text-sm font-semibold text-orange-800 hover:bg-orange-100"
                          >
                            Yêu cầu bổ sung
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setPendingActionMode("rejected");
                              setActionReasonInput("");
                            }}
                            className="rounded-xl border border-rose-300 bg-rose-50 px-5 py-2.5 text-sm font-semibold text-rose-700 hover:bg-rose-100"
                          >
                            Từ chối phiếu
                          </button>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="space-y-2 border-t border-slate-100 pt-4">
                      <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-700">
                        <p className="font-semibold">
                          Phiếu đã được xử lý (không thể chọn lại tình trạng).
                        </p>
                        {selectedReceiveTicket.status === "needs_more_info" &&
                          selectedReceiveTicket.admin_note && (
                            <p className="mt-1 text-orange-800">
                              <strong>Lý do yêu cầu bổ sung:</strong>{" "}
                              {selectedReceiveTicket.admin_note}
                            </p>
                          )}
                        {selectedReceiveTicket.status === "rejected" &&
                          selectedReceiveTicket.reject_reason && (
                            <p className="mt-1 text-rose-700">
                              <strong>Lý do từ chối phiếu:</strong>{" "}
                              {selectedReceiveTicket.reject_reason}
                            </p>
                          )}
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center text-sm text-slate-500">
                  Bấm vào một phiếu nhận quyên góp ở cột bên trái để xem chi tiết.
                </div>
              )}
            </div>
          </div>
        </section>
      )}

      {/* MỤC 3: KHO */}
      {activeTab === "warehouse" && (
        <section className="space-y-6">
          <div className="rounded-2xl border border-indigo-200 bg-white p-6 shadow-xs">
            <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
              <QrCode className="h-5 w-5 text-indigo-600" />
              Đối chiếu ảnh mã QR Phiếu nhận quyên góp (Xuất kho &amp; Trao tay)
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              Tải lên hình ảnh mã QR của phiếu nhận quyên góp có trạng thái{" "}
              <strong>Đã tiếp nhận</strong>. Hệ thống tự động trừ số lượng món hàng khỏi kho và chuyển trạng thái sang{" "}
              <strong>Đã trao tay</strong>.
            </p>
            <label className="mt-4 flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-indigo-300 bg-indigo-50/50 px-4 py-5 text-center transition hover:bg-indigo-50">
              <QrCode className="h-7 w-7 text-indigo-600" />
              <span className="text-sm font-semibold text-indigo-800">
                Chọn một hoặc nhiều ảnh mã QR phiếu nhận đồ (.png / .jpg) để xuất kho
              </span>
              <input
                type="file"
                accept="image/*"
                multiple
                onChange={handleWarehouseQrHandover}
                className="hidden"
              />
            </label>
          </div>

          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900">
                <Warehouse className="h-5 w-5 text-indigo-600" />
                Kho hàng Sự kiện ({filteredWarehouse.length} lô hàng)
              </h2>
              <div className="flex flex-wrap gap-2">
                {[
                  { id: "all", label: `Tất cả (${warehouse.length})` },
                  {
                    id: "available",
                    label: `Sẵn sàng phân phát (${warehouse.filter((w) => w.status === "available").length})`,
                  },
                  {
                    id: "distributed",
                    label: `Đã trao tay (${warehouse.filter((w) => w.status === "distributed").length})`,
                  },
                ].map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() =>
                      setWarehouseFilter(f.id as "all" | "available" | "distributed")
                    }
                    className={`rounded-full border px-3 py-1.5 text-xs font-semibold transition ${
                      warehouseFilter === f.id
                        ? "border-indigo-600 bg-indigo-50 text-indigo-700"
                        : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>
          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-xs">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">ID</th>
                  <th className="px-4 py-3">Tên món đồ</th>
                  <th className="px-4 py-3">Danh mục</th>
                  <th className="px-4 py-3">Số lượng</th>
                  <th className="px-4 py-3">Size</th>
                  <th className="px-4 py-3">Màu sắc</th>
                  <th className="px-4 py-3">Chất liệu</th>
                  <th className="px-4 py-3">Tình trạng</th>
                  <th className="px-4 py-3">Trạng thái</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredWarehouse.map((w) => (
                  <tr key={w.id}>
                    <td className="px-4 py-3 font-mono text-xs text-slate-500">#{w.id}</td>
                    <td className="px-4 py-3 font-medium text-slate-900">{w.item_name}</td>
                    <td className="px-4 py-3 text-xs text-slate-600">{w.category_name}</td>
                    <td className="px-4 py-3 font-semibold text-slate-900">{w.quantity}</td>
                    <td className="px-4 py-3 text-xs text-slate-600">{w.size || "Không áp dụng"}</td>
                    <td className="px-4 py-3 text-xs text-slate-600">{w.color || "Không áp dụng"}</td>
                    <td className="px-4 py-3 text-xs text-slate-500">{w.material || "-"}</td>
                    <td className="px-4 py-3 text-xs text-slate-500">{w.condition_note || "-"}</td>
                    <td className="px-4 py-3">
                      <StatusBadge status={w.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </div>
        </section>
      )}
    </div>
  );
}
