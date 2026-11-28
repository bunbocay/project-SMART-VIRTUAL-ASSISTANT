# Hệ thống Quyên góp Theo Sự kiện (Next.js)

Ứng dụng web quản lý chiến dịch quyên góp và phân phát hiện vật theo mô hình sự kiện tập trung, minh bạch từ khâu tiếp nhận, kiểm kê kho đến trao tay bằng mã QR.

---

## 1. Ngôn ngữ & Công nghệ sử dụng

- **Ngôn ngữ chính:** **TypeScript** (`.ts`, `.tsx`)
- **Frontend:** Next.js 15 (App Router), React 19, Tailwind CSS 4, Lucide Icons (`lucide-react`)
- **Backend / API:** Next.js Route Handlers (`src/app/api/...`)
- **Cơ sở dữ liệu:** PostgreSQL (`pg`) / dữ liệu mẫu tích hợp sẵn trong `src/lib/`
- **QR Code:** `qrcode` (tạo mã QR) & `jsqr` (giải mã QR từ ảnh tải lên)

### Cấu trúc thư mục chính
```text
Donation_Web/
├── src/
│   ├── app/          # Các trang (/, /auth, /donate, /recipient, /admin) & API routes
│   ├── components/   # Thành phần giao diện dùng chung (Navbar, v.v.)
│   ├── lib/          # Dữ liệu mẫu, catalog món đồ, kết nối DB
│   └── types/        # Định nghĩa kiểu TypeScript
├── database/         # File SQL schema
├── package.json
└── .env.example
```

---

## 2. Cách chạy trên Terminal

```powershell
nmp install (Tải modules về, prompt cái này 1 lần duy nhất)
npm run dev (Chạy Project)
```

Mở trình duyệt tại: `http://localhost:3000`

### Các lệnh khác
```powershell
npm run build       # Build bản production
npm run start       # Chạy bản production sau khi build
npm run typecheck   # Kiểm tra kiểu TypeScript
npm run lint        # Kiểm tra lint
```

---

## 3. Luồng hoạt động của hệ thống

```mermaid
flowchart TD
    D["Người quyên góp (/donate)"] -->|"Tạo phiếu quyên góp (Sửa trong 1 phút)"| DT["Phiếu quyên góp (editable -> locked)"]
    DT -->|"Gửi bưu điện (QR) / Trực tiếp"| A1["Admin quét QR & kiểm đếm (/admin)"]
    A1 -->|"Không đạt"| DR["Từ chối phiếu (rejected)"]
    A1 -->|"Đạt yêu cầu"| WH["Kho: Sẵn sàng phân phát (available)"]
    A1 -->|"Cần giữ kiểm tra"| WHH["Kho: Tạm giữ (temporarily_held)"]

    R["Người nhận (/recipient)"] -->|"Chọn món từ kho + Mô tả >= 200 ký tự"| RT["Phiếu nhận (editable -> pending)"]
    RT -->|"Admin xét duyệt"| A2{"Admin duyệt phiếu nhận"}
    A2 -->|"Từ chối"| RR["Từ chối phiếu (rejected)"]
    A2 -->|"Thiếu thông tin"| RS["Yêu cầu bổ sung (needs_more_info)"]
    RS -->|"Người nhận bổ sung"| RT
    A2 -->|"Tiếp nhận"| RA["Đã tiếp nhận (approved + Mã QR)"]

    WH --> QR["Admin chọn 1 hoặc nhiều QR xuất kho"]
    RA --> QR
    QR -->|"Trừ tồn kho available"| HD["Kho: Đã trao tay (distributed)"]
    HD --> TLV["Cập nhật Tấm lòng vàng (Donor & Recipient)"]
```

Hệ thống chia làm **3 vai trò (Role)** độc lập:

### A. Người quyên góp (`/donate`)
1. **Tạo Phiếu quyên góp**: Chọn hình thức gửi (qua bưu điện có mã QR hoặc gửi trực tiếp tại trụ sở), chọn danh mục chuẩn (`Quần áo`, `Balo & dụng cụ học tập`, `Giày dép`, `Chăn màn & đồ gia dụng`, `Nhu yếu phẩm`), số lượng, size, màu sắc và ảnh món đồ.
2. **Chỉnh sửa phiếu**: Trong vòng **1 phút** sau khi tạo (`editable`), người quyên góp có thể sửa lại thông tin; hết hạn phiếu tự động khóa (`locked`).
3. **Tình trạng món đồ**: Theo dõi trạng thái vận chuyển / tiếp nhận tại trụ sở.
4. **Từ chối phiếu & Phản hồi phiếu**: Xem lý do nếu bị từ chối, hoặc đối chiếu **Phiếu gốc** vs **Phiếu Admin xác nhận thực tế** (hiển thị xanh/đỏ nếu có chênh lệch).
5. **Tấm lòng vàng**: Xem thông tin món đồ đã được trao tay tới người nhận nào.

### B. Người nhận quyên góp (`/recipient`)
- Khi đăng ký tài khoản cần cung cấp đầy đủ thông tin người đại diện: **Họ và tên, CCCD/CMND, Ngày sinh, Giới tính**.
1. **Tạo Phiếu nhận quyên góp**: Chọn món đồ có sẵn trong kho, chọn nhóm hoàn cảnh, nhập mô tả hoàn cảnh (tối thiểu 200 ký tự), ảnh hoàn cảnh (tối đa 10 ảnh) và video giới thiệu.
2. **Chỉnh sửa phiếu**: Cho phép sửa trong **1 phút** đầu sau khi tạo.
3. **Tình trạng phiếu**: Theo dõi trạng thái *Chờ duyệt* hoặc *Yêu cầu bổ sung* (có thể bấm bổ sung lại thông tin).
4. **Từ chối phiếu / Tiếp nhận phiếu**: Xem lý do từ chối hoặc nhận **mã QR** khi phiếu được duyệt (`approved`).
5. **Tấm lòng vàng**: Xem thông tin người quyên góp đã tặng món đồ cho mình.

### C. Quản trị & Kho (`/admin`)
1. **Đối chiếu QR Phiếu quyên góp**: Quét/tải ảnh QR phiếu quyên góp để chuyển trạng thái sang *Đang xác minh kho*, kiểm đếm thực tế (số lượng, size, màu, tình trạng) và **Nhập kho** (`available`) hoặc **Từ chối**.
2. **Kho hàng**: Phân tách rõ 2 nhóm: **Sẵn sàng phân phát** (`available`), **Tạm giữ** (`temporarily_held`) và **Đã trao tay** (`distributed`).
3. **Quản trị Phiếu nhận đồ**: Xem thông tin người đại diện (Họ tên, CCCD, Giới tính, Ngày sinh) và xét duyệt: *Tiếp nhận*, *Yêu cầu bổ sung* hoặc *Từ chối*.
4. **Xuất kho & Trao tay**: Chọn một hoặc nhiều ảnh mã QR phiếu nhận (`approved`) để đối chiếu xuất kho hàng loạt — hệ thống tự động trừ tồn kho *Sẵn sàng phân phát*, chuyển sang *Đã trao tay* và ghi nhận vào mục *Tấm lòng vàng* cho cả 2 phía.
5. **Chế độ Full Access: On/Off**: Admin có thể bật **Full Access: On** trên thanh điều hướng để truy cập và quan sát toàn bộ dữ liệu tại các trang `/donate` và `/recipient`.
