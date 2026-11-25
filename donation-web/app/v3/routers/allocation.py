from app.v3.contracts import RunOut
from fastapi import APIRouter,Depends,HTTPException
from app.v3.auth import require_role
from app.v3.contracts import RunIn,UserOut,Snapshot
from app.v3.snapshot import read_snapshot
router=APIRouter(prefix='/api/v3',tags=['G5 Allocation'])
A=require_role('ADMIN')
@router.get('/allocation/snapshot',response_model=Snapshot)
def snapshot(user:UserOut=Depends(A)): return read_snapshot()
@router.post('/allocation/runs',status_code=201,response_model=RunOut)
def run(payload:RunIn,user:UserOut=Depends(A)): raise HTTPException(501,'G5: implement A/B/C and persist PROPOSED; scheduler pending')
@router.get('/allocation/runs',response_model=list[RunOut])
def runs(user:UserOut=Depends(A)): raise HTTPException(501,'G5: list runs')
@router.get('/allocation/runs/{run_id}',response_model=RunOut)
def detail(run_id:int,user:UserOut=Depends(A)): raise HTTPException(501,'G5: read proposal')
