# Tấm Lòng Vàng — Hệ thống Quyên góp Theo Sự kiện (Python + FastAPI + SQL)

Phiên bản Python của hệ thống quản lý chiến dịch quyên góp và phân phát hiện vật theo mô hình sự kiện, sử dụng **FastAPI**, **SQLite**, **Jinja2**, **SciPy MILP**, **Pillow** và **Groq**.

---

## 1. Ngôn ngữ & Công nghệ sử dụng

- **Ngôn ngữ chính:** **Python 3.12+**
- **Ngôn ngữ bổ trợ:** **HTML5**, **CSS3**, **JavaScript**, **SQL (SQLite)**
- **Backend & API:** FastAPI, Uvicorn, Pydantic v2, Jinja2, `python-multipart`, `python-dotenv`, `tzdata`
- **Tối ưu & Xử lý ảnh / AI:**
  - `scipy` (`scipy.optimize.milp`): Giải bài toán tối ưu ghép nối kho hàng với phiếu nhận
  - `Pillow`: Kiểm tra, xoay EXIF và nén ảnh upload
  - `groq`: Tóm tắt và hỗ trợ đánh giá hoàn cảnh phiếu nhận
- **Kiểm thử:** `pytest`, `httpx`
- **QR Code (Frontend):** `qrcode-generator` (tạo QR) & `jsQR` (đọc QR từ ảnh)

### Cấu trúc thư mục chính
```text
Donation_Web_Python/
├── app.py                 # Ứng dụng FastAPI (HTML routes + REST APIs)
├── schemas.py             # Pydantic v2 request schemas
├── catalog.py             # Danh mục chuẩn 5 nhóm món đồ, size, màu sắc
├── db.py                  # Kết nối SQLite & seed dữ liệu mẫu
├── database/
│   ├── schema.sql         # Cấu trúc bảng SQL
│   └── donation.db        # File SQLite (tự tạo khi chạy)
├── services/
│   ├── milp_matcher.py    # Bộ giải MILP ghép nối kho hàng (SciPy)
│   ├── image_utils.py     # Chuẩn hóa ảnh upload (Pillow)
│   └── ai_helper.py       # Tóm tắt hoàn cảnh qua Groq SDK
├── templates/             # Các trang HTML Jinja2
├── static/                # CSS & JavaScript thuần
├── tests/
│   └── test_app.py        # Integration tests với pytest + httpx
├── requirements.txt
└── .env.example
```

---

## 2. Cách chạy trên Terminal

```powershell

python -m uvicorn app:app --reload --port 8000
```

Mở trình duyệt tại:
- Trang web chính: `http://127.0.0.1:8000`
- Tài liệu API tự động (Swagger UI): `http://127.0.0.1:8000/docs`

### Chạy kiểm thử (`pytest`)
```powershell
python -m pytest tests/test_app.py -v
```

### Tài khoản mẫu (seeded trong SQLite)
- **Người quyên góp:** `minhtam_92` / `password123`
- **Người nhận quyên góp:** `lothimai` / `password123`
- **Admin:** `admin_kho` / `password123`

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
    RT -->|"Tùy chọn: SciPy MILP / Groq AI gợi ý"| A2{"Admin duyệt phiếu nhận"}
    A2 -->|"Từ chối"| RR["Từ chối phiếu (rejected)"]
    A2 -->|"Thiếu thông tin"| RS["Yêu cầu bổ sung (needs_more_info)"]
    RS -->|"Người nhận bổ sung"| RT
    A2 -->|"Tiếp nhận"| RA["Đã tiếp nhận (approved + Mã QR)"]

    WH --> QR["Admin chọn 1 hoặc nhiều QR xuất kho"]
    RA --> QR
    QR -->|"Trừ tồn kho available"| HD["Kho: Đã trao tay (distributed)"]
    HD --> TLV["Cập nhật Tấm lòng vàng (Donor & Recipient)"]
```

Hệ thống vận hành theo chu trình khép kín giữa **3 vai trò**:

### A. Người quyên góp (`/donate`)
1. **Phiếu quyên góp**: Chọn hình thức gửi (bưu điện có mã QR hoặc gửi trực tiếp), chọn danh mục chuẩn, món đồ, số lượng, size, màu sắc, tình trạng và ảnh món đồ.
2. **Chỉnh sửa phiếu**: Cho phép chỉnh sửa trong **1 phút** đầu (`editable`), sau đó hệ thống tự động khóa (`locked`).
3. **Tình trạng món đồ**: Theo dõi món đồ đã đến trụ sở hay chưa.
4. **Từ chối phiếu & Phản hồi phiếu**: Xem lý do từ chối hoặc đối chiếu giữa **Phiếu gốc** và **Phiếu Admin xác nhận thực tế**.
5. **Tấm lòng vàng**: Ghi nhận thông tin khi món đồ được trao tay tới người nhận.

### B. Người nhận quyên góp (`/recipient`)
- Tài khoản nhận đồ lưu đầy đủ thông tin người đại diện: **Họ và tên, CCCD/CMND, Ngày sinh, Giới tính**.
1. **Tạo phiếu nhận quyên góp**: Chọn món đồ còn sẵn trong kho, chọn nhóm hoàn cảnh, mô tả hoàn cảnh (tối thiểu 200 ký tự), ảnh hoàn cảnh và video.
2. **Chỉnh sửa phiếu**: Cho phép sửa trong **1 phút** đầu sau khi tạo.
3. **Tình trạng phiếu**: Theo dõi *Chờ duyệt* hoặc *Yêu cầu bổ sung* (có form bổ sung thông tin).
4. **Từ chối phiếu / Tiếp nhận phiếu**: Xem lý do từ chối hoặc nhận **mã QR** khi Admin duyệt (`approved`).
5. **Tấm lòng vàng**: Xem thông tin nhà hảo tâm đã quyên góp món đồ cho mình.

### C. Quản trị & Kho (`/admin`)
1. **Đối chiếu QR Phiếu quyên góp**: Tải ảnh QR phiếu quyên góp để xác minh thực tế (số lượng, size, màu, tình trạng) và **Nhập kho** (`available`) hoặc **Từ chối**.
2. **Kho hàng**: Phân loại kho thành **Sẵn sàng phân phát** (`available`), **Tạm giữ** (`temporarily_held`) và **Đã trao tay** (`distributed`).
3. **Quản trị Phiếu nhận đồ**: Xem đầy đủ thông tin người tạo phiếu (Họ tên, CCCD, Giới tính, Ngày sinh) và duyệt *Tiếp nhận* / *Yêu cầu bổ sung* / *Từ chối*. Hỗ trợ **MILP Optimizer** (`POST /api/admin/optimize-matching`) để gợi ý ghép nối tối ưu phiếu chờ duyệt với tồn kho và **AI Review** (`POST /api/ai/review-circumstance`) qua Groq.
4. **Xuất kho & Trao tay (chọn nhiều QR)**: Chọn nhiều ảnh QR phiếu nhận cùng lúc để xuất kho hàng loạt — tự động trừ kho *Sẵn sàng phân phát*, chuyển sang *Đã trao tay* và cập nhật *Tấm lòng vàng*.
5. **Full Access: On/Off**: Admin bật **Full Access: On** để quan sát toàn bộ dữ liệu ở các trang `/donate` và `/recipient`.
