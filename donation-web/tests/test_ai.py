from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def _mock_gemini_response(json_text: str):
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.text = json_text
    mock_client.models.generate_content.return_value = mock_response
    return mock_client


@patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key", "AI_MODEL": ""})
@patch("app.services.ai_service.genai.Client")
def test_ai_parse_donor_ready(mock_genai_client):
    mock_genai_client.return_value = _mock_gemini_response(
        '{"status": "READY", "draft": {"donor_name": "Nguyễn Văn An", "lines": [{"name": "Balo", "category": "SCHOOL_SUPPLIES", "quantity": 10, "condition": "GOOD", "expiry_date": null}]}, "missing_fields": [], "message": ""}'
    )
    res = client.post("/api/ai/parse", json={"mode": "donation", "text": "Tôi tên An, tặng 10 cái balo"})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "READY"
    assert data["draft"]["donor_name"] == "Nguyễn Văn An"


@patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key"})
@patch("app.services.ai_service.genai.Client")
def test_ai_parse_recipient_ready(mock_genai_client):
    mock_genai_client.return_value = _mock_gemini_response(
        '{"status": "READY", "draft": {"recipient_name": "Trần Bình", "organization": "Mái ấm", "lines": [{"name": "Mì tôm", "category": "PACKAGED_FOOD", "quantity": 5, "min_condition": "GOOD"}]}, "missing_fields": [], "message": ""}'
    )
    res = client.post("/api/ai/parse", json={"mode": "request", "text": "Cần xin 5 thùng mì tôm"})
    assert res.status_code == 200
    assert res.json()["status"] == "READY"


@patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key"})
@patch("app.services.ai_service.genai.Client")
def test_ai_parse_missing_fields_pydantic_caught(mock_genai_client):
    mock_genai_client.return_value = _mock_gemini_response(
        '{"status": "READY", "draft": {"donor_name": "", "lines": [{"name": "Áo", "category": "CLOTHING", "quantity": 0, "condition": "GOOD"}]}, "missing_fields": [], "message": ""}'
    )
    res = client.post("/api/ai/parse", json={"mode": "donation", "text": "Tặng áo"})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "NEEDS_CLARIFICATION"


@patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key"})
@patch("app.services.ai_service.genai.Client")
def test_ai_parse_malformed_json_fallback_unavailable(mock_genai_client):
    mock_genai_client.return_value = _mock_gemini_response("NOT_A_VALID_JSON_STRING")
    res = client.post("/api/ai/parse", json={"mode": "donation", "text": "Tặng sách"})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "UNAVAILABLE"


@patch.dict("os.environ", {"GEMINI_API_KEY": ""})
def test_ai_parse_no_api_key_returns_unavailable():
    res = client.post("/api/ai/parse", json={"mode": "donation", "text": "Tặng gạo"})
    assert res.status_code == 200
    assert data["status"] == "UNAVAILABLE" if 'data' in locals() else res.json()["status"] == "UNAVAILABLE"


def test_ai_parse_invalid_payload_422():
    res = client.post("/api/ai/parse", json={"mode": "invalid_mode", "text": ""})
    assert res.status_code == 422