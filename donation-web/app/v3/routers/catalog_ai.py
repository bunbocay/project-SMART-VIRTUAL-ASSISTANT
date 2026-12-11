from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException, Query
from app.v3.ai_service import parse_draft
from app.v3.auth import require_role
from app.v3.catalog import get_dynamic_fields, lookup, read_catalog_sync_status, suggest_catalog, request_safety_keys, BY_ID, read_intake_expiry_days
from app.v3.contracts import AIDraftIn, AIDraftOut, UserOut
from app.v3.database import get_db


def _catalog_state():
    with get_db() as conn:
        sync = read_catalog_sync_status(conn)
        prices = {r[0]: r[1] for r in conn.execute("SELECT id, token_cost FROM item_types WHERE active=1")}
        active = set(prices)
    if not sync["definition_in_sync"]:
        raise HTTPException(status_code=503, detail="Catalog definitions out of sync with Python source")
    if any(type(v) is not int or v <= 0 for v in prices.values()):
        raise HTTPException(status_code=503, detail="Invalid catalog token cost")
    return sync, active, prices

router = APIRouter(prefix='/api/v3', tags=['G2 Catalog & AI'])


@router.get('/catalog')
def catalog(q: str = Query(default='', max_length=200)):
    sync, active, prices = _catalog_state()
    return {
        'items': [{**item, 'token_cost': prices[item['id']]} for item in lookup(q) if item['id'] in active],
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
    _, active, _ = _catalog_state()
    return suggest_catalog(q, limit=limit, active_ids=active)


@router.get('/catalog/{item_type_id}/fields')
def catalog_fields(item_type_id: str, mode: str = 'donation'):
    if mode not in ('donation', 'request'):
        raise HTTPException(status_code=422, detail='mode must be donation or request')
    _, active, _ = _catalog_state()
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
    from app.v3.phase2.runtime import runtime_config
    if runtime_config() is not None:
        from app.v3.phase2.ai_gateway import draft_for_user
        from app.v3.phase2.contracts import AIDraftPhase2In
        from app.v3.phase2.g2_router import validate_draft
        from app.v3.phase2.runtime import configured_loader
        from app.v3.phase2.ai_gateway import _hmac
        from app.v3.phase2.ai_gateway import day
        key='legacy:'+_hmac({'day':day(),'mode':payload.mode,'text':payload.text})
        result,_,_=draft_for_user(AIDraftPhase2In(**payload.model_dump(),operation_key=key),user.id)
        with get_db() as c:
            result=validate_draft(c,result,configured_loader(c))
    else:
        result = parse_draft(payload)
    _, active, _ = _catalog_state()  # recheck active status after external call
    if any(line.get("item_type_id") not in active for line in result.draft.get("lines", [])):
        return AIDraftOut(mode=payload.mode, status="UNAVAILABLE", draft={}, missing_fields=[], message="Vật phẩm không còn hoạt động trong danh mục.")
    if payload.mode == 'donation' and result.status != 'UNAVAILABLE':
        try:
            with get_db() as conn:
                buffer = read_intake_expiry_days(conn)
        except (TypeError, ValueError) as exc:
            raise HTTPException(409, 'Invalid min_expiry_days configuration') from exc
        today = datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).date()
        for i, line in enumerate(result.draft.get('lines', [])):
            if BY_ID[line['item_type_id']]['category'] not in ('PACKAGED_FOOD','BEVERAGE'):
                continue
            try:
                valid = date.fromisoformat(line.get('expiry_date')) >= today + timedelta(days=buffer)
            except (TypeError, ValueError):
                valid = False
            if not valid:
                path = f'lines.{i}.expiry_date'
                if path not in result.missing_fields: result.missing_fields.append(path)
                result.status = 'NEEDS_CLARIFICATION'
                result.message = f'Cần xác nhận hạn dùng tối thiểu {buffer} ngày theo cấu hình hiện tại.'
    return result
