from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.v3 import database as db
from app.v3.ai_service import V3AIService, parse_draft
from app.v3.auth import current_user
from app.v3.catalog import (
    BY_ID,
    CATALOG,
    build_line_payload,
    get_canonical_map,
    get_dynamic_fields,
    lookup,
    resolve_canonical,
    suggest_catalog,
    validate_attributes,
)
from app.v3.contracts import (
    AIDraftIn,
    DonationIn,
    DonationLineOut,
    DonationOut,
    RequestIn,
    RequestLineOut,
    RequestOut,
    UserOut,
)
from app.v3.routers.catalog_ai import router


@pytest.fixture(autouse=True)
def isolated_v3_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "v3_g2_test.db")


def _build_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[current_user] = lambda: UserOut(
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


def test_parse_draft_needs_clarification_and_unavailable(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    clarify = parse_draft(AIDraftIn(mode="donation", text="tặng 5 hộp mì gói"))
    assert clarify.status == "NEEDS_CLARIFICATION"
    assert clarify.draft["lines"][0]["item_type_id"] == "INSTANT_NOODLES"
    assert "lines.0.condition" in clarify.missing_fields

    unavailable = parse_draft(AIDraftIn(mode="request", text="cần xe máy điện chở hàng"))
    assert unavailable.status == "UNAVAILABLE"
    assert unavailable.draft == {}


def test_router_catalog_and_ai_parse_endpoints(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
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
    assert body_parse["draft"]["lines"][0]["item_type_id"] == "NOTEBOOK"


def test_g2_01_canonical_map_and_backpack_vs_school_bag():
    cmap = get_canonical_map()
    assert len(cmap) == 34
    assert set(cmap.keys()) == set(BY_ID.keys())

    backpack = cmap["BACKPACK"]
    school_bag = cmap["SCHOOL_BAG"]
    assert backpack["family"] == "BAG" and school_bag["family"] == "BAG"
    assert backpack["id"] != school_bag["id"]
    assert set(backpack["subtypes"]) == {"KIDS", "SCHOOL", "GENERAL", "LAPTOP"}
    assert set(school_bag["subtypes"]) == {"HAND_CARRY", "SHOULDER"}
    assert "laptop_compartment" in backpack["optional_attributes"]
    assert "laptop_compartment" not in school_bag["optional_attributes"]
    assert backpack["distinction_note"] and school_bag["distinction_note"]


def test_g2_01_dynamic_fields_supply_vs_demand():
    supply_food = get_dynamic_fields("INSTANT_NOODLES", mode="donation")
    assert supply_food["category"] == "PACKAGED_FOOD"
    assert supply_food["unit"] == "PACK"
    assert supply_food["subtype"]["required"] is True
    assert supply_food["expiry_date"]["required"] is True
    req_keys = {f["key"]: f for f in supply_food["fields"]}
    assert req_keys["net_g"]["required"] is True
    assert req_keys["sealed"]["required"] is True
    assert req_keys["product"]["required"] is False
    assert req_keys["product"]["allow_null"] is True

    demand_food = get_dynamic_fields("INSTANT_NOODLES", mode="request")
    assert demand_food["subtype"]["allow_null"] is True
    assert demand_food["expiry_date"]["required"] is False
    assert demand_food["condition"]["field"] == "min_condition"
    assert all(not f["required"] and not f["allow_null"] for f in demand_food["fields"])

    backpack_fields = {f["key"]: f for f in get_dynamic_fields("BACKPACK", mode="donation")["fields"]}
    assert backpack_fields["capacity_l"]["operator"] == "gte"
    assert backpack_fields["water_resistance"]["operator"] == "gte_ordinal"
    assert backpack_fields["straps_intact"]["operator"] == "safety_yes"


def test_g2_01_resolve_canonical_no_arbitrary_other_fallback():
    assert resolve_canonical("ba lô")["item_type_id"] == "BACKPACK"
    assert resolve_canonical("cặp học sinh")["item_type_id"] == "SCHOOL_BAG"
    assert resolve_canonical("quyển vở")["item_type_id"] == "NOTEBOOK"

    ambiguous = resolve_canonical("sách")
    assert ambiguous["status"] == "AMBIGUOUS"
    assert ambiguous["item_type_id"] is None
    assert {c["id"] for c in ambiguous["candidates"]} == {"TEXTBOOK", "REFERENCE_BOOK", "SCHOOL_BAG"}

    unsupported = resolve_canonical("balo quân đội")
    assert unsupported["status"] == "UNSUPPORTED"
    assert unsupported["item_type_id"] is None
    assert unsupported["candidates"] == []


def test_g2_01_validate_attributes_edge_cases():
    # Supply allows null for optional attr, demand rejects null
    validate_attributes("BACKPACK", "SCHOOL", {"capacity_l": None}, supply=True)
    for bad_call in [
        lambda: validate_attributes("UNKNOWN_ID", "GENERAL", {}, supply=True),
        lambda: validate_attributes("NOTEBOOK", None, {}, supply=True),
        lambda: validate_attributes("NOTEBOOK", "INVALID_SUB", {}, supply=False),
        lambda: validate_attributes("BACKPACK", None, {"capacity_l": None}, supply=False),
        lambda: validate_attributes("BACKPACK", "LAPTOP", {"capacity_l": True}, supply=True),
        lambda: validate_attributes("BACKPACK", "LAPTOP", {"laptop_compartment": "NO", "max_laptop_inches": "14"}, supply=True),
        lambda: validate_attributes("SHOES", "SPORT", {"size_eu": 40}, supply=True),  # missing complete_pair
    ]:
        try:
            bad_call()
            assert False, "Expected ValueError"
        except ValueError:
            pass


def test_g2_02_suggest_catalog_and_confirmation():
    exact = suggest_catalog("ba lô")
    assert exact["status"] == "EXACT"
    assert exact["requires_confirmation"] is False
    assert exact["confirmed_item_type_id"] == "BACKPACK"
    assert exact["candidates"][0]["category"] == "SCHOOL_SUPPLIES"

    ambiguous = suggest_catalog("sách")
    assert ambiguous["status"] == "AMBIGUOUS"
    assert ambiguous["requires_confirmation"] is True
    assert ambiguous["confirmed_item_type_id"] is None
    assert len(ambiguous["candidates"]) >= 2

    unsupported = suggest_catalog("balo quân đội")
    assert unsupported["status"] == "UNSUPPORTED"
    assert unsupported["confirmed_item_type_id"] is None
    assert unsupported["candidates"] == []

    # Typo/unaccented query triggers suggestion requiring user confirmation
    fuzzy = suggest_catalog("ao thun")
    assert fuzzy["requires_confirmation"] is True
    assert fuzzy["confirmed_item_type_id"] is None


def test_g2_02_build_line_payload_supply_vs_demand():
    supply = build_line_payload(
        "BACKPACK",
        "SCHOOL",
        {"size": "MEDIUM", "capacity_l": "", "water_resistance": None},
        mode="donation",
        quantity=2,
        condition="GOOD",
    )
    assert supply["category"] == "SCHOOL_SUPPLIES"
    assert supply["attributes"] == {"size": "MEDIUM", "capacity_l": None, "water_resistance": None}

    demand = build_line_payload(
        "BACKPACK",
        None,
        {"size": "MEDIUM", "capacity_l": "", "water_resistance": None},
        mode="request",
        quantity=1,
        condition="USABLE",
    )
    assert demand["category"] == "SCHOOL_SUPPLIES"
    assert demand["requirements"] == {"size": "MEDIUM"}
    assert "capacity_l" not in demand["requirements"]
    assert "water_resistance" not in demand["requirements"]


def test_g2_02_lookup_and_fields_endpoints():
    client = TestClient(_build_test_app())

    res_lookup = client.get("/api/v3/catalog/lookup", params={"q": "sách"})
    assert res_lookup.status_code == 200
    body = res_lookup.json()
    assert body["status"] == "AMBIGUOUS"
    assert body["requires_confirmation"] is True

    res_fields = client.get("/api/v3/catalog/BACKPACK/fields", params={"mode": "request"})
    assert res_fields.status_code == 200
    fbody = res_fields.json()
    assert fbody["category"] == "SCHOOL_SUPPLIES"
    assert fbody["subtype"]["allow_null"] is True
    assert fbody["condition"]["field"] == "min_condition"

    assert client.get("/api/v3/catalog/NOT_EXISTS/fields").status_code == 404
    assert client.get("/api/v3/catalog/BACKPACK/fields", params={"mode": "bad"}).status_code == 422


def _mock_groq_factory(response_text: str | None = None, exc: Exception | None = None):
    def factory(**_kwargs):
        def create(**_call_kwargs):
            if exc is not None:
                raise exc
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=response_text))]
            )
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return factory


def test_g2_03_groq_mock_ready_donation_and_request():
    donation_json = (
        '{"status":"READY","draft":{"lines":[{"item_type_id":"NOTEBOOK","subtype":"GRID",'
        '"attributes":{"pages":100},"quantity":5,"condition":"GOOD","expiry_date":null}]},'
        '"missing_fields":[],"message":"OK"}'
    )
    out_d = parse_draft(
        AIDraftIn(mode="donation", text="tặng 5 quyển vở ô ly 100 trang mới"),
        client_factory=_mock_groq_factory(donation_json),
    )
    assert out_d.status == "READY"
    assert out_d.missing_fields == []
    validated_d = DonationIn(**out_d.draft)
    assert validated_d.lines[0].item_type_id == "NOTEBOOK"

    request_json = (
        '{"status":"READY","draft":{"purpose":"Hỗ trợ học sinh đầu năm",'
        '"lines":[{"item_type_id":"BACKPACK","subtype":null,"requirements":{"size":"MEDIUM"},'
        '"quantity":2,"min_condition":"USABLE"}]},'
        '"missing_fields":[],"message":"OK"}'
    )
    out_r = parse_draft(
        AIDraftIn(mode="request", text="cần 2 balo cỡ vừa"),
        client_factory=_mock_groq_factory(request_json),
    )
    assert out_r.status == "READY"
    validated_r = RequestIn(**out_r.draft)
    assert validated_r.lines[0].item_type_id == "BACKPACK"


def test_g2_03_groq_server_validation_downgrades_and_fallbacks():
    # LLM claims READY, but PACKAGED_FOOD is missing expiry_date -> server must downgrade
    bad_ready = (
        '{"status":"READY","draft":{"lines":[{"item_type_id":"INSTANT_NOODLES","subtype":"GENERAL",'
        '"attributes":{"net_g":"75","sealed":"YES"},"quantity":10,"condition":"GOOD","expiry_date":null}]},'
        '"missing_fields":[],"message":"OK"}'
    )
    out = parse_draft(
        AIDraftIn(mode="donation", text="tặng 10 gói mì 75g nguyên seal mới"),
        client_factory=_mock_groq_factory(bad_ready),
    )
    assert out.status == "NEEDS_CLARIFICATION"
    assert out.missing_fields

    # Invalid JSON or network timeout -> UNAVAILABLE
    bad_json = parse_draft(
        AIDraftIn(mode="donation", text="tặng 2 cái balo"),
        client_factory=_mock_groq_factory("{not valid json"),
    )
    assert bad_json.status == "UNAVAILABLE"
    assert bad_json.draft == {}

    timeout_out = parse_draft(
        AIDraftIn(mode="request", text="cần 2 cái balo"),
        client_factory=_mock_groq_factory(exc=TimeoutError("timeout")),
    )
    assert timeout_out.status == "UNAVAILABLE"
    assert timeout_out.draft == {}


def test_g2_03_role_mode_mismatch_forbidden():
    client = TestClient(_build_test_app())  # role is DONOR
    res = client.post("/api/v3/ai/parse", json={"mode": "request", "text": "cần 2 quyển vở"})
    assert res.status_code == 403


def _sample_donation(condition: str = "GOOD", item_type_id: str = "NOTEBOOK", subtype: str = "GRID", attrs: dict | None = None, expiry: str | None = None) -> DonationOut:
    return DonationOut(
        id=1,
        status="PENDING_AI",
        revision=2,
        created_at="2026-11-27T00:00:00Z",
        updated_at="2026-11-27T00:00:00Z",
        approved_at=None,
        lines=[
            DonationLineOut(
                id=10,
                line_order=1,
                item_type_id=item_type_id,
                subtype=subtype,
                attributes=attrs or {},
                quantity=3,
                condition=condition,
                expiry_date=expiry,
                approved_quantity=0,
                image_ids=[1],
            )
        ],
    )


def test_g2_04_assess_donation_missing_invalid_and_unconfigured(tmp_path, monkeypatch):
    svc = V3AIService()
    form = _sample_donation()

    # Missing image
    res_missing = svc.assess_donation(form, [])
    assert res_missing.status == "NEEDS_REVIEW"
    assert "MISSING_IMAGE" in res_missing.flags

    # Fake MIME
    fake_img = tmp_path / "fake.png"
    fake_img.write_bytes(b"not-a-real-image")
    res_bad = svc.assess_donation(form, [str(fake_img)])
    assert res_bad.status == "NEEDS_REVIEW"
    assert "IMAGE_MIME_INVALID_0" in res_bad.flags

    # Valid decodable PNG, but AI_VISION_MODEL unset -> UNAVAILABLE (never guesses model)
    real_png = tmp_path / "valid.png"
    from PIL import Image
    Image.new("RGB", (8, 8), "white").save(real_png)
    monkeypatch.delenv("AI_VISION_MODEL", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    res_unavail = svc.assess_donation(form, [str(real_png)])
    assert res_unavail.status == "UNAVAILABLE"


def test_g2_04_assess_donation_vision_pass_conflict_and_no_path_leak(tmp_path):
    real_png = tmp_path / "secret_local_path_photo.png"
    from PIL import Image
    Image.new("RGB", (8, 8), "white").save(real_png)
    captured_messages = []

    def capturing_factory(response_text: str):
        def factory(**_kwargs):
            def create(**call_kwargs):
                captured_messages.append(call_kwargs["messages"])
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content=response_text))]
                )
            return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        return factory

    # PASS case: no flags, and local filesystem path must not be sent in prompt
    svc_pass = V3AIService(client_factory=capturing_factory('{"status":"PASS","summary":"Ảnh khớp phiếu.","flags":[]}'))
    res_pass = svc_pass.assess_donation(_sample_donation(), [str(real_png)])
    assert res_pass.status == "PASS"
    assert res_pass.flags == []
    assert svc_pass.last_metadata["revision"] == 2
    assert "secret_local_path_photo" not in str(captured_messages[0])

    # Conflict case: AI flags mismatch -> NEEDS_REVIEW
    svc_conflict = V3AIService(
        client_factory=capturing_factory('{"status":"PASS","summary":"Khác loại.","flags":["IMAGE_FORM_MISMATCH"]}')
    )
    res_conflict = svc_conflict.assess_donation(_sample_donation(), [str(real_png)])
    assert res_conflict.status == "NEEDS_REVIEW"
    assert "IMAGE_FORM_MISMATCH" in res_conflict.flags

    # Deterministic safety flag (UNUSABLE) overrides AI PASS -> NEEDS_REVIEW
    res_unsafe = svc_pass.assess_donation(_sample_donation(condition="UNUSABLE"), [str(real_png)])
    assert res_unsafe.status == "NEEDS_REVIEW"
    assert "UNUSABLE_CONDITION_LINE_0" in res_unsafe.flags


def _sample_request(purpose: str = "Hỗ trợ học sinh vùng lũ đầu năm học") -> RequestOut:
    return RequestOut(
        id=1,
        purpose=purpose,
        status="PENDING_AI",
        revision=1,
        created_at="2026-11-27T00:00:00Z",
        updated_at="2026-11-27T00:00:00Z",
        approved_at=None,
        lines=[
            RequestLineOut(
                id=20,
                line_order=1,
                item_type_id="NOTEBOOK",
                subtype=None,
                requirements={},
                quantity=5,
                min_condition="USABLE",
                approved_quantity=0,
                token_cost=1,
                reserved_quantity=0,
                received_quantity=0,
                remaining_quantity=0,
            )
        ],
    )


def test_g2_05_assess_request_pass_ambiguity_and_fallback(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    svc_offline = V3AIService()
    res_unavail = svc_offline.assess_request(_sample_request())
    assert res_unavail.status == "UNAVAILABLE"

    svc_pass = V3AIService(client_factory=_mock_groq_factory('{"status":"PASS","summary":"Rõ ràng.","flags":[]}'))
    res_pass = svc_pass.assess_request(_sample_request())
    assert res_pass.status == "PASS"
    assert res_pass.flags == []
    assert svc_pass.last_metadata["revision"] == 1

    # Brief purpose triggers deterministic flag -> cannot be PASS
    res_brief = svc_pass.assess_request(_sample_request(purpose="cần"))
    assert res_brief.status == "NEEDS_REVIEW"
    assert "PURPOSE_TOO_BRIEF" in res_brief.flags

    # AI ambiguity flag -> NEEDS_REVIEW
    svc_ambig = V3AIService(
        client_factory=_mock_groq_factory('{"status":"NEEDS_REVIEW","summary":"Mâu thuẫn.","flags":["PURPOSE_ITEM_MISMATCH"]}')
    )
    res_ambig = svc_ambig.assess_request(_sample_request())
    assert res_ambig.status == "NEEDS_REVIEW"
    assert "PURPOSE_ITEM_MISMATCH" in res_ambig.flags

    # Timeout / invalid JSON -> UNAVAILABLE
    svc_err = V3AIService(client_factory=_mock_groq_factory(exc=TimeoutError("timeout")))
    assert svc_err.assess_request(_sample_request()).status == "UNAVAILABLE"


def test_g2_06_bounded_retry_redacted_logging_and_benchmark(caplog, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    attempts = {"count": 0}

    def retry_then_ok(**_kwargs):
        def create(**_call_kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise TimeoutError("transient timeout")
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=(
                                '{"status":"READY","draft":{"lines":[{"item_type_id":"NOTEBOOK","subtype":"GRID",'
                                '"attributes":{},"quantity":2,"condition":"GOOD","expiry_date":null}]},'
                                '"missing_fields":[],"message":"OK"}'
                            )
                        )
                    )
                ]
            )
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    out_retry = parse_draft(AIDraftIn(mode="donation", text="tặng 2 quyển vở ô ly mới"), client_factory=retry_then_ok)
    assert attempts["count"] == 2
    assert out_retry.status == "READY"

    # Redacted logging: secret key in exception message must never leak to logs
    with caplog.at_level("WARNING"):
        out_fail = parse_draft(
            AIDraftIn(mode="donation", text="tặng 2 quyển vở ô ly mới"),
            client_factory=_mock_groq_factory(exc=RuntimeError("auth failed gsk_secret_token_12345")),
        )
    assert out_fail.status == "UNAVAILABLE"
    assert "gsk_secret_token_12345" not in caplog.text
    assert "[REDACTED]" in caplog.text

    # Offline synthetic benchmark (>= 30 cases, 0 false safe matches)
    from app.v3.g2_benchmark import run_offline_benchmark
    stats = run_offline_benchmark()
    assert stats["total_cases"] >= 30
    assert stats["false_safe_match_count"] == 0
    assert stats["field_accuracy"] >= 0.90


def test_g2_07_catalog_db_sync_and_policy_status(tmp_path, monkeypatch):
    from app.v3 import database as db

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "v3_g2_07.db")
    client = TestClient(_build_test_app())

    res_ver = client.get("/api/v3/catalog/version")
    assert res_ver.status_code == 200
    ver_body = res_ver.json()
    assert ver_body["in_sync"] is True
    assert ver_body["mismatches"] == []
    assert ver_body["policy_status"] == "DRAFT"
    assert ver_body["item_count"] == 34

    # Simulate G4/G6 activating policy_status in DB settings -> /api/v3/catalog reflects real DB policy_status
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json='\"ACTIVE\"' WHERE key='policy_status'")

    res_cat = client.get("/api/v3/catalog", params={"q": "vở"})
    assert res_cat.status_code == 200
    assert res_cat.json()["policy_status"] == "ACTIVE"

    # DB token price is authoritative; seed discrepancy remains diagnostic. Structural drift still fails closed.
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE item_types SET token_cost=999 WHERE id='NOTEBOOK'")

    res_drift = client.get("/api/v3/catalog")
    assert res_drift.status_code == 200
    assert next(x for x in res_drift.json()["items"] if x["id"]=="NOTEBOOK")["token_cost"]==999
    res_ver_drift = client.get("/api/v3/catalog/version")
    assert res_ver_drift.json()["in_sync"] is False
    assert "divergent:NOTEBOOK" in res_ver_drift.json()["mismatches"]
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE item_types SET unit='PIECE' WHERE id='NOTEBOOK'")
    assert client.get("/api/v3/catalog").status_code == 503


def test_g2_06_assessment_bounded_retry_and_redacted_logging(tmp_path, caplog, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    real_png = tmp_path / "retry_photo.png"
    from PIL import Image
    Image.new("RGB", (8, 8), "white").save(real_png)

    def retry_then_pass(response_text: str):
        attempts = {"count": 0}

        def factory(**_kwargs):
            def create(**_call_kwargs):
                attempts["count"] += 1
                if attempts["count"] == 1:
                    raise TimeoutError("transient timeout")
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content=response_text))]
                )

            return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

        return factory, attempts

    don_factory, don_attempts = retry_then_pass('{"status":"PASS","summary":"Khớp ảnh.","flags":[]}')
    res_don = V3AIService(client_factory=don_factory).assess_donation(_sample_donation(), [str(real_png)])
    assert don_attempts["count"] == 2
    assert res_don.status == "PASS"

    req_factory, req_attempts = retry_then_pass('{"status":"PASS","summary":"Rõ ràng.","flags":[]}')
    res_req = V3AIService(client_factory=req_factory).assess_request(_sample_request())
    assert req_attempts["count"] == 2
    assert res_req.status == "PASS"

    with caplog.at_level("WARNING"):
        fail_don = V3AIService(
            client_factory=_mock_groq_factory(exc=RuntimeError("vision err Bearer secret_jwt_token_999"))
        ).assess_donation(_sample_donation(), [str(real_png)])
        fail_req = V3AIService(
            client_factory=_mock_groq_factory(exc=RuntimeError("req err gsk_secret_assess_777"))
        ).assess_request(_sample_request())
    assert fail_don.status == "UNAVAILABLE"
    assert fail_req.status == "UNAVAILABLE"
    assert "secret_jwt_token_999" not in caplog.text
    assert "gsk_secret_assess_777" not in caplog.text
    assert "[REDACTED]" in caplog.text


def test_g2_frontend_static_pages_served():
    from main import app as main_app

    client = TestClient(main_app)
    for path in ("/static/v3/catalog/index.html", "/static/v3/ai/index.html"):
        res = client.get(path)
        assert res.status_code == 200
        assert "F6 UNLIMITED" in res.text
