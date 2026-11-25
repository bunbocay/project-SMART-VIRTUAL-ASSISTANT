"""Offline synthetic benchmark and common snapshot comparison, no database writes.
python -m app.v3.benchmark --output /tmp/f6u_g5_benchmark.json
"""
import argparse,json,platform,random,statistics,time,sys
from collections import defaultdict,Counter
from pathlib import Path
from app.v3.contracts import Snapshot,Supply,Demand,RunIn
from app.v3.compatibility import seed_context,build_candidate_graph
from app.v3.catalog import BY_ID
from app.v3.allocation_engine import solve,AllocationError
from app.v3.allocation_reporting import describe

NOW='2026-11-25T11:00:00Z'
KINDS=[('NOTEBOOK','GRID',{'pages':100}),('ERASER','GENERAL',{}),('BACKPACK','SCHOOL',{'water_resistance':'WATERPROOF'}),('BALLPOINT_PEN','CAPPED',{'works':'YES'}),('RULER','STRAIGHT',{'length_cm':20})]

def make_snapshot(units,lots,lines,seed,profile='sparse'):
    if units<lots or min(lots,lines)<1:raise ValueError('Positive lots/lines; at least one unit per lot')
    rng=random.Random(seed); base,extra=divmod(units,lots); supplies=[];demands=[]
    for i in range(lots):
        item,sub,attrs=KINDS[0 if profile=='dense' else i%len(KINDS)]
        supplies.append(Supply(lot_id=i+1,item_type_id=item,subtype=sub,attributes=attrs,condition=rng.choice(['GOOD','USABLE']),expiry_date=None,quantity=base+(i<extra)))
    for i in range(lines):
        item,_,attrs=KINDS[0 if profile=='dense' else i%len(KINDS)]
        demands.append(Demand(request_id=i//2+1,request_line_id=i+1,line_order=i%2+1,approved_at='2026-11-25T01:00:00Z',item_type_id=item,subtype=None,requirements=attrs if i%3==0 else {},min_condition='GOOD' if i%4==0 else 'USABLE',quantity=max(1,round(units/lines*(.5+rng.random())))))
    return Snapshot(as_of=NOW,items=supplies,requests=demands)


def benchmark(profiles,alphas,repeats=1,budget=30):
    import scipy,numpy
    ctx=seed_context(min_expiry_days=7); records=[]
    for units,lots,lines,profile in profiles:
        for rep in range(repeats):
            seed=271+rep;s=make_snapshot(units,lots,lines,seed,profile); graph=build_candidate_graph(s,ctx)
            for a,alpha in [('A',None),('B',None),*[('C',x) for x in alphas]]:
                start=time.monotonic(); record=dict(units=units,lots=lots,lines=lines,edges=len(graph.edges),profile=profile,seed=seed,algorithm=a,alpha=alpha)
                try:
                    r=solve(s,RunIn(algorithm=a,alpha=alpha),ctx,time_limit=budget)
                    record.update(status=r.metadata['solver_status'],metrics=r.proposal.metrics,per_type=describe(s,r.proposal)['per_type'],solve_stages=r.metadata.get('solve_stages'),mip_gap=r.metadata.get('mip_gap'))
                except AllocationError as exc:record.update(status='FAILED',error=str(exc))
                record['seconds']=time.monotonic()-start;records.append(record)
                print(f'{units:5} {profile:6} {a} {str(alpha):4} {record["status"]:10} {record["seconds"]:.3f}s',flush=True)
    groups=defaultdict(list)
    for r in records:groups[(r['units'],r['profile'],r['algorithm'],r['alpha'])].append(r['seconds'])
    summaries=[dict(units=k[0],profile=k[1],algorithm=k[2],alpha=k[3],samples=len(v),p50=statistics.median(v),p95=sorted(v)[max(0,__import__('math').ceil(.95*len(v))-1)]) for k,v in groups.items()]
    return {'synthetic_only':True,'environment':{'python':sys.version,'platform':platform.platform(),'scipy':scipy.__version__,'numpy':numpy.__version__},'budget_seconds':budget,'records':records,'summaries':summaries}

PROFILES=[(10,5,6,'sparse'),(100,10,16,'sparse'),(500,20,30,'sparse'),(1000,25,40,'sparse'),(5000,30,45,'sparse'),(100,10,12,'dense'),(1000,100,150,'sparse')]
def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--budget',type=float,default=30);p.add_argument('--repeats',type=int,default=1);p.add_argument('--sweep',action='store_true');p.add_argument('--quick',action='store_true');a=p.parse_args()
    if a.repeats<1 or a.budget<=0:p.error('positive budget/repeats required')
    r=benchmark(PROFILES[:3] if a.quick else PROFILES,[0,.25,.5,.75,1] if a.sweep else [.5],a.repeats,a.budget)
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
if __name__=='__main__':main()
