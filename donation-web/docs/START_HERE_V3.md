# F6U — V3 Phase 1: chuẩn bị test và nghiệm thu

## 1. Phạm vi và trạng thái

Bản này dành cho Phase 1 sau tích hợp G1–G6; không phải foundation 501 trước đây và không phải bản nghiệm thu Final. Đầu vào sửa lỗi: ZIP V3 sau merge metadata `a3d74dcbcd20701ee045843035a7c75f9ade080e`. Kiểm tra commit remote thực tế trước khi sử dụng. Giữ nguyên nghiệp vụ, schema và các thuật toán A/B/C; chỉ sửa khả năng phục hồi solver C và ngân sách timeout phía giao diện khi compare. Phase 2 chưa được triển khai trong bản sửa này. Xem `TEST_EVIDENCE.md` và `CONTRACT_V3.md`.

## 2. Setup trên Mac (mỗi máy một môi trường riêng)

Từ thư mục gốc repo đã cập nhật nhánh `integration/v3`:

```bash
cd donation-web
python3.12 -m venv .venv   # chỉ tạo nếu chưa có môi trường phù hợp
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python --version
node --version            # Node.js cần có để nghiệm thu JS behavioral tests
.venv/bin/python -m pytest -q
```

Không cần Groq key để chạy test offline. Không dùng lại database thật hoặc V2 để nghiệm thu. Nếu máy đã có `.venv` đúng Python 3.12, bỏ qua bước tạo. SciPy được pin 1.17.0; các gói khác theo requirements hiện có, ghi phiên bản thực tế khi báo kết quả. Một test JS cũ có thể return sớm nếu thiếu Node; không coi đó là đã nghiệm thu frontend.

## 3. Tạo môi trường test offline (khuyến nghị)

Chạy `bash scripts/start_phase1_test.sh` từ `donation-web`. Script tạo DB và upload dir mới trong thư mục tạm, hỏi mật khẩu Admin, mở Uvicorn ở 127.0.0.1:8000. Script **không** chỉnh `.env`, không dùng DB cũ và đặt key/vision model rỗng cho session offline kể cả nếu `.env` đã có key. Ghi lại đường dẫn nó in ra nếu muốn dùng lại dữ liệu test. Không tự xóa thư mục demo khi đang sử dụng.

Hoặc thực hiện thủ công trong cùng một terminal:

```bash
DEMO_DIR="$(mktemp -d)"
export F6U_V3_DB_PATH="$DEMO_DIR/demo.sqlite"
export F6U_V3_UPLOAD_DIR="$DEMO_DIR/uploads"
export GROQ_API_KEY='' AI_VISION_MODEL=''
.venv/bin/python -m app.v3.phase1_policy \
  --create-isolated-db "$F6U_V3_DB_PATH" --accept-proposed-profile
.venv/bin/python -m app.v3.auth
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Mở `http://127.0.0.1:8000/` (website SPA), `http://127.0.0.1:8000/docs` (Swagger), `http://127.0.0.1:8000/api/v3/health` (health). Đăng ký hai tài khoản Donor, Recipient độc lập; Admin tạo bằng CLI (không đăng ký công khai). Dùng các browser profile/tab độc lập nếu test đồng thời. Chú ý sessionStorage cùng tab giữ intent chưa xác nhận, không xóa storage giữa thao tác đang retry.

Profile được chọn rõ ràng cho DB test mới: 20 token/tháng; BAG, FOOTWEAR, BLANKET, JACKET cap 1 mỗi family; cost theo catalog; min expiry 7 ngày; B theo lịch 18:00 Asia/Ho_Chi_Minh; request_expiry_days chưa cấu hình. `python -m app.v3.phase1_policy` không có flag chỉ in cấu hình đề xuất. Không coi opt-in test là xác nhận chính sách production. Không có migration tự động từ V2 hay sửa policy của DB cũ.

Nếu muốn **chạy lại cùng DB test**, dừng server cũ, export đúng hai đường dẫn đã in, đặt lại key offline hoặc live phù hợp, chạy `uvicorn main:app` (không gọi create-isolated-db lại). Nếu cổng 8000 đang bị chiếm, dừng server cũ hoặc dùng cổng khác.

## 4. Groq thật và scheduler riêng

G2 (Trí) xác minh model text và vision được tài khoản Groq hỗ trợ. Nếu chưa có `.env`, `cp .env.example .env`; điền `GROQ_API_KEY`, `AI_MODEL`, `AI_VISION_MODEL` trên máy local, không commit. Chạy lại với `bash scripts/start_phase1_test.sh --live-ai` để opt-in một DB test mới dùng cấu hình AI của shell/.env; script không xác minh credential/model và không in key. Nếu dùng lại DB đã có, bỏ export rỗng bằng `unset GROQ_API_KEY AI_VISION_MODEL` khi muốn nạp `.env`, rồi khởi động lại server. Không chạy live test nếu chưa được người giữ key đồng ý. AI unavailable vẫn có fallback xét duyệt, không phải live pass.

Worker riêng trong terminal thứ hai, cùng repo và cùng DB/upload dir (copy hai lệnh export script in ra), `python` đúng venv:

```bash
.venv/bin/python -m app.v3.scheduler --watch
```

`--once` chỉ kiểm tra phút hiện tại; không dùng để ép giờ hệ thống. Worker chỉ chạy tại slot cấu hình, không tự bắt đầu cùng ASGI và không catch-up slot đã lỡ. Run now dùng cho chạy thủ công. Proposal không giữ kho trước duyệt; scheduler không auto approve. Không chạy đồng thời nhiều worker ngoài phạm vi demo nếu chưa nghiệm thu.

## 5. Checklist test thật trên trình duyệt (không thay thế pytest)

| ID | Người test | Thao tác và kết quả mong đợi |
|---|---|---|
| T01 | G1 | Đăng ký/login riêng Donor/Recipient; Admin CLI; đăng xuất; thử route sai, quyền sai, session hết hạn; không xem dữ liệu người khác. |
| T02 | G2 | Lookup `vở`, `tập`, `tập vở` về NOTEBOOK; thử tên mơ hồ, typo, không dấu; không tự thay loại hoặc thuộc tính an toàn. |
| T03 | G3 | Donor tạo phiếu 4 vở subtype hợp lệ, ảnh tổng hợp có consent; lưu nháp, submit; chưa có lot trước Admin duyệt. |
| T04 | G3/G6 | Admin xem ảnh/assessment/revision, duyệt đúng số lượng; 4 vở khả dụng. Thử ảnh sai, phiếu cũ, Donor rút món khi chưa giữ. |
| T05 | G4 | Hai Recipient, mỗi người cần 4 vở; offline vào NEEDS_REVIEW, Admin duyệt nếu hard rules đạt. Mỗi người HOLD 4 token. Thử yêu cầu 21 vở, 2 balo, dữ liệu không hợp lệ; không vào queue. |
| T06 | G5 | Admin compare A/B/C trên cùng snapshot: A cấp (4,0), B (2,2), C alpha=.2 (2,2), alpha=.5 (4,0) với cùng fixture chỉ 4 vở, đúng thứ tự approved_at. Compare không ghi run. |
| T07 | G5/G6 | Tạo proposal, xem context, metrics và chi tiết; chỉ approve một phương án, tạo commitments nguyên tử. Từ chối proposal hoặc stale snapshot không giữ kho. |
| T08 | G6/G1 | Chọn B ở T07: Donor báo ready từng commitment, Recipient nhận 1/2, retry đúng key không ghi trùng, Admin cancel DEMAND_WITHDRAWN phần còn lại. Token và stock đối soát đúng; kiểm các mode hủy khác bằng test tự động. |
| T09 | G5 | Chạy `test_g5_c_presolve_recovery.py` trên Mac; 15 alpha của snapshot nhiều loại, oracle, API C approve/handover. Thử Compare/Run now C .5 trên dữ liệu nhiều loại; không bỏ qua solver errors. |
| T10 | G1 | Thao tác UI desktop/mobile, kiểm loading, ảnh private, lỗi 401/403/409/422/503, lookup race, double click, modal retry, storage fail-safe; không xóa key khi kết quả chưa rõ. |
| T11 | G2 | Live text/vision, có ca đúng, thiếu dữ liệu, provider timeout và fallback; ghi model, thời gian, expected/actual; không lộ key hoặc PII. |
| T12 | G5/G6 | Scheduler 18h, duplicate slot, proposal approval, reconciliation, kiểm tra integrity/FK; ghi log và commit. |

Các ca test là synthetic, không chứng minh tiếp nhận/giao nhận hàng thật. Chụp minh chứng theo case ID, role, commit, dữ liệu đầu vào, expected/actual, pass/fail và thời điểm. Không dùng screenshot chứa thông tin cá nhân hoặc credential. Không ghi final pass nếu case chưa thực hiện. Nếu lỗi mới xuất hiện, giữ fixture/log, sửa nhánh riêng rồi regression lại.

## 6. Trách nhiệm và ranh giới

| G | Module |
|---|---|
| G1 Thư | auth, static/v3 SPA, client và UX |
| G2 Trí | catalog, AI parser/assessment và fallback |
| G3 Thành | Donor/ảnh/inventory, approved lots |
| G4 Tiến | Recipient/Token/Queue |
| G5 Danh | compatibility, engine A/B/C, snapshot, scheduler |
| G6 Luân | review, independent verifier, approval, handover, reconciliation |

`main.py` chỉ mount V3. V2 `legacy_main.py`, `app/api`, `app/common`, `app/db`, `app/services` và static cũ giữ cho regression. Không dùng V2 hoặc mock preview làm evidence cho V3. SQLite schema v3 seed; không tự sửa DDL hay import DB cũ. Cập nhật `CONTRACT_V3.md` khi có contract thay đổi; các file ADR lịch sử không phải chính sách tự động kích hoạt. Physical intake, alias động, notifications, diagnostics/export nâng cao là Phase 2 target, không mở rộng trong patch này.
