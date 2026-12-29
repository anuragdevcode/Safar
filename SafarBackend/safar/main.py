"""Same-origin REST and WebSocket API. One worker owns the live cancellation registry."""

import asyncio
import base64
import hashlib
import json
import logging
import os
import secrets
from collections import defaultdict, deque
from contextlib import asynccontextmanager, suppress
from time import monotonic
from typing import Annotated
from urllib.parse import urlsplit

import httpx
from fastapi import (
    Body,
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from sarvamai import AsyncSarvamAI

from . import mcp_server, sarvam_products, sarvam_products_router, spend_guard
from .agent import (
    Agent,
    StateManager,
    event,
    get_default_trace_store,
    pool,
    register_destination,
)
from .auth import (
    AuthStore,
    auth_settings,
    create_auth_router,
    is_authenticated_ws,
    require_auth_user,
    seed_admin_user,
)
from .config import (
    AGENT_MCP_MODULE,
    AGENT_PACKAGE,
    AUTH_PACKAGE,
    VOICE_HARNESS_PACKAGE,
    demo_guest_enabled,
    llm_model,
    sarvam_models,
    sarvam_ready,
    service_config_status,
    tts_model,
    tts_speaker,
    voice_agents_ready,
)
from .languages import SUPPORTED_LANGUAGES, serialize_languages, speaker_for_language
from .models import ROOT, Profile, RequestTurn, SavedTrip, Snapshot, Speech
from .sarvam_extras import (
    InspirationAnalyzeRequest,
    JournalRecapRequest,
    JournalTranslateRequest,
    analyze_inspiration_image,
    synthesize_recap_audio,
    translate_journal_payload,
)
from .storage import Store
from .voice_harness import VoiceHarnessSession, voice_settings, warm_delegation_ack_cache

logger = logging.getLogger("safar")
origins = [
    item.strip().rstrip("/")
    for item in os.getenv(
        "SAFAR_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000,http://localhost:4173,http://127.0.0.1:4173",
    ).split(",")
    if item.strip()
]
_render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
if _render_url and _render_url not in origins:
    origins.append(_render_url)


def _normalize_origin(raw: str) -> tuple[str, str, int] | None:
    """Parse an origin URL into ``(scheme, host, port)``; reject paths, credentials, or garbage."""
    if not raw:
        return None
    parts = urlsplit(raw.strip().rstrip("/"))
    scheme = parts.scheme.lower()
    if scheme in ("ws", "wss"):
        scheme = "https" if scheme == "wss" else "http"
    if scheme not in ("http", "https") or not parts.hostname:
        return None
    if parts.path or parts.query or parts.fragment or parts.username or parts.password:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    if port is None:
        port = 443 if scheme == "https" else 80
    return (scheme, parts.hostname.lower(), port)


def _allowed_origin_tuples() -> set[tuple[str, str, int]]:
    allowed: set[tuple[str, str, int]] = set()
    for item in origins:
        parsed = _normalize_origin(item)
        if parsed is not None:
            allowed.add(parsed)
    return allowed


def _is_origin_allowed(origin: str | None, conn: Request | WebSocket) -> bool:
    """Allow explicit ``SAFAR_ORIGINS``/``RENDER_EXTERNAL_URL``; never trust spoofed ``Host``/``X-Forwarded-Proto``."""
    if not origin:
        return True
    parsed_origin = _normalize_origin(origin)
    if parsed_origin is None:
        return False
    if origin in origins or parsed_origin in _allowed_origin_tuples():
        return True
    if os.getenv("SAFAR_ORIGINS", "").strip() or os.getenv("RENDER_EXTERNAL_URL", "").strip():
        return False
    # Local/test fallback only: trust ASGI URL (never raw X-Forwarded-Proto/Host) for loopback/testserver.
    if parsed_origin[1] not in ("localhost", "127.0.0.1", "::1", "testserver"):
        return False
    parsed_request = _normalize_origin(f"{conn.url.scheme.lower()}://{conn.url.netloc}")
    return parsed_request is not None and parsed_origin == parsed_request


COOKIE = "safar_workspace"
MAX_FRAME = 128 * 1024


async def clean(db, auth_store):
    while True:
        await asyncio.sleep(3600)
        await asyncio.to_thread(db.cleanup)
        await asyncio.to_thread(auth_store.cleanup)


@asynccontextmanager
async def lifespan(app):
    app.state.db = Store()
    bound_spend_engine = False
    if (
        not os.getenv("SARVAM_SPEND_DB", "").strip()
        and app.state.db.engine.dialect.name == "postgresql"
    ):
        spend_guard.configure_default_engine(app.state.db.engine)
        bound_spend_engine = True
    app.state.auth = AuthStore(app.state.db.engine)
    await asyncio.to_thread(seed_admin_user, app.state.auth)
    for profile in await app.state.db.load_destinations():
        register_destination(profile)
    app.state.active = {}
    app.state.calls = defaultdict(deque)
    app.state.traces = get_default_trace_store()
    key = os.getenv("SARVAM_API_KEY", "").strip()
    async with httpx.AsyncClient(timeout=15) as client:
        app.state.http = client
        app.state.ai = (
            AsyncSarvamAI(api_subscription_key=key, httpx_client=client) if sarvam_ready() else None
        )
        cleaner = asyncio.create_task(clean(app.state.db, app.state.auth))
        warmer = (
            asyncio.create_task(warm_delegation_ack_cache())
            if sarvam_ready() and not voice_settings.mock_mode
            else None
        )
        try:
            yield
        finally:
            if warmer:
                warmer.cancel()
                with suppress(asyncio.CancelledError):
                    await warmer
            cleaner.cancel()
            with suppress(asyncio.CancelledError):
                await cleaner
            if bound_spend_engine:
                spend_guard.reset_default_guard()
            app.state.db.engine.dispose()


app = FastAPI(title="Safar", lifespan=lifespan)
app.include_router(create_auth_router())
app.include_router(sarvam_products_router.router)
app.include_router(mcp_server.router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-Safar-Session", "X-Safar-Call-Token"],
    expose_headers=[
        "X-Safar-Recap-Script",
        "X-Safar-Recap-Source",
        "X-Safar-Recap-Language",
        "X-Safar-Recap-Speaker",
        "X-Safar-Recap-Model",
    ],
)


def limit(key, count):
    calls = app.state.calls
    queue = calls[key]
    now = monotonic()
    while queue and queue[0] < now - 60:
        queue.popleft()
    if len(queue) >= count:
        raise HTTPException(429, "Please slow down and try again.")
    queue.append(now)
    if len(calls) > 4096:
        for k, q in list(calls.items()):
            if not q or q[-1] < now - 60:
                del calls[k]


_UPLOAD_SIZE_CAPS: dict[str, int] = {
    "/api/inspiration/analyze": 6 * 1024 * 1024,
    "/api/dictate": 12 * 1024 * 1024,
    "/api/documents/import": 25 * 1024 * 1024,
    "/api/content-studio/voices": 64 * 1024 * 1024,
    "/api/content-studio/dub": 25 * 1024 * 1024,
}
_AUTH_EXEMPT_API_PATHS = frozenset(
    {
        "/api/languages",
        "/api/health",
        "/api/mcp",
        "/api/voice-agent/trip-tool",
    }
)


def _product_readiness() -> dict[str, dict[str, object]]:
    return sarvam_products.get_product_readiness()


@app.middleware("http")
async def bounds(request, call_next):
    path = request.url.path
    if path.startswith("/api/"):
        if not _is_origin_allowed(request.headers.get("origin"), request):
            return JSONResponse({"detail": "Origin denied"}, 403)
        if request.method in ("POST", "PUT") and not path.endswith(
            ("/cancel", "/logout", "/api/auth/guest")
        ):
            size = request.headers.get("content-length", "")
            cap = _UPLOAD_SIZE_CAPS.get(path, 512 * 1024)
            if not size.isdecimal() or len(size) > 9 or int(size) > cap:
                return JSONResponse({"detail": "Unsupported request size"}, 413)
        try:
            limit(("ip", request.client.host if request.client else "local"), 300)
        except HTTPException:
            return JSONResponse({"detail": "Too many requests"}, 429)
        if (
            auth_settings.required
            and not path.startswith("/api/auth/")
            and path not in _AUTH_EXEMPT_API_PATHS
        ):
            try:
                user = await require_auth_user(request)
                request.state.auth_user = user
                request.state.user = user
                request.state.user_id = user["id"]
                request.state.user_role = user.get("role", "user")
            except HTTPException as exc:
                return JSONResponse({"detail": exc.detail}, exc.status_code)
    result = await call_next(request)
    if path.startswith("/api/"):
        result.headers["Cache-Control"] = "no-store"
    return result


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"detail": "Invalid Safar request"}, 422)


def invalid_number(_value):
    raise ValueError("Invalid number")


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _workspace_owner_for_user(auth_user: dict | None, cookie_token: str | None) -> str | None:
    if auth_settings.required and isinstance(auth_user, dict) and auth_user.get("id"):
        # Bind workspace ownership to the authenticated user so shared-browser cookies never bleed.
        return digest(f"auth:{auth_user['id']}")
    return digest(cookie_token) if cookie_token else None


def _guest_id_from_auth(auth_user: dict | None, owner_digest: str | None) -> str | None:
    if isinstance(auth_user, dict) and (
        auth_user.get("role") == "guest" or auth_user.get("isGuest")
    ):
        return str(auth_user.get("id") or owner_digest or "guest")
    if not auth_user and owner_digest:
        return f"ws:{owner_digest[:16]}"
    return None


async def _charge_sarvam_spend(
    bucket: str,
    cost_inr: float,
    guest_id: str | None,
) -> dict | None:
    if not app.state.ai:
        return None
    allowed, info = await asyncio.to_thread(
        spend_guard.check_and_record, bucket, cost_inr, guest_id=guest_id
    )
    if not allowed:
        if info.get("reason") == "guest_daily_limit_exceeded":
            raise HTTPException(
                429,
                f"Daily guest quota reached ({info['guest_daily_limit']} calls/day). Try again tomorrow or sign in.",
            )
        raise HTTPException(
            429,
            f"Daily Sarvam demo budget reached (₹{info['daily_budget_inr']:.2f}/day). Resets at 00:00 UTC.",
        )
    return info


async def _refund_sarvam_spend(charge: dict | None) -> None:
    if not charge:
        return
    await asyncio.to_thread(
        spend_guard.refund,
        charge["bucket"],
        charge["cost_inr"],
        charge.get("guest_id"),
        day=charge.get("day"),
    )


def owner(request: Request):
    auth_user = getattr(request.state, "auth_user", None)
    token = request.cookies.get(COOKIE)
    resolved = _workspace_owner_for_user(auth_user, token)
    if not resolved:
        raise HTTPException(401, "Create a session first.")
    return resolved


Owner = Annotated[str, Depends(owner)]


async def check(sid, user):
    snap = await app.state.db.session(sid, user)
    if not snap:
        raise HTTPException(404, "Session not found")
    return snap


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "model": llm_model() if app.state.ai else "catalog",
        "sarvam": bool(app.state.ai),
        "sarvamReady": sarvam_ready(),
        "voiceAgentsReady": voice_agents_ready(),
        "demoGuestEnabled": demo_guest_enabled(),
        "models": sarvam_models(),
        "agent": {"package": AGENT_PACKAGE, "mcpModule": AGENT_MCP_MODULE},
        "voiceHarness": {"package": VOICE_HARNESS_PACKAGE, "models": voice_settings.models},
        "auth": {
            "package": AUTH_PACKAGE,
            "required": auth_settings.required,
            "signupEnabled": False,
            "demoGuestEnabled": demo_guest_enabled(),
        },
        "languages": [lang.code for lang in SUPPORTED_LANGUAGES],
    }


@app.get("/api/health")
async def api_health():
    """Public 11-product Sarvam readiness check for UI status & Render health checks."""
    return {
        "status": "ok",
        "demoGuestEnabled": demo_guest_enabled(),
        "sarvamReady": sarvam_ready(),
        "voiceAgentsReady": voice_agents_ready(),
        "products": _product_readiness(),
    }


@app.get("/api/languages")
async def languages():
    """List all 10 Indian languages (+ English) supported across ASR, LLM, and TTS."""
    return {
        "indianCount": sum(1 for lang in SUPPORTED_LANGUAGES if lang.is_indian),
        "totalCount": len(SUPPORTED_LANGUAGES),
        "languages": serialize_languages(),
    }


@app.get("/api/services")
async def services():
    """Inspect active travel service pool providers and capabilities (no secrets exposed)."""
    return {
        "capabilities": pool.summary_by_capability(),
        "providers": pool.status(),
        "config": service_config_status(),
        "sarvamReady": sarvam_ready(),
        "voiceAgentsReady": voice_agents_ready(),
        "demoGuestEnabled": demo_guest_enabled(),
    }


@app.post("/api/sessions")
async def create(
    request: Request,
    response: Response,
    snapshot: Annotated[Snapshot, Body(embed=True)],
):
    token = request.cookies.get(COOKIE) or secrets.token_urlsafe(32)
    auth_user = getattr(request.state, "auth_user", None)
    ws_owner = _workspace_owner_for_user(auth_user, token)
    if not ws_owner:
        raise HTTPException(401, "Create a session first.")
    sid = await app.state.db.create(ws_owner, snapshot)
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    response.set_cookie(
        COOKIE,
        token,
        max_age=60 * 60 * 24 * 90,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https" or forwarded_proto == "https",
    )
    return {"sessionId": sid, "sarvam": bool(app.state.ai)}


@app.get("/api/sessions/{sid}/snapshot")
async def get_snapshot(sid: str, user: Owner):
    return await check(sid, user)


@app.put("/api/sessions/{sid}/snapshot")
async def save_snapshot(sid: str, snapshot: Snapshot, user: Owner):
    await check(sid, user)
    if snapshot.sessionId != sid:
        raise HTTPException(409, "Session mismatch")
    return {"accepted": await app.state.db.sync(snapshot, owner=user)}


@app.get("/api/workspace")
async def workspace(user: Owner):
    docs = await app.state.db.documents(user)
    return {"profile": docs.pop("profile", None), "trips": list(docs.values())}


@app.put("/api/profile")
async def profile(body: Profile, user: Owner):
    await app.state.db.save(user, "profile", body.model_dump())
    return {"saved": True}


@app.put("/api/trips/{key}")
async def save_trip(key: str, body: SavedTrip, user: Owner):
    if key != body.id:
        raise HTTPException(409, "Trip mismatch")
    # Never write client-supplied destinationProfile into the global _DYNAMIC registry or destinations table.
    await app.state.db.save(user, "trip-" + key, body.model_dump())
    return {"saved": True}


@app.delete("/api/trips/{key}")
async def remove_trip(key: str, user: Owner):
    await app.state.db.save(user, "trip-" + key, None)
    return {"deleted": True}


@app.get("/api/sessions/{sid}/agent-state")
async def get_agent_state(sid: str, user: Owner):
    """Return owner-isolated dynamically rendered USER.md, GOAL.md, PROGRESS.md, and redacted traces."""
    raw = await check(sid, user)
    snap = Snapshot.model_validate(raw)
    mgr = StateManager(app.state.db)
    state = await mgr.load_authoritative_state(user, snap)
    traces = getattr(app.state, "traces", get_default_trace_store())
    return {
        "sessionId": sid,
        "tripId": snap.trip.id,
        "revision": state.progress.stateRevision,
        "documents": mgr.render_markdown_bundle(state),
        "toolExecutionCount": len(state.toolExecutions),
        "evidenceCount": len(state.evidence),
        "recentTraces": traces.recent(user, sid, limit=10),
    }


def abort(sid, tid):
    running = app.state.active.get(sid)
    if running and running[0] == tid:
        running[2].cancel()
        return True
    return False


@app.post("/api/sessions/{sid}/turns/{tid}/cancel")
async def cancel(sid: str, tid: str, user: Owner):
    await check(sid, user)
    return {"cancelled": abort(sid, tid)}


async def run(frame, send, owner=None, guest_id=None):
    i = frame.intent
    db = app.state.db
    agent = Agent(frame, db, app.state.ai, send, owner=owner)
    charge = None
    try:
        older = await db.replay(i)
        if older:
            for e in older:
                await send(e)
            return
        if not await db.sync(frame.snapshot, owner=owner):
            return await agent.error("stale", "The trip changed. Please retry.")
        if i.type in ("user.message", "user.voice"):
            try:
                charge = await _charge_sarvam_spend("sarvam-105b", 0.5, guest_id)
            except HTTPException as exc:
                return await agent.error("budget_exceeded", str(exc.detail))
        async with asyncio.timeout(45):
            await agent.run()
        await db.finish(i, agent.events, frame.snapshot.trip.id, agent.history)
    except asyncio.CancelledError:
        with suppress(Exception):
            await agent.mark_interrupted("Stopped this turn.")
        with suppress(RuntimeError, WebSocketDisconnect):
            await agent.emit("cancelled", reason="Stopped this turn.")
    except Exception as exc:
        if not isinstance(exc, TimeoutError):
            await _refund_sarvam_spend(charge)
        if isinstance(exc, WebSocketDisconnect):
            return
        logger.warning("Turn failed (%s)", type(exc).__name__)
        with suppress(RuntimeError, WebSocketDisconnect):
            await agent.error("turn_failed", "I couldn’t complete this change. Retry your request.")


async def start(frame, send, owner=None, guest_id=None):
    i = frame.intent
    running = app.state.active
    sid = i.sessionId
    if i.type == "user.turn.cancel":
        abort(sid, i.payload.get("turnId", i.turnId))
        return
    prior = running.get(sid)
    if prior:
        if prior[1] > i.stateRevision:
            return
        if prior[3] == i.intentId:
            try:
                await asyncio.shield(prior[2])
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
                return
            for e in await app.state.db.replay(i) or []:
                await send(e)
            return
        prior[2].cancel()
        await asyncio.wait({prior[2]}, timeout=1.0)
    task = asyncio.create_task(run(frame, send, owner=owner, guest_id=guest_id))
    running[sid] = (i.turnId, i.stateRevision, task, i.intentId)
    try:
        await task
    except asyncio.CancelledError:
        if asyncio.current_task().cancelling():
            raise
    finally:
        if running.get(sid) and running[sid][2] is task:
            running.pop(sid, None)


@app.post("/api/intents")
async def intents(request: Request, frame: RequestTurn, user: Owner):
    await check(frame.intent.sessionId, user)
    limit(("turn", user), 120)
    guest_id = _guest_id_from_auth(getattr(request.state, "auth_user", None), user)
    events = []

    async def collect(e):
        events.append(e)

    await start(frame, collect, owner=user, guest_id=guest_id)
    return {"events": events}


@app.websocket("/ws/safar")
async def socket(ws: WebSocket, sessionId: str):
    if not _is_origin_allowed(ws.headers.get("origin"), ws):
        return await ws.close(code=1008)
    auth_user = await is_authenticated_ws(ws)
    user = _workspace_owner_for_user(auth_user, ws.cookies.get(COOKIE))
    if auth_user is None or not user:
        return await ws.close(code=1008)
    initial_snapshot = await app.state.db.session(sessionId, user)
    if not initial_snapshot:
        return await ws.close(code=1008)
    guest_id = _guest_id_from_auth(auth_user, user)
    await ws.accept()
    send_lock = asyncio.Lock()

    async def safe_send_json(payload: dict):
        async with send_lock:
            with suppress(RuntimeError, WebSocketDisconnect):
                await ws.send_json(payload)

    tasks = set()
    try:
        while True:
            raw = await ws.receive_text()
            if len(raw) > MAX_FRAME:
                return await ws.close(code=1009)
            try:
                limit(("socket", user), 200)
                data = json.loads(raw, parse_constant=invalid_number)
                if not isinstance(data, dict):
                    raise ValueError()
                if data.get("type") == "client.ping":
                    await safe_send_json(
                        {
                            "type": "server.pong",
                            "ts": data.get("ts") if isinstance(data.get("ts"), int) else 0,
                        }
                    )
                elif (
                    data.get("type") == "client.cancel_turn" and data.get("sessionId") == sessionId
                ):
                    abort(sessionId, data.get("turnId"))
                elif data.get("type") == "client.intent":
                    frame = RequestTurn.model_validate(data)
                    if frame.intent.sessionId != sessionId:
                        raise ValueError()
                    limit(("turn", user), 120)
                    task = asyncio.create_task(
                        start(frame, safe_send_json, owner=user, guest_id=guest_id)
                    )
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
                else:
                    raise ValueError()
            except HTTPException:
                return await ws.close(code=1008)
            except (ValueError, ValidationError, RecursionError):
                await safe_send_json(
                    event(
                        sessionId,
                        "invalid",
                        "error",
                        code="invalid_frame",
                        message="Invalid trip request.",
                        retryable=True,
                    )
                )
    except WebSocketDisconnect:
        pass
    except KeyError:
        await ws.close(code=1003)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


MAX_VOICE_TEXT_CHARS = 2000
VOICE_BIN_RATE_PER_SEC = 60.0
VOICE_BIN_BURST = 90.0


@app.websocket("/ws/voice")
async def voice_socket(ws: WebSocket, sessionId: str):
    """Dual-brain voice harness WebSocket (binary Int16 PCM + JSON control/events)."""
    if not _is_origin_allowed(ws.headers.get("origin"), ws):
        return await ws.close(code=1008)
    auth_user = await is_authenticated_ws(ws)
    user = _workspace_owner_for_user(auth_user, ws.cookies.get(COOKIE))
    if auth_user is None or not user:
        return await ws.close(code=1008)
    initial_snapshot = await app.state.db.session(sessionId, user)
    if not initial_snapshot:
        return await ws.close(code=1008)
    guest_id = _guest_id_from_auth(auth_user, user)
    live_voice = bool(app.state.ai) and not voice_settings.mock_mode
    if live_voice:
        try:
            await _charge_sarvam_spend("voice-session", 0.5, guest_id)
        except HTTPException as exc:
            await ws.accept()
            with suppress(RuntimeError, WebSocketDisconnect):
                await ws.send_json({"type": "error", "message": str(exc.detail), "scope": "budget"})
            return await ws.close(code=1008)
    await ws.accept()

    send_lock = asyncio.Lock()

    async def safe_send_json(payload: dict):
        async with send_lock:
            with suppress(RuntimeError, WebSocketDisconnect):
                await ws.send_json(payload)

    async def safe_send_binary(frame: bytes):
        async with send_lock:
            with suppress(RuntimeError, WebSocketDisconnect):
                await ws.send_bytes(frame)

    harness = VoiceHarnessSession(
        safe_send_json,
        safe_send_binary,
        db=app.state.db,
        ai=app.state.ai,
        session_id=sessionId,
        user=user,
        active_registry=app.state.active,
    )
    await harness.init(
        initial_snapshot=initial_snapshot if isinstance(initial_snapshot, dict) else None
    )

    # Decouple upstream ASR socket sends from the browser receive loop so barge-in,
    # playback acks, and text input are never delayed by ASR backpressure.
    audio_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=64)

    async def _pump_audio() -> None:
        while True:
            chunk = await audio_queue.get()
            with suppress(Exception):
                await harness.handle_binary_audio(chunk)

    audio_task = asyncio.create_task(_pump_audio())
    bin_tokens = VOICE_BIN_BURST
    bin_last = monotonic()
    bin_warned = False
    try:
        while True:
            packet = await ws.receive()
            if packet.get("type") == "websocket.disconnect":
                break
            raw_bytes = packet.get("bytes")
            if raw_bytes is not None:
                if len(raw_bytes) > MAX_FRAME:
                    return await ws.close(code=1009)
                now = monotonic()
                bin_tokens = min(
                    VOICE_BIN_BURST, bin_tokens + (now - bin_last) * VOICE_BIN_RATE_PER_SEC
                )
                bin_last = now
                if bin_tokens < 1.0:
                    if not bin_warned:
                        logger.warning("Dropping excessive voice binary frames for %s", sessionId)
                        bin_warned = True
                    continue
                bin_tokens -= 1.0
                if audio_queue.full():
                    with suppress(asyncio.QueueEmpty):
                        audio_queue.get_nowait()
                audio_queue.put_nowait(raw_bytes)
                continue
            raw_text = packet.get("text")
            if raw_text is None:
                continue
            if len(raw_text) > MAX_FRAME:
                return await ws.close(code=1009)
            try:
                data = json.loads(raw_text, parse_constant=invalid_number)
                if not isinstance(data, dict):
                    raise ValueError()
                if data.get("type") == "playback_progress":
                    limit(("voice_progress", user), 1200)
                else:
                    limit(("socket", user), 240)
                if data.get("type") == "sync_snapshot" and isinstance(data.get("snapshot"), dict):
                    snap = Snapshot.model_validate(data["snapshot"])
                    if snap.sessionId == sessionId:
                        harness.apply_client_snapshot(snap)
                    continue
                if data.get("type") == "text_input":
                    raw_msg = str(data.get("text") or "")
                    if len(raw_msg) > MAX_VOICE_TEXT_CHARS:
                        await safe_send_json(
                            {
                                "type": "error",
                                "message": f"Message must be {MAX_VOICE_TEXT_CHARS} characters or fewer.",
                                "scope": "input",
                            }
                        )
                        continue
                    limit(("turn", user), 120)
                    if live_voice and raw_msg.strip():
                        try:
                            await _charge_sarvam_spend("voice-turn", 0.5, guest_id)
                        except HTTPException as exc:
                            await safe_send_json(
                                {"type": "error", "message": str(exc.detail), "scope": "budget"}
                            )
                            continue
                await harness.handle_client_message(data)
            except HTTPException:
                return await ws.close(code=1008)
            except (ValueError, ValidationError, RecursionError):
                await safe_send_json(
                    {"type": "error", "message": "Invalid voice harness frame.", "scope": "ws"}
                )
    except WebSocketDisconnect:
        pass
    finally:
        audio_task.cancel()
        with suppress(asyncio.CancelledError):
            await audio_task
        await harness.close()


async def voice(request: Request, user: Owner):
    if not app.state.ai:
        raise HTTPException(503, "Sarvam is not configured.")
    sid = request.headers.get("x-safar-session")
    if not sid:
        raise HTTPException(401, "Missing session")
    await check(sid, user)
    limit(("voice", user), 30)
    return app.state.ai


@app.post("/api/voice/speak")
async def speak(request: Request, body: Speech, user: Owner, ai=Depends(voice)):
    guest_id = _guest_id_from_auth(getattr(request.state, "auth_user", None), user)
    charge = await _charge_sarvam_spend("bulbul", 0.25, guest_id)
    try:
        result = await ai.text_to_speech.convert(
            text=body.text,
            language_code=body.language,
            model=tts_model(),
            speaker=speaker_for_language(body.language, default_en_speaker=tts_speaker()),
            output_audio_codec="wav",
            enable_preprocessing=True,
            request_options={"max_retries": 0},
        )
        return Response(base64.b64decode(result.audios[0], validate=True), media_type="audio/wav")
    except Exception as exc:
        if not isinstance(exc, (TimeoutError, httpx.TimeoutException)):
            await _refund_sarvam_spend(charge)
        raise HTTPException(502, "Voice playback unavailable.") from None


@app.post("/api/journal/translate")
async def journal_translate(request: Request, body: JournalTranslateRequest, user: Owner):
    limit(("translate", user), 20)
    return await translate_journal_payload(request, body)


@app.post("/api/inspiration/analyze")
async def inspiration_analyze(request: Request, body: InspirationAnalyzeRequest, user: Owner):
    limit(("inspiration", user), 12)
    return await analyze_inspiration_image(request, body)


@app.post("/api/journal/recap-audio")
async def journal_recap_audio(request: Request, body: JournalRecapRequest, user: Owner):
    limit(("recap", user), 15)
    return await synthesize_recap_audio(request, body)


dist = ROOT.parent / "SafarUI" / "dist"
if (dist / "index.html").exists():
    app.mount("/", StaticFiles(directory=dist, html=True))
