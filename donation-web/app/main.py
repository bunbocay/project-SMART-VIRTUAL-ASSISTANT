from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
import os

app = FastAPI(title="Hệ thống Quyên góp Đồ từ thiện")

# Tạo thư mục static nếu chưa có
os.makedirs("app/static", exist_ok=True)

# Cấu hình phục vụ các file tĩnh (HTML, CSS, JS)
app.mount("/static", StaticFiles(directory="app/static"), name="static")

@app.get("/", response_class=HTMLResponse)
async def read_root():
    """Route trả về trang chủ giao diện quyên góp từ thiện."""
    with open("app/static/index.html", "r", encoding="utf-8") as f:
        html_content = f.read()
    return HTMLResponse(content=html_content)

# Các endpoint API giữ chỗ cho tính năng Đăng nhập, Đăng ký và Kho đồ
@app.post("/api/login")
async def login():
    return {"status": "success", "message": "API Đăng nhập"}

@app.post("/api/register")
async def register():
    return {"status": "success", "message": "API Đăng ký"}

@app.get("/api/inventory")
async def get_inventory():
    return {"status": "success", "message": "API Lấy danh sách kho đồ"}