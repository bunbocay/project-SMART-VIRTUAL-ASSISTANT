from fastapi import APIRouter, Depends
from app.v3.ai_service import parse_draft
from app.v3.auth import require_role
from app.v3.catalog import DEFAULT_SETTINGS, lookup
from app.v3.contracts import AIDraftIn, AIDraftOut, UserOut

router = APIRouter(prefix='/api/v3', tags=['G2 Catalog & AI'])


@router.get('/catalog')
def catalog(q: str = ''):
    return {'items': lookup(q), 'policy_status': DEFAULT_SETTINGS['policy_status']}


@router.post('/ai/parse', response_model=AIDraftOut)
def parse(payload: AIDraftIn, user: UserOut = Depends(require_role('DONOR', 'RECIPIENT'))):
    return parse_draft(payload)