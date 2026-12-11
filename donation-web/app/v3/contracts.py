"""V3 contract. V2 contracts remain unchanged for regression and reference."""
from typing import Literal, Annotated
from datetime import date
from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator
from app.v3.catalog import validate_attributes, validate_request_requirements
Role=Literal['DONOR','RECIPIENT','ADMIN']
Condition=Literal['GOOD','USABLE','UNUSABLE']
MinCondition=Literal['GOOD','USABLE']
Algorithm=Literal['A','B','C']
AttributeValue=str|int|None
Positive=Annotated[int,Field(gt=0)]
InputQuantity=Annotated[int,Field(gt=0,le=100000)]
class Model(BaseModel): model_config=ConfigDict(extra='forbid',strict=True)
class RegisterIn(Model):
    username:str=Field(min_length=3,max_length=80,pattern=r'^[a-zA-Z0-9_.-]+$')
    display_name:str=Field(min_length=1,max_length=100)
    password:str=Field(min_length=10,max_length=128)
    role:Literal['DONOR','RECIPIENT']
class LoginIn(Model):
    username:str=Field(min_length=1,max_length=80)
    password:str=Field(min_length=1,max_length=128)
class UserOut(Model):
    id:int; username:str; display_name:str; role:Role
class LoginOut(Model):
    access_token:str; token_type:Literal['bearer']='bearer'; user:UserOut
class DonationLineIn(Model):
    item_type_id:str; subtype:str; attributes:dict[str,AttributeValue]=Field(default_factory=dict)
    quantity:InputQuantity; condition:Condition; expiry_date:str|None=None
    @model_validator(mode='after')
    def check(self):
        item=validate_attributes(self.item_type_id,self.subtype,self.attributes,supply=True)
        if self.expiry_date is not None:
            if date.fromisoformat(self.expiry_date).isoformat()!=self.expiry_date: raise ValueError('Expected YYYY-MM-DD')
        if item['category'] in ('PACKAGED_FOOD','BEVERAGE') and self.expiry_date is None: raise ValueError('Expiry required')
        return self
class DonationIn(Model): lines:list[DonationLineIn]=Field(min_length=1,max_length=100)
class RequestLineIn(Model):
    item_type_id:str; subtype:str|None=None; requirements:dict[str,AttributeValue]=Field(default_factory=dict)
    quantity:InputQuantity; min_condition:MinCondition
    @model_validator(mode='after')
    def check(self): validate_attributes(self.item_type_id,self.subtype,self.requirements,supply=False); return self
class RequestIn(Model):
    purpose:str=Field(min_length=1,max_length=1000); lines:list[RequestLineIn]=Field(min_length=1,max_length=100)
    @field_validator('lines')
    @classmethod
    def safe_requirements(cls, lines):
        for line in lines:
            validate_request_requirements(line.item_type_id, line.subtype, line.requirements)
        return lines
class Assessment(Model):
    status:Literal['PASS','NEEDS_REVIEW','UNAVAILABLE']; summary:str; flags:list[str]=Field(default_factory=list)
    @model_validator(mode='after')
    def check(self):
        if self.status=='PASS' and self.flags: raise ValueError('PASS cannot contain flags')
        return self
class ReviewIn(Model):
    decision:Literal['APPROVED','NEEDS_REVIEW','REJECTED']; revision:Positive; reason:str=''
class LotIn(DonationLineIn):
    donation_line_id:Positive
    condition:MinCondition
class DonationReviewIn(ReviewIn): lots:list[LotIn]=Field(default_factory=list)
class Supply(Model):
    lot_id:Positive; item_type_id:str; subtype:str; attributes:dict[str,AttributeValue]; condition:MinCondition; expiry_date:str|None; quantity:Positive
class Demand(Model):
    request_id:Positive; request_line_id:Positive; line_order:Positive; approved_at:str; item_type_id:str; subtype:str|None; requirements:dict[str,AttributeValue]; min_condition:MinCondition; quantity:Positive
class Snapshot(Model):
    as_of:str; items:list[Supply]; requests:list[Demand]
    @model_validator(mode='after')
    def unique(self):
        if len({x.lot_id for x in self.items})!=len(self.items) or len({x.request_line_id for x in self.requests})!=len(self.requests): raise ValueError('Duplicate snapshot IDs')
        return self
class RunIn(Model):
    algorithm:Algorithm; alpha:float|None=Field(default=None,ge=0,le=1)
class AllocationLine(Model): lot_id:Positive; request_line_id:Positive; quantity:Positive
class Proposal(Model):
    algorithm:Algorithm; lines:list[AllocationLine]; metrics:dict[str,float]=Field(default_factory=dict)
class DecisionIn(Model): decision:Literal['APPROVED','REJECTED']; reason:str=''
class HandoverIn(Model):
    event_key:str=Field(min_length=1,max_length=100); quantity:Positive; reason:str=''
class AIDraftIn(Model): mode:Literal['donation','request']; text:str=Field(min_length=1,max_length=4000)
# Response contracts for modules under development. Add fields only via shared review.
class DonationLineOut(DonationLineIn):
    id:Positive; line_order:Positive; approved_quantity:int=Field(ge=0); image_ids:list[int]=Field(default_factory=list)
class DonationOut(Model):
    id:Positive; status:Literal['DRAFT','PENDING_AI','PENDING_REVIEW','NEEDS_REVIEW','APPROVED','REJECTED','CANCELLED']; revision:Positive
    created_at:str; updated_at:str; approved_at:str|None; lines:list[DonationLineOut]
class RequestLineOut(RequestLineIn):
    id:Positive; line_order:Positive; approved_quantity:int=Field(ge=0); token_cost:Positive
    reserved_quantity:int=Field(ge=0); received_quantity:int=Field(ge=0); remaining_quantity:int=Field(ge=0)
class RequestOut(Model):
    id:Positive; purpose:str; status:Literal['DRAFT','PENDING_AI','NEEDS_REVIEW','APPROVED','REJECTED','CANCELLED','CLOSED']; revision:Positive
    created_at:str; updated_at:str; approved_at:str|None; lines:list[RequestLineOut]
class TokenOut(Model):
    period:str; allowance:int=Field(ge=0); held:int=Field(ge=0); used:int=Field(ge=0); available:int=Field(ge=0)
class LotOut(Model):
    id:Positive; donation_line_id:Positive; item_type_id:str; subtype:str; attributes:dict[str,AttributeValue]; condition:MinCondition; expiry_date:str|None
    approved_quantity:Positive; withdrawn_quantity:int=Field(ge=0); reserved_quantity:int=Field(ge=0); delivered_quantity:int=Field(ge=0); available_quantity:int=Field(ge=0)
    status:Literal['AVAILABLE','BLOCKED','CLOSED']; created_at:str; updated_at:str
class RunOut(Model):
    id:Positive; algorithm:Algorithm; status:Literal['PROPOSED','APPROVED','REJECTED','STALE']; created_at:str; proposal:Proposal
class ImageOut(Model): id:Positive; donation_line_id:Positive; revision:Positive
class ResultOut(Model):
    commitment_id:Positive; run_id:Positive; lot_id:Positive; request_line_id:Positive; item_type_id:str
    quantity:Positive; received_quantity:int=Field(ge=0); cancelled_quantity:int=Field(ge=0); reserved_quantity:int=Field(ge=0); ready_at:str|None
    # No counterpart contact or identity here: G6 must filter by owner, not just role.
class AIDraftOut(Model):
    mode:Literal['donation','request']; status:Literal['READY','NEEDS_CLARIFICATION','UNAVAILABLE']; draft:dict=Field(default_factory=dict); missing_fields:list[str]=Field(default_factory=list); message:str=''
