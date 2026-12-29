"""Async Sarvam AI clients for the 5 new products (bringing Safar from 6/11 to 11/11).

Products implemented cleanly with zero external LLM dependencies:
1. **Dictate** (``dictate-v1``) — ``POST /v2/dictate`` with trip vocabulary & style rules
2. **Document AI** (``sarvam-vision-v1``) — async ``/doc-ai/v1/job/extract`` + ``/parse`` fallback
3. **Voice Agents / Samvaad** — signed WS URL via separate ``X-API-Key`` + live callback tools
4. **Content Studio** — consented voice cloning (Saaras + Prism gate) & cost-guarded dubbing
5. **Cowork / Managed Agents** — ``chat.sarvamclaw.sarvam.ai`` tool loop + ``sarvam-105b`` fallback

All calls emit sanitized latency entries to an in-memory ring buffer (zero secrets or PII).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets
import struct
import threading
import time
import uuid
import weakref
from collections import deque
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from .agent import estimate_budget_with_live, get_destination, itinerary
from .config import llm_model, sarvam_ready, stt_model, tts_model, vision_model
from .languages import LANGUAGE_BY_CODE, LANGUAGE_CODES, normalize_language_code
from .models import Trip

logger = logging.getLogger("safar.sarvam_products")

SARVAM_BASE_URL = "https://api.sarvam.ai"
SAMVAAD_BASE_URL = "https://apps.sarvam.ai"
DEFAULT_MANAGED_AGENTS_URL = "https://chat.sarvamclaw.sarvam.ai"

MAX_DICTATE_BYTES = 10_000_000
MAX_DICTATE_DURATION_SECONDS = 30
MAX_DOC_BYTES = 20_000_000
MAX_VOICE_REF_BYTES = 50_000_000
MAX_CONSENT_AUDIO_BYTES = 10_000_000
MAX_DUB_BYTES = 25_000_000
MAX_DUB_DURATION_SECONDS = 30
DUBBING_RATE_INR_PER_MIN = 40.0
MAX_VOICES_QUOTA = 50
VOICE_CALL_TOKEN_TTL_SECONDS = 900
PRISM_CONSENT_THRESHOLD = 0.70

_EPHEMERAL_HMAC_KEY = secrets.token_bytes(32)
_TRACE_LOCK = threading.Lock()
_TRACE_BUFFER: deque[dict[str, Any]] = deque(maxlen=50)
_CALL_TOKEN_LOCK = threading.Lock()
_CALL_TOKENS: dict[str, dict[str, Any]] = {}
_COWORK_AGENT_LOCK = threading.Lock()
_COWORK_AGENT_CACHE: dict[str, str] = {}
_COWORK_ASYNC_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)


def _get_cowork_async_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    with _COWORK_AGENT_LOCK:
        lock = _COWORK_ASYNC_LOCKS.get(loop)
        if lock is None:
            lock = asyncio.Lock()
            _COWORK_ASYNC_LOCKS[loop] = lock
        return lock

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,120}$")
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_AADHAAR_RE = re.compile(r"(?<!\d)[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[\s-]?){13,19}(?!\d)")
_PASSPORT_LABELED_RE = re.compile(
    r"(?i)\b(passport(?:\s*(?:no|num|number|#))?\s*[:=-]?\s*)([A-Z0-9]{7,9})\b"
)
_PASSPORT_INDIA_RE = re.compile(r"\b[A-PR-WY][1-9]\d\s?\d{4}[1-9]\b")
_SECRET_KV_RE = re.compile(r"(?i)\b(otp|cvv|pin)(\s*[:=-]?\s*)\d{3,6}\b")
_CURRENCY_NUM_RE = re.compile(
    r"(?:₹|\bRs\.?|\bINR)\s*([0-9]{1,3}(?:,[0-9]{2,3})+|[0-9]+)(?:\.[0-9]{1,2})?",
    re.IGNORECASE,
)
_LARGE_PLAIN_NUM_RE = re.compile(r"(?<![A-Za-z0-9_])([0-9]{1,3}(?:,[0-9]{2,3})+|[0-9]{4,7})(?!\d)")
_NON_CURRENCY_UNIT_AFTER_RE = re.compile(
    r"^\s*(?:mah|ml|kg|km|hrs?|hours?|mins?|minutes?|am|pm|gb|mb|tb|mp|ft|cm|mm|m|g|w|v)\b",
    re.IGNORECASE,
)
_NEGATION_RE = re.compile(
    r"\b(do not|don't|dont|not agree|disagree|refuse|never|no consent|cannot|won't)\b",
    re.IGNORECASE,
)
_CONSENT_AFFIRM_RE = re.compile(
    r"\b(agree|consent|permission|allow|approve|authorize|authorise|yes|clone)\b",
    re.IGNORECASE,
)
_VOICE_WORD_RE = re.compile(r"\b(voice|audio|speak|clone|narration|narrate)\b", re.IGNORECASE)
_OWN_WORD_RE = re.compile(r"\b(my|own|self|mine)\b", re.IGNORECASE)


class SarvamProductError(Exception):
    """Structured error carrying an honest HTTP status code and optional trace metadata."""

    def __init__(
        self,
        status_code: int,
        detail: str,
        *,
        trace: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
    ):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.trace = trace
        self.extra = extra or {}


# ---------------------------------------------------------------------------
# Runtime settings & honest readiness flags
# ---------------------------------------------------------------------------


def _api_key() -> str:
    return os.getenv("SARVAM_API_KEY", "").strip()


def dictate_model() -> str:
    return os.getenv("SARVAM_DICTATE_MODEL", "dictate-v1").strip() or "dictate-v1"


def doc_ai_model() -> str:
    return os.getenv("SARVAM_DOC_AI_MODEL", "sarvam-vision-v1").strip() or "sarvam-vision-v1"


def managed_agents_url() -> str:
    raw = os.getenv("SARVAM_MANAGED_AGENTS_URL", DEFAULT_MANAGED_AGENTS_URL).strip()
    return (raw or DEFAULT_MANAGED_AGENTS_URL).rstrip("/")


def _clean_env_val(name: str) -> str:
    return os.getenv(name, "").strip().strip('"').strip("'")


def _voice_agent_env() -> dict[str, str]:
    api_key = _clean_env_val("SARVAM_VOICE_AGENT_API_KEY")
    if api_key.lower().startswith("bearer "):
        api_key = api_key[7:].strip()
    return {
        "api_key": api_key,
        "org_id": _clean_env_val("SARVAM_VOICE_AGENT_ORG_ID"),
        "workspace_id": _clean_env_val("SARVAM_VOICE_AGENT_WORKSPACE_ID"),
        "app_id": _clean_env_val("SARVAM_VOICE_AGENT_APP_ID"),
    }


def voice_agents_ready() -> bool:
    """Return True strictly when all 4 Samvaad workspace env vars are configured."""
    cfg = _voice_agent_env()
    return all(bool(v) for v in cfg.values())


def _api_headers(*, json_content: bool = False) -> dict[str, str]:
    headers = {"api-subscription-key": _api_key()}
    if json_content:
        headers["Content-Type"] = "application/json"
    return headers


def _managed_agents_headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {_api_key()}",
        "X-Panja-Origin": "managed_agents",
        "Content-Type": "application/json",
    }


def _require_sarvam_key(feature: str) -> None:
    if not (sarvam_ready() and _api_key()):
        raise SarvamProductError(
            503,
            f"{feature} requires Sarvam AI to be enabled (SAFAR_ENABLE_SARVAM=true and SARVAM_API_KEY).",
        )


def _hmac_secret() -> bytes:
    explicit = os.getenv("SARVAM_CONSENT_SECRET", "").strip()
    if explicit:
        return explicit.encode("utf-8")
    key = _api_key()
    if key:
        return hashlib.sha256(f"safar-consent:{key}".encode()).digest()
    return _EPHEMERAL_HMAC_KEY


# ---------------------------------------------------------------------------
# Endpoint-aware Odia BCP-47 split (#11)
# ---------------------------------------------------------------------------


def to_or_in(code: str | None, *, allow_auto: bool = False) -> str:
    """Map ``od-IN`` -> ``or-IN`` for Dictate, Dubbing, and realtime STT/Voice Agents."""
    raw = (code or "").strip()
    if allow_auto and raw.lower() in ("", "auto", "unknown"):
        return "auto"
    if raw == "or-IN":
        return "or-IN"
    if raw and raw not in LANGUAGE_CODES:
        logger.warning("Unsupported language code %r; falling back to en-IN", raw)
    norm = normalize_language_code(raw)
    if norm == "od-IN":
        return "or-IN"
    return norm if norm in LANGUAGE_CODES else "en-IN"


def to_od_in(code: str | None) -> str:
    """Keep ``od-IN`` for Document AI, Voice Cloning, TTS, and Translation."""
    raw = (code or "").strip()
    if raw == "or-IN":
        return "od-IN"
    if raw and raw not in LANGUAGE_CODES:
        logger.warning("Unsupported language code %r; falling back to en-IN", raw)
    return normalize_language_code(raw)


# ---------------------------------------------------------------------------
# Per-process Sarvam latency trace ring buffer (zero secrets / PII)
# ---------------------------------------------------------------------------


def _sanitize_error_reason(raw: str | None) -> str:
    """Return a short PII- and secret-scrubbed error summary safe for logs and trace entries."""
    if not raw:
        return ""
    text = str(raw)
    for secret in (_api_key(), _voice_agent_env()["api_key"]):
        if secret:
            text = text.replace(secret, "[REDACTED]")
    text, _ = scrub_pii(text)
    return " ".join(text.split())[:160]


def _http_error_summary(resp: httpx.Response, fallback: str) -> str:
    """Extract a concise sanitized HTTP status + error message from an upstream response."""
    detail = ""
    if resp.content:
        try:
            payload = resp.json()
            if isinstance(payload, dict):
                for key in ("detail", "message", "error", "code"):
                    val = payload.get(key)
                    if isinstance(val, str) and val.strip():
                        detail = val.strip()
                        break
                    if isinstance(val, dict):
                        nested = val.get("message") or val.get("detail") or val.get("code")
                        if isinstance(nested, str) and nested.strip():
                            detail = nested.strip()
                            break
        except ValueError:
            detail = resp.text[:160]
    clean = _sanitize_error_reason(detail or fallback)
    return f"HTTP {resp.status_code}: {clean}" if clean else f"HTTP {resp.status_code}"


def record_trace(
    *,
    product: str,
    model: str,
    endpoint: str,
    latency_ms: float,
    status: str | int,
    fallback: bool = False,
    error: str | None = None,
) -> dict[str, Any]:
    """Record a sanitized call trace entry in the last-50 ring buffer."""
    entry: dict[str, Any] = {
        "product": str(product)[:48],
        "model": str(model)[:64],
        "endpoint": str(endpoint)[:120],
        "latency_ms": max(0, int(round(latency_ms))),
        "status": str(status)[:32],
        "fallback": bool(fallback),
        "ts": datetime.now(UTC).isoformat(),
    }
    clean_error = _sanitize_error_reason(error)
    if clean_error:
        entry["error"] = clean_error
    with _TRACE_LOCK:
        _TRACE_BUFFER.appendleft(entry)
    return dict(entry)


def get_recent_traces(limit: int = 50) -> list[dict[str, Any]]:
    """Return the most recent trace entries (newest first)."""
    cap = max(1, min(50, int(limit)))
    with _TRACE_LOCK:
        return [dict(item) for item in list(_TRACE_BUFFER)[:cap]]


def clear_traces() -> None:
    with _TRACE_LOCK:
        _TRACE_BUFFER.clear()


def _map_http_status(status_code: int, feature: str) -> tuple[int, str]:
    if status_code == 402:
        return 503, f"Sarvam credits exhausted; {feature} is temporarily paused."
    if status_code == 429:
        return 429, f"Sarvam rate limit reached for {feature}. Please retry shortly."
    if status_code in (401, 403):
        return 502, f"Sarvam authentication failed for {feature}."
    if status_code == 404:
        return 404, f"{feature.capitalize()} resource not found."
    return 502, f"{feature.capitalize()} unavailable (HTTP {status_code})."


def _elapsed_ms(started: float) -> float:
    return (time.monotonic() - started) * 1000.0


# ---------------------------------------------------------------------------
# PII Scrubber (runs BEFORE any LLM touch or UI preview)
# ---------------------------------------------------------------------------


def _passes_luhn(digits: str) -> bool:
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    total = 0
    alt = False
    for ch in reversed(digits):
        n = int(ch)
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        total += n
        alt = not alt
    return total % 10 == 0


def scrub_pii(text: str) -> tuple[str, int]:
    """Redact Aadhaar, PAN, payment card, passport, and explicit OTP/CVV numbers."""
    if not text:
        return "", 0
    count = 0
    out = text

    def _replace_card(match: re.Match[str]) -> str:
        nonlocal count
        raw = match.group(0)
        digits = re.sub(r"[\s-]", "", raw)
        if len(digits) >= 13 and (_passes_luhn(digits) or len(digits) == 16):
            count += 1
            return "[CARD_REDACTED]"
        return raw

    out = _CARD_CANDIDATE_RE.sub(_replace_card, out)

    out, n_aadhaar = _AADHAAR_RE.subn("[AADHAAR_REDACTED]", out)
    count += n_aadhaar

    out, n_pan = _PAN_RE.subn("[PAN_REDACTED]", out)
    count += n_pan

    def _replace_labeled_passport(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{match.group(1)}[PASSPORT_REDACTED]"

    out = _PASSPORT_LABELED_RE.sub(_replace_labeled_passport, out)
    out, n_pass = _PASSPORT_INDIA_RE.subn("[PASSPORT_REDACTED]", out)
    count += n_pass

    def _replace_secret(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{match.group(1)}{match.group(2)}[SECRET_REDACTED]"

    out = _SECRET_KV_RE.sub(_replace_secret, out)
    return out, count


def scrub_pii_recursive(value: Any) -> tuple[Any, int]:
    """Recursively scrub strings inside extracted JSON structures."""
    if isinstance(value, str):
        return scrub_pii(value)
    if isinstance(value, list):
        total = 0
        out_list = []
        for item in value:
            cleaned, n = scrub_pii_recursive(item)
            total += n
            out_list.append(cleaned)
        return out_list, total
    if isinstance(value, dict):
        total = 0
        out_dict = {}
        for k, v in value.items():
            cleaned, n = scrub_pii_recursive(v)
            total += n
            out_dict[k] = cleaned
        return out_dict, total
    return value, 0


# ---------------------------------------------------------------------------
# Trip vocabulary, packing & conflict helpers
# ---------------------------------------------------------------------------


def _trip_from_snapshot(snapshot: dict[str, Any] | None) -> Trip | None:
    if not isinstance(snapshot, dict):
        return None
    raw_trip = snapshot.get("trip")
    if not isinstance(raw_trip, dict):
        return None
    try:
        return Trip.model_validate(raw_trip)
    except Exception:
        return None


def extract_trip_vocabulary(snapshot: dict[str, Any] | None) -> list[dict[str, str]]:
    """Build dynamic Dictate vocabulary from session destination, stays, activities & travellers."""
    seen: set[str] = set()
    words: list[str] = []

    def _add(raw: Any) -> None:
        if not isinstance(raw, str):
            return
        clean = " ".join(raw.strip().split())
        if len(clean) < 2 or len(clean) > 40:
            return
        key = clean.lower()
        if key in seen or len(words) >= 25:
            return
        seen.add(key)
        words.append(clean)

    if isinstance(snapshot, dict):
        _add(snapshot.get("destinationName"))
        trip = snapshot.get("trip")
        if isinstance(trip, dict):
            _add(trip.get("origin"))
            _add(trip.get("destinationName"))
            dest_id = trip.get("destinationId")
            dest = get_destination(dest_id) if isinstance(dest_id, str) else None
            if dest:
                _add(dest.get("name"))
                for stay in (dest.get("stayOptions") or [])[:4]:
                    if isinstance(stay, dict):
                        _add(stay.get("name"))
                        _add(stay.get("area"))
                for exp in (dest.get("experiences") or [])[:8]:
                    if isinstance(exp, dict):
                        _add(exp.get("title"))
            for stop in (trip.get("customItinerary") or [])[:10]:
                if isinstance(stop, dict):
                    _add(stop.get("title"))
                    _add(stop.get("area"))
            raw_travellers = trip.get("travellers")
            if isinstance(raw_travellers, list):
                for person in raw_travellers[:8]:
                    if isinstance(person, str):
                        _add(person)
                    elif isinstance(person, dict):
                        _add(person.get("name"))
        # Optional traveller names attached outside Trip scalar count.
        for person in (snapshot.get("travellerNames") or [])[:8]:
            _add(person)

    for term in ("IRCTC", "PNR", "INR"):
        _add(term)
    return [{"word": w} for w in words]


def _parse_hhmm_minutes(hhmm: str | None) -> int | None:
    if not isinstance(hhmm, str):
        return None
    m = re.match(r"^\s*([01]?\d|2[0-3]):([0-5]\d)", hhmm)
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


_DURATION_PART_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m)\b", re.IGNORECASE
)


def _parse_duration_minutes(duration: str | None) -> int:
    if not isinstance(duration, str):
        return 60
    parts = _DURATION_PART_RE.findall(duration.lower())
    if not parts:
        return 60
    total = 0.0
    for amount_str, unit in parts:
        amount = float(amount_str)
        total += amount * (60.0 if unit.startswith("h") else 1.0)
    return max(15, int(round(total)))


def _resolve_stops(snapshot: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    trip = _trip_from_snapshot(snapshot)
    if trip and trip.customItinerary:
        return [s.model_dump() for s in trip.customItinerary], []
    raw_trip = snapshot.get("trip") if isinstance(snapshot, dict) else None
    if isinstance(raw_trip, dict) and isinstance(raw_trip.get("customItinerary"), list):
        return list(raw_trip["customItinerary"]), []
    if trip and trip.destinationId and get_destination(trip.destinationId):
        try:
            stops, skipped = itinerary(trip)
            return stops, skipped
        except Exception:
            pass
    return [], []


def _format_inr(amount: int | float) -> str:
    """Format an INR integer using Indian en-IN digit grouping (e.g. ``₹2,95,214``)."""
    n = int(round(amount))
    sign = "-" if n < 0 else ""
    digits = str(abs(n))
    if len(digits) <= 3:
        return f"{sign}₹{digits}"
    last3 = digits[-3:]
    rest = digits[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    return f"{sign}₹{','.join(reversed(groups))},{last3}"


def _live_options_from_snapshot(
    snapshot: dict[str, Any],
) -> tuple[list[dict[str, Any]] | None, list[dict[str, Any]] | None, list[dict[str, Any]] | None]:
    """Extract live/dynamic option lists when present on a snapshot or embedded profile."""
    profile = snapshot.get("destinationProfile") if isinstance(snapshot.get("destinationProfile"), dict) else {}
    tr = snapshot.get("transportOptions") or profile.get("transportOptions")
    st = snapshot.get("stayOptions") or profile.get("stayOptions")
    ex = snapshot.get("experiences") or profile.get("experiences")
    return (
        tr if isinstance(tr, list) and tr else None,
        st if isinstance(st, list) and st else None,
        ex if isinstance(ex, list) and ex else None,
    )


def _valid_embedded_budget(embedded: Any) -> dict[str, int | bool] | None:
    """Return normalized embedded snapshot budget when components sum cleanly to totalPerPerson."""
    if not isinstance(embedded, dict):
        return None
    keys = (
        "transportPerPerson",
        "stayPerPerson",
        "activitiesPerPerson",
        "foodEstimatePerPerson",
        "bufferPerPerson",
    )
    vals: dict[str, int] = {}
    for key in keys:
        raw = embedded.get(key)
        if not isinstance(raw, (int, float)) or isinstance(raw, bool):
            return None
        ival = int(round(raw))
        if ival < 0:
            return None
        vals[key] = ival
    raw_total = embedded.get("totalPerPerson")
    if not isinstance(raw_total, (int, float)) or isinstance(raw_total, bool):
        return None
    total = int(round(raw_total))
    if total <= 0 or sum(vals.values()) != total:
        return None
    raw_group = embedded.get("groupTotal")
    group_total = (
        int(round(raw_group))
        if isinstance(raw_group, (int, float)) and not isinstance(raw_group, bool) and raw_group >= 0
        else 0
    )
    raw_delta = embedded.get("deltaFromTarget")
    delta = (
        int(round(raw_delta))
        if isinstance(raw_delta, (int, float)) and not isinstance(raw_delta, bool)
        else 0
    )
    return {
        **vals,
        "totalPerPerson": total,
        "groupTotal": group_total,
        "deltaFromTarget": delta,
        "isOverBudget": bool(embedded.get("isOverBudget", False)),
    }


def compute_budget_summary(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Compute authoritative INR budget breakdown for a session snapshot.

    Prefers live/consistent ``snapshot['budget']`` (which reflects live Stays/Tickets
    quotes synced by the active session UI) or live options via ``estimate_budget_with_live``,
    never reverting to stale static catalog rates when live session pricing exists.
    """
    trip = _trip_from_snapshot(snapshot)
    dest_label = (
        snapshot.get("destinationName")
        or (trip.destinationName if trip else None)
        or (trip.destinationId if trip else None)
    )
    target = trip.budgetPerPerson if trip else 0
    travellers = trip.travellers if trip else 2
    embedded = _valid_embedded_budget(snapshot.get("budget"))
    if embedded is not None:
        total = int(embedded["totalPerPerson"])
        group_total = int(embedded["groupTotal"]) or (total * travellers)
        if trip and total > 0 and group_total != total * travellers:
            group_total = total * travellers
        delta = (target - total) if target > 0 else int(embedded["deltaFromTarget"])
        is_over = (total > target) if target > 0 else bool(embedded["isOverBudget"])
        return {
            **embedded,
            "groupTotal": group_total,
            "deltaFromTarget": delta,
            "isOverBudget": is_over,
            "destination": dest_label,
            "origin": trip.origin if trip else None,
            "days": trip.days if trip else None,
            "travellers": travellers,
            "targetPerPerson": target,
            "source": "snapshot_live_budget",
        }
    if trip and trip.destinationId and get_destination(trip.destinationId):
        tr_opts, st_opts, ex_opts = _live_options_from_snapshot(snapshot)
        budget = estimate_budget_with_live(
            trip,
            transport_options=tr_opts,
            stay_options=st_opts,
            experiences=ex_opts,
        )
        return {
            **budget,
            "destination": dest_label,
            "origin": trip.origin,
            "days": trip.days,
            "travellers": trip.travellers,
            "targetPerPerson": trip.budgetPerPerson,
            "source": "live_options_planner" if (tr_opts or st_opts) else "deterministic_planner",
        }
    raw_embedded = snapshot.get("budget") if isinstance(snapshot.get("budget"), dict) else {}
    total = int(raw_embedded.get("totalPerPerson", 0) or 0)
    delta = (target - total) if (target > 0 and total > 0) else int(raw_embedded.get("deltaFromTarget", 0) or 0)
    is_over = (total > target) if (target > 0 and total > 0) else bool(raw_embedded.get("isOverBudget", False))
    return {
        "transportPerPerson": int(raw_embedded.get("transportPerPerson", 0) or 0),
        "stayPerPerson": int(raw_embedded.get("stayPerPerson", 0) or 0),
        "activitiesPerPerson": int(raw_embedded.get("activitiesPerPerson", 0) or 0),
        "foodEstimatePerPerson": int(raw_embedded.get("foodEstimatePerPerson", 0) or 0),
        "bufferPerPerson": int(raw_embedded.get("bufferPerPerson", 0) or 0),
        "totalPerPerson": total,
        "groupTotal": int(raw_embedded.get("groupTotal", 0) or 0),
        "deltaFromTarget": delta,
        "isOverBudget": is_over,
        "destination": dest_label,
        "origin": trip.origin if trip else None,
        "days": trip.days if trip else None,
        "travellers": travellers,
        "targetPerPerson": target,
        "source": "snapshot_budget",
    }


def compute_split_bill(snapshot: dict[str, Any], travellers_count: int | None = None) -> dict[str, Any]:
    """Deterministic INR group split calculator (exact sum preserved via remainder)."""
    budget = compute_budget_summary(snapshot)
    trip = _trip_from_snapshot(snapshot)
    count = travellers_count if travellers_count and travellers_count > 0 else (trip.travellers if trip else 2)
    count = max(1, min(50, int(count)))
    per_person_base = int(budget.get("totalPerPerson", 0) or 0)
    base_travellers = trip.travellers if trip else count
    group_total = int(budget.get("groupTotal", 0) or (per_person_base * base_travellers))
    if travellers_count and travellers_count > 0 and per_person_base > 0:
        # Fixed per-person costs scale cleanly when group size changes.
        group_total = per_person_base * count
    elif base_travellers > 0 and per_person_base > 0 and group_total != per_person_base * base_travellers:
        group_total = per_person_base * base_travellers
    share, remainder = divmod(group_total, count)
    breakdown = {
        "transport": int(budget.get("transportPerPerson", 0) or 0),
        "stay": int(budget.get("stayPerPerson", 0) or 0),
        "activities": int(budget.get("activitiesPerPerson", 0) or 0),
        "food": int(budget.get("foodEstimatePerPerson", 0) or 0),
        "buffer": int(budget.get("bufferPerPerson", 0) or 0),
    }
    target_per_person = int(budget.get("targetPerPerson", 0) or 0)
    is_over_budget = (
        (per_person_base > target_per_person)
        if (target_per_person > 0 and per_person_base > 0)
        else bool(budget.get("isOverBudget", False))
    )
    math_verified = (
        (share * count + remainder == group_total)
        and (per_person_base == 0 or sum(breakdown.values()) == per_person_base)
    )
    return {
        "travellers": count,
        "group_total_inr": group_total,
        "per_person_inr": share,
        "remainder_inr": remainder,
        "breakdown_per_person_inr": breakdown,
        "target_per_person_inr": target_per_person,
        "is_over_budget": is_over_budget,
        "math_verified": math_verified,
        "source": str(budget.get("source") or "snapshot_budget"),
    }


def compute_packing_and_conflicts(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Generate deterministic packing checklist and detect itinerary/budget conflicts."""
    trip = _trip_from_snapshot(snapshot)
    stops, skipped = _resolve_stops(snapshot)
    budget = compute_budget_summary(snapshot)

    packing = [
        "Government photo ID (keep Aadhaar/PAN masked in shared chats)",
        "Confirmed ticket & stay PDFs (offline copy)",
        "Phone charger + 10,000 mAh power bank",
        "Reusable water bottle & basic first-aid kit",
    ]
    categories = {str(s.get("category", "")).lower() for s in stops if isinstance(s, dict)}
    if trip:
        dest = get_destination(trip.destinationId) if trip.destinationId else None
        region_blob = f"{trip.destinationName or ''} {(dest or {}).get('region', '')}".lower()
        if "trek" in categories or "adventure" in categories:
            packing.extend(["Grip trail shoes", "Light windcheater & spare socks"])
        if any(tok in region_blob for tok in ("mountain", "himachal", "uttarakhand", "mussoorie", "kasol", "landour", "rishikesh")):
            packing.append("Warm layer / fleece for evening temperature drops")
        if any(tok in region_blob for tok in ("beach", "goa", "gokarna", "coast", "kerala")):
            packing.extend(["Sunscreen (SPF 50) & sunglasses", "Quick-dry towel & sandals"])
        if trip.days >= 3:
            packing.append(f"Day outfits for {trip.days} days + compact laundry bag")
        if trip.transportMode == "train":
            packing.append("Light shawl & padlock for sleeper/AC luggage")

    conflicts: list[dict[str, Any]] = []
    if budget.get("isOverBudget"):
        over_by = abs(int(budget.get("deltaFromTarget", 0) or 0))
        conflicts.append(
            {
                "type": "budget_overrun",
                "severity": "warning",
                "message": f"Estimated spend is {_format_inr(over_by)} per person over target budget.",
            }
        )
    for skipped_title in skipped:
        conflicts.append(
            {
                "type": "unscheduled_activity",
                "severity": "warning",
                "message": f"Could not fit '{skipped_title}' without overlapping transfer time.",
            }
        )

    by_day: dict[int, list[tuple[int, int, str]]] = {}
    max_day = trip.days if trip else 30
    for stop in stops:
        if not isinstance(stop, dict):
            continue
        day_num = int(stop.get("day", 1) or 1)
        title = str(stop.get("title") or "Stop")
        if day_num < 1 or day_num > max_day:
            conflicts.append(
                {
                    "type": "day_out_of_range",
                    "severity": "error",
                    "message": f"'{title}' is assigned to Day {day_num} outside the {max_day}-day trip.",
                }
            )
            continue
        start_m = _parse_hhmm_minutes(stop.get("time"))
        if start_m is None:
            continue
        dur_m = _parse_duration_minutes(stop.get("duration"))
        by_day.setdefault(day_num, []).append((start_m, start_m + dur_m, title))

    for day_num, intervals in sorted(by_day.items()):
        intervals.sort(key=lambda item: (item[0], item[1]))
        for (_s1, e1, t1), (s2, _e2, t2) in zip(intervals, intervals[1:], strict=False):
            if s2 < e1:
                conflicts.append(
                    {
                        "type": "time_overlap",
                        "severity": "error",
                        "day": day_num,
                        "message": f"Day {day_num}: '{t1}' overlaps with '{t2}'.",
                    }
                )

    return {
        "packing": packing,
        "conflicts": conflicts,
        "conflict_count": len(conflicts),
        "stops_count": len(stops),
    }


# ---------------------------------------------------------------------------
# 1. Dictate (dictate-v1)
# ---------------------------------------------------------------------------


async def dictate_audio(
    client: httpx.AsyncClient,
    audio_bytes: bytes,
    *,
    filename: str = "dictate.webm",
    content_type: str = "audio/webm",
    language: str = "en-IN",
    snapshot: dict[str, Any] | None = None,
    output_rules: str | None = None,
    duration_seconds: float | None = None,
) -> dict[str, Any]:
    """Send short speech clip (<=30s, <=10MB) to Sarvam ``/v2/dictate``."""
    _require_sarvam_key("Dictate")
    if not audio_bytes:
        raise SarvamProductError(400, "Audio clip is empty.")
    if len(audio_bytes) > MAX_DICTATE_BYTES:
        raise SarvamProductError(413, "Dictate clip must be 10 MB or smaller.")
    if duration_seconds is not None and duration_seconds > MAX_DICTATE_DURATION_SECONDS:
        raise SarvamProductError(400, "Dictate clip must be 30 seconds or shorter.")

    lang_code = to_or_in(language, allow_auto=True)
    model = dictate_model()
    vocab = extract_trip_vocabulary(snapshot)
    style = {
        "preset": "clean",
        "rules": (
            "Remove filler words and false starts. Format INR prices and counts as digits, "
            "and preserve Indian place names and station codes accurately."
        ),
    }
    safe_name = Path(filename or "dictate.webm").name[:80]
    form_data: dict[str, str] = {
        "model": model,
        "language_code": lang_code,
        "style": json.dumps(style),
    }
    if vocab:
        form_data["vocabulary"] = json.dumps(vocab)
    if output_rules and output_rules.strip():
        form_data["output_rules"] = output_rules.strip()[:2000]

    started = time.monotonic()
    try:
        resp = await client.post(
            f"{SARVAM_BASE_URL}/v2/dictate",
            headers=_api_headers(),
            data=form_data,
            files={"file": (safe_name, audio_bytes, content_type or "audio/webm")},
            timeout=25.0,
        )
    except httpx.TimeoutException:
        trace = record_trace(
            product="dictate",
            model=model,
            endpoint="/v2/dictate",
            latency_ms=_elapsed_ms(started),
            status="timeout",
        )
        raise SarvamProductError(504, "Dictate timed out. Please retry.", trace=trace) from None
    except httpx.HTTPError:
        trace = record_trace(
            product="dictate",
            model=model,
            endpoint="/v2/dictate",
            latency_ms=_elapsed_ms(started),
            status="network_error",
        )
        raise SarvamProductError(502, "Dictate service unreachable.", trace=trace) from None

    trace = record_trace(
        product="dictate",
        model=model,
        endpoint="/v2/dictate",
        latency_ms=_elapsed_ms(started),
        status=resp.status_code,
    )
    if resp.status_code >= 400:
        code, detail = _map_http_status(resp.status_code, "dictation")
        raise SarvamProductError(code, detail, trace=trace)

    try:
        data = resp.json()
    except ValueError:
        raise SarvamProductError(502, "Dictate returned malformed JSON.", trace=trace) from None

    # Prefer output.text (when output_rules passed) -> text -> transcript.
    output_obj = data.get("output") if isinstance(data.get("output"), dict) else {}
    raw_transcript = str(data.get("transcript") or "").strip()
    cleaned_text = str(output_obj.get("text") or data.get("text") or raw_transcript).strip()
    return {
        "text": cleaned_text,
        "transcript": raw_transcript or cleaned_text,
        "language_code": str(data.get("language_code") or lang_code),
        "vocabulary_used": [entry["word"] for entry in vocab],
        "model": str(data.get("model") or model),
        "sarvamTrace": trace,
    }


# ---------------------------------------------------------------------------
# 2. Document AI (sarvam-vision-v1)
# ---------------------------------------------------------------------------


TICKET_EXTRACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "booking_type": {
            "type": "string",
            "enum": ["flight", "train", "hotel", "bus", "receipt", "voucher", "other"],
        },
        "provider": {"type": ["string", "null"]},
        "reference_code": {"type": ["string", "null"]},
        "origin": {"type": ["string", "null"]},
        "destination": {"type": ["string", "null"]},
        "start_datetime": {"type": ["string", "null"]},
        "end_datetime": {"type": ["string", "null"]},
        "passengers": {"type": "array", "items": {"type": "string"}},
        "amount_inr": {"type": ["number", "null"]},
        "notes": {"type": ["string", "null"]},
    },
    "required": [
        "booking_type",
        "provider",
        "reference_code",
        "origin",
        "destination",
        "start_datetime",
        "end_datetime",
        "passengers",
        "amount_inr",
        "notes",
    ],
}

_DOC_ALLOWED_EXTS = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".docx"}
_DOC_ALLOWED_MIMES = frozenset(
    {
        "application/pdf",
        "image/jpeg",
        "image/png",
        "image/tiff",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }
)
_DOC_TERMINAL_STATES = {"completed", "partially_completed", "failed", "rejected"}


def estimate_doc_ai_cost_inr(strategy: str, mode: str, pages: int = 1) -> float:
    pg = max(1, int(pages))
    if strategy == "parse":
        return round(0.5 * pg, 2)
    return round((2.5 if mode == "advanced" else 1.0) * pg, 2)


_PDF_PAGE_OBJ_RE = re.compile(rb"/Type\s*/Page(?![sA-Za-z])")
_PDF_PAGES_COUNT_RE = re.compile(rb"/Type\s*/Pages\b[^<>]{0,200}/Count\s+(\d{1,4})\b")
MAX_ESTIMATED_DOC_PAGES = 500


def estimate_document_pages(
    file_bytes: bytes,
    filename: str = "",
    content_type: str = "",
) -> int:
    """Conservatively estimate PDF page count without external native PDF deps."""
    if not file_bytes:
        return 1
    ext = Path(filename or "").suffix.lower()
    is_pdf = (
        ext == ".pdf"
        or (content_type or "").lower() == "application/pdf"
        or file_bytes[:5] == b"%PDF-"
    )
    if not is_pdf:
        return 1
    page_objs = len(_PDF_PAGE_OBJ_RE.findall(file_bytes))
    counts = [int(raw) for raw in _PDF_PAGES_COUNT_RE.findall(file_bytes)]
    max_tree_count = max(counts) if counts else 0
    return max(1, min(MAX_ESTIMATED_DOC_PAGES, max(page_objs, max_tree_count)))


def inspect_wav_duration_seconds(file_bytes: bytes) -> float | None:
    """Parse exact duration from uncompressed RIFF/WAVE headers (None for other codecs)."""
    if len(file_bytes) < 44 or file_bytes[:4] != b"RIFF" or file_bytes[8:12] != b"WAVE":
        return None
    pos = 12
    byte_rate: int | None = None
    data_size: int | None = None
    total = len(file_bytes)
    while pos + 8 <= total:
        chunk_id = file_bytes[pos : pos + 4]
        chunk_size = struct.unpack_from("<I", file_bytes, pos + 4)[0]
        payload_start = pos + 8
        if chunk_id == b"fmt " and chunk_size >= 16 and payload_start + 12 <= total:
            byte_rate = struct.unpack_from("<I", file_bytes, payload_start + 8)[0]
        elif chunk_id == b"data":
            data_size = min(chunk_size, total - payload_start)
        if byte_rate and data_size is not None:
            break
        # RIFF chunks are word-aligned (padded to even byte boundary).
        pos = payload_start + chunk_size + (chunk_size & 1)
    if byte_rate and byte_rate > 0 and data_size is not None and data_size >= 0:
        return round(data_size / byte_rate, 3)
    return None


def _extract_markdown_from_results(results: Any) -> str:
    if isinstance(results, str):
        return results
    if not isinstance(results, dict):
        return ""
    for key in ("markdown", "md", "text", "content"):
        val = results.get(key)
        if isinstance(val, str) and val.strip():
            return val
    pages = results.get("pages")
    if isinstance(pages, list):
        parts = []
        for page in pages:
            if isinstance(page, dict):
                txt = page.get("markdown") or page.get("text") or page.get("content")
                if isinstance(txt, str) and txt.strip():
                    parts.append(txt.strip())
                elif isinstance(page.get("blocks"), list):
                    for blk in page["blocks"]:
                        if isinstance(blk, dict) and isinstance(blk.get("text"), str):
                            parts.append(blk["text"].strip())
        return "\n\n".join(parts)
    if isinstance(results.get("data"), (dict, list)):
        return json.dumps(results["data"], ensure_ascii=False)
    return ""


async def _poll_doc_job(
    client: httpx.AsyncClient,
    job_id: str,
    *,
    poll_interval: float,
    max_polls: int,
) -> dict[str, Any]:
    for _ in range(max_polls):
        resp = await client.get(
            f"{SARVAM_BASE_URL}/doc-ai/v1/job/{job_id}/status",
            headers=_api_headers(),
            timeout=15.0,
        )
        if resp.status_code >= 400:
            code, detail = _map_http_status(resp.status_code, "document processing")
            raise SarvamProductError(code, detail)
        status_data = resp.json() if resp.content else {}
        status = str(status_data.get("status") or "").lower()
        if status in _DOC_TERMINAL_STATES:
            if status in ("failed", "rejected"):
                return {"status": status, "results": None}
            res_resp = await client.get(
                f"{SARVAM_BASE_URL}/doc-ai/v1/job/{job_id}/results",
                headers=_api_headers(),
                timeout=20.0,
            )
            if res_resp.status_code >= 400:
                code, detail = _map_http_status(res_resp.status_code, "document results")
                raise SarvamProductError(code, detail)
            return {"status": status, "results": res_resp.json() if res_resp.content else {}}
        if poll_interval > 0:
            await asyncio.sleep(poll_interval)
    raise SarvamProductError(504, "Document AI job timed out while processing.")


async def import_travel_document(
    client: httpx.AsyncClient,
    file_bytes: bytes,
    *,
    filename: str = "ticket.pdf",
    content_type: str = "application/pdf",
    language: str = "en-IN",
    mode: str = "basic",
    strategy: str = "extract",
    poll_interval: float = 1.5,
    max_polls: int = 20,
    estimated_pages: int = 1,
) -> dict[str, Any]:
    """Extract structured travel bookings via Document AI (extract + parse fallback) with PII redaction."""
    _require_sarvam_key("Document AI")
    if not file_bytes:
        raise SarvamProductError(400, "Uploaded document is empty.")
    if len(file_bytes) > MAX_DOC_BYTES:
        raise SarvamProductError(413, "Document must be 20 MB or smaller.")

    safe_name = Path(filename or "ticket.pdf").name[:120]
    ext = Path(safe_name).suffix.lower()
    clean_mime = (content_type or "").split(";")[0].strip().lower()
    if (ext and ext not in _DOC_ALLOWED_EXTS) or (not ext and clean_mime not in _DOC_ALLOWED_MIMES):
        raise SarvamProductError(400, "Supported formats: PDF, JPEG, PNG, TIFF, DOCX.")

    clean_mode = "advanced" if mode == "advanced" else "basic"
    clean_strategy = "parse" if strategy == "parse" else "extract"
    lang_code = to_od_in(language)  # Document AI keeps od-IN.
    model = doc_ai_model()
    idempotency_key = hashlib.sha256(
        file_bytes
        + b":"
        + clean_mode.encode()
        + b":"
        + clean_strategy.encode()
        + b":"
        + lang_code.encode()
    ).hexdigest()

    async def _submit(op: str) -> tuple[str, dict[str, Any]]:
        data: dict[str, str] = {
            "model": model,
            "language": lang_code,
            "auto_orient": "true",
        }
        if op == "extract":
            data["mode"] = clean_mode
            data["output_format"] = "json"
            data["schema"] = json.dumps(TICKET_EXTRACT_SCHEMA)
        else:
            data["output_format"] = "md"
            data["content_type"] = "mixed"
            if ext == ".pdf" or content_type == "application/pdf":
                data["digital_text"] = "true"
        headers = {**_api_headers(), "Idempotency-Key": f"{idempotency_key}-{op}"}
        resp = await client.post(
            f"{SARVAM_BASE_URL}/doc-ai/v1/job/{op}",
            headers=headers,
            data=data,
            files={"file": (safe_name, file_bytes, content_type or "application/pdf")},
            timeout=25.0,
        )
        if resp.status_code >= 400:
            code, detail = _map_http_status(resp.status_code, "document AI")
            raise SarvamProductError(code, detail)
        payload = resp.json() if resp.content else {}
        job_id = str(payload.get("job_id") or "").strip()
        if not job_id:
            raise SarvamProductError(502, "Document AI response missing job_id.")
        return job_id, payload

    started = time.monotonic()
    used_strategy = clean_strategy
    used_fallback = False
    job_id = ""
    poll_out: dict[str, Any] = {}
    try:
        job_id, _ = await _submit(clean_strategy)
        poll_out = await _poll_doc_job(
            client, job_id, poll_interval=poll_interval, max_polls=max_polls
        )
        if poll_out.get("status") in ("failed", "rejected") and clean_strategy == "extract":
            used_strategy = "parse"
            used_fallback = True
            job_id, _ = await _submit("parse")
            poll_out = await _poll_doc_job(
                client, job_id, poll_interval=poll_interval, max_polls=max_polls
            )
    except SarvamProductError as exc:
        if clean_strategy == "extract" and exc.status_code not in (401, 402, 403, 429, 503, 504):
            used_strategy = "parse"
            used_fallback = True
            try:
                job_id, _ = await _submit("parse")
                poll_out = await _poll_doc_job(
                    client, job_id, poll_interval=poll_interval, max_polls=max_polls
                )
            except SarvamProductError as fallback_exc:
                trace = record_trace(
                    product="document-ai",
                    model=model,
                    endpoint=f"/doc-ai/v1/job/{used_strategy}",
                    latency_ms=_elapsed_ms(started),
                    status=fallback_exc.status_code,
                    fallback=True,
                )
                raise SarvamProductError(
                    fallback_exc.status_code, fallback_exc.detail, trace=trace
                ) from None
        else:
            trace = record_trace(
                product="document-ai",
                model=model,
                endpoint=f"/doc-ai/v1/job/{used_strategy}",
                latency_ms=_elapsed_ms(started),
                status=exc.status_code,
                fallback=used_fallback,
            )
            raise SarvamProductError(exc.status_code, exc.detail, trace=trace) from None
    except httpx.TimeoutException:
        trace = record_trace(
            product="document-ai",
            model=model,
            endpoint=f"/doc-ai/v1/job/{used_strategy}",
            latency_ms=_elapsed_ms(started),
            status="timeout",
            fallback=used_fallback,
        )
        raise SarvamProductError(504, "Document AI request timed out.", trace=trace) from None
    except httpx.HTTPError:
        trace = record_trace(
            product="document-ai",
            model=model,
            endpoint=f"/doc-ai/v1/job/{used_strategy}",
            latency_ms=_elapsed_ms(started),
            status="network_error",
            fallback=used_fallback,
        )
        raise SarvamProductError(502, "Document AI service unreachable.", trace=trace) from None

    trace = record_trace(
        product="document-ai",
        model=model,
        endpoint=f"/doc-ai/v1/job/{used_strategy}",
        latency_ms=_elapsed_ms(started),
        status=poll_out.get("status") or "completed",
        fallback=used_fallback,
    )
    if poll_out.get("status") in ("failed", "rejected"):
        raise SarvamProductError(502, "Document AI could not parse this file.", trace=trace)

    results = poll_out.get("results") or {}
    raw_extracted = results.get("extracted") or results.get("data") or (
        results if used_strategy == "extract" and isinstance(results, dict) else {}
    )
    raw_md = _extract_markdown_from_results(results)

    extracted_masked, count_json = scrub_pii_recursive(raw_extracted)
    md_masked, count_md = scrub_pii(raw_md)
    pages_billed = max(
        int(estimated_pages or 1),
        estimate_document_pages(file_bytes, safe_name, content_type),
    )
    cost = estimate_doc_ai_cost_inr(used_strategy, clean_mode, pages=pages_billed)
    return {
        "job_id": job_id,
        "strategy": used_strategy,
        "mode": clean_mode,
        "extracted": extracted_masked,
        "raw_markdown_masked": md_masked[:12_000],
        "pii_redacted_count": count_json + count_md,
        "cost_estimate_inr": cost,
        "language_code": lang_code,
        "model": model,
        "sarvamTrace": trace,
    }


# ---------------------------------------------------------------------------
# 3. Voice Agents / Samvaad
# ---------------------------------------------------------------------------


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _prune_call_tokens(now: float | None = None) -> None:
    ts = time.time() if now is None else now
    expired = [digest for digest, rec in _CALL_TOKENS.items() if rec["expires_at"] <= ts]
    for digest in expired:
        _CALL_TOKENS.pop(digest, None)


def mint_call_token(
    session_id: str,
    owner: str,
    language: str = "en-IN",
    *,
    ttl_seconds: int = VOICE_CALL_TOKEN_TTL_SECONDS,
) -> tuple[str, int]:
    """Mint a short-lived call token; store ONLY its SHA-256 digest."""
    raw = "sva_" + secrets.token_urlsafe(32)
    expires_at = int(time.time()) + max(60, int(ttl_seconds))
    digest = _hash_token(raw)
    with _CALL_TOKEN_LOCK:
        _prune_call_tokens()
        _CALL_TOKENS[digest] = {
            "session_id": session_id,
            "owner": owner,
            "language": normalize_language_code(language),
            "expires_at": expires_at,
        }
    return raw, expires_at


def verify_call_token(raw_token: str | None) -> dict[str, Any] | None:
    """Resolve call token metadata by SHA-256 digest, rejecting expired or unknown tokens."""
    if not raw_token or len(raw_token) < 12:
        return None
    digest = _hash_token(raw_token.strip())
    with _CALL_TOKEN_LOCK:
        _prune_call_tokens()
        rec = _CALL_TOKENS.get(digest)
        return dict(rec) if rec else None


def clear_call_tokens() -> None:
    with _CALL_TOKEN_LOCK:
        _CALL_TOKENS.clear()


def build_trip_agent_variables(
    snapshot: dict[str, Any],
    *,
    language: str,
    callback_token: str,
) -> dict[str, str]:
    """Build compact Samvaad ``agent_variables`` grounded in live trip state."""
    trip = _trip_from_snapshot(snapshot)
    budget = compute_budget_summary(snapshot)
    stops, _ = _resolve_stops(snapshot)
    dest_name = (
        snapshot.get("destinationName")
        or (trip.destinationName if trip else None)
        or (trip.destinationId if trip else None)
        or "Flexible destination"
    )
    days = trip.days if trip else 2
    dates = f"{trip.startDate}, {days} days" if (trip and trip.startDate) else f"{(trip.month if trip else 'Flexible')}, {days} days"
    summary_items = [
        f"D{s.get('day', 1)} {s.get('time', '')} {s.get('title', '')}".strip()
        for s in stops[:6]
        if isinstance(s, dict)
    ]
    return {
        "trip_title": f"{days}-day {dest_name} trip",
        "destination": str(dest_name),
        "dates": dates,
        "budget_inr": str(int(budget.get("totalPerPerson", 0) or (trip.budgetPerPerson if trip else 0))),
        "language": to_or_in(language),
        "stops_summary": "; ".join(summary_items) or "No stops scheduled yet.",
        "callback_token": callback_token,
    }


async def create_voice_agent_session(
    client: httpx.AsyncClient,
    *,
    session_id: str,
    owner: str,
    snapshot: dict[str, Any],
    language: str = "en-IN",
) -> dict[str, Any]:
    """Mint a signed Samvaad WebSocket URL using the separate ``X-API-Key`` workspace credential."""
    if not voice_agents_ready():
        trace = record_trace(
            product="voice-agents",
            model="samvaad",
            endpoint="/api/app-runtime/url",
            latency_ms=0,
            status="unconfigured",
        )
        return {
            "ready": False,
            "url": None,
            "reference_id": None,
            "call_token": None,
            "expires_at": None,
            "setup_hint": (
                "Voice Agents call mode requires SARVAM_VOICE_AGENT_API_KEY, "
                "SARVAM_VOICE_AGENT_ORG_ID, SARVAM_VOICE_AGENT_WORKSPACE_ID, and "
                "SARVAM_VOICE_AGENT_APP_ID. Dual-Brain Voice is active now."
            ),
            "sarvamTrace": trace,
        }

    cfg = _voice_agent_env()
    call_token, expires_at = mint_call_token(session_id, owner, language)
    agent_vars = build_trip_agent_variables(snapshot, language=language, callback_token=call_token)
    norm_lang = normalize_language_code(language)
    lang_spec = LANGUAGE_BY_CODE.get(norm_lang)
    initial_language_name = (
        "English" if norm_lang == "en-IN" else (lang_spec.name if lang_spec else "English")
    )
    endpoint = (
        f"/api/app-runtime/orgs/{cfg['org_id']}/workspaces/{cfg['workspace_id']}"
        f"/apps/{cfg['app_id']}/url"
    )
    trace_endpoint = "/api/app-runtime/url"
    started = time.monotonic()
    try:
        resp = await client.get(
            f"{SAMVAAD_BASE_URL}{endpoint}",
            headers={"X-API-Key": cfg["api_key"]},
            params={"interaction_type": "call"},
            timeout=15.0,
        )
    except httpx.TimeoutException:
        trace = record_trace(
            product="voice-agents",
            model="samvaad",
            endpoint=trace_endpoint,
            latency_ms=_elapsed_ms(started),
            status="timeout",
        )
        raise SarvamProductError(504, "Samvaad session request timed out.", trace=trace) from None
    except httpx.HTTPError:
        trace = record_trace(
            product="voice-agents",
            model="samvaad",
            endpoint=trace_endpoint,
            latency_ms=_elapsed_ms(started),
            status="network_error",
        )
        raise SarvamProductError(502, "Samvaad service unreachable.", trace=trace) from None

    err_summary = (
        _http_error_summary(resp, f"HTTP {resp.status_code}") if resp.status_code >= 400 else None
    )
    trace = record_trace(
        product="voice-agents",
        model="samvaad",
        endpoint=trace_endpoint,
        latency_ms=_elapsed_ms(started),
        status=resp.status_code,
        error=err_summary,
    )
    if resp.status_code >= 400:
        code, detail = _map_http_status(resp.status_code, "voice agents")
        if resp.status_code in (401, 403):
            logger.warning("Samvaad /url auth failed: %s", err_summary)
            detail = (
                f"Samvaad rejected SARVAM_VOICE_AGENT_API_KEY ({err_summary}). "
                "Use the workspace key from Voice Agents -> Settings -> API Key "
                "(not SARVAM_API_KEY), and confirm org/workspace/app IDs match."
            )
        raise SarvamProductError(code, detail, trace=trace)

    data = resp.json() if resp.content else {}
    raw_url = str(data.get("url") or "").strip()
    if not raw_url.startswith("wss://"):
        raise SarvamProductError(
            502,
            "Samvaad returned an invalid WebSocket session URL.",
            trace=trace,
        )
    parsed = urlsplit(raw_url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query.update(
        {
            "user_identifier": hashlib.sha256(call_token.encode("utf-8")).hexdigest()[:16],
            "user_identifier_type": "custom",
            "input_sample_rate": "16000",
            "output_sample_rate": "22050",
            "interaction_type": "call",
        }
    )
    ws_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), parsed.fragment))
    return {
        "ready": True,
        "url": ws_url,
        "reference_id": data.get("reference_id"),
        "call_token": call_token,
        "expires_at": expires_at,
        "initial_language_name": initial_language_name,
        "max_duration_seconds": 180,
        "agent_variables": {k: v for k, v in agent_vars.items() if k != "callback_token"},
        "setup_hint": None,
        "sarvamTrace": trace,
    }


def handle_trip_tool(
    token: str,
    action: str,
    query: str | None = None,
    *,
    snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a live trip callback tool for an authenticated Samvaad call token."""
    meta = verify_call_token(token)
    if not meta:
        raise SarvamProductError(401, "Invalid or expired voice-agent call token.")
    if snapshot is None:
        raise SarvamProductError(404, "Session snapshot not found.")

    clean_action = (action or "").strip().lower()
    if clean_action == "get_itinerary":
        stops, skipped = _resolve_stops(snapshot)
        return {
            "action": clean_action,
            "session_id": meta["session_id"],
            "query": query,
            "stops": stops,
            "skipped": skipped,
        }
    if clean_action == "get_budget":
        return {
            "action": clean_action,
            "session_id": meta["session_id"],
            "query": query,
            "budget": compute_budget_summary(snapshot),
        }
    if clean_action == "get_packing":
        info = compute_packing_and_conflicts(snapshot)
        return {
            "action": clean_action,
            "session_id": meta["session_id"],
            "query": query,
            "packing": info["packing"],
        }
    if clean_action == "get_conflicts":
        info = compute_packing_and_conflicts(snapshot)
        return {
            "action": clean_action,
            "session_id": meta["session_id"],
            "query": query,
            "conflicts": info["conflicts"],
            "conflict_count": info["conflict_count"],
        }
    raise SarvamProductError(
        400,
        "Unsupported action. Use one of: get_itinerary, get_budget, get_packing, get_conflicts.",
    )


# ---------------------------------------------------------------------------
# 4. Content Studio (Voice Cloning w/ Spoken Consent Gate + Dubbing)
# ---------------------------------------------------------------------------


def _issue_consent_permit(
    ref_audio: bytes,
    consent_audio: bytes,
    name: str,
    language_code: str,
) -> tuple[str, int]:
    ref_hash = hashlib.sha256(ref_audio).hexdigest()
    consent_hash = hashlib.sha256(consent_audio).hexdigest()
    expires = int(time.time()) + 86400
    msg = f"{ref_hash}:{consent_hash}:{name}:{language_code}:{expires}".encode()
    permit_hash = hmac.new(_hmac_secret(), msg, hashlib.sha256).hexdigest()
    return permit_hash, expires


def _extract_prism_yes_score(data: dict[str, Any]) -> float:
    answers = data.get("answers") if isinstance(data.get("answers"), dict) else {}
    consent_ans = answers.get("consent") if isinstance(answers.get("consent"), dict) else {}
    raw_score = consent_ans.get("noul")
    if isinstance(raw_score, (int, float)):
        return float(raw_score)
    probs = consent_ans.get("probabilities")
    if isinstance(probs, dict):
        for key in ("yes", "true", "consent"):
            if isinstance(probs.get(key), (int, float)):
                return float(probs[key])
    return 0.0


async def verify_voice_consent(
    client: httpx.AsyncClient,
    *,
    consent_audio: bytes,
    consent_filename: str = "consent.wav",
    consent_content_type: str = "audio/wav",
) -> dict[str, Any]:
    """Transcribe consent audio via ``saaras:v4`` and verify consent via ``sarvam-prism``."""
    _require_sarvam_key("Voice consent verification")
    if not consent_audio:
        raise SarvamProductError(400, "Spoken consent audio is required.")
    if len(consent_audio) > MAX_CONSENT_AUDIO_BYTES:
        raise SarvamProductError(413, "Consent audio must be 10 MB or smaller.")

    started_stt = time.monotonic()
    try:
        stt_resp = await client.post(
            f"{SARVAM_BASE_URL}/speech-to-text",
            headers=_api_headers(),
            data={"model": stt_model(), "mode": "translate", "language_code": "unknown"},
            files={
                "file": (
                    Path(consent_filename).name[:80],
                    consent_audio,
                    consent_content_type or "audio/wav",
                )
            },
            timeout=20.0,
        )
    except httpx.HTTPError:
        trace = record_trace(
            product="saaras",
            model=stt_model(),
            endpoint="/speech-to-text",
            latency_ms=_elapsed_ms(started_stt),
            status="error",
        )
        raise SarvamProductError(502, "Consent transcription unavailable.", trace=trace) from None

    stt_trace = record_trace(
        product="saaras",
        model=stt_model(),
        endpoint="/speech-to-text",
        latency_ms=_elapsed_ms(started_stt),
        status=stt_resp.status_code,
    )
    if stt_resp.status_code >= 400:
        code, detail = _map_http_status(stt_resp.status_code, "consent transcription")
        raise SarvamProductError(code, detail, trace=stt_trace)
    stt_data = stt_resp.json() if stt_resp.content else {}
    transcript = str(stt_data.get("transcript") or stt_data.get("text") or "").strip()
    if not transcript:
        raise SarvamProductError(
            403,
            "Spoken consent could not be heard. Please state clearly that you agree to clone your own voice.",
            trace=stt_trace,
        )

    started_prism = time.monotonic()
    try:
        prism_resp = await client.post(
            f"{SARVAM_BASE_URL}/v2/systemone",
            headers=_api_headers(json_content=True),
            json={
                "model": "sarvam-prism",
                "text": transcript,
                "questions": {
                    "consent": {
                        "type": "noul",
                        "question": (
                            "Does the speaker explicitly confirm this is their own voice and "
                            "agree to clone it for audio travel narration?"
                        ),
                        "criteria": {
                            "true": "Clearly states it is their own voice and gives explicit consent or permission to clone it.",
                            "false": "Ambiguous, unrelated, coerced, third-party voice, or refuses consent.",
                        },
                    }
                },
            },
            timeout=15.0,
        )
    except httpx.HTTPError:
        trace = record_trace(
            product="sarvam-prism",
            model="sarvam-prism",
            endpoint="/v2/systemone",
            latency_ms=_elapsed_ms(started_prism),
            status="error",
        )
        raise SarvamProductError(502, "Consent verification unavailable.", trace=trace) from None

    prism_trace = record_trace(
        product="sarvam-prism",
        model="sarvam-prism",
        endpoint="/v2/systemone",
        latency_ms=_elapsed_ms(started_prism),
        status=prism_resp.status_code,
    )
    if prism_resp.status_code >= 400:
        code, detail = _map_http_status(prism_resp.status_code, "consent verification")
        raise SarvamProductError(code, detail, trace=prism_trace)

    prism_data = prism_resp.json() if prism_resp.content else {}
    score = _extract_prism_yes_score(prism_data)
    has_negation = bool(_NEGATION_RE.search(transcript))
    keyword_ok = bool(
        _CONSENT_AFFIRM_RE.search(transcript)
        and _VOICE_WORD_RE.search(transcript)
        and _OWN_WORD_RE.search(transcript)
        and not has_negation
    )
    approved = keyword_ok and score >= PRISM_CONSENT_THRESHOLD
    if not approved:
        raise SarvamProductError(
            403,
            "Spoken consent verification failed. Please say: 'I agree to clone my own voice for Safar travel narration.'",
            trace=prism_trace,
            extra={
                "consent_transcript": transcript,
                "consent_score": round(score, 3),
                "approved": False,
            },
        )
    return {
        "approved": True,
        "consent_transcript": transcript,
        "consent_score": round(score, 3),
        "traces": [stt_trace, prism_trace],
    }


async def list_cloned_voices(client: httpx.AsyncClient) -> dict[str, Any]:
    _require_sarvam_key("Content Studio voices")
    started = time.monotonic()
    try:
        resp = await client.get(
            f"{SARVAM_BASE_URL}/voices",
            headers=_api_headers(),
            timeout=15.0,
        )
    except httpx.HTTPError:
        trace = record_trace(
            product="content-studio",
            model="instant-voice-clone",
            endpoint="/voices",
            latency_ms=_elapsed_ms(started),
            status="network_error",
        )
        raise SarvamProductError(502, "Voice list unavailable.", trace=trace) from None

    trace = record_trace(
        product="content-studio",
        model="instant-voice-clone",
        endpoint="/voices",
        latency_ms=_elapsed_ms(started),
        status=resp.status_code,
    )
    if resp.status_code >= 400:
        code, detail = _map_http_status(resp.status_code, "voice list")
        raise SarvamProductError(code, detail, trace=trace)
    data = resp.json() if resp.content else {}
    voices = data.get("voices") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    return {
        "voices": voices if isinstance(voices, list) else [],
        "max_voices": MAX_VOICES_QUOTA,
        "sarvamTrace": trace,
    }


async def create_cloned_voice(
    client: httpx.AsyncClient,
    *,
    ref_audio: bytes,
    consent_audio: bytes,
    name: str,
    language: str = "en-IN",
    ref_filename: str = "sample.wav",
    ref_content_type: str = "audio/wav",
    consent_filename: str = "consent.wav",
    consent_content_type: str = "audio/wav",
) -> dict[str, Any]:
    """Enforce spoken consent gate via Saaras+Prism, then create a voice via ``/voices/create``."""
    _require_sarvam_key("Content Studio voice cloning")
    clean_name = " ".join((name or "").strip().split())[:60]
    if not clean_name:
        raise SarvamProductError(400, "Voice name is required.")
    if not ref_audio:
        raise SarvamProductError(400, "Reference audio sample (10–15s) is required.")
    if len(ref_audio) > MAX_VOICE_REF_BYTES:
        raise SarvamProductError(413, "Reference audio sample must be 50 MB or smaller.")

    lang_code = to_od_in(language)  # Voice cloning keeps od-IN.
    consent = await verify_voice_consent(
        client,
        consent_audio=consent_audio,
        consent_filename=consent_filename,
        consent_content_type=consent_content_type,
    )
    permit_hash, permit_expires = _issue_consent_permit(
        ref_audio, consent_audio, clean_name, lang_code
    )

    started = time.monotonic()
    try:
        resp = await client.post(
            f"{SARVAM_BASE_URL}/voices/create",
            headers=_api_headers(),
            data={
                "name": clean_name,
                "language": lang_code,
                "remove_background_noise": "true",
            },
            files={
                "file": (
                    Path(ref_filename).name[:80],
                    ref_audio,
                    ref_content_type or "audio/wav",
                )
            },
            timeout=30.0,
        )
    except httpx.TimeoutException:
        trace = record_trace(
            product="content-studio",
            model="instant-voice-clone",
            endpoint="/voices/create",
            latency_ms=_elapsed_ms(started),
            status="timeout",
        )
        raise SarvamProductError(504, "Voice cloning timed out.", trace=trace) from None
    except httpx.HTTPError:
        trace = record_trace(
            product="content-studio",
            model="instant-voice-clone",
            endpoint="/voices/create",
            latency_ms=_elapsed_ms(started),
            status="network_error",
        )
        raise SarvamProductError(502, "Voice cloning service unreachable.", trace=trace) from None

    trace = record_trace(
        product="content-studio",
        model="instant-voice-clone",
        endpoint="/voices/create",
        latency_ms=_elapsed_ms(started),
        status=resp.status_code,
    )
    if resp.status_code >= 400:
        code, detail = _map_http_status(resp.status_code, "voice cloning")
        raise SarvamProductError(code, detail, trace=trace)
    data = resp.json() if resp.content else {}
    voice_id = str(data.get("voice_id") or data.get("id") or "").strip()
    if not voice_id:
        raise SarvamProductError(502, "Voice creation response missing voice_id.", trace=trace)
    return {
        "voice_id": voice_id,
        "name": clean_name,
        "language_code": lang_code,
        "permit_hash": permit_hash,
        "permit_expires_at": permit_expires,
        "consent_score": consent["consent_score"],
        "consent_transcript": consent["consent_transcript"],
        "sarvamTrace": trace,
    }


async def delete_cloned_voice(client: httpx.AsyncClient, voice_id: str) -> dict[str, Any]:
    _require_sarvam_key("Content Studio voice delete")
    clean_id = (voice_id or "").strip()
    if not _SAFE_ID_RE.match(clean_id):
        raise SarvamProductError(400, "Invalid voice_id.")
    started = time.monotonic()
    try:
        resp = await client.delete(
            f"{SARVAM_BASE_URL}/voices/delete/{clean_id}",
            headers=_api_headers(),
            timeout=15.0,
        )
    except httpx.HTTPError:
        trace = record_trace(
            product="content-studio",
            model="instant-voice-clone",
            endpoint="/voices/delete/{voice_id}",
            latency_ms=_elapsed_ms(started),
            status="network_error",
        )
        raise SarvamProductError(502, "Voice delete unreachable.", trace=trace) from None

    trace = record_trace(
        product="content-studio",
        model="instant-voice-clone",
        endpoint="/voices/delete/{voice_id}",
        latency_ms=_elapsed_ms(started),
        status=resp.status_code,
    )
    if resp.status_code >= 400:
        code, detail = _map_http_status(resp.status_code, "voice deletion")
        raise SarvamProductError(code, detail, trace=trace)
    return {"deleted": True, "voice_id": clean_id, "sarvamTrace": trace}


async def narrate_with_cloned_voice(
    client: httpx.AsyncClient,
    *,
    voice_id: str,
    text: str,
    language: str = "en-IN",
) -> dict[str, Any]:
    """Synthesize narration audio in a saved cloned voice via ``POST /voices/clone``."""
    _require_sarvam_key("Content Studio narration")
    clean_id = (voice_id or "").strip()
    if not _SAFE_ID_RE.match(clean_id):
        raise SarvamProductError(400, "Invalid voice_id.")
    clean_text = (text or "").strip()
    if not clean_text:
        raise SarvamProductError(400, "Narration text is required.")
    if len(clean_text) > 1000:
        raise SarvamProductError(400, "Narration text must be 1,000 characters or fewer.")

    lang_code = to_od_in(language)  # Voice cloning keeps od-IN.
    started = time.monotonic()
    try:
        resp = await client.post(
            f"{SARVAM_BASE_URL}/voices/clone",
            headers=_api_headers(json_content=True),
            json={
                "voice_id": clean_id,
                "text": clean_text,
                "language_code": lang_code,
                "output_audio_codec": "wav",
            },
            timeout=25.0,
        )
    except httpx.TimeoutException:
        trace = record_trace(
            product="content-studio",
            model="instant-voice-clone",
            endpoint="/voices/clone",
            latency_ms=_elapsed_ms(started),
            status="timeout",
        )
        raise SarvamProductError(504, "Voice narration timed out.", trace=trace) from None
    except httpx.HTTPError:
        trace = record_trace(
            product="content-studio",
            model="instant-voice-clone",
            endpoint="/voices/clone",
            latency_ms=_elapsed_ms(started),
            status="network_error",
        )
        raise SarvamProductError(502, "Voice narration service unreachable.", trace=trace) from None

    trace = record_trace(
        product="content-studio",
        model="instant-voice-clone",
        endpoint="/voices/clone",
        latency_ms=_elapsed_ms(started),
        status=resp.status_code,
    )
    if resp.status_code >= 400:
        code, detail = _map_http_status(resp.status_code, "voice narration")
        raise SarvamProductError(code, detail, trace=trace)
    data = resp.json() if resp.content else {}
    audio_b64 = data.get("audio_b64") or data.get("audio")
    if not audio_b64 and isinstance(data.get("audios"), list) and data["audios"]:
        audio_b64 = data["audios"][0]
    if not isinstance(audio_b64, str) or not audio_b64:
        raise SarvamProductError(502, "Voice narration returned no audio.", trace=trace)
    # Validate base64 cleanly without failing on harmless whitespace.
    try:
        base64.b64decode("".join(audio_b64.split()), validate=True)
    except Exception:
        raise SarvamProductError(502, "Voice narration returned invalid audio bytes.", trace=trace) from None
    return {
        "audio_b64": audio_b64,
        "content_type": "audio/wav",
        "voice_id": clean_id,
        "language_code": lang_code,
        "sarvamTrace": trace,
    }


def estimate_dubbing_cost_inr(duration_seconds: float, target_count: int = 1) -> float:
    """Explicit ₹40/min per target language cost estimate."""
    mins = max(1.0, float(duration_seconds)) / 60.0
    return round(mins * DUBBING_RATE_INR_PER_MIN * max(1, int(target_count)), 2)


async def create_dubbing_job(
    client: httpx.AsyncClient,
    *,
    file_bytes: bytes,
    filename: str = "clip.mp4",
    content_type: str = "video/mp4",
    source_language: str = "en-IN",
    target_language: str = "hi-IN",
    duration_seconds: float = 0.0,
    confirm_cost: bool = False,
) -> dict[str, Any]:
    """Start a cost-guarded <=30s, 1-language dubbing job (``od-IN`` -> ``or-IN``)."""
    _require_sarvam_key("Content Studio dubbing")
    if not file_bytes:
        raise SarvamProductError(400, "Clip file is empty.")
    if len(file_bytes) > MAX_DUB_BYTES:
        raise SarvamProductError(413, "Dubbing clip must be 25 MB or smaller.")
    if (
        not math.isfinite(duration_seconds)
        or duration_seconds <= 0
        or duration_seconds > MAX_DUB_DURATION_SECONDS
    ):
        raise SarvamProductError(
            400,
            f"Dubbing clip duration must be between 1 and {MAX_DUB_DURATION_SECONDS} seconds.",
        )
    wav_duration = inspect_wav_duration_seconds(file_bytes)
    if wav_duration is not None:
        if wav_duration > MAX_DUB_DURATION_SECONDS + 0.5:
            raise SarvamProductError(
                400,
                f"Audio duration ({wav_duration:.1f}s) exceeds maximum of {MAX_DUB_DURATION_SECONDS} seconds.",
            )
        duration_seconds = max(duration_seconds, wav_duration)

    cost_estimate = estimate_dubbing_cost_inr(duration_seconds, target_count=1)
    if not confirm_cost:
        raise SarvamProductError(
            400,
            f"Explicit cost confirmation required (estimated ₹{cost_estimate:.2f} at ₹40/min per target language).",
            extra={"cost_estimate_inr": cost_estimate},
        )

    src_code = to_or_in(source_language, allow_auto=True)
    target_code = to_or_in(target_language)  # Dubbing requires or-IN for Odia!
    safe_name = Path(filename or "clip.mp4").name[:100]
    is_audio_only = (content_type or "").startswith("audio/") or Path(safe_name).suffix.lower() in (
        ".mp3",
        ".wav",
        ".m4a",
        ".ogg",
    )
    started = time.monotonic()
    try:
        create_resp = await client.post(
            f"{SARVAM_BASE_URL}/dubbing/jobs",
            headers=_api_headers(json_content=True),
            json={
                "src_lang": src_code,
                "target_langs": [target_code],
                "export_options": ["audio", "srt"] if is_audio_only else ["video", "srt"],
                "voice_cloning": True,
                "num_speakers": 1,
                "filename": safe_name,
            },
            timeout=20.0,
        )
        if create_resp.status_code >= 400:
            code, detail = _map_http_status(create_resp.status_code, "dubbing job creation")
            trace = record_trace(
                product="content-studio",
                model="dubbing",
                endpoint="/dubbing/jobs",
                latency_ms=_elapsed_ms(started),
                status=create_resp.status_code,
            )
            raise SarvamProductError(code, detail, trace=trace)
        created = create_resp.json() if create_resp.content else {}
        job_id = str(created.get("job_id") or "").strip()
        upload_url = str(created.get("upload_url") or "").strip()
        if not job_id or not upload_url:
            raise SarvamProductError(502, "Dubbing API response missing job_id or upload_url.")

        # Signed Azure BlockBlob PUT — MUST NOT include api-subscription-key header!
        put_resp = await client.put(
            upload_url,
            headers={
                "x-ms-blob-type": "BlockBlob",
                "Content-Type": content_type or "video/mp4",
            },
            content=file_bytes,
            timeout=30.0,
        )
        if put_resp.status_code >= 400:
            trace = record_trace(
                product="content-studio",
                model="dubbing",
                endpoint="/dubbing/upload",
                latency_ms=_elapsed_ms(started),
                status=put_resp.status_code,
            )
            raise SarvamProductError(
                502, f"Dubbing media upload failed (HTTP {put_resp.status_code}).", trace=trace
            )

        start_resp = await client.post(
            f"{SARVAM_BASE_URL}/dubbing/jobs/{job_id}/start",
            headers=_api_headers(),
            timeout=20.0,
        )
        if start_resp.status_code >= 400:
            code, detail = _map_http_status(start_resp.status_code, "dubbing start")
            trace = record_trace(
                product="content-studio",
                model="dubbing",
                endpoint="/dubbing/jobs/{job_id}/start",
                latency_ms=_elapsed_ms(started),
                status=start_resp.status_code,
            )
            raise SarvamProductError(code, detail, trace=trace)
    except SarvamProductError:
        raise
    except httpx.TimeoutException:
        trace = record_trace(
            product="content-studio",
            model="dubbing",
            endpoint="/dubbing/jobs",
            latency_ms=_elapsed_ms(started),
            status="timeout",
        )
        raise SarvamProductError(504, "Dubbing job submission timed out.", trace=trace) from None
    except httpx.HTTPError:
        trace = record_trace(
            product="content-studio",
            model="dubbing",
            endpoint="/dubbing/jobs",
            latency_ms=_elapsed_ms(started),
            status="network_error",
        )
        raise SarvamProductError(502, "Dubbing service unreachable.", trace=trace) from None

    trace = record_trace(
        product="content-studio",
        model="dubbing",
        endpoint="/dubbing/jobs",
        latency_ms=_elapsed_ms(started),
        status="started",
    )
    return {
        "job_id": job_id,
        "status": "started",
        "source_language": src_code,
        "target_language": target_code,
        "duration_seconds": duration_seconds,
        "cost_estimate_inr": cost_estimate,
        "sarvamTrace": trace,
    }


async def get_dubbing_job_status(client: httpx.AsyncClient, job_id: str) -> dict[str, Any]:
    _require_sarvam_key("Content Studio dubbing status")
    clean_id = (job_id or "").strip()
    if not _SAFE_ID_RE.match(clean_id):
        raise SarvamProductError(400, "Invalid dubbing job_id.")
    started = time.monotonic()
    try:
        live_resp = await client.get(
            f"{SARVAM_BASE_URL}/dubbing/jobs/{clean_id}/live-status",
            headers=_api_headers(),
            timeout=15.0,
        )
        export_resp = await client.get(
            f"{SARVAM_BASE_URL}/dubbing/jobs/{clean_id}/export-status",
            headers=_api_headers(),
            params={"limit": 10},
            timeout=15.0,
        )
    except httpx.HTTPError:
        trace = record_trace(
            product="content-studio",
            model="dubbing",
            endpoint="/dubbing/jobs/{job_id}/export-status",
            latency_ms=_elapsed_ms(started),
            status="network_error",
        )
        raise SarvamProductError(502, "Dubbing status unreachable.", trace=trace) from None

    trace = record_trace(
        product="content-studio",
        model="dubbing",
        endpoint="/dubbing/jobs/{job_id}/export-status",
        latency_ms=_elapsed_ms(started),
        status=export_resp.status_code,
    )
    if live_resp.status_code >= 400 and export_resp.status_code >= 400:
        code, detail = _map_http_status(export_resp.status_code, "dubbing status")
        raise SarvamProductError(code, detail, trace=trace)
    live_data = live_resp.json() if live_resp.status_code < 400 and live_resp.content else {}
    export_data = export_resp.json() if export_resp.status_code < 400 and export_resp.content else {}
    exports = (
        export_data.get("exports")
        or export_data.get("items")
        or export_data.get("downloads")
        or []
    )
    overall_status = str(
        export_data.get("status") or live_data.get("status") or "processing"
    ).lower()
    return {
        "job_id": clean_id,
        "status": overall_status,
        "live_status": live_data,
        "exports": exports,
        "sarvamTrace": trace,
    }


# ---------------------------------------------------------------------------
# 5. Cowork (Managed Agents tool loop + numeric verifier + 105B fallback)
# ---------------------------------------------------------------------------


COWORK_INSTRUCTIONS = (
    "You are Safar Cowork, a group-trip coordination agent. Before drafting any brief, "
    "ALWAYS call get_trip_state, compute_split_bill, and check_packing_and_conflicts. "
    "Never invent rupee amounts, dates, or bookings; copy exact INR numbers returned by tools "
    "using Indian digit grouping (e.g. ₹19,256, ₹77,024, ₹2,95,214). "
    "State clearly if per_person_inr exceeds target_per_person_inr — never claim within or under budget "
    "when is_over_budget is true. "
    "Respond concisely with a Markdown group brief and a short WhatsApp-ready shareable message."
)

COWORK_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_trip_state",
            "description": "Read the active trip destination, dates, travellers, budget, and scheduled stops.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compute_split_bill",
            "description": "Deterministically calculate exact per-person INR split and remainder for the group.",
            "parameters": {
                "type": "object",
                "properties": {
                    "travellers_count": {"type": "integer", "minimum": 1, "maximum": 50},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_packing_and_conflicts",
            "description": "Generate trip-specific packing items and detect time overlaps or budget overruns.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
]


COWORK_MODEL = "sarvam-105b"
COWORK_SETTINGS: dict[str, Any] = {
    "version": 1,
    "model": COWORK_MODEL,
    "temperature": 0.2,
    "max_output_tokens": 1200,
    "limits": {
        "max_turns": 6,
        "max_tool_calls_per_turn": 6,
        "max_tokens_per_turn": 80_000,
    },
    "builtin_tools": {
        "web_search": False,
        "sandbox": False,
        "code_mode": False,
        "todo": False,
        "schedules": False,
        "clarify": False,
        "subagents": False,
    },
    "function_timeout_seconds": 30,
    "functions": [tool["function"] for tool in COWORK_TOOLS],
}


def _cowork_spec_hash() -> str:
    payload = json.dumps(
        {
            "instructions": COWORK_INSTRUCTIONS,
            "settings": COWORK_SETTINGS,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:8]


def _extract_context_numbers(text: str) -> set[int]:
    nums: set[int] = set()
    if not text:
        return nums
    for raw in _CURRENCY_NUM_RE.findall(text):
        nums.add(int(raw.replace(",", "")))
    for raw in _LARGE_PLAIN_NUM_RE.findall(text):
        nums.add(int(raw.replace(",", "")))
    return nums


def _allowed_numbers_from_trip(
    snapshot: dict[str, Any],
    split_bill: dict[str, Any],
    conflicts_info: dict[str, Any],
) -> set[int]:
    allowed: set[int] = {0}
    trip = _trip_from_snapshot(snapshot)
    if trip:
        allowed.update({trip.days, trip.travellers, trip.budgetPerPerson})
    allowed.update(
        {
            int(split_bill.get("travellers", 0) or 0),
            int(split_bill.get("group_total_inr", 0) or 0),
            int(split_bill.get("per_person_inr", 0) or 0),
            int(split_bill.get("remainder_inr", 0) or 0),
            int(split_bill.get("target_per_person_inr", 0) or 0),
        }
    )
    for val in (split_bill.get("breakdown_per_person_inr") or {}).values():
        if isinstance(val, (int, float)):
            allowed.add(int(round(val)))
    budget = compute_budget_summary(snapshot)
    for key in (
        "transportPerPerson",
        "stayPerPerson",
        "activitiesPerPerson",
        "foodEstimatePerPerson",
        "bufferPerPerson",
        "totalPerPerson",
        "groupTotal",
        "deltaFromTarget",
    ):
        val = budget.get(key)
        if isinstance(val, (int, float)):
            allowed.add(abs(int(round(val))))
    stops, _ = _resolve_stops(snapshot)
    for stop in stops:
        if isinstance(stop, dict):
            if isinstance(stop.get("costPerPerson"), (int, float)):
                allowed.add(int(round(stop["costPerPerson"])))
            for field in ("title", "area", "note", "duration"):
                allowed.update(_extract_context_numbers(str(stop.get(field) or "")))
    for packing_item in conflicts_info.get("packing") or []:
        allowed.update(_extract_context_numbers(str(packing_item)))
    for conflict in conflicts_info.get("conflicts") or []:
        if isinstance(conflict, dict):
            allowed.update(_extract_context_numbers(str(conflict.get("message") or "")))
    return allowed


def verify_numbers_against_trip(text: str, allowed_values: Iterable[int | float]) -> dict[str, Any]:
    """Deterministically verify currency amounts / large numbers in text against real trip math."""
    source = text or ""
    allowed_set = {abs(int(round(v))) for v in allowed_values if isinstance(v, (int, float))}
    allowed_set.add(0)
    checked = 0
    unverified: list[int] = []
    seen_spans: set[tuple[int, int]] = set()

    for match in _CURRENCY_NUM_RE.finditer(source):
        seen_spans.add(match.span(1))
        num = int(match.group(1).replace(",", ""))
        checked += 1
        if num not in allowed_set and num not in unverified:
            unverified.append(num)

    for match in _LARGE_PLAIN_NUM_RE.finditer(source):
        span = match.span(1)
        if span in seen_spans:
            continue
        # Ignore plain quantities explicitly followed by non-currency units (e.g. "10,000 mAh").
        if _NON_CURRENCY_UNIT_AFTER_RE.match(source[span[1] :]):
            continue
        num = int(match.group(1).replace(",", ""))
        # Ignore calendar years (e.g. 2026) when not currency-prefixed.
        if 2020 <= num <= 2035 and "," not in match.group(1):
            continue
        checked += 1
        if num not in allowed_set and num not in unverified:
            unverified.append(num)

    return {
        "passed": len(unverified) == 0,
        "checked_count": checked,
        "unverified_amounts": unverified,
        "allowed_count": len(allowed_set),
    }


def _execute_cowork_tool(
    name: str,
    args: dict[str, Any],
    snapshot: dict[str, Any],
    default_travellers: int | None,
) -> dict[str, Any]:
    if name == "get_trip_state":
        stops, skipped = _resolve_stops(snapshot)
        trip = _trip_from_snapshot(snapshot)
        budget = compute_budget_summary(snapshot)
        return {
            "destination": snapshot.get("destinationName")
            or (trip.destinationName if trip else None)
            or (trip.destinationId if trip else None),
            "origin": trip.origin if trip else None,
            "days": trip.days if trip else None,
            "month": trip.month if trip else None,
            "startDate": trip.startDate if trip else None,
            "travellers": default_travellers or (trip.travellers if trip else 2),
            "transportMode": trip.transportMode if trip else None,
            "stayStyle": trip.stayStyle if trip else None,
            "budgetPerPerson": trip.budgetPerPerson if trip else None,
            "totalPerPerson": budget.get("totalPerPerson"),
            "groupTotal": budget.get("groupTotal"),
            "isOverBudget": bool(budget.get("isOverBudget", False)),
            "deltaFromTarget": budget.get("deltaFromTarget"),
            "budgetSource": budget.get("source"),
            "stops": stops[:20],
            "skipped": skipped,
        }
    if name == "compute_split_bill":
        req_count = args.get("travellers_count")
        count = int(req_count) if isinstance(req_count, (int, float)) and req_count > 0 else default_travellers
        return compute_split_bill(snapshot, count)
    if name == "check_packing_and_conflicts":
        return compute_packing_and_conflicts(snapshot)
    return {"error": f"Unknown tool: {name}"}


def _deterministic_cowork_brief(
    snapshot: dict[str, Any],
    split_bill: dict[str, Any],
    conflicts_info: dict[str, Any],
    *,
    goal: str | None = None,
) -> tuple[str, str]:
    trip = _trip_from_snapshot(snapshot)
    dest = (
        snapshot.get("destinationName")
        or (trip.destinationName if trip else None)
        or (trip.destinationId if trip else None)
        or "your trip"
    )
    days = trip.days if trip else 2
    when = (trip.startDate or trip.month) if trip else "Upcoming"
    lines = [
        f"## {days}-Day {dest} Group Brief ({when})",
        f"- **Travellers:** {split_bill['travellers']}",
        f"- **Group Total:** {_format_inr(split_bill['group_total_inr'])}",
        f"- **Per Person:** {_format_inr(split_bill['per_person_inr'])}"
        + (
            f" (+{_format_inr(split_bill['remainder_inr'])} rounding remainder)"
            if split_bill["remainder_inr"]
            else ""
        ),
    ]
    target = int(split_bill.get("target_per_person_inr", 0) or 0)
    if target > 0 and split_bill["per_person_inr"] > 0:
        if split_bill["is_over_budget"]:
            diff = split_bill["per_person_inr"] - target
            lines.append(
                f"- **Budget Status:** Over {_format_inr(target)}/person target by {_format_inr(diff)}/person"
            )
        else:
            lines.append(f"- **Budget Status:** Within {_format_inr(target)}/person target")
    if goal:
        lines.append(f"- **Goal:** {goal.strip()[:200]}")
    if conflicts_info["conflicts"]:
        lines.append("\n### Open Conflicts")
        for c in conflicts_info["conflicts"]:
            lines.append(f"- {c['message']}")
    else:
        lines.append("\n### Conflicts\n- None detected.")
    lines.append("\n### Packing Checklist")
    for item in conflicts_info["packing"][:6]:
        lines.append(f"- {item}")

    whatsapp = (
        f"Safar brief for {days}-day {dest} ({when}): "
        f"{split_bill['travellers']} travellers, total {_format_inr(split_bill['group_total_inr'])}, "
        f"{_format_inr(split_bill['per_person_inr'])} per person. "
        f"{conflicts_info['conflict_count']} conflict(s) flagged."
    )
    return "\n".join(lines), whatsapp


def _extract_response_text(resp_json: dict[str, Any]) -> str:
    if isinstance(resp_json.get("output_text"), str) and resp_json["output_text"].strip():
        return resp_json["output_text"].strip()
    output = resp_json.get("output")
    if isinstance(output, str) and output.strip():
        return output.strip()
    if isinstance(output, list):
        assistant_msgs: list[str] = []
        fallback_msgs: list[str] = []
        for item in output:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").lower()
            chunks: list[str] = []
            if isinstance(item.get("text"), str):
                chunks.append(item["text"])
            for part in item.get("parts") or []:
                if (
                    isinstance(part, dict)
                    and part.get("type") == "text"
                    and isinstance(part.get("text"), str)
                ):
                    chunks.append(part["text"])
            for content_item in item.get("content") or []:
                if isinstance(content_item, dict) and isinstance(content_item.get("text"), str):
                    chunks.append(content_item["text"])
            msg_text = "".join(chunks).strip()
            if msg_text:
                fallback_msgs.append(msg_text)
                if role in ("", "assistant"):
                    assistant_msgs.append(msg_text)
        chosen = assistant_msgs or fallback_msgs
        if chosen:
            return "\n".join(chosen).strip()
    choices = resp_json.get("choices")
    if isinstance(choices, list) and choices:
        msg = choices[0].get("message") if isinstance(choices[0], dict) else {}
        if isinstance(msg, dict) and isinstance(msg.get("content"), str):
            return msg["content"].strip()
    return ""


def _extract_required_tool_calls(resp_json: dict[str, Any]) -> list[dict[str, Any]]:
    raw_actions = resp_json.get("requiredActions")
    if isinstance(raw_actions, list) and raw_actions:
        calls: list[dict[str, Any]] = []
        for item in raw_actions:
            if not isinstance(item, dict):
                continue
            if item.get("type") not in (None, "function_call"):
                continue
            name = str(item.get("name") or "").strip()
            raw_args = item.get("arguments")
            if isinstance(raw_args, str):
                try:
                    parsed_args = json.loads(raw_args) if raw_args.strip() else {}
                except ValueError:
                    parsed_args = {}
            elif isinstance(raw_args, dict):
                parsed_args = raw_args
            else:
                parsed_args = {}
            call_id = str(item.get("toolCallId") or item.get("id") or secrets.token_hex(4))
            req_id = str(item.get("requestId") or "").strip()
            if name:
                calls.append(
                    {"id": call_id, "name": name, "arguments": parsed_args, "request_id": req_id}
                )
        return calls

    req = resp_json.get("required_action") if isinstance(resp_json.get("required_action"), dict) else {}
    submit = req.get("submit_tool_outputs") if isinstance(req.get("submit_tool_outputs"), dict) else {}
    raw_calls = submit.get("tool_calls") or resp_json.get("tool_calls") or []
    calls = []
    for item in raw_calls:
        if not isinstance(item, dict):
            continue
        fn = item.get("function") if isinstance(item.get("function"), dict) else {}
        name = str(fn.get("name") or item.get("name") or "").strip()
        raw_args = fn.get("arguments") if "arguments" in fn else item.get("arguments")
        if isinstance(raw_args, str):
            try:
                parsed_args = json.loads(raw_args) if raw_args.strip() else {}
            except ValueError:
                parsed_args = {}
        elif isinstance(raw_args, dict):
            parsed_args = raw_args
        else:
            parsed_args = {}
        call_id = str(item.get("id") or item.get("call_id") or secrets.token_hex(4))
        if name:
            calls.append({"id": call_id, "name": name, "arguments": parsed_args, "request_id": ""})
    return calls


async def _deploy_cowork_agent(
    client: httpx.AsyncClient,
    base_url: str,
    headers: dict[str, str],
    agent_id: str,
) -> None:
    ver_resp = await client.post(
        f"{base_url}/v2/agents/{agent_id}/versions",
        headers=headers,
        json={"note": "Made by Safar"},
        timeout=15.0,
    )
    if ver_resp.status_code >= 400 and ver_resp.status_code != 409:
        raise SarvamProductError(
            ver_resp.status_code,
            _http_error_summary(ver_resp, "Failed to save Cowork agent version."),
        )

    dep_resp = await client.post(
        f"{base_url}/v2/agents/{agent_id}/deploy",
        headers=headers,
        json={},
        timeout=15.0,
    )
    if dep_resp.status_code >= 400:
        raise SarvamProductError(
            dep_resp.status_code,
            _http_error_summary(dep_resp, "Failed to deploy Cowork agent."),
        )


async def _ensure_cowork_agent(client: httpx.AsyncClient, base_url: str) -> str:
    env_id = os.getenv("SARVAM_COWORK_AGENT_ID", "").strip()
    if env_id:
        return env_id
    spec_hash = _cowork_spec_hash()
    with _COWORK_AGENT_LOCK:
        cached = _COWORK_AGENT_CACHE.get(spec_hash)
    if cached:
        return cached

    async with _get_cowork_async_lock():
        with _COWORK_AGENT_LOCK:
            cached = _COWORK_AGENT_CACHE.get(spec_hash)
        if cached:
            return cached

        agent_name = f"safar-trip-cowork-{spec_hash}"
        headers = _managed_agents_headers()
        list_resp = await client.get(f"{base_url}/v2/agents?limit=100", headers=headers, timeout=15.0)
        if list_resp.status_code < 400 and list_resp.content:
            listed = list_resp.json()
            agents = listed.get("data") or listed.get("agents") or (listed if isinstance(listed, list) else [])
            for agent in agents:
                if isinstance(agent, dict) and agent.get("name") == agent_name and agent.get("id"):
                    agent_id = str(agent["id"])
                    is_live = bool(agent.get("liveVersion")) or (
                        bool(agent.get("deployState")) and agent.get("deployState") != "draft"
                    )
                    if not is_live:
                        await _deploy_cowork_agent(client, base_url, headers, agent_id)
                    with _COWORK_AGENT_LOCK:
                        _COWORK_AGENT_CACHE[spec_hash] = agent_id
                    return agent_id

        create_resp = await client.post(
            f"{base_url}/v2/agents",
            headers=headers,
            json={
                "name": agent_name,
                "description": "Safar group-trip coordination agent.",
                "instructions": COWORK_INSTRUCTIONS,
                "settings": COWORK_SETTINGS,
            },
            timeout=15.0,
        )
        if create_resp.status_code >= 400:
            raise SarvamProductError(
                create_resp.status_code,
                _http_error_summary(create_resp, "Failed to create Cowork agent."),
            )
        created = create_resp.json() if create_resp.content else {}
        agent_id = str(created.get("id") or "").strip()
        if not agent_id:
            raise SarvamProductError(502, "Cowork agent create missing id.")

        if not created.get("liveVersion"):
            await _deploy_cowork_agent(client, base_url, headers, agent_id)

        with _COWORK_AGENT_LOCK:
            _COWORK_AGENT_CACHE[spec_hash] = agent_id
        return agent_id


def clear_cowork_agent_cache() -> None:
    with _COWORK_AGENT_LOCK:
        _COWORK_AGENT_CACHE.clear()


async def run_cowork_trip_brief(
    client: httpx.AsyncClient,
    *,
    snapshot: dict[str, Any],
    travellers_count: int | None = None,
    language: str = "en-IN",
    goal: str | None = None,
) -> dict[str, Any]:
    """Run Cowork Managed Agent tool-calling loop with cleanup and transparent 105B fallback."""
    split_bill = compute_split_bill(snapshot, travellers_count)
    conflicts_info = compute_packing_and_conflicts(snapshot)
    allowed_nums = _allowed_numbers_from_trip(snapshot, split_bill, conflicts_info)
    tool_calls_log: list[dict[str, Any]] = []
    lang_code = normalize_language_code(language)

    user_prompt = (
        f"Coordinate a group trip brief in {lang_code}. "
        f"Travellers count: {split_bill['travellers']}. "
        f"Goal: {(goal or 'Summarize itinerary, split budget accurately, flag conflicts, and draft a WhatsApp update.').strip()[:400]}"
    )

    brief_markdown = ""
    whatsapp_draft = ""
    used_fallback = False
    agent_id: str | None = None
    trace: dict[str, Any] | None = None

    if sarvam_ready() and _api_key():
        base_url = managed_agents_url()
        headers = _managed_agents_headers()
        conv_id: str | None = None
        started = time.monotonic()
        try:
            agent_id = await _ensure_cowork_agent(client, base_url)
            conv_resp = await client.post(
                f"{base_url}/v1/conversations",
                headers=headers,
                json={"agentId": agent_id},
                timeout=15.0,
            )
            if conv_resp.status_code >= 400:
                raise SarvamProductError(
                    conv_resp.status_code,
                    _http_error_summary(conv_resp, "Failed to open Cowork conversation."),
                )
            conv_id = str((conv_resp.json() or {}).get("id") or "").strip()
            if not conv_id:
                raise SarvamProductError(502, "Cowork conversation missing id.")

            resp = await client.post(
                f"{base_url}/v1/responses",
                headers=headers,
                json={
                    "id": conv_id,
                    "stream": False,
                    "message": {
                        "id": str(uuid.uuid4()),
                        "role": "user",
                        "parts": [{"type": "text", "text": user_prompt}],
                    },
                },
                timeout=25.0,
            )
            if resp.status_code >= 400:
                raise SarvamProductError(
                    resp.status_code,
                    _http_error_summary(resp, "Cowork response failed."),
                )
            data = resp.json() if resp.content else {}
            conv_base = f"{base_url}/v1/conversations/{conv_id}"
            response_id = str(data.get("responseId") or "").strip()

            if response_id:
                # Non-streaming Managed Agents contract: poll /status, submit /tool-results, fetch final output.
                answered_requests: set[str] = set()
                deadline = time.monotonic() + 45.0
                wait_s = 0.5
                while time.monotonic() < deadline:
                    await asyncio.sleep(wait_s)
                    status_resp = await client.get(
                        f"{conv_base}/responses/{response_id}/status",
                        headers=headers,
                        timeout=15.0,
                    )
                    if status_resp.status_code >= 400:
                        raise SarvamProductError(
                            status_resp.status_code,
                            _http_error_summary(status_resp, "Cowork status poll failed."),
                        )
                    status_data = status_resp.json() if status_resp.content else {}
                    status = str(status_data.get("status") or "").lower()
                    if status == "completed":
                        final_resp = await client.get(
                            f"{conv_base}/responses/{response_id}",
                            headers=headers,
                            timeout=15.0,
                        )
                        if final_resp.status_code >= 400:
                            raise SarvamProductError(
                                final_resp.status_code,
                                _http_error_summary(final_resp, "Cowork response fetch failed."),
                            )
                        brief_markdown = _extract_response_text(
                            final_resp.json() if final_resp.content else {}
                        )
                        break
                    if status == "requires_action":
                        calls = _extract_required_tool_calls(status_data)
                        request_id = next((c["request_id"] for c in calls if c["request_id"]), "")
                        if not calls or not request_id:
                            raise SarvamProductError(
                                502, "Cowork requires_action missing tool calls or requestId."
                            )
                        if request_id in answered_requests:
                            wait_s = min(1.5, wait_s * 1.2)
                            continue
                        answered_requests.add(request_id)
                        results = []
                        for call in calls:
                            tc_started = time.monotonic()
                            result = _execute_cowork_tool(
                                call["name"], call["arguments"], snapshot, travellers_count
                            )
                            tool_calls_log.append(
                                {
                                    "tool": call["name"],
                                    "args": call["arguments"],
                                    "ok": "error" not in result,
                                    "latency_ms": max(0, int(round(_elapsed_ms(tc_started)))),
                                }
                            )
                            results.append(
                                {
                                    "toolCallId": call["id"],
                                    "output": json.dumps(result, ensure_ascii=False),
                                    "isError": "error" in result,
                                }
                            )
                        tr_resp = await client.post(
                            f"{conv_base}/tool-results",
                            headers={**headers, "Idempotency-Key": request_id},
                            json={"requestId": request_id, "results": results, "stream": False},
                            timeout=25.0,
                        )
                        if tr_resp.status_code >= 400:
                            raise SarvamProductError(
                                tr_resp.status_code,
                                _http_error_summary(tr_resp, "Cowork tool-results failed."),
                            )
                        tr_data = tr_resp.json() if tr_resp.content else {}
                        response_id = str(tr_data.get("responseId") or response_id).strip()
                        wait_s = 0.4
                    elif status in ("in_progress", "queued", "pending", "running"):
                        wait_s = min(1.5, wait_s * 1.2)
                    else:
                        raise SarvamProductError(
                            502,
                            _sanitize_error_reason(f"Cowork response ended with status: {status}"),
                        )
                else:
                    raise SarvamProductError(504, "Cowork response polling timed out.")
            else:
                brief_markdown = _extract_response_text(data)

            if not brief_markdown:
                raise SarvamProductError(502, "Cowork agent returned empty output.")
            trace = record_trace(
                product="cowork",
                model=COWORK_MODEL,
                endpoint="/v1/responses",
                latency_ms=_elapsed_ms(started),
                status="completed",
                fallback=False,
            )
        except Exception as exc:
            reason = _sanitize_error_reason(
                exc.detail if isinstance(exc, SarvamProductError) else f"{type(exc).__name__}: {exc}"
            )
            trace_status: str | int = (
                exc.status_code if isinstance(exc, SarvamProductError) else "fallback"
            )
            logger.warning("Cowork Managed Agents fallback (%s: %s)", type(exc).__name__, reason)
            used_fallback = True
            record_trace(
                product="cowork",
                model="managed-agents",
                endpoint="/v1/responses",
                latency_ms=_elapsed_ms(started),
                status=trace_status,
                fallback=True,
                error=reason,
            )
        finally:
            if conv_id:
                try:
                    await client.delete(
                        f"{base_url}/v1/conversations/{conv_id}",
                        headers=headers,
                        timeout=10.0,
                    )
                except Exception as del_exc:
                    logger.debug("Cowork conversation cleanup skipped (%s)", type(del_exc).__name__)
    else:
        used_fallback = True

    if used_fallback or not brief_markdown:
        # Execute tools deterministically so the fallback brief is fully grounded.
        tool_calls_log = [
            {"tool": "get_trip_state", "args": {}, "ok": True},
            {
                "tool": "compute_split_bill",
                "args": {"travellers_count": split_bill["travellers"]},
                "ok": True,
            },
            {"tool": "check_packing_and_conflicts", "args": {}, "ok": True},
        ]
        grounded_context = {
            "trip_state": _execute_cowork_tool("get_trip_state", {}, snapshot, travellers_count),
            "split_bill": split_bill,
            "packing_and_conflicts": conflicts_info,
        }
        if sarvam_ready() and _api_key():
            fb_started = time.monotonic()
            fb_model = llm_model()
            try:
                fb_resp = await client.post(
                    f"{SARVAM_BASE_URL}/v2/chat/completions",
                    headers=_api_headers(json_content=True),
                    json={
                        "model": fb_model,
                        "temperature": 0.2,
                        "max_tokens": 500,
                        "messages": [
                            {"role": "system", "content": COWORK_INSTRUCTIONS},
                            {
                                "role": "user",
                                "content": (
                                    f"{user_prompt}\n\nVerified tool data:\n"
                                    f"{json.dumps(grounded_context, ensure_ascii=False)}"
                                ),
                            },
                        ],
                    },
                    timeout=20.0,
                )
                if fb_resp.status_code < 400:
                    brief_markdown = _extract_response_text(fb_resp.json() if fb_resp.content else {})
                    trace = record_trace(
                        product="cowork",
                        model=fb_model,
                        endpoint="/v2/chat/completions",
                        latency_ms=_elapsed_ms(fb_started),
                        status=fb_resp.status_code,
                        fallback=True,
                    )
                else:
                    trace = record_trace(
                        product="cowork",
                        model=fb_model,
                        endpoint="/v2/chat/completions",
                        latency_ms=_elapsed_ms(fb_started),
                        status=fb_resp.status_code,
                        fallback=True,
                        error=_http_error_summary(fb_resp, "Fallback 105B failed."),
                    )
            except Exception as fb_exc:
                trace = record_trace(
                    product="cowork",
                    model=fb_model,
                    endpoint="/v2/chat/completions",
                    latency_ms=_elapsed_ms(fb_started),
                    status="error",
                    fallback=True,
                    error=_sanitize_error_reason(f"{type(fb_exc).__name__}: {fb_exc}"),
                )

    det_md, det_whatsapp = _deterministic_cowork_brief(
        snapshot, split_bill, conflicts_info, goal=goal
    )
    if not brief_markdown:
        brief_markdown = det_md
        if trace is None:
            trace = record_trace(
                product="cowork",
                model="deterministic-fallback",
                endpoint="local",
                latency_ms=0,
                status="offline_fallback",
                fallback=True,
            )
    whatsapp_draft = det_whatsapp

    numeric_check = verify_numbers_against_trip(brief_markdown, allowed_nums)
    budget_contradiction = bool(
        split_bill.get("is_over_budget")
        and re.search(
            r"(?<!not\s)(?<!isn't\s)(?<!aren't\s)\b(?:within|under|fits?\s+in)\b.{0,28}\bbudget\b",
            brief_markdown,
            re.IGNORECASE,
        )
    )
    if budget_contradiction:
        numeric_check["passed"] = False
        numeric_check["budget_contradiction"] = True
    if not split_bill.get("math_verified", True):
        numeric_check["passed"] = False
        numeric_check["split_math_mismatch"] = True
    return {
        "brief_markdown": brief_markdown,
        "split_bill": split_bill,
        "conflicts": conflicts_info["conflicts"],
        "packing": conflicts_info["packing"],
        "whatsapp_draft": whatsapp_draft,
        "tool_calls": tool_calls_log,
        "numeric_check": numeric_check,
        "used_fallback": used_fallback,
        "agent_id": agent_id,
        "sarvamTrace": trace,
    }


# ---------------------------------------------------------------------------
# Honest 11-product readiness matrix
# ---------------------------------------------------------------------------


def get_product_readiness() -> dict[str, dict[str, Any]]:
    """Return exact honest readiness metadata for all 11 Sarvam products."""
    base_ready = bool(sarvam_ready() and _api_key())
    samvaad_ready = voice_agents_ready()
    return {
        "sarvam-105b": {
            "ready": base_ready,
            "label": "Sarvam 105B",
            "model": llm_model(),
            "endpoint": "/v2/chat/completions",
        },
        "token-factory": {
            "ready": base_ready,
            "label": "Token Factory Vision",
            "model": vision_model(),
            "endpoint": "/v2/chat/completions",
        },
        "sarvam-prism": {
            "ready": base_ready,
            "label": "Sarvam Prism",
            "model": "sarvam-prism",
            "endpoint": "/v2/systemone",
        },
        "saaras": {
            "ready": base_ready,
            "label": "Saaras STT",
            "model": stt_model(),
            "endpoint": "/speech-to-text",
        },
        "bulbul": {
            "ready": base_ready,
            "label": "Bulbul TTS",
            "model": tts_model(),
            "endpoint": "/text-to-speech",
        },
        "dictate": {
            "ready": base_ready,
            "label": "Dictate",
            "model": dictate_model(),
            "endpoint": "/v2/dictate",
        },
        "mayura-translate": {
            "ready": base_ready,
            "label": "Mayura / Translate",
            "model": os.getenv("SARVAM_TRANSLATE_MODEL", "mayura:v1").strip() or "mayura:v1",
            "endpoint": "/translate",
        },
        "document-ai": {
            "ready": base_ready,
            "label": "Document AI",
            "model": doc_ai_model(),
            "endpoint": "/doc-ai/v1/job/extract",
        },
        "voice-agents": {
            "ready": samvaad_ready,
            "label": "Voice Agents (Samvaad)",
            "model": "samvaad",
            "endpoint": "/api/app-runtime/url",
            "setup_hint": None
            if samvaad_ready
            else "Requires SARVAM_VOICE_AGENT_API_KEY, ORG_ID, WORKSPACE_ID, and APP_ID.",
        },
        "content-studio": {
            "ready": base_ready,
            "label": "Content Studio",
            "model": "voice-clone+dubbing",
            "endpoint": "/voices/create, /voices/clone, /dubbing/jobs",
        },
        "cowork": {
            "ready": base_ready,
            "label": "Cowork (Managed Agents)",
            "model": "sarvam-105b",
            "endpoint": f"{managed_agents_url()}/v2/agents + /v1/responses",
        },
    }
