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
    return sessionStorage.getItem(TOKEN_KEY) || "";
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
      const err = new Error(detail);
      err.status = res.status;
      throw err;
    }
    return body;
  }

  async function renderAssessment(box, kind, form) {
    const view=el('p',{className:'notice',text:'Đang tải đánh giá AI của revision hiện tại...'});
    box.appendChild(view);
    try {
      const data=await api(`/admin/reviews/${kind}/${form.id}/assessment`);
      if(data.revision!==form.revision){view.textContent='Revision đã thay đổi. Hãy làm mới danh sách.';return;}
      const a=data.assessment;
      view.textContent=a?`AI ${a.status} · ${data.provider} / ${data.model} · ${a.summary} · Flags: ${a.flags.join(', ') || 'Không có'}`:'Chưa có đánh giá AI cho revision hiện tại.';
    }catch(e){view.textContent=`Không tải được đánh giá AI: ${e.message}`;}
  }

  function imageEvidence(form,line) {
    const td=el('td',{},[el('p',{text:`${line.image_ids.length} ảnh · rev ${form.revision}`})]);
    for(const imageId of line.image_ids){
      const button=el('button',{type:'button',className:'secondary',text:`Xem ảnh #${imageId}`});
      const preview=el('div');td.append(button,preview);
      button.addEventListener('click',async()=>{
        button.disabled=true;preview.replaceChildren(el('p',{text:'Đang tải...'}));
        let url;
        try {
          const response=await fetch(`/api/v3/donations/${form.id}/lines/${line.id}/images/${imageId}`,{headers:{Authorization:`Bearer ${getToken()}`}});
          if(!response.ok)throw Error(`HTTP ${response.status}`);
          const blob=await response.blob();if(!['image/png','image/jpeg','image/webp'].includes(blob.type)||blob.size>10*1024*1024)throw Error('Ảnh không hợp lệ');
          url=URL.createObjectURL(blob);const img=el('img',{alt:`Minh chứng #${imageId}`,style:'max-width:180px;max-height:180px;object-fit:contain;'});
          img.addEventListener('load',()=>URL.revokeObjectURL(url),{once:true});img.addEventListener('error',()=>{URL.revokeObjectURL(url);preview.textContent='Ảnh không giải mã được.';},{once:true});img.src=url;preview.replaceChildren(img);
        }catch(e){if(url)URL.revokeObjectURL(url);preview.textContent=`Không xem được ảnh: ${e.message}. Nếu G3 chưa tích hợp, không thể duyệt chính thức.`;}finally{button.disabled=false;}
      });
    }
    return td;
  }

  function deriveCommitmentState(r) {
    if (r.received_quantity === r.quantity) {
      return { label: "RECEIVED (Đã nhận đủ)", cls: "ok" };
    }
    if (r.cancelled_quantity === r.quantity) {
      return { label: "CANCELLED (Đã hủy toàn bộ)", cls: "err" };
    }
    if (r.reserved_quantity === 0 && r.received_quantity + r.cancelled_quantity === r.quantity) {
      return { label: "COMPLETED_PARTIAL (Đã kết thúc — nhận một phần, hủy phần còn lại)", cls: "info" };
    }
    if ((r.received_quantity > 0 || r.cancelled_quantity > 0) && r.reserved_quantity > 0) {
      return { label: "PARTIALLY_RECEIVED (Đang giao nhận một phần)", cls: "warn" };
    }
    if (r.ready_at && r.reserved_quantity > 0) {
      return { label: "READY_FOR_PICKUP (Sẵn sàng giao nhận)", cls: "ok" };
    }
    if (r.reserved_quantity > 0) {
      return { label: "MATCHED (Đã ghép phân bổ)", cls: "warn" };
    }
    return { label: "INVALID_STATE (Dữ liệu không nhất quán)", cls: "err" };
  }

  function formatRunMetrics(metrics) {
    if (!metrics || typeof metrics !== "object") return "—";
    const keys = ["E", "F", "G", "J"];
    const parts = [];
    keys.forEach((k) => {
      if (typeof metrics[k] === "number" && Number.isFinite(metrics[k])) {
        parts.push(`${k}=${metrics[k].toFixed(4)}`);
      }
    });
    return parts.length ? parts.join(" | ") : "—";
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
    } catch (_) {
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
        const isReviewable = form.status === "PENDING_REVIEW";
        const box = el("div", { className: "card" });
        box.appendChild(
          el("div", { className: "row" }, [
            el("strong", { text: `Phiếu #${form.id} (revision ${form.revision})` }),
            el("span", { className: isReviewable ? "badge warn" : "badge info", text: form.status }),
          ])
        );

        const wrap = el("div", { className: "table-wrap" });
        const tbl = el("table");
        tbl.appendChild(
          el("thead", {}, [
            el("tr", {}, [
              el("th", { text: "Dòng" }),
              el("th", { text: "Vật phẩm / Subtype" }),
              el("th", { text: "Thuộc tính & Hạn dùng" }),
              el("th", { text: "Khai báo" }),
              el("th", { text: "Phân bổ lô duyệt (có thể tách nhiều lô)" }),
              el("th", { text: "Ảnh rev" }),
            ]),
          ])
        );

        const tbody = el("tbody");
        const lineLotGroups = new Map();

        form.lines.forEach((line) => {
          const lotsContainer = el("div");
          const rowsList = [];
          lineLotGroups.set(line.id, { line, rowsList });

          function addLotRow(defaultQty, defaultCond) {
            const qtyInput = el("input", {
              type: "number",
              min: "0",
              max: String(line.quantity),
              value: String(defaultQty),
              style: "width: 90px;",
              "aria-label": `Số lượng lô dòng ${line.id}`,
            });
            const condOptions = line.condition === "USABLE"
              ? [el("option", { value: "USABLE", text: "USABLE" })]
              : [
                el("option", { value: "GOOD", text: "GOOD" }),
                el("option", { value: "USABLE", text: "USABLE" }),
              ];
            const condSelect = el("select", { "aria-label": `Tình trạng lô dòng ${line.id}` }, condOptions);
            condSelect.value = defaultCond === "USABLE" || line.condition === "USABLE" ? "USABLE" : "GOOD";

            const rowDiv = el("div", { className: "lot-split-row" }, [qtyInput, condSelect]);
            const entry = { qtyInput, condSelect };
            if (isReviewable && rowsList.length > 0) {
              const btnDel = el("button", { type: "button", className: "secondary", text: "Xóa lô" });
              btnDel.addEventListener("click", () => {
                const idx = rowsList.indexOf(entry);
                if (idx >= 0) rowsList.splice(idx, 1);
                rowDiv.remove();
              });
              rowDiv.appendChild(btnDel);
            }
            if (!isReviewable || line.condition === "UNUSABLE") {
              qtyInput.disabled = true;
              condSelect.disabled = true;
            }
            rowsList.push(entry);
            lotsContainer.appendChild(rowDiv);
          }

          addLotRow(line.condition === "UNUSABLE" ? 0 : line.quantity, line.condition);

          if (isReviewable && line.condition !== "UNUSABLE") {
            const btnSplit = el("button", { type: "button", className: "secondary", text: "+ Tách thêm lô" });
            btnSplit.addEventListener("click", () => addLotRow(0, line.condition));
            lotsContainer.appendChild(btnSplit);
          }

          tbody.appendChild(
            el("tr", {}, [
              el("td", { text: `#${line.id}` }),
              el("td", { text: `${line.item_type_id} (${line.subtype})` }),
              el("td", { text: `${JSON.stringify(line.attributes)}${line.expiry_date ? ` | HSD: ${line.expiry_date}` : ""}` }),
              el("td", { text: `${line.quantity} (${line.condition})` }),
              el("td", {}, [lotsContainer]),
              imageEvidence(form,line),
            ])
          );
        });
        tbl.appendChild(tbody);
        wrap.appendChild(tbl);
        box.appendChild(wrap);
        void renderAssessment(box,"donations",form);

        if (!isReviewable) {
          box.appendChild(
            el("p", {
              className: "notice",
              style: "margin-top: 12px;",
              text: `Phiếu đang ở trạng thái ${form.status} — đang chờ Donor chỉnh sửa và gửi lại revision mới (chỉ đọc).`,
            })
          );
          panel.appendChild(box);
          return;
        }

        const reasonInput = el("input", {
          type: "text",
          placeholder: "Lý do đánh giá / ghi chú kiểm định...",
          style: "min-width: 340px;",
        });

        const btnApprove = el("button", { type: "button", text: "Duyệt & Tạo lô kho" });
        const btnNeeds = el("button", { type: "button", className: "secondary", text: "Yêu cầu bổ sung" });
        const btnReject = el("button", { type: "button", className: "danger", text: "Từ chối" });

        async function submitDecision(decision) {
          clearBanner();
          const trimmedReason = reasonInput.value.trim();
          if ((decision === "NEEDS_REVIEW" || decision === "REJECTED") && !trimmedReason) {
            showBanner("err", "Vui lòng nhập lý do trước khi yêu cầu bổ sung hoặc từ chối.");
            return;
          }

          const lots = [];
          if (decision === "APPROVED") {
            for (const { line, rowsList } of lineLotGroups.values()) {
              let lineSum = 0;
              for (const { qtyInput, condSelect } of rowsList) {
                const q = qtyInput.value.trim() === "" ? 0 : Number(qtyInput.value);
                if (!Number.isSafeInteger(q) || q < 0) {
                  showBanner("err", `Dòng #${line.id}: số lượng lô không hợp lệ.`);
                  return;
                }
                if (q > 0) {
                  lineSum += q;
                  lots.push({
                    donation_line_id: line.id,
                    item_type_id: line.item_type_id,
                    subtype: line.subtype,
                    attributes: line.attributes,
                    quantity: q,
                    condition: condSelect.value,
                    expiry_date: line.expiry_date,
                  });
                }
              }
              if (lineSum > line.quantity) {
                showBanner("err", `Dòng #${line.id}: tổng số lượng các lô (${lineSum}) vượt quá khai báo (${line.quantity}).`);
                return;
              }
            }
            if (!lots.length) {
              showBanner("err", "Cần ít nhất một lô có số lượng dương để duyệt phiếu Donor.");
              return;
            }
          }
          if (!window.confirm(`Xác nhận chuyển phiếu Donor #${form.id} sang trạng thái ${decision}?`)) {
            return;
          }
          btnApprove.disabled = true;
          btnNeeds.disabled = true;
          btnReject.disabled = true;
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
            btnApprove.disabled = false;
            btnNeeds.disabled = false;
            btnReject.disabled = false;
          }
        }

        btnApprove.addEventListener("click", () => submitDecision("APPROVED"));
        btnNeeds.addEventListener("click", () => submitDecision("NEEDS_REVIEW"));
        btnReject.addEventListener("click", () => submitDecision("REJECTED"));

        box.appendChild(
          el("div", { className: "row", style: "margin-top: 12px;" }, [reasonInput, btnApprove, btnNeeds, btnReject])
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
    panel.appendChild(el("p", { className: "notice", text: "Đang tải danh sách yêu cầu..." }));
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
            el("strong", { text: `Yêu cầu #${form.id} (revision ${form.revision})` }),
            el("span", { className: "badge warn", text: form.status }),
            el("span", { text: `Mục đích: ${form.purpose}` }),
          ])
        );

        const list = el("ul");
        form.lines.forEach((l) => {
          list.appendChild(
            el("li", {
              text: `Dòng #${l.id}: ${l.item_type_id} (subtype: ${l.subtype || "Bất kỳ"}), SL: ${l.quantity}, chi phí: ${l.token_cost} token/đơn vị, tối thiểu: ${l.min_condition}, yêu cầu: ${JSON.stringify(l.requirements)}`,
            })
          );
        });
        box.appendChild(list);

        const reasonInput = el("input", {
          type: "text",
          placeholder: "Lý do duyệt ngoại lệ hoặc từ chối...",
          style: "min-width: 340px;",
        });
        const btnApprove = el("button", { type: "button", text: "Duyệt vào hàng chờ" });
        const btnReject = el("button", { type: "button", className: "danger", text: "Từ chối & Nhả token" });

        async function submitReq(decision) {
          clearBanner();
          if (decision === "REJECTED" && !reasonInput.value.trim()) {
            showBanner("err", "Vui lòng nhập lý do từ chối yêu cầu.");
            return;
          }
          if (!window.confirm(`Xác nhận chuyển yêu cầu #${form.id} sang ${decision}?`)) {
            return;
          }
          btnApprove.disabled = true;
          btnReject.disabled = true;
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
            btnApprove.disabled = false;
            btnReject.disabled = false;
          }
        }

        void renderAssessment(box,"requests",form);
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
      if (!window.confirm(`Xác nhận ${decision} phương án phân bổ Run #${rid}?`)) {
        return;
      }
      btnApp.disabled = true;
      btnRej.disabled = true;
      try {
        const out = await api(`/admin/allocation/runs/${rid}/decision`, {
          method: "POST",
          body: JSON.stringify({ decision, reason: reasonInput.value }),
        });
        showBanner("ok", `Run #${out.id} (${out.algorithm}) đã chuyển sang ${out.status}.`);
        await renderRunsPanel();
      } catch (err) {
        showBanner("err", `Quyết định Run #${rid} thất bại: ${err.message}`);
        btnApp.disabled = false;
        btnRej.disabled = false;
      }
    }

    btnApp.addEventListener("click", () => decide("APPROVED"));
    btnRej.addEventListener("click", () => decide("REJECTED"));
    panel.appendChild(el("div", { className: "row" }, [runIdInput, reasonInput, btnApp, btnRej]));

    try {
      const runs = await api("/allocation/runs");
      if (!runs.length) {
        panel.appendChild(el("p", { className: "notice", text: "Chưa có phương án phân bổ nào." }));
        return;
      }
      const wrap = el("div", { className: "table-wrap", style: "margin-top: 12px;" });
      const tbl = el("table");
      tbl.appendChild(
        el("thead", {}, [
          el("tr", {}, [
            el("th", { text: "Run ID" }),
            el("th", { text: "Thuật toán" }),
            el("th", { text: "Trạng thái" }),
            el("th", { text: "Số dòng đề xuất" }),
            el("th", { text: "Chỉ số (E / F / G / J)" }),
            el("th", { text: "Thời gian tạo (UTC)" }),
            el("th", { text: "Thao tác" }),
          ]),
        ])
      );
      const tbody = el("tbody");
      runs.forEach((r) => {
        const actionCell = el("td");
        if (r.status === "PROPOSED") {
          const btnPick = el("button", { type: "button", className: "secondary", text: "Chọn" });
          btnPick.addEventListener("click", () => {
            runIdInput.value = String(r.id);
            reasonInput.focus();
          });
          actionCell.appendChild(btnPick);
        } else {
          actionCell.textContent = "—";
        }
        tbody.appendChild(
          el("tr", {}, [
            el("td", { text: `#${r.id}` }),
            el("td", { text: r.algorithm }),
            el("td", { text: r.status }),
            el("td", { text: String(r.proposal.lines.length) }),
            el("td", { text: formatRunMetrics(r.proposal.metrics) }),
            el("td", { text: r.created_at }),
            actionCell,
          ])
        );
      });
      tbl.appendChild(tbody);
      wrap.appendChild(tbl);
      panel.appendChild(wrap);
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
    panel.appendChild(el("p", { className: "notice", text: "Đang tải danh sách commitments..." }));
    try {
      const rows = await api("/results");
      panel.replaceChildren(el("h3", { text: `Danh sách Commitments & Hủy phân bổ (${rows.length})` }));
      if (!rows.length) {
        panel.appendChild(el("p", { className: "notice", text: "Chưa có commitment nào được chốt." }));
        return;
      }
      const wrap = el("div", { className: "table-wrap" });
      const tbl = el("table");
      tbl.appendChild(
        el("thead", {}, [
          el("tr", {}, [
            el("th", { text: "Commitment" }),
            el("th", { text: "Run / Lô / Dòng YC" }),
            el("th", { text: "Vật phẩm" }),
            el("th", { text: "SL (Chốt / Nhận / Hủy / Còn giữ)" }),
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
          const modeSelect = el("select", { "aria-label": "Nguyên nhân hủy" }, [
            el("option", { value: "REALLOCATE", text: "Phân bổ lại (giữ nguồn & nhu cầu)" }),
            el("option", { value: "SUPPLY_WITHDRAWN", text: "Donor rút hàng (trừ nguồn cung)" }),
            el("option", { value: "DEMAND_WITHDRAWN", text: "Recipient hủy nhu cầu (nhả token)" }),
            el("option", { value: "BOTH_WITHDRAWN", text: "Hủy cả nguồn & nhu cầu" }),
          ]);
          const qtyIn = el("input", {
            type: "number",
            min: "1",
            max: String(r.reserved_quantity),
            value: String(r.reserved_quantity),
            style: "width: 78px;",
          });
          const reasonIn = el("input", { type: "text", placeholder: "Lý do hủy...", style: "width: 160px;" });
          const btnCancel = el("button", { type: "button", className: "danger", text: "Hủy" });

          const resetKey = () => clearStableEventKey(`admin-cancel-${r.commitment_id}`);
          modeSelect.addEventListener("change", resetKey);
          qtyIn.addEventListener("input", resetKey);
          reasonIn.addEventListener("input", resetKey);

          btnCancel.addEventListener("click", async () => {
            clearBanner();
            const q = Number.parseInt(qtyIn.value, 10) || 0;
            const mode = modeSelect.value;
            if (q <= 0 || q > r.reserved_quantity) {
              showBanner("err", `Số lượng hủy phải nằm trong khoảng 1..${r.reserved_quantity}.`);
              return;
            }
            if (!reasonIn.value.trim()) {
              showBanner("err", "Vui lòng nhập lý do hủy phân bổ.");
              return;
            }
            if (!window.confirm(`Xác nhận hủy ${q} đơn vị trên commitment #${r.commitment_id} (mode: ${mode})?`)) {
              return;
            }
            const actionId = `admin-cancel-${r.commitment_id}`;
            const eventKey = getStableEventKey(actionId);
            btnCancel.disabled = true;
            try {
              await api(`/admin/commitments/${r.commitment_id}/cancel?mode=${encodeURIComponent(mode)}`, {
                method: "POST",
                body: JSON.stringify({ event_key: eventKey, quantity: q, reason: reasonIn.value }),
              });
              clearStableEventKey(actionId);
              showBanner("ok", `Đã hủy ${q} đơn vị trên commitment #${r.commitment_id} (${mode}).`);
              await renderCommitmentsPanel();
            } catch (err) {
              showBanner("err", `Lỗi hủy commitment #${r.commitment_id}: ${err.message}`);
              btnCancel.disabled = false;
            }
          });
          actionCell.appendChild(el("div", { className: "row" }, [modeSelect, qtyIn, reasonIn, btnCancel]));
        } else {
          actionCell.textContent = "Đã kết thúc";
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
      wrap.appendChild(tbl);
      panel.appendChild(wrap);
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
      await refreshWhoAmI();
      switchTab("donations");
      showBanner("ok", `Đăng nhập thành công: ${out.user.display_name}`);
    } catch (err) {
      showBanner("err", `Đăng nhập thất bại: ${err.message}`);
    } finally {
      btnLogin.disabled = false;
    }
  });

  document.getElementById("btn-logout").addEventListener("click", async () => {
    try {
      if (getToken()) await api("/auth/logout", { method: "POST" });
    } catch (_) {
      // Ignore network error on logout
    }
    setToken("");
    stableEventKeys.clear();
    await refreshWhoAmI();
    switchTab("donations");
  });

  refreshWhoAmI().then(() => switchTab("donations"));
  document.getElementById('btn-reconcile').addEventListener('click', async()=>{
    const btn=document.getElementById('btn-reconcile'), target=document.getElementById('reconcile-output');btn.disabled=true;
    try{if(!currentUser||currentUser.role!=='ADMIN')throw Error('Cần Admin');const report=await api('/admin/reconciliation');target.replaceChildren(el('p',{text:`${report.ok?'OK':'Cần kiểm tra'} · schema ${report.schema_version} · ${report.issues.length} vấn đề`}));for(const issue of report.issues)target.appendChild(el('p',{text:issue}));}
    catch(e){target.textContent=e.message;}finally{btn.disabled=false;}
  });
})();