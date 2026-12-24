"""Thread-safe runtime destination registry unifying curated PLACES and dynamic destinations."""

from ...models import PLACES
from .pool import pool

_DYNAMIC: dict[str, dict] = {}


def register_destination(profile: dict) -> None:
    """Register a dynamically resolved destination profile in memory."""
    if profile and isinstance(profile.get("id"), str):
        _DYNAMIC[profile["id"]] = profile


def get_destination(destination_id: str | None) -> dict | None:
    """Look up either a curated catalog destination or a resolved dynamic destination."""
    if not destination_id:
        return None
    if destination_id in PLACES:
        return PLACES[destination_id]
    return _DYNAMIC.get(destination_id)


def is_known_destination(destination_id: str | None) -> bool:
    return get_destination(destination_id) is not None


def known_destinations() -> dict[str, dict]:
    return {**PLACES, **_DYNAMIC}


def clear_dynamic_destinations() -> None:
    _DYNAMIC.clear()


__all__ = [
    "pool",
    "register_destination",
    "get_destination",
    "is_known_destination",
    "known_destinations",
    "clear_dynamic_destinations",
]
