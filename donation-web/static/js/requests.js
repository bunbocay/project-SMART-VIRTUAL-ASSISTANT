(function () {
  const C = window.APP_CONSTANTS;
  const form = document.getElementById("request-form");
  const linesTbody = document.getElementById("request-lines-tbody");
  const formAlert = document.getElementById("request-form-alert");
  const submitBtn = document.getElementById("btn-submit-request");
  const aiPanel = document.getElementById("ai-panel");
  const aiText = document.getElementById("ai-input-text");
  const aiBtn = document.getElementById("btn-ai-parse");
  const aiFeedback = document.getElementById("ai-feedback");
  const listTbody = document.getElementById("requests-list-tbody");
  const detailCard = document.getElementById("request-detail-card");
  const detailBody = document.getElementById("request-detail-body");
  const detailTitle = document.getElementById("request-detail-title");

  function addLine(data = {}) {
    linesTbody.appendChild(FormLines.createRowElement("request", data));
  }

  function resetLines(lines = [{}]) {
    linesTbody.innerHTML = "";
    (lines.length ? lines : [{}]).forEach((line) => addLine(line));
  }

  document.querySelectorAll(".mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".mode-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      aiPanel.classList.toggle("hidden", btn.dataset.mode !== "ai");
    });
  });

  document.getElementById("btn-add-request-line").addEventListener("click", () => addLine());
  linesTbody.addEventListener("click", (e) => {
    if (e.target.dataset.action === "remove-row") {
      if (linesTbody.querySelectorAll("tr.line-row").length <= 1) {
        UI.toast("Phiếu yêu cầu phải có ít nhất 1 dòng món.", "warning");
        return;
      }
      e.target.closest("tr.line-row").remove();
    }
  });

  aiBtn.addEventListener("click", async () => {
    const text = aiText.value.trim();
    if (!text) {
      UI.toast("Vui lòng dán nội dung cần AI phân tích.", "warning");
      return;
    }

    UI.setButtonLoading(aiBtn, true, "Đang phân tích...");
    aiFeedback.classList.add("hidden");
    FormLines.clearErrors(form);

    try {
      const { data } = await ApiClient.parseWithAI("request", text);
      if (data.status === "UNAVAILABLE") {
        aiFeedback.className = "alert alert-warning";
        aiFeedback.textContent = data.message || "AI chưa sẵn sàng. Văn bản vẫn được giữ nguyên để nhập thủ công.";
        return;
      }

      if (data.draft) {
        document.getElementById("recipient-name").value = data.draft.recipient_name || "";
        document.getElementById("organization").value = data.draft.organization || "";
        resetLines(Array.isArray(data.draft.lines) && data.draft.lines.length ? data.draft.lines : [{}]);
      }

      if (data.status === "READY") {
        aiFeedback.className = "alert alert-success";
        aiFeedback.textContent = "Vui lòng kiểm tra thông tin trước khi gửi phiếu.";
      } else if (data.status === "NEEDS_CLARIFICATION") {
        aiFeedback.className = "alert alert-warning";
        aiFeedback.textContent = data.message || "Bản nháp còn thiếu thông tin. Vui lòng bổ sung các trường được đánh dấu.";
        (data.missing_fields || []).forEach((field) => {
          FormLines.markFieldError(form, field, "Trường cần bổ sung");
        });
      }
    } catch (err) {
      aiFeedback.className = "alert alert-danger";
      aiFeedback.textContent = err.message;
    } finally {
      UI.setButtonLoading(aiBtn, false);
    }
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    FormLines.clearErrors(form);
    formAlert.classList.add("hidden");

    const payload = {
      recipient_name: document.getElementById("recipient-name").value.trim(),
      organization: document.getElementById("organization").value.trim(),
      lines: FormLines.collectLines(linesTbody, "request"),
    };

    let hasLocalError = false;
    if (!payload.recipient_name) {
      FormLines.markFieldError(form, "recipient_name", "Vui lòng nhập tên người đại diện.");
      hasLocalError = true;
    }
    if (!payload.organization) {
      FormLines.markFieldError(form, "organization", "Vui lòng nhập tên tổ chức / mái ấm.");
      hasLocalError = true;
    }
    payload.lines.forEach((line, idx) => {
      if (!line.name) { FormLines.markFieldError(form, `lines.${idx}.name`, "Bắt buộc"); hasLocalError = true; }
      if (!line.category) { FormLines.markFieldError(form, `lines.${idx}.category`, "Bắt buộc"); hasLocalError = true; }
      if (!Number.isInteger(line.quantity) || line.quantity <= 0) {
        FormLines.markFieldError(form, `lines.${idx}.quantity`, "Số nguyên > 0"); hasLocalError = true;
      }
      if (!line.min_condition) {
        FormLines.markFieldError(form, `lines.${idx}.min_condition`, "Chọn GOOD hoặc USABLE"); hasLocalError = true;
      }
    });
    if (hasLocalError) return;

    UI.setButtonLoading(submitBtn, true, "Đang gửi phiếu...");
    try {
      const res = await ApiClient.createRequest(payload);
      if (res.status === 201) {
        UI.toast("Đã tiếp nhận phiếu yêu cầu.", "success");
        form.reset();
        resetLines([{}]);
        await loadRequests();
      }
    } catch (err) {
      if (err.status === 422 && err.detail) {
        FormLines.applyFastApi422(form, err.detail);
      }
      formAlert.className = "alert alert-danger";
      formAlert.textContent = err.message;
    } finally {
      UI.setButtonLoading(submitBtn, false);
    }
  });

  async function loadRequests() {
    try {
      const { data } = await ApiClient.listRequests();
      if (!data || !Array.isArray(data.items)) throw new Error("Không tải được danh sách phiếu yêu cầu.");
      const list = data.items;
      if (!list.length) {
        listTbody.innerHTML = `<tr><td colspan="6" class="empty-state">Chưa có phiếu yêu cầu nào.</td></tr>`;
        return;
      }
      listTbody.innerHTML = list
        .map(
          (r) => `
        <tr>
          <td>#${UI.escapeHtml(r.id)}</td>
          <td>${UI.escapeHtml(r.recipient_name)}</td>
          <td><strong>${UI.escapeHtml(r.organization)}</strong></td>
          <td>${C.renderFulfillmentBadge(r.fulfillment_status)}</td>
          <td>${UI.formatDateTime(r.accepted_at || r.created_at)}</td>
          <td><button type="button" class="btn btn-sm" data-view="${r.id}">Xem chi tiết</button></td>
        </tr>`
        )
        .join("");
    } catch (err) {
      UI.toast(err.message, "error");
    }
  }

  listTbody.addEventListener("click", async (e) => {
    const id = e.target.dataset.view;
    if (!id) return;
    try {
      const { data } = await ApiClient.getRequest(id);
      detailTitle.textContent = `Chi tiết phiếu yêu cầu #${data.id}`;
      detailBody.innerHTML = `
        <p><strong>Người đại diện:</strong> ${UI.escapeHtml(data.recipient_name)} ·
           <strong>Tổ chức:</strong> ${UI.escapeHtml(data.organization)} ·
           ${C.renderFulfillmentBadge(data.fulfillment_status)}</p>
        <div class="table-wrap" style="margin-top:10px;">
          <table>
            <thead>
              <tr>
                <th>Thứ tự</th>
                <th>Tên món</th>
                <th>Danh mục</th>
                <th>Số lượng yêu cầu</th>
                <th>Tình trạng tối thiểu</th>
                <th>Đã phân bổ</th>
                <th>Còn thiếu</th>
                <th>Trạng thái</th>
              </tr>
            </thead>
            <tbody>
              ${(data.lines || [])
                .map(
                  (l) => `<tr>
                    <td>${l.line_order !== undefined && l.line_order !== null ? UI.escapeHtml(l.line_order) : "—"}</td>
                    <td>${UI.escapeHtml(l.name)}</td>
                    <td>${UI.escapeHtml(C.labelOf(C.CATEGORIES, l.category))}</td>
                    <td>${l.quantity}</td>
                    <td>${UI.escapeHtml(C.labelOf(C.REQUEST_MIN_CONDITIONS, l.min_condition))}</td>
                    <td>${l.allocated_quantity ?? "—"}</td>
                    <td>${l.remaining_quantity ?? "—"}</td>
                    <td>${C.renderFulfillmentBadge(l.fulfillment_status)}</td>
                  </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `;
      detailCard.classList.remove("hidden");
    } catch (err) {
      UI.toast(err.message, "error");
    }
  });

  document.getElementById("btn-close-request-detail").addEventListener("click", () => detailCard.classList.add("hidden"));
  document.getElementById("btn-reload-requests").addEventListener("click", loadRequests);

  document.addEventListener("DOMContentLoaded", () => {
    resetLines([{}]);
    loadRequests();
  });
})();