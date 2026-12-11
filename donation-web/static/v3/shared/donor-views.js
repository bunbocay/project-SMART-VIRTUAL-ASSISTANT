/**
 * Giao diện Người quyên góp (Donor) — G1-01/02/03 + G3/G2/G6.
 * Đã Việt hóa hoàn toàn, dùng bộ chọn ảnh tiếng Việt thân thiện có xem trước,
 * trạng thái rỗng có minh họa SVG, và truyền signal vào mọi modal để đóng sạch khi đổi trang.
 */
import { api, ApiError } from "./api-client.js";
import {
  announce,
  clear,
  clearHandoverIntent,
  createAlert,
  createEmptyState,
  createModal,
  el,
  formatDateTimeVN,
  formatNumberVN,
  getHandoverIntent,
  prepareDurableHandoverIntent,
  shouldRetainUncertainIntent,
} from "./dom.js";
import { deriveCommitmentStatus, getStatusLabel, renderStatusBadge } from "./status.js";
import { createAiDraftAssistant, createLineEditorCard } from "./catalog-ai-widgets.js";
import { renderHandoverProgressBar } from "./analytics-charts.js";
import {
  createOwnerIntakeSection,
  renderNoticesView,
  renderOwnerReasonsView,
} from "./phase2-views.js";
import {
  createViFilePicker,
  formatApiErrorVi,
  formatAttributesVi,
  tItem,
  tItemWithSubtype,
} from "./i18n-vi.js";

function pageHeader(title, subtitle, actions = []) {
  return el(
    "div",
    { className: "page-header" },
    el("div", {}, el("h1", {}, title), subtitle ? el("p", { className: "muted prose-limit", style: "margin:0" }, subtitle) : null),
    actions.length ? el("div", { className: "page-header-actions" }, actions) : null,
  );
}

/* ==================== 1. DONOR DASHBOARD ==================== */
function renderDonorDashboard({ user, signal }) {
  const kpiGrid = el("div", { className: "grid-3" });
  const recentBox = el("section", { className: "card stack" }, el("h2", {}, "Phiếu quyên góp gần đây"), el("p", { className: "muted", role: "status" }, "Đang tải dữ liệu..."));

  Promise.all([api.listDonations({ signal }), api.getResults({ signal })])
    .then(([donations, results]) => {
      const forms = Array.isArray(donations) ? donations : [];
      const resList = Array.isArray(results) ? results : [];

      const pendingCount = forms.filter((f) => ["DRAFT", "PENDING_AI", "PENDING_REVIEW", "NEEDS_REVIEW"].includes(f.status)).length;
      const approvedCount = forms.filter((f) => f.status === "APPROVED").length;
      const readyPendingCount = resList.filter((r) => !r.ready_at && Number(r.reserved_quantity || 0) > 0).length;

      clear(kpiGrid);
      [
        ["Phiếu đang xử lý / chờ duyệt", pendingCount, "Gồm bản nháp, đang kiểm tra hoặc chờ quản trị viên duyệt"],
        ["Phiếu đã duyệt nhập kho", approvedCount, "Chỉ số lượng được duyệt mới đưa vào nguồn cung phân bổ"],
        ["Lượt ghép chờ báo sẵn sàng", readyPendingCount, "Số lượt đã ghép nối cần bạn xác nhận sẵn sàng trao"],
      ].forEach(([label, val, note]) => {
        kpiGrid.appendChild(
          el(
            "article",
            { className: "card kpi-card" },
            el("div", { className: "kpi-label" }, label),
            el("div", { className: "kpi-value tabular-nums" }, formatNumberVN(val)),
            el("div", { className: "kpi-note" }, note),
          ),
        );
      });

      clear(recentBox);
      recentBox.appendChild(el("h2", {}, "Phiếu quyên góp gần đây"));
      if (forms.length === 0) {
        recentBox.appendChild(
          createEmptyState({
            title: "Bạn chưa có phiếu quyên góp nào",
            description: "Bắt đầu gửi tặng những món lành để hệ thống kết nối đến người đang cần nhé.",
            actionNode: el("a", { className: "btn btn-primary", href: "#/donor/donations/new" }, "+ Tạo phiếu quyên góp đầu tiên"),
          }),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        forms.slice(0, 6).map((f) =>
          el(
            "tr",
            {},
            el("td", {}, el("div", { className: "meta-lines" }, el("strong", {}, `Phiếu #${f.id}`), el("span", { className: "small muted" }, `Phiên bản ${f.revision}`))),
            el("td", {}, renderStatusBadge("donor_form", f.status)),
            el("td", { className: "tabular-nums" }, `${formatNumberVN(f.lines?.length || 0)} món`),
            el("td", {}, formatDateTimeVN(f.updated_at)),
            el("td", {}, el("a", { className: "btn btn-secondary btn-sm", href: `#/donor/donations/${f.id}` }, "Mở chi tiết")),
          ),
        ),
      );

      recentBox.appendChild(
        el(
          "div",
          { className: "table-wrap" },
          el(
            "table",
            { className: "data-table" },
            el("thead", {}, el("tr", {}, el("th", {}, "Mã phiếu"), el("th", {}, "Trạng thái"), el("th", {}, "Số dòng"), el("th", {}, "Cập nhật"), el("th", {}, "Thao tác"))),
            tbody,
          ),
        ),
      );
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(recentBox);
      recentBox.appendChild(el("h2", {}, "Phiếu quyên góp gần đây"));
      recentBox.appendChild(createAlert("danger", "Không tải được dữ liệu tổng quan", formatApiErrorVi(err)));
    });

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      `Xin chào, ${user.display_name || user.username}`,
      "Tạo phiếu quyên góp nhiều món, đính kèm ảnh thật và theo dõi tình trạng xét duyệt minh bạch.",
      [
        el("a", { className: "btn btn-primary", href: "#/donor/donations/new" }, "+ Tạo phiếu quyên góp"),
        el("a", { className: "btn btn-secondary", href: "#/donor/results" }, "Kết quả & trao nhận"),
      ],
    ),
    kpiGrid,
    recentBox,
  );
}

/* ==================== 2. CREATE / EDIT DONATION FORM ==================== */
function renderDonorFormEditor({ editId = null, signal }) {
  const feedbackBox = el("div", { className: "stack" });
  const linesContainer = el("div", { className: "stack" });
  const formHost = el("div", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải danh mục vật phẩm..."));

  let catalogItems = [];
  let lineCards = [];

  function renumberCards() {
    lineCards.forEach((card, idx) => card.setLineNumber(idx + 1));
  }

  function addLine(initialLine = null) {
    const card = createLineEditorCard({
      mode: "donation",
      lineNumber: lineCards.length + 1,
      initialLine,
      catalogItems,
      signal,
      onRemove: (targetCard) => {
        if (lineCards.length <= 1) {
          clear(feedbackBox);
          feedbackBox.appendChild(createAlert("warning", null, "Phiếu quyên góp cần có ít nhất 1 vật phẩm."));
          return;
        }
        lineCards = lineCards.filter((c) => c !== targetCard);
        targetCard.remove();
        renumberCards();
      },
    });
    lineCards.push(card);
    linesContainer.appendChild(card);
  }

  Promise.all([
    api.getCatalog("", { signal }),
    editId ? api.getDonation(editId, { signal }) : Promise.resolve(null),
  ])
    .then(([catData, existingForm]) => {
      catalogItems = Array.isArray(catData?.items) ? catData.items : [];
      clear(formHost);

      if (catData?.policy_status && catData.policy_status !== "ACTIVE") {
        formHost.appendChild(
          createAlert(
            "info",
            "Chính sách hạn mức đang ở trạng thái dự thảo",
            "Bạn vẫn có thể tạo bản nháp và tải ảnh minh chứng bình thường.",
          ),
        );
      }

      const aiHelper = createAiDraftAssistant({
        mode: "donation",
        signal,
        onApplyDraft: (draft) => {
          const draftLines = Array.isArray(draft?.lines) ? draft.lines : [];
          if (!draftLines.length) return;
          clear(linesContainer);
          lineCards = [];
          for (const ln of draftLines) {
            addLine(ln);
          }
          clear(feedbackBox);
          feedbackBox.appendChild(
            createAlert(
              "info",
              "Đã điền bản nháp AI vào biểu mẫu",
              "Hãy kiểm tra kỹ phân loại, số lượng, hạn sử dụng và các ô xác nhận an toàn trước khi bấm Lưu bản nháp.",
            ),
          );
        },
      });

      const addLineBtn = el(
        "button",
        {
          type: "button",
          className: "btn btn-secondary",
          onClick: () => addLine(null),
        },
        "+ Thêm vật phẩm khác",
      );

      const saveBtn = el(
        "button",
        { type: "submit", className: "btn btn-primary" },
        editId ? "Lưu chỉnh sửa (Tạo phiên bản mới)" : "Lưu bản nháp & tiếp tục tải ảnh",
      );

      const form = el(
        "form",
        { className: "stack", novalidate: true },
        linesContainer,
        el("div", { className: "inline-row" }, addLineBtn, saveBtn),
      );

      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        clear(feedbackBox);
        let linesPayload;
        try {
          linesPayload = lineCards.map((c) => c.getLineData());
        } catch (valErr) {
          feedbackBox.appendChild(createAlert("danger", "Thông tin chưa đầy đủ", valErr.message));
          return;
        }

        saveBtn.disabled = true;
        saveBtn.textContent = "Đang lưu...";
        try {
          const saved = editId
            ? await api.updateDonation(editId, { lines: linesPayload }, { signal })
            : await api.createDonation({ lines: linesPayload }, { signal });
          announce("Đã lưu phiếu quyên góp.");
          window.location.hash = `#/donor/donations/${saved.id}`;
        } catch (err) {
          if (err instanceof ApiError && err.code === "ABORTED") return;
          feedbackBox.appendChild(createAlert("danger", "Không lưu được phiếu", formatApiErrorVi(err)));
        } finally {
          saveBtn.disabled = false;
          saveBtn.textContent = editId ? "Lưu chỉnh sửa (Tạo phiên bản mới)" : "Lưu bản nháp & tiếp tục tải ảnh";
        }
      });

      formHost.appendChild(aiHelper);
      formHost.appendChild(form);

      if (existingForm && Array.isArray(existingForm.lines) && existingForm.lines.length > 0) {
        for (const ln of existingForm.lines) {
          addLine(ln);
        }
      } else {
        addLine(null);
      }
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(formHost);
      formHost.appendChild(createAlert("danger", "Không khởi tạo được biểu mẫu", formatApiErrorVi(err)));
    });

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      editId ? `Chỉnh sửa phiếu quyên góp #${editId}` : "Tạo phiếu quyên góp mới",
      editId
        ? "Khi chỉnh sửa phiếu, hệ thống tạo phiên bản mới và bạn cần tải lại ảnh minh chứng cho phiên bản mới này."
        : "Khai báo từng món đồ riêng lẻ. Sau khi lưu bản nháp, bạn sẽ tải ảnh thật của từng món trước khi gửi xét duyệt.",
      [el("a", { className: "btn btn-secondary", href: "#/donor/donations" }, "Về danh sách phiếu")],
    ),
    feedbackBox,
    formHost,
  );
}

/* ==================== 3. DONATION DETAIL + IMAGE UPLOAD + SUBMIT ==================== */
function renderDonorDonationDetail({ formId, signal }) {
  const bannerBox = el("div", { className: "stack" });
  const detailHost = el("div", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải chi tiết phiếu..."));
  const activeBlobUrls = [];
  const activeFilePickers = [];

  function cleanupMedia() {
    while (activeBlobUrls.length) URL.revokeObjectURL(activeBlobUrls.pop());
    while (activeFilePickers.length) activeFilePickers.pop().cleanup();
  }

  if (signal) {
    signal.addEventListener("abort", cleanupMedia, { once: true });
  }

  async function reload() {
    cleanupMedia();
    clear(detailHost);
    detailHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải chi tiết phiếu..."));

    try {
      const form = await api.getDonation(formId, { signal });
      clear(detailHost);

      const isEditable = form.status === "DRAFT" || form.status === "NEEDS_REVIEW";
      const isPendingAi = form.status === "PENDING_AI";

      const actionButtons = [];
      if (isEditable) {
        actionButtons.push(
          el("a", { className: "btn btn-secondary", href: `#/donor/donations/edit/${form.id}` }, "Sửa nội dung phiếu"),
        );
        const submitBtn = el(
          "button",
          {
            type: "button",
            className: "btn btn-primary",
            onClick: () => {
              createModal({
                title: `Gửi xét duyệt phiếu #${form.id}?`,
                confirmLabel: "Xác nhận gửi xét duyệt",
                confirmUnsaved: false,
                signal,
                bodyNode: el(
                  "p",
                  { style: "margin:0" },
                  "Hệ thống kiểm tra an toàn và ảnh của phiên bản hiện tại trước khi chuyển phiếu cho quản trị viên xét duyệt.",
                ),
                onConfirm: async ({ close }) => {
                  let updated; try { updated = await api.submitDonation(form.id, { signal }); } catch (err) { throw new Error(formatApiErrorVi(err)); }
                  close();
                  clear(bannerBox);
                  bannerBox.appendChild(
                    createAlert(
                      "success",
                      `Đã gửi xét duyệt phiếu #${form.id}`,
                      `Trạng thái hiện tại: ${getStatusLabel("donor_form", updated.status)}. Quản trị viên sẽ kiểm tra và phê duyệt trước khi nhập kho.`,
                    ),
                  );
                  await reload();
                },
              });
            },
          },
          "Gửi xét duyệt",
        );
        actionButtons.push(submitBtn);

        const cancelBtn = el(
          "button",
          {
            type: "button",
            className: "btn btn-danger",
            onClick: () => {
              createModal({
                title: `Hủy phiếu quyên góp #${form.id}?`,
                confirmLabel: "Xác nhận hủy phiếu",
                confirmClass: "btn-danger",
                confirmUnsaved: false,
                signal,
                bodyNode: el("p", { style: "margin:0" }, "Phiếu sẽ chuyển sang trạng thái Đã hủy và không thể gửi xét duyệt nữa."),
                onConfirm: async ({ close }) => {
                  try { await api.cancelDonation(form.id, { signal }); } catch (err) { throw new Error(formatApiErrorVi(err)); }
                  close();
                  clear(bannerBox);
                  bannerBox.appendChild(createAlert("info", null, `Đã hủy phiếu #${form.id}.`));
                  await reload();
                },
              });
            },
          },
          "Hủy phiếu",
        );
        actionButtons.push(cancelBtn);
      } else if (isPendingAi) {
        const retryBtn = el(
          "button",
          {
            type: "button",
            className: "btn btn-primary",
            onClick: async () => {
              retryBtn.disabled = true;
              clear(bannerBox);
              try {
                let updated; try { updated = await api.submitDonation(form.id, { signal }); } catch (err) { throw new Error(formatApiErrorVi(err)); }
                bannerBox.appendChild(createAlert("success", null, `Đã gửi lại. Trạng thái: ${getStatusLabel("donor_form", updated.status)}.`));
                await reload();
              } catch (err) {
                bannerBox.appendChild(createAlert("warning", "Chưa thể gửi lại", formatApiErrorVi(err, "Tiến trình kiểm tra đang chạy.")));
              } finally {
                retryBtn.disabled = false;
              }
            },
          },
          "Thử gửi lại",
        );
        actionButtons.push(retryBtn);
      }

      const headerCard = el(
        "section",
        { className: "card stack" },
        el(
          "div",
          { className: "inline-between" },
          el(
            "div",
            { className: "inline-row" },
            el("div", { className: "stacked-title-group" }, el("h2", { style: "margin:0" }, `Phiếu #${form.id}`), el("span", { className: "badge" }, `Phiên bản ${form.revision}`)),
            renderStatusBadge("donor_form", form.status),
          ),
          el("div", { className: "inline-row" }, actionButtons),
        ),
        el(
          "div",
          { className: "small muted meta-lines" },
          el("span", {}, `Tạo lúc: ${formatDateTimeVN(form.created_at)}`),
          el("span", {}, `Cập nhật: ${formatDateTimeVN(form.updated_at)}`),
          form.approved_at ? el("span", {}, `Duyệt lúc: ${formatDateTimeVN(form.approved_at)}`) : null,
        ),
        isEditable
          ? createAlert(
              "info",
              "Hướng dẫn tải ảnh minh chứng",
              "Mỗi vật phẩm cần 1–3 ảnh thật (JPG, PNG hoặc WebP, tối đa 5 MB/ảnh) cho phiên bản hiện tại. Không chụp khuôn mặt hoặc giấy tờ cá nhân.",
            )
          : null,
      );

      detailHost.appendChild(headerCard);
      detailHost.appendChild(createOwnerIntakeSection({ formId: form.id, signal }));

      for (const line of form.lines || []) {
        const gallery = el("div", { className: "image-grid" });
        const imgIds = Array.isArray(line.image_ids) ? line.image_ids : [];

        if (imgIds.length === 0) {
          gallery.appendChild(el("p", { className: "small muted", style: "margin:0" }, "Chưa có ảnh minh chứng cho phiên bản hiện tại."));
        } else {
          for (const imgId of imgIds) {
            const thumbCard = el(
              "div",
              { className: "image-thumb-card" },
              el("div", { className: "small muted" }, `Đang tải ảnh #${imgId}...`),
            );
            gallery.appendChild(thumbCard);

            api
              .getDonationImageBlob(form.id, line.id, imgId, { signal })
              .then((blob) => {
                const url = URL.createObjectURL(blob);
                activeBlobUrls.push(url);
                clear(thumbCard);
                const imgEl = el("img", { src: url, alt: `Ảnh minh chứng #${imgId} vật phẩm số ${line.line_order}` });
                imgEl.addEventListener("load", () => URL.revokeObjectURL(url), { once: true });
                imgEl.addEventListener("error", () => URL.revokeObjectURL(url), { once: true });
                thumbCard.appendChild(imgEl);
                thumbCard.appendChild(el("div", { className: "small muted meta-lines", style: "margin-top: 4px;" }, el("span", {}, `Ảnh #${imgId}`), el("span", {}, `Phiên bản ${form.revision}`)));
              })
              .catch((err) => {
                if (err instanceof ApiError && err.code === "ABORTED") return;
                clear(thumbCard);
                thumbCard.appendChild(el("div", { className: "small field-error" }, `Không tải được ảnh #${imgId}: ${formatApiErrorVi(err)}`));
              });
          }
        }

        let uploadBox = null;
        if (isEditable) {
          const picker = createViFilePicker({
            id: `donor-img-${form.id}-${line.id}`,
            buttonText: "Chọn ảnh từ máy",
            emptyText: "Chưa chọn ảnh nào (JPG, PNG, WebP · tối đa 5 MB)",
            ariaLabel: `Chọn ảnh minh chứng cho vật phẩm số ${line.line_order}`,
          });
          activeFilePickers.push(picker);

          const consentCheck = el("input", { type: "checkbox" });
          const uploadBtn = el("button", { type: "button", className: "btn btn-outline-brand btn-sm" }, "Tải ảnh lên");
          const uploadStatus = el("div", { className: "small" });

          uploadBtn.addEventListener("click", async () => {
            uploadStatus.textContent = "";
            const chosenFile = picker.getFile();
            if (!chosenFile) {
              uploadStatus.className = "small field-error";
              uploadStatus.textContent = "Vui lòng chọn một tệp ảnh (JPG, PNG hoặc WebP) trước khi tải lên.";
              return;
            }
            if (!consentCheck.checked) {
              uploadStatus.className = "small field-error";
              uploadStatus.textContent = "Bạn cần đánh dấu đồng ý trước khi tải ảnh minh chứng lên.";
              return;
            }

            uploadBtn.disabled = true;
            uploadBtn.textContent = "Đang tải lên...";
            try {
              await api.uploadDonationImage(
                form.id,
                line.id,
                chosenFile,
                { consent: true, expectedRevision: form.revision },
                { signal },
              );
              clear(bannerBox);
              bannerBox.appendChild(createAlert("success", null, `Đã tải ảnh lên cho vật phẩm số ${line.line_order}.`));
              await reload();
            } catch (err) {
              if (err instanceof ApiError && err.code === "ABORTED") return;
              uploadStatus.className = "small field-error";
              uploadStatus.textContent = formatApiErrorVi(err, "Không tải ảnh lên được.");
            } finally {
              uploadBtn.disabled = false;
              uploadBtn.textContent = "Tải ảnh lên";
            }
          });

          uploadBox = el(
            "div",
            { className: "sub-card stack", style: "margin-top: 12px;" },
            el("strong", { className: "small" }, `Tải ảnh minh chứng cho vật phẩm số ${line.line_order} (tối đa 3 ảnh)`),
            el(
              "label",
              { className: "checkbox-row" },
              consentCheck,
              el("span", {}, "Tôi đồng ý gửi ảnh này để hỗ trợ kiểm tra tự động và Quản trị viên xét duyệt (ảnh không chứa khuôn mặt hoặc giấy tờ cá nhân)."),
            ),
            picker.root,
            el("div", { className: "inline-row" }, uploadBtn),
            uploadStatus,
          );
        }

        const formattedAttrs = formatAttributesVi(line.attributes, { emptyText: "" });
        detailHost.appendChild(
          el(
            "section",
            { className: "card stack" },
            el(
              "div",
              { className: "inline-between" },
              el("h3", { style: "margin:0" }, `Vật phẩm số ${line.line_order}: ${tItemWithSubtype(line.item_type_id, line.subtype)}`),
              renderStatusBadge("condition", line.condition),
            ),
            el(
              "p",
              { style: "margin:0" },
              `Số lượng khai báo: ${formatNumberVN(line.quantity)} · Số lượng đã duyệt nhập kho: `,
              el("strong", {}, formatNumberVN(line.approved_quantity)),
              line.expiry_date ? ` · Hạn sử dụng: ${line.expiry_date}` : "",
            ),
            formattedAttrs
              ? el("p", { className: "small muted", style: "margin:0" }, `Chi tiết: ${formattedAttrs}`)
              : null,
            gallery,
            uploadBox,
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(detailHost);
      detailHost.appendChild(createAlert("danger", "Không tải được chi tiết phiếu", formatApiErrorVi(err)));
    }
  }

  reload();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      `Chi tiết phiếu quyên góp #${formId}`,
      "Quản lý ảnh minh chứng theo phiên bản hiện tại và gửi xét duyệt.",
      [el("a", { className: "btn btn-secondary", href: "#/donor/donations" }, "← Danh sách phiếu")],
    ),
    bannerBox,
    detailHost,
  );
}

/* ==================== 4. DONOR LIST ==================== */
function renderDonorDonationsList({ signal }) {
  const listHost = el("section", { className: "card stack" }, el("p", { className: "muted", role: "status" }, "Đang tải danh sách phiếu..."));

  api
    .listDonations({ signal })
    .then((items) => {
      clear(listHost);
      const forms = Array.isArray(items) ? items : [];
      if (forms.length === 0) {
        listHost.appendChild(
          createEmptyState({
            title: "Bạn chưa có phiếu quyên góp nào",
            description: "Hãy tạo phiếu mới để gửi những món đồ còn dùng tốt đến người đang cần nhé.",
            actionNode: el("a", { className: "btn btn-primary", href: "#/donor/donations/new" }, "+ Tạo phiếu quyên góp"),
          }),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        forms.map((f) => {
          const summary = (f.lines || [])
            .map(
              (l) =>
                `${tItemWithSubtype(l.item_type_id, l.subtype)} ×${l.quantity}${l.approved_quantity ? ` (đã duyệt: ${l.approved_quantity})` : ""}`,
            )
            .join("; ");
          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${f.id}`), el("div", { className: "small muted" }, `Phiên bản ${f.revision}`)),
            el("td", {}, renderStatusBadge("donor_form", f.status)),
            el("td", {}, summary || "—"),
            el("td", {}, formatDateTimeVN(f.updated_at)),
            el(
              "td",
              {},
              el(
                "div",
                { className: "inline-row" },
                el("a", { className: "btn btn-primary btn-sm", href: `#/donor/donations/${f.id}` }, "Chi tiết & Ảnh"),
                f.status === "DRAFT" || f.status === "NEEDS_REVIEW"
                  ? el("a", { className: "btn btn-secondary btn-sm", href: `#/donor/donations/edit/${f.id}` }, "Sửa")
                  : null,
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
            el("caption", {}, `Danh sách phiếu quyên góp của bạn (${formatNumberVN(forms.length)} phiếu)`),
            el(
              "thead",
              {},
              el("tr", {}, el("th", {}, "Mã"), el("th", {}, "Trạng thái"), el("th", {}, "Các vật phẩm"), el("th", {}, "Cập nhật"), el("th", {}, "Thao tác"))),
            tbody,
          ),
        ),
      );
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được danh sách phiếu", formatApiErrorVi(err)));
    });

  return el(
    "div",
    { className: "stack" },
    pageHeader("Phiếu quyên góp của tôi", "Chỉ hiển thị các phiếu thuộc tài khoản của bạn.", [
      el("a", { className: "btn btn-primary", href: "#/donor/donations/new" }, "+ Tạo phiếu mới"),
    ]),
    listHost,
  );
}

/* ==================== 5. DONOR RESULTS & READY HANDOVER ==================== */
function renderDonorResults({ user, signal }) {
  const bannerBox = el("div", { className: "stack" });
  const listHost = el("section", { className: "card stack" }, el("p", { className: "muted", role: "status" }, "Đang tải kết quả phân bổ..."));

  async function loadResults() {
    clear(listHost);
    listHost.appendChild(el("p", { className: "muted", role: "status" }, "Đang tải kết quả phân bổ..."));
    try {
      const rows = await api.getResults({ signal });
      clear(listHost);
      const list = Array.isArray(rows) ? rows : [];
      if (list.length === 0) {
        listHost.appendChild(
          createEmptyState({
            title: "Chưa có lượt phân bổ nào",
            description: "Khi các món đồ đã duyệt của bạn được ghép nối trong đợt phân bổ, thông tin sẽ hiện tại đây.",
          }),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        list.map((r) => {
          const derived = deriveCommitmentStatus(r);
          const itemLabel = tItem(r.item_type_id);
          const scopeKey = `u${user?.id ?? "anon"}:donor-ready-${r.commitment_id}`;
          const pendingIntent = getHandoverIntent(scopeKey);
          const hasUncertain = Boolean(pendingIntent?.uncertain);
          const canReady = (!r.ready_at && Number(r.reserved_quantity || 0) > 0) || hasUncertain;
          const actionCell = el("td", {});

          if (canReady) {
            const btn = el(
              "button",
              {
                type: "button",
                className: hasUncertain ? "btn btn-earth btn-sm" : "btn btn-primary btn-sm",
                onClick: () => {
                  const existingIntent = getHandoverIntent(scopeKey);
                  const isReplay = Boolean(existingIntent?.uncertain);
                  const reasonInput = el("input", {
                    type: "text",
                    className: "input",
                    placeholder: "Ghi chú chuẩn bị (tùy chọn)...",
                    value: isReplay ? (existingIntent.payload.reason || "") : "",
                    disabled: isReplay,
                  });
                  createModal({
                    title: `Xác nhận sẵn sàng trao — Cam kết #${r.commitment_id}`,
                    confirmLabel: isReplay ? "Đối soát / Thử lại yêu cầu cũ" : `Báo sẵn sàng (${r.reserved_quantity})`,
                    signal,
                    bodyNode: el(
                      "div",
                      { className: "stack" },
                      isReplay
                        ? createAlert(
                            "warning",
                            "Yêu cầu báo sẵn sàng trước chưa rõ kết quả",
                            `Hệ thống khóa cố định số lượng gốc (${existingIntent.payload.quantity}) để tránh ghi nhận trùng. Bấm xác nhận để đối soát lại đúng yêu cầu cũ.`,
                          )
                        : null,
                      el(
                        "p",
                        { style: "margin:0" },
                        `Xác nhận trực tuyến đã chuẩn bị sẵn sàng ${formatNumberVN(isReplay ? existingIntent.payload.quantity : r.reserved_quantity)} ${itemLabel} cho cam kết #${r.commitment_id}.`,
                      ),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Ghi chú chuẩn bị"), reasonInput),
                    ),
                    onConfirm: async ({ close, lockModalForReplay }) => {
                      const { intent, wasAlreadyUncertain } = prepareDurableHandoverIntent(scopeKey, {
                        quantity: r.reserved_quantity,
                        reason: reasonInput.value.trim(),
                      });
                      try {
                        await api.handoverAction(
                          r.commitment_id,
                          "ready",
                          {
                            event_key: intent.event_key,
                            quantity: intent.payload.quantity,
                            reason: intent.payload.reason,
                          },
                          { signal },
                        );
                        clearHandoverIntent(scopeKey);
                        close();
                      } catch (err) {
                        if (shouldRetainUncertainIntent(err, wasAlreadyUncertain)) {
                          reasonInput.value = intent.payload.reason || "";
                          lockModalForReplay("Đối soát / Thử lại yêu cầu cũ");
                        } else {
                          clearHandoverIntent(scopeKey);
                        }
                        throw err;
                      }
                      clear(bannerBox);
                      bannerBox.appendChild(createAlert("success", null, `Đã xác nhận sẵn sàng (${intent.payload.quantity} ${itemLabel}) cho cam kết #${r.commitment_id}.`));
                      await loadResults();
                    },
                  });
                },
              },
              hasUncertain ? "Đối soát / Thử lại" : `Báo sẵn sàng (${r.reserved_quantity})`,
            );
            actionCell.appendChild(btn);
          } else if (Number(r.reserved_quantity || 0) === 0) {
            actionCell.textContent = "Đã hoàn tất";
          } else {
            actionCell.textContent = `Đã báo sẵn sàng (${formatDateTimeVN(r.ready_at)})`;
          }

          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${r.commitment_id}`), el("div", { className: "small muted meta-lines" }, el("span", {}, `Đợt #${r.run_id}`), el("span", {}, `Lô #${r.lot_id}`))),
            el("td", {}, el("strong", {}, itemLabel)),
            el(
              "td",
              { className: "tabular-nums" },
              el("div", { className: "meta-lines small" }, el("span", {}, `Đã ghép: ${r.quantity}`), el("span", {}, `Đã nhận: ${r.received_quantity}`), el("span", {}, `Đã hủy: ${r.cancelled_quantity}`), el("span", {}, `Đang giữ: ${r.reserved_quantity}`)),
              renderHandoverProgressBar(r),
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
            el("caption", {}, `Các lượt phân bổ từ vật phẩm của bạn (${formatNumberVN(list.length)} mục)`),
            el(
              "thead",
              {},
              el("tr", {}, el("th", {}, "Cam kết"), el("th", {}, "Vật phẩm"), el("th", {}, "Tiến độ số lượng"), el("th", {}, "Trạng thái"), el("th", {}, "Thao tác"))),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được kết quả", formatApiErrorVi(err)));
    }
  }

  loadResults();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Kết quả phân bổ & Xác nhận sẵn sàng",
      "Hệ thống bảo mật thông tin định danh của người nhận. Khi đã chuẩn bị xong phần đang giữ, bạn bấm Báo sẵn sàng để người nhận xác nhận tiếp nhận.",
    ),
    bannerBox,
    listHost,
  );
}

export function renderDonorView(route, { user, signal }) {
  if (route === "dashboard") return renderDonorDashboard({ user, signal });
  if (route === "donations/new") return renderDonorFormEditor({ editId: null, signal });
  if (route.startsWith("donations/edit/")) {
    const id = Number.parseInt(route.slice("donations/edit/".length), 10);
    if (!Number.isInteger(id) || id <= 0) return renderDonorDonationsList({ signal });
    return renderDonorFormEditor({ editId: id, signal });
  }
  if (route.startsWith("donations/")) {
    const id = Number.parseInt(route.slice("donations/".length), 10);
    if (!Number.isInteger(id) || id <= 0) return renderDonorDonationsList({ signal });
    return renderDonorDonationDetail({ formId: id, signal });
  }
  if (route === "donations") return renderDonorDonationsList({ signal });
  if (route === "results") return renderDonorResults({ user, signal });
  if (route === "notices") return renderNoticesView({ signal });
  if (route === "reasons") return renderOwnerReasonsView({ signal });
  return el("section", { className: "card" }, el("h1", {}, "Không tìm thấy trang"), el("p", { className: "muted" }, "Đường dẫn không hợp lệ."));
}
