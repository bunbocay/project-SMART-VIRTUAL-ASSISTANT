(function () {
  const C = window.APP_CONSTANTS;
  const runBtn = document.getElementById("btn-run-fcfs");
  const reloadBtn = document.getElementById("btn-reload-current");
  const alertBox = document.getElementById("alloc-alert");
  const metaEl = document.getElementById("current-run-meta");
  const totReq = document.getElementById("tot-requested");
  const totAlloc = document.getElementById("tot-allocated");
  const totRem = document.getElementById("tot-remaining");
  const tbody = document.getElementById("alloc-lines-tbody");
  const fcfsLinesTbody = document.getElementById("alloc-fcfs-lines-tbody");

  function isPlainObject(v) {
    return v !== null && typeof v === "object" && !Array.isArray(v);
  }

  function showAlert(message, type = "danger", withRetry = false) {
    alertBox.className = `alert alert-${type}`;
    alertBox.textContent = "";

    const span = document.createElement("span");
    span.textContent = message;
    alertBox.appendChild(span);

    if (withRetry) {
      const retryBtn = document.createElement("button");
      retryBtn.type = "button";
      retryBtn.className = "btn btn-sm";
      retryBtn.style.marginLeft = "10px";
      retryBtn.textContent = "Thử lại";
      retryBtn.addEventListener("click", loadCurrent);
      alertBox.appendChild(retryBtn);
    }
  }

  function clearAlert() {
    alertBox.classList.add("hidden");
    alertBox.textContent = "";
  }

  function renderEmpty() {
    metaEl.textContent = "Chưa có phương án phân bổ hiện hành.";
    totReq.textContent = "—";
    totAlloc.textContent = "—";
    totRem.textContent = "—";
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state">Chưa có phương án phân bổ hiện hành.</td></tr>`;
    if (fcfsLinesTbody) {
      fcfsLinesTbody.innerHTML = `<tr><td colspan="3" class="empty-state">Chưa có phương án phân bổ hiện hành.</td></tr>`;
    }
  }

  function renderLoadError(message) {
    const errText = message || "Không tải được phương án phân bổ hiện hành.";
    showAlert(`Không tải được phương án phân bổ hiện hành: ${errText}`, "danger", true);
    metaEl.textContent = "Không tải được phương án phân bổ hiện hành.";
    totReq.textContent = "Không tải được";
    totAlloc.textContent = "Không tải được";
    totRem.textContent = "Không tải được";
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state">Không tải được dữ liệu phân bổ. Vui lòng bấm “Thử lại”.</td></tr>`;
    if (fcfsLinesTbody) {
      fcfsLinesTbody.innerHTML = `<tr><td colspan="3" class="empty-state">Không tải được chi tiết ghép lô FCFS.</td></tr>`;
    }
  }

  function renderFcfsLines(runLines) {
    if (!fcfsLinesTbody) return;
    if (!Array.isArray(runLines)) {
      fcfsLinesTbody.innerHTML = `<tr><td colspan="3" class="empty-state">Không tải được chi tiết ghép lô.</td></tr>`;
      return;
    }
    if (!runLines.length) {
      fcfsLinesTbody.innerHTML = `<tr><td colspan="3" class="empty-state">Không có dòng ghép lô nào được phân bổ trong lần chạy này.</td></tr>`;
      return;
    }

    fcfsLinesTbody.innerHTML = runLines
      .map(
        (m) => `
      <tr>
        <td>#${UI.escapeHtml(m.item_id)}</td>
        <td>#${UI.escapeHtml(m.request_line_id)}</td>
        <td><strong>${UI.escapeHtml(m.allocated_quantity ?? 0)}</strong></td>
      </tr>`
      )
      .join("");
  }

  function renderRun(run) {
    if (run === null) {
      renderEmpty();
      return;
    }
    if (!isPlainObject(run)) {
      throw new Error("Phản hồi phương án phân bổ không đúng cấu trúc.");
    }

    const totals = isPlainObject(run.totals) ? run.totals : {};
    metaEl.textContent = `Lần #${run.id} · Thuật toán: ${run.algorithm || "FCFS"} · Thời điểm chạy: ${UI.formatDateTime(run.created_at)}`;
    totReq.textContent = totals.requested_quantity ?? "—";
    totAlloc.textContent = totals.allocated_quantity ?? "—";
    totRem.textContent = totals.remaining_quantity ?? "—";

    // Đọc trực tiếp run.requests từ backend, giữ hiển thị đầy đủ cả các dòng có allocated_quantity = 0
    const requests = Array.isArray(run.requests) ? run.requests : [];
    if (!requests.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="empty-state">Lần chạy này không có dòng yêu cầu nào.</td></tr>`;
    } else {
      tbody.innerHTML = requests
        .map(
          (line) => `
        <tr>
          <td>Phiếu #${UI.escapeHtml(line.request_id)} / Dòng #${UI.escapeHtml(line.request_line_id)}</td>
          <td><strong>${UI.escapeHtml(line.name)}</strong></td>
          <td>${UI.escapeHtml(C.labelOf(C.CATEGORIES, line.category))}</td>
          <td>${UI.escapeHtml(line.quantity)}</td>
          <td>${UI.escapeHtml(line.allocated_quantity ?? 0)}</td>
          <td>${UI.escapeHtml(line.remaining_quantity ?? 0)}</td>
          <td>${C.renderFulfillmentBadge(line.fulfillment_status)}</td>
        </tr>`
        )
        .join("");
    }

    // Hiển thị bảng giải thích ghép lô FCFS trực tiếp từ run.lines (không tự tính ở JS)
    renderFcfsLines(run.lines);
  }

  async function loadCurrent() {
    clearAlert();
    UI.setButtonLoading(reloadBtn, true, "Đang tải...");
    try {
      const { data } = await ApiClient.getCurrentAllocation();
      if (!isPlainObject(data) || !Object.prototype.hasOwnProperty.call(data, "run")) {
        throw new Error("Không đọc được phương án hiện hành từ máy chủ.");
      }
      renderRun(data.run);
    } catch (err) {
      renderLoadError(err.message);
    } finally {
      UI.setButtonLoading(reloadBtn, false);
    }
  }

  runBtn.addEventListener("click", () => {
    UI.confirmDialog({
      title: "Chạy phương án phân bổ FCFS mới?",
      message: "Tạo phương án mới từ dữ liệu hiện tại. Lịch sử cũ vẫn được lưu và số lượng kho gốc không thay đổi.",
      confirmLabel: "Chạy phân bổ",
      onConfirm: async () => {
        clearAlert();
        UI.setButtonLoading(runBtn, true, "Đang tính phân bổ...");
        try {
          const { data } = await ApiClient.runAllocation();
          const run = isPlainObject(data) && isPlainObject(data.run) ? data.run : data;
          if (!isPlainObject(run)) {
            throw new Error("Không đọc được kết quả phân bổ từ máy chủ.");
          }
          UI.toast("Đã tạo phương án phân bổ FCFS mới.", "success");
          renderRun(run);
        } catch (err) {
          showAlert(err.message || "Chạy phân bổ thất bại.", "danger", true);
        } finally {
          UI.setButtonLoading(runBtn, false);
        }
      },
    });
  });

  reloadBtn.addEventListener("click", loadCurrent);
  document.addEventListener("DOMContentLoaded", loadCurrent);
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) loadCurrent();
  });
})();