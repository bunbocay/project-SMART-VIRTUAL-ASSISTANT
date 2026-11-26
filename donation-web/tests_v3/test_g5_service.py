import json
from datetime import datetime,timezone
import pytest
from fastapi.testclient import TestClient
from app.v3 import database as db
from app.v3 import allocation_service as svc
from app.v3.contracts import RunIn
from app.v3.compatibility import POLICY_VERSION
from app.v3.auth import create_admin
from app.v3.scheduler import tick
from app.v3.snapshot import read_snapshot
from main import app
from test_foundation import seed, donor_approve,request_approve,lot

@pytest.fixture(autouse=True)
def local(tmp_path,monkeypatch):
    monkeypatch.setattr(db,'DB_PATH',tmp_path/'g5.db')
    with db.get_db(write=True) as c:
        seed(c);donor_approve(c);request_approve(c);lot(c,1,5)

def activate():
    # Synthetic DB only, not production policy.
    with db.get_db(write=True) as c:
        for key,val in [('policy_status','ACTIVE'),('g5_policy_version',POLICY_VERSION),('min_expiry_days',7),('scheduled_algorithm','A')]:svc.put_setting(c,key,val)

def test_draft_blocked():
    with pytest.raises(svc.PolicyNotActive):svc.create_run(RunIn(algorithm='A'),actor_id=3)
    assert tick(datetime(2026,11,25,11,tzinfo=timezone.utc)) is None
    assert svc.list_runs()==[]

def test_persist_alternatives_and_idempotency():
    activate(); before=read_snapshot(); a=svc.create_run(RunIn(algorithm='A'),actor_id=3);b=svc.create_run(RunIn(algorithm='B'),actor_id=3);c=svc.create_run(RunIn(algorithm='C',alpha=.5),actor_id=3)
    assert a.id==svc.create_run(RunIn(algorithm='A'),actor_id=3).id
    ctx=[svc.get_run_context(x.id) for x in [a,b,c]]
    assert len({x['config']['batch_id'] for x in ctx})==1; assert ctx[0]['snapshot']==ctx[1]['snapshot']==ctx[2]['snapshot'];assert c.proposal.metrics['J']==1
    assert read_snapshot().items==before.items;assert read_snapshot().requests==before.requests
    with db.get_db() as conn:
        assert conn.execute('select count(*) from commitments').fetchone()[0]==0
        assert conn.execute('select count(*) from token_events').fetchone()[0]==0
        assert conn.execute('pragma integrity_check').fetchone()[0]=='ok'
    assert svc.compare(.5)['benchmark_only']; assert len(svc.list_runs())==3

def test_schedule_restart():
    activate();now=datetime(2026,11,25,11,tzinfo=timezone.utc)
    a=tick(now);b=tick(now);assert a.id==b.id
    assert tick(datetime(2026,11,25,11,1,tzinfo=timezone.utc)) is None
    assert svc.get_run_context(a.id)['triggered_by']=='SCHEDULED'

def test_lease_and_stale(monkeypatch):
    from datetime import timedelta
    activate()
    with db.get_db(write=True) as c:svc.put_setting(c,svc.LOCK_KEY,{'owner':'other','until':(datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat()})
    with pytest.raises(svc.RunConflict):svc.create_run(RunIn(algorithm='A'),actor_id=3)
    with db.get_db(write=True) as c:c.execute('DELETE FROM settings WHERE key=?',(svc.LOCK_KEY,))
    original=svc.solve
    def changing(*a,**kw):
        result=original(*a,**kw)
        with db.get_db(write=True) as c:c.execute('UPDATE inventory_lots SET withdrawn_quantity=1 WHERE id=1')
        return result
    monkeypatch.setattr(svc,'solve',changing)
    with pytest.raises(svc.RunConflict,match='Snapshot changed'):svc.create_run(RunIn(algorithm='A'),actor_id=3)
    assert svc.list_runs()==[]
    with db.get_db() as c:assert svc.setting(c,svc.LOCK_KEY) is None

def test_api():
    activate();create_admin('realadmin','Admin','local-test-pass-123')
    with TestClient(app) as client:
        h={'Authorization':'Bearer '+client.post('/api/v3/auth/login',json={'username':'realadmin','password':'local-test-pass-123'}).json()['access_token']}
        assert client.get('/api/v3/allocation/runs').status_code==401
        assert client.post('/api/v3/allocation/runs',headers=h,json={'algorithm':'C'}).status_code==422
        r=client.post('/api/v3/allocation/runs',headers=h,json={'algorithm':'C','alpha':.5});assert r.status_code==201,r.text
        rid=r.json()['id'];assert client.get(f'/api/v3/allocation/runs/{rid}',headers=h).json()==r.json()
        assert client.get(f'/api/v3/allocation/runs/{rid}/context',headers=h).json()['config']['alpha']==.5
        assert client.get('/api/v3/allocation/runs/9999',headers=h).status_code==404
        assert client.get('/api/v3/allocation/compare',headers=h).status_code==200
        assert client.get('/api/v3/allocation/runs',headers=h).json()[0]['id']==rid

def test_manual_schedule_share_proposal():
    activate(); a=svc.create_run(RunIn(algorithm='A'),actor_id=3)
    now=datetime(2026,11,25,11,tzinfo=timezone.utc)
    b=tick(now);assert a.id==b.id
    with db.get_db(write=True) as c:c.execute('UPDATE inventory_lots SET withdrawn_quantity=1 WHERE id=1')
    assert tick(now).id==a.id; assert len(svc.list_runs())==1

def test_failed_compute_no_write(monkeypatch):
    from app.v3.allocation_engine import AllocationError
    activate()
    def fail(*a,**k):raise AllocationError('C_TIME_LIMIT')
    monkeypatch.setattr(svc,'solve',fail)
    with pytest.raises(AllocationError):svc.create_run(RunIn(algorithm='C',alpha=.5),actor_id=3)
    assert svc.list_runs()==[]
    with db.get_db() as c:assert svc.setting(c,svc.LOCK_KEY) is None

def test_concurrent_manual_and_schedule(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    activate(); start=Event(); release=Event(); original=svc.solve
    def pause(*a,**kw):
        start.set();assert release.wait(5);return original(*a,**kw)
    monkeypatch.setattr(svc,'solve',pause)
    with ThreadPoolExecutor(2) as pool:
        future=pool.submit(svc.create_run,RunIn(algorithm='A'),actor_id=3)
        try:
            assert start.wait(5)
            with pytest.raises(svc.RunConflict):tick(datetime(2026,11,25,11,tzinfo=timezone.utc))
        finally:release.set()
        a=future.result(timeout=5)
    assert tick(datetime(2026,11,25,11,tzinfo=timezone.utc)).id==a.id
    assert len(svc.list_runs())==1

def test_report_and_demo(tmp_path,monkeypatch):
    from app.v3.g5_demo import build_demo
    real=db.DB_PATH
    activate();a=svc.create_run(RunIn(algorithm='A'),actor_id=3)
    report=svc.get_run_context(a.id)['analysis'];assert report['per_type']['NOTEBOOK']['allocated']==5
    assert report['demand_lines'][0]['reason']=='FULFILLED'
    before=real.read_bytes();target=tmp_path/'demo.db';build_demo(target,'synthetic-password-123')
    try:
        assert read_snapshot().items[0].quantity==4
        r=svc.compare(.2);assert r['results'][2]['proposal']['metrics']['F']==.7
        with pytest.raises(ValueError):build_demo(target,'synthetic-password-123')
        assert real.read_bytes()==before
    finally:monkeypatch.setattr(db,'DB_PATH',real)
