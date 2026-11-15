import sqlite3
from pathlib import Path
from contextlib import contextmanager

# Đường dẫn đến thư mục donation-web
BASE_DIR = Path(__file__).resolve().parents[2]

# Database SQLite sử dụng chung cho các chức năng
DB_PATH = BASE_DIR / "data" / "inventory.db"


def _init_database():
    """Khởi tạo database nếu chưa tồn tại."""
    if DB_PATH.is_file():
        return  # Database đã tồn tại

    # Tạo thư mục data nếu chưa có
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    # Đọc schema từ file
    schema_path = BASE_DIR / "app" / "db" / "schema.sql"
    with open(schema_path, "r", encoding="utf-8") as f:
        schema = f.read()

    # Tạo database và khởi tạo tables
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(schema)
    conn.commit()
    conn.close()

    print(f"✅ Database initialized at: {DB_PATH}")


@contextmanager
def get_db():
    """Mở kết nối SQLite và tự động sau khi sử dụng."""

    # Tự động khởi tạo database nếu chưa có
    _init_database()

    conn = sqlite3.connect(DB_PATH)

    # Cho phép truy cập dữ liệu bằng tên cột
    conn.row_factory = sqlite3.Row

    # Bật kiểm tra khóa ngoài
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        yield conn
        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()
