# G1 — Huỳnh Minh Thư | Frontend & UX

Phạm vi: FB02/FB05, UI 1–8, phối hợp G2/G3/G4/G6. Không viết lại auth, đổi framework hoặc đổi contract. Tất cả công việc trong tài liệu là đề xuất phân công chờ leader chốt.

| Hạng mục | File/điểm tích hợp Phase 1 | Kết quả cần có |
|---|---|---|
| Design system | `static/v3/shared/components.css`, `tokens.css`, `layout.js`, `role-shells.js` | typography/spacing/color/button/form/status nhất quán; responsive; focus visible, tab/keyboard, contrast dễ đọc |
| Việt hóa | `catalog-ai-widgets.js`, `donor-views.js`, `recipient-views.js`, `admin-views.js` | dùng `labels_vi.json`/GET presentation qua helper chung; mã nội bộ không đổi; localize labels, states, attributes, error paths, file input; fallback text trung tính nếu thiếu label |
| Modal & Close | `shared/dom.js`, `donor.js`, các view/controller hiện có | tái hiện lỗi từ phản ánh, xác định page/action, kiểm tra handler/overlay/state; đóng được sau lỗi, không kẹt busy; unsaved confirmation; Esc & focus return; không bỏ lock request đang xử lý |
| Dynamic forms | existing catalog fields + presentation conditional rules | chỉ hiện đúng fields theo role/subtype/age; clear stale values có xác nhận; kiểm tra client hỗ trợ backend, không thay backend |
| Trải nghiệm | donor/recipient/admin | multi-line form, AI/manual chuyển qua lại giữ draft, ảnh preview, review before submit, loading/empty/success/error, không double submit |
| Màn hình mới | count/search/owner intake/notices/reasons/reports/AI allowance | gọi API theo contract; không tự tính số nghiệp vụ khác backend; quota UI phân biệt điểm yêu cầu và lượt AI; hide nếu policy chưa chốt |

Đọc `CATALOG_AI_CONTRACT.md` và OpenAPI. Dùng label cụ thể “Vật phẩm số 1 chưa chọn phân loại” thay `lines.0.subtype`. `GOOD` là tình trạng, không phải trạng thái duyệt. `RECEIVED` là xác nhận đã nhận, không tự claim giao hàng. UI proposal != commitment != received. Dữ liệu count chưa có hiển thị “Chưa kiểm đếm/Không có bản ghi lịch sử”, không hiển thị 0 mặc định. Admin count hiển thị declared/counted/approved, trường UTC chuyển VN theo locale. Không hiển thị thông tin riêng đối tác.

Acceptance: smoke role shells cả 3, screen nhỏ/lớn, keyboard/Close trong detail/confirm/busy/error, form đổi age/subtype không gửi trường stale, error tiếng Việt, 34 types render không lộ code kỹ thuật, file chooser tiếng Việt (custom label accessible), nhiều dòng, AI hết lượt vẫn nhập thủ công, notification pagination/read, owner auth/error paths, báo cáo nhất quán backend. Browser evidence ảnh/video/log; JS behavior tests bổ sung cho modal, dynamic form, error translation, stale requests; không tuyên bố pass nếu chỉ static grep. G1 phụ trách shared UI; G3/4/6 chịu trách nhiệm nội dung nghiệp vụ màn hình mình, review chéo để giảm tải.
