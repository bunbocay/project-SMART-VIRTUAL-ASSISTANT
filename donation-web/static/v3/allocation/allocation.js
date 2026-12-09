import { formatResponseErrorVi } from "../shared/i18n-vi.js";
(() => {
  'use strict';
  const TOKEN_KEY='f6u_v3_token';
  const $=id=>document.getElementById(id);
  const node=(tag,value='')=>{const n=document.createElement(tag);n.textContent=String(value);return n;};
  const metric=v=>typeof v==='number' && Number.isFinite(v)?v.toFixed(4):'—';
  let authorized=false;
  const controls=['refresh','compare','create-run'];
  function disable(busy){for(const id of controls) $(id).disabled=busy||!authorized;}
  async function api(path,opts={}) {
    const token=sessionStorage.getItem(TOKEN_KEY);
    if(!token) throw Error('Chưa đăng nhập Admin.');
    const response=await fetch('/api/v3'+path,{...opts,headers:{'Content-Type':'application/json',Authorization:`Bearer ${token}`}});
    const body=await response.json().catch(()=>null);
    if(response.status===401){sessionStorage.removeItem(TOKEN_KEY);authorized=false;disable(false);$('auth-status').textContent='Phiên hết hạn.';}
    if(!response.ok) throw Error(formatResponseErrorVi(body, response.status));
    return body;
  }
  function table(labels,rows){const wrap=node('div');wrap.className='table-wrap';const t=node('table'),h=node('thead'),r=node('tr'),b=node('tbody');r.append(...labels.map(x=>node('th',x)));h.append(r);for(const values of rows){const tr=node('tr');tr.append(...values.map(x=>node('td',x)));b.append(tr);}t.append(h,b);wrap.append(t);return wrap;}
  function alpha(){const v=$('alpha');if(v.value.trim()===''||!v.checkValidity())throw Error('α phải từ 0 đến 1.');return Number(v.value);}
  function proposalLines(proposal){return table(['Lô','Dòng nhu cầu','Số lượng'],proposal.lines.map(l=>[l.lot_id,l.request_line_id,l.quantity]));}
  function renderCompare(data){
    if(data.benchmark_only!==true||!Array.isArray(data.results)||data.results.length!==3||data.results.map(x=>x.algorithm).join('')!=='ABC')throw Error('API so sánh không đúng contract A/B/C.');
    const out=$('comparison');out.replaceChildren();
    out.append(node('p',`Ảnh chụp: ${data.snapshot.as_of} — ${data.snapshot.items.length} lô, ${data.snapshot.requests.length} dòng nhu cầu. Chỉ so sánh, chưa lưu proposal.`));
    out.append(table(['Phương án','E','F','G','J','Trạng thái giải'],data.results.map(e=>[e.algorithm,...['E','F','G','J'].map(k=>metric(e.proposal?.metrics?.[k])),e.error||e.metadata?.solver_status||'—'])));
    for(const entry of data.results){const section=node('article');section.append(node('h3',`Phương án ${entry.algorithm}`));if(entry.error){section.append(node('p',entry.error));out.append(section);continue;}
      const analysis=entry.analysis;section.append(table(['Vật phẩm','Đơn vị','Cung','Nhu cầu','Đề xuất','Thiếu'],Object.entries(analysis?.per_type||{}).map(([id,v])=>[v.name || id,v.unit,v.supply,v.demand,v.allocated,v.shortage])));
      section.append(node('p','Chi tiết đề xuất theo lô và dòng nhu cầu:'));section.append(proposalLines(entry.proposal));out.append(section);
    }
  }
  async function refresh(){const snap=await api('/allocation/snapshot');$('snapshot').textContent=`${snap.items.length} lô nguồn cung đã duyệt · ${snap.requests.length} dòng nhu cầu còn lại · ${snap.as_of}`;}
  async function action(status,fn){if(!authorized)return;disable(true);$(status).textContent='Đang xử lý...';try{await fn();}catch(e){$(status).textContent=e.message;}finally{disable(false);}}
  $('refresh').addEventListener('click',()=>action('snapshot',refresh));
  $('compare').addEventListener('click',()=>action('compare-status',async()=>{$('comparison').replaceChildren();const data=await api(`/allocation/compare?alpha=${encodeURIComponent(alpha())}`);renderCompare(data);$('compare-status').textContent='Đã so sánh. Không có cam kết phân bổ nào được tạo.';}));
  $('create-run').addEventListener('click',()=>action('run-status',async()=>{const algorithm=$('algorithm').value;const payload={algorithm};if(algorithm==='C')payload.alpha=alpha();if(!window.confirm(`Tạo phương án đề xuất ${algorithm} từ dữ liệu hiện tại? Hệ thống sẽ kiểm chứng độc lập trước khi phê duyệt.`)){$('run-status').textContent='Đã hủy thao tác.';return;}const r=await api('/allocation/runs',{method:'POST',body:JSON.stringify(payload)});$('run-status').textContent=r.status==='PROPOSED'?`Đợt #${r.id} · Đề xuất (chưa giữ kho) · Phương án ${r.algorithm}.`:`Run #${r.id} · ${r.status} · ${r.algorithm}. Đây là run đã tồn tại, không phải đề xuất mới; kiểm tra lịch sử và trạng thái dữ liệu.`;$('run-details').replaceChildren(proposalLines(r.proposal));}));
  (async()=>{disable(true);try{const me=await api('/auth/me');if(me.role!=='ADMIN')throw Error('Cần tài khoản Admin.');authorized=true;$('auth-status').textContent='Đã xác thực Admin.';await refresh();}catch(e){$('auth-status').textContent=e.message;}finally{disable(false);}})();
})();
