"""FastAPI login/logout router and authorization guards (login-only; signup disabled)."""

import asyncio
import logging
from collections import defaultdict, deque
from time import monotonic

from fastapi import APIRouter, HTTPException, Query, Request, Response, WebSocket
from pydantic import BaseModel, Field

from .security import generate_session_token
from .settings import auth_settings
from .store import AuthStore

logger = logging.getLogger("safar.auth")

_LOGIN_ATTEMPTS: dict[tuple[str, str], deque[float]] = defaultdict(deque)
_GUEST_ATTEMPTS: dict[str, deque[float]] = defaultdict(deque)
_MAX_RATE_LIMIT_KEYS = 4096


def _prune_rate_bucket(store: dict, now: float) -> None:
    if len(store) <= _MAX_RATE_LIMIT_KEYS:
        return
    for k, q in list(store.items()):
        while q and q[0] < now - 60:
            q.popleft()
        if not q:
            del store[k]
    if len(store) > _MAX_RATE_LIMIT_KEYS:
        oldest = sorted(store.items(), key=lambda item: item[1][-1] if item[1] else 0.0)
        for k, _ in oldest[: len(store) - _MAX_RATE_LIMIT_KEYS]:
            store.pop(k, None)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=1, max_length=256)


def _is_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or forwarded == "https"


def _check_login_rate_limit(key: tuple[str, str], max_attempts: int) -> None:
    now = monotonic()
    bucket = _LOGIN_ATTEMPTS[key]
    while bucket and bucket[0] < now - 60:
        bucket.popleft()
    if len(bucket) >= max_attempts:
        raise HTTPException(429, "Too many login attempts. Please wait a minute and try again.")
    bucket.append(now)
    _prune_rate_bucket(_LOGIN_ATTEMPTS, now)


def _check_guest_rate_limit(ip: str, max_attempts: int = 20) -> None:
    now = monotonic()
    bucket = _GUEST_ATTEMPTS[ip]
    while bucket and bucket[0] < now - 60:
        bucket.popleft()
    if len(bucket) >= max_attempts:
        raise HTTPException(
            429, "Too many guest demo sessions created from this IP. Please wait a minute."
        )
    bucket.append(now)
    _prune_rate_bucket(_GUEST_ATTEMPTS, now)


def reset_rate_limits() -> None:
    _LOGIN_ATTEMPTS.clear()
    _GUEST_ATTEMPTS.clear()


def is_admin(user: dict | None) -> bool:
    """Return True only for active non-guest owner accounts."""
    return bool(user and user.get("role") == "owner" and not user.get("isGuest"))


def seed_admin_user(auth_store: AuthStore) -> None:
    """Seed or update the configured private admin account from environment variables."""
    email = auth_settings.admin_email
    password = auth_settings.admin_password
    if not email or not password:
        if auth_settings.required:
            logger.warning(
                "AUTH_ADMIN_EMAIL / AUTH_ADMIN_PASSWORD not set; only existing DB users can sign in."
            )
        return
    auth_store.upsert_user(
        email,
        password,
        name=auth_settings.owner_name,
        role="owner",
    )
    logger.info("Seeded private auth account for %s", email)


async def get_authenticated_user(request: Request) -> dict | None:
    auth_store: AuthStore | None = getattr(request.app.state, "auth", None)
    if auth_store is None:
        return None
    token = request.cookies.get(auth_settings.cookie_name)
    return await asyncio.to_thread(auth_store.get_session_user, token)


async def is_authenticated_ws(ws: WebSocket) -> dict | None:
    if not auth_settings.required:
        return {
            "id": "local",
            "email": "local@safar.local",
            "name": "Local",
            "role": "owner",
            "isGuest": False,
        }
    auth_store: AuthStore | None = getattr(ws.app.state, "auth", None)
    if auth_store is None:
        return None
    token = ws.cookies.get(auth_settings.cookie_name)
    return await asyncio.to_thread(auth_store.get_session_user, token)


async def require_auth_user(request: Request) -> dict:
    if not auth_settings.required:
        return {
            "id": "local",
            "email": "local@safar.local",
            "name": "Local",
            "role": "owner",
            "isGuest": False,
        }
    user = await get_authenticated_user(request)
    if not user:
        raise HTTPException(401, "Sign in required.")
    return user


async def require_admin_user(request: Request) -> dict:
    """Reject unauthenticated callers with 401 and guest/non-owner callers with 403."""
    user = await require_auth_user(request)
    if user.get("role") == "guest" or not is_admin(user):
        raise HTTPException(403, "Admin access required.")
    return user


def _set_auth_cookie(response: Response, request: Request, token: str, ttl_hours: int) -> None:
    response.set_cookie(
        auth_settings.cookie_name,
        token,
        max_age=ttl_hours * 3600,
        httponly=True,
        samesite="strict",
        secure=_is_https(request),
        path="/",
    )


async def _auth_status_payload(request: Request) -> dict:
    user = await get_authenticated_user(request) if auth_settings.required else None
    authenticated = (not auth_settings.required) or (user is not None)
    return {
        "authenticated": authenticated,
        "authRequired": auth_settings.required,
        "signupEnabled": auth_settings.signup_enabled,
        "demoGuestEnabled": auth_settings.demo_guest_enabled,
        "ownerName": auth_settings.owner_name,
        "contactHint": auth_settings.contact_hint,
        "user": user,
    }


def create_auth_router() -> APIRouter:
    router = APIRouter(prefix="/api/auth", tags=["auth"])

    @router.get("/me")
    @router.get("/status")
    async def auth_me(request: Request):
        return await _auth_status_payload(request)

    @router.post("/guest")
    async def guest_login(request: Request, response: Response):
        if not auth_settings.demo_guest_enabled:
            raise HTTPException(403, "Demo guest access is disabled.")
        ip = request.client.host if request.client else "local"
        _check_guest_rate_limit(ip, 20)

        auth_store: AuthStore = request.app.state.auth
        existing = await get_authenticated_user(request)
        if existing:
            return {
                "authenticated": True,
                "user": existing,
                "isGuest": bool(existing.get("isGuest") or existing.get("role") == "guest"),
                "demoGuestEnabled": True,
                "ownerName": auth_settings.owner_name,
            }

        token = generate_session_token()
        ttl_hours = min(auth_settings.session_ttl_hours, 24)
        user = await asyncio.to_thread(auth_store.create_guest_session, token, ttl_hours)
        _set_auth_cookie(response, request, token, ttl_hours)
        return {
            "authenticated": True,
            "user": user,
            "isGuest": True,
            "demoGuestEnabled": True,
            "ownerName": auth_settings.owner_name,
        }

    @router.post("/login")
    async def login(body: LoginRequest, request: Request, response: Response):
        ip = request.client.host if request.client else "local"
        email = body.email.strip().lower()
        _check_login_rate_limit(("ip", ip), 12)
        _check_login_rate_limit(("email", email), 8)

        auth_store: AuthStore = request.app.state.auth
        user = await asyncio.to_thread(auth_store.verify_credentials, email, body.password)
        if not user:
            raise HTTPException(401, "Invalid email or password.")

        prev_token = request.cookies.get(auth_settings.cookie_name)
        if prev_token:
            await asyncio.to_thread(auth_store.revoke_session, prev_token)
        token = generate_session_token()
        ttl_hours = auth_settings.session_ttl_hours
        await asyncio.to_thread(auth_store.create_session, user["id"], token, ttl_hours)
        _set_auth_cookie(response, request, token, ttl_hours)
        return {
            "authenticated": True,
            "user": user,
            "isGuest": bool(user.get("isGuest") or user.get("role") == "guest"),
            "ownerName": auth_settings.owner_name,
        }

    @router.get("/admin/users")
    async def admin_list_users(
        request: Request,
        limit: int = Query(500, ge=1, le=1000),
        offset: int = Query(0, ge=0),
    ):
        await require_admin_user(request)
        auth_store: AuthStore = request.app.state.auth
        return {
            "users": await asyncio.to_thread(auth_store.list_users, limit=limit, offset=offset)
        }

    @router.post("/logout")
    async def logout(request: Request, response: Response):
        auth_store: AuthStore = request.app.state.auth
        token = request.cookies.get(auth_settings.cookie_name)
        await asyncio.to_thread(auth_store.revoke_session, token)
        cookie_secure = _is_https(request)
        response.delete_cookie(
            auth_settings.cookie_name,
            httponly=True,
            samesite="strict",
            secure=cookie_secure,
            path="/",
        )
        response.delete_cookie(
            "safar_workspace",
            httponly=True,
            samesite="strict",
            secure=cookie_secure,
            path="/",
        )
        return {"authenticated": False}

    @router.post("/signup")
    @router.post("/register")
    async def signup_disabled():
        raise HTTPException(403, f"Public signup is disabled. {auth_settings.contact_hint}")

    return router
