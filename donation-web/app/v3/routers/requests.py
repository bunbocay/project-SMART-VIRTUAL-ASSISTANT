from app.v3.contracts import RequestOut, TokenOut, Demand
from fastapi import APIRouter, Depends, HTTPException
from app.v3.contracts import RequestIn, UserOut
from app.v3.auth import require_role
router=APIRouter(prefix='/api/v3',tags=['G4 Recipient & Token'])
R=require_role('RECIPIENT'); A=require_role('ADMIN')
def pending(): raise HTTPException(501,'G4 implementation pending')
@router.post('/requests',status_code=201,response_model=RequestOut)
def create(payload:RequestIn,user:UserOut=Depends(R)): pending()
@router.get('/requests',response_model=list[RequestOut])
def list_forms(user:UserOut=Depends(R)): pending()
@router.get('/requests/{form_id}',response_model=RequestOut)
def detail(form_id:int,user:UserOut=Depends(R)): pending()
@router.patch('/requests/{form_id}',response_model=RequestOut)
def revise(form_id:int,payload:RequestIn,user:UserOut=Depends(R)): pending()
@router.post('/requests/{form_id}/submit',response_model=RequestOut)
def submit(form_id:int,user:UserOut=Depends(R)): pending()
@router.post('/requests/{form_id}/cancel',response_model=RequestOut)
def cancel(form_id:int,user:UserOut=Depends(R)): pending()
@router.get('/tokens',response_model=TokenOut)
def tokens(user:UserOut=Depends(R)): pending()
@router.get('/queue',response_model=list[Demand])
def queue(user:UserOut=Depends(A)): pending()
