from typing import Literal, Any
from fastapi import APIRouter
from pydantic import BaseModel, Field, ConfigDict
from app.services.ai_service import parse_donation_or_request

router = APIRouter(prefix="/api/ai", tags=["AI Assistant"])

# Định nghĩa Input & Output chuẩn strict theo Contract V2
class AIParseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["donation", "request"]
    text: str = Field(..., min_length=1, max_length=4000)

class AIParseOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["donation", "request"]
    status: Literal["READY", "NEEDS_CLARIFICATION", "UNAVAILABLE"]
    draft: dict[str, Any] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    message: str

@router.post("/parse", response_model=AIParseOut, status_code=200)
def parse_text_endpoint(payload: AIParseIn):
    result = parse_donation_or_request(mode=payload.mode, text=payload.text)
    return AIParseOut(**result)