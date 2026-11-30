/**
 * Giao diện nghiệp vụ Donor (G3 + G2 + G6):
 * - Tổng quan phiếu & kết quả
 * - Tạo / chỉnh sửa phiếu quyên góp nhiều dòng + AI điền nháp + thuộc tính động
 * - Chi tiết phiếu, xem ảnh bảo vệ (blob + revokeObjectURL), upload ảnh có consent & expected_revision
 * - Gửi xét duyệt (submit), thử gửi lại khi PENDING_AI, hủy nháp
 * - Kết quả phân bổ & xác nhận sẵn sàng giao (READY toàn lượng reserved)
 */
import { api, ApiError } from "./api-client.js";
import { announce, clear, clearHandoverIntent, createAlert, createModal, el, formatDateTimeVN, formatNumberVN, getHandoverIntent, prepareDurableHandoverIntent, shouldRetainUncertainIntent } from "./dom.js";
import { deriveCommitmentStatus, renderStatusBadge, UNIT_LABELS } from "./status.js";
import { createAiDraftAssistant, createLineEditorCard } from "./catalog-ai-widgets.js";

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
        ["Phiếu đang xử lý / chờ duyệt", pendingCount, "Gồm nháp, chờ AI hoặc chờ Admin xét duyệt"],
        ["Phiếu đã được Admin duyệt", approvedCount, "Chỉ lượng được duyệt mới tạo lô nguồn cung online"],
        ["Cam kết chờ báo sẵn sàng", readyPendingCount, "Số dòng đã ghép phân bổ cần xác nhận sẵn sàng"],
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
          el(
            "div",
            { className: "empty-state" },
            el("p", { style: "margin-bottom: 12px;" }, "Bạn chưa có phiếu quyên góp nào."),
            el("a", { className: "btn btn-primary", href: "#/donor/donations/new" }, "Tạo phiếu quyên góp đầu tiên"),
          ),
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
            el("td", {}, el("strong", {}, `#${f.id}`), el("span", { className: "small muted" }, ` (rev ${f.revision})`)),
            el("td", {}, renderStatusBadge("donor_form", f.status)),
            el("td", { className: "tabular-nums" }, formatNumberVN(f.lines?.length || 0)),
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
      recentBox.appendChild(createAlert("danger", "Không tải được dữ liệu tổng quan", err?.message || "Lỗi kết nối."));
    });

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      `Xin chào, ${user.display_name || user.username}`,
      "Tạo phiếu quyên góp nhiều món, đính kèm ảnh minh chứng và theo dõi tình trạng xét duyệt của Quản trị viên.",
      [
        el("a", { className: "btn btn-primary", href: "#/donor/donations/new" }, "+ Tạo phiếu quyên góp"),
        el("a", { className: "btn btn-secondary", href: "#/donor/results" }, "Kết quả & giao nhận"),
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
  const formHost = el("div", { className: "stack" }, el("p", { className: "muted", role: "status" }, "Đang tải danh mục chuẩn V3..."));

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
          feedbackBox.appendChild(createAlert("warning", null, "Phiếu quyên góp cần có ít nhất 1 dòng vật phẩm."));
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
            "warning",
            `Chính sách hiện ở trạng thái ${catData.policy_status}`,
            "Bạn vẫn có thể tạo bản nháp và tải ảnh; một số kiểm tra hạn dùng tối thiểu sẽ áp dụng theo cấu hình hệ thống.",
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
              "Đã điền bản nháp AI vào form",
              "Vui lòng kiểm tra kỹ phân loại phụ, số lượng, hạn dùng và các trường xác nhận an toàn trước khi bấm Lưu bản nháp.",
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
        "+ Thêm dòng vật phẩm",
      );

      const saveBtn = el(
        "button",
        { type: "submit", className: "btn btn-primary" },
        editId ? "Lưu thay đổi (Tạo revision mới)" : "Lưu bản nháp & tiếp tục tải ảnh",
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
          feedbackBox.appendChild(createAlert("danger", "Dữ liệu chưa đầy đủ", valErr.message));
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
          feedbackBox.appendChild(createAlert("danger", "Không lưu được phiếu", err?.message || "Lỗi kiểm tra dữ liệu."));
        } finally {
          saveBtn.disabled = false;
          saveBtn.textContent = editId ? "Lưu thay đổi (Tạo revision mới)" : "Lưu bản nháp & tiếp tục tải ảnh";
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
      formHost.appendChild(createAlert("danger", "Không khởi tạo được form", err?.message || "Lỗi tải dữ liệu."));
    });

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      editId ? `Chỉnh sửa phiếu quyên góp #${editId}` : "Tạo phiếu quyên góp mới",
      editId
        ? "Khi chỉnh sửa phiếu, hệ thống tạo revision mới và yêu cầu tải lại ảnh minh chứng cho revision mới."
        : "Khai báo từng món vật phẩm độc lập. Sau khi lưu bản nháp, bạn sẽ tải ảnh minh chứng cho từng dòng trước khi gửi xét duyệt.",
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

  if (signal) {
    signal.addEventListener("abort", () => {
      while (activeBlobUrls.length) URL.revokeObjectURL(activeBlobUrls.pop());
    }, { once: true });
  }

  async function reload() {
    while (activeBlobUrls.length) URL.revokeObjectURL(activeBlobUrls.pop());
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
                bodyNode: el(
                  "p",
                  { style: "margin:0" },
                  "Hệ thống sẽ kiểm tra điều kiện an toàn, chạy AI đánh giá trên ảnh của revision hiện tại và chuyển phiếu cho Quản trị viên xét duyệt.",
                ),
                onConfirm: async ({ close }) => {
                  const updated = await api.submitDonation(form.id, { signal });
                  close();
                  clear(bannerBox);
                  bannerBox.appendChild(
                    createAlert(
                      "success",
                      `Đã gửi xét duyệt phiếu #${form.id}`,
                      `Trạng thái hiện tại: ${updated.status}. Quản trị viên sẽ kiểm tra và phê duyệt trước khi tạo lô kho.`,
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
                bodyNode: el("p", { style: "margin:0" }, "Phiếu sẽ chuyển sang trạng thái CANCELLED và không thể gửi duyệt nữa."),
                onConfirm: async ({ close }) => {
                  await api.cancelDonation(form.id, { signal });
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
                const updated = await api.submitDonation(form.id, { signal });
                bannerBox.appendChild(createAlert("success", null, `Đã thử gửi lại. Trạng thái: ${updated.status}`));
                await reload();
              } catch (err) {
                bannerBox.appendChild(createAlert("warning", "Chưa thể gửi lại", err?.message || "Tiến trình AI đang chạy."));
              } finally {
                retryBtn.disabled = false;
              }
            },
          },
          "Thử gửi lại (nếu AI gián đoạn)",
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
            el("h2", { style: "margin:0" }, `Phiếu #${form.id} · Revision ${form.revision}`),
            renderStatusBadge("donor_form", form.status),
          ),
          el("div", { className: "inline-row" }, actionButtons),
        ),
        el(
          "p",
          { className: "small muted", style: "margin:0" },
          `Tạo lúc: ${formatDateTimeVN(form.created_at)} · Cập nhật: ${formatDateTimeVN(form.updated_at)}${form.approved_at ? ` · Duyệt lúc: ${formatDateTimeVN(form.approved_at)}` : ""}`,
        ),
        isEditable
          ? createAlert(
              "info",
              "Hướng dẫn tải ảnh minh chứng",
              "Mỗi dòng vật phẩm cần 1–3 ảnh thật (JPEG/PNG/WebP, tối đa 5 MB/ảnh) thuộc revision hiện tại. Không chụp khuôn mặt hoặc giấy tờ tùy thân.",
            )
          : null,
      );

      detailHost.appendChild(headerCard);

      for (const line of form.lines || []) {
        const gallery = el("div", { className: "image-grid" });
        const imgIds = Array.isArray(line.image_ids) ? line.image_ids : [];

        if (imgIds.length === 0) {
          gallery.appendChild(el("p", { className: "small muted", style: "margin:0" }, "Chưa có ảnh minh chứng cho revision hiện tại."));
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
                const imgEl = el("img", { src: url, alt: `Ảnh minh chứng #${imgId} dòng ${line.line_order}` });
                imgEl.addEventListener("load", () => URL.revokeObjectURL(url), { once: true });
                imgEl.addEventListener("error", () => URL.revokeObjectURL(url), { once: true });
                thumbCard.appendChild(imgEl);
                thumbCard.appendChild(el("div", { className: "small muted", style: "margin-top: 4px;" }, `Ảnh #${imgId} · rev ${form.revision}`));
              })
              .catch((err) => {
                if (err instanceof ApiError && err.code === "ABORTED") return;
                clear(thumbCard);
                thumbCard.appendChild(el("div", { className: "small field-error" }, `Lỗi tải ảnh #${imgId}: ${err?.message || "HTTP error"}`));
              });
          }
        }

        let uploadBox = null;
        if (isEditable) {
          const fileInput = el("input", {
            type: "file",
            accept: "image/jpeg,image/png,image/webp",
            className: "input input-sm",
            "aria-label": `Chọn ảnh cho dòng ${line.line_order}`,
          });
          const consentCheck = el("input", { type: "checkbox" });
          const uploadBtn = el("button", { type: "button", className: "btn btn-outline-brand btn-sm" }, "Tải ảnh lên");
          const uploadStatus = el("div", { className: "small" });

          uploadBtn.addEventListener("click", async () => {
            uploadStatus.textContent = "";
            if (!fileInput.files || !fileInput.files[0]) {
              uploadStatus.className = "small field-error";
              uploadStatus.textContent = "Vui lòng chọn tệp ảnh (JPEG, PNG hoặc WebP).";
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
                fileInput.files[0],
                { consent: true, expectedRevision: form.revision },
                { signal },
              );
              clear(bannerBox);
              bannerBox.appendChild(createAlert("success", null, `Đã tải ảnh lên cho dòng #${line.line_order}.`));
              await reload();
            } catch (err) {
              if (err instanceof ApiError && err.code === "ABORTED") return;
              uploadStatus.className = "small field-error";
              uploadStatus.textContent = err?.message || "Không tải ảnh lên được.";
            } finally {
              uploadBtn.disabled = false;
              uploadBtn.textContent = "Tải ảnh lên";
            }
          });

          uploadBox = el(
            "div",
            { className: "sub-card stack", style: "margin-top: 12px;" },
            el("strong", { className: "small" }, `Tải ảnh minh chứng cho dòng #${line.line_order} (tối đa 3 ảnh/dòng)`),
            el(
              "label",
              { className: "checkbox-row" },
              consentCheck,
              el("span", {}, "Tôi đồng ý gửi ảnh này để AI hỗ trợ đánh giá và Quản trị viên xét duyệt (ảnh không chứa khuôn mặt hoặc giấy tờ cá nhân)."),
            ),
            el("div", { className: "inline-row" }, fileInput, uploadBtn),
            uploadStatus,
          );
        }

        const attrsEntries = Object.entries(line.attributes || {});
        detailHost.appendChild(
          el(
            "section",
            { className: "card stack" },
            el(
              "div",
              { className: "inline-between" },
              el("h3", { style: "margin:0" }, `Dòng #${line.line_order}: ${line.item_type_id} (${line.subtype})`),
              renderStatusBadge("condition", line.condition),
            ),
            el(
              "p",
              { style: "margin:0" },
              `Số lượng khai báo: ${formatNumberVN(line.quantity)} · Số lượng đã được duyệt nhập kho: `,
              el("strong", {}, formatNumberVN(line.approved_quantity)),
              line.expiry_date ? ` · Hạn sử dụng: ${line.expiry_date}` : "",
            ),
            attrsEntries.length
              ? el(
                  "p",
                  { className: "small muted", style: "margin:0" },
                  `Thuộc tính: ${attrsEntries.map(([k, v]) => `${k}=${v}`).join(", ")}`,
                )
              : null,
            gallery,
            uploadBox,
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(detailHost);
      detailHost.appendChild(createAlert("danger", "Không tải được chi tiết phiếu", err?.message || "Lỗi kết nối."));
    }
  }

  reload();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      `Chi tiết phiếu quyên góp #${formId}`,
      "Quản lý ảnh minh chứng theo revision hiện tại và gửi xét duyệt.",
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
          el(
            "div",
            { className: "empty-state" },
            el("p", { style: "margin-bottom: 12px;" }, "Bạn chưa có phiếu quyên góp nào."),
            el("a", { className: "btn btn-primary", href: "#/donor/donations/new" }, "+ Tạo phiếu quyên góp"),
          ),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        forms.map((f) => {
          const summary = (f.lines || [])
            .map((l) => `${l.item_type_id} (${l.subtype}) ×${l.quantity}${l.approved_quantity ? ` [duyệt: ${l.approved_quantity}]` : ""}`)
            .join("; ");
          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${f.id}`), el("div", { className: "small muted" }, `Rev ${f.revision}`)),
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
              el("tr", {}, el("th", {}, "Mã"), el("th", {}, "Trạng thái"), el("th", {}, "Các dòng vật phẩm"), el("th", {}, "Cập nhật"), el("th", {}, "Thao tác"))),
            tbody,
          ),
        ),
      );
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được danh sách phiếu", err?.message || "Lỗi kết nối."));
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
          el("div", { className: "empty-state" }, "Chưa có cam kết phân bổ nào từ các lô quyên góp của bạn."),
        );
        return;
      }

      const tbody = el(
        "tbody",
        {},
        list.map((r) => {
          const derived = deriveCommitmentStatus(r);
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
                    title: `Xác nhận sẵn sàng giao cam kết #${r.commitment_id}`,
                    confirmLabel: isReplay ? "Đối soát / Thử lại đúng yêu cầu cũ" : `Báo sẵn sàng (${r.reserved_quantity} đơn vị)`,
                    signal,
                    bodyNode: el(
                      "div",
                      { className: "stack" },
                      isReplay
                        ? createAlert(
                            "warning",
                            "Yêu cầu báo sẵn sàng trước chưa rõ kết quả",
                            `Hệ thống khóa cố định số lượng gốc (${existingIntent.payload.quantity}) và event_key cũ để tránh ghi nhận trùng. Bấm xác nhận để gửi lại đúng yêu cầu cũ.`,
                          )
                        : null,
                      el(
                        "p",
                        { style: "margin:0" },
                        `Xác nhận trực tuyến đã chuẩn bị sẵn sàng ${formatNumberVN(isReplay ? existingIntent.payload.quantity : r.reserved_quantity)} đơn vị ${r.item_type_id} cho cam kết #${r.commitment_id}.`,
                      ),
                      el("div", { className: "field" }, el("label", { className: "field-label" }, "Ghi chú"), reasonInput),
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
                          lockModalForReplay("Đối soát / Thử lại đúng yêu cầu cũ");
                        } else {
                          clearHandoverIntent(scopeKey);
                        }
                        throw err;
                      }
                      clear(bannerBox);
                      bannerBox.appendChild(createAlert("success", null, `Đã xác nhận sẵn sàng (${intent.payload.quantity} đơn vị) cho cam kết #${r.commitment_id}.`));
                      await loadResults();
                    },
                  });
                },
              },
              hasUncertain ? "Đối soát / Thử lại" : `Báo sẵn sàng (${r.reserved_quantity})`,
            );
            actionCell.appendChild(btn);
          } else if (Number(r.reserved_quantity || 0) === 0) {
            actionCell.textContent = "Đã kết thúc";
          } else {
            actionCell.textContent = `Đã báo sẵn sàng (${formatDateTimeVN(r.ready_at)})`;
          }

          return el(
            "tr",
            {},
            el("td", {}, el("strong", {}, `#${r.commitment_id}`), el("div", { className: "small muted" }, `Run #${r.run_id} · Lô #${r.lot_id}`)),
            el("td", { className: "mono" }, r.item_type_id),
            el(
              "td",
              { className: "tabular-nums" },
              `Chốt: ${r.quantity} · Nhận: ${r.received_quantity} · Hủy: ${r.cancelled_quantity} · Giữ: ${r.reserved_quantity}`,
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
            el("caption", {}, `Các cam kết phân bổ từ nguồn cung của bạn (${formatNumberVN(list.length)} mục)`),
            el(
              "thead",
              {},
              el("tr", {}, el("th", {}, "Cam kết"), el("th", {}, "Vật phẩm"), el("th", {}, "Số lượng"), el("th", {}, "Trạng thái trực tuyến"), el("th", {}, "Thao tác"))),
            tbody,
          ),
        ),
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      clear(listHost);
      listHost.appendChild(createAlert("danger", "Không tải được kết quả", err?.message || "Lỗi kết nối."));
    }
  }

  loadResults();

  return el(
    "div",
    { className: "stack" },
    pageHeader(
      "Kết quả phân bổ & Xác nhận sẵn sàng (Donor)",
      "Hệ thống bảo mật thông tin định danh của người nhận. Khi đã chuẩn bị xong toàn bộ phần đang giữ, bạn bấm Báo sẵn sàng để người nhận xác nhận tiếp nhận.",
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
  return el("section", { className: "card" }, el("h1", {}, "Không tìm thấy trang (404)"), el("p", { className: "muted" }, "Đường dẫn Donor không hợp lệ."));
}
