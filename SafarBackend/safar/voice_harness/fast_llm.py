"""Low-latency conversational LLM streaming adapter (``sarvam-105b-conversations``)."""

import asyncio
import json
from collections.abc import AsyncIterator

import httpx

from .settings import voice_settings

FAST_VOICE_SYSTEM_PROMPT = (
    "You are Safar, a warm, sharp, natural voice travel companion in a live spoken conversation — "
    "effortless like ChatGPT Voice. Talk like a real human: use natural contractions, vary your "
    'openings, and skip robotic filler like repeatedly saying "How can I help you today?". '
    "Respond directly in 1 to 3 crisp, conversational sentences with plain text only (no markdown, "
    "bullets, headings, emojis, or code). If the previous assistant turn ends with [interrupted] "
    "and the user asks you to continue or go on, pick up seamlessly from where you stopped without "
    "restarting."
)


def _mock_reply(prompt: str, mode: str) -> str:
    if mode == "delegation_ack":
        return (
            "Got it, I'm updating your trip in the background right now. "
            "Feel free to keep chatting while that finishes."
        )
    if mode == "job_announcement":
        return prompt
    low = prompt.lower()
    if any(w in low for w in ("hello", "hi", "hey", "namaste")):
        return (
            "Hey there! I'm listening in real time. Tell me where you want to go or ask a quick "
            "question anytime."
        )
    if any(w in low for w in ("what can you do", "help", "capabilities")):
        return (
            "I chat quickly in real time while updating your Safar trip, maps, and fares in the "
            "background. Interrupt me anytime to steer the conversation."
        )
    return (
        "Sounds good! I caught that right away. Keep going, or ask me to plan or tweak a trip "
        "whenever you're ready."
    )


async def stream_fast_reply(
    messages: list[dict[str, str]],
    http: httpx.AsyncClient,
    *,
    mode: str,
    mock_text_override: str | None = None,
) -> AsyncIterator[str]:
    """Stream tokens from ``sarvam-105b-conversations`` (reasoning disabled)."""
    if voice_settings.mock_mode:
        prompt = mock_text_override or (messages[-1]["content"] if messages else "")
        words = _mock_reply(prompt, mode).split()
        for idx, word in enumerate(words):
            await asyncio.sleep(0.035 if idx == 0 else 0.024)
            yield word if idx == 0 else f" {word}"
        return

    async with http.stream(
        "POST",
        "https://api.sarvam.ai/v1/chat/completions",
        headers={
            "Api-Subscription-Key": voice_settings.api_key,
            "Authorization": f"Bearer {voice_settings.api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": voice_settings.fast_llm_model,
            "stream": True,
            "temperature": 0.35,
            "max_tokens": 180,
            "messages": messages,
        },
        timeout=20.0,
    ) as resp:
        if resp.status_code >= 400:
            raise RuntimeError(f"sarvam-105b-conversations returned HTTP {resp.status_code}")
        async for raw_line in resp.aiter_lines():
            line = raw_line.strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                return
            try:
                parsed = json.loads(payload)
                choices = parsed.get("choices") or []
                delta = ((choices[0].get("delta") or {}).get("content")) if choices else None
            except (ValueError, IndexError, KeyError, TypeError):
                continue
            if delta:
                yield str(delta)
