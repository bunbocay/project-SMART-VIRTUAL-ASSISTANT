"""Real producer/worker on disposable V4; injected test policy is NOT sign-off."""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
import json, sqlite3
import pytest
from app.v3 import allocation_service as svc, database, scheduler
from app.v3.allocation_engine import AllocationError
from app.v3.contracts import RunIn, Snapshot
from app.v3.phase2.g5 import verify_persisted_candidate
from test_g5_phase2 import make_db, P

@pytest.fixture
def runtime(tmp_path,monkeypatch):
    c=make_db(tmp_path,monkeypatch); c.rollback(); c.close()
    path=tmp_path/'new.db'
    @contextmanager
    def get_db(*,write=False):
        conn=sqlite3.connect(path,timeout=10);conn.row_factory=sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        try:
            conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN');yield conn;conn.commit()
        except Exception:
            conn.rollback();raise
        finally:conn.close()
    monkeypatch.setattr(database,'get_db',get_db)
    monkeypatch.setattr(scheduler,'get_db',get_db)
    with get_db(write=True) as conn:
        conn.execute("UPDATE p2_meta SET state='ACTIVE',legacy_lot_policy='GRANDFATHER'")
    return get_db

def loader(c):return P

def counts(c):
    return tuple(c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('allocation_runs','allocation_lines','commitments','token_events'))

def run(algo='B',**kw):
    return svc.create_run(RunIn(algorithm=algo,alpha=.5 if algo=='C' else None),actor_id=3,phase2_policy_loader=loader,**kw)

def test_real_producer_all_alternatives_and_replay(runtime):
    with runtime() as c: before=counts(c)
    runs=[run(k) for k in 'ABC']
    assert [sum(x.quantity for x in r.proposal.lines) for r in runs]==[9,10,10]
    assert run().id==runs[1].id
    contexts=[svc.get_run_context(r.id) for r in runs]
    for key in ('snapshot_hash','phase2_stamp','batch_id'):
        assert len({x['config'][key] for x in contexts})==1
    with runtime(write=True) as c:
        for r,x in zip(runs,contexts):
            assert verify_persisted_candidate(c,Snapshot.model_validate(x['snapshot']),r.proposal,x['config'],P,triggered_by=x['triggered_by']).total_allocated in (9,10)
        assert counts(c)[0]==3 and counts(c)[2:]==before[2:]
        assert svc.setting(c,svc.LOCK_KEY) is None

def test_compare_and_snapshot_read_only(runtime):
    with runtime() as c: before=counts(c)
    assert len(svc.read_allocation_snapshot(phase2_policy_loader=loader).items)==5
    out=svc.compare(.5,phase2_policy_loader=loader)
    assert out['benchmark_only'] and [sum(x['quantity'] for x in r['proposal']['lines']) for r in out['results']]==[9,10,10]
    assert len({r['metadata']['phase2_stamp'] for r in out['results']})==1
    with runtime() as c:assert counts(c)==before

def test_no_loader_no_bypass(runtime):
    with pytest.raises(svc.PolicyNotActive):svc.create_run(RunIn(algorithm='B'),actor_id=3)
    with pytest.raises(svc.PolicyNotActive):svc.compare(.5)
    assert scheduler.tick(datetime(2026,12,2,11,tzinfo=timezone.utc)) is None
    with runtime() as c:assert counts(c)[0]==0

@pytest.mark.parametrize('state,version',[('PREPARED',None),('ACTIVE','wrong')])
def test_activation_contract_guard(runtime,state,version):
    with runtime(write=True) as c:
        if state=='PREPARED':c.execute("UPDATE p2_meta SET state='PREPARED',legacy_lot_policy=NULL")
        else:c.execute('UPDATE p2_meta SET contract_version=?',(version,))
    with pytest.raises(svc.PolicyNotActive):run()
    with runtime() as c:assert counts(c)[0]==0

def test_wrong_actor_and_policy_type(runtime):
    with pytest.raises(svc.RunConflict):svc.create_run(RunIn(algorithm='B'),actor_id=1,phase2_policy_loader=loader)
    with pytest.raises(svc.PolicyNotActive):svc.create_run(RunIn(algorithm='B'),actor_id=3,phase2_policy_loader=lambda c:P.model_dump())

def test_changed_policy_rejects_reuse_and_other_alternative(runtime):
    first=run();other=P.model_copy(update={'wood_pencil_exclusive':not P.wood_pencil_exclusive})
    for algo in ('A','B'):
        with pytest.raises(svc.RunConflict,match='collision'):
            svc.create_run(RunIn(algorithm=algo),actor_id=3,phase2_policy_loader=lambda c:other)
    with runtime() as c:assert counts(c)[0]==1
    assert svc.get_run(first.id).status=='PROPOSED'

@pytest.mark.parametrize('change',['policy','stock','failure'])
def test_change_during_solver_or_failure(runtime,monkeypatch,change):
    orig=svc.solve; current=[P]
    def solve(*a,**k):
        if change=='failure':raise AllocationError('forced')
        out=orig(*a,**k)
        if change=='policy':current[0]=P.model_copy(update={'wood_pencil_exclusive':False})
        else:
            with runtime(write=True) as c:c.execute('UPDATE inventory_lots SET withdrawn_quantity=1 WHERE id=1')
        return out
    monkeypatch.setattr(svc,'solve',solve)
    with pytest.raises(AllocationError if change=='failure' else svc.RunConflict):
        svc.create_run(RunIn(algorithm='B'),actor_id=3,phase2_policy_loader=lambda c:current[0])
    with runtime() as c:assert counts(c)[0]==0 and svc.setting(c,svc.LOCK_KEY) is None

def test_scheduler_actual_persistence_and_restart(runtime):
    now=datetime(2026,12,2,11,tzinfo=timezone.utc)
    assert scheduler.tick(now+timedelta(minutes=1),phase2_policy_loader=loader) is None
    a=scheduler.tick(now,phase2_policy_loader=loader)
    b=scheduler.tick(now,phase2_policy_loader=loader)
    assert a.id==b.id==run().id and a.status=='PROPOSED'
    with runtime() as c:
        assert counts(c)[0]==1 and counts(c)[2]==0
        assert svc.setting(c,'g5_receipt:schedule:2026-12-02:18:00')==a.id
        assert svc.setting(c,svc.LOCK_KEY) is None
    x=svc.get_run_context(a.id);assert x['triggered_by']=='SCHEDULED'
    assert x['config']['trigger_key']=='schedule:2026-12-02:18:00'

def test_manual_then_scheduler_reuses_receipt(runtime):
    a=run(); now=datetime(2026,12,2,11,tzinfo=timezone.utc)
    assert scheduler.tick(now,phase2_policy_loader=loader).id==a.id
    with runtime() as c:assert counts(c)[0]==1 and svc.setting(c,'g5_receipt:schedule:2026-12-02:18:00')==a.id

def test_in_progress_manual_blocks_scheduler(runtime,monkeypatch):
    orig=svc.solve;now=datetime(2026,12,2,11,tzinfo=timezone.utc)
    def solve(*a,**k):
        with pytest.raises(svc.RunConflict,match='in progress'):scheduler.tick(now,phase2_policy_loader=loader)
        return orig(*a,**k)
    monkeypatch.setattr(svc,'solve',solve)
    a=run()
    assert scheduler.tick(now,phase2_policy_loader=loader).id==a.id
    with runtime() as c:assert counts(c)[0]==1

def test_unstamped_old_run_blocked(runtime):
    a=run()
    with runtime(write=True) as c:
        config=json.loads(c.execute('SELECT config_json FROM allocation_runs WHERE id=?',(a.id,)).fetchone()[0])
        config.pop('phase2_stamp');config.pop('config_hash');config['config_hash']=svc.digest(config)
        c.execute('UPDATE allocation_runs SET config_json=? WHERE id=?',(svc.canonical(config),a.id))
    with pytest.raises(svc.RunConflict,match='unstamped'):run()
    with pytest.raises(svc.RunConflict,match='unstamped'):run('A')
    with runtime() as c:assert counts(c)[0]==1 and counts(c)[2]==0

def test_invalid_solver_output_no_proposal(runtime,monkeypatch):
    orig=svc.solve
    def invalid(*a,**k):
        out=orig(*a,**k);out.proposal.lines[0].quantity+=100;return out
    monkeypatch.setattr(svc,'solve',invalid)
    with pytest.raises(svc.RunConflict,match='independent verification'):run()
    with runtime() as c:assert counts(c)[0]==0 and svc.setting(c,svc.LOCK_KEY) is None

def test_schedule_config_change_during_solve(runtime,monkeypatch):
    orig=svc.solve
    def change(*a,**k):
        out=orig(*a,**k)
        with runtime(write=True) as c:svc.put_setting(c,'scheduled_algorithm','A')
        return out
    monkeypatch.setattr(svc,'solve',change)
    now=datetime(2026,12,2,11,tzinfo=timezone.utc)
    with pytest.raises(svc.RunConflict,match='Schedule changed'):scheduler.tick(now,phase2_policy_loader=loader)
    with runtime() as c:
        assert counts(c)[0]==0 and svc.setting(c,svc.LOCK_KEY) is None
        assert svc.setting(c,'g5_receipt:schedule:2026-12-02:18:00') is None

def test_expired_or_lost_lease_no_write(runtime,monkeypatch):
    orig=svc.solve
    def change(*a,**k):
        out=orig(*a,**k)
        with runtime(write=True) as c:
            lease=svc.setting(c,svc.LOCK_KEY);lease['until']=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat();svc.put_setting(c,svc.LOCK_KEY,lease)
        return out
    monkeypatch.setattr(svc,'solve',change)
    with pytest.raises(svc.RunConflict,match='lease lost'):run()
    with runtime() as c:assert counts(c)[0]==0 and svc.setting(c,svc.LOCK_KEY) is None

def test_terminal_scheduled_receipt_preserved_after_state_change(runtime):
    now=datetime(2026,12,2,11,tzinfo=timezone.utc)
    a=scheduler.tick(now,phase2_policy_loader=loader)
    with runtime(write=True) as c:
        c.execute("UPDATE allocation_runs SET status='REJECTED' WHERE id=?",(a.id,))
        c.execute('UPDATE inventory_lots SET withdrawn_quantity=1 WHERE id=1')
    result=scheduler.tick(now,phase2_policy_loader=loader)
    assert result.id==a.id and result.status=='REJECTED'
    with runtime() as c:assert counts(c)[0]==1 and counts(c)[2]==0

@pytest.mark.parametrize('physical_count',[0,8])
def test_declared_ten_count_gate_partial_lots(runtime,physical_count):
    """SQL fixture tests G5 eligibility, not the missing G3 intake API."""
    from app.v3.phase2.g5 import capture
    with runtime(write=True) as c:
        before=sum(x.quantity for x in capture(c,P).snapshot.items)
        source=c.execute("SELECT * FROM donation_lines WHERE item_type_id='NOTEBOOK' LIMIT 1").fetchone()
        c.execute("INSERT INTO donation_forms(id,donor_id,status) VALUES(100,1,'PENDING_REVIEW')")
        args=(source['item_type_id'],source['subtype'],source['attributes_json'],source['condition'],source['expiry_date'])
        c.execute('INSERT INTO donation_lines(id,donation_id,line_order,item_type_id,subtype,attributes_json,condition,expiry_date,quantity) VALUES(100,100,1,?,?,?,?,?,10)',args)
        assert sum(x.quantity for x in capture(c,P).snapshot.items)==before
        c.execute("INSERT INTO review_records(donation_id,revision,admin_id,source,decision) VALUES(100,1,3,'ADMIN','APPROVED')")
        with pytest.raises(sqlite3.IntegrityError,match='P2_COUNT_REQUIRED'):
            c.execute("UPDATE donation_forms SET status='APPROVED' WHERE id=100")
        t=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat().replace('+00:00','Z')
        snap=dict(id=100,line_order=1,item_type_id=args[0],subtype=args[1],attributes=json.loads(args[2]),condition=args[3],expiry_date=args[4],quantity=10)
        c.execute('''INSERT INTO p2_intake_counts(donation_id,donation_line_id,item_type_id,subtype,line_snapshot_json,revision,declared_quantity,counted_quantity,checked_by,received_at,recorded_at,event_key)
            VALUES(100,100,?,?,?,1,10,?,3,?,?,'partial-count-100')''',(args[0],args[1],json.dumps(snap),physical_count,t,t))
        assert sum(x.quantity for x in capture(c,P).snapshot.items)==before
        c.execute('UPDATE donation_lines SET approved_quantity=10 WHERE id=100')
        with pytest.raises(sqlite3.IntegrityError,match='P2_COUNT_REQUIRED'):
            c.execute("UPDATE donation_forms SET status='APPROVED' WHERE id=100")
        c.execute('UPDATE donation_lines SET approved_quantity=? WHERE id=100',(physical_count,))
        c.execute("UPDATE donation_forms SET status='APPROVED',approved_at=? WHERE id=100",(t,))
        if physical_count:
            for lot_id,qty in [(100,3),(101,5)]:
                c.execute('INSERT INTO inventory_lots(id,donation_line_id,item_type_id,subtype,attributes_json,condition,expiry_date,approved_quantity) VALUES(?,100,?,?,?,?,?,?)',(lot_id,*args,qty))
            with pytest.raises(sqlite3.IntegrityError):
                c.execute('INSERT INTO inventory_lots(id,donation_line_id,item_type_id,subtype,attributes_json,condition,expiry_date,approved_quantity) VALUES(102,100,?,?,?,?,?,1)',args)
        cap=capture(c,P)
        assert sum(x.quantity for x in cap.snapshot.items)==before+physical_count
        assert sum(x.quantity for x in cap.snapshot.items if x.lot_id in (100,101))==physical_count
        assert counts(c)[0]==0 and counts(c)[2]==0
