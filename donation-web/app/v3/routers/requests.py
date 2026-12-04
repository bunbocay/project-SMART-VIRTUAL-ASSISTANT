from fastapi import APIRouter, Depends, HTTPException

from app.v3.ai_service import V3AIService
from app.v3.auth import require_role
from app.v3.contracts import Demand, RequestIn, RequestOut, TokenOut, UserOut
from app.v3.database import get_db
from app.v3.ports import AIService
from app.v3.request_service import (
    StalePendingRecoveryRequired,
    cancel_request,
    create_request,
    finalize_ai_assessment,
    get_request,
    list_queue,
    list_requests,
    prepare_submit,
    recover_failed_submit,
    revise_request,
    run_ai_outside_lock,
)
from app.v3.token_service import get_token_balance

router = APIRouter(prefix='/api/v3', tags=['G4 Recipient & Token'])
R = require_role('RECIPIENT')
A = require_role('ADMIN')


def get_ai_service() -> AIService:
    """Default G2 AI service dependency (fresh per-request instance; overridable in tests)."""
    from app.v3.phase2.runtime import runtime_config
    if runtime_config() is not None:
        from app.v3.phase2.ai_gateway import Phase2AIService
        return Phase2AIService()
    return V3AIService()


def get_phase2_policy_loader():
    """Injectable trusted Phase 2 policy loader seam (None on Phase 1 V3; fail-closed on V4 ACTIVE)."""
    from app.v3.phase2.runtime import runtime_loader
    return runtime_loader()


@router.post('/requests', status_code=201, response_model=RequestOut)
def create(
    payload: RequestIn,
    user: UserOut = Depends(R),
    phase2_policy_loader=Depends(get_phase2_policy_loader),
):
    with get_db(write=True) as conn:
        return create_request(conn, user.id, payload, phase2_policy_loader=phase2_policy_loader)


@router.get('/requests', response_model=list[RequestOut])
def list_forms(user: UserOut = Depends(R)):
    with get_db() as conn:
        return list_requests(conn, user.id)


@router.get('/requests/{form_id}', response_model=RequestOut)
def detail(form_id: int, user: UserOut = Depends(R)):
    with get_db() as conn:
        return get_request(conn, user.id, form_id)


@router.patch('/requests/{form_id}', response_model=RequestOut)
def revise(
    form_id: int,
    payload: RequestIn,
    user: UserOut = Depends(R),
    phase2_policy_loader=Depends(get_phase2_policy_loader),
):
    with get_db(write=True) as conn:
        return revise_request(conn, user.id, form_id, payload, phase2_policy_loader=phase2_policy_loader)


@router.post('/requests/{form_id}/submit', response_model=RequestOut)
def submit(
    form_id: int,
    user: UserOut = Depends(R),
    ai_service: AIService | None = Depends(get_ai_service),
    phase2_policy_loader=Depends(get_phase2_policy_loader),
):
    try:
        with get_db(write=True) as conn:
            form_out = prepare_submit(
                conn,
                user.id,
                form_id,
                phase2_policy_loader=phase2_policy_loader,
            )
    except StalePendingRecoveryRequired as exc:
        with get_db(write=True) as conn:
            return recover_failed_submit(
                conn,
                form_id,
                exc.revision,
                exc.attempt_at,
                reason=exc.reason,
            )
    assessment, provider, model = run_ai_outside_lock(form_out, ai_service)
    try:
        with get_db(write=True) as conn:
            return finalize_ai_assessment(
                conn,
                form_id,
                form_out.revision,
                assessment,
                provider=provider,
                model=model,
                expected_attempt_at=form_out.updated_at,
                phase2_policy_loader=phase2_policy_loader,
            )
    except HTTPException:
        raise
    except Exception as exc:
        with get_db(write=True) as conn:
            return recover_failed_submit(
                conn,
                form_id,
                form_out.revision,
                form_out.updated_at,
                reason=f'Unexpected finalize error: {type(exc).__name__}',
            )


@router.post('/requests/{form_id}/cancel', response_model=RequestOut)
def cancel(form_id: int, user: UserOut = Depends(R)):
    with get_db(write=True) as conn:
        return cancel_request(conn, user.id, form_id)


@router.get('/tokens', response_model=TokenOut)
def tokens(user: UserOut = Depends(R)):
    with get_db() as conn:
        return get_token_balance(conn, user.id)


@router.get('/queue', response_model=list[Demand])
def queue(user: UserOut = Depends(A)):
    with get_db() as conn:
        return list_queue(conn)
