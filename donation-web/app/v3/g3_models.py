"""Request bodies owned by G3 (kept out of shared contracts.py)."""
from typing import Annotated
from pydantic import Field, StringConstraints
from app.v3.contracts import Model

# R2-05: whitespace-only or newline-only reasons are rejected (422) and stored trimmed.
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class WithdrawIn(Model):
    quantity: int = Field(ge=1, le=100000)
    reason: Reason


class BlockIn(Model):
    reason: Reason
