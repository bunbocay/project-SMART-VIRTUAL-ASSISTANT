"""Default V3 foundation. V2 APIs are deliberately not mounted here."""
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from app.v3.database import initialize
from app.v3.auth import router as auth
from app.v3.routers import catalog_ai,donations,requests,allocation,admin
BASE=Path(__file__).resolve().parent
@asynccontextmanager
async def lifespan(app):
    initialize()
    yield
app=FastAPI(title='F6U V3 Foundation',version='3.0.0-dev',lifespan=lifespan)
for router in (auth,catalog_ai.router,donations.router,requests.router,allocation.router,admin.router): app.include_router(router)
@app.get('/api/v3/health')
def health():
    initialize()
    return {'status':'ok','schema_version':3,'stage':'integration','business_modules':'G2-G6','acceptance':'pending'}
@app.get('/',include_in_schema=False)
def root(): return FileResponse(BASE/'static'/'v3'/'index.html')
app.mount('/static/v3',StaticFiles(directory=BASE/'static'/'v3'),name='v3-static')
