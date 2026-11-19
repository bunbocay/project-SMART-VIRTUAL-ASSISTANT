from fastapi import APIRouter
from app.common.contracts import AIParseIn, AIParseOut
from app.services.ai_service import parse_natural_text

router = APIRouter(prefix="/api/ai", tags=["AI Assistant"])


@router.post("/parse", response_model=AIParseOut, status_code=200)
async def parse_text_endpoint(payload: AIParseIn) -> AIParseOut:
    return await parse_natural_text(mode=payload.mode, text=payload.text)