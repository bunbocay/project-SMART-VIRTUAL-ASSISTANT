"use client";

import { useEffect, useMemo, useState } from "react";
import QRCode from "qrcode";
import {
  CheckCircle2,
  AlertCircle,
  ImagePlus,
  Video,
  Search,
  X,
  Warehouse,
  ClipboardList,
  Pencil,
  Clock,
  Activity,
  XCircle,
  QrCode,
  Download,
  HeartHandshake,
} from "lucide-react";
import { StatusBadge } from "@/components/StatusBadge";
import { RoleGuard } from "@/components/RoleGuard";
import { useAuth } from "@/components/AuthProvider";
import { HandoverRecord, ReceiveTicket, WarehouseItem } from "@/types/donation";
import { DONATION_CATALOG, normalizeVietnamese } from "@/lib/catalog";

type ReceiveTab = "create" | "edit" | "status" | "accepted" | "rejected" | "gratitude";

const CIRCUMSTANCE_OPTIONS = [
  { id: "serious_illness", label: "Bệnh hiểm nghèo" },
  { id: "natural_disaster", label: "Thiên tai, hỏa hoạn" },
  { id: "orphan_disabled", label: "Trẻ mồ côi, khuyết tật" },
  { id: "lonely_elderly", label: "Người già neo đơn" },
  { id: "poor_student", label: "Học sinh nghèo hiếu học" },
  { id: "poor_household", label: "Hộ nghèo, cận nghèo" },
  { id: "other", label: "Khác" },
];

interface ResolvedWarehouseItem extends WarehouseItem {
  subCategoryId: string;
  subCategoryName: string;
}

function resolveWarehouseCatalog(item: WarehouseItem): ResolvedWarehouseItem {
  const main = DONATION_CATALOG.find((c) => c.id === item.category_id) ?? DONATION_CATALOG[0];
  const sub =
    main.subCategories.find((s) => s.items.includes(item.item_name)) ??
    main.subCategories.find((s) => item.category_name.includes(s.name)) ??
    main.subCategories[0];
  return {
    ...item,
    subCategoryId: sub.id,
    subCategoryName: sub.name,
  };
}

function formatRemainingTime(deadlineIso: string | null, nowMs: number): {
  expired: boolean;
  text: string;
} {
  if (!deadlineIso) return { expired: false, text: "Không giới hạn" };
  const diffSec = Math.max(0, Math.floor((new Date(deadlineIso).getTime() - nowMs) / 1000));
  if (diffSec <= 0) return { expired: true, text: "00:00" };
  const mins = Math.floor(diffSec / 60);
  const secs = diffSec % 60;
  return {
    expired: false,
    text: `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`,
  };
}

export default function RecipientPage() {
  return (
    <RoleGuard allowedRole="recipient">
      <RecipientContent />
    </RoleGuard>
  );
}

function RecipientContent() {
  const { user } = useAuth();
  const [activeTab, setActiveTab] = useState<ReceiveTab>("create");
  const [warehouseItems, setWarehouseItems] = useState<ResolvedWarehouseItem[]>([]);
  const [receiveTickets, setReceiveTickets] = useState<ReceiveTicket[]>([]);
  const [handovers, setHandovers] = useState<HandoverRecord[]>([]);
  const [qrMap, setQrMap] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ type: "success" | "error"; text: string } | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  // Form tạo / sửa / bổ sung phiếu nhận quyên góp
  const [editingTicketId, setEditingTicketId] = useState<number | null>(null);
  const [supplementTicketId, setSupplementTicketId] = useState<number | null>(null);
  const [circumstanceGroups, setCircumstanceGroups] = useState<string[]>(["poor_household"]);
  const [description, setDescription] = useState("");
  const [situationImages, setSituationImages] = useState<string[]>([]);
  const [introVideoUrl, setIntroVideoUrl] = useState("");
  const [reqCategoryId, setReqCategoryId] = useState<number>(0);
  const [reqSubCategoryId, setReqSubCategoryId] = useState<string>("");
  const [reqItemSearch, setReqItemSearch] = useState<string>("");
  const [reqItemName, setReqItemName] = useState<string>("");
  const [showSuggestions, setShowSuggestions] = useState(false);
  const [reqSize, setReqSize] = useState<string>("");
  const [reqColor, setReqColor] = useState<string>("");
  const [reqQty, setReqQty] = useState<number>(1);
  const [receiveNote, setReceiveNote] = useState("");

  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  async function loadData() {
    const [wRes, rtRes, hRes] = await Promise.all([
      fetch("/api/warehouse/available"),
      fetch("/api/receive-tickets"),
      fetch("/api/handovers"),
    ]);
    const wData = await wRes.json();
    const rtData = await rtRes.json();
    const hData = await hRes.json();
    const loadedReceive: ReceiveTicket[] = rtData.receiveTickets ?? [];
    setReceiveTickets(loadedReceive);
    setHandovers(hData.handovers ?? []);

    const qrs: Record<string, string> = {};
    for (const rt of loadedReceive) {
      if (rt.status === "approved") {
        qrs[rt.receive_code] = await QRCode.toDataURL(
          JSON.stringify({ receiveTicket: rt.receive_code }),
          { width: 180, margin: 1 }
        );
      }
    }
    setQrMap(qrs);

    const resolved = ((wData.items ?? []) as WarehouseItem[]).map(resolveWarehouseCatalog);
    setWarehouseItems(resolved);

    if (resolved.length > 0 && reqCategoryId === 0) {
      const first = resolved[0];
      setReqCategoryId(first.category_id);
      setReqSubCategoryId(first.subCategoryId);
      setReqItemName(first.item_name);
      setReqItemSearch(first.item_name);
      setReqSize(first.size ?? "");
      setReqColor(first.color ?? "");
    }
  }

  useEffect(() => {
    loadData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const editableTickets = useMemo(
    () =>
      receiveTickets.filter(
        (t) =>
          t.status === "editable" &&
          (!t.edit_deadline || new Date(t.edit_deadline).getTime() > nowMs)
      ),
    [receiveTickets, nowMs]
  );

  const editingTicket = useMemo(() => {
    const found = receiveTickets.find((t) => t.id === editingTicketId) ?? null;
    if (!found) return null;
    if (
      found.status !== "editable" ||
      (found.edit_deadline && new Date(found.edit_deadline).getTime() <= nowMs)
    ) {
      return null;
    }
    return found;
  }, [receiveTickets, editingTicketId, nowMs]);

  const rejectedTickets = useMemo(
    () => receiveTickets.filter((t) => t.status === "rejected"),
    [receiveTickets]
  );

  const acceptedTickets = useMemo(
    () => receiveTickets.filter((t) => t.status === "approved"),
    [receiveTickets]
  );

  const statusTickets = useMemo(
    () =>
      receiveTickets.filter((t) => {
        const rem = formatRemainingTime(t.edit_deadline, nowMs);
        const effectiveStatus = t.status === "editable" && rem.expired ? "pending" : t.status;
        return effectiveStatus === "pending" || effectiveStatus === "needs_more_info";
      }),
    [receiveTickets, nowMs]
  );

  const availableMainCategories = useMemo(() => {
    const ids = new Set(warehouseItems.map((w) => w.category_id));
    return DONATION_CATALOG.filter((c) => ids.has(c.id));
  }, [warehouseItems]);

  const availableSubCategories = useMemo(() => {
    const subs = new Map<string, string>();
    for (const w of warehouseItems) {
      if (w.category_id === reqCategoryId) {
        subs.set(w.subCategoryId, w.subCategoryName);
      }
    }
    return Array.from(subs.entries()).map(([id, name]) => ({ id, name }));
  }, [warehouseItems, reqCategoryId]);

  const availableItemNames = useMemo(() => {
    const names = new Set<string>();
    for (const w of warehouseItems) {
      if (w.category_id === reqCategoryId && w.subCategoryId === reqSubCategoryId) {
        names.add(w.item_name);
      }
    }
    return Array.from(names);
  }, [warehouseItems, reqCategoryId, reqSubCategoryId]);

  const suggestedItemNames = useMemo(() => {
    const q = normalizeVietnamese(reqItemSearch);
    if (!q) return availableItemNames;
    return availableItemNames.filter((n) => normalizeVietnamese(n).includes(q));
  }, [availableItemNames, reqItemSearch]);

  const matchingStockForItem = useMemo(
    () =>
      warehouseItems.filter(
        (w) =>
          w.category_id === reqCategoryId &&
          w.subCategoryId === reqSubCategoryId &&
          w.item_name === reqItemName
      ),
    [warehouseItems, reqCategoryId, reqSubCategoryId, reqItemName]
  );

  const availableSizes = useMemo(() => {
    const sizes = new Set<string>();
    for (const w of matchingStockForItem) {
      if (w.size) sizes.add(w.size);
    }
    return Array.from(sizes);
  }, [matchingStockForItem]);

  const availableColors = useMemo(() => {
    const colors = new Set<string>();
    for (const w of matchingStockForItem) {
      if (availableSizes.length > 0 && reqSize && w.size !== reqSize) continue;
      if (w.color) colors.add(w.color);
    }
    return Array.from(colors);
  }, [matchingStockForItem, availableSizes, reqSize]);

  const maxAvailableQty = useMemo(() => {
    return matchingStockForItem
      .filter(
        (w) =>
          (availableSizes.length === 0 || !reqSize || w.size === reqSize) &&
          (availableColors.length === 0 || !reqColor || w.color === reqColor)
      )
      .reduce((sum, w) => sum + w.quantity, 0);
  }, [matchingStockForItem, availableSizes, reqSize, availableColors, reqColor]);

  function handleMainCatChange(newCatId: number) {
    setReqCategoryId(newCatId);
    const firstInCat = warehouseItems.find((w) => w.category_id === newCatId);
    if (firstInCat) {
      setReqSubCategoryId(firstInCat.subCategoryId);
      setReqItemName("");
      setReqItemSearch("");
      setReqSize("");
      setReqColor("");
    }
  }

  function handleSubCatChange(newSubId: string) {
    setReqSubCategoryId(newSubId);
    setReqItemName("");
    setReqItemSearch("");
    setReqSize("");
    setReqColor("");
  }

  function handlePickWarehouseItem(name: string) {
    setReqItemName(name);
    setReqItemSearch(name);
    setShowSuggestions(false);
    const matching = warehouseItems.filter(
      (w) => w.category_id === reqCategoryId && w.subCategoryId === reqSubCategoryId && w.item_name === name
    );
    const firstSize = matching.find((w) => w.size)?.size ?? "";
    setReqSize(firstSize);
    const firstColor =
      matching.find((w) => (!firstSize || w.size === firstSize) && w.color)?.color ?? "";
    setReqColor(firstColor);
    setReqQty(1);
  }

  function handleSizeChange(newSize: string) {
    setReqSize(newSize);
    const firstColor =
      matchingStockForItem.find((w) => w.size === newSize && w.color)?.color ?? "";
    setReqColor(firstColor);
  }

  function handleSituationImagesUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files ?? []);
    if (files.length === 0) return;
    const remainingSlots = 10 - situationImages.length;
    const toRead = files.slice(0, remainingSlots);
    for (const file of toRead) {
      if (file.size > 5 * 1024 * 1024) continue;
      const reader = new FileReader();
      reader.onload = () => {
        if (typeof reader.result === "string") {
          setSituationImages((prev) => [...prev, reader.result as string].slice(0, 10));
        }
      };
      reader.readAsDataURL(file);
    }
    e.target.value = "";
  }

  function toggleArrayItem(list: string[], value: string, setter: (v: string[]) => void) {
    setter(list.includes(value) ? list.filter((i) => i !== value) : [...list, value]);
  }

  function populateFormFromReceiveTicket(t: ReceiveTicket) {
    setCircumstanceGroups(t.circumstance_groups ?? ["poor_household"]);
    setDescription(t.circumstance_description ?? "");
    setSituationImages(t.situation_images ?? []);
    setIntroVideoUrl(t.intro_video_url ?? "");
    setReqCategoryId(t.category_id);
    setReqSubCategoryId(t.sub_category_id);
    setReqItemName(t.item_name);
    setReqItemSearch(t.item_name);
    setReqSize(t.size ?? "");
    setReqColor(t.color ?? "");
    setReqQty(t.quantity);
    setReceiveNote(t.note ?? "");
    setMessage(null);
  }

  function startEditReceiveTicket(t: ReceiveTicket) {
    setSupplementTicketId(null);
    setEditingTicketId(t.id);
    populateFormFromReceiveTicket(t);
    setActiveTab("edit");
  }

  function startSupplementReceiveTicket(t: ReceiveTicket) {
    setEditingTicketId(null);
    setSupplementTicketId(t.id);
    populateFormFromReceiveTicket(t);
  }

  async function submitReceiveTicketForm(mode: "create" | "edit" | "supplement") {
    setMessage(null);
    if (!reqItemName) {
      setMessage({ type: "error", text: "Vui lòng chọn món đồ cần nhận từ danh sách kho." });
      return;
    }
    if (description.trim().length < 200) {
      setMessage({ type: "error", text: "Mô tả hoàn cảnh phải có tối thiểu 200 ký tự." });
      return;
    }

    const mainCat = availableMainCategories.find((c) => c.id === reqCategoryId);
    const subCat = availableSubCategories.find((s) => s.id === reqSubCategoryId);

    setSubmitting(true);
    try {
      const isPatch = mode === "edit" || mode === "supplement";
      const res = await fetch("/api/receive-tickets", {
        method: isPatch ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...(mode === "edit" ? { id: editingTicketId, action: "edit_by_recipient" } : {}),
          ...(mode === "supplement"
            ? { id: supplementTicketId, action: "supplement_by_recipient" }
            : {}),
          category_id: reqCategoryId,
          category_name: mainCat?.name ?? "",
          sub_category_id: reqSubCategoryId,
          sub_category_name: subCat?.name ?? "",
          item_name: reqItemName,
          size: availableSizes.length > 0 ? reqSize : null,
          color: availableColors.length > 0 ? reqColor : null,
          quantity: reqQty,
          note: receiveNote,
          circumstance_groups: circumstanceGroups,
          circumstance_description: description,
          situation_images: situationImages,
          intro_video_url: introVideoUrl || null,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Không thể xử lý phiếu nhận quyên góp");

      setMessage({
        type: "success",
        text:
          mode === "edit"
            ? `Đã cập nhật phiếu ${data.receiveTicket.receive_code}.`
            : mode === "supplement"
            ? `Đã gửi bổ sung thông tin cho phiếu ${data.receiveTicket.receive_code}. Phiếu đã quay lại trạng thái Chờ duyệt.`
            : `Đã tạo phiếu nhận quyên góp ${data.receiveTicket.receive_code} (cho phép sửa trong 1 phút).`,
      });
      if (mode === "edit") {
        setEditingTicketId(null);
      } else if (mode === "supplement") {
        setSupplementTicketId(null);
      } else {
        setReceiveNote("");
        setDescription("");
        setSituationImages([]);
        setIntroVideoUrl("");
      }
      await loadData();
    } catch (err) {
      setMessage({ type: "error", text: (err as Error).message });
    } finally {
      setSubmitting(false);
    }
  }

  function renderReceiveFormFields() {
    return (
      <>
        {/* Phần 1: Hoàn cảnh, Ảnh & Video */}
        <div className="space-y-3">
          <h3 className="border-b border-slate-100 pb-2 text-sm font-bold text-slate-900">
            1. Hoàn cảnh, Ảnh &amp; Video
          </h3>
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-700">Nhóm hoàn cảnh</label>
            <div className="flex flex-wrap gap-2">
              {CIRCUMSTANCE_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => toggleArrayItem(circumstanceGroups, opt.id, setCircumstanceGroups)}
                  className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                    circumstanceGroups.includes(opt.id)
                      ? "border-emerald-600 bg-emerald-50 text-emerald-700"
                      : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div>
            <div className="mb-1 flex items-center justify-between">
              <label className="text-xs font-medium text-slate-700">
                Mô tả hoàn cảnh (tối thiểu 200 ký tự) *
              </label>
              <span
                className={`text-xs font-medium ${
                  description.trim().length >= 200 ? "text-emerald-600" : "text-amber-600"
                }`}
              >
                {description.trim().length} / 200 ký tự
              </span>
            </div>
            <textarea
              required
              rows={4}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Trình bày trung thực và cụ thể về hoàn cảnh hiện tại, số người cần hỗ trợ..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">
              Hình ảnh thực tế hoàn cảnh (tối đa 10 ảnh, mỗi ảnh &le; 5MB)
            </label>
            <label className="flex cursor-pointer items-center justify-center gap-2 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-3 text-xs font-medium text-slate-600 transition hover:border-indigo-400 hover:bg-indigo-50/50">
              <ImagePlus className="h-4 w-4 text-indigo-600" />
              <span>Tải lên ảnh hoàn cảnh ({situationImages.length}/10)</span>
              <input
                type="file"
                accept="image/*"
                multiple
                onChange={handleSituationImagesUpload}
                className="hidden"
              />
            </label>
            {situationImages.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-2">
                {situationImages.map((src, idx) => (
                  <div key={idx} className="relative">
                    <img
                      src={src}
                      alt={`Hoàn cảnh ${idx + 1}`}
                      className="h-16 w-16 rounded-lg border border-slate-200 object-cover"
                    />
                    <button
                      type="button"
                      onClick={() =>
                        setSituationImages((prev) => prev.filter((_, i) => i !== idx))
                      }
                      className="absolute -right-1.5 -top-1.5 rounded-full bg-rose-600 p-0.5 text-white shadow"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">
              Video giới thiệu (Liên kết YouTube/Drive, tối đa 3 phút)
            </label>
            <div className="relative">
              <Video className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                value={introVideoUrl}
                onChange={(e) => setIntroVideoUrl(e.target.value)}
                placeholder="https://..."
                className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>
        </div>

        {/* Phần 2: Chọn món đồ từ kho */}
        <div className="space-y-4">
          <h3 className="border-b border-slate-100 pb-2 text-sm font-bold text-slate-900">
            2. Chọn món đồ cần nhận từ Kho
          </h3>

          {warehouseItems.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-6 text-center text-sm text-slate-500">
              Hiện tại kho chưa có món đồ sẵn sàng phân phát.
            </div>
          ) : (
            <>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  1. Danh mục món đồ chính *
                </label>
                <select
                  value={reqCategoryId}
                  onChange={(e) => handleMainCatChange(Number(e.target.value))}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
                >
                  {availableMainCategories.map((c) => (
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
                  value={reqSubCategoryId}
                  onChange={(e) => handleSubCatChange(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
                >
                  {availableSubCategories.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="relative">
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  3. Chọn món đồ cụ thể *
                </label>
                {reqItemName ? (
                  <div className="flex items-center justify-between rounded-lg border border-indigo-500 bg-indigo-50 px-3 py-2 text-sm font-medium text-indigo-900">
                    <span>{reqItemName}</span>
                    <button
                      type="button"
                      onClick={() => {
                        setReqItemName("");
                        setReqItemSearch("");
                        setShowSuggestions(true);
                      }}
                      className="rounded p-0.5 text-indigo-700 hover:bg-indigo-100"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>
                ) : (
                  <>
                    <div className="relative">
                      <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                      <input
                        value={reqItemSearch}
                        onFocus={() => setShowSuggestions(true)}
                        onBlur={() => setTimeout(() => setShowSuggestions(false), 150)}
                        onChange={(e) => {
                          setReqItemSearch(e.target.value);
                          setShowSuggestions(true);
                        }}
                        placeholder="Gõ để tìm món đang có trong kho..."
                        className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-indigo-500 focus:outline-none"
                      />
                    </div>
                    {showSuggestions && (
                      <div className="absolute z-20 mt-1 max-h-44 w-full overflow-y-auto rounded-xl border border-slate-200 bg-white py-1 shadow-lg">
                        {suggestedItemNames.map((name) => (
                          <button
                            key={name}
                            type="button"
                            onMouseDown={() => handlePickWarehouseItem(name)}
                            className="block w-full px-3.5 py-2 text-left text-sm text-slate-700 hover:bg-indigo-50"
                          >
                            {name}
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
                    Kích cỡ (Size) {availableSizes.length > 0 ? "*" : ""}
                  </label>
                  {availableSizes.length > 0 ? (
                    <select
                      value={reqSize}
                      onChange={(e) => handleSizeChange(e.target.value)}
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
                    Số lượng *
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={Math.max(1, maxAvailableQty)}
                    required
                    value={reqQty}
                    onChange={(e) => setReqQty(Math.max(1, Number(e.target.value)))}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  Màu sắc {availableColors.length > 0 ? "*" : ""}
                </label>
                {availableColors.length > 0 ? (
                  <select
                    value={reqColor}
                    onChange={(e) => setReqColor(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  >
                    {availableColors.map((c) => (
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
                  Ghi chú thêm (nếu có)
                </label>
                <input
                  value={receiveNote}
                  onChange={(e) => setReceiveNote(e.target.value)}
                  placeholder="VD: Nhận cho bé 8 tuổi đi học..."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
            </>
          )}
        </div>
      </>
    );
  }

  return (
    <div className="space-y-8">
      <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-center">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Phiếu Nhận Quyên Góp (Recipient)</h1>
          <p className="text-sm text-slate-500">
            Tài khoản: <strong>{user?.display_name}</strong> (@{user?.username}) &bull; Tạo phiếu, chỉnh sửa và theo dõi tình trạng nhận đồ.
          </p>
        </div>

        <div className="grid grid-cols-3 gap-1.5 rounded-xl border border-slate-200 bg-white p-1.5">
          {/* Hàng 1: Tạo phiếu nhận quyên góp - Chỉnh sửa phiếu - Tình trạng phiếu */}
          <button
            type="button"
            onClick={() => {
              setActiveTab("create");
              setEditingTicketId(null);
              setSupplementTicketId(null);
            }}
            className={`flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "create"
                ? "bg-indigo-600 text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <ClipboardList className="h-4 w-4 shrink-0" />
            Tạo phiếu nhận quyên góp
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("edit")}
            className={`flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "edit"
                ? "bg-sky-600 text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <Pencil className="h-4 w-4 shrink-0" />
            Chỉnh sửa phiếu ({editableTickets.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("status")}
            className={`flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "status"
                ? "bg-emerald-600 text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <Activity className="h-4 w-4 shrink-0" />
            Tình trạng phiếu ({statusTickets.length})
          </button>

          {/* Hàng 2: Từ chối phiếu - Tiếp nhận phiếu - Tấm lòng vàng */}
          <button
            type="button"
            onClick={() => setActiveTab("rejected")}
            className={`flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "rejected"
                ? "bg-rose-600 text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <XCircle className="h-4 w-4 shrink-0" />
            Từ chối phiếu ({rejectedTickets.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("accepted")}
            className={`flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "accepted"
                ? "bg-teal-600 text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <QrCode className="h-4 w-4 shrink-0" />
            Tiếp nhận phiếu ({acceptedTickets.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("gratitude")}
            className={`flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "gratitude"
                ? "bg-amber-500 text-white"
                : "text-slate-600 hover:bg-slate-100"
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

      {/* TAB 1: TẠO PHIẾU NHẬN QUYÊN GÓP (TRÁI: FORM, PHẢI: KHO ĐỒ) */}
      {activeTab === "create" && (
        <div className="grid gap-8 lg:grid-cols-5">
          <div className="space-y-6 lg:col-span-3">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                submitReceiveTicketForm("create");
              }}
              className="space-y-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
            >
              <div>
                <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900">
                  <ClipboardList className="h-5 w-5 text-indigo-600" />
                  Tạo Phiếu nhận quyên góp
                </h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  Điền thông tin hoàn cảnh, ảnh/video minh chứng và chọn món đồ cần nhận từ kho bên phải.
                </p>
              </div>
              {renderReceiveFormFields()}
              {warehouseItems.length > 0 && (
                <button
                  type="submit"
                  disabled={submitting}
                  className="w-full rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-700 disabled:opacity-50"
                >
                  {submitting ? "Đang tạo phiếu..." : "Tạo phiếu nhận quyên góp"}
                </button>
              )}
            </form>
          </div>

          <div className="space-y-4 lg:col-span-2">
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900">
              <Warehouse className="h-5 w-5 text-emerald-600" />
              Kho đồ hiện có ({warehouseItems.length})
            </h2>
            <p className="text-xs text-slate-500">
              Danh sách các món đồ đang sẵn sàng trong kho. Bấm <strong>Chọn nhận món này</strong> để điền nhanh sang phiếu bên trái.
            </p>
            {warehouseItems.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
                Kho hiện tại chưa có món đồ nào sẵn sàng.
              </div>
            ) : (
              <div className="space-y-3">
                {warehouseItems.map((w) => (
                  <div
                    key={w.id}
                    className="space-y-2 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <p className="font-semibold text-slate-900">{w.item_name}</p>
                        <p className="text-xs text-slate-500">{w.category_name}</p>
                      </div>
                      <StatusBadge status={w.status} />
                    </div>
                    <div className="flex flex-wrap gap-2 text-xs text-slate-600">
                      {w.size && (
                        <span className="rounded-md bg-slate-100 px-2 py-0.5">
                          Size: <strong>{w.size}</strong>
                        </span>
                      )}
                      {w.color && (
                        <span className="rounded-md bg-slate-100 px-2 py-0.5">
                          Màu: <strong>{w.color}</strong>
                        </span>
                      )}
                    </div>
                    {w.condition_note && (
                      <p className="text-xs text-slate-500">Tình trạng: {w.condition_note}</p>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        setReqCategoryId(w.category_id);
                        setReqSubCategoryId(w.subCategoryId);
                        setReqItemName(w.item_name);
                        setReqItemSearch(w.item_name);
                        setReqSize(w.size ?? "");
                        setReqColor(w.color ?? "");
                        setReqQty(1);
                      }}
                      className="w-full rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-100"
                    >
                      Chọn nhận món này
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: CHỈNH SỬA PHIẾU (CHỈ KHI CÒN THỜI GIAN SỬA) */}
      {activeTab === "edit" && (
        <div className="grid gap-8 lg:grid-cols-5">
          <div className="space-y-4 lg:col-span-2">
            <h2 className="text-lg font-bold text-slate-900">
              Chọn phiếu Đang cho phép sửa ({editableTickets.length})
            </h2>
            {editableTickets.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-500">
                Hiện bạn không có phiếu nào đang trong thời gian cho phép sửa.
              </div>
            ) : (
              <div className="space-y-3">
                {editableTickets.map((t) => {
                  const rem = formatRemainingTime(t.edit_deadline, nowMs);
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => startEditReceiveTicket(t)}
                      className={`w-full rounded-2xl border p-4 text-left transition ${
                        editingTicketId === t.id
                          ? "border-sky-600 bg-sky-50/70 ring-2 ring-sky-500/20"
                          : "border-slate-200 bg-white hover:border-sky-300"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-sm font-bold text-sky-700">
                          {t.receive_code}
                        </span>
                        <StatusBadge status={t.status} />
                      </div>
                      <p className="mt-1 text-sm font-medium text-slate-800">
                        {t.item_name} &times; {t.quantity}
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
                  submitReceiveTicketForm("edit");
                }}
                className="space-y-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">
                      Chỉnh sửa phiếu {editingTicket.receive_code}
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
                {renderReceiveFormFields()}
                <button
                  type="submit"
                  disabled={submitting}
                  className="w-full rounded-xl bg-sky-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-sky-700 disabled:opacity-50"
                >
                  {submitting ? "Đang lưu thay đổi..." : "Lưu chỉnh sửa phiếu"}
                </button>
              </form>
            ) : (
              <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center text-sm text-slate-500">
                Chọn một phiếu ở cột bên trái để chỉnh sửa thông tin.
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: TÌNH TRẠNG PHIẾU (KHÔNG HIỂN THỊ PHIẾU ĐANG CHỈNH SỬA, HỖ TRỢ BỔ SUNG THÔNG TIN) */}
      {activeTab === "status" && (
        <div className="space-y-6">
          <div>
            <h2 className="text-lg font-bold text-slate-900">
              Tình trạng Phiếu nhận quyên góp ({statusTickets.length})
            </h2>
            <p className="text-xs text-slate-500">
              Theo dõi trạng thái phiếu của bạn sau khi qua tay Admin. Bấm vào phiếu có trạng thái{" "}
              <strong>Yêu cầu bổ sung</strong> để bổ sung thông tin.
            </p>
          </div>

          {supplementTicketId ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                submitReceiveTicketForm("supplement");
              }}
              className="mx-auto max-w-3xl space-y-6 rounded-2xl border border-orange-200 bg-white p-6 shadow-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-orange-100 pb-3">
                <div>
                  <h3 className="text-lg font-bold text-slate-900">
                    Bổ sung thông tin phiếu{" "}
                    {statusTickets.find((t) => t.id === supplementTicketId)?.receive_code}
                  </h3>
                  <p className="text-xs text-orange-700">
                    Thông tin cũ đã được điền sẵn. Hãy cập nhật/bổ sung thêm và gửi lại cho Admin.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setSupplementTicketId(null)}
                  className="text-xs font-medium text-slate-500 hover:text-slate-800"
                >
                  Quay lại danh sách
                </button>
              </div>
              {renderReceiveFormFields()}
              <button
                type="submit"
                disabled={submitting}
                className="w-full rounded-xl bg-orange-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-orange-700 disabled:opacity-50"
              >
                {submitting ? "Đang gửi bổ sung..." : "Gửi lại phiếu bổ sung"}
              </button>
            </form>
          ) : statusTickets.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
              Chưa có phiếu nào hoàn tất thời gian chỉnh sửa để theo dõi tình trạng.
            </div>
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              {statusTickets.map((rt) => {
                const rem = formatRemainingTime(rt.edit_deadline, nowMs);
                const effectiveStatus =
                  rt.status === "editable" && rem.expired ? "pending" : rt.status;
                const isNeedsSupplement = effectiveStatus === "needs_more_info";
                const adminStatusText =
                  effectiveStatus === "approved"
                    ? "Admin đã tiếp nhận phiếu của bạn và sẵn sàng phân phối."
                    : effectiveStatus === "needs_more_info"
                    ? "Admin yêu cầu bổ sung thêm thông tin hoặc hình ảnh minh chứng."
                    : effectiveStatus === "distributed"
                    ? "Món đồ đã được trao tặng thành công tới bạn."
                    : effectiveStatus === "rejected"
                    ? `Phiếu bị từ chối: ${rt.reject_reason || "Chưa đạt yêu cầu."}`
                    : "Đang chờ Admin xem xét và tiếp nhận phiếu.";

                return (
                  <div
                    key={rt.id}
                    onClick={() => {
                      if (isNeedsSupplement) startSupplementReceiveTicket(rt);
                    }}
                    className={`space-y-2.5 rounded-2xl border bg-white p-5 shadow-xs transition ${
                      isNeedsSupplement
                        ? "cursor-pointer border-orange-300 hover:border-orange-500 hover:bg-orange-50/30"
                        : "border-slate-200"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-sm font-bold text-indigo-700">
                        {rt.receive_code}
                      </span>
                      <StatusBadge status={effectiveStatus} />
                    </div>
                    <p className="text-sm font-semibold text-slate-900">
                      {rt.item_name} &times; {rt.quantity}
                    </p>
                    <p className="text-xs text-slate-500">
                      {rt.category_name} › {rt.sub_category_name}
                      {rt.size ? ` • Size: ${rt.size}` : ""}
                      {rt.color ? ` • Màu: ${rt.color}` : ""}
                    </p>
                    <div
                      className={`rounded-xl border px-3 py-2 text-xs font-medium ${
                        effectiveStatus === "approved" || effectiveStatus === "distributed"
                          ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                          : effectiveStatus === "needs_more_info"
                          ? "border-orange-200 bg-orange-50 text-orange-800"
                          : effectiveStatus === "rejected"
                          ? "border-rose-200 bg-rose-50 text-rose-800"
                          : "border-amber-200 bg-amber-50 text-amber-800"
                      }`}
                    >
                      <p>{adminStatusText}</p>
                      {rt.admin_note && (
                        <p className="mt-1 text-[11px] text-orange-900">
                          <strong>Lý do yêu cầu bổ sung:</strong> {rt.admin_note}
                        </p>
                      )}
                    </div>
                    {isNeedsSupplement && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          startSupplementReceiveTicket(rt);
                        }}
                        className="w-full rounded-xl bg-orange-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-orange-700"
                      >
                        Bổ sung thông tin phiếu
                      </button>
                    )}
                    {rt.circumstance_description && (
                      <p className="line-clamp-2 text-xs text-slate-600">
                        {rt.circumstance_description}
                      </p>
                    )}
                    {rt.situation_images && rt.situation_images.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {rt.situation_images.map((img, idx) => (
                          <img
                            key={idx}
                            src={img}
                            alt={`Ảnh ${idx + 1}`}
                            className="h-12 w-12 rounded-lg border border-slate-200 object-cover"
                          />
                        ))}
                      </div>
                    )}
                    {rt.intro_video_url && (
                      <p className="truncate text-xs text-sky-700">Video: {rt.intro_video_url}</p>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* TAB 4: TỪ CHỐI PHIẾU */}
      {activeTab === "rejected" && (
        <div className="space-y-4">
          <h2 className="text-lg font-bold text-slate-900">
            Phiếu nhận quyên góp bị từ chối ({rejectedTickets.length})
          </h2>
          {rejectedTickets.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
              Bạn chưa có phiếu nhận quyên góp nào bị từ chối.
            </div>
          ) : (
            <div className="space-y-4">
              {rejectedTickets.map((rt) => (
                <div
                  key={rt.id}
                  className="space-y-3 rounded-2xl border border-rose-200 bg-white p-5 shadow-xs"
                >
                  <div className="flex items-center justify-between gap-2 border-b border-rose-100 pb-3">
                    <span className="font-mono text-sm font-bold text-rose-700">
                      {rt.receive_code}
                    </span>
                    <StatusBadge status={rt.status} />
                  </div>
                  <p className="text-sm font-semibold text-slate-900">
                    {rt.item_name} &times; {rt.quantity}
                  </p>
                  <p className="text-xs text-slate-500">
                    {rt.category_name} › {rt.sub_category_name}
                    {rt.size ? ` • Size: ${rt.size}` : ""}
                    {rt.color ? ` • Màu: ${rt.color}` : ""}
                  </p>
                  <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
                    <strong>Lý do từ chối phiếu:</strong>{" "}
                    {rt.reject_reason || "Hồ sơ hoặc số lượng yêu cầu chưa phù hợp."}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB: TIẾP NHẬN PHIẾU (CHỈ HIỆN PHIẾU ĐÃ TIẾP NHẬN KÈM MÃ QR) */}
      {activeTab === "accepted" && (
        <div className="space-y-4">
          <div>
            <h2 className="text-lg font-bold text-slate-900">
              Tiếp nhận phiếu — Mã QR nhận đồ ({acceptedTickets.length})
            </h2>
            <p className="text-xs text-slate-500">
              Chỉ hiển thị các phiếu đã được Admin bấm <strong>Tiếp nhận phiếu</strong>. Hãy tải mã QR để đối chiếu tại kho khi nhận đồ.
            </p>
          </div>
          {acceptedTickets.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
              Chưa có phiếu nào ở trạng thái Đã tiếp nhận.
            </div>
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              {acceptedTickets.map((rt) => (
                <div
                  key={rt.id}
                  className="flex flex-col justify-between gap-4 rounded-2xl border border-emerald-200 bg-white p-5 shadow-xs sm:flex-row"
                >
                  <div className="space-y-2">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-sm font-bold text-emerald-700">
                        {rt.receive_code}
                      </span>
                      <StatusBadge status={rt.status} />
                    </div>
                    <p className="text-sm font-semibold text-slate-900">
                      {rt.item_name} &times; {rt.quantity}
                    </p>
                    <p className="text-xs text-slate-500">
                      {rt.category_name} › {rt.sub_category_name}
                      {rt.size ? ` • Size: ${rt.size}` : ""}
                      {rt.color ? ` • Màu: ${rt.color}` : ""}
                    </p>
                    {rt.note && <p className="text-xs text-slate-600">Ghi chú: {rt.note}</p>}
                  </div>

                  {qrMap[rt.receive_code] && (
                    <div className="flex shrink-0 flex-col items-center justify-center rounded-xl border border-slate-200 bg-slate-50 p-3">
                      <img
                        src={qrMap[rt.receive_code]}
                        alt={rt.receive_code}
                        className="h-24 w-24"
                      />
                      <span className="mt-1 flex items-center gap-1 text-[11px] font-medium text-slate-500">
                        <QrCode className="h-3 w-3" /> QR nhận đồ
                      </span>
                      <a
                        href={qrMap[rt.receive_code]}
                        download={`${rt.receive_code}-QR.png`}
                        className="mt-2 inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-50"
                      >
                        <Download className="h-3 w-3" />
                        Tải QR (.png)
                      </a>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB: TẤM LÒNG VÀNG (XEM MÓN ĐỒ ĐÃ NHẬN TỪ NGƯỜI QUYÊN GÓP NÀO) */}
      {activeTab === "gratitude" && (
        <div className="space-y-4">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900">
              <HeartHandshake className="h-5 w-5 text-amber-500" />
              Tấm lòng vàng ({handovers.length})
            </h2>
            <p className="text-xs text-slate-500">
              Danh sách các món đồ đã trao tay thành công cho bạn và thông tin nhà hảo tâm đã quyên góp.
            </p>
          </div>
          {handovers.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
              Bạn chưa có món đồ nào được trao tay.
            </div>
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              {handovers.map((h) => (
                <div
                  key={h.id}
                  className="space-y-2.5 rounded-2xl border border-amber-200 bg-white p-5 shadow-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-sm font-bold text-indigo-700">
                      {h.receive_code}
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
                  <div className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
                    <p>
                      <strong>Nhận từ người quyên góp:</strong> {h.donor_display_name} (@
                      {h.donor_username})
                    </p>
                    {h.donation_ticket_code && (
                      <p className="mt-0.5 text-[11px] text-amber-800">
                        Mã phiếu quyên góp: {h.donation_ticket_code}
                      </p>
                    )}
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
