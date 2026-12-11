"""V2 draft shared data contract. Use imports rather than independent enums."""
import re
import unicodedata
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo
from pydantic import BaseModel, ConfigDict, Field, field_validator

Category = Literal['SCHOOL_SUPPLIES','CLOTHING','PACKAGED_FOOD','BEVERAGE','OTHER']
Condition = Literal['GOOD','USABLE','NEEDS_REVIEW','UNUSABLE']
MinCondition = Literal['GOOD','USABLE']
Status = Literal['AVAILABLE','BLOCKED']
Fulfillment = Literal['PENDING','UNFULFILLED','PARTIAL','FULFILLED']
# Preserve all five categories from completed-all, including food and other.
MVP_CATEGORIES = frozenset({'SCHOOL_SUPPLIES','CLOTHING','PACKAGED_FOOD','BEVERAGE','OTHER'})
FOOD_CATEGORIES = frozenset({'PACKAGED_FOOD','BEVERAGE'})


def normalize_name(value: str) -> str:
    """For matching, not for changing the display name; accents are retained."""
    return ' '.join(unicodedata.normalize('NFC', value).split()).casefold()


def validate_text(value: str, limit: int = 100) -> str:
    value = ' '.join(unicodedata.normalize('NFC', value).split())
    if not 1 <= len(value) <= limit:
        raise ValueError(f'Text must have 1..{limit} characters')
    return value


def validate_date(value: str | None) -> str | None:
    if value is not None:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            raise ValueError('Expected YYYY-MM-DD')
        date.fromisoformat(value)
    return value


def vietnam_today() -> date:
    return datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).date()


def derive_item_status(category: Category, condition: Condition, expiry_date: str | None,
                       *, as_of: date | None = None) -> Status:
    """Donor intake policy; condition is self-reported, not physically verified."""
    validate_date(expiry_date)
    day = as_of or vietnam_today()
    if condition not in ('GOOD','USABLE'):
        return 'BLOCKED'
    if category in FOOD_CATEGORIES and (expiry_date is None or date.fromisoformat(expiry_date) < day):
        return 'BLOCKED'
    return 'AVAILABLE'


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class DonationLineIn(StrictModel):
    name: str
    category: Category
    quantity: int = Field(gt=0)
    condition: Condition
    expiry_date: str | None = None

    @field_validator('name')
    @classmethod
    def clean_name(cls, v):
        return validate_text(v)

    @field_validator('expiry_date')
    @classmethod
    def clean_date(cls, v):
        return validate_date(v)


class DonationIn(StrictModel):
    donor_name: str
    lines: list[DonationLineIn] = Field(min_length=1)

    @field_validator('donor_name')
    @classmethod
    def clean_name(cls, v):
        return validate_text(v)


class RequestLineIn(StrictModel):
    name: str
    category: Category
    quantity: int = Field(gt=0)
    min_condition: MinCondition

    @field_validator('name')
    @classmethod
    def clean_name(cls, v):
        return validate_text(v)


class RequestIn(StrictModel):
    recipient_name: str
    organization: str
    lines: list[RequestLineIn] = Field(min_length=1)

    @field_validator('recipient_name')
    @classmethod
    def clean_name(cls, v):
        return validate_text(v)

    @field_validator('organization')
    @classmethod
    def clean_org(cls, v):
        return validate_text(v, 150)


class InventoryLot(StrictModel):
    item_id: int = Field(gt=0)
    name: str
    category: Category
    quantity: int = Field(ge=0)  # total, not net of current proposal
    condition: Condition
    status: Status
    is_active: int = Field(ge=0, le=1)
    expiry_date: str | None = None


def is_allocatable_lot(item: InventoryLot, *, as_of: date) -> bool:
    """Supply eligibility only; matching and FCFS are Danh's own module.
    `as_of` is fixed for the run (Vietnam local date). Never trust stored AVAILABLE alone.
    Food/drink require a valid date >= as_of; non-food retains legacy expiry semantics.
    """
    if (item.category not in MVP_CATEGORIES or item.is_active != 1
            or item.status != 'AVAILABLE' or item.quantity <= 0
            or item.condition not in ('GOOD', 'USABLE')):
        return False
    if item.category in FOOD_CATEGORIES:
        if item.expiry_date is None:
            return False
        try:
            validate_date(item.expiry_date)
            return date.fromisoformat(item.expiry_date) >= as_of
        except (ValueError, TypeError):
            return False
    return True


class DemandLine(StrictModel):
    request_id: int = Field(gt=0)
    request_line_id: int = Field(gt=0)
    line_order: int = Field(gt=0)
    accepted_at: str  # SQLite UTC YYYY-MM-DD HH:MM:SS[.fff]
    name: str
    category: Category
    quantity: int = Field(gt=0)
    min_condition: MinCondition


class AllocationInput(StrictModel):
    items: list[InventoryLot]
    requests: list[DemandLine]


class AllocationLineOut(StrictModel):
    item_id: int = Field(gt=0)
    request_line_id: int = Field(gt=0)
    allocated_quantity: int = Field(gt=0)


class AllocationRunIn(StrictModel):
    algorithm: Literal['FCFS'] = 'FCFS'


class AllocationOutput(StrictModel):
    lines: list[AllocationLineOut]


class AIParseIn(StrictModel):
    mode: Literal['donation','request']
    text: str = Field(min_length=1, max_length=4000)


class AIParseOut(StrictModel):
    mode: Literal['donation','request']
    status: Literal['READY','NEEDS_CLARIFICATION','UNAVAILABLE']
    # Partial suggestion only. Backend and user must confirm using normal form validation.
    draft: dict = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    message: str = ''
