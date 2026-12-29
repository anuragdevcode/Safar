"""FastAPI router exposing Safar's 5 new Sarvam AI products and live call trace.

Exported symbol: ``router = APIRouter()`` (mounted by ``main.py``).
Enforces workspace/auth ownership on every session-scoped route and applies
persistent SQLite daily spend/guest quota checks before billable Sarvam calls.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import APIRouter, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import spend_guard
from .config import sarvam_ready
from .sarvam_products import (
    _DOC_ALLOWED_EXTS,
    _DOC_ALLOWED_MIMES,
    _SAFE_ID_RE,
    MAX_CONSENT_AUDIO_BYTES,
    MAX_DICTATE_BYTES,
    MAX_DICTATE_DURATION_SECONDS,
    MAX_DOC_BYTES,
    MAX_DUB_BYTES,
    MAX_DUB_DURATION_SECONDS,
    MAX_VOICE_REF_BYTES,
    SarvamProductError,
    create_cloned_voice,
    create_dubbing_job,
    create_voice_agent_session,
    delete_cloned_voice,
    dictate_audio,
    estimate_doc_ai_cost_inr,
    estimate_document_pages,
    estimate_dubbing_cost_inr,
    get_dubbing_job_status,
    get_product_readiness,
    get_recent_traces,
    handle_trip_tool,
    import_travel_document,
    inspect_wav_duration_seconds,
    list_cloned_voices,
    narrate_with_cloned_voice,
    run_cowork_trip_brief,
    verify_call_token,
)

router = APIRouter(tags=["sarvam-products"])

WORKSPACE_COOKIE = "safar_workspace"


class TripToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["get_itinerary", "get_budget", "get_packing", "get_conflicts"]
    query: str | None = Field(default=None, max_length=240)


class NarrateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    voice_id: str = Field(min_length=3, max_length=120)
    text: str = Field(min_length=1, max_length=1000)
    language: str = Field(default="en-IN", max_length=16)
    session_id: str | None = Field(default=None, max_length=120)


class CoworkBriefRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(min_length=1, max_length=120)
    travellers_count: int | None = Field(default=None, ge=1, le=50)
    language: str = Field(default="en-IN", max_length=16)
    goal: str | None = Field(default=None, max_length=400)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _parse_form_bool(raw: str | bool | None) -> bool:
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return False
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


def _parse_form_float(raw: str | float | int | None, field_name: str) -> float:
    if isinstance(raw, bool):
        raise HTTPException(400, f"Invalid numeric value for {field_name}.")
    if isinstance(raw, (int, float)):
        val = float(raw)
    else:
        try:
            val = float(str(raw or "").strip())
        except ValueError:
            raise HTTPException(400, f"Invalid numeric value for {field_name}.") from None
    if not math.isfinite(val):
        raise HTTPException(400, f"Invalid numeric value for {field_name}.")
    return val


@asynccontextmanager
async def _http_client(request: Request):
    shared = getattr(request.app.state, "http", None)
    if shared is not None:
        yield shared
        return
    async with httpx.AsyncClient(timeout=20.0) as client:
        yield client


async def _resolve_auth_user(request: Request) -> dict[str, Any] | None:
    req_user = getattr(request.state, "auth_user", None)
    if not isinstance(req_user, dict):
        req_user = getattr(request.state, "user", None)
    if isinstance(req_user, dict):
        return req_user
    req_uid = getattr(request.state, "user_id", None)
    if req_uid:
        return {"id": str(req_uid), "role": str(getattr(request.state, "user_role", "user"))}
    try:
        from .auth.router import get_authenticated_user
        from .auth.settings import auth_settings
    except ImportError:
        return None
    if not auth_settings.required:
        return None
    user = await get_authenticated_user(request)
    if user is None:
        raise HTTPException(401, "Sign in required.")
    return user


def _caller_identity(user: dict[str, Any] | None, owner_digest: str | None) -> tuple[str, bool]:
    """Return ``(owner_user_id, is_owner)`` for Content Studio resource scoping."""
    if user:
        role = str(user.get("role") or "").strip().lower()
        is_guest = bool(user.get("isGuest") or role == "guest")
        uid = str(user.get("id") or "").strip()
        if not uid and owner_digest:
            uid = f"ws:{owner_digest}"
        return uid or "unknown", (role == "owner" and not is_guest)
    if owner_digest:
        return f"ws:{owner_digest}", False
    return "anonymous", False


async def _resolve_caller_with_identity(
    request: Request, *, require_workspace: bool = False
) -> tuple[str | None, str | None, str, bool]:
    """Return ``(workspace_owner_digest, guest_id_for_spend_guard, owner_user_id, is_owner)``."""
    user = await _resolve_auth_user(request)
    ws_token = request.cookies.get(WORKSPACE_COOKIE)
    from .auth.settings import auth_settings

    if auth_settings.required and user and user.get("id"):
        # Match main.py auth-bound workspace owner so stale browser cookies never cross tenants.
        owner_digest = _digest(f"auth:{user['id']}")
    else:
        owner_digest = _digest(ws_token) if ws_token else None

    if require_workspace and not owner_digest:
        raise HTTPException(401, "Create a session first.")

    guest_id: str | None = None
    if user and (user.get("role") == "guest" or user.get("isGuest")):
        guest_id = str(user.get("id") or owner_digest or "guest")
    elif not user and owner_digest:
        # Anonymous/local workspace cookie still participates in per-guest daily quota.
        guest_id = f"ws:{owner_digest[:16]}"
    caller_id, is_owner = _caller_identity(user, owner_digest)
    return owner_digest, guest_id, caller_id, is_owner


async def _resolve_caller(request: Request, *, require_workspace: bool = False) -> tuple[str | None, str | None]:
    """Return ``(workspace_owner_digest, guest_id_for_spend_guard)``."""
    owner_digest, guest_id, _caller_id, _is_owner = await _resolve_caller_with_identity(
        request, require_workspace=require_workspace
    )
    return owner_digest, guest_id


async def _load_owned_snapshot(
    request: Request,
    session_id: str,
    owner_digest: str | None,
) -> dict[str, Any]:
    if not owner_digest:
        raise HTTPException(401, "Create a session first.")
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise HTTPException(503, "Session store unavailable.")
    snap = await db.session(session_id, owner_digest)
    if not snap:
        raise HTTPException(404, "Session not found")
    return snap


async def _enforce_spend_guard(
    bucket: str,
    cost_inr: float,
    guest_id: str | None,
    *,
    require_sarvam: bool = True,
) -> dict[str, Any] | None:
    if require_sarvam and not sarvam_ready():
        return None
    allowed, info = await asyncio.to_thread(
        spend_guard.check_and_record, bucket, cost_inr, guest_id=guest_id
    )
    if not allowed:
        reason = info.get("reason")
        if reason == "guest_daily_limit_exceeded":
            raise HTTPException(
                429,
                f"Daily guest quota reached ({info['guest_daily_limit']} calls/day). Try again tomorrow or sign in.",
            )
        raise HTTPException(
            429,
            f"Daily Sarvam demo budget reached (₹{info['daily_budget_inr']:.2f}/day). Resets at 00:00 UTC.",
        )
    return info


async def _refund_spend(charge: dict[str, Any] | None) -> None:
    if not charge:
        return
    await asyncio.to_thread(
        spend_guard.refund,
        charge["bucket"],
        charge["cost_inr"],
        charge.get("guest_id"),
        day=charge.get("day"),
    )


async def _read_upload_limited(upload: UploadFile, max_bytes: int, label: str) -> bytes:
    # Read one byte beyond limit so oversized payloads fail cleanly without unbounded memory.
    data = await upload.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(413, f"{label} exceeds maximum allowed size ({max_bytes} bytes).")
    return data


def _product_error_response(exc: SarvamProductError) -> JSONResponse:
    body: dict[str, Any] = {"detail": exc.detail, **exc.extra}
    if exc.trace is not None:
        body["sarvamTrace"] = exc.trace
    return JSONResponse(status_code=exc.status_code, content=body)


@router.post("/api/dictate")
async def api_dictate(
    request: Request,
    file: UploadFile = File(...),
    language: str = Form("en-IN"),
    session_id: str | None = Form(None),
    output_rules: str | None = Form(None),
):
    owner_digest, guest_id = await _resolve_caller(request)
    snapshot = None
    if session_id and session_id.strip():
        snapshot = await _load_owned_snapshot(request, session_id.strip(), owner_digest)
    audio_bytes = await _read_upload_limited(file, MAX_DICTATE_BYTES, "Audio clip")
    if not audio_bytes:
        raise HTTPException(400, "Audio clip is empty.")
    duration_seconds = inspect_wav_duration_seconds(audio_bytes)
    if duration_seconds is not None and duration_seconds > MAX_DICTATE_DURATION_SECONDS:
        raise HTTPException(
            400, f"Dictate clip must be {MAX_DICTATE_DURATION_SECONDS} seconds or shorter."
        )
    charge = await _enforce_spend_guard("dictate", 0.5, guest_id)
    try:
        async with _http_client(request) as client:
            return await dictate_audio(
                client,
                audio_bytes,
                filename=file.filename or "dictate.webm",
                content_type=file.content_type or "audio/webm",
                language=language,
                snapshot=snapshot,
                output_rules=output_rules,
                duration_seconds=duration_seconds,
            )
    except SarvamProductError as exc:
        if exc.status_code != 504:
            await _refund_spend(charge)
        return _product_error_response(exc)


@router.post("/api/documents/import")
async def api_documents_import(
    request: Request,
    file: UploadFile = File(...),
    language: str = Form("en-IN"),
    session_id: str | None = Form(None),
    mode: str = Form("basic"),
    strategy: str = Form("extract"),
):
    owner_digest, guest_id = await _resolve_caller(request)
    if session_id and session_id.strip():
        await _load_owned_snapshot(request, session_id.strip(), owner_digest)
    clean_mode = "advanced" if mode == "advanced" else "basic"
    clean_strategy = "parse" if strategy == "parse" else "extract"
    file_bytes = await _read_upload_limited(file, MAX_DOC_BYTES, "Document")
    if not file_bytes:
        raise HTTPException(400, "Uploaded document is empty.")
    safe_name = Path(file.filename or "ticket.pdf").name[:120]
    ext = Path(safe_name).suffix.lower()
    clean_mime = (file.content_type or "").split(";")[0].strip().lower()
    if (ext and ext not in _DOC_ALLOWED_EXTS) or (not ext and clean_mime not in _DOC_ALLOWED_MIMES):
        raise HTTPException(400, "Supported formats: PDF, JPEG, PNG, TIFF, DOCX.")
    pages = estimate_document_pages(file_bytes, safe_name, file.content_type or "application/pdf")
    est_cost = estimate_doc_ai_cost_inr(clean_strategy, clean_mode, pages=pages)
    charge = await _enforce_spend_guard("document-ai", est_cost, guest_id)
    try:
        async with _http_client(request) as client:
            return await import_travel_document(
                client,
                file_bytes,
                filename=safe_name,
                content_type=file.content_type or "application/pdf",
                language=language,
                mode=clean_mode,
                strategy=clean_strategy,
                estimated_pages=pages,
            )
    except SarvamProductError as exc:
        if exc.status_code != 504:
            await _refund_spend(charge)
        return _product_error_response(exc)


@router.get("/api/voice-agent/session")
async def api_voice_agent_session(
    request: Request,
    session_id: str = Query(..., min_length=1, max_length=120),
    language: str = Query("en-IN", max_length=16),
):
    owner_digest, _guest_id = await _resolve_caller(request, require_workspace=True)
    snapshot = await _load_owned_snapshot(request, session_id, owner_digest)
    try:
        async with _http_client(request) as client:
            payload = await create_voice_agent_session(
                client,
                session_id=session_id,
                owner=owner_digest or "",
                snapshot=snapshot,
                language=language,
            )
    except SarvamProductError as exc:
        return _product_error_response(exc)
    if not payload.get("ready"):
        return JSONResponse(status_code=503, content=payload)
    return payload


@router.post("/api/voice-agent/trip-tool")
async def api_voice_agent_trip_tool(
    request: Request,
    body: TripToolRequest,
    x_safar_call_token: str | None = Header(default=None, alias="X-Safar-Call-Token"),
):
    meta = verify_call_token(x_safar_call_token)
    if not meta:
        raise HTTPException(401, "Invalid or expired voice-agent call token.")
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise HTTPException(503, "Session store unavailable.")
    snapshot = await db.session(meta["session_id"], meta["owner"])
    if not snapshot:
        raise HTTPException(404, "Session not found")
    try:
        return handle_trip_tool(
            x_safar_call_token or "",
            body.action,
            body.query,
            snapshot=snapshot,
        )
    except SarvamProductError as exc:
        return _product_error_response(exc)


@router.get("/api/content-studio/voices")
async def api_list_voices(request: Request):
    _owner_digest, _guest_id, caller_id, is_owner = await _resolve_caller_with_identity(request)
    try:
        async with _http_client(request) as client:
            result = await list_cloned_voices(client)
    except SarvamProductError as exc:
        return _product_error_response(exc)
    if is_owner:
        return result
    owned_ids = spend_guard.list_owned_resources("voice", caller_id)
    filtered = [
        voice
        for voice in result.get("voices", [])
        if isinstance(voice, dict)
        and str(voice.get("voice_id") or voice.get("id") or "").strip() in owned_ids
    ]
    return {**result, "voices": filtered}


@router.post("/api/content-studio/voices")
async def api_create_voice(
    request: Request,
    ref_audio: UploadFile = File(...),
    consent_audio: UploadFile = File(...),
    name: str = Form(...),
    language: str = Form("en-IN"),
):
    _owner_digest, guest_id, caller_id, _is_owner = await _resolve_caller_with_identity(request)
    ref_bytes = await _read_upload_limited(ref_audio, MAX_VOICE_REF_BYTES, "Reference audio")
    consent_bytes = await _read_upload_limited(consent_audio, MAX_CONSENT_AUDIO_BYTES, "Consent audio")
    clean_name = " ".join((name or "").strip().split())[:60]
    if not clean_name:
        raise HTTPException(400, "Voice name is required.")
    if not ref_bytes:
        raise HTTPException(400, "Reference audio sample (10–15s) is required.")
    if not consent_bytes:
        raise HTTPException(400, "Spoken consent audio is required.")
    charge = await _enforce_spend_guard("content-studio-voice", 0.5, guest_id)
    try:
        async with _http_client(request) as client:
            result = await create_cloned_voice(
                client,
                ref_audio=ref_bytes,
                consent_audio=consent_bytes,
                name=clean_name,
                language=language,
                ref_filename=ref_audio.filename or "sample.wav",
                ref_content_type=ref_audio.content_type or "audio/wav",
                consent_filename=consent_audio.filename or "consent.wav",
                consent_content_type=consent_audio.content_type or "audio/wav",
            )
    except SarvamProductError as exc:
        if exc.status_code != 504:
            await _refund_spend(charge)
        return _product_error_response(exc)
    voice_id = str(result.get("voice_id") or "").strip()
    if voice_id:
        await asyncio.to_thread(spend_guard.record_resource_owner, "voice", voice_id, caller_id)
    return result


@router.delete("/api/content-studio/voices/{voice_id}")
async def api_delete_voice(request: Request, voice_id: str):
    _owner_digest, _guest_id, caller_id, is_owner = await _resolve_caller_with_identity(request)
    clean_id = (voice_id or "").strip()
    if not is_owner:
        resource_owner = spend_guard.get_resource_owner("voice", clean_id)
        if resource_owner is None or resource_owner != caller_id:
            raise HTTPException(403, "You do not have permission to delete this voice.")
    try:
        async with _http_client(request) as client:
            result = await delete_cloned_voice(client, clean_id)
    except SarvamProductError as exc:
        return _product_error_response(exc)
    spend_guard.delete_resource_owner("voice", clean_id)
    return result


@router.post("/api/content-studio/narrate")
async def api_narrate_voice(request: Request, body: NarrateRequest):
    owner_digest, guest_id, caller_id, is_owner = await _resolve_caller_with_identity(request)
    if body.session_id:
        await _load_owned_snapshot(request, body.session_id, owner_digest)
    clean_voice_id = body.voice_id.strip()
    if not _SAFE_ID_RE.match(clean_voice_id):
        raise HTTPException(400, "Invalid voice_id.")
    clean_text = body.text.strip()
    if not clean_text:
        raise HTTPException(400, "Narration text is required.")
    if not is_owner:
        resource_owner = await asyncio.to_thread(
            spend_guard.get_resource_owner, "voice", clean_voice_id
        )
        if resource_owner is None or resource_owner != caller_id:
            raise HTTPException(403, "You do not have permission to use this voice.")
    charge = await _enforce_spend_guard("content-studio-narrate", 0.5, guest_id)
    try:
        async with _http_client(request) as client:
            return await narrate_with_cloned_voice(
                client,
                voice_id=clean_voice_id,
                text=clean_text,
                language=body.language,
            )
    except SarvamProductError as exc:
        if exc.status_code != 504:
            await _refund_spend(charge)
        return _product_error_response(exc)


@router.post("/api/content-studio/dub")
async def api_create_dub(
    request: Request,
    file: UploadFile = File(...),
    source_language: str = Form("en-IN"),
    target_language: str = Form("hi-IN"),
    duration_seconds: str = Form(...),
    confirm_cost: str = Form("false"),
):
    _owner_digest, guest_id, caller_id, _is_owner = await _resolve_caller_with_identity(request)
    duration = _parse_form_float(duration_seconds, "duration_seconds")
    confirmed = _parse_form_bool(confirm_cost)
    file_bytes = await _read_upload_limited(file, MAX_DUB_BYTES, "Dubbing clip")
    if not file_bytes:
        raise HTTPException(400, "Clip file is empty.")

    # Validate duration (including WAV header floor) and cost confirmation BEFORE charging!
    if duration <= 0 or duration > MAX_DUB_DURATION_SECONDS:
        raise HTTPException(400, "Dubbing clip duration must be between 1 and 30 seconds.")
    wav_duration = inspect_wav_duration_seconds(file_bytes)
    if wav_duration is not None:
        if wav_duration > MAX_DUB_DURATION_SECONDS + 0.5:
            raise HTTPException(
                400,
                f"Audio duration ({wav_duration:.1f}s) exceeds maximum of {MAX_DUB_DURATION_SECONDS} seconds.",
            )
        duration = max(duration, wav_duration)
    cost_est = estimate_dubbing_cost_inr(max(1.0, min(duration, MAX_DUB_DURATION_SECONDS)), target_count=1)
    if not confirmed:
        return JSONResponse(
            status_code=400,
            content={
                "detail": f"Explicit cost confirmation required (estimated ₹{cost_est:.2f} at ₹40/min per target language).",
                "cost_estimate_inr": cost_est,
            },
        )
    charge = await _enforce_spend_guard("content-studio-dub", cost_est, guest_id)
    try:
        async with _http_client(request) as client:
            result = await create_dubbing_job(
                client,
                file_bytes=file_bytes,
                filename=file.filename or "clip.mp4",
                content_type=file.content_type or "video/mp4",
                source_language=source_language,
                target_language=target_language,
                duration_seconds=duration,
                confirm_cost=confirmed,
            )
    except SarvamProductError as exc:
        if exc.status_code != 504:
            await _refund_spend(charge)
        return _product_error_response(exc)
    job_id = str(result.get("job_id") or "").strip()
    if job_id:
        await asyncio.to_thread(spend_guard.record_resource_owner, "dub", job_id, caller_id)
    return result


@router.get("/api/content-studio/dub/{job_id}")
async def api_dub_status(request: Request, job_id: str):
    _owner_digest, _guest_id, caller_id, is_owner = await _resolve_caller_with_identity(request)
    clean_id = (job_id or "").strip()
    if not is_owner:
        resource_owner = spend_guard.get_resource_owner("dub", clean_id)
        if resource_owner is None:
            raise HTTPException(404, "Dubbing job not found.")
        if resource_owner != caller_id:
            raise HTTPException(403, "You do not have permission to view this dubbing job.")
    try:
        async with _http_client(request) as client:
            return await get_dubbing_job_status(client, clean_id)
    except SarvamProductError as exc:
        return _product_error_response(exc)


@router.post("/api/cowork/brief")
async def api_cowork_brief(request: Request, body: CoworkBriefRequest):
    owner_digest, guest_id = await _resolve_caller(request, require_workspace=True)
    snapshot = await _load_owned_snapshot(request, body.session_id, owner_digest)
    charge = await _enforce_spend_guard("cowork", 1.0, guest_id)
    try:
        async with _http_client(request) as client:
            return await run_cowork_trip_brief(
                client,
                snapshot=snapshot,
                travellers_count=body.travellers_count,
                language=body.language,
                goal=body.goal,
            )
    except SarvamProductError as exc:
        if exc.status_code != 504:
            await _refund_spend(charge)
        return _product_error_response(exc)


@router.get("/api/sarvam/trace")
async def api_sarvam_trace(request: Request, limit: int = Query(50, ge=1, le=50)):
    entries = get_recent_traces(limit)
    return {
        "entries": entries,
        "count": len(entries),
        "products": get_product_readiness(),
        "spend": await asyncio.to_thread(spend_guard.get_spend_status),
    }
