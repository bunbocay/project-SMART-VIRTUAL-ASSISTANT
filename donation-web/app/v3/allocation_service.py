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

def _live_inputs(c, phase2_policy_loader=None):
    """Single producer seam. Only a trusted server-side loader may opt into V4.

    The integration owner must verify the signed policy before returning it.
    No default, client-controlled policy, activation, or schema change here.
    """
    version=c.execute('PRAGMA user_version').fetchone()[0]
    if version==3 and phase2_policy_loader is None:
        ctx=context_from_connection(c)
        return ctx,_checked_live_snapshot(c),None
    from app.v3.phase2 import CONTRACT_VERSION,SCHEMA_VERSION
    if version!=SCHEMA_VERSION or phase2_policy_loader is None:
        raise PolicyNotActive('Phase 2 requires an approved server policy loader and ACTIVE V4')
    from app.v3.phase2.g5 import G5Policy,G5Phase2Error,capture
    meta=c.execute('SELECT state,contract_version FROM p2_meta WHERE id=1').fetchone()
    if not meta or meta['state']!='ACTIVE' or meta['contract_version']!=CONTRACT_VERSION:
        raise PolicyNotActive('Phase 2 requires ACTIVE V4 and matching contract')
    policy=phase2_policy_loader(c)
    if not isinstance(policy,G5Policy):
        raise PolicyNotActive('No reviewed G5 policy supplied')
    try:
        captured=capture(c,policy)
    except G5Phase2Error as exc:
        raise RunConflict(str(exc)) from exc
    return captured.context,captured.snapshot,captured


def _checked_reuse(c,run_id,captured,*,scheduled_receipt=False):
    """Do not silently reuse pre-cutover or different-policy proposals.

    Collision resolution is intentionally left to the reviewed cutover policy.
    Historical records/receipts are never modified here.
    """
    run=_get(c,run_id)
    if captured is not None:
        from app.v3.verification import AllocationVerifier,VerificationError
        row=c.execute('SELECT snapshot_json,config_json,triggered_by FROM allocation_runs WHERE id=?',(run_id,)).fetchone()
        config=json.loads(row['config_json'])
        # A terminal stamped receipt is historical, not a new approvable proposal.
        # Do not reinterpret it using the current eligibility or rewrite history.
        if scheduled_receipt and run.status!='PROPOSED' and config.get('phase2_stamp'):
            return run
        snap=Snapshot.model_validate_json(row['snapshot_json'])
        if config.get('phase2_stamp')!=captured.stamp or state_hash(snap,captured.context)!=captured.evidence['state_hash']:
            raise RunConflict('Phase 2 run collision: stale or unstamped; reviewed cutover required')
        try:
            AllocationVerifier(min_expiry_days=captured.context.min_expiry_days).verify_strict(
                snap,run.proposal,config,active_policy_version=POLICY_VERSION,
                active_item_types=captured.context.active_item_ids,triggered_by=row['triggered_by'])
        except VerificationError as exc:
            raise RunConflict('Existing Phase 2 proposal failed verification') from exc
    return run


def read_allocation_snapshot(*,phase2_policy_loader=None):
    """Future ACTIVE route hook; the integrator supplies the same trusted loader."""
    with db.get_db() as c:
        return _live_inputs(c,phase2_policy_loader)[1]


def create_run(config:RunIn,*,actor_id:int|None,triggered_by='MANUAL',now=None,phase2_policy_loader=None):
    """Claim a DB lease shared by manual/schedule; recheck state before atomic insert.
    Same state+algorithm+alpha is idempotent. Alternative algorithms share batch_id.
    Scheduled slot is at most once even after restart. Only trusted scheduler can call scheduled.
    """
    cfg=validate_config(config); owner=uuid.uuid4().hex
    if triggered_by not in ('MANUAL','SCHEDULED'): raise ValueError('Invalid trigger')
    if now is None: now=datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None: raise ValueError('Timezone-aware now required')
    with db.get_db(write=True) as c:
        if triggered_by=='MANUAL': _admin(c,actor_id)
        elif actor_id is not None: raise RunConflict('Scheduled run has no user actor')
        ctx,snap,captured=_live_inputs(c,phase2_policy_loader); state=state_hash(snap,ctx)
        batch='g5:'+state
        key=(_scheduled_key(c,cfg,now) if triggered_by=='SCHEDULED' else 'manual:'+digest([batch,cfg.algorithm,cfg.alpha]))
        receipt_key='g5_receipt:'+key if triggered_by=='SCHEDULED' else None
        if receipt_key:
            receipt=setting(c,receipt_key)
            if receipt is not None: return _checked_reuse(c,receipt,captured,scheduled_receipt=True)
        existing=c.execute("SELECT id FROM allocation_runs WHERE json_extract(config_json,'$.trigger_key')=? ORDER BY id LIMIT 1",(key,)).fetchone()
        if existing: return _checked_reuse(c,existing[0],captured)
        same=c.execute("SELECT id FROM allocation_runs WHERE json_extract(config_json,'$.batch_id')=? AND algorithm=? AND json_extract(config_json,'$.alpha') IS ? ORDER BY id LIMIT 1",(batch,cfg.algorithm,cfg.alpha)).fetchone()
        if same:
            run=_checked_reuse(c,same[0],captured)
            if receipt_key: put_setting(c,receipt_key,same[0])
            return run
        # Share exact snapshot across alternatives on unchanged state, not a freshly timestamped copy.
        prior=c.execute("SELECT snapshot_json,id FROM allocation_runs WHERE json_extract(config_json,'$.batch_id')=? ORDER BY id LIMIT 1",(batch,)).fetchone()
        if prior:
            if captured is not None: _checked_reuse(c,prior[1],captured)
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
        if captured is not None:
            from app.v3.phase2.g5 import verified_engine_result,G5Phase2Error
            from app.v3.verification import VerificationError
            try:
                checked=verified_engine_result(snap,ctx,cfg,result,phase2_stamp=captured.stamp,
                    schedule_key=key if triggered_by=='SCHEDULED' else None)
            except (VerificationError,G5Phase2Error) as exc:
                raise RunConflict('Phase 2 solver result failed independent verification') from exc
            meta=checked['metadata']
        with db.get_db(write=True) as c:
            lease=setting(c,LOCK_KEY,{})
            if lease.get('owner')!=owner or parse_timestamp(lease['until'])<=datetime.now(timezone.utc): raise RunConflict('Run lease lost')
            if triggered_by=='MANUAL': _admin(c,actor_id)
            else:
                # Do not enforce wall minute again: solve may finish after the scheduled minute.
                if setting(c,'scheduled_algorithm')!=cfg.algorithm or (cfg.algorithm=='C' and setting(c,'g5_scheduled_alpha')!=cfg.alpha) or setting(c,'schedule_local')!=key.split(':',2)[2]:
                    raise RunConflict('Schedule changed while solving')
            current,live,current_capture=_live_inputs(c,phase2_policy_loader)
            if state_hash(live,current)!=state: raise RunConflict('Snapshot changed; run again')
            if captured is not None and (current_capture is None or current_capture.stamp!=captured.stamp):
                raise RunConflict('Phase 2 snapshot/provenance/policy changed; run again')
            if c.execute("SELECT 1 FROM allocation_runs WHERE status='APPROVED' AND json_extract(config_json,'$.batch_id')=?",(batch,)).fetchone(): raise RunConflict('Batch already approved')
            found=c.execute("SELECT id FROM allocation_runs WHERE json_extract(config_json,'$.trigger_key')=?",(key,)).fetchone()
            if found: return _checked_reuse(c,found[0],captured)
            rid=c.execute('INSERT INTO allocation_runs(algorithm,snapshot_json,config_json,metrics_json,triggered_by,created_by) VALUES(?,?,?,?,?,?)',(cfg.algorithm,canonical(snap.model_dump()),canonical(meta),canonical(result.proposal.metrics),triggered_by,actor_id)).lastrowid
            c.executemany('INSERT INTO allocation_lines(run_id,lot_id,request_line_id,quantity) VALUES(?,?,?,?)',[(rid,x.lot_id,x.request_line_id,x.quantity) for x in result.proposal.lines])
            if receipt_key: put_setting(c,receipt_key,rid)
            return _get(c,rid)
    finally:
        _release(owner)


def compare(alpha:float,*,phase2_policy_loader=None):
    """Read-only benchmark of live snapshot; no approvable rows written."""
    with db.get_db() as c:
        ctx,snap,captured=_live_inputs(c,phase2_policy_loader)
    results=[]
    graph=build_candidate_graph(snap,ctx)
    for algo in 'ABC':
        cfg=validate_config(RunIn(algorithm=algo,alpha=alpha if algo=='C' else None))
        try:
            result=solve(snap,cfg,ctx)
            metadata=result.metadata
            if captured is not None:
                from app.v3.phase2.g5 import verified_engine_result,G5Phase2Error
                from app.v3.verification import VerificationError
                try:
                    checked=verified_engine_result(snap,ctx,cfg,result,phase2_stamp=captured.stamp)
                except (VerificationError,G5Phase2Error) as exc:
                    raise AllocationError('Phase 2 solver result failed independent verification') from exc
                metadata=checked['metadata']
            results.append({'algorithm':algo,'proposal':result.proposal.model_dump(),'metadata':metadata,'analysis':describe(snap,result.proposal,graph.unmatched_line_ids)})
        except AllocationError as exc:
            results.append({'algorithm':algo,'error':str(exc)})
    return {'benchmark_only':True,'snapshot':snap.model_dump(),'snapshot_hash':digest(snap.model_dump()),'results':results,'unmatched_line_ids':graph.unmatched_line_ids,'rejected_same_type':[{'lot_id':l,'request_line_id':q,'reason':r.reason,'attribute':r.attribute} for l,q,r in graph.rejected_same_type]}
