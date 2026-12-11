(function () {
  const C = window.APP_CONSTANTS;
  const tbody = document.getElementById("inventory-tbody");
  const alertBox = document.getElementById("inventory-alert");
  const modal = document.getElementById("item-modal");
  const form = document.getElementById("item-form");
  const modalAlert = document.getElementById("item-form-alert");
  const modalTitle = document.getElementById("item-modal-title");
  const saveBtn = document.getElementById("btn-save-item");

  const MAX_ITEM_QUANTITY = 1000000;
  const ELIGIBLE_CONDITIONS = ["GOOD", "USABLE"];

  let currentItems = [];

  function populateSelect(id, list, includeAllLabel) {
    const el = document.getElementById(id);
    if (!el) return;
    el.innerHTML =
      (includeAllLabel ? `<option value="">${includeAllLabel}</option>` : "") +
      list.map((o) => `<option value="${o.value}">${o.label}</option>`).join("");
  }

  function initDropdowns() {
    populateSelect("filter-category", C.CATEGORIES, "Tất cả danh mục");
    populateSelect("filter-condition", C.DONATION_CONDITIONS, "Tất cả tình trạng");
    populateSelect("filter-status", C.ITEM_STATUSES, "Tất cả trạng thái");
    populateSelect("item-category", C.CATEGORIES, "-- Chọn danh mục --");
    populateSelect("item-condition", C.DONATION_CONDITIONS, "-- Chọn tình trạng --");
    populateSelect("item-status", C.ITEM_STATUSES, "-- Chọn trạng thái --");
  }

  function showAlert(msg, type = "danger") {
    alertBox.className = `alert alert-${type}`;
    alertBox.textContent = msg;
  }

  function clearAlert() {
    alertBox.classList.add("hidden");
  }

  function showModalAlert(msg, type = "danger") {
    if (!modalAlert) return;
    modalAlert.className = `alert alert-${type}`;
    modalAlert.textContent = msg;
  }

  function clearModalAlert() {
    if (!modalAlert) return;
    modalAlert.classList.add("hidden");
    modalAlert.textContent = "";
  }

  function clearFieldErrors() {
    form.querySelectorAll(".field-error").forEach((el) => {
      el.textContent = "";
    });
  }

  function setFieldError(field, message) {
    const el = form.querySelector(`.field-error[data-err="${field}"]`);
    if (el) el.textContent = message;
  }

  function applyServerValidationErrors(detail) {
    if (!Array.isArray(detail)) return;
    detail.forEach((entry) => {
      if (!entry || !Array.isArray(entry.loc)) return;
      const field = entry.loc[entry.loc.length - 1];
      if (typeof field === "string") {
        setFieldError(field, entry.msg || "Giá trị chưa hợp lệ.");
      }
    });
  }

  function getTodayIsoDate() {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }

  function renderStatusBadge(status) {
    const meta = C.ITEM_STATUSES.find((s) => s.value === status);
    const badgeClass = meta ? meta.badge : "badge-neutral";
    return `<span class="badge ${badgeClass}">${UI.escapeHtml(status || "—")}</span>`;
  }

  function renderTable(items) {
    if (!items || items.length === 0) {
      tbody.innerHTML = `<tr><td colspan="10" class="empty-state">Chưa có dữ liệu lô đồ trong kho ảo.</td></tr>`;
      return;
    }

    tbody.innerHTML = items
      .map(
        (it) => `
      <tr>
        <td>#${UI.escapeHtml(it.id)}</td>
        <td><strong>${UI.escapeHtml(it.name)}</strong></td>
        <td>${UI.escapeHtml(C.labelOf(C.CATEGORIES, it.category))}</td>
        <td>${it.quantity ?? "—"}</td>
        <td>${it.reserved_quantity ?? 0}</td>
        <td>${it.available_quantity ?? "—"}</td>
        <td>${UI.escapeHtml(C.labelOf(C.DONATION_CONDITIONS, it.condition))}</td>
        <td>${renderStatusBadge(it.status)}</td>
        <td>${UI.escapeHtml(it.expiry_date || "—")}</td>
        <td>
          <div class="btn-group">
            <button type="button" class="btn btn-sm" data-edit="${it.id}">Sửa</button>
            <button type="button" class="btn btn-sm btn-danger" data-delete="${it.id}">Xóa</button>
          </div>
        </td>
      </tr>`
      )
      .join("");
  }

  async function loadItems() {
    clearAlert();
    try {
      const { data } = await ApiClient.listItems({
        search: document.getElementById("filter-search").value.trim(),
        category: document.getElementById("filter-category").value,
        condition: document.getElementById("filter-condition").value,
        status: document.getElementById("filter-status").value,
      });
      if (!data || !Array.isArray(data.items)) {
        throw new Error("Không tải được danh sách lô đồ.");
      }
      currentItems = data.items;
      renderTable(currentItems);
    } catch (err) {
      showAlert(err.message, "danger");
    }
  }

  function openModal(item = null) {
    form.reset();
    clearFieldErrors();
    clearModalAlert();
    document.getElementById("item-id-hidden").value = item ? item.id : "";
    modalTitle.textContent = item ? `Cập nhật lô #${item.id}` : "Thêm lô đồ thủ công";
    if (item) {
      document.getElementById("item-name").value = item.name || "";
      document.getElementById("item-category").value = item.category || "";
      document.getElementById("item-quantity").value = item.quantity ?? "";
      document.getElementById("item-condition").value = item.condition || "";
      // Giữ nguyên trạng thái hiện có của lô (không tự override BLOCKED hợp lệ lúc edit)
      document.getElementById("item-status").value = item.status || "";
      document.getElementById("item-expiry").value = item.expiry_date || "";
    } else {
      // Để người vận hành chọn trạng thái rõ ràng khi thêm lô thủ công
      document.getElementById("item-status").value = "";
    }
    modal.classList.remove("hidden");
  }

  function closeModal() {
    modal.classList.add("hidden");
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearFieldErrors();
    clearModalAlert();

    const id = document.getElementById("item-id-hidden").value;
    const name = document.getElementById("item-name").value.trim();
    const category = document.getElementById("item-category").value;
    const rawQuantity = document.getElementById("item-quantity").value.trim();
    const quantity = rawQuantity === "" ? NaN : Number(rawQuantity);
    const condition = document.getElementById("item-condition").value;
    const status = document.getElementById("item-status").value;
    const expiryDate = document.getElementById("item-expiry").value.trim();

    let hasError = false;

    if (!name) {
      setFieldError("name", "Vui lòng nhập tên món.");
      hasError = true;
    }
    if (!category) {
      setFieldError("category", "Vui lòng chọn danh mục.");
      hasError = true;
    }
    if (
      rawQuantity === "" ||
      !Number.isSafeInteger(quantity) ||
      quantity < 0 ||
      quantity > MAX_ITEM_QUANTITY
    ) {
      setFieldError(
        "quantity",
        `Vui lòng nhập số nguyên từ 0 đến ${MAX_ITEM_QUANTITY.toLocaleString("vi-VN")}.`
      );
      hasError = true;
    }
    if (!condition) {
      setFieldError("condition", "Vui lòng chọn tình trạng.");
      hasError = true;
    }
    if (!status || !C.ITEM_STATUSES.some((s) => s.value === status)) {
      setFieldError("status", "Vui lòng chọn trạng thái hợp lệ (AVAILABLE hoặc BLOCKED).");
      hasError = true;
    }

    // Nếu thực phẩm/thức uống không đủ hạn hoặc tình trạng không phải GOOD/USABLE:
    // yêu cầu trạng thái BLOCKED; không chặn lưu khi trạng thái là BLOCKED.
    const isPerishable = C.PERISHABLE_CATEGORIES.includes(category);
    const isConditionIneligible = Boolean(condition) && !ELIGIBLE_CONDITIONS.includes(condition);
    const isPerishableInsufficientExpiry =
      isPerishable && (!expiryDate || expiryDate <= getTodayIsoDate());

    if (status === "AVAILABLE") {
      if (isConditionIneligible) {
        setFieldError(
          "status",
          'Tình trạng khác "Tốt" / "Dùng được" bắt buộc chọn trạng thái BLOCKED.'
        );
        hasError = true;
      } else if (isPerishableInsufficientExpiry) {
        setFieldError(
          "status",
          "Thực phẩm/thức uống chưa có hạn dùng hoặc không đủ hạn bắt buộc chọn trạng thái BLOCKED."
        );
        setFieldError(
          "expiry_date",
          "Cần hạn dùng sau ngày hiện tại nếu lưu ở trạng thái AVAILABLE."
        );
        hasError = true;
      }
    }

    if (hasError) return;

    const payload = {
      name,
      category,
      quantity,
      condition,
      status: document.getElementById("item-status").value,
      expiry_date: expiryDate || null,
    };

    UI.setButtonLoading(saveBtn, true, "Đang lưu...");
    try {
      if (id) {
        await ApiClient.updateItem(id, payload);
        UI.toast("Đã cập nhật lô đồ.", "success");
      } else {
        const res = await ApiClient.createItem(payload);
        if (res.status === 201 || res.status === 200) {
          UI.toast("Đã thêm lô đồ mới vào kho ảo.", "success");
        }
      }
      closeModal();
      await loadItems();
    } catch (err) {
      // Giữ nguyên dữ liệu trong form/modal; không chỉnh sửa dữ liệu local
      if (err.status === 422 && err.detail) {
        applyServerValidationErrors(err.detail);
      }
      const msg =
        err.status === 409
          ? err.message || "Lô đồ đang thuộc phương án phân bổ hiện hành."
          : err.message;
      showModalAlert(msg, err.status === 409 ? "warning" : "danger");
      showAlert(msg, err.status === 409 ? "warning" : "danger");
      UI.toast(msg, "error");
    } finally {
      UI.setButtonLoading(saveBtn, false);
    }
  });

  tbody.addEventListener("click", (e) => {
    const editId = e.target.dataset.edit;
    const deleteId = e.target.dataset.delete;
    if (editId) {
      const found = currentItems.find((i) => String(i.id) === String(editId));
      if (found) openModal(found);
    }
    if (deleteId) {
      UI.confirmDialog({
        title: `Xóa mềm lô đồ #${deleteId}?`,
        message: "Không thể xóa lô đang được sử dụng trong phương án phân bổ hiện hành.",
        confirmLabel: "Xác nhận xóa",
        onConfirm: async () => {
          try {
            const res = await ApiClient.deleteItem(deleteId); // HTTP 204: không parse JSON
            if (res.status === 204) {
              UI.toast(`Đã xóa mềm lô #${deleteId}.`, "success");
              await loadItems();
            }
          } catch (err) {
            const msg =
              err.status === 409
                ? err.message || "Lô đồ đang thuộc phương án phân bổ hiện hành."
                : err.message;
            showAlert(msg, err.status === 409 ? "warning" : "danger");
            UI.toast(msg, "error");
          }
        },
      });
    }
  });

  document.getElementById("btn-open-create-item").addEventListener("click", () => openModal(null));
  document.getElementById("btn-close-item-modal").addEventListener("click", closeModal);
  document.getElementById("btn-cancel-item-modal").addEventListener("click", closeModal);
  document.getElementById("btn-apply-filter").addEventListener("click", loadItems);
  document.getElementById("btn-reload-items").addEventListener("click", loadItems);
  document.getElementById("btn-reset-filter").addEventListener("click", () => {
    document.getElementById("filter-search").value = "";
    document.getElementById("filter-category").value = "";
    document.getElementById("filter-condition").value = "";
    document.getElementById("filter-status").value = "";
    loadItems();
  });

  document.addEventListener("DOMContentLoaded", () => {
    initDropdowns();
    loadItems();
  });
})();