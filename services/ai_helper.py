"""Optional Groq AI assistant for summarizing recipient circumstances."""

from __future__ import annotations

import os
from groq import Groq


def analyze_circumstance_with_groq(description: str, item_name: str) -> dict[str, str]:
    """Summarize and assess urgency of a receive ticket using Groq if GROQ_API_KEY is set."""
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        return {
            "provider": "fallback",
            "summary": f"Chưa cấu hình GROQ_API_KEY trong .env. Món đồ đề xuất: {item_name} ({len(description)} ký tự mô tả).",
        }

    model = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")
    client = Groq(api_key=api_key)
    chat = client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "system",
                "content": "Bạn là trợ lý xét duyệt phiếu nhận từ thiện. Hãy tóm tắt ngắn gọn (2-3 câu tiếng Việt) hoàn cảnh và mức độ ưu tiên.",
            },
            {
                "role": "user",
                "content": f"Món đồ cần nhận: {item_name}\nMô tả hoàn cảnh:\n{description}",
            },
        ],
        temperature=0.3,
        max_tokens=220,
    )
    return {
        "provider": "groq",
        "summary": (chat.choices[0].message.content or "").strip(),
    }
