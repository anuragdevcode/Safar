"""Dynamic, tone-matched active-listening backchannel generation."""

import json
import re
from typing import Any

import httpx

from ..languages import response_instruction_for
from .settings import VALID_BACKCHANNEL_TONES, voice_settings

_STRIP_RE = re.compile(r'[*_`#"]')


async def generate_backchannel(
    utterance_so_far: str,
    http: httpx.AsyncClient,
    *,
    language_code: str = "en-IN",
    is_hinglish: bool = False,
    state_context: dict[str, Any] | None = None,
) -> tuple[str, str] | None:
    """Return ``(text, tone)`` for a 1-5 word human-like active-listening reaction."""
    clean = utterance_so_far.strip()
    if not clean or len(clean.split()) < 4:
        return None

    if voice_settings.mock_mode:
        low = clean.lower()
        if any(k in low for k in ("sorry", "stress", "tired", "hard", "problem", "stuck", "worry")):
            return ("Oh, I hear you.", "empathetic")
        if any(k in low for k in ("amazing", "awesome", "love", "excited", "great", "fun", "wow")):
            return ("Oh nice, keep going!", "excited")
        if any(k in low for k in ("why", "wonder", "how", "maybe", "think", "or ")):
            return ("Hmm, good point.", "curious")
        return ("Okay, got it.", "warm")

    resp = await http.post(
        "https://api.sarvam.ai/v1/chat/completions",
        headers={
            "Api-Subscription-Key": voice_settings.api_key,
            "Authorization": f"Bearer {voice_settings.api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": voice_settings.fast_llm_model,
            "stream": False,
            "temperature": 0.65,
            "max_tokens": 45,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a warm human listener hearing someone speak a long thought while "
                        "planning a trip. Generate ONE tiny natural active-listening reaction "
                        "(1 to 5 words max) that matches BOTH what they just mentioned AND their "
                        "emotional tone, without interrupting or asking a question or answering yet. "
                        "React specifically to their topic; do NOT copy examples verbatim. "
                        + (
                            f"Active trip context: destination={state_context.get('destination') or 'undecided'}, "
                            f"view={state_context.get('view') or 'explore'}. "
                            if state_context
                            else ""
                        )
                        + response_instruction_for(language_code, is_hinglish=is_hinglish)
                        + ' Output JSON only: {"text": "...", '
                        '"tone": "warm"|"curious"|"empathetic"|"excited"|"thoughtful"|"calm"}'
                    ),
                },
                {"role": "user", "content": clean[-400:]},
            ],
        },
        timeout=5.0,
    )
    if resp.status_code >= 400:
        return None
    choices = resp.json().get("choices") or []
    raw = str((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None
    text = _STRIP_RE.sub("", str(parsed.get("text") or "")).strip()
    if not text or len(text.split()) > 7:
        return None
    tone = str(parsed.get("tone") or "warm").strip().lower()
    return (text, tone if tone in VALID_BACKCHANNEL_TONES else "warm")
