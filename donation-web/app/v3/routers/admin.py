import importlib

from fastapi import APIRouter, Depends, HTTPException, Query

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
from app.v3.request_service import request_service as g4_request_service
from app.v3.result_service import CancelMode, ResultError, ResultService
from app.v3.review_service import ReviewError, ReviewService

try:
    _g3_inventory_service = importlib.import_module("app.v3.inventory_service")
except ImportError:
    _g3_inventory_service = None

router = APIRouter(prefix="/api/v3", tags=["G6 Admin & Results"])
A = require_role("ADMIN")
D = require_role("DONOR")
R = require_role("RECIPIENT")

_review_service = ReviewService(
    inventory_service=_g3_inventory_service,
    request_service=g4_request_service,
)
_result_service = ResultService(
    request_service=g4_request_service,
    strict_ports=True,
)


def configure_g6_services(
    *,
    review_service: ReviewService | None = None,
    result_service: ResultService | None = None,
) -> None:
    """Composition-root hook for wiring real G3/G4/G5 implementations."""
    global _review_service, _result_service
    if review_service is not None:
        _review_service = review_service
    if result_service is not None:
        _result_service = result_service


def get_review_service() -> ReviewService:
    return _review_service


def get_result_service() -> ResultService:
    return _result_service


def _raise_http(exc: ReviewError | ResultError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=f"{exc.code}: {exc.message}") from exc


@router.get("/admin/reviews/donations", response_model=list[DonationOut])
def donations(
    user: UserOut = Depends(A),
    svc: ReviewService = Depends(get_review_service),
):
    return svc.list_donation_reviews()


@router.get("/admin/reviews/donations/{form_id}", response_model=DonationOut)
def donation_detail(
    form_id: int,
    user: UserOut = Depends(A),
    svc: ReviewService = Depends(get_review_service),
):
    try:
        return svc.get_donation_detail(form_id)
    except ReviewError as exc:
        _raise_http(exc)


@router.post("/admin/reviews/donations/{form_id}", response_model=DonationOut)
def review_donation(
    form_id: int,
    payload: DonationReviewIn,
    user: UserOut = Depends(A),
    svc: ReviewService = Depends(get_review_service),
):
    try:
        return svc.review_donation(form_id, payload, admin_id=user.id)
    except ReviewError as exc:
        _raise_http(exc)


@router.get("/admin/reviews/requests", response_model=list[RequestOut])
def requests(
    user: UserOut = Depends(A),
    svc: ReviewService = Depends(get_review_service),
):
    return svc.list_request_reviews()


@router.get("/admin/reviews/requests/{form_id}", response_model=RequestOut)
def request_detail(
    form_id: int,
    user: UserOut = Depends(A),
    svc: ReviewService = Depends(get_review_service),
):
    try:
        return svc.get_request_detail(form_id)
    except ReviewError as exc:
        _raise_http(exc)


@router.post("/admin/reviews/requests/{form_id}", response_model=RequestOut)
def review_request(
    form_id: int,
    payload: ReviewIn,
    user: UserOut = Depends(A),
    svc: ReviewService = Depends(get_review_service),
):
    try:
        return svc.review_request(form_id, payload, admin_id=user.id)
    except ReviewError as exc:
        _raise_http(exc)


@router.post("/admin/allocation/runs/{run_id}/decision", response_model=RunOut)
def decision(
    run_id: int,
    payload: DecisionIn,
    user: UserOut = Depends(A),
    svc: ResultService = Depends(get_result_service),
):
    try:
        return svc.decide_run(run_id, payload, admin_id=user.id)
    except ResultError as exc:
        _raise_http(exc)


@router.get("/results", response_model=list[ResultOut])
def results(
    user: UserOut = Depends(require_role("DONOR", "RECIPIENT", "ADMIN")),
    svc: ResultService = Depends(get_result_service),
):
    try:
        return svc.list_results(user)
    except ResultError as exc:
        _raise_http(exc)


@router.post("/commitments/{commitment_id}/ready", response_model=ResultOut)
def ready(
    commitment_id: int,
    payload: HandoverIn,
    user: UserOut = Depends(D),
    svc: ResultService = Depends(get_result_service),
):
    try:
        return svc.mark_ready(commitment_id, payload, donor_id=user.id)
    except ResultError as exc:
        _raise_http(exc)


@router.post("/commitments/{commitment_id}/receive", response_model=ResultOut)
def receive(
    commitment_id: int,
    payload: HandoverIn,
    user: UserOut = Depends(R),
    svc: ResultService = Depends(get_result_service),
):
    try:
        return svc.mark_received(commitment_id, payload, recipient_id=user.id)
    except ResultError as exc:
        _raise_http(exc)


@router.post("/admin/commitments/{commitment_id}/cancel", response_model=ResultOut)
def cancel(
    commitment_id: int,
    payload: HandoverIn,
    mode: CancelMode = Query(default="REALLOCATE"),
    user: UserOut = Depends(A),
    svc: ResultService = Depends(get_result_service),
):
    try:
        return svc.cancel_commitment(commitment_id, payload, admin_id=user.id, mode=mode)
    except ResultError as exc:
        _raise_http(exc)