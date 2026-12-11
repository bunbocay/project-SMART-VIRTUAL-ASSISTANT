"""G3 router. Thin: auth + transaction + delegate to services.

Implemented: draft CRUD (G3-01), cancel of DRAFT, photo upload and private read (G3-02),
submit with AI then Admin review (G3-03), inventory read and Admin withdraw/block (G3-05).
Provisional rules come from docs/G3_ADR07_ADR08_TAM_CHOT.md.
"""
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from app.v3 import donation_media as media
from app.v3 import donation_service as dsvc
from app.v3 import inventory_service as isvc
from app.v3.ai_provider import get_donation_ai
from app.v3.auth import require_role
from app.v3.contracts import Assessment, DonationIn, DonationOut, ImageOut, LotOut, UserOut
from app.v3.database import get_db
from app.v3.phase2.runtime import runtime_loader
from app.v3.g3_models import BlockIn, WithdrawIn
from app.v3.service_errors import ServiceError, StaleSubmit

router = APIRouter(prefix='/api/v3', tags=['G3 Donor & Inventory'])
D = require_role('DONOR')
A = require_role('ADMIN')


def _fail(e: ServiceError):
    return HTTPException(e.status, e.message)


@router.post('/donations', status_code=201, response_model=DonationOut)
def create(payload: DonationIn, user: UserOut = Depends(D)):
    try:
        with get_db(write=True) as c:
            form_id = dsvc.create_draft(c, user.id, payload)
            return dsvc.to_out(c, dsvc.load_form(c, form_id))
    except ServiceError as e:
        raise _fail(e)


@router.get('/donations', response_model=list[DonationOut])
def list_forms(user: UserOut = Depends(D)):
    with get_db() as c:
        return dsvc.list_forms(c, user.id)


@router.get('/donations/{form_id}', response_model=DonationOut)
def detail(form_id: int, user: UserOut = Depends(D)):
    try:
        with get_db() as c:
            return dsvc.to_out(c, dsvc.load_form(c, form_id, user.id))
    except ServiceError as e:
        raise _fail(e)


@router.patch('/donations/{form_id}', response_model=DonationOut)
def revise(form_id: int, payload: DonationIn, user: UserOut = Depends(D)):
    try:
        with get_db(write=True) as c:
            dsvc.revise_draft(c, user.id, form_id, payload)
            return dsvc.to_out(c, dsvc.load_form(c, form_id, user.id))
    except ServiceError as e:
        raise _fail(e)


@router.post('/donations/{form_id}/cancel', response_model=DonationOut)
def cancel(form_id: int, user: UserOut = Depends(D)):
    try:
        with get_db(write=True) as c:
            dsvc.cancel_draft(c, user.id, form_id)
            return dsvc.to_out(c, dsvc.load_form(c, form_id, user.id))
    except ServiceError as e:
        raise _fail(e)


@router.post('/donations/{form_id}/lines/{line_id}/images', status_code=201, response_model=ImageOut)
def upload_image(form_id: int, line_id: int, file: UploadFile = File(...), consent: bool = Form(...),
                 expected_revision: int | None = Form(None), user: UserOut = Depends(D)):
    try:
        if not consent:
            raise ServiceError(422, 'Consent to upload this photo is required')
        # Capture before reading/decoding, including for legacy clients.
        with get_db() as c:
            revision = dsvc.precheck_image(c, user.id, form_id, line_id)
        if expected_revision is not None and expected_revision != revision:
            raise ServiceError(409, 'Form was revised; reload it and upload the photo again')
        data = file.file.read(media.MAX_IMAGE_BYTES + 1)
        media.check_size(data)
        mime = media.detect_mime(data)
        media.verify_image(data, mime)  # decode outside the write transaction
        key, sha = media.store(data, mime)
        try:
            with get_db(write=True) as c:
                # R2-02: the write re-checks this revision inside its own transaction.
                image_id = dsvc.add_image(c, user.id, form_id, line_id, mime, len(data), sha, key,
                                          expected_revision=revision)
        except Exception:
            media.remove(key)  # no orphan file when the DB write fails
            raise
        with get_db() as c:
            row = c.execute('SELECT * FROM donation_images WHERE id=?', (image_id,)).fetchone()
        return ImageOut(id=row['id'], donation_line_id=row['donation_line_id'], revision=row['revision'])
    except ServiceError as e:
        raise _fail(e)


@router.get('/donations/{form_id}/lines/{line_id}/images/{image_id}')
def read_image(form_id: int, line_id: int, image_id: int, user: UserOut = Depends(require_role('DONOR', 'ADMIN'))):
    try:
        with get_db() as c:
            row = dsvc.get_image_row(c, user.id, user.role == 'ADMIN', form_id, line_id, image_id)
        media.verify_stored(row['storage_key'], row['sha256'])  # R1-02: missing or changed file -> 409, not 500
        return FileResponse(media.path_for(row['storage_key']), media_type=row['mime_type'])
    except ServiceError as e:
        raise _fail(e)


@router.post('/donations/{form_id}/submit', response_model=DonationOut)
def submit(form_id: int, user: UserOut = Depends(D), ai=Depends(get_donation_ai)):
    # Step 1 (write tx): hard checks, mark PENDING_AI, commit.
    try:
        with get_db(write=True) as c:
            revision, snapshot, paths, attempt = dsvc.begin_submit(c, user.id, form_id)
    except ServiceError as e:
        raise _fail(e)

    # Step 2 (no transaction open): call AI. Any failure becomes UNAVAILABLE, never PASS.
    try:
        assessment = ai.assess_donation(snapshot, paths)
        if not isinstance(assessment, Assessment):
            raise TypeError('AI returned a non-Assessment value')
    except Exception:
        assessment = Assessment(status='UNAVAILABLE', summary='AI call failed', flags=[])

    # Step 3 (write tx): record the result for the revision that was sent, then send to Admin.
    try:
        with get_db(write=True) as c:
            return dsvc.finish_submit(c, user.id, form_id, revision, assessment,
                                      getattr(ai, 'provider', 'unknown'), getattr(ai, 'model', ''), attempt)
    except StaleSubmit as e:
        # Evidence/catalog changed under the AI call: free the form so the donor is not stuck.
        with get_db(write=True) as c:
            dsvc.release_submit(c, user.id, form_id, attempt)
        raise _fail(e)
    except ServiceError as e:
        raise _fail(e)
    except Exception:
        # Unexpected failure after PENDING_AI: release so the donor is not stuck; then surface the error.
        with get_db(write=True) as c:
            dsvc.release_submit(c, user.id, form_id, attempt)
        raise


@router.get('/inventory', response_model=list[LotOut])
def inventory(user: UserOut = Depends(A)):
    with get_db() as c:
        return isvc.list_lots(c, policy_loader=runtime_loader())


@router.get('/inventory/{lot_id}', response_model=LotOut)
def lot(lot_id: int, user: UserOut = Depends(A)):
    try:
        with get_db() as c:
            return isvc.get_lot(c, lot_id, policy_loader=runtime_loader())
    except ServiceError as e:
        raise _fail(e)


@router.post('/inventory/{lot_id}/withdraw', response_model=LotOut)
def withdraw(lot_id: int, payload: WithdrawIn, user: UserOut = Depends(A)):
    try:
        with get_db(write=True) as c:
            return isvc.withdraw_lot(c, user.id, lot_id, payload.quantity, payload.reason, policy_loader=runtime_loader())
    except ServiceError as e:
        raise _fail(e)


@router.post('/inventory/{lot_id}/block', response_model=LotOut)
def block(lot_id: int, payload: BlockIn, user: UserOut = Depends(A)):
    try:
        with get_db(write=True) as c:
            return isvc.block_lot(c, user.id, lot_id, payload.reason, policy_loader=runtime_loader())
    except ServiceError as e:
        raise _fail(e)
