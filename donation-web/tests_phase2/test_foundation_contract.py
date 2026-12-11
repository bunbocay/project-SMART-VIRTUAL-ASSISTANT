"""New definition/migration tests only; not Phase 2 website acceptance."""
import json, sqlite3
from pathlib import Path
import pytest
from pydantic import ValidationError
from app.v3.phase2 import contracts as c
from app.v3.phase2.api_contract import generate, ROUTES
from app.v3.phase2.presentation import validate_overlay
from app.v3.catalog import CATALOG, BY_ID, get_catalog_fingerprint
from scripts.phase2_prepare_db import prepare, schema_signature

ROOT=Path(__file__).resolve().parents[1]
P=ROOT/'app/v3/phase2'
T='2026-12-02T05:00:00Z'

def seed(path):
    with sqlite3.connect(path) as db:
        db.executescript((ROOT/'app/v3/schema.sql').read_text())
        db.execute('PRAGMA foreign_keys=ON'); db.execute('PRAGMA user_version=3')
        for uid,role in [(1,'DONOR'),(2,'ADMIN'),(3,'RECIPIENT'),(4,'DONOR')]:
            db.execute('INSERT INTO users(id,username,display_name,password_hash,role) VALUES(?,?,?,?,?)',(uid,f'u{uid}',f'u{uid}','synthetic-not-login',role))
        for item in CATALOG:
            db.execute('INSERT INTO item_types(id,name,category,unit,token_cost,definition_json) VALUES(?,?,?,?,?,?)',(item['id'],item['name'],item['category'],item['unit'],item['token_cost'],json.dumps(item,ensure_ascii=False)))
        # One pending form and one historical approved lot, to prove nonempty migration.
        for fid in (10,20):
            db.execute("INSERT INTO donation_forms(id,donor_id,status) VALUES(?,1,'PENDING_REVIEW')",(fid,))
            db.execute("INSERT INTO donation_lines(id,donation_id,line_order,item_type_id,subtype,attributes_json,condition,quantity) VALUES(?,?,1,'NOTEBOOK','GRID','{}','GOOD',10)",(fid,fid))
        db.execute("INSERT INTO review_records(donation_id,revision,admin_id,source,decision) VALUES(20,1,2,'ADMIN','APPROVED')")
        db.execute('UPDATE donation_lines SET approved_quantity=5 WHERE id=20')
        db.execute("UPDATE donation_forms SET status='APPROVED',approved_at=? WHERE id=20",(T,))
        db.execute("INSERT INTO inventory_lots(id,donation_line_id,item_type_id,subtype,attributes_json,condition,approved_quantity) VALUES(20,20,'NOTEBOOK','GRID','{}','GOOD',5)")

@pytest.fixture
def staged(tmp_path):
    old=tmp_path/'old.db'; new=tmp_path/'new.db'; seed(old)
    result=prepare(old,new)
    assert result['legacy_lots']==1
    with sqlite3.connect(new) as conn:
        conn.execute('PRAGMA foreign_keys=ON'); yield old,new,conn

def count(conn, *, qty=8, actor=2, rev=1, received=T, key='count1', line=10, form=10):
    return conn.execute('INSERT INTO p2_intake_counts(donation_id,donation_line_id,item_type_id,subtype,line_snapshot_json,revision,declared_quantity,counted_quantity,checked_by,received_at,recorded_at,event_key) VALUES(?,?,\'NOTEBOOK\',\'GRID\',\'{}\',?,10,?,?,?,?,?)',(form,line,rev,qty,actor,received,T,key)).lastrowid

def approval(conn,qty):
    conn.execute("INSERT INTO review_records(donation_id,revision,admin_id,source,decision) VALUES(10,1,2,'ADMIN','APPROVED')")
    conn.execute('UPDATE donation_lines SET approved_quantity=? WHERE id=10',(qty,))
    conn.execute("UPDATE donation_forms SET status='APPROVED',approved_at=? WHERE id=10",(T,))
    conn.execute("INSERT INTO inventory_lots(donation_line_id,item_type_id,subtype,attributes_json,condition,approved_quantity) VALUES(10,'NOTEBOOK','GRID','{}','GOOD',?)",(qty,))

def test_baseline_catalog_and_labels():
    assert len(CATALOG)==34 and json.loads((P/'baseline_catalog.json').read_text())==CATALOG
    overlay=validate_overlay(); labels=json.loads((P/'labels_vi.json').read_text())
    assert all(c.ConditionalRule.model_validate(x) for x in json.loads((P/'attribute_rules.json').read_text()))
    assert 'bì' in overlay['clarify'] and 'tập thể dục' in overlay['negative_context_examples']
    for i in CATALOG:
        assert i['id'] in labels['item'] and i['category'] in labels['category'] and i['unit'] in labels['unit']
        assert set(i['subtypes'])<=labels['subtype'].keys()
        assert set(i['attributes'])<=labels['attribute'].keys()
        for a in i['attributes'].values(): assert set(a.get('values',[]))<=labels['enum'].keys()

def test_api_definition_exact_and_distinct():
    doc=generate(); assert doc==json.loads((ROOT/'docs/phase2/OPENAPI_PHASE2.json').read_text())
    base=json.loads((ROOT/'docs/phase2/OPENAPI_PHASE1_BASELINE.json').read_text())
    assert not set(base['paths'])&set(doc['paths'])
    assert len(doc['paths'])==len(ROUTES)==14
    def walk(x):
        if isinstance(x,dict):
            if '$ref' in x: assert x['$ref'].split('/')[-1] in doc['components']['schemas']
            for v in x.values(): walk(v)
        if isinstance(x,list):
            for v in x: walk(v)
    walk(doc)

def test_migration_source_and_existing_rows_unchanged(staged):
    old,new,conn=staged
    with sqlite3.connect(old) as original:
        assert original.execute('PRAGMA user_version').fetchone()==(3,)
        assert conn.execute('PRAGMA user_version').fetchone()==(4,)
        for kind,name,*_ in schema_signature(original):
            if kind=='table': assert original.execute(f'SELECT * FROM "{name}" ORDER BY rowid').fetchall()==conn.execute(f'SELECT * FROM "{name}" ORDER BY rowid').fetchall()
    assert conn.execute('SELECT state,legacy_lot_policy FROM p2_meta').fetchone()==('PREPARED',None)
    assert conn.execute('SELECT lot_id FROM p2_legacy_lots').fetchall()==[(20,)]
    assert conn.execute('SELECT count(*) FROM p2_intake_counts').fetchone()==(0,)
    assert conn.execute('PRAGMA integrity_check').fetchone()==('ok',)
    assert conn.execute('PRAGMA foreign_key_check').fetchall()==[]

def test_migration_refuses_existing_and_wrong_schema(tmp_path):
    old=tmp_path/'old.db'; seed(old); target=tmp_path/'out.db'
    original=old.read_bytes(); prepare(old,target); assert old.read_bytes()==original
    with pytest.raises(ValueError): prepare(old,target)
    with pytest.raises(ValueError): prepare(old,old)
    with pytest.raises(RuntimeError): prepare(target,tmp_path/'again.db')
    assert not (tmp_path/'again.db').exists()
    with sqlite3.connect(old) as c2: c2.execute('CREATE TABLE unexpected(x)')
    with pytest.raises(RuntimeError): prepare(old,tmp_path/'drift.db')
    assert not (tmp_path/'drift.db').exists()

@pytest.mark.parametrize('kwargs',[{'qty':11},{'qty':-1},{'actor':1},{'rev':2},{'received':'2026-12-03T05:00:00Z'},{'line':20,'form':20}])
def test_count_negative(staged,kwargs):
    with pytest.raises(sqlite3.IntegrityError): count(staged[2],**kwargs)

def test_count_replay_and_history(staged):
    _,_,conn=staged; count(conn)
    with pytest.raises(sqlite3.IntegrityError): count(conn)
    with pytest.raises(sqlite3.IntegrityError): count(conn,key='different')
    with pytest.raises(sqlite3.IntegrityError): conn.execute('UPDATE p2_intake_counts SET counted_quantity=9')
    with pytest.raises(sqlite3.IntegrityError): conn.execute('DELETE FROM p2_intake_counts')
    # A revised draft may remove a line; count history is kept by donation/revision.
    conn.execute("UPDATE donation_forms SET status='NEEDS_REVIEW' WHERE id=10")
    conn.execute('DELETE FROM donation_lines WHERE id=10')
    assert conn.execute('SELECT donation_line_id,revision FROM p2_intake_counts').fetchone()==(10,1)

def test_no_approval_before_count(staged):
    _,_,conn=staged
    with pytest.raises(sqlite3.IntegrityError,match='P2_COUNT'): approval(conn,8)

def test_no_overapproval(staged):
    _,_,conn=staged;count(conn)
    with pytest.raises(sqlite3.IntegrityError,match='P2_COUNT'): approval(conn,9)

def test_count_approval_eight(staged):
    _,_,conn=staged;count(conn);approval(conn,8)
    assert conn.execute('SELECT sum(available_quantity) FROM v_inventory_quantities WHERE donation_line_id=10').fetchone()==(8,)

def test_notice_scope_and_dedup(staged):
    _,_,conn=staged; cid=count(conn)
    sql="INSERT INTO p2_notices(user_id,event_key,type,source_kind,source_id,message,created_at) VALUES(?,?,'INTAKE_COUNTED','INTAKE',?,'Đã kiểm đếm',?)"
    with pytest.raises(sqlite3.IntegrityError): conn.execute(sql,(4,f'INTAKE:{cid}',cid,T))
    with pytest.raises(sqlite3.IntegrityError): conn.execute(sql,(1,'bad-key',cid,T))
    conn.execute(sql,(1,f'INTAKE:{cid}',cid,T))
    with pytest.raises(sqlite3.IntegrityError): conn.execute(sql,(1,f'INTAKE:{cid}',cid,T))
    with pytest.raises(sqlite3.IntegrityError): conn.execute('UPDATE p2_notices SET user_id=4')
    conn.execute('UPDATE p2_notices SET read_at=?',(T,))
    assert conn.execute('SELECT read_at FROM p2_notices').fetchone()==(T,)

def test_ai_usage_is_not_business_token(staged):
    _,_,conn=staged
    conn.execute("INSERT INTO p2_ai_operations(user_id,operation_key,task,payload_hmac,period_local,status,draft_slot,created_at) VALUES(1,'x','DRAFT_DONATION',?,'2026-12-02','RESERVED',1,?)",('0'*64,T))
    with pytest.raises(sqlite3.IntegrityError): conn.execute("INSERT INTO p2_ai_operations(user_id,operation_key,task,payload_hmac,period_local,status,draft_slot,created_at) VALUES(1,'x','DRAFT_DONATION',?,'2026-12-02','RESERVED',1,?)",('0'*64,T))
    conn.execute("INSERT INTO p2_ai_attempts(operation_id,attempt_no,model,reserved_tokens,status,started_at) VALUES(1,1,'synthetic',1000,'RESERVED',?)",(T,))
    with pytest.raises(sqlite3.IntegrityError): conn.execute("UPDATE p2_ai_attempts SET prompt_tokens=-1,completion_tokens=5")
    assert conn.execute('SELECT count(*) FROM token_events').fetchone()==(0,)

@pytest.mark.parametrize('qty',[-1,100001,True,1.2,'8'])
def test_count_dto_strict(qty):
    with pytest.raises(ValidationError): c.IntakeCountIn(event_key='k1',revision=1,counted_quantity=qty,received_at=T)

def test_count_and_ratio_dto():
    assert c.IntakeCountIn(event_key='k1',revision=1,counted_quantity=0,received_at=T).counted_quantity==0
    with pytest.raises(ValidationError): c.IntakeCountIn(event_key='k1',revision=1,counted_quantity=1,received_at='2026-12-02T12:00:00')
    row=dict(item_type_id='NOTEBOOK',unit='BOOK',lot_count=1,approved=10,available=4,blocked_free=2,reserved=2,received=2,withdrawn=0,committed_net=4,received_over_approved=.2,received_over_committed=.5)
    assert c.CohortRow(**row).received==2
    with pytest.raises(ValidationError): c.CohortRow(**{**row,'received_over_committed':.2})
    with pytest.raises(ValidationError): c.CohortRow(**{**row,'available':5})
    assert c.AIAllowanceOut(period_local='2026-12-02',limit=5,used=2,reserved=1,remaining=2).remaining==2

def test_real_v3_initializer_migrate_and_fail_closed(tmp_path,monkeypatch):
    from app.v3 import database
    old=tmp_path/'original.db'; new=tmp_path/'prepared.db'
    monkeypatch.setattr(database,'DB_PATH',old); database.initialize()
    assert prepare(old,new)['state']=='PREPARED'
    monkeypatch.setattr(database,'DB_PATH',new)
    with pytest.raises(RuntimeError,match='Refusing'): database.initialize()
    with sqlite3.connect(new) as conn:
        assert conn.execute('SELECT count(*) FROM item_types').fetchone()==(34,)
        assert conn.execute('PRAGMA user_version').fetchone()==(4,)


def test_phase1_openapi_matches_actual_running_definition():
    from main import app
    baseline=json.loads((ROOT/'docs/phase2/OPENAPI_PHASE1_BASELINE.json').read_text())
    assert app.openapi()==baseline
    assert not any('/phase2/' in p for p in app.openapi()['paths'])
