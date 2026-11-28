from pathlib import Path
import re
import secrets
from tempfile import NamedTemporaryFile
from typing import Any
from uuid import uuid4
import hmac
import hashlib
from datetime import date, timedelta

import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..core.auth import (
    DUMMY_PASSWORD_HASH,
    hash_password,
    issue_mfa_challenge,
    issue_token,
    verify_mfa_challenge,
    verify_password,
)
from ..core.config import settings
from ..core.database import get_db
from ..core.security import (
    clear_login_failures,
    claim_login_attempt,
    create_account_session,
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_totp_secret,
    get_ai_usage,
    record_audit,
    totp_uri,
    utcnow,
    verify_totp,
)
from ..models.project import AIUsage, AuditEvent, MFAChallenge, Project, User, UserSession, Workbook
from ..schemas.ai import (
    AIChatRequest,
    AISettingsUpdate,
    ChartRecommendationRequest,
    ExecuteActionRequest,
    FormulaRequest,
    UndoActionRequest,
    WorkbookAIRequest,
)
from ..services.ai_orchestrator import AIOrchestrator, AIProviderError
from .files import managed_path, safe_delete_record
from ..services.excel_engine import ExcelEngine, ExcelError
from ..services.report_generator import ReportGenerator

router = APIRouter(prefix="/api")


class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)
    email: str | None = Field(default=None, max_length=320)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=16, max_length=256)


class CreateUserRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class UserActiveRequest(BaseModel):
    active: bool


class MFAChallengeRequest(BaseModel):
    challenge: str = Field(min_length=1, max_length=2048, pattern=r"^[A-Za-z0-9._-]+$")
    code: str = Field(pattern=r"^\d{6}$")


class MFAActionRequest(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")


def _workbook(db: Session, workbook_id: int) -> Workbook:
    query = db.query(Workbook).filter(Workbook.id == workbook_id)
    if settings.auth_mode == "accounts":
        owner_id = db.info.get("user_id")
        if not isinstance(owner_id, int):
            raise HTTPException(status_code=401, detail="Sign in to access this workbook.")
        query = query.filter(Workbook.owner_id == owner_id)
    workbook = query.first()
    if not workbook:
        raise HTTPException(status_code=404, detail="Workbook not found.")
    return workbook


def _owner_id(db: Session) -> int | None:
    if settings.auth_mode != "accounts":
        return None
    owner_id = db.info.get("user_id")
    if not isinstance(owner_id, int):
        raise HTTPException(status_code=401, detail="Sign in to access this resource.")
    return owner_id


def _account_storage_dir(name: str, db: Session) -> Path:
    directory = settings.storage_path / name
    owner_id = _owner_id(db)
    if owner_id is not None:
        directory = directory / str(owner_id)
    return directory


def _require_admin(request: Request) -> None:
    if settings.auth_mode != "accounts" or not getattr(request.state, "is_admin", False):
        raise HTTPException(status_code=403, detail="Administrator access is required.")


def _normalized_email(email: str) -> str:
    value = email.strip().casefold()
    if len(value) > 320 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    return value


def _path(workbook: Workbook) -> Path:
    return managed_path(workbook)


def _safe_storage_name(filename: str) -> str:
    safe = Path(filename).name
    stem = Path(safe).stem
    suffix = Path(safe).suffix.lower()
    if suffix not in {".xlsx", ".xls"}:
        raise HTTPException(status_code=400, detail="Unsupported Excel file. Use .xlsx or .xls.")
    return f"{uuid4().hex}_{stem[:80]}{suffix}"


@router.get("/health")
def health():
    return {"status": "ok", "app": settings.app_name}


@router.get("/auth/status")
def auth_status():
    configured = settings.auth_mode == "accounts" or len(settings.app_password) >= 16
    return {
        "configured": configured,
        "auth_mode": settings.auth_mode,
        "message": None if configured else "Set APP_PASSWORD to a unique value of at least 16 characters.",
    }


@router.post("/auth/login")
def auth_login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    email = payload.email.strip().casefold() if payload.email else ""
    client_host = request.client.host if request.client else "unknown"
    limit_keys = [(f"{client_host}:{email if settings.auth_mode == 'accounts' else 'single'}", 5)]
    if settings.auth_mode == "accounts":
        limit_keys.append((f"ip:{client_host}", 20))
    allowed_attempt = True
    for key, threshold in limit_keys:
        if not claim_login_attempt(db, key, max_attempts=threshold):
            allowed_attempt = False
    if not allowed_attempt:
        record_audit(db, None, "auth.login", target="local" if settings.auth_mode == "single" else "account",
                     outcome="rate_limited")
        db.commit()
        raise HTTPException(status_code=429, detail="Too many failed sign-in attempts. Try again in 15 minutes.")

    if settings.auth_mode == "single":
        if len(settings.app_password) < 16:
            raise HTTPException(
                status_code=503,
                detail="Set APP_PASSWORD to a unique value of at least 16 characters before signing in.",
            )
        if payload.email is not None or not hmac.compare_digest(payload.password, settings.app_password):
            record_audit(db, None, "auth.login", target="local", outcome="failure")
            db.commit()
            raise HTTPException(status_code=401, detail="The password or email is incorrect.")
        for key, _ in limit_keys:
            clear_login_failures(db, key)
        record_audit(db, None, "auth.login", target="local")
        db.commit()
        return {
            "access_token": issue_token(settings.app_password),
            "token_type": "bearer",
            "expires_in": 12 * 60 * 60,
        }

    if not email:
        record_audit(db, None, "auth.login", target="account", outcome="failure")
        db.commit()
        raise HTTPException(status_code=401, detail="The password or email is incorrect.")
    user = db.query(User).filter(User.email == email).first()
    password_valid = verify_password(user.password_hash if user else DUMMY_PASSWORD_HASH, payload.password)
    if not user or not user.is_active or not password_valid:
        record_audit(db, user.id if user else None, "auth.login", target="account", outcome="failure")
        db.commit()
        raise HTTPException(status_code=401, detail="The password or email is incorrect.")
    for key, _ in limit_keys:
        clear_login_failures(db, key)
    if user.totp_enabled and user.totp_secret_encrypted:
        challenge = issue_mfa_challenge(settings.jwt_secret_key, user.id, user.token_version)
        now = utcnow()
        db.query(MFAChallenge).filter(MFAChallenge.expires_at <= now).delete(synchronize_session=False)
        db.add(MFAChallenge(
            id=hashlib.sha256(challenge.encode("ascii")).hexdigest(),
            user_id=user.id,
            token_version=user.token_version,
            expires_at=now + timedelta(minutes=5),
        ))
        record_audit(db, user.id, "auth.mfa_challenge")
        db.commit()
        return {"mfa_required": True, "mfa_token": challenge}
    session = create_account_session(db, user)
    record_audit(db, user.id, "auth.login")
    db.commit()
    return session


@router.post("/auth/mfa/verify")
def verify_login_mfa(payload: MFAChallengeRequest, request: Request, db: Session = Depends(get_db)):
    claims = verify_mfa_challenge(payload.challenge, settings.jwt_secret_key)
    challenge_id = hashlib.sha256(payload.challenge.encode("ascii")).hexdigest()
    challenge = db.get(MFAChallenge, challenge_id) if claims else None
    user = db.get(User, claims["sub"]) if claims else None
    client_host = request.client.host if request.client else "unknown"
    limit_key = f"{client_host}:mfa:{claims['sub'] if claims else 'unknown'}"
    if not claim_login_attempt(db, limit_key):
        record_audit(db, user.id if user else None, "auth.mfa_verify", outcome="rate_limited")
        db.commit()
        raise HTTPException(status_code=429, detail="Too many verification attempts. Try again in 15 minutes.")
    if (
        claims is None
        or challenge is None
        or challenge.consumed_at is not None
        or challenge.expires_at <= utcnow()
        or challenge.token_version != claims["ver"]
        or user is None
        or not user.is_active
        or user.token_version != claims["ver"]
        or not user.totp_enabled
        or not user.totp_secret_encrypted
        or not verify_totp(decrypt_totp_secret(user.totp_secret_encrypted), payload.code)
    ):
        record_audit(db, user.id if user else None, "auth.mfa_verify", outcome="failure")
        db.commit()
        raise HTTPException(status_code=401, detail="The verification code is incorrect or expired.")

    clear_login_failures(db, limit_key)
    challenge.consumed_at = utcnow()
    session = create_account_session(db, user)
    record_audit(db, user.id, "auth.login")
    db.commit()
    return session


@router.post("/auth/logout")
def auth_logout(request: Request, db: Session = Depends(get_db)):
    user_id = getattr(request.state, "user_id", None)
    session_id = getattr(request.state, "session_id", None)
    if session_id:
        session_hash = hashlib.sha256(session_id.encode("ascii")).hexdigest()
        session = db.get(UserSession, session_hash)
        if session is not None:
            db.delete(session)
    record_audit(db, user_id, "auth.logout")
    db.commit()
    return {"logged_out": True}


@router.get("/auth/me")
def auth_me(request: Request, db: Session = Depends(get_db)):
    if settings.auth_mode == "single":
        return {"auth_mode": "single", "email": None, "is_admin": False, "must_change_password": False}
    user = db.get(User, getattr(request.state, "user_id", None))
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to access this resource.")
    return {
        "auth_mode": "accounts",
        "id": user.id,
        "email": user.email,
        "is_admin": user.is_admin,
        "must_change_password": user.must_change_password,
        "totp_enabled": user.totp_enabled,
    }


@router.post("/auth/change-password")
def auth_change_password(
    payload: ChangePasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    if settings.auth_mode != "accounts":
        raise HTTPException(status_code=404, detail="Account password changes are not enabled.")
    user = db.get(User, getattr(request.state, "user_id", None))
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to access this resource.")
    client_host = request.client.host if request.client else "unknown"
    limit_key = f"{client_host}:password-change:{user.id}"
    if not claim_login_attempt(db, limit_key):
        raise HTTPException(status_code=429, detail="Too many password attempts. Try again in 15 minutes.")
    if not verify_password(user.password_hash, payload.current_password):
        record_audit(db, user.id, "auth.password_change", outcome="failure")
        db.commit()
        raise HTTPException(status_code=422, detail="The current password is incorrect.")
    clear_login_failures(db, limit_key)
    if hmac.compare_digest(payload.current_password, payload.new_password):
        raise HTTPException(status_code=422, detail="Choose a new password different from the current password.")
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    user.token_version += 1
    db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)
    db.query(MFAChallenge).filter(MFAChallenge.user_id == user.id).delete(synchronize_session=False)
    db.commit()
    session = create_account_session(db, user)
    record_audit(db, user.id, "auth.password_change")
    db.commit()
    return session


@router.get("/auth/mfa")
def auth_mfa_status(request: Request, db: Session = Depends(get_db)):
    if settings.auth_mode != "accounts":
        raise HTTPException(status_code=404, detail="Authenticator MFA is available in account mode.")
    user = db.get(User, getattr(request.state, "user_id", None))
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to access this resource.")
    return {"enabled": user.totp_enabled, "pending_setup": bool(user.totp_pending_secret_encrypted)}


@router.post("/auth/mfa/setup")
def auth_mfa_setup(request: Request, db: Session = Depends(get_db)):
    if settings.auth_mode != "accounts":
        raise HTTPException(status_code=404, detail="Authenticator MFA is available in account mode.")
    user = db.get(User, getattr(request.state, "user_id", None))
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to access this resource.")
    if getattr(request.state, "must_change_password", False):
        raise HTTPException(status_code=403, detail="Change your temporary password before setting up MFA.")
    secret = generate_totp_secret()
    user.totp_pending_secret_encrypted = encrypt_totp_secret(secret)
    record_audit(db, user.id, "auth.mfa_setup_started")
    db.commit()
    return {"secret": secret, "otpauth_uri": totp_uri(secret, user.email)}


@router.post("/auth/mfa/confirm")
def auth_mfa_confirm(payload: MFAActionRequest, request: Request, db: Session = Depends(get_db)):
    if settings.auth_mode != "accounts":
        raise HTTPException(status_code=404, detail="Authenticator MFA is available in account mode.")
    user = db.get(User, getattr(request.state, "user_id", None))
    if user is None or not user.totp_pending_secret_encrypted:
        raise HTTPException(status_code=409, detail="Start authenticator setup before confirming it.")
    client_host = request.client.host if request.client else "unknown"
    limit_key = f"{client_host}:mfa-setup:{user.id}"
    if not claim_login_attempt(db, limit_key):
        raise HTTPException(status_code=429, detail="Too many authenticator attempts. Try again in 15 minutes.")
    secret = decrypt_totp_secret(user.totp_pending_secret_encrypted)
    if not verify_totp(secret, payload.code):
        record_audit(db, user.id, "auth.mfa_setup_confirm", outcome="failure")
        db.commit()
        raise HTTPException(status_code=422, detail="The authenticator code is incorrect.")
    clear_login_failures(db, limit_key)
    user.totp_secret_encrypted = user.totp_pending_secret_encrypted
    user.totp_pending_secret_encrypted = None
    user.totp_enabled = True
    user.token_version += 1
    db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)
    db.query(MFAChallenge).filter(MFAChallenge.user_id == user.id).delete(synchronize_session=False)
    session = create_account_session(db, user)
    record_audit(db, user.id, "auth.mfa_enabled")
    db.commit()
    return {**session, "enabled": True}


@router.post("/auth/mfa/disable")
def auth_mfa_disable(payload: MFAActionRequest, request: Request, db: Session = Depends(get_db)):
    if settings.auth_mode != "accounts":
        raise HTTPException(status_code=404, detail="Authenticator MFA is available in account mode.")
    user = db.get(User, getattr(request.state, "user_id", None))
    if user is None or not user.totp_enabled or not user.totp_secret_encrypted:
        raise HTTPException(status_code=409, detail="Authenticator MFA is not enabled.")
    client_host = request.client.host if request.client else "unknown"
    limit_key = f"{client_host}:mfa-disable:{user.id}"
    if not claim_login_attempt(db, limit_key):
        raise HTTPException(status_code=429, detail="Too many authenticator attempts. Try again in 15 minutes.")
    if not verify_totp(decrypt_totp_secret(user.totp_secret_encrypted), payload.code):
        record_audit(db, user.id, "auth.mfa_disable", outcome="failure")
        db.commit()
        raise HTTPException(status_code=422, detail="The authenticator code is incorrect.")
    clear_login_failures(db, limit_key)
    user.totp_secret_encrypted = None
    user.totp_pending_secret_encrypted = None
    user.totp_enabled = False
    user.token_version += 1
    db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)
    db.query(MFAChallenge).filter(MFAChallenge.user_id == user.id).delete(synchronize_session=False)
    session = create_account_session(db, user)
    record_audit(db, user.id, "auth.mfa_disabled")
    db.commit()
    return {**session, "enabled": False}


@router.get("/admin/users")
def list_users(request: Request, db: Session = Depends(get_db)):
    _require_admin(request)
    users = db.query(User).order_by(User.created_at.asc(), User.id.asc()).all()
    return [{
        "id": user.id,
        "email": user.email,
        "is_admin": user.is_admin,
        "is_active": user.is_active,
        "must_change_password": user.must_change_password,
        "totp_enabled": user.totp_enabled,
        "created_at": user.created_at,
    } for user in users]


@router.post("/admin/users")
def create_user(payload: CreateUserRequest, request: Request, db: Session = Depends(get_db)):
    _require_admin(request)
    email = _normalized_email(payload.email)
    if db.query(User.id).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An account with that email already exists.")
    temporary_password = secrets.token_urlsafe(24)
    user = User(
        email=email,
        password_hash=hash_password(temporary_password),
        is_admin=False,
        is_active=True,
        must_change_password=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    record_audit(db, getattr(request.state, "user_id", None), "admin.user_create", target=str(user.id))
    db.commit()
    return {"id": user.id, "email": user.email, "temporary_password": temporary_password}


@router.patch("/admin/users/{user_id}/active")
def set_user_active(
    user_id: int,
    payload: UserActiveRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    _require_admin(request)
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    requester_id = getattr(request.state, "user_id", None)
    if not payload.active and user.id == requester_id:
        raise HTTPException(status_code=422, detail="You cannot disable your own account.")
    if not payload.active and user.is_admin:
        active_admins = db.query(User).filter(User.is_admin.is_(True), User.is_active.is_(True)).count()
        if active_admins <= 1:
            raise HTTPException(status_code=422, detail="The last active administrator cannot be disabled.")
    user.is_active = payload.active
    user.token_version += 1
    db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)
    db.query(MFAChallenge).filter(MFAChallenge.user_id == user.id).delete(synchronize_session=False)
    db.commit()
    record_audit(db, requester_id, "admin.user_activate" if payload.active else "admin.user_deactivate",
                 target=str(user.id))
    db.commit()
    return {"id": user.id, "email": user.email, "is_active": user.is_active}


@router.post("/admin/users/{user_id}/reset-password")
def reset_user_password(user_id: int, request: Request, db: Session = Depends(get_db)):
    _require_admin(request)
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    temporary_password = secrets.token_urlsafe(24)
    user.password_hash = hash_password(temporary_password)
    user.must_change_password = True
    user.token_version += 1
    db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)
    db.query(MFAChallenge).filter(MFAChallenge.user_id == user.id).delete(synchronize_session=False)
    db.commit()
    record_audit(db, getattr(request.state, "user_id", None), "admin.password_reset", target=str(user.id))
    db.commit()
    return {"id": user.id, "email": user.email, "temporary_password": temporary_password}


@router.post("/admin/users/{user_id}/reset-mfa")
def reset_user_mfa(user_id: int, request: Request, db: Session = Depends(get_db)):
    _require_admin(request)
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    user.totp_enabled = False
    user.totp_secret_encrypted = None
    user.totp_pending_secret_encrypted = None
    user.token_version += 1
    db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)
    db.query(MFAChallenge).filter(MFAChallenge.user_id == user.id).delete(synchronize_session=False)
    db.commit()
    record_audit(db, getattr(request.state, "user_id", None), "admin.mfa_reset", target=str(user.id))
    db.commit()
    return {"id": user.id, "totp_enabled": False}


@router.get("/ai/usage")
def ai_usage(request: Request, db: Session = Depends(get_db)):
    user_id = getattr(request.state, "user_id", None)
    return get_ai_usage(db, user_id, bool(getattr(request.state, "is_admin", False)))


@router.get("/admin/ai-usage")
def admin_ai_usage(request: Request, db: Session = Depends(get_db)):
    _require_admin(request)
    period = get_ai_usage(db, None)["period_start"]
    period_start = date.fromisoformat(str(period))
    usage_rows = db.query(AIUsage).filter(AIUsage.period_start == period_start).all()
    usage_by_owner = {item.owner_key: item for item in usage_rows}
    users = db.query(User).order_by(User.email.asc()).all()
    result = []
    for user in users:
        item = usage_by_owner.get(user.id)
        result.append({
            "user_id": user.id,
            "email": user.email,
            "is_admin": user.is_admin,
            "request_count": item.request_count if item else 0,
            "quota_used": item.quota_count if item else 0,
            "remaining": None if user.is_admin and settings.ai_admin_bypass_quota else max(
                0, settings.ai_monthly_request_limit - (item.quota_count if item else 0),
            ),
            "denied_count": item.denied_count if item else 0,
        })
    local_item = usage_by_owner.get(0)
    if local_item:
        result.append({
            "user_id": None,
            "email": "Local single-user mode",
            "is_admin": False,
            "request_count": local_item.request_count,
            "quota_used": local_item.quota_count,
            "remaining": max(0, settings.ai_monthly_request_limit - local_item.quota_count),
            "denied_count": local_item.denied_count,
        })
    return {"period_start": period_start, "monthly_limit": settings.ai_monthly_request_limit, "users": result}


@router.get("/admin/audit")
def admin_audit(request: Request, limit: int = Query(default=100, ge=1, le=500),
                db: Session = Depends(get_db)):
    _require_admin(request)
    rows = db.query(AuditEvent, User.email).outerjoin(User, AuditEvent.user_id == User.id).order_by(
        AuditEvent.occurred_at.desc(), AuditEvent.id.desc(),
    ).limit(limit).all()
    return [{
        "id": event.id,
        "user_id": event.user_id,
        "email": email,
        "action": event.action,
        "target": event.target,
        "outcome": event.outcome,
        "occurred_at": event.occurred_at,
    } for event, email in rows]


@router.get("/auth/verify")
def auth_verify():
    return {"authenticated": True}


@router.get("/projects")
def list_projects(db: Session = Depends(get_db)):
    query = db.query(Project)
    owner_id = _owner_id(db)
    if owner_id is not None:
        query = query.filter(Project.owner_id == owner_id)
    projects = query.order_by(Project.updated_at.desc()).all()
    result = []
    for project in projects:
        workbook_query = db.query(Workbook.id).filter(Workbook.project_id == project.id)
        if owner_id is not None:
            workbook_query = workbook_query.filter(Workbook.owner_id == owner_id)
        result.append({
            "id": project.id,
            "name": project.name,
            "description": project.description,
            "updated_at": project.updated_at,
            "workbook_count": workbook_query.count(),
        })
    return result


@router.post("/workbooks/upload")
async def upload_workbook(file: UploadFile = File(...), project_id: int | None = None,
                          db: Session = Depends(get_db)):
    owner_id = _owner_id(db)
    if not file.filename:
        raise HTTPException(status_code=400, detail="A workbook file is required.")
    try:
        stored_name = _safe_storage_name(file.filename)
    except HTTPException:
        raise
    upload_dir = _account_storage_dir("uploads", db)
    upload_dir.mkdir(parents=True, exist_ok=True)
    target = upload_dir / stored_name
    size = 0
    with target.open("wb") as output:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > settings.max_upload_bytes:
                target.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="Workbook exceeds the configured size limit.")
            output.write(chunk)
    try:
        if target.suffix.lower() == ".xls":
            converted = target.with_suffix(".xlsx")
            try:
                source = pd.ExcelFile(target)
                with pd.ExcelWriter(converted, engine="openpyxl") as writer:
                    for sheet in source.sheet_names:
                        pd.read_excel(source, sheet_name=sheet).to_excel(writer, sheet_name=sheet, index=False)
            except Exception as exc:
                target.unlink(missing_ok=True)
                raise ExcelError("The .xls workbook could not be converted.") from exc
            target.unlink(missing_ok=True)
            target = converted
        sheets = ExcelEngine.worksheet_names(target)
    except ExcelError as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc))
    display_filename = Path(file.filename).with_suffix(".xlsx").name if file.filename.lower().endswith(".xls") else file.filename
    if project_id is not None and settings.auth_mode == "accounts":
        project = db.query(Project).filter(Project.id == project_id, Project.owner_id == owner_id).first()
        if project is None:
            target.unlink(missing_ok=True)
            raise HTTPException(status_code=404, detail="Project not found.")
    workbook = Workbook(
        project_id=project_id,
        owner_id=owner_id,
        filename=display_filename,
        file_path=str(target),
        file_size=size,
    )
    db.add(workbook)
    db.commit()
    db.refresh(workbook)
    return {"id": workbook.id, "filename": workbook.filename, "original_filename": file.filename, "file_size": size,
            "worksheet_names": sheets, "uploaded_at": workbook.uploaded_at}


@router.get("/workbooks")
def list_workbooks(db: Session = Depends(get_db)):
    query = db.query(Workbook)
    owner_id = _owner_id(db)
    if owner_id is not None:
        query = query.filter(Workbook.owner_id == owner_id)
    items = query.order_by(Workbook.uploaded_at.desc()).all()
    return [
        {"id": item.id, "filename": item.filename, "file_size": item.file_size,
         "uploaded_at": item.uploaded_at,
         "worksheet_names": ExcelEngine.worksheet_names(_path(item)) if _path(item).is_file() else []}
        for item in items if Path(item.filename).suffix.lower() in {".xlsx", ".xls", ".csv"}
    ]


@router.get("/workbooks/{workbook_id}")
def get_workbook(workbook_id: int, db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    if Path(item.filename).suffix.lower() not in {".xlsx", ".xls", ".csv"}:
        raise HTTPException(status_code=415, detail="This file is not a spreadsheet workbook.")
    path = _path(item)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Workbook file not found.")
    try:
        worksheet_names = ExcelEngine.worksheet_names(path)
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"id": item.id, "filename": item.filename, "file_size": item.file_size,
            "uploaded_at": item.uploaded_at, "worksheet_names": worksheet_names}


@router.delete("/workbooks/{workbook_id}")
def delete_workbook(workbook_id: int, db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    return safe_delete_record(db, item)


@router.get("/workbooks/{workbook_id}/sheets")
def workbook_sheets(workbook_id: int, db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    path = _path(item)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Workbook file not found.")
    try:
        worksheet_names = ExcelEngine.worksheet_names(path)
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"worksheet_names": worksheet_names}


@router.post("/workbooks/{workbook_id}/sheets")
def create_worksheet(workbook_id: int, payload: dict[str, Any], db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    try:
        result = ExcelEngine.create_sheet(_path(item), str(payload.get("sheet_name", "")))
        return {**result, "worksheet_names": ExcelEngine.worksheet_names(_path(item))}
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.patch("/workbooks/{workbook_id}/sheets/{sheet_name}")
def rename_worksheet(workbook_id: int, sheet_name: str, payload: dict[str, Any],
                     db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    try:
        result = ExcelEngine.rename_sheet(_path(item), sheet_name, str(payload.get("new_name", "")))
        return {**result, "worksheet_names": ExcelEngine.worksheet_names(_path(item))}
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/workbooks/{workbook_id}/sheets/{sheet_name}")
def delete_worksheet(workbook_id: int, sheet_name: str, db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    try:
        result = ExcelEngine.delete_sheet(_path(item), sheet_name)
        return {**result, "worksheet_names": ExcelEngine.worksheet_names(_path(item))}
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/workbooks/{workbook_id}/sheets/{sheet_name}")
def read_sheet(workbook_id: int, sheet_name: str, db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    try:
        data = ExcelEngine.read_sheet(_path(item), sheet_name)
    except ExcelError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"workbook_id": workbook_id, **data}


@router.put("/workbooks/{workbook_id}/sheets/{sheet_name}")
def update_sheet(workbook_id: int, sheet_name: str, payload: dict[str, Any],
                 db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    updates = payload.get("updates")
    if not isinstance(updates, list):
        raise HTTPException(status_code=422, detail="updates must be a list.")
    try:
        return ExcelEngine.update_cells(_path(item), sheet_name, updates)
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/workbooks/{workbook_id}/save")
def save_sheet(workbook_id: int, sheet_name: str, records: list[dict[str, Any]],
               db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    try:
        return ExcelEngine.save_sheet(_path(item), sheet_name, records)
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/workbooks/{workbook_id}/sheets/{sheet_name}/rows")
def delete_sheet_rows(workbook_id: int, sheet_name: str, payload: dict[str, Any],
                      db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    rows = payload.get("rows")
    if not isinstance(rows, list) or not all(isinstance(row, int) for row in rows):
        raise HTTPException(status_code=422, detail="rows must be a list of worksheet row numbers.")
    try:
        return ExcelEngine.delete_rows(_path(item), sheet_name, rows)
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/workbooks/{workbook_id}/sheets/{sheet_name}/columns/{column_name}")
def delete_sheet_column(workbook_id: int, sheet_name: str, column_name: str,
                        db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    try:
        return ExcelEngine.delete_column(_path(item), sheet_name, column_name)
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/workbooks/{workbook_id}/sheets/{sheet_name}/formulas")
def apply_formula(workbook_id: int, sheet_name: str, payload: dict[str, Any],
                  db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    try:
        return ExcelEngine.apply_formula(_path(item), sheet_name, str(payload.get("cell", "")),
                                         str(payload.get("formula", "")))
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/workbooks/{workbook_id}/sheets/{sheet_name}/format")
def format_cells(workbook_id: int, sheet_name: str, payload: dict[str, Any],
                 db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    try:
        return ExcelEngine.format_cells(_path(item), sheet_name, str(payload.get("range", "")),
                                        payload.get("formatting", {}))
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/workbooks/{workbook_id}/sheets/{sheet_name}/dimension")
def set_sheet_dimension(workbook_id: int, sheet_name: str, payload: dict[str, Any],
                        db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    dimension_type = str(payload.get("type", "column")).lower()
    dimension_value = str(payload.get("index", ""))
    dimension = f"ROW:{dimension_value}" if dimension_type == "row" else dimension_value
    try:
        return ExcelEngine.set_dimension(_path(item), sheet_name, dimension, float(payload.get("size", 0)))
    except (ExcelError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/workbooks/{workbook_id}/export")
def export_workbook(workbook_id: int, db: Session = Depends(get_db)):
    item = _workbook(db, workbook_id)
    export_dir = _account_storage_dir("exports", db)
    export_dir.mkdir(parents=True, exist_ok=True)
    destination = export_dir / f"{item.id}_{uuid4().hex}.xlsx"
    download_filename = Path(item.filename.replace("\\", "/")).name
    if download_filename.lower().endswith(".csv"):
        download_filename = f"{Path(download_filename).stem}.xlsx"
    if not download_filename or download_filename in {".", ".."}:
        download_filename = f"workbook-{item.id}.xlsx"
    try:
        path = ExcelEngine.export_copy(_path(item), destination)
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return FileResponse(path, filename=download_filename,
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.post("/clean/duplicates")
def remove_duplicates(payload: dict[str, Any], db: Session = Depends(get_db)):
    workbook_id = payload.get("workbook_id")
    sheet_name = payload.get("sheet_name")
    subset = payload.get("subset")
    if not workbook_id or not sheet_name:
        raise HTTPException(status_code=422, detail="workbook_id and sheet_name are required.")
    item = _workbook(db, int(workbook_id))
    try:
        return ExcelEngine.remove_duplicates(_path(item), str(sheet_name),
                                             subset if isinstance(subset, list) else None)
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/clean/missing-values")
def clean_missing(payload: dict[str, Any], db: Session = Depends(get_db)):
    workbook_id = payload.get("workbook_id")
    sheet_name = payload.get("sheet_name")
    if not workbook_id or not sheet_name:
        raise HTTPException(status_code=422, detail="workbook_id and sheet_name are required.")
    item = _workbook(db, int(workbook_id))
    try:
        return ExcelEngine.clean_missing(_path(item), str(sheet_name),
                                         str(payload.get("strategy", "drop_rows")),
                                         payload.get("fill_value"), payload.get("columns"))
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/clean/empty-rows")
def remove_empty_rows(payload: dict[str, Any], db: Session = Depends(get_db)):
    workbook_id = payload.get("workbook_id")
    sheet_name = payload.get("sheet_name")
    if not workbook_id or not sheet_name:
        raise HTTPException(status_code=422, detail="workbook_id and sheet_name are required.")
    item = _workbook(db, int(workbook_id))
    try:
        return ExcelEngine.empty_rows(_path(item), str(sheet_name))
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/clean/empty-columns")
def remove_empty_columns(payload: dict[str, Any], db: Session = Depends(get_db)):
    workbook_id = payload.get("workbook_id")
    sheet_name = payload.get("sheet_name")
    if not workbook_id or not sheet_name:
        raise HTTPException(status_code=422, detail="workbook_id and sheet_name are required.")
    item = _workbook(db, int(workbook_id))
    try:
        return ExcelEngine.remove_empty_columns(_path(item), str(sheet_name))
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/clean/inspect")
def inspect_sheet(payload: dict[str, Any], db: Session = Depends(get_db)):
    workbook_id = payload.get("workbook_id")
    sheet_name = payload.get("sheet_name")
    if not workbook_id or not sheet_name:
        raise HTTPException(status_code=422, detail="workbook_id and sheet_name are required.")
    item = _workbook(db, int(workbook_id))
    try:
        return ExcelEngine.inspect_data(_path(item), str(sheet_name))
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/clean/standardize")
def standardize(payload: dict[str, Any], db: Session = Depends(get_db)):
    workbook_id = payload.get("workbook_id")
    sheet_name = payload.get("sheet_name")
    if not workbook_id or not sheet_name:
        raise HTTPException(status_code=422, detail="workbook_id and sheet_name are required.")
    item = _workbook(db, int(workbook_id))
    try:
        return ExcelEngine.standardize(_path(item), str(sheet_name), payload.get("operations"))
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/analytics/summary")
def analytics_summary(payload: dict[str, Any], db: Session = Depends(get_db)):
    item = _workbook(db, int(payload["workbook_id"]))
    try:
        return ExcelEngine.summary(_path(item), str(payload["sheet_name"]))
    except (KeyError, ExcelError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/analytics/group")
def analytics_group(payload: dict[str, Any], db: Session = Depends(get_db)):
    try:
        item = _workbook(db, int(payload["workbook_id"]))
        return ExcelEngine.group_data(
            _path(item), str(payload["sheet_name"]), str(payload["group_by"]),
            str(payload["value_column"]), str(payload.get("operation", "sum")),
        )
    except (KeyError, TypeError, ValueError, ExcelError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/analytics/chart-data")
def analytics_chart(payload: dict[str, Any], db: Session = Depends(get_db)):
    item = _workbook(db, int(payload["workbook_id"]))
    try:
        return ExcelEngine.chart_data(_path(item), str(payload["sheet_name"]),
                                      str(payload["x_axis"]), str(payload["y_axis"]))
    except (KeyError, ExcelError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/ai/settings")
def ai_settings():
    return AIOrchestrator.settings_status()


@router.put("/ai/settings")
def update_ai_settings(payload: AISettingsUpdate, request: Request, db: Session = Depends(get_db)):
    if settings.auth_mode == "accounts":
        _require_admin(request)
    try:
        result = AIOrchestrator.configure(payload)
        record_audit(db, getattr(request.state, "user_id", None), "ai.settings_update")
        db.commit()
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/ai/test-connection")
async def ai_test_connection(request: Request):
    if settings.auth_mode == "accounts":
        _require_admin(request)
    try:
        return await AIOrchestrator.test_connection()
    except AIProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/ai/chat")
async def ai_chat(payload: AIChatRequest, db: Session = Depends(get_db)):
    path = None
    workbook_name = payload.workbook_name
    if payload.workbook_id is not None:
        item = _workbook(db, payload.workbook_id)
        path = _path(item)
        workbook_name = item.filename
    if path and not payload.sheet_name:
        raise HTTPException(status_code=422, detail="Select a worksheet before asking a question.")
    try:
        return await AIOrchestrator.chat(
            path, workbook_name, payload.sheet_name, payload.message,
            payload.selected_rows, payload.selected_columns,
            [turn.model_dump() for turn in payload.history],
        )
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/ai/formula")
async def ai_formula(payload: FormulaRequest, db: Session = Depends(get_db)):
    path = None
    if payload.workbook_id is not None:
        item = _workbook(db, payload.workbook_id)
        path = _path(item)
        if not payload.sheet_name:
            raise HTTPException(status_code=422, detail="Select a worksheet for formula generation.")
    try:
        return await AIOrchestrator.generate_formula(
            payload.description, path, payload.sheet_name, payload.selected_cell,
        )
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/ai/analyze")
async def ai_analyze(payload: WorkbookAIRequest, db: Session = Depends(get_db)):
    item = _workbook(db, payload.workbook_id)
    try:
        return await AIOrchestrator.analyze(
            _path(item), payload.sheet_name, item.filename,
            payload.selected_rows, payload.selected_columns,
        )
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/ai/clean-suggestions")
def clean_suggestions(payload: WorkbookAIRequest, db: Session = Depends(get_db)):
    item = _workbook(db, payload.workbook_id)
    try:
        return AIOrchestrator.cleaning_suggestions(_path(item), payload.sheet_name)
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/ai/chart-recommendation")
async def ai_chart_recommendation(payload: ChartRecommendationRequest, db: Session = Depends(get_db)):
    item = _workbook(db, payload.workbook_id)
    try:
        return await AIOrchestrator.recommend_chart(
            _path(item), payload.sheet_name, payload.question, item.filename,
        )
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/ai/execute-action")
def ai_execute_action(payload: ExecuteActionRequest, db: Session = Depends(get_db)):
    if not payload.confirmed:
        raise HTTPException(status_code=409, detail="Confirm the preview before executing this action.")
    item = _workbook(db, payload.workbook_id)
    path = _path(item)
    try:
        preview = AIOrchestrator.preview_action(path, payload.sheet_name, payload.action)
        recovery_token = None
        if preview.get("will_modify_workbook"):
            recovery_token = AIOrchestrator.create_recovery_backup(
                item.id, path, _account_storage_dir("ai-backups", db),
            )
        try:
            result = AIOrchestrator.execute_action(path, payload.sheet_name, payload.action)
        except (ExcelError, ValueError, OSError, KeyError, TypeError):
            if recovery_token:
                AIOrchestrator.restore_backup(item.id, path, recovery_token)
            raise
        if recovery_token:
            result["recovery_token"] = recovery_token
        return result
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/ai/undo-action")
def ai_undo_action(payload: UndoActionRequest, db: Session = Depends(get_db)):
    item = _workbook(db, payload.workbook_id)
    try:
        AIOrchestrator.restore_backup(item.id, _path(item), payload.recovery_token)
        return {"restored": True, "message": "The workbook was restored to its pre-action version."}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/compare")
async def compare_workbooks(left: UploadFile = File(...), right: UploadFile = File(...),
                            left_sheet: str = Query(...), right_sheet: str = Query(...),
                            key_columns: str = ""):
    temp_paths: list[Path] = []
    for upload in (left, right):
        if not upload.filename or Path(upload.filename).suffix.lower() not in {".xlsx", ".xls"}:
            raise HTTPException(status_code=400, detail="Both workbooks must be Excel files.")
        suffix = Path(upload.filename).suffix.lower()
        with NamedTemporaryFile(delete=False, suffix=suffix) as temp:
            temp_paths.append(Path(temp.name))
            content = await upload.read()
            if len(content) > settings.max_upload_bytes:
                raise HTTPException(status_code=413, detail="Workbook exceeds the configured size limit.")
            temp.write(content)
    try:
        keys = [key.strip() for key in key_columns.split(",") if key.strip()]
        return ExcelEngine.compare(temp_paths[0], left_sheet, temp_paths[1], right_sheet, keys)
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        for path in temp_paths:
            path.unlink(missing_ok=True)


@router.post("/reports/generate")
def generate_report(payload: dict[str, Any], db: Session = Depends(get_db)):
    workbook_id = payload.get("workbook_id")
    if workbook_id:
        item = _workbook(db, int(workbook_id))
        sheet_name = str(payload.get("sheet_name", ""))
        sheet_name = sheet_name or ExcelEngine.worksheet_names(_path(item))[0]
        data = ExcelEngine.read_sheet(_path(item), sheet_name)["rows"]
        summary = ExcelEngine.summary(_path(item), sheet_name)
        name = item.filename
    else:
        data = payload.get("data", [])
        summary = payload.get("summary", {})
        name = str(payload.get("workbook_name", "Workbook"))
    report_type = str(payload.get("report_type", "pdf")).lower()
    title = str(payload.get("title", "Excel Analysis Report"))
    report_dir = _account_storage_dir("reports", db)
    report_dir.mkdir(parents=True, exist_ok=True)
    if report_type == "excel":
        destination = report_dir / f"{uuid4().hex}_report.xlsx"
        path = ReportGenerator.generate_excel(title, name, summary, data, destination)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        destination = report_dir / f"{uuid4().hex}_report.pdf"
        path = ReportGenerator.generate_pdf(title, name, summary, data, destination)
        media = "application/pdf"
    return {"id": path.stem, "title": title, "filename": path.name,
            "download_url": f"/api/reports/{path.name}/download", "media_type": media}


@router.get("/reports")
def list_reports(db: Session = Depends(get_db)):
    report_dir = _account_storage_dir("reports", db)
    report_dir.mkdir(parents=True, exist_ok=True)
    return [{"filename": path.name, "download_url": f"/api/reports/{path.name}/download",
             "size": path.stat().st_size}
            for path in sorted(report_dir.iterdir(), key=lambda item: item.stat().st_mtime, reverse=True)
            if path.is_file() and path.suffix.lower() in {".pdf", ".xlsx"}]


@router.get("/reports/{filename}/download")
def download_report(filename: str, db: Session = Depends(get_db)):
    if Path(filename).name != filename or Path(filename).suffix.lower() not in {".pdf", ".xlsx"}:
        raise HTTPException(status_code=400, detail="Invalid report file.")
    path = _account_storage_dir("reports", db) / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Report not found.")
    media = "application/pdf" if path.suffix.lower() == ".pdf" else \
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return FileResponse(path, filename=filename, media_type=media)
