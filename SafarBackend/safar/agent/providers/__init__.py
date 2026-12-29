"""Thread-safe runtime destination registry unifying curated PLACES and dynamic destinations."""

import time
from collections import OrderedDict
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from threading import Lock

from ...models import PLACES
from .pool import pool

_DYNAMIC: dict[str, dict] = {}
_FARE_CACHE: OrderedDict[tuple[str, str, str, int, int], tuple[float, dict]] = OrderedDict()
_MAX_FARE_CACHE_ENTRIES = 256
_REGISTRY_LOCK = Lock()


def _fare_key(
    dest_id: str,
    *,
    origin: str = "Delhi",
    start_date: str | None = None,
    days: int = 3,
    travellers: int = 2,
) -> tuple[str, str, str, int, int]:
    return (
        dest_id.strip().lower(),
        (origin or "").strip().lower(),
        (start_date or "").strip(),
        int(days),
        int(travellers),
    )


def register_destination(profile: dict) -> None:
    """Register a dynamically resolved destination profile in memory."""
    if profile and isinstance(profile.get("id"), str):
        with _REGISTRY_LOCK:
            _DYNAMIC[profile["id"]] = deepcopy(profile)


def get_destination(destination_id: str | None) -> dict | None:
    """Look up either a curated catalog destination or a resolved dynamic destination."""
    if not destination_id:
        return None
    if destination_id in PLACES:
        return PLACES[destination_id]
    with _REGISTRY_LOCK:
        profile = _DYNAMIC.get(destination_id)
        return deepcopy(profile) if profile is not None else None


def cache_destination_fares(
    dest_id: str,
    *,
    origin: str = "Delhi",
    start_date: str | None = None,
    days: int = 3,
    travellers: int = 2,
    transport_options: list[dict] | None = None,
    stay_options: list[dict] | None = None,
    weather: dict | None = None,
    month: str | None = None,
    pricing_summary: dict | None = None,
    pricing_expires_at: str | None = None,
    sources: dict | None = None,
    ttl_seconds: float | None = None,
) -> dict:
    """Store origin/date/pax-scoped dynamic fares in a bounded TTL LRU cache."""
    if ttl_seconds is None:
        has_time_sensitive = isinstance(pricing_summary, dict) and any(
            isinstance(v, dict) and v.get("status") in ("live", "sandbox")
            for k, v in pricing_summary.items()
            if k in ("flights", "hotels", "trains", "buses")
        )
        ttl_seconds = 1800.0 if has_time_sensitive else 86400.0
    expires_at = pricing_expires_at or (
        datetime.now(UTC) + timedelta(seconds=max(0.0, float(ttl_seconds)))
    ).isoformat()
    entry: dict = {"pricingExpiresAt": expires_at}
    if transport_options is not None:
        entry["transportOptions"] = deepcopy(transport_options)
    if stay_options is not None:
        entry["stayOptions"] = deepcopy(stay_options)
    if weather is not None:
        entry["weather"] = deepcopy(weather)
        if month:
            entry["month"] = month
    if pricing_summary is not None:
        entry["pricingSummary"] = deepcopy(pricing_summary)
    if sources is not None:
        entry["sources"] = deepcopy(sources)
    key = _fare_key(dest_id, origin=origin, start_date=start_date, days=days, travellers=travellers)
    expires_mono = time.monotonic() + max(0.0, float(ttl_seconds))
    with _REGISTRY_LOCK:
        _FARE_CACHE[key] = (expires_mono, entry)
        _FARE_CACHE.move_to_end(key)
        while len(_FARE_CACHE) > _MAX_FARE_CACHE_ENTRIES:
            _FARE_CACHE.popitem(last=False)
    return deepcopy(entry)


def get_cached_destination_fares(
    dest_id: str,
    *,
    origin: str = "Delhi",
    start_date: str | None = None,
    days: int = 3,
    travellers: int = 2,
) -> dict | None:
    """Return unexpired origin/date/pax-scoped dynamic fares, if cached."""
    if not dest_id:
        return None
    key = _fare_key(dest_id, origin=origin, start_date=start_date, days=days, travellers=travellers)
    now = time.monotonic()
    with _REGISTRY_LOCK:
        item = _FARE_CACHE.get(key)
        if item is None:
            return None
        expires_mono, entry = item
        if now >= expires_mono:
            _FARE_CACHE.pop(key, None)
            return None
        _FARE_CACHE.move_to_end(key)
        return deepcopy(entry)


def is_known_destination(destination_id: str | None) -> bool:
    return get_destination(destination_id) is not None


def known_destinations() -> dict[str, dict]:
    with _REGISTRY_LOCK:
        return {**PLACES, **{k: deepcopy(v) for k, v in _DYNAMIC.items()}}


def clear_dynamic_destinations() -> None:
    with _REGISTRY_LOCK:
        _DYNAMIC.clear()
        _FARE_CACHE.clear()


__all__ = [
    "pool",
    "register_destination",
    "get_destination",
    "cache_destination_fares",
    "get_cached_destination_fares",
    "is_known_destination",
    "known_destinations",
    "clear_dynamic_destinations",
]
