"""G2 Phase 2 presentation and offline-first, conservative draft API.
Provider calls, if explicitly configured, use the shared server-side gateway.
"""
import json
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends
from app.v3.catalog import CATALOG, BY_ID, CATALOG_VERSION, read_intake_expiry_days
from app.v3.contracts import AIDraftIn, AIDraftOut, UserOut
from app.v3.phase2 import CONTRACT_VERSION
from app.v3.phase2.contracts import CatalogPresentationOut, AIDraftPhase2In, AIDraftPhase2Out, AIAllowanceOut
from app.v3.phase2.db_phase2 import verify_phase2_active, load_labels_vi
from app.v3.phase2.g6_router import _build_phase2_auth_deps
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g5 import attribute_violations
from app.v3.phase2.presentation import validate_overlay
from app.v3.phase2.runtime import runtime_config
from app.v3.ai_service import parse_draft


def presentation(policy):
    rules = json.loads(Path(__file__).with_name('attribute_rules.json').read_text())
    for rule in rules:
        if (rule['id'] in ('P2-R03','P2-R04') and policy.adult_child_exclusive
                or rule['id']=='P2-R06' and policy.wood_pencil_exclusive
                or rule['id']=='P2-R05' and policy.capacity_ranges is not None):
            # DTO permits EXISTING, PROPOSED, BLOCKED_POLICY. EXISTING means enforced.
            rule['status']='EXISTING'
    ranges = None if policy.capacity_ranges is None else {k:{'min_l':v.low,'max_l':v.high} for k,v in policy.capacity_ranges.items()}
    return CatalogPresentationOut(contract_version=CONTRACT_VERSION,catalog_version=CATALOG_VERSION,
        labels_vi=load_labels_vi(),display_groups=validate_overlay()['display_groups'],conditional_rules=rules,
        backpack_capacity_size_ranges=ranges,policy_status='APPROVED')


def offline_draft(payload):
    return parse_draft(AIDraftIn(mode=payload.mode,text=payload.text),force_offline=True)


def validate_draft(conn, result, policy):
    if result.status=='UNAVAILABLE': return result
    missing=list(result.missing_fields)
    active={r[0] for r in conn.execute('SELECT id FROM item_types WHERE active=1')}
    for i,line in enumerate(result.draft.get('lines',[])):
        tid=line.get('item_type_id'); attrs=line.get('attributes' if result.mode=='donation' else 'requirements',{})
        if tid not in active: missing.append(f'lines.{i}.item_type_id'); continue
        try:
            problems=attribute_violations(tid,line.get('subtype'),attrs,supply=result.mode=='donation',policy=policy)
            if problems: missing.append(f'lines.{i}.attributes' if result.mode=='donation' else f'lines.{i}.requirements')
        except (ValueError,TypeError): missing.append(f'lines.{i}.confirmation')
        if result.mode=='donation' and BY_ID[tid]['category'] in ('PACKAGED_FOOD','BEVERAGE'):
            from datetime import date
            try: ok=date.fromisoformat(line.get('expiry_date'))>=datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).date()+timedelta(days=read_intake_expiry_days(conn))
            except (TypeError,ValueError): ok=False
            if not ok: missing.append(f'lines.{i}.expiry_date')
    if missing:
        return result.model_copy(update={'status':'NEEDS_CLARIFICATION','missing_fields':list(dict.fromkeys(missing)), 'message':'Vui lòng xác nhận các trường còn thiếu hoặc không phù hợp trước khi gửi.'})
    return result


def build_g2_router(loader):
    router=APIRouter(prefix='/api/v3/phase2',tags=['G2 Phase 2'])
    db_factory,_,role=_build_phase2_auth_deps(loader)
    owner=role('DONOR','RECIPIENT')
    @router.get('/catalog/presentation',response_model=CatalogPresentationOut)
    def get_presentation():
        with db_factory() as c: return presentation(verify_phase2_active(c,policy_loader=loader)['g5_policy'])
    @router.get('/ai/allowance',response_model=AIAllowanceOut)
    def allowance(user:UserOut=Depends(owner)):
        from app.v3.phase2.ai_gateway import read_allowance
        with db_factory() as c: return read_allowance(c,user.id)
    @router.post('/ai/parse',response_model=AIDraftPhase2Out)
    def draft(body:AIDraftPhase2In,user:UserOut=Depends(owner)):
        if body.mode!=('donation' if user.role=='DONOR' else 'request'):
            raise Phase2Error(403,'ROLE_NOT_PERMITTED','Vai trò không phù hợp với bản nháp.')
        from app.v3.phase2.ai_gateway import draft_for_user
        result,source,status=draft_for_user(body,user.id)
        with db_factory() as c:
            result=validate_draft(c,result,verify_phase2_active(c,policy_loader=loader)['g5_policy'])
            from app.v3.phase2.ai_gateway import read_allowance
            remaining=read_allowance(c,user.id).remaining
        return AIDraftPhase2Out(result=result,source=source,usage_status=status,remaining_draft_calls=remaining)
    return router
