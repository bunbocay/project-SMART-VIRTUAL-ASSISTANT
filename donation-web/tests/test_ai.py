from fastapi.testclient import TestClient
from main import app  # Hoặc import app từ file khởi chạy chính của dự án

client = TestClient(app)

def test_ai_parse_donation_endpoint():
    # Test ca dữ liệu quyên góp tự nhiên
    payload = {
        "mode": "donation",
        "text": "Bên mình có khoảng 10 cái balo mới tinh muốn gửi tặng"
    }
    response = client.post("/api/ai/parse", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["mode"] == "donation"
    assert data["status"] in ["READY", "NEEDS_CLARIFICATION", "UNAVAILABLE"]
    assert "draft" in data
    assert "missing_fields" in data