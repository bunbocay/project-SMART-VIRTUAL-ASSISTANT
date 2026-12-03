"""Repeatable core-only G5 benchmark. No DB, Groq, API, or activation.
python -m app.v3.phase2.g5_benchmark --output /tmp/g5-bench.json
"""
from pathlib import Path
from time import perf_counter
from collections import defaultdict
import argparse,json,platform,statistics,sys
import scipy
from app.v3.benchmark import make_snapshot
from app.v3.contracts import Snapshot,RunIn
from app.v3.catalog import donation_required_fields
from app.v3.compatibility import seed_context
from app.v3.allocation_engine import solve,AllocationError
from app.v3.phase2.g5 import verified_engine_result
from app.v3.verification import VerificationError

ROOT=Path(__file__).resolve().parents[3]
ALPHAS=(0,.1,.2,.25,.3,.4,.45,.5,.55,.6,.7,.75,.8,.9,1)

def benchmark(repeats=3, budget=30.):
    ctx=seed_context(min_expiry_days=7)
    original=Snapshot.model_validate_json((ROOT/'fixtures/v3_c_multitype_regression.json').read_text())
    cases=[('S01_ORIGINAL',original,ALPHAS,repeats)]
    for units,lots,lines in [(10,5,6),(100,10,16),(500,20,30)]:
        s=make_snapshot(units,lots,lines,271)
        # Synthetic lots need known functional fields to represent eligible stock.
        for lot in s.items:
            for key in donation_required_fields(lot.item_type_id):
                if key not in lot.attributes: lot.attributes[key]='YES'
        cases.append((f'SYNTHETIC_{units}',s,(.5,),1))
    records=[]
    for name,s,alphas,n in cases:
        before=s.model_dump()
        for alg,a in [('A',None),('B',None),*[('C',x) for x in alphas]]:
            cfg=RunIn(algorithm=alg,alpha=a)
            for repeat in range(n):
                row=dict(case=name,algorithm=alg,alpha=a,repeat=repeat+1,supply_units=sum(x.quantity for x in s.items),demand_units=sum(x.quantity for x in s.requests))
                start=perf_counter()
                try:
                    result=solve(s,cfg,ctx,time_limit=budget)
                    row['solve_ms']=(perf_counter()-start)*1000
                    t=perf_counter();verified=verified_engine_result(s,ctx,cfg,result)
                    row.update(verify_and_graph_ms=(perf_counter()-t)*1000,status='VERIFIED',solver_status=result.metadata['solver_status'],verification_level=verified['verification_level'],edges=len(verified['graph']['edges']),units=sum(x.quantity for x in result.proposal.lines),metrics=result.proposal.metrics)
                except (AllocationError,VerificationError,ValueError) as exc:
                    row.update(status='FAILED',error=str(exc))
                if s.model_dump()!=before:raise RuntimeError('Snapshot mutated')
                records.append(row)
    grouped=defaultdict(list)
    for row in records:grouped[(row['case'],row['algorithm'],row['alpha'])].append(row)
    summaries=[]
    for (case,alg,a),rows in grouped.items():
        ok=[r for r in rows if r['status']=='VERIFIED']
        summaries.append(dict(case=case,algorithm=alg,alpha=a,verified=len(ok),attempts=len(rows),median_solve_ms=statistics.median(r['solve_ms'] for r in ok) if ok else None,median_verify_graph_ms=statistics.median(r['verify_and_graph_ms'] for r in ok) if ok else None,units=ok[0]['units'] if ok else None))
    return dict(scope='synthetic/core-only, not live load or Phase 2 website acceptance',python=sys.version,platform=platform.platform(),scipy=scipy.__version__,budget_seconds=budget,records=records,summaries=summaries)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--repeats',type=int,default=3);p.add_argument('--budget',type=float,default=30);a=p.parse_args()
    if a.repeats<1 or not 0<a.budget<=30:p.error('positive repeats and budget <=30s required')
    result=benchmark(a.repeats,a.budget);a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    ok=sum(r['status']=='VERIFIED' for r in result['records']);print(f"{ok}/{len(result['records'])} verified; see {a.output}")
    raise SystemExit(0 if ok==len(result['records']) else 1)
