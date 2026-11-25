from app.v3.contracts import AIDraftOut
from fastapi import APIRouter, Depends, HTTPException
from app.v3.catalog import lookup, DEFAULT_SETTINGS
from app.v3.contracts import AIDraftIn, UserOut
from app.v3.auth import require_role
router=APIRouter(prefix='/api/v3',tags=['G2 Catalog & AI'])
@router.get('/catalog')
def catalog(q:str=''): return {'items':lookup(q),'policy_status':DEFAULT_SETTINGS['policy_status']}
@router.post('/ai/parse',response_model=AIDraftOut)
def parse(payload:AIDraftIn,user:UserOut=Depends(require_role('DONOR','RECIPIENT'))):
    raise HTTPException(501,'G2: implement V3 draft parser; V2 prompt is not compatible')
