from fastapi import APIRouter, Depends
from app.v3.auth import require_role
from app.v3.contracts import Demand, RequestIn, RequestOut, TokenOut, UserOut
from app.v3.database import get_db
from app.v3.ports import AIService
from app.v3.request_service import (
    cancel_request,
    create_request,
    finalize_ai_assessment,
    get_request,
    list_queue,
    list_requests,
    prepare_submit,
    revise_request,
    run_ai_outside_lock,
)
from app.v3.token_service import get_token_balance

router = APIRouter(prefix='/api/v3', tags=['G4 Recipient & Token'])
R = require_role('RECIPIENT')
A = require_role('ADMIN')


def get_ai_service() -> AIService | None:
    """Dependency hook for G2 AIService (returns None until G2 registers an implementation)."""
    return None


@router.post('/requests', status_code=201, response_model=RequestOut)
def create(payload: RequestIn, user: UserOut = Depends(R)):
    with get_db(write=True) as conn:
        return create_request(conn, user.id, payload)


@router.get('/requests', response_model=list[RequestOut])
def list_forms(user: UserOut = Depends(R)):
    with get_db() as conn:
        return list_requests(conn, user.id)


@router.get('/requests/{form_id}', response_model=RequestOut)
def detail(form_id: int, user: UserOut = Depends(R)):
    with get_db() as conn:
        return get_request(conn, user.id, form_id)


@router.patch('/requests/{form_id}', response_model=RequestOut)
def revise(form_id: int, payload: RequestIn, user: UserOut = Depends(R)):
    with get_db(write=True) as conn:
        return revise_request(conn, user.id, form_id, payload)


@router.post('/requests/{form_id}/submit', response_model=RequestOut)
def submit(
    form_id: int,
    user: UserOut = Depends(R),
    ai_service: AIService | None = Depends(get_ai_service),
):
    with get_db(write=True) as conn:
        pending_form = prepare_submit(conn, user.id, form_id)
    assessment, provider, model = run_ai_outside_lock(pending_form, ai_service)
    with get_db(write=True) as conn:
        return finalize_ai_assessment(
            conn,
            form_id,
            pending_form.revision,
            assessment,
            provider=provider,
            model=model,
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
