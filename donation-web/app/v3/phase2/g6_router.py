"""Mountable G6 Phase 2 FastAPI router and isolated test-app factory (R2-01).

IMPORTANT: ``main.py`` is intentionally NOT modified before the centralized
integrator PR so ``OPENAPI_PHASE1_BASELINE.json`` (42 paths) remains untouched.
Every route and auth dependency binds the router's trusted server
``phase2_policy_loader`` and fails closed (``503 PHASE2_POLICY_UNSIGNED``) when
no reviewed policy loader is configured.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Callable, Literal, Mapping

from fastapi import APIRouter, Depends, FastAPI, Path, Query, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials

from app.v3.auth import bearer, token_hash, user_out, utc
from app.v3.contracts import UserOut
from app.v3.phase2 import CONTRACT_VERSION
from app.v3.phase2.contracts import (
    AIUsageOut,
    DonationSearchOut,
    ErrorDetail,
    NoticeOut,
    NoticePage,
    OwnerReasonPage,
    ReasonPage,
    ReportOut,
)
from app.v3.phase2.db_phase2 import get_phase2_db, make_phase2_db_factory
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.intake_gate import search_admin_donations
from app.v3.phase2.notices_service import (
    list_notices,
    mark_notice_read,
    project_notices,
)
from app.v3.phase2.reasons_service import list_admin_reasons, list_owner_reasons
from app.v3.phase2.reports_service import (
    build_cohort_report,
    export_report_csv,
    get_admin_ai_usage,
)


def _build_phase2_auth_deps(
    phase2_policy_loader: Callable[[sqlite3.Connection], Any] | None,
    *, db_factory=None,
):
    db_factory = db_factory or make_phase2_db_factory(phase2_policy_loader)

    def _current_user(
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    ) -> UserOut:
        if credentials is None or not credentials.credentials or len(credentials.credentials) > 256:
            raise Phase2Error(401, "AUTH_REQUIRED", "Vui lòng đăng nhập để thực hiện thao tác này.")
        with db_factory() as conn:
            row = conn.execute(
                "SELECT u.* FROM users u "
                "JOIN sessions s ON s.user_id = u.id "
                "WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1",
                (token_hash(credentials.credentials), utc()),
            ).fetchone()
        if row is None:
            raise Phase2Error(401, "SESSION_INVALID", "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.")
        return user_out(row)

    def _require_role(*roles: str):
        def _dep(user: UserOut = Depends(_current_user)) -> UserOut:
            if user.role not in roles:
                raise Phase2Error(403, "ROLE_NOT_PERMITTED", "Tài khoản không có quyền truy cập chức năng này.")
            return user

        return _dep

    return db_factory, _current_user, _require_role


def current_phase2_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> UserOut:
    """Fail-closed default dependency (requires configured router factory with policy loader)."""
    if credentials is None or not credentials.credentials or len(credentials.credentials) > 256:
        raise Phase2Error(401, "AUTH_REQUIRED", "Vui lòng đăng nhập để thực hiện thao tác này.")
    with get_phase2_db(policy_loader=None) as conn:
        row = conn.execute(
            "SELECT u.* FROM users u "
            "JOIN sessions s ON s.user_id = u.id "
            "WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1",
            (token_hash(credentials.credentials), utc()),
        ).fetchone()
    if row is None:
        raise Phase2Error(401, "SESSION_INVALID", "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.")
    return user_out(row)


def require_phase2_role(*roles: str):
    def _dep(user: UserOut = Depends(current_phase2_user)) -> UserOut:
        if user.role not in roles:
            raise Phase2Error(403, "ROLE_NOT_PERMITTED", "Tài khoản không có quyền truy cập chức năng này.")
        return user

    return _dep


def install_phase2_exception_handlers(app: FastAPI) -> None:
    """Install structured ``{"detail": ErrorDetail}`` handlers for ``/api/v3/phase2`` routes."""

    @app.exception_handler(Phase2Error)
    async def _handle_phase2_error(request: Request, exc: Phase2Error) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_payload(),
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        if request.url.path.startswith("/api/v3/phase2"):
            field_paths: list[str] = []
            for err in exc.errors():
                loc = [str(part) for part in err.get("loc", ()) if part not in ("query", "path", "body")]
                path = ".".join(loc) if loc else "request"
                if path not in field_paths:
                    field_paths.append(path)
            detail = ErrorDetail(
                code="VALIDATION_ERROR",
                message="Dữ liệu đầu vào không hợp lệ. Vui lòng kiểm tra lại các trường thông tin.",
                field_paths=field_paths,
            )
            return JSONResponse(status_code=422, content={"detail": detail.model_dump()})
        # Delegate non-Phase-2 validation errors to FastAPI's built-in handler (jsonable_encoder-safe)
        return await request_validation_exception_handler(request, exc)


def build_g6_phase2_router(
    *,
    include_coowned_search: bool = False,
    phase2_policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
    alert_policy_loader: Callable[[sqlite3.Connection], Mapping[str, Any] | None] | None = None,
) -> APIRouter:
    """Create the G6 Phase 2 APIRouter (prefix ``/api/v3/phase2``) bound to a trusted policy loader."""
    router = APIRouter(prefix="/api/v3/phase2", tags=["G6 Phase 2 Feedback & Analytics"])

    db_factory, _, require_role = _build_phase2_auth_deps(phase2_policy_loader)
    admin_only = require_role("ADMIN")
    owner_only = require_role("DONOR", "RECIPIENT")

    if include_coowned_search:
        @router.get("/admin/donations/search", response_model=DonationSearchOut)
        def admin_donations_search(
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

    @router.get("/notices", response_model=NoticePage)
    def get_notices(
        unread_only: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        user: UserOut = Depends(owner_only),
    ) -> NoticePage:
        # Durable catch-up projection inside policy-verified write transaction
        with db_factory(write=True) as wconn:
            project_notices(wconn)
        with db_factory() as conn:
            return list_notices(
                conn,
                user.id,
                unread_only=unread_only,
                limit=limit,
                offset=offset,
            )

    @router.post("/notices/{notice_id}/read", response_model=NoticeOut)
    def post_notice_read(
        notice_id: int = Path(..., ge=1),
        user: UserOut = Depends(owner_only),
    ) -> NoticeOut:
        with db_factory(write=True) as conn:
            return mark_notice_read(conn, user.id, notice_id)

    @router.get("/me/reasons", response_model=OwnerReasonPage)
    def get_me_reasons(
        item_type_id: str | None = Query(default=None, max_length=200),
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        user: UserOut = Depends(owner_only),
    ) -> OwnerReasonPage:
        with db_factory() as conn:
            return list_owner_reasons(
                conn,
                user.id,
                user.role,
                item_type_id=item_type_id,
                limit=limit,
                offset=offset,
                policy_loader=phase2_policy_loader,
            )

    @router.get("/admin/reasons", response_model=ReasonPage)
    def get_admin_reasons_route(
        run_id: int | None = Query(default=None, ge=1),
        entity_kind: Literal["LOT", "REQUEST_LINE"] | None = Query(default=None),
        item_type_id: str | None = Query(default=None, max_length=200),
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        user: UserOut = Depends(admin_only),
    ) -> ReasonPage:
        del user
        with db_factory() as conn:
            return list_admin_reasons(
                conn,
                run_id=run_id,
                entity_kind=entity_kind,
                item_type_id=item_type_id,
                limit=limit,
                offset=offset,
                policy_loader=phase2_policy_loader,
            )

    @router.get("/admin/reports", response_model=ReportOut)
    def get_admin_reports_route(
        from_utc: str = Query(...),
        to_utc: str = Query(...),
        item_type_id: str | None = Query(default=None, max_length=200),
        user: UserOut = Depends(admin_only),
    ) -> ReportOut:
        del user
        with db_factory() as conn:
            alert_cfg = alert_policy_loader(conn) if alert_policy_loader is not None else None
            return build_cohort_report(
                conn,
                from_utc=from_utc,
                to_utc=to_utc,
                item_type_id=item_type_id,
                policy_loader=phase2_policy_loader,
                alert_policy=alert_cfg,
            )

    @router.get("/admin/reports/export")
    def get_admin_reports_export_route(
        from_utc: str = Query(...),
        to_utc: str = Query(...),
        item_type_id: str | None = Query(default=None, max_length=200),
        format: Literal["csv", "json"] = Query(default="json"),
        user: UserOut = Depends(admin_only),
    ) -> Response:
        del user
        with db_factory() as conn:
            alert_cfg = alert_policy_loader(conn) if alert_policy_loader is not None else None
            report = build_cohort_report(
                conn,
                from_utc=from_utc,
                to_utc=to_utc,
                item_type_id=item_type_id,
                policy_loader=phase2_policy_loader,
                alert_policy=alert_cfg,
            )
        if format == "csv":
            csv_body = export_report_csv(report)
            return Response(
                content=csv_body.encode("utf-8"),
                media_type="text/csv; charset=utf-8",
                headers={
                    "Content-Disposition": 'attachment; filename="f6u_phase2_cohort_report.csv"'
                },
            )
        return JSONResponse(
            content=report.model_dump(),
            headers={
                "Content-Disposition": 'attachment; filename="f6u_phase2_cohort_report.json"'
            },
        )

    @router.get("/admin/ai/usage", response_model=AIUsageOut)
    def get_admin_ai_usage_route(
        period_local: str | None = Query(default=None),
        user: UserOut = Depends(admin_only),
    ) -> AIUsageOut:
        del user
        with db_factory() as conn:
            return get_admin_ai_usage(conn, period_local=period_local)

    return router


# Fail-closed unconfigured candidate router (must be constructed via build_g6_phase2_router with policy_loader)
g6_router = build_g6_phase2_router(include_coowned_search=False, phase2_policy_loader=None)


def create_g6_phase2_test_app(
    *,
    include_coowned_search: bool = False,
    phase2_policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
    alert_policy_loader: Callable[[sqlite3.Connection], Mapping[str, Any] | None] | None = None,
) -> FastAPI:
    """Build an isolated FastAPI app mounting G6 Phase 2 routes without touching ``main.py``."""
    app = FastAPI(title="F6U G6 Phase 2 Isolated Test App", version=CONTRACT_VERSION)
    install_phase2_exception_handlers(app)
    app.include_router(
        build_g6_phase2_router(
            include_coowned_search=include_coowned_search,
            phase2_policy_loader=phase2_policy_loader,
            alert_policy_loader=alert_policy_loader,
        )
    )
    return app
