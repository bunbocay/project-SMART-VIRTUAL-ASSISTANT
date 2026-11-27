(() => {
  const banner = document.getElementById('g5-banner');
  const workspace = document.getElementById('g5-workspace');
  const algoEl = document.getElementById('run-algo');
  const alphaWrap = document.getElementById('alpha-wrap');
  const alphaEl = document.getElementById('run-alpha');

  function showBanner(type, text) {
    banner.hidden = false;
    banner.className = `f6u-banner ${type}`;
    banner.textContent = text;
  }

  function clearBanner() {
    banner.hidden = true;
    banner.textContent = '';
  }

  function buildTable(headers, rows) {
    const { el } = window.F6U;
    if (!rows.length) {
      return el('p', { className: 'f6u-muted', text: 'Không có dữ liệu.' });
    }
    const thead = el('thead', {}, [
      el('tr', {}, headers.map((h) => el('th', { text: h }))),
    ]);
    const tbody = el('tbody', {}, rows.map((cells) =>
      el('tr', {}, cells.map((cell) => el('td', {}, [typeof cell === 'string' || typeof cell === 'number' ? String(cell) : cell])))
    ));
    return el('table', {}, [thead, tbody]);
  }

  algoEl.addEventListener('change', () => {
    alphaWrap.hidden = algoEl.value !== 'C';
  });

  async function loadSnapshot() {
    const snap = await window.F6U.apiFetch('/allocation/snapshot');
    document.getElementById('snapshot-summary').textContent =
      `as_of: ${snap.as_of} · Nguồn cung: ${snap.items.length} lô · Nhu cầu: ${snap.requests.length} dòng`;

    document.getElementById('snapshot-lots').replaceChildren(
      buildTable(
        ['Lot ID', 'Loại', 'Subtype', 'Tình trạng', 'SL khả dụng'],
        snap.items.map((x) => [x.lot_id, x.item_type_id, x.subtype, x.condition, x.quantity])
      )
    );
    document.getElementById('snapshot-demands').replaceChildren(
      buildTable(
        ['Req Line', 'Loại', 'Subtype', 'Min Cond', 'SL còn thiếu'],
        snap.requests.map((x) => [x.request_line_id, x.item_type_id, x.subtype || '*', x.min_condition, x.quantity])
      )
    );
  }

  async function loadRuns() {
    const runs = await window.F6U.apiFetch('/allocation/runs');
    const { el } = window.F6U;
    document.getElementById('runs-table').replaceChildren(
      buildTable(
        ['Run ID', 'Thuật toán', 'Trạng thái', 'Số dòng đề xuất', 'Tạo lúc', 'Chi tiết'],
        runs.map((r) => {
          const btn = el('button', { type: 'button', className: 'f6u-btn secondary', text: 'Xem context' });
          btn.addEventListener('click', () => loadRunContext(r.id));
          return [
            r.id,
            r.algorithm,
            el('span', { className: 'f6u-badge', text: r.status }),
            r.proposal.lines.length,
            r.created_at,
            btn,
          ];
        })
      )
    );
  }

  async function loadRunContext(runId) {
    clearBanner();
    try {
      const ctx = await window.F6U.apiFetch(`/allocation/runs/${runId}/context`);
      document.getElementById('run-context-box').hidden = false;
      document.getElementById('run-context-title').textContent = `Chi tiết Run #${runId}`;
      document.getElementById('run-context-json').textContent = JSON.stringify(ctx, null, 2);
    } catch (err) {
      showBanner('err', err.message || 'Không tải được context.');
    }
  }

  document.getElementById('btn-refresh-snapshot').addEventListener('click', async () => {
    clearBanner();
    try { await loadSnapshot(); } catch (err) { showBanner('err', err.message); }
  });

  document.getElementById('btn-refresh-runs').addEventListener('click', async () => {
    clearBanner();
    try { await loadRuns(); } catch (err) { showBanner('err', err.message); }
  });

  document.getElementById('btn-create-run').addEventListener('click', async () => {
    clearBanner();
    const algorithm = algoEl.value;
    const payload = { algorithm, alpha: algorithm === 'C' ? Number(alphaEl.value) : null };
    try {
      const run = await window.F6U.apiFetch('/allocation/runs', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      showBanner('ok', `Đã tạo Proposal Run #${run.id} (${run.algorithm}) ở trạng thái ${run.status}.`);
      await loadRuns();
      await loadRunContext(run.id);
    } catch (err) {
      showBanner('err', err.message || 'Không thể tạo run.');
    }
  });

  document.getElementById('btn-compare').addEventListener('click', async () => {
    clearBanner();
    const alpha = Number(alphaEl.value);
    try {
      const data = await window.F6U.apiFetch(`/allocation/compare?alpha=${encodeURIComponent(alpha)}`);
      const proposals = data.proposals || data;
      const entries = Object.entries(proposals);
      document.getElementById('compare-output').hidden = false;
      document.getElementById('compare-table').replaceChildren(
        buildTable(
          ['Thuật toán', 'Số dòng match', 'Metrics'],
          entries.map(([algo, prop]) => [
            algo,
            prop && prop.lines ? prop.lines.length : 0,
            JSON.stringify(prop && prop.metrics ? prop.metrics : prop),
          ])
        )
      );
    } catch (err) {
      showBanner('err', err.message || 'Không thể so sánh thuật toán.');
    }
  });

  document.addEventListener('DOMContentLoaded', async () => {
    const user = await window.F6U.initHeader({ activeId: 'allocation' });
    if (!user) {
      showBanner('warn', 'Vui lòng đăng nhập bằng tài khoản ADMIN để sử dụng phân hệ G5.');
      return;
    }
    if (user.role !== 'ADMIN') {
      showBanner('err', `Tài khoản hiện tại (${user.role}) không có quyền truy cập trang ADMIN.`);
      return;
    }
    workspace.hidden = false;
    try {
      await Promise.all([loadSnapshot(), loadRuns()]);
    } catch (err) {
      showBanner('err', err.message || 'Không tải được dữ liệu G5.');
    }
  });
})();
