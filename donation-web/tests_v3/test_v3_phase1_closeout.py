"""Independent Phase-1 closeout. Synthetic DB/images, fake provider only."""
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.v3 import database as db, allocation_service as alloc
from app.v3.ai_service import parse_draft
from app.v3.catalog import BY_ID, donation_required_fields, request_safety_keys
from app.v3.contracts import AIDraftIn
from app.v3.donation_service import _is_stale
from app.v3.phase1_policy import proposed_settings, create_isolated_db
from app.v3.scheduler import tick
from tests_v3.test_external_g3_review import e, create, review, submit, upload, png, lot_dict
from tests_v3.test_v3_post_g3_integration_hardening import approved_stock, approved_demand, run, decide, mutate_catalog, token, assert_clean_balances
from tests_v3.test_v3_four_group_integration import fake_groq
from tests_v3.g3_helpers import count, notebook


@pytest.mark.parametrize('item_id', sorted(BY_ID))
def test_all_donation_field_schemas(e,item_id):
    c,a,d,r=e
    out=c.get(f'/api/v3/catalog/{item_id}/fields?mode=donation'); assert out.status_code==200
    fields={x['key']:x for x in out.json()['fields']}
    for key in donation_required_fields(item_id):
        assert fields[key]['required'] and not fields[key]['allow_null']
    for key in set(fields)&set(request_safety_keys()):
        assert fields[key]['submit_requires']=='YES'
    # Recipient may omit every safety requirement, never request explicitly unsafe stock.
    rec=c.get(f'/api/v3/catalog/{item_id}/fields?mode=request').json()
    for f in rec['fields']:
        if f['key'] in request_safety_keys(): assert not f['required'] and f['values']==['YES']

@pytest.mark.parametrize('text,item,keys',[
 ('tặng 3 balo laptop chống nước cũ','BACKPACK',('straps_intact','zipper_works')),
 ('tặng 2 cặp xách tay mới','SCHOOL_BAG',('strap_intact','closure_works')),
 ('tặng 3 bút bi mới','BALLPOINT_PEN',('works',)),
 ('tặng 2 túi bút mới','PENCIL_CASE',('closure_works',)),
])
def test_missing_safety_parse_then_confirm_submit(e,text,item,keys):
    c,a,d,r=e
    res=c.post('/api/v3/ai/parse',headers=d,json={'mode':'donation','text':text}); assert res.status_code==200,res.text
    out=res.json(); assert out['status']=='NEEDS_CLARIFICATION',out
    line=out['draft']['lines'][0]; assert line['item_type_id']==item, out
    for k in keys: assert f'lines.0.attributes.{k}' in out['missing_fields'] and line['attributes'].get(k)!='YES'
    # User explicitly confirms actual values before submit. Parser never writes DB.
    assert count('SELECT count(*) FROM donation_forms')==0
    if not line['subtype']: line['subtype']=BY_ID[item]['subtypes'][0]
    line['attributes'].update({k:'YES' for k in keys})
    f=create(c,d,[line]); lid=f['lines'][0]['id']; assert upload(c,d,f['id'],lid,png()).status_code==201
    x=submit(c,d,f); assert x.status_code==200,x.text
    assert x.json()['status']=='PENDING_REVIEW'; assert count('SELECT count(*) FROM inventory_lots')==0
    assert review(c,a,f,[lot_dict(lid,line,line['quantity'])]).status_code==200
    assert count('SELECT count(*) FROM inventory_lots')==1


def test_provider_must_not_invent_donation_safety(e,monkeypatch):
    c,a,d,r=e
    line={'item_type_id':'BACKPACK','subtype':'LAPTOP','quantity':3,'condition':'USABLE','expiry_date':None,'attributes':{'water_resistance':'WATERPROOF','straps_intact':'YES','zipper_works':'YES'}}
    fake_groq(monkeypatch,{'status':'READY','draft':{'lines':[line]},'missing_fields':[],'message':'synthetic'})
    x=c.post('/api/v3/ai/parse',headers=d,json={'mode':'donation','text':'tặng 3 balo laptop chống nước cũ'})
    assert x.status_code==200,x.text
    out=x.json(); assert out['status']=='NEEDS_CLARIFICATION',out
    for k in ('straps_intact','zipper_works'):
        assert out['draft']['lines'][0]['attributes'].get(k)!='YES' and f'lines.0.attributes.{k}' in out['missing_fields']
    assert count('SELECT count(*) FROM donation_forms')==0


def test_explicit_functional_confirmations_not_inferred():
    good=parse_draft(AIDraftIn(mode='donation',text='tặng 3 balo laptop cũ, quai còn nguyên và khóa kéo hoạt động'),force_offline=True)
    assert good.status=='READY',good
    assert good.draft['lines'][0]['attributes']['straps_intact']=='YES'
    assert good.draft['lines'][0]['attributes']['zipper_works']=='YES'
    bad=parse_draft(AIDraftIn(mode='donation',text='tặng 3 balo laptop cũ, quai còn nguyên và khóa kéo không hoạt động'),force_offline=True)
    assert bad.status!='READY',bad


def food_line(days):
    item=BY_ID['INSTANT_NOODLES']
    today=datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).date()
    return {'item_type_id':item['id'],'subtype':item['subtypes'][0],'attributes':{'sealed':'YES','net_g':'75'},'quantity':1,'condition':'GOOD','expiry_date':(today+timedelta(days=days)).isoformat()}

@pytest.mark.parametrize('stage',['submit','approval','ready','receive'])
def test_current_expiry_buffer_rechecked(e,stage):
    c,a,d,r=e
    line=food_line(3)
    f=create(c,d,[line]); lid=f['lines'][0]['id']; assert upload(c,d,f['id'],lid,png()).status_code==201
    def buffer(n):
        with db.get_db(write=True) as conn: alloc.put_setting(conn,'min_expiry_days',n)
    if stage=='submit':
        buffer(7); res=submit(c,d,f); assert res.status_code==422,res.text
        assert count('SELECT count(*) FROM inventory_lots')==0; return
    assert submit(c,d,f).status_code==200
    if stage=='approval': buffer(7)
    res=review(c,a,f,[lot_dict(lid,line,1)])
    if stage=='approval':
        assert res.status_code==422,res.text; assert count('SELECT count(*) FROM inventory_lots')==0;return
    assert res.status_code==200,res.text
    approved_demand(c,a,r,{'purpose':'synthetic','lines':[{'item_type_id':'INSTANT_NOODLES','subtype':None,'requirements':{},'quantity':1,'min_condition':'GOOD'}]})
    proposal=run(c,a); assert proposal.status_code==201,proposal.text
    assert decide(c,a,proposal.json()['id']).status_code==200
    with db.get_db() as conn: cid=conn.execute('SELECT id FROM commitments').fetchone()[0]
    def hand(action,h,key): return c.post(f'/api/v3/commitments/{cid}/{action}',headers=h,json={'event_key':key,'quantity':1})
    if stage=='receive': assert hand('ready',d,'ready').status_code==200
    buffer(7); res=hand(stage,d if stage=='ready' else r,'blocked'); assert res.status_code==409,res.text
    assert token(c,r)['used']==0
    buffer(0)
    if stage=='ready': assert hand('ready',d,'ready').status_code==200
    assert hand('receive',r,'receive').status_code==200
    assert_clean_balances()

@pytest.mark.parametrize('field,value',[('condition','USABLE'),('attributes',{'paper_size':'A5','pages':100,'blank_pages':0})])
def test_g6_source_guard_before_inventory_port(e,field,value):
    c,a,d,r=e
    line=notebook(3); f=create(c,d,[line]); lid=f['lines'][0]['id']; assert upload(c,d,f['id'],lid,png()).status_code==201
    assert submit(c,d,f).status_code==200
    lot=lot_dict(lid,line,2); lot[field]=value
    res=review(c,a,f,[lot]); assert res.status_code==422,res.text
    assert 'LOT_CONDITION_MISMATCH' in res.text if field=='condition' else 'LOT_SOURCE_MISMATCH' in res.text
    assert count('SELECT count(*) FROM inventory_lots')==0
    assert review(c,a,f,[lot_dict(lid,line,2)]).status_code==200

@pytest.mark.parametrize('stage',['ready','receive'])
def test_handover_unrelated_structural_drift(e,stage):
    c,a,d,r=e
    approved_stock(c,a,d); approved_demand(c,a,r,{"purpose":"synthetic","lines":[{"item_type_id":"NOTEBOOK","subtype":"GRID","quantity":1,"requirements":{},"min_condition":"USABLE"}]})
    rid=run(c,a).json()['id']; assert decide(c,a,rid).status_code==200
    with db.get_db() as conn: cid=conn.execute('SELECT id FROM commitments').fetchone()[0]
    def hand(action,h,key):return c.post(f'/api/v3/commitments/{cid}/{action}',headers=h,json={'event_key':key,'quantity':1})
    if stage=='receive': assert hand('ready',d,'ready').status_code==200
    mutate_catalog('unit','BOOK','ERASER')
    res=hand(stage,d if stage=='ready' else r,'blocked'); assert res.status_code==409 and 'CATALOG_DRIFT' in res.text,res.text
    assert token(c,r)['used']==0
    mutate_catalog('unit',BY_ID['ERASER']['unit'],'ERASER')
    if stage=='ready': assert hand('ready',d,'ready').status_code==200
    assert hand('receive',r,'receive').status_code==200
    assert_clean_balances()

@pytest.mark.parametrize('stamp',['2000-01-01T00:00:00Z','2000-01-01T00:00:00.123456Z','2000-01-01T07:00:00+07:00'])
def test_stale_timestamp_accepts_valid_iso_variants(stamp): assert _is_stale(stamp)

def test_proposed_profile_isolated_opt_in(tmp_path,monkeypatch):
    original=tmp_path/'original.db'; monkeypatch.setattr(db,'DB_PATH',original); db.initialize()
    with db.get_db() as conn: assert alloc.setting(conn,'policy_status')=='DRAFT'
    new=create_isolated_db(tmp_path/'demo.db')
    assert db.DB_PATH==original
    with pytest.raises(ValueError): create_isolated_db(new)
    with db.get_db() as conn: assert alloc.setting(conn,'policy_status')=='DRAFT'
    monkeypatch.setattr(db,'DB_PATH',new)
    with db.get_db() as conn:
        for k,v in proposed_settings().items(): assert alloc.setting(conn,k)==v
        assert conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    # Actual scheduler with injected VN clock, repeat + next day; no commitments.
    local=datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).replace(hour=18,minute=0,second=0,microsecond=0)
    assert tick(local-timedelta(minutes=1)) is None
    first=tick(local); assert first.algorithm=='B' and first.status=='PROPOSED'
    assert tick(local).id==first.id
    assert count('SELECT count(*) FROM commitments')==0
    # tick(now) injects the scheduling clock only. Simulate the snapshot clock
    # crossing the VN date boundary separately, as it does in a real worker.
    from app.v3 import snapshot
    class Tomorrow(datetime):
        @classmethod
        def now(cls,tz=None): return datetime.now(tz)+timedelta(days=1)
    monkeypatch.setattr(snapshot,"datetime",Tomorrow)
    assert tick(local+timedelta(days=1)).id!=first.id

@pytest.mark.parametrize('text,key', [
 ('tặng 2 gói mì 75g mới, chưa rõ niêm phong, hạn dùng 2030-01-01','sealed'),
 ('tặng 1 đôi giày thể thao size 30 mới chưa rõ đủ đôi','complete_pair'),
 ('tặng 3 balo laptop cũ, quai còn nguyên và khóa kéo không hoạt động','zipper_works'),
])
def test_uncertain_or_negative_safety_never_ready(text,key):
    out=parse_draft(AIDraftIn(mode='donation',text=text),force_offline=True)
    assert out.status=='NEEDS_CLARIFICATION',out
    assert out.draft['lines'][0]['attributes'].get(key)!='YES'


def test_food_ai_parse_uses_live_expiry_policy(e):
    c,a,d,r=e
    expiry=food_line(3)['expiry_date']
    text=f'tặng 2 gói mì 75g mới, niêm phong, hạn dùng {expiry}'
    payload={'mode':'donation','text':text}
    assert c.post('/api/v3/ai/parse',headers=d,json=payload).json()['status']=='READY'
    with db.get_db(write=True) as conn: alloc.put_setting(conn,'min_expiry_days',7)
    out=c.post('/api/v3/ai/parse',headers=d,json=payload)
    assert out.status_code==200,out.text
    assert out.json()['status']=='NEEDS_CLARIFICATION' and 'lines.0.expiry_date' in out.json()['missing_fields']


def test_live_price_matches_new_hold_and_existing_price_is_locked(e):
    c,a,d,r=e
    old=approved_demand(c,a,r,{'purpose':'synthetic','lines':[{'item_type_id':'NOTEBOOK','subtype':None,'requirements':{},'quantity':2,'min_condition':'USABLE'}]})
    mutate_catalog('token_cost',2)
    new=approved_demand(c,a,r,{'purpose':'synthetic','lines':[{'item_type_id':'NOTEBOOK','subtype':None,'requirements':{},'quantity':3,'min_condition':'USABLE'}]})
    for f,cost in ((old,1),(new,2)):
        x=c.get(f'/api/v3/requests/{f["id"]}',headers=r).json();assert x['lines'][0]['token_cost']==cost
    assert token(c,r)['held']==8
    assert next(x for x in c.get('/api/v3/catalog').json()['items'] if x['id']=='NOTEBOOK')['token_cost']==2
    assert c.post(f'/api/v3/requests/{old["id"]}/cancel',headers=r).status_code==200
    assert token(c,r)['held']==6
    assert c.post(f'/api/v3/requests/{new["id"]}/cancel',headers=r).status_code==200
    assert token(c,r)['held']==0
    assert_clean_balances()
