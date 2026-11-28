from fastapi import APIRouter, Depends, HTTPException, Query
from app.v3.ai_service import parse_draft
from app.v3.auth import require_role
from app.v3.catalog import get_dynamic_fields, lookup, read_catalog_sync_status, suggest_catalog, request_safety_keys
from app.v3.contracts import AIDraftIn, AIDraftOut, UserOut
from app.v3.database import get_db


def _catalog_state():
    with get_db() as conn:
        sync = read_catalog_sync_status(conn)
        active = {r[0] for r in conn.execute("SELECT id FROM item_types WHERE active=1")}
    if not sync["definition_in_sync"]:
        raise HTTPException(status_code=503, detail="Catalog definitions out of sync with Python source")
    if sync["seed_cost_mismatches"]:
        raise HTTPException(status_code=503, detail="Catalog token cost differs from seed; approved token policy/ADR required")
    return sync, active

router = APIRouter(prefix='/api/v3', tags=['G2 Catalog & AI'])


@router.get('/catalog')
def catalog(q: str = Query(default='', max_length=200)):
    sync, active = _catalog_state()
    return {
        'items': [item for item in lookup(q) if item['id'] in active],
        'policy_status': sync['policy_status'],
        'catalog_version': sync['catalog_version'],
        'request_safety_yes': list(request_safety_keys()),
    }


@router.get('/catalog/version')
def catalog_version():
    with get_db() as conn:
        return read_catalog_sync_status(conn)


@router.get('/catalog/lookup')
def catalog_lookup(q: str = Query(default='', max_length=200), limit: int = Query(default=5, ge=1, le=34)):
    _, active = _catalog_state()
    return suggest_catalog(q, limit=limit, active_ids=active)


@router.get('/catalog/{item_type_id}/fields')
def catalog_fields(item_type_id: str, mode: str = 'donation'):
    if mode not in ('donation', 'request'):
        raise HTTPException(status_code=422, detail='mode must be donation or request')
    _, active = _catalog_state()
    if item_type_id not in active:
        raise HTTPException(status_code=404, detail="Item unavailable")
    try:
        return get_dynamic_fields(item_type_id, mode=mode)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post('/ai/parse', response_model=AIDraftOut)
def parse(payload: AIDraftIn, user: UserOut = Depends(require_role('DONOR', 'RECIPIENT'))):
    expected_mode = 'donation' if user.role == 'DONOR' else 'request'
    if payload.mode != expected_mode:
        raise HTTPException(status_code=403, detail='Role does not match requested AI mode')
    _catalog_state()  # fail closed before external call; no DB lock during AI
    result = parse_draft(payload)
    _, active = _catalog_state()  # recheck active status after external call
    if any(line.get("item_type_id") not in active for line in result.draft.get("lines", [])):
        return AIDraftOut(mode=payload.mode, status="UNAVAILABLE", draft={}, missing_fields=[], message="Vật phẩm không còn hoạt động trong danh mục.")
    return result
