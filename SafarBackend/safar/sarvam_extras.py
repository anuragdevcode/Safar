"""Sarvam-deep journal and inspiration endpoints with honest offline fallbacks.

Endpoints (mounted under Safar's existing auth & workspace guards in ``main.py``):
- ``POST /api/journal/translate`` — Sarvam ``mayura:v1`` translation (11 BCP-47 codes incl. ``od-IN``)
- ``POST /api/inspiration/analyze`` — Token Factory ``gemma4`` multimodal vision + filename fallback
- ``POST /api/journal/recap-audio`` — Sarvam 105B recap script + ``bulbul:v4-flash`` WAV synthesis
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import logging
import os
import re
from pathlib import Path
from time import perf_counter
from typing import Any, Literal
from urllib.parse import quote

import httpx
from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import spend_guard
from .config import llm_model, tts_model, tts_speaker
from .languages import (
    LANGUAGE_BY_CODE,
    response_instruction_for,
    same_numbers,
    speaker_for_language,
    translate_lang_code,
    uses_own_script,
)
from .models import PLACES, Id, Language

logger = logging.getLogger("safar.sarvam_extras")

SARVAM_BASE_URL = "https://api.sarvam.ai"
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_TRANSLATE_CHUNK_CHARS = 950
MAX_TRANSLATE_TOTAL_CHARS = 12_000
MAX_RECAP_SCRIPT_CHARS = 420
MAX_ENCODED_HEADER_BYTES = 3_800
ALLOWED_IMAGE_MIMES = frozenset({"image/jpeg", "image/png", "image/webp"})
_DATA_URI_RE = re.compile(
    r"^data:(image/(?:jpeg|png|webp));base64,(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")

_DESTINATION_SYNONYMS: dict[str, tuple[str, ...]] = {
    "rishikesh": ("shivpuri", "lakshman jhula", "ram jhula", "triveni ghat", "beatles ashram"),
    "landour": ("mussoorie", "char dukan", "lal tibba", "sister bazaar"),
    "jaipur": ("hawa mahal", "amer fort", "amber fort", "nahargarh", "pink city", "jantar mantar"),
    "kasol": ("parvati valley", "kheerganga", "tosh", "malana", "chalal"),
    "gokarna": ("om beach", "kudle beach", "half moon beach", "paradise beach", "mahabaleshwar"),
    "udaipur": ("lake pichola", "city palace", "fateh sagar", "jag mandir", "sajjangarh"),
    "japan": ("tokyo", "shibuya", "shinjuku", "asakusa", "sensoji", "mount fuji", "fuji", "kyoto"),
}


def translate_model() -> str:
    return os.getenv("SARVAM_TRANSLATE_MODEL", "mayura:v1").strip() or "mayura:v1"


FALLBACK_TRANSLATE_MODEL = "sarvam-translate:v1"
_NON_RETRYABLE_STATUSES = frozenset({401, 402, 403, 429})


async def detect_text_language_lid(client: httpx.AsyncClient, text: str) -> str | None:
    """Optional Sarvam ``/text-lid`` helper for Devanagari Hindi vs Marathi disambiguation."""
    sample = text.strip()[:500]
    if not sample or not os.getenv("SARVAM_API_KEY", "").strip():
        return None
    try:
        resp = await client.post(
            f"{SARVAM_BASE_URL}/text-lid",
            headers=_sarvam_headers(),
            json={"input": sample},
            timeout=6.0,
        )
        if resp.status_code >= 400:
            return None
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        return None
    code = data.get("language_code") if isinstance(data, dict) else None
    if isinstance(code, str) and code in LANGUAGE_BY_CODE:
        return code
    return None


def vision_model() -> str:
    return os.getenv("SARVAM_VISION_MODEL", "gemma4").strip() or "gemma4"


def _sarvam_headers() -> dict[str, str]:
    key = os.getenv("SARVAM_API_KEY", "").strip()
    return {
        "api-subscription-key": key,
        "Content-Type": "application/json",
    }


def _http_client(request: Request) -> httpx.AsyncClient | None:
    return getattr(request.app.state, "http", None)


def _has_sarvam(request: Request) -> bool:
    return bool(getattr(request.app.state, "ai", None)) and bool(
        os.getenv("SARVAM_API_KEY", "").strip()
    )


def _guest_id_from_request(request: Request) -> str | None:
    user = getattr(request.state, "auth_user", None)
    if isinstance(user, dict) and (user.get("role") == "guest" or user.get("isGuest")):
        return str(user.get("id") or "guest")
    if isinstance(user, dict) and user.get("id"):
        return None
    ws_tok = request.cookies.get("safar_workspace", "").strip()
    if ws_tok:
        return f"ws:{hashlib.sha256(ws_tok.encode('utf-8')).hexdigest()[:16]}"
    return None


async def _charge_spend(request: Request, bucket: str, cost_inr: float) -> dict[str, Any]:
    allowed, info = await asyncio.to_thread(
        spend_guard.check_and_record,
        bucket,
        cost_inr,
        guest_id=_guest_id_from_request(request),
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


def _map_sarvam_error(status_code: int, feature: str) -> HTTPException:
    if status_code == 402:
        return HTTPException(503, f"Sarvam credits exhausted; {feature} is temporarily paused.")
    if status_code == 429:
        return HTTPException(429, f"Sarvam rate limit reached for {feature}. Please retry shortly.")
    if status_code in (401, 403):
        return HTTPException(502, f"Sarvam authentication failed for {feature}.")
    return HTTPException(502, f"{feature.capitalize()} unavailable.")


def _clean_single_line(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def _split_long_text(text: str, max_chars: int) -> list[str]:
    clean = text.strip()
    if len(clean) <= max_chars:
        return [clean] if clean else []
    chunks: list[str] = []
    rest = clean
    while len(rest) > max_chars:
        cut = -1
        for mark in (". ", "! ", "? ", "। ", "; ", ", ", " "):
            idx = rest.rfind(mark, 0, max_chars)
            if idx > 0:
                cut = max(cut, idx + len(mark))
        if cut <= 0:
            cut = max_chars
        part = rest[:cut].strip()
        if part:
            chunks.append(part)
        rest = rest[cut:].strip()
    if rest:
        chunks.append(rest)
    return chunks


def _pack_batches(items: list[tuple[str, str]], max_chars: int) -> list[list[tuple[str, str]]]:
    batches: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] = []
    current_len = 0
    for key, text in items:
        addition = len(text) + (1 if current else 0)
        if current and current_len + addition > max_chars:
            batches.append(current)
            current = [(key, text)]
            current_len = len(text)
        else:
            current.append((key, text))
            current_len += addition
    if current:
        batches.append(current)
    return batches


# ---------------------------------------------------------------------------
# 1. Journal translation (POST /api/journal/translate)
# ---------------------------------------------------------------------------


class TranslateStopInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Id
    title: str = Field(min_length=1, max_length=160)
    note: str = Field(default="", max_length=400)


class TranslatePackingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Id
    label: str = Field(min_length=1, max_length=160)


class JournalTranslateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    targetLanguage: Language
    sourceLanguage: Language | Literal["auto"] = "auto"
    mode: Literal["modern-colloquial", "formal", "classic-colloquial", "code-mixed"] = (
        "modern-colloquial"
    )
    title: str = Field(default="", max_length=160)
    stops: list[TranslateStopInput] = Field(default_factory=list, max_length=30)
    packing: list[TranslatePackingInput] = Field(default_factory=list, max_length=40)

    @field_validator("sourceLanguage", mode="before")
    @classmethod
    def default_empty_source(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "auto"
        return value

    @model_validator(mode="after")
    def validate_total_size(self) -> JournalTranslateRequest:
        parts = [self.title]
        for stop in self.stops:
            parts.extend((stop.title, stop.note))
        for item in self.packing:
            parts.append(item.label)
        total = sum(len(part.strip()) for part in parts if part)
        if total == 0:
            raise ValueError("Provide at least one non-empty field to translate.")
        if total > MAX_TRANSLATE_TOTAL_CHARS:
            raise ValueError("Journal payload exceeds maximum translation size.")
        return self


_LATIN_WORD_RE = re.compile(r"\b[a-z]{3,}\b")


def _infer_source_language(texts: list[str], declared: str | None) -> str:
    """Use ``en-IN`` when auto-detect input is predominantly Latin so Mayura avoids Hinglish."""
    if declared and declared != "auto":
        return declared
    sample = " ".join(texts).strip()
    if sample and uses_own_script(sample, "en-IN", min_ratio=0.75):
        return "en-IN"
    return "auto"


def _needs_indic_quality_retry(source: str, translated: str, target_language: str, mode: str) -> bool:
    """Detect Hinglish code-mixing or untranslated English prose on Indic journal strings."""
    if target_language == "en-IN" or mode == "code-mixed":
        return False
    src_clean = source.strip()
    tr_clean = translated.strip()
    if len(src_clean) < 10 or not tr_clean:
        return False
    # Exact English echo (when source has at least two Latin words) means prose stayed untranslated.
    if tr_clean.lower() == src_clean.lower() and len(_LATIN_WORD_RE.findall(src_clean.lower())) >= 2:
        return True
    # Mixed Hinglish: contains target Indic script AND >= 2 lowercase English words (e.g. "Rishikesh में three days।").
    has_target_script = uses_own_script(tr_clean, target_language, min_ratio=0.08)
    if has_target_script and len(_LATIN_WORD_RE.findall(tr_clean)) >= 2:
        return not uses_own_script(tr_clean, target_language, min_ratio=0.72)
    return False


def _script_ratio(text: str, lang_code: str) -> float:
    if not text:
        return 0.0
    for threshold in (0.95, 0.85, 0.75, 0.65, 0.55, 0.45, 0.35, 0.25, 0.15, 0.05):
        if uses_own_script(text, lang_code, min_ratio=threshold):
            return threshold
    return 0.0


async def _call_sarvam_translate(
    client: httpx.AsyncClient,
    text: str,
    *,
    source_language: str,
    target_language: str,
    mode: str,
    model: str,
) -> tuple[str, str | None, str, bool]:
    target_code = translate_lang_code(target_language)
    candidates = [model]
    if model != FALLBACK_TRANSLATE_MODEL:
        candidates.append(FALLBACK_TRANSLATE_MODEL)

    last_status = 502
    for idx, candidate in enumerate(candidates):
        effective_mode = (
            "formal"
            if target_language != "en-IN"
            and (candidate == FALLBACK_TRANSLATE_MODEL or mode == "modern-colloquial")
            else mode
        )
        payload: dict[str, Any] = {
            "input": text,
            "source_language_code": source_language or "auto",
            "target_language_code": target_code,
            "model": candidate,
            "mode": effective_mode,
            "numerals_format": "international",
        }
        if candidate != FALLBACK_TRANSLATE_MODEL:
            payload["enable_preprocessing"] = True
        resp = await client.post(
            f"{SARVAM_BASE_URL}/translate",
            headers=_sarvam_headers(),
            json=payload,
            timeout=20.0,
        )
        if resp.status_code >= 400:
            last_status = resp.status_code
            if resp.status_code in _NON_RETRYABLE_STATUSES or idx == len(candidates) - 1:
                raise _map_sarvam_error(resp.status_code, "translation")
            logger.warning(
                "Translate model %s returned HTTP %s; falling back to %s",
                candidate,
                resp.status_code,
                candidates[idx + 1],
            )
            continue
        try:
            data = resp.json()
        except ValueError:
            raise HTTPException(502, "Translation returned malformed JSON.") from None
        translated = data.get("translated_text") if isinstance(data, dict) else None
        if not isinstance(translated, str):
            raise HTTPException(502, "Translation response missing translated_text.")
        detected = data.get("source_language_code") if isinstance(data, dict) else None
        return translated, detected if isinstance(detected, str) else None, candidate, idx > 0

    raise _map_sarvam_error(last_status, "translation")


async def translate_journal_payload(
    request: Request,
    body: JournalTranslateRequest,
) -> dict[str, Any]:
    started = perf_counter()
    # Instant honest passthrough when source and target languages match.
    if body.sourceLanguage != "auto" and body.targetLanguage == body.sourceLanguage:
        return {
            "targetLanguage": body.targetLanguage,
            "sourceLanguage": body.sourceLanguage,
            "detectedSourceLanguage": body.sourceLanguage,
            "model": "passthrough",
            "mode": body.mode,
            "title": body.title,
            "stops": [{"id": s.id, "title": s.title, "note": s.note} for s in body.stops],
            "packing": [{"id": p.id, "label": p.label} for p in body.packing],
            "apiCalls": 0,
            "provider": "passthrough",
            "numberCheckPassed": True,
            "sarvamTrace": {
                "product": "mayura-translate",
                "model": "passthrough",
                "latencyMs": 0,
                "fallback": False,
            },
        }

    if not _has_sarvam(request):
        raise HTTPException(
            503,
            "Translation requires Sarvam AI to be enabled (SAFAR_ENABLE_SARVAM=true).",
        )

    client = _http_client(request)
    if client is None:
        raise HTTPException(503, "HTTP client unavailable for translation.")

    charge = await _charge_spend(request, "mayura-translate", 0.5)
    model = translate_model()
    effective_source = body.sourceLanguage or "auto"
    entries: list[tuple[str, str]] = []
    if body.title.strip():
        entries.append(("title", _clean_single_line(body.title)))
    for idx, stop in enumerate(body.stops):
        entries.append((f"stop:{idx}:title", _clean_single_line(stop.title)))
        if stop.note.strip():
            entries.append((f"stop:{idx}:note", _clean_single_line(stop.note)))
    for idx, item in enumerate(body.packing):
        entries.append((f"pack:{idx}", _clean_single_line(item.label)))

    translated_map: dict[str, str] = {}
    api_calls = 0
    detected_source: str | None = None
    used_model = model
    used_fallback = False
    sem = asyncio.Semaphore(4)

    async def retry_pure_indic(source_text: str, initial_text: str) -> str:
        nonlocal api_calls, detected_source, used_model, used_fallback
        if not _needs_indic_quality_retry(source_text, initial_text, body.targetLanguage, body.mode):
            return initial_text
        if model == FALLBACK_TRANSLATE_MODEL or len(source_text) > MAX_TRANSLATE_CHUNK_CHARS:
            return initial_text
        retry_source = _infer_source_language([source_text], effective_source)
        try:
            async with sem:
                retried, detected, model_used, _ = await _call_sarvam_translate(
                    client,
                    source_text,
                    source_language=retry_source,
                    target_language=body.targetLanguage,
                    mode="formal",
                    model=FALLBACK_TRANSLATE_MODEL,
                )
            api_calls += 1
            if detected and not detected_source:
                detected_source = detected
            candidate_text = retried.strip()
            if not candidate_text:
                return initial_text
            old_score = _script_ratio(initial_text, body.targetLanguage)
            new_score = _script_ratio(candidate_text, body.targetLanguage)
            old_nums_ok = same_numbers(source_text, initial_text)
            new_nums_ok = same_numbers(source_text, candidate_text)
            if new_score > old_score and (new_nums_ok or not old_nums_ok):
                used_model = model_used
                used_fallback = True
                return candidate_text
        except (HTTPException, httpx.HTTPError):
            return initial_text
        return initial_text

    async def translate_single(text: str) -> str:
        nonlocal api_calls, detected_source, used_model, used_fallback
        chunks = _split_long_text(text, MAX_TRANSLATE_CHUNK_CHARS)
        out_parts: list[str] = []
        for chunk in chunks:
            async with sem:
                result, detected, model_used, fell_back = await _call_sarvam_translate(
                    client,
                    chunk,
                    source_language=effective_source,
                    target_language=body.targetLanguage,
                    mode=body.mode,
                    model=model,
                )
            api_calls += 1
            used_model = model_used
            used_fallback = used_fallback or fell_back
            if detected and not detected_source:
                detected_source = detected
            cleaned_part = await retry_pure_indic(chunk, result.strip())
            out_parts.append(cleaned_part)
        return " ".join(part for part in out_parts if part)

    try:
        for batch in _pack_batches(entries, MAX_TRANSLATE_CHUNK_CHARS):
            if len(batch) == 1:
                key, text = batch[0]
                translated_map[key] = await translate_single(text)
                continue
            joined = "\n".join(text for _, text in batch)
            raw_out, detected, model_used, fell_back = await _call_sarvam_translate(
                client,
                joined,
                source_language=effective_source,
                target_language=body.targetLanguage,
                mode=body.mode,
                model=model,
            )
            api_calls += 1
            used_model = model_used
            used_fallback = used_fallback or fell_back
            if detected and not detected_source:
                detected_source = detected
            lines = [line.strip() for line in raw_out.splitlines() if line.strip()]
            if len(lines) == len(batch):
                cleaned_lines = await asyncio.gather(
                    *(retry_pure_indic(src_text, line) for (_, src_text), line in zip(batch, lines, strict=True))
                )
                for (key, _), line in zip(batch, cleaned_lines, strict=True):
                    translated_map[key] = line
            else:
                # Fall back to exact per-item translation if delimiter count shifts.
                results = await asyncio.gather(*(translate_single(text) for _, text in batch))
                for (key, _), value in zip(batch, results, strict=True):
                    translated_map[key] = value
    except HTTPException as exc:
        if api_calls == 0 or exc.status_code != 504:
            await _refund_spend(charge)
        raise
    except httpx.TimeoutException:
        raise HTTPException(504, "Translation timed out. Please retry.") from None
    except httpx.HTTPError:
        await _refund_spend(charge)
        raise HTTPException(502, "Translation service unreachable.") from None

    latency_ms = round((perf_counter() - started) * 1000)
    source_joined = " ".join(text for _, text in entries)
    translated_joined = " ".join(translated_map.get(key, "") for key, _ in entries)
    number_check_passed = same_numbers(source_joined, translated_joined)

    return {
        "targetLanguage": body.targetLanguage,
        "sourceLanguage": effective_source,
        "detectedSourceLanguage": detected_source or effective_source,
        "model": used_model,
        "mode": body.mode,
        "title": translated_map.get("title", body.title),
        "stops": [
            {
                "id": stop.id,
                "title": translated_map.get(f"stop:{idx}:title", stop.title),
                "note": (
                    translated_map.get(f"stop:{idx}:note", stop.note) if stop.note.strip() else ""
                ),
            }
            for idx, stop in enumerate(body.stops)
        ],
        "packing": [
            {
                "id": item.id,
                "label": translated_map.get(f"pack:{idx}", item.label),
            }
            for idx, item in enumerate(body.packing)
        ],
        "apiCalls": api_calls,
        "provider": "sarvam",
        "numberCheckPassed": number_check_passed,
        "sarvamTrace": {
            "product": "mayura-translate",
            "model": used_model,
            "latencyMs": latency_ms,
            "fallback": used_fallback,
        },
    }


# ---------------------------------------------------------------------------
# 2. Inspiration image analysis (POST /api/inspiration/analyze)
# ---------------------------------------------------------------------------


class InspirationAnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(default="inspiration.jpg", max_length=200)
    mimeType: Literal["image/jpeg", "image/png", "image/webp"] | None = None
    imageBase64: str = Field(min_length=16, max_length=5_800_000)


def _decode_and_verify_image(body: InspirationAnalyzeRequest) -> tuple[str, str, bytes]:
    raw_input = body.imageBase64.strip()
    data_uri_mime: str | None = None
    b64_payload = raw_input
    match = _DATA_URI_RE.match(raw_input)
    if match:
        data_uri_mime = match.group(1).lower()
        b64_payload = match.group(2)
    elif raw_input.lower().startswith("data:"):
        raise HTTPException(400, "Only image/jpeg, image/png, and image/webp are supported.")

    declared_mime = (body.mimeType or data_uri_mime or "").lower()
    if data_uri_mime and body.mimeType and data_uri_mime != body.mimeType.lower():
        raise HTTPException(400, "Image MIME type does not match data URI header.")
    if declared_mime not in ALLOWED_IMAGE_MIMES:
        raise HTTPException(
            400, "Specify mimeType as image/jpeg, image/png, or image/webp (or pass a data URI)."
        )

    compact = "".join(b64_payload.split())
    try:
        raw_bytes = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "Invalid base64 image payload.") from None

    if not raw_bytes:
        raise HTTPException(400, "Image payload is empty.")
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "Image must be 4 MiB or smaller.")

    if not _matches_image_magic(raw_bytes, declared_mime):
        raise HTTPException(400, "Image bytes do not match declared MIME type.")

    clean_b64 = base64.b64encode(raw_bytes).decode("ascii")
    return declared_mime, clean_b64, raw_bytes


def _matches_image_magic(raw: bytes, mime: str) -> bool:
    if mime == "image/jpeg":
        return len(raw) >= 3 and raw[:3] == b"\xff\xd8\xff"
    if mime == "image/png":
        return len(raw) >= 8 and raw[:8] == b"\x89PNG\r\n\x1a\n"
    if mime == "image/webp":
        return len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    return False


def _match_catalog_destination(text: str) -> str | None:
    if not text:
        return None
    normalized = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    if not normalized:
        return None
    padded = f" {normalized} "
    for dest_id, place in PLACES.items():
        tokens = [dest_id, str(place.get("name", "")).lower(), str(place.get("region", "")).lower()]
        tokens.extend(_DESTINATION_SYNONYMS.get(dest_id, ()))
        for token in tokens:
            clean_tok = re.sub(r"[^a-z0-9]+", " ", token.lower()).strip()
            if clean_tok and f" {clean_tok} " in padded:
                return dest_id
    return None


def _parse_json_object(content: str) -> dict[str, Any] | None:
    stripped = content.strip()
    if not stripped:
        return None
    fenced = _CODE_FENCE_RE.match(stripped)
    if fenced:
        stripped = fenced.group(1).strip()
    try:
        parsed = json.loads(stripped)
    except ValueError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            parsed = json.loads(stripped[start : end + 1])
        except ValueError:
            return None
    return parsed if isinstance(parsed, dict) else None


def _fallback_analysis(
    *,
    filename: str,
    mime_type: str,
    size_bytes: int,
    status: Literal["offline_fallback", "unavailable_fallback"],
    message: str,
) -> dict[str, Any]:
    stem = Path(filename).stem
    hint_id = _match_catalog_destination(stem)
    dest_name = PLACES[hint_id]["name"] if hint_id and hint_id in PLACES else None
    return {
        "mode": "filename_fallback",
        "status": status,
        "visionAvailable": False,
        "model": None,
        "destinationId": hint_id,
        "destinationName": dest_name,
        "destinationGuess": dest_name,
        "confidence": "low" if hint_id else "none",
        "visibleText": "",
        "clues": [],
        "moodTags": [],
        "summary": "",
        "filenameHint": hint_id,
        "mimeType": mime_type,
        "sizeBytes": size_bytes,
        "message": message,
    }


async def analyze_inspiration_image(
    request: Request,
    body: InspirationAnalyzeRequest,
) -> dict[str, Any]:
    mime_type, clean_b64, raw_bytes = _decode_and_verify_image(body)
    safe_name = Path(body.filename).name[:120] or "inspiration.jpg"
    filename_hint = _match_catalog_destination(Path(safe_name).stem)

    if not _has_sarvam(request):
        detail = (
            f"Sarvam Vision is disabled in offline mode; matched filename hint ({PLACES[filename_hint]['name']})."
            if filename_hint
            else "Sarvam Vision is disabled in offline mode and no destination was recognized from the filename."
        )
        return _fallback_analysis(
            filename=safe_name,
            mime_type=mime_type,
            size_bytes=len(raw_bytes),
            status="offline_fallback",
            message=detail,
        )

    client = _http_client(request)
    if client is None:
        return _fallback_analysis(
            filename=safe_name,
            mime_type=mime_type,
            size_bytes=len(raw_bytes),
            status="unavailable_fallback",
            message="Sarvam Vision HTTP client unavailable; matched filename only.",
        )

    charge = await _charge_spend(request, "token-factory", 0.5)
    model = vision_model()
    catalog_summary = ", ".join(f"{dest_id} ({info['name']})" for dest_id, info in PLACES.items())
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0.1,
        "max_tokens": 350,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You analyze travel photos and screenshots for Safar. "
                    "Return a single JSON object only with keys: "
                    "destinationGuess (string or null), destinationId (string or null), "
                    'confidence ("high"|"medium"|"low"|"none"), visibleText (string), '
                    "clues (array of short strings), moodTags (array of short strings), "
                    "summary (one short sentence). "
                    f"Known Safar catalog destinationIds: {catalog_summary}. "
                    "Set destinationId ONLY if the image clearly matches one of those catalog "
                    "destinations; otherwise null. Do not fabricate unreadable text or places."
                ),
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "Identify travel destination clues, landmarks, mood tags, and any "
                            "readable travel text in this image. Return JSON only."
                        ),
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{clean_b64}"},
                    },
                ],
            },
        ],
    }
    if "glm" in model.lower():
        payload["reasoning_effort"] = "low"

    try:
        resp = await client.post(
            f"{SARVAM_BASE_URL}/v2/chat/completions",
            headers=_sarvam_headers(),
            json=payload,
            timeout=25.0,
        )
    except httpx.TimeoutException:
        return _fallback_analysis(
            filename=safe_name,
            mime_type=mime_type,
            size_bytes=len(raw_bytes),
            status="unavailable_fallback",
            message="Sarvam Vision timed out; matched filename only.",
        )
    except httpx.HTTPError:
        await _refund_spend(charge)
        return _fallback_analysis(
            filename=safe_name,
            mime_type=mime_type,
            size_bytes=len(raw_bytes),
            status="unavailable_fallback",
            message="Sarvam Vision was unreachable; matched filename only.",
        )

    if resp.status_code >= 400:
        await _refund_spend(charge)
        reason = (
            "credits exhausted (HTTP 402)"
            if resp.status_code == 402
            else "rate limit reached (HTTP 429)"
            if resp.status_code == 429
            else f"HTTP {resp.status_code}"
        )
        return _fallback_analysis(
            filename=safe_name,
            mime_type=mime_type,
            size_bytes=len(raw_bytes),
            status="unavailable_fallback",
            message=f"Sarvam Vision unavailable ({reason}); matched filename only.",
        )

    try:
        raw_json = resp.json()
        choices = raw_json.get("choices") or []
        content = ((choices[0].get("message") or {}).get("content")) if choices else ""
    except (ValueError, IndexError, KeyError, TypeError, AttributeError):
        content = ""

    parsed = _parse_json_object(str(content or ""))
    if parsed is None:
        return _fallback_analysis(
            filename=safe_name,
            mime_type=mime_type,
            size_bytes=len(raw_bytes),
            status="unavailable_fallback",
            message="Sarvam Vision returned an unreadable response; matched filename only.",
        )

    raw_dest_id = parsed.get("destinationId")
    dest_id = str(raw_dest_id).strip().lower() if isinstance(raw_dest_id, str) else None
    if dest_id not in PLACES:
        dest_id = None

    raw_guess = parsed.get("destinationGuess")
    guess = _clean_single_line(raw_guess)[:120] if isinstance(raw_guess, str) else None
    if not guess:
        guess = PLACES[dest_id]["name"] if dest_id else None

    if dest_id is None and guess:
        matched_from_guess = _match_catalog_destination(guess)
        if matched_from_guess:
            dest_id = matched_from_guess

    raw_conf = str(parsed.get("confidence", "")).strip().lower()
    confidence = raw_conf if raw_conf in ("high", "medium", "low", "none") else "low"
    if not dest_id and not guess and confidence == "high":
        confidence = "low"

    visible_text = (
        _clean_single_line(parsed["visibleText"])[:600]
        if isinstance(parsed.get("visibleText"), str)
        else ""
    )
    clues = [
        _clean_single_line(item)[:100]
        for item in (parsed.get("clues") if isinstance(parsed.get("clues"), list) else [])
        if isinstance(item, str) and item.strip()
    ][:6]
    mood_tags = [
        _clean_single_line(item)[:40]
        for item in (parsed.get("moodTags") if isinstance(parsed.get("moodTags"), list) else [])
        if isinstance(item, str) and item.strip()
    ][:6]
    summary = (
        _clean_single_line(parsed["summary"])[:300]
        if isinstance(parsed.get("summary"), str)
        else ""
    )

    return {
        "mode": "sarvam_vision",
        "status": "analyzed",
        "visionAvailable": True,
        "model": model,
        "destinationId": dest_id,
        "destinationName": PLACES[dest_id]["name"] if dest_id else None,
        "destinationGuess": guess,
        "confidence": confidence,
        "visibleText": visible_text,
        "clues": clues,
        "moodTags": mood_tags,
        "summary": summary,
        "filenameHint": filename_hint,
        "mimeType": mime_type,
        "sizeBytes": len(raw_bytes),
        "message": f"Analyzed with Sarvam Token Factory Vision ({model}).",
    }


# ---------------------------------------------------------------------------
# 3. Spoken trip recap audio (POST /api/journal/recap-audio)
# ---------------------------------------------------------------------------


class RecapStopInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: int = Field(ge=1, le=30)
    title: str = Field(min_length=1, max_length=160)
    area: str = Field(default="", max_length=120)
    time: str = Field(default="", max_length=10)


class JournalRecapRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="Your Safar trip", max_length=160)
    destinationName: str = Field(min_length=1, max_length=100)
    origin: str = Field(default="", max_length=100)
    days: int = Field(ge=1, le=30)
    travellers: int = Field(default=2, ge=1, le=20)
    month: str = Field(default="", max_length=40)
    budgetPerPerson: int | None = Field(default=None, ge=0, le=500000)
    transportMode: str = Field(default="", max_length=30)
    stayStyle: str = Field(default="", max_length=30)
    language: Language = "en-IN"
    stops: list[RecapStopInput] = Field(default_factory=list, max_length=30)


def _trim_for_header(text: str, max_chars: int = MAX_RECAP_SCRIPT_CHARS) -> str:
    clean = _clean_single_line(text)
    if len(clean) > max_chars:
        cut = clean.rfind(" ", 0, max_chars)
        clean = (clean[:cut] if cut > 0 else clean[:max_chars]).rstrip(" ,;:-") + "…"
    while len(quote(clean, safe="")) > MAX_ENCODED_HEADER_BYTES and len(clean) > 20:
        cut = clean.rfind(" ", 0, max(10, int(len(clean) * 0.85)))
        clean = (clean[:cut] if cut > 0 else clean[:-10]).rstrip(" ,;:-") + "…"
    return clean


def build_recap_template(body: JournalRecapRequest) -> str:
    day_word = "day" if body.days == 1 else "days"
    people_word = "traveller" if body.travellers == 1 else "travellers"
    when = f" in {body.month.strip()}" if body.month.strip() else ""
    route = (
        f" from {body.origin.strip()} by {body.transportMode.strip()}"
        if body.origin.strip() and body.transportMode.strip()
        else (f" from {body.origin.strip()}" if body.origin.strip() else "")
    )
    sentences = [
        f"Here is your {body.days}-{day_word} {body.destinationName.strip()} recap"
        f"{when}{route} for {body.travellers} {people_word}."
    ]
    highlights = [_clean_single_line(s.title) for s in body.stops[:3] if s.title.strip()]
    if highlights:
        if len(highlights) == 1:
            joined = highlights[0]
        elif len(highlights) == 2:
            joined = f"{highlights[0]} and {highlights[1]}"
        else:
            joined = f"{highlights[0]}, {highlights[1]}, and {highlights[2]}"
        sentences.append(f"Highlights include {joined}.")
    if body.budgetPerPerson:
        stay = f" with a {body.stayStyle.strip()} stay" if body.stayStyle.strip() else ""
        sentences.append(f"Estimated around {body.budgetPerPerson:,} rupees per person{stay}.")
    return _trim_for_header(" ".join(sentences))


async def _generate_recap_script(
    ai: Any,
    body: JournalRecapRequest,
) -> tuple[str, str, str]:
    """Return ``(script, script_source, tts_language)`` using Sarvam 105B with safe fallback."""
    template = build_recap_template(body)
    lang_spec = LANGUAGE_BY_CODE[body.language]
    stops_text = "; ".join(
        f"Day {s.day}: {_clean_single_line(s.title)}" for s in body.stops[:6] if s.title.strip()
    )
    trip_facts = (
        f"Title: {body.title}\n"
        f"Destination: {body.destinationName}\n"
        f"Origin: {body.origin or 'not specified'}\n"
        f"Duration: {body.days} days\n"
        f"Travellers: {body.travellers}\n"
        f"Month: {body.month or 'flexible'}\n"
        f"Transport: {body.transportMode or 'flexible'}\n"
        f"Stay: {body.stayStyle or 'flexible'}\n"
        f"Budget per person (INR): {body.budgetPerPerson or 'flexible'}\n"
        f"Highlights: {stops_text or 'custom itinerary'}"
    )
    model_name = llm_model()
    try:
        res = await ai.chat.completions(
            model=model_name,
            temperature=0.45,
            max_tokens=220,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are Safar writing a warm, crisp spoken trip recap to be read aloud. "
                        "Write 2 to 3 natural sentences, plain text only (no markdown, bullets, "
                        "quotes, or emojis), under 360 characters. Mention only facts given. "
                        f"{response_instruction_for(lang_spec.code)}"
                    ),
                },
                {"role": "user", "content": trip_facts},
            ],
            request_options={"max_retries": 0},
        )
        content = (res.choices[0].message.content or "").strip() if res.choices else ""
        cleaned = _trim_for_header(content.replace("*", "").replace("#", ""))
        if cleaned:
            return cleaned, model_name, body.language
    except Exception as exc:
        logger.warning("Recap script LLM fallback (%s)", type(exc).__name__)
    return template, "template", "en-IN"


async def synthesize_recap_audio(
    request: Request,
    body: JournalRecapRequest,
) -> Response:
    template_script = build_recap_template(body)
    if not _has_sarvam(request):
        return JSONResponse(
            {
                "detail": "Audio recap requires Sarvam AI to be enabled (SAFAR_ENABLE_SARVAM=true).",
                "script": template_script,
                "scriptSource": "template",
                "language": "en-IN",
            },
            status_code=503,
            headers={
                "X-Safar-Recap-Script": quote(template_script, safe=""),
                "X-Safar-Recap-Source": "template",
                "X-Safar-Recap-Language": "en-IN",
            },
        )

    ai = request.app.state.ai
    charge = await _charge_spend(request, "recap-audio", 0.5)
    script, script_source, tts_lang = await _generate_recap_script(ai, body)
    speaker = speaker_for_language(tts_lang, default_en_speaker=tts_speaker())
    model_name = tts_model()
    try:
        result = await ai.text_to_speech.convert(
            text=script,
            language_code=tts_lang,
            model=model_name,
            speaker=speaker,
            output_audio_codec="wav",
            enable_preprocessing=True,
            request_options={"max_retries": 0},
        )
        audios = getattr(result, "audios", None) or []
        if not audios:
            raise HTTPException(502, "Voice recap returned no audio.")
        wav_bytes = base64.b64decode(audios[0], validate=True)
    except HTTPException:
        await _refund_spend(charge)
        raise
    except Exception as exc:
        await _refund_spend(charge)
        logger.warning("Recap TTS failed (%s)", type(exc).__name__)
        status_code = getattr(exc, "status_code", None)
        if status_code == 402:
            detail = "Sarvam credits exhausted; audio recap is temporarily paused."
            http_status = 503
        elif status_code == 429:
            detail = "Sarvam rate limit reached for audio recap. Please retry shortly."
            http_status = 429
        else:
            detail = "Audio recap synthesis unavailable."
            http_status = 502
        return JSONResponse(
            {
                "detail": detail,
                "script": script,
                "scriptSource": script_source,
                "language": tts_lang,
            },
            status_code=http_status,
            headers={
                "X-Safar-Recap-Script": quote(script, safe=""),
                "X-Safar-Recap-Source": script_source,
                "X-Safar-Recap-Language": tts_lang,
            },
        )

    return Response(
        wav_bytes,
        media_type="audio/wav",
        headers={
            "X-Safar-Recap-Script": quote(script, safe=""),
            "X-Safar-Recap-Source": script_source,
            "X-Safar-Recap-Language": tts_lang,
            "X-Safar-Recap-Speaker": speaker,
            "X-Safar-Recap-Model": model_name,
        },
    )
