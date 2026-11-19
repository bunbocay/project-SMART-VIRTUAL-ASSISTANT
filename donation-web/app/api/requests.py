import json
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Path

from app.common.contracts import RequestIn
from app.db.database import get_db

router = APIRouter(prefix="/api/requests", tags=["Requests"])


@contextmanager
def _read_snapshot():
    """Một read transaction cho toàn bộ SELECT của một request GET.

    Python (sqlite3, isolation_level mặc định) không tự mở transaction cho
    SELECT, nên cần BEGIN tường minh. BEGIN phải đứng TRƯỚC câu đọc đầu tiên
    để snapshot run và số lượng cấp luôn thuộc cùng một current run, kể cả
    khi TV4 đổi current run giữa chừng. Không xóa dòng BEGIN này.
    get_db() sẽ commit khi thoát. Giữ xử lý bên trong thật ngắn.
    """
    with get_db() as conn:
        conn.execute("BEGIN")
        yield conn


def _current_snapshot_line_ids(conn):
    """Tập request_line_id nằm trong snapshot của current run; None nếu chưa có current run."""
    row = conn.execute(
        "SELECT input_snapshot_json FROM allocation_runs WHERE is_current = 1"
    ).fetchone()
    if row is None:
        return None
    snapshot = json.loads(row["input_snapshot_json"])
    return {line["request_line_id"] for line in snapshot["data"]["requests"]}


def _line_fulfillment_status(line, snapshot_ids):
    """PENDING: chưa nằm trong snapshot; UNFULFILLED: trong snapshot nhưng cấp 0;
    PARTIAL: cấp một phần; FULFILLED: cấp đủ."""
    if snapshot_ids is None or line["id"] not in snapshot_ids:
        return "PENDING"
    if line["allocated_quantity"] == 0:
        return "UNFULFILLED"
    if line["allocated_quantity"] < line["quantity"]:
        return "PARTIAL"
    return "FULFILLED"


def _form_fulfillment_status(line_statuses):
    """Đặc tả chưa định nghĩa trạng thái cấp phiếu: các dòng giống nhau thì lấy trạng thái đó, còn lại là PARTIAL."""
    unique = set(line_statuses)
    if len(unique) == 1:
        return unique.pop()
    return "PARTIAL"


def _build_request(conn, form, snapshot_ids):
    rows = conn.execute(
        "SELECT * FROM v_request_quantities WHERE request_id = ? ORDER BY line_order",
        (form["id"],),
    ).fetchall()

    lines = []
    for row in rows:
        line = dict(row)
        lines.append({
            "id": line["id"],
            "line_order": line["line_order"],
            "name": line["name"],
            "category": line["category"],
            "quantity": line["quantity"],
            "min_condition": line["min_condition"],
            "allocated_quantity": line["allocated_quantity"],
            "remaining_quantity": line["remaining_quantity"],
            "fulfillment_status": _line_fulfillment_status(line, snapshot_ids),
        })

    return {
        "id": form["id"],
        "recipient_name": form["recipient_name"],
        "organization": form["organization"],
        "accepted_at": form["accepted_at"],
        "fulfillment_status": _form_fulfillment_status(
            [line["fulfillment_status"] for line in lines]
        ),
        "lines": lines,
    }


@router.post("/", status_code=201)
def create_request(payload: RequestIn):
    """Tiếp nhận phiếu nhu cầu. Phiếu hợp lệ được lưu dù kho trống; không trừ số lượng kho."""
    data = payload.model_dump()

    with get_db(write=True) as conn:
        cursor = conn.execute(
            "INSERT INTO request_forms (recipient_name, organization) VALUES (?, ?)",
            (data["recipient_name"], data["organization"]),
        )
        request_id = cursor.lastrowid

        for line_order, line in enumerate(data["lines"], start=1):
            conn.execute(
                """
                INSERT INTO request_lines (
                    request_id, line_order, name, category, quantity, min_condition
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    request_id,
                    line_order,
                    line["name"],
                    line["category"],
                    line["quantity"],
                    line["min_condition"],
                ),
            )

        form = conn.execute(
            "SELECT * FROM request_forms WHERE id = ?", (request_id,)
        ).fetchone()
        return _build_request(conn, form, _current_snapshot_line_ids(conn))


@router.get("/")
def get_requests():
    """Lấy danh sách phiếu nhu cầu, mới nhất trước (đọc nhất quán theo một current run)."""
    with _read_snapshot() as conn:
        snapshot_ids = _current_snapshot_line_ids(conn)
        forms = conn.execute(
            "SELECT * FROM request_forms ORDER BY id DESC"
        ).fetchall()
        items = [_build_request(conn, form, snapshot_ids) for form in forms]
        return {"items": items, "total": len(items)}


@router.get("/{request_id}")
def get_request(request_id: int = Path(gt=0)):
    """Lấy chi tiết một phiếu nhu cầu kèm trạng thái cấp phát theo current run."""
    with _read_snapshot() as conn:
        form = conn.execute(
            "SELECT * FROM request_forms WHERE id = ?", (request_id,)
        ).fetchone()

        if form is None:
            raise HTTPException(
                status_code=404,
                detail="Không tìm thấy phiếu nhu cầu",
            )

        return _build_request(conn, form, _current_snapshot_line_ids(conn))
