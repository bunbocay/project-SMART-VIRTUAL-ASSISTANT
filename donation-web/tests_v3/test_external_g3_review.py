import json
from io import BytesIO
import pytest
from PIL import Image
from app.v3 import database as db, donation_media as media, allocation_service as allocation
from app.v3.compatibility import POLICY_VERSION
from app.v3.result_service import reconcile_database
from app.v3.routers.admin import get_review_service
from app.v3 import inventory_service
from main import app
from fastapi.testclient import TestClient
from tests_v3.g3_helpers import notebook,login_as,count
from tests_v3.test_g3_media_submit import png,upload
from tests_v3.test_g3_inventory import lot_dict
from tests_v3.test_g4_token_submit import activate_test_policy,admin_headers,notebook_payload
from tests_v3.test_v3_four_group_integration import fake_groq

@pytest.fixture
def e(tmp_path,monkeypatch):
    monkeypatch.setattr(db,'DB_PATH',tmp_path/'test.db')
    monkeypatch.setattr(media,'UPLOAD_DIR',tmp_path/'uploads')
    monkeypatch.delenv('GROQ_API_KEY',raising=False); monkeypatch.delenv('AI_VISION_MODEL',raising=False)
    db.initialize(); activate_test_policy(100,{})
    with db.get_db(write=True) as c:
        allocation.put_setting(c,'g5_policy_version',POLICY_VERSION)
        allocation.put_setting(c,'min_expiry_days',0)
    with TestClient(app,raise_server_exceptions=False) as c:
        a=admin_headers(c); d=login_as(c,'donorx','DONOR'); r=login_as(c,'recx','RECIPIENT')
        yield c,a,d,r

def create(c,d,lines):
    res=c.post('/api/v3/donations',headers=d,json={'lines':lines}); assert res.status_code==201,res.text
    return res.json()
def review(c,a,form,lots):
    return c.post(f'/api/v3/admin/reviews/donations/{form["id"]}',headers=a,json={'decision':'APPROVED','revision':form['revision'],'reason':'synthetic review','lots':lots})
def submit(c,d,f): return c.post(f'/api/v3/donations/{f["id"]}/submit',headers=d)

def test_non_hygiene_other(e):
    c,a,d,r=e
    line={'item_type_id':'BLANKET','subtype':'WARM','attributes':{'size':'SINGLE'},'condition':'GOOD','quantity':1}
    f=create(c,d,[line]); assert upload(c,d,f['id'],f['lines'][0]['id'],png()).status_code==201
    res=submit(c,d,f); print('blanket',res.status_code,res.text)
    assert res.status_code==200

def test_photo_revision_race(e,monkeypatch):
    c,a,d,r=e; f=create(c,d,[notebook(2)]); lid=f['lines'][0]['id']; orig=media.store
    def store_and_edit(*args):
        result=orig(*args)
        edited=c.patch(f'/api/v3/donations/{f["id"]}',headers=d,json={'lines':[notebook(5)]}); assert edited.status_code==200,edited.text
        return result
    monkeypatch.setattr(media,'store',store_and_edit)
    res=upload(c,d,f['id'],lid,png()); print('race',res.status_code,res.text)
    assert res.status_code==409

def test_dimension_consistency(e):
    c,a,d,r=e; f=create(c,d,[notebook(2)]); lid=f['lines'][0]['id']; b=BytesIO(); Image.new('RGB',(10001,1)).save(b,'PNG')
    res=upload(c,d,f['id'],lid,b.getvalue()); print('dimension upload',res.status_code,res.text)
    if res.status_code==201:
        sub=submit(c,d,f); rev=review(c,a,f,[lot_dict(lid,notebook(2),2)]); print('dimension submit/review',sub.status_code,rev.status_code,rev.text)
    assert res.status_code==422

def test_schoolbag_unsafe_before_ai(e):
    c,a,d,r=e; line={'item_type_id':'SCHOOL_BAG','subtype':'SHOULDER','attributes':{'strap_intact':'NO','closure_works':'YES'},'quantity':1,'condition':'GOOD'}
    f=create(c,d,[line]); lid=f['lines'][0]['id']; assert upload(c,d,f['id'],lid,png()).status_code==201
    res=submit(c,d,f); print('unsafe bag submit',res.status_code,res.text)
    if res.status_code==200:
        rev=review(c,a,f,[lot_dict(lid,line,1)]); print('unsafe bag review',rev.status_code,rev.text)
    assert res.status_code==422

def test_blank_reason(e):
    c,a,d,r=e; f=create(c,d,[notebook(5)]); lid=f['lines'][0]['id']; assert upload(c,d,f['id'],lid,png()).status_code==201; assert submit(c,d,f).status_code==200
    resp=review(c,a,f,[lot_dict(lid,notebook(5),5)]); assert resp.status_code==200,resp.text
    lot=c.get('/api/v3/inventory',headers=a).json()[0]['id']; res=c.post(f'/api/v3/inventory/{lot}/withdraw',headers=a,json={'quantity':1,'reason':'   '}); print('blank reason',res.status_code,res.text); assert res.status_code==422

@pytest.mark.parametrize('algorithm,alpha',[('A',None),('B',None),('C',0),('C',.2),('C',.5),('C',1)])
def test_actual_g3_to_g6(e,monkeypatch,algorithm,alpha):
    c,a,d,r=e; calls=fake_groq(monkeypatch,{'status':'PASS','summary':'synthetic test','flags':[]}); monkeypatch.setenv('AI_VISION_MODEL','synthetic-vision')
    assert get_review_service().inventory_service is inventory_service
    f=create(c,d,[notebook(5),notebook(3)]); lids=[x['id'] for x in f['lines']]
    for lid in lids: assert upload(c,d,f['id'],lid,png()).status_code==201
    sub=submit(c,d,f); assert sub.status_code==200,sub.text; assert sub.json()['status']=='PENDING_REVIEW'; assert count('SELECT count(*) FROM inventory_lots')==0
    assert count("SELECT count(*) FROM ai_assessments WHERE status='PASS'")==1
    bad=review(c,a,f,[lot_dict(lids[0],notebook(5),2),lot_dict(lids[1],notebook(3),2,attributes={'paper_size':'A5','pages':100,'blank_pages':0})]); assert bad.status_code==422,bad.text; assert count('SELECT count(*) FROM inventory_lots')==0
    rv=review(c,a,f,[lot_dict(lids[0],notebook(5),2),lot_dict(lids[0],notebook(5),2),lot_dict(lids[1],notebook(3),2)]); assert rv.status_code==200,rv.text
    assert count('SELECT sum(approved_quantity) FROM inventory_lots')==6
    assert review(c,a,f,[lot_dict(lids[0],notebook(5),2)]).status_code==409
    req=c.post('/api/v3/requests',headers=r,json=notebook_payload(2)); assert req.status_code==201,req.text
    reqid=req.json()['id']; rr=c.post(f'/api/v3/requests/{reqid}/submit',headers=r); assert rr.status_code==200 and rr.json()['status']=='APPROVED',rr.text
    proposal=c.post('/api/v3/allocation/runs',headers=a,json={'algorithm':algorithm,'alpha':alpha}); assert proposal.status_code==201,proposal.text
    assert count('SELECT count(*) FROM commitments')==0
    rv=c.post(f'/api/v3/admin/allocation/runs/{proposal.json()["id"]}/decision',headers=a,json={'decision':'APPROVED'}); assert rv.status_code==200,rv.text
    with db.get_db() as con: commitments=con.execute('SELECT id,quantity FROM commitments').fetchall()
    for cm in commitments:
        cid,q=cm['id'],cm['quantity']; ready=c.post(f'/api/v3/commitments/{cid}/ready',headers=d,json={'quantity':q,'event_key':f'ready-{cid}'}); assert ready.status_code==200,ready.text
        received=c.post(f'/api/v3/commitments/{cid}/receive',headers=r,json={'quantity':q,'event_key':f'recv-{cid}'}); assert received.status_code==200,received.text
    assert c.get('/api/v3/tokens',headers=r).json()['used']==2
    assert reconcile_database().ok
    with db.get_db() as con: assert con.execute('PRAGMA foreign_key_check').fetchall()==[]

def test_catalog_drift_between_submit_and_approval(e):
    c,a,d,r=e; f=create(c,d,[notebook(5)]); lid=f['lines'][0]['id']; assert upload(c,d,f['id'],lid,png()).status_code==201; assert submit(c,d,f).status_code==200
    with db.get_db(write=True) as conn: conn.execute("UPDATE item_types SET unit='PIECE' WHERE id='NOTEBOOK'")
    res=review(c,a,f,[lot_dict(lid,notebook(5),5)]); snap=c.get('/api/v3/allocation/snapshot',headers=a); print('catalog drift approval/snapshot',res.status_code,snap.status_code,'lots',count('SELECT count(*) FROM inventory_lots'))
    assert res.status_code in (409,422,503) and count('SELECT count(*) FROM inventory_lots')==0

def test_block_blank_reason(e):
    c,a,d,r=e; f=create(c,d,[notebook(5)]); lid=f['lines'][0]['id']; assert upload(c,d,f['id'],lid,png()).status_code==201; assert submit(c,d,f).status_code==200; assert review(c,a,f,[lot_dict(lid,notebook(5),5)]).status_code==200
    lot=c.get('/api/v3/inventory',headers=a).json()[0]['id']; res=c.post(f'/api/v3/inventory/{lot}/block',headers=a,json={'reason':'   '}); print('block blank',res.status_code,res.text); assert res.status_code==422
