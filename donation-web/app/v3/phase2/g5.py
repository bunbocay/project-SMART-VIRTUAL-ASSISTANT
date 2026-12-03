"""G5 Phase 2 candidate implementation for the RC0 foundation.

No router, database initializer, policy activation or writes. Consumers must
use a single read transaction for capture and a write transaction for recheck
before *any* commitment. All allocations reuse the original V3 engine and
independent strict verifier. This module is not a second allocator.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone, date
from pathlib import Path
from collections import Counter, defaultdict
import json
import sqlite3
from typing import Literal

from pydantic import Field, model_validator
from app.v3.phase2 import CONTRACT_VERSION, SCHEMA_VERSION
from app.v3.contracts import Model, Snapshot, RunIn, Proposal
from app.v3.catalog import BY_ID, validate_attributes, validate_request_requirements, donation_unconfirmed_fields
from app.v3.compatibility import (MatchingContext, MatchingInputError, POLICY_VERSION, VN,
    MIN_NUMERIC, parse_timestamp, build_candidate_graph, validated_snapshot)
from app.v3.allocation_service import (context_from_connection, context_json, canonical, digest,
    state_hash, setting, _scheduled_key)
from app.v3.snapshot import snapshot_from_connection
from app.v3.allocation_engine import solve, validate_config
from app.v3.verification import AllocationVerifier, build_compatibility_graph, parse_vn_date

P = Path(__file__).resolve().parent

class G5Phase2Error(ValueError):
    """Fail-closed integration boundary; caller maps to a controlled error."""

class CapacityRange(Model):
    low: int = Field(ge=1, le=100)
    high: int = Field(ge=1, le=100)
    @model_validator(mode='after')
    def ordered(self):
        if self.low > self.high:
            raise ValueError('Invalid capacity interval')
        return self

class G5Policy(Model):
    """Internal candidate config, NOT a new public DTO or DB setting.

    Must be supplied from reviewed policy by integration owner. No default
    legacy policy or active threshold; False explicitly preserves V3 rule.
    """
    legacy_lot_policy: Literal['GRANDFATHER', 'REVERIFY']
    adult_child_exclusive: bool
    wood_pencil_exclusive: bool
    capacity_ranges: dict[str, CapacityRange] | None = None
    @model_validator(mode='after')
    def ranges(self):
        if self.capacity_ranges is not None:
            if set(self.capacity_ranges) != {'SMALL','MEDIUM','LARGE'}:
                raise ValueError('Exactly three backpack ranges required')
            r = self.capacity_ranges
            if (r['SMALL'].low != 1 or r['LARGE'].high != 100 or
                r['SMALL'].high + 1 != r['MEDIUM'].low or
                r['MEDIUM'].high + 1 != r['LARGE'].low):
                raise ValueError('Ranges must partition existing 1–100 L domain')
        return self

    def checked(self):
        return G5Policy.model_validate(self.model_dump())


def _check_catalog():
    # Compare with the preserved RC0 seed, not a moving in-memory BY_ID only.
    base = {x['id']: x for x in json.loads((P/'baseline_catalog.json').read_text(encoding='utf-8'))}
    if canonical(base) != canonical(BY_ID):
        raise G5Phase2Error('CATALOG_CHANGE_REQUIRES_REVIEW')


def attribute_violations(item_type_id, subtype, attrs, *, supply: bool, policy: G5Policy):
    """Return rule IDs for proposed admission rules after V3 typed validation.

    Recipient may omit optional fields. Minimum capacity is not an exact
    capacity: a demand of SMALL + >=x is feasible iff the interval reaches x.
    No attribute is invented/rewritten. Material stays normalized text equality.
    """
    p = policy.checked()
    validate_attributes(item_type_id, subtype, attrs, supply=supply)
    if not supply:
        validate_request_requirements(item_type_id, subtype, attrs)
    failures = []
    if p.adult_child_exclusive and item_type_id in {
        'T_SHIRT','SHIRT','JACKET','TROUSERS','SHORTS','SKIRT'}:
        if attrs.get('age_group') == 'ADULT' and attrs.get('child_height_cm') is not None:
            failures.append('P2-R03')
        if attrs.get('age_group') == 'CHILD' and attrs.get('size') is not None:
            failures.append('P2-R04')
    if (p.wood_pencil_exclusive and item_type_id == 'PENCIL' and subtype == 'WOOD'
            and attrs.get('lead_size_mm') is not None):
        failures.append('P2-R06')
    if item_type_id == 'BACKPACK' and p.capacity_ranges is not None:
        size, capacity = attrs.get('size'), attrs.get('capacity_l')
        if size is not None and capacity is not None:
            interval = p.capacity_ranges[size]
            if not (interval.low <= capacity <= interval.high if supply else capacity <= interval.high):
                failures.append('P2-R05')
    return tuple(failures)


def _line_snapshot(row):
    # Contract DATA_CONTRACT: canonical fields at the declared line revision.
    # Other fields (e.g. image IDs) are irrelevant to compatibility and ignored.
    return dict(id=row['line_id'], line_order=row['line_order'],
        item_type_id=row['source_type'], subtype=row['source_subtype'],
        quantity=row['declared_quantity'], condition=row['source_condition'],
        attributes=json.loads(row['source_attributes']), expiry_date=row['source_expiry'])


def _source_rows(c):
    return {r['lot_id']: r for r in c.execute('''SELECT l.id lot_id,l.approved_quantity lot_approved,
        l.donation_line_id, d.id line_id,d.donation_id,d.line_order,d.item_type_id source_type,
        d.subtype source_subtype,d.condition source_condition,d.attributes_json source_attributes,
        d.expiry_date source_expiry,d.quantity declared_quantity,d.approved_quantity line_approved,
        f.revision,f.approved_at, l.created_at lot_created,
        (SELECT sum(i.approved_quantity) FROM inventory_lots i WHERE i.donation_line_id=d.id) lot_total
        FROM inventory_lots l JOIN donation_lines d ON d.id=l.donation_line_id
        JOIN donation_forms f ON f.id=d.donation_id''')}


def _count_proof(c, row, as_of):
    counts = c.execute('''SELECT * FROM p2_intake_counts
        WHERE donation_id=? AND donation_line_id=? AND revision=?''',
        (row['donation_id'],row['line_id'],row['revision'])).fetchall()
    if len(counts) != 1:
        return None, 'COUNT_REQUIRED'
    count = counts[0]
    declared = _line_snapshot(row)
    actual = json.loads(count['line_snapshot_json'])
    if (not isinstance(actual, dict) or any(k not in actual for k in declared)
        or canonical({k:actual[k] for k in declared}) != canonical(declared)
        or count['item_type_id'] != declared['item_type_id'] or count['subtype'] != declared['subtype']
        or count['declared_quantity'] != declared['quantity']):
        return None, 'COUNT_SOURCE_MISMATCH'
    if not (0 < row['lot_approved'] <= row['lot_total'] == row['line_approved'] <= count['counted_quantity'] <= declared['quantity']):
        return None, 'COUNT_QUANTITY_MISMATCH'
    if not (parse_timestamp(count['received_at']) <= parse_timestamp(count['recorded_at'])
            <= parse_timestamp(row['approved_at']) <= parse_timestamp(as_of)):
        return None, 'COUNT_TIME_MISMATCH'
    # Historical actor may be inactive now, but role is immutable in V3.
    actor = c.execute('SELECT role FROM users WHERE id=?',(count['checked_by'],)).fetchone()
    if not actor or actor[0] != 'ADMIN':
        return None, 'COUNT_ACTOR_MISMATCH'
    return dict(count_id=count['id'], revision=count['revision'], count_digest=digest(dict(count))), None


@dataclass(frozen=True)
class Capture:
    """Immutable serialized capture prevents mutable-model aliasing across runs."""
    snapshot_json: str
    context: MatchingContext
    evidence_json: str
    stamp: str
    snapshot_hash: str
    @property
    def snapshot(self):
        return Snapshot.model_validate_json(self.snapshot_json)
    @property
    def evidence(self):
        return json.loads(self.evidence_json)


def capture(c: sqlite3.Connection, policy: G5Policy, *, prepared_test: bool = False) -> Capture:
    """Read one transaction on V4. PREPARED is explicitly test-only.

    Reject invalid demand (do not silently change fairness denominator or quota).
    Exclude uncounted/unsafe/ineligible free lots with internal diagnostic evidence.
    REVERIFY excludes legacy free stock until a separately approved recheck
    mechanism exists; existing commitments are untouched.
    """
    if not c.in_transaction or c.row_factory is not sqlite3.Row:
        raise G5Phase2Error('TRANSACTION_AND_ROW_FACTORY_REQUIRED')
    policy = policy.checked()
    _check_catalog()
    if c.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_VERSION:
        raise G5Phase2Error('PHASE2_SCHEMA_REQUIRED')
    meta = c.execute('SELECT * FROM p2_meta WHERE id=1').fetchone()
    if not meta or meta['contract_version'] != CONTRACT_VERSION:
        raise G5Phase2Error('PHASE2_CONTRACT_MISMATCH')
    if prepared_test:
        if meta['state'] != 'PREPARED' or meta['legacy_lot_policy'] is not None:
            raise G5Phase2Error('PREPARED_TEST_ONLY')
    elif meta['state'] != 'ACTIVE' or meta['legacy_lot_policy'] != policy.legacy_lot_policy:
        raise G5Phase2Error('PHASE2_NOT_ACTIVE_OR_POLICY_MISMATCH')
    ctx = context_from_connection(c)
    raw = validated_snapshot(snapshot_from_connection(c), ctx)
    rows = _source_rows(c)
    legacy = {r['lot_id']: r['captured_at'] for r in c.execute('SELECT * FROM p2_legacy_lots')}
    admitted, excluded, provenance = [], [], []
    for lot in raw.items:
        row = rows[lot.lot_id]
        reason = None; proof = None
        if lot.lot_id in legacy:
            if policy.legacy_lot_policy == 'REVERIFY':
                reason = 'LEGACY_REVERIFY_REQUIRED'
            else:
                proof = {'legacy_captured_at':legacy[lot.lot_id], 'revision':row['revision']}
                # Reject newly fabricated legacy provenance after migration cutoff.
                if parse_timestamp(row['lot_created']) > parse_timestamp(legacy[lot.lot_id]) or parse_timestamp(legacy[lot.lot_id]) > parse_timestamp(meta['prepared_at']):
                    reason = 'LEGACY_PROVENANCE_INVALID'
        else:
            proof, reason = _count_proof(c,row,raw.as_of)
        if not reason and (lot.item_type_id != row['source_type'] or lot.subtype != row['source_subtype']
                or canonical(lot.attributes) != canonical(json.loads(row['source_attributes']))
                or lot.condition != row['source_condition'] or lot.expiry_date != row['source_expiry']):
            reason = 'LOT_SOURCE_MISMATCH'
        if not reason:
            errors = attribute_violations(lot.item_type_id,lot.subtype,lot.attributes,supply=True,policy=policy)
            if errors:
                reason = 'ATTRIBUTE_RULE:' + ','.join(errors)
            elif donation_unconfirmed_fields(lot.item_type_id,lot.attributes):
                reason = 'SAFETY_UNCONFIRMED'
            elif lot.item_type_id not in ctx.active_item_ids:
                reason = 'INACTIVE_TYPE'
            elif lot.expiry_date is not None:
                days = (date.fromisoformat(lot.expiry_date)-parse_timestamp(raw.as_of).astimezone(VN).date()).days
                if days < 0 or (BY_ID[lot.item_type_id]['category'] in ('PACKAGED_FOOD','BEVERAGE') and days < ctx.min_expiry_days):
                    reason = 'EXPIRY_INELIGIBLE'
        if reason:
            excluded.append(dict(lot_id=lot.lot_id,item_type_id=lot.item_type_id,quantity=lot.quantity,reason=reason))
        else:
            admitted.append(lot)
            provenance.append(dict(lot_id=lot.lot_id,**proof))
    for d in raw.requests:
        errors = attribute_violations(d.item_type_id,d.subtype,d.requirements,supply=False,policy=policy)
        if errors:
            raise G5Phase2Error(f'DEMAND_REQUIRES_REVIEW:{d.request_line_id}:{",".join(errors)}')
    snap = Snapshot(as_of=raw.as_of,items=admitted,requests=raw.requests)
    evidence = dict(contract_version=CONTRACT_VERSION, mode='PREPARED_TEST' if prepared_test else 'ACTIVE',
        policy=policy.model_dump(), context=context_json(ctx), raw_state_hash=state_hash(raw,ctx),
        state_hash=state_hash(snap,ctx), excluded=excluded, provenance=provenance)
    return Capture(canonical(snap.model_dump()),ctx,canonical(evidence),digest(evidence),digest(snap.model_dump()))


def _assert_capture(captured):
    e = captured.evidence; s = captured.snapshot; ctx=captured.context
    if (captured.snapshot_hash != digest(s.model_dump()) or captured.stamp != digest(e) or e['state_hash'] != state_hash(s,ctx)
        or e['context'] != context_json(ctx) or e['contract_version'] != CONTRACT_VERSION):
        raise G5Phase2Error('CAPTURE_CORRUPT')
    _check_catalog()
    return s,ctx


def graph_evidence(snapshot, context, proposal=None):
    """Internal graph evidence for G6 (not owner API response or reason verdict).

    Cross-account IDs must be removed by G6. Competition needs actual evidence;
    merely having edges is not proof. No claims of receipt from a proposal.
    """
    graph = build_candidate_graph(snapshot,context)
    # Compare with independent G6 implementation, not another engine call.
    lots_for_line,_ = build_compatibility_graph(snapshot,parse_vn_date(snapshot.as_of),
        min_expiry_days=context.min_expiry_days,active_item_types=context.active_item_ids)
    other = {(lot,line) for line,lots in lots_for_line.items() for lot in lots}
    if other != set(graph.edges):
        raise G5Phase2Error('INDEPENDENT_GRAPH_MISMATCH')
    lots={x.lot_id:x for x in snapshot.items}; demands={x.request_line_id:x for x in snapshot.requests}
    allocations=Counter(); per_lot=Counter(); per_line=Counter()
    if proposal is not None:
        AllocationVerifier(min_expiry_days=context.min_expiry_days).verify_with_config(
            snapshot,proposal,active_item_types=context.active_item_ids)
        for x in proposal.lines:
            allocations[x.lot_id,x.request_line_id]+=x.quantity
            per_lot[x.lot_id]+=x.quantity; per_line[x.request_line_id]+=x.quantity
    adj=defaultdict(list); rev=defaultdict(list)
    for l,q in graph.edges: adj[q].append(l); rev[l].append(q)
    supply_type=Counter(); demand_type=Counter()
    for l in lots.values(): supply_type[l.item_type_id]+=l.quantity
    for q in demands.values(): demand_type[q.item_type_id]+=q.quantity
    return dict(source='RUN_SNAPSHOT',as_of=snapshot.as_of,proposal_only=True,
        edges=[list(x) for x in graph.edges],
        rejected_same_type=[dict(lot_id=l,request_line_id=q,reason=r.reason,attribute=r.attribute) for l,q,r in graph.rejected_same_type],
        demand_lines=[dict(request_line_id=q,item_type_id=d.item_type_id,open_demand=d.quantity,
            available_supply=supply_type[d.item_type_id],eligible_edges=len(adj[q]),
            proposed=per_line[q],unmet=d.quantity-per_line[q],
            competing_lines=len({other_q for l in adj[q] for other_q in rev[l] if other_q!=q}),
            competed_units=sum(per_lot[l]-allocations[l,q] for l in adj[q])) for q,d in sorted(demands.items())],
        supply_lots=[dict(lot_id=l,item_type_id=x.item_type_id,available_supply=x.quantity,
            open_demand=demand_type[x.item_type_id],eligible_edges=len(rev[l]),
            proposed=per_lot[l],surplus=x.quantity-per_lot[l]) for l,x in sorted(lots.items())])


def verified_engine_result(snapshot, context, config, result, *, phase2_stamp=None,
                           schedule_key=None):
    """Assemble real solver metadata, then independently verify it.

    Shared for offline tests/benchmark and the later G5 integration hook. No
    invented trace or timing; the caller must use actual engine result and
    obtain schedule_key from the trusted scheduled slot/receipt mechanism.
    """
    s,ctx=snapshot,context
    cfg=validate_config(config)
    state=state_hash(s,ctx); batch='g5:'+state
    metadata={**cfg.model_dump(),**context_json(ctx),**result.metadata,
        'matching_version':POLICY_VERSION,'objective_version':POLICY_VERSION,
        'batch_id':batch,'trigger_key':schedule_key if schedule_key is not None else 'manual:'+digest([batch,cfg.algorithm,cfg.alpha]),
        'state_hash':state,'snapshot_hash':digest(s.model_dump()),'tie_policy':'J,G,FIFO_LINE,PAIR_LEX',
        'attribute_operators':{k:'gte' for k in sorted(MIN_NUMERIC-{'max_laptop_inches'})},
        'matching_rules':{'max_laptop_inches':'numeric_gte','water_resistance':'ordered_gte','text':'normalized_eq'},
        'catalog_context':json.loads(ctx.catalog_json)}
    if phase2_stamp is not None:
        metadata['phase2_stamp']=phase2_stamp
    metadata['config_hash']=digest(metadata)
    verified=AllocationVerifier(min_expiry_days=ctx.min_expiry_days).verify_strict(s,result.proposal,metadata,
        active_policy_version=POLICY_VERSION,active_item_types=ctx.active_item_ids,
        triggered_by='SCHEDULED' if schedule_key is not None else 'MANUAL')
    return dict(benchmark_only=True,proposal=result.proposal.model_dump(),metadata=metadata,
        verification_level=verified.verification_level,graph=graph_evidence(s,ctx,result.proposal))


def solve_candidate(captured: Capture, config: RunIn, *, time_limit=30.):
    """Real V3 solver and strict verifier; return only a reviewable candidate.

    No insert into allocation_runs; no token, commitment or stock mutation.
    The real run service owns lease, schedule receipt and commit/recheck.
    """
    s,ctx = _assert_capture(captured)
    cfg=validate_config(config); result=solve(s,cfg,ctx,time_limit=time_limit)
    return verified_engine_result(s,ctx,cfg,result,phase2_stamp=captured.stamp)


def recheck_candidate(c, original: Capture, policy: G5Policy, *, prepared_test=False):
    """Require unchanged state, provenance, policy, day under caller's lock.

    This is a guard, not approval; G6 must still verify persisted metadata,
    role, current balances, batch exclusivity and write commitments atomically.
    """
    _assert_capture(original)
    current=capture(c,policy,prepared_test=prepared_test)
    if current.stamp!=original.stamp:
        raise G5Phase2Error('PHASE2_STALE_CAPTURE')
    return current


def scheduled_candidate_config(c, now: datetime):
    """Validate slot/config for a future integration; no automatic writes.

    V3 scheduler/create_run continue to own persisted receipt and lease.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise G5Phase2Error('TIMEZONE_REQUIRED')
    context_from_connection(c)
    if now.astimezone(VN).strftime('%H:%M') != setting(c,'schedule_local'):
        return None
    algo=setting(c,'scheduled_algorithm')
    if algo not in ('A','B','C'):
        return None
    cfg=validate_config(RunIn(algorithm=algo,alpha=setting(c,'g5_scheduled_alpha') if algo=='C' else None))
    return cfg,_scheduled_key(c,cfg,now)


def verify_persisted_candidate(c, snapshot: Snapshot, proposal: Proposal, config: dict,
                               policy: G5Policy, *, triggered_by: str):
    """G6 integration hook, BEFORE approval, on the same BEGIN IMMEDIATE connection.

    ACTIVE only; rejects all pre-cutover proposals without a Phase 2 stamp.
    Caller still owns actor, schedule receipt, batch, authorization and writes.
    Never use the PREPARED benchmark output as a persisted proposal.
    """
    current = capture(c,policy)
    if (config.get('phase2_stamp') != current.stamp or
            state_hash(snapshot,current.context) != current.evidence['state_hash']):
        raise G5Phase2Error('PHASE2_STALE_OR_UNSTAMPED_RUN')
    return AllocationVerifier(min_expiry_days=current.context.min_expiry_days).verify_strict(
        snapshot,proposal,config,active_policy_version=POLICY_VERSION,
        active_item_types=current.context.active_item_ids,triggered_by=triggered_by)
