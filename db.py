import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "database", "donation.db")
SCHEMA_PATH = os.path.join(BASE_DIR, "database", "schema.sql")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with get_db() as conn:
        with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
            conn.executescript(f.read())

        user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if user_count == 0:
            seed_all(conn)
        conn.commit()


def seed_all(conn: sqlite3.Connection):
    now = datetime.now(timezone(timedelta(hours=7)))
    one_min_later = (now + timedelta(minutes=1)).isoformat()
    past = (now - timedelta(days=2)).isoformat()

    # Users (3 roles)
    conn.executemany(
        """INSERT INTO users (id, username, display_name, email, password, role, full_name, id_card_number, date_of_birth, gender, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (101, "minhtam_92", "Nguyễn Minh Tâm", "minhtam92@gmail.com", "password123", "donor", None, None, None, None, past),
            (201, "lothimai", "Lò Thị Mai", "lothimai@gmail.com", "password123", "recipient", "Lò Thị Mai", "014188001234", "1988-05-14", "female", past),
            (1, "admin_kho", "Quản trị viên Kho", "admin@tamlongvang.vn", "password123", "admin", None, None, None, None, past),
        ],
    )

    # Event
    conn.execute(
        """INSERT INTO events (id, name, description, donation_start_at, donation_end_at, return_start_at, return_end_at, request_start_at, request_end_at, distribution_date, max_request_tickets_per_user, max_items_per_ticket)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            1,
            "Chương trình Từ thiện Cuối Năm 2026 — Áo Ấm & Học Bổng Vùng Cao",
            "Chiến dịch quyên góp tập trung theo mô hình sự kiện: tiếp nhận hiện vật, kiểm kê chốt kho minh bạch trước khi mở cổng đăng ký nhận và trao tay vào ngày 31/12.",
            "2026-10-01T00:00:00+07:00",
            "2026-12-05T23:59:59+07:00",
            "2026-12-06T00:00:00+07:00",
            "2026-12-12T23:59:59+07:00",
            "2026-12-15T00:00:00+07:00",
            "2026-12-27T23:59:59+07:00",
            "2026-12-31T08:00:00+07:00",
            2,
            5,
        ),
    )

    # Warehouse items (8 batches covering all 5 categories & statuses)
    conn.executemany(
        """INSERT INTO warehouse_items (id, event_id, category_id, category_name, item_name, quantity, size, color, material, condition_note, status, created_at)
           VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (1, 1, "Quần áo › Áo", "Áo thun cộc tay", 8, "L", "Trắng", "Cotton 100%", "Mới nguyên tem", "available", past),
            (2, 1, "Quần áo › Áo", "Áo len", 12, "M", "Nâu", "Len dệt kim", "Đã giặt sạch, còn rất mới", "available", past),
            (3, 2, "Balo và dụng cụ học tập › Balo và túi", "Balo học sinh THCS", 10, None, "Xanh dương", "Vải dù chống thấm", "Mới 100%", "available", past),
            (4, 2, "Balo và dụng cụ học tập › Dụng cụ học tập", "Vở viết (ô ly)", 50, None, None, "Giấy trắng 96 trang", "Mới nguyên lốc", "available", past),
            (5, 3, "Giày dép › Giày", "Giày bata", 6, "37", "Trắng", "Vải bố + Đế cao su", "Mới 95%", "available", past),
            (6, 4, "Chăn màn và đồ gia dụng › Chăn màn", "Chăn bông", 5, "1m8 x 2m", "Vàng", "Cotton chần bông", "Mới nguyên túi • Đã trao tay (RT-202611-0006)", "distributed", past),
            (7, 5, "Nhu yếu phẩm đóng gói › Lương thực khô", "Gạo", 20, None, None, "Đóng bao 5kg", "Gạo mới, còn hạn sử dụng 12 tháng", "available", past),
            (8, 4, "Chăn màn và đồ gia dụng › Đồ gia dụng", "Nồi cơm điện", 3, None, None, "Hợp kim chống dính", "Tạm giữ kiểm tra an toàn điện", "temporarily_held", past),
        ],
    )

    # Donation tickets (all 6 statuses for minhtam_92)
    conn.executemany(
        """INSERT INTO donation_tickets (id, ticket_code, user_id, donor_username, donor_display_name, event_id, delivery_method, status, edit_deadline, locked_at, qr_payload, admin_note, created_at)
           VALUES (?, ?, 101, 'minhtam_92', 'Nguyễn Minh Tâm', 1, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (1, "DT-202611-0001", "post_office", "editable", one_min_later, None, json.dumps({"ticket": "DT-202611-0001", "eventId": 1}), None, now.isoformat()),
            (2, "DT-202611-0002", "direct", "locked", past, past, json.dumps({"ticket": "DT-202611-0002", "eventId": 1}), None, past),
            (3, "DT-202611-0003", "post_office", "verifying", past, past, json.dumps({"ticket": "DT-202611-0003", "eventId": 1}), "Đang kiểm đếm thực tế tại trụ sở.", past),
            (4, "DT-202611-0004", "post_office", "warehoused", past, past, json.dumps({"ticket": "DT-202611-0004", "eventId": 1}), "Đã kiểm đếm lại số lượng (8 chiếc) và size thực tế (L).", past),
            (5, "DT-202611-0005", "direct", "rejected", past, past, json.dumps({"ticket": "DT-202611-0005", "eventId": 1}), "Giày bị bong đế nặng, không đủ tiêu chuẩn trao tặng.", past),
            (6, "DT-202611-0006", "post_office", "distributed", past, past, json.dumps({"ticket": "DT-202611-0006", "eventId": 1}), "Đã kiểm đếm đủ 5 chăn bông và trao tay thành công.", past),
        ],
    )

    conn.executemany(
        """INSERT INTO donation_ticket_items (id, donation_ticket_id, category_id, category_name, verified_category_id, verified_category_name, item_name, verified_item_name, declared_quantity, received_quantity, size, verified_size, color, verified_color, material, condition_note, verified_condition_note, verification_status, reject_reason, warehouse_item_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (11, 1, 1, "Quần áo › Áo", None, None, "Áo phao", None, 4, None, "L", None, "Xanh navy", None, "Vải dù lót bông", "Mới 95%, đã giặt sạch", None, "pending", None, None),
            (21, 2, 1, "Quần áo › Quần", None, None, "Quần kaki", None, 3, None, "M", None, "Đen", None, "Kaki cotton", "Còn mới, không sờn rách", None, "pending", None, None),
            (31, 3, 2, "Balo và dụng cụ học tập › Balo và túi", None, None, "Balo học sinh tiểu học", None, 5, 4, None, None, "Đỏ", None, "Vải canvas chống thấm", "Mới 100%", None, "quantity_mismatch", None, None),
            (41, 4, 1, "Quần áo › Áo", 1, "Quần áo › Áo", "Áo thun cộc tay", "Áo thun cộc tay", 10, 8, "M", "L", "Trắng", "Trắng", "Cotton 100%", "Mới nguyên tem", "Mới nguyên tem", "quantity_mismatch", None, 1),
            (51, 5, 3, "Giày dép › Giày", None, None, "Giày thể thao", None, 2, 0, "38", None, "Đen", None, "Vải lưới", "Đã qua sử dụng", None, "rejected", "Giày bị bong đế nặng, không đủ tiêu chuẩn trao tặng.", None),
            (61, 6, 4, "Chăn màn và đồ gia dụng › Chăn màn", 4, "Chăn màn và đồ gia dụng › Chăn màn", "Chăn bông", "Chăn bông", 5, 5, "1m8 x 2m", "1m8 x 2m", "Vàng", "Vàng", "Cotton chần bông", "Mới nguyên túi", "Mới nguyên túi", "matched", None, 6),
        ],
    )

    # Receive tickets (all 6 statuses for lothimai)
    conn.executemany(
        """INSERT INTO receive_tickets (id, receive_code, user_id, recipient_name, category_id, category_name, sub_category_id, sub_category_name, item_name, size, color, quantity, note, circumstance_groups, circumstance_description, situation_images, intro_video_url, status, edit_deadline, reject_reason, admin_note, created_at)
           VALUES (?, ?, 201, 'Lò Thị Mai', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', NULL, ?, ?, ?, ?, ?)""",
        [
            (1, "RT-202611-0001", 1, "Quần áo", "ao", "Áo", "Áo len", "M", "Nâu", 2, "Xin cho 2 cháu lớn mặc đi học mùa đông", json.dumps(["poor_household", "poor_student"]), "Gia đình thuộc diện hộ nghèo vùng cao, nhà có 3 con nhỏ đang đi học tiểu học và THCS. Thời tiết vùng núi bắt đầu rét đậm nhưng các cháu chưa có đủ áo len ấm để đến trường vào buổi sáng sớm.", "editable", one_min_later, None, None, now.isoformat()),
            (2, "RT-202611-0002", 2, "Balo và dụng cụ học tập", "balo_tui", "Balo và túi", "Balo học sinh THCS", None, "Xanh dương", 2, "Cần balo đựng sách vở cho 2 bé", json.dumps(["poor_student"]), "Sau đợt mưa lũ tháng 9 vừa qua, toàn bộ cặp sách và vở viết của hai cháu bị ướt hỏng hoàn toàn. Gia đình làm nương rẫy thu nhập bấp bênh nên chưa có điều kiện mua balo mới cho năm học.", "pending", past, None, None, past),
            (3, "RT-202611-0003", 5, "Nhu yếu phẩm đóng gói", "luong_thuc_kho", "Lương thực khô", "Gạo", None, None, 4, "Xin 4 bao gạo (20kg) cho gia đình 5 người", json.dumps(["poor_household", "natural_disaster"]), "Ruộng bậc thang bị sạt lở sau mưa bão khiến vụ mùa năm nay thất thu nặng. Gia đình có 5 nhân khẩu gồm ông bà lớn tuổi và 3 cháu nhỏ đang rất cần lương thực dự trữ trong tháng giáp hạt.", "needs_more_info", past, None, "Vui lòng bổ sung thêm hình ảnh thực tế nơi ở và xác nhận số nhân khẩu.", past),
            (4, "RT-202611-0004", 1, "Quần áo", "ao", "Áo", "Áo thun cộc tay", "L", "Trắng", 3, "Mặc lót bên trong áo ấm cho các cháu", json.dumps(["poor_household"]), "Gia đình thuộc hộ nghèo đặc biệt khó khăn tại xã Co Mạ, thiếu quần áo mặc hàng ngày cho các thành viên. Mong nhận được áo thun sạch sẽ để các cháu mặc đi học và sinh hoạt.", "approved", past, None, None, past),
            (5, "RT-202611-0005", 3, "Giày dép", "giay", "Giày", "Giày bata", "37", "Trắng", 10, "Đăng ký 10 đôi cho cả xóm", json.dumps(["poor_student"]), "Đường đến điểm trường bản xa hơn 4km đường đất dốc, các em nhỏ thường đi dép lê bị trơn trượt vào mùa mưa. Gia đình xin đăng ký giúp cho cả nhóm học sinh trong bản.", "rejected", past, "Số lượng yêu cầu (10 đôi) vượt quá tồn kho hiện tại và giới hạn mỗi phiếu.", None, past),
            (6, "RT-202611-0006", 4, "Chăn màn và đồ gia dụng", "chan_man", "Chăn màn", "Chăn bông", "1m8 x 2m", "Vàng", 5, "Cảm ơn ban tổ chức và nhà hảo tâm đã hỗ trợ chăn ấm.", json.dumps(["poor_household"]), "Mùa đông vùng cao nhiệt độ xuống dưới 8 độ C nhưng nhà chỉ có 1 chiếc chăn mỏng đã rách. Gia đình rất cần chăn bông ấm cho ông bà và các cháu nhỏ tránh rét.", "distributed", past, None, None, past),
        ],
    )

    # Handovers (Tấm lòng vàng)
    conn.execute(
        """INSERT INTO handovers (id, receive_ticket_id, receive_code, recipient_user_id, recipient_name, donation_ticket_id, donation_ticket_code, donor_user_id, donor_display_name, donor_username, item_name, category_name, size, color, quantity, handed_over_at)
           VALUES (1, 6, 'RT-202611-0006', 201, 'Lò Thị Mai', 6, 'DT-202611-0006', 101, 'Nguyễn Minh Tâm', 'minhtam_92', 'Chăn bông', 'Chăn màn và đồ gia dụng › Chăn màn', '1m8 x 2m', 'Vàng', 5, ?)""",
        (past,),
    )
