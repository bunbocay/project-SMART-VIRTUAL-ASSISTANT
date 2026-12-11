"""Pure candidate G5 engines; no writes, no AI. See G5 ADR rc1."""
from collections import defaultdict, Counter
from dataclasses import dataclass
from fractions import Fraction
from time import monotonic
from math import isfinite
from app.v3.compatibility import (MatchingInputError, MatchingContext, validated_snapshot,
    build_candidate_graph, fifo_key)
from app.v3.contracts import RunIn, Snapshot, Proposal, AllocationLine
from app.v3.metrics import evaluate

class AllocationError(RuntimeError):
    """No approvable result was produced."""

@dataclass(frozen=True)
class EngineResult:
    proposal: Proposal
    metadata: dict


def validate_config(config):
    try:
        cfg = RunIn.model_validate(config.model_dump())
    except (ValueError, TypeError, AttributeError) as exc:
        raise MatchingInputError('Invalid run config') from exc
    if cfg.algorithm == 'C':
        if cfg.alpha is None or not isfinite(cfg.alpha):
            raise MatchingInputError('C requires finite alpha in [0,1]')
    elif cfg.alpha is not None:
        raise MatchingInputError('A/B do not accept alpha')
    return cfg


def _lines(counts):
    return [AllocationLine(lot_id=l, request_line_id=q, quantity=n)
            for (l,q),n in sorted(counts.items()) if n > 0]


def _adj(graph):
    adj = defaultdict(list)
    reverse = defaultdict(list)
    for l,q in graph.edges:
        adj[q].append(l); reverse[l].append(q)
    return adj,reverse


def _a(snap, graph):
    stock = {x.lot_id:x.quantity for x in snap.items}
    adj,_ = _adj(graph)
    out = Counter()
    for d in sorted(snap.requests,key=fifo_key):
        left = d.quantity
        for l in adj[d.request_line_id]:
            n = min(left, stock[l])
            if n: out[l,d.request_line_id] += n; left -= n; stock[l] -= n
            if not left: break
    return _lines(out)


def _b(snap, graph, deadline):
    stock = {x.lot_id:x.quantity for x in snap.items}
    need = {x.request_line_id:x.quantity for x in snap.requests}
    demand = {x.request_line_id:x for x in snap.requests}
    groups = defaultdict(list)
    for x in sorted(snap.requests,key=fifo_key): groups[x.request_id].append(x.request_line_id)
    order = {q:fifo_key(x) for q,x in demand.items()}
    adj,rev = _adj(graph)
    out, received = Counter(),Counter()
    # Residual adjacency maintained incrementally on exhausted nodes.
    available = {q:set(adj[q]) for q in need}
    users = {l:set(rev[l]) for l in stock}
    active = {q for q in need if available[q]}
    ratios = {r:Fraction(0) for r in groups}
    while active:
        if monotonic() >= deadline: raise AllocationError('B_TIME_LIMIT')
        feasible = defaultdict(list)
        for q in active: feasible[demand[q].request_id].append(q)
        def request_key(r):
            lots = set().union(*(available[q] for q in feasible[r]))
            return ratios[r],len(lots),order[groups[r][0]][:2]
        r = min(feasible,key=request_key)
        q = min(feasible[r],key=lambda q:(Fraction(received[q],need[q]),len(available[q]),order[q]))
        l = min(available[q],key=lambda l:(len(users[l])-1,l))
        # Safe bulk step when only one feasible line remains: identical to unit replay.
        n = min(stock[l],need[q]-received[q]) if len(active)==1 else 1
        out[l,q]+=n; received[q]+=n; stock[l]-=n
        ratios[r]+=Fraction(n,need[q]*len(groups[r]))
        if stock[l]==0:
            for other in tuple(users[l]):
                available[other].discard(l)
                if not available[other]: active.discard(other)
            users[l].clear()
        if received[q]==need[q]:
            active.discard(q)
            for other in available[q]: users[other].discard(q)
            available[q].clear()
    return _lines(out)


def _c(snap, graph, alpha, deadline):
    import numpy as np
    import scipy
    from scipy.optimize import milp, Bounds, LinearConstraint
    from scipy.sparse import coo_matrix, csr_matrix
    if not graph.edges:
        return [], dict(solver='HiGHS via SciPy',solver_version=scipy.__version__,solver_status='TRIVIAL',
            mip_gap=0.,objective_bound=0.,solve_stages=0,stage_trace=[])
    qs=sorted(snap.requests,key=fifo_key)
    qids=[q.request_line_id for q in qs]; demand={q.request_line_id:q.quantity for q in qs}
    stock={s.lot_id:s.quantity for s in snap.items}
    groups=defaultdict(list)
    for q in qs: groups[q.request_id].append(q.request_line_id)
    # Variable order: edges, line binary, request binary, line utility, request utility.
    qrank={q:i for i,q in enumerate(qids)}; edges=sorted(graph.edges,key=lambda e:(qrank[e[1]],e[0]))
    m=len(edges); nq=len(qids); nr=len(groups); n=m+2*nq+2*nr
    z={q:m+i for i,q in enumerate(qids)}; Z={r:m+nq+i for i,r in enumerate(groups)}
    t={q:m+nq+nr+i for i,q in enumerate(qids)}; T={r:m+2*nq+nr+i for i,r in enumerate(groups)}
    byq=defaultdict(dict); byl=defaultdict(dict)
    upper=np.ones(n); lower=np.zeros(n); integ=np.zeros(n,dtype=int); integ[:m+nq+nr]=1
    for i,(l,q) in enumerate(edges):
        upper[i]=min(stock[l],demand[q]); byq[q][i]=1.; byl[l][i]=1.
    rows=[]; lo=[]; hi=[]
    def row(d,a=-np.inf,b=np.inf): rows.append(d);lo.append(a);hi.append(b)
    def add(d,k,v): d[k]=d.get(k,0.)+v
    for l,d in byl.items(): row(d,b=stock[l])
    for q in qids:
        y=byq[q]; row(dict(y),b=demand[q]); row(dict(y)|{z[q]:-demand[q]},a=0)
        row(dict(y)|{z[q]:-1},b=demand[q]-1)
        for slope,offset in ((1.6,0),(1.2,.1),(.8,.3),(.4,.6)):
            row({i:-slope/demand[q] for i in y}|{t[q]:1},b=offset)
    for r,lines in groups.items():
        for q in lines: row({Z[r]:1,z[q]:-1},b=0)
        row({Z[r]:1}|{z[q]:-1 for q in lines},a=1-len(lines))
        for slope,offset in ((1.6,0),(1.2,.1),(.8,.3),(.4,.6)):
            d={T[r]:1}
            for q in lines:
                for i in byq[q]: add(d,i,-slope/(demand[q]*len(lines)))
            row(d,b=offset)
    J=np.zeros(n); G=np.zeros(n)
    for i in z.values(): J[i]=alpha/(2*nq)
    for i in Z.values(): J[i]=alpha/(2*nr)
    for i in t.values(): J[i]=(1-alpha)/(2*nq)
    for i in T.values(): J[i]=(1-alpha)/(2*nr)
    for i,(_,q) in enumerate(edges): G[i]=1/(nq*demand[q])
    trace=[]; last=None; primary_bound=None; primary_gap=None
    presolve=True; presolve_recovery=[]
    def solve(c,label):
        nonlocal last,primary_bound,primary_gap,presolve
        rr=[];cc=[];vv=[]
        for k,d in enumerate(rows):
            for i,v in d.items():
                if v: rr.append(k);cc.append(i);vv.append(v)
        mat=coo_matrix((vv,(rr,cc)),shape=(len(rows),n)).tocsc()
        constraints=LinearConstraint(mat,np.array(lo),np.array(hi))
        def attempt():
            remaining=deadline-monotonic()
            if remaining<=0: raise AllocationError('C_TIME_LIMIT at '+label)
            return milp(-c,integrality=integ,bounds=Bounds(lower,upper),
                        constraints=constraints,
                        options={'time_limit':remaining,'mip_rel_gap':0.0,'presolve':presolve})
        result=attempt()
        # A subsequent lexicographic stage retains the preceding feasible solution
        # by construction. HiGHS can nevertheless report infeasible after presolve
        # on the floating-point objective locks. Retry the identical model once,
        # without presolve, within the original deadline. Do not weaken locks or
        # treat a failed/limited solver result as an approvable proposal.
        if result.status==2 and presolve and last is not None:
            presolve=False
            presolve_recovery.append(label)
            result=attempt()
        if result.status!=0 or result.x is None or not np.all(np.isfinite(result.x)):
            raise AllocationError(f'C_SOLVER_STATUS_{result.status} at {label}')
        rounded=np.rint(result.x[:m+nq+nr]);
        if np.max(np.abs(result.x[:len(rounded)]-rounded),initial=0)>1e-6:
            raise AllocationError('C_NONINTEGER')
        last=result.x.copy();last[:len(rounded)]=rounded
        value=float(c@last)
        gap=float(getattr(result,'mip_gap',0.) or 0.)
        bound=-float(getattr(result,'mip_dual_bound',result.fun))
        if not isfinite(gap) or not isfinite(bound): raise AllocationError('C_INVALID_BOUND')
        trace.append({'stage':label,'value':value,'gap':gap,'bound':bound})
        if label=='J': primary_bound=bound;primary_gap=gap
        return value
    def lock(c,value,tol): row({int(i):float(c[i]) for i in np.flatnonzero(c)},a=value-tol)
    j=solve(J,'J'); lock(J,j,1e-8)
    g=solve(G,'G'); lock(G,g,1e-8)
    # Exact lexicographic fixing of integer line totals, then edge amounts.
    for q in qids:
        if not byq[q]: continue
        c=np.zeros(n)
        for i in byq[q]: c[i]=1
        value=float(c@last)
        if value < demand[q]: value=solve(c,f'line:{q}')
        value=round(value); row(byq[q],a=value,b=value)
    fixed_by_q=Counter();fixed_by_l=Counter()
    for i,(l,q) in enumerate(edges):
        c=np.zeros(n);c[i]=1
        # Safe upper bound after earlier edge fixes.
        maxval=min(upper[i],stock[l]-fixed_by_l[l],demand[q]-fixed_by_q[q])
        value=float(last[i])
        if value<maxval: value=solve(c,f'pair:{l}:{q}')
        value=round(value); lower[i]=upper[i]=value
        fixed_by_q[q]+=value;fixed_by_l[l]+=value
    lines=_lines({edge:int(last[i]) for i,edge in enumerate(edges)})
    return lines,dict(solver='HiGHS via SciPy',solver_version=scipy.__version__,solver_status='OPTIMAL',
        mip_gap=primary_gap,objective_bound=primary_bound,primary_objective=j,secondary_objective=g,
        solve_stages=len(trace),stage_trace=trace,objective_tolerance=1e-8,integrality_tolerance=1e-6,
        presolve_recovery_stages=presolve_recovery)


def solve(snapshot:Snapshot,config:RunIn,context:MatchingContext,*,time_limit=30.)->EngineResult:
    if type(time_limit) not in (float,int) or not isfinite(time_limit) or time_limit<=0:
        raise MatchingInputError('Invalid time limit')
    start=monotonic(); cfg=validate_config(config); snap=validated_snapshot(snapshot,context)
    graph=build_candidate_graph(snap,context); deadline=start+time_limit
    if cfg.algorithm=='A': lines=_a(snap,graph); meta={'solver_status':'HEURISTIC'}
    elif cfg.algorithm=='B': lines=_b(snap,graph,deadline);meta={'solver_status':'HEURISTIC'}
    else: lines,meta=_c(snap,graph,cfg.alpha,deadline)
    metrics=evaluate(snap,lines,context,alpha=cfg.alpha)
    if cfg.algorithm=='C' and graph.edges:
        if abs(metrics['J']-meta['primary_objective'])>1e-8+1e-10 or abs(metrics['G']-meta['secondary_objective'])>1e-8+1e-10:
            raise AllocationError('C_OBJECTIVE_RECHECK_FAILED')
    if graph.edges and not lines: raise AllocationError('Unexpected empty allocation')
    elapsed=monotonic()-start
    if elapsed>time_limit: raise AllocationError(cfg.algorithm+'_TIME_LIMIT')
    meta.update(runtime_seconds=elapsed,edge_count=len(graph.edges),reason='no_demand' if not snap.requests else 'no_compatible_edge' if not graph.edges else 'computed')
    return EngineResult(Proposal(algorithm=cfg.algorithm,lines=lines,metrics=metrics),meta)


class AllocationEngine:
    def __init__(self,context:MatchingContext,*,time_limit=30.):
        self.context=context; self.time_limit=time_limit
    def propose(self,snapshot:Snapshot,config:RunIn)->Proposal:
        return solve(snapshot,config,self.context,time_limit=self.time_limit).proposal
