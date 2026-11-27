from fastapi import APIRouter, Depends, HTTPException, Query
from app.v3.ai_service import parse_draft
from app.v3.auth import require_role
from app.v3.catalog import get_dynamic_fields, lookup, read_catalog_sync_status, suggest_catalog
from app.v3.contracts import AIDraftIn, AIDraftOut, UserOut
from app.v3.database import get_db

router = APIRouter(prefix='/api/v3', tags=['G2 Catalog & AI'])


@router.get('/catalog')
def catalog(q: str = ''):
    with get_db() as conn:
        sync = read_catalog_sync_status(conn)
    if not sync['in_sync']:
        raise HTTPException(status_code=503, detail='Catalog DB seed out of sync with Python source')
    return {
        'items': lookup(q),
        'policy_status': sync['policy_status'],
        'catalog_version': sync['catalog_version'],
    }


@router.get('/catalog/version')
def catalog_version():
    with get_db() as conn:
        return read_catalog_sync_status(conn)


@router.get('/catalog/lookup')
def catalog_lookup(q: str = '', limit: int = Query(default=5, ge=1, le=34)):
    return suggest_catalog(q, limit=limit)


@router.get('/catalog/{item_type_id}/fields')
def catalog_fields(item_type_id: str, mode: str = 'donation'):
    if mode not in ('donation', 'request'):
        raise HTTPException(status_code=422, detail='mode must be donation or request')
    try:
        return get_dynamic_fields(item_type_id, mode=mode)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post('/ai/parse', response_model=AIDraftOut)
def parse(payload: AIDraftIn, user: UserOut = Depends(require_role('DONOR', 'RECIPIENT'))):
    expected_mode = 'donation' if user.role == 'DONOR' else 'request'
    if payload.mode != expected_mode:
        raise HTTPException(status_code=403, detail='Role does not match requested AI mode')
    return parse_draft(payload)
