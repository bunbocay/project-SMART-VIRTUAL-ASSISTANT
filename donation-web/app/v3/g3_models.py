"""Request bodies owned by G3 (kept out of shared contracts.py)."""
from pydantic import Field
from app.v3.contracts import Model


class WithdrawIn(Model):
    quantity: int = Field(ge=1, le=100000)
    reason: str = Field(min_length=1, max_length=500)


class BlockIn(Model):
    reason: str = Field(min_length=1, max_length=500)
