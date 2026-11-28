# G3 — Quyết định tạm chốt ADR07 và ADR08

**Trạng thái:** TẠM CHỐT. Nhóm trưởng ủy quyền cho người phụ trách G3 chọn phương án hợp lý vì thời gian gấp và không họp kịp. Cần ghi biên bản xác nhận của G2, G3, G4, G6 trước khi merge vào `integration/v3`.

Mọi giá trị dưới đây nằm trong code G3 (`app/v3/donation_media.py`, `app/v3/donation_service.py`, `app/v3/inventory_service.py`). Khi nhóm đổi quyết định, sửa cả tài liệu này lẫn code.

## ADR07 — Ảnh minh chứng và AI đánh giá ảnh

| Hạng mục | Quyết định tạm |
|---|---|
| Số ảnh | 1–3 ảnh mỗi dòng, ở đúng revision hiện tại. Thiếu hoặc thừa thì không cho submit (422 / 409). |
| Định dạng | Nhận diện bằng magic bytes: JPEG, PNG, WEBP. Tên file và Content-Type của client bị bỏ qua. |
| Dung lượng | Tối đa 5 MiB (5 × 1024² byte) mỗi ảnh. Vượt thì 413. |
| Giải mã ảnh | Bắt buộc decode thật, mỗi cạnh ≤ 10.000 pixel và tổng ≤ 25 triệu pixel. G3 dùng thêm guard G6; thiếu decoder trả 503. |
| Revision upload | G3 capture revision trước đọc/giải mã trong handler và kiểm lại dưới write transaction. UI gửi `expected_revision` rõ ràng; API vẫn cho client cũ bỏ trường này, nhưng không thể bảo vệ stale tab trước lúc handler bắt đầu nếu không gửi revision. Ảnh mismatch trả 409, không lưu metadata/file. |
| Lưu trữ | Ngoài `static/`, thư mục `F6U_V3_UPLOAD_DIR` (mặc định `data/uploads_v3`). Tên file là UUID do server sinh. Lưu `sha256`, `byte_size`, `revision`. |
| Truy xuất | `GET /api/v3/donations/{form_id}/lines/{line_id}/images/{image_id}`. Chỉ chủ phiếu hoặc Admin. Người khác nhận 404. Không có URL công khai. |
| Consent | Bắt buộc trường `consent=true` khi upload. UI nêu rõ ảnh dùng cho AI (Groq) đánh giá và Admin xét duyệt; không chụp mặt/giấy tờ. Thiếu hoặc từ chối consent thì 422. |
| Thời hạn lưu | Phiếu `REJECTED` hoặc `CANCELLED` được xóa ảnh sau 30 ngày bằng `python -m app.v3.maintenance purge-images` (chạy thủ công hoặc theo lịch). Ảnh xóa khỏi DB trước, file xóa sau khi commit, có audit `IMAGE_PURGED`. Phiếu đã duyệt giữ ảnh. |
| Provider AI | Mặc định `get_donation_ai` trả `V3AIService` (Groq, server-side, gọi ngoài transaction ghi). Không có `GROQ_API_KEY` hoặc `AI_VISION_MODEL` thì trả `UNAVAILABLE`. Test không gọi Groq thật. |
| Timeout và lỗi | Timeout mặc định hiện hành 15 giây mỗi lần gọi (G2 `DEFAULT_TIMEOUT_SECONDS`), retry theo provider; không phải ADR mới. Lỗi hoặc không có kết quả hợp lệ thì ghi `UNAVAILABLE` hoặc `NEEDS_REVIEW` theo assessment thực tế; luôn Admin duyệt cuối. |
| Quy tắc AI | AI không bao giờ tự duyệt. Mọi phiếu của Donor sau submit đều chuyển `PENDING_REVIEW` để Admin duyệt. Kết quả AI chỉ là thông tin tham khảo. |

## ADR08 — Duyệt một phần, sửa và rút kho

| Hạng mục | Quyết định tạm |
|---|---|
| Duyệt một phần | Admin (G6) duyệt từng dòng với `approved_quantity` từ 0 đến `quantity`. Tổng `lots` của dòng phải đúng bằng số đã duyệt (G3 kiểm tra). Phần chênh lệch không nhập kho. |
| Sau khi duyệt | Phiếu chuyển `APPROVED` và bị khóa. Muốn tặng thêm phần còn lại thì tạo phiếu mới. Không cho sửa phiếu đã duyệt. |
| Revision | Mỗi lần sửa nháp (`DRAFT` hoặc `NEEDS_REVIEW`) tăng `revision`. Kết quả AI và duyệt của revision cũ không còn hiệu lực. Ảnh có revision cũ không được dùng khi submit. |
| Sửa dòng có ảnh | Cho sửa dòng hiện hữu theo line_order và giữ ID; tăng revision, phải tải ảnh mới. Không cho xóa dòng có ảnh (409); giữ dòng hoặc hủy phiếu hợp lệ và lập phiếu mới. |
| Hủy | Donor hủy được phiếu `DRAFT` hoặc `NEEDS_REVIEW`. Phiếu `PENDING_AI`, `PENDING_REVIEW`, `APPROVED` không hủy được qua API này (ADR08, chưa chốt). |
| Rút kho | Admin rút bằng `POST /api/v3/inventory/{lot_id}/withdraw` với `quantity` và `reason`. Trigger `lot_withdrawal_guard` chặn rút vượt tồn tự do (`approved − withdrawn − reserved − delivered`). Lot phải đang `AVAILABLE`. |
| Khóa lot | `POST /api/v3/inventory/{lot_id}/block` đổi trạng thái sang `BLOCKED`, có lý do. Chưa có thao tác mở khóa. |
| Lịch sử | Không xóa dữ liệu. Tạo/sửa/hủy phiếu, upload/submit và các thao tác nhạy cảm khác ghi `audit_events` (actor, entity, event, detail); audit nằm cùng transaction với mutation. |

## Chưa xử lý (cần làm trước khi nộp)

1. Backend đã nối V3AIService của G2; còn nghiệm thu Groq text/vision trực tuyến với model/key local, consent và dữ liệu tổng hợp. Mock/offline không thay thế nghiệm thu.
2. Thao tác mở khóa lot và hủy phiếu đã duyệt (thuộc G6 hoặc cần ADR riêng).
3. Rút kho có cam kết đã có test hồi quy; chỉ rút tồn tự do, không tự sửa commitment/token. G6 tiếp tục chịu trách nhiệm giao nhận/hủy và đối soát.
4. Giao diện G3-06 (`static/v3/donor.html`, `static/v3/inventory.html`) là bản tạm để kiểm thử; layout cuối theo G1.

## Đã xử lý trong đợt hoàn thiện

- Phiếu kẹt `PENDING_AI`: sau `STALE_AI_SECONDS` (300 giây, trong `donation_service.py`) lần submit mới được phép chạy lại. Nếu lỗi bất ngờ sau khi đánh dấu `PENDING_AI`, phiếu được trả về `NEEDS_REVIEW` (audit `SUBMIT_RELEASED`). Mỗi lần submit có token `updated_at`; kết quả của lần cũ bị từ chối (409).
- Dọn ảnh 30 ngày: `app/v3/maintenance.py`.
- UI G3 có lựa chọn canonical rõ ràng (placeholder), bỏ phản hồi lookup/fields cũ, không lưu khi fields chưa sẵn sàng; có nút thử lại `PENDING_AI`, giữ ngưỡng 300 giây ở backend. Không tự gửi AI khi người dùng chỉ mở danh sách.
- Các giới hạn và quyết định trên vẫn là tạm chốt theo tài liệu trước; không kích hoạt quota/lịch/ADR khác. Shell/auth chung do G1 tích hợp; cần review shared catalog/decoder với G2/G6.
- Hai trang G3 độc lập gọi API logout để thu hồi session, xử lý lỗi mạng; ảnh preview riêng tư được thu hồi object URL khi đóng/chuyển detail. Đây không thay thế shared client/session policy của G1.
