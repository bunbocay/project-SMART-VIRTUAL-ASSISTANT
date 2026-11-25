from fastapi import APIRouter, Depends, HTTPException

from app.v3.auth import require_role
from app.v3.contracts import (
    DecisionIn,
    DonationOut,
    DonationReviewIn,
    HandoverIn,
    RequestOut,
    ResultOut,
    ReviewIn,
    RunOut,
    UserOut,
)
from app.v3.result_service import ResultError, ResultService
from app.v3.review_service import ReviewError, ReviewService

router = APIRouter(prefix="/api/v3", tags=["G6 Admin & Results"])
A = require_role("ADMIN")
D = require_role("DONOR")
R = require_role("RECIPIENT")

_review_service = ReviewService()
_result_service = ResultService()


def _raise_http(exc: ReviewError | ResultError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=f"{exc.code}: {exc.message}") from exc


@router.get("/admin/reviews/donations", response_model=list[DonationOut])
def donations(user: UserOut = Depends(A)):
    return _review_service.list_donation_reviews()


@router.get("/admin/reviews/donations/{form_id}", response_model=DonationOut)
def donation_detail(form_id: int, user: UserOut = Depends(A)):
    try:
        return _review_service.get_donation_detail(form_id)
    except ReviewError as exc:
        _raise_http(exc)


@router.post("/admin/reviews/donations/{form_id}", response_model=DonationOut)
def review_donation(form_id: int, payload: DonationReviewIn, user: UserOut = Depends(A)):
    try:
        return _review_service.review_donation(form_id, payload, admin_id=user.id)
    except ReviewError as exc:
        _raise_http(exc)


@router.get("/admin/reviews/requests", response_model=list[RequestOut])
def requests(user: UserOut = Depends(A)):
    return _review_service.list_request_reviews()


@router.get("/admin/reviews/requests/{form_id}", response_model=RequestOut)
def request_detail(form_id: int, user: UserOut = Depends(A)):
    try:
        return _review_service.get_request_detail(form_id)
    except ReviewError as exc:
        _raise_http(exc)


@router.post("/admin/reviews/requests/{form_id}", response_model=RequestOut)
def review_request(form_id: int, payload: ReviewIn, user: UserOut = Depends(A)):
    try:
        return _review_service.review_request(form_id, payload, admin_id=user.id)
    except ReviewError as exc:
        _raise_http(exc)


@router.post("/admin/allocation/runs/{run_id}/decision", response_model=RunOut)
def decision(run_id: int, payload: DecisionIn, user: UserOut = Depends(A)):
    try:
        return _result_service.decide_run(run_id, payload, admin_id=user.id)
    except ResultError as exc:
        _raise_http(exc)


@router.get("/results", response_model=list[ResultOut])
def results(user: UserOut = Depends(require_role("DONOR", "RECIPIENT", "ADMIN"))):
    try:
        return _result_service.list_results(user)
    except ResultError as exc:
        _raise_http(exc)


@router.post("/commitments/{commitment_id}/ready", response_model=ResultOut)
def ready(commitment_id: int, payload: HandoverIn, user: UserOut = Depends(D)):
    try:
        return _result_service.mark_ready(commitment_id, payload, donor_id=user.id)
    except ResultError as exc:
        _raise_http(exc)


@router.post("/commitments/{commitment_id}/receive", response_model=ResultOut)
def receive(commitment_id: int, payload: HandoverIn, user: UserOut = Depends(R)):
    try:
        return _result_service.mark_received(commitment_id, payload, recipient_id=user.id)
    except ResultError as exc:
        _raise_http(exc)


@router.post("/admin/commitments/{commitment_id}/cancel", response_model=ResultOut)
def cancel(commitment_id: int, payload: HandoverIn, user: UserOut = Depends(A)):
    try:
        return _result_service.cancel_commitment(commitment_id, payload, admin_id=user.id)
    except ResultError as exc:
        _raise_http(exc)