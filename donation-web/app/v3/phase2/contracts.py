"""Additive DTOs for the proposed Phase 2 contract. Existing V3 DTOs stay unchanged."""
from datetime import datetime, timezone, date
from typing import Annotated, Literal
from pydantic import Field, model_validator, field_validator
from app.v3.contracts import Model, Positive, AIDraftIn, AIDraftOut

NonNegative = Annotated[int, Field(ge=0)]
CountQuantity = Annotated[int, Field(ge=0, le=100000)]
EventKey = Annotated[str, Field(min_length=1, max_length=100, pattern=r'^[A-Za-z0-9_.:-]+$')]
NoticeType = Literal['INTAKE_COUNTED','DONATION_REVIEWED','REQUEST_REVIEWED','ALLOCATION_APPROVED','READY','DONOR_RECEIPT','RECIPIENT_RECEIPT','CANCELLED']
ReasonCode = Literal['NO_DEMAND','NO_SUPPLY','INCOMPATIBLE','COMPETITION','AWAITING_CONFIRMATION','INSUFFICIENT_EVIDENCE','FULFILLED']
Task = Literal['DRAFT_DONATION','DRAFT_REQUEST','ASSESS_DONATION','ASSESS_REQUEST']
OperationStatus = Literal['RESERVED','SUCCEEDED','FAILED','LIMITED','OFFLINE','UNKNOWN']

def utc_text(v: str) -> str:
    # Require offset-aware UTC with explicit Z; never silently interpret local time.
    if not v.endswith('Z') or 'T' not in v:
        raise ValueError('UTC ISO-8601 timestamp ending Z required')
    d = datetime.fromisoformat(v[:-1] + '+00:00')
    if d.utcoffset() != timezone.utc.utcoffset(d):
        raise ValueError('UTC required')
    return v

class IntakeCountIn(Model):
    event_key: EventKey
    revision: Positive
    counted_quantity: CountQuantity
    received_at: str
    note: str = Field(default='', max_length=500)
    _utc = field_validator('received_at')(utc_text)

class IntakeCountOut(Model):
    id: Positive
    donation_id: Positive
    donation_line_id: Positive
    item_type_id: str
    subtype: str
    revision: Positive
    declared_quantity: Positive
    counted_quantity: CountQuantity
    checked_by: Positive
    received_at: str
    recorded_at: str
    event_key: EventKey
    note: str
    @model_validator(mode='after')
    def validate_count(self):
        utc_text(self.received_at); utc_text(self.recorded_at)
        if self.counted_quantity > self.declared_quantity: raise ValueError('Count exceeds declaration')
        if datetime.fromisoformat(self.received_at.replace('Z','+00:00')) > datetime.fromisoformat(self.recorded_at.replace('Z','+00:00')): raise ValueError('Future count')
        return self

class IntakeLineOut(Model):
    donation_line_id: Positive
    declared_quantity: Positive
    approved_quantity: NonNegative
    count: IntakeCountOut | None = None
    @model_validator(mode='after')
    def quantities(self):
        if self.approved_quantity > self.declared_quantity: raise ValueError('Approval exceeds declaration')
        if self.count and (self.count.donation_line_id != self.donation_line_id or self.count.declared_quantity != self.declared_quantity or self.approved_quantity > self.count.counted_quantity): raise ValueError('Inconsistent count')
        return self

class IntakeFormOut(Model):
    donation_id: Positive
    revision: Positive
    lines: list[IntakeLineOut]

class DonationSearchRow(Model):
    donation_id: Positive
    donor_id: Positive
    donor_display_name: str
    revision: Positive
    status: str
    created_at: str
    item_type_ids: list[str]

class DonationSearchOut(Model):
    items: list[DonationSearchRow]
    limit: int = Field(ge=1, le=100)
    offset: NonNegative
    total: NonNegative

class NoticeOut(Model):
    id: Positive
    type: NoticeType
    event_key: str
    message: str
    quantity: NonNegative | None = None
    item_type_id: str | None = None
    created_at: str
    read_at: str | None = None

class NoticePage(Model):
    items: list[NoticeOut]
    unread_count: NonNegative
    limit: int = Field(ge=1, le=100)
    offset: NonNegative

class ReasonEvidence(Model):
    source: Literal['CURRENT_STATE','RUN_SNAPSHOT']
    evidence_complete: bool
    available_supply: NonNegative | None = None
    open_demand: NonNegative | None = None
    eligible_edges: NonNegative | None = None
    reserved: NonNegative | None = None
    received: NonNegative | None = None
    competing_lines: NonNegative | None = None
    competed_units: NonNegative | None = None
    missing_fields: list[str] = Field(default_factory=list)
    # No raw AI prompts, personal names, contacts or private data.

class ReasonOut(Model):
    entity_kind: Literal['LOT','REQUEST_LINE']
    entity_id: Positive
    item_type_id: str
    quantity: NonNegative
    reason_code: ReasonCode
    evidence: ReasonEvidence
    evaluated_at: str
    run_id: Positive | None = None

class OwnerReasonOut(Model):
    entity_kind: Literal['LOT','REQUEST_LINE']
    entity_id: Positive
    item_type_id: str
    quantity: NonNegative
    reason_code: ReasonCode
    message: str
    evaluated_at: str

class OwnerReasonPage(Model):
    as_of: str
    items: list[OwnerReasonOut]
    limit: int = Field(ge=1, le=100)
    offset: NonNegative
    total: NonNegative

class ReasonPage(Model):
    as_of: str
    items: list[ReasonOut]
    limit: int = Field(ge=1, le=100)
    offset: NonNegative
    total: NonNegative

class CohortRow(Model):
    item_type_id: str
    unit: str
    lot_count: NonNegative
    approved: NonNegative
    available: NonNegative
    blocked_free: NonNegative
    reserved: NonNegative
    received: NonNegative
    withdrawn: NonNegative
    committed_net: NonNegative
    received_over_approved: float | None = Field(default=None, ge=0, le=1)
    received_over_committed: float | None = Field(default=None, ge=0, le=1)
    @model_validator(mode='after')
    def reconcile(self):
        if self.approved != self.available+self.blocked_free+self.reserved+self.received+self.withdrawn: raise ValueError('Stock reconciliation failed')
        if self.committed_net != self.reserved+self.received: raise ValueError('Commitment reconciliation failed')
        for n,d,v in [(self.received,self.approved,self.received_over_approved),(self.received,self.committed_net,self.received_over_committed)]:
            if (d==0 and v is not None) or (d>0 and (v is None or abs(v-n/d)>1e-9)): raise ValueError('Ratio mismatch')
        return self

class AlertOut(Model):
    item_type_id: str
    cohort_count: Positive
    sample_unit: Literal['LOT','APPROVED_UNIT']
    received_over_approved: float = Field(ge=0,le=1)
    message: str

class ReportOut(Model):
    as_of: str
    window_start: str
    window_end: str
    rows: list[CohortRow]
    alerts: list[AlertOut] = Field(default_factory=list)
    alert_status: Literal['NOT_CONFIGURED','EVALUATED']
    # Same capture is exported as JSON or CSV; no historical replay claimed.

class AIDraftPhase2In(AIDraftIn):
    operation_key: EventKey

class AIDraftPhase2Out(Model):
    result: AIDraftOut
    source: Literal['OFFLINE','GROQ','MANUAL']
    usage_status: OperationStatus
    remaining_draft_calls: NonNegative | None = None
    # Null = not configured, NOT unlimited provider capacity.

class AIAllowanceOut(Model):
    period_local: str  # YYYY-MM-DD Asia/Ho_Chi_Minh
    limit: NonNegative | None
    used: NonNegative
    reserved: NonNegative
    remaining: NonNegative | None
    @model_validator(mode='after')
    def balance(self):
        date.fromisoformat(self.period_local)
        expected = None if self.limit is None else max(0,self.limit-self.used-self.reserved)
        if self.remaining != expected: raise ValueError('Allowance mismatch')
        return self

class AIUsageRow(Model):
    model: str
    task: Task
    attempts: NonNegative
    known_prompt_tokens: NonNegative
    known_completion_tokens: NonNegative
    unknown_usage_attempts: NonNegative
    reserved_tokens: NonNegative

class AIUsageOut(Model):
    period_local: str
    items: list[AIUsageRow]

class ErrorDetail(Model):
    code: str
    message: str
    field_paths: list[str] = Field(default_factory=list)

class OwnerIntakeLine(Model):
    donation_line_id: Positive
    item_type_id: str
    declared_quantity: Positive
    counted_quantity: NonNegative | None = None
    approved_quantity: NonNegative
    # Null counted quantity means not counted/legacy, never zero by default.

class OwnerIntakeOut(Model):
    donation_id: Positive
    revision: Positive
    lines: list[OwnerIntakeLine]

class RuleWhen(Model):
    all_present: list[str] | None = None
    field: str | None = None
    eq: str | None = None
    subtype: str | None = None

class RuleAssert(Model):
    lhs: str | None = None
    op: Literal['lte_field','mode_aware_capacity_size_consistency'] | None = None
    rhs: str | None = None
    forbid_non_null: list[str] | None = None
    policy_ref: str | None = None

class ConditionalRule(Model):
    id: str
    status: Literal['EXISTING','PROPOSED','BLOCKED_POLICY']
    item_type_ids: list[str]
    modes: list[Literal['donation','request']]
    when: RuleWhen
    assertion: RuleAssert = Field(alias='assert')
    message_vi: str

class CapacityRange(Model):
    min_l: int = Field(ge=1,le=100)
    max_l: int = Field(ge=1,le=100)
    @model_validator(mode='after')
    def valid_range(self):
        if self.min_l>self.max_l: raise ValueError('Invalid range')
        return self

class CatalogPresentationOut(Model):
    contract_version: str
    catalog_version: str
    labels_vi: dict[str, dict[str, str]]
    display_groups: dict[str, list[str]]
    conditional_rules: list[ConditionalRule]
    backpack_capacity_size_ranges: dict[Literal['SMALL','MEDIUM','LARGE'],CapacityRange] | None = None
    policy_status: Literal['DRAFT','APPROVED']
