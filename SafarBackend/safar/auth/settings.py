"""Centralized authentication settings loaded from environment variables.

Never hardcode real passwords or secrets here — configure them in
``SafarBackend/.env`` (local) or Render Environment Variables (production).
"""

import os
from dataclasses import dataclass

from ..config import demo_guest_enabled as _config_demo_guest_enabled


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


@dataclass(frozen=True)
class AuthSettings:
    @property
    def required(self) -> bool:
        return _env_bool("AUTH_REQUIRED", True)

    @property
    def cookie_name(self) -> str:
        return os.getenv("AUTH_COOKIE_NAME", "safar_auth").strip() or "safar_auth"

    @property
    def session_ttl_hours(self) -> int:
        return max(1, _env_int("AUTH_SESSION_TTL_HOURS", 168))

    @property
    def admin_email(self) -> str:
        return os.getenv("AUTH_ADMIN_EMAIL", "").strip().lower()

    @property
    def admin_password(self) -> str:
        return os.getenv("AUTH_ADMIN_PASSWORD", "")

    @property
    def owner_name(self) -> str:
        return os.getenv("AUTH_OWNER_NAME", "Anurag").strip() or "Anurag"

    @property
    def contact_hint(self) -> str:
        return (
            os.getenv("AUTH_CONTACT_HINT", "").strip()
            or f"Want to try Safar? DM {self.owner_name} to request access."
        )

    @property
    def signup_enabled(self) -> bool:
        # Private hackathon preview: public self-signup is intentionally disabled.
        return False

    @property
    def demo_guest_enabled(self) -> bool:
        return _config_demo_guest_enabled()


auth_settings = AuthSettings()
