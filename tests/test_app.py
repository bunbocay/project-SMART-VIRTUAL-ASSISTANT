"""Pytest + httpx/TestClient integration tests for Donation_Web_Python."""

import io
import os
import sys

from PIL import Image
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import app


def test_pages_load():
    with TestClient(app) as client:
        for route in ("/", "/auth", "/donate", "/recipient", "/admin"):
            res = client.get(route)
            assert res.status_code == 200, f"{route} returned {res.status_code}"


def test_donor_create_ticket():
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"identifier": "minhtam_92", "password": "password123"})
        assert login.status_code == 200
        res = client.post(
            "/api/donations",
            json={
                "delivery_method": "post_office",
                "category_id": 1,
                "sub_category_id": "ao",
                "item_name": "Áo thun cộc tay",
                "declared_quantity": 2,
                "size": "M",
                "color": "Đen",
                "condition_note": "Mới",
            },
        )
        assert res.status_code == 201
        assert res.json()["ticket"]["ticket_code"].startswith("DT-")


def test_recipient_create_ticket():
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"identifier": "lothimai", "password": "password123"})
        assert login.status_code == 200
        res = client.post(
            "/api/receive-tickets",
            json={
                "category_id": 1,
                "category_name": "Quần áo",
                "sub_category_id": "ao",
                "sub_category_name": "Áo",
                "item_name": "Áo thun cộc tay",
                "size": "L",
                "color": "Trắng",
                "quantity": 1,
                "circumstance_groups": ["poor_household"],
                "circumstance_description": "Gia đình có hoàn cảnh đặc biệt khó khăn tại vùng cao, rất cần hỗ trợ quần áo ấm cho mùa đông năm nay. " * 3,
            },
        )
        assert res.status_code == 201
        assert res.json()["receiveTicket"]["receive_code"].startswith("RT-")


def test_admin_milp_and_pillow_upload():
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"identifier": "admin_kho", "password": "password123"})
        assert login.status_code == 200

        milp_res = client.post("/api/admin/optimize-matching")
        assert milp_res.status_code == 200
        assert "assignments" in milp_res.json()

        buf = io.BytesIO()
        Image.new("RGB", (64, 64), color=(255, 100, 50)).save(buf, format="PNG")
        buf.seek(0)
        up = client.post("/api/upload-image", files={"file": ("test.png", buf, "image/png")})
        assert up.status_code == 200
        assert up.json()["data_url"].startswith("data:image/jpeg;base64,")
