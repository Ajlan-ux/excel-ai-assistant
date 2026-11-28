import hashlib
import time
import uuid

from cryptography.fernet import Fernet
import httpx

from conftest import UnauthenticatedTestClient
from backend.app.core.auth import hash_password
from backend.app.core.config import settings
from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.project import AIUsage, LoginRateLimit, MFAChallenge, User
from backend.app.services.ai_orchestrator import AIOrchestrator
from backend.app.core.security import verify_totp


def _new_user(*, is_admin: bool = False) -> tuple[str, str, int]:
    email = f"{uuid.uuid4().hex}@example.test"
    password = "test-account-password-2026"
    with SessionLocal() as db:
        user = User(email=email, password_hash=hash_password(password), is_admin=is_admin)
        db.add(user)
        db.commit()
        db.refresh(user)
        return email, password, user.id


def _login(client, email: str, password: str):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def _code(secret: str) -> str:
    counter = int(time.time()) // 30
    import base64
    import hmac
    import struct

    key = base64.b32decode(secret + ("=" * (-len(secret) % 8)))
    digest = hmac.new(key, struct.pack(">Q", counter), "sha1").digest()
    offset = digest[-1] & 15
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 1_000_000:06d}"


def test_totp_enrollment_login_challenge_and_server_logout(monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "accounts")
    monkeypatch.setattr(settings, "jwt_secret_key", "test-signing-key-with-at-least-32-characters")
    monkeypatch.setattr(settings, "allow_remote_clients", True)
    monkeypatch.setattr(settings, "mfa_encryption_key", Fernet.generate_key().decode("ascii"))
    email, password, user_id = _new_user()
    client = UnauthenticatedTestClient(app, client=("198.51.100.91", 50000))

    initial_login = _login(client, email, password)
    assert initial_login.status_code == 200
    client.headers["Authorization"] = f"Bearer {initial_login.json()['access_token']}"

    setup = client.post("/api/auth/mfa/setup")
    assert setup.status_code == 200
    secret = setup.json()["secret"]
    with SessionLocal() as db:
        user = db.get(User, user_id)
        assert user is not None
        assert secret not in user.totp_pending_secret_encrypted

    code = _code(secret)
    assert verify_totp(secret, code)
    confirmed = client.post("/api/auth/mfa/confirm", json={"code": code})
    assert confirmed.status_code == 200
    assert confirmed.json()["enabled"] is True
    client.headers["Authorization"] = f"Bearer {confirmed.json()['access_token']}"
    assert client.get("/api/auth/me").json()["totp_enabled"] is True

    assert client.post("/api/auth/logout").json() == {"logged_out": True}
    assert client.get("/api/auth/me").status_code == 401
    client.headers.pop("Authorization", None)

    second_login = _login(client, email, password)
    assert second_login.status_code == 200
    challenge = second_login.json()["mfa_token"]
    assert second_login.json()["mfa_required"] is True
    verified = client.post("/api/auth/mfa/verify", json={"challenge": challenge, "code": _code(secret)})
    assert verified.status_code == 200
    assert verified.json()["expires_in"] == settings.session_ttl_hours * 3600
    client.headers["Authorization"] = f"Bearer {verified.json()['access_token']}"
    assert client.get("/api/auth/me").status_code == 200

    replay = client.post("/api/auth/mfa/verify", json={"challenge": challenge, "code": _code(secret)})
    assert replay.status_code == 401
    with SessionLocal() as db:
        challenge_row = db.get(MFAChallenge, hashlib.sha256(challenge.encode("ascii")).hexdigest())
        assert challenge_row is not None
        assert challenge_row.consumed_at is not None


def test_login_throttle_is_database_backed_and_does_not_store_email(monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "accounts")
    monkeypatch.setattr(settings, "jwt_secret_key", "test-signing-key-with-at-least-32-characters")
    monkeypatch.setattr(settings, "allow_remote_clients", True)
    email, password, _ = _new_user()
    client = UnauthenticatedTestClient(app, client=("198.51.100.92", 50000))

    for _ in range(5):
        response = _login(client, email, "wrong-password-2026")
        assert response.status_code == 401
    assert _login(client, email, "wrong-password-2026").status_code == 429

    with SessionLocal() as db:
        stored_keys = [row.key_hash for row in db.query(LoginRateLimit).all()]
    assert email not in " ".join(stored_keys)


def test_ai_limits_are_per_user_and_test_connection_is_admin_only(monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "accounts")
    monkeypatch.setattr(settings, "jwt_secret_key", "test-signing-key-with-at-least-32-characters")
    monkeypatch.setattr(settings, "allow_remote_clients", True)
    monkeypatch.setattr(settings, "ai_monthly_request_limit", 1)
    monkeypatch.setattr(settings, "ai_admin_bypass_quota", False)
    admin_email, admin_password, admin_id = _new_user(is_admin=True)
    member_email, member_password, _ = _new_user()
    monkeypatch.setattr(AIOrchestrator, "_runtime", {
        "enabled": True,
        "provider": "openai",
        "api_base_url": "",
        "model": "test-model",
        "api_key": "test-key",
        "key_storage": "memory",
        "share_workbook_context": False,
    })

    class SuccessfulProviderClient:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def post(self, url, headers, json):
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "pong"}}]},
                request=httpx.Request("POST", url),
            )

    monkeypatch.setattr(httpx, "AsyncClient", SuccessfulProviderClient)
    admin_client = UnauthenticatedTestClient(app, client=("198.51.100.93", 50000))
    admin_login = _login(admin_client, admin_email, admin_password)
    assert admin_login.status_code == 200
    admin_client.headers["Authorization"] = f"Bearer {admin_login.json()['access_token']}"
    assert admin_client.post("/api/ai/test-connection").status_code == 200
    assert admin_client.post("/api/ai/test-connection").status_code == 429
    usage = admin_client.get("/api/ai/usage").json()
    assert usage["used"] == 1
    assert usage["remaining"] == 0
    assert usage["denied_count"] == 1

    member_client = UnauthenticatedTestClient(app, client=("198.51.100.94", 50000))
    member_login = _login(member_client, member_email, member_password)
    assert member_login.status_code == 200
    member_client.headers["Authorization"] = f"Bearer {member_login.json()['access_token']}"
    assert member_client.post("/api/ai/test-connection").status_code == 403

    with SessionLocal() as db:
        usage_row = db.query(AIUsage).filter(AIUsage.owner_key == admin_id).one()
        assert usage_row.request_count == 1
        assert usage_row.quota_count == 1
