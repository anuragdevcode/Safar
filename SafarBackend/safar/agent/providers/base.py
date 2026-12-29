"""Base abstractions, circuit breaker health tracking, provenance helpers, and paced HTTP cache."""

import asyncio
import calendar
import json
import os
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from urllib.parse import urlparse
from weakref import WeakKeyDictionary

import httpx

ProviderTier = Literal["live_priced", "live_open", "catalog", "estimated"]
PricingStatus = Literal["live", "sandbox", "open", "estimate", "unavailable"]
Capability = Literal[
    "geocode",
    "images",
    "activities",
    "flights",
    "hotels",
    "trains",
    "buses",
    "cabs",
    "weather",
    "route",
]

TIER_RANK: dict[ProviderTier, int] = {
    "live_priced": 0,
    "live_open": 1,
    "catalog": 2,
    "estimated": 3,
}

USER_AGENT = "SafarTripPlanner/1.0 (https://github.com/safar-travel)"

_MAX_CACHE_ENTRIES = 512
_http_cache: OrderedDict[tuple, tuple[float, object]] = OrderedDict()
_host_last_call: dict[str, float] = {}
_loop_host_locks: WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]] = (
    WeakKeyDictionary()
)


def live_research_enabled() -> bool:
    return os.getenv("SAFAR_LIVE_RESEARCH", "true").strip().lower() in ("1", "true", "yes")


def is_duffel_sandbox_key(token: str | None = None) -> bool:
    value = (os.getenv("DUFFEL_API_KEY", "") if token is None else token).strip().lower()
    return value.startswith("duffel_test_")


def is_liteapi_sandbox_key(token: str | None = None) -> bool:
    if os.getenv("LITEAPI_SANDBOX", "").strip().lower() in ("1", "true", "yes"):
        return True
    value = (os.getenv("LITEAPI_API_KEY", "") if token is None else token).strip().lower()
    return value.startswith("sand_")


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_month_index(month: str | None) -> int | None:
    if not month or not isinstance(month, str):
        return None
    norm = month.strip().lower()
    for idx in range(1, 13):
        if norm in (calendar.month_name[idx].lower(), calendar.month_abbr[idx].lower()):
            return idx
    return None


def resolve_month_date(
    month: str | None,
    start_date: str | None = None,
    *,
    today: date | None = None,
) -> str | None:
    """Return a future ISO date matching ``month`` when ``start_date`` is missing, stale, or mismatched."""
    ref_today = today or date.today()
    target_month = _parse_month_index(month)
    if start_date:
        try:
            parsed = date.fromisoformat(start_date)
            if parsed >= ref_today and (target_month is None or parsed.month == target_month):
                return parsed.isoformat()
        except ValueError:
            pass
    if target_month is None:
        return None
    if target_month > ref_today.month:
        year = ref_today.year
        day = min(15, calendar.monthrange(year, target_month)[1])
    elif target_month < ref_today.month:
        year = ref_today.year + 1
        day = min(15, calendar.monthrange(year, target_month)[1])
    else:
        last_day = calendar.monthrange(ref_today.year, target_month)[1]
        candidate_day = max(15, ref_today.day + 7)
        if candidate_day <= last_day:
            year, day = ref_today.year, candidate_day
        else:
            year = ref_today.year + 1
            day = min(15, calendar.monthrange(year, target_month)[1])
    return date(year, target_month, day).isoformat()


def resolve_travel_dates(
    start_date: str | None,
    days: int,
    month: str | None = None,
    *,
    today: date | None = None,
) -> tuple[str, str]:
    """Resolve outbound/return ISO dates inside the requested month (shared single source of truth)."""
    ref_today = today or date.today()
    base: date | None = None
    if start_date:
        try:
            parsed = date.fromisoformat(start_date)
            if parsed >= ref_today:
                base = parsed
        except ValueError:
            pass
    if base is None:
        month_iso = resolve_month_date(month, None, today=ref_today)
        base = date.fromisoformat(month_iso) if month_iso else (ref_today + timedelta(days=21))
    return base.isoformat(), (base + timedelta(days=max(1, days))).isoformat()


def safe_booking_url(url: str | None) -> str | None:
    if not url or not isinstance(url, str):
        return None
    parsed = urlparse(url.strip())
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return url.strip()[:2000]
    return None


def make_provenance(
    *,
    status: PricingStatus,
    provider: str,
    source: str,
    is_sandbox: bool = False,
    retrieved_at: str | None = None,
    currency_original: str | None = None,
    price_original: float | None = None,
    fx_rate: float | None = None,
    disclaimer: str | None = None,
) -> dict:
    """Build a locked-contract provenance block; sandbox data can never claim `live`."""
    resolved_status: PricingStatus = "sandbox" if is_sandbox and status == "live" else status
    payload: dict[str, object] = {
        "status": resolved_status,
        "provider": provider[:80],
        "source": source[:160],
        "isSandbox": bool(is_sandbox or resolved_status == "sandbox"),
        "retrievedAt": retrieved_at or now_iso(),
    }
    if currency_original:
        payload["currencyOriginal"] = currency_original.upper().strip()[:8]
    if price_original is not None:
        payload["priceOriginal"] = round(float(price_original), 2)
    if fx_rate is not None and fx_rate > 0:
        payload["fxRate"] = round(float(fx_rate), 4)
    if disclaimer:
        payload["disclaimer"] = disclaimer[:240]
    return payload


def clear_caches() -> None:
    _http_cache.clear()
    _host_last_call.clear()


def _cache_get(key: tuple, ttl: int) -> tuple[bool, object]:
    entry = _http_cache.get(key)
    if entry is None:
        return False, None
    stored_at, payload = entry
    if time.monotonic() - stored_at < ttl:
        _http_cache.move_to_end(key)
        return True, payload
    _http_cache.pop(key, None)
    return False, None


def _cache_put(key: tuple, data: object) -> None:
    _http_cache[key] = (time.monotonic(), data)
    _http_cache.move_to_end(key)
    while len(_http_cache) > _MAX_CACHE_ENTRIES:
        _http_cache.popitem(last=False)


def _host_lock(host: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    locks = _loop_host_locks.get(loop)
    if locks is None:
        locks = {}
        _loop_host_locks[loop] = locks
    lock = locks.get(host)
    if lock is None:
        lock = asyncio.Lock()
        locks[host] = lock
    return lock


def _min_host_interval(host: str) -> float:
    if "nominatim.openstreetmap.org" in host:
        return 1.1
    if "overpass" in host:
        return 0.5
    return 0.2


async def fetch_json(
    url: str,
    *,
    method: str = "GET",
    params: dict | None = None,
    headers: dict | None = None,
    json_body: dict | None = None,
    http_timeout: float = 5.0,
    ttl: int = 3600,
    cache: bool = True,
) -> dict:
    """Bounded HTTP JSON lookup with LRU TTL cache and async per-host pacing (never trips parallel callers)."""
    params_key = tuple(sorted((k, str(v)) for k, v in (params or {}).items()))
    body_key = json.dumps(json_body, sort_keys=True) if json_body is not None else ""
    cache_key = (method, url, params_key, body_key)
    if cache:
        hit, payload = _cache_get(cache_key, ttl)
        if hit:
            return payload  # type: ignore[return-value]

    service = httpx.URL(url).host
    req_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)

    async with _host_lock(service):
        if cache:
            hit, payload = _cache_get(cache_key, ttl)
            if hit:
                return payload  # type: ignore[return-value]
        interval = _min_host_interval(service)
        elapsed = time.monotonic() - _host_last_call.get(service, 0.0)
        if elapsed < interval:
            await asyncio.sleep(interval - elapsed)
        _host_last_call[service] = time.monotonic()
        async with httpx.AsyncClient(timeout=http_timeout, headers=req_headers) as client:
            response = await client.request(method, url, params=params, json=json_body)
            response.raise_for_status()
            data = response.json()

    if cache:
        _cache_put(cache_key, data)
    return data


@dataclass
class ProviderHealth:
    failures: int = 0
    consecutive_failures: int = 0
    successes: int = 0
    open_until: float = 0.0
    last_latency_ms: float | None = None
    last_error: str | None = None


@dataclass
class ServiceProvider:
    """Single registered adapter in the Safar services pool."""

    name: str
    label: str
    capability: Capability
    tier: ProviderTier
    priority: int = 50
    required_env: tuple[str, ...] = ()
    requires_live: bool = False
    timeout_s: float = 5.0
    cooldown_s: float = 60.0
    health: ProviderHealth = field(default_factory=ProviderHealth)

    def missing_env(self) -> list[str]:
        return [key for key in self.required_env if not os.getenv(key, "").strip()]

    def is_enabled(self) -> bool:
        if self.requires_live and not live_research_enabled():
            return False
        return not self.missing_env()

    def is_available(self) -> bool:
        return self.is_enabled() and time.monotonic() >= self.health.open_until

    def record_success(self, latency_ms: float) -> None:
        self.health.successes += 1
        self.health.consecutive_failures = 0
        self.health.last_latency_ms = round(latency_ms, 1)
        self.health.last_error = None
        self.health.open_until = 0.0

    def record_failure(self, error: str) -> None:
        self.health.failures += 1
        self.health.consecutive_failures += 1
        self.health.last_error = error[:180]
        if self.health.consecutive_failures >= 2:
            self.health.open_until = time.monotonic() + self.cooldown_s

    def reset_health(self) -> None:
        self.health = ProviderHealth()

    async def query(self, **kwargs) -> dict | None:
        raise NotImplementedError

    def status(self) -> dict:
        enabled = self.is_enabled()
        circuit_open = time.monotonic() < self.health.open_until
        return {
            "name": self.name,
            "label": self.label,
            "capability": self.capability,
            "tier": self.tier,
            "priority": self.priority,
            "enabled": enabled,
            "available": enabled and not circuit_open,
            "circuitOpen": circuit_open,
            "requiredEnv": list(self.required_env),
            "missingEnv": self.missing_env(),
            "successes": self.health.successes,
            "failures": self.health.failures,
            "lastLatencyMs": self.health.last_latency_ms,
            "lastError": self.health.last_error,
        }
