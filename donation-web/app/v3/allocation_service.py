"""G5 orchestration with shared V3 schema. Never creates commitments.
Candidate policy remains disabled until owners explicitly approve deployment.
"""
from datetime import datetime, timezone, timedelta
import hashlib, json, uuid, sqlite3
from app.v3 import database as db
from app.v3.catalog import BY_ID, read_catalog_sync_status, unconfirmed_functional_fields
from app.v3.compatibility import (MatchingContext, MatchingInputError, seed_context,
    POLICY_VERSION,VN,parse_timestamp,build_candidate_graph,MIN_NUMERIC)
from app.v3.contracts import RunIn,RunOut,Proposal,AllocationLine,Snapshot
from app.v3.allocation_engine import solve,validate_config,AllocationError
from app.v3.snapshot import snapshot_from_connection
from app.v3.allocation_reporting import describe

LOCK_KEY='g5_run_lease'
LEASE_SECONDS=120

class PolicyNotActive(RuntimeError): pass
class RunConflict(RuntimeError): pass
class RunNotFound(LookupError): pass


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)

def digest(value): return hashlib.sha256(canonical(value).encode()).hexdigest()

def setting(c,key,default=None):
    row=c.execute('SELECT value_json FROM settings WHERE key=?',(key,)).fetchone()
    return json.loads(row[0]) if row else default

def put_setting(c,key,value):
    c.execute("INSERT INTO settings(key,value_json) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')",(key,canonical(value)))

def context_from_connection(c):
    if setting(c,'policy_status')!='ACTIVE' or setting(c,'g5_policy_version')!=POLICY_VERSION:
        raise PolicyNotActive('G5 policy not approved/active; run offline benchmark until shared ADR is approved')
    alias=setting(c,'allocation_policy_version')
    if alias is not None and (not isinstance(alias,str) or alias!=POLICY_VERSION):
        raise PolicyNotActive('INVALID_POLICY_CONFIG: conflicting allocation_policy_version and g5_policy_version')
    if not read_catalog_sync_status(c)['definition_in_sync']:
        raise PolicyNotActive('Catalog changed: review G2 matching adapter')
    active={r[0] for r in c.execute('SELECT id FROM item_types WHERE active=1')}
    expiry=setting(c,'min_expiry_days')
    if type(expiry) is not int or not 0<=expiry<=36500: raise PolicyNotActive('min_expiry_days is not approved')
    return seed_context(min_expiry_days=expiry,active_item_ids=active)

def _checked_live_snapshot(c):
    snap = snapshot_from_connection(c)
    for lot in snap.items:
        # Existing G5 matching excludes explicit NO. A live lot with missing/unknown
        # functional evidence could otherwise pass if the recipient omitted the field.
        unknown = [k for k in unconfirmed_functional_fields(lot.item_type_id, lot.attributes)
                   if lot.attributes.get(k) is None]
        if unknown:
            raise RunConflict(f'LOT_SAFETY_UNCONFIRMED: lot {lot.lot_id}, fields {", ".join(unknown)}; block/reconcile lot before allocation')
    return snap


def context_json(ctx):
    return dict(policy_version=ctx.policy_version,catalog_hash=digest(json.loads(ctx.catalog_json)),
        active_item_ids=sorted(ctx.active_item_ids),min_expiry_days=ctx.min_expiry_days)

def state_hash(snap,ctx):
    # Same inventory, demand, local day and policy => same alternatives batch.
    d=snap.model_dump();d.pop('as_of')
    d['items'].sort(key=lambda x:x['lot_id']);d['requests'].sort(key=lambda x:x['request_line_id'])
    return digest({'state':d,'day':parse_timestamp(snap.as_of).astimezone(VN).date().isoformat(),'context':context_json(ctx)})

def _get(c,run_id):
    row=c.execute('SELECT * FROM allocation_runs WHERE id=?',(run_id,)).fetchone()
    if row is None: raise RunNotFound('Run not found')
    lines=[AllocationLine(lot_id=x['lot_id'],request_line_id=x['request_line_id'],quantity=x['quantity']) for x in c.execute('SELECT * FROM allocation_lines WHERE run_id=? ORDER BY lot_id,request_line_id',(run_id,))]
    return RunOut(id=row['id'],algorithm=row['algorithm'],status=row['status'],created_at=row['created_at'],proposal=Proposal(algorithm=row['algorithm'],lines=lines,metrics=json.loads(row['metrics_json'])))

def get_run(run_id):
    with db.get_db() as c: return _get(c,run_id)

def list_runs(limit=100,offset=0):
    with db.get_db() as c:
        return [_get(c,r[0]) for r in c.execute('SELECT id FROM allocation_runs ORDER BY id DESC LIMIT ? OFFSET ?',(limit,offset))]

def get_run_context(run_id):
    with db.get_db() as c:
        row=c.execute('SELECT config_json,snapshot_json,triggered_by FROM allocation_runs WHERE id=?',(run_id,)).fetchone()
        if row is None: raise RunNotFound('Run not found')
        config=json.loads(row[0]); snapshot=json.loads(row[1]); output={'config':config,'snapshot':snapshot,'triggered_by':row[2]}
        # Older runs may not have a G5 snapshot/context; leave their historical content intact.
        if config.get('policy_version')==POLICY_VERSION and config.get('catalog_hash')==digest(BY_ID):
            snap=Snapshot.model_validate(snapshot)
            ctx=seed_context(min_expiry_days=config['min_expiry_days'],active_item_ids=config['active_item_ids'])
            output['analysis']=describe(snap,_get(c,run_id).proposal,build_candidate_graph(snap,ctx).unmatched_line_ids)
        return output

def _admin(c,user_id):
    if user_id is None or not c.execute("SELECT 1 FROM users WHERE id=? AND role='ADMIN' AND active=1",(user_id,)).fetchone():
        raise RunConflict('Active administrator required')

def _release(owner):
    with db.get_db(write=True) as c:
        lease=setting(c,LOCK_KEY,{})
        if lease.get('owner')==owner: c.execute('DELETE FROM settings WHERE key=?',(LOCK_KEY,))

def _scheduled_key(c,config,now):
    local=now.astimezone(VN)
    slot=setting(c,'schedule_local')
    if not isinstance(slot,str) or local.strftime('%H:%M')!=slot:
        raise RunConflict('Outside configured schedule minute; no automatic catch-up')
    algo=setting(c,'scheduled_algorithm')
    alpha=setting(c,'g5_scheduled_alpha') if algo=='C' else None
    if algo!=config.algorithm or alpha!=config.alpha:
        raise RunConflict('Scheduled config changed')
    return f'schedule:{local.date().isoformat()}:{slot}'

def create_run(config:RunIn,*,actor_id:int|None,triggered_by='MANUAL',now=None):
    """Claim a DB lease shared by manual/schedule; recheck state before atomic insert.
    Same state+algorithm+alpha is idempotent. Alternative algorithms share batch_id.
    Scheduled slot is at most once even after restart. Only trusted scheduler can call scheduled.
    """
    cfg=validate_config(config); owner=uuid.uuid4().hex
    if triggered_by not in ('MANUAL','SCHEDULED'): raise ValueError('Invalid trigger')
    if now is None: now=datetime.now(timezone.utc)
    with db.get_db(write=True) as c:
        if triggered_by=='MANUAL': _admin(c,actor_id)
        elif actor_id is not None: raise RunConflict('Scheduled run has no user actor')
        ctx=context_from_connection(c); snap=_checked_live_snapshot(c); state=state_hash(snap,ctx)
        batch='g5:'+state
        key=(_scheduled_key(c,cfg,now) if triggered_by=='SCHEDULED' else 'manual:'+digest([batch,cfg.algorithm,cfg.alpha]))
        receipt_key='g5_receipt:'+key if triggered_by=='SCHEDULED' else None
        if receipt_key:
            receipt=setting(c,receipt_key)
            if receipt is not None: return _get(c,receipt)
        existing=c.execute("SELECT id FROM allocation_runs WHERE json_extract(config_json,'$.trigger_key')=? ORDER BY id LIMIT 1",(key,)).fetchone()
        if existing: return _get(c,existing[0])
        same=c.execute("SELECT id FROM allocation_runs WHERE json_extract(config_json,'$.batch_id')=? AND algorithm=? AND json_extract(config_json,'$.alpha') IS ? ORDER BY id LIMIT 1",(batch,cfg.algorithm,cfg.alpha)).fetchone()
        if same:
            if receipt_key: put_setting(c,receipt_key,same[0])
            return _get(c,same[0])
        # Share exact snapshot across alternatives on unchanged state, not a freshly timestamped copy.
        prior=c.execute("SELECT snapshot_json FROM allocation_runs WHERE json_extract(config_json,'$.batch_id')=? ORDER BY id LIMIT 1",(batch,)).fetchone()
        if prior:
            snap=Snapshot.model_validate_json(prior[0])
            if state_hash(snap,ctx)!=state: raise RunConflict('Batch snapshot mismatch')
        if c.execute("SELECT 1 FROM allocation_runs WHERE status='APPROVED' AND json_extract(config_json,'$.batch_id')=?",(batch,)).fetchone(): raise RunConflict('Batch already approved')
        lease=setting(c,LOCK_KEY,{})
        if lease and parse_timestamp(lease['until'])>datetime.now(timezone.utc): raise RunConflict('Another allocation run is in progress')
        put_setting(c,LOCK_KEY,{'owner':owner,'until':(datetime.now(timezone.utc)+timedelta(seconds=LEASE_SECONDS)).isoformat()})
    try:
        result=solve(snap,cfg,ctx)
        meta={**cfg.model_dump(),**context_json(ctx),**result.metadata,'matching_version':POLICY_VERSION,
            'objective_version':POLICY_VERSION,'batch_id':batch,'trigger_key':key,'state_hash':state,
            'snapshot_hash':digest(snap.model_dump()),'tie_policy':'J,G,FIFO_LINE,PAIR_LEX',
            'attribute_operators':{k:'gte' for k in sorted(MIN_NUMERIC-{'max_laptop_inches'})},
            'matching_rules':{'max_laptop_inches':'numeric_gte','water_resistance':'ordered_gte','text':'normalized_eq'},
            'catalog_context':json.loads(ctx.catalog_json)}
        meta['config_hash']=digest(meta)
        with db.get_db(write=True) as c:
            lease=setting(c,LOCK_KEY,{})
            if lease.get('owner')!=owner or parse_timestamp(lease['until'])<=datetime.now(timezone.utc): raise RunConflict('Run lease lost')
            if triggered_by=='MANUAL': _admin(c,actor_id)
            else:
                # Do not enforce wall minute again: solve may finish after the scheduled minute.
                if setting(c,'scheduled_algorithm')!=cfg.algorithm or (cfg.algorithm=='C' and setting(c,'g5_scheduled_alpha')!=cfg.alpha) or setting(c,'schedule_local')!=key.split(':',2)[2]:
                    raise RunConflict('Schedule changed while solving')
            current=context_from_connection(c)
            if state_hash(_checked_live_snapshot(c),current)!=state: raise RunConflict('Snapshot changed; run again')
            if c.execute("SELECT 1 FROM allocation_runs WHERE status='APPROVED' AND json_extract(config_json,'$.batch_id')=?",(batch,)).fetchone(): raise RunConflict('Batch already approved')
            found=c.execute("SELECT id FROM allocation_runs WHERE json_extract(config_json,'$.trigger_key')=?",(key,)).fetchone()
            if found: return _get(c,found[0])
            rid=c.execute('INSERT INTO allocation_runs(algorithm,snapshot_json,config_json,metrics_json,triggered_by,created_by) VALUES(?,?,?,?,?,?)',(cfg.algorithm,canonical(snap.model_dump()),canonical(meta),canonical(result.proposal.metrics),triggered_by,actor_id)).lastrowid
            c.executemany('INSERT INTO allocation_lines(run_id,lot_id,request_line_id,quantity) VALUES(?,?,?,?)',[(rid,x.lot_id,x.request_line_id,x.quantity) for x in result.proposal.lines])
            if receipt_key: put_setting(c,receipt_key,rid)
            return _get(c,rid)
    finally:
        _release(owner)


def compare(alpha:float):
    """Read-only benchmark of live snapshot; no approvable rows written."""
    with db.get_db() as c:
        ctx=context_from_connection(c); snap=_checked_live_snapshot(c)
    results=[]
    graph=build_candidate_graph(snap,ctx)
    for algo in 'ABC':
        cfg=validate_config(RunIn(algorithm=algo,alpha=alpha if algo=='C' else None))
        try:
            result=solve(snap,cfg,ctx)
            results.append({'algorithm':algo,'proposal':result.proposal.model_dump(),'metadata':result.metadata,'analysis':describe(snap,result.proposal,graph.unmatched_line_ids)})
        except AllocationError as exc:
            results.append({'algorithm':algo,'error':str(exc)})
    return {'benchmark_only':True,'snapshot':snap.model_dump(),'snapshot_hash':digest(snap.model_dump()),'results':results,'unmatched_line_ids':graph.unmatched_line_ids,'rejected_same_type':[{'lot_id':l,'request_line_id':q,'reason':r.reason,'attribute':r.attribute} for l,q,r in graph.rejected_same_type]}
