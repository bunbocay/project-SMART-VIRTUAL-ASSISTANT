(function () {
  const form = document.getElementById("donation-form");
  const linesTbody = document.getElementById("donation-lines-tbody");
  const formAlert = document.getElementById("donation-form-alert");
  const submitBtn = document.getElementById("btn-submit-donation");
  const aiPanel = document.getElementById("ai-panel");
  const aiText = document.getElementById("ai-input-text");
  const aiBtn = document.getElementById("btn-ai-parse");
  const aiFeedback = document.getElementById("ai-feedback");
  const listTbody = document.getElementById("donations-list-tbody");
  const detailCard = document.getElementById("donation-detail-card");
  const detailBody = document.getElementById("donation-detail-body");
  const detailTitle = document.getElementById("donation-detail-title");

  function addLine(data = {}) {
    linesTbody.appendChild(FormLines.createRowElement("donation", data));
  }

  function resetLines(lines = [{}]) {
    linesTbody.innerHTML = "";
    (lines.length ? lines : [{}]).forEach((line) => addLine(line));
  }

  // Chuyển chế độ Nhập thủ công / AI
  document.querySelectorAll(".mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".mode-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      aiPanel.classList.toggle("hidden", btn.dataset.mode !== "ai");
    });
  });

  // Thêm / xóa dòng món
  document.getElementById("btn-add-donation-line").addEventListener("click", () => addLine());
  linesTbody.addEventListener("click", (e) => {
    if (e.target.dataset.action === "remove-row") {
      if (linesTbody.querySelectorAll("tr.line-row").length <= 1) {
        UI.toast("Phiếu quyên góp phải có ít nhất 1 dòng món.", "warning");
        return;
      }
      e.target.closest("tr.line-row").remove();
    }
  });

  // Phân tích bằng AI (3 trạng thái: READY / NEEDS_CLARIFICATION / UNAVAILABLE)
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
      const { data } = await ApiClient.parseWithAI("donation", text);
      if (data.status === "UNAVAILABLE") {
        aiFeedback.className = "alert alert-warning";
        aiFeedback.textContent = data.message || "AI hiện chưa sẵn sàng. Bạn có thể tiếp tục nhập thủ công bên dưới.";
        return;
      }

      if (data.draft) {
        document.getElementById("donor-name").value = data.draft.donor_name || "";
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

  // Gửi phiếu quyên góp (POST /api/donations/)
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    FormLines.clearErrors(form);
    formAlert.classList.add("hidden");

    const payload = {
      donor_name: document.getElementById("donor-name").value.trim(),
      lines: FormLines.collectLines(linesTbody, "donation"),
    };

    // Kiểm tra sơ bộ phía UI (server vẫn là nguồn kiểm định cuối cùng)
    let hasLocalError = false;
    if (!payload.donor_name) {
      FormLines.markFieldError(form, "donor_name", "Vui lòng nhập tên người quyên góp.");
      hasLocalError = true;
    }
    payload.lines.forEach((line, idx) => {
      if (!line.name) { FormLines.markFieldError(form, `lines.${idx}.name`, "Bắt buộc"); hasLocalError = true; }
      if (!line.category) { FormLines.markFieldError(form, `lines.${idx}.category`, "Bắt buộc"); hasLocalError = true; }
      if (!Number.isInteger(line.quantity) || line.quantity <= 0) {
        FormLines.markFieldError(form, `lines.${idx}.quantity`, "Số nguyên > 0"); hasLocalError = true;
      }
      if (!line.condition) { FormLines.markFieldError(form, `lines.${idx}.condition`, "Bắt buộc"); hasLocalError = true; }
    });
    if (hasLocalError) return;

    UI.setButtonLoading(submitBtn, true, "Đang gửi phiếu...");
    try {
      const res = await ApiClient.createDonation(payload);
      if (res.status === 201) {
        UI.toast("Đã tiếp nhận phiếu quyên góp và tạo lô trong kho ảo.", "success");
        form.reset();
        resetLines([{}]);
        await loadDonations();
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

  async function loadDonations() {
    try {
      const { data } = await ApiClient.listDonations();
      if (!data || !Array.isArray(data.items)) throw new Error("Không tải được danh sách phiếu quyên góp.");
      const list = data.items;
      if (!list.length) {
        listTbody.innerHTML = `<tr><td colspan="5" class="empty-state">Chưa có phiếu quyên góp nào.</td></tr>`;
        return;
      }
      listTbody.innerHTML = list
        .map(
          (d) => `
        <tr>
          <td>#${UI.escapeHtml(d.id)}</td>
          <td><strong>${UI.escapeHtml(d.donor_name)}</strong></td>
          <td>${Array.isArray(d.lines) ? d.lines.length : d.line_count ?? "—"}</td>
          <td>${UI.formatDateTime(d.accepted_at || d.created_at)}</td>
          <td><button type="button" class="btn btn-sm" data-view="${d.id}">Xem chi tiết</button></td>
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
      const { data } = await ApiClient.getDonation(id);
      detailTitle.textContent = `Chi tiết phiếu quyên góp #${data.id}`;
      detailBody.innerHTML = `
        <p><strong>Người quyên góp:</strong> ${UI.escapeHtml(data.donor_name)} · <strong>Tiếp nhận:</strong> ${UI.formatDateTime(data.accepted_at)}</p>
        <div class="table-wrap" style="margin-top:10px;">
          <table>
            <thead>
              <tr>
                <th>Mã lô</th>
                <th>Tên món</th>
                <th>Danh mục</th>
                <th>Số lượng</th>
                <th>Tình trạng</th>
                <th>Hạn dùng</th>
              </tr>
            </thead>
            <tbody>
              ${(data.lines || [])
                .map(
                  (l) => `<tr>
                    <td>${l.item_id !== undefined && l.item_id !== null ? `#${UI.escapeHtml(l.item_id)}` : "—"}</td>
                    <td>${UI.escapeHtml(l.name)}</td>
                    <td>${UI.escapeHtml(APP_CONSTANTS.labelOf(APP_CONSTANTS.CATEGORIES, l.category))}</td>
                    <td>${l.quantity}</td>
                    <td>${UI.escapeHtml(APP_CONSTANTS.labelOf(APP_CONSTANTS.DONATION_CONDITIONS, l.condition))}</td>
                    <td>${UI.escapeHtml(l.expiry_date || "—")}</td>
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

  document.getElementById("btn-close-donation-detail").addEventListener("click", () => detailCard.classList.add("hidden"));
  document.getElementById("btn-reload-donations").addEventListener("click", loadDonations);

  document.addEventListener("DOMContentLoaded", () => {
    resetLines([{}]);
    loadDonations();
  });
})();