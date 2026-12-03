"""RC0 G5 candidate tests: real migrated SQLite, original engine/verifier.
Not an integrated website acceptance or activation of policy.
"""
from pathlib import Path
from datetime import datetime, timezone, timedelta
from dataclasses import replace
from fractions import Fraction
import json, sqlite3
import pytest
from app.v3 import database, allocation_service as svc
from app.v3.catalog import CATALOG, BY_ID, get_catalog_fingerprint
from app.v3.contracts import Snapshot, RunIn, Proposal
from app.v3.phase2.g5 import (G5Policy,G5Phase2Error,capture,attribute_violations,
    solve_candidate,recheck_candidate,graph_evidence,scheduled_candidate_config,verify_persisted_candidate)
from app.v3.phase2.presentation import validate_overlay
from app.v3.compatibility import seed_context,build_candidate_graph,match_pair
from app.v3.verification import VerificationError
from app.v3.phase2 import CONTRACT_VERSION
from scripts.phase2_prepare_db import prepare

ROOT=Path(__file__).resolve().parents[1]
ALPHAS=[0,.1,.2,.25,.3,.4,.45,.5,.55,.6,.7,.75,.8,.9,1]
P=G5Policy(legacy_lot_policy='GRANDFATHER',adult_child_exclusive=True,wood_pencil_exclusive=True)
R=P.model_copy(update={'legacy_lot_policy':'REVERIFY'})
RANGES=G5Policy(legacy_lot_policy='GRANDFATHER',adult_child_exclusive=True,wood_pencil_exclusive=True,
    capacity_ranges={'SMALL':{'low':1,'high':19},'MEDIUM':{'low':20,'high':35},'LARGE':{'low':36,'high':100}})

def z(t):return t.isoformat().replace('+00:00','Z')
def fixture(): return Snapshot.model_validate_json((ROOT/'fixtures/v3_c_multitype_regression.json').read_text())

def seed_users(c):
    for uid,role in [(1,'DONOR'),(2,'DONOR'),(3,'ADMIN'),(4,'RECIPIENT'),(5,'RECIPIENT'),(6,'RECIPIENT')]:
        c.execute('INSERT INTO users(id,username,display_name,password_hash,role) VALUES(?,?,?,?,?)',(uid,f'u{uid}',f'u{uid}','test-only',role))
    for key,val in [('policy_status','ACTIVE'),('g5_policy_version','g5-spec-1.0-rc1'),('min_expiry_days',7),('scheduled_algorithm','B')]: svc.put_setting(c,key,val)

def add_lot(c,x,*,count=True,corrupt=False):
    i=x.lot_id; t=z(datetime.now(timezone.utc)-timedelta(seconds=10)); attrs=json.dumps(x.attributes)
    c.execute("INSERT INTO donation_forms(id,donor_id,status) VALUES(?,?,'PENDING_REVIEW')",(i,1+(i%2)))
    c.execute('INSERT INTO donation_lines(id,donation_id,line_order,item_type_id,subtype,attributes_json,condition,expiry_date,quantity) VALUES(?,?,1,?,?,?,?,?,?)',(i,i,x.item_type_id,x.subtype,attrs,x.condition,x.expiry_date,x.quantity))
    if count:
        snap=dict(id=i,line_order=1,item_type_id=x.item_type_id,subtype=x.subtype,attributes=x.attributes,condition=x.condition,expiry_date=x.expiry_date,quantity=x.quantity)
        if corrupt:snap['quantity']+=1
        c.execute('''INSERT INTO p2_intake_counts(donation_id,donation_line_id,item_type_id,subtype,line_snapshot_json,revision,declared_quantity,counted_quantity,checked_by,received_at,recorded_at,event_key) VALUES(?,?,?,?,?,1,?,?,3,?,?,?)''',(i,i,x.item_type_id,x.subtype,json.dumps(snap),x.quantity,x.quantity,t,t,f'count-{i}'))
    c.execute("INSERT INTO review_records(donation_id,revision,admin_id,source,decision) VALUES(?,1,3,'ADMIN','APPROVED')",(i,))
    c.execute('UPDATE donation_lines SET approved_quantity=? WHERE id=?',(x.quantity,i))
    c.execute("UPDATE donation_forms SET status='APPROVED',approved_at=? WHERE id=?",(t,i))
    c.execute('INSERT INTO inventory_lots(id,donation_line_id,item_type_id,subtype,attributes_json,condition,expiry_date,approved_quantity) VALUES(?,?,?,?,?,?,?,?)',(i,i,x.item_type_id,x.subtype,attrs,x.condition,x.expiry_date,x.quantity))

def add_demands(c,s):
    now=datetime.now(timezone.utc)-timedelta(minutes=1)
    for rid in sorted({d.request_id for d in s.requests}):
        c.execute('INSERT INTO request_forms(id,recipient_id,purpose) VALUES(?,?,?)',(rid,rid+3,'synthetic'))
        for d in [x for x in s.requests if x.request_id==rid]:
            cost=BY_ID[d.item_type_id]['token_cost'];c.execute('''INSERT INTO request_lines(id,request_id,line_order,item_type_id,subtype,requirements_json,min_condition,quantity,approved_quantity,token_cost) VALUES(?,?,?,?,?,?,?,?,?,?)''',(d.request_line_id,rid,d.line_order,d.item_type_id,d.subtype,json.dumps(d.requirements),d.min_condition,d.quantity,d.quantity,cost))
            c.execute("INSERT INTO token_events(request_line_id,kind,amount,event_key,period) VALUES(?,'HOLD',?,?,?)",(d.request_line_id,d.quantity*cost,f'hold-{d.request_line_id}',now.strftime('%Y-%m')))
        c.execute("INSERT INTO review_records(request_id,revision,admin_id,source,decision) VALUES(?,1,3,'ADMIN','APPROVED')",(rid,))
        c.execute("UPDATE request_forms SET status='APPROVED',approved_at=? WHERE id=?",(z(now+timedelta(seconds=rid)),rid))

def make_db(tmp_path,monkeypatch,*,legacy=False,corrupt=False):
    old=tmp_path/'old.db'; new=tmp_path/'new.db'; monkeypatch.setattr(database,'DB_PATH',old);database.initialize()
    s=fixture(); s.items[3].expiry_date=(datetime.now(timezone.utc)+timedelta(days=60)).date().isoformat()
    with database.get_db(write=True) as c:
        seed_users(c)
        if legacy:add_lot(c,s.items[0],count=False)
    prepare(old,new)
    c=sqlite3.connect(new);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');c.execute('BEGIN IMMEDIATE')
    for x in s.items[1:] if legacy else s.items:add_lot(c,x,corrupt=corrupt and x.lot_id==1)
    add_demands(c,s);c.commit();c.execute('BEGIN')
    return c

@pytest.fixture
def staged(tmp_path,monkeypatch):
    c=make_db(tmp_path,monkeypatch)
    try:yield c
    finally:c.close()

def test_counted_s01_and_no_mutation(staged):
    c=staged; before=[tuple(r) for r in c.execute('SELECT * FROM token_events ORDER BY id')]; total=c.total_changes
    a=capture(c,P,prepared_test=True); assert len(a.snapshot.items)==5;assert len(a.snapshot.requests)==6
    assert sum(x.quantity for x in a.snapshot.items)==11 and sum(x.quantity for x in a.snapshot.requests)==14
    assert len(a.evidence['provenance'])==5 and a.evidence['excluded']==[]
    out=[solve_candidate(a,RunIn(algorithm=k,alpha=.5 if k=='C' else None)) for k in 'ABC']
    assert [sum(x['quantity'] for x in r['proposal']['lines']) for r in out]==[9,10,10]
    assert all(len(r['graph']['edges'])==7 for r in out)
    assert [x['proposed'] for x in out[1]['graph']['demand_lines'] if x['item_type_id']=='NOTEBOOK']==[2,2]
    assert all(x['metadata']['phase2_stamp']==a.stamp for x in out)
    assert c.total_changes==total and before==[tuple(r) for r in c.execute('SELECT * FROM token_events ORDER BY id')]
    assert c.execute('SELECT count(*) FROM allocation_runs').fetchone()[0]==0
    assert c.execute('SELECT count(*) FROM commitments').fetchone()[0]==0

@pytest.mark.parametrize('alpha',ALPHAS)
def test_alpha_strict_reference(staged,alpha):
    # Independent exact oracle used by original regression suite; no change to objective.
    from tests_v3.test_g5_engine import oracle
    a=capture(staged,P,prepared_test=True); s=a.snapshot
    expected,pairs=oracle(s,Fraction(str(alpha)))
    out=solve_candidate(a,RunIn(algorithm='C',alpha=alpha));p=Proposal.model_validate(out['proposal'])
    assert {(x.lot_id,x.request_line_id):x.quantity for x in p.lines}==pairs
    assert p.metrics['J']==pytest.approx(float(expected[0]),abs=1e-8)
    assert p.metrics['G']==pytest.approx(float(expected[1]),abs=1e-8)

@pytest.mark.parametrize('policy,expected',[(P,5),(R,4)])
def test_legacy(tmp_path,monkeypatch,policy,expected):
    c=make_db(tmp_path,monkeypatch,legacy=True)
    try:
        a=capture(c,policy,prepared_test=True);assert len(a.snapshot.items)==expected
        assert c.execute('SELECT count(*) FROM p2_intake_counts').fetchone()[0]==4
        assert c.execute('SELECT count(*) FROM p2_legacy_lots').fetchone()[0]==1
        if expected==4:assert a.evidence['excluded'][0]['reason']=='LEGACY_REVERIFY_REQUIRED'
    finally:c.close()

def test_wrong_count_snapshot_excluded(tmp_path,monkeypatch):
    c=make_db(tmp_path,monkeypatch,corrupt=True)
    try:
        a=capture(c,P,prepared_test=True)
        assert a.evidence['excluded'][0]['reason']=='COUNT_SOURCE_MISMATCH'
        assert 1 not in {x.lot_id for x in a.snapshot.items}
    finally:c.close()

def test_stale_stock_policy_and_corrupt_capture(staged):
    a=capture(staged,P,prepared_test=True);assert recheck_candidate(staged,a,P,prepared_test=True).stamp==a.stamp
    with pytest.raises(G5Phase2Error,match='STALE'):recheck_candidate(staged,a,R,prepared_test=True)
    with pytest.raises(G5Phase2Error,match='CORRUPT'):solve_candidate(replace(a,stamp='0'*64),RunIn(algorithm='A'))
    staged.execute('UPDATE inventory_lots SET withdrawn_quantity=1 WHERE id=1')
    with pytest.raises(G5Phase2Error,match='STALE'):recheck_candidate(staged,a,P,prepared_test=True)

def test_prepared_not_active_and_no_unsigned_approval(staged):
    a=capture(staged,P,prepared_test=True);out=solve_candidate(a,RunIn(algorithm='A'))
    with pytest.raises(G5Phase2Error,match='NOT_ACTIVE'):capture(staged,P)
    with pytest.raises(G5Phase2Error,match='NOT_ACTIVE'):verify_persisted_candidate(staged,a.snapshot,Proposal.model_validate(out['proposal']),out['metadata'],P,triggered_by='MANUAL')
    # Simulate approved settings on disposable fixture only. No production activation code.
    staged.execute("UPDATE p2_meta SET state='ACTIVE',legacy_lot_policy='GRANDFATHER'")
    with pytest.raises(G5Phase2Error,match='STALE'):verify_persisted_candidate(staged,a.snapshot,Proposal.model_validate(out['proposal']),out['metadata'],P,triggered_by='MANUAL')
    active=capture(staged,P);out=solve_candidate(active,RunIn(algorithm='A'));p=Proposal.model_validate(out['proposal'])
    assert verify_persisted_candidate(staged,active.snapshot,p,out['metadata'],P,triggered_by='MANUAL').total_allocated==9
    bad=dict(out['metadata']);bad.pop('phase2_stamp')
    with pytest.raises(G5Phase2Error,match='UNSTAMPED'):verify_persisted_candidate(staged,active.snapshot,p,bad,P,triggered_by='MANUAL')
    p.lines[0].quantity+=1
    with pytest.raises(VerificationError):verify_persisted_candidate(staged,active.snapshot,p,out['metadata'],P,triggered_by='MANUAL')

def test_catalog_db_drift(staged):
    staged.execute("UPDATE item_types SET name='DRIFT' WHERE id='NOTEBOOK'")
    with pytest.raises(svc.PolicyNotActive):capture(staged,P,prepared_test=True)

@pytest.mark.parametrize('item,sub,attrs,supply,expected',[
 ('BACKPACK','SCHOOL',{'size':'SMALL','capacity_l':100},True,('P2-R05',)),
 ('BACKPACK','SCHOOL',{'size':'SMALL','capacity_l':19},True,()),
 ('BACKPACK','SCHOOL',{'size':'MEDIUM','capacity_l':20},True,()),
 ('BACKPACK',None,{'size':'MEDIUM','capacity_l':10},False,()),
 ('BACKPACK',None,{'size':'SMALL','capacity_l':20},False,('P2-R05',)),
 ('JACKET','WARM',{'age_group':'ADULT','child_height_cm':120},True,('P2-R03',)),
 ('JACKET',None,{'age_group':'CHILD','size':'XL'},False,('P2-R04',)),
 ('JACKET',None,{'age_group':'CHILD'},False,()),
 ('PENCIL','WOOD',{'lead_size_mm':'0.5'},True,('P2-R06',)),
 ('PENCIL','MECHANICAL',{'lead_size_mm':'0.5'},True,()),
])
def test_candidate_rules(item,sub,attrs,supply,expected):
    assert attribute_violations(item,sub,attrs,supply=supply,policy=RANGES)==expected

@pytest.mark.parametrize('capacity,eligible',[(19,False),(20,True),(21,True)])
def test_capacity_boundary(capacity,eligible):
    s=fixture();lot=s.items[0];lot.attributes['capacity_l']=capacity
    assert match_pair(lot,s.requests[2],as_of=s.as_of,context=seed_context(min_expiry_days=7)).compatible==eligible

def test_alias_overlay_does_not_change_graph():
    s=fixture();ctx=seed_context(min_expiry_days=7);before=get_catalog_fingerprint();g=build_candidate_graph(s,ctx)
    overlay=validate_overlay();assert 'cuốn tập' in overlay['exact_alias_candidates']['NOTEBOOK']
    assert get_catalog_fingerprint()==before and build_candidate_graph(s,ctx)==g
    assert len(g.edges)==7

def test_scheduler_configuration(staged):
    now=datetime(2026,12,2,11,tzinfo=timezone.utc)
    cfg,key=scheduled_candidate_config(staged,now)
    assert cfg.algorithm=='B' and key=='schedule:2026-12-02:18:00'
    assert scheduled_candidate_config(staged,now+timedelta(minutes=1)) is None
    assert scheduled_candidate_config(staged,now)==(cfg,key)
    assert staged.execute('SELECT count(*) FROM allocation_runs').fetchone()[0]==0

def test_reason_evidence_not_receipt():
    s=fixture();ctx=seed_context(min_expiry_days=7)
    from app.v3.allocation_engine import solve
    p=solve(s,RunIn(algorithm='B'),ctx).proposal
    ev=graph_evidence(s,ctx,p);assert ev['proposal_only']
    assert sum(x['unmet'] for x in ev['demand_lines'])==4
    assert all(x['competed_units']==2 for x in ev['demand_lines'] if x['item_type_id']=='NOTEBOOK')
    assert sum(x['surplus'] for x in ev['supply_lots'])==1

@pytest.mark.parametrize('item',CATALOG,ids=lambda i:i['id'])
def test_all_34_types_graph_verifier_agreement(item):
    from app.v3.contracts import Supply,Demand
    from app.v3.catalog import donation_required_fields
    attrs={}
    for key in donation_required_fields(item['id']):
        spec=item['attributes'][key]
        attrs[key]=('YES' if 'YES' in spec.get('values',[]) else spec['values'][0] if spec['kind']=='enum' else spec['min'] if spec['kind']=='int' else 'synthetic')
    s=Snapshot(as_of='2026-11-30T11:00:00Z',items=[Supply(lot_id=1,item_type_id=item['id'],subtype=item['subtypes'][0],attributes=attrs,condition='GOOD',expiry_date='2026-12-31' if item['category'] in ('PACKAGED_FOOD','BEVERAGE') else None,quantity=1)],requests=[Demand(request_id=1,request_line_id=1,line_order=1,approved_at='2026-11-30T01:00:00Z',item_type_id=item['id'],subtype=None,requirements={},min_condition='USABLE',quantity=1)])
    assert attribute_violations(item['id'],item['subtypes'][0],attrs,supply=True,policy=P)==()
    assert graph_evidence(s,seed_context(min_expiry_days=7))['edges']==[[1,1]]


def test_lot_source_mutation_blocked(staged):
    staged.execute("UPDATE inventory_lots SET attributes_json=json_set(attributes_json,'$.capacity_l',99) WHERE id=1")
    a=capture(staged,P,prepared_test=True)
    assert a.evidence['excluded'][0]['reason']=='LOT_SOURCE_MISMATCH'


def test_malformed_demand_blocks_run(staged):
    staged.execute("UPDATE request_lines SET requirements_json=? WHERE id=6",(json.dumps({'age_group':'CHILD','size':'M'}),))
    with pytest.raises(G5Phase2Error,match='DEMAND_REQUIRES_REVIEW'):capture(staged,P,prepared_test=True)


def test_no_edges_verified(staged):
    staged.execute("UPDATE inventory_lots SET status='BLOCKED'")
    a=capture(staged,P,prepared_test=True)
    for alg in 'ABC':
        out=solve_candidate(a,RunIn(algorithm=alg,alpha=.5 if alg=='C' else None))
        assert out['proposal']['lines']==[] and out['graph']['edges']==[]


def test_no_same_family_substitute():
    from app.v3.contracts import Supply
    s=fixture(); l=Supply(lot_id=100,item_type_id='SCHOOL_BAG',subtype='HAND_CARRY',attributes={'strap_intact':'YES','closure_works':'YES'},condition='GOOD',expiry_date=None,quantity=1)
    assert match_pair(l,s.requests[0],as_of=s.as_of,context=seed_context(min_expiry_days=7)).reason=='TYPE_MISMATCH'


def test_unknown_required_attribute_and_material_exact():
    s=fixture(); l=s.items[4];d=s.requests[-1]
    d.requirements['material']='cotton'; ctx=seed_context(min_expiry_days=7)
    assert match_pair(l,d,as_of=s.as_of,context=ctx).reason=='UNKNOWN_ATTRIBUTE'
    l.attributes['material']='  COTTON  ';assert match_pair(l,d,as_of=s.as_of,context=ctx).compatible
    l.attributes['material']='polyester'; assert match_pair(l,d,as_of=s.as_of,context=ctx).reason=='ATTRIBUTE_MISMATCH'


def test_forced_solver_failure_no_write(staged,monkeypatch):
    from app.v3.phase2 import g5
    from app.v3.allocation_engine import AllocationError
    a=capture(staged,P,prepared_test=True); before=staged.total_changes
    def fail(*args,**kw):raise AllocationError('C_TIME_LIMIT')
    monkeypatch.setattr(g5,'solve',fail)
    with pytest.raises(AllocationError):solve_candidate(a,RunIn(algorithm='C',alpha=.5))
    assert staged.total_changes==before
    assert staged.execute('SELECT count(*) FROM allocation_runs').fetchone()[0]==0
