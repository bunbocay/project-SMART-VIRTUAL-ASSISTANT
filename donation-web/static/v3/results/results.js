(() => {
  const TOKEN_KEY = "f6u_v3_token";
  let currentUser = null;

  function getToken() {
    return localStorage.getItem(TOKEN_KEY) || sessionStorage.getItem(TOKEN_KEY) || "";
  }

  function setToken(token) {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else {
      localStorage.removeItem(TOKEN_KEY);
      sessionStorage.removeItem(TOKEN_KEY);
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
      const detail = body && body.detail ? (typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail)) : `HTTP ${res.status}`;
      throw new Error(detail);
    }
    return body;
  }

  function deriveStatus(r) {
    if (r.received_quantity === r.quantity) return { text: "RECEIVED (Đã nhận đủ online)", cls: "ok" };
    if (r.cancelled_quantity === r.quantity) return { text: "CANCELLED (Đã hủy)", cls: "err" };
    if ((r.received_quantity > 0 || r.cancelled_quantity > 0) && r.reserved_quantity > 0) {
      return { text: "PARTIAL (Giao nhận một phần)", cls: "warn" };
    }
    if (r.ready_at && r.reserved_quantity > 0) return { text: "READY_FOR_PICKUP (Sẵn sàng nhận)", cls: "ok" };
    return { text: "MATCHED (Đã ghép phân bổ)", cls: "warn" };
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

    try {
      const rows = await api("/results");
      if (!rows.length) {
        container.appendChild(el("p", { className: "notice", text: "Chưa có bản ghi phân bổ nào thuộc tài khoản của bạn." }));
        return;
      }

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
          const noteInput = el("input", { type: "text", placeholder: "Ghi chú chuẩn bị...", style: "width: 150px;" });
          const btnReady = el("button", { type: "button", text: `Báo sẵn sàng (${r.reserved_quantity})` });
          btnReady.addEventListener("click", async () => {
            clearBanner();
            try {
              await api(`/commitments/${r.commitment_id}/ready`, {
                method: "POST",
                body: JSON.stringify({
                  event_key: `donor-ready-${r.commitment_id}-${Date.now()}`,
                  quantity: r.reserved_quantity,
                  reason: noteInput.value,
                }),
              });
              showBanner("ok", `Đã báo sẵn sàng cho cam kết #${r.commitment_id}.`);
              await renderResults();
            } catch (err) {
              showBanner("err", `Lỗi xác nhận sẵn sàng: ${err.message}`);
            }
          });
          actionCell.appendChild(el("div", { className: "row" }, [noteInput, btnReady]));
        } else if (currentUser.role === "RECIPIENT" && r.ready_at && r.reserved_quantity > 0) {
          const qtyInput = el("input", {
            type: "number",
            min: "1",
            max: String(r.reserved_quantity),
            value: String(r.reserved_quantity),
            style: "width: 72px;",
          });
          const noteInput = el("input", { type: "text", placeholder: "Ghi chú nhận...", style: "width: 140px;" });
          const btnRecv = el("button", { type: "button", text: "Xác nhận đã nhận" });
          btnRecv.addEventListener("click", async () => {
            clearBanner();
            const q = Number.parseInt(qtyInput.value, 10) || 0;
            try {
              await api(`/commitments/${r.commitment_id}/receive`, {
                method: "POST",
                body: JSON.stringify({
                  event_key: `recip-recv-${r.commitment_id}-${Date.now()}`,
                  quantity: q,
                  reason: noteInput.value,
                }),
              });
              showBanner("ok", `Đã xác nhận nhận ${q} đơn vị trên cam kết #${r.commitment_id}.`);
              await renderResults();
            } catch (err) {
              showBanner("err", `Lỗi xác nhận nhận hàng: ${err.message}`);
            }
          });
          actionCell.appendChild(el("div", { className: "row" }, [qtyInput, noteInput, btnRecv]));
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
      container.appendChild(tbl);
    } catch (err) {
      container.appendChild(el("p", { className: "notice", text: `Không tải được kết quả: ${err.message}` }));
    }
  }

  document.getElementById("btn-login").addEventListener("click", async () => {
    clearBanner();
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
    }
  });

  document.getElementById("btn-refresh").addEventListener("click", async () => {
    clearBanner();
    await refreshUser();
    await renderResults();
  });

  refreshUser().then(() => renderResults());
})();