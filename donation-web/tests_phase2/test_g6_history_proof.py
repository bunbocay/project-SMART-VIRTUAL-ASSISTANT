"""No-schema G6 R3 acceptance using real G5 producer and disposable DBs."""
import json
from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient
from app.v3 import allocation_service as alloc, scheduler
from app.v3.contracts import RunIn, DecisionIn, HandoverIn
from app.v3.phase2.db_phase2 import get_phase2_db
from app.v3.phase2.g6_router import create_g6_phase2_test_app
from app.v3.phase2.reasons_service import list_admin_reasons, list_owner_reasons
from app.v3.result_service import ResultError, ResultService
from test_g6_reviewer_p0_p1 import _build_active_s01_v4, _recompute_config_hash
from test_g6_review_count_gate import P_GF, P_GF_LOADER, p2_db


def _create(tmp_path, monkeypatch, algorithm='B'):
    env = _build_active_s01_v4(tmp_path, monkeypatch)
    run = alloc.create_run(RunIn(algorithm=algorithm, **({'alpha': 0.5} if algorithm == 'C' else {})),
                           actor_id=env['admin'], phase2_policy_loader=P_GF_LOADER)
    return env, run


def _page(conn, rid, policy=P_GF):
    return list_admin_reasons(conn, run_id=rid, policy=policy)


def _incomplete(page, field):
    assert len(page.items) == 11
    assert all(x.reason_code == 'INSUFFICIENT_EVIDENCE' and not x.evidence.evidence_complete for x in page.items)
    assert all(field in x.evidence.missing_fields for x in page.items)
    assert all(x.evidence.eligible_edges is None and x.evidence.competing_lines is None for x in page.items)


def _assert_unchanged(conn, before):
    assert tuple(conn.iterdump()) == before
    assert conn.total_changes == 0


@pytest.mark.parametrize('algorithm', ['A','B','C'])
def test_genuine_pending_capture_verified_and_read_only(tmp_path, monkeypatch, algorithm):
    _, run = _create(tmp_path, monkeypatch, algorithm)
    with p2_db() as c:
        before = tuple(c.iterdump())
        page = _page(c, run.id)
        assert len(page.items) == 11
        assert any(x.evidence.evidence_complete for x in page.items)
        assert all('phase2_capture_not_verified' not in x.evidence.missing_fields for x in page.items)
        assert all(x.evidence.received == 0 for x in page.items)
        assert c.execute('SELECT count(*) FROM commitments').fetchone()[0] == 0
        _assert_unchanged(c, before)


@pytest.mark.parametrize('corruption,missing', [
    ('forged_stamp', 'phase2_capture_not_verified'),
    ('missing_stamp', 'phase2_stamp'),
    ('malformed_stamp', 'phase2_stamp'),
    ('bad_hash', 'CONFIG_HASH_MISMATCH'),
    ('snapshot_hash', 'SNAPSHOT_HASH_MISMATCH'),
])
def test_pending_corruption_rejected_even_after_rehash(tmp_path, monkeypatch, corruption, missing):
    env, run = _create(tmp_path, monkeypatch)
    with p2_db(write=True) as c:
        cfg = json.loads(c.execute('SELECT config_json FROM allocation_runs WHERE id=?', (run.id,)).fetchone()[0])
        if corruption == 'forged_stamp':
            cfg['phase2_stamp'] = 'f'*64 if cfg['phase2_stamp'] != 'f'*64 else 'e'*64
        elif corruption == 'missing_stamp':
            del cfg['phase2_stamp']
        elif corruption == 'malformed_stamp':
            cfg['phase2_stamp'] = 'not-a-stamp'
        elif corruption == 'snapshot_hash':
            cfg['snapshot_hash'] = '0'*64
        cfg['config_hash'] = '0'*64 if corruption == 'bad_hash' else _recompute_config_hash(cfg)
        c.execute('UPDATE allocation_runs SET config_json=? WHERE id=?', (alloc.canonical(cfg),run.id))
    with p2_db() as c:
        before = tuple(c.iterdump())
        _incomplete(_page(c, run.id), missing)
        _assert_unchanged(c, before)
    if corruption == 'forged_stamp':
        with TestClient(create_g6_phase2_test_app(phase2_policy_loader=P_GF_LOADER)) as client:
            url = '/api/v3/phase2/admin/reasons'
            r = client.get(url, params={'run_id':run.id,'limit':3,'offset':1}, headers={'Authorization':'Bearer '+env['admin_tok']})
            assert r.status_code == 200 and r.json()['total'] == 11 and len(r.json()['items']) == 3
            assert all(not row['evidence']['evidence_complete'] for row in r.json()['items'])
            assert client.get(url,params={'run_id':run.id},headers={'Authorization':'Bearer '+env['donor_tok']}).status_code == 403


@pytest.mark.parametrize('drift', ['stock','policy'])
def test_pending_live_drift_does_not_rewrite_run(tmp_path, monkeypatch, drift):
    _, run = _create(tmp_path, monkeypatch)
    policy = P_GF
    if drift == 'stock':
        with p2_db(write=True) as c:
            c.execute('UPDATE inventory_lots SET withdrawn_quantity=1 WHERE id=4')
    else:
        policy = P_GF.model_copy(update={'wood_pencil_exclusive':False})
    with get_phase2_db(policy_loader=lambda _c:policy) as c:
        before=tuple(c.iterdump())
        _incomplete(_page(c,run.id,policy),'phase2_capture_not_verified')
        assert c.execute('SELECT status FROM allocation_runs WHERE id=?',(run.id,)).fetchone()[0]=='PROPOSED'
        _assert_unchanged(c,before)


@pytest.mark.parametrize('status',['REJECTED','STALE'])
def test_terminal_nonapproved_no_handover_claim(tmp_path,monkeypatch,status):
    _,run=_create(tmp_path,monkeypatch)
    with p2_db(write=True) as c:
        c.execute('UPDATE allocation_runs SET status=? WHERE id=?',(status,run.id))
    with p2_db() as c:
        before=tuple(c.iterdump()); page=_page(c,run.id)
        _incomplete(page,'run_not_approved')
        assert all(x.evidence.reserved is None and x.evidence.received is None for x in page.items)
        _assert_unchanged(c,before)


def test_approved_reservation_fact_not_original_capture_proof(tmp_path,monkeypatch):
    env,run=_create(tmp_path,monkeypatch)
    svc=ResultService(db_factory=p2_db,phase2_policy_loader=P_GF_LOADER)
    assert svc.decide_run(run.id,DecisionIn(decision='APPROVED',reason='synthetic'),admin_id=env['admin']).status=='APPROVED'
    with p2_db() as c:
        before=tuple(c.iterdump()); page=_page(c,run.id)
        _incomplete(page,'historical_phase2_capture_proof')
        for kind in ('LOT','REQUEST_LINE'):
            assert sum(x.evidence.reserved for x in page.items if x.entity_kind==kind)==10
            assert sum(x.evidence.received for x in page.items if x.entity_kind==kind)==0
        current=list_admin_reasons(c,policy=P_GF)
        assert any(x.reason_code=='AWAITING_CONFIRMATION' for x in current.items)
        owner=list_owner_reasons(c,env['donor'],'DONOR',policy=P_GF)
        assert all(x.entity_kind=='LOT' and 'evidence' not in x.model_dump() for x in owner.items)
        _assert_unchanged(c,before)


@pytest.mark.parametrize('receipt',['missing','boolean'])
def test_scheduled_receipt_must_be_actual_integer_run_id(tmp_path,monkeypatch,receipt):
    env=_build_active_s01_v4(tmp_path,monkeypatch)
    run=scheduler.tick(datetime(2026,12,3,11,tzinfo=timezone.utc),phase2_policy_loader=P_GF_LOADER)
    assert run is not None
    with p2_db() as c:
        assert any(x.evidence.evidence_complete for x in _page(c,run.id).items)
    with p2_db(write=True) as c:
        cfg=json.loads(c.execute('SELECT config_json FROM allocation_runs WHERE id=?',(run.id,)).fetchone()[0]); key='g5_receipt:'+cfg['trigger_key']
        if receipt=='missing': c.execute('DELETE FROM settings WHERE key=?',(key,))
        else: alloc.put_setting(c,key,True)
    with p2_db() as c:
        _incomplete(_page(c,run.id),'scheduled_receipt')
    # Same typed receipt check on the write boundary; approval must fail atomically.
    svc = ResultService(db_factory=p2_db, phase2_policy_loader=P_GF_LOADER)
    with pytest.raises(ResultError) as err:
        svc.decide_run(run.id, DecisionIn(decision='APPROVED', reason='synthetic'), admin_id=env['admin'])
    assert err.value.status_code == 422 and err.value.code == 'MISSING_SCHEDULED_RECEIPT'
    with p2_db() as c:
        assert c.execute('SELECT status FROM allocation_runs WHERE id=?',(run.id,)).fetchone()[0]=='PROPOSED'
        assert c.execute('SELECT count(*) FROM commitments').fetchone()[0]==0
        assert c.execute('SELECT sum(held) FROM v_token_held').fetchone()[0]==28


def test_partial_receipt_and_cancellation_facts_are_not_history_proof(tmp_path,monkeypatch):
    env,run=_create(tmp_path,monkeypatch)
    svc=ResultService(db_factory=p2_db,phase2_policy_loader=P_GF_LOADER)
    svc.decide_run(run.id,DecisionIn(decision='APPROVED',reason='synthetic'),admin_id=env['admin'])
    with p2_db() as c:
        row=c.execute('SELECT c.id, c.quantity, rf.recipient_id FROM v_commitment_quantities c JOIN request_lines rl ON rl.id=c.request_line_id JOIN request_forms rf ON rf.id=rl.request_id WHERE c.quantity>=2 ORDER BY c.id LIMIT 1').fetchone()
    cid,qty,rec=int(row['id']),int(row['quantity']),int(row['recipient_id'])
    svc.mark_ready(cid,HandoverIn(event_key='g6-history-ready',quantity=qty,reason='synthetic'),donor_id=env['donor'])
    svc.mark_received(cid,HandoverIn(event_key='g6-history-received',quantity=1,reason='synthetic'),recipient_id=rec)
    svc.cancel_commitment(cid,HandoverIn(event_key='g6-history-cancel',quantity=1,reason='synthetic'),admin_id=env['admin'],mode='BOTH_WITHDRAWN')
    with p2_db() as c:
        before=tuple(c.iterdump()); page=_page(c,run.id)
        _incomplete(page,'historical_phase2_capture_proof')
        for kind in ('LOT','REQUEST_LINE'):
            assert sum(x.evidence.reserved for x in page.items if x.entity_kind==kind)==8
            assert sum(x.evidence.received for x in page.items if x.entity_kind==kind)==1
        _assert_unchanged(c,before)
