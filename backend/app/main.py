from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi import Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .api.routes import router
from .api.files import files_router
from .core.auth_middleware import LocalAuthMiddleware
from .core.config import settings
from .core.database import get_db

if settings.auth_mode not in {"single", "accounts"}:
    raise RuntimeError("AUTH_MODE must be 'single' or 'accounts'.")
if settings.auth_mode == "accounts" and len(settings.jwt_secret_key) < 32:
    raise RuntimeError("JWT_SECRET_KEY must contain at least 32 characters in account mode.")
if settings.allow_remote_clients and settings.auth_mode != "accounts":
    raise RuntimeError("Remote access is permitted only with AUTH_MODE=accounts.")
if settings.auto_migrate:
    migration_config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    command.upgrade(migration_config, "head")


app = FastAPI(title=settings.app_name, version="1.0.0")


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_, exc: RequestValidationError):
    errors = exc.errors()
    for error in errors:
        error.pop("input", None)
    return JSONResponse(status_code=422, content={"detail": errors})


@app.get("/health")
def render_health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="The database health check failed.") from exc
    return {"status": "ok", "database": "ok"}


app.add_middleware(LocalAuthMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)
app.include_router(files_router)
