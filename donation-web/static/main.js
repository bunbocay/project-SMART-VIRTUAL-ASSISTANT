(function () {
  const kpiItems = document.getElementById("kpi-items");
  const kpiDonations = document.getElementById("kpi-donations");
  const kpiRequests = document.getElementById("kpi-requests");
  const runSummary = document.getElementById("current-run-summary");
  const alertBox = document.getElementById("dashboard-alert");
  const refreshBtn = document.getElementById("btn-refresh-dashboard");

  function isPlainObject(v) {
    return v !== null && typeof v === "object" && !Array.isArray(v);
  }

  /**
   * Validate contract V2 cho danh sách rồi lấy `total` (nếu là số nguyên không âm hợp lệ)
   * hoặc `items.length`. Trả null nếu payload sai schema để báo "Không tải được".
   */
  function extractValidatedCount(payload) {
    if (!isPlainObject(payload) || !Array.isArray(payload.items)) {
      return null;
    }
    if (
      typeof payload.total === "number" &&
      Number.isSafeInteger(payload.total) &&
      payload.total >= 0
    ) {
      return payload.total;
    }
    return payload.items.length;
  }

  function showDashboardAlert(message) {
    alertBox.className = "alert alert-danger";
    alertBox.textContent = "";

    const span = document.createElement("span");
    span.textContent = message;
    alertBox.appendChild(span);

    const retryBtn = document.createElement("button");
    retryBtn.type = "button";
    retryBtn.className = "btn btn-sm";
    retryBtn.style.marginLeft = "10px";
    retryBtn.textContent = "Thử lại";
    retryBtn.addEventListener("click", loadDashboard);
    alertBox.appendChild(retryBtn);
  }

  function renderKpi(el, settledResult) {
    if (settledResult.status === "fulfilled") {
      const count = extractValidatedCount(settledResult.value.data);
      if (count !== null) {
        el.textContent = String(count);
        return true;
      }
    }
    el.textContent = "Không tải được";
    return false;
  }

  async function loadDashboard() {
    UI.setButtonLoading(refreshBtn, true, "Đang tải...");
    alertBox.classList.add("hidden");
    alertBox.textContent = "";

    const results = await Promise.allSettled([
      ApiClient.listItems(),
      ApiClient.listDonations(),
      ApiClient.listRequests(),
      ApiClient.getCurrentAllocation(),
    ]);

    const [itemsRes, donationsRes, requestsRes, currentRes] = results;

    const okItems = renderKpi(kpiItems, itemsRes);
    const okDonations = renderKpi(kpiDonations, donationsRes);
    const okRequests = renderKpi(kpiRequests, requestsRes);

    let okCurrent = false;
    if (currentRes.status === "fulfilled") {
      const payload = currentRes.value.data;
      if (isPlainObject(payload) && Object.prototype.hasOwnProperty.call(payload, "run")) {
        if (payload.run === null) {
          okCurrent = true;
          runSummary.innerHTML = `<p class="muted">Chưa có phương án phân bổ hiện hành.</p>`;
        } else if (isPlainObject(payload.run)) {
          okCurrent = true;
          const run = payload.run;
          const totals = isPlainObject(run.totals) ? run.totals : {};
          runSummary.innerHTML = `
            <p><strong>Lần #${UI.escapeHtml(run.id)}</strong> (${UI.escapeHtml(run.algorithm || "FCFS")}) · Chạy lúc ${UI.formatDateTime(run.created_at)}</p>
            <p class="muted" style="margin-top:6px;">
              Tổng nhu cầu: <strong>${UI.escapeHtml(totals.requested_quantity ?? "—")}</strong> đơn vị ·
              Đã đề xuất: <strong>${UI.escapeHtml(totals.allocated_quantity ?? "—")}</strong> đơn vị ·
              Còn thiếu: <strong>${UI.escapeHtml(totals.remaining_quantity ?? "—")}</strong> đơn vị
            </p>
          `;
        }
      }
    }

    if (!okCurrent) {
      runSummary.innerHTML = `
        <p class="muted" style="color:var(--danger, #b91c1c);">
          Không tải được phương án phân bổ hiện hành.
        </p>
      `;
    }

    if (!okItems || !okDonations || !okRequests || !okCurrent) {
      showDashboardAlert("Một số nguồn dữ liệu không tải được. Vui lòng kiểm tra kết nối và thử lại.");
    }

    UI.setButtonLoading(refreshBtn, false);
  }

  refreshBtn.addEventListener("click", loadDashboard);
  document.addEventListener("DOMContentLoaded", loadDashboard);
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) loadDashboard();
  });
})();