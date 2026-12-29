"""Turn orchestration. Only this module translates plans into allowed UI actions."""

import asyncio
import json
import logging
import math
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from ..models import PLACES, Decision, DynamicDestinationProfile, Preferences, RequestTurn, Trip
from ..storage import is_pricing_fresh
from . import research
from .compaction import prune_tool_output
from .context_builder import ContextBuilder
from .guardrails import LoopDetector, PlanVerifier, StreamingSecretRedactor, redact_secrets
from .language import decide, deep_llm_model, narrate
from .memory_manager import MemoryManager
from .planning import (
    budget_provenance,
    choices,
    estimate_budget_with_live,
    is_truly_live,
    item_provenance,
    itinerary,
    minutes,
    preview,
)
from .providers import (
    cache_destination_fares,
    get_cached_destination_fares,
    get_destination,
    register_destination,
)
from .providers.geo import slugify
from .providers.guides import get_guide
from .schemas import ApprovalRecord
from .state_manager import StateManager
from .tool_registry import (
    ToolAuthorizationError,
    ToolContext,
    ToolExecutionError,
    build_default_tool_registry,
    canonical_args_hash,
)
from .tracing import TraceStore, TurnTrace, get_default_trace_store

logger = logging.getLogger("safar.agent.orchestrator")


def _static_destination_shell(profile: dict) -> dict:
    """Strip user/origin/date/pax-specific fares before storing a dynamic profile globally."""
    return {
        **profile,
        "transportOptions": [],
        "stayOptions": [],
        "pricingSummary": {},
        "pricingExpiresAt": None,
    }


def uid():
    return uuid4().hex


def event(sid, turn, kind, **body):
    return dict(
        eventId=uid(),
        timestamp=datetime.now(UTC).isoformat(),
        sessionId=sid,
        turnId=turn,
        type="agent." + kind,
        source="agent",
        **body,
    )


def money(value):
    n = int(round(value))
    sign = "-" if n < 0 else ""
    digits = str(abs(n))
    if len(digits) <= 3:
        return f"{sign}₹{digits}"
    last3 = digits[-3:]
    rest = digits[:-3]
    groups = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    return f"{sign}₹{','.join(reversed(groups))},{last3}"


def _clean_provenance(prov):
    if not isinstance(prov, dict):
        return None
    cleaned = {k: v for k, v in prov.items() if v is not None}
    if isinstance(cleaned.get("provider"), str):
        cleaned["provider"] = cleaned["provider"][:120] or "Safar"
    if isinstance(cleaned.get("source"), str):
        cleaned["source"] = cleaned["source"][:240]
    if isinstance(cleaned.get("retrievedAt"), str):
        cleaned["retrievedAt"] = cleaned["retrievedAt"][:80]
    if isinstance(cleaned.get("disclaimer"), str):
        cleaned["disclaimer"] = cleaned["disclaimer"][:400]
    if isinstance(cleaned.get("currencyOriginal"), str):
        cleaned["currencyOriginal"] = cleaned["currencyOriginal"][:12]
    if "priceOriginal" in cleaned:
        val = cleaned["priceOriginal"]
        if (
            not isinstance(val, (int, float))
            or isinstance(val, bool)
            or not math.isfinite(val)
            or val < 0
        ):
            cleaned.pop("priceOriginal", None)
    if "fxRate" in cleaned:
        val = cleaned["fxRate"]
        if (
            not isinstance(val, (int, float))
            or isinstance(val, bool)
            or not math.isfinite(val)
            or val <= 0
        ):
            cleaned.pop("fxRate", None)
    return cleaned


def _sanitize_booking_preview(draft: dict) -> dict:
    """Guarantee BookingPreview conforms to SafarUI Zod schema (no null optional provenance keys)."""

    def safe_amount(v):
        return (
            max(0, int(round(v)))
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            else 0
        )

    items = []
    for raw_item in (draft.get("items") or [])[:30]:
        item = {
            **raw_item,
            "id": str(raw_item.get("id") or uid())[:120],
            "label": str(raw_item.get("label") or "Line item")[:160],
            "detail": str(raw_item.get("detail") or "")[:240],
            "amountPerPerson": safe_amount(raw_item.get("amountPerPerson")),
        }
        item_prov = _clean_provenance(item.get("provenance"))
        if item_prov is not None:
            item["provenance"] = item_prov
        else:
            item.pop("provenance", None)
        items.append(item)
    cleaned = {
        **draft,
        "id": str(draft.get("id") or uid())[:120],
        "destinationName": str(draft.get("destinationName") or "Destination")[:120],
        "origin": str(draft.get("origin") or "Delhi")[:120],
        "datesLabel": str(draft.get("datesLabel") or "")[:120],
        "travellers": max(1, min(20, int(draft.get("travellers") or 1))),
        "items": items,
        "totalPerPerson": safe_amount(draft.get("totalPerPerson")),
        "groupTotal": safe_amount(draft.get("groupTotal")),
        "currency": "INR",
        "cancellationPolicy": str(draft.get("cancellationPolicy") or "")[:400],
        "disclaimer": str(draft.get("disclaimer") or "")[:400],
    }
    top_prov = _clean_provenance(cleaned.get("provenance"))
    if top_prov is not None:
        cleaned["provenance"] = top_prov
    else:
        cleaned.pop("provenance", None)
    return cleaned


async def tool(name, **kwargs):
    # Use the same validated FastMCP registry as the standalone stdio server.
    content = await research.mcp.call_tool(name, kwargs)
    return json.loads(content[0].text)


def revise(s, d, *, dest_override: dict | None = None):
    """Merge validated changes without erasing manual choices or leaking stale trip defaults."""
    t = s.trip.model_copy(deep=True)
    pref = s.preferences.model_copy(deep=True)
    changing = bool(d.destinationId and d.destinationId != t.destinationId)
    if changing:
        new_dest = (
            dest_override
            if dest_override is not None and dest_override.get("id") == d.destinationId
            else get_destination(d.destinationId)
        )
        t.destinationId = d.destinationId
        t.selectedExperienceIds = []
        t.customItinerary = None
        if new_dest:
            t.days = new_dest["defaultDays"]
            if d.startDate is None and d.month is None:
                t.startDate = None
                best_months = new_dest.get("bestMonths") or []
                if best_months and t.month not in best_months:
                    t.month = best_months[0]
            if d.budgetPerPerson is None:
                typical = int(new_dest.get("typicalWeekendBudget") or 5000)
                t.budgetPerPerson = max(500, min(500000, typical))
            if d.transportMode is None:
                is_intl = (new_dest.get("countryCode") or "").upper() not in ("", "IN") or (
                    new_dest.get("country") or "India"
                ).lower() != "india"
                avail_opts = [
                    o
                    for o in (new_dest.get("transportOptions") or [])
                    if o.get("available", True) is not False
                ]
                flight_opt = next((o for o in avail_opts if o.get("mode") == "flight"), None)
                preferred_mode = new_dest.get("preferredTransportMode")
                if is_intl and flight_opt:
                    t.transportMode = "flight"
                elif preferred_mode and any(o.get("mode") == preferred_mode for o in avail_opts):
                    t.transportMode = preferred_mode
                elif avail_opts and not any(o.get("mode") == t.transportMode for o in avail_opts):
                    t.transportMode = avail_opts[0]["mode"]
            if d.stayStyle is None:
                stay_opts = new_dest.get("stayOptions") or []
                preferred_stay = new_dest.get("preferredStayStyle")
                if preferred_stay and any(o.get("style") == preferred_stay for o in stay_opts):
                    t.stayStyle = preferred_stay
                elif stay_opts and not any(o.get("style") == t.stayStyle for o in stay_opts):
                    t.stayStyle = stay_opts[0]["style"]
    if d.month and d.month != t.month:
        t.startDate = None
    for key, value in d.model_dump(exclude_none=True).items():
        if key in Trip.model_fields:
            setattr(t, key, value)
        if key in Preferences.model_fields:
            setattr(pref, key, value)
    dest = (
        dest_override
        if dest_override is not None and dest_override.get("id") == t.destinationId
        else get_destination(t.destinationId)
    )
    if not dest:
        return t, pref
    tr, stay, _ = choices(
        t,
        transport_options=dest.get("transportOptions") or None,
        stay_options=dest.get("stayOptions") or None,
        experiences=dest.get("experiences") or None,
    )
    if dest.get("transportOptions"):
        t.transportMode = tr["mode"]
    if dest.get("stayOptions"):
        t.stayStyle = stay["style"]
    if d.task == "cheaper":
        avail_tr = [
            a for a in dest.get("transportOptions", []) if a.get("available", True) is not False
        ]
        if avail_tr:
            t.transportMode = min(avail_tr, key=lambda a: a["costPerPersonRoundTrip"])["mode"]
        stay_opts = dest.get("stayOptions", [])
        if stay_opts:
            t.stayStyle = min(stay_opts, key=lambda a: a["costPerPersonPerNight"])["style"]
    if d.comfortLevel and not d.stayStyle:
        alt = next(
            (
                x
                for x in dest["stayOptions"]
                if x["style"] == ("guesthouse" if d.comfortLevel == "Comfort" else "hostel")
            ),
            None,
        )
        if alt:
            t.stayStyle = alt["style"]
    eligible = [a for a in dest["experiences"] if a["id"] not in t.dismissedExperienceIds]
    available = {a["id"] for a in eligible}
    selected = t.selectedExperienceIds
    if changing or d.interests:
        recommended = sorted(
            eligible,
            key=lambda a: (
                a["category"] not in pref.interests,
                a["effort"] == "Active" and pref.accessibility != "Standard access",
                a["id"] not in t.savedExperienceIds,
            ),
        )
        if changing:
            limit = min(len(recommended), max(3, min(8, t.days + 2)))
            by_day: dict[int, list[dict]] = {}
            for item in recommended:
                by_day.setdefault(max(1, int(item.get("dayHint") or 1)), []).append(item)
            picked: list[dict] = []
            while len(picked) < limit:
                progressed = False
                for day in range(1, t.days + 1):
                    candidate = next((a for a in by_day.get(day, []) if a not in picked), None)
                    if candidate is not None:
                        picked.append(candidate)
                        progressed = True
                        if len(picked) >= limit:
                            break
                if not progressed:
                    break
            if len(picked) < limit:
                for a in recommended:
                    if a not in picked:
                        picked.append(a)
                        if len(picked) >= limit:
                            break
            selected = [a["id"] for a in picked]
        elif d.interests:
            for interest in d.interests:
                item = next((a for a in recommended if a["category"] == interest), None)
                if item:
                    selected.append(item["id"])
    if d.task == "relax":
        selected = [a["id"] for a in eligible if a["id"] in selected and a["effort"] != "Active"]
        selected.extend(a["id"] for a in eligible if a["category"] == "calm")
    t.selectedExperienceIds = list(
        dict.fromkeys(x for x in selected + d.add if x in available and x not in d.remove)
    )
    return t, pref


def _sort_transport_options(options: list[dict], sort_by: str | None) -> list[dict]:
    if not sort_by or not options:
        return options
    if sort_by == "cheapest":
        return sorted(
            options,
            key=lambda o: (
                o.get("available", True) is False,
                o.get("costPerPersonRoundTrip", 10**9),
            ),
        )
    if sort_by == "fastest":
        return sorted(
            options,
            key=lambda o: (
                o.get("available", True) is False,
                minutes(o.get("duration", "99h")),
            ),
        )
    return options


def _sort_stay_options(options: list[dict], sort_by: str | None) -> list[dict]:
    if sort_by == "cheapest" and options:
        return sorted(options, key=lambda o: o.get("costPerPersonPerNight", 10**9))
    return options


def _provenance_tag(items: list[dict]) -> str:
    if not items:
        return "unavail."
    provs = [item_provenance(it) for it in items]
    if any(p["status"] == "live" and not p.get("isSandbox") for p in provs):
        return "live"
    if any(p.get("isSandbox") for p in provs):
        return "sandbox"
    if any(p["status"] == "open" for p in provs):
        return "open"
    if all(p["status"] == "unavailable" for p in provs):
        return "unavail."
    return "est."


def _tier_from_items(result: dict) -> str:
    items = result.get("options") or result.get("hotels") or []
    provs = [item_provenance(it) for it in items if isinstance(it, dict)]
    if any(p["status"] == "live" and not p.get("isSandbox") for p in provs):
        return "live_priced"
    if any(p.get("isSandbox") for p in provs):
        return "sandbox"
    if any(p["status"] == "open" for p in provs):
        return "live_open"
    if provs and all(p["status"] == "unavailable" for p in provs):
        return "unavailable"
    return "live_priced" if result.get("livePriced") else "catalog"


def _refresh_pricing_meta(
    dest: dict,
    *,
    live_options: list[dict] | None,
    live_hotels: list[dict] | None,
    weather: dict | None,
) -> tuple[dict, dict, str]:
    """Compute fresh pricingSummary, sources, and pricingExpiresAt after an investigate refresh."""
    now_iso = datetime.now(UTC).isoformat()
    prev_summary = dict(dest.get("pricingSummary") or {})
    sources = dict(dest.get("sources") or {})
    order = {"live": 0, "open": 1, "sandbox": 2, "estimate": 3, "unavailable": 4}

    def _cap_entry(items: list[dict], cap_key: str, fallback_provider: str) -> dict:
        prev = prev_summary.get(cap_key) if isinstance(prev_summary.get(cap_key), dict) else {}
        if not items:
            entry = {
                "status": "unavailable",
                "provider": fallback_provider,
                "isSandbox": False,
                "retrievedAt": now_iso,
            }
        else:
            provs = [item_provenance(it) for it in items if isinstance(it, dict)]
            best = min(provs, key=lambda p: order.get(p["status"], 3))
            entry = {
                "status": best["status"],
                "provider": best.get("provider", fallback_provider),
                "isSandbox": bool(best.get("isSandbox", False)),
                "retrievedAt": best.get("retrievedAt", now_iso),
            }
        if "configured" in prev:
            entry["configured"] = prev["configured"]
        return entry

    if live_options is not None:
        by_mode = {
            m: [o for o in live_options if isinstance(o, dict) and o.get("mode") == m]
            for m in ("flight", "train", "bus")
        }
        prev_summary["flights"] = _cap_entry(by_mode["flight"], "flights", "Flights")
        prev_summary["trains"] = _cap_entry(by_mode["train"], "trains", "Rail")
        prev_summary["buses"] = _cap_entry(by_mode["bus"], "buses", "Bus")
        tr_sources = [str(o.get("source")) for o in live_options if o.get("source")]
        if tr_sources:
            sources["transport"] = " · ".join(dict.fromkeys(tr_sources))
    if live_hotels is not None:
        prev_summary["hotels"] = _cap_entry(live_hotels, "hotels", "Hotels")
        st_sources = [str(h.get("source")) for h in live_hotels if h.get("source")]
        if st_sources:
            sources["stays"] = " · ".join(dict.fromkeys(st_sources))
    if isinstance(weather, dict):
        w_prov = item_provenance(weather)
        prev_summary["weather"] = {
            "status": w_prov["status"],
            "provider": w_prov.get("provider", "Weather"),
            "isSandbox": bool(w_prov.get("isSandbox", False)),
            "retrievedAt": w_prov.get("retrievedAt", now_iso),
        }

    has_time_sensitive = any(
        isinstance(prev_summary.get(k), dict) and prev_summary[k].get("status") in ("live", "sandbox")
        for k in ("flights", "hotels", "trains", "buses")
    )
    ttl_delta = timedelta(minutes=30) if has_time_sensitive else timedelta(hours=24)
    expires_at = (datetime.now(UTC) + ttl_delta).isoformat()
    return prev_summary, sources, expires_at


def _meta_patch(
    dest: dict,
    *,
    weather: dict | None = None,
    month: str | None = None,
    planning_notes: list[str] | None = None,
) -> dict:
    patch: dict = {"destinationId": dest["id"]}
    for key in (
        "tagline",
        "heroImage",
        "sources",
        "pricingSummary",
        "pricingExpiresAt",
        "distanceFromOriginKm",
        "countryCode",
        "photoAttribution",
        "bestMonths",
        "routeGuidance",
        "travelNotes",
        "localFoodNote",
        "dietaryNote",
        "accessibilityNote",
        "preferredTransportMode",
        "preferredStayStyle",
    ):
        if dest.get(key) is not None:
            patch[key] = str(dest[key])[:240] if key == "photoAttribution" else dest[key]
    if planning_notes:
        patch["planningNotes"] = [str(n)[:240] for n in planning_notes[:5]]
    if dest.get("galleryImages"):
        patch["gallery"] = dest["galleryImages"]
    if isinstance(weather, dict):
        if "monthLabel" in weather:
            patch["weather"] = {month or "default": weather}
        else:
            patch["weather"] = weather
    return patch


def _quick_prompts(dest: dict, t: Trip, acts: list[dict]) -> list[str]:
    """Short, useful follow-ups tailored to the current destination and route."""
    route = dest.get("routeGuidance") or {}
    prompts: list[str] = []
    if acts:
        prompts.append("Show day-by-day itinerary")
    modes = [
        o.get("mode")
        for o in (dest.get("transportOptions") or [])
        if o.get("available", True) is not False
    ]
    if route.get("railNote") and "train" in modes:
        prompts.append("Explain the nearest rail option")
    elif "bus" in modes and "cab" in modes:
        prompts.append("Compare bus vs cab")
    elif "flight" in modes:
        prompts.append("Compare flight vs train")
    prompts.append(f"Check {t.month} weather")
    if dest.get("routeGuidance") or dest.get("travelNotes"):
        prompts.append("What should we pack?")
    else:
        prompts.append("Make it cheaper")
    return list(dict.fromkeys(prompts))[:4]


class Agent:
    def __init__(
        self,
        frame: RequestTurn,
        db,
        ai,
        send,
        *,
        owner: str | None = None,
        voice_language: str | None = None,
        is_hinglish: bool | None = None,
        trace_store: TraceStore | None = None,
        current_revision_fn: Callable[[], int] | None = None,
    ):
        self.i = frame.intent
        self.s = frame.snapshot
        self.db = db
        self.ai = ai
        self.send = send
        self.owner = owner or f"session:{self.i.sessionId}"
        self.voice_language = voice_language
        self.is_hinglish = is_hinglish
        self._expected_revision = self.i.stateRevision
        self._current_revision_fn = current_revision_fn or (lambda: self._expected_revision)
        self.events = []
        self.history = None
        self.meta = "Catalog planner"
        self.state_manager = StateManager(db)
        self.memory_manager = MemoryManager(db)
        self.tool_registry = build_default_tool_registry(db=db)
        self.context_builder = ContextBuilder()
        self.trace_store = trace_store or get_default_trace_store()
        self._auth_state = None
        self._progress = None
        self._system_prefix = None
        self._evidence_context = None
        self._tainted = False
        self._loop_detector = LoopDetector(max_total_calls=16)
        self._turn_started = time.perf_counter()
        self._trace = TurnTrace(
            sessionId=self.i.sessionId,
            tripId=self.s.trip.id,
            turnId=self.i.turnId,
            channel="voice" if self.i.type == "user.voice" else "text",
            revision=self.i.stateRevision,
            model="catalog",
        )
        self._last_budget: dict | None = None
        self._last_stops: list[dict] | None = None
        self._last_travellers: int | None = None
        self._last_target_budget: int | None = None
        self._last_has_sandbox: bool = False
        self._last_only_estimates: bool = False
        self._last_reply: str = ""
        self._narrate_state: dict | None = None
        self.last_snapshot: dict | None = None

    async def _call_tool(self, name: str, **kwargs):
        args_hash = canonical_args_hash(kwargs)
        verdict = self._loop_detector.check_before(name, args_hash)
        if verdict.action == "halt":
            self._trace.loopDetections.append(verdict.reason)
            self._trace.add_tool(
                tool_name=name,
                status="loop_blocked",
                hook_blocked=True,
                error=verdict.reason,
            )
            raise ToolExecutionError(verdict.reason)

        ctx = ToolContext(
            owner=self.owner,
            session_id=self.i.sessionId,
            trip_id=self.s.trip.id,
            revision=self.i.stateRevision,
            current_revision_fn=self._current_revision_fn,
            tainted=self._tainted,
            turn_id=self.i.turnId,
        )
        try:
            result, record, replayed = await self.tool_registry.execute(name, kwargs, ctx)
        except ToolAuthorizationError as exc:
            self._loop_detector.record_outcome(name, args_hash, succeeded=False)
            self._trace.add_tool(tool_name=name, status="denied", hook_blocked=True, error=str(exc))
            raise
        except ToolExecutionError as exc:
            self._loop_detector.record_outcome(name, args_hash, succeeded=False)
            self._trace.add_tool(tool_name=name, status="failed", error=str(exc))
            raise

        self._loop_detector.record_outcome(name, args_hash, succeeded=record.status == "succeeded")
        tier = _tier_from_items(result) if record.status == "succeeded" else None
        self._trace.add_tool(
            tool_name=name,
            status=(
                "succeeded"
                if record.status == "succeeded"
                else "skipped"
                if record.status == "skipped"
                else "failed"
            ),
            duration_ms=record.durationMs,
            replayed=replayed,
            tier=tier,
        )
        if record.status == "succeeded":
            spec = self.tool_registry.get(name)
            if spec is not None and spec.kind == "mcp":
                self._tainted = True
            pruned_summary, facts = prune_tool_output(name, result, max_tokens=180)
            ev, stored = await self.state_manager.record_evidence(
                self.owner,
                self.i.sessionId,
                self.s.trip.id,
                tool_name=name,
                source=record.source or name,
                summary=pruned_summary[:500] or str(result.get("source") or name),
                revision=self.i.stateRevision,
                tier=tier or "estimated",
                data=facts,
            )
            if stored and self._progress is not None:
                await self.state_manager.commit_progress(
                    self.owner,
                    self._progress,
                    completed_action=f"tool:{name}",
                    evidence_ref=ev.evidenceId,
                )
        return result

    def _finalize_trace(self, outcome: str) -> None:
        report = PlanVerifier.verify_turn(
            reply=self._last_reply,
            budget=self._last_budget,
            travellers=self._last_travellers,
            target_budget=self._last_target_budget,
            stops=self._last_stops,
            events=self.events,
            has_sandbox=self._last_has_sandbox,
            only_estimates=self._last_only_estimates,
        )
        self._trace.model = self.meta
        self._trace.fallbackUsed = "unavailable" in self.meta.lower()
        self._trace.tainted = self._tainted
        self._trace.set_verification(report.checks, report.remediations)
        self._trace.outcome = outcome  # type: ignore[assignment]
        self._trace.durationMs = round((time.perf_counter() - self._turn_started) * 1000)
        self.trace_store.record(self.owner, self.i.sessionId, self._trace)

    async def mark_interrupted(self, reason: str = "Stopped this turn."):
        self._expected_revision += 1
        self._finalize_trace("interrupted")
        await self.state_manager.mark_interrupted(self.owner, self.i.sessionId, self.s.trip, reason)

    def dialogue(self):
        if self.i.unfinished:
            return [*self.history, {"role": "user", "text": self.i.unfinished}]
        return self.history

    async def emit(self, kind, **data):
        e = event(
            self.i.sessionId,
            self.i.turnId,
            kind,
            stateRevision=self.i.stateRevision,
            enforceRevision=True,
            originIntent=self.i.type,
            **data,
        )
        self.events.append(e)
        await self.send(e)

    async def action(self, name, **payload):
        await self.emit(
            "action",
            action=name,
            payload=payload,
            partial=payload.get("status") == "partial",
        )

    async def status(self, status, message=""):
        await self.emit(
            "status",
            status=status,
            message=message,
            isResearching=status == "researching",
        )

    async def error(self, code, message):
        await self.emit("error", code=code, message=message, retryable=True)

    async def reply(self, text, prompts=None, request=None):
        mid = uid()
        if request and self.meta == deep_llm_model():
            full = ""
            redactor = StreamingSecretRedactor()
            try:
                async for chunk in narrate(
                    self.ai,
                    request,
                    self.s,
                    text,
                    self.dialogue(),
                    voice=self.i.type == "user.voice",
                    system_prefix=self._system_prefix,
                    evidence_context=self._evidence_context,
                    language_override=self.voice_language,
                    hinglish_override=self.is_hinglish,
                    narrate_state=self._narrate_state,
                ):
                    if len(full) + len(chunk) > 1500:
                        break
                    full += chunk
                    safe_delta = redactor.feed(chunk)
                    if safe_delta:
                        await self.emit("message.delta", messageId=mid, delta=safe_delta, partial=True)
                tail_delta = redactor.flush()
                if tail_delta:
                    await self.emit("message.delta", messageId=mid, delta=tail_delta, partial=True)
                # An interrupted or token-limited final sentence must not reach TTS.
                complete = re.match(r"(?s)^(.+[.!?।])(?:\s+[^.!?।]*)?$", full.strip())
                if complete:
                    text = complete[1]
                elif full.strip() and len(full) < 500:
                    text = full.strip()
            except Exception:
                self.meta = "Catalog planner · narration unavailable"
        _checks, verified_text, remediations = PlanVerifier.verify_reply_safety_and_provenance(
            text,
            has_sandbox=self._last_has_sandbox,
            only_estimates=self._last_only_estimates,
        )
        if remediations:
            self._trace.remediations.extend(remediations)
        text = verified_text[:4000]
        self._last_reply = text
        await self.emit(
            "message.complete",
            messageId=mid,
            text=text,
            meta=self.meta,
            quickPrompts=prompts or [],
        )

    async def investigate(self, t, pref, today, *, reuse_resolved=False, dest_override=None):
        dest = dest_override if dest_override is not None else get_destination(t.destinationId)
        await self.status("researching", f"Checking {dest['name']} for {t.month}")
        jobs = {
            "activities": (
                "Activities",
                "search_activities",
                dict(interests=pref.interests),
            ),
            "weather": (
                "Weather",
                "get_weather",
                dict(month=t.month, today=today, start_date=t.startDate, days=t.days),
            ),
            "route": (
                "Route",
                "calculate_route",
                dict(mode=t.transportMode, origin=t.origin),
            ),
        }
        resolved_date = research.resolve_month_date(t.month, t.startDate)
        if not reuse_resolved:
            jobs["transit"] = (
                "Transport options",
                "search_transport",
                dict(
                    origin=t.origin,
                    start_date=resolved_date,
                    days=t.days,
                    travellers=t.travellers,
                ),
            )
            jobs["stay"] = (
                "Stays",
                "search_hotels",
                dict(start_date=resolved_date, days=t.days, travellers=t.travellers),
            )
        steps = {
            k: dict(id=k, label=v[0], status="active", detail="Checking…") for k, v in jobs.items()
        }
        live_options = dest["transportOptions"] if reuse_resolved else None
        live_hotels = dest["stayOptions"] if reuse_resolved else None
        if reuse_resolved:
            tr_src = (dest.get("sources") or {}).get("transport") or "Safar services pool"
            st_src = (dest.get("sources") or {}).get("stays") or "Safar services pool"
            tr_tag = _provenance_tag(live_options)
            st_tag = _provenance_tag(live_hotels)
            await self.action("showTransportOptions", options=live_options, status="success")
            await self.action("showHotels", hotels=live_hotels, status="success")
            steps["transit"] = dict(
                id="transit",
                label="Transport options",
                status="done",
                detail=f"{len(live_options)} {tr_tag} options",
                source=tr_src,
            )
            steps["stay"] = dict(
                id="stay",
                label="Stays",
                status="done",
                detail=f"{len(live_hotels)} {st_tag} stays",
                source=st_src,
            )
        await self.action(
            "setResearchProgress",
            steps=list(steps.values()),
            status="partial",
            isResearching=True,
        )

        async def lookup(k, name, args):
            try:
                return k, await self._call_tool(name, destination=t.destinationId, **args), None
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                return k, None, exc

        # Isolated partial-failure execution: one failing provider never aborts the other lookups.
        weather = None
        tasks = [asyncio.create_task(lookup(k, name, args)) for k, (_, name, args) in jobs.items()]
        try:
            for completed in asyncio.as_completed(tasks):
                key, data, err = await completed
                if err is not None or not isinstance(data, dict):
                    err_label = redact_secrets(type(err).__name__ if err else "unavailable")[0]
                    steps[key] = {
                        **steps[key],
                        "status": "interrupted",
                        "detail": f"Unavailable right now ({err_label}); using existing/fallback data.",
                    }
                    self._trace.add_tool(
                        tool_name=jobs[key][1],
                        status="partial_fallback",
                        error=err_label,
                    )
                    await self.action(
                        "setResearchProgress",
                        steps=list(steps.values()),
                        status="partial",
                        isResearching=True,
                        weather=weather,
                    )
                    continue
                detail = ""
                if key == "transit":
                    live_options = data["options"]
                    await self.action(
                        "showTransportOptions",
                        options=data["options"],
                        status="success",
                    )
                    tag = _provenance_tag(data["options"])
                    detail = f"{len(data['options'])} {tag} options"
                elif key == "stay":
                    live_hotels = data["hotels"]
                    await self.action("showHotels", hotels=data["hotels"], status="success")
                    tag = _provenance_tag(data["hotels"])
                    detail = f"{len(data['hotels'])} {tag} stays"
                elif key == "activities":
                    await self.action(
                        "setExperienceResults",
                        experiences=data["activities"],
                        status="success",
                    )
                    detail = f"{len(data['activities'])} ideas"
                elif key == "weather":
                    weather = data["weather"]
                    detail = (
                        f"{weather['monthLabel']}, {weather['tempLow']}–{weather['tempHigh']}°C"
                        if weather
                        else "Unavailable"
                    )
                elif key == "route":
                    await self.action(
                        "displayRoute",
                        destinationId=t.destinationId,
                        routePoints=data["points"],
                        visible=bool(data["points"]),
                    )
                    detail = (
                        f"~{data['km']} km, {data['minutes']} min driving"
                        if "km" in data
                        else ("Indicative corridor" if data["points"] else "No route corridor")
                    )
                steps[key] = {
                    **steps[key],
                    "status": "done",
                    "detail": detail,
                    "source": data["source"],
                    "retrievedAt": data["retrievedAt"],
                }
                await self.action(
                    "setResearchProgress",
                    steps=list(steps.values()),
                    status="partial",
                    isResearching=True,
                    weather=weather,
                )
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
        cost = estimate_budget_with_live(
            t, transport_options=live_options, stay_options=live_hotels
        )
        steps["budget"] = dict(
            id="budget",
            label="Estimated budget",
            status="done",
            detail=f"{money(cost['totalPerPerson'])} each · {money(cost['groupTotal'])} group",
        )
        await self.action(
            "setResearchProgress",
            steps=list(steps.values()),
            status="success",
            isResearching=False,
            weather=weather,
        )
        return weather, live_options, live_hotels

    async def booking(self, t, *, transport_options=None, stay_options=None):
        is_dynamic = t.destinationId not in PLACES
        resolved_date = research.resolve_month_date(t.month, t.startDate)
        if transport_options is None or stay_options is None:
            tr_res, st_res = await asyncio.gather(
                self._call_tool(
                    "search_transport",
                    destination=t.destinationId,
                    origin=t.origin,
                    start_date=resolved_date,
                    days=t.days,
                    travellers=t.travellers,
                ),
                self._call_tool(
                    "search_hotels",
                    destination=t.destinationId,
                    start_date=resolved_date,
                    days=t.days,
                    travellers=t.travellers,
                ),
                return_exceptions=True,
            )
            if isinstance(tr_res, asyncio.CancelledError):
                raise tr_res
            if isinstance(st_res, asyncio.CancelledError):
                raise st_res
            if isinstance(tr_res, Exception):
                logger.warning("booking() transport lookup failed (%s)", type(tr_res).__name__)
            elif isinstance(tr_res, dict):
                transport_options = transport_options or tr_res.get("options") or None
            if isinstance(st_res, Exception):
                logger.warning("booking() stay lookup failed (%s)", type(st_res).__name__)
            elif isinstance(st_res, dict):
                stay_options = stay_options or st_res.get("hotels") or None
        transit_pick, _, _ = choices(
            t, transport_options=transport_options, stay_options=stay_options
        )
        has_live_origin = is_truly_live(transit_pick)
        draft = preview(t, transport_options=transport_options, stay_options=stay_options)
        if (
            not is_dynamic
            and not has_live_origin
            and t.origin.lower() not in ("delhi", "new delhi")
        ):
            draft["disclaimer"] = (
                f"Indicative estimate from {t.origin}. Verify current fares with operators before booking. "
                "Approval saves a sample reference only."
            )
        draft = _sanitize_booking_preview(draft)
        token = await self.db.issue(self.i.sessionId, t, draft)
        if self._progress is not None:
            await self.state_manager.commit_progress(
                self.owner,
                self._progress,
                stage="awaiting_confirmation",
                booking_status="awaiting_confirmation",
                approval=ApprovalRecord(
                    approvalId=token,
                    kind="booking",
                    title="Approve sample estimate",
                    status="pending",
                    revision=self.i.stateRevision,
                ),
                next_action="Await explicit manual confirmation",
            )
        if self.s.view in ("stays", "map"):
            await self.action("generateItineraryView", view="tickets")
        await self.action("showBookingPreview", preview=draft, status="awaiting_confirmation")
        await self.emit(
            "confirmation.requested",
            confirmation=dict(
                id=token,
                kind="booking",
                title="Approve this sample estimate?",
                description=f"{money(draft['groupTotal'])} for the group. Expires in 10 minutes.",
                confirmLabel="Approve sample",
                rejectLabel="Keep editing",
                irreversible=False,
            ),
        )
        await self.reply(
            "Review the itemized estimate. Only the approval button saves a sample reference. No tickets will be booked."
        )
        self._finalize_trace("awaiting_confirmation")
        await self.status("awaiting_confirmation", "Review your estimate")

    async def confirm(self):
        p = self.i.payload
        token = p["confirmationId"]
        ref = None
        if token == self.s.pendingConfirmationId:
            ref = await self.db.respond(self.i.sessionId, token, self.s.trip, p["approved"])
        if not ref:
            return await self.error(
                "preview_expired",
                "This estimate has changed, expired or already been used. Request a new preview.",
            )
        if self._progress is not None:
            await self.state_manager.commit_progress(
                self.owner,
                self._progress,
                stage="completed",
                booking_status="confirmed" if p["approved"] else "rejected",
                approval=ApprovalRecord(
                    approvalId=token,
                    kind="booking",
                    title="Approve sample estimate",
                    status="approved" if p["approved"] else "rejected",
                    revision=self.i.stateRevision,
                    reference=ref if p["approved"] else None,
                ),
                next_action="Await user input",
            )
        await self.emit(
            "preview.resolved",
            confirmationId=token,
            approved=p["approved"],
            reference=ref if p["approved"] else None,
        )
        await self.reply(
            f"Saved {ref}. No reservation or payment was made."
            if p["approved"]
            else "Preview closed. You can keep editing."
        )
        self._finalize_trace("completed")
        await self.status("idle")

    async def run(self):
        i, s = self.i, self.s
        p = i.payload
        self._auth_state = await self.state_manager.load_authoritative_state(self.owner, s)
        self._trace.resumedFromInterrupted = bool(self._auth_state.progress.interrupted)
        self._progress = await self.state_manager.commit_progress(
            self.owner,
            self._auth_state.progress,
            stage="understanding",
            interrupted=False,
            min_revision=i.stateRevision,
        )
        self._auth_state.progress = self._progress
        if s.trip.destinationId and not get_destination(s.trip.destinationId):
            cached = await self.db.load_destination(s.trip.destinationId)
            if cached:
                try:
                    cached = DynamicDestinationProfile.model_validate(cached).model_dump()
                    register_destination(cached)
                except Exception as exc:
                    logger.debug(
                        "Ignoring invalid cached destination %s (%s)",
                        s.trip.destinationId,
                        type(exc).__name__,
                    )
        if kind := i.type.removeprefix("user."):
            pass
        if kind == "confirmation.respond":
            return await self.confirm()
        if kind == "booking.request":
            if not s.trip.destinationId or not get_destination(s.trip.destinationId):
                return await self.error("destination", "Choose a destination first.")
            return await self.booking(s.trip)
        chat = kind in ("voice", "message")
        text = p.get("text", "") if chat else ""
        if kind == "voice":
            await self.emit("transcript", text=text, isFinal=True)
        if chat:
            await self.status("understanding", "Reading your trip details")
            self.history = await self.db.history(s)
            memories = await self.memory_manager.list_memories(self.owner, s.trip.id, limit=4)
            mem_notes, mem_conflicts = self.memory_manager.reconcile_with_authoritative(
                memories, self._auth_state
            )
            built = self.context_builder.build(
                user_message=text,
                state=self._auth_state,
                conversation=self.dialogue(),
                tool_schemas=self.tool_registry.select_schemas({"plan", "research"}),
                supplementary_memories=mem_notes,
                memory_conflicts=mem_conflicts,
                voice=self.i.type == "user.voice",
            )
            self._system_prefix = built.messages[0]["content"]
            self._evidence_context = built.untrusted_context or None
            if built.untrusted_context:
                self._tainted = True
            self._trace.promptTokensEst = built.token_estimate
            self._trace.inputBudgetTokens = built.input_budget
            self._trace.includedSections = list(built.included_sections)
            self._trace.skippedSections = list(built.skipped_sections)
            self._trace.injectionFlags = list(built.injection_flags)
            self._trace.steps = 1
            d, self.meta = await decide(
                self.ai,
                text,
                s,
                self.dialogue(),
                system_prefix=self._system_prefix,
                evidence_context=self._evidence_context,
                voice_language=self.voice_language,
            )
            if d.task == "conversation":
                # Greetings and recall questions must not trigger research or change the trip.
                await self.reply("What would you like to explore about your trip?", request=text)
                await self.state_manager.commit_progress(
                    self.owner, self._progress, stage="completed", next_action="Await user input"
                )
                self._finalize_trace("completed")
                return await self.status("idle")
        else:
            # Manual intents include the post-edit snapshot. Do not apply toggles twice.
            d = Decision()
            if kind in ("destination.select", "inspiration.submit"):
                key = p.get("destinationId") or p.get("matchedDestinationId")
                if isinstance(key, str) and get_destination(key):
                    d.destinationId = key
                elif isinstance(key, str) and key.strip():
                    d.destinationQuery = key.replace("-", " ").strip()
                else:
                    d.task = "compare"
            elif kind == "map.select":
                d.focus = p.get("experienceId")
            elif kind in ("cover.select", "experience.save", "itinerary.edit", "undo"):
                return await self.status("idle")
            elif kind == "trip.update":
                if p.get("view") in ("journal", "itinerary"):
                    d.view = p["view"]
                if "interests" in p:
                    d.interests = s.preferences.interests
        if d.task == "undo":
            await self.action("undoTrip")
            if chat:
                await self.reply("I’ve requested an undo of the last trip change.")
            await self.state_manager.commit_progress(
                self.owner,
                self._progress,
                stage="completed",
                active_tools=[],
                interrupted=False,
                next_action="Await user input",
            )
            self._finalize_trace("completed")
            return await self.status("idle")
        # Dynamically resolve any destination outside the 7 curated catalog places.
        just_resolved = False
        resolved_profile: dict | None = None
        query_name = d.destinationQuery or (
            d.destinationId.replace("-", " ")
            if d.destinationId and not get_destination(d.destinationId)
            else None
        )
        resolved_month_for_query = None
        if query_name:
            await self.status("researching", f"Researching {query_name} across services")
            changing_query = not s.trip.destinationId or slugify(query_name) != s.trip.destinationId
            guide = get_guide(slugify(query_name), query_name)
            if d.month is not None:
                resolved_month_for_query = d.month
            elif changing_query and d.startDate is None:
                guide_months = (guide or {}).get("bestMonths") or []
                resolved_month_for_query = guide_months[0] if guide_months else None
            else:
                resolved_month_for_query = s.trip.month
            raw_start = d.startDate if changing_query else (d.startDate or s.trip.startDate)
            resolved_start = research.resolve_month_date(resolved_month_for_query, raw_start)
            resolved_days = d.days or (
                int(guide["defaultDays"])
                if changing_query and guide and guide.get("defaultDays")
                else s.trip.days
            )
            resolved = await self._call_tool(
                "resolve_destination",
                query=query_name,
                origin=d.origin or s.trip.origin,
                start_date=resolved_start,
                days=resolved_days,
                travellers=d.travellers or s.trip.travellers,
                month=resolved_month_for_query or s.trip.month,
            )
            profile = resolved.get("destination")
            if profile:
                resolved_profile = profile
                if resolved.get("isDynamic"):
                    cache_destination_fares(
                        profile["id"],
                        origin=d.origin or s.trip.origin,
                        start_date=resolved_start,
                        days=resolved_days,
                        travellers=d.travellers or s.trip.travellers,
                        transport_options=profile.get("transportOptions"),
                        stay_options=profile.get("stayOptions"),
                        weather=profile.get("weather"),
                        month=resolved_month_for_query or s.trip.month,
                        pricing_summary=profile.get("pricingSummary"),
                        pricing_expires_at=profile.get("pricingExpiresAt"),
                        sources=profile.get("sources"),
                    )
                    static_shell = _static_destination_shell(profile)
                    register_destination(static_shell)
                    await self.db.save_destination(static_shell)
                    just_resolved = True
                else:
                    register_destination(profile)
                d.destinationId = profile["id"]
                d.destinationQuery = None
            else:
                await self.reply(
                    f"I couldn’t locate {query_name} right now. Try another city name or compare catalog trips.",
                    request=text,
                )
                await self.state_manager.commit_progress(
                    self.owner,
                    self._progress,
                    stage="completed",
                    active_tools=[],
                    interrupted=False,
                    next_action="Await user input",
                )
                self._finalize_trace("completed")
                return await self.status("idle")
        t, pref = revise(s, d, dest_override=resolved_profile)
        if just_resolved and resolved_profile is not None:
            resolved_trip_seed_date = research.resolve_month_date(t.month, t.startDate)
            cache_destination_fares(
                resolved_profile["id"],
                origin=t.origin,
                start_date=resolved_trip_seed_date,
                days=t.days,
                travellers=t.travellers,
                transport_options=resolved_profile.get("transportOptions"),
                stay_options=resolved_profile.get("stayOptions"),
                weather=resolved_profile.get("weather"),
                month=t.month,
                pricing_summary=resolved_profile.get("pricingSummary"),
                pricing_expires_at=resolved_profile.get("pricingExpiresAt"),
                sources=resolved_profile.get("sources"),
            )
        changes = {
            k: v
            for k, v in {**t.model_dump(), **pref.model_dump()}.items()
            if k
            in (
                "origin",
                "travellers",
                "month",
                "startDate",
                "days",
                "budgetPerPerson",
                "transportMode",
                "stayStyle",
                "dateFlexibility",
                "dietary",
                "accessibility",
                "comfortLevel",
                "interests",
            )
            and v != getattr(s.trip, k, getattr(s.preferences, k, None))
        }
        if d.task == "compare" or (not t.destinationId and not d.compareQueries):
            if changes:
                await self.action("updateTripDetails", **changes)
            if d.compareQueries:
                await self.status(
                    "researching",
                    f"Comparing {', '.join(d.compareQueries[:4])} from {t.origin}",
                )
                resolved_profiles = []
                for q in d.compareQueries[:4]:
                    res = await self._call_tool(
                        "resolve_destination",
                        query=q,
                        origin=t.origin,
                        start_date=research.resolve_month_date(t.month, t.startDate),
                        days=t.days,
                        travellers=t.travellers,
                        month=t.month,
                    )
                    prof = res.get("destination")
                    if prof:
                        if res.get("isDynamic"):
                            cache_destination_fares(
                                prof["id"],
                                origin=t.origin,
                                start_date=research.resolve_month_date(t.month, t.startDate),
                                days=t.days,
                                travellers=t.travellers,
                                transport_options=prof.get("transportOptions"),
                                stay_options=prof.get("stayOptions"),
                                weather=prof.get("weather"),
                                month=t.month,
                                pricing_summary=prof.get("pricingSummary"),
                                pricing_expires_at=prof.get("pricingExpiresAt"),
                                sources=prof.get("sources"),
                            )
                            static_prof = _static_destination_shell(prof)
                            register_destination(static_prof)
                            await self.db.save_destination(static_prof)
                        else:
                            register_destination(prof)
                        resolved_profiles.append(prof)
                if resolved_profiles:
                    await self.action(
                        "setCandidateDestinations",
                        destinationIds=[a["id"] for a in resolved_profiles],
                        destinations=resolved_profiles,
                        budgetPerPerson=t.budgetPerPerson,
                    )
                    await self.reply(
                        f"Comparing {', '.join(a['name'] for a in resolved_profiles)} from {t.origin}: "
                        + ", ".join(
                            f"{a['name']} (~{money(a['typicalWeekendBudget'])})"
                            for a in resolved_profiles[:4]
                        )
                        + ". Which one should we plan?",
                        ["Plan a trip to " + a["name"] for a in resolved_profiles[:3]],
                        text,
                    )
                    await self.state_manager.commit_progress(
                        self.owner,
                        self._progress,
                        stage="completed",
                        active_tools=[],
                        interrupted=False,
                        next_action="Await user input",
                    )
                    self._finalize_trace("completed")
                    return await self.status("idle")
            matches = (
                await self._call_tool(
                    "search_places",
                    budget=t.budgetPerPerson,
                    month=t.month,
                    interests=pref.interests,
                )
            )["places"]
            await self.action(
                "setCandidateDestinations",
                destinationIds=[a["id"] for a in matches],
                budgetPerPerson=t.budgetPerPerson,
            )
            intro = (
                "I couldn’t identify a destination from the filename or link. "
                if kind == "inspiration.submit"
                else ""
            )
            await self.reply(
                intro
                + f"Here are curated starters to compare (or name any city worldwide from {t.origin}): "
                + ", ".join(
                    f"{a['name']} (~{money(a['typicalWeekendBudget'])})" for a in matches[:3]
                )
                + ". Which one sounds good?",
                ["Plan a trip to " + a["name"] for a in matches[:3]],
                text,
            )
            await self.state_manager.commit_progress(
                self.owner,
                self._progress,
                stage="completed",
                active_tools=[],
                interrupted=False,
                next_action="Await user input",
            )
            self._finalize_trace("completed")
            return await self.status("idle")
        dest = resolved_profile if resolved_profile is not None else get_destination(t.destinationId)
        is_dynamic = t.destinationId not in PLACES
        changing = t.destinationId != s.trip.destinationId
        view = d.view or ("explore" if changing else s.view)
        if d.task == "relax":
            view = "itinerary"
        elif d.sortBy == "cheapest" and not d.view and not changing:
            view = "tickets"
        elif d.refreshLivePrices and not d.view and s.view == "explore":
            view = "tickets"
        if changing:
            extra = {"destination": dest} if is_dynamic else {}
            await self.action(
                "setDestination",
                destinationId=t.destinationId,
                phase="conversation",
                view=view,
                **extra,
            )
            changes["days"] = t.days
        if chat and d.task == "plan" and not d.view and (changing or s.view == "explore"):
            if d.interests or d.add or d.remove or d.transportMode or d.stayStyle:
                changes["phase"] = "discovery"
            elif d.travellers or d.month or d.budgetPerPerson:
                changes["phase"] = "details"
        if changes:
            await self.action("updateTripDetails", **changes)
        selected = changing or t.selectedExperienceIds != s.trip.selectedExperienceIds
        if selected:
            await self.action(
                "setExperienceResults",
                experiences=dest["experiences"],
                selectedIds=t.selectedExperienceIds,
                status="success",
            )
        weather = dest["weather"].get(t.month, dest["weather"]["default"])
        live_options = None
        live_hotels = None
        resolved_trip_date = research.resolve_month_date(t.month, t.startDate)
        scoped_fares = (
            get_cached_destination_fares(
                t.destinationId,
                origin=t.origin,
                start_date=resolved_trip_date,
                days=t.days,
                travellers=t.travellers,
            )
            if is_dynamic
            else None
        )
        if is_dynamic and scoped_fares:
            dest = {
                **dest,
                **{
                    k: v
                    for k, v in scoped_fares.items()
                    if k
                    in (
                        "transportOptions",
                        "stayOptions",
                        "pricingSummary",
                        "pricingExpiresAt",
                        "sources",
                    )
                },
            }
        pricing_stale = is_dynamic and (scoped_fares is None or not is_pricing_fresh(dest))
        should_investigate = (
            changing
            or pricing_stale
            or d.refreshLivePrices
            or d.task in ("weather", "refresh")
            or kind in ("destination.select", "inspiration.submit", "retry", "transport.select")
            or (bool(t.startDate) and ("days" in changes or "days" in p))
            or "startDate" in changes
            or "month" in changes
            or "transportMode" in changes
            or "origin" in changes
            or (
                bool(p.keys() & {"month", "origin", "alternativeId", "transportMode"})
                and kind == "trip.update"
            )
            or d.interests
        )
        # Fetch live/open/estimated options BEFORE finalizing itinerary & budget so UI stays fresh.
        if should_investigate:
            month_matches_resolved = (
                resolved_month_for_query is None or t.month == resolved_month_for_query
            )
            reuse_ok = (
                just_resolved
                and not d.refreshLivePrices
                and not pricing_stale
                and (month_matches_resolved or not research.live())
            )
            weather, live_options, live_hotels = await self.investigate(
                t,
                pref,
                bool(re.search("today|now|currently|आज", text, re.IGNORECASE)),
                reuse_resolved=reuse_ok,
                dest_override=dest,
            )
            if live_options:
                live_options = _sort_transport_options(live_options, d.sortBy)
                if d.sortBy:
                    await self.action(
                        "showTransportOptions", options=live_options, status="success"
                    )
            if live_hotels:
                live_hotels = _sort_stay_options(live_hotels, d.sortBy)
                if d.sortBy:
                    await self.action("showHotels", hotels=live_hotels, status="success")
            if live_options or live_hotels or weather:
                if is_dynamic and not just_resolved:
                    refreshed_summary, refreshed_sources, refreshed_expires = _refresh_pricing_meta(
                        dest,
                        live_options=live_options,
                        live_hotels=live_hotels,
                        weather=weather,
                    )
                    updated = {
                        **dest,
                        **({"transportOptions": live_options} if live_options else {}),
                        **({"stayOptions": live_hotels} if live_hotels else {}),
                        "pricingSummary": refreshed_summary,
                        "sources": refreshed_sources,
                        "pricingExpiresAt": refreshed_expires,
                    }
                    # Keep origin/date/pax-specific fares in the scoped cache instead of mutating
                    # the shared global _DYNAMIC / destinations DB records.
                    cache_destination_fares(
                        t.destinationId,
                        origin=t.origin,
                        start_date=resolved_trip_date,
                        days=t.days,
                        travellers=t.travellers,
                        transport_options=updated.get("transportOptions"),
                        stay_options=updated.get("stayOptions"),
                        weather=weather,
                        month=t.month,
                        pricing_summary=refreshed_summary,
                        pricing_expires_at=refreshed_expires,
                        sources=refreshed_sources,
                    )
                    dest = updated
                notes = []
                if changing and d.month is None and d.startDate is None:
                    notes.append(
                        f"I’ve assumed {t.month} for this plan — tell me if you want another month."
                    )
                has_live_quote = any(
                    is_truly_live(item)
                    for item in (live_options or []) + (live_hotels or [])
                    if isinstance(item, dict)
                )
                if is_dynamic and not has_live_quote:
                    notes.append(
                        "Transport, stay and entry figures are indicative estimates; verify with operators before booking."
                    )
                await self.action(
                    "patchDestinationMeta",
                    **_meta_patch(dest, weather=weather, month=t.month, planning_notes=notes),
                )
        active_tr_opts = (
            live_options
            if live_options is not None
            else (dest.get("transportOptions") if is_dynamic and dest.get("transportOptions") else None)
        )
        active_st_opts = (
            live_hotels
            if live_hotels is not None
            else (dest.get("stayOptions") if is_dynamic and dest.get("stayOptions") else None)
        )
        transit, stay, acts = choices(t, transport_options=active_tr_opts, stay_options=active_st_opts)
        live_patch = {}
        if (
            transit.get("available", True) is not False
            and transit.get("mode")
            and transit["mode"] != t.transportMode
        ):
            t.transportMode = transit["mode"]
            live_patch["transportMode"] = transit["mode"]
        if stay.get("style") and stay["style"] != t.stayStyle:
            t.stayStyle = stay["style"]
            live_patch["stayStyle"] = stay["style"]
        if live_patch:
            await self.action("updateTripDetails", **live_patch)
        cost = estimate_budget_with_live(
            t, transport_options=active_tr_opts, stay_options=active_st_opts
        )
        overall_prov = budget_provenance(
            t, transport_options=active_tr_opts, stay_options=active_st_opts
        )
        self._last_budget = cost
        self._last_travellers = t.travellers
        self._last_target_budget = t.budgetPerPerson
        self._last_has_sandbox = bool(overall_prov.get("isSandbox"))
        self._last_only_estimates = not (is_truly_live(transit) and is_truly_live(stay))
        self._narrate_state = {
            "trip": t.model_dump(exclude={"customItinerary"}),
            "destinationName": dest["name"],
            "destinationChanged": changing,
            "previousDestinationName": s.destinationName,
            "selectedTransport": transit["label"],
            "selectedStay": stay["name"],
            "budget": cost,
        }
        rebuild = (
            selected
            or bool(live_options or live_hotels)
            or bool(changes.keys() & {"origin", "days", "transportMode", "stayStyle"})
            or kind
            in (
                "destination.select",
                "inspiration.submit",
                "transport.select",
                "stay.select",
                "experience.toggle",
                "experience.dismiss",
                "retry",
            )
            or kind == "trip.update"
            and any(
                x in p for x in ("days", "origin", "alternativeId", "transportMode", "stayStyle")
            )
        )
        unscheduled = []
        if t.customItinerary and not rebuild:
            scheduled_ids = {stop.experienceId for stop in t.customItinerary}
            unscheduled = [a["title"] for a in acts if a["id"] not in scheduled_ids]
        if d.view or rebuild or d.task in ("relax", "refresh"):
            args = {"view": view}
            if rebuild or not t.customItinerary:
                args["stops"], unscheduled = itinerary(
                    t, transport_options=active_tr_opts, stay_options=active_st_opts
                )
                self._last_stops = args["stops"]
            await self.action("generateItineraryView", **args)
        if d.view and not rebuild and view != s.view:
            await self.action("navigateView", view=view, reason=f"Requested {view} view")
        if d.task == "preview":
            return await self.booking(t, transport_options=active_tr_opts, stay_options=active_st_opts)
        focus = next((a for a in dest["experiences"] if a["id"] == d.focus), None)
        if focus:
            await self.action("highlightLocation", targetId=focus["id"], durationMs=5000)
            await self.action(
                "focusMap",
                targetId=focus["id"],
                center=focus["coords"],
                zoom=13,
                mode="local",
            )
        if d.highlightOptionId and d.highlightKind:
            await self.action(
                "highlightCard",
                targetId=d.highlightOptionId,
                kind=d.highlightKind,
                view="tickets"
                if d.highlightKind == "transport"
                else "stays"
                if d.highlightKind == "stay"
                else "explore",
                label="Highlighted",
            )
        elif d.sortBy and (live_options or dest.get("transportOptions")):
            top_pool = _sort_transport_options(live_options or dest["transportOptions"], d.sortBy)
            avail_top = next((o for o in top_pool if o.get("available", True) is not False), None)
            if avail_top:
                await self.action(
                    "highlightCard",
                    targetId=avail_top["id"],
                    kind="transport",
                    view=view if view in ("tickets", "stays") else "tickets",
                    label=f"{d.sortBy.title()} option",
                )
        if d.task == "cover" or d.coverIndex is not None:
            gallery = dest.get("galleryImages") or []
            if gallery:
                idx = d.coverIndex % len(gallery) if d.coverIndex is not None else -1
                await self.action("setCoverImage", url=gallery[idx])
        if (chat and (selected or changes or live_options or live_hotels) and not changing) or (
            live_options or live_hotels
        ):
            await self.action(
                "updateBudget",
                highlightChange=dict(
                    summary=f"{transit['label']} · {stay['name']}"[:200],
                    details=[
                        f"{money(cost['totalPerPerson'])} each ({overall_prov['status']}) for {len(acts)} activities, travel, meals and stay"
                    ],
                    affectedIds=(["transport", "stay"] + t.selectedExperienceIds)[:24],
                    timestamp=int(time.time() * 1000),
                ),
            )
        if chat or kind in ("inspiration.submit", "destination.select", "retry"):
            has_live_price = is_truly_live(transit) or is_truly_live(stay)
            has_sandbox = bool(overall_prov.get("isSandbox"))
            label_mix = (
                "live/estimated mix"
                if has_live_price and not has_sandbox
                else "sandbox/estimated mix"
                if has_sandbox
                else "estimate"
            )
            summary = f"{t.origin} to {dest['name']} in {t.startDate or t.month}, {t.days} days for {t.travellers}. {transit['label']} and {stay['name']} bring the {label_mix} to {money(cost['totalPerPerson'])} each ({money(cost['groupTotal'])} total)."
            intro = (
                changing
                and d.task == "plan"
                and not any(
                    [
                        d.month,
                        d.travellers,
                        d.budgetPerPerson,
                        d.days,
                        d.interests,
                        d.view,
                        d.transportMode,
                        d.stayStyle,
                        d.add,
                    ]
                )
            )
            preference_question = ""
            if intro:
                summary = f"{dest['name']} works well in {', '.join(dest['bestMonths'][:3])}. How many people are travelling?"
            elif focus and d.task == "details":
                summary = f"{focus['title']} · {focus['rationale']} Allow {focus['duration']}, around {focus['bestTime']}. {focus['costLabel']}."
            elif d.task == "weather":
                if isinstance(weather, dict):
                    summary = f"{dest['name']} · {weather['monthLabel']}, {weather['tempLow']}–{weather['tempHigh']}°C. {weather['summary']} Suggested months include {', '.join(dest['bestMonths'])}."
                else:
                    summary = f"Weather data for {dest['name']} isn't available right now. Suggested months include {', '.join(dest['bestMonths'])}."
            elif d.task == "playlist":
                music = research.suggest_playlist(t.destinationId, t.transportMode)
                summary = f"For your {music['duration']} ride, try {music['theme']}. Search Spotify for that theme."
            elif view == "journal":
                summary = "Your travel journal includes your route, budget and packing checklist. You can save it or export a copy."
            elif view == "itinerary":
                scheduled = [a["title"] for a in acts if a["title"] not in unscheduled]
                if scheduled:
                    summary += " Scheduled stops include " + ", ".join(scheduled[:4]) + "."
            elif d.interests or d.add:
                summary += " Picks include " + ", ".join(a["title"] for a in acts[:4]) + "."
            elif d.travellers or d.month:
                preference_question = " Which do you prefer, local food, trekking or quieter stops?"
            if kind == "inspiration.submit":
                summary = "This is a possible match based on the filename or link text. " + summary
            if changing and d.month is None and d.startDate is None and not intro:
                summary += f" I’ve assumed {t.month} — tell me if you want another month."
            route_summary = str((dest.get("routeGuidance") or {}).get("summary") or "").strip()
            if route_summary and not intro and (changing or d.transportMode or view == "tickets"):
                summary += " " + route_summary
            if changing and acts and not intro:
                ordered_acts = sorted(
                    acts,
                    key=lambda a: (
                        t.selectedExperienceIds.index(a["id"])
                        if a["id"] in t.selectedExperienceIds
                        else 999
                    ),
                )
                picks = ", ".join(a["title"] for a in ordered_acts[:3])
                summary += f" Highlight picks: {picks}."
            if d.transportMode and d.transportMode != t.transportMode:
                summary += f" I have no {d.transportMode} option for this route."
            if transit.get("available") is False:
                summary += " " + str(
                    transit.get("unavailableReason") or "That transport mode is unavailable here."
                )
            if d.stayStyle and d.stayStyle != t.stayStyle:
                summary += f" No {d.stayStyle} is listed here."
            if has_sandbox:
                summary += " Note: flight quotes shown are from a sandbox test feed, not live bookable fares."
            elif (
                not is_dynamic
                and t.origin.lower() not in ("delhi", "new delhi")
                and not has_live_price
            ):
                summary += " Travel figures are indicative from your origin; verify live fares with operators."
            elif is_dynamic and not has_live_price:
                summary += " Fares shown are indicative estimates because live operator pricing is not enabled for this route."
            if cost["isOverBudget"] and not intro:
                summary += f" The estimate exceeds your target by {money(-cost['deltaFromTarget'])} per person."
            if unscheduled and not intro:
                summary += (
                    " Still budgeted but outside available time: "
                    + ", ".join(unscheduled)
                    + ". Add a day or remove a stop."
                )
            if d.accessibility and d.accessibility != "Standard access":
                summary += " " + dest["accessibilityNote"]
            if d.dietary and d.dietary != "No restriction":
                summary += " " + dest["dietaryNote"]
            if preference_question and not intro:
                summary += preference_question
            await self.reply(summary, prompts=_quick_prompts(dest, t, acts), request=text)
        self.last_snapshot = {
            **s.model_dump(),
            "phase": changes.get("phase", s.phase),
            "view": view,
            "destinationName": dest["name"],
            "isDynamicDestination": is_dynamic,
            "trip": {**t.model_dump(), "destinationName": dest["name"]},
            "preferences": pref.model_dump(),
            "budget": cost,
            "hasConflict": cost["isOverBudget"],
            "loadedPricingSummary": dest.get("pricingSummary"),
        }
        await self.state_manager.commit_goal_from_trip(
            self.owner,
            t,
            pref,
            destination_name=dest["name"],
            revision=i.stateRevision,
        )
        await self.state_manager.commit_progress(
            self.owner,
            self._progress,
            stage="completed",
            active_tools=[],
            interrupted=False,
            next_action="Await user input",
            min_revision=i.stateRevision,
        )
        if self.history and len(self.history) > 6:
            await self.memory_manager.compact_and_store(
                self.owner, t.id, self.history, revision=i.stateRevision
            )
        self._finalize_trace("completed")
        await self.status("idle")
