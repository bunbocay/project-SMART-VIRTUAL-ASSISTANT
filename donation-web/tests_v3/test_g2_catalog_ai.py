from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.v3.ai_service import parse_draft
from app.v3.catalog import CATALOG, lookup, validate_attributes
from app.v3.contracts import AIDraftIn, UserOut
from app.v3.routers.catalog_ai import router


def _build_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path == "/api/v3/ai/parse":
            for dep in route.dependant.dependencies:
                if dep.call is not None:
                    app.dependency_overrides[dep.call] = lambda: UserOut(
                        id=1,
                        username="donor_demo",
                        display_name="Donor Demo",
                        role="DONOR",
                    )
    return app


def test_catalog_count_and_lookup():
    assert len(CATALOG) == 34
    assert len(lookup("")) == 34
    assert any(item["id"] == "BACKPACK" for item in lookup("ba lô"))
    assert any(item["id"] == "NOTEBOOK" for item in lookup("tập vở"))


def test_validate_attributes_basic_and_conflict():
    item = validate_attributes("NOTEBOOK", "GRID", {"pages": 100, "blank_pages": 10}, supply=True)
    assert item["id"] == "NOTEBOOK"

    try:
        validate_attributes("NOTEBOOK", "GRID", {"pages": 50, "blank_pages": 80}, supply=True)
        assert False, "Expected ValueError when blank_pages > pages"
    except ValueError:
        pass


def test_parse_draft_needs_clarification_and_unavailable():
    clarify = parse_draft(AIDraftIn(mode="donation", text="tặng 5 hộp mì gói"))
    assert clarify.status == "NEEDS_CLARIFICATION"
    assert clarify.draft.get("item_type_id") == "INSTANT_NOODLES"
    assert "condition" in clarify.missing_fields

    unavailable = parse_draft(AIDraftIn(mode="request", text="cần xe máy điện chở hàng"))
    assert unavailable.status == "UNAVAILABLE"
    assert unavailable.draft == {}


def test_router_catalog_and_ai_parse_endpoints():
    client = TestClient(_build_test_app())

    res_catalog = client.get("/api/v3/catalog", params={"q": "balo"})
    assert res_catalog.status_code == 200
    body_catalog = res_catalog.json()
    assert "items" in body_catalog and "policy_status" in body_catalog
    assert any(item["id"] == "BACKPACK" for item in body_catalog["items"])

    res_parse = client.post(
        "/api/v3/ai/parse",
        json={"mode": "donation", "text": "tặng 3 quyển vở mới"},
    )
    assert res_parse.status_code == 200
    body_parse = res_parse.json()
    assert body_parse["mode"] == "donation"
    assert body_parse["status"] in ("READY", "NEEDS_CLARIFICATION")
    assert body_parse["draft"].get("item_type_id") == "NOTEBOOK"
