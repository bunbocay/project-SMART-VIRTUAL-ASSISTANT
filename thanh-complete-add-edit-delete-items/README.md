# Hướng dẫn kiểm thử chức năng Thêm / Sửa / Xóa lô đồ (cho máy win)

Tài liệu này hướng dẫn cách kiểm tra 3 chức năng của kho đồ quyên góp:

| Chức năng | API | Mã thành công |
|---|---|---|
| Thêm mới một lô đồ | `POST /api/items/` | 201 |
| Sửa một lô đồ | `PATCH /api/items/{id}` | 200 |
| Xóa mềm một lô đồ | `DELETE /api/items/{id}` | 204 |

Có 2 cách kiểm thử:

1. **Cách 1: pytest** (tự động, nhanh, không đụng vào dữ liệu thật).
2. **Cách 2: thủ công trên web** (Swagger UI), tự gửi từng yêu cầu và đối chiếu kết quả với bảng "kết quả đúng".

---

## 0. Chuẩn bị

**Yêu cầu:** Python 3.10 trở lên (code dùng cú pháp `str | None`), Pydantic v2.

Cấu trúc thư mục liên quan (thư mục gốc là `donation-web`):

```
donation-web/
├── manual_test_app.py        # Server dùng để test thủ công
├── app/
│   ├── api/
│   │   ├── create.py         # API thêm mới
│   │   └── edit_delete.py    # API sửa và xóa
│   └── db/
│       ├── database.py       # Kết nối SQLite
│       └── schema.sql        # Cấu trúc bảng items
├── data/
│   └── inventory.db          # Database thật (dùng cho test thủ công)
└── tests/
    ├── test_create.py
    └── test_edit_delete.py
```

Cài thư viện (chạy ở thư mục gốc `donation-web`):

```bash
pip install fastapi uvicorn pytest httpx
```

### Các quy tắc nghiệp vụ của một lô đồ

| Trường | Quy tắc |
|---|---|
| `name` | Bắt buộc, 1 đến 100 ký tự (khoảng trắng hai đầu tự bị cắt) |
| `category` | Một trong: `SCHOOL_SUPPLIES`, `CLOTHING`, `PACKAGED_FOOD`, `BEVERAGE`, `OTHER` |
| `quantity` | Số nguyên từ 0 trở lên (không nhận số thập phân, chuỗi, true/false) |
| `condition` | Một trong: `GOOD`, `USABLE`, `NEEDS_REVIEW`, `UNUSABLE` |
| `status` | `AVAILABLE` hoặc `BLOCKED` |
| `expiry_date` | Tùy chọn, dạng `YYYY-MM-DD` và phải là ngày có thật |
| Không được gửi trường khác | Ví dụ `id`, `is_active`, `created_at` sẽ bị từ chối |

Hai luật liên quan đến trạng thái `AVAILABLE`:

- Đồ có `condition` là `NEEDS_REVIEW` hoặc `UNUSABLE` thì không được `AVAILABLE` (phải `BLOCKED`).
- Đồ ăn / thức uống (`PACKAGED_FOOD`, `BEVERAGE`) phải có `expiry_date` và chưa hết hạn.

---

## Cách 1: Kiểm thử tự động bằng pytest

Các test dùng **database tạm** (tự tạo từ `schema.sql` cho mỗi bài test), nên **không ảnh hưởng đến `data/inventory.db`**.

Chạy ở thư mục gốc `donation-web`:

```bash
# Chạy toàn bộ
python -m pytest -v

# Chạy riêng từng phần
python -m pytest tests/test_create.py -v
python -m pytest tests/test_edit_delete.py -v
```

### Kết quả đúng

- Mọi dòng test đều hiện `PASSED`.
- Dòng cuối có dạng `==== N passed in X.XXs ====`, **không có** chữ `failed` hay `error`.

### Kết quả sai (cần xem lại code)

- Có dòng `FAILED` kèm phần `assert ...` cho biết giá trị thực tế khác giá trị mong đợi.
- Dòng cuối có `failed` hoặc `error`.

### Lỗi thường gặp khi chạy

| Lỗi | Cách xử lý |
|---|---|
| `ModuleNotFoundError: No module named 'app'` | Chạy từ thư mục gốc `donation-web`, và dùng `python -m pytest` |
| `ModuleNotFoundError: httpx` / `pytest` | Chạy lại lệnh `pip install` ở mục 0 |
| `FileNotFoundError: ... schema.sql` | Kiểm tra file `app/db/schema.sql` có tồn tại |

---

## Cách 2: Kiểm thử thủ công trên web (Swagger UI)

Cách này chạy server thật và ghi vào `data/inventory.db`. Làm theo đúng thứ tự dưới đây để ID các lô đồ dự đoán được.

### Bước 1: Tạo database sạch

Xóa file `data/inventory.db` cũ (nếu có), rồi gõ lệnh sau vào terminal:

```bash
python -c "import sqlite3, pathlib; pathlib.Path('data').mkdir(exist_ok=True); c = sqlite3.connect('data/inventory.db'); c.executescript(open('app/db/schema.sql', encoding='utf-8').read()); c.close()"
```

> Nếu bỏ qua bước này và chưa có file database, server sẽ báo lỗi 500 `Database chưa tồn tại`.

### Bước 2: Chạy server

```bash
uvicorn manual_test_app:app --reload
```

Thấy dòng `Uvicorn running on http://127.0.0.1:8000` là server đã chạy.

### Bước 3: Mở Swagger UI

Mở trình duyệt, vào **http://127.0.0.1:8000/docs**.

Cách gửi một yêu cầu trên Swagger:

1. Bấm vào API cần test (ví dụ `POST /api/items/`) để mở rộng.
2. Bấm **Try it out**.
3. Sửa phần **Request body** (hoặc điền `item_id` với PATCH/DELETE).
4. Bấm **Execute**.
5. Nhìn phần **Server response**: cột **Code** là mã trạng thái, **Response body** là nội dung trả về. Đối chiếu với bảng "Kết quả đúng" bên dưới.

> Lưu ý: với lỗi 422 do sai kiểu dữ liệu hoặc thừa trường, `detail` là một **danh sách** mô tả lỗi. Với lỗi 422 do vi phạm quy tắc nghiệp vụ (hết hạn, thiếu hạn dùng...), `detail` là **một câu tiếng Việt**. Cả hai đều là kết quả đúng.

---

### Phần A: Thêm mới (POST `/api/items/`)

#### A1. Thêm hợp lệ

Hai yêu cầu dưới đây phải thành công. Chạy theo thứ tự.

**A1.1**

```json
{
  "name": "Vo ke ngang",
  "category": "SCHOOL_SUPPLIES",
  "quantity": 30,
  "condition": "GOOD",
  "status": "AVAILABLE"
}
```

**A1.2** (đồ ăn có hạn dùng còn hiệu lực, hãy đổi ngày nếu ngày dưới đây đã qua)

```json
{
  "name": "Banh quy",
  "category": "PACKAGED_FOOD",
  "quantity": 20,
  "condition": "GOOD",
  "status": "AVAILABLE",
  "expiry_date": "2030-12-31"
}
```

**Kết quả đúng của A1.1 và A1.2:**

- Code: **201**. (tìm phần sever response sẽ thấy code này)
- Response body chứa đủ các trường: `id`, `name`, `category`, `quantity`, `condition`, `status`, `expiry_date`, `is_active`, `created_at`, `updated_at`.
- A1.1 có `"id": 1`, A1.2 có `"id": 2` (nếu database mới tạo ở Bước 1).
- `is_active` bằng `1`.
- Dữ liệu trả về khớp dữ liệu đã gửi (tên, số lượng... không bị đổi).

#### A2. Thêm sai luật

Mỗi yêu cầu dưới đây đều **phải bị từ chối**.

| # | Nội dung gửi (chỉ ghi phần khác với A1.1) | Kết quả đúng |
|---|---|---|
| A2.1 | `"category": "PACKAGED_FOOD"` (không có `expiry_date`) | **422**, `detail`: "Thực phẩm hoặc thức uống phải có hạn dùng" |
| A2.2 | `"quantity": -1` | **422** (danh sách lỗi, báo `quantity` phải từ 0 trở lên) |
| A2.3 | `"quantity": "abc"` | **422** (danh sách lỗi, báo `quantity` phải là số nguyên) |
| A2.4 | `"quantity": 2.5` | **422** |
| A2.5 | `"name": "   "` (toàn khoảng trắng) | **422** (báo tên phải dài từ 1 đến 100 ký tự) |
| A2.6 | `"category": "PACKAGED_FOOD", "expiry_date": "2030-02-30"` | **422** (báo hạn dùng không phải ngày hợp lệ) |
| A2.7 | `"category": "PACKAGED_FOOD", "expiry_date": "30/12/2030"` | **422** (báo hạn dùng phải có dạng YYYY-MM-DD) |
| A2.8 | `"category": "PACKAGED_FOOD", "expiry_date": "2000-01-01"` | **422**, `detail`: "Đồ đã hết hạn không thể AVAILABLE" |
| A2.9 | `"condition": "UNUSABLE"` (vẫn để `AVAILABLE`) | **422**, `detail`: "Đồ chưa đạt chất lượng phải ở trạng thái BLOCKED" |
| A2.10 | `"category": "TOYS"` | **422** (giá trị ngoài danh sách) |
| A2.11 | Thêm trường `"id": 5` | **422** (báo trường thừa không được phép) |
| A2.12 | Xóa trường `name` khỏi body | **422** (báo thiếu trường `name`) |

**Sau khi làm xong phần A2, kiểm tra database** (xem mục "Kiểm tra database" bên dưới): vẫn chỉ có đúng **2 dòng** (id 1 và id 2). Nếu có dòng thứ 3 trở đi nghĩa là một yêu cầu sai đã bị lưu nhầm, tức là lỗi.

---

### Phần B: Sửa (PATCH `/api/items/{item_id}`)

Chỉ cần gửi các trường muốn sửa, các trường không gửi giữ nguyên.

#### B1. Sửa hợp lệ

**B1.1** `item_id = 1`

```json
{ "quantity": 25 }
```

**Kết quả đúng:** Code **200**; `quantity` là `25`; các trường khác (`name`, `category`, `condition`, `status`) giữ nguyên như lúc thêm; `updated_at` thay đổi so với lúc tạo; lô id 2 không bị ảnh hưởng.

**B1.2** `item_id = 1`

```json
{ "name": "  Vo moi  " }
```

**Kết quả đúng:** Code **200**; `name` là `"Vo moi"` (khoảng trắng hai đầu đã bị cắt); `quantity` vẫn là `25`.

#### B2. Sửa sai luật (với `item_id = 1`)

Mỗi yêu cầu đều **phải bị từ chối và dữ liệu lô 1 không đổi**.

| # | Nội dung gửi | Kết quả đúng |
|---|---|---|
| B2.1 | `{}` (body rỗng) | **422**, `detail`: "Phải gửi ít nhất một trường cần sửa" |
| B2.2 | `{ "quantity": null }` | **422**, `detail`: "quantity không được null" |
| B2.3 | `{ "quantity": -5 }` | **422** |
| B2.4 | `{ "quantity": "abc" }` | **422** |
| B2.5 | `{ "name": "   " }` | **422** |
| B2.6 | `{ "condition": "UNUSABLE" }` (lô 1 đang `AVAILABLE`) | **422**, `detail`: "Đồ chưa đạt chất lượng phải ở trạng thái BLOCKED" |
| B2.7 | `{ "category": "PACKAGED_FOOD" }` (lô 1 chưa có hạn dùng) | **422**, `detail`: "Thực phẩm hoặc thức uống phải có hạn dùng" |
| B2.8 | `{ "category": "PACKAGED_FOOD", "expiry_date": "2000-01-01" }` | **422**, `detail`: "Đồ đã hết hạn không thể AVAILABLE" |
| B2.9 | `{ "expiry_date": "2030-02-30" }` | **422** (ngày không hợp lệ) |
| B2.10 | `{ "status": "NOT_A_STATUS" }` | **422** |
| B2.11 | `{ "id": 999 }` | **422** (không được sửa `id`) |
| B2.12 | `{ "is_active": 0 }` | **422** (không được sửa `is_active`, muốn ẩn lô phải dùng API xóa) |

Sau phần B2, gọi lại thử một lần nữa hoặc kiểm tra database: lô id 1 vẫn có `name = "Vo moi"`, `quantity = 25`, `category = SCHOOL_SUPPLIES`.

#### B3. Sửa lô không tồn tại hoặc ID không hợp lệ

| # | Yêu cầu | Kết quả đúng |
|---|---|---|
| B3.1 | `PATCH /api/items/99999` với `{ "quantity": 25 }` | **404**, `detail`: "Không tìm thấy lô đồ đang hoạt động" |
| B3.2 | `PATCH /api/items/0` với `{ "quantity": 25 }` | **422** (ID phải lớn hơn 0) |
| B3.3 | `PATCH /api/items/-1` với `{ "quantity": 25 }` | **422** |

---

### Phần C: Xóa mềm (DELETE `/api/items/{item_id}`)

"Xóa mềm" nghĩa là lô đồ **không bị xóa khỏi database**, chỉ được đánh dấu `is_active = 0` và không còn xuất hiện như lô đang hoạt động.

| # | Yêu cầu | Kết quả đúng |
|---|---|---|
| C1 | `DELETE /api/items/2` | **204**, **không có** Response body |
| C2 | `DELETE /api/items/2` lần nữa | **404**, `detail`: "Không tìm thấy lô đồ đang hoạt động" |
| C3 | `PATCH /api/items/2` với `{ "quantity": 1 }` | **404** (lô đã xóa không sửa được) |
| C4 | `DELETE /api/items/99999` | **404** |
| C5 | `DELETE /api/items/0` | **422** |

Kiểm tra database sau C1: dòng id 2 **vẫn còn** nhưng `is_active = 0`; dòng id 1 vẫn `is_active = 1`.

---

### Kiểm tra database

Dùng Python (chạy ở thư mục gốc, không cần cài thêm gì):

```bash
python -c "import sqlite3; c = sqlite3.connect('data/inventory.db'); [print(r) for r in c.execute('SELECT id, name, category, quantity, condition, status, expiry_date, is_active FROM items')]"
```

Hoặc dùng công cụ `sqlite3` (nếu đã cài):

```bash
sqlite3 data/inventory.db "SELECT id, name, quantity, status, is_active FROM items;"
```

Hoặc mở file `data/inventory.db` bằng phần mềm **DB Browser for SQLite**.

### Bảng tổng hợp: khi nào coi là chạy đúng

| Tình huống | Chạy đúng khi |
|---|---|
| Thêm / sửa hợp lệ | Code 201 / 200, dữ liệu trả về và trong database khớp với dữ liệu đã gửi |
| Thêm / sửa sai luật | Code 422, database **không có dòng mới và không bị đổi dữ liệu** |
| Sửa / xóa lô không tồn tại hoặc đã xóa | Code 404 |
| ID không hợp lệ (0, âm) | Code 422 |
| Xóa thành công | Code 204, không có nội dung trả về, dòng trong database còn nguyên nhưng `is_active = 0` |

**Có lỗi khi:** nhận 201/200 cho yêu cầu sai luật, nhận 500 (lỗi server) ở bất kỳ trường hợp nào, hoặc dữ liệu trong database khác với kết quả mong đợi.

### Ghi chú

- URL thêm mới là `/api/items/` (có dấu `/` ở cuối). Nếu gọi `/api/items` (thiếu `/`), FastAPI sẽ chuyển hướng 307.
- Mã 500 `Database chưa tồn tại` nghĩa là chưa tạo `data/inventory.db` (xem Bước 1).
- Muốn test lại từ đầu: dừng server (`Ctrl + C`), xóa `data/inventory.db`, làm lại Bước 1 và Bước 2.
- Tắt server khi test xong bằng `Ctrl + C` trong cửa sổ đang chạy `uvicorn`.
