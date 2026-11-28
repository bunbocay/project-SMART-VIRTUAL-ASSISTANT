import json
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from catalog import COLOR_OPTIONS, DONATION_CATALOG, SIZE_OPTIONS, find_catalog_selection
from db import get_db, init_db
from schemas import (
    AiReviewRequest,
    DonationCreateRequest,
    DonationPatchRequest,
    LoginRequest,
    ReceiveCreateRequest,
    ReceivePatchRequest,
    RegisterRequest,
)
from services.ai_helper import analyze_circumstance_with_groq
from services.image_utils import optimize_image_bytes
from services.milp_matcher import optimize_warehouse_matching

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Tấm Lòng Vàng API", lifespan=lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=os.getenv("APP_SECRET_KEY", "tamlongvang-donation-secret-key"),
)
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))


def now_iso() -> str:
    return datetime.now(VN_TZ).isoformat()


def err_json(message: str, status_code: int = 400) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status_code)


def get_current_user(request: Request):
    uid = request.session.get("user_id")
    if not uid:
        return None
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, username, display_name, email, role, full_name, id_card_number, date_of_birth, gender FROM users WHERE id = ?",
            (uid,),
        ).fetchone()
        return dict(row) if row else None


def sync_expired_tickets(conn):
    now_dt = datetime.now(VN_TZ)
    for row in conn.execute(
        "SELECT id, edit_deadline FROM donation_tickets WHERE status = 'editable' AND edit_deadline IS NOT NULL"
    ).fetchall():
        if datetime.fromisoformat(row["edit_deadline"]) <= now_dt:
            conn.execute(
                "UPDATE donation_tickets SET status = 'locked', locked_at = COALESCE(locked_at, ?) WHERE id = ?",
                (row["edit_deadline"], row["id"]),
            )
    for row in conn.execute(
        "SELECT id, edit_deadline FROM receive_tickets WHERE status = 'editable' AND edit_deadline IS NOT NULL"
    ).fetchall():
        if datetime.fromisoformat(row["edit_deadline"]) <= now_dt:
            conn.execute("UPDATE receive_tickets SET status = 'pending' WHERE id = ?", (row["id"],))
    conn.commit()


# ----------------------------------------------------------------------------
# HTML PAGE ROUTES
# ----------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def index_page(request: Request):
    with get_db() as conn:
        event = dict(conn.execute("SELECT * FROM events LIMIT 1").fetchone())
        ticket_count = conn.execute("SELECT COUNT(*) FROM donation_tickets").fetchone()[0]
        available_qty = conn.execute(
            "SELECT COALESCE(SUM(quantity), 0) FROM warehouse_items WHERE status = 'available'"
        ).fetchone()[0]
        receive_count = conn.execute("SELECT COUNT(*) FROM receive_tickets").fetchone()[0]
        handover_count = conn.execute("SELECT COUNT(*) FROM handovers").fetchone()[0]
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "event": event,
            "categories": DONATION_CATALOG,
            "stats": {
                "tickets": ticket_count,
                "available_qty": available_qty,
                "receives": receive_count,
                "handovers": handover_count,
            },
        },
    )


@app.get("/auth", response_class=HTMLResponse)
def auth_page(request: Request):
    return templates.TemplateResponse(request, "auth.html")


@app.get("/donate", response_class=HTMLResponse)
def donate_page(request: Request):
    return templates.TemplateResponse(request, "donate.html")


@app.get("/recipient", response_class=HTMLResponse)
def recipient_page(request: Request):
    return templates.TemplateResponse(request, "recipient.html")


@app.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request):
    return templates.TemplateResponse(request, "admin.html")


# ----------------------------------------------------------------------------
# AUTH APIs
# ----------------------------------------------------------------------------

@app.get("/api/auth/me")
def api_auth_me(request: Request):
    return {"user": get_current_user(request)}


@app.post("/api/auth/register")
def api_auth_register(payload: RegisterRequest, request: Request):
    username = payload.username.strip()
    display_name = payload.display_name.strip()
    email = payload.email.strip().lower()
    password = payload.password
    role = payload.role

    if not username or not display_name or not email or len(password) < 6:
        return err_json("Vui lòng nhập đầy đủ thông tin và mật khẩu >= 6 ký tự.", 400)
    if role not in ("donor", "recipient", "admin"):
        return err_json("Vui lòng chọn 1 trong 3 quyền hợp lệ.", 400)

    rep = {"full_name": None, "id_card_number": None, "date_of_birth": None, "gender": None}
    if role == "recipient":
        rep["full_name"] = (payload.full_name or "").strip()
        rep["id_card_number"] = (payload.id_card_number or "").strip()
        rep["date_of_birth"] = (payload.date_of_birth or "").strip()
        rep["gender"] = (payload.gender or "").strip()
        if not rep["full_name"] or not rep["id_card_number"] or not rep["date_of_birth"] or rep["gender"] not in ("male", "female", "other"):
            return err_json("Vui lòng nhập đầy đủ Thông tin người đại diện.", 400)
        if not re.match(r"^[0-9]{9}$|^[0-9]{12}$", rep["id_card_number"]):
            return err_json("Số CCCD/CMND phải gồm 9 hoặc 12 chữ số.", 400)

    with get_db() as conn:
        if conn.execute("SELECT 1 FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone():
            return err_json("Username đã tồn tại.", 409)
        if conn.execute("SELECT 1 FROM users WHERE LOWER(email) = ?", (email,)).fetchone():
            return err_json("Email đã được đăng ký.", 409)
        if rep["id_card_number"] and conn.execute("SELECT 1 FROM users WHERE id_card_number = ?", (rep["id_card_number"],)).fetchone():
            return err_json("Số CCCD/CMND đã tồn tại.", 409)

        cur = conn.execute(
            """INSERT INTO users (username, display_name, email, password, role, full_name, id_card_number, date_of_birth, gender, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (username, display_name, email, password, role, rep["full_name"], rep["id_card_number"], rep["date_of_birth"], rep["gender"], now_iso()),
        )
        conn.commit()
        request.session["user_id"] = cur.lastrowid

    return JSONResponse({"user": get_current_user(request)}, status_code=201)


@app.post("/api/auth/login")
def api_auth_login(payload: LoginRequest, request: Request):
    identifier = payload.identifier.strip().lower()
    with get_db() as conn:
        row = conn.execute(
            "SELECT id FROM users WHERE (LOWER(username) = ? OR LOWER(email) = ?) AND password = ?",
            (identifier, identifier, payload.password),
        ).fetchone()
        if not row:
            return err_json("Sai tên đăng nhập/email hoặc mật khẩu.", 401)
        request.session["user_id"] = row["id"]
    return {"user": get_current_user(request)}


@app.post("/api/auth/logout")
def api_auth_logout(request: Request):
    request.session.pop("user_id", None)
    return {"ok": True}


# ----------------------------------------------------------------------------
# CATALOG & WAREHOUSE APIs
# ----------------------------------------------------------------------------

@app.get("/api/catalog")
def api_catalog():
    return {"catalog": DONATION_CATALOG, "sizes": SIZE_OPTIONS, "colors": COLOR_OPTIONS}


@app.get("/api/warehouse/available")
def api_warehouse_available(request: Request):
    user = get_current_user(request)
    if not user or user["role"] not in ("recipient", "admin"):
        return err_json("Chỉ có quyền tư cách khác mới được truy cập", 403)
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM warehouse_items WHERE status = 'available' AND quantity > 0 ORDER BY id DESC"
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


# ----------------------------------------------------------------------------
# DONATIONS API
# ----------------------------------------------------------------------------

def validate_donation_payload(data: dict):
    cat_id = int(data.get("category_id") or 0)
    sub_id = str(data.get("sub_category_id") or "")
    item_name = str(data.get("item_name") or "").strip()
    main, sub, matched = find_catalog_selection(cat_id, sub_id, item_name)
    if not main or not sub or not matched:
        return None, "Vui lòng chọn đúng danh mục và tên món đồ từ danh sách đề xuất chuẩn."

    size_val = None
    if sub["sizeType"] != "none":
        req_size = str(data.get("size") or "").strip()
        if req_size not in SIZE_OPTIONS[sub["sizeType"]]:
            return None, "Vui lòng chọn đúng kích cỡ (size) chuẩn từ danh sách."
        size_val = req_size

    color_val = None
    if sub["hasColor"]:
        req_color = str(data.get("color") or "").strip()
        if req_color not in COLOR_OPTIONS:
            return None, "Vui lòng chọn đúng màu sắc chuẩn từ danh sách."
        color_val = req_color

    return {
        "main": main,
        "sub": sub,
        "item_name": matched,
        "size": size_val,
        "color": color_val,
        "quantity": max(1, int(data.get("declared_quantity") or 1)),
        "condition_note": str(data.get("condition_note") or "").strip() or "Còn tốt",
        "image_url": data.get("image_url") or None,
    }, None


def fetch_tickets_with_items(conn, where_clause="", params=()):
    tickets = [
        dict(r)
        for r in conn.execute(
            f"SELECT * FROM donation_tickets {where_clause} ORDER BY id DESC", params
        ).fetchall()
    ]
    for t in tickets:
        t["items"] = [
            dict(i)
            for i in conn.execute(
                "SELECT * FROM donation_ticket_items WHERE donation_ticket_id = ?", (t["id"],)
            ).fetchall()
        ]
    return tickets


@app.get("/api/donations")
def api_donations_get(request: Request):
    user = get_current_user(request)
    if not user:
        return err_json("Vui lòng đăng nhập", 401)
    if user["role"] not in ("donor", "admin"):
        return err_json("Chỉ có quyền tư cách khác mới được truy cập", 403)
    with get_db() as conn:
        sync_expired_tickets(conn)
        if user["role"] == "donor":
            return {
                "tickets": fetch_tickets_with_items(conn, "WHERE user_id = ?", (user["id"],)),
                "warehouse": [],
            }
        wh = [dict(r) for r in conn.execute("SELECT * FROM warehouse_items ORDER BY id DESC").fetchall()]
        return {"tickets": fetch_tickets_with_items(conn), "warehouse": wh}


@app.post("/api/donations")
def api_donations_post(payload: DonationCreateRequest, request: Request):
    user = get_current_user(request)
    if not user:
        return err_json("Vui lòng đăng nhập", 401)
    if user["role"] not in ("donor", "admin"):
        return err_json("Chỉ tài khoản Người quyên góp hoặc Admin (Full Access) mới được tạo phiếu.", 403)

    data = payload.model_dump()
    validated, err = validate_donation_payload(data)
    if err:
        return err_json(err, 400)

    with get_db() as conn:
        sync_expired_tickets(conn)
        next_id = (conn.execute("SELECT COALESCE(MAX(id), 0) FROM donation_tickets").fetchone()[0]) + 1
        ticket_code = f"DT-202611-{next_id:04d}"
        now = datetime.now(VN_TZ)
        edit_deadline = (now + timedelta(minutes=1)).isoformat()
        delivery = "direct" if payload.delivery_method == "direct" else "post_office"
        qr_payload = json.dumps({"ticket": ticket_code, "eventId": 1})

        cur = conn.execute(
            """INSERT INTO donation_tickets (ticket_code, user_id, donor_username, donor_display_name, event_id, delivery_method, status, edit_deadline, qr_payload, created_at)
               VALUES (?, ?, ?, ?, 1, ?, 'editable', ?, ?, ?)""",
            (ticket_code, user["id"], user["username"], user["display_name"], delivery, edit_deadline, qr_payload, now.isoformat()),
        )
        tid = cur.lastrowid
        conn.execute(
            """INSERT INTO donation_ticket_items (donation_ticket_id, category_id, category_name, item_name, declared_quantity, size, color, condition_note, image_url)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                tid,
                validated["main"]["id"],
                f"{validated['main']['name']} › {validated['sub']['name']}",
                validated["item_name"],
                validated["quantity"],
                validated["size"],
                validated["color"],
                validated["condition_note"],
                validated["image_url"],
            ),
        )
        conn.commit()
        return JSONResponse({"ticket": fetch_tickets_with_items(conn, "WHERE id = ?", (tid,))[0]}, status_code=201)


@app.patch("/api/donations")
def api_donations_patch(payload: DonationPatchRequest, request: Request):
    user = get_current_user(request)
    if not user:
        return err_json("Vui lòng đăng nhập", 401)
    data = payload.model_dump(exclude_unset=True)
    action = payload.action

    with get_db() as conn:
        sync_expired_tickets(conn)

        if action == "scan_qr":
            if user["role"] != "admin":
                return err_json("Chỉ Admin mới được quét QR.", 403)
            code = (payload.ticket_code or "").strip()
            row = conn.execute("SELECT id, status, locked_at FROM donation_tickets WHERE ticket_code = ?", (code,)).fetchone()
            if not row:
                return err_json(f'Không tìm thấy phiếu quyên góp với mã QR "{code}".', 404)
            if row["status"] in ("editable", "locked", "shipping"):
                conn.execute(
                    "UPDATE donation_tickets SET status = 'verifying', locked_at = COALESCE(locked_at, ?) WHERE id = ?",
                    (now_iso(), row["id"]),
                )
                conn.commit()
            return {"ticket": fetch_tickets_with_items(conn, "WHERE id = ?", (row["id"],))[0]}

        tid = payload.id
        t_row = conn.execute("SELECT * FROM donation_tickets WHERE id = ?", (tid,)).fetchone()
        if not t_row:
            return err_json("Không tìm thấy phiếu quyên góp", 404)

        if action == "edit_by_donor":
            if user["role"] != "admin" and (user["role"] != "donor" or t_row["user_id"] != user["id"]):
                return err_json("Bạn không có quyền chỉnh sửa phiếu này", 403)
            if t_row["status"] != "editable":
                return err_json("Phiếu đã khóa hoặc đang xử lý, không thể chỉnh sửa", 400)
            validated, err = validate_donation_payload(data)
            if err:
                return err_json(err, 400)
            delivery = "direct" if payload.delivery_method == "direct" else "post_office"
            conn.execute("UPDATE donation_tickets SET delivery_method = ? WHERE id = ?", (delivery, tid))
            conn.execute(
                """UPDATE donation_ticket_items SET category_id=?, category_name=?, item_name=?, declared_quantity=?, size=?, color=?, condition_note=?, image_url=COALESCE(?, image_url)
                   WHERE donation_ticket_id=?""",
                (
                    validated["main"]["id"],
                    f"{validated['main']['name']} › {validated['sub']['name']}",
                    validated["item_name"],
                    validated["quantity"],
                    validated["size"],
                    validated["color"],
                    validated["condition_note"],
                    validated["image_url"],
                    tid,
                ),
            )
            conn.commit()
            return {"ticket": fetch_tickets_with_items(conn, "WHERE id = ?", (tid,))[0]}

        if user["role"] != "admin":
            return err_json("Chỉ Admin mới được thực hiện thao tác này", 403)

        if action == "reject_ticket":
            if t_row["status"] in ("warehoused", "distributed", "rejected"):
                return err_json("Phiếu này đã nhập kho hoặc đã xử lý xong.", 400)
            reason = (payload.admin_note or "").strip() or "Món đồ không đạt yêu cầu tiếp nhận."
            conn.execute(
                "UPDATE donation_tickets SET status = 'rejected', locked_at = COALESCE(locked_at, ?), admin_note = ? WHERE id = ?",
                (now_iso(), reason, tid),
            )
            conn.execute(
                "UPDATE donation_ticket_items SET verification_status='rejected', reject_reason=?, received_quantity=0, arrival_image_url=COALESCE(?, arrival_image_url) WHERE donation_ticket_id=?",
                (reason, payload.arrival_image_url, tid),
            )
            conn.commit()
            return {"ticket": fetch_tickets_with_items(conn, "WHERE id = ?", (tid,))[0]}

        if action == "verify_and_warehouse":
            if t_row["status"] in ("warehoused", "distributed", "rejected"):
                return err_json("Phiếu này đã nhập kho hoặc đã xử lý xong.", 400)
            item = conn.execute("SELECT * FROM donation_ticket_items WHERE donation_ticket_id = ?", (tid,)).fetchone()
            recv_qty = max(0, int(payload.received_quantity if payload.received_quantity is not None else item["declared_quantity"]))
            v_cat_id = int(payload.verified_category_id or item["category_id"])
            v_sub_id = str(payload.verified_sub_category_id or "")
            v_name = str(payload.verified_item_name or item["item_name"]).strip()
            main, sub, matched = find_catalog_selection(v_cat_id, v_sub_id, v_name)
            v_cat_name = f"{main['name']} › {sub['name']}" if main and sub else item["category_name"]
            v_item_name = matched or v_name
            v_size = data["verified_size"] if "verified_size" in data else item["size"]
            v_color = data["verified_color"] if "verified_color" in data else item["color"]
            v_cond = payload.verified_condition_note or item["condition_note"]
            admin_note = (payload.admin_note or "").strip() or "Đã xác minh đối chiếu tại trụ sở."

            new_status = "rejected" if recv_qty == 0 else "warehoused"
            wh_id = item["warehouse_item_id"]
            if recv_qty > 0 and not wh_id:
                wh_cur = conn.execute(
                    """INSERT INTO warehouse_items (event_id, category_id, category_name, item_name, quantity, size, color, material, condition_note, status, created_at)
                       VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, 'available', ?)""",
                    (v_cat_id, v_cat_name, v_item_name, recv_qty, v_size, v_color, item["material"], v_cond, now_iso()),
                )
                wh_id = wh_cur.lastrowid

            conn.execute(
                "UPDATE donation_tickets SET status=?, locked_at=COALESCE(locked_at, ?), admin_note=? WHERE id=?",
                (new_status, now_iso(), admin_note, tid),
            )
            conn.execute(
                """UPDATE donation_ticket_items
                   SET verified_category_id=?, verified_category_name=?, verified_item_name=?, received_quantity=?, verified_size=?, verified_color=?, verified_condition_note=?, arrival_image_url=COALESCE(?, arrival_image_url), warehouse_item_id=?, verification_status=?
                   WHERE id=?""",
                (
                    v_cat_id, v_cat_name, v_item_name, recv_qty, v_size, v_color, v_cond,
                    payload.arrival_image_url, wh_id,
                    "rejected" if recv_qty == 0 else ("matched" if recv_qty == item["declared_quantity"] else "quantity_mismatch"),
                    item["id"],
                ),
            )
            conn.commit()
            return {"ticket": fetch_tickets_with_items(conn, "WHERE id = ?", (tid,))[0]}

    return err_json("Hành động không hợp lệ", 400)


# ----------------------------------------------------------------------------
# RECEIVE TICKETS & HANDOVERS APIs
# ----------------------------------------------------------------------------

def serialize_receive_ticket(row, creator=None):
    d = dict(row)
    d["circumstance_groups"] = json.loads(d["circumstance_groups"] or "[]")
    d["situation_images"] = json.loads(d["situation_images"] or "[]")
    if creator:
        d["creator_full_name"] = creator["full_name"] or d["recipient_name"]
        d["creator_id_card_number"] = creator["id_card_number"]
        d["creator_date_of_birth"] = creator["date_of_birth"]
        d["creator_gender"] = creator["gender"]
    return d


@app.get("/api/receive-tickets")
def api_receive_tickets_get(request: Request):
    user = get_current_user(request)
    if not user:
        return err_json("Vui lòng đăng nhập", 401)
    if user["role"] not in ("recipient", "admin"):
        return err_json("Chỉ có quyền tư cách khác mới được truy cập", 403)
    with get_db() as conn:
        sync_expired_tickets(conn)
        sql = "SELECT * FROM receive_tickets WHERE user_id = ? ORDER BY id DESC" if user["role"] == "recipient" else "SELECT * FROM receive_tickets ORDER BY id DESC"
        params = (user["id"],) if user["role"] == "recipient" else ()
        rows = conn.execute(sql, params).fetchall()
        result = []
        for r in rows:
            creator = conn.execute(
                "SELECT full_name, id_card_number, date_of_birth, gender FROM users WHERE id = ?",
                (r["user_id"],),
            ).fetchone()
            result.append(serialize_receive_ticket(r, creator))
        return {"receiveTickets": result}


@app.post("/api/receive-tickets")
def api_receive_tickets_post(payload: ReceiveCreateRequest, request: Request):
    user = get_current_user(request)
    if not user:
        return err_json("Vui lòng đăng nhập", 401)
    if user["role"] not in ("recipient", "admin"):
        return err_json("Chỉ Người nhận hoặc Admin (Full Access) mới được tạo phiếu.", 403)

    item_name = payload.item_name.strip()
    desc = payload.circumstance_description.strip()
    if not item_name:
        return err_json("Vui lòng chọn món đồ cần nhận từ kho.", 400)
    if len(desc) < 200:
        return err_json("Mô tả hoàn cảnh phải có tối thiểu 200 ký tự.", 400)

    with get_db() as conn:
        sync_expired_tickets(conn)
        next_id = (conn.execute("SELECT COALESCE(MAX(id), 0) FROM receive_tickets").fetchone()[0]) + 1
        code = f"RT-202611-{next_id:04d}"
        now = datetime.now(VN_TZ)
        deadline = (now + timedelta(minutes=1)).isoformat()
        cur = conn.execute(
            """INSERT INTO receive_tickets (receive_code, user_id, recipient_name, category_id, category_name, sub_category_id, sub_category_name, item_name, size, color, quantity, note, circumstance_groups, circumstance_description, situation_images, intro_video_url, status, edit_deadline, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'editable', ?, ?)""",
            (
                code, user["id"], user["display_name"],
                payload.category_id, payload.category_name,
                payload.sub_category_id, payload.sub_category_name,
                item_name, payload.size or None, payload.color or None,
                max(1, payload.quantity), (payload.note or "").strip() or None,
                json.dumps(payload.circumstance_groups), desc,
                json.dumps(payload.situation_images[:10]),
                (payload.intro_video_url or "").strip() or None,
                deadline, now.isoformat(),
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM receive_tickets WHERE id = ?", (cur.lastrowid,)).fetchone()
        return JSONResponse({"receiveTicket": serialize_receive_ticket(row)}, status_code=201)


@app.patch("/api/receive-tickets")
def api_receive_tickets_patch(payload: ReceivePatchRequest, request: Request):
    user = get_current_user(request)
    if not user:
        return err_json("Vui lòng đăng nhập", 401)
    action = payload.action

    with get_db() as conn:
        sync_expired_tickets(conn)

        if action == "handover_by_qr":
            if user["role"] != "admin":
                return err_json("Chỉ Admin mới được đối chiếu QR xuất kho.", 403)
            code = (payload.receive_code or "").strip()
            rt = conn.execute("SELECT * FROM receive_tickets WHERE receive_code = ?", (code,)).fetchone()
            if not rt:
                return err_json(f'Không tìm thấy phiếu nhận với mã QR "{code}".', 404)
            if rt["status"] == "distributed":
                return err_json(f"Phiếu {rt['receive_code']} đã được trao tay trước đó.", 400)
            if rt["status"] != "approved":
                return err_json(f"Phiếu {rt['receive_code']} chưa ở trạng thái Đã tiếp nhận.", 400)

            wh = conn.execute(
                """SELECT * FROM warehouse_items WHERE status = 'available' AND quantity >= ? AND item_name = ?
                   AND (? IS NULL OR size = ?) AND (? IS NULL OR color = ?) LIMIT 1""",
                (rt["quantity"], rt["item_name"], rt["size"], rt["size"], rt["color"], rt["color"]),
            ).fetchone()
            if not wh:
                wh = conn.execute(
                    "SELECT * FROM warehouse_items WHERE status = 'available' AND quantity >= ? AND item_name = ? LIMIT 1",
                    (rt["quantity"], rt["item_name"]),
                ).fetchone()
            if not wh:
                return err_json(f'Kho không đủ số lượng "{rt["item_name"]}" khả dụng để trao tay.', 400)

            remaining = wh["quantity"] - rt["quantity"]
            note_suffix = f"{wh['condition_note'] + ' • ' if wh['condition_note'] else ''}Đã trao tay ({rt['receive_code']})"
            if remaining <= 0:
                conn.execute(
                    "UPDATE warehouse_items SET quantity = ?, status = 'distributed', condition_note = ? WHERE id = ?",
                    (rt["quantity"], note_suffix, wh["id"]),
                )
            else:
                conn.execute("UPDATE warehouse_items SET quantity = ? WHERE id = ?", (remaining, wh["id"]))
                conn.execute(
                    """INSERT INTO warehouse_items (event_id, category_id, category_name, item_name, quantity, size, color, material, condition_note, status, created_at)
                       VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, 'distributed', ?)""",
                    (wh["category_id"], wh["category_name"], wh["item_name"], rt["quantity"], wh["size"], wh["color"], wh["material"], note_suffix, now_iso()),
                )

            donor_row = conn.execute(
                """SELECT dt.* FROM donation_tickets dt
                   JOIN donation_ticket_items dti ON dti.donation_ticket_id = dt.id
                   WHERE dti.warehouse_item_id = ? LIMIT 1""",
                (wh["id"],),
            ).fetchone()
            if donor_row:
                conn.execute("UPDATE donation_tickets SET status = 'distributed' WHERE id = ?", (donor_row["id"],))

            conn.execute("UPDATE receive_tickets SET status = 'distributed' WHERE id = ?", (rt["id"],))
            conn.execute(
                """INSERT INTO handovers (receive_ticket_id, receive_code, recipient_user_id, recipient_name, donation_ticket_id, donation_ticket_code, donor_user_id, donor_display_name, donor_username, item_name, category_name, size, color, quantity, handed_over_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    rt["id"], rt["receive_code"], rt["user_id"], rt["recipient_name"],
                    donor_row["id"] if donor_row else None,
                    donor_row["ticket_code"] if donor_row else None,
                    donor_row["user_id"] if donor_row else None,
                    donor_row["donor_display_name"] if donor_row else "Nhà hảo tâm ẩn danh",
                    donor_row["donor_username"] if donor_row else "nha_hao_tam",
                    rt["item_name"], f"{rt['category_name']} › {rt['sub_category_name']}",
                    rt["size"], rt["color"], rt["quantity"], now_iso(),
                ),
            )
            conn.commit()
            updated_rt = conn.execute("SELECT * FROM receive_tickets WHERE id = ?", (rt["id"],)).fetchone()
            return {"receiveTicket": serialize_receive_ticket(updated_rt)}

        rt_id = payload.id
        rt = conn.execute("SELECT * FROM receive_tickets WHERE id = ?", (rt_id,)).fetchone()
        if not rt:
            return err_json("Không tìm thấy phiếu nhận quyên góp", 404)

        if action in ("edit_by_recipient", "supplement_by_recipient"):
            if user["role"] != "admin" and (user["role"] != "recipient" or rt["user_id"] != user["id"]):
                return err_json("Bạn không có quyền chỉnh sửa phiếu này", 403)
            if action == "edit_by_recipient" and rt["status"] != "editable":
                return err_json("Phiếu đã hết thời gian chỉnh sửa.", 400)
            if action == "supplement_by_recipient" and rt["status"] != "needs_more_info":
                return err_json("Phiếu này không ở trạng thái Yêu cầu bổ sung.", 400)

            item_name = (payload.item_name or "").strip()
            desc = (payload.circumstance_description or "").strip()
            if not item_name or len(desc) < 200:
                return err_json("Vui lòng chọn món đồ và nhập mô tả hoàn cảnh >= 200 ký tự.", 400)

            new_status = "pending" if action == "supplement_by_recipient" else rt["status"]
            conn.execute(
                """UPDATE receive_tickets
                   SET category_id=?, category_name=?, sub_category_id=?, sub_category_name=?, item_name=?, size=?, color=?, quantity=?, note=?, circumstance_groups=?, circumstance_description=?, situation_images=?, intro_video_url=?, status=?
                   WHERE id=?""",
                (
                    payload.category_id or rt["category_id"],
                    payload.category_name or rt["category_name"],
                    payload.sub_category_id or rt["sub_category_id"],
                    payload.sub_category_name or rt["sub_category_name"],
                    item_name, payload.size or None, payload.color or None,
                    max(1, payload.quantity or 1), (payload.note or "").strip() or None,
                    json.dumps(payload.circumstance_groups or []), desc,
                    json.dumps((payload.situation_images or [])[:10]),
                    (payload.intro_video_url or "").strip() or None,
                    new_status, rt_id,
                ),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM receive_tickets WHERE id = ?", (rt_id,)).fetchone()
            return {"receiveTicket": serialize_receive_ticket(updated)}

        if user["role"] != "admin":
            return err_json("Chỉ Admin mới được xét duyệt phiếu.", 403)
        if payload.status in ("approved", "needs_more_info", "rejected"):
            if rt["status"] != "pending":
                return err_json("Phiếu này đã được xử lý, không thể chọn lại tình trạng.", 400)
            admin_note = (payload.admin_note or "").strip() or rt["admin_note"]
            reject_reason = (payload.reject_reason or "").strip() or rt["reject_reason"]
            conn.execute(
                "UPDATE receive_tickets SET status=?, admin_note=?, reject_reason=? WHERE id=?",
                (payload.status, admin_note, reject_reason, rt_id),
            )
            conn.commit()
        updated = conn.execute("SELECT * FROM receive_tickets WHERE id = ?", (rt_id,)).fetchone()
        return {"receiveTicket": serialize_receive_ticket(updated)}


@app.get("/api/handovers")
def api_handovers(request: Request):
    user = get_current_user(request)
    if not user:
        return err_json("Vui lòng đăng nhập", 401)
    with get_db() as conn:
        if user["role"] == "donor":
            rows = conn.execute("SELECT * FROM handovers WHERE donor_user_id = ? ORDER BY id DESC", (user["id"],)).fetchall()
        elif user["role"] == "recipient":
            rows = conn.execute("SELECT * FROM handovers WHERE recipient_user_id = ? ORDER BY id DESC", (user["id"],)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM handovers ORDER BY id DESC").fetchall()
    return {"handovers": [dict(r) for r in rows]}


# ----------------------------------------------------------------------------
# EXTRA ENDPOINTS: Pillow Upload, SciPy MILP Matching, Groq AI Review
# ----------------------------------------------------------------------------

@app.post("/api/upload-image")
async def api_upload_image(request: Request, file: UploadFile = File(...)):
    user = get_current_user(request)
    if not user:
        return err_json("Vui lòng đăng nhập", 401)
    raw = await file.read()
    try:
        data_url, w, h = optimize_image_bytes(raw)
    except Exception as exc:
        return err_json(f"Ảnh không hợp lệ: {exc}", 400)
    return {"data_url": data_url, "width": w, "height": h}


@app.post("/api/admin/optimize-matching")
def api_admin_optimize_matching(request: Request):
    user = get_current_user(request)
    if not user or user["role"] != "admin":
        return err_json("Chỉ Admin mới được chạy tối ưu ghép nối kho.", 403)
    with get_db() as conn:
        wh = [dict(r) for r in conn.execute("SELECT * FROM warehouse_items WHERE status = 'available'").fetchall()]
        rts = [dict(r) for r in conn.execute("SELECT * FROM receive_tickets WHERE status = 'pending'").fetchall()]
    return optimize_warehouse_matching(wh, rts)


@app.post("/api/ai/review-circumstance")
def api_ai_review_circumstance(payload: AiReviewRequest, request: Request):
    user = get_current_user(request)
    if not user or user["role"] != "admin":
        return err_json("Chỉ Admin mới được sử dụng trợ lý AI xét duyệt.", 403)
    return analyze_circumstance_with_groq(payload.circumstance_description, payload.item_name)


if __name__ == "__main__":
    uvicorn.run(
        "app:app",
        host=os.getenv("APP_HOST", "127.0.0.1"),
        port=int(os.getenv("APP_PORT", "8000")),
        reload=True,
    )
