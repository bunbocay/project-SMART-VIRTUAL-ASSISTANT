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
        '{"status": "READY", "draft": {"item_name": "Balo học sinh", "quantity": 10}, "missing_fields": [], "clarification_question": null}'
    )
    res = client.post("/api/ai/parse", json={"mode": "donation", "text": "Tặng 10 cái balo mới"})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "READY"
    assert data["draft"]["quantity"] == 10
    assert data["missing_fields"] == []


@patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key"})
@patch("app.services.ai_service.genai.Client")
def test_ai_parse_recipient_ready(mock_genai_client):
    mock_genai_client.return_value = _mock_gemini_response(
        '{"status": "READY", "draft": {"item_name": "Mì tôm", "quantity": 5}, "missing_fields": [], "clarification_question": null}'
    )
    res = client.post("/api/ai/parse", json={"mode": "request", "text": "Cần xin 5 thùng mì tôm"})
    assert res.status_code == 200
    assert res.json()["status"] == "READY"


@patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key"})
@patch("app.services.ai_service.genai.Client")
def test_ai_parse_missing_fields_sync(mock_genai_client):
    # Giả lập Gemini trả nhầm READY dù missing_fields vẫn còn dữ liệu
    mock_genai_client.return_value = _mock_gemini_response(
        '{"status": "READY", "draft": {"item_name": "Áo khoác", "quantity": null}, "missing_fields": ["quantity"], "clarification_question": null}'
    )
    res = client.post("/api/ai/parse", json={"mode": "donation", "text": "Mình muốn tặng ít áo khoác"})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "NEEDS_CLARIFICATION"
    assert "quantity" in data["missing_fields"]
    assert data["message"] is not None


@patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key"})
@patch("app.services.ai_service.genai.Client")
def test_ai_parse_malformed_gemini_json_no_500(mock_genai_client):
    # Giả lập phản hồi sai cấu trúc/enum để đảm bảo không dính HTTP 500
    mock_genai_client.return_value = _mock_gemini_response(
        '{"status": "INVALID_ENUM", "draft": {"item_name": "Sách"}, "missing_fields": null}'
    )
    res = client.post("/api/ai/parse", json={"mode": "donation", "text": "Tặng sách cũ"})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "NEEDS_CLARIFICATION"
    assert isinstance(data["missing_fields"], list)


@patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key"})
@patch("app.services.ai_service.genai.Client")
def test_ai_parse_gemini_exception_fallback(mock_genai_client):
    mock_genai_client.return_value.models.generate_content.side_effect = RuntimeError("API Quota Exceeded")
    res = client.post("/api/ai/parse", json={"mode": "donation", "text": "Tặng gạo"})
    assert res.status_code == 200
    assert res.json()["status"] == "UNAVAILABLE"


@patch.dict("os.environ", {"GEMINI_API_KEY": ""})
def test_ai_parse_no_api_key_fallback():
    res = client.post("/api/ai/parse", json={"mode": "donation", "text": "Tặng sữa"})
    assert res.status_code == 200
    assert res.json()["status"] == "UNAVAILABLE"