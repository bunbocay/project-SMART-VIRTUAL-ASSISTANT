from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

import app.v3.database as db
from app.v3.ai_service import V3AIService, _extract_condition, _offline_parse_draft
from app.v3.catalog import build_line_payload
from app.v3.contracts import AIDraftIn, DonationLineIn, RequestLineIn
from app.v3.g2_benchmark import run_offline_benchmark
from app.v3.g5_demo import build_demo
from app.v3.request_service import run_ai_outside_lock
from app.v3.result_service import reconcile_database
from app.v3.routers.requests import get_ai_service
from main import app


def test_g4_default_ai_service_wired_to_g2_and_preserves_metadata(monkeypatch):
    svc1 = get_ai_service()
    svc2 = get_ai_service()
    assert isinstance(svc1, V3AIService)
    assert isinstance(svc2, V3AIService)
    assert svc1 is not svc2  # fresh per-request instance avoids shared last_metadata race

    monkeypatch.setenv("AI_MODEL", "test-model-v3")

    def mock_factory(**_kwargs):
        def create(**_call_kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content='{"status":"PASS","summary":"OK","flags":[]}')
                    )
                ]
            )
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    from app.v3.contracts import RequestLineOut, RequestOut

    form = RequestOut(
        id=1,
        purpose="Hỗ trợ học sinh đầu năm học",
        status="PENDING_AI",
        revision=1,
        created_at="2026-11-27T00:00:00Z",
        updated_at="2026-11-27T00:00:00Z",
        approved_at=None,
        lines=[
            RequestLineOut(
                id=1,
                line_order=1,
                item_type_id="NOTEBOOK",
                subtype=None,
                requirements={},
                quantity=2,
                min_condition="USABLE",
                approved_quantity=0,
                token_cost=1,
                reserved_quantity=0,
                received_quantity=0,
                remaining_quantity=0,
            )
        ],
    )
    svc = V3AIService(client_factory=mock_factory)
    assessment, provider, model = run_ai_outside_lock(form, svc)
    assert assessment.status == "PASS"
    assert provider == "groq"
    assert model == "test-model-v3"


def test_g2_offline_condition_and_quantity_extraction_fixes():
    assert _extract_condition("tặng 3 áo sơ mi còn dùng tốt", "donation") == "USABLE"
    assert _extract_condition("tặng 1 cặp học sinh còn dùng tốt", "donation") == "USABLE"
    assert _extract_condition("tặng 3 quyển vở mới", "donation") == "GOOD"
    assert _extract_condition("tặng 5 khăn", "donation") is None
    assert _extract_condition("tặng 2 áo khoác", "donation") is None
    assert _extract_condition("tặng 2 cuốn vở mỗi cuốn 100 trang", "donation") is None

    out = _offline_parse_draft(AIDraftIn(mode="donation", text="tặng mì gói 75g số lượng 5"))
    assert out.draft["lines"][0]["item_type_id"] == "INSTANT_NOODLES"
    assert out.draft["lines"][0]["quantity"] == 5
    assert out.draft["lines"][0]["attributes"].get("net_g") == "75"

    out_pages = _offline_parse_draft(AIDraftIn(mode="donation", text="tặng vở 100 trang mới"))
    assert out_pages.status == "NEEDS_CLARIFICATION"
    assert "lines.0.quantity" in out_pages.missing_fields


def test_g2_offline_benchmark_never_calls_groq_even_with_api_key(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_key_should_not_be_used")
    stats = run_offline_benchmark()
    assert stats["total_cases"] >= 30
    assert stats["false_safe_match_count"] == 0
    assert stats["field_accuracy"] >= 0.90


def test_catalog_build_line_payload_strict_api_mode():
    don = build_line_payload(
        "NOTEBOOK",
        "GRID",
        {"pages": 100},
        mode="donation",
        quantity=2,
        condition="GOOD",
        include_metadata=False,
    )
    assert DonationLineIn(**don).item_type_id == "NOTEBOOK"

    req = build_line_payload(
        "BACKPACK",
        None,
        {"size": "MEDIUM"},
        mode="request",
        quantity=1,
        condition="USABLE",
        include_metadata=False,
    )
    assert RequestLineIn(**req).item_type_id == "BACKPACK"


def test_g5_demo_creates_missing_parent_dir_and_reconciles(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "unused.db")
    target = tmp_path / "nested" / "subdir" / "demo_v3.db"
    created = build_demo(target, "DemoPass1234!")
    assert created == target.resolve()
    assert created.is_file()
    assert reconcile_database().ok is True


def test_frontend_shared_token_key_and_home_links():
    base = Path(__file__).resolve().parents[1] / "static" / "v3"
    for rel in (
        "admin/admin.js",
        "results/results.js",
        "queue/queue.js",
        "recipient/recipient.js",
        "ai/ai.js",
    ):
        txt = (base / rel).read_text(encoding="utf-8")
        assert "f6u_v3_token" in txt, f"{rel} should use unified sessionStorage key f6u_v3_token"

    catalog_js = (base / "catalog/catalog.js").read_text(encoding="utf-8")
    assert "category: currentSpec.category" not in catalog_js

    with TestClient(app) as client:
        home = client.get("/")
        assert home.status_code == 200
        for link in (
            "/static/v3/catalog/index.html",
            "/static/v3/ai/index.html",
            "/static/v3/recipient/index.html",
            "/static/v3/queue/index.html",
            "/static/v3/admin/index.html",
            "/static/v3/results/index.html",
        ):
            assert link in home.text
            assert client.get(link).status_code == 200
