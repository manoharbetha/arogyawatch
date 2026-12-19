"""FastAPI authentication for Supabase mode. Secrets stay on the server."""
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from starlette.middleware.trustedhost import TrustedHostMiddleware

import database

router = APIRouter(prefix="/api/v1", tags=["Session"])
bearer = HTTPBearer(auto_error=False)
PUBLIC = {"/", "/health", "/ready", "/demo", "/map/region.json"}
COOKIE = "arogya_session"


def auth_call(method, path, *, token=None, body=None):
    headers = {"apikey": database.settings.key}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        response = httpx.request(method, database.settings.url + "/auth/v1/" + path,
                                 headers=headers, json=body, timeout=6, trust_env=False)
        if response.status_code == 429:
            raise HTTPException(429, "Too many attempts. Try again later.")
        if response.status_code in (400, 401, 403, 422):
            raise HTTPException(401, "Sign in again with a valid account.")
        response.raise_for_status()
        return response.json() if response.content else {}
    except (httpx.HTTPError, ValueError, UnicodeError) as exc:
        raise HTTPException(503, "Authentication service unavailable.") from exc


def identity(token):
    # Ask Supabase to verify the access token. The role comes from our
    # administrator-managed allowlist, never from the browser's form fields.
    if not token or len(token) > 4000 or not token.isascii() or not token.isprintable():
        raise HTTPException(401, "Sign in to access this workspace.")
    data = auth_call("GET", "user", token=token)
    try:
        user_id = UUID(data["id"])
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(401, "Invalid account.") from exc
    account = database.member(user_id)
    if not account:
        raise HTTPException(403, "Your account has no active workspace membership.")
    return dict(account, user_id=user_id)


def require_user(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if not database.settings.cloud:
        request.state.user = {"role": "demo", "display_name": "Local demo", "user_id": None}
        return
    path = request.url.path
    if path in PUBLIC or (path == "/api/v1/session" and request.method in {"POST", "DELETE"}):
        return
    token = credentials.credentials if credentials else request.cookies.get(COOKIE)
    request.state.user = identity(token)


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=512)


def session_info(user):
    return {"role": user["role"], "display_name": user["display_name"],
            "storage": "Supabase PostgreSQL" if database.settings.cloud else "local SQLite",
            "swagger": database.settings.environment != "production"}


@router.get("/session", summary="Show current access level and storage")
def session(request: Request):
    return session_info(request.state.user)


@router.post("/session", include_in_schema=False)
def sign_in(login: Login, response: Response):
    if not database.settings.cloud:
        raise HTTPException(404)
    result = auth_call("POST", "token?grant_type=password",
                       body={"email": login.email, "password": login.password.get_secret_value()})
    try:
        token = result["access_token"]
        lifetime = min(3600, int(result["expires_in"]))
    except (TypeError, KeyError, ValueError) as exc:
        raise HTTPException(503, "Invalid sign-in response.") from exc
    user = identity(token)
    response.set_cookie(COOKIE, token, max_age=lifetime, httponly=True, samesite="strict",
                        secure=database.settings.origin.startswith("https://"))
    return session_info(user)


@router.delete("/session", include_in_schema=False)
def sign_out(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    revoked = False
    if database.settings.cloud and token:
        try:
            auth_call("POST", "logout?scope=local", token=token)
            revoked = True
        except HTTPException:
            pass  # Still clear the browser's cookie if Supabase is down.
    response.delete_cookie(COOKIE, secure=database.settings.origin.startswith("https://"),
                           httponly=True, samesite="strict")
    return {"signed_out": True, "session_revoked": revoked}


def configure(app):
    app.include_router(router)
    if database.settings.cloud:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=[urlsplit(database.settings.origin).hostname])

    @app.exception_handler(database.Unavailable)
    async def unavailable(request, error):
        return JSONResponse({"detail": "Database unavailable. Check setup and try again."}, status_code=503)

    @app.middleware("http")
    async def protect(request, call_next):
        origin = request.headers.get("origin")
        if database.settings.cloud and request.method not in ("GET", "HEAD", "OPTIONS"):
            browser = COOKIE in request.cookies or request.url.path == "/api/v1/session"
            if (origin or browser) and origin != database.settings.origin:
                return JSONResponse({"detail": "Untrusted request origin."}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path == "/demo":
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        return response

