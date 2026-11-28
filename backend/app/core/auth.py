import base64
import hashlib
import hmac
import json
import secrets
import time
from threading import RLock

TOKEN_TTL_SECONDS = 12 * 60 * 60
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_FAILURES = 5
PASSWORD_HASH_ITERATIONS = 600_000
_login_failures: dict[str, tuple[float, int]] = {}
_login_lock = RLock()


def issue_token(password: str, now: int | None = None) -> str:
    timestamp = int(time.time()) if now is None else now
    payload = f"{timestamp}.{secrets.token_urlsafe(24)}"
    signature = hmac.new(password.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    encoded = base64.urlsafe_b64encode(f"{payload}.{signature}".encode("utf-8")).decode("ascii")
    return encoded.rstrip("=")


def verify_token(token: str, password: str, now: int | None = None) -> bool:
    try:
        padded = token + ("=" * (-len(token) % 4))
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        payload, signature = decoded.rsplit(".", 1)
        timestamp_text, nonce = payload.split(".", 1)
        timestamp = int(timestamp_text)
        current_time = int(time.time()) if now is None else now
        if not nonce or timestamp > current_time or current_time - timestamp > TOKEN_TTL_SECONDS:
            return False
        expected = hmac.new(password.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, expected)
    except (ValueError, UnicodeDecodeError, base64.binascii.Error):
        return False


def hash_password(password: str) -> str:
    if not 16 <= len(password) <= 256:
        raise ValueError("Passwords must contain 16 to 256 characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PASSWORD_HASH_ITERATIONS,
        dklen=32,
    )
    return "$".join((
        "pbkdf2_sha256",
        str(PASSWORD_HASH_ITERATIONS),
        base64.urlsafe_b64encode(salt).decode("ascii").rstrip("="),
        base64.urlsafe_b64encode(digest).decode("ascii").rstrip("="),
    ))


def verify_password(password_hash: str, password: str) -> bool:
    try:
        scheme, iterations_text, salt_text, expected = password_hash.split("$")
        iterations = int(iterations_text)
        if scheme != "pbkdf2_sha256" or iterations != PASSWORD_HASH_ITERATIONS:
            return False
        salt = base64.urlsafe_b64decode(salt_text + ("=" * (-len(salt_text) % 4)))
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=32)
        actual = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
        return hmac.compare_digest(actual, expected)
    except (ValueError, UnicodeEncodeError, base64.binascii.Error):
        return False


DUMMY_PASSWORD_HASH = hash_password("unknown-account-password")


def issue_account_token(
    secret: str,
    user_id: int,
    token_version: int,
    now: int | None = None,
    *,
    session_id: str | None = None,
    ttl_seconds: int = TOKEN_TTL_SECONDS,
) -> str:
    timestamp = int(time.time()) if now is None else now
    claims = {
        "sub": user_id,
        "ver": token_version,
        "iat": timestamp,
        "exp": timestamp + ttl_seconds,
        "nonce": secrets.token_urlsafe(16),
    }
    if session_id is not None:
        claims["sid"] = session_id
    payload = base64.urlsafe_b64encode(
        json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"),
    ).decode("ascii").rstrip("=")
    signature = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def verify_account_token(
    token: str,
    secret: str,
    now: int | None = None,
) -> dict[str, int | str | None] | None:
    try:
        payload, signature = token.rsplit(".", 1)
        expected = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        decoded = base64.urlsafe_b64decode(payload + ("=" * (-len(payload) % 4)))
        claims = json.loads(decoded.decode("utf-8"))
        current_time = int(time.time()) if now is None else now
        if (
            not isinstance(claims, dict)
            or not isinstance(claims.get("sub"), int)
            or not isinstance(claims.get("ver"), int)
            or not isinstance(claims.get("iat"), int)
            or not isinstance(claims.get("exp"), int)
            or not claims.get("nonce")
            or ("sid" in claims and not isinstance(claims.get("sid"), str))
            or claims["iat"] > current_time
            or claims["exp"] <= current_time
            or claims["exp"] - claims["iat"] > TOKEN_TTL_SECONDS
        ):
            return None
        return {
            "sub": claims["sub"],
            "ver": claims["ver"],
            "exp": claims["exp"],
            "sid": claims.get("sid"),
        }
    except (ValueError, UnicodeDecodeError, base64.binascii.Error, json.JSONDecodeError):
        return None


def issue_mfa_challenge(secret: str, user_id: int, token_version: int, now: int | None = None) -> str:
    timestamp = int(time.time()) if now is None else now
    claims = {
        "sub": user_id,
        "ver": token_version,
        "iat": timestamp,
        "exp": timestamp + 300,
        "purpose": "mfa",
        "nonce": secrets.token_urlsafe(16),
    }
    payload = base64.urlsafe_b64encode(
        json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"),
    ).decode("ascii").rstrip("=")
    signature = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def verify_mfa_challenge(
    token: str,
    secret: str,
    now: int | None = None,
) -> dict[str, int] | None:
    try:
        payload, signature = token.rsplit(".", 1)
        expected = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        decoded = base64.urlsafe_b64decode(payload + ("=" * (-len(payload) % 4)))
        claims = json.loads(decoded.decode("utf-8"))
        current_time = int(time.time()) if now is None else now
        if (
            not isinstance(claims, dict)
            or claims.get("purpose") != "mfa"
            or not isinstance(claims.get("sub"), int)
            or not isinstance(claims.get("ver"), int)
            or not isinstance(claims.get("iat"), int)
            or not isinstance(claims.get("exp"), int)
            or not claims.get("nonce")
            or claims["iat"] > current_time
            or claims["exp"] <= current_time
            or claims["exp"] - claims["iat"] > 300
        ):
            return None
        return {"sub": claims["sub"], "ver": claims["ver"]}
    except (ValueError, UnicodeDecodeError, base64.binascii.Error, json.JSONDecodeError):
        return None


def login_is_limited(key: str, now: float | None = None) -> bool:
    current_time = time.monotonic() if now is None else now
    with _login_lock:
        entry = _login_failures.get(key)
        if entry is None:
            return False
        started, count = entry
        if current_time - started >= LOGIN_WINDOW_SECONDS:
            _login_failures.pop(key, None)
            return False
        return count >= LOGIN_MAX_FAILURES


def record_login_failure(key: str, now: float | None = None) -> None:
    current_time = time.monotonic() if now is None else now
    with _login_lock:
        started, count = _login_failures.get(key, (current_time, 0))
        if current_time - started >= LOGIN_WINDOW_SECONDS:
            started, count = current_time, 0
        _login_failures[key] = (started, count + 1)
        if len(_login_failures) > 10000:
            _login_failures.clear()


def clear_login_failures(key: str) -> None:
    with _login_lock:
        _login_failures.pop(key, None)
