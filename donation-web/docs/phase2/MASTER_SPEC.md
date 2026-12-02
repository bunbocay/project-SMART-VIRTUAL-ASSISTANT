# Master specification Phase 2 — RC0, proposed shared contract

## 1. Nguồn chuẩn và thứ tự ưu tiên
- Bản source do thành viên gửi `project-SMART-VIRTUAL-ASSISTANT-integration-v3(2).zip` (30/11, integration/v3). Manifest xác nhận chính xác từng file; không suy ra HEAD thực tế của GitHub từ ZIP. API cũ lấy trực tiếp từ main.app.openapi().
- Final Engineering Report EN 01/12, nhất là Ch1 formal spec, Ch3 P1–P5, §6.1.1 trang 42, §6.2.1–6.3.1 trang 43–44, §7.3.3 trang 52–54, §8 trang 55. Report nói giữ canonical types, A/B/C, core invariants; thành phần Phase 2 đã test độc lập gồm alias overlay, intake, notices, reasons, export. Không claim tích hợp.
- Master Context 02/12 mục 4, 5, 9; FB01–FB07 là bản ghi của nhóm, không phải nguyên văn thầy. Quyết định Q01–Q16 vs đề xuất Q17–Q23 phải phân biệt.
- Phản ánh mới khi dùng thử: nút Đóng không chạy, giao diện thô/lẫn tiếng Anh; cục gôm/cục tẩy/cuốn tập/mì ăn liền/bút mực; bì, áo gió, bút mực nước, size/capacity, adult/child, chất liệu áo. Lỗi Close chưa được tái hiện browser; không khẳng định nguyên nhân.
- Trao đổi về Groq: hạn mức nghiệp vụ khác token mô hình; thêm AI usage/rate-limit là đề xuất mới, không phải chức năng đã chứng minh trong report. Không tự đặt quota có hiệu lực.

## 2. Không được thay đổi
Individual-only DONOR/RECIPIENT/ADMIN, tài khoản riêng; không B2B, tiền, vận tải, combo cố định, scoring nhu cầu xã hội, auto fraud. Mỗi phiếu nhiều dòng, quantity dương; vật phẩm riêng lẻ theo lô và dòng. Mã nội bộ tiếng Anh, UI tiếng Việt. Donor AI hỗ trợ + Admin duyệt; recipient auto-approve chỉ clean latest AI PASS + hard checks, nếu không Admin review; không bypass quota/safety. Token nghiệp vụ giữ HOLD/CONSUME/RELEASE, locked cost, family cap, unresolved holds qua kỳ. Không trả token vì AI hết lượt hoặc vì thiếu hàng. Test profile 20/month, BAG/FOOTWEAR/BLANKET/JACKET cap 1, 7-day expiry, B 18:00 VN chỉ là profile; production policy không tự set. Run theo snapshot hiện tại; A/B/C giữ nguyên objectives, tie-break, C solver fallback, verifier, recheck. Proposal không reserve; approve mới commitment; donor READY; recipient RECEIVED; cancel theo reason gốc. Không claim vận chuyển/kiểm chứng vật lý tự động.

## 3. Bản đồ feedback → kết quả → owner
| Feedback | Phase 2 delivery | Chủ trì / phối hợp |
|---|---|---|
| FB01 hàng khai chưa đến kho, tiếp nhận chậm | search phiếu; count trước approval; declared/count/approved riêng; trace/replay | G3 + G6/G1/G5 |
| FB02 tìm donor cũ, chi tiết loại, ảnh, UI | catalog search, nhóm hiển thị, typed fields, ảnh preview/label, quick search | G2 + G3/G1 |
| FB03 B2B/individual và quota | giữ role/caps/tokens; UI giải thích; tests abuse/cross-period | G4 + G1/G6 |
| FB04 khác tên, similarity | alias overlay, controlled exact, no-accent suggestion, ambiguity, offline/AI consistency; không sửa canonical matching | G2 + G5 |
| FB05 form/results rối | redesign, tiếng Việt, modal, dynamic form, review/approval rõ | G1 + G3/G4/G6 |
| FB06 theo dõi/feedback | notice from committed events, đúng owner, no duplicate, receipt/cancel status | G6 + G1/G3/G4 |
| FB07 nhiều đồ ít match | reason evidence, reconciled report/cohort, CSV/JSON, threshold alert sau sign-off | G6 + G5/G1 |
| Yêu cầu mới tài nguyên AI | optional shared budget ledger, offline-first draft, fallback review | G2 + G1/G6/G3/G4 |

## 4. Phạm vi đầu việc (đối chiếu 82 mục đã thảo luận)
- G1 (1–8): redesign, labels, readable attributes/errors, close/cancel/save/send, adaptive form, responsive, loading/empty/success/error. Không đổi role/auth.
- G2 (9–19): alias 3 miền (ứng viên kiểm duyệt), canonical, không dấu, ngữ cảnh, tên mơ hồ, phân cấp hiển thị, single recognition, mở rộng type/subtype có điều kiện, multi-line AI, clarify, fallback. G2–G5 (20–31): size/capacity, laptop, adult/child, coat material, notebooks, pens, food, other 34 items, different supply/demand, shared validation, direct API negative tests.
- G3 (32–40): donor form/image, search, count, approval gate, discrepancy, history, replay, inventory labels.
- G4 (41–48): recipient form, quota UI/family cap, queue/result, receipt, cancel, period regression.
- G5 (49–58): catalog sync, compatibility operators, eligible supply, A/B/C regression, alpha, verifier, scheduler, benchmark.
- G6 (59–76): review UI integration, owner notices count/review/allocation/ready/receipt/cancel, dedup & auth, reason lack/surplus/evidence, dashboard/filter/ratios/alerts, CSV/JSON.
- Chung (77–82): contract, migration, regression, live AI, browser, integration. AI usage extension gồm per-user draft allowance và per-model provider limits, telemetry, fallback, admin aggregate (không tính vào điểm vật phẩm).

## 5. Cổng quyết định (leader + owners phải review trước khi freeze RC1)
| ID | Vấn đề | RC0 mặc định / đề xuất để xem xét | Owner |
|---|---|---|---|
| D2-01 | 34 canonical types | giữ nguyên; bút mực nước, bút máy, áo gió không tự map; subtype/type mới phải có catalog rules, unit, token cost/cap, migration, tests, report delta | G2/G5/G4 |
| D2-02 | Alias | candidate overlay chưa active; xác nhận bì/cặp/bút mực; không dấu chỉ gợi ý, không auto confirm | G2 |
| D2-03 | size/capacity | không có ngưỡng chính thức; dùng dung tích tối thiểu khi recipient yêu cầu; ranges supply vs demand phải phân biệt: demand size exact và min capacity có giao feasible range, không ép min nằm trong size nếu còn giao | G2/G5 |
| D2-04 | adult/child & pencil | đề xuất loại trừ field không áp dụng khi age/subtype đã xác định; không bắt recipient khai đủ; không tự xóa lịch sử | G2/G3/G4/G5 |
| D2-05 | lô Phase 1 | PREPARED đánh dấu lịch sử, không giả count; chọn grandfather có provenance hoặc reverify trước eligible (giữ commitments/receipt cũ), không đổi quantities/tokens | G3/G5/G6 |
| D2-06 | sửa count | RC0 một count bất biến / form+line+revision; correction/split/overdelivery cần quy trình được duyệt, không in-place edit; đề xuất dùng revision mới nếu chưa final, sau final không sửa lot history | G3/G6 |
| D2-07 | alert cohort | report Table 3.9 vs Table 7.15 khác units/lots; draft 30d, age ≥7d, sample_min10, rate<.25, disabled until sample unit signed; review only | G6 |
| D2-08 | committed denominator | đề xuất net committed = reserved+received (loại canceled), report fixture không có cancel; phải chốt cách giải thích gross/net và cohort | G6/G5 |
| D2-09 | AI budget | không tự cấp Groq tokens; đề xuất 5 draft calls/user/local day nhưng chưa áp dụng; đo actual usage, model limits, retry, global/per-model reserve + assessment priority; null = not configured | G2/G6 |
| D2-10 | identity/notice | owner-only, counterpart anonymous; không triển khai disclosure nếu chưa có consent scope/revoke policy. Extra review/allocation notices ngoài fixture 23 chỉ bật khi được chốt | G6/G1 |
| D2-11 | migration & activation | exact schema copy, no runtime imports; freeze contract, migration/fresh bootstrap & guards coordinated by integrator; PREPARED never web start | Leader + G3/G6/G5 |
| D2-12 | material/attributes & normalization | giữ text semantics hiện tại; controlled material vocabulary only if approved; new constraints versioned, old approved values not silently rewritten | G2/G5 |

Không đánh dấu APPROVED trong `policy.example.json` trước quyết định nhóm. File example không phải config runtime. Khi sign-off ghi decision, ngày, owner, tác động API/schema/catalog và test tương ứng. Đổi contract sau freeze cần PR riêng và review downstream; không đổi field tuỳ ý.
