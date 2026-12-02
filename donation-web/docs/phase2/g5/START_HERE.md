# G5 Phase 2 — RC0 implementation candidate (02/12/2026)

**Update 03/12/2026:** `PRODUCER_HARDENING_2026-12-03.md` supersedes the earlier candidate-only implementation status below. G5 producer/scheduler now accept an explicit trusted loader and were tested on disposable ACTIVE V4; normal app/router activation remains blocked. The old results are historical, not the current diff.

Chủ trì: Nguyễn Công Danh. Dựa trên đúng `F6U_Phase2_Foundation_FULL_RC0.zip`, không suy ra remote HEAD từ ZIP. Đây là code phần lõi bổ sung G5 có thể chạy kiểm thử, chưa phải RC1 sign-off hoặc website đã kích hoạt Phase 2. Đọc `../MASTER_SPEC.md`, `../G5_DANH.md`, `../DATA_CONTRACT.md`, `../ACCEPTANCE.md` trước khi merge. Final Engineering Report EN (01/12) mục 6.1.1, 6.2.1, 6.3.1, 7.3.3, 8.1: giữ canonical types, A/B/C, invariants; Phase 2 mở rộng intake, alias overlay, notices, reason classification và export. Không đổi objective, không tạo allocator thứ hai.

## Thay đổi thực tế
- `app/v3/phase2/g5.py`: module code sử dụng lại `snapshot_from_connection`, `MatchingContext`, `solve`, `AllocationVerifier`, `build_candidate_graph`, independent graph. Kiểm tra quy tắc thuộc tính có điều kiện, nguồn cung đủ kiểm đếm, hai phương án xử lý lô cũ, capture immutable, recheck trạng thái/policy, stamp, strict verifier, dữ liệu cạnh và cạnh tranh cho G6, scheduled configuration. Không ghi DB, không tự kích hoạt, không đăng ký router, không đổi schema. `verify_persisted_candidate` là guard phải được gọi trên cùng write transaction trước khi duyệt, không phải service duyệt.
- `app/v3/phase2/g5_benchmark.py`: thực nghiệm độc lập trên snapshot report và dữ liệu tổng hợp, đo solver và thời gian verifier/graph riêng, kiểm tra kết quả qua strict verifier, không ghi DB.
- `tests_phase2/test_g5_phase2.py`: bộ test mới, bao gồm DB version4 được tạo bằng migration RC0 và kiểm thử candidate ACTIVE chỉ trong fixture cô lập.
- `docs/phase2/g5/`: tài liệu này, chi tiết integration, bằng chứng test, benchmark và Git.

## Bản đồ phạm vi G5 49–58
| ID | Phạm vi | Kết quả / việc còn lại |
|---|---|---|
| 49 | Đồng bộ catalog | G5 kiểm tra seed 34 mã + DB context. Test fingerprint, overlay không làm đổi graph. G2 phải đưa alias overlay vào lookup/parser; mở mã mới đợi D2-01. |
| 50 | Compatibility | Giữ các toán tử gốc; `attribute_violations` bổ sung quan hệ đã đề xuất, mode-aware. G2/G3/G4 phải sử dụng signed policy/validation admission. |
| 51 | Eligible supply | `capture` dùng số dư V3, kiểm đếm, revision, snapshot dòng, lượng, thời gian, legacy policy, safety/expiry; không chạm commitments. Cần G3/G6 ghi count chuẩn và integrator nối capture vào producer/approval. |
| 52 | A | Engine gốc, replay độc lập; S01 9 units. |
| 53 | B | Engine gốc, replay độc lập; S01 10 units, vở 2–2. |
| 54 | C | Engine gốc giữ recovery/tolerances/objective. Strict trace và oracle nhỏ; S01 alpha .5 10 units. |
| 55 | Alpha | 15 cấu hình đối chiếu oracle gốc trên migrated fixture; benchmark thêm 3 lần/cấu hình. |
| 56 | Independent verifier | Tái sử dụng strict verifier; graph đối chiếu độc lập; stamp/recheck candidate. G6 phải gọi guard trước commit trong transaction; old pending runs cần cutover. |
| 57 | Scheduler | Giữ scheduler/lease/receipt gốc; test slot B 18:00 VN và không chạy ngoài phút. V4 orchestration và thử lịch thực tế còn chờ integration. |
| 58 | Benchmark + feedback evidence | 60 lượt benchmark; graph/allocations per line/lot; G6 phân loại nguyên nhân dựa evidence và quyền sở hữu, không tự coi proposal là receipt. |

## Chạy và nghiệm thu cục bộ
Từ `donation-web` dùng Python 3.12 trong venv, cài requirements. Dùng DB/upload tạm, không chạy trên DB thật. Test fixture không dùng Groq, không tốn token. Chạy:
```
python -m pytest tests_phase2/test_g5_phase2.py -q
python -m pytest tests_phase2 -q
python -m pytest tests tests_v3 tests_phase2 -q
python -m app.v3.phase2.g5_benchmark --output /tmp/g5-benchmark.json --repeats 3 --budget 10
```
Kết quả lịch sử của run mới xem logs đính kèm. Không cộng đúp 24 foundation checks trong các run khác nhau. Benchmark trên laptop khác có thể khác runtime. Không xem số test xanh là nghiệm thu toàn bộ website.

## Giới hạn và quyết định chưa chốt
D2-01/02/03/04/05/11/12 ảnh hưởng G5. Không tự thêm loại mới; ranges 1–19/20–35/36–100 chỉ là test minh họa, **không phải policy thực tế**. `G5Policy` là model nội bộ candidate, yêu cầu explicit flags, không phải contract public hoặc config runtime mới. Hai lựa chọn legacy được test, không tự chọn. REVERIFY ở RC0 loại toàn bộ free stock legacy khỏi snapshot cho đến khi có cơ chế reverify được ký duyệt, không fake count hoặc giải phóng hold. Invalid demand fail closed, giữ nguyên token/record, cần G4/G6 xử lý theo workflow; không tự loại dòng khỏi denominator hoặc xóa nhu cầu. Raw snapshot malformed có thể từ chối cả batch, không biến lỗi thành cạnh hợp lệ. Không có AI scoring, không gọi Groq. `graph_evidence` là dữ liệu nội bộ của Admin/G6; không trả cross-owner ID trực tiếp. `verify_persisted_candidate` không ghi gì; chỉ hợp lệ nếu G6 gọi trong cùng BEGIN IMMEDIATE trước mọi commit, sau check quyền. Không bật app V4 bằng cách đổi PRAGMA hoặc monkeypatch initializer. Xem `INTEGRATION_HANDOFF.md` để nối sau sign-off.
