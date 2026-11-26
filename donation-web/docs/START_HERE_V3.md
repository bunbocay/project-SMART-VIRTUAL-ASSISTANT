# F6U — V3 Foundation / Phase 1

**Mốc đầu vào:** `project-SMART-VIRTUAL-ASSISTANT-integration-mvp (4).zip` (Groq); tham chiếu hồ sơ bàn giao 23/11/2026: 02, 04, 06, 07, 08 và Contract V2. Quyết định buổi họp sau hồ sơ được ưu tiên. Đây là bản nền để sáu thành viên phát triển, không phải sản phẩm cuối. Không đánh đồng việc có schema, API signature hoặc test với chức năng đã triển khai.

## 1. Cài đặt và chạy (macOS / Python 3.12)
Tại thư mục gốc repo:
```bash
cd donation-web
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m app.v3.database
python -m pytest -q tests tests_v3
python -m app.v3.auth  # tạo admin local, nhập username/name/password qua prompt, không có pass mặc định
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```
Mở http://127.0.0.1:8000/ và http://127.0.0.1:8000/docs. Đăng ký Donor/Recipient và đăng nhập qua Swagger; copy `access_token` vào Authorize (Bearer). `GET /api/v3/auth/me` kiểm tra role, `GET /api/v3/allocation/snapshot` chỉ Admin. `GET /api/v3/catalog?q=vở` dùng chung. API nghiệp vụ còn chờ triển khai trả 501 sau kiểm tra quyền/validation.

Groq: `cp .env.example .env` nếu chưa có `.env`, điền `GROQ_API_KEY` local khi G2 cần. Không cần key để khởi động nền, test hoặc sử dụng catalog. `AI_MODEL=openai/gpt-oss-120b` giữ cấu hình text MVP; `AI_VISION_MODEL` để trống tới khi G2 xác minh model vision và test thật. Không gửi key lên Git. `.env` dùng cho AI; nếu cần đổi đường dẫn DB hãy export biến môi trường trước khi chạy.

## 2. Phân biệt V2 và V3
- `main.py`: V3, chỉ mount router `app/v3`, không mount route cũ, không dùng JS form cũ.
- `legacy_main.py`, `app/api`, `app/common/contracts.py`, `app/db`, `app/services`, `static` (trừ `static/v3`): V2, giữ để tham chiếu và regression. Chỉ chạy legacy local nếu cần, không dùng làm hệ thống V3 hoặc public deploy: `python -m uvicorn legacy_main:app --host 127.0.0.1 --port 8001`.
- `data/inventory_v3.db` là DB V3 mới, auto-create bằng `app.v3.database`. `data/inventory.db` vẫn thuộc V2. Không tự nhập dữ liệu V2 vào V3 vì chưa được duyệt và thiếu user/attributes.
- Không gửi .db, .env, ảnh local hay .venv lên repo. Mỗi thành viên tự tạo DB. Không xóa DB có dữ liệu thật. DB test dùng tmp_path riêng. Khi thay schema sau bản nền, dùng migration tăng `user_version`, không sửa DDL rồi hy vọng DB cũ tự cập nhật. Chỉ reset DB local trống/dữ liệu test sau khi backup và thông báo. Không tự động migrate V2 thành supply đã duyệt.
- `app/v3/schema.sql` là DDL khởi tạo; `app/v3/database.py` thực thi schema và seed trong transaction. Unknown/non-V3 DB bị từ chối. Giữ foreign_keys ON. Không gọi `executescript()` trong transaction nghiệp vụ.

## 3. Trạng thái thực tế của nền
| Thành phần | Có trong bản nền | Thành viên tiếp tục |
|---|---|---|
| G1 | Auth API scrypt, session bearer 8 giờ, role riêng, admin CLI, landing page | Profile, auth UX, quản trị session/rate limit, giao diện chung, security hardening |
| G2 | Catalog seed, validation, search tên/alias, contract AI | Groq V3 prompt, AI ảnh và nhu cầu, schema thuộc tính hoàn thiện, autocomplete UI, fallback |
| G3 | Contract + schema phiếu/ảnh/lô + router có kiểm quyền | CRUD phiếu/ảnh, bảo mật file, tạo lô sau duyệt, kho/withdrawal, UI |
| G4 | Contract + schema yêu cầu/ledger/queue, view held/remaining | Kiểm tra token/giữ/hoàn/consume, tự động duyệt/ngoại lệ, CRUD phiếu, UI |
| G5 | Snapshot read-only, typed A/B/C input/output, V2 A làm tham chiếu | Compatibility V3, A/B/C thật, scheduler, benchmark, proposal persistence, UI |
| G6 | Schema review/run/commitment/handover/audit, SQL guard cơ bản, routes | Review service, verifier A/B/C, approve/cancel/handover atomic, history, UI |

API stub 501 là có chủ đích, không phải phần đã hoàn thành. Auth chỉ là nền local, chưa đủ production (HTTPS, rate limit, CSRF nếu chuyển cookie, session revocation policy, audit/security review). Không cần thay toàn bộ stack. Kế thừa V2 nhưng không trộn V2 contracts với V3.

## 4. File ownership / song song
Mỗi người code router nghiệp vụ + service + tests + UI riêng, giữ cấu trúc `app/v3/` và `static/v3/`. Không copy 6 phiên bản `schema.sql` hay `main.py`.

| Nhóm | File chủ trì (thêm service tương ứng vào app/v3/) | FE | Test |
|---|---|---|---|
| G1 | auth.py; main.py (điều phối router), shared frontend | static/v3/auth/, shared/ | tests_v3/test_g1_*.py |
| G2 | catalog.py; routers/catalog_ai.py; ai_service.py (V3) | static/v3/catalog/, ai/ | tests_v3/test_g2_*.py |
| G3 | routers/donations.py; donation_service.py; inventory_service.py | static/v3/donor/, inventory/ | tests_v3/test_g3_*.py |
| G4 | routers/requests.py; request_service.py; token_service.py | static/v3/recipient/, queue/ | tests_v3/test_g4_*.py |
| G5 | routers/allocation.py; snapshot.py; compatibility.py; allocation_engine.py; scheduler.py | static/v3/allocation/ | tests_v3/test_g5_*.py |
| G6 | routers/admin.py; review_service.py; verification.py; result_service.py | static/v3/admin/, results/ | tests_v3/test_g6_*.py |

Shared files `contracts.py`, `ports.py`, `database.py`, `schema.sql`, `requirements.txt`: một người điều phối (đề xuất G6 với G1/G5), PR riêng, báo cả nhóm trước khi đổi. Mỗi nhóm chỉnh frontend nghiệp vụ mình; G1 tích hợp layout. Tạo file mới theo phân vùng, không sửa nhiều module khác đồng thời. API client nên dùng cùng Bearer token; tránh lưu access token lâu trong localStorage (G1 chốt cơ chế). Không gắn mật khẩu/key vào HTML/JS.

## 5. Đọc tiếp
- `CONTRACT_V3.md`: dữ liệu, route, trạng thái, invariant, transaction và các quyết định chưa chốt.
- `GIT_V3.md`: cách tạo nhánh nền từ integration/mvp và quy trình Pull Request.
- `TEST_EVIDENCE.md`: phạm vi test đã thực hiện, giới hạn còn lại.
- `fixtures/v3_snapshot_example.json`: fixture offline cho G5/G6, không phải dữ liệu thực.
