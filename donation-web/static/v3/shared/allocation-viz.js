/**
 * Trực quan hóa và so sánh phân bổ A/B/C bằng 100% dữ liệu thật.
 * - Đọc trực tiếp từ GET /api/v3/allocation/compare và GET /api/v3/allocation/runs/{id}/context.
 * - Tuyệt đối không chạy thuật toán phía trình duyệt, không hardcode S-01, không dùng innerHTML.
 * - Đồ thị hai phía vẽ bằng document.createElementNS("http://www.w3.org/2000/svg", ...),
 *   thẻ lô cung và dòng cầu xuống dòng tự động chống tràn khung tuyệt đối.
 */
import { clear, createAlert, createEmptyState, el, formatDateTimeVN, formatNumberVN } from "./dom.js";
import { formatApiErrorVi, formatAttributesVi, formatReasonForAdmin, tCondition, tItem, tItemWithSubtype, tUnit } from "./i18n-vi.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const EXPECTED_ALGOS = ["A", "B", "C"];

function svgEl(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined) continue;
    node.setAttribute(k, String(v));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    if (typeof child === "object" && child.nodeType) {
      node.appendChild(child);
    } else {
      node.appendChild(document.createTextNode(String(child)));
    }
  }
  return node;
}

const SOLVER_STATUS_VI = {
  HEURISTIC: "Giải nhanh (Tham lam)",
  OPTIMAL: "Tối ưu",
  FEASIBLE: "Khả thi",
  TRIVIAL: "Tối ưu trực tiếp",
  TIME_LIMIT: "Chạm giới hạn thời gian",
};

/**
 * Tự động ngắt dòng văn bản để không bao giờ tràn khung thẻ SVG.
 */
function wrapSvgText(text, maxChars = 30) {
  const raw = String(text || "").trim();
  if (!raw) return [""];
  if (raw.length <= maxChars) return [raw];
  const words = raw.split(/\s+/);
  const lines = [];
  let cur = "";
  for (const word of words) {
    if (!cur) {
      cur = word;
    } else if (cur.length + 1 + word.length <= maxChars) {
      cur += ` ${word}`;
    } else {
      lines.push(cur);
      cur = word;
    }
  }
  if (cur) lines.push(cur);
  return lines;
}

/**
 * Xác thực tham số α trong đoạn [0, 1] — từ chối rỗng, khoảng trắng, NaN, <0 hoặc >1; chấp nhận 0 và 1.
 */
export function parseValidAlpha(raw) {
  if (raw === null || raw === undefined) {
    return { ok: false, value: null, error: "Vui lòng nhập tham số α trong đoạn [0, 1]." };
  }
  const str = String(raw).trim();
  if (!str) {
    return { ok: false, value: null, error: "Tham số α không được để trống (hợp lệ từ 0 đến 1)." };
  }
  const num = Number(str);
  if (!Number.isFinite(num) || num < 0 || num > 1) {
    return { ok: false, value: null, error: "Tham số α phải là số hợp lệ trong đoạn [0, 1]." };
  }
  return { ok: true, value: num, error: "" };
}

function isValidProposalShape(proposal) {
  return (
    Boolean(proposal) &&
    typeof proposal === "object" &&
    !Array.isArray(proposal) &&
    Array.isArray(proposal.lines) &&
    Boolean(proposal.metrics) &&
    typeof proposal.metrics === "object" &&
    !Array.isArray(proposal.metrics)
  );
}

/**
 * Phân loại chính xác trạng thái phản hồi compare theo đúng 3 mã A, B, C phân biệt.
 */
export function classifyCompareResults(data) {
  if (!data || typeof data !== "object" || !Array.isArray(data.results) || data.results.length === 0) {
    return {
      status: "invalid",
      headline: "Không có kết quả hợp lệ",
      succeeded: [],
      failed: [],
      missing: [...EXPECTED_ALGOS],
      malformedIssues: ["Phản hồi so sánh thiếu danh sách kết quả A/B/C hợp lệ."],
      entriesByAlgo: new Map(),
      validEntriesByAlgo: new Map(),
    };
  }

  const seen = new Set();
  const duplicateAlgos = new Set();
  const entriesByAlgo = new Map();
  const validEntriesByAlgo = new Map();
  const malformedIssues = [];

  for (const item of data.results) {
    if (!item || typeof item !== "object" || typeof item.algorithm !== "string") {
      malformedIssues.push("Có phần tử kết quả không đúng cấu trúc.");
      continue;
    }
    const algo = item.algorithm.trim().toUpperCase();
    if (!EXPECTED_ALGOS.includes(algo)) {
      malformedIssues.push(`Mã thuật toán không hợp lệ trong phản hồi: ${algo || "(trống)"}.`);
      continue;
    }
    if (seen.has(algo)) {
      duplicateAlgos.add(algo);
      malformedIssues.push(`Trùng lặp kết quả cho Phương án ${algo}.`);
      continue;
    }
    seen.add(algo);
    entriesByAlgo.set(algo, item);
  }

  const succeeded = [];
  const failed = [];
  const missing = [];

  for (const algo of EXPECTED_ALGOS) {
    if (duplicateAlgos.has(algo)) {
      failed.push({ algorithm: algo, error: `Dữ liệu trả về bị trùng lặp cho Phương án ${algo}.` });
      continue;
    }
    if (!entriesByAlgo.has(algo)) {
      missing.push(algo);
      continue;
    }
    const entry = entriesByAlgo.get(algo);
    if (entry.error) {
      failed.push({ algorithm: algo, error: String(entry.error) });
    } else if (!isValidProposalShape(entry.proposal)) {
      malformedIssues.push(`Phương án ${algo} thiếu dữ liệu đề xuất hợp lệ.`);
      failed.push({ algorithm: algo, error: "Dữ liệu đề xuất chưa đầy đủ để hiển thị." });
    } else {
      succeeded.push(algo);
      validEntriesByAlgo.set(algo, entry);
    }
  }

  if (succeeded.length === 3 && failed.length === 0 && missing.length === 0 && malformedIssues.length === 0) {
    return {
      status: "full",
      headline: "Hoàn thành 3/3 phương án",
      succeeded,
      failed,
      missing,
      malformedIssues,
      entriesByAlgo,
      validEntriesByAlgo,
    };
  }

  if (succeeded.length > 0) {
    const issueParts = [];
    if (failed.length > 0) issueParts.push(`lỗi: ${failed.map((f) => f.algorithm).join(", ")}`);
    if (missing.length > 0) issueParts.push(`thiếu: ${missing.join(", ")}`);
    const suffix = issueParts.length ? ` (${issueParts.join("; ")})` : "";
    return {
      status: "partial",
      headline: `Hoàn thành một phần: ${succeeded.length}/3${suffix}`,
      succeeded,
      failed,
      missing,
      malformedIssues,
      entriesByAlgo,
      validEntriesByAlgo,
    };
  }

  if (failed.length === 3 && missing.length === 0 && malformedIssues.length === 0) {
    return {
      status: "failed",
      headline: "Không hoàn thành",
      succeeded,
      failed,
      missing,
      malformedIssues,
      entriesByAlgo,
      validEntriesByAlgo,
    };
  }

  return {
    status: "invalid",
    headline: "Không có kết quả hợp lệ",
    succeeded,
    failed,
    missing,
    malformedIssues,
    entriesByAlgo,
    validEntriesByAlgo,
  };
}

function fmtMetric(v) {
  return typeof v === "number" && Number.isFinite(v) ? v.toFixed(3) : "—";
}

function fmtRuntimeMs(meta) {
  const rt = meta?.runtime_seconds;
  if (typeof rt !== "number" || !Number.isFinite(rt) || rt < 0) return "—";
  return `${(rt * 1000).toFixed(2)} ms`;
}

/**
 * Thanh trạng thái gọn đẹp phản ánh trung thực trạng thái tính toán A/B/C.
 */
export function renderAllocationStatusBanner({
  state = "idle",
  waitSeconds = 0,
  headline = "",
  snapshotAsOf = null,
  errorMessage = "",
} = {}) {
  if (state === "running") {
    return el(
      "div",
      { className: "alloc-status-banner is-running", role: "status" },
      el("span", { className: "alloc-spinner", "aria-hidden": "true" }),
      el("span", {}, `Đang tính phương án A / B / C (${waitSeconds} giây)...`),
    );
  }
  if (state === "error" || state === "failed" || state === "invalid") {
    return el(
      "div",
      { className: "alloc-status-banner is-error", role: "alert" },
      el("span", { className: "alloc-status-icon", "aria-hidden": "true" }, "!"),
      el("span", {}, errorMessage || headline || "Không hoàn thành tính toán phân bổ."),
    );
  }
  if (state === "partial") {
    return el(
      "div",
      { className: "alloc-status-banner is-partial inline-between", role: "status" },
      el(
        "div",
        { className: "inline-row" },
        el("span", { className: "alloc-status-icon", "aria-hidden": "true" }, "!"),
        el("span", {}, headline || "Hoàn thành một phần"),
      ),
      snapshotAsOf ? el("span", { className: "small alloc-status-time" }, `Lúc ${formatDateTimeVN(snapshotAsOf)}`) : null,
    );
  }
  if (state === "done" || state === "full") {
    const tickSvg = svgEl(
      "svg",
      { className: "alloc-tick-svg", viewBox: "0 0 28 28", width: "24", height: "24", "aria-hidden": "true" },
      svgEl("circle", { className: "alloc-tick-circle", cx: "14", cy: "14", r: "12", fill: "#EBF7F0", stroke: "#1F6B46", "stroke-width": "2.2" }),
      svgEl("path", { className: "alloc-tick-check", d: "M 8.5 14.5 L 12.2 18.2 L 19.8 10.2", fill: "none", stroke: "#1F6B46", "stroke-width": "2.6", "stroke-linecap": "round", "stroke-linejoin": "round" }),
    );
    return el(
      "div",
      { className: "alloc-status-banner is-done inline-between", role: "status" },
      el("div", { className: "inline-row" }, tickSvg, el("span", {}, headline || "Hoàn thành 3/3 phương án")),
      snapshotAsOf ? el("span", { className: "small alloc-status-time" }, `Lúc ${formatDateTimeVN(snapshotAsOf)}`) : null,
    );
  }
  return null;
}

/* ==================== SINGLE COMPARE METRICS TABLE ==================== */
export function renderCompareMetricsTable({ classification, alpha, selectedAlgo = null }) {
  const rows = EXPECTED_ALGOS.map((algo) => {
    const valid = classification.validEntriesByAlgo.get(algo);
    const failedObj = classification.failed.find((f) => f.algorithm === algo);
    const m = valid?.proposal?.metrics || null;
    const isSelected = selectedAlgo === algo;

    let statusText = "—";
    if (valid) {
      const rawStatus = valid.metadata?.solver_status;
      statusText = rawStatus ? (SOLVER_STATUS_VI[rawStatus] || "Trạng thái chưa xác định") : "Hợp lệ";
    } else if (failedObj) {
      statusText = `Lỗi: ${formatApiErrorVi(failedObj.error)}`;
    } else if (classification.missing.includes(algo)) {
      statusText = "Thiếu kết quả";
    }

    return el(
      "tr",
      { className: isSelected ? "alloc-row-selected" : "" },
      el("td", {}, el("strong", {}, `Phương án ${algo}`)),
      el("td", { className: "tabular-nums", title: m?.E !== undefined ? String(m.E) : "" }, m ? fmtMetric(m.E) : "—"),
      el("td", { className: "tabular-nums", title: m?.F !== undefined ? String(m.F) : "" }, m ? fmtMetric(m.F) : "—"),
      el("td", { className: "tabular-nums", title: m?.G !== undefined ? String(m.G) : "" }, m ? fmtMetric(m.G) : "—"),
      el("td", { className: "tabular-nums", title: algo === "C" && m?.J !== undefined ? String(m.J) : "" }, algo === "C" && m ? fmtMetric(m.J) : "—"),
      el("td", {}, statusText),
      el("td", { className: "tabular-nums" }, valid ? fmtRuntimeMs(valid.metadata) : "—"),
    );
  });

  const alphaLabel = typeof alpha === "number" && Number.isFinite(alpha) ? `α = ${alpha}` : "α theo lần chạy";

  return el(
    "div",
    { className: "table-wrap" },
    el(
      "table",
      { className: "data-table alloc-metrics-table" },
      el("caption", {}, `Bảng so sánh A / B / C (${alphaLabel} chỉ áp dụng cho C)`),
      el(
        "thead",
        {},
        el(
          "tr",
          {},
          el("th", { scope: "col" }, "Phương án"),
          el("th", { scope: "col", title: "E = (tỷ lệ dòng đáp ứng đủ + tỷ lệ phiếu đáp ứng đủ) / 2" }, "E (Mức hoàn thành)"),
          el("th", { scope: "col", title: "F = trung bình mức độ công bằng theo dòng và theo phiếu" }, "F (Công bằng)"),
          el("th", { scope: "col", title: "G = trung bình tỷ lệ đáp ứng từng dòng nhu cầu" }, "G (TB lấp đầy)"),
          el("th", { scope: "col", title: "J = α·E + (1 − α)·F, chỉ áp dụng cho Phương án C" }, "J (Mục tiêu C)"),
          el("th", { scope: "col" }, "Trạng thái"),
          el("th", { scope: "col" }, "Thời gian tính"),
        ),
      ),
      el("tbody", {}, rows),
    ),
  );
}

/* ==================== TAB 2: SUPPLY-DEMAND PER TYPE ==================== */
export function renderPerTypeSupplyDemandPanel(analysis) {
  const perType = analysis?.per_type;
  if (!perType || typeof perType !== "object" || Object.keys(perType).length === 0) {
    return createEmptyState({
      title: "Chưa có dữ liệu cung – cầu theo loại vật phẩm",
      description: "Phản hồi của phương án này không có thống kê theo loại vật phẩm.",
    });
  }
  const entries = Object.entries(perType);
  return el(
    "div",
    { className: "chart-card" },
    el(
      "div",
      { className: "grouped-bars-grid" },
      entries.map(([id, v]) => {
        const unitLabel = tUnit(v.unit);
        const supply = Number(v.supply ?? 0);
        const demand = Number(v.demand ?? 0);
        const allocated = Number(v.allocated ?? 0);
        const shortage = Number(v.shortage ?? 0);
        const maxV = Math.max(1, supply, demand, allocated, shortage);
        const bars = [
          ["Nguồn cung", supply, "seg-available"],
          ["Nhu cầu", demand, "seg-earth"],
          ["Đề xuất", allocated, "seg-blue"],
          ["Còn thiếu", shortage, "seg-brand"],
        ];
        return el(
          "div",
          { className: "grouped-bar-box" },
          el("strong", {}, `${tItem(id)} (${unitLabel})`),
          bars.map(([lbl, val, cls]) =>
            el(
              "div",
              { className: "hbar-row" },
              el("span", {}, lbl),
              el("div", { className: "hbar-track" }, el("div", { className: `hbar-fill ${cls}`, style: `width: ${((val / maxV) * 100).toFixed(1)}%` })),
              el("strong", { className: "tabular-nums" }, formatNumberVN(val)),
            ),
          ),
        );
      }),
    ),
  );
}

/* ==================== TAB 3: DETAIL ACCORDIONS ==================== */
export function renderAllocationDetailAccordions({ snapshot, proposal, analysis }) {
  const lotMap = new Map((snapshot?.items || []).map((it) => [it.lot_id, it]));
  const reqMap = new Map((snapshot?.requests || []).map((rq) => [rq.request_line_id, rq]));
  const lines = Array.isArray(proposal?.lines) ? proposal.lines : [];
  const demandLines = Array.isArray(analysis?.demand_lines) ? analysis.demand_lines : [];
  const supplyLots = Array.isArray(analysis?.supply_lots) ? analysis.supply_lots : [];

  const blocks = [];

  blocks.push(
    el(
      "details",
      { className: "catalog-table-details", open: true },
      el("summary", {}, `Các dòng đề xuất phân bổ (${formatNumberVN(lines.length)} dòng)`),
      lines.length > 0
        ? el(
            "div",
            { className: "table-wrap", style: "margin-top: 8px;" },
            el(
              "table",
              { className: "data-table" },
              el("thead", {}, el("tr", {}, el("th", {}, "Lô nguồn cung"), el("th", {}, "Dòng nhu cầu"), el("th", {}, "Số lượng đề xuất"))),
              el(
                "tbody",
                {},
                lines.map((l) => {
                  const lot = lotMap.get(l.lot_id);
                  const req = reqMap.get(l.request_line_id);
                  const attrsStr = lot ? formatAttributesVi(lot.attributes, { emptyText: "" }) : "";
                  return el(
                    "tr",
                    {},
                    el(
                      "td",
                      {},
                      el("strong", {}, `Lô #${l.lot_id}`),
                      lot
                        ? el(
                            "div",
                            { className: "meta-lines small muted" },
                            el("span", {}, tItemWithSubtype(lot.item_type_id, lot.subtype)),
                            el("span", {}, `Tình trạng: ${tCondition(lot.condition)}`),
                            attrsStr ? el("span", {}, attrsStr) : null,
                          )
                        : null,
                    ),
                    el(
                      "td",
                      {},
                      el("strong", {}, `Nhu cầu #${l.request_line_id}`),
                      req
                        ? el(
                            "div",
                            { className: "meta-lines small muted" },
                            el("span", {}, `Phiếu #${req.request_id}`),
                            el("span", {}, `Cần: ${formatNumberVN(req.quantity)}`),
                            el("span", {}, `Tối thiểu: ${tCondition(req.min_condition)}`),
                          )
                        : null,
                    ),
                    el("td", { className: "tabular-nums" }, formatNumberVN(l.quantity)),
                  );
                }),
              ),
            ),
          )
        : el("p", { className: "small muted", style: "margin: 8px 0 0;" }, "Không có dòng đề xuất phân bổ nào."),
    ),
  );

  blocks.push(
    el(
      "details",
      { className: "catalog-table-details" },
      el("summary", {}, `Nhu cầu & lý do phân bổ (${formatNumberVN(demandLines.length)} dòng)`),
      demandLines.length > 0
        ? el(
            "div",
            { className: "table-wrap", style: "margin-top: 8px;" },
            el(
              "table",
              { className: "data-table" },
              el("thead", {}, el("tr", {}, el("th", {}, "Dòng nhu cầu"), el("th", {}, "Vật phẩm"), el("th", {}, "Đề xuất / Cần"), el("th", {}, "Lý do / Trạng thái"))),
              el(
                "tbody",
                {},
                demandLines.map((d) =>
                  el(
                    "tr",
                    {},
                    el("td", {}, el("div", { className: "meta-lines" }, el("strong", {}, `Yêu cầu #${d.request_id}`), el("span", { className: "small muted" }, `Dòng #${d.request_line_id}`))),
                    el("td", {}, `${tItem(d.item_type_id)} (${tUnit(d.unit)})`),
                    el("td", { className: "tabular-nums" }, el("div", { className: "meta-lines" }, el("span", {}, `${d.allocated} / ${d.requested}`), el("span", { className: "small muted" }, `Còn thiếu: ${d.remaining}`))),
                    el("td", { className: "small" }, formatReasonForAdmin(d.reason)),
                  ),
                ),
              ),
            ),
          )
        : el("p", { className: "small muted", style: "margin: 8px 0 0;" }, "Chưa có dữ liệu phân tích nhu cầu chi tiết."),
    ),
  );

  blocks.push(
    el(
      "details",
      { className: "catalog-table-details" },
      el("summary", {}, `Tồn dư nguồn cung chưa phân bổ (${formatNumberVN(supplyLots.length)} lô)`),
      supplyLots.length > 0
        ? el(
            "div",
            { className: "table-wrap", style: "margin-top: 8px;" },
            el(
              "table",
              { className: "data-table" },
              el("thead", {}, el("tr", {}, el("th", {}, "Lô nguồn cung"), el("th", {}, "Vật phẩm"), el("th", {}, "Sẵn sàng"), el("th", {}, "Đề xuất dùng"), el("th", {}, "Chưa phân bổ"))),
              el(
                "tbody",
                {},
                supplyLots.map((s) =>
                  el(
                    "tr",
                    {},
                    el("td", {}, `Lô #${s.lot_id}`),
                    el("td", {}, `${tItem(s.item_type_id)} (${tUnit(s.unit)})`),
                    el("td", { className: "tabular-nums" }, formatNumberVN(s.available)),
                    el("td", { className: "tabular-nums" }, formatNumberVN(s.allocated)),
                    el("td", { className: "tabular-nums" }, formatNumberVN(s.unallocated)),
                  ),
                ),
              ),
            ),
          )
        : el("p", { className: "small muted", style: "margin: 8px 0 0;" }, "Chưa có dữ liệu tồn dư nguồn cung chi tiết."),
    ),
  );

  return el("div", { className: "stack" }, blocks);
}

/* ==================== BIPARTITE GRAPH (MULTI-LINE CARDS, AUTO-HEIGHT, ZERO OVERFLOW) ==================== */
export function renderBipartiteWorkspace({
  snapshot,
  proposal,
  rejectedSameType = [],
  algorithmLabel = "",
  signal = null,
}) {
  const allLots = Array.isArray(snapshot?.items) ? snapshot.items : [];
  const allReqs = Array.isArray(snapshot?.requests) ? snapshot.requests : [];
  const allLines = (Array.isArray(proposal?.lines) ? proposal.lines : []).filter((l) => Number(l.quantity || 0) > 0);
  const allRejected = Array.isArray(rejectedSameType) ? rejectedSameType : [];

  if (allLots.length === 0 && allReqs.length === 0) {
    return createEmptyState({
      title: "Chưa có nguồn cung hoặc nhu cầu đủ điều kiện",
      description: "Ảnh chụp hiện tại chưa có lô kho sẵn sàng hoặc dòng nhu cầu đã duyệt.",
    });
  }

  const itemIds = [...new Set([...allLots.map((x) => x.item_type_id), ...allReqs.map((x) => x.item_type_id)].filter(Boolean))].sort();

  const itemFilter = el(
    "select",
    { className: "select", style: "min-width: 200px; width: auto;", "aria-label": "Lọc đồ thị hai phía theo loại vật phẩm" },
    el("option", { value: "" }, "Tất cả vật phẩm"),
    itemIds.map((id) => el("option", { value: id }, tItem(id))),
  );
  const showRejectedCheck = el("input", { type: "checkbox" });
  const disableAnimCheck = el("input", { type: "checkbox" });
  const reducedMotion =
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  disableAnimCheck.checked = Boolean(reducedMotion);

  const speedSelect = el(
    "select",
    { className: "select", style: "min-width: 132px; width: auto;", "aria-label": "Tốc độ phát lại" },
    el("option", { value: "1" }, "Tốc độ x1"),
    el("option", { value: "2" }, "Tốc độ x2"),
  );

  const btnPlay = el("button", { type: "button", className: "btn btn-primary btn-sm", "aria-label": "Phát lại kết quả đã tính" }, "▶ Phát");
  const btnPause = el("button", { type: "button", className: "btn btn-secondary btn-sm", disabled: true, "aria-label": "Tạm dừng phát lại" }, "⏸ Tạm dừng");
  const btnStep = el("button", { type: "button", className: "btn btn-secondary btn-sm", "aria-label": "Xem từng bước" }, "⏭ Từng bước");
  const btnReplay = el("button", { type: "button", className: "btn btn-secondary btn-sm", "aria-label": "Phát lại từ đầu" }, "↺ Phát lại");
  const graphHost = el("div", { className: "stack" });

  let filteredLines = [];
  let replayStep = -1;
  let replayTimer = null;
  let expandedNodes = false;
  let disposed = false;

  function stopReplayTimer() {
    if (replayTimer !== null) {
      clearInterval(replayTimer);
      replayTimer = null;
    }
    btnPlay.disabled = disposed || filteredLines.length === 0 || disableAnimCheck.checked;
    btnPause.disabled = true;
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    stopReplayTimer();
  }

  if (signal && typeof signal.addEventListener === "function") {
    if (signal.aborted) {
      dispose();
    } else {
      signal.addEventListener("abort", dispose, { once: true });
    }
  }

  function redrawGraph() {
    if (disposed) return;
    clear(graphHost);
    const filterId = itemFilter.value;
    const lots = filterId ? allLots.filter((l) => l.item_type_id === filterId) : allLots;
    const reqs = filterId ? allReqs.filter((r) => r.item_type_id === filterId) : allReqs;
    const lotIdSet = new Set(lots.map((l) => l.lot_id));
    const reqIdSet = new Set(reqs.map((r) => r.request_line_id));

    filteredLines = allLines.filter((ln) => lotIdSet.has(ln.lot_id) && reqIdSet.has(ln.request_line_id));
    const rejectedFiltered = showRejectedCheck.checked
      ? allRejected.filter((rj) => lotIdSet.has(rj.lot_id) && reqIdSet.has(rj.request_line_id))
      : [];

    const NODE_LIMIT = 14;
    const shownLots = expandedNodes ? lots : lots.slice(0, NODE_LIMIT);
    const shownReqs = expandedNodes ? reqs : reqs.slice(0, NODE_LIMIT);
    const truncated = !expandedNodes && (lots.length > NODE_LIMIT || reqs.length > NODE_LIMIT);

    const visibleCount = replayStep < 0 || disableAnimCheck.checked ? filteredLines.length : Math.min(replayStep, filteredLines.length);
    const activeLines = filteredLines.slice(0, visibleCount);
    const activeLineKeys = new Set(activeLines.map((l) => `${l.lot_id}:${l.request_line_id}`));

    const lotUsed = new Map();
    const reqUsed = new Map();
    for (const ln of activeLines) {
      lotUsed.set(ln.lot_id, (lotUsed.get(ln.lot_id) || 0) + Number(ln.quantity || 0));
      reqUsed.set(ln.request_line_id, (reqUsed.get(ln.request_line_id) || 0) + Number(ln.quantity || 0));
    }

    const svgW = 880;
    const leftX = 16;
    const leftW = 266;
    const rightX = 598;
    const rightW = 266;
    const padTop = 44;
    const cardGap = 14;
    const lineH = 16;

    const leftLayouts = [];
    let leftCursorY = padTop;
    for (const lot of shownLots) {
      const used = lotUsed.get(lot.lot_id) || 0;
      const titleLines = wrapSvgText(`Lô #${lot.lot_id} — ${tItemWithSubtype(lot.item_type_id, lot.subtype)}`, 30);
      const metaLines = [
        ...wrapSvgText(`Số lượng: ${lot.quantity} (đề xuất: ${used})`, 32),
        ...wrapSvgText(`Tình trạng: ${tCondition(lot.condition)}`, 32),
      ];
      const totalLines = titleLines.length + metaLines.length;
      const cardH = 14 + totalLines * lineH + 8;
      leftLayouts.push({ lot, used, titleLines, metaLines, y: leftCursorY, h: cardH, cy: leftCursorY + cardH / 2 });
      leftCursorY += cardH + cardGap;
    }

    const rightLayouts = [];
    let rightCursorY = padTop;
    for (const req of shownReqs) {
      const got = reqUsed.get(req.request_line_id) || 0;
      const titleLines = wrapSvgText(`Cầu #${req.request_line_id} — ${tItem(req.item_type_id)}`, 30);
      const metaLines = [
        ...wrapSvgText(`Cần: ${req.quantity} (đề xuất: ${got})`, 32),
        ...wrapSvgText(`Tối thiểu: ${tCondition(req.min_condition)}`, 32),
      ];
      const totalLines = titleLines.length + metaLines.length;
      const cardH = 14 + totalLines * lineH + 8;
      rightLayouts.push({ req, got, titleLines, metaLines, y: rightCursorY, h: cardH, cy: rightCursorY + cardH / 2 });
      rightCursorY += cardH + cardGap;
    }

    const svgH = Math.max(leftCursorY, rightCursorY, padTop + 76) + 12;

    const svg = svgEl("svg", {
      class: "bipartite-svg",
      viewBox: `0 0 ${svgW} ${svgH}`,
      role: "img",
      "aria-label": `Đồ thị hai phía ${algorithmLabel}: ${lots.length} lô cung, ${reqs.length} dòng nhu cầu, ${filteredLines.length} cạnh đề xuất`,
    });

    svg.appendChild(svgEl("text", { x: leftX, y: 24, "font-size": 13, "font-weight": 800, fill: "#30251F" }, `Lô nguồn cung (${lots.length})`));
    svg.appendChild(svgEl("text", { x: rightX, y: 24, "font-size": 13, "font-weight": 800, fill: "#30251F" }, `Dòng nhu cầu (${reqs.length})`));
    svg.appendChild(svgEl("text", { x: svgW / 2, y: 24, "text-anchor": "middle", "font-size": 12.5, "font-weight": 800, fill: "#77512F" }, `${algorithmLabel} (${visibleCount}/${filteredLines.length} cạnh)`));

    const shownLotMap = new Map();
    const shownReqMap = new Map();

    for (const item of leftLayouts) {
      const { lot, used, titleLines, metaLines, y, h, cy } = item;
      shownLotMap.set(lot.lot_id, { lot, x: leftX + leftW, y: cy });
      const g = svgEl("g");
      g.appendChild(svgEl("rect", {
        x: leftX, y, width: leftW, height: h, rx: 10,
        fill: used > 0 ? "#EBF7F0" : "#FFFFFF",
        stroke: used > 0 ? "#2E7D55" : "#D5C9BC",
        "stroke-width": used > 0 ? 2 : 1.4,
      }));
      let ty = y + 20;
      for (const tl of titleLines) {
        g.appendChild(svgEl("text", { x: leftX + 12, y: ty, "font-size": 11.5, "font-weight": 700, fill: "#30251F" }, tl));
        ty += lineH;
      }
      for (const ml of metaLines) {
        g.appendChild(svgEl("text", { x: leftX + 12, y: ty, "font-size": 10.5, fill: "#5F4E43" }, ml));
        ty += lineH;
      }
      svg.appendChild(g);
    }

    for (const item of rightLayouts) {
      const { req, got, titleLines, metaLines, y, h, cy } = item;
      shownReqMap.set(req.request_line_id, { req, x: rightX, y: cy });
      const g = svgEl("g");
      g.appendChild(svgEl("rect", {
        x: rightX, y, width: rightW, height: h, rx: 10,
        fill: got > 0 ? "#EEF5FC" : "#FFFFFF",
        stroke: got > 0 ? "#31639C" : "#D5C9BC",
        "stroke-width": got > 0 ? 2 : 1.4,
      }));
      let ty = y + 20;
      for (const tl of titleLines) {
        g.appendChild(svgEl("text", { x: rightX + 12, y: ty, "font-size": 11.5, "font-weight": 700, fill: "#30251F" }, tl));
        ty += lineH;
      }
      for (const ml of metaLines) {
        g.appendChild(svgEl("text", { x: rightX + 12, y: ty, "font-size": 10.5, fill: "#5F4E43" }, ml));
        ty += lineH;
      }
      svg.appendChild(g);
    }

    for (const rj of rejectedFiltered) {
      const a = shownLotMap.get(rj.lot_id);
      const b = shownReqMap.get(rj.request_line_id);
      if (!a || !b) continue;
      const midX = (a.x + b.x) / 2;
      const reasonVi = formatReasonForAdmin(rj.reason, { attribute: rj.attribute });
      const path = svgEl("path", {
        d: `M ${a.x} ${a.y} C ${midX} ${a.y}, ${midX} ${b.y}, ${b.x} ${b.y}`,
        fill: "none",
        stroke: "#B42318",
        "stroke-width": 1.4,
        "stroke-dasharray": "5 4",
        opacity: 0.65,
      });
      path.appendChild(svgEl("title", {}, `Bị loại: Lô #${rj.lot_id} → Cầu #${rj.request_line_id} (${reasonVi})`));
      svg.appendChild(path);
    }

    const maxQtyByItem = new Map();
    for (const ln of filteredLines) {
      const lot = shownLotMap.get(ln.lot_id)?.lot;
      const k = lot?.item_type_id || "_";
      maxQtyByItem.set(k, Math.max(maxQtyByItem.get(k) || 1, Number(ln.quantity || 1)));
    }

    for (const ln of filteredLines) {
      const a = shownLotMap.get(ln.lot_id);
      const b = shownReqMap.get(ln.request_line_id);
      if (!a || !b) continue;
      const key = `${ln.lot_id}:${ln.request_line_id}`;
      const isShown = activeLineKeys.has(key);
      const maxQ = maxQtyByItem.get(a.lot.item_type_id || "_") || 1;
      const sw = 2 + (Number(ln.quantity || 1) / maxQ) * 5;
      const midX = (a.x + b.x) / 2;
      const midY = (a.y + b.y) / 2;

      const edge = svgEl("path", {
        class: isShown ? "bipartite-edge is-active" : "bipartite-edge is-dim",
        d: `M ${a.x} ${a.y} C ${midX} ${a.y}, ${midX} ${b.y}, ${b.x} ${b.y}`,
        fill: "none",
        stroke: "#9E302A",
        "stroke-width": sw.toFixed(2),
      });
      edge.appendChild(svgEl("title", {}, `Lô #${ln.lot_id} → Cầu #${ln.request_line_id}: đề xuất ${ln.quantity}`));
      svg.appendChild(edge);

      if (isShown) {
        svg.appendChild(svgEl("rect", { x: midX - 18, y: midY - 10, width: 36, height: 20, rx: 10, fill: "#FFFDF9", stroke: "#9E302A", "stroke-width": 1.3 }));
        svg.appendChild(svgEl("text", { x: midX, y: midY + 4, "text-anchor": "middle", "font-size": 10.5, "font-weight": 800, fill: "#9E302A" }, `×${ln.quantity}`));
      }
    }

    btnPlay.disabled = disposed || filteredLines.length === 0 || replayTimer !== null || disableAnimCheck.checked;
    btnPause.disabled = replayTimer === null;
    btnStep.disabled = disposed || filteredLines.length === 0 || disableAnimCheck.checked;
    btnReplay.disabled = disposed || filteredLines.length === 0;

    graphHost.appendChild(el("div", { className: "bipartite-wrap" }, svg));

    if (truncated) {
      graphHost.appendChild(
        el(
          "div",
          { className: "inline-between sub-card" },
          el("span", { className: "small muted" }, `Hiển thị ${NODE_LIMIT} mục đầu mỗi bên (tổng ${lots.length} lô cung, ${reqs.length} dòng cầu).`),
          el("button", { type: "button", className: "btn btn-secondary btn-sm", onClick: () => { expandedNodes = true; redrawGraph(); } }, "Hiển thị tất cả"),
        ),
      );
    }

    if (filteredLines.length > 0) {
      const lotLookup = new Map(allLots.map((l) => [l.lot_id, l]));
      const reqLookup = new Map(allReqs.map((r) => [r.request_line_id, r]));
      graphHost.appendChild(
        el(
          "details",
          { className: "catalog-table-details" },
          el("summary", {}, `Bảng dữ liệu cạnh đề xuất (${filteredLines.length} dòng)`),
          el(
            "div",
            { className: "table-wrap", style: "margin-top: 8px;" },
            el(
              "table",
              { className: "data-table" },
              el("thead", {}, el("tr", {}, el("th", {}, "Lô nguồn cung"), el("th", {}, "Dòng nhu cầu"), el("th", {}, "Vật phẩm"), el("th", {}, "Số lượng đề xuất"))),
              el(
                "tbody",
                {},
                filteredLines.map((ln) => {
                  const lot = lotLookup.get(ln.lot_id);
                  const req = reqLookup.get(ln.request_line_id);
                  return el(
                    "tr",
                    {},
                    el("td", {}, el("div", { className: "meta-lines" }, el("strong", {}, `Lô #${ln.lot_id}`), lot ? el("span", { className: "small muted" }, tCondition(lot.condition)) : null)),
                    el("td", {}, el("div", { className: "meta-lines" }, el("strong", {}, `Cầu #${ln.request_line_id}`), req ? el("span", { className: "small muted" }, `Tối thiểu: ${tCondition(req.min_condition)}`) : null)),
                    el("td", {}, lot ? tItemWithSubtype(lot.item_type_id, lot.subtype) : "—"),
                    el("td", { className: "tabular-nums" }, formatNumberVN(ln.quantity)),
                  );
                }),
              ),
            ),
          ),
        ),
      );
    }

    if (rejectedFiltered.length > 0) {
      graphHost.appendChild(
        el(
          "details",
          { className: "catalog-table-details" },
          el("summary", {}, `Các cặp cùng loại chưa tương thích (${rejectedFiltered.length} cặp)`),
          el(
            "ul",
            { className: "small", style: "margin: 8px 0 0; padding-left: 20px;" },
            rejectedFiltered.map((rj) =>
              el("li", {}, `Lô #${rj.lot_id} × Cầu #${rj.request_line_id}: ${formatReasonForAdmin(rj.reason, { attribute: rj.attribute })}`),
            ),
          ),
        ),
      );
    }
  }

  function startReplay() {
    if (disposed || disableAnimCheck.checked || filteredLines.length === 0) return;
    stopReplayTimer();
    if (replayStep < 0 || replayStep >= filteredLines.length) {
      replayStep = 0;
    }
    redrawGraph();
    const intervalMs = speedSelect.value === "2" ? 450 : 900;
    replayTimer = setInterval(() => {
      if (disposed) {
        stopReplayTimer();
        return;
      }
      replayStep += 1;
      redrawGraph();
      if (replayStep >= filteredLines.length) {
        stopReplayTimer();
      }
    }, intervalMs);
    btnPlay.disabled = true;
    btnPause.disabled = false;
  }

  btnPlay.addEventListener("click", startReplay);
  btnPause.addEventListener("click", stopReplayTimer);
  btnStep.addEventListener("click", () => {
    if (disposed) return;
    stopReplayTimer();
    if (replayStep < 0 || replayStep >= filteredLines.length) replayStep = 1;
    else replayStep += 1;
    redrawGraph();
  });
  btnReplay.addEventListener("click", () => {
    if (disposed) return;
    stopReplayTimer();
    replayStep = 0;
    if (disableAnimCheck.checked) {
      replayStep = -1;
      redrawGraph();
    } else {
      startReplay();
    }
  });
  speedSelect.addEventListener("change", () => {
    if (replayTimer !== null) startReplay();
  });
  disableAnimCheck.addEventListener("change", () => {
    stopReplayTimer();
    replayStep = -1;
    redrawGraph();
  });
  itemFilter.addEventListener("change", () => {
    stopReplayTimer();
    replayStep = -1;
    redrawGraph();
  });
  showRejectedCheck.addEventListener("change", redrawGraph);

  redrawGraph();

  const root = el(
    "div",
    { className: "stack" },
    el(
      "div",
      { className: "replay-bar" },
      el(
        "div",
        { className: "inline-row" },
        el("span", { className: "replay-label-pill" }, "Phát lại kết quả đã tính"),
        btnPlay,
        btnPause,
        btnStep,
        btnReplay,
        speedSelect,
      ),
      el(
        "div",
        { className: "inline-row" },
        itemFilter,
        el("label", { className: "checkbox-row small" }, showRejectedCheck, el("span", {}, `Cặp bị loại (${allRejected.length})`)),
        el("label", { className: "checkbox-row small" }, disableAnimCheck, el("span", {}, "Tắt hiệu ứng")),
      ),
    ),
    graphHost,
  );
  root._dispose = dispose;
  root._stopReplay = stopReplayTimer;
  return root;
}

/* ==================== TAB "CÁCH 3 THUẬT TOÁN HOẠT ĐỘNG" (MINH HỌA + HOVER) ==================== */
export function renderAlgorithmExplainerTab() {
  const cards = [
    [
      "/static/v3/assets/algo-a.svg",
      "Phương án A — Thứ tự gửi trước",
      "Ưu tiên cấp đủ cho từng yêu cầu theo đúng thứ tự duyệt vào hàng chờ.",
    ],
    [
      "/static/v3/assets/algo-b.svg",
      "Phương án B — Cân bằng công bằng",
      "Chia đều nguồn cung tương thích để nhiều người nhận cùng được hỗ trợ.",
    ],
    [
      "/static/v3/assets/algo-c.svg",
      "Phương án C — Tối ưu có trọng số theo α",
      "Cân bằng giữa cấp đủ trọn phiếu (E) và lan tỏa công bằng (F) theo hệ số α.",
    ],
  ];

  return el(
    "section",
    { className: "card stack" },
    el(
      "div",
      { className: "inline-between" },
      el("h3", { style: "margin:0" }, "Cách 3 thuật toán A / B / C hoạt động"),
      el("span", { className: "badge badge-warning" }, "Minh họa nguyên lý"),
    ),
    el(
      "div",
      { className: "algo-guide-grid" },
      cards.map(([imgSrc, title, how]) =>
        el(
          "article",
          { className: "algo-guide-card" },
          el("img", { src: imgSrc, alt: title, className: "algo-card-illus", width: "180", height: "96", loading: "lazy" }),
          el("h4", { style: "margin:0; color: var(--brand);" }, title),
          el("p", { className: "small", style: "margin:0" }, how),
        ),
      ),
    ),
  );
}

/* ==================== RUN DETAIL WORKSPACE (KHÔNG CÓ CHI TIẾT KỸ THUẬT) ==================== */
export function renderRunDetailTabs({ run, ctx, signal }) {
  const cfg = ctx?.config || {};
  const snap = ctx?.snapshot || {};
  const analysis = ctx?.analysis || null;
  const alphaText = cfg.alpha !== undefined && cfg.alpha !== null ? String(cfg.alpha) : "—";
  const triggerVi = ctx?.triggered_by === "SCHEDULED" ? "Lịch chạy tự động" : "Quản trị viên chạy thủ công";

  let activeSubTab = "graph";
  let graphController = null;

  function stopGraphController() {
    if (graphController) {
      graphController.abort();
      graphController = null;
    }
  }
  if (signal && typeof signal.addEventListener === "function") {
    signal.addEventListener("abort", stopGraphController, { once: true });
  }

  const tabGraphBtn = el("button", { type: "button", role: "tab", className: "btn btn-primary btn-sm", "aria-selected": "true" }, "Đồ thị");
  const tabSupplyBtn = el("button", { type: "button", role: "tab", className: "btn btn-secondary btn-sm", "aria-selected": "false" }, "Cung – cầu");
  const tabDetailBtn = el("button", { type: "button", role: "tab", className: "btn btn-secondary btn-sm", "aria-selected": "false" }, "Chi tiết");

  const panelHost = el("div", { className: "stack" });

  function renderSubPanel() {
    stopGraphController();
    clear(panelHost);

    const tabs = [
      ["graph", tabGraphBtn],
      ["supply", tabSupplyBtn],
      ["details", tabDetailBtn],
    ];
    for (const [key, btn] of tabs) {
      const act = key === activeSubTab;
      btn.className = act ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm";
      btn.setAttribute("aria-selected", String(act));
    }

    if (activeSubTab === "graph") {
      graphController = new AbortController();
      panelHost.appendChild(
        renderBipartiteWorkspace({
          snapshot: snap,
          proposal: run.proposal,
          rejectedSameType: [],
          algorithmLabel: `Đợt #${run.id} (Phương án ${run.algorithm})`,
          signal: graphController.signal,
        }),
      );
    } else if (activeSubTab === "supply") {
      if (!analysis) {
        panelHost.appendChild(
          createAlert(
            "warning",
            "Chưa đủ bằng chứng lịch sử",
            "Đợt phân bổ này không có dữ liệu phân tích đầy đủ từ ảnh chụp gốc.",
          ),
        );
      } else {
        panelHost.appendChild(renderPerTypeSupplyDemandPanel(analysis));
      }
    } else {
      if (!analysis) {
        panelHost.appendChild(
          createAlert(
            "warning",
            "Chưa đủ bằng chứng lịch sử cho phân tích mở rộng",
            "Hệ thống giữ nguyên đề xuất đã lưu của đợt này.",
          ),
        );
      }
      panelHost.appendChild(
        renderAllocationDetailAccordions({
          snapshot: snap,
          proposal: run.proposal,
          analysis,
        }),
      );
    }
  }

  tabGraphBtn.addEventListener("click", () => {
    activeSubTab = "graph";
    renderSubPanel();
  });
  tabSupplyBtn.addEventListener("click", () => {
    activeSubTab = "supply";
    renderSubPanel();
  });
  tabDetailBtn.addEventListener("click", () => {
    activeSubTab = "details";
    renderSubPanel();
  });

  renderSubPanel();

  return el(
    "div",
    { className: "stack" },
    el(
      "div",
      { className: "viz-meta-strip" },
      el("span", { className: "viz-meta-chip" }, `Nguồn tạo: ${triggerVi}`),
      el("span", { className: "viz-meta-chip" }, `Hệ số α: ${alphaText}`),
      el("span", { className: "viz-meta-chip" }, `Ảnh chụp: ${formatDateTimeVN(snap.as_of)}`),
      el("span", { className: "viz-meta-chip" }, `${(snap.items || []).length} lô cung, ${(snap.requests || []).length} dòng cầu`),
    ),
    el("div", { className: "viz-subtabs", role: "tablist", "aria-label": "Chi tiết đợt phân bổ" }, tabGraphBtn, tabSupplyBtn, tabDetailBtn),
    panelHost,
  );
}

/* ==================== COMPARE VISUAL WORKSPACE (CLEAN, NO TECHNICAL DISCLOSURE) ==================== */
export function renderCompareVisualWorkspace({ data, alpha = null, signal = null }) {
  const classification = classifyCompareResults(data);
  const cMetaAlpha = classification.validEntriesByAlgo.get("C")?.metadata?.alpha;
  const effectiveAlpha =
    typeof alpha === "number" && Number.isFinite(alpha)
      ? alpha
      : typeof cMetaAlpha === "number" && Number.isFinite(cMetaAlpha)
        ? cMetaAlpha
        : null;

  let selectedAlgo = classification.succeeded[0] || EXPECTED_ALGOS[0];
  let activeMainTab = "real";
  let activeSubTab = "graph";
  let activeGraphController = null;
  let restoreSelectedGraph = null;

  function abortActiveGraph() {
    if (activeGraphController) {
      activeGraphController.abort();
      activeGraphController = null;
    }
  }
  if (signal && typeof signal.addEventListener === "function") {
    signal.addEventListener("abort", abortActiveGraph, { once: true });
  }

  const tabRealBtn = el("button", { type: "button", role: "tab", className: "btn btn-primary btn-sm", "aria-selected": "true" }, "Kết quả thật");
  const tabGuideBtn = el("button", { type: "button", role: "tab", className: "btn btn-secondary btn-sm", "aria-selected": "false" }, "Cách thuật toán hoạt động");

  const realPanel = el("div", { className: "stack" });
  const guidePanel = el("div", { className: "stack", hidden: true }, renderAlgorithmExplainerTab());

  const statusBanner = renderAllocationStatusBanner({
    state: classification.status,
    headline: classification.headline,
    snapshotAsOf: data?.snapshot?.as_of || null,
    errorMessage:
      classification.status === "failed"
        ? "Không hoàn thành: cả 3 phương án A, B, C đều gặp lỗi."
        : classification.status === "invalid"
          ? classification.malformedIssues[0] || "Không có kết quả hợp lệ."
          : "",
  });

  if (classification.status === "failed" || classification.status === "invalid") {
    realPanel.appendChild(statusBanner);
    if (classification.failed.length > 0) {
      realPanel.appendChild(
        el(
          "div",
          { className: "stack" },
          classification.failed.map((f) => createAlert("danger", `Phương án ${f.algorithm} thất bại`, formatApiErrorVi(f.error))),
        ),
      );
    }
    if (classification.malformedIssues.length > 0 && classification.failed.length === 0) {
      realPanel.appendChild(createAlert("danger", "Không có kết quả hợp lệ", classification.malformedIssues.join("; ")));
    }
  } else {
    const metricsTableHost = el("div", { className: "stack" });
    const algoButtons = EXPECTED_ALGOS.map((algo) =>
      el(
        "button",
        {
          type: "button",
          className: algo === selectedAlgo ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm",
          "aria-pressed": String(algo === selectedAlgo),
          dataset: { algoCode: algo },
        },
        `Phương án ${algo}`,
      ),
    );

    const subTabGraphBtn = el("button", { type: "button", role: "tab", className: "btn btn-primary btn-sm", "aria-selected": "true", dataset: { subTab: "graph" } }, "Đồ thị");
    const subTabSupplyBtn = el("button", { type: "button", role: "tab", className: "btn btn-secondary btn-sm", "aria-selected": "false", dataset: { subTab: "supply" } }, "Cung – cầu");
    const subTabDetailBtn = el("button", { type: "button", role: "tab", className: "btn btn-secondary btn-sm", "aria-selected": "false", dataset: { subTab: "details" } }, "Chi tiết");

    const subPanelHost = el("div", { className: "stack" });

    function renderSelectedView() {
      abortActiveGraph();
      clear(metricsTableHost);
      clear(subPanelHost);

      metricsTableHost.appendChild(
        renderCompareMetricsTable({
          classification,
          alpha: effectiveAlpha,
          selectedAlgo,
        }),
      );

      for (const b of algoButtons) {
        const act = b.dataset.algoCode === selectedAlgo;
        b.className = act ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm";
        b.setAttribute("aria-pressed", String(act));
      }

      const subTabs = [
        ["graph", subTabGraphBtn],
        ["supply", subTabSupplyBtn],
        ["details", subTabDetailBtn],
      ];
      for (const [key, btn] of subTabs) {
        const act = key === activeSubTab;
        btn.className = act ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm";
        btn.setAttribute("aria-selected", String(act));
      }

      const validEntry = classification.validEntriesByAlgo.get(selectedAlgo);
      const failedObj = classification.failed.find((f) => f.algorithm === selectedAlgo);

      if (!validEntry) {
        const msg = failedObj
          ? formatApiErrorVi(failedObj.error)
          : `Phản hồi không có kết quả cho Phương án ${selectedAlgo}.`;
        subPanelHost.appendChild(createAlert("warning", `Phương án ${selectedAlgo} chưa có kết quả khả dụng`, msg));
        return;
      }

      if (activeSubTab === "graph") {
        activeGraphController = new AbortController();
        subPanelHost.appendChild(
          renderBipartiteWorkspace({
            snapshot: data?.snapshot,
            proposal: validEntry.proposal,
            rejectedSameType: data?.rejected_same_type || [],
            algorithmLabel: `Phương án ${selectedAlgo}`,
            signal: activeGraphController.signal,
          }),
        );
      } else if (activeSubTab === "supply") {
        subPanelHost.appendChild(renderPerTypeSupplyDemandPanel(validEntry.analysis));
      } else {
        subPanelHost.appendChild(
          renderAllocationDetailAccordions({
            snapshot: data?.snapshot,
            proposal: validEntry.proposal,
            analysis: validEntry.analysis,
          }),
        );
      }
    }

    for (const b of algoButtons) {
      b.addEventListener("click", () => {
        selectedAlgo = b.dataset.algoCode;
        renderSelectedView();
      });
    }

    subTabGraphBtn.addEventListener("click", () => {
      activeSubTab = "graph";
      renderSelectedView();
    });
    subTabSupplyBtn.addEventListener("click", () => {
      activeSubTab = "supply";
      renderSelectedView();
    });
    subTabDetailBtn.addEventListener("click", () => {
      activeSubTab = "details";
      renderSelectedView();
    });

    realPanel.appendChild(statusBanner);
    realPanel.appendChild(metricsTableHost);
    realPanel.appendChild(
      el(
        "div",
        { className: "alloc-selector-bar inline-between" },
        el("div", { className: "inline-row", role: "group", "aria-label": "Chọn phương án phân bổ" }, algoButtons),
        el("div", { className: "viz-subtabs", role: "tablist", "aria-label": "Chế độ xem phân tích" }, subTabGraphBtn, subTabSupplyBtn, subTabDetailBtn),
      ),
    );
    realPanel.appendChild(subPanelHost);
    renderSelectedView();
    restoreSelectedGraph = renderSelectedView;
  }

  function setMainTab(next) {
    const previousTab = activeMainTab;
    activeMainTab = next;
    const isReal = next === "real";
    if (!isReal) abortActiveGraph();
    realPanel.hidden = !isReal;
    guidePanel.hidden = isReal;
    if (isReal && previousTab !== "real" && activeSubTab === "graph" && !signal?.aborted) {
      restoreSelectedGraph?.();
    }
    tabRealBtn.className = isReal ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm";
    tabRealBtn.setAttribute("aria-selected", String(isReal));
    tabGuideBtn.className = !isReal ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm";
    tabGuideBtn.setAttribute("aria-selected", String(!isReal));
  }

  tabRealBtn.addEventListener("click", () => setMainTab("real"));
  tabGuideBtn.addEventListener("click", () => setMainTab("explainer"));

  const root = el(
    "div",
    { className: "stack" },
    el("div", { className: "viz-tabs", role: "tablist", "aria-label": "Mục phân bổ" }, tabRealBtn, tabGuideBtn),
    realPanel,
    guidePanel,
  );
  root._dispose = abortActiveGraph;
  return root;
}
