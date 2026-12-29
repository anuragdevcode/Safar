"""Verification for all 10 Indian languages (+ English = 11 Sarvam languages)."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from safar.agent import parse
from safar.languages import (
    INDIAN_LANGUAGES,
    SUPPORTED_LANGUAGES,
    detect_language,
    response_instruction_for,
    speaker_for_language,
)
from safar.main import app
from safar.models import Preferences, Snapshot, Trip
from safar.voice_harness import VoiceHarnessSession


@pytest.mark.parametrize(
    ("code", "sample_text", "expected_script_code"),
    [
        ("hi-IN", "ऋषिकेश में तीन दिन की यात्रा", "hi-IN"),
        ("bn-IN", "ঋষিকেশ ভ্রমণ এবং আবহাওয়া", "bn-IN"),
        ("ta-IN", "ரிஷிகேஷ் பயணம் மற்றும் வானிலை", "ta-IN"),
        ("te-IN", "రిషికేష్ ప్రయాణం మరియు వాతావరణం", "te-IN"),
        ("gu-IN", "ઋષિકેશ પ્રવાસ અને હવામાન", "gu-IN"),
        ("kn-IN", "ರಿಷಿಕೇಶ್ ಪ್ರವಾಸ ಮತ್ತು ಹವಾಮಾನ", "kn-IN"),
        ("ml-IN", "ഋഷികേശ് യാത്രയും കാലാവസ്ഥയും", "ml-IN"),
        ("mr-IN", "पुणे प्रवास दोन दिवसांसाठी पाहिजे आहे", "mr-IN"),
        ("pa-IN", "ਰਿਸ਼ੀਕੇਸ਼ ਯਾਤਰਾ ਅਤੇ ਮੌਸਮ", "pa-IN"),
        ("od-IN", "ଋଷିକେଶ ଭ୍ରମଣ ଏବଂ ପାଣିପାଗ", "od-IN"),
    ],
)
def test_all_10_indian_languages_detect_speaker_and_instruction(
    code, sample_text, expected_script_code
):
    detected, is_hinglish = detect_language(sample_text)
    assert detected == expected_script_code
    assert is_hinglish is False

    speaker = speaker_for_language(code)
    assert speaker and "_" in speaker
    if code == "od-IN":
        assert "_or_" in speaker
    instruction = response_instruction_for(code)
    assert "script" in instruction.lower() or "devanagari" in instruction.lower()


def test_exact_10_indian_languages_plus_english():
    assert len(INDIAN_LANGUAGES) == 10
    assert len(SUPPORTED_LANGUAGES) == 11
    assert {lang.code for lang in INDIAN_LANGUAGES} == {
        "hi-IN",
        "bn-IN",
        "ta-IN",
        "te-IN",
        "gu-IN",
        "kn-IN",
        "ml-IN",
        "mr-IN",
        "pa-IN",
        "od-IN",
    }


@pytest.mark.parametrize(
    ("text", "expected_dest"),
    [
        ("ऋषिकेश बस", "rishikesh"),
        ("ঋষিকেশ বাস", "rishikesh"),
        ("ரிஷிகேஷ் பேருந்து", "rishikesh"),
        ("రిషికేష్ బస్సు", "rishikesh"),
        ("ઋષિકેશ બસ", "rishikesh"),
        ("ರಿಷಿಕೇಶ್ ಬಸ್", "rishikesh"),
        ("ഋഷികേശ് ബസ്", "rishikesh"),
        ("ਰਿਸ਼ੀਕੇਸ਼ ਬੱਸ", "rishikesh"),
        ("ଋଷିକେଶ ବସ୍", "rishikesh"),
    ],
)
def test_local_parser_handles_native_script_aliases(text, expected_dest):
    snap = Snapshot(sessionId="s", stateRevision=1, trip=Trip(id="t"))
    d = parse(text, snap)
    assert d.destinationId == expected_dest
    assert d.transportMode == "bus"


def test_api_languages_and_preferences_accept_all_11(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/lang.sqlite")
    monkeypatch.delenv("SAFAR_ENABLE_SARVAM", raising=False)
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "false")
    for lang in SUPPORTED_LANGUAGES:
        pref = Preferences(preferredLanguage=lang.code)  # type: ignore[arg-type]
        assert pref.preferredLanguage == lang.code
    with TestClient(app) as client:
        data = client.get("/api/languages").json()
        assert data["indianCount"] == 10
        assert data["totalCount"] == 11
        health = client.get("/health").json()
        assert len(health["languages"]) == 11


def test_voice_harness_switches_language_and_native_tts_speaker(monkeypatch):
    monkeypatch.setenv("VOICE_MOCK_MODE", "true")

    async def run():
        events: list[dict] = []

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        session = VoiceHarnessSession(send_json, send_binary)
        await session.init()
        await session.handle_client_message({"type": "set_language", "language": "od-IN"})
        snap = session.snapshot()
        assert snap["language"] == "od-IN"
        assert snap["ttsSpeaker"] == "rashmita_or_companion"

        # Hinglish routes to the dedicated female English-Hindi companion persona.
        assert speaker_for_language("hi-IN", is_hinglish=True) == "simran_enhi_companion"
        assert speaker_for_language("en-IN", is_hinglish=True) == "simran_enhi_companion"

        # Speaking Tamil auto-switches the session & native Bulbul v4 Flash speaker.
        await session.handle_final_utterance("ரிஷிகேஷ் பயணம் பற்றி சொல்லுங்கள்")
        snap2 = session.snapshot()
        assert snap2["language"] == "ta-IN"
        assert snap2["ttsSpeaker"] == "nila_ta_customer"
        await session.close()

    asyncio.run(run())


def test_single_hinglish_keyword_does_not_flip_language():
    assert detect_language("Plan a yatra to Rishikesh for 2 days", preferred="en-IN") == (
        "en-IN",
        False,
    )
    assert detect_language("hum char dost Rishikesh jaana chahte hain", preferred="en-IN") == (
        "hi-IN",
        True,
    )

