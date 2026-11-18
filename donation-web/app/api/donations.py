"""TV1 Donor API (V2 contract): tiếp nhận phiếu quyên góp nhiều dòng.

- POST /api/donations/        : lưu phiếu + dòng + lô kho ảo trong MỘT transaction (201).
- GET  /api/donations/        : danh sách phiếu {items, total}.
- GET  /api/donations/{id}    : chi tiết một phiếu (404 nếu không có).

Quy tắc chính:
- Validate toàn phiếu bằng DonationIn (strict, extra='forbid'); sai một dòng -> 422, không lưu gì.
- Mỗi dòng sinh đúng một lô `items` có donation_line_id; status do derive_item_status() tính.
- id / accepted_at do SQLite tạo; client không được gửi.
- Phiếu đã tiếp nhận chỉ đọc: không có PATCH/DELETE ở đây.
"""
from fastapi import APIRouter, HTTPException, Path, status

from app.common.contracts import DonationIn, derive_item_status, vietnam_today
from app.db.database import get_db

router = APIRouter(prefix="/api/donations", tags=["Donations"])

# Một câu JOIN duy nhất cho cả list lẫn detail để đọc nhất quán (một snapshot).
_FORM_LINES_SQL = """
    SELECT f.id AS form_id, f.donor_name, f.accepted_at,
           l.id AS line_id, l.line_order, l.name, l.category, l.quantity,
           l.condition, l.expiry_date, i.id AS item_id
    FROM donation_forms AS f
    LEFT JOIN donation_lines AS l ON l.donation_id = f.id
    LEFT JOIN items AS i ON i.donation_line_id = l.id
    {where}
    ORDER BY f.id {direction}, l.line_order ASC
"""


def _rows_to_forms(rows) -> list[dict]:
    """Gom các dòng JOIN thành danh sách phiếu, giữ thứ tự xuất hiện của phiếu."""
    forms: dict[int, dict] = {}
    for row in rows:
        form = forms.get(row["form_id"])
        if form is None:
            form = {
                "id": row["form_id"],
                "donor_name": row["donor_name"],
                "accepted_at": row["accepted_at"],
                "lines": [],
            }
            forms[row["form_id"]] = form
        if row["line_id"] is not None:
            form["lines"].append(
                {
                    "id": row["line_id"],
                    "line_order": row["line_order"],
                    "name": row["name"],
                    "category": row["category"],
                    "quantity": row["quantity"],
                    "condition": row["condition"],
                    "expiry_date": row["expiry_date"],
                    "item_id": row["item_id"],
                }
            )
    return list(forms.values())


def _read_form(conn, donation_id: int) -> dict | None:
    rows = conn.execute(
        _FORM_LINES_SQL.format(where="WHERE f.id = ?", direction="ASC"),
        (donation_id,),
    ).fetchall()
    forms = _rows_to_forms(rows)
    return forms[0] if forms else None


@router.post("/", status_code=status.HTTP_201_CREATED)
def create_donation(payload: DonationIn):
    """Nhận phiếu quyên góp hợp lệ, tạo dòng và lô kho ảo (atomic toàn phiếu)."""
    # Một mốc ngày VN cho cả phiếu: mọi dòng được xét hạn dùng cùng một ngày.
    as_of = vietnam_today()

    # Mọi ghi nằm trong một get_db(write=True); lỗi bất kỳ -> rollback toàn bộ.
    # Không tự BEGIN thêm và không gọi HTTP POST /api/items/ trong vòng lặp.
    with get_db(write=True) as conn:
        cursor = conn.execute(
            "INSERT INTO donation_forms (donor_name) VALUES (?)",
            (payload.donor_name,),
        )
        donation_id = cursor.lastrowid

        for line_order, line in enumerate(payload.lines, start=1):
            line_cursor = conn.execute(
                """
                INSERT INTO donation_lines
                    (donation_id, line_order, name, category, quantity, condition, expiry_date)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    donation_id,
                    line_order,
                    line.name,
                    line.category,
                    line.quantity,
                    line.condition,
                    line.expiry_date,
                ),
            )
            # Status do server quyết định (BR03 đề xuất): hỏng/thiếu hạn -> BLOCKED.
            item_status = derive_item_status(
                line.category, line.condition, line.expiry_date, as_of=as_of
            )
            conn.execute(
                """
                INSERT INTO items
                    (name, category, quantity, condition, status, expiry_date, donation_line_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    line.name,
                    line.category,
                    line.quantity,
                    line.condition,
                    item_status,
                    line.expiry_date,
                    line_cursor.lastrowid,
                ),
            )

        detail = _read_form(conn, donation_id)

    # Chỉ trả phản hồi sau khi transaction đã commit.
    return detail


@router.get("/")
def list_donations():
    """Danh sách phiếu quyên góp, mới nhất trước."""
    with get_db() as conn:
        rows = conn.execute(_FORM_LINES_SQL.format(where="", direction="DESC")).fetchall()
    items = _rows_to_forms(rows)
    return {"items": items, "total": len(items)}


@router.get("/{donation_id}")
def get_donation(donation_id: int = Path(gt=0)):
    """Chi tiết một phiếu quyên góp."""
    with get_db() as conn:
        detail = _read_form(conn, donation_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy phiếu quyên góp",
        )
    return detail
