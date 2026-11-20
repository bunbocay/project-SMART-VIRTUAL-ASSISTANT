(function () {
  const C = window.APP_CONSTANTS;
  const tbody = document.getElementById("runs-list-tbody");
  const alertBox = document.getElementById("history-alert");
  const detailCard = document.getElementById("run-detail-card");
  const detailTitle = document.getElementById("run-detail-title");
  const detailMeta = document.getElementById("run-detail-meta");
  const detailTbody = document.getElementById("run-detail-tbody");
  const detailFcfsTbody = document.getElementById("hist-fcfs-lines-tbody");
  const reloadBtn = document.getElementById("btn-reload-history");

  function showAlert(message, withRetry = false) {
    alertBox.className = "alert alert-danger";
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
      retryBtn.addEventListener("click", loadRuns);
      alertBox.appendChild(retryBtn);
    }
  }

  function clearAlert() {
    alertBox.classList.add("hidden");
    alertBox.textContent = "";
  }

  async function loadRuns() {
    clearAlert();
    UI.setButtonLoading(reloadBtn, true, "Đang tải...");
    try {
      const { data } = await ApiClient.listAllocationRuns();
      if (!data || !Array.isArray(data.items)) {
        throw new Error("Không tải được danh sách lần phân bổ.");
      }
      const runs = data.items;
      if (!runs.length) {
        tbody.innerHTML = `<tr><td colspan="5" class="empty-state">Chưa có lịch sử chạy phân bổ.</td></tr>`;
        return;
      }

      tbody.innerHTML = runs
        .map(
          (r) => `
        <tr>
          <td><strong>#${UI.escapeHtml(r.id)}</strong></td>
          <td>${UI.escapeHtml(r.algorithm || "FCFS")}</td>
          <td>${UI.formatDateTime(r.created_at)}</td>
          <td>
            ${
              r.is_current === 1
                ? `<span class="badge badge-success">Đang hiện hành</span>`
                : `<span class="badge badge-neutral">Lịch sử</span>`
            }
          </td>
          <td><button type="button" class="btn btn-sm" data-run-id="${UI.escapeHtml(r.id)}">Xem chi tiết</button></td>
        </tr>`
        )
        .join("");
    } catch (err) {
      showAlert(`Không tải được lịch sử phân bổ: ${err.message}`, true);
      tbody.innerHTML = `<tr><td colspan="5" class="empty-state">Không tải được lịch sử chạy phân bổ. Vui lòng bấm “Thử lại”.</td></tr>`;
    } finally {
      UI.setButtonLoading(reloadBtn, false);
    }
  }

  tbody.addEventListener("click", async (e) => {
    const runId = e.target.dataset.runId;
    if (!runId) return;
    try {
      const { data } = await ApiClient.getAllocationRun(runId);
      if (!data || !data.run || typeof data.run !== "object") {
        throw new Error("Không đọc được chi tiết phương án từ máy chủ");
      }
      const run = data.run;
      const totals = run.totals || {};

      detailTitle.textContent = `Phương án #${run.id} ${run.is_current === 1 ? "(Đang hiện hành)" : ""}`;
      detailMeta.textContent = `Thuật toán: ${run.algorithm || "FCFS"} · Thời điểm chạy: ${UI.formatDateTime(run.created_at)}`;
      document.getElementById("hist-requested").textContent = totals.requested_quantity ?? "—";
      document.getElementById("hist-allocated").textContent = totals.allocated_quantity ?? "—";
      document.getElementById("hist-remaining").textContent = totals.remaining_quantity ?? "—";

      const lines = Array.isArray(run.requests) ? run.requests : [];
      detailTbody.innerHTML = lines.length
        ? lines
            .map(
              (l) => `
            <tr>
              <td>Phiếu #${UI.escapeHtml(l.request_id)} / Dòng #${UI.escapeHtml(l.request_line_id)}</td>
              <td><strong>${UI.escapeHtml(l.name)}</strong></td>
              <td>${UI.escapeHtml(C.labelOf(C.CATEGORIES, l.category))}</td>
              <td>${UI.escapeHtml(l.quantity)}</td>
              <td>${UI.escapeHtml(l.allocated_quantity ?? 0)}</td>
              <td>${UI.escapeHtml(l.remaining_quantity ?? 0)}</td>
              <td>${C.renderFulfillmentBadge(l.fulfillment_status)}</td>
            </tr>`
            )
            .join("")
        : `<tr><td colspan="7" class="empty-state">Lần chạy này không có dòng yêu cầu nào.</td></tr>`;

      if (detailFcfsTbody) {
        const fcfsLines = Array.isArray(run.lines) ? run.lines : null;
        if (!fcfsLines) {
          detailFcfsTbody.innerHTML = `<tr><td colspan="3" class="empty-state">Không tải được chi tiết ghép lô.</td></tr>`;
        } else if (!fcfsLines.length) {
          detailFcfsTbody.innerHTML = `<tr><td colspan="3" class="empty-state">Không có dòng ghép lô nào trong lần chạy này.</td></tr>`;
        } else {
          detailFcfsTbody.innerHTML = fcfsLines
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
      }

      detailCard.classList.remove("hidden");
      detailCard.scrollIntoView({ behavior: "smooth" });
    } catch (err) {
      UI.toast(`Không tải được phương án #${runId}: ${err.message}`, "error");
    }
  });

  document.getElementById("btn-close-run-detail").addEventListener("click", () => detailCard.classList.add("hidden"));
  reloadBtn.addEventListener("click", loadRuns);
  document.addEventListener("DOMContentLoaded", loadRuns);
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) loadRuns();
  });
})();