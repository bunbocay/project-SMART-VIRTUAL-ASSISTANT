(() => {
  const TOKEN_KEY = "f6u_v3_token";
  let currentUser = null;
  const stableEventKeys = new Map();

  function getStableEventKey(actionId) {
    if (!stableEventKeys.has(actionId)) {
      const rand = Math.random().toString(36).slice(2, 8);
      stableEventKeys.set(actionId, `${actionId}-${Date.now()}-${rand}`);
    }
    return stableEventKeys.get(actionId);
  }

  function clearStableEventKey(actionId) {
    stableEventKeys.delete(actionId);
  }

  function getToken() {
    return sessionStorage.getItem(TOKEN_KEY) || localStorage.getItem(TOKEN_KEY) || "";
  }

  function setToken(token) {
    if (token) {
      sessionStorage.setItem(TOKEN_KEY, token);
    } else {
      sessionStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(TOKEN_KEY);
    }
  }

  function showBanner(type, text) {
    const el = document.getElementById("banner");
    el.className = `banner show ${type}`;
    el.textContent = text;
  }

  function clearBanner() {
    const el = document.getElementById("banner");
    el.className = "banner";
    el.textContent = "";
  }

  function el(tag, props = {}, children = []) {
    const node = document.createElement(tag);
    Object.entries(props).forEach(([k, v]) => {
      if (k === "text") node.textContent = v;
      else if (k === "className") node.className = v;
      else node.setAttribute(k, v);
    });
    children.forEach((c) => {
      if (typeof c === "string") node.appendChild(document.createTextNode(c));
      else if (c) node.appendChild(c);
    });
    return node;
  }

  async function api(path, options = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
    const token = getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    const res = await fetch(`/api/v3${path}`, Object.assign({}, options, { headers }));
    if (res.status === 204) return null;
    let body = null;
    try {
      body = await res.json();
    } catch (_) {
      body = null;
    }
    if (!res.ok) {
      const detail = body && body.detail
        ? (typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail))
        : `HTTP ${res.status}`;
      throw new Error(detail);
    }
    return body;
  }

  function deriveStatus(r) {
    if (r.received_quantity === r.quantity) {
      return { text: "RECEIVED (Đã nhận đủ online)", cls: "ok" };
    }
    if (r.cancelled_quantity === r.quantity) {
      return { text: "CANCELLED (Đã hủy toàn bộ)", cls: "err" };
    }
    if (r.reserved_quantity === 0 && r.received_quantity + r.cancelled_quantity === r.quantity) {
      return { text: "COMPLETED_PARTIAL (Đã kết thúc — nhận một phần, hủy phần còn lại)", cls: "info" };
    }
    if ((r.received_quantity > 0 || r.cancelled_quantity > 0) && r.reserved_quantity > 0) {
      return { text: "PARTIALLY_RECEIVED (Giao nhận một phần — còn giữ)", cls: "warn" };
    }
    if (r.ready_at && r.reserved_quantity > 0) {
      return { text: "READY_FOR_PICKUP (Sẵn sàng giao nhận)", cls: "ok" };
    }
    if (r.reserved_quantity > 0) {
      return { text: "MATCHED (Đã ghép phân bổ)", cls: "warn" };
    }
    return { text: "INVALID_STATE (Dữ liệu không nhất quán)", cls: "err" };
  }

  async function refreshUser() {
    const badge = document.getElementById("whoami");
    if (!getToken()) {
      currentUser = null;
      badge.textContent = "Chưa đăng nhập";
      badge.className = "badge";
      return;
    }
    try {
      currentUser = await api("/auth/me");
      badge.textContent = `${currentUser.display_name} (${currentUser.role})`;
      badge.className = "badge ok";
    } catch (_) {
      currentUser = null;
      setToken("");
      badge.textContent = "Phiên hết hạn";
      badge.className = "badge err";
    }
  }

  async function renderResults() {
    const container = document.getElementById("results-container");
    container.replaceChildren(el("h3", { text: "Danh sách kết quả phân bổ" }));
    if (!currentUser) {
      container.appendChild(el("p", { className: "notice", text: "Vui lòng đăng nhập để xem kết quả của bạn." }));
      return;
    }

    container.appendChild(el("p", { className: "notice", text: "Đang tải kết quả phân bổ..." }));
    try {
      const rows = await api("/results");
      container.replaceChildren(el("h3", { text: `Danh sách kết quả phân bổ (${rows.length})` }));
      if (!rows.length) {
        container.appendChild(el("p", { className: "notice", text: "Chưa có bản ghi phân bổ nào thuộc tài khoản của bạn." }));
        return;
      }

      const wrap = el("div", { className: "table-wrap" });
      const tbl = el("table");
      tbl.appendChild(
        el("thead", {}, [
          el("tr", {}, [
            el("th", { text: "Mã cam kết" }),
            el("th", { text: "Vật phẩm" }),
            el("th", { text: "SL phân bổ" }),
            el("th", { text: "Đã nhận" }),
            el("th", { text: "Đã hủy" }),
            el("th", { text: "Còn giữ" }),
            el("th", { text: "Trạng thái trực tuyến" }),
            el("th", { text: "Xác nhận của bạn" }),
          ]),
        ])
      );

      const tbody = el("tbody");
      rows.forEach((r) => {
        const st = deriveStatus(r);
        const actionCell = el("td");

        if (currentUser.role === "DONOR" && !r.ready_at && r.reserved_quantity > 0) {
          const noteInput = el("input", { type: "text", placeholder: "Ghi chú chuẩn bị...", style: "width: 160px;" });
          const btnReady = el("button", { type: "button", text: `Báo sẵn sàng (${r.reserved_quantity})` });
          const actionId = `donor-ready-${r.commitment_id}`;
          noteInput.addEventListener("input", () => clearStableEventKey(actionId));

          btnReady.addEventListener("click", async () => {
            clearBanner();
            if (!window.confirm(`Xác nhận trực tuyến đã chuẩn bị sẵn sàng ${r.reserved_quantity} ${r.item_type_id} cho cam kết #${r.commitment_id}?`)) {
              return;
            }
            const eventKey = getStableEventKey(actionId);
            btnReady.disabled = true;
            try {
              await api(`/commitments/${r.commitment_id}/ready`, {
                method: "POST",
                body: JSON.stringify({
                  event_key: eventKey,
                  quantity: r.reserved_quantity,
                  reason: noteInput.value,
                }),
              });
              clearStableEventKey(actionId);
              showBanner("ok", `Đã báo sẵn sàng cho cam kết #${r.commitment_id}.`);
              await renderResults();
            } catch (err) {
              showBanner("err", `Lỗi xác nhận sẵn sàng: ${err.message}`);
              btnReady.disabled = false;
            }
          });
          actionCell.appendChild(el("div", { className: "row" }, [noteInput, btnReady]));
        } else if (currentUser.role === "RECIPIENT" && r.ready_at && r.reserved_quantity > 0) {
          const qtyInput = el("input", {
            type: "number",
            min: "1",
            max: String(r.reserved_quantity),
            value: String(r.reserved_quantity),
            style: "width: 78px;",
          });
          const noteInput = el("input", { type: "text", placeholder: "Ghi chú nhận...", style: "width: 150px;" });
          const btnRecv = el("button", { type: "button", text: "Xác nhận đã nhận" });
          const actionId = `recip-recv-${r.commitment_id}`;
          qtyInput.addEventListener("input", () => clearStableEventKey(actionId));
          noteInput.addEventListener("input", () => clearStableEventKey(actionId));

          btnRecv.addEventListener("click", async () => {
            clearBanner();
            const q = Number.parseInt(qtyInput.value, 10) || 0;
            if (q <= 0 || q > r.reserved_quantity) {
              showBanner("err", `Số lượng nhận phải nằm trong khoảng 1..${r.reserved_quantity}.`);
              return;
            }
            if (!window.confirm(`Xác nhận trực tuyến đã nhận ${q} ${r.item_type_id} trên cam kết #${r.commitment_id}?`)) {
              return;
            }
            const eventKey = getStableEventKey(actionId);
            btnRecv.disabled = true;
            try {
              await api(`/commitments/${r.commitment_id}/receive`, {
                method: "POST",
                body: JSON.stringify({
                  event_key: eventKey,
                  quantity: q,
                  reason: noteInput.value,
                }),
              });
              clearStableEventKey(actionId);
              showBanner("ok", `Đã xác nhận nhận ${q} đơn vị trên cam kết #${r.commitment_id}.`);
              await renderResults();
            } catch (err) {
              showBanner("err", `Lỗi xác nhận nhận hàng: ${err.message}`);
              btnRecv.disabled = false;
            }
          });
          actionCell.appendChild(el("div", { className: "row" }, [qtyInput, noteInput, btnRecv]));
        } else if (r.reserved_quantity === 0) {
          actionCell.textContent = "Đã kết thúc";
        } else {
          actionCell.textContent = r.ready_at ? `Ready lúc ${r.ready_at}` : "Chờ xử lý";
        }

        tbody.appendChild(
          el("tr", {}, [
            el("td", { text: `#${r.commitment_id} (Run #${r.run_id})` }),
            el("td", { text: r.item_type_id }),
            el("td", { text: String(r.quantity) }),
            el("td", { text: String(r.received_quantity) }),
            el("td", { text: String(r.cancelled_quantity) }),
            el("td", { text: String(r.reserved_quantity) }),
            el("td", {}, [el("span", { className: `badge ${st.cls}`, text: st.text })]),
            actionCell,
          ])
        );
      });

      tbl.appendChild(tbody);
      wrap.appendChild(tbl);
      container.appendChild(wrap);
    } catch (err) {
      container.appendChild(el("p", { className: "notice", text: `Không tải được kết quả: ${err.message}` }));
    }
  }

  const btnLogin = document.getElementById("btn-login");
  btnLogin.addEventListener("click", async () => {
    clearBanner();
    btnLogin.disabled = true;
    try {
      const out = await api("/auth/login", {
        method: "POST",
        body: JSON.stringify({
          username: document.getElementById("login-user").value.trim(),
          password: document.getElementById("login-pass").value,
        }),
      });
      setToken(out.access_token);
      await refreshUser();
      await renderResults();
      showBanner("ok", `Xin chào ${out.user.display_name}`);
    } catch (err) {
      showBanner("err", `Đăng nhập thất bại: ${err.message}`);
    } finally {
      btnLogin.disabled = false;
    }
  });

  const btnRefresh = document.getElementById("btn-refresh");
  btnRefresh.addEventListener("click", async () => {
    clearBanner();
    btnRefresh.disabled = true;
    try {
      await refreshUser();
      await renderResults();
    } finally {
      btnRefresh.disabled = false;
    }
  });

  refreshUser().then(() => renderResults());
})();