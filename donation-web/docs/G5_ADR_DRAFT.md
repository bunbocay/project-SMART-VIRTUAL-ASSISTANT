# F6U — Đặc tả triển khai G5 / G6 (ADR03–06)

**Revision:** G5-spec-1.0-rc1 · 25/11/2026 · **Trạng thái: đề xuất chốt kỹ thuật, chưa có xác nhận của các owner liên quan.**

Baseline: `integration/v3` / `feature/v3-g5-allocation`, commit `0c62157` theo log người dùng. Đặc tả này bổ sung Handbook và Unified Supplement S1.0; không tự thay đổi các quyết định nghiệp vụ đã chốt. Các ví dụ là tiêu chí kiểm thử, không phải kết quả chạy engine hoàn chỉnh. Không thay đổi code, DB, API trong tài liệu này.

## 1. Phạm vi và quyết định cần xác nhận

- G5: matching, A/B/C, snapshot, proposal, metrics, API, lịch chạy, benchmark, giao diện nghiệp vụ phân bổ. G6: verifier độc lập, xét duyệt, giữ chỗ, giao nhận, hủy; G1 tích hợp UI; G2 sở hữu catalog; G3/G4 sở hữu nguồn cung/nhu cầu và token.
- Đã chốt về nghiệp vụ: Donor là cá nhân, nguồn cung chỉ từ phiếu Admin duyệt; Recipient cá nhân đủ hard validation/quota và AI PASS tự vào queue, ngoại lệ do Admin xét; kho ảo đã duyệt, nhu cầu còn thiếu; phân bổ từng món rời, không combo; chạy theo khung giờ hoặc Admin trigger; đủ A/B/C ở GĐ1. Proposal không giữ chỗ; duyệt mới giữ chỗ; không quên cam kết qua các đợt.
- ADR03 (G5/G6): A FIFO greedy, B constraint-aware fair greedy; FIFO cứng trong A, phá hòa trong B/C. A không phải thuật toán tối đa số phiếu đủ toàn cục. Đây là lựa chọn hòa giải hai hướng mô tả lịch sử (A full-first vs FCFS); không gọi hai hướng đó là đồng nhất.
- ADR04 (G5/G6): C MILP với E/F/G được định nghĩa dưới đây, SciPy 1.17.0 + HiGHS. α cần có với C; A/B không có α. Default gợi ý trên UI 0.5, không tự bật lịch. E/F ở tài liệu lịch sử có nghĩa khác; tên trong bản này chỉ dùng sau khi ADR được thông qua.
- ADR05 (G5/G6, G1 review): lịch đề xuất 18:00 Asia/Ho_Chi_Minh; chưa chọn scheduled_algorithm chính thức. Admin trigger dùng cùng service; quy tắc batch/lock bên dưới cần shared PR. Không kích hoạt khi policy liên quan DRAFT.
- ADR06 (G2/G5, G3/G4/G6 review): bảng toán tử, ngưỡng gợi ý tên, safety policy bên dưới. Không tự mở rộng catalog/cross-type substitution hoặc chọn chính sách token.
- Các owner xác nhận bằng văn bản/ADR trước khi merge nghiệp vụ liên quan. Code pure engine/test synthetic có thể chuẩn bị ngay theo candidate spec. Nếu thay đổi ADR, update expected examples, verifier, docs, tests cùng nhau.

## 2. Input/output và invariant chung

Dùng `app/v3/contracts.py`: `Snapshot(as_of, items, requests)`, `Supply(lot_id,item_type_id,subtype,attributes,condition,expiry_date,quantity)`, `Demand(request_id,request_line_id,line_order,approved_at,item_type_id,subtype,requirements,min_condition,quantity)`, `RunIn(algorithm,alpha)`, `Proposal(algorithm,lines,metrics)`. `AllocationLine(lot_id,request_line_id,quantity)`; output chỉ quantity nguyên dương, mỗi pair duy nhất, sort (lot_id,request_line_id). Không tự thêm trường vào model strict.

s_l = available quantity; d_q = remaining quantity (không phải tổng đăng ký ban đầu). x_lq là số nguyên >=0 chỉ trên cạnh tương thích. Sum_q x_lq <= s_l, sum_l x_lq <= d_q. Mỗi lot và line có ID duy nhất; quantity nguyên dương; canonical type, subtype, attrs đúng catalog; timestamp ISO có timezone, parse UTC, không sort string thô. approved_at <= as_of; cùng request_id phải cùng approved_at và line_order không trùng. Input lỗi báo validation/reconciliation, không âm thầm chữa. Không mutate snapshot. Không có cạnh thì output rỗng hợp lệ; không có demand thì metric tỷ lệ =0 (quy ước) kèm lý do no_demand trong metadata. Không NaN/infinity. Các dòng không có cạnh vẫn nằm trong mẫu số. Không tin metrics do client cung cấp.

Snapshot lấy cùng read transaction, kèm catalog/policy snapshot từ DB hoặc context immutable được review. Các view hiện tại `v_inventory_quantities`, `v_request_quantities` là nền tảng; view chưa thay thế hard gate (sealed, pair, attrs, inactive demand, ngày theo as_of, v.v.). Negative balances fail closed. `read_snapshot()` hiện chỉ trả model Snapshot, chưa chứa version/context. Không dùng legacy `app/db/schema.sql` hoặc inventory.db cho V3.

## 3. ADR06 — Matching

### 3.1 Hard gate (trước mọi thuật toán)

- Canonical item_type_id exact, active, cùng đơn vị từ catalog; category không phải điều kiện thay thế. Subtype demand null = bất kỳ subtype hợp lệ cùng type; nếu non-null phải exact. GOOD đáp ứng GOOD/USABLE; USABLE chỉ USABLE; UNUSABLE không cấp. Supply null/missing không thỏa requirement đã nêu, demand null requirement không hợp lệ. Demand bỏ key = không yêu cầu.
- Kiểm tra tất cả requirement đã khai báo, không bỏ qua để tăng điểm tối ưu. Field `capacity_l`, `pages`, `blank_pages`, `max_laptop_inches` dùng supply >= demand (parse 13,14,15.6,17 đúng số). `water_resistance`: NONE < RESISTANT < WATERPROOF, hiểu là mức tối thiểu. Các field numeric/enum còn lại mặc định equality, kể cả `length_cm` (chỉ đổi nếu G2 phê duyệt rule theo item). Text `title`, `subject`, `edition`, `material`, `product`, `allergens`, các text khác: NFC, casefold, trim/gộp whitespace rồi equality; không bỏ dấu hoặc semantic substitution. Không coi nhãn allergen là chứng nhận không dị ứng; trường hợp không đủ căn cứ an toàn đưa review/không phân bổ.
- Safety candidate: food/beverage phải GOOD, sealed YES, expiry ISO hợp lệ; hygiene có required sealed phải YES; footwear/socks complete_pair YES. Known NO của các trường chức năng (`straps_intact`, `zipper_works`, `closure_works`, `strap_intact`, `works`) loại cạnh; unknown chỉ không thỏa requirement, các field catalog bắt buộc vẫn phải có. Quy tắc unknown/functional safety cần G2/G3/G6 xác nhận. Không cấp thực phẩm đã hết hạn; đề xuất min_expiry_days=7 (đủ 7 ngày, inclusive), theo ngày VN tại snapshot/duyệt/giao; chỉ bật sau ADR. Khi policy thiếu, không bật production run; test synthetic có thể dùng 0 hoặc 7 explicit, không gọi là policy thật. Nếu có expiry khai báo trên vật phẩm khác thì không cấp khi đã hết hạn. Không tự suy ra an toàn từ ảnh hay AI.
- Cạnh trả về reason codes có thể giải thích (TYPE_MISMATCH, INACTIVE_TYPE, SUBTYPE_MISMATCH, CONDITION_TOO_LOW, UNKNOWN_ATTRIBUTE, ATTRIBUTE_MISMATCH, UNSAFE, EXPIRED...). Tên code là đề xuất nội bộ G5, nếu expose API phải review. Validation dữ liệu hỏng khác với no edge hợp lệ. Candidate graph index theo canonical ID trước; không LLM/network trong engine.

### 3.2 Similarity (gợi ý tại intake, G2/G5)

Normalize NFC, casefold, trim/gộp khoảng trắng. Exact canonical name/alias unique = 1. Nếu không exact: J = Jaccard tập token; L = 1 - Levenshtein/max(len(q),len(alias),1); score(type)=max trên canonical name/aliases của 0.6L+0.4J. Input blank không gợi ý tự động. Top score >= .75 và gap >= .10 mới gợi ý top, vẫn cần xác nhận canonical ID. Không đủ ngưỡng/tie => clarification/list. G2 phải benchmark typo tiếng Việt, không dấu, từ mơ hồ; ngưỡng này là đề xuất. Similarity không tự tạo edge giữa hai canonical type và không sửa thứ tự A/B/C đã định. Không dùng nó như xác suất đúng.

## 4. Metric chung E/F/G (ADR04)

Với Q là toàn bộ demand lines còn thiếu, R là các request có line trong Q. y_q=sum_l x_lq; r_q=y_q/d_q. r_i=mean(r_q trên các line của request i). Một request đủ iff mọi line còn thiếu được cấp đủ. Không có recipient_id trong Snapshot nên fairness theo request và line, không claim fairness theo từng cá nhân; không đổi schema để thêm PII. Đánh giá chỉ ở snapshot đầu đợt.

E_line=mean(1[y_q=d_q]); E_request=mean(1[mọi line đủ]); E=(E_line+E_request)/2.

U(r) là hàm lõm tuyến tính từng đoạn qua (0,0),(.25,.4),(.5,.7),(.75,.9),(1,1). U=min(1.6r,1.2r+.1,.8r+.3,.4r+.6).

F=(mean_q U(r_q)+mean_i U(r_i))/2. G=mean_q r_q (phá hòa). E/F/G nằm [0,1]. Không cộng các đơn vị khác loại rồi gọi tỷ lệ nhu cầu chung.

Metrics dùng chung (đề xuất keys, review G6/G1): `E`, `F`, `G`, `full_line_rate`, `full_request_rate`, `coverage_any_line`, `coverage_any_request`, `mean_line_fill`, `mean_request_fill`, `unmatched_line_count` (line không có edge ban đầu). Giá trị float hữu hạn; count nguyên biểu diễn bằng float theo Proposal. Report thêm shortage/utilization theo type/unit ở benchmark, không tự nhét dict lồng trong metrics. `J` cho C = alpha*E+(1-alpha)*F, metadata solver/config tách khỏi metrics. G6 tính lại từ allocation lines, không tin utility variable/metrics client.

## 5. A — FIFO greedy

Sort demand (approved_at UTC, request_id, line_order, request_line_id). Sort lot_id ascending. Với từng dòng, lần lượt cấp min(supply_remaining,demand_remaining) từ lô tương thích. Dòng đang xét được cấp tối đa theo greedy rồi mới xét dòng sau. Không đợi đủ toàn phiếu. Aggregate pair, sort output. Không look-ahead khan hiếm, không FEFO tự ý. Complexity scan O(LQ); index giảm số cạnh cần xét. G6 tái dựng greedy độc lập, so kết quả pair/qty; không chỉ check feasibility. Ví dụ A rỗng khi có edge khả thi phải bị reject.

## 6. B — Constraint-aware fair greedy

Build graph chung, cập nhật residual capacity/remaining theo từng bước. Chỉ xét request/line còn feasible. Thứ tự lựa chọn:
1. request: r_i thấp nhất; tie số distinct lot còn feasible trên các line còn thiếu ít nhất; tie approved_at UTC, request_id tăng.
2. line trong request: r_q thấp nhất; tie số lot còn feasible ít nhất; tie line_order, request_line_id tăng.
3. lot cho line: số line khả thi khác mà lot còn phục vụ ít nhất; tie lot_id tăng.
4. Cấp 1 đơn vị chuẩn (PAIR=1 đôi, PACK=1 gói), cập nhật counters; lặp đến hết cạnh khả thi. Aggregate output.

So tỷ lệ bằng phân số exact/cross multiplication, không phụ thuộc input ordering. Không cần solver/alpha. Greedy công bằng + khan hiếm, không bảo đảm optimum. Naive complexity tăng theo U (units allocated) và graph; tối ưu adjacency/counters, chỉ batch nếu chứng minh cùng kết quả với từng unit. Đặt budget runtime, nếu không hoàn thành báo lỗi thật; không tự chuyển A. G6 độc lập replay trên fixture và kiểm policy trên run thực tế theo budget/trace được chốt. Maximal ≠ policy-correct.

## 7. C — MILP (SciPy/HiGHS)

Mô hình sparse, biến x nguyên chỉ trên cạnh hợp lệ, không tạo một biến cho mỗi món. y_q=sum_l x_lq. z_q binary iff y_q=d_q: y_q>=d_q*z_q; y_q<=d_q-1+z_q. Z_i binary iff mọi z_q=1: Z_i<=z_q mỗi q; Z_i>=sum(z_q)-|Q_i|+1. Ratio r_q/r_i tuyến tính từ y. Utility t_q/t_i liên tục [0,1], t <= mỗi trong 4 affine segments ở mục 4. Tối đa J=alpha*E+(1-alpha)*F. Khi alpha=1 không dùng t chưa tối ưu để báo F; tính lại từ x. Require finite alpha [0,1] với C; A/B alpha null (reject mismatch). Không dùng alpha làm % chia đồ.

Tie-break đề xuất giữ đúng S1.0: tối ưu J; cố định mục tiêu trong dung sai đã ghi rồi tối ưu G; sau đó lexicographic y theo FIFO; cuối cùng lexicographic pair quantity theo line FIFO rồi lot_id tăng. Không dùng trọng số khổng lồ. Có thể cần nhiều lượt solve; benchmark toàn pipeline, không chỉ lượt J. Đề xuất budget tổng 30 giây cho C (config test được, chưa phải SLA), mip_rel_gap=0, kiểm feasibility bằng số nguyên và recompute metric bằng công thức trên. Đề xuất tolerance J/G 1e-8 tuyệt đối, integrality 1e-6 trước khi round; sau round kiểm chính xác mọi ràng buộc, mọi stage phải optimal theo solver + dung sai. Nếu benchmark cho thấy tie-break quá đắt, G5/G6 thống nhất ADR khác trước khi đổi, không đổi ngầm. Giá trị objective recompute và bound/gap/status được lưu, không gán chứng nhận tối ưu toán học tuyệt đối ngoài dung sai số học. Timeout, infeasible do bug, solver unavailable, invalid solution hoặc tie-stage fail: không tạo proposal approvable; trả lỗi rõ, ghi log không chứa PII. Không dùng incumbent time-limit như OPTIMAL; không fallback A/B nhưng gắn nhãn C. Empty feasible graph hợp lệ xử lý không cần solver; có edge thì G tie/monotone utility tránh bỏ mọi unit. G6 independent feasibility + recompute objective + tiny enumerator, kiểm metadata server-owned; không claim proof độc lập optimum lớn chỉ từ status.

## 8. ADR05 — Snapshot, persistence, scheduler, approval

- G5 engine pure `propose(snapshot,config)->Proposal`; bổ sung explicit immutable matching context qua shared review nếu cần. G5 service đọc snapshot/context cùng transaction, compute ngoài write lock, sau đó persist `allocation_runs` (snapshot_json, config_json, metrics_json, triggered_by, created_by, PROPOSED) và `allocation_lines` trong một write transaction. Không viết commitments, không đổi token/kho/request. Snapshot stale vẫn là historical proposal, G6 phải chặn approve khi không còn hợp lệ. Không sửa lịch sử để vừa kho.
- Config metadata đề xuất: algorithm/alpha, policy/catalog/matching/objective version, batch_id, trigger_key, snapshot/config hash (canonical serialization), solver version/status/bound/gap/time, tie policy, tolerances, run reason. `Proposal.metrics` chỉ float; `RunOut` hiện chưa expose config. G5/G6 thống nhất typed context truyền verifier; `ports.Verifier.verify(snapshot,proposal)` hiện thiếu alpha/policy. Không tự sửa file dùng chung; shared PR với migration/backfill/rollback và test legacy DB nếu thêm schema. Không mặc định `CREATE TABLE IF NOT EXISTS` là migration; database.py hiện từ chối version khác 3.
- Manual và schedule chạy cùng orchestration. 18:00 VN là đề xuất, UTC lưu DB, scheduled_algorithm chưa chọn. Durable trigger key theo local date/slot, claim/lease hoặc transaction lock, idempotent retry, không dựa vào thread lock/process memory; restart không tự chạy bù ngoài policy. Một batch có thể chứa A/B/C so sánh cùng snapshot, chỉ một phương án được duyệt. Manual trigger không thể lách lock hoặc duyệt hai alternatives. `BENCHMARK` không bao giờ approvable. Schema hiện không có unique batch/trigger fields; cần ADR/shared migration hoặc cơ chế transaction đồng thuận, không tuyên bố DB hiện đã đảm bảo invariant này. Không kích hoạt scheduler trong nhiều uvicorn workers khi chưa có durable coordination. DRAFT => không tự chạy production. Cho phép pure tests bằng cấu hình synthetic.
- G6 kiểm lại live supply/demand/catalog/safety, revision/policy và batch state dưới write lock, verify rồi approve+commitments nguyên tử; rollback nếu lỗi. Không giảm quantity âm thầm. Nếu thay đổi snapshot sau compute, re-run hoặc đánh STALE theo chính sách; không approve nếu mất tính hợp lệ/đúng policy. G5 không thay thế token service G4. Cancel/received/restore thuộc G6 + G3/G4.

## 9. Expected fixtures để G5/G6 dùng chung

| ID | Input | Kết quả mong muốn |
|---|---|---|
| S1 | Vở 4, R1/R2 mỗi phiếu 4 vở, R1 trước | A 4/0 E=.5 F=.5 G=.5; B 2/2 E=0 F=.7 G=.5; C alpha=0,.2 => 2/2; alpha=.5,1 => 4/0. Ngưỡng giao 2/7; đúng ngưỡng chọn 4/0 theo G rồi FIFO; split 3/1 F=.65. |
| S2 | L1 GOOD=1, L2 USABLE=1; R1 min USABLE sớm, R2 min GOOD, mỗi 1 | A L1→R1, R2 thiếu; B/C L1→R2, L2→R1; L2→R2 invalid. |
| S3 | R1 2 vở + 1 balo, chỉ có 2 vở | Cả A/B/C cấp 2 vở; E=.25 F=.6 G=.5, phiếu chưa đủ; không combo. |
| S4 | WATERPROOF required nhưng supply unknown; food sealed NO hoặc hết hạn | Không edge; similarity không override. |
| S5 | Không demand, hoặc demand không có edge | Empty hợp lệ với lý do; A/B/C có edge thì empty sai policy (C J/G). |
| S6 | stock5/demand5, proposal3, approve3, receive1 + cancel1 để requeue | proposal chưa giảm; approve available/remaining=2; sau receive/cancel cả hai=3, reserved1, received1. G6 integration. |
| S7 | 1 lot 1000 vở, 2 line mỗi 500, đủ supply | A/B/C cấp đủ cả hai; E=F=G=1; 2 pair, không 1000 biến x. |
| S8 | 100 lô, 150 dòng, sparse hoặc dense graph | Không vượt cung/cầu; ghi runtime tổng, solver status thật; nếu hết budget báo lỗi đúng. Không giả định tối ưu dưới 30s. |
| S9 | Timestamp cùng instant khác offset, input đảo thứ tự, duplicate ID, alpha ngoài miền | canonical sorting, tie ổn định; reject duplicate/invalid alpha. |
| S10 | Cùng batch hai alternatives hợp lệ; benchmark; concurrent approvals | Chỉ một alternative approve; benchmark không approve; không giữ chỗ vượt kho. G6 integration. |

Ở S1 tại alpha=2/7, G tất cả phương án đạt max đều bằng .5; FIFO phá hòa. Trong tính floating phải dùng tolerance đã ghi. S2 cần lot_id L1<L2. S3 dùng cùng request; F kết hợp line utility và request utility (không phải mean fill). Ví dụ fixture synthetic, không đại diện quota token thật.

## 10. Nghiệm thu và trình tự code

1. Chốt review ADR03/04/05/06; ghi người duyệt/version. Bắt đầu pure modules/test theo candidate nếu policy chưa active. 2. Matching + metrics tests. 3. A. 4. B. 5. C + oracle enumeration trên bài nhỏ. 6. API/persistence. 7. scheduler/lock sau shared decision. 8. Benchmark và UI. 9. G6 independent verification, integration với G1–G4/G6. 10. Regression và docs/PR.

Benchmark: 10/100/500/1000/5000 units với nhiều profile lot/line/edge, không chỉ tăng qty một lô; sparse/dense, scarcity, multi-line, expiry, no edge, duplicate/timezone, alpha sweep 0/.25/.5/.75/1, solver timeout, input permutation, repeated batches. Ghi seed, CPU/OS/Python/SciPy, wall clock p50/p95, E/F/G, coverage/full/fill, shortage/utilization theo type/unit, feasible/optimal/timeout. So cùng snapshot/context. C không nhất thiết trội cả E và F cùng lúc. Không tuyên bố 100% trước test và E2E thực tế.

G5 file ownership: `app/v3/routers/allocation.py`, `snapshot.py` (review consumers), module mới `compatibility.py`, `allocation_engine.py`, `scheduler.py`, service/metrics/benchmark, `tests_v3/test_g5_*.py`, UI `static/v3/allocation/` theo G1. Shared files `contracts.py`, `ports.py`, `schema.sql`, `database.py`, `catalog.py`, main.py, requirements cần review liên quan; SciPy pin vào requirements qua PR khi code C, không chỉ cài local. Không đụng legacy regression logic nếu không có lý do. Không commit DB/venv/key. Chạy `python -m pip check` và `python -m pytest -q tests tests_v3`. Mốc 3 là đặc tả, chưa chạy engine mới. Mốc 4 sẽ đóng ZIP các file thêm/sửa, danh sách diff, test evidence, hướng dẫn dry-run copy trên nhánh G5.

## 11. Nguồn đã đối chiếu trong lượt này

- `F6U_Phase1_Implementation_Handbook.zip`: `10_TASKS/G5_CONG_VIEC.md`.
- `F6U_Phase1_Unified_Supplement.zip`: `03_G5_G6_ALLOCATION_SPEC.md`, `02_DE_XUAT_CHINH_SACH.md` mục B.
- `F6U_V3_Foundation.zip`: `app/v3/contracts.py`, `catalog.py`, `database.py`, `schema.sql`, `snapshot.py`, `ports.py`, `routers/allocation.py`.
- Log Mac do người dùng gửi: Python 3.12.16, SciPy 1.17.0, MILP smoke test solution [5.], pip check sạch, 232 tests passed (1 warning). Không phải bằng chứng kiểm thử G5 mới. Không truy cập trực tiếp private remote; baseline lấy từ ZIP và log.
