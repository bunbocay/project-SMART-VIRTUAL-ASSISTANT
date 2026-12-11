/**
 * Biểu đồ phân tích dữ liệu thật bằng SVG/CSS nội bộ (Đợt 2 — Mục 6).
 * - Tuyệt đối không dùng CDN ngoài, không dùng innerHTML/outerHTML/insertAdjacentHTML.
 * - Không cộng trộn các đơn vị khác loại; không giả số 0 khi dữ liệu thiếu hoặc API lỗi.
 * - Bảo toàn bất biến tổng 5 trạng thái kho = approved qua shared/lot-buckets.js.
 * - Chuẩn hóa biên ngày Asia/Ho_Chi_Minh (+07:00) sang UTC nửa mở [from, to), tối đa 366 ngày, không vượt hiện tại.
 */
import { clear, createAlert, createEmptyState, el, formatNumberVN } from "./dom.js";
import { tItem, tUnit } from "./i18n-vi.js";
import { lotBuckets } from "./lot-buckets.js";
import { formatOwnerIntakeCount, formatRatioVi } from "./phase2-rules.js";

const VN_OFFSET_MS = 7 * 60 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;
const MAX_REPORT_DAYS = 366;

/**
 * Lấy chuỗi ngày YYYY-MM-DD hiện tại theo múi giờ Asia/Ho_Chi_Minh (+07:00).
 */
export function formatDateYmdVN(date = new Date()) {
  const shifted = new Date(date.getTime() + VN_OFFSET_MS);
  return shifted.toISOString().slice(0, 10);
}

/**
 * Chuyển khoảng ngày lịch Việt Nam [fromYmd, toYmd] (bao gồm trọn ngày toYmd tới 23:59:59 giờ VN)
 * sang cửa sổ UTC nửa mở [from_utc, to_utc):
 * - from_utc = fromYmd 00:00:00+07:00 (tức ngày hôm trước 17:00:00Z)
 * - to_utc   = (toYmd + 1 ngày) 00:00:00+07:00, chặn trần không vượt thời điểm hiện tại (now)
 * - Giới hạn tối đa 366 ngày, dùng chung đồng nhất giữa biểu đồ, bảng và xuất CSV/JSON.
 */
function parseStrictGregorianYmd(raw) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(raw || "").trim());
  if (!m) return null;
  const y = Number(m[1]);
  const mo = Number(m[2]);
  const d = Number(m[3]);
  if (!Number.isInteger(y) || !Number.isInteger(mo) || !Number.isInteger(d)) return null;
  if (y < 1970 || y > 9999 || mo < 1 || mo > 12 || d < 1 || d > 31) return null;
  const check = new Date(Date.UTC(y, mo - 1, d));
  if (check.getUTCFullYear() !== y || check.getUTCMonth() !== mo - 1 || check.getUTCDate() !== d) {
    return null;
  }
  return { y, mo, d };
}

export function buildVietnamDateRangeUtc(fromYmd, toYmd, now = new Date()) {
  const pFrom = parseStrictGregorianYmd(fromYmd);
  const pTo = parseStrictGregorianYmd(toYmd);
  if (!pFrom || !pTo) {
    throw new Error("Ngày bắt đầu hoặc ngày kết thúc không tồn tại trên lịch. Vui lòng kiểm tra lại.");
  }

  const fromStartUtcMs = Date.UTC(pFrom.y, pFrom.mo - 1, pFrom.d) - VN_OFFSET_MS;
  const toNextDayUtcMs = Date.UTC(pTo.y, pTo.mo - 1, pTo.d + 1) - VN_OFFSET_MS;

  if (!Number.isFinite(fromStartUtcMs) || !Number.isFinite(toNextDayUtcMs)) {
    throw new Error("Định dạng ngày không hợp lệ.");
  }

  const nowMs = now instanceof Date ? now.getTime() : Date.now();
  const todayVN = new Date(nowMs + VN_OFFSET_MS).toISOString().slice(0, 10);
  const selectedEnd = `${pTo.y}-${String(pTo.mo).padStart(2, "0")}-${String(pTo.d).padStart(2, "0")}`;
  if (selectedEnd > todayVN) throw new Error("Ngày kết thúc không được sau hôm nay (giờ Việt Nam).");
  const clampedToMs = Math.min(toNextDayUtcMs, nowMs);

  if (fromStartUtcMs >= clampedToMs) {
    throw new Error("Thời điểm bắt đầu (theo giờ Việt Nam) phải nhỏ hơn thời điểm kết thúc và không vượt hiện tại.");
  }

  const spanDays = (clampedToMs - fromStartUtcMs) / DAY_MS;
  if (spanDays > MAX_REPORT_DAYS) {
    throw new Error("Khoảng lọc báo cáo tối đa là 366 ngày.");
  }

  const toIsoZ = (ms) => new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");
  return {
    from_utc: toIsoZ(fromStartUtcMs),
    to_utc: toIsoZ(clampedToMs),
    clamped: clampedToMs < toNextDayUtcMs,
    timezone: "Asia/Ho_Chi_Minh",
  };
}

function pctWidth(part, total) {
  if (!total || total <= 0 || !part || part <= 0) return "0%";
  return `${Math.max(0, Math.min(100, (part / total) * 100)).toFixed(2)}%`;
}

function makeLegend(entries) {
  return el(
    "div",
    { className: "chart-legend" },
    entries.map(([cls, label]) =>
      el(
        "span",
        { className: "chart-legend-item" },
        el("span", { className: `chart-swatch ${cls}`, "aria-hidden": "true" }),
        label,
      ),
    ),
  );
}

/* ==================== 1. KHO ADMIN: BIỂU ĐỒ CỘT CHỒNG 5 TRẠNG THÁI (DÙNG lotBuckets + UNIT CATALOG) ==================== */
export const UNKNOWN_UNIT_SENTINEL = "__UNKNOWN__";

function lookupMappedUnit(lot, unitByItemId) {
  if (lot && typeof lot.unit === "string" && lot.unit.trim()) return lot.unit.trim();
  const id = lot?.item_type_id;
  if (!id || !unitByItemId) return null;
  const val = unitByItemId instanceof Map ? unitByItemId.get(id) : unitByItemId[id];
  return typeof val === "string" && val.trim() ? val.trim() : null;
}

export function enrichLotsWithCatalogUnits(lots = [], unitByItemId = null) {
  const missingUnitItemIds = new Set();
  const enriched = (Array.isArray(lots) ? lots : []).map((lot) => {
    const resolvedUnit = lookupMappedUnit(lot, unitByItemId);
    if (!resolvedUnit && lot?.item_type_id) {
      missingUnitItemIds.add(lot.item_type_id);
    }
    return {
      ...lot,
      unit: resolvedUnit || UNKNOWN_UNIT_SENTINEL,
      unit_resolved: Boolean(resolvedUnit),
    };
  });
  return { enriched, missingUnitItemIds: [...missingUnitItemIds] };
}

export function aggregateInventoryBuckets(lots = [], { unitByItemId = null } = {}) {
  const groups = new Map();
  const inconsistentLots = [];
  const missingUnitItemIds = new Set();

  for (const lot of Array.isArray(lots) ? lots : []) {
    const b = lotBuckets(lot);
    if (!b.consistent) {
      inconsistentLots.push({ lot_id: lot.id, item_type_id: lot.item_type_id, blocked: b.blocked });
    }
    const rawUnit = lookupMappedUnit(lot, unitByItemId);
    const unit = rawUnit || UNKNOWN_UNIT_SENTINEL;
    if (!rawUnit && lot?.item_type_id) {
      missingUnitItemIds.add(lot.item_type_id);
    }
    const key = `${lot.item_type_id}__${unit}`;
    if (!groups.has(key)) {
      groups.set(key, {
        item_type_id: lot.item_type_id,
        unit,
        lot_count: 0,
        approved: 0,
        available: 0,
        blocked_free: 0,
        reserved: 0,
        received: 0,
        withdrawn: 0,
        consistent: true,
      });
    }
    const g = groups.get(key);
    g.lot_count += 1;
    g.approved += b.approved;
    g.available += b.available;
    g.blocked_free += b.blocked;
    g.reserved += b.reserved;
    g.received += b.delivered;
    g.withdrawn += b.withdrawn;
    if (!b.consistent) g.consistent = false;
  }

  return {
    groups: [...groups.values()].sort((a, b) => b.approved - a.approved),
    inconsistentLots,
    missingUnitItemIds: [...missingUnitItemIds],
  };
}

export function renderInventoryFiveStateChart(
  lots = [],
  { unitByItemId = null, catalogError = null, onRetryCatalog = null, onFilterChange = null } = {},
) {
  const rawList = Array.isArray(lots) ? lots : [];
  if (rawList.length === 0) return null;

  const { enriched: list, missingUnitItemIds } = enrichLotsWithCatalogUnits(rawList, unitByItemId);

  const uniqueItems = [...new Set(list.map((l) => l.item_type_id).filter(Boolean))].sort();
  const knownUnits = [...new Set(list.map((l) => l.unit).filter((u) => u && u !== UNKNOWN_UNIT_SENTINEL))].sort();
  const hasUnknownUnit = list.some((l) => l.unit === UNKNOWN_UNIT_SENTINEL);

  const itemFilter = el(
    "select",
    { className: "select", style: "min-width: 210px; width: auto;", "aria-label": "Lọc biểu đồ kho theo loại vật phẩm" },
    el("option", { value: "" }, "Tất cả loại vật phẩm"),
    uniqueItems.map((id) => el("option", { value: id }, tItem(id))),
  );
  const unitFilter = el(
    "select",
    { className: "select", style: "min-width: 210px; width: auto;", "aria-label": "Lọc biểu đồ kho theo đơn vị tính" },
    el("option", { value: "" }, "Tất cả đơn vị tính"),
    knownUnits.map((u) => el("option", { value: u }, tUnit(u))),
    hasUnknownUnit ? el("option", { value: UNKNOWN_UNIT_SENTINEL }, "Chưa xác định đơn vị") : null,
  );

  const chartHost = el("div", { className: "stack" });

  function redraw() {
    clear(chartHost);
    const filtered = list.filter(
      (l) =>
        (!itemFilter.value || l.item_type_id === itemFilter.value) &&
        (!unitFilter.value || l.unit === unitFilter.value),
    );
    if (typeof onFilterChange === "function") {
      onFilterChange(filtered);
    }

    const { groups, inconsistentLots } = aggregateInventoryBuckets(filtered);
    if (inconsistentLots.length > 0) {
      chartHost.appendChild(
        createAlert(
          "danger",
          `Phát hiện ${inconsistentLots.length} lô có tổng 5 trạng thái lệch với số lượng đã duyệt`,
          `Các lô cần đối soát: ${inconsistentLots.map((x) => `#${x.lot_id} (${tItem(x.item_type_id)})`).join(", ")}. Hệ thống giữ nguyên số liệu thật, không ép về 0.`,
        ),
      );
    }

    if (groups.length === 0) {
      chartHost.appendChild(createEmptyState({ title: "Không có lô kho nào khớp bộ lọc", description: "Thử chọn lại loại vật phẩm hoặc đơn vị tính." }));
      return;
    }

    const bars = el(
      "div",
      { className: "stacked-bar-list" },
      groups.map((g) => {
        const unitLabel = g.unit === UNKNOWN_UNIT_SENTINEL ? "Chưa xác định đơn vị" : tUnit(g.unit);
        const safeBlocked = Math.max(0, g.blocked_free);
        const denom = Math.max(1, g.approved, g.available + safeBlocked + g.reserved + g.received + g.withdrawn);
        return el(
          "div",
          { className: "stacked-row" },
          el(
            "div",
            { className: "stacked-row-head" },
            el("div", { className: "stacked-title-group" }, el("strong", {}, `${tItem(g.item_type_id)} (${unitLabel})`), el("span", { className: "badge" }, `${formatNumberVN(g.lot_count)} lô`)),
            el(
              "div",
              { className: "stat-pills-wrap tabular-nums" },
              el("span", { className: "stat-pill-item" }, `Đã duyệt: ${formatNumberVN(g.approved)}`),
              el("span", { className: "stat-pill-item" }, `Khả dụng: ${formatNumberVN(g.available)}`),
              el("span", { className: "stat-pill-item" }, `Khóa: ${formatNumberVN(g.blocked_free)}`),
              el("span", { className: "stat-pill-item" }, `Giữ chỗ: ${formatNumberVN(g.reserved)}`),
              el("span", { className: "stat-pill-item" }, `Đã nhận: ${formatNumberVN(g.received)}`),
              el("span", { className: "stat-pill-item" }, `Đã rút: ${formatNumberVN(g.withdrawn)}`),
            ),
          ),
          el(
            "div",
            {
              className: "stacked-track",
              role: "img",
              "aria-label": `${tItem(g.item_type_id)}: Khả dụng ${g.available}, Khóa ${g.blocked_free}, Giữ chỗ ${g.reserved}, Đã nhận ${g.received}, Đã rút ${g.withdrawn}`,
            },
            el("div", { className: "stacked-seg seg-available", style: `width: ${pctWidth(g.available, denom)}`, title: `Khả dụng: ${g.available}` }),
            el("div", { className: "stacked-seg seg-blocked", style: `width: ${pctWidth(safeBlocked, denom)}`, title: `Đang khóa: ${g.blocked_free}` }),
            el("div", { className: "stacked-seg seg-reserved", style: `width: ${pctWidth(g.reserved, denom)}`, title: `Đang giữ chỗ: ${g.reserved}` }),
            el("div", { className: "stacked-seg seg-received", style: `width: ${pctWidth(g.received, denom)}`, title: `Đã nhận: ${g.received}` }),
            el("div", { className: "stacked-seg seg-withdrawn", style: `width: ${pctWidth(g.withdrawn, denom)}`, title: `Đã rút: ${g.withdrawn}` }),
          ),
          !g.consistent
            ? el("span", { className: "small field-error" }, "Cảnh báo: tổng phân rã không khớp số lượng đã duyệt.")
            : null,
        );
      }),
    );

    chartHost.appendChild(bars);
  }

  itemFilter.addEventListener("change", redraw);
  unitFilter.addEventListener("change", redraw);
  redraw();

  return el(
    "section",
    { className: "chart-card" },
    el(
      "div",
      { className: "inline-between" },
      el("h3", { style: "margin:0" }, "Biểu đồ phân bổ 5 trạng thái kho theo loại & đơn vị"),
      el("div", { className: "inline-row" }, itemFilter, knownUnits.length > 0 || hasUnknownUnit ? unitFilter : null),
    ),
    makeLegend([
      ["seg-available", "Khả dụng"],
      ["seg-blocked", "Đang khóa / chưa đủ điều kiện"],
      ["seg-reserved", "Đã giữ chỗ"],
      ["seg-received", "Đã xác nhận nhận"],
      ["seg-withdrawn", "Đã rút khỏi kho"],
    ]),
    catalogError || missingUnitItemIds.length > 0
      ? el(
          "div",
          { className: "alert alert-warning stack", role: "status" },
          el("div", { className: "alert-title" }, "Chưa xác định đủ đơn vị tính từ danh mục"),
          el(
            "p",
            { className: "small", style: "margin:0" },
            catalogError
              ? `Không tải được danh mục để ánh xạ đơn vị (${catalogError}). Danh sách lô kho bên dưới vẫn hoạt động bình thường.`
              : `Thiếu ánh xạ đơn vị cho: ${missingUnitItemIds.map((id) => tItem(id)).join(", ")}. Các mục này hiển thị "Chưa xác định đơn vị" và không gộp chung với đơn vị khác.`,
          ),
          typeof onRetryCatalog === "function"
            ? el("div", { className: "inline-row" }, el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: onRetryCatalog }, "Tải lại đơn vị"))
            : null,
        )
      : null,
    el("p", { className: "small muted", style: "margin:0" }, "Mỗi thanh tách riêng theo từng loại vật phẩm và đơn vị tính (không cộng trộn đơn vị khác loại); tổng 5 trạng thái luôn bằng số lượng đã duyệt."),
    chartHost,
  );
}

/* ==================== 2. BÁO CÁO ADMIN: BIỂU ĐỒ COHORT + 2 TỶ LỆ ==================== */
export function renderReportCohortCharts(rows = []) {
  const list = Array.isArray(rows) ? rows : [];
  if (list.length === 0) return null;

  const stackBars = el(
    "div",
    { className: "stacked-bar-list" },
    list.map((r) => {
      const unitLabel = tUnit(r.unit);
      const denom = Math.max(1, r.approved);
      return el(
        "div",
        { className: "stacked-row" },
        el(
          "div",
          { className: "stacked-row-head" },
          el("div", { className: "stacked-title-group" }, el("strong", {}, `${tItem(r.item_type_id)} (${unitLabel})`), el("span", { className: "badge" }, `${formatNumberVN(r.lot_count)} lô`)),
          el(
            "div",
            { className: "stat-pills-wrap tabular-nums" },
            el("span", { className: "stat-pill-item" }, `Duyệt: ${formatNumberVN(r.approved)}`),
            el("span", { className: "stat-pill-item" }, `Khả dụng: ${formatNumberVN(r.available)}`),
            el("span", { className: "stat-pill-item" }, `Khóa: ${formatNumberVN(r.blocked_free)}`),
            el("span", { className: "stat-pill-item" }, `Giữ chỗ: ${formatNumberVN(r.reserved)}`),
            el("span", { className: "stat-pill-item" }, `Nhận: ${formatNumberVN(r.received)}`),
            el("span", { className: "stat-pill-item" }, `Rút: ${formatNumberVN(r.withdrawn)}`),
          ),
        ),
        el(
          "div",
          { className: "stacked-track", role: "img", "aria-label": `Báo cáo ${tItem(r.item_type_id)}` },
          el("div", { className: "stacked-seg seg-available", style: `width: ${pctWidth(r.available, denom)}`, title: `Khả dụng: ${r.available}` }),
          el("div", { className: "stacked-seg seg-blocked", style: `width: ${pctWidth(r.blocked_free, denom)}`, title: `Đang khóa: ${r.blocked_free}` }),
          el("div", { className: "stacked-seg seg-reserved", style: `width: ${pctWidth(r.reserved, denom)}`, title: `Giữ chỗ: ${r.reserved}` }),
          el("div", { className: "stacked-seg seg-received", style: `width: ${pctWidth(r.received, denom)}`, title: `Đã nhận: ${r.received}` }),
          el("div", { className: "stacked-seg seg-withdrawn", style: `width: ${pctWidth(r.withdrawn, denom)}`, title: `Đã rút: ${r.withdrawn}` }),
        ),
      );
    }),
  );

  const ratioCards = el(
    "div",
    { className: "ratio-pair-grid" },
    list.map((r) => {
      const rApp = r.received_over_approved;
      const rCom = r.received_over_committed;
      return el(
        "div",
        { className: "ratio-box" },
        el("strong", {}, `${tItem(r.item_type_id)} (${tUnit(r.unit)})`),
        el(
          "div",
          { className: "hbar-row" },
          el("span", { className: "small" }, "Nhận / Duyệt"),
          el("div", { className: "hbar-track" }, el("div", { className: "hbar-fill seg-available", style: `width: ${rApp === null || rApp === undefined ? "0%" : pctWidth(rApp, 1)}` })),
          el("strong", { className: "tabular-nums small" }, formatRatioVi(rApp)),
        ),
        el(
          "div",
          { className: "hbar-row" },
          el("span", { className: "small" }, "Nhận / Cam kết"),
          el("div", { className: "hbar-track" }, el("div", { className: "hbar-fill seg-blue", style: `width: ${rCom === null || rCom === undefined ? "0%" : pctWidth(rCom, 1)}` })),
          el("strong", { className: "tabular-nums small" }, formatRatioVi(rCom)),
        ),
      );
    }),
  );

  return el(
    "div",
    { className: "stack" },
    el(
      "div",
      { className: "chart-card" },
      el("h3", { style: "margin:0" }, "Biểu đồ phân rã trạng thái theo nhóm vật phẩm"),
      makeLegend([
        ["seg-available", "Khả dụng"],
        ["seg-blocked", "Đang khóa"],
        ["seg-reserved", "Giữ chỗ"],
        ["seg-received", "Đã nhận"],
        ["seg-withdrawn", "Đã rút"],
      ]),
      stackBars,
    ),
    el(
      "div",
      { className: "chart-card" },
      el("h3", { style: "margin:0" }, "Tỷ lệ xác nhận nhận (mẫu số 0 hiển thị Không áp dụng)"),
      ratioCards,
    ),
  );
}

/* ==================== 3. SỬ DỤNG AI CỦA ADMIN ==================== */
const AI_TASK_VI = {
  DRAFT_DONATION: "Tạo nháp quyên góp",
  DRAFT_REQUEST: "Tạo nháp yêu cầu",
  ASSESS_DONATION: "Đánh giá phiếu quyên góp",
  ASSESS_REQUEST: "Đánh giá phiếu yêu cầu",
};

export function renderAiUsageChart(items = []) {
  const list = Array.isArray(items) ? items : [];
  if (list.length === 0) return null;

  const totalAttempts = list.reduce((s, u) => s + Number(u.attempts || 0), 0);
  const totalUnknown = list.reduce((s, u) => s + Number(u.unknown_usage_attempts || 0), 0);
  const totalReserved = list.reduce((s, u) => s + Number(u.reserved_tokens || 0), 0);
  const maxTokens = Math.max(
    1,
    ...list.map((u) => Math.max(Number(u.known_prompt_tokens || 0), Number(u.known_completion_tokens || 0))),
  );

  const summaryCards = el(
    "div",
    { className: "grid-3" },
    [
      ["Tổng lượt gọi nhà cung cấp", formatNumberVN(totalAttempts), "Khác số đơn vị xử lý văn bản (token)"],
      ["Lượt chưa đo được mức sử dụng", formatNumberVN(totalUnknown), "Chưa có số liệu đo"],
      ["Đơn vị xử lý AI ước lượng bảo lưu", formatNumberVN(totalReserved), "Ước lượng cho lượt chưa đo được và không thất bại; chưa phải mức đã dùng"],
    ].map(([label, val, note]) =>
      el(
        "article",
        { className: "sub-card" },
        el("div", { className: "kpi-label" }, label),
        el("div", { className: "kpi-value tabular-nums", style: "font-size: 1.4rem;" }, val),
        el("div", { className: "small muted" }, note),
      ),
    ),
  );

  const tokenBars = el(
    "div",
    { className: "grouped-bars-grid" },
    list.map((u) => {
      const pt = Number(u.known_prompt_tokens || 0);
      const ct = Number(u.known_completion_tokens || 0);
      const taskLabel = AI_TASK_VI[u.task] || "Tác vụ khác";
      return el(
        "div",
        { className: "grouped-bar-box" },
        el("strong", {}, `${u.model}`),
        el("div", { className: "small muted meta-lines" }, el("span", {}, taskLabel), el("span", {}, `${formatNumberVN(u.attempts)} lượt (chưa đo: ${formatNumberVN(u.unknown_usage_attempts)})`)),
        el(
          "div",
          { className: "hbar-row" },
          el("span", {}, "Đầu vào"),
          el("div", { className: "hbar-track" }, el("div", { className: "hbar-fill seg-blue", style: `width: ${pctWidth(pt, maxTokens)}` })),
          el("strong", { className: "tabular-nums" }, formatNumberVN(pt)),
        ),
        el(
          "div",
          { className: "hbar-row" },
          el("span", {}, "Đầu ra"),
          el("div", { className: "hbar-track" }, el("div", { className: "hbar-fill seg-teal", style: `width: ${pctWidth(ct, maxTokens)}` })),
          el("strong", { className: "tabular-nums" }, formatNumberVN(ct)),
        ),
        el("div", { className: "small muted tabular-nums" }, `Đơn vị xử lý AI ước lượng bảo lưu: ${formatNumberVN(u.reserved_tokens ?? 0)}`),
      );
    }),
  );

  return el(
    "div",
    { className: "chart-card" },
    summaryCards,
    makeLegend([
      ["seg-blue", "Đơn vị xử lý AI đầu vào đã đo"],
      ["seg-teal", "Đơn vị xử lý AI đầu ra đã đo"],
    ]),
    tokenBars,
  );
}

/* ==================== 4. RECIPIENT QUOTA VS AI ALLOWANCE BARS ==================== */
export function renderRecipientQuotaBars(tokens) {
  if (!tokens || typeof tokens !== "object") return null;
  const allowance = Number(tokens.allowance ?? 0);
  const used = Number(tokens.used ?? 0);
  const held = Number(tokens.held ?? 0);
  const available = Number(tokens.available ?? 0);
  const denom = Math.max(1, allowance, used + held + available);

  return el(
    "div",
    { className: "chart-card" },
    el(
      "div",
      { className: "inline-between" },
      el("div", { className: "stacked-title-group" }, el("strong", {}, "Phân bổ Điểm yêu cầu vật phẩm"), el("span", { className: "badge" }, `Kỳ ${tokens.period || "hiện tại"}`)),
      el("span", { className: "small muted tabular-nums" }, `Hạn mức: ${formatNumberVN(allowance)} điểm`),
    ),
    el(
      "div",
      {
        className: "stacked-track",
        role: "img",
        "aria-label": `Điểm yêu cầu vật phẩm: Đã dùng ${used}, Đang giữ ${held}, Còn lại ${available} trên ${allowance}`,
      },
      el("div", { className: "stacked-seg seg-brand", style: `width: ${pctWidth(used, denom)}`, title: `Đã dùng: ${used}` }),
      el("div", { className: "stacked-seg seg-sun", style: `width: ${pctWidth(held, denom)}`, title: `Đang tạm giữ: ${held}` }),
      el("div", { className: "stacked-seg seg-available", style: `width: ${pctWidth(available, denom)}`, title: `Còn lại: ${available}` }),
    ),
    makeLegend([
      ["seg-brand", `Đã sử dụng: ${formatNumberVN(used)}`],
      ["seg-sun", `Đang tạm giữ: ${formatNumberVN(held)}`],
      ["seg-available", `Còn lại: ${formatNumberVN(available)}`],
    ]),
  );
}

export function renderAiAllowanceBar(allowance) {
  if (!allowance || typeof allowance !== "object") return null;
  if (allowance.limit === null || allowance.limit === undefined) {
    return el(
      "div",
      { className: "sub-card small muted", role: "status" },
      "Chưa thiết lập hạn mức AI — không áp dụng thanh tiêu thụ lượt AI; việc nhập thủ công và Điểm yêu cầu vật phẩm hoạt động độc lập.",
    );
  }
  const limit = Number(allowance.limit);
  const used = Number(allowance.used ?? 0);
  const reserved = Number(allowance.reserved ?? 0);
  const remaining = Number(allowance.remaining ?? Math.max(0, limit - used - reserved));
  const denom = Math.max(1, limit);

  return el(
    "div",
    { className: "chart-card" },
    el(
      "div",
      { className: "inline-between" },
      el("div", { className: "stacked-title-group" }, el("strong", {}, "Tiến độ Lượt hỗ trợ AI"), el("span", { className: "badge" }, `Ngày ${allowance.period_local || "hôm nay"}`)),
      el("span", { className: remaining === 0 ? "badge badge-warning" : "badge badge-info" }, remaining === 0 ? "Đã hết lượt hỗ trợ AI" : `Còn ${formatNumberVN(remaining)} / ${formatNumberVN(limit)} lượt`),
    ),
    el(
      "div",
      {
        className: "stacked-track stacked-track-sm",
        role: "img",
        "aria-label": `Lượt hỗ trợ AI: Đã dùng ${used}, Đang xử lý ${reserved}, Còn lại ${remaining} trên ${limit}`,
      },
      el("div", { className: "stacked-seg seg-blue", style: `width: ${pctWidth(used, denom)}`, title: `Đã dùng: ${used}` }),
      el("div", { className: "stacked-seg seg-sun", style: `width: ${pctWidth(reserved, denom)}`, title: `Đang xử lý: ${reserved}` }),
      el("div", { className: "stacked-seg seg-teal", style: `width: ${pctWidth(remaining, denom)}`, title: `Còn lại: ${remaining}` }),
    ),
    makeLegend([
      ["seg-blue", `Đã dùng: ${formatNumberVN(used)}`],
      ["seg-sun", `Đang xử lý: ${formatNumberVN(reserved)}`],
      ["seg-teal", `Còn lại: ${formatNumberVN(remaining)}`],
    ]),
  );
}

/* ==================== 5. DONOR INTAKE & HANDOVER PROGRESS VISUALS ==================== */
export function renderDonorIntakeChart(safeLines = []) {
  const list = Array.isArray(safeLines) ? safeLines : [];
  if (list.length === 0) return null;

  return el(
    "div",
    { className: "chart-card" },
    el("strong", {}, "Đối chiếu trực quan theo từng vật phẩm"),
    el(
      "div",
      { className: "grouped-bars-grid" },
      list.map((ln) => {
        const declared = Number(ln.declared_quantity ?? 0);
        const hasCount = ln.counted_quantity !== null && ln.counted_quantity !== undefined;
        const counted = hasCount ? Number(ln.counted_quantity) : 0;
        const approved = Number(ln.approved_quantity ?? 0);
        const maxVal = Math.max(1, declared, counted, approved);

        return el(
          "div",
          { className: "grouped-bar-box" },
          el("strong", {}, `${tItem(ln.item_type_id)} (Dòng #${ln.donation_line_id})`),
          el(
            "div",
            { className: "hbar-row" },
            el("span", {}, "Khai báo"),
            el("div", { className: "hbar-track" }, el("div", { className: "hbar-fill seg-earth", style: `width: ${pctWidth(declared, maxVal)}` })),
            el("strong", { className: "tabular-nums" }, formatNumberVN(declared)),
          ),
          el(
            "div",
            { className: "hbar-row" },
            el("span", {}, "Kiểm đếm"),
            hasCount
              ? el("div", { className: "hbar-track" }, el("div", { className: "hbar-fill seg-blue", style: `width: ${pctWidth(counted, maxVal)}` }))
              : el("span", { className: "small muted" }, "Chưa kiểm đếm"),
            el("strong", { className: "tabular-nums small" }, hasCount ? formatOwnerIntakeCount(counted) : "—"),
          ),
          el(
            "div",
            { className: "hbar-row" },
            el("span", {}, "Được duyệt"),
            el("div", { className: "hbar-track" }, el("div", { className: "hbar-fill seg-available", style: `width: ${pctWidth(approved, maxVal)}` })),
            el("strong", { className: "tabular-nums" }, formatNumberVN(approved)),
          ),
        );
      }),
    ),
  );
}

export function renderHandoverProgressBar(commitment) {
  if (!commitment || typeof commitment !== "object") return null;
  const qty = Math.max(1, Number(commitment.quantity ?? 0));
  const received = Number(commitment.received_quantity ?? 0);
  const reserved = Number(commitment.reserved_quantity ?? 0);
  const cancelled = Number(commitment.cancelled_quantity ?? 0);

  return el(
    "div",
    { className: "stacked-row", style: "margin-top: 6px; min-width: 180px;" },
    el(
      "div",
      {
        className: "stacked-track stacked-track-sm",
        role: "img",
        "aria-label": `Đã nhận ${received}, Đang giữ chỗ ${reserved}, Đã hủy ${cancelled} trên ${qty}`,
      },
      el("div", { className: "stacked-seg seg-received", style: `width: ${pctWidth(received, qty)}`, title: `Đã nhận: ${received}` }),
      el("div", { className: "stacked-seg seg-reserved", style: `width: ${pctWidth(reserved, qty)}`, title: `Đang giữ chỗ: ${reserved}` }),
      el("div", { className: "stacked-seg seg-withdrawn", style: `width: ${pctWidth(cancelled, qty)}`, title: `Đã hủy: ${cancelled}` }),
    ),
  );
}
