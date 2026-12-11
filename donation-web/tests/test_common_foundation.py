import sqlite3
from datetime import date
from pathlib import Path
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
from app.db import database as db
from app.common.contracts import DonationIn, RequestIn, AllocationInput, normalize_name, derive_item_status
from legacy_main import app


@pytest.fixture
def local(tmp_path, monkeypatch):
    path = tmp_path/'isolated.db'
    monkeypatch.setattr(db, 'DB_PATH', path)
    return path


def test_fresh_and_idempotent(local):
    with db.get_db() as c:
        assert c.execute('PRAGMA user_version').fetchone()[0] == db.SCHEMA_VERSION
        assert c.execute('PRAGMA foreign_keys').fetchone()[0] == 1
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert tables == db.TABLES
        assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    db._init_database()


def test_migration_preserves_legacy_row(local):
    # Equivalent columns and constraints of the original inventory schema.
    with sqlite3.connect(local) as c:
        c.execute('''CREATE TABLE items(id INTEGER PRIMARY KEY,name TEXT NOT NULL,
          category TEXT NOT NULL,quantity INTEGER NOT NULL,condition TEXT NOT NULL,status TEXT NOT NULL,
          expiry_date TEXT,is_active INTEGER NOT NULL DEFAULT 1,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
        c.execute("INSERT INTO items(id,name,category,quantity,condition,status,is_active) VALUES(7,'Vở','SCHOOL_SUPPLIES',5,'GOOD','AVAILABLE',0)")
    with db.get_db() as c:
        r=c.execute('SELECT * FROM items WHERE id=7').fetchone()
        assert (r['quantity'], r['is_active'], r['donation_line_id']) == (5,0,None)
        assert c.execute('PRAGMA foreign_key_check').fetchall() == []
    db._init_database()


def test_unknown_schema_refused(local):
    with sqlite3.connect(local) as c:
        c.execute('CREATE TABLE unrelated(id INTEGER)')
    with pytest.raises(RuntimeError): db._init_database()
    with sqlite3.connect(local) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0] == 0


def seed(c):
    c.execute("INSERT INTO donation_forms(id,donor_name) VALUES(1,'Donor test')")
    c.execute("INSERT INTO donation_lines(id,donation_id,line_order,name,category,quantity,condition) VALUES(1,1,1,'Balo','SCHOOL_SUPPLIES',5,'GOOD')")
    c.execute("INSERT INTO items(id,name,category,quantity,condition,status,donation_line_id) VALUES(1,'Balo','SCHOOL_SUPPLIES',5,'GOOD','AVAILABLE',1)")
    c.execute("INSERT INTO request_forms(id,recipient_name,organization) VALUES(1,'Rep','Org test')")
    c.execute("INSERT INTO request_lines(id,request_id,line_order,name,category,quantity,min_condition) VALUES(1,1,1,'Balo','SCHOOL_SUPPLIES',4,'USABLE')")
    c.execute("INSERT INTO allocation_runs(id,algorithm,is_current,input_snapshot_json) VALUES(1,'FCFS',1,'{}')")
    c.execute("INSERT INTO allocation_lines(run_id,item_id,request_line_id,allocated_quantity) VALUES(1,1,1,3)")


def test_transaction_rollback_and_fk(local):
    with pytest.raises(sqlite3.IntegrityError):
        with db.get_db(write=True) as c:
            c.execute("INSERT INTO donation_forms(id,donor_name) VALUES(1,'Test')")
            c.execute("INSERT INTO donation_lines(donation_id,line_order,name,category,quantity,condition) VALUES(99,1,'Balo','SCHOOL_SUPPLIES',1,'GOOD')")
    with db.get_db() as c:
        assert c.execute('SELECT COUNT(*) FROM donation_forms').fetchone()[0] == 0


def test_current_views_and_guard(local):
    with db.get_db(write=True) as c: seed(c)
    with db.get_db() as c:
        assert tuple(c.execute('SELECT reserved_quantity,available_quantity FROM v_inventory_quantities').fetchone()) == (3,2)
        assert tuple(c.execute('SELECT allocated_quantity,remaining_quantity FROM v_request_quantities').fetchone()) == (3,1)
        with pytest.raises(sqlite3.IntegrityError): c.execute("UPDATE items SET quantity=2 WHERE id=1")
        with pytest.raises(sqlite3.IntegrityError): c.execute("INSERT INTO allocation_runs(algorithm,is_current,input_snapshot_json) VALUES('FCFS',1,'{}')")
    client=TestClient(app)
    assert client.patch('/api/items/1',json={'quantity':1}).status_code == 409
    assert client.delete('/api/items/1').status_code == 409
    with db.get_db(write=True) as c:
        c.execute('UPDATE allocation_runs SET is_current=0 WHERE id=1')
        c.execute("INSERT INTO allocation_runs(id,algorithm,is_current,input_snapshot_json) VALUES(2,'FCFS',1,'{}')")
        c.execute('INSERT INTO allocation_lines(run_id,item_id,request_line_id,allocated_quantity) VALUES(2,1,1,4)')
        assert tuple(c.execute('SELECT reserved_quantity,available_quantity FROM v_inventory_quantities').fetchone()) == (4,1)
        assert c.execute('SELECT COUNT(*) FROM allocation_lines').fetchone()[0] == 2


def test_constraints(local):
    with db.get_db(write=True) as c:
        seed(c)
        with pytest.raises(sqlite3.IntegrityError): c.execute("INSERT INTO allocation_lines(run_id,item_id,request_line_id,allocated_quantity) VALUES(1,1,1,1)")
        with pytest.raises(sqlite3.IntegrityError): c.execute("INSERT INTO request_lines(request_id,line_order,name,category,quantity,min_condition) VALUES(1,2,'Vở','SCHOOL_SUPPLIES',0,'GOOD')")
        with pytest.raises(sqlite3.IntegrityError): c.execute("INSERT INTO items(name,category,quantity,condition,status,donation_line_id) VALUES('Balo','SCHOOL_SUPPLIES',1,'GOOD','AVAILABLE',1)")


def test_contracts():
    base={'donor_name':'  A ','lines':[{'name':' Balo ','category':'SCHOOL_SUPPLIES','quantity':5,'condition':'GOOD'}]}
    assert DonationIn.model_validate(base).lines[0].name == 'Balo'
    base['lines'][0]['quantity']=True
    with pytest.raises(ValidationError): DonationIn.model_validate(base)
    with pytest.raises(ValidationError): RequestIn.model_validate({'recipient_name':'A','organization':'B','lines':[]})
    assert normalize_name('  BA LO ') == normalize_name('ba lo')
    assert normalize_name('Vo\u031b\u0309') == normalize_name('Vở')
    assert derive_item_status('PACKAGED_FOOD','GOOD',None,as_of=date(2026,11,16)) == 'BLOCKED'
    assert derive_item_status('CLOTHING','UNUSABLE',None) == 'BLOCKED'
    assert derive_item_status('SCHOOL_SUPPLIES','GOOD',None) == 'AVAILABLE'


def test_example_contracts():
    import json
    from app.common.contracts import AllocationOutput, AIParseIn, AIParseOut
    data=json.loads((Path(__file__).resolve().parents[1]/'fixtures'/'mvp_examples.json').read_text(encoding='utf-8'))
    DonationIn.model_validate(data['donation'])
    RequestIn.model_validate(data['request'])
    AllocationInput.model_validate(data['allocation_input'])
    AllocationOutput.model_validate(data['allocation_output'])
    AIParseIn.model_validate(data['ai_parse_request'])
    AIParseOut.model_validate(data['ai_parse_response'])


def test_inventory_read_contract(local):
    with db.get_db(write=True) as c: seed(c)
    client=TestClient(app)
    resp=client.get('/api/items/')
    assert resp.status_code == 200
    row=resp.json()['items'][0]
    assert (row['quantity'],row['reserved_quantity'],row['available_quantity']) == (5,3,2)


def test_all_categories_fixture_and_eligibility():
    import json
    from app.common.contracts import AllocationOutput, MVP_CATEGORIES, is_allocatable_lot
    sample=json.loads((Path(__file__).resolve().parents[1]/'fixtures'/'mvp_examples.json').read_text(encoding='utf-8'))['all_categories_fixture']
    data=AllocationInput.model_validate(sample['allocation_input'])
    day=date.fromisoformat(sample['as_of'])
    assert {r.category for r in data.requests} == MVP_CATEGORIES
    assert len(MVP_CATEGORIES) == 5
    DonationIn.model_validate(sample['donation'])
    RequestIn.model_validate(sample['request'])
    AllocationOutput.model_validate(sample['expected_allocation_output'])
    assert [i.item_id for i in data.items if is_allocatable_lot(i,as_of=day)] == sample['expected_eligible_item_ids']
    food=data.items[2]
    for expiry in (None,'2026-02-30','bad','2026-11-15'):
        assert not is_allocatable_lot(food.model_copy(update={'expiry_date':expiry}),as_of=day)
    assert is_allocatable_lot(food.model_copy(update={'expiry_date':day.isoformat()}),as_of=day)
    for changes in ({'is_active':0},{'quantity':0},{'status':'BLOCKED'},{'condition':'NEEDS_REVIEW'}):
        assert not is_allocatable_lot(food.model_copy(update=changes),as_of=day)


def test_original_inventory_api_all_five_categories(local):
    from datetime import timedelta
    from app.common.contracts import vietnam_today, MVP_CATEGORIES
    client=TestClient(app)
    today=vietnam_today().isoformat()
    for category in sorted(MVP_CATEGORIES):
        payload={'name':category,'category':category,'quantity':5,'condition':'GOOD','status':'AVAILABLE',
                 'expiry_date':today if category in ('PACKAGED_FOOD','BEVERAGE') else None}
        resp=client.post('/api/items/',json=payload)
        assert resp.status_code == 201, resp.text
        item_id=resp.json()['id']
        assert client.patch(f'/api/items/{item_id}',json={'quantity':6}).status_code == 200
        result=client.get('/api/items/',params={'category':category}).json()['items']
        assert len(result)==1 and result[0]['available_quantity']==6
        if category in ('PACKAGED_FOOD','BEVERAGE'):
            payload['expiry_date']=(vietnam_today()-timedelta(days=1)).isoformat()
            assert client.post('/api/items/',json=payload).status_code==422
            payload['expiry_date']=None
            assert client.post('/api/items/',json=payload).status_code==422
            payload['status']='BLOCKED'
            assert client.post('/api/items/',json=payload).status_code==201


def test_expired_inventory_view_and_v1_upgrade(local):
    from datetime import timedelta
    from app.common.contracts import vietnam_today
    today=vietnam_today(); past=(today-timedelta(days=1)).isoformat()
    with db.get_db(write=True) as c:
        seed(c)
        for expiry in (past,today.isoformat(),'2026-02-30','bad'):
            c.execute("INSERT INTO items(name,category,quantity,condition,status,expiry_date) VALUES('Food','PACKAGED_FOOD',9,'GOOD','AVAILABLE',?)",(expiry,))
        # Model a V1 DB with exact old view and existing run.
        c.execute('DROP VIEW v_inventory_quantities')
        c.execute('''CREATE VIEW v_inventory_quantities AS SELECT i.*, 0 AS reserved_quantity, i.quantity AS available_quantity FROM items i''')
        c.execute('PRAGMA user_version=1')
    with db.get_db() as c:
        assert c.execute('PRAGMA user_version').fetchone()[0] == 2
        assert [r[0] for r in c.execute("SELECT available_quantity FROM v_inventory_quantities WHERE category='PACKAGED_FOOD' ORDER BY id")] == [0,9,0,0]
        assert c.execute('SELECT COUNT(*) FROM allocation_lines').fetchone()[0] == 1
        assert c.execute('SELECT reserved_quantity FROM v_inventory_quantities WHERE id=1').fetchone()[0] == 3
        assert c.execute('PRAGMA foreign_key_check').fetchall() == []
