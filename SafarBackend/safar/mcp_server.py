"""Remote HTTP MCP server (JSON-RPC 2.0) for connecting Safar to Indus Cowork.

Mount ``router`` to expose ``POST /api/mcp`` implementing:
- ``initialize``
- ``notifications/initialized``
- ``ping``
- ``tools/list``
- ``tools/call``

Exposed tools (5):
1. ``list_supported_languages``
2. ``plan_trip_estimate``
3. ``split_group_budget``
4. ``translate_travel_phrase``
5. ``get_trip_summary`` (strictly scoped — private sessions require matching token/cookie)
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import time
from typing import Any

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from . import spend_guard
from .agent import estimate_budget, get_destination, known_destinations
from .auth.router import get_authenticated_user
from .auth.settings import auth_settings
from .config import sarvam_ready
from .languages import SUPPORTED_LANGUAGES, serialize_languages
from .models import Trip
from .sarvam_products import SARVAM_BASE_URL, record_trace, to_od_in, to_or_in

router = APIRouter(tags=["mcp"])

MCP_PROTOCOL_VERSION = "2025-03-26"
SERVER_INFO = {"name": "safar-mcp", "version": "1.0.0"}

_DEMO_TRIP_SUMMARY: dict[str, Any] = {
    "scope": "demo",
    "destination": "Rishikesh",
    "origin": "Delhi",
    "days": 2,
    "travellers": 2,
    "month": "February",
    "highlights": [
        "Day 1: Morning train to Haridwar, riverside check-in, Triveni Ghat Ganga Aarti",
        "Day 2: Shivpuri rafting, cafe walk near Lakshman Jhula, evening return",
    ],
    "note": "Public demo itinerary. Pass session_id + session_token to read your private trip.",
}

_PHRASE_FALLBACKS: dict[tuple[str, str], str] = {
    ("hello", "hi-IN"): "नमस्ते",
    ("thank you", "hi-IN"): "धन्यवाद",
    ("how much is this?", "hi-IN"): "इसकी कीमत कितनी है?",
    ("where is the railway station?", "hi-IN"): "रेलवे स्टेशन कहाँ है?",
    ("hello", "ta-IN"): "வணக்கம்",
    ("thank you", "ta-IN"): "நன்றி",
    ("hello", "bn-IN"): "নমস্কার",
    ("thank you", "bn-IN"): "ধন্যবাদ",
    ("hello", "od-IN"): "ନମସ୍କାର",
    ("thank you", "od-IN"): "ଧନ୍ୟବାଦ",
}

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_supported_languages",
        "description": (
            "List all 11 languages supported by Safar (10 Indian languages + English India) "
            "including endpoint-specific Odia BCP-47 mappings (od-IN vs or-IN)."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "plan_trip_estimate",
        "description": "Compute a deterministic INR trip budget estimate for a known Safar destination.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "destination_id": {"type": "string", "description": "Catalog ID, e.g. rishikesh, jaipur, gokarna, udaipur, kasol, landour."},
                "origin": {"type": "string", "default": "Delhi"},
                "days": {"type": "integer", "minimum": 1, "maximum": 30, "default": 2},
                "travellers": {"type": "integer", "minimum": 1, "maximum": 20, "default": 2},
                "budget_per_person": {"type": "integer", "minimum": 500, "maximum": 500000, "default": 5000},
                "transport_mode": {"type": "string", "enum": ["train", "bus", "flight", "cab"], "default": "train"},
                "stay_style": {"type": "string", "enum": ["guesthouse", "camp", "hostel"], "default": "hostel"},
                "month": {"type": "string", "default": "February"},
            },
            "required": ["destination_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "split_group_budget",
        "description": "Split a total INR trip cost evenly across travellers with exact remainder tracking.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "total_inr": {"type": "integer", "minimum": 0, "maximum": 50000000},
                "travellers": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["total_inr", "travellers"],
            "additionalProperties": False,
        },
    },
    {
        "name": "translate_travel_phrase",
        "description": "Translate a short travel phrase into any of Safar's 11 Indian/English languages using Sarvam Translate.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "phrase": {"type": "string", "minLength": 1, "maxLength": 500},
                "target_language": {"type": "string", "description": "BCP-47 code such as hi-IN, ta-IN, bn-IN, od-IN."},
                "source_language": {"type": "string", "default": "auto"},
            },
            "required": ["phrase", "target_language"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_trip_summary",
        "description": (
            "Return the public demo trip summary, or a private session's trip summary when "
            "both session_id and matching session_token (or workspace cookie) are supplied."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "session_token": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
]


def _rpc_result(req_id: Any, result: Any) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": result})


def _rpc_error(req_id: Any, code: int, message: str, *, status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        },
    )


def _tool_text(payload: dict[str, Any], *, is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
        "structuredContent": payload,
        "isError": is_error,
    }


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def _call_translate_phrase(
    request: Request,
    phrase: str,
    target_language: str,
    source_language: str = "auto",
    *,
    guest_id: str | None = None,
) -> dict[str, Any]:
    clean_phrase = phrase.strip()[:500]
    target_code = to_od_in(target_language)
    src_code = "auto" if source_language in ("", "auto", "unknown") else to_od_in(source_language)
    api_key = os.getenv("SARVAM_API_KEY", "").strip()

    if not (sarvam_ready() and api_key):
        curated = _PHRASE_FALLBACKS.get((clean_phrase.lower(), target_code))
        if curated:
            return {
                "phrase": clean_phrase,
                "translated_text": curated,
                "target_language": target_code,
                "source_language": src_code,
                "model": "offline_phrasebook",
                "live": False,
            }
        return {
            "phrase": clean_phrase,
            "translated_text": None,
            "target_language": target_code,
            "source_language": src_code,
            "model": None,
            "live": False,
            "note": "Sarvam Translate is offline; configure SARVAM_API_KEY and SAFAR_ENABLE_SARVAM=true for live translation.",
        }

    allowed, spend_info = await asyncio.to_thread(
        spend_guard.check_and_record,
        "mayura-translate",
        0.25,
        guest_id=guest_id,
    )
    if not allowed:
        reason = spend_info.get("reason")
        if reason == "guest_daily_limit_exceeded":
            raise RuntimeError(
                f"Daily guest quota reached ({spend_info['guest_daily_limit']} calls/day)."
            )
        raise RuntimeError(
            f"Daily Sarvam demo budget reached (₹{spend_info['daily_budget_inr']:.2f}/day)."
        )

    shared_client = getattr(request.app.state, "http", None)
    headers = {"api-subscription-key": api_key, "Content-Type": "application/json"}
    models = ("mayura:v1", "sarvam-translate:v1")

    async def _do_post(client: httpx.AsyncClient, model: str) -> httpx.Response:
        return await client.post(
            f"{SARVAM_BASE_URL}/translate",
            headers=headers,
            json={
                "input": clean_phrase,
                "source_language_code": src_code,
                "target_language_code": target_code,
                "model": model,
                "mode": "modern-colloquial",
                "numerals_format": "international",
            },
            timeout=15.0,
        )

    started = time.monotonic()
    last_error = "Translation failed."
    saw_timeout = False
    for idx, model in enumerate(models):
        try:
            if shared_client is not None:
                resp = await _do_post(shared_client, model)
            else:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await _do_post(client, model)
        except httpx.TimeoutException:
            saw_timeout = True
            last_error = "Translation service timed out."
            continue
        except httpx.HTTPError:
            last_error = "Translation service unreachable."
            continue
        if resp.status_code < 400:
            data = resp.json() if resp.content else {}
            translated = str(data.get("translated_text") or "").strip()
            if translated:
                record_trace(
                    product="mayura-translate",
                    model=model,
                    endpoint="/translate",
                    latency_ms=(time.monotonic() - started) * 1000.0,
                    status=resp.status_code,
                    fallback=idx > 0,
                )
                return {
                    "phrase": clean_phrase,
                    "translated_text": translated,
                    "target_language": target_code,
                    "source_language": data.get("source_language_code") or src_code,
                    "model": model,
                    "live": True,
                    "fallback": idx > 0,
                }
        else:
            last_error = f"Translation returned HTTP {resp.status_code}."
    if not saw_timeout:
        await asyncio.to_thread(
            spend_guard.refund,
            spend_info["bucket"],
            spend_info["cost_inr"],
            spend_info.get("guest_id"),
            day=spend_info.get("day"),
        )
    raise RuntimeError(last_error)


async def _handle_tool_call(
    request: Request,
    name: str,
    arguments: dict[str, Any],
    *,
    auth_user: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if name == "list_supported_languages":
        langs = serialize_languages()
        for item in langs:
            code = str(item["code"])
            item["codesByEndpoint"] = {
                "tts": to_od_in(code),
                "translate": to_od_in(code),
                "documentAi": to_od_in(code),
                "dictate": to_or_in(code),
                "dubbing": to_or_in(code),
                "realtimeStt": to_or_in(code),
            }
        return _tool_text(
            {
                "indianCount": sum(1 for lang in SUPPORTED_LANGUAGES if lang.is_indian),
                "totalCount": len(SUPPORTED_LANGUAGES),
                "languages": langs,
            }
        )

    if name == "plan_trip_estimate":
        dest_id = str(arguments.get("destination_id") or "").strip().lower()
        if not dest_id or get_destination(dest_id) is None:
            return _tool_text(
                {
                    "error": f"Unknown destination_id '{dest_id}'.",
                    "available_destinations": sorted(known_destinations()),
                },
                is_error=True,
            )
        try:
            trip = Trip(
                id="mcp-estimate",
                origin=str(arguments.get("origin") or "Delhi"),
                destinationId=dest_id,
                days=int(arguments.get("days", 2)),
                travellers=int(arguments.get("travellers", 2)),
                budgetPerPerson=int(arguments.get("budget_per_person", 5000)),
                transportMode=str(arguments.get("transport_mode") or "train"),
                stayStyle=str(arguments.get("stay_style") or "hostel"),
                month=str(arguments.get("month") or "February"),
            )
            estimate = estimate_budget(trip)
        except Exception as exc:
            return _tool_text({"error": f"Invalid trip parameters: {exc}"}, is_error=True)
        return _tool_text(
            {
                "destination_id": dest_id,
                "origin": trip.origin,
                "days": trip.days,
                "travellers": trip.travellers,
                "currency": "INR",
                "estimate": estimate,
                "source": "deterministic_planner",
            }
        )

    if name == "split_group_budget":
        try:
            total_inr = int(arguments["total_inr"])
            travellers = int(arguments["travellers"])
        except (KeyError, TypeError, ValueError):
            return _tool_text({"error": "total_inr and travellers must be integers."}, is_error=True)
        if total_inr < 0 or travellers < 1 or travellers > 100:
            return _tool_text(
                {"error": "total_inr must be >= 0 and travellers between 1 and 100."},
                is_error=True,
            )
        per_person, remainder = divmod(total_inr, travellers)
        return _tool_text(
            {
                "total_inr": total_inr,
                "travellers": travellers,
                "per_person_inr": per_person,
                "remainder_inr": remainder,
                "currency": "INR",
                "check_sum_inr": (per_person * travellers) + remainder,
            }
        )

    if name == "translate_travel_phrase":
        phrase = arguments.get("phrase")
        target = arguments.get("target_language")
        if not isinstance(phrase, str) or not phrase.strip() or not isinstance(target, str):
            return _tool_text(
                {"error": "phrase and target_language are required strings."},
                is_error=True,
            )
        try:
            guest_id = (
                str(auth_user.get("id") or "guest")
                if auth_user and (auth_user.get("role") == "guest" or auth_user.get("isGuest"))
                else None
            )
            result = await _call_translate_phrase(
                request,
                phrase,
                target,
                str(arguments.get("source_language") or "auto"),
                guest_id=guest_id,
            )
            return _tool_text(result)
        except RuntimeError as exc:
            return _tool_text({"error": str(exc)}, is_error=True)

    if name == "get_trip_summary":
        session_id = str(arguments.get("session_id") or "").strip()
        session_token = str(arguments.get("session_token") or "").strip()
        cookie_token = request.cookies.get("safar_workspace", "").strip()

        # Without a requested private session, return the safe public demo summary.
        if not session_id:
            return _tool_text(dict(_DEMO_TRIP_SUMMARY))

        db = getattr(request.app.state, "db", None)
        if db is None:
            return _tool_text({"error": "Session store unavailable."}, is_error=True)
        snap = None
        if session_token:
            snap = await db.session(session_id, _digest(session_token))
        elif auth_settings.required and auth_user and auth_user.get("id"):
            snap = await db.session(session_id, _digest(f"auth:{auth_user['id']}"))
        elif cookie_token:
            snap = await db.session(session_id, _digest(cookie_token))
        else:
            return _tool_text(
                {
                    "error": "Valid session_token or workspace cookie required to access a private trip.",
                    "scope": "denied",
                },
                is_error=True,
            )
        if not snap:
            return _tool_text(
                {"error": "Session not found or token mismatch.", "scope": "denied"},
                is_error=True,
            )
        trip = snap.get("trip") or {}
        stops = trip.get("customItinerary") or []
        return _tool_text(
            {
                "scope": "session",
                "session_id": session_id,
                "destination": snap.get("destinationName") or trip.get("destinationName") or trip.get("destinationId"),
                "origin": trip.get("origin"),
                "days": trip.get("days"),
                "travellers": trip.get("travellers"),
                "month": trip.get("month"),
                "budgetPerPerson": trip.get("budgetPerPerson"),
                "stopsCount": len(stops),
                "highlights": [
                    f"Day {s.get('day', 1)}: {s.get('time', '')} {s.get('title', '')}".strip()
                    for s in stops[:6]
                    if isinstance(s, dict)
                ],
            }
        )

    return _tool_text({"error": f"Unknown tool: {name}"}, is_error=True)


async def _authorize_mcp(request: Request) -> tuple[bool, dict[str, Any] | None]:
    configured_token = os.getenv("SAFAR_MCP_TOKEN", "").strip()
    auth_header = (request.headers.get("authorization") or "").strip()
    bearer_ok = False
    if configured_token and auth_header.lower().startswith("bearer "):
        provided = auth_header[7:].strip()
        bearer_ok = hmac.compare_digest(provided, configured_token)

    req_user = getattr(request.state, "auth_user", None)
    auth_user = req_user if isinstance(req_user, dict) else await get_authenticated_user(request)
    if not auth_settings.required:
        return True, auth_user
    if bearer_ok or auth_user is not None:
        return True, auth_user
    return False, None


@router.post("/api/mcp")
async def mcp_endpoint(request: Request):
    """JSON-RPC 2.0 MCP endpoint compatible with Indus Cowork custom remote connectors."""
    authorized, auth_user = await _authorize_mcp(request)
    if not authorized:
        return JSONResponse(
            status_code=401,
            content={"detail": "Authentication or valid SAFAR_MCP_TOKEN bearer token required."},
        )
    try:
        payload = await request.json()
    except ValueError:
        return _rpc_error(None, -32700, "Parse error", status_code=400)

    if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
        return _rpc_error(None, -32600, "Invalid JSON-RPC 2.0 request", status_code=400)

    method = payload.get("method")
    req_id = payload.get("id")
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}

    if not isinstance(method, str) or not method:
        return _rpc_error(req_id, -32600, "Missing method", status_code=400)

    if method == "notifications/initialized":
        return Response(status_code=204)

    if method == "initialize":
        return _rpc_result(
            req_id,
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        )

    if method == "ping":
        return _rpc_result(req_id, {})

    if method == "tools/list":
        return _rpc_result(req_id, {"tools": MCP_TOOLS})

    if method == "tools/call":
        tool_name = params.get("name")
        if not isinstance(tool_name, str) or not tool_name:
            return _rpc_error(req_id, -32602, "tools/call requires a string 'name' param")
        args = params.get("arguments")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return _rpc_error(req_id, -32602, "tools/call 'arguments' must be an object")
        known_names = {t["name"] for t in MCP_TOOLS}
        if tool_name not in known_names:
            return _rpc_error(req_id, -32602, f"Unknown tool: {tool_name}")
        try:
            result = await _handle_tool_call(request, tool_name, args, auth_user=auth_user)
            return _rpc_result(req_id, result)
        except Exception as exc:
            return _rpc_error(req_id, -32603, f"Tool execution error: {type(exc).__name__}")

    return _rpc_error(req_id, -32601, f"Method not found: {method}")
