import itertools,random
from fractions import Fraction
import pytest
from app.v3.contracts import Snapshot,Supply,Demand,RunIn,AllocationLine
from app.v3.compatibility import seed_context,build_candidate_graph,match_pair,suggest_name,MatchingInputError
from app.v3.metrics import evaluate,utility
from app.v3.allocation_engine import solve,AllocationError

NOW='2026-11-25T11:00:00+00:00'
CTX=seed_context(min_expiry_days=7)

def supply(id=1,qty=4,**kw):
    return Supply(**(dict(lot_id=id,item_type_id='NOTEBOOK',subtype='GRID',attributes={},condition='GOOD',expiry_date=None,quantity=qty)|kw))
def demand(id=1,qty=4,**kw):
    return Demand(**(dict(request_id=id,request_line_id=id,line_order=1,approved_at='2026-11-25T01:00:00Z',item_type_id='NOTEBOOK',subtype=None,requirements={},min_condition='USABLE',quantity=qty)|kw))
def snap(items=None,requests=None):
    return Snapshot(as_of=NOW,items=items if items is not None else [supply()],requests=requests if requests is not None else [demand(),demand(2)])
def run(s,a,alpha=None,ctx=CTX): return solve(s,RunIn(algorithm=a,alpha=alpha),ctx)
def quantities(p): return {(x.lot_id,x.request_line_id):x.quantity for x in p.lines}

@pytest.mark.parametrize('a,alpha,expected',[('A',None,{(1,1):4}),('B',None,{(1,1):2,(1,2):2}),('C',0.,{(1,1):2,(1,2):2}),('C',.2,{(1,1):2,(1,2):2}),('C',2/7,{(1,1):4}),('C',.5,{(1,1):4}),('C',1.,{(1,1):4})])
def test_shortage(a,alpha,expected):
    r=run(snap(),a,alpha);assert quantities(r.proposal)==expected
    assert r.proposal.metrics['G']==.5
    assert r.proposal.metrics['E']==(.5 if expected=={(1,1):4} else 0)
    assert r.proposal.metrics['F']==(.5 if expected=={(1,1):4} else .7)

@pytest.mark.parametrize('a,alpha,expected',[('A',None,{(1,1):1}),('B',None,{(1,2):1,(2,1):1}),('C',.5,{(1,2):1,(2,1):1})])
def test_scarce_good(a,alpha,expected):
    s=snap([supply(1,1),supply(2,1,condition='USABLE')],[demand(1,1),demand(2,1,min_condition='GOOD')]);assert quantities(run(s,a,alpha).proposal)==expected

@pytest.mark.parametrize('a,alpha',[('A',None),('B',None),('C',.5)])
def test_multi_line_no_combo(a,alpha):
    s=snap([supply(1,2)],[demand(1,2),demand(2,1,request_id=1,line_order=2,item_type_id='BACKPACK')]);p=run(s,a,alpha).proposal
    assert quantities(p)=={(1,1):2};assert p.metrics['E']==.25;assert p.metrics['F']==.6
    assert p.metrics['G']==.5

@pytest.mark.parametrize('a,alpha',[('A',None),('B',None),('C',.5)])
def test_empty(a,alpha):
    for s in (snap([],[]),snap([], [demand()]),snap([supply()],[]),snap([supply()], [demand(item_type_id='ERASER')])):
        r=run(s,a,alpha);assert not r.proposal.lines;assert all(v==0 for k,v in r.proposal.metrics.items() if k!='unmatched_line_count')

@pytest.mark.parametrize('a,alpha',[('A',None),('B',None),('C',.5)])
def test_large_quantity_and_permutation(a,alpha):
    s=snap([supply(1,1000),supply(2,1000)],[demand(1,500),demand(2,500)]);before=s.model_dump()
    r=run(s,a,alpha); t=snap(list(reversed(s.items)),list(reversed(s.requests)))
    assert r.proposal==run(t,a,alpha).proposal;assert r.proposal.metrics['E']==1;assert s.model_dump()==before

@pytest.mark.parametrize('a,alpha',[('A',.5),('B',0.),('C',None)])
def test_config_mismatch(a,alpha):
    with pytest.raises(MatchingInputError):run(snap(),a,alpha)

def test_fifo_timezone():
    s=snap([supply(1,1)],[demand(2,1,approved_at='2026-11-25T08:00:00+07:00'),demand(1,1,approved_at='2026-11-25T01:00:00Z')]);assert quantities(run(s,'A').proposal)=={(1,1):1}

def test_matching():
    s=supply(item_type_id='BACKPACK',subtype='LAPTOP',attributes={'water_resistance':'WATERPROOF','max_laptop_inches':'15.6','laptop_compartment':'YES'})
    d=demand(item_type_id='BACKPACK',requirements={'water_resistance':'RESISTANT','max_laptop_inches':'14'})
    assert match_pair(s,d,as_of=NOW,context=CTX).compatible
    for attrs,reason in [({},'UNKNOWN_ATTRIBUTE'),({'water_resistance':'NONE','max_laptop_inches':'15.6'},'ATTRIBUTE_MISMATCH'),({'straps_intact':'NO'},'UNSAFE')]:
        assert match_pair(s.model_copy(update={'attributes':attrs}),d,as_of=NOW,context=CTX).reason==reason
    assert match_pair(s,d,as_of=NOW,context=seed_context(min_expiry_days=7,active_item_ids=[])).reason=='INACTIVE_TYPE'

def test_food():
    s=supply(item_type_id='WATER',subtype='GENERAL',attributes={'volume_ml':'500','sealed':'YES'},expiry_date='2026-12-02')
    d=demand(item_type_id='WATER',requirements={'volume_ml':'500'})
    assert match_pair(s,d,as_of=NOW,context=CTX).compatible
    assert match_pair(s.model_copy(update={'expiry_date':'2026-12-01'}),d,as_of=NOW,context=CTX).reason=='EXPIRY_TOO_SOON'
    assert match_pair(s.model_copy(update={'attributes':{'volume_ml':'500','sealed':'NO'}}),d,as_of=NOW,context=CTX).reason=='UNSAFE'

def test_alias():
    assert suggest_name('  TẬP VỞ  ',CTX).item_type_id=='NOTEBOOK'
    assert suggest_name('balo quân đội',CTX).item_type_id is None
    assert suggest_name('',CTX).reason=='EMPTY_QUERY'

def test_invalid_snapshot():
    for reqs in ([demand(approved_at='2026-11-25')],[demand(approved_at='2027-01-01T00:00:00Z')],[demand(),demand(2,request_id=1)], [demand(requirements={'pages':None})]):
        with pytest.raises(MatchingInputError): run(snap(requests=reqs),'A')
    with pytest.raises(MatchingInputError):run(snap([supply(attributes={'pages':1,'blank_pages':2})]),'A')

def test_evaluate_rejects_bad_lines():
    for lines in ([AllocationLine(lot_id=1,request_line_id=1,quantity=5)], [AllocationLine(lot_id=2,request_line_id=1,quantity=1)], [AllocationLine(lot_id=1,request_line_id=1,quantity=1)]*2):
        with pytest.raises(MatchingInputError): evaluate(snap(),lines,CTX)

def test_c_timeout_is_error():
    with pytest.raises(AllocationError):solve(snap(),RunIn(algorithm='C',alpha=.5),CTX,time_limit=1e-9)

# Independent tiny exact oracle: no solver and no engine metric function.
def oracle(s,alpha):
    edges=build_candidate_graph(s,CTX).edges
    stocks={l.lot_id:l.quantity for l in s.items}; needs={q.request_line_id:q.quantity for q in s.requests}
    groups={r:[q.request_line_id for q in s.requests if q.request_id==r] for r in {q.request_id for q in s.requests}}
    fifo=[q.request_line_id for q in sorted(s.requests,key=lambda q:(q.approved_at,q.request_id,q.line_order,q.request_line_id))]
    edgeorder=sorted(edges,key=lambda e:(fifo.index(e[1]),e[0]))
    def avg(seq): return sum(seq,Fraction(0))/len(seq) if seq else Fraction(0)
    def u(r):
        # Interpolation independent of the engine's min-affine implementation.
        k=min(int(4*r),3); vals=[Fraction(0),Fraction(2,5),Fraction(7,10),Fraction(9,10),Fraction(1)]
        return vals[k]+(4*r-k)*(vals[k+1]-vals[k])
    best=None; winner=None
    for vector in itertools.product(*(range(min(stocks[l],needs[q])+1) for l,q in edgeorder)):
        used={l:0 for l in stocks};y={q:0 for q in needs}
        for (l,q),v in zip(edgeorder,vector):used[l]+=v;y[q]+=v
        if any(used[l]>stocks[l] for l in stocks) or any(y[q]>needs[q] for q in needs):continue
        r={q:Fraction(y[q],needs[q]) for q in needs};rr=[avg([r[q] for q in qs]) for qs in groups.values()]
        e=(avg([int(x==1) for x in r.values()])+avg([int(x==1) for x in rr]))/2
        f=(avg([u(x) for x in r.values()])+avg([u(x) for x in rr]))/2
        k=(alpha*e+(1-alpha)*f,avg(list(r.values())),tuple(y[q] for q in fifo),vector)
        if best is None or k>best:best=k;winner={e:v for e,v in zip(edgeorder,vector) if v}
    return best,winner

@pytest.mark.parametrize('seed',range(12))
def test_c_tiny_oracle(seed):
    rng=random.Random(seed); s=snap([supply(i+1,rng.randint(1,3),condition=rng.choice(['GOOD','USABLE'])) for i in range(2)], [demand(i+1,rng.randint(1,3),min_condition=rng.choice(['GOOD','USABLE']),request_id=1 if seed%2 else i+1,line_order=i+1 if seed%2 else 1) for i in range(2)])
    for a in [0,.25,.5,.75,1]:
        r=run(s,'C',a); expected,lines=oracle(s,Fraction(str(a)))
        assert r.proposal.metrics['J']==pytest.approx(float(expected[0]),abs=1e-8)
        assert quantities(r.proposal)==lines

@pytest.mark.parametrize('seed',range(12))
def test_b_independent_unit_replay(seed):
    rng=random.Random(100+seed)
    s=snap([supply(i+1,rng.randint(1,6),condition=rng.choice(['GOOD','USABLE'])) for i in range(3)],
           [demand(i+1,rng.randint(1,5),min_condition=rng.choice(['GOOD','USABLE']),request_id=i//2+1,line_order=i%2+1) for i in range(4)])
    edges=build_candidate_graph(s,CTX).edges;stock={x.lot_id:x.quantity for x in s.items};need={x.request_line_id:x.quantity for x in s.requests}
    from collections import Counter
    got=Counter();out=Counter();groups={r:[q.request_line_id for q in s.requests if q.request_id==r] for r in {q.request_id for q in s.requests}}
    byid={x.request_line_id:x for x in s.requests}
    while True:
        # Recompute all residual edges from scratch, independent of optimized engine counters.
        residual={(l,q) for l,q in edges if stock[l]>0 and got[q]<need[q]}
        if not residual:break
        active={q for l,q in residual}
        def rk(r):
            return (sum((Fraction(got[q],need[q]) for q in groups[r]),Fraction(0))/len(groups[r]),len({l for l,q in residual if q in groups[r]}),r)
        r=min({byid[q].request_id for q in active},key=rk)
        q=min(active.intersection(groups[r]),key=lambda q:(Fraction(got[q],need[q]),sum(1 for _,k in residual if k==q),byid[q].line_order,q))
        l=min([l for l,k in residual if k==q],key=lambda l:(sum(1 for k,j in residual if k==l and j!=q),l))
        stock[l]-=1;got[q]+=1;out[l,q]+=1
    assert quantities(run(s,'B').proposal)==dict(out)

def test_text_nfc_and_no_cross_type():
    s=supply(item_type_id='TEXTBOOK',subtype='GENERAL',attributes={'title':'  TOÁN  1 '})
    d=demand(item_type_id='TEXTBOOK',requirements={'title':'toa\u0301n 1'})
    assert match_pair(s,d,as_of=NOW,context=CTX).compatible
    assert not match_pair(s,d.model_copy(update={'item_type_id':'REFERENCE_BOOK'}),as_of=NOW,context=CTX).compatible

def test_large_quantity_no_edge_explosion():
    s=snap([supply(1,5000)],[demand(1,2500),demand(2,2500)])
    assert len(build_candidate_graph(s,CTX).edges)==2
    for a in 'ABC': assert run(s,a,.5 if a=='C' else None).proposal.metrics['G']==1
