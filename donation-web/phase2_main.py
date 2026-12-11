"""Phase 2 composition root. Run explicitly, with a reviewed external config and ACTIVE V4 copy.
No implicit migration, seed, runtime activation or production policy defaults.
"""
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from app.v3.auth import router as auth
from app.v3.routers import catalog_ai, donations, requests, allocation, admin
from app.v3 import inventory_service
from app.v3.request_service import G4RequestService
from app.v3.result_service import ResultService
from app.v3.review_service import ReviewService
from app.v3.phase2.db_phase2 import (
    get_phase2_db, open_phase2_readonly_inspection, verify_phase2_active,
)
from app.v3.phase2.reconcile_phase2 import reconcile_phase2_database
from app.v3.phase2.runtime import configured_loader, runtime_config
from app.v3.phase2.g3_intake_router import build_g3_intake_router
from app.v3.phase2.g6_router import build_g6_phase2_router, install_phase2_exception_handlers
from app.v3.phase2.g2_router import build_g2_router

BASE = Path(__file__).resolve().parent

@asynccontextmanager
async def lifespan(app):
    if runtime_config() is None:
        raise RuntimeError('Explicit F6U_PHASE2_CONFIG required; no auto activation')
    with get_phase2_db(policy_loader=configured_loader):
        pass
    yield

app = FastAPI(title='F6U Phase 2 candidate', version='4.0.0-rc', lifespan=lifespan)
install_phase2_exception_handlers(app)
for router in (auth, catalog_ai.router, donations.router, requests.router, allocation.router, admin.router):
    app.include_router(router)
app.include_router(build_g3_intake_router(phase2_policy_loader=configured_loader))
app.include_router(build_g6_phase2_router(phase2_policy_loader=configured_loader, alert_policy_loader=lambda c: runtime_config()["alert"]))
app.include_router(build_g2_router(configured_loader))
# Inject per-app instead of changing G6 global singletons used by the V3 application.
port = G4RequestService(phase2_policy_loader=configured_loader)
app.dependency_overrides[admin.get_review_service] = lambda: ReviewService(inventory_service=inventory_service, request_service=port, strict_ports=True, phase2_policy_loader=configured_loader)
app.dependency_overrides[admin.get_result_service] = lambda: ResultService(request_service=port, strict_ports=True, phase2_policy_loader=configured_loader)


def reconcile_active_phase2():
    """Audit the same guarded V4 snapshot without mutating any data."""
    with open_phase2_readonly_inspection() as conn:
        verified = verify_phase2_active(conn, policy_loader=configured_loader)
        return reconcile_phase2_database(
            conn, require_active=True, g5_policy=verified['g5_policy'],
            inventory_service=inventory_service,
        )


# Keep the V3 endpoint and its response shape; select the auditor per app.
app.dependency_overrides[admin.get_reconciliation_service] = lambda: reconcile_active_phase2

@app.get('/api/v3/health')
def health():
    with get_phase2_db(policy_loader=configured_loader):
        return {'status':'ok','schema_version':4,'stage':'phase2-candidate','acceptance':'pending'}

@app.get('/',include_in_schema=False)
def root():
    return FileResponse(BASE/'static'/'v3'/'index.html')
app.mount('/static/v3',StaticFiles(directory=BASE/'static'/'v3'),name='v3-static')
