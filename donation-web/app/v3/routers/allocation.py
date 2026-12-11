"""Admin-only G5 endpoints. G6 owns approval and all stock mutations."""
from fastapi import APIRouter,Depends,HTTPException,Query
from app.v3.auth import require_role
from app.v3.contracts import RunIn,RunOut,UserOut,Snapshot
from app.v3.snapshot import read_snapshot
from app.v3.phase2.runtime import runtime_loader
from app.v3 import allocation_service as service
from app.v3.compatibility import MatchingInputError
from app.v3.allocation_engine import AllocationError

router=APIRouter(prefix='/api/v3',tags=['G5 Allocation'])
A=require_role('ADMIN')

def call(fn,*args,**kwargs):
    try: return fn(*args,**kwargs)
    except service.PolicyNotActive as exc: raise HTTPException(409,str(exc)) from exc
    except service.RunConflict as exc: raise HTTPException(409,str(exc)) from exc
    except service.RunNotFound as exc: raise HTTPException(404,str(exc)) from exc
    except MatchingInputError as exc: raise HTTPException(422,str(exc)) from exc
    except AllocationError as exc: raise HTTPException(503,str(exc)) from exc

@router.get('/allocation/snapshot',response_model=Snapshot)
def snapshot(user:UserOut=Depends(A)): return call(service.read_allocation_snapshot, phase2_policy_loader=runtime_loader()) if runtime_loader() else call(read_snapshot)
@router.post('/allocation/runs',status_code=201,response_model=RunOut)
def run(payload:RunIn,user:UserOut=Depends(A)): return call(service.create_run,payload,actor_id=user.id, phase2_policy_loader=runtime_loader())
@router.get('/allocation/runs',response_model=list[RunOut])
def runs(limit:int=Query(100,ge=1,le=200),offset:int=Query(0,ge=0),user:UserOut=Depends(A)): return call(service.list_runs,limit,offset)
@router.get('/allocation/runs/{run_id}',response_model=RunOut)
def detail(run_id:int,user:UserOut=Depends(A)): return call(service.get_run,run_id)
@router.get('/allocation/runs/{run_id}/context')
def run_context(run_id:int,user:UserOut=Depends(A)): return call(service.get_run_context,run_id)
@router.get('/allocation/compare')
def compare(alpha:float=Query(.5,ge=0,le=1),user:UserOut=Depends(A)): return call(service.compare,alpha, phase2_policy_loader=runtime_loader())
