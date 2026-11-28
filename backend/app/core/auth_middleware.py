import hashlib
import ipaddress

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .auth import verify_account_token, verify_token
from .config import settings
from .database import SessionLocal
from ..models.project import User, UserSession
from .security import bind_request_identity, reset_request_identity, utcnow


class LocalAuthMiddleware(BaseHTTPMiddleware):
    _public_api_paths = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/mfa/verify"}
    _password_change_paths = {"/api/auth/me", "/api/auth/change-password"}

    async def dispatch(self, request: Request, call_next) -> Response:
        client_host = request.client.host if request.client else ""
        try:
            is_loopback = ipaddress.ip_address(client_host).is_loopback
        except ValueError:
            is_loopback = False
        if not is_loopback and not settings.allow_remote_clients:
            return JSONResponse(status_code=403, content={"detail": "This service is available only on this computer."})

        if not request.url.path.startswith("/api") or request.method == "OPTIONS":
            return await call_next(request)

        if request.url.path not in self._public_api_paths:
            if settings.auth_mode == "single" and len(settings.app_password) < 16:
                return JSONResponse(
                    status_code=503,
                    content={"detail": "Set APP_PASSWORD in the project .env file before using the application."},
                )
            authorization = request.headers.get("authorization", "")
            scheme, _, token = authorization.partition(" ")
            if scheme.lower() != "bearer":
                return JSONResponse(status_code=401, content={"detail": "Sign in to access this resource."})
            if settings.auth_mode == "single":
                if not verify_token(token, settings.app_password):
                    return JSONResponse(status_code=401, content={"detail": "Sign in to access this resource."})
                request.state.user_id = None
                request.state.is_admin = False
            else:
                claims = verify_account_token(token, settings.jwt_secret_key)
                if claims is None:
                    return JSONResponse(status_code=401, content={"detail": "Sign in to access this resource."})
                with SessionLocal() as db:
                    user = db.get(User, claims["sub"])
                    if user is None or not user.is_active or user.token_version != claims["ver"]:
                        return JSONResponse(status_code=401, content={"detail": "Sign in to access this resource."})
                    session_id = claims.get("sid")
                    if session_id is not None:
                        session = db.get(
                            UserSession,
                            hashlib.sha256(session_id.encode("ascii")).hexdigest(),
                        )
                        if (
                            session is None
                            or session.user_id != user.id
                            or session.token_version != claims["ver"]
                            or session.expires_at <= utcnow()
                        ):
                            return JSONResponse(
                                status_code=401,
                                content={"detail": "Sign in to access this resource."},
                            )
                    if user.must_change_password and request.url.path not in self._password_change_paths:
                        return JSONResponse(
                            status_code=403,
                            content={"detail": "Change your temporary password before continuing."},
                        )
                    request.state.user_id = user.id
                    request.state.is_admin = user.is_admin
                    request.state.must_change_password = user.must_change_password
                    request.state.session_id = session_id

        identity_token = bind_request_identity(
            getattr(request.state, "user_id", None),
            bool(getattr(request.state, "is_admin", False)),
        )
        try:
            response = await call_next(request)
        finally:
            reset_request_identity(identity_token)
        if request.url.path.startswith("/api") or request.url.path == "/health":
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
