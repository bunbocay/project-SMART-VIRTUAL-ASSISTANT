
import re
from datetime import date

from fastapi import APIRouter, HTTPException, Path, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.database import get_db


router = APIRouter(prefix="/api/items", tags=["Items"])


from app.common.contracts import Category, Condition, Status, vietnam_today


class ItemUpdate(BaseModel):
    """Dữ liệu được phép gửi khi sửa một lô đồ."""

    model_config = ConfigDict(extra="forbid", strict=True)

    name: str | None = None
    category: Category | None = None
    quantity: int | None = Field(default=None, ge=0)
    condition: Condition | None = None
    status: Status | None = None
    expiry_date: str | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if value is None:
            return value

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


def validate_item_rules(item):
    """Kiểm tra các quy tắc nghiệp vụ sau khi sửa."""

    if item["status"] == "AVAILABLE":

        if item["condition"] not in ("GOOD", "USABLE"):
            raise HTTPException(
                status_code=422,
                detail="Đồ chưa đạt chất lượng phải ở trạng thái BLOCKED",
            )

        if item["category"] in ("PACKAGED_FOOD", "BEVERAGE"):
            expiry = item["expiry_date"]

            if expiry is None:
                raise HTTPException(
                    status_code=422,
                    detail="Thực phẩm hoặc thức uống phải có hạn dùng",
                )

            try:
                expiry_day = date.fromisoformat(expiry)
            except (TypeError, ValueError):
                raise HTTPException(
                    status_code=422,
                    detail="Hạn dùng không hợp lệ",
                )

            if expiry_day < vietnam_today():
                raise HTTPException(
                    status_code=422,
                    detail="Đồ đã hết hạn không thể AVAILABLE",
                )


def ensure_item_not_reserved(conn, item_id):
    """V1: do not mutate a lot used by the current proposal."""
    row = conn.execute(
        """SELECT 1 FROM allocation_lines l
           JOIN allocation_runs a ON a.id=l.run_id
           WHERE a.is_current=1 AND l.item_id=? LIMIT 1""", (item_id,)
    ).fetchone()
    if row:
        raise HTTPException(status_code=409, detail="Lô đồ đang thuộc phương án hiện hành; cần hủy phương án trước")


@router.patch("/{item_id}")
def update_item(
    payload: ItemUpdate,
    item_id: int = Path(gt=0),
):
    """Cập nhật thông tin một lô đồ đang hoạt động."""

    # Chỉ lấy các trường người dùng thực sự gửi
    values = payload.model_dump(exclude_unset=True)

    if not values:
        raise HTTPException(
            status_code=422,
            detail="Phải gửi ít nhất một trường cần sửa",
        )

    # Không cho gán null vào các trường bắt buộc
    required_fields = (
        "name", "category", "quantity", "condition", "status"
    )

    for field in required_fields:
        if field in values and values[field] is None:
            raise HTTPException(
                status_code=422,
                detail=f"{field} không được null",
            )

    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")

        # Tìm đúng lô đồ theo ID
        row = conn.execute(
            "SELECT * FROM items WHERE id = ? AND is_active = 1",
            (item_id,),
        ).fetchone()

        if row is None:
            raise HTTPException(
                status_code=404,
                detail="Không tìm thấy lô đồ đang hoạt động",
            )

        ensure_item_not_reserved(conn, item_id)

        # Kết hợp thông tin cũ và những trường mới
        updated_data = dict(row)
        updated_data.update(values)

        # Kiểm tra tính hợp lệ của dữ liệu sau sửa
        validate_item_rules(updated_data)

        # Tạo câu UPDATE chỉ với các trường được phép sửa
        columns = ", ".join(
            f"{field} = ?" for field in values
        )

        sql = (
            f"UPDATE items SET {columns}, "
            "updated_at = STRFTIME('%Y-%m-%d %H:%M:%f', 'now') "
            "WHERE id = ? AND is_active = 1"
        )

        conn.execute(
            sql,
            [*values.values(), item_id],
        )

        # Đọc lại bản ghi sau khi cập nhật
        updated_row = conn.execute(
            "SELECT * FROM items WHERE id = ?",
            (item_id,),
        ).fetchone()

        return dict(updated_row)

@router.delete("/{item_id}", status_code=204)
def delete_item(item_id: int = Path(gt=0)):
    """
    Xóa mềm một lô đồ.

    - Chỉ xóa lô đang hoạt động.
    - Không xóa vĩnh viễn khỏi SQLite.
    - Thành công trả HTTP 204.
    - Không tìm thấy hoặc đã xóa trả HTTP 404.
    """

    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        ensure_item_not_reserved(conn, item_id)

        result = conn.execute(
            """
            UPDATE items
            SET
                is_active = 0,
                updated_at = STRFTIME(
                    '%Y-%m-%d %H:%M:%f',
                    'now'
                )
            WHERE id = ? AND is_active = 1
            """,
            (item_id,),
        )

        if result.rowcount == 0:
            raise HTTPException(
                status_code=404,
                detail="Không tìm thấy lô đồ đang hoạt động",
            )

    return Response(status_code=204)
