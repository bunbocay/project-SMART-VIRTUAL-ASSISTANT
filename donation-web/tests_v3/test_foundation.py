import sqlite3,json
from datetime import datetime,timezone
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from app.v3 import database as db
from app.v3.auth import create_admin
from app.v3.catalog import CATALOG, lookup
from app.v3.contracts import DonationLineIn,RequestLineIn,Assessment,Snapshot
from app.v3.snapshot import read_snapshot
from main import app

@pytest.fixture(autouse=True)
def local(tmp_path,monkeypatch):
    monkeypatch.setattr(db,'DB_PATH',tmp_path/'v3.db')

@pytest.fixture
def client():
    with TestClient(app) as c: yield c

def test_schema_idempotent():
    db.initialize(); db.initialize()
    with db.get_db() as c:
        assert c.execute('pragma user_version').fetchone()[0]==3
        assert c.execute('pragma foreign_keys').fetchone()[0]==1
        assert c.execute('pragma integrity_check').fetchone()[0]=='ok'
        assert not c.execute('pragma foreign_key_check').fetchall()
        assert c.execute('select count(*) from item_types').fetchone()[0]==len(CATALOG)

def test_existing_legacy_db_untouched():
    with sqlite3.connect(db.DB_PATH) as c: c.execute('create table items(id integer)'); c.execute('insert into items values(7)'); c.execute('pragma user_version=2')
    before=db.DB_PATH.read_bytes()
    with pytest.raises(RuntimeError): db.initialize()
    assert db.DB_PATH.read_bytes()==before

def test_rollback():
    with pytest.raises(RuntimeError):
        with db.get_db(write=True) as c:
            c.execute("INSERT INTO users(username,display_name,password_hash,role) VALUES('x','x','x','DONOR')")
            raise RuntimeError('abort')
    with db.get_db() as c: assert c.execute('select count(*) from users').fetchone()[0]==0

def test_catalog_alias_and_scope(client):
    assert lookup('tập vở')[0]['id']=='NOTEBOOK'
    assert lookup('balo quân đội')==[]
    assert client.get('/api/v3/catalog?q=vở').json()['items'][0]['category']=='SCHOOL_SUPPLIES'
    assert client.get('/').status_code==200
    health = client.get('/api/v3/health').json()
    assert health['stage']=='integration' and health['business_modules']=='G2-G6' and health['acceptance']=='pending'
    assert client.get('/api/items/').status_code==404
    assert client.get('/openapi.json').status_code==200

def test_strict_contract():
    data=dict(item_type_id='NOTEBOOK',subtype='GRID',quantity=2,condition='GOOD',attributes={'pages':100,'blank_pages':90})
    assert DonationLineIn(**data).quantity==2
    for changes in [{'condition':'NEEDS_REVIEW'},{'quantity':True},{'item_type_id':'MILITARY_BAG'},{'attributes':{'pages':10,'blank_pages':20}},{'attributes':{'waterproof':'YES'}},{'expiry_date':'20261125'}]:
        with pytest.raises(ValidationError): DonationLineIn(**(data|changes))
    with pytest.raises(ValidationError): RequestLineIn(item_type_id='BACKPACK',quantity=1,min_condition='USABLE',requirements={'size':None})
    with pytest.raises(ValidationError): Assessment(status='PASS',summary='x',flags=['warning'])

def user(client,username,role):
    p=dict(username=username,display_name=username,password='local-test-pass-123',role=role)
    assert client.post('/api/v3/auth/register',json=p).status_code==201
    r=client.post('/api/v3/auth/login',json={'username':username,'password':p['password']})
    assert r.status_code==200
    return {'Authorization':'Bearer '+r.json()['access_token']}

def test_auth_and_fail_closed(client):
    assert client.post('/api/v3/auth/register',json=dict(username='fakeadmin',display_name='x',password='local-test-pass-123',role='ADMIN')).status_code==422
    d=user(client,'donor','DONOR'); r=user(client,'recipient','RECIPIENT')
    assert client.get('/api/v3/auth/me',headers=d).json()['role']=='DONOR'
    assert client.get('/api/v3/allocation/snapshot').status_code==401
    assert client.get('/api/v3/allocation/snapshot',headers=d).status_code==403
    assert client.get('/api/v3/donations',headers=r).status_code==403
    assert client.get('/api/v3/donations',headers=d).status_code==200  # G3-01 implemented: list of own drafts
    assert client.get('/api/v3/requests',headers=r).status_code==200
    assert client.get('/api/v3/tokens',headers=r).status_code==409
    assert client.post('/api/v3/auth/logout',headers=d).status_code==204
    assert client.get('/api/v3/auth/me',headers=d).status_code==401
    with db.get_db() as c: assert 'local-test-pass' not in c.execute('select password_hash from users limit 1').fetchone()[0]

def test_admin_snapshot(client):
    create_admin('localadmin','Admin','local-test-pass-123')
    token=client.post('/api/v3/auth/login',json={'username':'localadmin','password':'local-test-pass-123'}).json()['access_token']
    h={'Authorization':'Bearer '+token}
    assert client.get('/api/v3/allocation/snapshot',headers=h).json()['items']==[]
    assert client.post('/api/v3/allocation/runs',headers=h,json={'algorithm':'B'}).status_code==409

NOW='2026-11-25T00:00:00.000Z'
def seed(c):
    for id,role in [(1,'DONOR'),(2,'RECIPIENT'),(3,'ADMIN')]: c.execute('INSERT INTO users(id,username,display_name,password_hash,role) VALUES(?,?,?,?,?)',(id,role,role,'test-only',role))
    c.execute("INSERT INTO donation_forms(id,donor_id) VALUES(1,1)")
    c.execute("INSERT INTO donation_lines(id,donation_id,line_order,item_type_id,subtype,attributes_json,condition,quantity,approved_quantity) VALUES(1,1,1,'NOTEBOOK','GRID','{}','GOOD',5,5)")
    c.execute("INSERT INTO request_forms(id,recipient_id,purpose) VALUES(1,2,'study')")
    c.execute("INSERT INTO request_lines(id,request_id,line_order,item_type_id,requirements_json,min_condition,quantity,approved_quantity,token_cost) VALUES(1,1,1,'NOTEBOOK','{}','USABLE',5,5,1)")

def donor_approve(c):
    c.execute("INSERT INTO review_records(donation_id,revision,admin_id,source,decision) VALUES(1,1,3,'ADMIN','APPROVED')")
    c.execute("UPDATE donation_forms SET status='APPROVED',approved_at=? WHERE id=1",(NOW,))

def request_approve(c):
    c.execute("INSERT INTO ai_assessments(request_id,revision,status,provider,model,result_json) VALUES(1,1,'PASS','test','test','{}')")
    c.execute("INSERT INTO review_records(request_id,revision,source,decision) VALUES(1,1,'AUTO','APPROVED')")
    c.execute("UPDATE request_forms SET status='APPROVED',approved_at=? WHERE id=1",(NOW,))

def lot(c,id,qty):
    c.execute("INSERT INTO inventory_lots(id,donation_line_id,item_type_id,subtype,attributes_json,condition,approved_quantity) VALUES(?,1,'NOTEBOOK','GRID','{}','GOOD',?)",(id,qty))

def run(c,id,qty):
    c.execute("INSERT INTO allocation_runs(id,algorithm,snapshot_json,triggered_by) VALUES(?,'A','{}','MANUAL')",(id,))
    c.execute('INSERT INTO allocation_lines(id,run_id,lot_id,request_line_id,quantity) VALUES(?,?,1,1,?)',(id,id,qty))

def approve_run(c,id,qty):
    c.execute("UPDATE allocation_runs SET status='APPROVED',approved_by=3,approved_at=? WHERE id=?",(NOW,id))
    c.execute('INSERT INTO commitments(allocation_line_id,quantity) VALUES(?,?)',(id,qty))

def test_unapproved_supply_never_enters_snapshot():
    with db.get_db(write=True) as c:
        seed(c)
        with pytest.raises(sqlite3.IntegrityError,match='SOURCE_NOT_APPROVED'): lot(c,1,5)
        with pytest.raises(sqlite3.IntegrityError,match='REVIEW_REQUIRED'): c.execute("UPDATE donation_forms SET status='APPROVED',approved_at=? WHERE id=1",(NOW,))
    assert read_snapshot().items==[] and read_snapshot().requests==[]

def test_donor_multi_lot_and_source_bound():
    with db.get_db(write=True) as c:
        seed(c); donor_approve(c); lot(c,1,2); lot(c,2,3)
        with pytest.raises(sqlite3.IntegrityError,match='LOT_EXCEEDS_APPROVED'): lot(c,3,1)
    assert [x.quantity for x in read_snapshot().items]==[2,3]

def test_recipient_auto_review_requires_current_pass():
    with db.get_db(write=True) as c:
        seed(c)
        with pytest.raises(sqlite3.IntegrityError,match='AUTO_REVIEW_REQUIRES_AI_PASS'): c.execute("INSERT INTO review_records(request_id,revision,source,decision) VALUES(1,1,'AUTO','APPROVED')")
        request_approve(c)
    assert read_snapshot().requests[0].quantity==5

def test_proposal_no_reservation_and_multi_run():
    with db.get_db(write=True) as c: seed(c); donor_approve(c); request_approve(c); lot(c,1,5); run(c,1,3)
    assert read_snapshot().items[0].quantity==5
    with db.get_db(write=True) as c: approve_run(c,1,3); run(c,2,2)
    assert read_snapshot().items[0].quantity==2 and read_snapshot().requests[0].quantity==2
    with db.get_db(write=True) as c: approve_run(c,2,2); c.execute('UPDATE commitments SET received_quantity=1 WHERE allocation_line_id=1')
    assert read_snapshot().items==[] and read_snapshot().requests==[]
    with db.get_db() as c:
        assert tuple(c.execute('SELECT reserved_quantity,delivered_quantity,available_quantity FROM v_inventory_quantities').fetchone())==(4,1,0)

def test_oversubscription_rolls_back_run_approval():
    with db.get_db(write=True) as c: seed(c); donor_approve(c); request_approve(c); lot(c,1,5); run(c,1,4); approve_run(c,1,4); run(c,2,2)
    with pytest.raises(sqlite3.IntegrityError,match='SUPPLY_EXCEEDED'):
        with db.get_db(write=True) as c: approve_run(c,2,2)
    with db.get_db() as c: assert c.execute('SELECT status FROM allocation_runs WHERE id=2').fetchone()[0]=='PROPOSED'
    assert read_snapshot().items[0].quantity==1

def test_tokens_no_negative_or_duplicate_events():
    with db.get_db(write=True) as c:
        seed(c)
        c.execute("INSERT INTO token_events(request_line_id,kind,amount,event_key,period) VALUES(1,'HOLD',5,'hold-1','2026-11')")
        c.execute("INSERT INTO token_events(request_line_id,kind,amount,event_key,period) VALUES(1,'CONSUME',3,'receipt-1','2026-12')")
        assert c.execute('SELECT held FROM v_token_held').fetchone()[0]==2
        with pytest.raises(sqlite3.IntegrityError): c.execute("INSERT INTO token_events(request_line_id,kind,amount,event_key,period) VALUES(1,'RELEASE',3,'release-1','2026-12')")
        with pytest.raises(sqlite3.IntegrityError): c.execute("INSERT INTO token_events(request_line_id,kind,amount,event_key,period) VALUES(1,'HOLD',1,'hold-1','2026-11')")
