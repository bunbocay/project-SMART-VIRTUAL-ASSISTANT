/**
 * Giao diện nghiệp vụ Admin (G6 + G5 + G3 + G4):
 * - Tổng quan vận hành (Snapshot items/requests, số phiếu chờ duyệt, đối soát)
 * - Duyệt phiếu Donor bắt buộc: xem ảnh bảo vệ (blob), xem AI assessment revision hiện tại, tách nhiều lô (LotIn)
 * - Duyệt ngoại lệ Recipient (NEEDS_REVIEW): xem AI assessment, duyệt vào hàng chờ hoặc từ chối
 * - Quản lý kho nguồn cung đã duyệt: xem LotOut, rút kho tự do (withdraw), khóa lô (block)
 * - Hàng chờ nhu cầu FIFO (GET /queue)
 * - Phân bổ A/B/C: Snapshot hiện hành, So sánh A/B/C chỉ đọc (GET /allocation/compare), Tạo Run (POST /allocation/runs), Lịch sử & Phê duyệt/Từ chối Run
 * - Quản lý Commitments & Hủy 4 mode (REALLOCATE, SUPPLY_WITHDRAWN, DEMAND_WITHDRAWN, BOTH_WITHDRAWN)
 * - Đối soát toàn vẹn dữ liệu chỉ đọc (GET /admin/reconciliation)
 */
import { api, ApiError } from "./api-client.js";
import { clear, clearHandoverIntent, createAlert, createModal, el, formatDateTimeVN, formatNumberVN, getHandoverIntent, parseStrictInt, prepareDurableHandoverIntent, shouldRetainUncertainIntent } from "./dom.js";
import { CANCEL_MODES, deriveCommitmentStatus, renderStatusBadge, UNIT_LABELS } from "./status.js";
import { lotBuckets } from "./lot-buckets.js";

function pageHeader(title, subtitle, actions = []) {
  return el(
    "div",
    { className: "page-header" },
    el("div", {}, el("h1", {}, title), subtitle ? el("p", { className: "muted prose-limit", style: "margin:0" }, subtitle) : null),
    actions.length ? el("div", { className: "page-header-actions" }, actions) : null,
  );
}

/* ==================== 1. ADMIN DASHBOARD ==================== */
function renderAdminDashboard({ signal }) {
  const kpiHost = el("div", { className: "grid-4" });
  const reconHost = el("section", { className: "card stack" }, el("h2", {}, "Trạng thái đối soát dữ liệu"), el("p", { className: "muted", role: "status" }, "Đang kiểm tra..."));

  Promise.all([
    api.getSnapshot({ signal }),
    api.listAdminDonationReviews({ signal }),
    api.listAdminRequestReviews({ signal }),
    api.getReconciliation({ signal }),
  ])
    .then(([snap, donorReviews, reqReviews, recon]) => {
      const items = Array.isArray(snap?.items) ? snap.items : [];
      const requests = Array.isArray(snap?.requests) ? snap.requests : [];
      const dCount = Array.isArray(donorReviews) ? donorReviews.length : 0;
      const rCount = Array.isArray(reqReviews) ? reqReviews.length : 0;

      clear(kpiHost);
      [
        ["Lô nguồn cung khả dụng", items.length, `Chụp lúc ${formatDateTimeVN(snap?.as_of)}`],
        ["Dòng nhu cầu trong hàng chờ", requests.length, "Các dòng APPROVED còn thiếu > 0"],
        ["Phiếu Donor chờ kiểm định", dCount, "Cần Admin duyệt trước khi nhập kho"],
        ["Phiếu Recipient ngoại lệ", rCount, "Các phiếu NEEDS_REVIEW cần xét duyệt"],
      ].forEach(([label, val, note]) => {
        kpiHost.appendChild(
          el(
            "article",
            { className: "card kpi-card" },
            el("div", { className: "kpi-label" }, label),
            el("div", { className: "kpi-value tabular-nums" }, formatNumberVN(val)),
            el("div", { className: "kpi-note" }, note),
          ),
        );
      });

      clear(reconHost);
      reconHost.appendChild(el("h2", {}, "Trạng thái đối soát dữ liệu (GET /api/v3/admin/reconciliation)"));
      const issues = Array.isArray(recon?.issues) ? recon.issues : [];
      reconHost.appendChild(
        createAlert(
          recon?.ok ? "success" : "warning",
          recon?.ok
            ? `Hệ thống toàn vẹn (Schema v${recon?.schema_version ?? 3} · 0 sai lệch)`
            : `Phát hiện ${issues.length} cảnh báo đối soát (Schema v${recon?.schema_version ?? 3})`,
          recon?.ok
            ? "Các bất biến số dư lô, nhu cầu, cam kết và sổ cái token đang khớp."
            : issues.join(" | "),
        ),
      );
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(reconHost);
      reconHost.appendChild(createAlert("danger", "Không tải được tổng quan vận hành", err?.message || "Lỗi kết nối."));
    });

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Tổng quan vận hành & điều phối (Admin)",
      "Giám sát nguồn cung ảo đã duyệt, hàng chờ nhu cầu, xét duyệt hồ sơ và điều phối phân bổ A/B/C.",
      [
        el("a", { className: "btn btn-primary", href: "#/admin/allocation" }, "So sánh & Phân bổ A/B/C"),
        el("a", { className: "btn btn-secondary", href: "#/admin/donations" }, "Duyệt phiếu Donor"),
      ],
    ),
    kpiHost,
    reconHost,
  );
}

/* ==================== 2. ADMIN DONOR REVIEWS (G6 + G3) ==================== */
function renderAdminDonationsReview({ signal }) {
  const bannerBox = el("div", { className: "stack" });
  const listHost = el("div", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải hàng chờ duyệt Donor..."));
  const activeBlobUrls = [];

  if (signal) {
    signal.addEventListener("abort", () => {
      while (activeBlobUrls.length) URL.revokeObjectURL(activeBlobUrls.pop());
    }, { once: true });
  }

  async function loadReviews() {
    while (activeBlobUrls.length) URL.revokeObjectURL(activeBlobUrls.pop());
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải hàng chờ duyệt Donor..."));

    try {
      const forms = await api.listAdminDonationReviews({ signal });
      clear(listHost);
      const list = Array.isArray(forms) ? forms : [];
      if (list.length === 0) {
        listHost.appendChild(el("div", { className: "empty-state" }, "Không có phiếu Donor nào đang chờ xét duyệt."));
        return;
      }

      for (const form of list) {
        const isReviewable = form.status === "PENDING_REVIEW";
        const assessmentBox = el("div", { className: "sub-card small" }, "Đang tải đánh giá AI của revision hiện tại...");
        let aiStatus = "UNAVAILABLE";

        api
          .getReviewAssessment("donations", form.id, { signal })
          .then((res) => {
            if (res?.revision !== form.revision) {
              assessmentBox.textContent = "Revision phiếu đã thay đổi. Vui lòng tải lại danh sách.";
              return;
            }
            const a = res?.assessment;
            aiStatus = a?.status || "UNAVAILABLE";
            if (!a) {
              assessmentBox.textContent = "Chưa có bản ghi đánh giá AI cho revision hiện tại.";
              return;
            }
            clear(assessmentBox);
            assessmentBox.appendChild(
              el(
                "div",
                { className: "inline-row" },
                renderStatusBadge("ai_assessment", a.status),
                el("strong", {}, `${res.provider || "provider"} / ${res.model || "model"}`),
                el("span", {}, a.summary),
              ),
            );
            if (Array.isArray(a.flags) && a.flags.length > 0) {
              assessmentBox.appendChild(
                el("div", { className: "small", style: "margin-top: 4px; color: var(--warning); font-weight: 600;" }, `Flags: ${a.flags.join(", ")}`),
              );
            }
          })
          .catch((err) => {
            if (err instanceof ApiError && err.code === "ABORTED") return;
            assessmentBox.textContent = `Không tải được đánh giá AI: ${err?.message || "Lỗi"}`;
          });

        const lineLotGroups = new Map();
        const lineRows = (form.lines || []).map((line) => {
          const lotsContainer = el("div", { className: "stack" });
          const rowsList = [];
          lineLotGroups.set(line.id, { line, rowsList });

          function addLotSlice(defaultQty) {
            const qtyInput = el("input", {
              type: "number",
              className: "input input-sm",
              min: "0",
              max: String(line.quantity),
              value: String(defaultQty),
              style: "width: 100px;",
              "aria-label": `Số lượng lô dòng ${line.id}`,
              disabled: !isReviewable || line.condition === "UNUSABLE",
            });
            const row = el(
              "div",
              { className: "inline-row" },
              qtyInput,
              el("span", { className: "small muted" }, `${line.condition} (khớp nguyên bản dòng nguồn)`),
            );
            const entry = { qtyInput };
            if (isReviewable && rowsList.length > 0) {
              const delBtn = el(
                "button",
                {
                  type: "button",
                  className: "btn btn-secondary btn-sm",
                  onClick: () => {
                    const idx = rowsList.indexOf(entry);
                    if (idx >= 0) rowsList.splice(idx, 1);
                    row.remove();
                  },
                },
                "Xóa lô",
              );
              row.appendChild(delBtn);
            }
            rowsList.push(entry);
            lotsContainer.appendChild(row);
          }

          addLotSlice(line.condition === "UNUSABLE" ? 0 : line.quantity);
          if (isReviewable && line.condition !== "UNUSABLE") {
            lotsContainer.appendChild(
              el(
                "button",
                {
                  type: "button",
                  className: "btn btn-secondary btn-sm",
                  onClick: () => addLotSlice(0),
                },
                "+ Tách thêm lô",
              ),
            );
          }

          const imgCell = el("td", {}, el("div", { className: "small muted" }, `${(line.image_ids || []).length} ảnh · rev ${form.revision}`));
          for (const imgId of line.image_ids || []) {
            const previewSlot = el("div", { style: "margin-top: 6px;" });
            const viewBtn = el(
              "button",
              {
                type: "button",
                className: "btn btn-secondary btn-sm",
                onClick: async () => {
                  viewBtn.disabled = true;
                  previewSlot.textContent = "Đang tải ảnh...";
                  try {
                    const blob = await api.getDonationImageBlob(form.id, line.id, imgId, { signal });
                    const url = URL.createObjectURL(blob);
                    activeBlobUrls.push(url);
                    clear(previewSlot);
                    const imgEl = el("img", { src: url, alt: `Minh chứng #${imgId}`, style: "max-width: 160px; max-height: 140px; border-radius: 6px;" });
                    imgEl.addEventListener("load", () => URL.revokeObjectURL(url), { once: true });
                    imgEl.addEventListener("error", () => URL.revokeObjectURL(url), { once: true });
                    previewSlot.appendChild(imgEl);
                  } catch (err) {
                    previewSlot.textContent = `Lỗi ảnh #${imgId}: ${err?.message || "HTTP error"}`;
                  } finally {
                    viewBtn.disabled = false;
                  }
                },
              },
              `Xem ảnh #${imgId}`,
            );
            imgCell.appendChild(viewBtn);
            imgCell.appendChild(previewSlot);
          }

          return el(
            "tr",
            {},
            el("td", {}, `#${line.line_order} (ID ${line.id})`),
            el("td", {}, el("strong", {}, line.item_type_id), el("div", { className: "small muted" }, `Subtype: ${line.subtype}`)),
            el("td", { className: "small" }, `${JSON.stringify(line.attributes || {})}${line.expiry_date ? ` · HSD: ${line.expiry_date}` : ""}`),
            el("td", {}, `${line.quantity} (${line.condition})`),
            el("td", {}, lotsContainer),
            imgCell,
          );
        });

        const reasonInput = el("input", {
          type: "text",
          className: "input",
          placeholder: "Nhập lý do xét duyệt / ghi chú kiểm định (bắt buộc nếu từ chối hoặc yêu cầu bổ sung)...",
          style: "flex: 1 1 320px;",
        });

        async function handleDecision(decision) {
          clear(bannerBox);
          const trimmed = reasonInput.value.trim();
          if ((decision === "NEEDS_REVIEW" || decision === "REJECTED") && !trimmed) {
            bannerBox.appendChild(createAlert("danger", null, "Vui lòng nhập lý do trước khi từ chối hoặc yêu cầu bổ sung."));
            reasonInput.focus();
            return;
          }
          if (decision === "APPROVED" && aiStatus === "UNAVAILABLE" && !trimmed) {
            bannerBox.appendChild(createAlert("danger", "Thiếu lý do kiểm định thủ công", "AI đang ở trạng thái UNAVAILABLE: Admin bắt buộc nhập lý do kiểm định trước khi phê duyệt."));
            reasonInput.focus();
            return;
          }

          const lots = [];
          if (decision === "APPROVED") {
            for (const { line, rowsList } of lineLotGroups.values()) {
              let sum = 0;
              for (const { qtyInput } of rowsList) {
                let q = 0;
                if (qtyInput.value.trim() !== "") {
                  try {
                    q = parseStrictInt(qtyInput.value, { min: 0, max: line.quantity, fieldName: `Số lượng lô dòng #${line.line_order}` });
                  } catch (valErr) {
                    bannerBox.appendChild(createAlert("danger", null, valErr.message));
                    return;
                  }
                }
                if (q > 0) {
                  sum += q;
                  lots.push({
                    donation_line_id: line.id,
                    item_type_id: line.item_type_id,
                    subtype: line.subtype,
                    attributes: line.attributes,
                    quantity: q,
                    condition: line.condition,
                    expiry_date: line.expiry_date,
                  });
                }
              }
              if (sum > line.quantity) {
                bannerBox.appendChild(
                  createAlert("danger", null, `Dòng #${line.line_order}: tổng số lượng các lô (${sum}) vượt quá khai báo (${line.quantity}).`),
                );
                return;
              }
            }
            if (lots.length === 0) {
              bannerBox.appendChild(createAlert("danger", null, "Cần ít nhất một lô có số lượng > 0 để duyệt nhập kho."));
              return;
            }
          }

          createModal({
            title: `Xác nhận ${decision} phiếu Donor #${form.id}?`,
            confirmLabel: `Xác nhận ${decision}`,
            confirmClass: decision === "REJECTED" ? "btn-danger" : "btn-primary",
            bodyNode: el(
              "p",
              { style: "margin:0" },
              decision === "APPROVED"
                ? `Hệ thống sẽ phê duyệt phiếu #${form.id} (revision ${form.revision}) và tạo nguyên tử ${lots.length} lô nguồn cung khả dụng.`
                : `Hệ thống sẽ chuyển phiếu #${form.id} sang ${decision} và không tạo lô nguồn cung.`,
            ),
            onConfirm: async ({ close }) => {
              await api.reviewDonation(
                form.id,
                {
                  decision,
                  revision: form.revision,
                  reason: reasonInput.value,
                  lots,
                },
                { signal },
              );
              close();
              clear(bannerBox);
              bannerBox.appendChild(createAlert("success", null, `Đã cập nhật phiếu Donor #${form.id} → ${decision}.`));
              await loadReviews();
            },
          });
        }

        const actionBar = isReviewable
          ? el(
              "div",
              { className: "inline-row" },
              reasonInput,
              el("button", { type: "button", className: "btn btn-primary", onClick: () => handleDecision("APPROVED") }, "Duyệt & Tạo lô kho"),
              el("button", { type: "button", className: "btn btn-secondary", onClick: () => handleDecision("NEEDS_REVIEW") }, "Yêu cầu bổ sung"),
              el("button", { type: "button", className: "btn btn-danger", onClick: () => handleDecision("REJECTED") }, "Từ chối"),
            )
          : el("p", { className: "small muted", style: "margin:0" }, `Phiếu ở trạng thái ${form.status} — chờ Donor chỉnh sửa và gửi revision mới.`);

        listHost.appendChild(
          el(
            "section",
            { className: "card stack" },
            el("div", { className: "inline-between" }, el("h2", { style: "margin:0" }, `Phiếu Donor #${form.id} · Revision ${form.revision}`), renderStatusBadge("donor_form", form.status)),
            assessmentBox,
            el(
              "div",
              { className: "table-wrap" },
              el(
                "table",
                { className: "data-table" },
                el("thead", {}, el("tr", {}, el("th", {}, "Dòng"), el("th", {}, "Vật phẩm"), el("th", {}, "Thuộc tính / HSD"), el("th", {}, "Khai báo"), el("th", {}, "Phân lô duyệt"), el("th", {}, "Ảnh minh chứng"))),
                el("tbody", {}, lineRows),
              ),
            ),
            actionBar,
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được danh sách duyệt Donor", err?.message || "Lỗi kết nối."));
    }
  }

  loadReviews();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Duyệt phiếu quyên góp (Admin)",
      "Kiểm tra ảnh minh chứng theo đúng revision hiện tại, đối chiếu đánh giá AI và phân lô nguồn cung hợp lệ.",
    ),
    bannerBox,
    listHost,
  );
}

/* ==================== 3. ADMIN RECIPIENT EXCEPTION REVIEWS (G6 + G4) ==================== */
function renderAdminRequestsReview({ signal }) {
  const bannerBox = el("div", { className: "stack" });
  const listHost = el("div", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải phiếu ngoại lệ..."));

  async function loadReviews() {
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải phiếu ngoại lệ..."));
    try {
      const forms = await api.listAdminRequestReviews({ signal });
      clear(listHost);
      const list = Array.isArray(forms) ? forms : [];
      if (list.length === 0) {
        listHost.appendChild(el("div", { className: "empty-state" }, "Không có phiếu Recipient nào đang chờ duyệt ngoại lệ."));
        return;
      }

      for (const form of list) {
        const assessmentBox = el("div", { className: "sub-card small" }, "Đang tải đánh giá AI của revision hiện tại...");
        let aiStatus = "UNAVAILABLE";
        api
          .getReviewAssessment("requests", form.id, { signal })
          .then((res) => {
            if (res?.revision !== form.revision) {
              assessmentBox.textContent = "Revision phiếu đã thay đổi. Vui lòng tải lại danh sách.";
              return;
            }
            const a = res?.assessment;
            aiStatus = a?.status || "UNAVAILABLE";
            if (!a) {
              assessmentBox.textContent = "Không có đánh giá AI cho revision hiện tại.";
              return;
            }
            clear(assessmentBox);
            assessmentBox.appendChild(
              el(
                "div",
                { className: "inline-row" },
                renderStatusBadge("ai_assessment", a.status),
                el("strong", {}, `${res.provider || "provider"} / ${res.model || "model"} (rev ${res.revision})`),
                el("span", {}, a.summary),
              ),
            );
            if (Array.isArray(a.flags) && a.flags.length) {
              assessmentBox.appendChild(el("div", { className: "small", style: "color:var(--warning);font-weight:600;" }, `Flags: ${a.flags.join(", ")}`));
            }
          })
          .catch(() => {
            assessmentBox.textContent = "Không tải được bản ghi đánh giá AI.";
          });

        const reasonInput = el("input", {
          type: "text",
          className: "input",
          placeholder: "Lý do duyệt ngoại lệ hoặc từ chối (bắt buộc khi từ chối / AI UNAVAILABLE)...",
          style: "flex: 1 1 320px;",
        });

        async function submitDecision(decision) {
          clear(bannerBox);
          const trimmed = reasonInput.value.trim();
          if ((decision === "REJECTED" || decision === "NEEDS_REVIEW") && !trimmed) {
            bannerBox.appendChild(createAlert("danger", null, "Vui lòng nhập lý do trước khi từ chối hoặc yêu cầu sửa."));
            reasonInput.focus();
            return;
          }
          if (decision === "APPROVED" && aiStatus === "UNAVAILABLE" && !trimmed) {
            bannerBox.appendChild(createAlert("danger", "Thiếu lý do kiểm định thủ công", "AI đang ở trạng thái UNAVAILABLE: Admin bắt buộc nhập lý do trước khi duyệt ngoại lệ."));
            reasonInput.focus();
            return;
          }
          createModal({
            title: `Xác nhận ${decision} yêu cầu #${form.id}?`,
            confirmLabel: `Xác nhận ${decision}`,
            confirmClass: decision === "REJECTED" ? "btn-danger" : "btn-primary",
            bodyNode: el(
              "p",
              { style: "margin:0" },
              decision === "APPROVED"
                ? "Hệ thống sẽ kiểm tra lại toàn bộ hard rules và hạn mức token trước khi đưa phiếu vào hàng chờ phân bổ."
                : "Hệ thống sẽ giữ nguyên trạng thái hoặc từ chối phiếu và giải phóng token tạm giữ theo quy tắc G4.",
            ),
            onConfirm: async ({ close }) => {
              await api.reviewRequest(
                form.id,
                { decision, revision: form.revision, reason: reasonInput.value },
                { signal },
              );
              close();
              clear(bannerBox);
              bannerBox.appendChild(createAlert("success", null, `Đã xử lý yêu cầu #${form.id} → ${decision}.`));
              await loadReviews();
            },
          });
        }

        const lineRows = (form.lines || []).map((l) =>
          el(
            "tr",
            {},
            el("td", {}, `#${l.line_order}`),
            el("td", {}, el("strong", {}, l.item_type_id), el("div", { className: "small muted" }, `Subtype: ${l.subtype || "Bất kỳ"}`)),
            el("td", { className: "tabular-nums" }, formatNumberVN(l.quantity)),
            el("td", {}, renderStatusBadge("condition", l.min_condition)),
            el("td", { className: "tabular-nums" }, `${l.token_cost} token/đv`),
            el("td", { className: "small" }, JSON.stringify(l.requirements || {})),
          ),
        );

        listHost.appendChild(
          el(
            "section",
            { className: "card stack" },
            el("div", { className: "inline-between" }, el("h2", { style: "margin:0" }, `Yêu cầu #${form.id} · Revision ${form.revision}`), renderStatusBadge("recipient_form", form.status)),
            el("p", { style: "margin:0" }, el("strong", {}, "Mục đích sử dụng: "), form.purpose),
            assessmentBox,
            el(
              "div",
              { className: "table-wrap" },
              el(
                "table",
                { className: "data-table" },
                el("thead", {}, el("tr", {}, el("th", {}, "Dòng"), el("th", {}, "Vật phẩm"), el("th", {}, "SL"), el("th", {}, "Tình trạng tối thiểu"), el("th", {}, "Chi phí"), el("th", {}, "Yêu cầu thuộc tính"))),
                el("tbody", {}, lineRows),
              ),
            ),
            el(
              "div",
              { className: "inline-row" },
              reasonInput,
              el("button", { type: "button", className: "btn btn-primary", onClick: () => submitDecision("APPROVED") }, "Duyệt vào hàng chờ"),
              el("button", { type: "button", className: "btn btn-danger", onClick: () => submitDecision("REJECTED") }, "Từ chối & Nhả token"),
            ),
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được danh sách ngoại lệ", err?.message || "Lỗi kết nối."));
    }
  }

  loadReviews();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Duyệt nhu cầu ngoại lệ (NEEDS_REVIEW)",
      "Chỉ xử lý các phiếu có cảnh báo AI hoặc AI tạm gián đoạn; backend luôn kiểm tra lại hard rules và hạn mức token.",
    ),
    bannerBox,
    listHost,
  );
}

/* ==================== 4. ADMIN INVENTORY MANAGEMENT (G3) ==================== */
/** G3-05: hiển thị đủ các bucket của lô; cảnh báo khi số liệu không khớp. */
function renderLotBuckets(lot) {
  const b = lotBuckets(lot);
  const children = [
    `Duyệt: ${b.approved} · Rút: ${b.withdrawn} · Giữ: ${b.reserved} · Giao: ${b.delivered} · `,
    el("strong", {}, `Khả dụng: ${b.available}`),
  ];
  if (b.blocked > 0) children.push(` · Khóa/không đủ điều kiện: ${b.blocked}`);
  if (!b.consistent) children.push(el("div", { className: "small", role: "alert" }, "Số liệu lô không khớp, cần đối soát."));
  return el("td", { className: "tabular-nums" }, ...children);
}

function renderAdminInventory({ signal }) {
  const bannerBox = el("div", { className: "stack" });
  const listHost = el("section", { className: "card stack" }, el("p", { className: "muted", role: "status" }, "Đang tải danh sách lô kho..."));

  async function loadLots() {
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải danh sách lô kho..."));
    try {
      const lots = await api.listInventory({ signal });
      clear(listHost);
      const list = Array.isArray(lots) ? lots : [];
      if (list.length === 0) {
        listHost.appendChild(el("div", { className: "empty-state" }, "Kho nguồn cung hiện chưa có lô nào được duyệt."));
        return;
      }

      const tbody = el(
        "tbody",
        {},
        list.map((lot) => {
          const canWithdraw = lot.status === "AVAILABLE" && Number(lot.available_quantity || 0) > 0;
          const canBlock = lot.status === "AVAILABLE";

          const btnWithdraw = el(
            "button",
            {
              type: "button",
              className: "btn btn-secondary btn-sm",
              disabled: !canWithdraw,
              onClick: () => {
                const qtyInput = el("input", {
                  type: "number",
                  className: "input",
                  min: "1",
                  max: String(lot.available_quantity),
                  value: "1",
                });
                const reasonInput = el("input", {
                  type: "text",
                  className: "input",
                  maxlength: "500",
                  placeholder: "Nhập lý do rút kho tự do (bắt buộc)...",
                });
                createModal({
                  title: `Rút kho tự do — Lô #${lot.id} (${lot.item_type_id})`,
                  confirmLabel: "Xác nhận rút kho",
                  bodyNode: el(
                    "div",
                    { className: "stack" },
                    el("p", { style: "margin:0" }, `Chỉ có thể rút phần khả dụng chưa giữ chỗ (tối đa ${formatNumberVN(lot.available_quantity)} đơn vị).`),
                    el("div", { className: "field" }, el("label", { className: "field-label" }, "Số lượng rút *"), qtyInput),
                    el("div", { className: "field" }, el("label", { className: "field-label" }, "Lý do rút kho *"), reasonInput),
                  ),
                  onConfirm: async ({ close, setError }) => {
                    let q;
                    try {
                      q = parseStrictInt(qtyInput.value, { min: 1, max: lot.available_quantity, fieldName: "Số lượng rút" });
                    } catch (valErr) {
                      setError(valErr.message);
                      return;
                    }
                    const reason = reasonInput.value.trim();
                    if (!reason) {
                      setError("Vui lòng nhập lý do rút kho.");
                      return;
                    }
                    await api.withdrawLot(lot.id, { quantity: q, reason }, { signal });
                    close();
                    clear(bannerBox);
                    bannerBox.appendChild(createAlert("success", null, `Đã rút ${q} đơn vị từ lô #${lot.id}.`));
                    await loadLots();
                  },
                });
              },
            },
            "Rút kho",
          );

          const btnBlock = el(
            "button",
            {
              type: "button",
              className: "btn btn-danger btn-sm",
              disabled: !canBlock,
              onClick: () => {
                const reasonInput = el("input", {
                  type: "text",
                  className: "input",
                  maxlength: "500",
                  placeholder: "Nhập lý do khóa lô nguồn cung (bắt buộc)...",
                });
                createModal({
                  title: `Khóa lô nguồn cung #${lot.id}?`,
                  confirmLabel: "Xác nhận khóa lô",
                  confirmClass: "btn-danger",
                  bodyNode: el(
                    "div",
                    { className: "stack" },
                    el("p", { style: "margin:0" }, "Lô bị khóa sẽ không được đưa vào các đợt đề xuất phân bổ mới."),
                    el("div", { className: "field" }, el("label", { className: "field-label" }, "Lý do khóa lô *"), reasonInput),
                  ),
                  onConfirm: async ({ close, setError }) => {
                    const reason = reasonInput.value.trim();
                    if (!reason) {
                      setError("Vui lòng nhập lý do khóa lô.");
                      return;
                    }
                    await api.blockLot(lot.id, { reason }, { signal });
                    close();
                    clear(bannerBox);
                    bannerBox.appendChild(createAlert("warning", null, `Đã khóa lô #${lot.id}.`));
                    await loadLots();
                  },
                });
              },
            },
            "Khóa lô",
          );

          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${lot.id}`), el("div", { className: "small muted" }, `Line #${lot.donation_line_id}`)),
            el("td", {}, el("strong", {}, lot.item_type_id), el("div", { className: "small muted" }, `${lot.subtype} · ${lot.condition}${lot.expiry_date ? ` · HSD ${lot.expiry_date}` : ""}`)),
            renderLotBuckets(lot),
            el("td", {}, renderStatusBadge("lot", lot.status)),
            el(
              "td",
              {},
              el(
                "div",
                { className: "inline-row" },
                el(
                  "button",
                  {
                    type: "button",
                    className: "btn btn-secondary btn-sm",
                    onClick: async () => {
                      clear(bannerBox);
                      try {
                        const d = await api.getLot(lot.id, { signal });
                        bannerBox.appendChild(
                          createAlert(
                            "info",
                            `Chi tiết Lô #${d.id} (Nguồn donation_line #${d.donation_line_id})`,
                            `${d.item_type_id} (${d.subtype}) · Tình trạng: ${d.condition} · Thuộc tính: ${JSON.stringify(d.attributes || {})} · Duyệt: ${d.approved_quantity}, Rút: ${d.withdrawn_quantity}, Giữ: ${d.reserved_quantity}, Đã giao: ${d.delivered_quantity}, Khả dụng: ${d.available_quantity} · Cập nhật: ${formatDateTimeVN(d.updated_at)}`,
                          ),
                        );
                      } catch (err) {
                        bannerBox.appendChild(createAlert("danger", null, err?.message || "Không tải được chi tiết lô."));
                      }
                    },
                  },
                  "Chi tiết",
                ),
                btnWithdraw,
                btnBlock,
              ),
            ),
          );
        }),
      );

      listHost.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("caption", {}, `Kho nguồn cung ảo đã duyệt (${formatNumberVN(list.length)} lô)`),
            el("thead", {}, el("tr", {}, el("th", {}, "Mã lô"), el("th", {}, "Vật phẩm"), el("th", {}, "Cân đối số lượng"), el("th", {}, "Trạng thái"), el("th", {}, "Thao tác"))),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được kho nguồn cung", err?.message || "Lỗi kết nối."));
    }
  }

  loadLots();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Kho nguồn cung đã duyệt (Admin)",
      "Chỉ hiển thị các lô đã được Quản trị viên phê duyệt. Thao tác rút kho chỉ áp dụng trên phần khả dụng chưa giữ chỗ.",
    ),
    bannerBox,
    listHost,
  );
}

/* ==================== 5. ADMIN QUEUE (G4) ==================== */
function renderAdminQueue({ signal }) {
  const listHost = el("section", { className: "card stack" }, el("p", { className: "muted", role: "status" }, "Đang tải hàng chờ nhu cầu..."));

  api
    .listQueue({ signal })
    .then((items) => {
      clear(listHost);
      const list = Array.isArray(items) ? items : [];
      if (list.length === 0) {
        listHost.appendChild(el("div", { className: "empty-state" }, "Hàng chờ nhu cầu hiện đang trống."));
        return;
      }

      const tbody = el(
        "tbody",
        {},
        list.map((q) =>
          el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `YC #${q.request_id}`), el("div", { className: "small muted" }, `Dòng ${q.line_order} (ID #${q.request_line_id})`)),
            el("td", {}, formatDateTimeVN(q.approved_at)),
            el("td", {}, el("strong", {}, q.item_type_id), el("div", { className: "small muted" }, `Subtype: ${q.subtype || "Bất kỳ"}`)),
            el("td", {}, renderStatusBadge("condition", q.min_condition)),
            el("td", { className: "tabular-nums" }, formatNumberVN(q.quantity)),
            el("td", { className: "small" }, JSON.stringify(q.requirements || {})),
          ),
        ),
      );

      listHost.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("caption", {}, `Hàng chờ nhu cầu hợp lệ (thứ tự FIFO theo approved_at · ${formatNumberVN(list.length)} dòng)`),
            el("thead", {}, el("tr", {}, el("th", {}, "Phiếu / Dòng"), el("th", {}, "Thời điểm duyệt"), el("th", {}, "Vật phẩm"), el("th", {}, "Tối thiểu"), el("th", {}, "Còn thiếu"), el("th", {}, "Yêu cầu thuộc tính"))),
            tbody,
          ),
        ),
      );
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được hàng chờ", err?.message || "Lỗi kết nối."));
    });

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Hàng chờ nhu cầu (FIFO Queue)",
      "Danh sách các dòng nhu cầu đã được phê duyệt và còn số lượng thiếu chờ phân bổ.",
    ),
    listHost,
  );
}

/* ==================== 6. ADMIN ALLOCATION A/B/C COMPARE, RUNS & DECISION (G5 + G6) ==================== */
function renderAdminAllocation({ signal }) {
  const bannerBox = el("div", { className: "stack" });
  const compareOutput = el("div", { className: "stack" });
  const runsHost = el("div", { className: "stack" });

  const alphaInput = el("input", {
    id: "alloc-alpha",
    type: "number",
    className: "input",
    min: "0",
    max: "1",
    step: "0.05",
    value: "0.5",
    style: "width: 110px;",
  });

  const algoSelect = el(
    "select",
    { id: "alloc-algo", className: "select", style: "width: 240px;" },
    el("option", { value: "A" }, "A — FIFO Greedy"),
    el("option", { value: "B" }, "B — Constraint-Aware Fair Greedy"),
    el("option", { value: "C" }, "C — MILP Weighted (J = αE + (1-α)F)"),
  );

  const runAlphaInput = el("input", {
    id: "run-alpha",
    type: "number",
    className: "input",
    min: "0",
    max: "1",
    step: "0.05",
    value: "0.5",
    disabled: true,
    style: "width: 110px;",
  });

  algoSelect.addEventListener("change", () => {
    runAlphaInput.disabled = algoSelect.value !== "C";
  });

  const btnCompare = el("button", { type: "button", className: "btn btn-earth" }, "So sánh A / B / C (Chỉ đọc)");
  const btnCreateRun = el("button", { type: "button", className: "btn btn-primary" }, "Tạo đề xuất (PROPOSED Run)");

  btnCompare.addEventListener("click", async () => {
    clear(bannerBox);
    clear(compareOutput);
    const alpha = Number(alphaInput.value);
    if (!Number.isFinite(alpha) || alpha < 0 || alpha > 1) {
      bannerBox.appendChild(createAlert("danger", null, "Tham số α phải nằm trong đoạn [0, 1]."));
      return;
    }

    btnCompare.disabled = true;
    btnCompare.textContent = "Đang chạy so sánh...";
    try {
      const data = await api.compareAllocation(alpha, { signal });
      clear(compareOutput);

      const results = Array.isArray(data?.results) ? data.results : [];
      const summaryRows = results.map((entry) => {
        const m = entry.proposal?.metrics || {};
        const fmt = (v) => (typeof v === "number" && Number.isFinite(v) ? v.toFixed(4) : "—");
        return el(
          "tr",
          {},
          el("td", {}, el("strong", {}, `Phương án ${entry.algorithm}`)),
          el("td", { className: "tabular-nums" }, fmt(m.E)),
          el("td", { className: "tabular-nums" }, fmt(m.F)),
          el("td", { className: "tabular-nums" }, fmt(m.G)),
          el("td", { className: "tabular-nums" }, entry.algorithm === "C" ? fmt(m.J) : "—"),
          el("td", { className: "tabular-nums" }, formatNumberVN(entry.proposal?.lines?.length || 0)),
          el("td", {}, entry.error || entry.metadata?.solver_status || "Hoàn tất"),
        );
      });

      compareOutput.appendChild(
        createAlert(
          "info",
          `Kết quả benchmark chỉ đọc (Snapshot ${formatDateTimeVN(data?.snapshot?.as_of)})`,
          "Chế độ so sánh không giữ kho và không tạo cam kết. Để phê duyệt chính thức, hãy tạo Run đề xuất ở mục bên dưới.",
        ),
      );

      compareOutput.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("caption", {}, `Bảng đối chiếu chỉ số A / B / C (α = ${alpha} áp dụng cho C)`),
            el(
              "thead",
              {},
              el("tr", {}, el("th", {}, "Thuật toán"), el("th", {}, "E (Đáp ứng đủ)"), el("th", {}, "F (Công bằng U)"), el("th", {}, "G (TB lấp đầy)"), el("th", {}, "J (Mục tiêu C)"), el("th", {}, "Số dòng"), el("th", {}, "Trạng thái solver"))),
            el("tbody", {}, summaryRows),
          ),
        ),
      );

      for (const entry of results) {
        if (entry.error) {
          compareOutput.appendChild(createAlert("warning", `Phương án ${entry.algorithm} gặp lỗi`, entry.error));
          continue;
        }
        const perTypeEntries = Object.entries(entry.analysis?.per_type || {});
        const typeRows = perTypeEntries.map(([id, v]) =>
          el(
            "tr",
            {},
            el("td", {}, `${v.name} (${id})`),
            el("td", {}, UNIT_LABELS[v.unit] || v.unit),
            el("td", { className: "tabular-nums" }, formatNumberVN(v.supply)),
            el("td", { className: "tabular-nums" }, formatNumberVN(v.demand)),
            el("td", { className: "tabular-nums" }, formatNumberVN(v.allocated)),
            el("td", { className: "tabular-nums" }, formatNumberVN(v.shortage)),
          ),
        );

        compareOutput.appendChild(
          el(
            "details",
            { className: "sub-card" },
            el("summary", { style: "cursor:pointer; font-weight:700;" }, `Chi tiết phân bổ theo loại vật phẩm — Phương án ${entry.algorithm}`),
            typeRows.length
              ? el(
                  "div",
                  { className: "table-wrap", style: "margin-top: 10px;" },
                  el(
                    "table",
                    { className: "data-table" },
                    el("thead", {}, el("tr", {}, el("th", {}, "Vật phẩm"), el("th", {}, "Đơn vị"), el("th", {}, "Cung"), el("th", {}, "Nhu cầu"), el("th", {}, "Đề xuất"), el("th", {}, "Còn thiếu"))),
                    el("tbody", {}, typeRows),
                  ),
                )
              : el("p", { className: "small muted", style: "margin-top: 8px;" }, "Không có dữ liệu phân bổ."),
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      bannerBox.appendChild(createAlert("danger", "So sánh không thành công", err?.message || "Lỗi chạy benchmark."));
    } finally {
      btnCompare.disabled = false;
      btnCompare.textContent = "So sánh A / B / C (Chỉ đọc)";
    }
  });

  btnCreateRun.addEventListener("click", async () => {
    clear(bannerBox);
    const algorithm = algoSelect.value;
    const payload = { algorithm, alpha: null };
    if (algorithm === "C") {
      const a = Number(runAlphaInput.value);
      if (!Number.isFinite(a) || a < 0 || a > 1) {
        bannerBox.appendChild(createAlert("danger", null, "Tham số α cho thuật toán C phải từ 0 đến 1."));
        return;
      }
      payload.alpha = a;
    }

    btnCreateRun.disabled = true;
    btnCreateRun.textContent = "Đang tạo đề xuất...";
    try {
      const created = await api.createRun(payload, { signal });
      bannerBox.appendChild(
        createAlert(
          created.status === "PROPOSED" ? "success" : "info",
          `Run #${created.id} (${created.algorithm}) · Trạng thái: ${created.status}`,
          created.status === "PROPOSED"
            ? "Đã tạo đề xuất mới (chưa giữ kho). Bạn có thể kiểm tra và bấm Phê duyệt ở danh sách bên dưới."
            : "Hệ thống trả về run đã tồn tại trên cùng snapshot/cấu hình.",
        ),
      );
      await loadRuns();
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      bannerBox.appendChild(createAlert("danger", "Không tạo được đề xuất", err?.message || "Lỗi khởi tạo run."));
    } finally {
      btnCreateRun.disabled = false;
      btnCreateRun.textContent = "Tạo đề xuất (PROPOSED Run)";
    }
  });

  async function loadRuns() {
    clear(runsHost);
    runsHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải danh sách các đợt phân bổ..."));
    try {
      const runs = await api.listRuns({ limit: 50, offset: 0 }, { signal });
      clear(runsHost);
      const list = Array.isArray(runs) ? runs : [];
      if (list.length === 0) {
        runsHost.appendChild(el("div", { className: "empty-state" }, "Chưa có phương án phân bổ nào được tạo."));
        return;
      }

      const tbody = el(
        "tbody",
        {},
        list.map((r) => {
          const m = r.proposal?.metrics || {};
          const metricStr = ["E", "F", "G", "J"]
            .filter((k) => typeof m[k] === "number" && Number.isFinite(m[k]))
            .map((k) => `${k}=${m[k].toFixed(3)}`)
            .join(" · ");

          const btnContext = el(
            "button",
            {
              type: "button",
              className: "btn btn-secondary btn-sm",
              onClick: async () => {
                clear(bannerBox);
                try {
                  const ctx = await api.getRunContext(r.id, { signal });
                  const cfg = ctx?.config || {};
                  const snap = ctx?.snapshot || {};
                  const lotMap = new Map((snap.items || []).map((it) => [it.lot_id, it]));
                  const reqMap = new Map((snap.requests || []).map((rq) => [rq.request_line_id, rq]));
                  const lines = r.proposal?.lines || [];
                  const alphaText = cfg.alpha !== undefined && cfg.alpha !== null ? String(cfg.alpha) : "—";
                  const trigText = ctx?.triggered_by ? String(ctx.triggered_by) : "—";
                  const solverText = cfg.solver_status ? String(cfg.solver_status) : "—";

                  const detailCard = el(
                    "section",
                    { className: "card stack" },
                    el("h3", { style: "margin:0" }, `Chi tiết đề xuất Run #${r.id} (${r.algorithm} · ${r.status})`),
                    el(
                      "p",
                      { className: "small muted", style: "margin:0" },
                      `Kích hoạt: ${trigText} · α: ${alphaText} · Solver: ${solverText} · Policy: ${cfg.policy_version || "—"} · Snapshot: ${formatDateTimeVN(snap.as_of)} (${(snap.items || []).length} lô, ${(snap.requests || []).length} dòng YC)`,
                    ),
                  );

                  if (lines.length > 0) {
                    const pRows = lines.map((l) => {
                      const lot = lotMap.get(l.lot_id);
                      const req = reqMap.get(l.request_line_id);
                      const lotMeta = lot ? `${lot.item_type_id} / ${lot.subtype} · ${lot.condition} · ${JSON.stringify(lot.attributes || {})}` : "";
                      const reqMeta = req ? `Phiếu #${req.request_id} · cần ${req.quantity} · min ${req.min_condition} · ${JSON.stringify(req.requirements || {})}` : "";
                      return el(
                        "tr",
                        {},
                        el("td", {}, el("strong", {}, `Lô #${l.lot_id}`), lotMeta ? el("div", { className: "small muted" }, lotMeta) : null),
                        el("td", {}, el("strong", {}, `Dòng YC #${l.request_line_id}`), reqMeta ? el("div", { className: "small muted" }, reqMeta) : null),
                        el("td", { className: "tabular-nums" }, formatNumberVN(l.quantity)),
                      );
                    });
                    detailCard.appendChild(
                      el(
                        "div",
                        { className: "table-wrap" },
                        el(
                          "table",
                          { className: "data-table" },
                          el("caption", {}, "Các dòng đề xuất phân bổ (từ snapshot đã lưu)"),
                          el("thead", {}, el("tr", {}, el("th", {}, "Lô nguồn cung"), el("th", {}, "Dòng nhu cầu"), el("th", {}, "Số lượng đề xuất"))),
                          el("tbody", {}, pRows),
                        ),
                      ),
                    );
                  } else {
                    detailCard.appendChild(el("p", { className: "small muted", style: "margin:0" }, "Phương án không có dòng phân bổ nào."));
                  }

                  const analysis = ctx?.analysis;
                  if (analysis && Array.isArray(analysis.demand_lines) && analysis.demand_lines.length > 0) {
                    const dRows = analysis.demand_lines.map((d) =>
                      el(
                        "tr",
                        {},
                        el("td", {}, `YC #${d.request_id} / Dòng #${d.request_line_id}`),
                        el("td", {}, `${d.item_type_id} (${UNIT_LABELS[d.unit] || d.unit})`),
                        el("td", { className: "tabular-nums" }, `${d.allocated} / ${d.requested} (thiếu ${d.remaining})`),
                        el("td", { className: "small mono" }, d.reason || "—"),
                      ),
                    );
                    detailCard.appendChild(
                      el(
                        "div",
                        { className: "table-wrap" },
                        el(
                          "table",
                          { className: "data-table" },
                          el("caption", {}, "Phân tích đáp ứng nhu cầu & phần còn thiếu (analysis.demand_lines)"),
                          el("thead", {}, el("tr", {}, el("th", {}, "Dòng nhu cầu"), el("th", {}, "Vật phẩm"), el("th", {}, "Đề xuất / Cần"), el("th", {}, "Trạng thái"))),
                          el("tbody", {}, dRows),
                        ),
                      ),
                    );
                  } else {
                    detailCard.appendChild(el("p", { className: "small muted", style: "margin:0" }, "Không có dữ liệu phân tích nhu cầu (analysis.demand_lines unavailable)."));
                  }

                  if (analysis && Array.isArray(analysis.supply_lots) && analysis.supply_lots.length > 0) {
                    const sRows = analysis.supply_lots.map((s) =>
                      el(
                        "tr",
                        {},
                        el("td", {}, `Lô #${s.lot_id}`),
                        el("td", {}, `${s.item_type_id} (${UNIT_LABELS[s.unit] || s.unit})`),
                        el("td", { className: "tabular-nums" }, formatNumberVN(s.available)),
                        el("td", { className: "tabular-nums" }, formatNumberVN(s.allocated)),
                        el("td", { className: "tabular-nums" }, formatNumberVN(s.unallocated)),
                      ),
                    );
                    detailCard.appendChild(
                      el(
                        "div",
                        { className: "table-wrap" },
                        el(
                          "table",
                          { className: "data-table" },
                          el("caption", {}, "Phân tích sử dụng nguồn cung & tồn dư chưa phân bổ (analysis.supply_lots)"),
                          el("thead", {}, el("tr", {}, el("th", {}, "Lô nguồn cung"), el("th", {}, "Vật phẩm"), el("th", {}, "Khả dụng"), el("th", {}, "Đề xuất dùng"), el("th", {}, "Chưa phân bổ"))),
                          el("tbody", {}, sRows),
                        ),
                      ),
                    );
                  }
                  bannerBox.appendChild(detailCard);
                } catch (err) {
                  bannerBox.appendChild(createAlert("danger", null, err?.message || "Không tải được ngữ cảnh run."));
                }
              },
            },
            "Chi tiết",
          );
          const actionCell = el("td", {});
          if (r.status === "PROPOSED") {
            const btnApprove = el(
              "button",
              {
                type: "button",
                className: "btn btn-primary btn-sm",
                onClick: () => {
                  const reasonInput = el("input", { type: "text", className: "input", placeholder: "Ghi chú phê duyệt..." });
                  createModal({
                    title: `Phê duyệt phương án Run #${r.id} (${r.algorithm})?`,
                    confirmLabel: "Phê duyệt & Tạo Commitments",
                    bodyNode: el(
                      "div",
                      { className: "stack" },
                      el(
                        "p",
                        { style: "margin:0" },
                        `Hệ thống sẽ chạy độc lập Verifier G6, kiểm tra lại tồn kho thực tế dưới write lock và tạo nguyên tử ${r.proposal?.lines?.length || 0} cam kết giữ hàng.`,
                      ),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Ghi chú quyết định"), reasonInput),
                    ),
                    onConfirm: async ({ close }) => {
                      await api.decideRun(r.id, { decision: "APPROVED", reason: reasonInput.value }, { signal });
                      close();
                      clear(bannerBox);
                      bannerBox.appendChild(createAlert("success", null, `Đã phê duyệt Run #${r.id} và tạo các cam kết phân bổ.`));
                      await loadRuns();
                    },
                  });
                },
              },
              "Phê duyệt",
            );

            const btnReject = el(
              "button",
              {
                type: "button",
                className: "btn btn-danger btn-sm",
                onClick: () => {
                  const reasonInput = el("input", { type: "text", className: "input", placeholder: "Lý do từ chối..." });
                  createModal({
                    title: `Từ chối phương án Run #${r.id}?`,
                    confirmLabel: "Xác nhận từ chối",
                    confirmClass: "btn-danger",
                    bodyNode: el(
                      "div",
                      { className: "stack" },
                      el("p", { style: "margin:0" }, "Phương án sẽ chuyển sang REJECTED và không giữ kho."),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Lý do từ chối"), reasonInput),
                    ),
                    onConfirm: async ({ close }) => {
                      await api.decideRun(r.id, { decision: "REJECTED", reason: reasonInput.value }, { signal });
                      close();
                      clear(bannerBox);
                      bannerBox.appendChild(createAlert("info", null, `Đã từ chối Run #${r.id}.`));
                      await loadRuns();
                    },
                  });
                },
              },
              "Từ chối",
            );

            actionCell.appendChild(el("div", { className: "inline-row" }, btnContext, btnApprove, btnReject));
          } else {
            actionCell.appendChild(el("div", { className: "inline-row" }, btnContext));
          }

          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${r.id}`)),
            el("td", {}, r.algorithm),
            el("td", {}, renderStatusBadge("run", r.status)),
            el("td", { className: "tabular-nums" }, formatNumberVN(r.proposal?.lines?.length || 0)),
            el("td", { className: "small tabular-nums" }, metricStr || "—"),
            el("td", {}, formatDateTimeVN(r.created_at)),
            actionCell,
          );
        }),
      );

      runsHost.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("caption", {}, `Lịch sử các đợt đề xuất phân bổ (${formatNumberVN(list.length)} run)`),
            el("thead", {}, el("tr", {}, el("th", {}, "Run ID"), el("th", {}, "Thuật toán"), el("th", {}, "Trạng thái"), el("th", {}, "Số dòng"), el("th", {}, "Chỉ số"), el("th", {}, "Tạo lúc"), el("th", {}, "Quyết định G6"))),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(runsHost);
      runsHost.appendChild(createAlert("danger", "Không tải được danh sách run", err?.message || "Lỗi kết nối."));
    }
  }

  loadRuns();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Điều phối phân bổ A / B / C (G5 + G6)",
      "So sánh các phương án trên cùng snapshot, tạo đề xuất (PROPOSED) và phê duyệt nguyên tử qua bộ kiểm chứng độc lập G6.",
    ),
    bannerBox,
    el(
      "section",
      { className: "card stack" },
      el("h2", {}, "1. So sánh thuật toán A / B / C (Chỉ đọc)"),
      el(
        "div",
        { className: "inline-row" },
        el("label", { className: "field-label", for: "alloc-alpha" }, "Tham số α cho C (0..1):"),
        alphaInput,
        btnCompare,
      ),
      compareOutput,
    ),
    el(
      "section",
      { className: "card stack" },
      el("h2", {}, "2. Tạo phương án đề xuất mới (Chưa giữ kho)"),
      el(
        "div",
        { className: "inline-row" },
        el("label", { className: "field-label", for: "alloc-algo" }, "Thuật toán:"),
        algoSelect,
        el("label", { className: "field-label", for: "run-alpha" }, "α (chỉ C):"),
        runAlphaInput,
        btnCreateRun,
      ),
    ),
    el("section", { className: "card stack" }, el("h2", {}, "3. Danh sách đề xuất & Phê duyệt chính thức"), runsHost),
  );
}

/* ==================== 7. ADMIN COMMITMENTS & 4-MODE CANCELLATION (G6) ==================== */
function renderAdminResults({ user, signal }) {
  const bannerBox = el("div", { className: "stack" });
  const listHost = el("section", { className: "card stack" }, el("p", { className: "muted", role: "status" }, "Đang tải danh sách commitments..."));

  async function loadResults() {
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải danh sách commitments..."));
    try {
      const rows = await api.getResults({ signal });
      clear(listHost);
      const list = Array.isArray(rows) ? rows : [];
      if (list.length === 0) {
        listHost.appendChild(el("div", { className: "empty-state" }, "Chưa có cam kết phân bổ nào được tạo."));
        return;
      }

      const tbody = el(
        "tbody",
        {},
        list.map((r) => {
          const derived = deriveCommitmentStatus(r);
          const scopeKey = `u${user?.id ?? "anon"}:admin-cancel-${r.commitment_id}`;
          const pendingIntent = getHandoverIntent(scopeKey);
          const hasUncertain = Boolean(pendingIntent?.uncertain);
          const canCancel = Number(r.reserved_quantity || 0) > 0 || hasUncertain;
          const actionCell = el("td", {});

          if (canCancel) {
            const btn = el(
              "button",
              {
                type: "button",
                className: hasUncertain ? "btn btn-earth btn-sm" : "btn btn-danger btn-sm",
                onClick: () => {
                  const existingIntent = getHandoverIntent(scopeKey);
                  const isReplay = Boolean(existingIntent?.uncertain);
                  const modeSelect = el(
                    "select",
                    { className: "select", disabled: isReplay },
                    CANCEL_MODES.map((m) => el("option", { value: m.value }, m.label)),
                  );
                  if (isReplay && existingIntent.payload.mode) {
                    modeSelect.value = existingIntent.payload.mode;
                  }
                  const initialModeObj = CANCEL_MODES.find((m) => m.value === modeSelect.value) || CANCEL_MODES[0];
                  const modeHelp = el("p", { className: "small muted", style: "margin:0" }, initialModeObj.desc);
                  modeSelect.addEventListener("change", () => {
                    const found = CANCEL_MODES.find((m) => m.value === modeSelect.value);
                    modeHelp.textContent = found ? found.desc : "";
                  });

                  const qtyInput = el("input", {
                    type: "number",
                    className: "input",
                    min: "1",
                    max: String(isReplay ? existingIntent.payload.quantity : r.reserved_quantity),
                    value: String(isReplay ? existingIntent.payload.quantity : r.reserved_quantity),
                    disabled: isReplay,
                  });
                  const reasonInput = el("input", {
                    type: "text",
                    className: "input",
                    placeholder: "Nhập lý do hủy phần chưa giao (bắt buộc)...",
                    value: isReplay ? (existingIntent.payload.reason || "") : "",
                    disabled: isReplay,
                  });

                  createModal({
                    title: `Hủy phần chưa giao — Cam kết #${r.commitment_id}`,
                    confirmLabel: isReplay ? "Đối soát / Thử lại đúng yêu cầu hủy cũ" : "Xác nhận hủy cam kết",
                    confirmClass: "btn-danger",
                    signal,
                    bodyNode: el(
                      "div",
                      { className: "stack" },
                      isReplay
                        ? createAlert(
                            "warning",
                            "Yêu cầu hủy trước chưa rõ kết quả",
                            `Hệ thống khóa cố định số lượng gốc (${existingIntent.payload.quantity}), mode (${existingIntent.payload.mode}) và event_key cũ để tránh hủy trùng hai lần.`,
                          )
                        : null,
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Chế độ xử lý hủy (Mode) *"), modeSelect, modeHelp),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, isReplay ? "Số lượng hủy (đã khóa theo yêu cầu cũ)" : `Số lượng hủy (1..${r.reserved_quantity}) *`), qtyInput),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Lý do hủy *"), reasonInput),
                    ),
                    onConfirm: async ({ close, setError, lockModalForReplay }) => {
                      const existingBefore = getHandoverIntent(scopeKey);
                      let newPayload = null;
                      if (!existingBefore?.uncertain) {
                        let q;
                        try {
                          q = parseStrictInt(qtyInput.value, { min: 1, max: r.reserved_quantity, fieldName: "Số lượng hủy" });
                        } catch (valErr) {
                          setError(valErr.message);
                          return;
                        }
                        const reason = reasonInput.value.trim();
                        const mode = modeSelect.value;
                        if (!reason) {
                          setError("Vui lòng nhập lý do hủy.");
                          return;
                        }
                        newPayload = { quantity: q, reason, mode };
                      }
                      const { intent, wasAlreadyUncertain } = prepareDurableHandoverIntent(scopeKey, newPayload);
                      try {
                        await api.handoverAction(
                          r.commitment_id,
                          "cancel",
                          { event_key: intent.event_key, quantity: intent.payload.quantity, reason: intent.payload.reason },
                          { mode: intent.payload.mode, signal },
                        );
                        clearHandoverIntent(scopeKey);
                        close();
                      } catch (err) {
                        if (shouldRetainUncertainIntent(err, wasAlreadyUncertain)) {
                          modeSelect.value = intent.payload.mode || "REALLOCATE";
                          qtyInput.value = String(intent.payload.quantity);
                          reasonInput.value = intent.payload.reason || "";
                          lockModalForReplay("Đối soát / Thử lại đúng yêu cầu hủy cũ");
                        } else {
                          clearHandoverIntent(scopeKey);
                        }
                        throw err;
                      }
                      clear(bannerBox);
                      bannerBox.appendChild(createAlert("success", null, `Đã hủy ${intent.payload.quantity} đơn vị trên cam kết #${r.commitment_id} (${intent.payload.mode}).`));
                      await loadResults();
                    },
                  });
                },
              },
              hasUncertain ? "Đối soát / Thử lại" : "Hủy phần giữ",
            );
            actionCell.appendChild(btn);
          } else {
            actionCell.textContent = "Đã kết thúc";
          }

          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${r.commitment_id}`), el("div", { className: "small muted" }, `Run #${r.run_id} · Lô #${r.lot_id} · YC #${r.request_line_id}`)),
            el("td", { className: "mono" }, r.item_type_id),
            el(
              "td",
              { className: "tabular-nums" },
              `Chốt: ${r.quantity} · Nhận: ${r.received_quantity} · Hủy: ${r.cancelled_quantity} · Còn giữ: ${r.reserved_quantity}`,
            ),
            el("td", {}, renderStatusBadge("commitment_derived", derived)),
            actionCell,
          );
        }),
      );

      listHost.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("caption", {}, `Toàn bộ cam kết phân bổ (${formatNumberVN(list.length)} mục)`),
            el("thead", {}, el("tr", {}, el("th", {}, "Cam kết"), el("th", {}, "Vật phẩm"), el("th", {}, "Số lượng"), el("th", {}, "Trạng thái"), el("th", {}, "Xử lý hủy"))),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được danh sách cam kết", err?.message || "Lỗi kết nối."));
    }
  }

  loadResults();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Quản lý cam kết & Hủy phân bổ (Admin)",
      "Hỗ trợ 4 chế độ hủy có đối soát nguyên tử giữa kho nguồn cung, nhu cầu còn thiếu và sổ cái token.",
    ),
    bannerBox,
    listHost,
  );
}

/* ==================== 8. ADMIN RECONCILIATION (G6) ==================== */
function renderAdminReconciliation({ signal }) {
  const host = el("section", { className: "card stack" }, el("p", { className: "muted", role: "status" }, "Đang chạy kiểm tra đối soát toàn vẹn..."));

  async function runCheck() {
    clear(host);
    host.appendChild(el("p", { className: "muted", role: "status" }, "Đang kiểm tra toàn vẹn cơ sở dữ liệu..."));
    try {
      const report = await api.getReconciliation({ signal });
      clear(host);
      const issues = Array.isArray(report?.issues) ? report.issues : [];
      host.appendChild(
        createAlert(
          report?.ok ? "success" : "danger",
          report?.ok
            ? `Đối soát đạt chuẩn (Schema v${report?.schema_version ?? 3} · 0 lỗi)`
            : `Phát hiện ${issues.length} sai lệch dữ liệu (Schema v${report?.schema_version ?? 3})`,
          report?.ok
            ? "Toàn bộ ràng buộc khóa ngoại, số dư lô hàng, số lượng nhu cầu, sự kiện giao nhận và sổ cái token đều nhất quán."
            : "Vui lòng kiểm tra danh sách cảnh báo chi tiết bên dưới.",
        ),
      );
      if (issues.length > 0) {
        host.appendChild(
          el(
            "ul",
            { style: "margin:0; padding-left: 20px;" },
            issues.map((iss) => el("li", { className: "mono" }, iss)),
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(host);
      host.appendChild(createAlert("danger", "Không chạy được đối soát", err?.message || "Lỗi kết nối."));
    }
  }

  runCheck();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Đối soát toàn vẹn dữ liệu (Chỉ đọc)",
      "Báo cáo kiểm tra trực tiếp từ GET /api/v3/admin/reconciliation (không tự động sửa DB).",
      [el("button", { type: "button", className: "btn btn-primary", onClick: runCheck }, "Chạy lại đối soát")],
    ),
    host,
  );
}

export function renderAdminView(route, { user, signal }) {
  if (route === "dashboard") return renderAdminDashboard({ signal });
  if (route === "donations") return renderAdminDonationsReview({ signal });
  if (route === "requests") return renderAdminRequestsReview({ signal });
  if (route === "inventory") return renderAdminInventory({ signal });
  if (route === "queue") return renderAdminQueue({ signal });
  if (route === "allocation") return renderAdminAllocation({ signal });
  if (route === "reconciliation") return renderAdminReconciliation({ signal });
  if (route === "results") return renderAdminResults({ user, signal });
  return el("section", { className: "card" }, el("h1", {}, "Không tìm thấy trang (404)"), el("p", { className: "muted" }, "Đường dẫn quản trị không hợp lệ."));
}
