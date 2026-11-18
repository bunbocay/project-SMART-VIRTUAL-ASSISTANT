import json
import os
from typing import Any
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import ValidationError
from app.common.contracts import AIParseOut

load_dotenv()

DEFAULT_MODEL = "gemini-2.5-flash"

SYSTEM_PROMPT = """
Bạn là trợ lý phân tích dữ liệu quyên góp và nhu cầu cứu trợ.
Hãy trích xuất thông tin từ văn bản tiếng Việt sang JSON theo đúng cấu trúc sau:
{
  "status": "READY" | "NEEDS_CLARIFICATION" | "UNAVAILABLE",
  "draft": {
    "item_name": string | null,
    "quantity": integer | null,
    "unit": string | null,
    "category": string | null,
    "condition": string | null,
    "location": string | null,
    "contact": string | null,
    "notes": string | null
  },
  "missing_fields": ["danh sách các trường bắt buộc còn thiếu như item_name, quantity"],
  "clarification_question": string | null
}
Quy tắc:
- Nếu thiếu bất kỳ trường bắt buộc nào (item_name, quantity) hoặc quantity không hợp lệ, đặt status là "NEEDS_CLARIFICATION", liệt kê tên trường vào missing_fields và đặt câu hỏi ngắn gọn bằng tiếng Việt trong clarification_question.
- Nếu đủ thông tin, đặt status là "READY", missing_fields là [] và clarification_question là null.
- Chỉ trả về JSON hợp lệ, không kèm markdown.
"""


def _fallback_unavailable(mode: str, message: str = "Dịch vụ AI tạm thời không khả dụng.") -> AIParseOut:
    return AIParseOut(
        mode=mode,
        status="UNAVAILABLE",
        draft={},
        missing_fields=[],
        message=message,
    )


def _normalize_and_validate(mode: str, raw_data: Any) -> AIParseOut:
    if not isinstance(raw_data, dict):
        return _fallback_unavailable(mode)

    valid_statuses = {"READY", "NEEDS_CLARIFICATION", "UNAVAILABLE"}
    status = raw_data.get("status")
    if status not in valid_statuses:
        status = "NEEDS_CLARIFICATION"

    raw_missing = raw_data.get("missing_fields")
    missing_fields = [str(x) for x in raw_missing] if isinstance(raw_missing, list) else []

    draft = raw_data.get("draft")
    if not isinstance(draft, dict):
        draft = {}

    item_name = draft.get("item_name")
    quantity = draft.get("quantity")

    if not item_name or not str(item_name).strip():
        if "item_name" not in missing_fields:
            missing_fields.append("item_name")

    if not isinstance(quantity, int) or quantity <= 0:
        if "quantity" not in missing_fields:
            missing_fields.append("quantity")

    if missing_fields and status == "READY":
        status = "NEEDS_CLARIFICATION"

    clarification_question = raw_data.get("clarification_question") or raw_data.get("message")
    if status == "NEEDS_CLARIFICATION" and not clarification_question:
        clarification_question = f"Vui lòng bổ sung thêm thông tin: {', '.join(missing_fields)}."
    elif status == "READY":
        clarification_question = ""

    normalized_payload = {
        "mode": mode,
        "status": status,
        "draft": draft if status != "UNAVAILABLE" else {},
        "missing_fields": missing_fields,
        "message": clarification_question,
    }

    try:
        return AIParseOut.model_validate(normalized_payload)
    except ValidationError:
        return _fallback_unavailable(mode)


async def parse_natural_text(mode: str, text: str) -> AIParseOut:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return _fallback_unavailable(mode, "Chưa cấu hình GEMINI_API_KEY.")

    model_name = os.getenv("AI_MODEL", "").strip() or DEFAULT_MODEL

    try:
        client = genai.Client(api_key=api_key)
        prompt = f"Mode: {mode}\nVăn bản đầu vào: {text}"

        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )

        if not response or not response.text:
            return _fallback_unavailable(mode)

        parsed_json = json.loads(response.text)
        return _normalize_and_validate(mode, parsed_json)

    except Exception:
        return _fallback_unavailable(mode)