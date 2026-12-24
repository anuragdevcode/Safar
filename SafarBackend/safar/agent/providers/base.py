"""Base abstractions, circuit breaker health tracking, and cached HTTP helper for the service pool."""

import json
import os
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

import httpx

ProviderTier = Literal["live_priced", "live_open", "catalog", "estimated"]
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

_http_cache: dict[tuple, tuple[float, object]] = {}
_host_last_call: dict[str, float] = {}


def live_research_enabled() -> bool:
    return os.getenv("SAFAR_LIVE_RESEARCH", "true").strip().lower() in ("1", "true", "yes")


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def clear_caches() -> None:
    _http_cache.clear()
    _host_last_call.clear()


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
    """Bounded HTTP JSON lookup with TTL caching and gentle per-host pacing."""
    params_key = tuple(sorted((k, str(v)) for k, v in (params or {}).items()))
    body_key = json.dumps(json_body, sort_keys=True) if json_body is not None else ""
    cache_key = (method, url, params_key, body_key)
    if cache and cache_key in _http_cache:
        stored_at, payload = _http_cache[cache_key]
        if time.monotonic() - stored_at < ttl:
            return payload  # type: ignore[return-value]

    service = httpx.URL(url).host
    if time.monotonic() - _host_last_call.get(service, 0.0) < 0.35:
        raise ValueError(f"Provider cooling down: {service}")
    _host_last_call[service] = time.monotonic()

    req_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)

    async with httpx.AsyncClient(timeout=http_timeout, headers=req_headers) as client:
        response = await client.request(method, url, params=params, json=json_body)
        response.raise_for_status()
        data = response.json()

    if cache:
        if len(_http_cache) >= 256:
            _http_cache.pop(next(iter(_http_cache)))
        _http_cache[cache_key] = (time.monotonic(), data)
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
