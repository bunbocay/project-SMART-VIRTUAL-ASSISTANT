import os
import json
from google import genai
from google.genai import types
from dotenv import load_dotenv
from pydantic import ValidationError

# Import các model chuẩn từ contracts.py của nhóm
from app.common.contracts import DonationIn, RequestIn

load_dotenv()

API_KEY = os.getenv("GEMINI_API_KEY")
MODEL_NAME = os.getenv("AI_MODEL", "gemini-2.5-flash")

def parse_donation_or_request(mode: str, text: str) -> dict:
    """
    Gọi Gemini AI để bóc tách văn bản tiếng Việt tự nhiên thành bản nháp chuẩn schema V2.
    """
    if not API_KEY:
        return {
            "mode": mode,
            "status": "UNAVAILABLE",
            "draft": {},
            "missing_fields": [],
            "message": "API Key chưa được cấu hình, vui lòng chuyển sang nhập tay."
        }

    try:
        client = genai.Client(api_key=API_KEY)

        system_instruction = f"""
        Bạn là hệ thống AI Data Extraction chuyên nghiệp cho ứng dụng hỗ trợ phân bổ đồ quyên góp từ thiện.
        Nhiệm vụ của bạn là phân tích đoạn văn bản tiếng Việt của người dùng thuộc chế độ (mode): '{mode}'.
        
        Quy tắc bắt buộc:
        - KHÔNG tự suy đoán số lượng, tên người đại diện, hoặc tình trạng nếu văn bản không đề cập rõ.
        - Nếu chế độ là 'donation', draft cần có cấu trúc: donor_name (string), lines (list gồm name, category [SCHOOL_SUPPLIES, CLOTHING, PACKAGED_FOOD, BEVERAGE, OTHER], quantity [số nguyên > 0], condition [GOOD, USABLE, NEEDS_REVIEW, UNUSABLE], expiry_date [YYYY-MM-DD hoặc null]).
        - Nếu chế độ là 'request', draft cần có cấu trúc: recipient_name (string), organization (string), lines (list gồm name, category, quantity [số nguyên > 0], min_condition [GOOD, USABLE]).
        - Xác định status:
          + 'READY': Nếu thông tin đầy đủ, hợp lệ, không thiếu các trường cốt lõi.
          + 'NEEDS_CLARIFICATION': Nếu thiếu thông tin quan trọng hoặc có trường cần làm rõ. Liệt kê rõ các đường dẫn trường thiếu vào mảng `missing_fields` (ví dụ: ["recipient_name", "lines.1.min_condition"], index dòng tính từ 0).
        - Trả về kết quả hoàn toàn bằng định dạng JSON thuần túy theo schema cấu trúc sau, không kèm markdown hay giải thích thừa:
        {{
            "mode": "{mode}",
            "status": "READY hoặc NEEDS_CLARIFICATION",
            "draft": {{ ... }},
            "missing_fields": [ ... ],
            "message": "Thông báo ngắn gọn bằng tiếng Việt cho người dùng."
        }}
        """

        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=text,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )

        result_data = json.loads(response.text)
        result_data["mode"] = mode  # Đảm bảo giữ đúng mode đầu vào

        # Kiểm tra chéo bằng Pydantic nếu AI tự tin báo READY (bắt buộc theo Contract V2)
        if result_data.get("status") == "READY":
            draft = result_data.get("draft", {})
            try:
                if mode == "donation":
                    DonationIn.model_validate(draft)
                elif mode == "request":
                    RequestIn.model_validate(draft)
            except ValidationError as ve:
                # Nếu AI bịa/thiếu trường mà vẫn báo READY -> Hạ xuống NEEDS_CLARIFICATION
                missing = [
                    ".".join(str(loc) for loc in err["loc"])
                    for err in ve.errors()
                ]
                result_data["status"] = "NEEDS_CLARIFICATION"
                result_data["missing_fields"] = list(set(result_data.get("missing_fields", []) + missing))
                result_data["message"] = "Bản nháp vẫn còn thiếu hoặc sai định dạng một số trường, vui lòng kiểm tra lại."

        return result_data

    except Exception:
        # Không để lộ chi tiết traceback hay key nhạy cảm ra ngoài theo quy ước 500/200
        return {
            "mode": mode,
            "status": "UNAVAILABLE",
            "draft": {},
            "missing_fields": [],
            "message": "Dịch vụ AI tạm thời không khả dụng, vui lòng chuyển sang nhập tay."
        }