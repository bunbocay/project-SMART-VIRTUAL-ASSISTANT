
import sqlite3
from pathlib import Path
from contextlib import contextmanager

# Đường dẫn đến thư mục donation-web
BASE_DIR = Path(__file__).resolve().parents[2]

# Database SQLite sử dụng chung cho các chức năng
DB_PATH = BASE_DIR / "data" / "inventory.db"


@contextmanager
def get_db():
    """Mở kết nối SQLite và tự đóng sau khi sử dụng."""

    if not DB_PATH.is_file():
        raise FileNotFoundError(
            f"Database chưa tồn tại: {DB_PATH}"
        )

    conn = sqlite3.connect(DB_PATH)

    # Cho phép truy cập dữ liệu bằng tên cột
    conn.row_factory = sqlite3.Row

    # Bật kiểm tra khóa ngoại
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        yield conn
        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()