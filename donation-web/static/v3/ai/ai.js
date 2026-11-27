const TOKEN_KEY = 'f6u_v3_token';
const tokenEl = document.getElementById('ai-token');
const modeEl = document.getElementById('ai-mode');
const textEl = document.getElementById('ai-text');
const formEl = document.getElementById('ai-parse-form');
const submitBtn = document.getElementById('ai-submit-btn');
const statusLineEl = document.getElementById('ai-status-line');
const resultSection = document.getElementById('ai-result-section');
const bannerEl = document.getElementById('ai-banner');
const missingWrap = document.getElementById('ai-missing-wrap');
const missingList = document.getElementById('ai-missing-list');
const outputEl = document.getElementById('ai-output');

const savedSessionToken = sessionStorage.getItem(TOKEN_KEY) || '';
if (savedSessionToken && !tokenEl.value) {
  tokenEl.value = savedSessionToken;
}

function clearChildren(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function bannerClass(status) {
  if (status === 'READY') return 'g2-banner ready';
  if (status === 'NEEDS_CLARIFICATION') return 'g2-banner clarify';
  return 'g2-banner unavailable';
}

formEl.addEventListener('submit', async (event) => {
  event.preventDefault();
  const token = tokenEl.value.trim();
  const text = textEl.value.trim();
  const mode = modeEl.value;

  if (!token) {
    statusLineEl.textContent = 'Vui lòng nhập Bearer access_token (Donor hoặc Recipient) trước khi gọi API.';
    return;
  }
  if (!text) {
    statusLineEl.textContent = 'Vui lòng nhập mô tả vật phẩm.';
    return;
  }

  submitBtn.disabled = true;
  statusLineEl.textContent = 'Đang gửi yêu cầu phân tích tới /api/v3/ai/parse...';

  try {
    const res = await fetch('/api/v3/ai/parse', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ mode, text }),
    });

    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      resultSection.hidden = false;
      bannerEl.className = 'g2-banner unavailable';
      bannerEl.textContent = `Lỗi HTTP ${res.status}: ${data.detail || 'Không thể phân tích bản nháp.'}`;
      missingWrap.hidden = true;
      outputEl.textContent = JSON.stringify(data, null, 2);
      statusLineEl.textContent = 'Yêu cầu không thành công.';
      return;
    }

    resultSection.hidden = false;
    bannerEl.className = bannerClass(data.status);
    bannerEl.textContent = `Trạng thái: ${data.status} — ${data.message || ''}`;

    clearChildren(missingList);
    const missing = Array.isArray(data.missing_fields) ? data.missing_fields : [];
    if (missing.length > 0) {
      missingWrap.hidden = false;
      for (const field of missing) {
        const li = document.createElement('li');
        li.textContent = field;
        missingList.appendChild(li);
      }
    } else {
      missingWrap.hidden = true;
    }

    outputEl.textContent = JSON.stringify(data.draft || {}, null, 2);
    statusLineEl.textContent = 'Đã nhận bản nháp từ AI. Vui lòng kiểm tra kỹ trước khi tạo phiếu.';
  } catch (err) {
    statusLineEl.textContent = `Lỗi kết nối: ${err.message}`;
  } finally {
    submitBtn.disabled = false;
  }
});
