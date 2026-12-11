from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.api.allocations import router as allocations_router
from app.api.create import router as create_router
from app.api.edit_delete import router as edit_delete_router
from app.api.donations import router as donations_router
from app.api.requests import router as requests_router

from app.api.ai import router as ai_router


# Đường dẫn tuyệt đối, không phụ thuộc vào thư mục chạy lệnh
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="Hệ thống Quyên góp Đồ từ thiện")

# Quản lý lô đồ: POST /api/items/, GET /api/items/, PATCH/DELETE /api/items/{id}
app.include_router(create_router)
app.include_router(edit_delete_router)
app.include_router(ai_router)
app.include_router(requests_router)
app.include_router(allocations_router)
app.include_router(donations_router)


@app.get("/", response_class=HTMLResponse)
async def read_root():
    """Route trả về trang chủ giao diện quyên góp từ thiện."""
    html_content = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(content=html_content)

# Các endpoint API giữ chỗ cho tính năng Đăng nhập, Đăng ký
@app.post("/api/login")
async def login():
    return {"status": "success", "message": "API Đăng nhập"}


@app.post("/api/register")
async def register():
    return {"status": "success", "message": "API Đăng ký"}


# Placeholder, CHƯA nối dữ liệu thật. Dữ liệu kho thật lấy từ GET /api/items/
@app.get("/api/inventory")
async def get_inventory():
    return {"status": "success", "message": "API Lấy danh sách kho đồ"}


# Phục vụ HTML/CSS/JS (inventory.html, styles.css, main.js, inventory.js...).
# Phải đặt CUỐI CÙNG để không che các route ở trên.


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")