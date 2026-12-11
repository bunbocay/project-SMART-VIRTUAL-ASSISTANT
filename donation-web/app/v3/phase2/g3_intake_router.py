"""G3-03/G3-05 Phase 2 HTTP routes (contract paths, NOT mounted by this patch).

main.py is intentionally NOT modified. The centralized integrator PR mounts this router
together with the other Phase 2 routers after the activation sign-off.

Connection handling: each route opens its own connection inside the handler body (not in a
yield dependency), so the SQLite connection never crosses threads. Writes use BEGIN IMMEDIATE
through get_phase2_db(write=True).
"""
from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
import sqlite3

from fastapi import APIRouter, Depends, Query

from app.v3.contracts import UserOut
from app.v3.phase2.contracts import (
    DonationSearchOut,
    IntakeCountIn,
    IntakeCountOut,
    IntakeFormOut,
    OwnerIntakeOut,
)
from app.v3.phase2.db_phase2 import get_phase2_db
from app.v3.phase2.g3_intake_count import record_count
from app.v3.phase2.g3_intake_read import load_admin_intake, load_owner_intake
from app.v3.phase2.g6_router import _build_phase2_auth_deps
from app.v3.phase2.intake_gate import search_admin_donations

DbFactory = Callable[..., AbstractContextManager[sqlite3.Connection]]


def build_g3_intake_router(
    *,
    db_factory: DbFactory | None = None,
    phase2_policy_loader: Callable | None = None,
    include_search: bool = True,
) -> APIRouter:
    router = APIRouter(prefix="/api/v3/phase2", tags=["G3 Phase 2 Intake"])
    guarded_factory, _, require_phase2_role = _build_phase2_auth_deps(phase2_policy_loader, db_factory=db_factory)
    db_factory = guarded_factory
    admin_only = require_phase2_role("ADMIN")
    donor_only = require_phase2_role("DONOR")

    if include_search:
        @router.get("/admin/donations/search", response_model=DonationSearchOut)
        def get_admin_donations_search(
            q: str | None = Query(default=None, max_length=200),
            donor_id: int | None = Query(default=None, ge=1),
            item_type_id: str | None = Query(default=None, max_length=200),
            status: str | None = Query(default=None, max_length=200),
            from_utc: str | None = Query(default=None),
            to_utc: str | None = Query(default=None),
            limit: int = Query(default=50, ge=1, le=100),
            offset: int = Query(default=0, ge=0),
            user: UserOut = Depends(admin_only),
        ) -> DonationSearchOut:
            del user
            with db_factory() as conn:
                return search_admin_donations(
                    conn,
                    q=q,
                    donor_id=donor_id,
                    item_type_id=item_type_id,
                    status=status,
                    from_utc=from_utc,
                    to_utc=to_utc,
                    limit=limit,
                    offset=offset,
                )

    @router.post("/admin/donations/{form_id}/lines/{line_id}/count", response_model=IntakeCountOut)
    def post_admin_count(
        form_id: int,
        line_id: int,
        body: IntakeCountIn,
        user: UserOut = Depends(admin_only),
    ) -> IntakeCountOut:
        with db_factory(write=True) as conn:
            return record_count(
                conn,
                actor_id=user.id,
                form_id=form_id,
                line_id=line_id,
                payload=body,
            )

    @router.get("/admin/donations/{form_id}/intake", response_model=IntakeFormOut)
    def get_admin_intake(form_id: int, user: UserOut = Depends(admin_only)) -> IntakeFormOut:
        with db_factory() as conn:
            return load_admin_intake(conn, form_id=form_id)

    @router.get("/donations/{form_id}/intake", response_model=OwnerIntakeOut)
    def get_owner_intake(form_id: int, user: UserOut = Depends(donor_only)) -> OwnerIntakeOut:
        with db_factory() as conn:
            return load_owner_intake(conn, owner_id=user.id, form_id=form_id)

    return router
