from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.v3.catalog import CATALOG, lookup, validate_attributes
from app.v3.contracts import AIDraftIn, AIDraftOut


def _strip_accents(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value)
    return "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn").lower()


def _extract_quantity(text: str) -> int | None:
    match = re.search(r"(?<!\d)(\d{1,6})(?!\d)", text)
    if not match:
        return None
    qty = int(match.group(1))
    return qty if qty > 0 else None


def _match_catalog_item(text: str) -> dict[str, Any] | None:
    norm_text = _strip_accents(text)
    candidates: list[tuple[int, dict[str, Any]]] = []

    for item in CATALOG:
        terms = [item["id"].replace("_", " "), item["name"], *item.get("aliases", [])]
        best_len = 0
        for term in terms:
            norm_term = _strip_accents(term).strip()
            if not norm_term:
                continue
            if norm_term in norm_text or re.search(rf"\b{re.escape(norm_term)}\b", norm_text):
                best_len = max(best_len, len(norm_term))
        if best_len > 0:
            candidates.append((best_len, item))

    if not candidates:
        q_hits = lookup(text)
        return q_hits[0] if q_hits else None

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return candidates[0][1]


def _extract_condition(text: str, mode: str) -> str | None:
    norm = _strip_accents(text)
    if any(k in norm for k in ("moi", "tot", "nguyen ven", "chua dung", "good", "new")):
        return "GOOD"
    if any(k in norm for k in ("con dung tot", "kha", "usable", "tam duoc")):
        return "USABLE"
    if mode == "request":
        return "USABLE"
    return None


def parse_draft(payload: AIDraftIn) -> AIDraftOut:
    raw_text = payload.text.strip()
    item = _match_catalog_item(raw_text)

    if item is None:
        return AIDraftOut(
            mode=payload.mode,
            status="UNAVAILABLE",
            draft={},
            missing_fields=[],
            message="Không tìm thấy loại vật phẩm phù hợp trong danh mục chuẩn V3.",
        )

    quantity = _extract_quantity(raw_text)
    subtype = item["subtypes"][0] if item.get("subtypes") else None
    attrs: dict[str, Any] = {}

    if item["category"] in ("PACKAGED_FOOD", "BEVERAGE"):
        gram_match = re.search(r"(\d+)\s*(g|gram)\b", _strip_accents(raw_text))
        ml_match = re.search(r"(\d+)\s*ml\b", _strip_accents(raw_text))
        if gram_match and "net_g" in item["attributes"]:
            attrs["net_g"] = gram_match.group(1)
        if ml_match and "volume_ml" in item["attributes"]:
            attrs["volume_ml"] = ml_match.group(1)
        if any(k in _strip_accents(raw_text) for k in ("con han", "niem phong", "nguyen seal", "sealed")):
            attrs["sealed"] = "YES"

    missing: list[str] = []
    if quantity is None:
        missing.append("quantity")

    if payload.mode == "donation":
        condition = _extract_condition(raw_text, "donation")
        if condition is None:
            missing.append("condition")
        if item["category"] in ("PACKAGED_FOOD", "BEVERAGE"):
            missing.append("expiry_date")
        for req_key in item.get("required", []):
            if attrs.get(req_key) is None:
                missing.append(req_key)
        draft: dict[str, Any] = {
            "item_type_id": item["id"],
            "subtype": subtype,
            "attributes": attrs,
            "quantity": quantity,
            "condition": condition,
            "expiry_date": None,
        }
        if not missing and quantity is not None and condition is not None:
            try:
                validate_attributes(item["id"], subtype, attrs, supply=True)
            except ValueError as exc:
                return AIDraftOut(
                    mode=payload.mode,
                    status="NEEDS_CLARIFICATION",
                    draft=draft,
                    missing_fields=missing,
                    message=str(exc),
                )
    else:
        min_condition = _extract_condition(raw_text, "request")
        draft = {
            "item_type_id": item["id"],
            "subtype": subtype,
            "requirements": attrs,
            "quantity": quantity,
            "min_condition": min_condition,
        }

    if missing:
        return AIDraftOut(
            mode=payload.mode,
            status="NEEDS_CLARIFICATION",
            draft=draft,
            missing_fields=missing,
            message=f"Cần bổ sung thêm thông tin: {', '.join(missing)}.",
        )

    return AIDraftOut(
        mode=payload.mode,
        status="READY",
        draft=draft,
        missing_fields=[],
        message="Đã phân tích bản nháp thành công.",
    )