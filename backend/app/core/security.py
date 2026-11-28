from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import struct
import time
from contextvars import ContextVar, Token
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from .auth import issue_account_token
from .config import settings
from .database import SessionLocal
from ..models.project import AIUsage, AuditEvent, LoginRateLimit, User, UserSession

LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_FAILURES = 5
_request_identity: ContextVar[tuple[int | None, bool] | None] = ContextVar(
    "excel_ai_request_identity",
    default=None,
)


def bind_request_identity(user_id: int | None, is_admin: bool) -> Token:
    return _request_identity.set((user_id, is_admin))


def reset_request_identity(token: Token) -> None:
    _request_identity.reset(token)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _rate_limit_hash(key: str) -> str:
    pepper = settings.jwt_secret_key or settings.app_password or "local-rate-limit"
    return hmac.new(pepper.encode("utf-8"), key.encode("utf-8"), hashlib.sha256).hexdigest()


def login_is_limited(
    db: Session,
    key: str,
    max_failures: int = LOGIN_MAX_FAILURES,
    now: datetime | None = None,
) -> bool:
    current_time = now or utcnow()
    key_hash = _rate_limit_hash(key)
    entry = db.get(LoginRateLimit, key_hash)
    if entry is None:
        return False
    if current_time - entry.window_started_at >= timedelta(seconds=LOGIN_WINDOW_SECONDS):
        db.delete(entry)
        db.commit()
        return False
    return entry.failure_count >= max_failures


def claim_login_attempt(
    db: Session,
    key: str,
    max_attempts: int = LOGIN_MAX_FAILURES,
    now: datetime | None = None,
) -> bool:
    current_time = now or utcnow()
    key_hash = _rate_limit_hash(key)
    row = db.execute(text("""
        INSERT INTO login_rate_limits (key_hash, window_started_at, failure_count)
        VALUES (:key_hash, :now, 1)
        ON CONFLICT(key_hash) DO UPDATE SET
            failure_count = CASE
                WHEN login_rate_limits.window_started_at <= :expired_before THEN 1
                ELSE login_rate_limits.failure_count + 1
            END,
            window_started_at = CASE
                WHEN login_rate_limits.window_started_at <= :expired_before THEN :now
                ELSE login_rate_limits.window_started_at
            END
        RETURNING failure_count
    """), {
        "key_hash": key_hash,
        "now": current_time,
        "expired_before": current_time - timedelta(seconds=LOGIN_WINDOW_SECONDS),
    }).scalar_one()
    db.commit()
    return row <= max_attempts


def record_login_failure(db: Session, key: str, now: datetime | None = None) -> None:
    current_time = now or utcnow()
    key_hash = _rate_limit_hash(key)
    db.execute(text("""
        INSERT INTO login_rate_limits (key_hash, window_started_at, failure_count)
        VALUES (:key_hash, :now, 1)
        ON CONFLICT(key_hash) DO UPDATE SET
            failure_count = CASE
                WHEN login_rate_limits.window_started_at <= :expired_before THEN 1
                ELSE login_rate_limits.failure_count + 1
            END,
            window_started_at = CASE
                WHEN login_rate_limits.window_started_at <= :expired_before THEN :now
                ELSE login_rate_limits.window_started_at
            END
    """), {
        "key_hash": key_hash,
        "now": current_time,
        "expired_before": current_time - timedelta(seconds=LOGIN_WINDOW_SECONDS),
    })
    db.commit()


def clear_login_failures(db: Session, key: str) -> None:
    entry = db.get(LoginRateLimit, _rate_limit_hash(key))
    if entry is not None:
        db.delete(entry)
        db.commit()


def record_audit(
    db: Session,
    user_id: int | None,
    action: str,
    *,
    target: str | None = None,
    outcome: str = "success",
    now: datetime | None = None,
) -> None:
    current_time = now or utcnow()
    cutoff = current_time - timedelta(days=settings.audit_retention_days)
    db.query(AuditEvent).filter(AuditEvent.occurred_at < cutoff).delete(synchronize_session=False)
    db.add(AuditEvent(
        user_id=user_id,
        action=action[:80],
        target=target[:160] if target else None,
        outcome=outcome[:24],
        occurred_at=current_time,
    ))


def encrypt_totp_secret(secret: str) -> str:
    if not settings.mfa_encryption_key:
        raise HTTPException(
            status_code=503,
            detail="Authenticator setup requires MFA_ENCRYPTION_KEY in the backend environment.",
        )
    try:
        cipher = Fernet(settings.mfa_encryption_key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise HTTPException(status_code=503, detail="MFA_ENCRYPTION_KEY is not a valid Fernet key.") from exc
    return cipher.encrypt(secret.encode("ascii")).decode("ascii")


def decrypt_totp_secret(encrypted: str) -> str:
    if not settings.mfa_encryption_key:
        raise HTTPException(
            status_code=503,
            detail="Authenticator setup requires MFA_ENCRYPTION_KEY in the backend environment.",
        )
    try:
        return Fernet(settings.mfa_encryption_key.encode("ascii")).decrypt(encrypted.encode("ascii")).decode("ascii")
    except (ValueError, UnicodeEncodeError, InvalidToken, UnicodeDecodeError) as exc:
        raise HTTPException(
            status_code=503,
            detail="The authenticator secret could not be decrypted. Check MFA_ENCRYPTION_KEY.",
        ) from exc


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def totp_uri(secret: str, account_name: str) -> str:
    issuer = quote(settings.app_name, safe="")
    label = quote(f"{settings.app_name}:{account_name}", safe="")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={issuer}"
        "&algorithm=SHA1&digits=6&period=30"
    )


def verify_totp(secret: str, code: str, now: int | None = None) -> bool:
    if not re.fullmatch(r"\d{6}", code):
        return False
    try:
        padded_secret = secret + ("=" * (-len(secret) % 8))
        key = base64.b32decode(padded_secret, casefold=True)
    except (ValueError, base64.binascii.Error):
        return False
    counter = (int(time.time()) if now is None else now) // 30
    for offset in (-1, 0, 1):
        digest = hmac.new(key, struct.pack(">Q", counter + offset), hashlib.sha1).digest()
        index = digest[-1] & 0x0F
        value = struct.unpack(">I", digest[index:index + 4])[0] & 0x7FFFFFFF
        expected = f"{value % 1_000_000:06d}"
        if hmac.compare_digest(code, expected):
            return True
    return False


def create_account_session(db: Session, user: User) -> dict[str, int | str]:
    now = utcnow()
    ttl_seconds = settings.session_ttl_hours * 60 * 60
    session_id = secrets.token_urlsafe(32)
    db.query(UserSession).filter(
        UserSession.user_id == user.id,
        UserSession.expires_at <= now,
    ).delete(synchronize_session=False)
    db.add(UserSession(
        id=hashlib.sha256(session_id.encode("ascii")).hexdigest(),
        user_id=user.id,
        token_version=user.token_version,
        expires_at=now + timedelta(seconds=ttl_seconds),
        created_at=now,
    ))
    db.commit()
    return {
        "access_token": issue_account_token(
            settings.jwt_secret_key,
            user.id,
            user.token_version,
            session_id=session_id,
            ttl_seconds=ttl_seconds,
        ),
        "token_type": "bearer",
        "expires_in": ttl_seconds,
    }


def ai_usage_period(now: datetime | None = None) -> date:
    current_time = now or utcnow()
    return date(current_time.year, current_time.month, 1)


def consume_ai_request(db: Session, user_id: int | None, is_admin: bool) -> None:
    bypass_quota = is_admin and settings.ai_admin_bypass_quota
    owner_key = user_id if isinstance(user_id, int) else 0
    period = ai_usage_period()
    now = utcnow()
    limit = settings.ai_monthly_request_limit
    db_result = db.execute(text("""
        INSERT INTO ai_usage (
            owner_key, period_start, request_count, quota_count, denied_count, last_allowed, updated_at
        ) VALUES (
            :owner_key, :period_start,
            CASE WHEN :bypass_quota = 1 OR :limit > 0 THEN 1 ELSE 0 END,
            CASE WHEN :bypass_quota = 1 THEN 0 WHEN :limit > 0 THEN 1 ELSE 0 END,
            CASE WHEN :bypass_quota = 1 OR :limit > 0 THEN 0 ELSE 1 END,
            CASE WHEN :bypass_quota = 1 OR :limit > 0 THEN 1 ELSE 0 END,
            :now
        )
        ON CONFLICT(owner_key, period_start) DO UPDATE SET
            request_count = ai_usage.request_count + CASE
                WHEN :bypass_quota = 1 OR ai_usage.quota_count < :limit THEN 1 ELSE 0
            END,
            quota_count = ai_usage.quota_count + CASE
                WHEN :bypass_quota = 1 THEN 0
                WHEN ai_usage.quota_count < :limit THEN 1
                ELSE 0
            END,
            denied_count = ai_usage.denied_count + CASE
                WHEN :bypass_quota = 1 OR ai_usage.quota_count < :limit THEN 0 ELSE 1
            END,
            last_allowed = CASE
                WHEN :bypass_quota = 1 OR ai_usage.quota_count < :limit THEN 1 ELSE 0
            END,
            updated_at = :now
        RETURNING request_count, quota_count, denied_count, last_allowed
    """), {
        "owner_key": owner_key,
        "period_start": period,
        "bypass_quota": int(bypass_quota),
        "limit": limit,
        "now": now,
    }).mappings().one()
    allowed = bool(db_result["last_allowed"])
    record_audit(
        db,
        user_id if isinstance(user_id, int) else None,
        "ai.provider_request",
        outcome="success" if allowed else "quota_exceeded",
        now=now,
    )
    db.commit()
    if not allowed:
        raise HTTPException(status_code=429, detail="Your monthly AI request limit has been reached.")


def charge_ai_request_for_current_context() -> None:
    identity = _request_identity.get()
    if identity is None:
        return
    with SessionLocal() as db:
        consume_ai_request(db, identity[0], identity[1])


def get_ai_usage(db: Session, user_id: int | None, is_admin: bool = False) -> dict[str, int | bool | None]:
    period = ai_usage_period()
    owner_key = user_id if isinstance(user_id, int) else 0
    usage = db.query(AIUsage).filter(
        AIUsage.owner_key == owner_key,
        AIUsage.period_start == period,
    ).first()
    quota_used = usage.quota_count if usage else 0
    admin_bypassed = is_admin and settings.ai_admin_bypass_quota
    return {
        "period_start": period.isoformat(),
        "monthly_limit": settings.ai_monthly_request_limit,
        "used": quota_used,
        "remaining": None if admin_bypassed else max(0, settings.ai_monthly_request_limit - quota_used),
        "request_count": usage.request_count if usage else 0,
        "denied_count": usage.denied_count if usage else 0,
        "admin_bypass": admin_bypassed,
    }
