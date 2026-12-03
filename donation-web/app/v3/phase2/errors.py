"""Phase 2 structured error definitions and localized messages (API_CONTRACT.md)."""
from __future__ import annotations

from typing import Iterable

from app.v3.phase2.contracts import ErrorDetail


class Phase2Error(Exception):
    """Domain/API error rendering {"detail": ErrorDetail} on /api/v3/phase2 routes."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        field_paths: Iterable[str] = (),
    ) -> None:
        self.status_code = int(status_code)
        self.code = str(code)
        self.message = str(message)
        self.field_paths = list(field_paths)
        super().__init__(f"[{self.code}] {self.message}")

    def to_detail(self) -> ErrorDetail:
        return ErrorDetail(
            code=self.code,
            message=self.message,
            field_paths=list(self.field_paths),
        )

    def to_payload(self) -> dict[str, dict]:
        return {"detail": self.to_detail().model_dump()}
