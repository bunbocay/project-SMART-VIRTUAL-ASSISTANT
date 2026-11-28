"""Pydantic v2 request schemas for FastAPI endpoints."""

from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


class RegisterRequest(BaseModel):
    username: str = ""
    display_name: str = ""
    email: str = ""
    password: str = ""
    role: str = ""
    full_name: str | None = None
    id_card_number: str | None = None
    date_of_birth: str | None = None
    gender: str | None = None


class LoginRequest(BaseModel):
    identifier: str = ""
    password: str = ""


class DonationCreateRequest(BaseModel):
    delivery_method: str = "post_office"
    category_id: int = 0
    sub_category_id: str = ""
    item_name: str = ""
    declared_quantity: int = Field(default=1, ge=1)
    size: str | None = None
    color: str | None = None
    condition_note: str | None = None
    image_url: str | None = None


class DonationPatchRequest(BaseModel):
    action: str = ""
    id: int = 0
    ticket_code: str | None = None
    delivery_method: str | None = None
    category_id: int | None = None
    sub_category_id: str | None = None
    item_name: str | None = None
    declared_quantity: int | None = None
    size: str | None = None
    color: str | None = None
    condition_note: str | None = None
    image_url: str | None = None
    admin_note: str | None = None
    arrival_image_url: str | None = None
    received_quantity: int | None = None
    verified_category_id: int | None = None
    verified_sub_category_id: str | None = None
    verified_item_name: str | None = None
    verified_size: str | None = None
    verified_color: str | None = None
    verified_condition_note: str | None = None


class ReceiveCreateRequest(BaseModel):
    category_id: int = 1
    category_name: str = ""
    sub_category_id: str = ""
    sub_category_name: str = ""
    item_name: str = ""
    size: str | None = None
    color: str | None = None
    quantity: int = Field(default=1, ge=1)
    note: str | None = None
    circumstance_groups: list[str] = Field(default_factory=list)
    circumstance_description: str = ""
    situation_images: list[str] = Field(default_factory=list)
    intro_video_url: str | None = None


class ReceivePatchRequest(BaseModel):
    action: str | None = None
    id: int = 0
    receive_code: str | None = None
    status: str | None = None
    admin_note: str | None = None
    reject_reason: str | None = None
    category_id: int | None = None
    category_name: str | None = None
    sub_category_id: str | None = None
    sub_category_name: str | None = None
    item_name: str | None = None
    size: str | None = None
    color: str | None = None
    quantity: int | None = None
    note: str | None = None
    circumstance_groups: list[str] | None = None
    circumstance_description: str | None = None
    situation_images: list[str] | None = None
    intro_video_url: str | None = None


class AiReviewRequest(BaseModel):
    item_name: str
    circumstance_description: str
