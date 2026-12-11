import copy
import pytest

from app.common.contracts import DonationIn, RequestIn
from app.services.ai_service import _normalize_and_validate

DON = {
    "donor_name": "An",
    "lines": [
        {
            "name": "Balo",
            "category": "SCHOOL_SUPPLIES",
            "quantity": 10,
            "condition": "GOOD",
            "expiry_date": None,
        },
        {
            "name": "Áo",
            "category": "CLOTHING",
            "quantity": 5,
            "condition": "USABLE",
            "expiry_date": None,
        },
    ],
}

REQ = {
    "recipient_name": "Bình",
    "organization": "Mái ấm B",
    "lines": [
        {
            "name": "Balo",
            "category": "SCHOOL_SUPPLIES",
            "quantity": 6,
            "min_condition": "GOOD",
        },
        {
            "name": "Áo",
            "category": "CLOTHING",
            "quantity": 7,
            "min_condition": "USABLE",
        },
    ],
}


def _raw(draft: dict) -> dict:
    return {
        "status": "READY",
        "draft": copy.deepcopy(draft),
        "missing_fields": [],
        "message": "",
    }


@pytest.mark.parametrize(
    "mode,draft,model",
    [("donation", DON, DonationIn), ("request", REQ, RequestIn)],
)
def test_multiple_lines_ready(mode, draft, model):
    res = _normalize_and_validate(mode, _raw(draft))
    assert res.status == "READY"
    assert len(res.draft["lines"]) == 2
    model.model_validate(res.draft)


@pytest.mark.parametrize("bad_missing", [None, "name", {}, [1], [""]])
def test_invalid_missing_fields_returns_unavailable(bad_missing):
    payload = _raw(DON)
    payload["missing_fields"] = bad_missing
    assert _normalize_and_validate("donation", payload).status == "UNAVAILABLE"


def test_absent_missing_fields_returns_unavailable():
    payload = _raw(DON)
    del payload["missing_fields"]
    assert _normalize_and_validate("donation", payload).status == "UNAVAILABLE"


def test_unavailable_envelope_stays_unavailable():
    res = _normalize_and_validate(
        "request",
        {"status": "UNAVAILABLE", "draft": {}, "missing_fields": [], "message": ""},
    )
    assert res.status == "UNAVAILABLE"
    assert res.draft == {}
    assert res.missing_fields == []


def test_extra_server_fields_stripped_and_clarification():
    payload = _raw(DON)
    payload["draft"]["id"] = 3
    payload["draft"]["lines"][1]["allocated_quantity"] = 2
    res = _normalize_and_validate("donation", payload)
    assert res.status == "NEEDS_CLARIFICATION"
    assert "id" not in res.draft
    assert "allocated_quantity" not in res.draft["lines"][1]
    assert "lines.1.allocated_quantity" in res.missing_fields


@pytest.mark.parametrize("bad_qty", [0, -1, True, "5", 1.5])
def test_invalid_quantity_types(bad_qty):
    payload = _raw(DON)
    payload["draft"]["lines"][1]["quantity"] = bad_qty
    res = _normalize_and_validate("donation", payload)
    assert res.status == "NEEDS_CLARIFICATION"
    assert "lines.1.quantity" in res.missing_fields


@pytest.mark.parametrize("field", ["recipient_name", "organization"])
def test_missing_request_parties(field):
    payload = _raw(REQ)
    del payload["draft"][field]
    res = _normalize_and_validate("request", payload)
    assert res.status == "NEEDS_CLARIFICATION"
    assert field in res.missing_fields


def test_missing_second_line_min_condition():
    payload = _raw(REQ)
    del payload["draft"]["lines"][1]["min_condition"]
    res = _normalize_and_validate("request", payload)
    assert res.status == "NEEDS_CLARIFICATION"
    assert "lines.1.min_condition" in res.missing_fields
    assert len(res.draft["lines"]) == 2


def test_optional_expiry_date_valid():
    payload = _raw(DON)
    payload["draft"]["lines"][0]["category"] = "PACKAGED_FOOD"
    assert _normalize_and_validate("donation", payload).status == "READY"


def test_invalid_expiry_date():
    payload = _raw(DON)
    payload["draft"]["lines"][0]["expiry_date"] = "2026-02-30"
    res = _normalize_and_validate("donation", payload)
    assert res.status == "NEEDS_CLARIFICATION"
    assert "lines.0.expiry_date" in res.missing_fields


def test_known_missing_field_forces_clarification():
    payload = _raw(DON)
    payload["missing_fields"] = ["lines.1.condition"]
    res = _normalize_and_validate("donation", payload)
    assert res.status == "NEEDS_CLARIFICATION"


@pytest.mark.parametrize(
    "key,val",
    [
        ("status", []),
        ("status", "BAD"),
        ("draft", []),
        ("message", {}),
        ("message", None),
    ],
)
def test_malformed_envelope_returns_unavailable(key, val):
    payload = _raw(DON)
    payload[key] = val
    assert _normalize_and_validate("donation", payload).status == "UNAVAILABLE"