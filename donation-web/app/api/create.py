import re
from datetime import date
from typing import Optional
from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.database import get_db
from app.api.edit_delete import Category, Condition, Status, validate_item_rules

router = APIRouter(prefix="/api/items", tags=["Items"])

class ItemCreate(BaseModel):
    """Dữ liệu bắt buộc khi thêm mới một lô đồ vào kho."""

    model_config = ConfigDict(extra="forbid", strict=True)

    name: str
    category: Category
    quantity: int = Field(ge=0)
    condition: Condition
    status: Status
    expiry_date: str | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        value = value.strip()
        if not 1 <= len(value) <= 100:
            raise ValueError("Tên đồ phải dài từ 1 đến 100 ký tự")
        return value

    @field_validator("expiry_date")
    @classmethod
    def validate_expiry_date(cls, value):
        if value is None:
            return value

        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Hạn dùng phải có dạng YYYY-MM-DD")

        try:
            date.fromisoformat(value)
        except ValueError:
            raise ValueError("Hạn dùng không phải ngày hợp lệ")

        return value


@router.post("/", status_code=201)
def create_item(payload: ItemCreate):
    """Thêm một lô đồ mới vào kho."""
    
    item_data = payload.model_dump()
    validate_item_rules(item_data)

    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO items (
                name, category, quantity, condition, status, expiry_date
            ) 
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                item_data["name"],
                item_data["category"],
                item_data["quantity"],
                item_data["condition"],
                item_data["status"],
                item_data["expiry_date"],
            )
        )
        
        new_item_id = cursor.lastrowid
        
        new_row = conn.execute(
            "SELECT * FROM items WHERE id = ?",
            (new_item_id,)
        ).fetchone()

        return dict(new_row)

@router.get("/")
def get_items(
    search: Optional[str] = Query(None, description="Tìm kiếm theo tên vật phẩm"),
    category: Optional[str] = Query(None, description="Lọc theo danh mục"),
    condition: Optional[str] = Query(None, description="Lọc theo tình trạng"),
    status: Optional[str] = Query(None, description="Lọc theo trạng thái"),
):
    """Lấy danh sách lô đồ đang hoạt động, có thể tìm kiếm và lọc."""

    query = "SELECT * FROM v_inventory_quantities WHERE is_active = 1"
    params = []

    if search and search.strip():
        query += " AND lower(name) LIKE lower(?)"
        params.append(f"%{search.strip()}%")

    if category and category.strip():
        query += " AND category = ?"
        params.append(category.strip())

    if condition and condition.strip():
        query += " AND condition = ?"
        params.append(condition.strip())

    if status and status.strip():
        query += " AND status = ?"
        params.append(status.strip())

    query += " ORDER BY id DESC"

    with get_db() as conn:
        rows = conn.execute(query, params).fetchall()

        items = [dict(row) for row in rows]

        return {
            "items": items,
            "total": len(items)
        }

