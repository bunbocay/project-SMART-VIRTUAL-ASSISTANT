"""Regression for the multi-type snapshot found after G1 merge.
All supply/requests are synthetic; no live Groq or actual goods.
"""
from datetime import datetime, timedelta
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
import scipy.optimize
from fastapi.testclient import TestClient

from app.v3 import database as db, donation_media as media, allocation_service as svc
from app.v3.allocation_engine import AllocationError, solve
from app.v3.compatibility import seed_context, build_candidate_graph
from app.v3.contracts import Snapshot, RunIn
from app.v3.phase1_policy import create_isolated_db
from app.v3.result_service import reconcile_database
from app.v3.scheduler import tick
from main import app
from tests_v3.test_g5_engine import oracle, quantities, snap
from tests_v3.test_external_g3_review import create, review, submit, upload, png, lot_dict
from tests_v3.test_g4_token_submit import admin_headers, register_and_login
from tests_v3.test_v3_post_g3_integration_hardening import manual
from tests_v3.test_v3_four_group_integration import fake_groq

ALPHAS = [0,.1,.2,.25,.3,.4,.45,.5,.55,.6,.7,.75,.8,.9,1]
CTX = seed_context(min_expiry_days=7)


def fixture_snapshot():
    return Snapshot.model_validate_json((Path(__file__).resolve().parents[1] / 'fixtures/v3_c_multitype_regression.json').read_text())


@pytest.mark.parametrize('alpha', ALPHAS)
def test_multitype_c_exact_oracle(alpha):
    s = fixture_snapshot()
    assert len(build_candidate_graph(s, CTX).edges) == 7
    expected, pairs = oracle(s, Fraction(str(alpha)))
    before = s.model_dump()
    result = solve(s, RunIn(algorithm='C', alpha=alpha), CTX)
    assert result.metadata['solver_status'] == 'OPTIMAL'
    assert result.proposal.metrics['J'] == pytest.approx(float(expected[0]), abs=1e-8)
    assert result.proposal.metrics['G'] == pytest.approx(float(expected[1]), abs=1e-8)
    assert quantities(result.proposal) == pairs
    assert s.model_dump() == before
    assert result.metadata['solve_stages'] == len(result.metadata['stage_trace'])
    assert result.metadata['stage_trace'][0]['stage'] == 'J'
    assert result.metadata['stage_trace'][1]['stage'] == 'G'


def test_retry_same_model_once_and_remaining_deadline(monkeypatch):
    original = scipy.optimize.milp
    calls = []
    def forced(c, *, integrality, bounds, constraints, options):
        calls.append((c.copy(), integrality.copy(), bounds.lb.copy(), bounds.ub.copy(), constraints, dict(options)))
        if len(calls) == 2:
            return SimpleNamespace(status=2, x=None)
        return original(c, integrality=integrality, bounds=bounds, constraints=constraints, options=options)
    monkeypatch.setattr(scipy.optimize, 'milp', forced)
    result = solve(snap(), RunIn(algorithm='C', alpha=.5), CTX)
    assert result.metadata['presolve_recovery_stages'] == ['G']
    assert quantities(result.proposal) == {(1,1):4}
    first, second = calls[1], calls[2]
    for a,b in zip(first[:4], second[:4]):
        assert (a == b).all()
    assert first[4] is second[4]
    assert first[5]['presolve'] is True and second[5]['presolve'] is False
    assert 0 < second[5]['time_limit'] <= first[5]['time_limit']
    assert all(call[5]['presolve'] is False for call in calls[2:])
    assert all(call[5]['mip_rel_gap'] == 0 for call in calls)


@pytest.mark.parametrize('fail_stage,status,expected_calls', [(1,2,1),(2,1,2),(2,2,3),(2,4,2)])
def test_fail_closed_no_unbounded_retry(monkeypatch, fail_stage, status, expected_calls):
    original = scipy.optimize.milp
    calls=[]
    def forced(*args, **kwargs):
        calls.append(kwargs['options'])
        if len(calls) >= fail_stage:
            return SimpleNamespace(status=status, x=None)
        return original(*args, **kwargs)
    monkeypatch.setattr(scipy.optimize,'milp',forced)
    with pytest.raises(AllocationError, match=f'C_SOLVER_STATUS_{status}'):
        solve(snap(), RunIn(algorithm='C', alpha=.5), CTX)
    assert len(calls)==expected_calls


def test_recovery_cannot_reset_deadline(monkeypatch):
    from app.v3 import allocation_engine as engine
    original = scipy.optimize.milp
    clock = [0.]
    calls=[]
    monkeypatch.setattr(engine,'monotonic',lambda:clock[0])
    def forced(*args, **kwargs):
        calls.append(kwargs['options'])
        if len(calls)==2:
            clock[0]=30.
            return SimpleNamespace(status=2,x=None)
        return original(*args, **kwargs)
    monkeypatch.setattr(scipy.optimize,'milp',forced)
    with pytest.raises(AllocationError,match='C_TIME_LIMIT at G'):
        solve(snap(),RunIn(algorithm='C',alpha=.5),CTX,time_limit=30.)
    assert len(calls)==2


@pytest.mark.parametrize('chosen', ['B','C'])
def test_multitype_api_approval_handover(tmp_path,monkeypatch,chosen):
    monkeypatch.setattr(db,'DB_PATH',tmp_path/'synthetic.sqlite')
    monkeypatch.setattr(media,'UPLOAD_DIR',tmp_path/'uploads')
    monkeypatch.delenv('GROQ_API_KEY',raising=False)
    monkeypatch.delenv('AI_VISION_MODEL',raising=False)
    create_isolated_db(db.DB_PATH)
    source=fixture_snapshot().model_dump()
    def counts():
        with db.get_db() as c:
            return tuple(c.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in ('allocation_runs','allocation_lines','commitments','token_events','inventory_lots'))
    with TestClient(app) as c:
        a=admin_headers(c); d=register_and_login(c,'donor_cfix','DONOR')
        rs=[register_and_login(c,f'rec_cfix{i}','RECIPIENT') for i in range(3)]
        other=register_and_login(c,'other_cfix','RECIPIENT')
        assert c.get('/api/v3/health').status_code==200
        assert c.get('/api/v3/inventory',headers=rs[0]).status_code==403
        for name in ('vở','tập','tập vở'):
            r=c.get('/api/v3/catalog/lookup',params={'q':name})
            assert r.status_code==200 and r.json()['confirmed_item_type_id']=='NOTEBOOK',r.text
        dl=[{k:v for k,v in item.items() if k in ('item_type_id','subtype','quantity','attributes','condition','expiry_date')} for item in source['items']]
        for line in dl:
            if line['expiry_date']:
                line['expiry_date']=(datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).date()+timedelta(days=31)).isoformat()
        f=create(c,d,dl)
        for line in f['lines']:
            assert upload(c,d,f['id'],line['id'],png()).status_code==201
        assert counts()[-1]==0
        sub=submit(c,d,f); assert sub.status_code==200 and sub.json()['status']=='PENDING_REVIEW',sub.text
        assert counts()[-1]==0
        rv=review(c,a,f,[lot_dict(x['id'],line,line['quantity']) for x,line in zip(f['lines'],dl)])
        assert rv.status_code==200 and counts()[-1]==5,rv.text
        for i,r in enumerate(rs,1):
            lines=[{k:v for k,v in q.items() if k in ('item_type_id','subtype','quantity','requirements','min_condition')} for q in source['requests'] if q['request_id']==i]
            form=c.post('/api/v3/requests',headers=r,json={'purpose':'Synthetic C regression','lines':lines}); assert form.status_code==201,form.text
            fid=form.json()['id']
            if i==3:
                with pytest.MonkeyPatch.context() as m:
                    fake_groq(m,{'status':'PASS','summary':'synthetic pass','flags':[]})
                    sub=c.post(f'/api/v3/requests/{fid}/submit',headers=r)
                assert sub.status_code==200 and sub.json()['status']=='APPROVED',sub.text
            else:
                sub=c.post(f'/api/v3/requests/{fid}/submit',headers=r)
                assert sub.status_code==200 and sub.json()['status']=='NEEDS_REVIEW',sub.text
                rv=manual(c,a,fid); assert rv.status_code==200 and rv.json()['status']=='APPROVED',rv.text
            assert c.get('/api/v3/tokens',headers=r).json()['held']==(10 if i<3 else 8)
        s=Snapshot.model_validate(c.get('/api/v3/allocation/snapshot',headers=a).json())
        assert len(s.items)==5 and len(s.requests)==6
        before=counts()
        # All alternatives must be present, not HTTP 200 with a nested solver error.
        for alpha in (0,.2,.5,1):
            comparison=c.get('/api/v3/allocation/compare',headers=a,params={'alpha':alpha})
            assert comparison.status_code==200,comparison.text
            results=comparison.json()['results']
            assert [x['algorithm'] for x in results]==list('ABC')
            assert all('proposal' in x and 'error' not in x for x in results),results
            assert results[2]['metadata']['solver_status']=='OPTIMAL'
        assert counts()==before
        # Force failure AFTER J: both attempts fail; nothing may persist and lease clears.
        original=scipy.optimize.milp; calls=[]
        def failed(*args,**kwargs):
            calls.append(1)
            return original(*args,**kwargs) if len(calls)==1 else SimpleNamespace(status=2,x=None)
        with pytest.MonkeyPatch.context() as m:
            m.setattr(scipy.optimize,'milp',failed)
            response=c.post('/api/v3/allocation/runs',headers=a,json={'algorithm':'C','alpha':.5})
        assert response.status_code==503,response.text
        assert len(calls)==3 and counts()==before
        with db.get_db() as conn:
            assert svc.setting(conn,svc.LOCK_KEY) is None
        # The identical request must be retryable with real solver and no stale lease.
        proposal=c.post('/api/v3/allocation/runs',headers=a,json={'algorithm':'C','alpha':.5})
        assert proposal.status_code==201,proposal.text
        crun=proposal.json(); cpairs={(x['lot_id'],x['request_line_id']):x['quantity'] for x in crun['proposal']['lines']}
        expected,pairs=oracle(s,Fraction(1,2)); assert cpairs==pairs
        assert crun['proposal']['metrics']['J']==pytest.approx(float(expected[0]),abs=1e-8)
        config=c.get(f'/api/v3/allocation/runs/{crun["id"]}/context',headers=a).json()['config']
        assert config['solver_status']=='OPTIMAL'
        now=datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).replace(hour=18,minute=0,second=0,microsecond=0)
        b=tick(now); assert b.id==tick(now).id and b.algorithm=='B'
        assert counts()[2]==0
        rid=b.id if chosen=='B' else crun['id']
        rv=c.post(f'/api/v3/admin/allocation/runs/{rid}/decision',headers=a,json={'decision':'APPROVED','reason':'Synthetic independent verification'})
        assert rv.status_code==200,rv.text
        assert c.get('/api/v3/results',headers=other).json()==[]
        for r in rs:
            for cm in c.get('/api/v3/results',headers=r).json():
                cid,q=cm['commitment_id'],cm['quantity']; route=f'/api/v3/commitments/{cid}'
                assert c.post(route+'/receive',headers=r,json={'quantity':q,'event_key':f'early-{cid}'}).status_code==409
                assert c.post(route+'/ready',headers=d,json={'quantity':q,'event_key':f'ready-{cid}'}).status_code==200
                assert c.post(route+'/receive',headers=other,json={'quantity':q,'event_key':f'wrong-{cid}'}).status_code==404
                payload={'quantity':q,'event_key':f'receive-{cid}'}
                first=c.post(route+'/receive',headers=r,json=payload); assert first.status_code==200,first.text
                again=c.post(route+'/receive',headers=r,json=payload); assert again.status_code==200 and again.json()==first.json()
        expected_balances=[(8,2,10),(8,2,10),(8,0,12)] if chosen=='B' else [(10,0,10),(6,4,10),(8,0,12)]
        for r,expected_balance in zip(rs,expected_balances):
            t=c.get('/api/v3/tokens',headers=r).json()
            assert (t['used'],t['held'],t['available'])==expected_balance,t
        assert reconcile_database().ok
        with db.get_db() as conn:
            assert conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
            assert not conn.execute('PRAGMA foreign_key_check').fetchall()
