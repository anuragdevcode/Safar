"""Runtime configuration and Sarvam model IDs loaded from SafarBackend/.env."""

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
    "SARVAM_TTS_SPEAKER": "simran_en_customer",
    "SARVAM_STT_LANGUAGE": "unknown",
    "SARVAM_STT_MODE": "codemix",
}


def setting(name: str) -> str:
    return os.getenv(name, "").strip() or DEFAULTS[name]


def sarvam_enabled() -> bool:
    return os.getenv("SAFAR_ENABLE_SARVAM", "").strip().lower() in ("1", "true", "yes")


def sarvam_ready() -> bool:
    """Sarvam is active only when explicitly enabled and a key is present."""
    return sarvam_enabled() and bool(os.getenv("SARVAM_API_KEY", "").strip())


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


def sarvam_models() -> dict[str, str]:
    return {
        "stt": stt_model(),
        "llm": llm_model(),
        "tts": tts_model(),
    }
