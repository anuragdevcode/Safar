"""Runtime configuration, Sarvam model IDs, and service-key readiness flags."""

import os
from pathlib import Path

from dotenv import load_dotenv

from .models import ROOT

load_dotenv(ROOT / ".env")

# Dedicated agent, voice harness, and auth package layouts.
AGENT_DIR = Path(__file__).resolve().parent / "agent"
AGENT_PACKAGE = "safar.agent"
AGENT_MCP_MODULE = f"{AGENT_PACKAGE}.research"
VOICE_HARNESS_DIR = Path(__file__).resolve().parent / "voice_harness"
VOICE_HARNESS_PACKAGE = "safar.voice_harness"
AUTH_DIR = Path(__file__).resolve().parent / "auth"
AUTH_PACKAGE = "safar.auth"

DEFAULTS = {
    # Saaras v4: Hindi, English and Hinglish speech-to-text.
    "SARVAM_STT_MODEL": "saaras:v4",
    # Sarvam 105B conversations (low-latency voice/chat variant).
    # Set to sarvam-105b if you want the full 128K reasoning variant.
    "SARVAM_LLM_MODEL": "sarvam-105b-conversations",
    # Bulbul v4 Flash: fast, natural conversational text-to-speech.
    "SARVAM_TTS_MODEL": "bulbul:v4-flash",
    "SARVAM_TTS_SPEAKER": "aparna_en_companion",
    "SARVAM_STT_LANGUAGE": "unknown",
    "SARVAM_STT_MODE": "codemix",
    # Token Factory multimodal model for inspiration photo analysis.
    "SARVAM_VISION_MODEL": "gemma4",
    # Extended Sarvam 11-product settings (Dictate, Document AI, Cowork, Samvaad Voice Agents).
    "SARVAM_DICTATE_MODEL": "dictate-v1",
    "SARVAM_DOC_AI_MODEL": "sarvam-vision-v1",
    "SARVAM_MANAGED_AGENTS_URL": "https://chat.sarvamclaw.sarvam.ai",
    "SARVAM_COWORK_AGENT_ID": "",
    "SARVAM_VOICE_AGENT_API_KEY": "",
    "SARVAM_VOICE_AGENT_ORG_ID": "",
    "SARVAM_VOICE_AGENT_WORKSPACE_ID": "",
    "SARVAM_VOICE_AGENT_APP_ID": "",
}


def setting(name: str) -> str:
    return os.getenv(name, "").strip() or DEFAULTS[name]


def _has_env(name: str) -> bool:
    return bool(os.getenv(name, "").strip())


def sarvam_enabled() -> bool:
    return os.getenv("SAFAR_ENABLE_SARVAM", "").strip().lower() in ("1", "true", "yes")


def sarvam_ready() -> bool:
    """Sarvam is active only when explicitly enabled and a key is present."""
    return sarvam_enabled() and _has_env("SARVAM_API_KEY")


def live_research_enabled() -> bool:
    return os.getenv("SAFAR_LIVE_RESEARCH", "true").strip().lower() in ("1", "true", "yes")


def voice_agents_ready() -> bool:
    """Samvaad Voice Agents is live only when all four workspace identifiers are set."""
    return all(
        _has_env(k)
        for k in (
            "SARVAM_VOICE_AGENT_API_KEY",
            "SARVAM_VOICE_AGENT_ORG_ID",
            "SARVAM_VOICE_AGENT_WORKSPACE_ID",
            "SARVAM_VOICE_AGENT_APP_ID",
        )
    )


def demo_guest_enabled() -> bool:
    """One-click isolated Guest / Demo Sandbox defaults to enabled unless explicitly turned off."""
    raw = os.getenv("DEMO_GUEST_ENABLED", "").strip().lower()
    if not raw:
        return True
    return raw in ("1", "true", "yes", "on")


def guest_daily_limit() -> int:
    raw = os.getenv("GUEST_DAILY_LIMIT", "").strip()
    try:
        return max(1, int(raw)) if raw else 30
    except ValueError:
        return 30


def daily_budget_inr() -> float:
    raw = os.getenv("SARVAM_DAILY_BUDGET_INR", "").strip()
    try:
        return max(0.0, float(raw)) if raw else 40.0
    except ValueError:
        return 40.0


def is_duffel_sandbox() -> bool:
    key = os.getenv("DUFFEL_API_KEY", "").strip().lower()
    return key.startswith("duffel_test_")


def is_liteapi_sandbox() -> bool:
    if os.getenv("LITEAPI_SANDBOX", "").strip().lower() in ("1", "true", "yes"):
        return True
    key = os.getenv("LITEAPI_API_KEY", "").strip().lower()
    return key.startswith("sand_")


def service_config_status() -> dict[str, bool]:
    """Boolean-only configuration flags for travel services (never exposes secret values)."""
    return {
        "liveResearch": live_research_enabled(),
        "sarvam": sarvam_ready(),
        "voiceAgents": voice_agents_ready(),
        "duffel": _has_env("DUFFEL_API_KEY"),
        "duffelSandbox": _has_env("DUFFEL_API_KEY") and is_duffel_sandbox(),
        "serpapi": _has_env("SERPAPI_API_KEY"),
        "liteapi": _has_env("LITEAPI_API_KEY"),
        "liteapiSandbox": _has_env("LITEAPI_API_KEY") and is_liteapi_sandbox(),
        "unsplash": _has_env("UNSPLASH_ACCESS_KEY"),
        "pexels": _has_env("PEXELS_API_KEY"),
        "irctcApi": all(
            _has_env(k) for k in ("RAPIDAPI_IRCTC_KEY", "RAPIDAPI_IRCTC_HOST", "RAPIDAPI_IRCTC_URL")
        ),
        "busApi": _has_env("BUS_API_URL") and _has_env("BUS_API_KEY"),
    }


def stt_model() -> str:
    return setting("SARVAM_STT_MODEL")


def llm_model() -> str:
    return setting("SARVAM_LLM_MODEL")


def tts_model() -> str:
    return setting("SARVAM_TTS_MODEL")


def tts_speaker() -> str:
    return setting("SARVAM_TTS_SPEAKER")


def stt_language() -> str:
    return setting("SARVAM_STT_LANGUAGE")


def stt_mode() -> str:
    return setting("SARVAM_STT_MODE")


def vision_model() -> str:
    return setting("SARVAM_VISION_MODEL")


def dictate_model() -> str:
    return setting("SARVAM_DICTATE_MODEL")


def doc_ai_model() -> str:
    return setting("SARVAM_DOC_AI_MODEL")


def managed_agents_url() -> str:
    return setting("SARVAM_MANAGED_AGENTS_URL").rstrip("/")


def cowork_agent_id() -> str:
    return setting("SARVAM_COWORK_AGENT_ID")


def sarvam_models() -> dict[str, str]:
    return {
        "stt": stt_model(),
        "llm": llm_model(),
        "tts": tts_model(),
    }
