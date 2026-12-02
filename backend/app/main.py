import logging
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

logger = logging.getLogger(__name__)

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
        driver_error = getattr(exc, "orig", None)
        driver_name = type(driver_error).__name__ if driver_error is not None else type(exc).__name__
        if not (driver_name.isascii() and driver_name.isidentifier()):
            driver_name = "unknown"

        error_code = getattr(driver_error, "sqlstate", None) or getattr(
            driver_error, "pgcode", None
        )
        if isinstance(error_code, str):
            is_sqlstate = (
                len(error_code) == 5
                and error_code.isascii()
                and error_code.isalnum()
                and error_code.isupper()
            )
            is_numeric_code = (
                1 <= len(error_code) <= 5
                and error_code.isascii()
                and error_code.isdigit()
            )
            if not (is_sqlstate or is_numeric_code):
                error_code = None

        if error_code is None:
            sqlite_code = getattr(driver_error, "sqlite_errorcode", None)
            args = getattr(driver_error, "args", ())
            argument_code = args[0] if args and type(args[0]) is int else None
            error_code = (
                sqlite_code
                if type(sqlite_code) is int
                else argument_code
                if argument_code is not None
                else "unavailable"
            )
        if type(error_code) is int and not 0 <= error_code <= 99999:
            error_code = "unavailable"

        message = str(driver_error).lower() if driver_error is not None else ""
        if error_code == "28P01" or error_code == 1045 or any(
            phrase in message
            for phrase in (
                "authentication failed",
                "password authentication failed",
                "access denied",
            )
        ):
            category = "authentication_failed"
        elif error_code == "3D000" or error_code == 1049 or (
            "database" in message
            and ("does not exist" in message or "unknown database" in message)
        ):
            category = "database_not_found"
        elif error_code in {2002, 2003} or "connection refused" in message:
            category = "connection_failed"
        elif error_code == 2005 or any(
            phrase in message
            for phrase in (
                "could not translate host name",
                "name or service not known",
            )
        ):
            category = "dns_resolution_failed"
        elif "timeout" in message or "timed out" in message:
            category = "connection_timeout"
        elif "unable to open database file" in message:
            category = "database_file_unavailable"
        else:
            category = "unclassified"

        logger.error(
            "Database health check failed (driver=%s, code=%s, category=%s)",
            driver_name,
            error_code,
            category,
        )
        raise HTTPException(
            status_code=503,
            detail="The database health check failed.",
        ) from exc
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
