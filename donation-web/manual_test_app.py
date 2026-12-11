from fastapi import FastAPI
from app.api.edit_delete import router as edit_delete_router
from app.api.create import router as create_router

app = FastAPI(
    title="Inventory Create/Edit/Delete - Local Test"
)

# Gắn các file API vào server
app.include_router(edit_delete_router)
app.include_router(create_router)
