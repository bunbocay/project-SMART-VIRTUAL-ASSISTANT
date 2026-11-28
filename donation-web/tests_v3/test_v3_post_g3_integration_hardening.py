"""Phase-1 integration regression. Synthetic data and DB only; no live AI or policy approval.

The old suite remains unchanged. API handlers, SQLite, G3/G4/G5/G6 services are
real; Groq transport/AI response is injected only at the indicated boundary.
"""
import json
from datetime import datetime, timezone

import pytest

from app.v3 import database as db, allocation_service as allocation
from app.v3.ai_service import V3AIService
from app.v3.catalog import BY_ID
from app.v3.compatibility import POLICY_VERSION
from app.v3.contracts import Assessment
from app.v3.result_service import reconcile_database
from app.v3.scheduler import tick
from tests_v3.g3_helpers import count, notebook
from tests_v3.test_external_g3_review import e, create, review, submit as submit_donation
from tests_v3.test_g3_media_submit import png, upload
from tests_v3.test_g3_inventory import lot_dict
from tests_v3.test_g4_token_submit import notebook_payload
from tests_v3.test_v3_four_group_integration import fake_groq


def draft(c, r, payload=None):
    res = c.post('/api/v3/requests', headers=r, json=payload or notebook_payload(3))
    assert res.status_code == 201, res.text
    return res.json()


def submit(c, r, form_id):
    return c.post(f'/api/v3/requests/{form_id}/submit', headers=r)


def manual(c, a, form_id, decision='APPROVED'):
    return c.post(f'/api/v3/admin/reviews/requests/{form_id}', headers=a,
                  json={'decision': decision, 'revision': 1, 'reason': 'synthetic review'})


def mutate_catalog(field, value, item='NOTEBOOK'):
    assert field in {'name', 'category', 'unit', 'definition_json', 'token_cost'}
    with db.get_db(write=True) as conn:
        conn.execute(f'UPDATE item_types SET {field}=? WHERE id=?', (value, item))


def approved_stock(c, a, d, line=None):
    line = line or notebook(5)
    f = create(c, d, [line])
    lid = f['lines'][0]['id']
    assert upload(c, d, f['id'], lid, png()).status_code == 201
    assert submit_donation(c, d, f).status_code == 200
    res = review(c, a, f, [lot_dict(lid, line, line['quantity'])])
    assert res.status_code == 200, res.text
    return c.get('/api/v3/inventory', headers=a).json()[0]['id']


def approved_demand(c, a, r, payload=None):
    f = draft(c, r, payload)
    res = submit(c, r, f['id'])
    assert res.status_code == 200, res.text
    if res.json()['status'] == 'NEEDS_REVIEW':
        res = manual(c, a, f['id'])
    assert res.status_code == 200 and res.json()['status'] == 'APPROVED', res.text
    return f


def run(c, a, algo='A', alpha=None):
    return c.post('/api/v3/allocation/runs', headers=a, json={'algorithm': algo, 'alpha': alpha})


def decide(c, a, rid, decision='APPROVED'):
    return c.post(f'/api/v3/admin/allocation/runs/{rid}/decision', headers=a,
                  json={'decision': decision, 'reason': 'synthetic review'})


def token(c, r):
    res = c.get('/api/v3/tokens', headers=r)
    assert res.status_code == 200, res.text
    return res.json()


def assert_clean_balances():
    with db.get_db() as conn:
        assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
        assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    assert reconcile_database().ok


@pytest.mark.parametrize('field,value,item', [
    ('unit', 'PIECE', 'NOTEBOOK'),
    ('name', 'Renamed notebook', 'NOTEBOOK'),
    ('category', 'OTHER', 'NOTEBOOK'),
    ('definition_json', '{}', 'NOTEBOOK'),
    ('unit', 'BOOK', 'ERASER'),  # unrelated item: entire canonical set is out of sync
])
@pytest.mark.parametrize('stage', ['before', 'during', 'admin'])
def test_catalog_drift_across_all_request_gates(e, monkeypatch, field, value, item, stage):
    c, a, d, r = e
    f = draft(c, r)
    calls = []
    def assess(self, form):
        calls.append(form.id)
        if stage == 'during':
            mutate_catalog(field, value, item)
        return Assessment(status='UNAVAILABLE' if stage == 'admin' else 'PASS', summary='synthetic', flags=[])
    monkeypatch.setattr(V3AIService, 'assess_request', assess)
    if stage == 'before':
        mutate_catalog(field, value, item)
    res = submit(c, r, f['id'])
    if stage == 'before':
        assert res.status_code == 409 and 'CATALOG_DRIFT' in res.text
        assert calls == [] and token(c, r)['held'] == 0
        assert count('SELECT count(*) FROM token_events') == 0
        assert c.get(f'/api/v3/requests/{f["id"]}', headers=r).json()['status'] == 'DRAFT'
    else:
        assert res.status_code == 200 and res.json()['status'] == 'NEEDS_REVIEW', res.text
        assert calls == [f['id']] and token(c, r)['held'] == 3
        if stage == 'admin':
            mutate_catalog(field, value, item)
        rejected = manual(c, a, f['id'])
        assert rejected.status_code == 409 and 'CATALOG_DRIFT' in rejected.text, rejected.text
        assert count("SELECT count(*) FROM review_records WHERE request_id IS NOT NULL AND decision='APPROVED'") == 0
        assert token(c, r)['held'] == 3
    assert c.get('/api/v3/catalog').status_code == 503
    assert c.get('/api/v3/allocation/compare', headers=a).status_code == 409
    assert c.get('/api/v3/queue', headers=a).json() == []
    # Repair/resolution paths remain possible, no hold leaks and no implicit approval.
    assert c.post(f'/api/v3/requests/{f["id"]}/cancel', headers=r).status_code == 200
    assert token(c, r)['held'] == 0
    mutate_catalog(field, json.dumps(BY_ID[item]) if field == 'definition_json' else BY_ID[item][field], item)
    assert_clean_balances()


def test_catalog_drift_unrelated_blocks_donor_lot_creation(e):
    c, a, d, r = e
    line = notebook(3)
    f = create(c, d, [line]); lid = f['lines'][0]['id']
    assert upload(c, d, f['id'], lid, png()).status_code == 201
    mutate_catalog('unit', 'BOOK', 'ERASER')
    res = submit_donation(c, d, f)
    assert res.status_code in (409, 422) and 'catalog' in res.text.lower(), res.text
    assert count('SELECT count(*) FROM ai_assessments') == 0
    mutate_catalog('unit', BY_ID['ERASER']['unit'], 'ERASER')
    assert submit_donation(c, d, f).status_code == 200
    mutate_catalog('unit', 'BOOK', 'ERASER')
    res = review(c, a, f, [lot_dict(lid, line, 3)])
    assert res.status_code == 409 and 'CATALOG_CHANGED' in res.text, res.text
    assert count('SELECT count(*) FROM inventory_lots') == 0
    mutate_catalog('unit', BY_ID['ERASER']['unit'], 'ERASER')
    assert review(c, a, f, [lot_dict(lid, line, 3)]).status_code == 200
    assert_clean_balances()


SAFETY = [('SHOES', 'complete_pair'), ('WATER', 'sealed'), ('BACKPACK', 'straps_intact'),
          ('BACKPACK', 'zipper_works'), ('SCHOOL_BAG', 'strap_intact'),
          ('PENCIL_CASE', 'closure_works'), ('BALLPOINT_PEN', 'works')]


def req(item, reqs):
    return {'purpose': 'synthetic demand', 'lines': [{'item_type_id': item, 'subtype': None,
             'requirements': reqs, 'quantity': 1, 'min_condition': 'USABLE'}]}


@pytest.mark.parametrize('item,key', SAFETY)
def test_safety_requirements_are_rejected_before_hold_and_ui_schema_agrees(e, item, key):
    c, a, d, r = e
    payload = req(item, {key: 'NO'})
    res = c.post('/api/v3/requests', headers=r, json=payload)
    assert res.status_code == 422, res.text
    assert key in res.text and count('SELECT count(*) FROM request_forms') == 0
    f = draft(c, r, req(item, {}))  # optional means optional, not forced YES in demand
    res = c.patch(f'/api/v3/requests/{f["id"]}', headers=r, json=payload)
    assert res.status_code == 422 and key in res.text
    assert c.get(f'/api/v3/requests/{f["id"]}', headers=r).json()['lines'][0]['requirements'] == {}
    fields = c.get(f'/api/v3/catalog/{item}/fields?mode=request').json()['fields']
    assert next(x for x in fields if x['key'] == key)['values'] == ['YES']
    donation_fields = c.get(f'/api/v3/catalog/{item}/fields?mode=donation').json()['fields']
    assert next(x for x in donation_fields if x['key'] == key)['values'] == ['YES','NO']
    assert key in c.get('/api/v3/catalog').json()['request_safety_yes']
    assert token(c, r)['held'] == 0


@pytest.mark.parametrize('stage', ['before', 'during', 'admin'])
def test_legacy_invalid_safety_demand_revalidated_and_remains_cancellable(e, monkeypatch, stage):
    c, a, d, r = e
    f = draft(c, r, req('SHOES', {'size_eu':30}))
    def corrupt():
        with db.get_db(write=True) as conn:
            conn.execute('UPDATE request_lines SET requirements_json=? WHERE request_id=?',
                         (json.dumps({'size_eu':30,'complete_pair':'NO'}), f['id']))
    def assess(self, form):
        if stage == 'during': corrupt()
        return Assessment(status='UNAVAILABLE' if stage == 'admin' else 'PASS', summary='synthetic', flags=[])
    monkeypatch.setattr(V3AIService, 'assess_request', assess)
    if stage == 'before': corrupt()
    res = submit(c, r, f['id'])
    if stage == 'before':
        assert res.status_code == 422 and 'complete_pair' in res.text
        assert token(c, r)['held'] == 0
    else:
        assert res.status_code == 200 and res.json()['status'] == 'NEEDS_REVIEW', res.text
        if stage == 'admin': corrupt()
        res = manual(c, a, f['id'])
        assert res.status_code == 422 and 'complete_pair' in res.text, res.text
        assert token(c, r)['held'] == 4
    assert c.get(f'/api/v3/requests/{f["id"]}', headers=r).status_code == 200
    assert c.get('/api/v3/queue', headers=a).json() == []
    assert c.post(f'/api/v3/requests/{f["id"]}/cancel', headers=r).status_code == 200
    assert token(c, r)['held'] == 0
    assert_clean_balances()


@pytest.mark.parametrize('text,item,key', [
    ('cần 1 đôi giày không đủ đôi', 'SHOES', 'complete_pair'),
    ('cần 1 chai nước đóng chai không còn niêm phong', 'WATER', 'sealed'),
    ('cần 1 bút bi không viết được', 'BALLPOINT_PEN', 'works'),
])
def test_ai_offline_and_provider_cannot_drop_unsafe_requirement(e, monkeypatch, text, item, key):
    c, a, d, r = e
    body = {'mode':'request', 'text':text}
    out = c.post('/api/v3/ai/parse', headers=r, json=body).json()
    assert out['status'] == 'NEEDS_CLARIFICATION', out
    assert out['draft']['lines'][0]['requirements'][key] == 'NO'
    # A provider attempts to drop the explicit unsafe requirement and claim READY.
    calls = fake_groq(monkeypatch, {'status':'READY','draft':req(item, {}), 'missing_fields':[], 'message':'synthetic'})
    out = c.post('/api/v3/ai/parse', headers=r, json=body).json()
    assert calls and out['status'] != 'READY', out
    assert out['draft']['lines'][0]['requirements'][key] == 'NO'
    assert count('SELECT count(*) FROM request_forms') == 0
    assert token(c, r)['held'] == 0


def test_legitimate_negative_non_safety_and_no_stock_queue(e, monkeypatch):
    c, a, d, r = e
    fake_groq(monkeypatch, {'status':'PASS','summary':'synthetic','flags':[]})
    f = approved_demand(c, a, r, req('BACKPACK', {'laptop_compartment':'NO','water_resistance':'NONE'}))
    assert c.get('/api/v3/queue', headers=a).json()[0]['request_id'] == f['id']
    assert token(c, r)['held'] == 6
    for algo in 'ABC':
        res = run(c, a, algo, .5 if algo=='C' else None)
        assert res.status_code == 201 and res.json()['proposal']['lines'] == []
    assert count('SELECT count(*) FROM commitments') == 0
    assert_clean_balances()


@pytest.mark.parametrize('alias', ['wrong-version', 1, {}, ''])
def test_conflicting_allocation_policy_blocks_compare_manual_and_scheduler(e, alias):
    c, a, d, r = e
    with db.get_db(write=True) as conn:
        allocation.put_setting(conn,'allocation_policy_version',alias)
        allocation.put_setting(conn,'scheduled_algorithm','A')
    assert c.get('/api/v3/allocation/compare',headers=a).status_code == 409
    res = run(c,a)
    assert res.status_code == 409 and 'INVALID_POLICY_CONFIG' in res.text
    assert tick(datetime(2026,11,29,11,tzinfo=timezone.utc)) is None
    assert count('SELECT count(*) FROM allocation_runs') == 0
    with db.get_db(write=True) as conn:
        assert allocation.setting(conn,allocation.LOCK_KEY) is None
        allocation.put_setting(conn,'allocation_policy_version',POLICY_VERSION)
    assert run(c,a).status_code == 201


def test_policy_alias_change_during_solve_rolls_back_lease(e,monkeypatch):
    c,a,d,r=e
    original=allocation.solve
    def changing(*args,**kwargs):
        result=original(*args,**kwargs)
        with db.get_db(write=True) as conn:
            allocation.put_setting(conn,'allocation_policy_version','other')
        return result
    monkeypatch.setattr(allocation,'solve',changing)
    res=run(c,a)
    assert res.status_code==409 and 'INVALID_POLICY_CONFIG' in res.text
    assert count('SELECT count(*) FROM allocation_runs')==0
    with db.get_db() as conn: assert allocation.setting(conn,allocation.LOCK_KEY) is None


def test_cost_only_diagnostic_does_not_reprice_existing_hold(e,monkeypatch):
    """Proposed policy: live DB cost for new holds; immutable existing hold."""
    c,a,d,r=e
    fake_groq(monkeypatch,{'status':'PASS','summary':'synthetic','flags':[]})
    f=approved_demand(c,a,r)
    mutate_catalog('token_cost',2)
    ver=c.get('/api/v3/catalog/version').json()
    assert ver['definition_in_sync'] and ver['seed_cost_mismatches']==['NOTEBOOK'] and not ver['in_sync']
    live=c.get('/api/v3/catalog'); assert live.status_code==200
    assert next(x for x in live.json()['items'] if x['id']=='NOTEBOOK')['token_cost']==2
    assert token(c,r)['held']==3
    assert c.get(f'/api/v3/requests/{f["id"]}',headers=r).json()['lines'][0]['token_cost']==1
    assert c.post(f'/api/v3/requests/{f["id"]}/cancel',headers=r).status_code==200
    assert token(c,r)['held']==0
    assert_clean_balances()


def test_operational_functional_unknown_cannot_be_proposed_or_committed(e):
    c,a,d,r=e
    line={'item_type_id':'BACKPACK','subtype':'SCHOOL','attributes':{'straps_intact':'YES','zipper_works':'YES'},'quantity':2,'condition':'GOOD'}
    lot=approved_stock(c,a,d,line)
    approved_demand(c,a,r,req('BACKPACK',{}))
    good=run(c,a); assert good.status_code==201,good.text
    rid=good.json()['id']; assert good.json()['proposal']['lines']
    with db.get_db(write=True) as conn:
        conn.execute('UPDATE inventory_lots SET attributes_json=? WHERE id=?',(json.dumps({'zipper_works':'YES'}),lot))
    res=run(c,a,'B'); assert res.status_code==409 and 'LOT_SAFETY_UNCONFIRMED' in res.text,res.text
    assert c.get('/api/v3/allocation/compare',headers=a).status_code==409
    res=decide(c,a,rid); assert res.status_code==409 and 'STALE_COMPATIBILITY' in res.text,res.text
    assert count('SELECT count(*) FROM commitments')==0
    with db.get_db(write=True) as conn:
        conn.execute('UPDATE inventory_lots SET attributes_json=? WHERE id=?',(json.dumps(line['attributes']),lot))
    assert_clean_balances()


@pytest.mark.parametrize('stage,mutation', [('ready','catalog'),('receive','catalog'),('ready','attributes'),('receive','attributes')])
def test_handover_rechecks_catalog_and_current_pair_without_double_settlement(e,stage,mutation):
    c,a,d,r=e
    lot=approved_stock(c,a,d)
    approved_demand(c,a,r,req('NOTEBOOK',{'paper_size':'A4'}))
    x=run(c,a); assert x.status_code==201,x.text
    assert decide(c,a,x.json()['id']).status_code==200
    with db.get_db() as conn: cid=conn.execute('SELECT id FROM commitments').fetchone()[0]
    def hand(action,headers,key):
        return c.post(f'/api/v3/commitments/{cid}/{action}',headers=headers,json={'event_key':key,'quantity':1})
    if stage=='receive': assert hand('ready',d,'ready').status_code==200
    if mutation=='catalog': mutate_catalog('unit','PIECE')
    else:
        with db.get_db(write=True) as conn:
            conn.execute('UPDATE inventory_lots SET attributes_json=? WHERE id=?',(json.dumps({'paper_size':'A5','pages':100,'blank_pages':0}),lot))
    before=count('SELECT count(*) FROM handover_events')
    res=hand(stage,d if stage=='ready' else r,'new-'+stage)
    assert res.status_code==409,res.text
    assert count('SELECT count(*) FROM handover_events')==before
    assert token(c,r)['used']==0 and token(c,r)['held']==1
    if mutation=='catalog': mutate_catalog('unit','BOOK')
    else:
        with db.get_db(write=True) as conn:
            conn.execute('UPDATE inventory_lots SET attributes_json=? WHERE id=?',(json.dumps(notebook()['attributes']),lot))
    if stage=='ready': assert hand('ready',d,'new-ready').status_code==200
    assert hand('receive',r,'received').status_code==200
    assert hand('receive',r,'received').status_code==200
    assert token(c,r)['used']==1 and token(c,r)['held']==0
    assert_clean_balances()


@pytest.mark.parametrize('algo,alpha',[('A',None),('B',None),('C',0),('C',.2),('C',.5),('C',1)])
def test_full_no_key_multi_group_round_trip(e,algo,alpha):
    c,a,d,r=e
    approved_stock(c,a,d)
    f=approved_demand(c,a,r,notebook_payload(3))
    x=run(c,a,algo,alpha); assert x.status_code==201,x.text
    rid=x.json()['id']
    assert count('SELECT count(*) FROM commitments')==0
    assert decide(c,a,rid).status_code==200
    with db.get_db() as conn: cid=conn.execute('SELECT id FROM commitments').fetchone()[0]
    assert c.post(f'/api/v3/commitments/{cid}/ready',headers=d,json={'event_key':'ready','quantity':3}).status_code==200
    assert c.post(f'/api/v3/commitments/{cid}/receive',headers=r,json={'event_key':'receive','quantity':1}).status_code==200
    cancelled=c.post(f'/api/v3/admin/commitments/{cid}/cancel?mode=BOTH_WITHDRAWN',headers=a,json={'event_key':'cancel','quantity':2,'reason':'synthetic'})
    assert cancelled.status_code==200,cancelled.text
    lot=c.get('/api/v3/inventory',headers=a).json()[0]
    assert (lot['available_quantity'],lot['reserved_quantity'],lot['delivered_quantity'],lot['withdrawn_quantity'])==(2,0,1,2)
    assert (token(c,r)['held'],token(c,r)['used'])==(0,1)
    assert_clean_balances()


@pytest.mark.parametrize('algo,alpha',[('A',None),('B',None),('C',.5)])
def test_rejected_run_retry_remains_idempotent_until_adr05(e,algo,alpha):
    c,a,d,r=e
    approved_stock(c,a,d); approved_demand(c,a,r)
    x=run(c,a,algo,alpha); assert x.status_code==201
    rid=x.json()['id']; assert decide(c,a,rid,'REJECTED').status_code==200
    y=run(c,a,algo,alpha); assert y.status_code==201
    assert y.json()['id']==rid and y.json()['status']=='REJECTED'
    assert decide(c,a,rid).status_code==409
    assert count('SELECT count(*) FROM allocation_runs')==1 and count('SELECT count(*) FROM commitments')==0
