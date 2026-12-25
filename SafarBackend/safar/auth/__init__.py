"""Dedicated login/logout and invite-only user database package for Safar."""

from .router import (
    create_auth_router,
    get_authenticated_user,
    is_authenticated_ws,
    require_auth_user,
    reset_rate_limits,
    seed_admin_user,
)
from .security import digest_token, generate_session_token, hash_password, verify_password
from .settings import auth_settings
from .store import AuthStore

__all__ = [
    "AuthStore",
    "auth_settings",
    "create_auth_router",
    "digest_token",
    "generate_session_token",
    "get_authenticated_user",
    "hash_password",
    "is_authenticated_ws",
    "require_auth_user",
    "reset_rate_limits",
    "seed_admin_user",
    "verify_password",
]
