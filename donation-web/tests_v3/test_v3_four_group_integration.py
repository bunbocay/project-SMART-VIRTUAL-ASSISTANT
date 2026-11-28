"""G2/G4/G5/G6: real HTTP handlers, real SQLite, synthetic provider/supply only.
Do not interpret fixture policy activation as group approval or live Groq evidence.
"""
import json
import random
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.v3 import database as db, allocation_service as allocation
from app.v3.ai_service import V3AIService, parse_draft
from app.v3.contracts import AIDraftIn, DonationIn, RequestIn
from app.v3.result_service import reconcile_database
from app.v3.compatibility import POLICY_VERSION
from main import app
from tests_v3.test_g2_catalog_ai import _sample_donation, _mock_groq_factory
from tests_v3.test_g4_token_submit import activate_test_policy, register_and_login, admin_headers, notebook_payload
from tests_v3.test_g6_allocation_handover import _seed_approved_lot, _seed_approved_demand


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'four_groups.db')
    monkeypatch.delenv('GROQ_API_KEY', raising=False)
    monkeypatch.delenv('AI_VISION_MODEL', raising=False)
    db.initialize()
    activate_test_policy(monthly_tokens=100, family_caps={})
    with db.get_db(write=True) as conn:
        allocation.put_setting(conn, 'g5_policy_version', POLICY_VERSION)
        allocation.put_setting(conn, 'min_expiry_days', 7)
    with TestClient(app) as c:
        a=admin_headers(c); d=register_and_login(c,'donor_four','DONOR'); r=register_and_login(c,'recipient_four','RECIPIENT'); other=register_and_login(c,'other_four','RECIPIENT')
        ids=[c.get('/api/v3/auth/me',headers=h).json()['id'] for h in (a,d,r,other)]
        yield c,a,d,r,other,ids


def fake_groq(monkeypatch, raw):
    calls=[]
    class Groq:
        def __init__(self, **kwargs):
            self.chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=self.create))
        def create(self, **kwargs):
            calls.append(kwargs['model'])
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=raw if isinstance(raw,str) else json.dumps(raw)))])
    monkeypatch.setitem(sys.modules,'groq',types.SimpleNamespace(Groq=Groq))
    monkeypatch.setenv('GROQ_API_KEY','synthetic-key-not-a-real-secret')
    return calls


@pytest.mark.parametrize('raw',[
    {'status':'PASS','summary':'OK','flags':[123]},
    {'status':'PASS','summary':'OK'},
    {'status':'PASS','summary':'OK','flags':{}},
    {'status':'PASS','flags':[]},
    {'status':'PASS','summary':' ','flags':[]},
    {'status':'PASS','summary':'OK','flags':[' ']},
    {'status':'PASS','summary':'OK','flags':[],'role':'ADMIN'},
    {'status':'APPROVED','summary':'OK','flags':[]},
    '{"status":"PASS","status":"PASS","summary":"OK","flags":[]}',
    {'status':'PASS','summary':'OK','flags':['WARNING']},
])
def test_provider_cannot_auto_approve_invalid_response(env,monkeypatch,raw):
    c,a,d,r,other,ids=env; calls=fake_groq(monkeypatch,raw)
    created=c.post('/api/v3/requests',headers=r,json=notebook_payload(2));assert created.status_code==201,created.text
    fid=created.json()['id'];res=c.post(f'/api/v3/requests/{fid}/submit',headers=r)
    assert res.status_code==200,res.text
    assert res.json()['status']=='NEEDS_REVIEW' and len(calls)==1
    assert c.get('/api/v3/queue',headers=a).json()==[]
    assert c.get('/api/v3/tokens',headers=r).json()['held']==2
    evidence=c.get(f'/api/v3/admin/reviews/requests/{fid}/assessment',headers=a)
    assert evidence.status_code==200 and evidence.json()['assessment']['status'] in ('UNAVAILABLE','NEEDS_REVIEW')
    assert c.get(f'/api/v3/admin/reviews/requests/{fid}/assessment',headers=other).status_code==403


@pytest.mark.parametrize('algorithm,alpha',[('A',None),('B',None),('C',.2),('C',.5)])
def test_full_recipient_flow(env,monkeypatch,algorithm,alpha):
    c,a,d,r,other,(aid,did,rid,oid)=env
    _seed_approved_lot(did,aid,quantity=3)
    calls=fake_groq(monkeypatch,{'status':'PASS','summary':'Nhu cầu rõ ràng.','flags':[]})
    form=c.post('/api/v3/requests',headers=r,json=notebook_payload(2));assert form.status_code==201
    fid=form.json()['id'];sub=c.post(f'/api/v3/requests/{fid}/submit',headers=r);assert sub.status_code==200,sub.text
    assert sub.json()['status']=='APPROVED' and len(calls)==1
    assert c.get('/api/v3/tokens',headers=r).json()['held']==2
    with db.get_db() as conn:before=conn.execute('SELECT count(*) FROM allocation_runs').fetchone()[0]
    compare=c.get('/api/v3/allocation/compare?alpha=0.5',headers=a);assert compare.status_code==200,compare.text
    assert [x['algorithm'] for x in compare.json()['results']]==list('ABC')
    assert compare.json()['benchmark_only'] is True
    assert c.get('/api/v3/allocation/compare?alpha=0.5',headers=r).status_code==403
    with db.get_db() as conn:assert conn.execute('SELECT count(*) FROM allocation_runs').fetchone()[0]==before
    proposal=c.post('/api/v3/allocation/runs',headers=a,json={'algorithm':algorithm,'alpha':alpha});assert proposal.status_code==201,proposal.text
    run=proposal.json()['id']
    with db.get_db() as conn:assert conn.execute('SELECT count(*) FROM commitments').fetchone()[0]==0
    approve=c.post(f'/api/v3/admin/allocation/runs/{run}/decision',headers=a,json={'decision':'APPROVED','reason':'synthetic test'});assert approve.status_code==200,approve.text
    with db.get_db() as conn:cid=conn.execute('SELECT id FROM commitments').fetchone()[0]
    assert c.post(f'/api/v3/commitments/{cid}/receive',headers=other,json={'event_key':'wrong','quantity':1}).status_code==404
    def hand(action,headers,q,k):return c.post(f'/api/v3/commitments/{cid}/{action}',headers=headers,json={'quantity':q,'event_key':k})
    assert hand('ready',d,2,'ready').status_code==200
    assert hand('receive',r,1,'receive').status_code==200
    assert hand('receive',r,1,'receive').status_code==200
    cancel=c.post(f'/api/v3/admin/commitments/{cid}/cancel?mode=DEMAND_WITHDRAWN',headers=a,json={'event_key':'cancel','quantity':1,'reason':'synthetic test'});assert cancel.status_code==200,cancel.text
    balance=c.get('/api/v3/tokens',headers=r).json();assert (balance['held'],balance['used'],balance['available'])==(0,1,99)
    assert reconcile_database().ok
    assert c.get('/api/v3/admin/reconciliation',headers=a).json()['ok'] is True
    assert c.get('/api/v3/admin/reconciliation',headers=r).status_code==403
    assert c.get('/api/v3/results',headers=other).json()==[]


@pytest.mark.parametrize('scenario',range(6))
@pytest.mark.parametrize('algorithm,alpha',[('A',None),('B',None),('C',0),('C',.2),('C',.5),('C',1)])
def test_matrix_real_engine_and_verifier(env,scenario,algorithm,alpha):
    c,a,d,r,other,(aid,did,rid,oid)=env; rng=random.Random(803+scenario)
    for i in range(2):_seed_approved_lot(did,aid,quantity=rng.randint(1,5),attributes={'pages':100 if i==0 else 200,'blank_pages':100,'paper_size':'A5'})
    for i in range(3):_seed_approved_demand(rid,aid,quantity=rng.randint(1,5),requirements={'pages':rng.choice([50,100,200,300])},approved_at=f'2026-11-20T0{8-i}:00:00Z')
    out=c.post('/api/v3/allocation/runs',headers=a,json={'algorithm':algorithm,'alpha':alpha});assert out.status_code==201,out.text
    decision=c.post(f'/api/v3/admin/allocation/runs/{out.json()["id"]}/decision',headers=a,json={'decision':'APPROVED','reason':'matrix'});assert decision.status_code==200,decision.text
    assert reconcile_database().ok


@pytest.mark.parametrize('mode,held,withdrawn,cancelled', [('REALLOCATE',12,0,0),('SUPPLY_WITHDRAWN',12,2,0),('DEMAND_WITHDRAWN',0,0,2),('BOTH_WITHDRAWN',0,2,2)])
def test_weighted_token_handover_cancel_modes(env,mode,held,withdrawn,cancelled):
    c,a,d,r,other,(aid,did,rid,oid)=env
    lot=_seed_approved_lot(did,aid,quantity=3,item_type_id='BACKPACK',subtype='LAPTOP',attributes={'straps_intact':'YES','zipper_works':'YES','max_laptop_inches':'15.6','water_resistance':'RESISTANT','laptop_compartment':'YES'})
    line=_seed_approved_demand(rid,aid,quantity=3,item_type_id='BACKPACK',subtype=None)
    out=c.post('/api/v3/allocation/runs',headers=a,json={'algorithm':'A'});assert out.status_code==201,out.text
    dec=c.post(f'/api/v3/admin/allocation/runs/{out.json()["id"]}/decision',headers=a,json={'decision':'APPROVED'});assert dec.status_code==200,dec.text
    with db.get_db() as conn:cid=conn.execute('SELECT id FROM commitments').fetchone()[0]
    for path,h,q,k in [(f'/commitments/{cid}/ready',d,3,'ready'),(f'/commitments/{cid}/receive',r,1,'received'),(f'/commitments/{cid}/receive',r,1,'received'),(f'/admin/commitments/{cid}/cancel?mode={mode}',a,2,'cancel'),(f'/admin/commitments/{cid}/cancel?mode={mode}',a,2,'cancel')]:
        response=c.post('/api/v3'+path,headers=h,json={'quantity':q,'event_key':k,'reason':'synthetic test'});assert response.status_code==200,response.text
    with db.get_db() as conn:
        assert conn.execute('SELECT held FROM v_token_held WHERE request_line_id=?',(line,)).fetchone()[0]==held
        assert conn.execute('SELECT withdrawn_quantity FROM inventory_lots WHERE id=?',(lot,)).fetchone()[0]==withdrawn
        assert conn.execute('SELECT cancelled_quantity FROM request_lines WHERE id=?',(line,)).fetchone()[0]==cancelled
        assert conn.execute("SELECT sum(amount) FROM token_events WHERE request_line_id=? AND kind='CONSUME'",(line,)).fetchone()[0]==6
    assert reconcile_database().ok


def test_catalog_disabled_and_drift(env):
    c,a,d,r,other,ids=env
    with db.get_db(write=True) as conn:conn.execute("UPDATE item_types SET active=0 WHERE id='NOTEBOOK'")
    assert all(x['id']!='NOTEBOOK' for x in c.get('/api/v3/catalog').json()['items'])
    assert c.get('/api/v3/catalog/NOTEBOOK/fields').status_code==404
    assert c.post('/api/v3/ai/parse',headers=r,json={'mode':'request','text':'cần 2 vở'}).json()['status']=='UNAVAILABLE'
    assert c.post('/api/v3/requests',headers=r,json=notebook_payload(1)).status_code==422
    with db.get_db(write=True) as conn:conn.execute("UPDATE item_types SET name='tampered' WHERE id='BACKPACK'")
    assert c.get('/api/v3/catalog/lookup?q=balo').status_code==503
    assert c.post('/api/v3/ai/parse',headers=r,json={'mode':'request','text':'cần 2 balo'}).status_code==503


@pytest.mark.parametrize('text,mode,expected',[
    ('tặng 5 quyển vở và 2 balo','donation','NEEDS_CLARIFICATION'),
    ('tặng 2 vở ô ly A5 100 trang mới và 3 balo laptop chống nước cũ','donation','NEEDS_CLARIFICATION'),
    ('cần 2 balo laptop chống nước','request','READY'),
    ('tặng -2 vở ô ly mới','donation','NEEDS_CLARIFICATION'),
    ('tặng 100001 vở ô ly mới','donation','NEEDS_CLARIFICATION'),
    ('tặng vở 100 trang mới','donation','NEEDS_CLARIFICATION'),
    ('tặng 2 vở ô ly không còn tốt','donation','NEEDS_CLARIFICATION'),
    ('cần áo khoác hoặc chăn','request','NEEDS_CLARIFICATION'),
    ('tặng 5 gói mì','donation','NEEDS_CLARIFICATION'),
    ('tặng 5 đôi vớ mới','donation','NEEDS_CLARIFICATION'),
    ('tặng 1 balo quân đội','donation','UNAVAILABLE'),
])
def test_offline_known_cases(text,mode,expected):
    result=parse_draft(AIDraftIn(mode=mode,text=text),force_offline=True)
    assert result.status==expected,result
    if result.status=='READY':(DonationIn if mode=='donation' else RequestIn).model_validate(result.draft)
    if '5 quyển vở và 2 balo' in text:assert [(l['item_type_id'],l['quantity']) for l in result.draft['lines']]==[('NOTEBOOK',5),('BACKPACK',2)]
    if 'gói mì' in text:assert result.draft['lines'][0]['item_type_id']=='INSTANT_NOODLES'
    if 'đôi vớ' in text:assert result.draft['lines'][0]['item_type_id']=='SOCKS'
    if 'laptop chống nước' in text:
        last=result.draft['lines'][-1]; assert last['subtype']=='LAPTOP' and last.get('attributes',last.get('requirements'))['water_resistance']=='WATERPROOF'


def test_llm_cannot_drop_a_known_line():
    raw={'status':'READY','draft':{'purpose':'Học tập','lines':[{'item_type_id':'NOTEBOOK','subtype':None,'quantity':2,'requirements':{},'min_condition':'USABLE'}]},'missing_fields':[],'message':'OK'}
    result=parse_draft(AIDraftIn(mode='request',text='cần 2 vở và 3 balo laptop chống nước'),client_factory=_mock_groq_factory(json.dumps(raw)))
    assert result.status=='NEEDS_CLARIFICATION' and len(result.draft['lines'])==2


def test_donor_image_validation_before_provider(tmp_path):
    bad=tmp_path/'bad.png';bad.write_bytes(b'\x89PNG\r\n\x1a\n'+b'\0'*32)
    good=tmp_path/'good.png';Image.new('RGB',(10,10),'white').save(good)
    calls=[]
    def factory(**kwargs):
        calls.append(1); return _mock_groq_factory('{"status":"PASS","summary":"OK","flags":[]}')(**kwargs)
    ai=V3AIService(client_factory=factory)
    assert ai.assess_donation(_sample_donation(),[str(bad)]).status=='NEEDS_REVIEW'
    assert ai.assess_donation(_sample_donation(),[str(good),str(bad)]).status=='NEEDS_REVIEW'
    assert calls==[]
    assert ai.assess_donation(_sample_donation(),[str(good)]).status=='PASS' and len(calls)==1
    malformed=V3AIService(client_factory=_mock_groq_factory('{"status":"PASS","flags":[123],"summary":"OK"}'))
    assert malformed.assess_donation(_sample_donation(),[str(good)]).status=='UNAVAILABLE'


def test_ui_assets_and_safe_dom(env):
    c,a,d,r,other,ids=env
    assert c.get('/static/v3/allocation/index.html').status_code==200
    assert c.get('/static/v3/allocation/allocation.js').status_code==200
    assert c.get('/static/v3/allocation/allocation.css').status_code==200
    import re
    for p in (Path(__file__).parents[1]/'static/v3').rglob('*.js'):
        assert not re.search(r'\.(innerHTML|outerHTML|insertAdjacentHTML)\b',p.read_text(encoding='utf-8')),p


def test_sdk_connection_errors_retry_bounded(monkeypatch):
    from app.v3.ai_service import _call_with_retry
    class APIConnectionError(Exception): pass
    class APITimeoutError(APIConnectionError): pass
    monkeypatch.setitem(sys.modules, 'groq', SimpleNamespace(APIConnectionError=APIConnectionError, APITimeoutError=APITimeoutError))
    calls=[]
    def flaky():
        calls.append(1)
        if len(calls)==1: raise APITimeoutError('synthetic transient')
        return 'ok'
    assert _call_with_retry(flaky)=='ok' and len(calls)==2
    calls.clear()
    def unavailable():
        calls.append(1);raise APIConnectionError('synthetic permanent')
    with pytest.raises(APIConnectionError):_call_with_retry(unavailable)
    assert len(calls)==2
