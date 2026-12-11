# F6U — Phase 2 Foundation RC0 (02/12/2026)

**Đây là bộ định nghĩa chung để review và thống nhất trước khi chia code, KHÔNG phải Phase 2 website đã triển khai.** Mọi file gốc của ZIP Phase 1 được giữ nguyên byte. Không đổi `main.py`, `database.py`, `schema.sql`, `contracts.py`, `catalog.py`, service, router, static, tests hoặc policy Phase 1. Tất cả phần mới đặt tại `app/v3/phase2/`, `docs/phase2/`, `tests_phase2/` và scripts `phase2_*`. Các lớp DTO mới import Model V3 nhưng không sửa DTO cũ; OpenAPI Phase 2 chỉ là hợp đồng, không có endpoint đang chạy.

## Thứ tự đọc
1. `MASTER_SPEC.md` — scope, feedback/report, các bất biến, quyết định chưa chốt.
2. `DATA_CONTRACT.md` — schema, migration, dữ liệu và trạng thái.
3. `API_CONTRACT.md` + `OPENAPI_PHASE2.json` — API mới; `OPENAPI_PHASE1_BASELINE.json` — API cũ xuất trực tiếp từ `main.app`.
4. `CATALOG_AI_CONTRACT.md` — alias, quy tắc, AI và hai loại hạn mức.
5. `G1_THU.md` … `G6_LUAN.md` — trách nhiệm, điểm tích hợp, acceptance.
6. `ACCEPTANCE.md` + `BASELINE_MANIFEST.json` + `VERIFICATION.md` — bằng chứng và kế hoạch nghiệm thu.
7. `GIT_PUSH.md` — áp dụng đúng baseline và PR, không push nguyên thư mục giải nén hoặc secrets.

## Chạy ngay (Phase 1 giữ nguyên)
Tại `donation-web`, dùng môi trường Python 3.12 đã quen thuộc, cài `requirements.txt`. `python -m pytest tests_phase2 -q` kiểm tra định nghĩa mới. `python -m pytest tests tests_v3 -q` kiểm tra regression Phase 1. Groq không cần bật để test offline. Để demo Phase 1, chạy script cũ `bash scripts/start_phase1_test.sh` theo tài liệu V3.

## Schema Phase 2 là chuẩn bị OFFLINE, không kích hoạt tự động
`python scripts/phase2_prepare_db.py --source /absolute/path/phase1-copy.db --target /absolute/path/phase2-prepared.db`
- Dừng web + scheduler trước, sao lưu cả DB và thư mục ảnh. Dùng DB thử nghiệm riêng, không dùng data thật để test.
- Script tạo **file mới**, kiểm tra schema đúng V3, backup SQLite, transaction DDL, kiểm tra integrity/FK và đánh dấu `user_version=4`, `p2_meta.state=PREPARED`. Không sửa file nguồn; không sinh bản ghi kiểm đếm giả cho lô cũ. Không tự chọn legacy policy.
- Code Phase 1 cố ý **không mở được DB version 4**. Không đổi PRAGMA về 3 để lách. Không trỏ app/scheduler đang chạy vào bản DB đã chuẩn bị.
- Trong giai đoạn phát triển, dùng bản Phase 1 cho service cũ; test module mới trên bản staging version 4 độc lập. Sau khi nhóm sign-off, một người tích hợp do leader chỉ định sẽ cập nhật initializer, migration/fresh bootstrap, routing, các guard ở service và snapshot, startup/scheduler, API version metadata; migration chính thức phải có acceptance riêng. Không để từng thành viên tự chỉnh schema.

## Kết quả có thể cam kết
Bộ này chuẩn hóa các trường, API, dữ liệu nền tảng và đầu việc. Không thể bảo đảm chỉ phát bộ ZIP là mọi thành viên đạt 100% chức năng. Cần thực hiện policy sign-off, code service/UI, review chéo, test trên website thực tế và nghiệm thu các luồng có thật. Các số liệu 793/793 Phase 1 và 42/42 Phase 2 component trong report là bằng chứng lịch sử; xem `VERIFICATION.md` cho kết quả lần này.
