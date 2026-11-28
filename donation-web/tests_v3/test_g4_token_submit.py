import json
import time
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.v3 import database as db
from app.v3.auth import create_admin
from app.v3.contracts import Assessment, ReviewIn
from app.v3.request_service import enter_queue, finalize_ai_assessment
from app.v3.routers.requests import get_ai_service
from app.v3.token_service import release_tokens, settle_tokens
from main import app


@pytest.fixture(autouse=True)
def local_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'v3_g4_tokens.db')


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def register_and_login(client: TestClient, username: str, role: str) -> dict[str, str]:
    payload = {
        'username': username,
        'display_name': username,
        'password': 'local-test-pass-123',
        'role': role,
    }
    assert client.post('/api/v3/auth/register', json=payload).status_code == 201
    res = client.post(
        '/api/v3/auth/login',
        json={'username': username, 'password': payload['password']},
    )
    assert res.status_code == 200
    return {'Authorization': 'Bearer ' + res.json()['access_token']}


def admin_headers(client: TestClient, username: str = 'g4admin') -> dict[str, str]:
    create_admin(username, 'G4 Admin', 'local-test-pass-123')
    res = client.post(
        '/api/v3/auth/login',
        json={'username': username, 'password': 'local-test-pass-123'},
    )
    assert res.status_code == 200
    return {'Authorization': 'Bearer ' + res.json()['access_token']}


def activate_test_policy(monthly_tokens: int = 20, family_caps: dict | None = None) -> None:
    with db.get_db(write=True) as conn:
        conn.execute(
            "UPDATE settings SET value_json=? WHERE key='policy_status'",
            (json.dumps('ACTIVE'),),
        )
        conn.execute(
            "UPDATE settings SET value_json=? WHERE key='monthly_tokens'",
            (json.dumps(monthly_tokens),),
        )
        if family_caps is not None:
            conn.execute(
                "UPDATE settings SET value_json=? WHERE key='family_caps'",
                (json.dumps(family_caps),),
            )


class StubAI:
    def __init__(self, status: str = 'PASS', flags: list[str] | None = None, fail: bool = False):
        self.status = status
        self.flags = flags or []
        self.fail = fail
        self.provider = 'test-ai'
        self.model = 'stub-v1'

    def assess_request(self, form):
        if self.fail:
            raise RuntimeError('AI timeout')
        return Assessment(status=self.status, summary='stubbed', flags=self.flags)


def notebook_payload(qty: int = 3) -> dict:
    return {
        'purpose': 'Need notebooks',
        'lines': [
            {
                'item_type_id': 'NOTEBOOK',
                'subtype': None,
                'requirements': {},
                'quantity': qty,
                'min_condition': 'USABLE',
            }
        ],
    }


def test_draft_policy_fails_closed(client):
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    form_id = client.post('/api/v3/requests', headers=r1, json=notebook_payload(2)).json()['id']

    assert client.get('/api/v3/tokens', headers=r1).status_code == 409
    assert client.post(f'/api/v3/requests/{form_id}/submit', headers=r1).status_code == 409

    with db.get_db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM token_events').fetchone()[0] == 0
        assert conn.execute('SELECT status FROM request_forms WHERE id=?', (form_id,)).fetchone()[0] == 'DRAFT'


def test_submit_ai_pass_auto_approves_and_queues(client):
    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    admin = admin_headers(client)
    form_id = client.post('/api/v3/requests', headers=r1, json=notebook_payload(5)).json()['id']

    sub = client.post(f'/api/v3/requests/{form_id}/submit', headers=r1)
    assert sub.status_code == 200
    body = sub.json()
    assert body['status'] == 'APPROVED'
    assert body['approved_at'] is not None
    assert body['lines'][0]['approved_quantity'] == 5
    assert body['lines'][0]['remaining_quantity'] == 5

    tok = client.get('/api/v3/tokens', headers=r1).json()
    assert tok['allowance'] == 20
    assert tok['held'] == 5
    assert tok['used'] == 0
    assert tok['available'] == 15

    queue = client.get('/api/v3/queue', headers=admin).json()
    assert len(queue) == 1
    assert queue[0]['request_id'] == form_id
    assert queue[0]['quantity'] == 5


def test_submit_ai_unavailable_or_flags_routes_to_needs_review_and_admin_exception(client):
    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(fail=True)

    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    admin = admin_headers(client)
    form_id = client.post('/api/v3/requests', headers=r1, json=notebook_payload(4)).json()['id']

    sub = client.post(f'/api/v3/requests/{form_id}/submit', headers=r1)
    assert sub.status_code == 200
    assert sub.json()['status'] == 'NEEDS_REVIEW'
    assert client.get('/api/v3/queue', headers=admin).json() == []

    with db.get_db(write=True) as conn:
        admin_id = conn.execute("SELECT id FROM users WHERE role='ADMIN'").fetchone()['id']
        out = enter_queue(
            conn,
            form_id,
            ReviewIn(decision='APPROVED', revision=1, reason='Verified manually'),
            admin_id=admin_id,
        )
    assert out.status == 'APPROVED'
    assert len(client.get('/api/v3/queue', headers=admin).json()) == 1


def test_insufficient_quota_and_family_cap_block_without_partial_hold(client):
    activate_test_policy(monthly_tokens=10, family_caps={'BAG': 1})
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    too_expensive = client.post('/api/v3/requests', headers=r1, json=notebook_payload(11)).json()['id']
    assert client.post(f'/api/v3/requests/{too_expensive}/submit', headers=r1).status_code == 409

    cap_exceeded = client.post(
        '/api/v3/requests',
        headers=r1,
        json={
            'purpose': 'Need bags',
            'lines': [
                {
                    'item_type_id': 'BACKPACK',
                    'subtype': 'SCHOOL',
                    'requirements': {},
                    'quantity': 2,
                    'min_condition': 'USABLE',
                }
            ],
        },
    ).json()['id']
    assert client.post(f'/api/v3/requests/{cap_exceeded}/submit', headers=r1).status_code == 409

    with db.get_db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM token_events').fetchone()[0] == 0


def test_stale_ai_result_is_ignored(client):
    activate_test_policy(monthly_tokens=20)
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    form_id = client.post('/api/v3/requests', headers=r1, json=notebook_payload(2)).json()['id']

    with db.get_db(write=True) as conn:
        out = finalize_ai_assessment(
            conn,
            form_id,
            expected_revision=1,
            assessment=Assessment(status='PASS', summary='late'),
        )
    assert out.status == 'DRAFT'


def test_settle_release_idempotency_and_cancel(client):
    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    form = client.post('/api/v3/requests', headers=r1, json=notebook_payload(5)).json()
    form_id = form['id']
    line_id = form['lines'][0]['id']
    assert client.post(f'/api/v3/requests/{form_id}/submit', headers=r1).status_code == 200

    with db.get_db(write=True) as conn:
        settle_tokens(conn, line_id, 2, 'handover-1')
        settle_tokens(conn, line_id, 2, 'handover-1')  # idempotent retry
        with pytest.raises(HTTPException) as exc:
            settle_tokens(conn, line_id, 1, 'handover-1')  # conflicting payload
        assert exc.value.status_code == 409

        release_tokens(conn, line_id, 1, 'release-1')
        with pytest.raises(HTTPException) as exc2:
            release_tokens(conn, line_id, 5, 'release-too-much')
        assert exc2.value.status_code == 409

    tok = client.get('/api/v3/tokens', headers=r1).json()
    assert tok['held'] == 2
    assert tok['used'] == 2
    assert tok['available'] == 16

    # Held is now 2 while remaining_quantity is 5 -> cancel must fail closed (409) without clamping
    assert client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1).status_code == 409

    # Clean APPROVED form with full hold cancels cleanly and releases all held tokens
    form2 = client.post('/api/v3/requests', headers=r1, json=notebook_payload(3)).json()
    form2_id = form2['id']
    assert client.post(f'/api/v3/requests/{form2_id}/submit', headers=r1).status_code == 200
    cancelled = client.post(f'/api/v3/requests/{form2_id}/cancel', headers=r1)
    assert cancelled.status_code == 200
    assert cancelled.json()['status'] == 'CANCELLED'
    assert cancelled.json()['lines'][0]['remaining_quantity'] == 0

    tok_after = client.get('/api/v3/tokens', headers=r1).json()
    assert tok_after['held'] == 2
    assert tok_after['used'] == 2
    assert tok_after['available'] == 16


def test_month_rollover_hold_and_consume(client):
    from datetime import datetime, timezone
    from app.v3.token_service import get_token_balance, record_token_event

    activate_test_policy(monthly_tokens=20)
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    form = client.post('/api/v3/requests', headers=r1, json=notebook_payload(5)).json()
    line_id = form['lines'][0]['id']

    with db.get_db(write=True) as conn:
        recipient_id = conn.execute("SELECT id FROM users WHERE username='rec1'").fetchone()['id']
        record_token_event(conn, line_id, 'HOLD', 5, 'hold-nov', period='2026-11')
        nov = get_token_balance(conn, recipient_id, period='2026-11')
        assert (nov.held, nov.used, nov.available) == (5, 0, 15)

        record_token_event(conn, line_id, 'CONSUME', 3, 'consume-dec', period='2026-12')
        nov_after = get_token_balance(conn, recipient_id, period='2026-11')
        dec = get_token_balance(conn, recipient_id, period='2026-12')
        assert (nov_after.held, nov_after.used, nov_after.available) == (2, 0, 18)
        assert (dec.held, dec.used, dec.available) == (2, 3, 15)


def test_cancel_approved_preserves_open_commitment(client):
    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    donor = register_and_login(client, 'donor1', 'DONOR')
    assert donor  # donor user created
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    admin_headers(client)

    form = client.post('/api/v3/requests', headers=r1, json=notebook_payload(5)).json()
    form_id = form['id']
    line_id = form['lines'][0]['id']
    assert client.post(f'/api/v3/requests/{form_id}/submit', headers=r1).status_code == 200

    with db.get_db(write=True) as conn:
        donor_id = conn.execute("SELECT id FROM users WHERE username='donor1'").fetchone()['id']
        admin_id = conn.execute("SELECT id FROM users WHERE role='ADMIN'").fetchone()['id']
        don_id = conn.execute("INSERT INTO donation_forms(donor_id) VALUES(?)", (donor_id,)).lastrowid
        don_line_id = conn.execute(
            "INSERT INTO donation_lines(donation_id,line_order,item_type_id,subtype,attributes_json,condition,quantity,approved_quantity) VALUES(?,1,'NOTEBOOK','GRID','{}','GOOD',2,2)",
            (don_id,),
        ).lastrowid
        conn.execute(
            "INSERT INTO review_records(donation_id,revision,admin_id,source,decision) VALUES(?,1,?,'ADMIN','APPROVED')",
            (don_id, admin_id),
        )
        conn.execute(
            "UPDATE donation_forms SET status='APPROVED', approved_at='2026-11-25T10:00:00.000Z' WHERE id=?",
            (don_id,),
        )
        lot_id = conn.execute(
            "INSERT INTO inventory_lots(donation_line_id,item_type_id,subtype,attributes_json,condition,approved_quantity) VALUES(?,'NOTEBOOK','GRID','{}','GOOD',2)",
            (don_line_id,),
        ).lastrowid
        run_id = conn.execute("INSERT INTO allocation_runs(algorithm,snapshot_json,triggered_by) VALUES('A','{}','MANUAL')").lastrowid
        alloc_line_id = conn.execute(
            'INSERT INTO allocation_lines(run_id,lot_id,request_line_id,quantity) VALUES(?,?,?,2)',
            (run_id, lot_id, line_id),
        ).lastrowid
        conn.execute(
            "UPDATE allocation_runs SET status='APPROVED', approved_by=?, approved_at='2026-11-25T10:05:00.000Z' WHERE id=?",
            (admin_id, run_id),
        )
        conn.execute('INSERT INTO commitments(allocation_line_id,quantity) VALUES(?,2)', (alloc_line_id,))

    res = client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1)
    assert res.status_code == 200
    body = res.json()
    assert body['status'] == 'APPROVED'
    assert body['lines'][0]['reserved_quantity'] == 2
    assert body['lines'][0]['remaining_quantity'] == 0

    tok = client.get('/api/v3/tokens', headers=r1).json()
    assert tok['held'] == 2
    assert tok['available'] == 18


def test_admin_enter_queue_revalidates_hard_rules(client):
    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='NEEDS_REVIEW', flags=['clarify'])

    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    admin_headers(client)
    form_id = client.post('/api/v3/requests', headers=r1, json=notebook_payload(2)).json()['id']
    assert client.post(f'/api/v3/requests/{form_id}/submit', headers=r1).json()['status'] == 'NEEDS_REVIEW'

    with db.get_db(write=True) as conn:
        admin_id = conn.execute("SELECT id FROM users WHERE role='ADMIN'").fetchone()['id']
        conn.execute("UPDATE item_types SET active=0 WHERE id='NOTEBOOK'")
        with pytest.raises(HTTPException) as exc:
            enter_queue(
                conn,
                form_id,
                ReviewIn(decision='APPROVED', revision=1, reason='Override'),
                admin_id=admin_id,
            )
        assert exc.value.status_code == 422


def test_concurrent_submit_respects_quota(client):
    from concurrent.futures import ThreadPoolExecutor

    activate_test_policy(monthly_tokens=5)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    f1 = client.post('/api/v3/requests', headers=r1, json=notebook_payload(4)).json()['id']
    f2 = client.post('/api/v3/requests', headers=r1, json=notebook_payload(4)).json()['id']

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda fid: client.post(f'/api/v3/requests/{fid}/submit', headers=r1).status_code, [f1, f2]))

    assert sorted(results) == [200, 409]
    tok = client.get('/api/v3/tokens', headers=r1).json()
    assert tok['held'] == 4
    assert tok['available'] == 1


def test_p0_01_enter_queue_blocks_underheld_and_supports_ports_signature(client):
    activate_test_policy(monthly_tokens=100)
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    admin_headers(client)

    form = client.post('/api/v3/requests', headers=r1, json=notebook_payload(30)).json()
    form_id = form['id']
    line_id = form['lines'][0]['id']

    with db.get_db(write=True) as conn:
        admin_id = conn.execute("SELECT id FROM users WHERE role='ADMIN'").fetchone()['id']
        conn.execute("UPDATE request_forms SET status='NEEDS_REVIEW' WHERE id=?", (form_id,))
        conn.execute(
            "INSERT INTO ai_assessments(request_id,revision,status,provider,model,result_json) VALUES(?, 1, 'NEEDS_REVIEW', 'test', 'test', '{}')",
            (form_id,),
        )
        conn.execute(
            "INSERT INTO token_events(request_line_id,kind,amount,event_key,period) VALUES(?, 'HOLD', 1, 'underheld-1', '2026-11')",
            (line_id,),
        )
        with pytest.raises(HTTPException) as exc:
            enter_queue(
                conn,
                form_id,
                ReviewIn(decision='APPROVED', revision=1, reason='Should fail'),
                admin_id=admin_id,
            )
        assert exc.value.status_code == 409

        # Fix hold to exact 30, write review_record first (G6 style), then call enter_queue without admin_id
        conn.execute(
            "INSERT INTO token_events(request_line_id,kind,amount,event_key,period) VALUES(?, 'HOLD', 29, 'exact-hold-29', '2026-11')",
            (line_id,),
        )
        conn.execute(
            "INSERT INTO review_records(request_id,revision,admin_id,source,decision,reason) VALUES(?, 1, ?, 'ADMIN', 'APPROVED', 'G6 pre-review')",
            (form_id, admin_id),
        )
        out = enter_queue(conn, form_id, ReviewIn(decision='APPROVED', revision=1, reason='G6 pre-review'))
        assert out.status == 'APPROVED'


def test_family_cap_uses_held_plus_current_month_consumed(client):
    from app.v3.token_service import local_period, record_token_event

    activate_test_policy(monthly_tokens=20, family_caps={'BAG': 1})
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    bag_payload = {
        'purpose': 'Need a bag',
        'lines': [
            {
                'item_type_id': 'BACKPACK',
                'subtype': 'SCHOOL',
                'requirements': {},
                'quantity': 1,
                'min_condition': 'USABLE',
            }
        ],
    }
    f1 = client.post('/api/v3/requests', headers=r1, json=bag_payload).json()
    assert client.post(f"/api/v3/requests/{f1['id']}/submit", headers=r1).status_code == 200

    # Consume f1 in the current month -> family cap BAG=1 is still reached for this month
    with db.get_db(write=True) as conn:
        record_token_event(conn, f1['lines'][0]['id'], 'CONSUME', 6, 'consume-bag-1', period=local_period())

    f2 = client.post('/api/v3/requests', headers=r1, json=bag_payload).json()
    assert client.post(f"/api/v3/requests/{f2['id']}/submit", headers=r1).status_code == 409


def test_p0_03_ledger_idempotency_after_exhausting_quota_and_held(client):
    from app.v3.token_service import hold_tokens

    activate_test_policy(monthly_tokens=20)
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')

    form_hold = client.post('/api/v3/requests', headers=r1, json=notebook_payload(20)).json()
    with db.get_db(write=True) as conn:
        hold_tokens(conn, form_hold['id'])
        # Quota is now 0; retrying exact same HOLD must be an idempotent no-op
        hold_tokens(conn, form_hold['id'])
        events_after_hold = conn.execute('SELECT COUNT(*) FROM token_events').fetchone()[0]
        assert events_after_hold == 1

    tok = client.get('/api/v3/tokens', headers=r1).json()
    assert (tok['held'], tok['used'], tok['available']) == (20, 0, 0)

    # Settle full held on a separate line (cancel/release first to free quota)
    with db.get_db(write=True) as conn:
        release_tokens(conn, form_hold['lines'][0]['id'], 20, 'rel-full-20')
        # Held is now 0; retrying exact same RELEASE must be an idempotent no-op
        release_tokens(conn, form_hold['lines'][0]['id'], 20, 'rel-full-20')

    form_consume = client.post('/api/v3/requests', headers=r1, json=notebook_payload(3)).json()
    line_id = form_consume['lines'][0]['id']
    with db.get_db(write=True) as conn:
        hold_tokens(conn, form_consume['id'])
        settle_tokens(conn, line_id, 3, 'consume-full-3')
        # Held is now 0; retrying exact same CONSUME must be an idempotent no-op
        settle_tokens(conn, line_id, 3, 'consume-full-3')
        with pytest.raises(HTTPException) as exc:
            settle_tokens(conn, line_id, 2, 'consume-full-3')
        assert exc.value.status_code == 409

    tok2 = client.get('/api/v3/tokens', headers=r1).json()
    assert (tok2['held'], tok2['used'], tok2['available']) == (0, 3, 17)


def test_p0_04_enter_queue_blocks_pending_ai_and_missing_assessment(client):
    activate_test_policy(monthly_tokens=20)
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    admin_headers(client)

    form = client.post('/api/v3/requests', headers=r1, json=notebook_payload(2)).json()
    form_id = form['id']

    with db.get_db(write=True) as conn:
        admin_id = conn.execute("SELECT id FROM users WHERE role='ADMIN'").fetchone()['id']
        conn.execute("UPDATE request_forms SET status='PENDING_AI' WHERE id=?", (form_id,))
        with pytest.raises(HTTPException) as exc_pending:
            enter_queue(
                conn,
                form_id,
                ReviewIn(decision='APPROVED', revision=1, reason='Skip AI'),
                admin_id=admin_id,
            )
        assert exc_pending.value.status_code == 409

        conn.execute("UPDATE request_forms SET status='NEEDS_REVIEW' WHERE id=?", (form_id,))
        with pytest.raises(HTTPException) as exc_no_ai:
            enter_queue(
                conn,
                form_id,
                ReviewIn(decision='APPROVED', revision=1, reason='No AI record'),
                admin_id=admin_id,
            )
        assert exc_no_ai.value.status_code == 409

        conn.execute(
            "INSERT INTO ai_assessments(request_id,revision,status,provider,model,result_json) VALUES(?, 1, 'UNAVAILABLE', 'test', 'test', '{}')",
            (form_id,),
        )
        with pytest.raises(HTTPException) as exc_no_review:
            enter_queue(conn, form_id, ReviewIn(decision='REJECTED', revision=1, reason='Missing record'))
        assert exc_no_review.value.status_code == 422


def test_p0_02_finalize_revalidation_failure_routes_to_needs_review_and_saves_assessment(client):
    from app.v3.request_service import prepare_submit

    activate_test_policy(monthly_tokens=20)
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    form_id = client.post('/api/v3/requests', headers=r1, json=notebook_payload(2)).json()['id']

    with db.get_db(write=True) as conn:
        prepare_submit(conn, 1, form_id)
        conn.execute("UPDATE item_types SET active=0 WHERE id='NOTEBOOK'")
        out = finalize_ai_assessment(
            conn,
            form_id,
            expected_revision=1,
            assessment=Assessment(status='PASS', summary='Looks good'),
        )
        assert out.status == 'NEEDS_REVIEW'
        ai_row = conn.execute('SELECT status FROM ai_assessments WHERE request_id=?', (form_id,)).fetchone()
        assert ai_row is not None and ai_row['status'] == 'PASS'
        rev_count = conn.execute(
            'SELECT COUNT(*) FROM review_records WHERE request_id=?',
            (form_id,),
        ).fetchone()[0]
        assert rev_count == 0


def test_pre_hold_cost_refresh_and_post_hold_immutable(client):
    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    draft = client.post('/api/v3/requests', headers=r1, json=notebook_payload(2)).json()
    assert draft['lines'][0]['token_cost'] == 1

    with db.get_db(write=True) as conn:
        conn.execute("UPDATE item_types SET token_cost=3 WHERE id='NOTEBOOK'")

    sub = client.post(f"/api/v3/requests/{draft['id']}/submit", headers=r1)
    assert sub.status_code == 200
    assert sub.json()['lines'][0]['token_cost'] == 3
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 6

    # After HOLD, catalog cost drift must not alter the held snapshot
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE item_types SET token_cost=5 WHERE id='NOTEBOOK'")
    detail = client.get(f"/api/v3/requests/{draft['id']}", headers=r1).json()
    assert detail['lines'][0]['token_cost'] == 3


def test_malformed_ai_response_falls_back_to_needs_review(client):
    class BadAI:
        provider = 'test-ai'
        model = 'bad-v1'

        def assess_request(self, form):
            return {'status': 'UNKNOWN_STATUS'}

    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: BadAI()

    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    form_id = client.post('/api/v3/requests', headers=r1, json=notebook_payload(2)).json()['id']
    sub = client.post(f'/api/v3/requests/{form_id}/submit', headers=r1)
    assert sub.status_code == 200
    assert sub.json()['status'] == 'NEEDS_REVIEW'


def test_r2_01_pending_ai_stale_recovery_and_attempt_guard(client):
    from app.v3.request_service import prepare_submit, recover_failed_submit

    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    form_id = client.post('/api/v3/requests', headers=r1, json=notebook_payload(2)).json()['id']

    with db.get_db(write=True) as conn:
        first_attempt = prepare_submit(conn, 1, form_id)
    assert first_attempt.status == 'PENDING_AI'

    # Fresh PENDING_AI (not stale) must still reject concurrent submit with 409
    assert client.post(f'/api/v3/requests/{form_id}/submit', headers=r1).status_code == 409

    # Simulate process crash after prepare_submit by backdating updated_at past timeout
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE request_forms SET updated_at='2020-01-01T00:00:00.000000Z' WHERE id=?", (form_id,))

    # Retry succeeds without double-holding tokens
    resumed = client.post(f'/api/v3/requests/{form_id}/submit', headers=r1)
    assert resumed.status_code == 200
    assert resumed.json()['status'] == 'APPROVED'
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 2

    # Late response from the superseded first attempt must be ignored
    form2_id = client.post('/api/v3/requests', headers=r1, json=notebook_payload(2)).json()['id']
    with db.get_db(write=True) as conn:
        attempt1 = prepare_submit(conn, 1, form2_id)
        conn.execute("UPDATE request_forms SET updated_at='2020-01-01T00:00:00.000000Z' WHERE id=?", (form2_id,))
        time.sleep(0.02)
        attempt2 = prepare_submit(conn, 1, form2_id, timeout_seconds=60)
        assert attempt2.updated_at != attempt1.updated_at

        # Stale attempt1 arrives late -> ignored, stays PENDING_AI
        late = finalize_ai_assessment(
            conn,
            form2_id,
            expected_revision=1,
            assessment=Assessment(status='PASS', summary='late'),
            expected_attempt_at='2020-01-01T00:00:00.000000Z',
        )
        assert late.status == 'PENDING_AI'

        # Unexpected error recovery moves PENDING_AI -> NEEDS_REVIEW with UNAVAILABLE
        recovered = recover_failed_submit(conn, form2_id, 1, attempt2.updated_at, reason='DB glitch')
        assert recovered.status == 'NEEDS_REVIEW'


def test_r2_01_cancel_while_ai_in_flight_is_not_resurrected(client):
    from app.v3.request_service import prepare_submit

    activate_test_policy(monthly_tokens=20)
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    form_id = client.post('/api/v3/requests', headers=r1, json=notebook_payload(3)).json()['id']

    with db.get_db(write=True) as conn:
        in_flight = prepare_submit(conn, 1, form_id)

    assert client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1).status_code == 200
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 0

    with db.get_db(write=True) as conn:
        after_late = finalize_ai_assessment(
            conn,
            form_id,
            expected_revision=1,
            assessment=Assessment(status='PASS', summary='late pass'),
            expected_attempt_at=in_flight.updated_at,
        )
        assert after_late.status == 'CANCELLED'
        assert conn.execute('SELECT COUNT(*) FROM review_records WHERE request_id=?', (form_id,)).fetchone()[0] == 0


def test_r2_02_and_03_port_unit_release_and_token_cost_provenance(client):
    from app.v3.request_service import request_service

    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='NEEDS_REVIEW', flags=['check'])

    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    admin_headers(client)
    bag_form = client.post(
        '/api/v3/requests',
        headers=r1,
        json={
            'purpose': 'Need 1 backpack',
            'lines': [
                {
                    'item_type_id': 'BACKPACK',
                    'subtype': 'SCHOOL',
                    'requirements': {},
                    'quantity': 1,
                    'min_condition': 'USABLE',
                }
            ],
        },
    ).json()
    form_id = bag_form['id']
    assert client.post(f'/api/v3/requests/{form_id}/submit', headers=r1).status_code == 200
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 6

    with db.get_db(write=True) as conn:
        admin_id = conn.execute("SELECT id FROM users WHERE role='ADMIN'").fetchone()['id']
        # Verify TOKEN_COST_LOCKED audit exists and validate_for_manual_approval passes
        lock = conn.execute(
            "SELECT detail_json FROM audit_events WHERE entity_type='request_form' AND entity_id=? AND event='TOKEN_COST_LOCKED'",
            (form_id,),
        ).fetchone()
        assert lock is not None
        request_service.validate_for_manual_approval(conn, form_id)

        # Tamper line token_cost after HOLD -> provenance check must fail closed
        conn.execute('UPDATE request_lines SET token_cost=9 WHERE request_id=?', (form_id,))
        with pytest.raises(HTTPException) as exc:
            request_service.validate_for_manual_approval(conn, form_id)
        assert exc.value.status_code == 409
        conn.execute('UPDATE request_lines SET token_cost=6 WHERE request_id=?', (form_id,))

        # Reject 1 BACKPACK (cost 6) via real G4RequestService -> releases 6 tokens (1 unit), not 36
        rejected = request_service.enter_queue(
            conn,
            form_id,
            ReviewIn(decision='REJECTED', revision=1, reason='Not eligible'),
            admin_id=admin_id,
        )
        assert rejected.status == 'REJECTED'

    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 0


def test_r2_03_policy_version_and_revision_provenance(client):
    from app.v3.request_service import request_service

    activate_test_policy(monthly_tokens=20)
    with db.get_db(write=True) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO settings(key, value_json) VALUES('policy_version', '2')"
        )
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='NEEDS_REVIEW', flags=['check'])
    r1 = register_and_login(client, 'rec_ver', 'RECIPIENT')
    form = client.post('/api/v3/requests', headers=r1, json=notebook_payload(2)).json()
    assert client.post(f"/api/v3/requests/{form['id']}/submit", headers=r1).status_code == 200

    with db.get_db(write=True) as conn:
        lock = conn.execute(
            "SELECT detail_json FROM audit_events WHERE entity_type='request_form' AND entity_id=? AND event='TOKEN_COST_LOCKED'",
            (form['id'],),
        ).fetchone()
        assert json.loads(lock['detail_json'])['policy_version'] == 2

        # Mismatched revision on lock must fail closed
        conn.execute('UPDATE request_forms SET revision=2 WHERE id=?', (form['id'],))
        with pytest.raises(HTTPException) as exc:
            request_service.validate_for_manual_approval(conn, form['id'])
        assert exc.value.status_code == 409

        # Invalid policy_version in settings must fail closed
        conn.execute("UPDATE settings SET value_json='0' WHERE key='policy_version'")
        with pytest.raises(HTTPException) as exc2:
            request_service.validate_for_manual_approval(conn, form['id'])
        assert exc2.value.status_code == 409


def test_g4_t02_and_t13_atomic_multiline_and_partial_settle_retry(client):
    from app.v3.token_service import settle_tokens

    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS', flags=[])
    r1 = register_and_login(client, 'rec_multi', 'RECIPIENT')

    # G4-T02: valid first line + invalid second line -> atomic, no partial form/lines
    bad = client.post(
        '/api/v3/requests',
        headers=r1,
        json={
            'purpose': 'Multi-line test',
            'lines': [
                {
                    'item_type_id': 'NOTEBOOK',
                    'subtype': 'GRID',
                    'requirements': {},
                    'quantity': 1,
                    'min_condition': 'USABLE',
                },
                {
                    'item_type_id': 'UNKNOWN_ITEM',
                    'subtype': None,
                    'requirements': {},
                    'quantity': 1,
                    'min_condition': 'USABLE',
                },
            ],
        },
    )
    assert bad.status_code == 422
    assert client.get('/api/v3/requests', headers=r1).json() == []

    # G4-T13: partial receive 1 of 3 with cost 2 (PENCIL_CASE), retry same key -> consume 2, held 4, 1 event
    form = client.post(
        '/api/v3/requests',
        headers=r1,
        json={
            'purpose': 'Need 3 pencil cases',
            'lines': [
                {
                    'item_type_id': 'PENCIL_CASE',
                    'subtype': 'HARD',
                    'requirements': {},
                    'quantity': 3,
                    'min_condition': 'USABLE',
                }
            ],
        },
    ).json()
    assert client.post(f"/api/v3/requests/{form['id']}/submit", headers=r1).status_code == 200
    line_id = form['lines'][0]['id']
    with db.get_db(write=True) as conn:
        settle_tokens(conn, line_id, 1, 'settle-partial-1')
        settle_tokens(conn, line_id, 1, 'settle-partial-1')
        consume_count = conn.execute(
            "SELECT COUNT(*) FROM token_events WHERE request_line_id=? AND kind='CONSUME'",
            (line_id,),
        ).fetchone()[0]
        assert consume_count == 1
    bal = client.get('/api/v3/tokens', headers=r1).json()
    assert bal['used'] == 2
    assert bal['held'] == 4


def test_g4_t11_t21_t25_conflicting_key_queue_snapshot_and_fk_integrity(client):
    from app.v3.snapshot import read_snapshot
    from app.v3.token_service import release_tokens, settle_tokens

    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS', flags=[])
    r1 = register_and_login(client, 'rec_g4_extra', 'RECIPIENT')
    admin_h = admin_headers(client)

    form = client.post(
        '/api/v3/requests',
        headers=r1,
        json={
            'purpose': 'Need 3 pencil cases',
            'lines': [
                {
                    'item_type_id': 'PENCIL_CASE',
                    'subtype': 'HARD',
                    'requirements': {},
                    'quantity': 3,
                    'min_condition': 'USABLE',
                }
            ],
        },
    ).json()
    assert client.post(f"/api/v3/requests/{form['id']}/submit", headers=r1).status_code == 200
    line_id = form['lines'][0]['id']

    # G4-T21: G4 queue matches G5 snapshot requests (FIFO, remaining quantity, no PII)
    queue_items = client.get('/api/v3/queue', headers=admin_h).json()
    snap_demands = read_snapshot().requests
    assert len(queue_items) == len(snap_demands) == 1
    assert queue_items[0]['request_line_id'] == snap_demands[0].request_line_id == line_id
    assert queue_items[0]['quantity'] == snap_demands[0].quantity == 3
    assert queue_items[0]['approved_at'] == snap_demands[0].approved_at

    # G4-T11: conflicting event_key payload fails with 409
    with db.get_db(write=True) as conn:
        settle_tokens(conn, line_id, 1, 'shared-event-key')
        with pytest.raises(HTTPException) as exc:
            settle_tokens(conn, line_id, 2, 'shared-event-key')
        assert exc.value.status_code == 409
        with pytest.raises(HTTPException) as exc2:
            release_tokens(conn, line_id, 1, 'shared-event-key')
        assert exc2.value.status_code == 409

    # G4-T25: FK integrity = 0 and no negative holds in v_token_held
    with db.get_db() as conn:
        assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
        assert conn.execute('SELECT COUNT(*) FROM v_token_held WHERE held < 0').fetchone()[0] == 0


def test_r3_01_strict_provenance_blocks_missing_malformed_and_unknown_version(client):
    from app.v3.request_service import prepare_submit, request_service
    from app.v3.token_service import hold_tokens

    activate_test_policy(monthly_tokens=20)
    r1 = register_and_login(client, 'rec_r3_prov', 'RECIPIENT')
    admin_h = admin_headers(client)
    admin_id = client.get('/api/v3/auth/me', headers=admin_h).json()['id']

    def _new_pending_form():
        form = client.post('/api/v3/requests', headers=r1, json=notebook_payload(1)).json()
        with db.get_db(write=True) as conn:
            attempt = prepare_submit(conn, 1, form['id'])
        return form['id'], form['lines'][0]['id'], attempt.updated_at

    # R3-T01: Missing TOKEN_COST_LOCKED must fail closed in validator, auto PASS, admin approve, and idempotent hold
    fid1, lid1, att1 = _new_pending_form()
    with db.get_db(write=True) as conn:
        conn.execute("DELETE FROM audit_events WHERE entity_type='request_form' AND entity_id=? AND event='TOKEN_COST_LOCKED'", (fid1,))
        with pytest.raises(HTTPException) as exc:
            request_service.validate_for_manual_approval(conn, fid1)
        assert exc.value.status_code == 409
        assert exc.value.detail == 'TOKEN_COST_PROVENANCE_UNVERIFIED'

        with pytest.raises(HTTPException) as exc_hold:
            hold_tokens(conn, fid1)
        assert exc_hold.value.status_code == 409
        assert conn.execute("SELECT COUNT(*) FROM token_events WHERE request_line_id=? AND kind='HOLD'", (lid1,)).fetchone()[0] == 1

        out = finalize_ai_assessment(conn, fid1, 1, Assessment(status='PASS', summary='ok'), expected_attempt_at=att1)
        assert out.status == 'NEEDS_REVIEW'
        assert conn.execute('SELECT COUNT(*) FROM review_records WHERE request_id=?', (fid1,)).fetchone()[0] == 0

        with pytest.raises(HTTPException) as exc_admin:
            enter_queue(conn, fid1, ReviewIn(decision='APPROVED', revision=1, reason='try'), admin_id=admin_id)
        assert exc_admin.value.status_code == 409

    # R3-T02: Unrecognized policy_version (999) fails closed; known_token_policy_versions allows legacy version
    fid2, lid2, att2 = _new_pending_form()
    with db.get_db(write=True) as conn:
        conn.execute(
            "UPDATE audit_events SET detail_json=? WHERE entity_type='request_form' AND entity_id=? AND event='TOKEN_COST_LOCKED'",
            (json.dumps({'revision': 1, 'policy_version': 999, 'line_costs': {str(lid2): 1}}), fid2),
        )
        with pytest.raises(HTTPException) as exc_ver:
            request_service.validate_for_manual_approval(conn, fid2)
        assert exc_ver.value.status_code == 409
        assert exc_ver.value.detail == 'TOKEN_COST_PROVENANCE_UNVERIFIED'

        out2 = finalize_ai_assessment(conn, fid2, 1, Assessment(status='PASS', summary='ok'), expected_attempt_at=att2)
        assert out2.status == 'NEEDS_REVIEW'

        # Now configure current policy_version=2 with known_token_policy_versions=[1] and lock version=1 -> passes
        conn.execute("INSERT OR REPLACE INTO settings(key, value_json) VALUES('policy_version', '2')")
        conn.execute("INSERT OR REPLACE INTO settings(key, value_json) VALUES('known_token_policy_versions', '[1]')")
        conn.execute(
            "UPDATE audit_events SET detail_json=? WHERE entity_type='request_form' AND entity_id=? AND event='TOKEN_COST_LOCKED'",
            (json.dumps({'revision': 1, 'policy_version': 1, 'line_costs': {str(lid2): 1}}), fid2),
        )
        request_service.validate_for_manual_approval(conn, fid2, expected_revision=1)

    # R3-T03 & R3-T04: Malformed JSON shapes ([], null, str) and strict type checks (bool/float/str/extra/missing/rev)
    fid3, lid3, _ = _new_pending_form()
    bad_payloads = [
        '[]',
        'null',
        '"bad"',
        json.dumps({'revision': 1, 'policy_version': 1, 'line_costs': []}),
        json.dumps({'revision': 1, 'policy_version': 1, 'line_costs': {str(lid3): True}}),
        json.dumps({'revision': 1, 'policy_version': 1, 'line_costs': {str(lid3): 1.0}}),
        json.dumps({'revision': 1, 'policy_version': 1, 'line_costs': {str(lid3): '1'}}),
        json.dumps({'revision': 1, 'policy_version': 1, 'line_costs': {str(lid3): 1, '999999': 1}}),
        json.dumps({'revision': 1, 'policy_version': 1, 'line_costs': {}}),
        json.dumps({'revision': True, 'policy_version': 1, 'line_costs': {str(lid3): 1}}),
        json.dumps({'revision': 2, 'policy_version': 1, 'line_costs': {str(lid3): 1}}),
    ]
    with db.get_db(write=True) as conn:
        for payload in bad_payloads:
            conn.execute(
                "UPDATE audit_events SET detail_json=? WHERE entity_type='request_form' AND entity_id=? AND event='TOKEN_COST_LOCKED'",
                (payload, fid3),
            )
            with pytest.raises(HTTPException) as exc_bad:
                request_service.validate_for_manual_approval(conn, fid3)
            assert exc_bad.value.status_code == 409
            assert exc_bad.value.detail == 'TOKEN_COST_PROVENANCE_UNVERIFIED'


def test_r3_02_stale_pending_ai_hard_invalid_recovers_safely_and_can_cancel(client):
    from app.v3.request_service import prepare_submit

    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS', flags=[])
    r1 = register_and_login(client, 'rec_r3_stale', 'RECIPIENT')
    admin_h = admin_headers(client)
    admin_id = client.get('/api/v3/auth/me', headers=admin_h).json()['id']

    form_id = client.post('/api/v3/requests', headers=r1, json=notebook_payload(1)).json()['id']
    with db.get_db(write=True) as conn:
        prepare_submit(conn, 1, form_id)
        conn.execute("UPDATE request_forms SET updated_at='2020-01-01T00:00:00.000000Z' WHERE id=?", (form_id,))
        conn.execute("UPDATE item_types SET active=0 WHERE id='NOTEBOOK'")

    # Retry via router recovers stale hard-invalid PENDING_AI -> NEEDS_REVIEW (not stuck in PENDING_AI)
    resumed = client.post(f'/api/v3/requests/{form_id}/submit', headers=r1)
    assert resumed.status_code == 200
    assert resumed.json()['status'] == 'NEEDS_REVIEW'
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 1

    # Admin still cannot bypass hard-invalid item
    with db.get_db(write=True) as conn:
        with pytest.raises(HTTPException) as exc_admin:
            enter_queue(conn, form_id, ReviewIn(decision='APPROVED', revision=1, reason='override'), admin_id=admin_id)
        assert exc_admin.value.status_code == 422

    # Recipient can cancel and release held token
    cancelled = client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1)
    assert cancelled.status_code == 200
    assert cancelled.json()['status'] == 'CANCELLED'
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 0


def test_r3_03_router_unexpected_finalize_error_recovery(client, monkeypatch):
    import app.v3.routers.requests as requests_router

    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS', flags=[])
    r1 = register_and_login(client, 'rec_r3_router', 'RECIPIENT')
    form_id = client.post('/api/v3/requests', headers=r1, json=notebook_payload(2)).json()['id']

    def _boom(*args, **kwargs):
        raise RuntimeError('simulated unexpected finalize failure')

    monkeypatch.setattr(requests_router, 'finalize_ai_assessment', _boom)
    res = client.post(f'/api/v3/requests/{form_id}/submit', headers=r1)
    assert res.status_code == 200
    assert res.json()['status'] == 'NEEDS_REVIEW'
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 2
    with db.get_db() as conn:
        audit = conn.execute(
            "SELECT event FROM audit_events WHERE entity_type='request_form' AND entity_id=? ORDER BY id DESC LIMIT 1",
            (form_id,),
        ).fetchone()
        assert audit['event'] == 'SUBMIT_RECOVERY'


def _setup_open_commitment(
    line_id: int,
    *,
    item_type_id: str = 'NOTEBOOK',
    subtype: str = 'GRID',
    qty: int = 2,
    donor_name: str = 'donor_r4',
    admin_name: str = 'g4admin',
) -> int:
    with db.get_db(write=True) as conn:
        donor_row = conn.execute('SELECT id FROM users WHERE username=?', (donor_name,)).fetchone()
        assert donor_row is not None
        admin_row = conn.execute('SELECT id FROM users WHERE username=?', (admin_name,)).fetchone()
        assert admin_row is not None
        don_id = conn.execute('INSERT INTO donation_forms(donor_id) VALUES(?)', (donor_row['id'],)).lastrowid
        don_line_id = conn.execute(
            "INSERT INTO donation_lines(donation_id,line_order,item_type_id,subtype,attributes_json,condition,quantity,approved_quantity) VALUES(?,1,?,?,?,'GOOD',?,?)",
            (don_id, item_type_id, subtype, '{}', qty, qty),
        ).lastrowid
        conn.execute(
            "INSERT INTO review_records(donation_id,revision,admin_id,source,decision) VALUES(?,1,?,'ADMIN','APPROVED')",
            (don_id, admin_row['id']),
        )
        conn.execute(
            "UPDATE donation_forms SET status='APPROVED', approved_at='2026-11-25T10:00:00.000Z' WHERE id=?",
            (don_id,),
        )
        lot_id = conn.execute(
            "INSERT INTO inventory_lots(donation_line_id,item_type_id,subtype,attributes_json,condition,approved_quantity) VALUES(?,?,?,'{}','GOOD',?)",
            (don_line_id, item_type_id, subtype, qty),
        ).lastrowid
        run_id = conn.execute(
            "INSERT INTO allocation_runs(algorithm,snapshot_json,triggered_by) VALUES('A','{}','MANUAL')"
        ).lastrowid
        alloc_line_id = conn.execute(
            'INSERT INTO allocation_lines(run_id,lot_id,request_line_id,quantity) VALUES(?,?,?,?)',
            (run_id, lot_id, line_id, qty),
        ).lastrowid
        conn.execute(
            "UPDATE allocation_runs SET status='APPROVED', approved_by=?, approved_at='2026-11-25T10:05:00.000Z' WHERE id=?",
            (admin_row['id'], run_id),
        )
        return conn.execute(
            'INSERT INTO commitments(allocation_line_id,quantity) VALUES(?,?)',
            (alloc_line_id, qty),
        ).lastrowid


def _release_events(line_id: int) -> list[dict]:
    with db.get_db() as conn:
        rows = conn.execute(
            "SELECT amount, event_key FROM token_events WHERE request_line_id=? AND kind='RELEASE' ORDER BY id",
            (line_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def _cancelled_qty(line_id: int) -> int:
    with db.get_db() as conn:
        row = conn.execute('SELECT cancelled_quantity FROM request_lines WHERE id=?', (line_id,)).fetchone()
        assert row is not None
        return row['cancelled_quantity']


def test_r4_t01_cancel_after_reallocate_qty4(client):
    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    register_and_login(client, 'donor_r4_t01', 'DONOR')
    r1 = register_and_login(client, 'rec_r4_t01', 'RECIPIENT')
    admin_headers(client)

    form = client.post('/api/v3/requests', headers=r1, json=notebook_payload(4)).json()
    form_id, line_id = form['id'], form['lines'][0]['id']
    assert client.post(f'/api/v3/requests/{form_id}/submit', headers=r1).status_code == 200
    commit_id = _setup_open_commitment(line_id, qty=2, donor_name='donor_r4_t01')

    res1 = client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1)
    assert res1.status_code == 200
    assert res1.json()['status'] == 'APPROVED'
    assert res1.json()['lines'][0]['remaining_quantity'] == 0
    assert _cancelled_qty(line_id) == 2
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 2

    with db.get_db(write=True) as conn:
        conn.execute('UPDATE commitments SET cancelled_quantity=2 WHERE id=?', (commit_id,))

    res2 = client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1)
    assert res2.status_code == 200
    body2 = res2.json()
    assert body2['status'] == 'CANCELLED'
    assert body2['lines'][0]['remaining_quantity'] == 0
    assert _cancelled_qty(line_id) == 4

    tok = client.get('/api/v3/tokens', headers=r1).json()
    assert tok['held'] == 0
    assert tok['available'] == 20
    releases = _release_events(line_id)
    assert [e['amount'] for e in releases] == [2, 2]
    assert len({e['event_key'] for e in releases}) == 2


def test_r4_t02_cancel_after_reallocate_qty5(client):
    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    register_and_login(client, 'donor_r4_t02', 'DONOR')
    r1 = register_and_login(client, 'rec_r4_t02', 'RECIPIENT')
    admin_headers(client)

    form = client.post('/api/v3/requests', headers=r1, json=notebook_payload(5)).json()
    form_id, line_id = form['id'], form['lines'][0]['id']
    assert client.post(f'/api/v3/requests/{form_id}/submit', headers=r1).status_code == 200
    commit_id = _setup_open_commitment(line_id, qty=2, donor_name='donor_r4_t02')

    res1 = client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1)
    assert res1.status_code == 200
    assert res1.json()['status'] == 'APPROVED'
    assert res1.json()['lines'][0]['remaining_quantity'] == 0
    assert _cancelled_qty(line_id) == 3
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 2

    with db.get_db(write=True) as conn:
        conn.execute('UPDATE commitments SET cancelled_quantity=2 WHERE id=?', (commit_id,))

    res2 = client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1)
    assert res2.status_code == 200
    body2 = res2.json()
    assert body2['status'] == 'CANCELLED'
    assert body2['lines'][0]['remaining_quantity'] == 0
    assert _cancelled_qty(line_id) == 5

    tok = client.get('/api/v3/tokens', headers=r1).json()
    assert tok['held'] == 0
    assert tok['available'] == 20
    releases = _release_events(line_id)
    assert [e['amount'] for e in releases] == [3, 2]
    assert len({e['event_key'] for e in releases}) == 2


def test_r4_t03_cancel_retry_no_new_remaining_before_and_after_terminal(client):
    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    register_and_login(client, 'donor_r4_t03', 'DONOR')
    r1 = register_and_login(client, 'rec_r4_t03', 'RECIPIENT')
    admin_headers(client)

    form = client.post('/api/v3/requests', headers=r1, json=notebook_payload(4)).json()
    form_id, line_id = form['id'], form['lines'][0]['id']
    assert client.post(f'/api/v3/requests/{form_id}/submit', headers=r1).status_code == 200
    commit_id = _setup_open_commitment(line_id, qty=2, donor_name='donor_r4_t03')

    assert client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1).status_code == 200
    # Retry while APPROVED with remaining=0
    retry_open = client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1)
    assert retry_open.status_code == 200
    assert retry_open.json()['status'] == 'APPROVED'
    assert len(_release_events(line_id)) == 1
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 2

    with db.get_db(write=True) as conn:
        conn.execute('UPDATE commitments SET cancelled_quantity=2 WHERE id=?', (commit_id,))

    assert client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1).json()['status'] == 'CANCELLED'
    # Retry after terminal CANCELLED
    retry_terminal = client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1)
    assert retry_terminal.status_code == 409
    assert len(_release_events(line_id)) == 2
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 0


def test_r4_t04_multiline_partial_commitment_and_rollback_on_error(client):
    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    register_and_login(client, 'donor_r4_t04', 'DONOR')
    r1 = register_and_login(client, 'rec_r4_t04', 'RECIPIENT')
    admin_headers(client)

    payload = {
        'purpose': 'School support',
        'lines': [
            {'item_type_id': 'NOTEBOOK', 'subtype': 'GRID', 'requirements': {'pages': 100}, 'quantity': 3, 'min_condition': 'USABLE'},
            {'item_type_id': 'PENCIL', 'subtype': 'WOOD', 'requirements': {}, 'quantity': 2, 'min_condition': 'USABLE'},
        ],
    }
    form = client.post('/api/v3/requests', headers=r1, json=payload).json()
    form_id = form['id']
    line1_id, line2_id = form['lines'][0]['id'], form['lines'][1]['id']
    assert client.post(f'/api/v3/requests/{form_id}/submit', headers=r1).status_code == 200
    _setup_open_commitment(line1_id, qty=2, donor_name='donor_r4_t04')

    res = client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1)
    assert res.status_code == 200
    body = res.json()
    assert body['status'] == 'APPROVED'
    assert _cancelled_qty(line1_id) == 1
    assert body['lines'][0]['reserved_quantity'] == 2
    assert _cancelled_qty(line2_id) == 2
    assert body['lines'][1]['remaining_quantity'] == 0
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 2

    # Rollback test: error on last line rolls back earlier line updates and token events
    form2 = client.post('/api/v3/requests', headers=r1, json=payload).json()
    f2_id = form2['id']
    f2_l1, f2_l2 = form2['lines'][0]['id'], form2['lines'][1]['id']
    assert client.post(f'/api/v3/requests/{f2_id}/submit', headers=r1).status_code == 200
    with db.get_db(write=True) as conn:
        release_tokens(conn, f2_l2, 2, 'manual:corrupt:line2')

    fail_res = client.post(f'/api/v3/requests/{f2_id}/cancel', headers=r1)
    assert fail_res.status_code == 409
    assert _release_events(f2_l1) == []
    with db.get_db() as conn:
        row = conn.execute('SELECT cancelled_quantity FROM request_lines WHERE id=?', (f2_l1,)).fetchone()
        assert row['cancelled_quantity'] == 0
        f_row = conn.execute('SELECT status FROM request_forms WHERE id=?', (f2_id,)).fetchone()
        assert f_row['status'] == 'APPROVED'


def test_r4_t05_cancel_after_reallocate_cost_gt_1(client):
    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    register_and_login(client, 'donor_r4_t05', 'DONOR')
    r1 = register_and_login(client, 'rec_r4_t05', 'RECIPIENT')
    admin_headers(client)

    payload = {
        'purpose': 'Textbooks',
        'lines': [
            {
                'item_type_id': 'TEXTBOOK',
                'subtype': 'GENERAL',
                'requirements': {'title': 'Math', 'grade': 5},
                'quantity': 4,
                'min_condition': 'USABLE',
            }
        ],
    }
    form = client.post('/api/v3/requests', headers=r1, json=payload).json()
    form_id, line_id = form['id'], form['lines'][0]['id']
    assert client.post(f'/api/v3/requests/{form_id}/submit', headers=r1).status_code == 200
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 8  # 4 * cost 2

    commit_id = _setup_open_commitment(line_id, item_type_id='TEXTBOOK', subtype='GENERAL', qty=2, donor_name='donor_r4_t05')
    assert client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1).json()['status'] == 'APPROVED'
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 4

    with db.get_db(write=True) as conn:
        conn.execute('UPDATE commitments SET cancelled_quantity=2 WHERE id=?', (commit_id,))

    res2 = client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1)
    assert res2.status_code == 200
    assert res2.json()['status'] == 'CANCELLED'
    tok = client.get('/api/v3/tokens', headers=r1).json()
    assert tok['held'] == 0
    assert tok['available'] == 20
    releases = _release_events(line_id)
    assert [e['amount'] for e in releases] == [4, 4]


def test_r4_t06_multiple_requeues_and_partial_receive_then_cancel(client):
    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    register_and_login(client, 'donor_r4_t06', 'DONOR')
    r1 = register_and_login(client, 'rec_r4_t06', 'RECIPIENT')
    admin_headers(client)

    form = client.post('/api/v3/requests', headers=r1, json=notebook_payload(5)).json()
    form_id, line_id = form['id'], form['lines'][0]['id']
    assert client.post(f'/api/v3/requests/{form_id}/submit', headers=r1).status_code == 200
    commit_id = _setup_open_commitment(line_id, qty=3, donor_name='donor_r4_t06')

    # Partial receive 1 of 3
    with db.get_db(write=True) as conn:
        conn.execute('UPDATE commitments SET received_quantity=1 WHERE id=?', (commit_id,))
        settle_tokens(conn, line_id, 1, 'consume:r4_t06:1')

    # Cancel remaining 2 -> reserved 2 stays open
    assert client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1).json()['status'] == 'APPROVED'
    tok = client.get('/api/v3/tokens', headers=r1).json()
    assert tok['held'] == 2
    assert tok['used'] == 1

    # Requeue 1 -> cancel 1
    with db.get_db(write=True) as conn:
        conn.execute('UPDATE commitments SET cancelled_quantity=1 WHERE id=?', (commit_id,))
    assert client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1).json()['status'] == 'APPROVED'
    assert client.get('/api/v3/tokens', headers=r1).json()['held'] == 1

    # Requeue final 1 -> cancel final 1 -> CANCELLED
    with db.get_db(write=True) as conn:
        conn.execute('UPDATE commitments SET cancelled_quantity=2 WHERE id=?', (commit_id,))
    final_res = client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1)
    assert final_res.status_code == 200
    body = final_res.json()
    assert body['status'] == 'CANCELLED'
    assert body['lines'][0]['received_quantity'] == 1
    assert _cancelled_qty(line_id) == 4
    assert body['lines'][0]['remaining_quantity'] == 0

    tok_final = client.get('/api/v3/tokens', headers=r1).json()
    assert tok_final['held'] == 0
    assert tok_final['used'] == 1
    assert tok_final['available'] == 19
    assert [e['amount'] for e in _release_events(line_id)] == [2, 1, 1]


def test_r4_t07_concurrent_cancels_after_reallocate(client):
    from concurrent.futures import ThreadPoolExecutor

    activate_test_policy(monthly_tokens=20)
    app.dependency_overrides[get_ai_service] = lambda: StubAI(status='PASS')

    register_and_login(client, 'donor_r4_t07', 'DONOR')
    r1 = register_and_login(client, 'rec_r4_t07', 'RECIPIENT')
    admin_headers(client)

    form = client.post('/api/v3/requests', headers=r1, json=notebook_payload(5)).json()
    form_id, line_id = form['id'], form['lines'][0]['id']
    assert client.post(f'/api/v3/requests/{form_id}/submit', headers=r1).status_code == 200
    commit_id = _setup_open_commitment(line_id, qty=2, donor_name='donor_r4_t07')

    assert client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1).status_code == 200
    with db.get_db(write=True) as conn:
        conn.execute('UPDATE commitments SET cancelled_quantity=2 WHERE id=?', (commit_id,))

    def _do_cancel(_):
        return client.post(f'/api/v3/requests/{form_id}/cancel', headers=r1).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(_do_cancel, range(2)))

    assert sorted(statuses) == [200, 409]
    tok = client.get('/api/v3/tokens', headers=r1).json()
    assert tok['held'] == 0
    assert tok['available'] == 20
    assert [e['amount'] for e in _release_events(line_id)] == [3, 2]
