# F6U — Shared Contract V3 (Phase 1 integrated test candidate)

## 1. Nghiệp vụ đã chốt / chưa chốt
**Đã chốt:** Donor và Recipient chỉ cá nhân; tài khoản ba role độc lập. Donor tạo phiếu online + ảnh; AI đánh giá rồi Admin duyệt bắt buộc; chỉ nguồn cung được duyệt trực tuyến mới được tạo lô. Recipient backend validation + token, AI PASS thì tự vào queue; AI cảnh báo/không chắc/lỗi thì Admin xét duyệt; sai dữ liệu/vượt token phải chỉnh sửa. Đến giờ hoặc Admin bấm chạy, lấy snapshot kho khả dụng và nhu cầu còn thiếu, triển khai A/B/C ngay giai đoạn 1. Kết quả chỉ đề xuất cho đến Admin duyệt. Từng món rời, không combo. Condition chỉ GOOD/USABLE/UNUSABLE; NEEDS_REVIEW là trạng thái phiếu/AI, không là condition. Timestamp cho thay đổi nghiệp vụ; phân lô theo nguồn gốc, loại, subtype, condition, attributes, expiry. Kho là nguồn cung đã duyệt online, không phải hàng đã kiểm đếm. Giao nhận chỉ là xác nhận trực tuyến. Tìm kiếm Donor nâng cao, thông báo tự động, analytics để GĐ2; vẫn lưu provenance/events từ GĐ1.

**Đề xuất chưa phê duyệt (không tự động áp dụng):** 20 token/tháng và trọng số seed; giới hạn family BAG/FOOTWEAR/BLANKET/JACKET; giữ token khi submit, dùng khi receive, hoàn khi từ chối/hủy, token held mang qua tháng; FIFO từ approved_at; lịch 18h giờ Việt Nam. Profile thử nghiệm trong `phase1_policy.py` chọn B, min_expiry_days=7, request_expiry_days=None; cần nhóm phê duyệt trước khi áp dụng ngoài DB test. `settings.policy_status=DRAFT`, scheduler chưa chạy, không có chính sách ngầm. G4/G6 phải thống nhất trước bật quota; chọn chính sách, viết test. Cần thống nhất per-item weights/units và giới hạn đặc thù. Catalog seed là đề xuất 34 loại cơ bản (xem `catalog.py` là nguồn chính xác, không hardcode lại trong JS).

**A/B/C hiện hành:** A FCFS greedy; B constraint-aware fair greedy; C integer MILP với J=αE+(1−α)F. E là trung bình tỷ lệ hoàn thành đầy đủ ở cấp dòng và phiếu; F là trung bình utility từng đoạn ở hai cấp; G là trung bình tỷ lệ đáp ứng dòng. Tie-break J → G → FIFO_LINE → PAIR_LEX. `RunIn.alpha` chỉ dành cho C, 0..1; A/B null. Xem `metrics.py`, `allocation_engine.py`, `verification.py` và `G5_IMPLEMENTATION.md` cho đặc tả. Bản sửa solver chỉ retry một lần không presolve ở stage sau J nếu status=2; giữ deadline, constraints và verifier, không tự nới tolerance hay đổi objective. Config có `presolve_recovery_stages` để truy vết. V2 chỉ tham chiếu.

## 2. Model và quy tắc dữ liệu
`app/v3/contracts.py` định nghĩa Pydantic strict + extra=forbid; OpenAPI sinh bởi FastAPI. Không nhận `user_id`/role trong phiếu, lấy từ session. `item_type_id` là ID chuẩn, category tự suy từ catalog. `subtype`: cung phải cụ thể, nhu cầu null = bất kỳ subtype. `attributes`: supply, `requirements`: demand; thiếu/unknown bên supply dùng null hoặc omit; demand bỏ key nếu không yêu cầu, không dùng null. Attribute comparison theo `compatibility.py`: canonical type chính xác; subtype nếu nhu cầu chỉ định; min_condition; các thuộc tính trong MIN_NUMERIC và max_laptop_inches dùng gte, water_resistance dùng ordered_gte, text normalized_eq, các trường khác theo schema. Thiếu thuộc tính bắt buộc không tạo cạnh. G2 chặn món ngoài catalog; similarity chỉ gợi ý canonical, không tự bỏ ràng buộc.

Đơn vị tính lấy từ catalog, quy cách ghi trong attrs. Token cost server lấy từ catalog/settings và lưu `request_lines.token_cost` lúc submit. Không dùng số token từ frontend. Cần xác nhận chính sách theo quy cách trước khi bật. Đồ ăn/đồ uống phải nguyên bao bì, có expiry hợp lệ, condition GOOD; đồ vệ sinh phải nguyên bao bì, giày/dép/tất đủ đôi; backend G3/G5/G6 kiểm tra, không chỉ đọc ảnh. Guard SQL chỉ bao phủ một phần; không tuyên bố đã kiểm chứng an toàn. Thuộc tính ảnh không chứng minh chống nước/hàng đã giao. Mỗi row mutable phải cập nhật `updated_at` trong service; DB default chỉ lúc insert. UTC ISO 8601; tháng quota và lịch theo Asia/Ho_Chi_Minh.

## 3. Luồng và trạng thái
Donor: `DRAFT → PENDING_AI → PENDING_REVIEW → APPROVED / NEEDS_REVIEW / REJECTED`; NEEDS_REVIEW sửa + tăng revision rồi submit lại; CANCELLED chỉ theo điều kiện. Không duyệt bằng AI. Ảnh upload multipart theo line và revision, ngoài webroot; validate magic bytes, MIME, kích thước, owner; chỉ Admin và đúng Donor được đọc. G2 lưu assessment revision/provider/model/flags. Nếu AI unavailable thì PENDING_REVIEW kèm lý do (Admin xem thủ công).

Recipient: DRAFT → submit (backend validation + token giữ atomic nếu chính sách đã chốt) → PENDING_AI. PASS không flags + backend đạt → review source AUTO → APPROVED + approved_at. AI cảnh báo/không chắc/UNAVAILABLE → NEEDS_REVIEW; Admin APPROVED nếu hard rules vẫn đạt, hoặc NEEDS_REVIEW/REJECTED. Sai dữ liệu hoặc token không đủ: 422/409, không đưa queue. Nếu chỉnh sửa phải tăng revision, đánh giá lại, tính chênh token. Chỉ approved và remaining>0 tham gia queue. Đóng/hủy không làm mất lịch sử hoặc commitment chưa xử lý. Không gộp cả tình trạng fulfillment vào form review status.

Run: PROPOSED → APPROVED/REJECTED/STALE. Không lấy current run làm reservation. Mỗi approved line sinh một commitment, qty ban đầu immutable. Commitment `reserved = qty - received - cancelled`. READY/RECEIVED/CANCELLED là sự kiện handover, có thể partial. Hiển thị MATCHED/READY_FOR_PICKUP/RECEIVED từ số lượng và ready_at; nếu partial/hủy hiển thị riêng, không ép toàn phiếu received. Không gọi proposed hoặc matched là đã nhận thật.

## 4. API namespaces
Tất cả prefix `/api/v3`. `GET /health`, `GET /catalog?q=...` public; auth `/auth/register`, `/auth/login`, `/auth/me`, `/auth/logout`. Các router nghiệp vụ protected Bearer, G3/G4/G6 vẫn phải kiểm tra owner theo resource (role không đủ). Hợp đồng request/response chính tại `contracts.py`; OpenAPI `/docs`, `/openapi.json`. Bảng dưới là các namespace nghiệp vụ đã triển khai; OpenAPI sinh từ source là hợp đồng endpoint đầy đủ và chính xác.
| Module | Route | Quyền / ý nghĩa |
|---|---|---|
| G2 | GET /catalog, /catalog/version, /catalog/lookup, /catalog/{item_type_id}/fields | Public; chỉ catalog, không lộ stock |
| G2 | POST /ai/parse | Donor/Recipient đúng mode, nháp, không ghi DB |
| G3 | POST/GET /donations, GET/PATCH /donations/{form_id} | Donor own, tạo DRAFT, lấy line ID |
| G3 | POST /donations/{form_id}/lines/{line_id}/images | Donor own, multipart, trả ImageOut |
| G3 | GET /donations/{form_id}/lines/{line_id}/images/{image_id} | owner hoặc Admin, không public URL |
| G3 | POST /donations/{form_id}/submit hoặc /cancel | Donor own |
| G3 | GET /inventory, GET /inventory/{lot_id} | Admin |
| G3 | POST /inventory/{lot_id}/withdraw hoặc /block | Admin |
| G4 | POST/GET /requests, GET/PATCH /requests/{form_id} | Recipient own |
| G4 | POST /requests/{form_id}/submit hoặc /cancel | Recipient own |
| G4 | GET /tokens, GET /queue | Recipient own / Admin |
| G5 | GET /allocation/snapshot | Admin, đang hoạt động read-only |
| G5 | POST/GET /allocation/runs, GET /allocation/runs/{run_id} | Admin, chỉ proposal |
| G5 | GET /allocation/compare, GET /allocation/runs/{run_id}/context | Admin; compare read-only |
| G6 | GET /admin/reviews/donations, GET/POST /admin/reviews/donations/{form_id} | Admin, decision+revision+lots |
| G6 | GET /admin/reviews/requests, GET/POST /admin/reviews/requests/{form_id} | Admin, ngoại lệ |
| G6 | POST /admin/allocation/runs/{run_id}/decision | Admin, transaction duyệt |
| G6 | GET /results | theo role + owner |
| G6 | POST /commitments/{commitment_id}/ready hoặc /receive | Donor/Recipient own; event_key idempotent |
| G6 | POST /admin/commitments/{commitment_id}/cancel | Admin |
| G6 | GET /admin/reviews/{kind}/{form_id}/assessment, GET /admin/reconciliation | Admin |

Catalog/settings CRUD động chưa có trong Phase 1. HTTP 400/422 validation, 401 chưa xác thực, 403 sai role, 404 không tồn tại/không thuộc quyền theo policy, 409 conflict/duplicate/stale/quota, 503 provider/solver/policy guard tùy endpoint. Không trả success giả. Không trả chi tiết SQL/key/PII.

## 5. DB / transaction / merge contract
V3 có tables users/sessions, item_types/settings, donation_forms/lines/images, request_forms/lines, ai_assessments/review_records, inventory_lots, allocation_runs/lines, commitments, token_events, handover_events, audit_events. Tên trường chính xác tại schema.sql. Catalog seed code và DB mirror: chưa có cập nhật runtime; nếu G2 cho admin đổi catalog, phải chuyển validation/API sang cùng nguồn DB và migration có version, không duy trì hai bộ divergent.

**Approval Donor:** G6 mở `with get_db(write=True) as conn`, kiểm role/revision/image/AI/hard rules; viết review ADMIN, update approved_quantity từng line và form APPROVED+approved_at, gọi G3 create_approved_lots với *cùng conn*. Tổng lô theo line bằng lượng được duyệt (trigger chống vượt, service bảo đảm bằng). Mỗi lot cùng item_type_id, attrs/condition/expiry, không gộp khác nguồn. `UNUSABLE` không sinh lô. Duplicate approval phải bị chặn; rollback nếu bất kỳ bước lỗi. Cập nhật/withdraw không thay lịch sử, không làm mất hàng đã giữ.

**Recipient:** G4 giữ token trong BEGIN IMMEDIATE, kiểm quota trên cùng conn; sau AI, kiểm revision + hard rules lại. AUTO review requires latest PASS; G6 dùng service G4 khi duyệt ngoại lệ. Set approved_quantity và approved_at. AI call bên ngoài write transaction; không giữ lock khi gọi model. `token_events` append only; `v_token_held` tổng HOLD - CONSUME - RELEASE theo line; `used` sum CONSUME theo local month. `available=allowance-used-held` (không âm; held all periods). G4 phải thực thi policy và kiểm family caps/duplicate/revision; schema chưa tự enforce quota 20. Partial approval/rejection phải release đúng phần. Event_key unique; retry không ghi trùng. Nếu đổi policy không hồi tố token_cost đã giữ.

**Allocation:** G5 `read_snapshot()` dùng một read transaction. Input `Snapshot.as_of` UTC, `Supply.quantity` là khả dụng, `Demand.quantity` là còn thiếu, ID duy nhất. Algorithm pure, không mutate DB, output `Proposal` với line `{lot_id, request_line_id, quantity}`. Lưu snapshot/config/metrics/run status PROPOSED, không giữ kho. So sánh cả ba trên cùng input; chỉ chọn duyệt một proposal; G6 check stale and revalidate mọi hard rule tại commit. `ports.py` là interface giữa các nhóm. G5 scheduler worker riêng và manual dùng chung service, lease/idempotency chống concurrent run; scheduler không khởi chạy tự động cùng ASGI.

**Approve run:** G6 BEGIN IMMEDIATE → check status PROPOSED, current stock/demand + compatibility/safety + independent verifier + revision/config → update run APPROVED, approved_by/at → insert commitment cho tất cả allocation lines → audit → commit. Insert guard kiểm lượng hiện tại và trạng thái run; nếu bất kỳ line fail phải rollback toàn bộ. Không commit một run APPROVED thiếu commitment. Không dùng `MAX(0,...)` che negative balance. Handover/cancel cũng update commitment + event + token + withdrawal/demand restore cùng transaction; nếu Donor rút đồ, không tự động trả đồ đã rút vào availability. Đóng phiếu cần xử lý toàn bộ cam kết còn mở. G6 phải kiểm quyền resource, state transition, idempotency và reconciliation. Không nested `get_db()` hoặc commit ở service con.

Views: `v_inventory_quantities.available_quantity = approved - withdrawn - reserved - received` nếu supply còn đủ điều kiện; `v_request_quantities.remaining_quantity = approved - cancelled - reserved - received` nếu form APPROVED. SQL expiry hiện chỉ kiểm ngày chưa hết hạn + GOOD cho food/drink; profile test có buffer 7 ngày, service G5/G6 kiểm tra theo active policy. Snapshot không thay thế verifier. Guard SQL phòng thủ một phần, không phải toàn bộ workflow. Không chỉnh trực tiếp bảng bằng UI SQLite để demo thành công.

## 6. Nghiệm thu trước merge và học thuật
Mỗi PR có tests cho success/failure/permission/concurrency/rollback liên quan, cập nhật contract khi thay shape. G5/G6 cùng test A/B/C, no over-supply/demand, stale, no double allocation across runs. G2 test aliases, unsupported type, AI malformed/timeout/live riêng, false positive similarity; G4 test simultaneous submission and month rollover; G3 test split lots, image access, no approval bypass; G1 security and UI. Giữ 219 V2 regression như bằng chứng nền, bổ sung V3 tests. Tài liệu R1–R8: use cases, deterministic algorithms, data modeling, AI, orchestration/fallback, working system, risk/reliability, evaluation/iteration. FB-01 giảm rủi ro tự nhập kho nhưng chưa xác minh vật lý; FB-02 catalog/ảnh; FB-03 token cá nhân; FB-04 matching; FB-05 approval/UI; FB-06 giao nhận trực tuyến; FB-07 provenance để analytics GĐ2. Không tuyên bố thầy đã chấp thuận phạm vi thay đổi nếu chưa xác nhận.
