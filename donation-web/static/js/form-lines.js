window.FormLines = (function () {
  const C = window.APP_CONSTANTS;

  const LINE_FIELD_RE =
    /^lines\.(\d+)\.(name|category|quantity|condition|min_condition|expiry_date)$/;
  const TOP_FIELD_WHITELIST = new Set([
    "donor_name",
    "recipient_name",
    "organization",
  ]);
  const ALLOWED_BADGE_CLASSES = new Set([
    "badge-success",
    "badge-warning",
    "badge-danger",
    "badge-neutral",
  ]);

  function isPlainObject(value) {
    if (value === null || typeof value !== "object" || Array.isArray(value)) {
      return false;
    }
    const proto = Object.getPrototypeOf(value);
    return proto === Object.prototype || proto === null;
  }

  function hasOwn(obj, key) {
    return Object.prototype.hasOwnProperty.call(obj, key);
  }

  function isKnownEnum(list, value) {
    return (
      typeof value === "string" &&
      Array.isArray(list) &&
      list.some((opt) => opt && opt.value === value)
    );
  }

  function isValidIsoDate(value) {
    if (typeof value !== "string") return false;
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    if (!match) return false;
    const year = Number(match[1]);
    const month = Number(match[2]);
    const day = Number(match[3]);
    const dt = new Date(Date.UTC(year, month - 1, day));
    return (
      dt.getUTCFullYear() === year &&
      dt.getUTCMonth() + 1 === month &&
      dt.getUTCDate() === day
    );
  }

  function getTodayLocalIso() {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }

  /**
   * Parse số lượng chặt cho cả draft và manual submit:
   * - Không ép "" -> 0, không ép true -> 1, không ép chữ/số thập phân/ký hiệu khoa học -> number.
   * - allowZero = false (mặc định cho phiếu): chỉ nhận số nguyên an toàn > 0.
   * - allowZero = true (cho inventory): nhận số nguyên an toàn >= 0 nhưng chuỗi rỗng vẫn trả null để reject.
   */
  function parseStrictQuantity(raw, { allowZero = false } = {}) {
    if (typeof raw === "number") {
      if (Number.isSafeInteger(raw) && (allowZero ? raw >= 0 : raw > 0)) {
        return raw;
      }
      return null;
    }
    if (typeof raw !== "string") return null;
    const trimmed = raw.trim();
    if (trimmed === "" || !/^\d+$/.test(trimmed)) return null;
    const num = Number(trimmed);
    if (!Number.isSafeInteger(num)) return null;
    if (allowZero ? num < 0 : num <= 0) return null;
    return num;
  }

  function createErrorDiv(errKey) {
    const div = document.createElement("div");
    div.className = "field-error";
    div.dataset.err = errKey;
    return div;
  }

  function setRowFieldError(inputEl, errEl, message) {
    if (inputEl) inputEl.classList.add("field-invalid");
    if (errEl) errEl.textContent = message;
  }

  function createSelectElement(colName, list, selectedValue) {
    const select = document.createElement("select");
    select.dataset.col = colName;

    const placeholderOpt = document.createElement("option");
    placeholderOpt.value = "";
    placeholderOpt.textContent = "-- Chọn --";
    select.appendChild(placeholderOpt);

    (Array.isArray(list) ? list : []).forEach((opt) => {
      if (!opt || typeof opt.value !== "string") return;
      const optionEl = document.createElement("option");
      optionEl.value = opt.value;
      optionEl.textContent = typeof opt.label === "string" ? opt.label : opt.value;
      select.appendChild(optionEl);
    });

    select.value = isKnownEnum(list, selectedValue) ? selectedValue : "";
    return select;
  }

  /**
   * Tạo badge an toàn bằng DOM (chỉ nhận enum đã biết; ngược lại hiển thị neutral "—",
   * không chèn raw text/HTML/attribute từ server).
   */
  function createSafeBadge(status, knownMap = C && C.FULFILLMENT_STATUSES) {
    const span = document.createElement("span");
    const isKnown =
      typeof status === "string" &&
      isPlainObject(knownMap) &&
      hasOwn(knownMap, status);

    if (isKnown) {
      const meta = knownMap[status];
      const badgeClass =
        meta &&
        typeof meta.badge === "string" &&
        ALLOWED_BADGE_CLASSES.has(meta.badge)
          ? meta.badge
          : "badge-neutral";
      const label = meta && typeof meta.label === "string" ? meta.label : status;
      span.className = `badge ${badgeClass}`;
      span.title = label;
      span.textContent = `${status} · ${label}`;
    } else {
      span.className = "badge badge-neutral";
      span.title = "Không xác định";
      span.textContent = "—";
    }
    return span;
  }

  function createRowElement(mode, lineData = {}) {
    const tr = document.createElement("tr");
    tr.className = "line-row";

    const isDonation = mode === "donation";
    const condList = isDonation ? C.DONATION_CONDITIONS : C.REQUEST_MIN_CONDITIONS;
    const condField = isDonation ? "condition" : "min_condition";

    const isLineDataValidObject = isPlainObject(lineData);
    const safeData = isLineDataValidObject ? lineData : {};

    // 1. Cột tên món (chỉ nhận typeof string; gán qua .value)
    const tdName = document.createElement("td");
    const nameInput = document.createElement("input");
    nameInput.type = "text";
    nameInput.dataset.col = "name";
    nameInput.maxLength = 100;
    nameInput.placeholder = "VD: Balo";
    const nameErr = createErrorDiv("name");

    if (typeof safeData.name === "string") {
      nameInput.value = safeData.name;
    } else {
      nameInput.value = "";
      if (!isLineDataValidObject) {
        setRowFieldError(
          nameInput,
          nameErr,
          "Dòng bản nháp không hợp lệ, vui lòng nhập lại."
        );
      } else if (hasOwn(safeData, "name")) {
        setRowFieldError(
          nameInput,
          nameErr,
          "Tên món bị thiếu hoặc sai kiểu dữ liệu."
        );
      }
    }
    tdName.appendChild(nameInput);
    tdName.appendChild(nameErr);
    tr.appendChild(tdName);

    // 2. Cột danh mục (chỉ nhận enum hợp lệ trong C.CATEGORIES)
    const tdCat = document.createElement("td");
    const catSelect = createSelectElement(
      "category",
      C.CATEGORIES,
      safeData.category
    );
    const catErr = createErrorDiv("category");
    if (
      hasOwn(safeData, "category") &&
      safeData.category !== "" &&
      !isKnownEnum(C.CATEGORIES, safeData.category)
    ) {
      setRowFieldError(
        catSelect,
        catErr,
        "Danh mục bị thiếu hoặc không hợp lệ."
      );
    }
    tdCat.appendChild(catSelect);
    tdCat.appendChild(catErr);
    tr.appendChild(tdCat);

    // 3. Cột số lượng (chỉ nhận safe integer > 0; không ép true -> 1 hay string -> number)
    const tdQty = document.createElement("td");
    tdQty.style.width = "110px";
    const qtyInput = document.createElement("input");
    qtyInput.type = "number";
    qtyInput.dataset.col = "quantity";
    qtyInput.min = "1";
    qtyInput.step = "1";
    qtyInput.placeholder = "1";
    const qtyErr = createErrorDiv("quantity");

    const q =
      typeof safeData.quantity === "number" &&
      Number.isSafeInteger(safeData.quantity) &&
      safeData.quantity > 0
        ? safeData.quantity
        : "";
    qtyInput.value = q === "" ? "" : String(q);

    if (hasOwn(safeData, "quantity") && safeData.quantity !== "" && q === "") {
      setRowFieldError(
        qtyInput,
        qtyErr,
        "Số lượng bị thiếu hoặc không hợp lệ (cần số nguyên > 0)."
      );
    }
    tdQty.appendChild(qtyInput);
    tdQty.appendChild(qtyErr);
    tr.appendChild(tdQty);

    // 4. Cột tình trạng / tình trạng tối thiểu (chỉ nhận enum danh sách)
    const tdCond = document.createElement("td");
    const condSelect = createSelectElement(
      condField,
      condList,
      safeData[condField]
    );
    const condErr = createErrorDiv(condField);
    if (
      hasOwn(safeData, condField) &&
      safeData[condField] !== "" &&
      !isKnownEnum(condList, safeData[condField])
    ) {
      setRowFieldError(
        condSelect,
        condErr,
        "Tình trạng bị thiếu hoặc không hợp lệ."
      );
    }
    tdCond.appendChild(condSelect);
    tdCond.appendChild(condErr);
    tr.appendChild(tdCond);

    // 5. Cột hạn dùng (chỉ cho mode donation; hợp lệ YYYY-MM-DD hoặc để trống)
    if (isDonation) {
      const tdExp = document.createElement("td");
      const expInput = document.createElement("input");
      expInput.type = "date";
      expInput.dataset.col = "expiry_date";
      const expErr = createErrorDiv("expiry_date");
      const warnEl = document.createElement("div");
      warnEl.className = "field-warning hidden";
      warnEl.dataset.warn = "expiry";

      const rawExpiry = safeData.expiry_date;
      if (isValidIsoDate(rawExpiry)) {
        expInput.value = rawExpiry;
      } else {
        expInput.value = "";
        if (
          hasOwn(safeData, "expiry_date") &&
          rawExpiry !== null &&
          rawExpiry !== ""
        ) {
          setRowFieldError(
            expInput,
            expErr,
            "Hạn dùng không hợp lệ (cần định dạng YYYY-MM-DD)."
          );
        }
      }

      tdExp.appendChild(expInput);
      tdExp.appendChild(expErr);
      tdExp.appendChild(warnEl);
      tr.appendChild(tdExp);

      const checkExpiry = () => updatePerishableWarning(tr);
      catSelect.addEventListener("change", checkExpiry);
      expInput.addEventListener("change", checkExpiry);
      checkExpiry();
    }

    // 6. Cột nút xóa dòng
    const tdAction = document.createElement("td");
    tdAction.style.width = "70px";
    tdAction.style.textAlign = "center";
    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "btn btn-sm btn-danger";
    removeBtn.dataset.action = "remove-row";
    removeBtn.title = "Xóa dòng";
    removeBtn.textContent = "Xóa";
    tdAction.appendChild(removeBtn);
    tr.appendChild(tdAction);

    return tr;
  }

  function updatePerishableWarning(tr) {
    const warnEl = tr.querySelector('[data-warn="expiry"]');
    if (!warnEl) return;
    const catEl = tr.querySelector('[data-col="category"]');
    const expEl = tr.querySelector('[data-col="expiry_date"]');
    const cat = catEl ? catEl.value : "";
    const exp = expEl ? expEl.value : "";
    const isPerishable = C.PERISHABLE_CATEGORIES.includes(cat);

    if (!isPerishable) {
      warnEl.classList.add("hidden");
      warnEl.textContent = "";
      return;
    }

    const today = getTodayLocalIso();
    if (!exp) {
      warnEl.textContent =
        "Chưa có hạn dùng; lô có thể không được phân bổ.";
      warnEl.classList.remove("hidden");
    } else if (!isValidIsoDate(exp)) {
      warnEl.textContent = "Hạn dùng không hợp lệ.";
      warnEl.classList.remove("hidden");
    } else if (exp < today) {
      warnEl.textContent =
        "Đã hết hạn; lô có thể không được phân bổ.";
      warnEl.classList.remove("hidden");
    } else {
      warnEl.classList.add("hidden");
      warnEl.textContent = "";
    }
  }

  function collectLines(tbody, mode) {
    const rows = Array.from(tbody.querySelectorAll("tr.line-row"));
    const isDonation = mode === "donation";
    const condList = isDonation ? C.DONATION_CONDITIONS : C.REQUEST_MIN_CONDITIONS;

    return rows.map((tr) => {
      const nameEl = tr.querySelector('[data-col="name"]');
      const catEl = tr.querySelector('[data-col="category"]');
      const qtyEl = tr.querySelector('[data-col="quantity"]');

      const rawName = nameEl ? nameEl.value.trim() : "";
      const rawCat = catEl ? catEl.value : "";
      const rawQty = qtyEl ? qtyEl.value : "";

      const base = {
        name: rawName,
        category: isKnownEnum(C.CATEGORIES, rawCat) ? rawCat : "",
        // Không dùng Number('') -> 0; trả null nếu rỗng/không phải số nguyên > 0
        quantity: parseStrictQuantity(rawQty, { allowZero: false }),
      };

      if (isDonation) {
        const condEl = tr.querySelector('[data-col="condition"]');
        const expEl = tr.querySelector('[data-col="expiry_date"]');
        const rawCond = condEl ? condEl.value : "";
        const rawExp = expEl ? expEl.value.trim() : "";
        base.condition = isKnownEnum(condList, rawCond) ? rawCond : "";
        base.expiry_date = rawExp === "" ? null : rawExp;
      } else {
        const minCondEl = tr.querySelector('[data-col="min_condition"]');
        const rawMinCond = minCondEl ? minCondEl.value : "";
        base.min_condition = isKnownEnum(condList, rawMinCond) ? rawMinCond : "";
      }

      return base;
    });
  }

  function getOrCreateSummaryBox(formEl) {
    let box = formEl.querySelector('[data-form-lines-summary="true"]');
    if (!box) {
      box = document.createElement("div");
      box.className = "alert alert-warning hidden";
      box.dataset.formLinesSummary = "true";
      box.setAttribute("role", "alert");
      box._messages = [];
      formEl.prepend(box);
    } else if (!Array.isArray(box._messages)) {
      box._messages = [];
    }
    return box;
  }

  function appendUnmappedError(formEl, fieldLabel, message) {
    if (!formEl) return;
    const box = getOrCreateSummaryBox(formEl);
    const labelText =
      typeof fieldLabel === "string" && fieldLabel.trim() ? fieldLabel.trim() : "";
    const msgText =
      typeof message === "string" && message.trim()
        ? message.trim()
        : "Giá trị không hợp lệ.";
    const entry = labelText ? `${labelText}: ${msgText}` : msgText;

    if (!box._messages.includes(entry)) {
      box._messages.push(entry);
    }

    box.textContent = "";
    const heading = document.createElement("strong");
    heading.textContent = "Các lỗi cần kiểm tra thêm:";
    box.appendChild(heading);

    const listEl = document.createElement("ul");
    listEl.style.margin = "6px 0 0 18px";
    box._messages.forEach((line) => {
      const li = document.createElement("li");
      li.textContent = line;
      listEl.appendChild(li);
    });
    box.appendChild(listEl);
    box.classList.remove("hidden");
  }

  function clearErrors(formEl) {
    if (!formEl) return;
    formEl
      .querySelectorAll(".field-invalid")
      .forEach((el) => el.classList.remove("field-invalid"));
    formEl
      .querySelectorAll(".field-error")
      .forEach((el) => {
        el.textContent = "";
      });

    const summaryBox = formEl.querySelector('[data-form-lines-summary="true"]');
    if (summaryBox) {
      summaryBox._messages = [];
      summaryBox.textContent = "";
      summaryBox.classList.add("hidden");
    }
  }

  function findByDataAttr(root, attrName, value) {
    const nodes = root.querySelectorAll(`[${attrName}]`);
    for (let i = 0; i < nodes.length; i += 1) {
      if (nodes[i].getAttribute(attrName) === value) return nodes[i];
    }
    return null;
  }

  /**
   * Đánh dấu lỗi an toàn:
   * - Dòng món: khớp regex cố định ^lines\.(\d+)\.(name|category|quantity|condition|min_condition|expiry_date)$
   *   và chỉ số dòng nằm trong phạm vi rows hiện có.
   * - Trường cấp phiếu: chỉ thuộc whitelist donor_name / recipient_name / organization.
   * - Mọi field không map được (lines, field dư, path lạ, row ngoài phạm vi):
   *   không dùng dynamic selector, không bỏ qua âm thầm -> đưa vào thông báo text tổng hợp.
   */
  function markFieldError(formEl, fieldPath, message) {
    if (!formEl) return false;
    const safeMsg =
      typeof message === "string" && message.trim()
        ? message.trim()
        : "Giá trị không hợp lệ.";
    const safePath = typeof fieldPath === "string" ? fieldPath.trim() : "";

    const lineMatch = LINE_FIELD_RE.exec(safePath);
    if (lineMatch) {
      const idx = Number(lineMatch[1]);
      const col = lineMatch[2];
      const rows = formEl.querySelectorAll("tbody tr.line-row");

      if (Number.isSafeInteger(idx) && idx >= 0 && idx < rows.length) {
        const targetRow = rows[idx];
        const input = findByDataAttr(targetRow, "data-col", col);
        const errBox = findByDataAttr(targetRow, "data-err", col);
        if (input || errBox) {
          if (input) input.classList.add("field-invalid");
          if (errBox) errBox.textContent = safeMsg;
          return true;
        }
      }

      appendUnmappedError(formEl, safePath, safeMsg);
      return false;
    }

    if (TOP_FIELD_WHITELIST.has(safePath)) {
      const input = findByDataAttr(formEl, "name", safePath);
      const errBox = findByDataAttr(formEl, "data-err", safePath);
      if (input || errBox) {
        if (input) input.classList.add("field-invalid");
        if (errBox) errBox.textContent = safeMsg;
        return true;
      }

      appendUnmappedError(formEl, safePath, safeMsg);
      return false;
    }

    appendUnmappedError(formEl, safePath || "Lỗi dữ liệu", safeMsg);
    return false;
  }

  // Map mảng detail của FastAPI 422 (zero-based, bỏ phần tử "body"); không bỏ qua lỗi không map được
  function applyFastApi422(formEl, detail) {
    if (!formEl) return;

    if (typeof detail === "string" && detail.trim()) {
      appendUnmappedError(formEl, "Dữ liệu biểu mẫu", detail.trim());
      return;
    }

    if (!Array.isArray(detail)) return;

    detail.forEach((item) => {
      if (typeof item === "string" && item.trim()) {
        appendUnmappedError(formEl, "Dữ liệu biểu mẫu", item.trim());
        return;
      }
      if (!isPlainObject(item)) return;

      const msg =
        typeof item.msg === "string" && item.msg.trim()
          ? item.msg.trim()
          : "Giá trị không hợp lệ.";
      const rawLoc = Array.isArray(item.loc) ? item.loc : [];
      const loc = rawLoc.filter((part) => part !== "body");

      if (loc.length === 0) {
        appendUnmappedError(formEl, "Dữ liệu gửi lên", msg);
        return;
      }

      const validSegments = loc.every(
        (p) =>
          (typeof p === "string" && p.trim() !== "") ||
          (typeof p === "number" && Number.isSafeInteger(p) && p >= 0)
      );

      if (!validSegments) {
        appendUnmappedError(formEl, "Lỗi trường dữ liệu", msg);
        return;
      }

      markFieldError(formEl, loc.map(String).join("."), msg);
    });
  }

  return {
    createRowElement,
    collectLines,
    clearErrors,
    markFieldError,
    applyFastApi422,
    parseStrictQuantity,
    isValidIsoDate,
    isPlainObject,
    createSafeBadge,
  };
})();