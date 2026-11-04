
from fastapi import FastAPI
from app.api.edit_delete import router

app = FastAPI(
    title="Inventory Edit/Delete - Local Test"
)

app.include_router(router)
