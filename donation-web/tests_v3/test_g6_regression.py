import hashlib
import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import app.v3.database as db_mod
from app.v3.allocation_service import create_run, put_setting
from app.v3.auth import create_admin
from app.v3.catalog import BY_ID
from app.v3.contracts import (
    AllocationLine,
    Assessment,
    Demand,
    DonationReviewIn,
    HandoverIn,
    LotIn,
    Proposal,
    RequestIn,
    RequestLineIn,
    ReviewIn,
    RunIn,
    Snapshot,
    Supply,
)
from app.v3.database import get_db
from app.v3.request_service import (
    create_request,
    finalize_ai_assessment,
    prepare_submit,
    request_service as g4_request_service,
)
from app.v3.result_service import ResultError, ResultService, reconcile_database
from app.v3.review_service import (
    LocalInventoryPortAdapter,
    LocalRequestPortAdapter,
    ReviewError,
    ReviewService,
)
from app.v3.snapshot import read_snapshot
from app.v3.verification import (
    AllocationVerifier,
    VerificationError,
    _digest_canonical,
    build_strict_run_config,
    check_pair_compatibility,
    check_supply_safety,
    compute_independent_metrics,
    parse_vn_date,
)
from main import app
from tests_v3.test_g6_allocation_handover import (
    _seed_approved_demand,
    _seed_approved_lot,
    _seed_proposed_run,
)
from tests_v3.test_g6_reviews import _seed_donation, _seed_request


def _rehash_config(cfg: dict) -> dict:
    out = {k: v for k, v in cfg.items() if k != "config_hash"}
    out["config_hash"] = _digest_canonical(out)
    return out


@pytest.fixture()
def reg_env(tmp_path, monkeypatch):
    monkeypatch.setattr(db_mod, "DB_PATH", tmp_path / "test_g6_regression.db")
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("F6U_V3_UPLOAD_DIR", str(upload_dir))
    try:
        import app.v3.donation_media as media_mod

        monkeypatch.setattr(media_mod, "UPLOAD_DIR", upload_dir)
    except ImportError:
        pass

    db_mod.initialize()
    create_admin("admin_reg", "Admin Reg", "AdminPass123!")

    with TestClient(app) as client:
        for uname, role in [("donor_reg", "DONOR"), ("recip_reg", "RECIPIENT")]:
            r = client.post(
                "/api/v3/auth/register",
                json={"username": uname, "display_name": uname.title(), "password": "Password123!", "role": role},
            )
            assert r.status_code == 201

        def login(username, password):
            res = client.post("/api/v3/auth/login", json={"username": username, "password": password})
            assert res.status_code == 200
            return {"Authorization": f"Bearer {res.json()['access_token']}"}, res.json()["user"]["id"]

        admin_hdr, admin_id = login("admin_reg", "AdminPass123!")
        donor_hdr, donor_id = login("donor_reg", "Password123!")
        recip_hdr, recip_id = login("recip_reg", "Password123!")
        yield {
            "client": client,
            "admin_hdr": admin_hdr,
            "admin_id": admin_id,
            "donor_hdr": donor_hdr,
            "donor_id": donor_id,
            "recip_hdr": recip_hdr,
            "recip_id": recip_id,
        }


def test_t01_t02_t03_exact_token_hold_and_postcondition_rollback(reg_env):
    """R2-01 (T01/T02/T03): reject excess hold (5 vs 4), reject underhold (3 vs 4), accept exact (4), rollback tampered enter_queue."""
    c = reg_env["client"]
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")
        conn.execute("UPDATE item_types SET token_cost = 2 WHERE id = 'NOTEBOOK'")

    # T01: qty=2 * cost=2 == 4, but held=5 (excess hold) -> must fail closed 409 EXCESS_TOKEN_HOLD
    req_excess, [line_excess] = _seed_request(
        reg_env["recip_id"],
        lines=[{"item_type_id": "NOTEBOOK", "subtype": "GRID", "quantity": 2, "token_cost": 2}],
        hold_tokens=False,
    )
    with get_db(write=True) as conn:
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period) "
            "VALUES(?, 'HOLD', 5, 't01-excess-hold', '2026-11')",
            (line_excess,),
        )
    res_ex = c.post(
        f"/api/v3/admin/reviews/requests/{req_excess}",
        json={"decision": "APPROVED", "revision": 1, "reason": "excess hold"},
        headers=reg_env["admin_hdr"],
    )
    assert res_ex.status_code == 409
    assert "EXCESS_TOKEN_HOLD" in res_ex.json()["detail"]
    with get_db() as conn:
        assert conn.execute("SELECT status FROM request_forms WHERE id = ?", (req_excess,)).fetchone()[0] == "NEEDS_REVIEW"
        assert conn.execute("SELECT count(*) FROM review_records WHERE request_id = ?", (req_excess,)).fetchone()[0] == 0

    # T02: held=3 fails INSUFFICIENT_TOKEN_HOLD; top-up +1 -> exact 4 succeeds
    req_exact, [line_exact] = _seed_request(
        reg_env["recip_id"],
        lines=[{"item_type_id": "NOTEBOOK", "subtype": "GRID", "quantity": 2, "token_cost": 2}],
        hold_tokens=False,
    )
    with get_db(write=True) as conn:
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period) "
            "VALUES(?, 'RELEASE', 5, 't01-cleanup', '2026-11')",
            (line_excess,),
        )
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period) "
            "VALUES(?, 'HOLD', 3, 't02-under', '2026-11')",
            (line_exact,),
        )
    r_under = c.post(
        f"/api/v3/admin/reviews/requests/{req_exact}",
        json={"decision": "APPROVED", "revision": 1, "reason": "under"},
        headers=reg_env["admin_hdr"],
    )
    assert r_under.status_code == 409
    assert "INSUFFICIENT_TOKEN_HOLD" in r_under.json()["detail"]

    with get_db(write=True) as conn:
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period) "
            "VALUES(?, 'HOLD', 1, 't02-topup', '2026-11')",
            (line_exact,),
        )
    r_ok = c.post(
        f"/api/v3/admin/reviews/requests/{req_exact}",
        json={"decision": "APPROVED", "revision": 1, "reason": "exact hold"},
        headers=reg_env["admin_hdr"],
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "APPROVED"

    # T03: G4 enter_queue mutating hold to 5 must trigger postcondition rollback
    req_tamper, [line_tamper] = _seed_request(
        reg_env["recip_id"],
        lines=[{"item_type_id": "NOTEBOOK", "subtype": "GRID", "quantity": 2, "token_cost": 2}],
        hold_tokens=True,
    )

    class TamperingG4Adapter(LocalRequestPortAdapter):
        def enter_queue(self, conn, request_id, decision):
            super().enter_queue(conn, request_id, decision)
            conn.execute(
                "INSERT INTO token_events(request_line_id, kind, amount, event_key, period) "
                "VALUES(?, 'HOLD', 1, 't03-tamper-extra', '2026-11')",
                (line_tamper,),
            )

    with pytest.raises(ReviewError) as exc_t03:
        ReviewService(request_service=TamperingG4Adapter()).review_request(
            req_tamper,
            ReviewIn(decision="APPROVED", revision=1, reason="tamper"),
            admin_id=reg_env["admin_id"],
        )
    assert exc_t03.value.code == "EXCESS_TOKEN_HOLD"
    with get_db() as conn:
        assert conn.execute("SELECT status FROM request_forms WHERE id = ?", (req_tamper,)).fetchone()[0] == "NEEDS_REVIEW"
        assert conn.execute("SELECT count(*) FROM review_records WHERE request_id = ?", (req_tamper,)).fetchone()[0] == 0


def test_t04_t05_cost_provenance_and_malformed_policy_fail_closed(reg_env):
    """R2-01 (T04/T05): unverified token_cost drift fails; valid TOKEN_COST_LOCKED provenance passes; malformed policy fails closed."""
    c = reg_env["client"]
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")
        conn.execute("UPDATE item_types SET token_cost = 2 WHERE id = 'NOTEBOOK'")

    req_id, [line_id] = _seed_request(
        reg_env["recip_id"],
        lines=[{"item_type_id": "NOTEBOOK", "subtype": "GRID", "quantity": 2, "token_cost": 2}],
        hold_tokens=True,
    )
    # Catalog cost changes from 2 -> 3 without provenance
    with get_db(write=True) as conn:
        conn.execute("UPDATE item_types SET token_cost = 3 WHERE id = 'NOTEBOOK'")

    r_no_prov = c.post(
        f"/api/v3/admin/reviews/requests/{req_id}",
        json={"decision": "APPROVED", "revision": 1, "reason": "no provenance"},
        headers=reg_env["admin_hdr"],
    )
    assert r_no_prov.status_code == 409
    assert "TOKEN_COST_PROVENANCE_UNVERIFIED" in r_no_prov.json()["detail"]

    # Malformed family_caps (unknown family) must fail closed (T05)
    with get_db(write=True) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO settings(key, value_json) VALUES('family_caps', ?)",
            (json.dumps({"UNKNOWN_FAMILY": 5}),),
        )
    r_bad_cap = c.post(
        f"/api/v3/admin/reviews/requests/{req_id}",
        json={"decision": "APPROVED", "revision": 1, "reason": "bad cap"},
        headers=reg_env["admin_hdr"],
    )
    assert r_bad_cap.status_code == 409
    assert "INVALID_TOKEN_POLICY" in r_bad_cap.json()["detail"]

    # Record valid TOKEN_COST_LOCKED provenance + clean family_caps -> grandfathered cost=2 succeeds (T04)
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '{}' WHERE key = 'family_caps'")
        conn.execute(
            "INSERT OR REPLACE INTO settings(key, value_json) VALUES('known_token_policy_versions', ?)",
            (json.dumps([1]),),
        )
        conn.execute(
            "INSERT INTO audit_events(actor_id, entity_type, entity_id, event, detail_json) "
            "VALUES(?, 'request_form', ?, 'TOKEN_COST_LOCKED', ?)",
            (
                reg_env["recip_id"],
                req_id,
                json.dumps({"revision": 1, "policy_version": 1, "line_costs": {str(line_id): 2}}),
            ),
        )
    r_ok = c.post(
        f"/api/v3/admin/reviews/requests/{req_id}",
        json={"decision": "APPROVED", "revision": 1, "reason": "grandfathered"},
        headers=reg_env["admin_hdr"],
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "APPROVED"


def test_t06_t07_cross_month_quota_and_family_caps(reg_env):
    """R2-01 (T06/T07): outstanding holds from previous month + current-month consumption count toward allowance & family caps."""
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")
        conn.execute("UPDATE settings SET value_json = '10' WHERE key = 'monthly_tokens'")
        conn.execute("UPDATE item_types SET token_cost = 2 WHERE id = 'NOTEBOOK'")
        nb_family = BY_ID["NOTEBOOK"]["family"]
        conn.execute(
            "INSERT OR REPLACE INTO settings(key, value_json) VALUES('family_caps', ?)",
            (json.dumps({nb_family: 4}),),
        )

    # Prior month hold of 6 tokens (3 notebooks) on an approved request
    _seed_approved_demand(reg_env["recip_id"], reg_env["admin_id"], item_type_id="NOTEBOOK", quantity=3, token_cost=2)

    # New request wants 2 more notebooks (4 tokens -> total held 10 <= 10, but family qty 3+2=5 > cap 4)
    req_cap, _ = _seed_request(
        reg_env["recip_id"],
        lines=[{"item_type_id": "NOTEBOOK", "subtype": "GRID", "quantity": 2, "token_cost": 2}],
        hold_tokens=True,
    )
    dec_clock = lambda: datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
    with pytest.raises(ReviewError) as exc_cap:
        ReviewService(clock=dec_clock).review_request(
            req_cap,
            ReviewIn(decision="APPROVED", revision=1, reason="cap check"),
            admin_id=reg_env["admin_id"],
        )
    assert exc_cap.value.code == "FAMILY_CAP_EXCEEDED"


def test_t08_t09_t10_t14_t15_t16_t18_t19_t20_strict_metadata_and_policy_guards(reg_env):
    """R2-02 & R2-03: strict approval blocks missing policy_version, under-alloc A, wrong FIFO A, bad C metadata/metrics, missing batch_id."""
    c = reg_env["client"]
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")
        conn.execute(
            "INSERT OR REPLACE INTO settings(key, value_json) "
            "VALUES('g5_policy_version', '\"g5-spec-1.0-rc1\"')"
        )
        conn.execute("INSERT OR REPLACE INTO settings(key, value_json) VALUES('min_expiry_days', '7')")

    lot_id = _seed_approved_lot(env_d := reg_env["donor_id"], reg_env["admin_id"], quantity=5)
    rl1 = _seed_approved_demand(reg_env["recip_id"], reg_env["admin_id"], quantity=5, approved_at="2026-11-20T07:00:00Z")
    snap = read_snapshot()

    # T08: A empty without policy_version -> 422 MISSING_POLICY_VERSION
    r_no_ver = _seed_proposed_run(
        reg_env["admin_id"],
        [],
        algorithm="A",
        config_override={"algorithm": "A"},
        metrics_override={},
        snapshot_override=snap,
    )
    res_t08 = c.post(f"/api/v3/admin/allocation/runs/{r_no_ver}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"])
    assert res_t08.status_code == 422
    assert "MISSING_POLICY_VERSION" in res_t08.json()["detail"]

    # T09: A allocating 1/5 with full metadata -> 422 POLICY_A_MISMATCH
    r_under_a = _seed_proposed_run(reg_env["admin_id"], [(lot_id, rl1, 1)], algorithm="A", snapshot_override=snap)
    res_t09 = c.post(f"/api/v3/admin/allocation/runs/{r_under_a}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"])
    assert res_t09.status_code == 422
    assert "POLICY_A_MISMATCH" in res_t09.json()["detail"]

    # T20: Missing batch_id -> 422 MISSING_BATCH_ID
    cfg_no_batch = build_strict_run_config(snap, algorithm="A", min_expiry_days=7)
    cfg_no_batch.pop("batch_id")
    cfg_no_batch = _rehash_config(cfg_no_batch)
    r_no_batch = _seed_proposed_run(reg_env["admin_id"], [(lot_id, rl1, 5)], algorithm="A", config_override=cfg_no_batch, snapshot_override=snap)
    res_t20 = c.post(f"/api/v3/admin/allocation/runs/{r_no_batch}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"])
    assert res_t20.status_code == 422
    assert "MISSING_BATCH_ID" in res_t20.json()["detail"]

    # T19: Snapshot hash mismatch -> 422 SNAPSHOT_HASH_MISMATCH
    cfg_bad_hash = build_strict_run_config(snap, algorithm="A", min_expiry_days=7)
    cfg_bad_hash["snapshot_hash"] = "0" * 64
    cfg_bad_hash = _rehash_config(cfg_bad_hash)
    r_bad_hash = _seed_proposed_run(reg_env["admin_id"], [(lot_id, rl1, 5)], algorithm="A", config_override=cfg_bad_hash, snapshot_override=snap)
    res_t19 = c.post(f"/api/v3/admin/allocation/runs/{r_bad_hash}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"])
    assert res_t19.status_code == 422
    assert "SNAPSHOT_HASH_MISMATCH" in res_t19.json()["detail"]

    # T14: A with non-null alpha -> 422 ALPHA_NOT_ALLOWED; C missing alpha -> 422 MISSING_ALPHA
    cfg_a_alpha = build_strict_run_config(snap, algorithm="A", min_expiry_days=7)
    cfg_a_alpha["alpha"] = 0.5
    cfg_a_alpha = _rehash_config(cfg_a_alpha)
    r_a_alpha = _seed_proposed_run(reg_env["admin_id"], [(lot_id, rl1, 5)], algorithm="A", config_override=cfg_a_alpha, snapshot_override=snap)
    assert c.post(f"/api/v3/admin/allocation/runs/{r_a_alpha}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"]).status_code == 422

    cfg_c_no_alpha = build_strict_run_config(snap, algorithm="C", alpha=0.5, min_expiry_days=7)
    cfg_c_no_alpha["alpha"] = None
    cfg_c_no_alpha = _rehash_config(cfg_c_no_alpha)
    r_c_no_a = _seed_proposed_run(reg_env["admin_id"], [(lot_id, rl1, 5)], algorithm="C", config_override=cfg_c_no_alpha, snapshot_override=snap)
    res_c_no_a = c.post(f"/api/v3/admin/allocation/runs/{r_c_no_a}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"])
    assert res_c_no_a.status_code == 422
    assert "MISSING_ALPHA" in res_c_no_a.json()["detail"]

    # T16: C solver status TIME_LIMIT -> 422 SOLVER_NOT_OPTIMAL
    r_c_timeout = _seed_proposed_run(
        reg_env["admin_id"],
        [(lot_id, rl1, 5)],
        algorithm="C",
        alpha=0.5,
        solver_override={"solver_status": "TIME_LIMIT"},
        snapshot_override=snap,
    )
    res_t16 = c.post(f"/api/v3/admin/allocation/runs/{r_c_timeout}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"])
    assert res_t16.status_code == 422
    assert "SOLVER_NOT_OPTIMAL" in res_t16.json()["detail"]

    # T15: C forged E/F/J in proposal.metrics (with valid solver config) -> 422 TAMPERED_METRICS
    true_c_metrics = compute_independent_metrics(
        snap,
        Proposal(algorithm="C", lines=[AllocationLine(lot_id=lot_id, request_line_id=rl1, quantity=5)]),
        compatible_pairs=1,
        unmatched_line_count=0,
        alpha=0.5,
    ).to_reported_dict()
    cfg_c_valid = build_strict_run_config(snap, algorithm="C", alpha=0.5, min_expiry_days=7, metrics=true_c_metrics)
    r_c_forged = _seed_proposed_run(
        reg_env["admin_id"],
        [(lot_id, rl1, 5)],
        algorithm="C",
        alpha=0.5,
        config_override=cfg_c_valid,
        metrics_override={
            "E": 0.1,
            "F": 1.0,
            "G": 1.0,
            "J": 0.55,
            "full_line_rate": 1.0,
            "full_request_rate": 1.0,
            "coverage_any_line": 1.0,
            "coverage_any_request": 1.0,
            "mean_line_fill": 1.0,
            "mean_request_fill": 1.0,
            "unmatched_line_count": 0.0,
        },
        snapshot_override=snap,
    )
    res_t15 = c.post(f"/api/v3/admin/allocation/runs/{r_c_forged}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"])
    assert res_t15.status_code == 422
    assert "TAMPERED_METRICS" in res_t15.json()["detail"]

    # T18: Empty graph (no compatible edge) requires explicit matching reason
    snap_empty = Snapshot(
        as_of="2026-11-25T10:00:00Z",
        items=[Supply(lot_id=lot_id, item_type_id="NOTEBOOK", subtype="GRID", attributes={"pages": 100, "blank_pages": 100, "paper_size": "A5"}, condition="GOOD", expiry_date=None, quantity=5)],
        requests=[Demand(request_id=9, request_line_id=99, line_order=1, approved_at="2026-11-20T08:00:00Z", item_type_id="ERASER", subtype=None, requirements={}, min_condition="USABLE", quantity=2)],
    )
    prop_empty = Proposal(
        algorithm="A",
        lines=[],
        metrics=compute_independent_metrics(snap_empty, Proposal(algorithm="A", lines=[]), compatible_pairs=0, unmatched_line_count=1).to_reported_dict(),
    )
    cfg_ok_empty = build_strict_run_config(snap_empty, algorithm="A", min_expiry_days=7)
    cfg_bad_reason = _rehash_config(dict(cfg_ok_empty, reason="computed"))
    with pytest.raises(VerificationError) as e_empty:
        AllocationVerifier().verify_strict(snap_empty, prop_empty, config=cfg_bad_reason)
    assert e_empty.value.code == "INVALID_RUN_REASON"

    m_empty = AllocationVerifier().verify_strict(snap_empty, prop_empty, config=cfg_ok_empty)
    assert m_empty.verification_level == "EMPTY_GRAPH_VERIFIED"
    assert env_d > 0


def test_t24_t25_adr06_operators_and_safety_gates():
    """R2-04 (T24/T25): >= numeric attrs, water_resistance ordinal, text normalization, functional defect NO, non-food expiry."""
    today = parse_vn_date("2026-11-25T10:00:00Z")

    # Numeric >= on NOTEBOOK pages/blank_pages
    nb_sup = Supply(lot_id=1, item_type_id="NOTEBOOK", subtype="GRID", attributes={"pages": 200, "blank_pages": 180, "paper_size": "A5"}, condition="GOOD", expiry_date=None, quantity=2)
    nb_dem_ok = Demand(request_id=1, request_line_id=10, line_order=1, approved_at="2026-11-25T08:00:00Z", item_type_id="NOTEBOOK", subtype="GRID", requirements={"pages": 100, "blank_pages": 100}, min_condition="USABLE", quantity=1)
    check_pair_compatibility(nb_sup, nb_dem_ok, today)

    nb_dem_too_big = nb_dem_ok.model_copy(update={"requirements": {"pages": 300}})
    with pytest.raises(VerificationError) as e_pg:
        check_pair_compatibility(nb_sup, nb_dem_too_big, today)
    assert e_pg.value.code == "ATTRIBUTE_MISMATCH"

    # BACKPACK ordinal water_resistance, 15.6 >= 14 max_laptop_inches, and functional defect NO
    bp_spec = BY_ID.get("BACKPACK")
    if bp_spec is not None:
        bp_sub = bp_spec["subtypes"][0]
        bp_attr_defs = bp_spec["attributes"]
        if "water_resistance" in bp_attr_defs and "max_laptop_inches" in bp_attr_defs:
            bp_sup = Supply(
                lot_id=2,
                item_type_id="BACKPACK",
                subtype=bp_sub,
                attributes={"water_resistance": "WATERPROOF", "max_laptop_inches": "15.6", "laptop_compartment": "YES"},
                condition="GOOD",
                expiry_date=None,
                quantity=1,
            )
            bp_dem = Demand(
                request_id=2,
                request_line_id=20,
                line_order=1,
                approved_at="2026-11-25T08:00:00Z",
                item_type_id="BACKPACK",
                subtype=None,
                requirements={"water_resistance": "RESISTANT", "max_laptop_inches": "14"},
                min_condition="USABLE",
                quantity=1,
            )
            check_pair_compatibility(bp_sup, bp_dem, today)

        for func_k in ("zipper_works", "straps_intact"):
            if func_k in bp_attr_defs:
                bad_bp = Supply(lot_id=3, item_type_id="BACKPACK", subtype=bp_sub, attributes={func_k: "NO"}, condition="GOOD", expiry_date=None, quantity=1)
                with pytest.raises(VerificationError) as e_fn:
                    check_supply_safety(bad_bp, today)
                assert e_fn.value.code == "UNSAFE_FUNCTIONAL_DEFECT"
                break

    # Non-food item with declared expired expiry_date is blocked (T25)
    expired_nonfood = Supply(lot_id=4, item_type_id="ERASER", subtype="GENERAL", attributes={}, condition="GOOD", expiry_date="2020-01-01", quantity=2)
    with pytest.raises(VerificationError) as e_nf:
        check_supply_safety(expired_nonfood, today)
    assert e_nf.value.code == "EXPIRED_SUPPLY"


def test_t26_t27_t28_t33_strict_ports_fake_ledger_cancel_modes_and_mixed_closed(reg_env):
    """P0-02/P0-03/R2-06/R2-08: strict_ports, fake settle rollback, cancel modes + mixed closed."""
    with pytest.raises(RuntimeError, match="strict_ports=True"):
        ReviewService(strict_ports=True)
    with pytest.raises(RuntimeError, match="strict_ports=True"):
        ResultService(strict_ports=True)

    c = reg_env["client"]
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")
        conn.execute(
            "INSERT OR REPLACE INTO settings(key, value_json) "
            "VALUES('g5_policy_version', '\"g5-spec-1.0-rc1\"')"
        )
        conn.execute("INSERT OR REPLACE INTO settings(key, value_json) VALUES('min_expiry_days', '7')")

    lot_id = _seed_approved_lot(reg_env["donor_id"], reg_env["admin_id"], quantity=5)
    req_line_id = _seed_approved_demand(reg_env["recip_id"], reg_env["admin_id"], quantity=3, token_cost=2)
    run_id = _seed_proposed_run(reg_env["admin_id"], [(lot_id, req_line_id, 3)], algorithm="A")

    assert c.post(f"/api/v3/admin/allocation/runs/{run_id}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"]).status_code == 200
    cid = c.get("/api/v3/results", headers=reg_env["admin_hdr"]).json()[0]["commitment_id"]
    assert c.post(f"/api/v3/commitments/{cid}/ready", json={"event_key": "r28-ready", "quantity": 3, "reason": ""}, headers=reg_env["donor_hdr"]).status_code == 200

    # T26: Fake adapter returning success without writing CONSUME ledger must roll back receipt
    class NoOpSettleAdapter(LocalRequestPortAdapter):
        def settle_tokens(self, conn, request_line_id, received, event_key):
            return

    with pytest.raises(ResultError) as exc_noop:
        ResultService(request_service=NoOpSettleAdapter()).mark_received(
            cid,
            HandoverIn(event_key="t26-fake-recv", quantity=1, reason="fake"),
            recipient_id=reg_env["recip_id"],
        )
    assert exc_noop.value.code == "TOKEN_SETTLEMENT_MISMATCH"
    with get_db() as conn:
        assert conn.execute("SELECT received_quantity FROM commitments WHERE id = ?", (cid,)).fetchone()[0] == 0

    # T28 & T33: Receive 1 + Cancel 2 with DEMAND_WITHDRAWN -> mixed closed (reserved == 0, held == 0)
    assert c.post(f"/api/v3/commitments/{cid}/receive", json={"event_key": "t28-recv-1", "quantity": 1, "reason": "ok"}, headers=reg_env["recip_hdr"]).status_code == 200
    r_canc = c.post(
        f"/api/v3/admin/commitments/{cid}/cancel?mode=DEMAND_WITHDRAWN",
        json={"event_key": "t28-canc-2", "quantity": 2, "reason": "cancel remainder"},
        headers=reg_env["admin_hdr"],
    )
    assert r_canc.status_code == 200
    body = r_canc.json()
    assert body["received_quantity"] == 1 and body["cancelled_quantity"] == 2 and body["reserved_quantity"] == 0

    # Same event_key with different mode -> 409 EVENT_KEY_CONFLICT
    assert c.post(
        f"/api/v3/admin/commitments/{cid}/cancel?mode=SUPPLY_WITHDRAWN",
        json={"event_key": "t28-canc-2", "quantity": 2, "reason": "cancel remainder"},
        headers=reg_env["admin_hdr"],
    ).status_code == 409
    assert reconcile_database().ok is True


def test_t34_reconcile_detects_orphan_ledger_and_terminal_hold(reg_env):
    """R2-09 (T34): reconciliation flags orphan CONSUME/RELEASE ledger entries and REJECTED forms still holding tokens."""
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")

    req_id, [line_id] = _seed_request(
        reg_env["recip_id"],
        lines=[{"item_type_id": "ERASER", "subtype": None, "quantity": 2}],
        hold_tokens=True,
    )
    with get_db(write=True) as conn:
        conn.execute("UPDATE request_forms SET status = 'REJECTED' WHERE id = ?", (req_id,))
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period) "
            "VALUES(?, 'CONSUME', 1, 'handover-receive:ghost-key', '2026-11')",
            (line_id,),
        )

    rep = reconcile_database()
    assert rep.ok is False
    assert any("Orphan handover CONSUME" in i for i in rep.issues)
    assert any("Terminal REJECTED/CANCELLED" in i for i in rep.issues)


def test_r11_donor_rejects_inactive_catalog_item(reg_env):
    """P1-01 regression: inactive item_types row must block Donor approval."""
    c = reg_env["client"]
    form_id, [line_id] = _seed_donation(
        reg_env["donor_id"],
        lines=[{"item_type_id": "ERASER", "subtype": "GENERAL", "condition": "GOOD", "quantity": 3}],
    )
    with get_db(write=True) as conn:
        conn.execute("UPDATE item_types SET active = 0 WHERE id = 'ERASER'")

    res = c.post(
        f"/api/v3/admin/reviews/donations/{form_id}",
        json={
            "decision": "APPROVED",
            "revision": 1,
            "reason": "approve inactive",
            "lots": [
                {
                    "donation_line_id": line_id,
                    "item_type_id": "ERASER",
                    "subtype": "GENERAL",
                    "attributes": {},
                    "quantity": 3,
                    "condition": "GOOD",
                    "expiry_date": None,
                }
            ],
        },
        headers=reg_env["admin_hdr"],
    )
    assert res.status_code == 422
    assert "INACTIVE_ITEM_TYPE" in res.json()["detail"]
    with get_db() as conn:
        assert conn.execute("SELECT count(*) FROM inventory_lots").fetchone()[0] == 0


def test_r3_g5_real_metadata_formats_and_operator_tamper_guards(reg_env):
    """G6-R3-01..04: verify exact G5 flat C solver metadata, empty A/C shapes, active_item_ids, and tamper guards."""
    all_active = sorted(BY_ID)

    # 1. Real G5 normal_C_02 shape (alpha=0.2, flat solver metadata, g5-spec-1.0-rc1)
    snap_02 = Snapshot(
        as_of="2026-11-26T14:38:00.841275+00:00",
        items=[
            Supply(lot_id=1, item_type_id="NOTEBOOK", subtype="GRID", attributes={}, condition="GOOD", expiry_date=None, quantity=4)
        ],
        requests=[
            Demand(request_id=1, request_line_id=1, line_order=1, approved_at="2026-11-26T14:38:00.698290Z", item_type_id="NOTEBOOK", subtype=None, requirements={}, min_condition="USABLE", quantity=4),
            Demand(request_id=2, request_line_id=2, line_order=1, approved_at="2026-11-26T14:38:00.698290Z", item_type_id="NOTEBOOK", subtype=None, requirements={}, min_condition="USABLE", quantity=4),
        ],
    )
    prop_02 = Proposal(
        algorithm="C",
        lines=[AllocationLine(lot_id=1, request_line_id=1, quantity=2), AllocationLine(lot_id=1, request_line_id=2, quantity=2)],
        metrics={
            "E": 0.0, "F": 0.7, "G": 0.5, "J": 0.56,
            "coverage_any_line": 1.0, "coverage_any_request": 1.0,
            "full_line_rate": 0.0, "full_request_rate": 0.0,
            "mean_line_fill": 0.5, "mean_request_fill": 0.5, "unmatched_line_count": 0.0,
        },
    )
    cfg_02 = build_strict_run_config(
        snap_02,
        algorithm="C",
        alpha=0.2,
        min_expiry_days=7,
        active_item_ids=all_active,
        metrics=prop_02.metrics,
        solver_override={
            "solver": "HiGHS via SciPy",
            "solver_version": "1.17.0",
            "solver_status": "OPTIMAL",
            "objective_bound": 0.5599999999999999,
            "mip_gap": 0.0,
            "primary_objective": 0.5599999999999999,
            "secondary_objective": 0.5,
            "solve_stages": 5,
            "tie_policy": "J,G,FIFO_LINE,PAIR_LEX",
            "reason": "computed",
            "stage_trace": [
                {"bound": 0.5599999999999999, "gap": 0.0, "stage": "J", "value": 0.5599999999999999},
                {"bound": 0.5, "gap": 0.0, "stage": "G", "value": 0.5},
                {"bound": 2.0000002500000056, "gap": 0.0, "stage": "line:1", "value": 2.0},
                {"bound": 2.0, "gap": 0.0, "stage": "line:2", "value": 2.0},
                {"bound": 2.0, "gap": 0.0, "stage": "pair:1:1", "value": 2.0},
            ],
        },
    )
    m02 = AllocationVerifier().verify_strict(
        snap_02,
        prop_02,
        config=cfg_02,
        active_policy_version="g5-spec-1.0-rc1",
        active_item_types=frozenset(all_active),
    )
    assert m02.verification_level == "ORACLE_PROVEN_OPTIMAL"

    # Tampered operator override must fail closed
    cfg_bad_op = _rehash_config(dict(cfg_02, attribute_operators={"pages": "eq"}))
    with pytest.raises(VerificationError) as e_op:
        AllocationVerifier().verify_strict(snap_02, prop_02, config=cfg_bad_op)
    assert e_op.value.code == "UNTRUSTED_OPERATOR_OVERRIDE"

    # Tampered edge_count must fail closed
    cfg_bad_edges = _rehash_config(dict(cfg_02, edge_count=99))
    with pytest.raises(VerificationError) as e_edge:
        AllocationVerifier().verify_strict(snap_02, prop_02, config=cfg_bad_edges)
    assert e_edge.value.code == "EDGE_COUNT_MISMATCH"

    # Active catalog drift must fail closed
    with pytest.raises(VerificationError) as e_cat:
        AllocationVerifier().verify_strict(
            snap_02,
            prop_02,
            config=cfg_02,
            active_item_types=frozenset({"NOTEBOOK"}),
        )
    assert e_cat.value.code == "CATALOG_ACTIVE_MISMATCH"

    # 2. Real G5 empty_C_05 shape (reason='no_demand', solver_status='TRIVIAL')
    snap_empty = Snapshot(
        as_of="2026-11-26T14:38:01.522668+00:00",
        items=[Supply(lot_id=1, item_type_id="NOTEBOOK", subtype="GRID", attributes={}, condition="GOOD", expiry_date=None, quantity=4)],
        requests=[],
    )
    prop_empty = Proposal(
        algorithm="C",
        lines=[],
        metrics={
            "E": 0.0, "F": 0.0, "G": 0.0, "J": 0.0,
            "coverage_any_line": 0.0, "coverage_any_request": 0.0,
            "full_line_rate": 0.0, "full_request_rate": 0.0,
            "mean_line_fill": 0.0, "mean_request_fill": 0.0, "unmatched_line_count": 0.0,
        },
    )
    cfg_empty = build_strict_run_config(
        snap_empty,
        algorithm="C",
        alpha=0.5,
        min_expiry_days=7,
        active_item_ids=all_active,
        metrics=prop_empty.metrics,
    )
    m_empty = AllocationVerifier().verify_strict(snap_empty, prop_empty, config=cfg_empty)
    assert m_empty.verification_level == "EMPTY_GRAPH_VERIFIED"

    # 3. Empty Algorithm A from G5 (reason='no_compatible_edge', solver_status='HEURISTIC')
    snap_no_edge = Snapshot(
        as_of="2026-11-26T14:38:01.522668+00:00",
        items=[Supply(lot_id=1, item_type_id="NOTEBOOK", subtype="GRID", attributes={}, condition="GOOD", expiry_date=None, quantity=4)],
        requests=[Demand(request_id=1, request_line_id=1, line_order=1, approved_at="2026-11-26T14:00:00Z", item_type_id="ERASER", subtype=None, requirements={}, min_condition="USABLE", quantity=2)],
    )
    prop_empty_a = Proposal(
        algorithm="A",
        lines=[],
        metrics=compute_independent_metrics(snap_no_edge, Proposal(algorithm="A", lines=[]), compatible_pairs=0, unmatched_line_count=1).to_reported_dict(),
    )
    cfg_empty_a = build_strict_run_config(
        snap_no_edge,
        algorithm="A",
        min_expiry_days=7,
        active_item_ids=all_active,
        metrics=prop_empty_a.metrics,
    )
    m_empty_a = AllocationVerifier().verify_strict(snap_no_edge, prop_empty_a, config=cfg_empty_a)
    assert m_empty_a.verification_level == "EMPTY_GRAPH_VERIFIED"


def test_r3_g4_weighted_backpack_reject_passes_item_quantity_and_g3_service_error_returns_422(reg_env):
    """G6-R3-06 & G6-R3-07: reject BACKPACK (qty=1, cost=6) passes quantity=1 to release_tokens; G3 ServiceError -> 422."""
    # 1. Weighted BACKPACK (cost=6, qty=1, held=6) -> reject releases 6 tokens by passing item_qty=1
    req_id, [line_id] = _seed_request(
        reg_env["recip_id"],
        lines=[{"item_type_id": "BACKPACK", "subtype": "SCHOOL", "quantity": 1, "token_cost": 6}],
        hold_tokens=True,
        assessment_status="UNAVAILABLE",
    )
    captured_quantities: list[int] = []

    class SpyG4Adapter(LocalRequestPortAdapter):
        def release_tokens(self, conn, request_line_id, quantity, event_key):
            captured_quantities.append(quantity)
            super().release_tokens(conn, request_line_id, quantity, event_key)

    out = ReviewService(request_service=SpyG4Adapter()).review_request(
        req_id,
        ReviewIn(decision="REJECTED", revision=1, reason="Reject weighted backpack"),
        admin_id=reg_env["admin_id"],
    )
    assert out.status == "REJECTED"
    assert captured_quantities == [1]  # Must pass item quantity (1), NOT token amount (6)
    with get_db() as conn:
        assert conn.execute("SELECT held FROM v_token_held WHERE request_line_id = ?", (line_id,)).fetchone()[0] == 0

    # 2. Simulated G3 port error on an otherwise valid lot must still map to 422 and roll back.
    # Source mismatch is now independently rejected by G6 before reaching the port.
    class ServiceError(Exception):
        def __init__(self, msg: str) -> None:
            self.status_code = 422
            self.code = "SOURCE_ATTRIBUTE_MISMATCH"
            super().__init__(msg)

    class RejectingG3Port:
        def create_approved_lots(self, conn, donation_id, payload):
            raise ServiceError("Lot attributes deviate from source donation line")

    form_id, [dline_id] = _seed_donation(
        reg_env["donor_id"],
        lines=[
            {
                "item_type_id": "NOTEBOOK",
                "subtype": "GRID",
                "attributes": {"pages": 100, "blank_pages": 100, "paper_size": "A4"},
                "condition": "GOOD",
                "quantity": 2,
            }
        ],
    )

    with pytest.raises(ReviewError) as exc_g3:
        ReviewService(inventory_service=RejectingG3Port()).review_donation(
            form_id,
            DonationReviewIn(
                decision="APPROVED",
                revision=1,
                reason="test port error mapping",
                lots=[
                    LotIn(
                        donation_line_id=dline_id,
                        item_type_id="NOTEBOOK",
                        subtype="GRID",
                        attributes={"pages": 100, "blank_pages": 100, "paper_size": "A4"},
                        quantity=2,
                        condition="GOOD",
                        expiry_date=None,
                    )
                ],
            ),
            admin_id=reg_env["admin_id"],
        )
    assert exc_g3.value.status_code == 422
    assert exc_g3.value.code == "SOURCE_ATTRIBUTE_MISMATCH"
    with get_db() as conn:
        assert conn.execute("SELECT status FROM donation_forms WHERE id = ?", (form_id,)).fetchone()[0] == "PENDING_REVIEW"
        assert conn.execute("SELECT count(*) FROM inventory_lots").fetchone()[0] == 0


def test_r4_all_seven_review_defenses_and_real_g4_cost_lock(reg_env):
    """Verify all 7 Round-3 follow-up defenses: active version, config/catalog/batch hashes, missing image, blocked lot, G4 cost lock."""
    c = reg_env["client"]
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '\"ACTIVE\"' WHERE key = 'policy_status'")
        conn.execute("INSERT OR REPLACE INTO settings(key, value_json) VALUES('g5_policy_version', '\"g5-spec-1.0-rc1\"')")
        conn.execute("INSERT OR REPLACE INTO settings(key, value_json) VALUES('min_expiry_days', '7')")

    lot_id = _seed_approved_lot(reg_env["donor_id"], reg_env["admin_id"], quantity=4)
    rl_id = _seed_approved_demand(reg_env["recip_id"], reg_env["admin_id"], quantity=4, token_cost=1)

    # Create a real G5 run via API
    r_prop = c.post("/api/v3/allocation/runs", json={"algorithm": "A"}, headers=reg_env["admin_hdr"])
    assert r_prop.status_code == 201, r_prop.text
    run_id = r_prop.json()["id"]

    with get_db() as conn:
        orig_cfg = json.loads(conn.execute("SELECT config_json FROM allocation_runs WHERE id = ?", (run_id,)).fetchone()[0])

    # 1. Missing active g5_policy_version -> 409 MISSING_ACTIVE_POLICY_VERSION
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM settings WHERE key IN ('g5_policy_version', 'allocation_policy_version')")
    r_no_ver = c.post(f"/api/v3/admin/allocation/runs/{run_id}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"])
    assert r_no_ver.status_code == 409
    assert "MISSING_ACTIVE_POLICY_VERSION" in r_no_ver.json()["detail"]

    with get_db(write=True) as conn:
        conn.execute("INSERT OR REPLACE INTO settings(key, value_json) VALUES('g5_policy_version', '\"g5-spec-1.0-rc1\"')")

    # 2. Tampered config_hash -> 422 CONFIG_HASH_MISMATCH
    with get_db(write=True) as conn:
        bad = dict(orig_cfg, config_hash="0" * 64)
        conn.execute("UPDATE allocation_runs SET config_json = ? WHERE id = ?", (json.dumps(bad), run_id))
    r_bad_cfg = c.post(f"/api/v3/admin/allocation/runs/{run_id}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"])
    assert r_bad_cfg.status_code == 422
    assert "CONFIG_HASH_MISMATCH" in r_bad_cfg.json()["detail"]

    # 3. Tampered catalog_hash (with recomputed config_hash) -> 422 CATALOG_HASH_MISMATCH
    with get_db(write=True) as conn:
        bad_cat = _rehash_config(dict(orig_cfg, catalog_hash="1" * 64))
        conn.execute("UPDATE allocation_runs SET config_json = ? WHERE id = ?", (json.dumps(bad_cat), run_id))
    r_bad_cat = c.post(f"/api/v3/admin/allocation/runs/{run_id}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"])
    assert r_bad_cat.status_code == 422
    assert "CATALOG_HASH_MISMATCH" in r_bad_cat.json()["detail"]

    # 4. Tampered batch_id (with recomputed config_hash) -> 422 BATCH_ID_MISMATCH
    with get_db(write=True) as conn:
        bad_batch = _rehash_config(dict(orig_cfg, batch_id="g5:" + ("2" * 64)))
        conn.execute("UPDATE allocation_runs SET config_json = ? WHERE id = ?", (json.dumps(bad_batch), run_id))
    r_bad_batch = c.post(f"/api/v3/admin/allocation/runs/{run_id}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"])
    assert r_bad_batch.status_code == 422
    assert "BATCH_ID_MISMATCH" in r_bad_batch.json()["detail"]

    # Restore genuine config -> approve -> mark READY -> block lot -> mark_received must fail 409 LOT_BLOCKED_UNSAFE
    with get_db(write=True) as conn:
        conn.execute("UPDATE allocation_runs SET config_json = ? WHERE id = ?", (json.dumps(orig_cfg), run_id))
    assert c.post(f"/api/v3/admin/allocation/runs/{run_id}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"]).status_code == 200
    cid = c.get("/api/v3/results", headers=reg_env["admin_hdr"]).json()[0]["commitment_id"]
    assert c.post(f"/api/v3/commitments/{cid}/ready", json={"event_key": "r4-ready", "quantity": 4, "reason": "ok"}, headers=reg_env["donor_hdr"]).status_code == 200

    # 6. Block lot for safety -> recipient receive must be blocked with 409 LOT_BLOCKED_UNSAFE
    with get_db(write=True) as conn:
        conn.execute("UPDATE inventory_lots SET status = 'BLOCKED' WHERE id = ?", (lot_id,))
    r_blk = c.post(f"/api/v3/commitments/{cid}/receive", json={"event_key": "r4-recv-blk", "quantity": 1, "reason": "try"}, headers=reg_env["recip_hdr"])
    assert r_blk.status_code == 409
    assert "LOT_BLOCKED_UNSAFE" in r_blk.json()["detail"]
    with get_db() as conn:
        assert conn.execute("SELECT received_quantity FROM commitments WHERE id = ?", (cid,)).fetchone()[0] == 0

    # 5. Missing evidence image file on disk -> Donor approval must fail 422 MISSING_EVIDENCE_IMAGE_FILE
    df_id, [dl_id] = _seed_donation(
        reg_env["donor_id"],
        lines=[{"item_type_id": "ERASER", "subtype": "GENERAL", "condition": "GOOD", "quantity": 2}],
    )
    with get_db() as conn:
        skey = conn.execute("SELECT storage_key FROM donation_images WHERE donation_line_id = ?", (dl_id,)).fetchone()[0]
    (db_mod.DB_PATH.parent / "uploads" / skey).unlink()

    r_miss_img = c.post(
        f"/api/v3/admin/reviews/donations/{df_id}",
        json={
            "decision": "APPROVED",
            "revision": 1,
            "reason": "missing file",
            "lots": [{"donation_line_id": dl_id, "item_type_id": "ERASER", "subtype": "GENERAL", "attributes": {}, "quantity": 2, "condition": "GOOD", "expiry_date": None}],
        },
        headers=reg_env["admin_hdr"],
    )
    assert r_miss_img.status_code == 422
    assert "MISSING_EVIDENCE_IMAGE_FILE" in r_miss_img.json()["detail"]
    with get_db() as conn:
        assert conn.execute("SELECT status FROM donation_forms WHERE id = ?", (df_id,)).fetchone()[0] == "PENDING_REVIEW"

    # 7. Real G4 submit locks NOTEBOOK token_cost=2 -> catalog changes to 5 -> G6 + real G4 approve consistently
    with get_db(write=True) as conn:
        conn.execute("UPDATE settings SET value_json = '100' WHERE key = 'monthly_tokens'")
        conn.execute("UPDATE settings SET value_json = '{}' WHERE key = 'family_caps'")
        conn.execute("UPDATE item_types SET token_cost = 2 WHERE id = 'NOTEBOOK'")
        req_out = create_request(
            conn,
            reg_env["recip_id"],
            RequestIn(
                purpose="Real G4 price lock test",
                lines=[RequestLineIn(item_type_id="NOTEBOOK", subtype="GRID", requirements={}, min_condition="USABLE", quantity=2)],
            ),
        )
        sub_out = prepare_submit(conn, reg_env["recip_id"], req_out.id)
        finalize_ai_assessment(
            conn,
            req_out.id,
            sub_out.revision,
            Assessment(status="NEEDS_REVIEW", summary="manual check", flags=["MANUAL_CHECK"]),
        )
        conn.execute("UPDATE item_types SET token_cost = 5 WHERE id = 'NOTEBOOK'")

    r_gf = c.post(
        f"/api/v3/admin/reviews/requests/{req_out.id}",
        json={"decision": "APPROVED", "revision": 1, "reason": "Approve with G4 TOKEN_COST_LOCKED"},
        headers=reg_env["admin_hdr"],
    )
    assert r_gf.status_code == 200, r_gf.text
    assert r_gf.json()["status"] == "APPROVED"
    assert r_gf.json()["lines"][0]["token_cost"] == 2
    assert rl_id > 0


def test_r5_all_six_blockers_provenance_catalog_images_and_default_g3_fail_closed(reg_env, tmp_path):
    """Reproduce every Round-5 negative probe (R5-01..R5-06) plus genuine SCHEDULED/skipped-stage positive checks."""
    c = reg_env["client"]
    with get_db(write=True) as conn:
        put_setting(conn, "policy_status", "ACTIVE")
        put_setting(conn, "g5_policy_version", "g5-spec-1.0-rc1")
        put_setting(conn, "min_expiry_days", 7)
        put_setting(conn, "monthly_tokens", 100)
        put_setting(conn, "family_caps", {})
        put_setting(conn, "policy_version", 1)

    lot_id = _seed_approved_lot(reg_env["donor_id"], reg_env["admin_id"], quantity=4)
    rl_id = _seed_approved_demand(reg_env["recip_id"], reg_env["admin_id"], quantity=4, token_cost=1)

    r_prop = c.post("/api/v3/allocation/runs", json={"algorithm": "C", "alpha": 0.5}, headers=reg_env["admin_hdr"])
    assert r_prop.status_code == 201, r_prop.text
    run_id = r_prop.json()["id"]
    with get_db() as conn:
        orig_cfg = json.loads(conn.execute("SELECT config_json FROM allocation_runs WHERE id = ?", (run_id,)).fetchone()[0])

    def _set_cfg(cfg: dict, *, rehash: bool = True) -> None:
        out = _rehash_config(cfg) if rehash else dict(cfg)
        with get_db(write=True) as conn:
            conn.execute("UPDATE allocation_runs SET config_json = ? WHERE id = ?", (json.dumps(out), run_id))

    def _assert_rejected(expected_status: int) -> None:
        res = c.post(f"/api/v3/admin/allocation/runs/{run_id}/decision", json={"decision": "APPROVED"}, headers=reg_env["admin_hdr"])
        assert res.status_code == expected_status, f"Expected {expected_status}, got {res.status_code}: {res.text}"
        with get_db() as conn:
            assert conn.execute("SELECT count(*) FROM commitments").fetchone()[0] == 0

    # --- R5-01: missing provenance fields & strip legacy bypass ---
    _set_cfg({k: v for k, v in orig_cfg.items() if k != "config_hash"}, rehash=False)
    _assert_rejected(422)

    for drop_key in ("catalog_hash", "state_hash", "trigger_key", "active_item_ids", "catalog_context"):
        mod = dict(orig_cfg)
        mod.pop(drop_key, None)
        _set_cfg(mod, rehash=True)
        _assert_rejected(422)

    stripped = {
        k: v
        for k, v in orig_cfg.items()
        if k not in ("config_hash", "catalog_hash", "state_hash", "trigger_key", "catalog_context", "active_item_ids")
    }
    stripped["batch_id"] = "arbitrary"
    _set_cfg(stripped, rehash=False)
    _assert_rejected(422)

    # Alias-only setting without g5_policy_version must fail closed (409)
    _set_cfg(orig_cfg, rehash=False)
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM settings WHERE key = 'g5_policy_version'")
        put_setting(conn, "allocation_policy_version", "g5-spec-1.0-rc1")
    _assert_rejected(409)
    with get_db(write=True) as conn:
        conn.execute("DELETE FROM settings WHERE key = 'allocation_policy_version'")
        put_setting(conn, "g5_policy_version", "g5-spec-1.0-rc1")

    # --- R5-02: trigger_key tampering on MANUAL run ---
    for bad_tk in ("arbitrary", "schedule:garbage", "schedule:2026-11-27:09:00"):
        _set_cfg(dict(orig_cfg, trigger_key=bad_tk), rehash=True)
        _assert_rejected(422)

    # --- R5-03: forged, duplicate, or proposal-contradicting stage_trace rejected ---
    bad_trace = list(orig_cfg["stage_trace"]) + [{"stage": "invented", "value": 0.0, "gap": 0.0, "bound": 0.0}]
    _set_cfg(dict(orig_cfg, stage_trace=bad_trace, solve_stages=len(bad_trace)), rehash=True)
    _assert_rejected(422)

    dup_trace = list(orig_cfg["stage_trace"])[:2] + [
        {"stage": f"line:{rl_id}", "value": 4.0, "gap": 0.0, "bound": 4.0},
        {"stage": f"line:{rl_id}", "value": 4.0, "gap": 0.0, "bound": 4.0},
    ]
    _set_cfg(dict(orig_cfg, stage_trace=dup_trace, solve_stages=len(dup_trace)), rehash=True)
    _assert_rejected(422)

    wrong_val_trace = list(orig_cfg["stage_trace"])[:2] + [
        {"stage": f"line:{rl_id}", "value": 1.0, "gap": 0.0, "bound": 1.0},
    ]
    _set_cfg(dict(orig_cfg, stage_trace=wrong_val_trace, solve_stages=len(wrong_val_trace)), rehash=True)
    _assert_rejected(422)

    # --- R5-04: live catalog drift (definition_json, name, unit) & min_expiry_days drift ---
    _set_cfg(orig_cfg, rehash=False)
    with get_db() as conn:
        orig_nb = dict(conn.execute("SELECT name, unit, definition_json FROM item_types WHERE id = 'NOTEBOOK'").fetchone())

    for col, bad_val in (("definition_json", "{}"), ("name", "Changed"), ("unit", "changed")):
        with get_db(write=True) as conn:
            conn.execute(f"UPDATE item_types SET {col} = ? WHERE id = 'NOTEBOOK'", (bad_val,))
        _assert_rejected(409)
        with get_db(write=True) as conn:
            conn.execute(
                "UPDATE item_types SET name = ?, unit = ?, definition_json = ? WHERE id = 'NOTEBOOK'",
                (orig_nb["name"], orig_nb["unit"], orig_nb["definition_json"]),
            )

    # Policy min_expiry_days drift -> 409 STALE_POLICY_EXPIRY
    with get_db(write=True) as conn:
        put_setting(conn, "min_expiry_days", 14)
    _assert_rejected(409)
    with get_db(write=True) as conn:
        put_setting(conn, "min_expiry_days", 7)

    # Genuine SCHEDULED run (with legitimate G5 skipped stages [J, G]) still approves even if schedule_local changes later
    _seed_approved_lot(reg_env["donor_id"], reg_env["admin_id"], item_type_id="ERASER", subtype="GENERAL", quantity=2)
    with get_db(write=True) as conn:
        put_setting(conn, "schedule_local", "09:30")
        put_setting(conn, "scheduled_algorithm", "C")
        put_setting(conn, "g5_scheduled_alpha", 0.2)
    sched_run = create_run(
        RunIn(algorithm="C", alpha=0.2),
        actor_id=None,
        triggered_by="SCHEDULED",
        now=datetime(2026, 11, 27, 2, 30, 0, tzinfo=timezone.utc),  # 09:30 VN
    )
    assert sched_run.id != run_id
    with get_db(write=True) as conn:
        put_setting(conn, "schedule_local", "18:00")
    r_sched_ok = c.post(
        f"/api/v3/admin/allocation/runs/{sched_run.id}/decision",
        json={"decision": "APPROVED", "reason": "genuine scheduled"},
        headers=reg_env["admin_hdr"],
    )
    assert r_sched_ok.status_code == 200, r_sched_ok.text
    assert reconcile_database().ok is True

    # --- R5-05: header-only PNG & outside-root absolute path rejected with 0 lots & no path leak ---
    df_hdr, [dl_hdr] = _seed_donation(
        reg_env["donor_id"],
        lines=[{"item_type_id": "ERASER", "subtype": "GENERAL", "condition": "GOOD", "quantity": 2}],
    )
    with get_db(write=True) as conn:
        skey = conn.execute("SELECT storage_key FROM donation_images WHERE donation_line_id = ?", (dl_hdr,)).fetchone()[0]
        fake_png = b"\x89PNG\r\n\x1a\nnot an image"
        (db_mod.DB_PATH.parent / "uploads" / skey).write_bytes(fake_png)
        conn.execute(
            "UPDATE donation_images SET byte_size = ?, sha256 = ? WHERE donation_line_id = ?",
            (len(fake_png), hashlib.sha256(fake_png).hexdigest(), dl_hdr),
        )
    svc_with_g3 = ReviewService(inventory_service=LocalInventoryPortAdapter(), request_service=g4_request_service)
    with pytest.raises(ReviewError) as exc_hdr:
        svc_with_g3.review_donation(
            df_hdr,
            DonationReviewIn(
                decision="APPROVED",
                revision=1,
                reason="header only",
                lots=[LotIn(donation_line_id=dl_hdr, item_type_id="ERASER", subtype="GENERAL", attributes={}, quantity=2, condition="GOOD", expiry_date=None)],
            ),
            admin_id=reg_env["admin_id"],
        )
    assert exc_hdr.value.status_code == 422
    assert exc_hdr.value.code == "CORRUPT_EVIDENCE_IMAGE"

    # Absolute path outside trusted upload root must fail closed and never leak private path
    outside_file = tmp_path / "secret_outside.png"
    df_out, [dl_out] = _seed_donation(
        reg_env["donor_id"],
        lines=[{"item_type_id": "ERASER", "subtype": "GENERAL", "condition": "GOOD", "quantity": 1}],
    )
    with get_db(write=True) as conn:
        row_img = conn.execute("SELECT storage_key FROM donation_images WHERE donation_line_id = ?", (dl_out,)).fetchone()
        raw_valid = (db_mod.DB_PATH.parent / "uploads" / row_img["storage_key"]).read_bytes()
        outside_file.write_bytes(raw_valid)
        conn.execute("UPDATE donation_images SET storage_key = ? WHERE donation_line_id = ?", (str(outside_file), dl_out))
    with pytest.raises(ReviewError) as exc_out:
        svc_with_g3.review_donation(
            df_out,
            DonationReviewIn(
                decision="APPROVED",
                revision=1,
                reason="outside root",
                lots=[LotIn(donation_line_id=dl_out, item_type_id="ERASER", subtype="GENERAL", attributes={}, quantity=1, condition="GOOD", expiry_date=None)],
            ),
            admin_id=reg_env["admin_id"],
        )
    assert exc_out.value.status_code == 422
    assert str(outside_file) not in exc_out.value.message

    # --- R5-06: default ReviewService without real G3 fails closed (503, 0 lots) on APPROVED, still allows REJECTED ---
    df_nog3, [dl_nog3] = _seed_donation(
        reg_env["donor_id"],
        lines=[{"item_type_id": "ERASER", "subtype": "GENERAL", "condition": "GOOD", "quantity": 2}],
    )
    svc_no_g3 = ReviewService(request_service=g4_request_service)
    with pytest.raises(ReviewError) as exc_nog3:
        svc_no_g3.review_donation(
            df_nog3,
            DonationReviewIn(
                decision="APPROVED",
                revision=1,
                reason="no g3",
                lots=[LotIn(donation_line_id=dl_nog3, item_type_id="ERASER", subtype="GENERAL", attributes={}, quantity=2, condition="GOOD", expiry_date=None)],
            ),
            admin_id=reg_env["admin_id"],
        )
    assert exc_nog3.value.status_code == 503
    assert exc_nog3.value.code == "INVENTORY_SERVICE_UNAVAILABLE"
    with get_db() as conn:
        assert conn.execute("SELECT status FROM donation_forms WHERE id = ?", (df_nog3,)).fetchone()[0] == "PENDING_REVIEW"
        assert conn.execute("SELECT count(*) FROM inventory_lots WHERE donation_line_id = ?", (dl_nog3,)).fetchone()[0] == 0

    rej_out = svc_no_g3.review_donation(
        df_nog3,
        DonationReviewIn(decision="REJECTED", revision=1, reason="blurry photo", lots=[]),
        admin_id=reg_env["admin_id"],
    )
    assert rej_out.status == "REJECTED"
    assert lot_id > 0
def test_r6_01_pillow_fail_closed_and_empty_pixel_png_rejected(reg_env):
    """R6-01: missing Pillow fails closed (503, 0 lots); valid-CRC empty-pixel PNG rejected (422, 0 lots)."""
    import builtins, struct, zlib
    from unittest.mock import patch
    from app.v3.review_service import _decode_and_verify_image_bytes

    def _chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    empty_px_png = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(b""))
        + _chunk(b"IEND", b"")
    )
    orig_import = builtins.__import__

    def _no_pil(name, *a, **kw):
        if name == "PIL" or name.startswith("PIL."):
            raise ImportError("simulated missing Pillow")
        return orig_import(name, *a, **kw)

    # 1. With Pillow: valid-CRC PNG with empty pixel stream -> 422 CORRUPT_EVIDENCE_IMAGE
    with pytest.raises(ReviewError) as e_corrupt:
        _decode_and_verify_image_bytes("image/png", empty_px_png, 1)
    assert e_corrupt.value.status_code == 422
    assert e_corrupt.value.code == "CORRUPT_EVIDENCE_IMAGE"

    # 2. Missing Pillow on valid donation -> 503 IMAGE_DECODER_UNAVAILABLE, 0 lots, form still PENDING_REVIEW
    df_id, [dl_id] = _seed_donation(
        reg_env["donor_id"],
        lines=[{"item_type_id": "ERASER", "subtype": "GENERAL", "condition": "GOOD", "quantity": 2}],
    )
    svc = ReviewService(inventory_service=LocalInventoryPortAdapter(), request_service=g4_request_service)
    payload = DonationReviewIn(
        decision="APPROVED",
        revision=1,
        reason="approve",
        lots=[LotIn(donation_line_id=dl_id, item_type_id="ERASER", subtype="GENERAL", attributes={}, quantity=2, condition="GOOD", expiry_date=None)],
    )
    with patch("builtins.__import__", side_effect=_no_pil):
        with pytest.raises(ReviewError) as e_nopil:
            svc.review_donation(df_id, payload, admin_id=reg_env["admin_id"])
    assert e_nopil.value.status_code == 503
    assert e_nopil.value.code == "IMAGE_DECODER_UNAVAILABLE"
    with get_db() as conn:
        assert conn.execute("SELECT status FROM donation_forms WHERE id = ?", (df_id,)).fetchone()[0] == "PENDING_REVIEW"
        assert conn.execute("SELECT count(*) FROM inventory_lots WHERE donation_line_id = ?", (dl_id,)).fetchone()[0] == 0

    # 3. Once Pillow is available again, same form can be approved cleanly (R6-A10)
    ok = svc.review_donation(df_id, payload, admin_id=reg_env["admin_id"])
    assert ok.status == "APPROVED"