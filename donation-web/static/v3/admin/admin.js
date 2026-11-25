(() => {
  const TOKEN_KEY = "f6u_v3_token";
  let currentUser = null;

  function getToken() {
    return localStorage.getItem(TOKEN_KEY) || sessionStorage.getItem(TOKEN_KEY) || "";
  }

  function setToken(token) {
    if (token) {
      localStorage.setItem(TOKEN_KEY, token);
    } else {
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
      const err = new Error(detail);
      err.status = res.status;
      throw err;
    }
    return body;
  }

  function deriveCommitmentState(r) {
    if (r.received_quantity === r.quantity) return { label: "RECEIVED", cls: "ok" };
    if (r.cancelled_quantity === r.quantity) return { label: "CANCELLED", cls: "err" };
    if ((r.received_quantity > 0 || r.cancelled_quantity > 0) && r.reserved_quantity > 0) {
      return { label: "PARTIAL", cls: "warn" };
    }
    if (r.ready_at && r.reserved_quantity > 0) return { label: "READY_FOR_PICKUP", cls: "ok" };
    return { label: "MATCHED", cls: "warn" };
  }

  async function refreshWhoAmI() {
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
      badge.className = currentUser.role === "ADMIN" ? "badge ok" : "badge err";
    } catch (err) {
      currentUser = null;
      setToken("");
      badge.textContent = "Phiên hết hạn";
      badge.className = "badge err";
    }
  }

  async function renderDonationsPanel() {
    const panel = document.getElementById("panel-donations");
    panel.replaceChildren(el("h3", { text: "Danh sách phiếu Donor chờ kiểm định bắt buộc" }));
    if (!currentUser || currentUser.role !== "ADMIN") {
      panel.appendChild(el("p", { className: "notice", text: "Vui lòng đăng nhập bằng tài khoản ADMIN." }));
      return;
    }
    panel.appendChild(el("p", { className: "notice", text: "Đang tải danh sách phiếu..." }));
    try {
      const forms = await api("/admin/reviews/donations");
      panel.replaceChildren(el("h3", { text: `Phiếu Donor chờ duyệt (${forms.length})` }));
      if (!forms.length) {
        panel.appendChild(el("p", { className: "notice", text: "Không có phiếu Donor nào đang chờ duyệt." }));
        return;
      }

      forms.forEach((form) => {
        const box = el("div", { className: "card" });
        box.appendChild(
          el("div", { className: "row" }, [
            el("strong", { text: `Phiếu #${form.id} (rev ${form.revision})` }),
            el("span", { className: "badge warn", text: form.status }),
          ])
        );

        const tbl = el("table");
        tbl.appendChild(
          el("thead", {}, [
            el("tr", {}, [
              el("th", { text: "Dòng" }),
              el("th", { text: "Vật phẩm / Subtype" }),
              el("th", { text: "Thuộc tính & Hạn dùng" }),
              el("th", { text: "Tình trạng" }),
              el("th", { text: "SL gốc" }),
              el("th", { text: "SL duyệt tạo lô" }),
              el("th", { text: "Ảnh rev hiện tại" }),
            ]),
          ])
        );

        const tbody = el("tbody");
        const qtyInputs = new Map();

        form.lines.forEach((line) => {
          const defaultQty = line.condition === "UNUSABLE" ? 0 : line.quantity;
          const qtyInput = el("input", {
            type: "number",
            min: "0",
            max: String(line.quantity),
            value: String(defaultQty),
          });
          if (line.condition === "UNUSABLE") qtyInput.disabled = true;
          qtyInputs.set(line.id, { line, qtyInput });

          tbody.appendChild(
            el("tr", {}, [
              el("td", { text: `#${line.id}` }),
              el("td", { text: `${line.item_type_id} (${line.subtype})` }),
              el("td", { text: `${JSON.stringify(line.attributes)}${line.expiry_date ? ` | HSD: ${line.expiry_date}` : ""}` }),
              el("td", { text: line.condition }),
              el("td", { text: String(line.quantity) }),
              el("td", {}, [qtyInput]),
              el("td", { text: `${line.image_ids.length} ảnh` }),
            ])
          );
        });
        tbl.appendChild(tbody);
        box.appendChild(tbl);

        const reasonInput = el("input", {
          type: "text",
          placeholder: "Lý do đánh giá / ghi chú kiểm định...",
          style: "min-width: 320px;",
        });

        const btnApprove = el("button", { type: "button", text: "Duyệt & Tạo lô kho" });
        const btnNeeds = el("button", { type: "button", className: "secondary", text: "Yêu cầu bổ sung" });
        const btnReject = el("button", { type: "button", className: "danger", text: "Từ chối" });

        async function submitDecision(decision) {
          clearBanner();
          const lots = [];
          if (decision === "APPROVED") {
            qtyInputs.forEach(({ line, qtyInput }) => {
              const q = Number.parseInt(qtyInput.value, 10) || 0;
              if (q > 0) {
                lots.push({
                  donation_line_id: line.id,
                  item_type_id: line.item_type_id,
                  subtype: line.subtype,
                  attributes: line.attributes,
                  quantity: q,
                  condition: line.condition,
                  expiry_date: line.expiry_date,
                });
              }
            });
          }
          try {
            await api(`/admin/reviews/donations/${form.id}`, {
              method: "POST",
              body: JSON.stringify({
                decision,
                revision: form.revision,
                reason: reasonInput.value,
                lots,
              }),
            });
            showBanner("ok", `Đã cập nhật phiếu Donor #${form.id} -> ${decision}.`);
            await renderDonationsPanel();
          } catch (err) {
            showBanner("err", `Lỗi duyệt Donor #${form.id}: ${err.message}`);
          }
        }

        btnApprove.addEventListener("click", () => submitDecision("APPROVED"));
        btnNeeds.addEventListener("click", () => submitDecision("NEEDS_REVIEW"));
        btnReject.addEventListener("click", () => submitDecision("REJECTED"));

        box.appendChild(
          el("div", { className: "row", style: "margin-top: 10px;" }, [reasonInput, btnApprove, btnNeeds, btnReject])
        );
        panel.appendChild(box);
      });
    } catch (err) {
      panel.appendChild(el("p", { className: "notice", text: `Không tải được danh sách: ${err.message}` }));
    }
  }

  async function renderRequestsPanel() {
    const panel = document.getElementById("panel-requests");
    panel.replaceChildren(el("h3", { text: "Phiếu Recipient ngoại lệ (NEEDS_REVIEW)" }));
    if (!currentUser || currentUser.role !== "ADMIN") {
      panel.appendChild(el("p", { className: "notice", text: "Vui lòng đăng nhập bằng tài khoản ADMIN." }));
      return;
    }
    try {
      const forms = await api("/admin/reviews/requests");
      panel.replaceChildren(el("h3", { text: `Phiếu Recipient chờ duyệt ngoại lệ (${forms.length})` }));
      if (!forms.length) {
        panel.appendChild(el("p", { className: "notice", text: "Không có phiếu Recipient ngoại lệ nào." }));
        return;
      }

      forms.forEach((form) => {
        const box = el("div", { className: "card" });
        box.appendChild(
          el("div", { className: "row" }, [
            el("strong", { text: `Yêu cầu #${form.id} (rev ${form.revision})` }),
            el("span", { className: "badge warn", text: form.status }),
            el("span", { text: `Mục đích: ${form.purpose}` }),
          ])
        );

        const list = el("ul");
        form.lines.forEach((l) => {
          list.appendChild(
            el("li", {
              text: `Dòng #${l.id}: ${l.item_type_id} (subtype: ${l.subtype || "Bất kỳ"}), SL: ${l.quantity}, tối thiểu: ${l.min_condition}, yêu cầu: ${JSON.stringify(l.requirements)}`,
            })
          );
        });
        box.appendChild(list);

        const reasonInput = el("input", {
          type: "text",
          placeholder: "Lý do duyệt ngoại lệ hoặc từ chối...",
          style: "min-width: 320px;",
        });
        const btnApprove = el("button", { type: "button", text: "Duyệt vào hàng chờ" });
        const btnReject = el("button", { type: "button", className: "danger", text: "Từ chối & Nhả token" });

        async function submitReq(decision) {
          clearBanner();
          try {
            await api(`/admin/reviews/requests/${form.id}`, {
              method: "POST",
              body: JSON.stringify({
                decision,
                revision: form.revision,
                reason: reasonInput.value,
              }),
            });
            showBanner("ok", `Đã xử lý yêu cầu #${form.id} -> ${decision}.`);
            await renderRequestsPanel();
          } catch (err) {
            showBanner("err", `Lỗi xử lý yêu cầu #${form.id}: ${err.message}`);
          }
        }

        btnApprove.addEventListener("click", () => submitReq("APPROVED"));
        btnReject.addEventListener("click", () => submitReq("REJECTED"));

        box.appendChild(el("div", { className: "row", style: "margin-top: 8px;" }, [reasonInput, btnApprove, btnReject]));
        panel.appendChild(box);
      });
    } catch (err) {
      panel.appendChild(el("p", { className: "notice", text: `Không tải được danh sách: ${err.message}` }));
    }
  }

  async function renderRunsPanel() {
    const panel = document.getElementById("panel-runs");
    panel.replaceChildren(el("h3", { text: "Phê duyệt / Từ chối phương án phân bổ (PROPOSED -> APPROVED / REJECTED)" }));
    if (!currentUser || currentUser.role !== "ADMIN") {
      panel.appendChild(el("p", { className: "notice", text: "Vui lòng đăng nhập bằng tài khoản ADMIN." }));
      return;
    }

    const runIdInput = el("input", { type: "number", min: "1", placeholder: "Nhập Run ID (VD: 1)" });
    const reasonInput = el("input", { type: "text", placeholder: "Ghi chú quyết định...", style: "min-width: 280px;" });
    const btnApp = el("button", { type: "button", text: "Phê duyệt Run (Tạo Commitment)" });
    const btnRej = el("button", { type: "button", className: "danger", text: "Từ chối Run" });

    async function decide(decision) {
      clearBanner();
      const rid = Number.parseInt(runIdInput.value, 10);
      if (!rid || rid <= 0) {
        showBanner("err", "Vui lòng nhập Run ID hợp lệ.");
        return;
      }
      try {
        const out = await api(`/admin/allocation/runs/${rid}/decision`, {
          method: "POST",
          body: JSON.stringify({ decision, reason: reasonInput.value }),
        });
        showBanner("ok", `Run #${out.id} (${out.algorithm}) đã chuyển sang ${out.status}.`);
        await renderRunsPanel();
      } catch (err) {
        showBanner("err", `Quyết định Run #${rid} thất bại: ${err.message}`);
      }
    }

    btnApp.addEventListener("click", () => decide("APPROVED"));
    btnRej.addEventListener("click", () => decide("REJECTED"));
    panel.appendChild(el("div", { className: "row" }, [runIdInput, reasonInput, btnApp, btnRej]));

    try {
      const runs = await api("/allocation/runs");
      const tbl = el("table", { style: "margin-top: 12px;" });
      tbl.appendChild(
        el("thead", {}, [
          el("tr", {}, [
            el("th", { text: "Run ID" }),
            el("th", { text: "Thuật toán" }),
            el("th", { text: "Trạng thái" }),
            el("th", { text: "Số dòng đề xuất" }),
            el("th", { text: "Thời gian tạo (UTC)" }),
          ]),
        ])
      );
      const tbody = el("tbody");
      runs.forEach((r) => {
        tbody.appendChild(
          el("tr", {}, [
            el("td", { text: `#${r.id}` }),
            el("td", { text: r.algorithm }),
            el("td", { text: r.status }),
            el("td", { text: String(r.proposal.lines.length) }),
            el("td", { text: r.created_at }),
          ])
        );
      });
      tbl.appendChild(tbody);
      panel.appendChild(tbl);
    } catch (err) {
      panel.appendChild(
        el("p", {
          className: "notice",
          text:
            err.status === 501
              ? "Endpoint liệt kê danh sách Run (G5) đang ở trạng thái 501; bạn vẫn có thể nhập trực tiếp Run ID ở trên để kiểm định và phê duyệt."
              : `Không tải được danh sách Run: ${err.message}`,
        })
      );
    }
  }

  async function renderCommitmentsPanel() {
    const panel = document.getElementById("panel-commitments");
    panel.replaceChildren(el("h3", { text: "Danh sách Commitments & Hủy phân bổ (Admin)" }));
    if (!currentUser || currentUser.role !== "ADMIN") {
      panel.appendChild(el("p", { className: "notice", text: "Vui lòng đăng nhập bằng tài khoản ADMIN." }));
      return;
    }
    try {
      const rows = await api("/results");
      if (!rows.length) {
        panel.appendChild(el("p", { className: "notice", text: "Chưa có commitment nào được chốt." }));
        return;
      }
      const tbl = el("table");
      tbl.appendChild(
        el("thead", {}, [
          el("tr", {}, [
            el("th", { text: "Commitment" }),
            el("th", { text: "Run / Lô / Dòng YC" }),
            el("th", { text: "Vật phẩm" }),
            el("th", { text: "Số lượng (Chốt / Nhận / Hủy / Còn giữ)" }),
            el("th", { text: "Trạng thái giao nhận" }),
            el("th", { text: "Hủy phần chưa giao" }),
          ]),
        ])
      );
      const tbody = el("tbody");
      rows.forEach((r) => {
        const st = deriveCommitmentState(r);
        const actionCell = el("td");
        if (r.reserved_quantity > 0) {
          const qtyIn = el("input", {
            type: "number",
            min: "1",
            max: String(r.reserved_quantity),
            value: String(r.reserved_quantity),
            style: "width: 72px;",
          });
          const reasonIn = el("input", { type: "text", placeholder: "Lý do hủy...", style: "width: 150px;" });
          const btnCancel = el("button", { type: "button", className: "danger", text: "Hủy" });
          btnCancel.addEventListener("click", async () => {
            clearBanner();
            const q = Number.parseInt(qtyIn.value, 10) || 0;
            const eventKey = `admin-cancel-${r.commitment_id}-${Date.now()}`;
            try {
              await api(`/admin/commitments/${r.commitment_id}/cancel`, {
                method: "POST",
                body: JSON.stringify({ event_key: eventKey, quantity: q, reason: reasonIn.value }),
              });
              showBanner("ok", `Đã hủy ${q} đơn vị trên commitment #${r.commitment_id}.`);
              await renderCommitmentsPanel();
            } catch (err) {
              showBanner("err", `Lỗi hủy commitment #${r.commitment_id}: ${err.message}`);
            }
          });
          actionCell.appendChild(el("div", { className: "row" }, [qtyIn, reasonIn, btnCancel]));
        } else {
          actionCell.textContent = "Đã đóng";
        }

        tbody.appendChild(
          el("tr", {}, [
            el("td", { text: `#${r.commitment_id}` }),
            el("td", { text: `Run #${r.run_id} | Lot #${r.lot_id} | Line #${r.request_line_id}` }),
            el("td", { text: r.item_type_id }),
            el("td", { text: `${r.quantity} / ${r.received_quantity} / ${r.cancelled_quantity} / ${r.reserved_quantity}` }),
            el("td", {}, [el("span", { className: `badge ${st.cls}`, text: st.label })]),
            actionCell,
          ])
        );
      });
      tbl.appendChild(tbody);
      panel.appendChild(tbl);
    } catch (err) {
      panel.appendChild(el("p", { className: "notice", text: `Lỗi tải commitments: ${err.message}` }));
    }
  }

  function switchTab(name) {
    document.querySelectorAll(".tabs button").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === name);
    });
    ["donations", "requests", "runs", "commitments"].forEach((t) => {
      document.getElementById(`panel-${t}`).hidden = t !== name;
    });
    if (name === "donations") renderDonationsPanel();
    if (name === "requests") renderRequestsPanel();
    if (name === "runs") renderRunsPanel();
    if (name === "commitments") renderCommitmentsPanel();
  }

  document.querySelectorAll(".tabs button").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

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
      await refreshWhoAmI();
      switchTab("donations");
      showBanner("ok", `Đăng nhập thành công: ${out.user.display_name}`);
    } catch (err) {
      showBanner("err", `Đăng nhập thất bại: ${err.message}`);
    }
  });

  document.getElementById("btn-logout").addEventListener("click", async () => {
    try {
      if (getToken()) await api("/auth/logout", { method: "POST" });
    } catch (_) {
      // Ignore logout network error
    }
    setToken("");
    await refreshWhoAmI();
    switchTab("donations");
  });

  refreshWhoAmI().then(() => switchTab("donations"));
})();