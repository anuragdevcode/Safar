"""Tests for Sarvam-deep journal translation, vision inspiration, and audio recap endpoints."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace
from urllib.parse import unquote

import httpx
import pytest
from fastapi.testclient import TestClient

from safar.auth import reset_rate_limits
from safar.main import app
from safar.sarvam_extras import MAX_IMAGE_BYTES

# Minimal valid image signatures for MIME & magic-byte verification.
JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x00IEND\xaeB`\x82"
)
WEBP_BYTES = (
    b"RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x000\x01\x00\x9d\x01*\x01\x00\x01\x00\x02\x004%"
)
FAKE_WAV_BYTES = b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00" + b"\x00" * 20


def _create_session(client: TestClient) -> str:
    res = client.post(
        "/api/sessions",
        json={"snapshot": {"sessionId": "pending", "stateRevision": 1, "trip": {"id": "t-ext"}}},
    )
    assert res.status_code == 200
    return res.json()["sessionId"]


def _base_env(tmp_path, monkeypatch, *, sarvam_on: bool = False):
    reset_rate_limits()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/extras.sqlite")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "false")
    if sarvam_on:
        monkeypatch.setenv("SAFAR_ENABLE_SARVAM", "true")
        monkeypatch.setenv("SARVAM_API_KEY", "test-sarvam-key")
    else:
        monkeypatch.delenv("SAFAR_ENABLE_SARVAM", raising=False)
        monkeypatch.delenv("SARVAM_API_KEY", raising=False)


class _StubCompletions:
    def __init__(self, reply: str | None = None, error: Exception | None = None):
        self.calls: list[dict] = []
        self._reply = reply
        self._error = error

    async def completions(self, **kwargs):
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self._reply or ""))]
        )


class _StubTts:
    def __init__(self, wav_bytes: bytes = FAKE_WAV_BYTES, error: Exception | None = None):
        self.calls: list[dict] = []
        self._wav = wav_bytes
        self._error = error

    async def convert(self, **kwargs):
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return SimpleNamespace(audios=[base64.b64encode(self._wav).decode("ascii")])


def _stub_ai(*, llm_reply: str = "", llm_error: Exception | None = None, tts_error=None):
    chat = _StubCompletions(reply=llm_reply, error=llm_error)
    tts = _StubTts(error=tts_error)
    return SimpleNamespace(chat=chat, text_to_speech=tts), chat, tts


# ---------------------------------------------------------------------------
# Auth enforcement
# ---------------------------------------------------------------------------


def test_new_endpoints_require_auth_when_auth_enabled(tmp_path, monkeypatch):
    reset_rate_limits()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/auth_extras.sqlite")
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("AUTH_ADMIN_EMAIL", "owner@safar.com")
    monkeypatch.setenv("AUTH_ADMIN_PASSWORD", "Owner@2026!")
    monkeypatch.delenv("SAFAR_ENABLE_SARVAM", raising=False)

    with TestClient(app) as client:
        assert (
            client.post(
                "/api/journal/translate",
                json={"targetLanguage": "hi-IN", "title": "Rishikesh"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/inspiration/analyze",
                json={
                    "filename": "rishikesh.jpg",
                    "mimeType": "image/jpeg",
                    "imageBase64": base64.b64encode(JPEG_BYTES).decode("ascii"),
                },
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/journal/recap-audio",
                json={"destinationName": "Rishikesh", "days": 2, "language": "en-IN"},
            ).status_code
            == 401
        )


# ---------------------------------------------------------------------------
# 1. POST /api/journal/translate
# ---------------------------------------------------------------------------


def test_translate_offline_returns_503_and_passthrough_for_same_language(tmp_path, monkeypatch):
    _base_env(tmp_path, monkeypatch, sarvam_on=False)
    with TestClient(app) as client:
        _create_session(client)

        # Same language returns honest passthrough with zero API calls.
        same = client.post(
            "/api/journal/translate",
            json={
                "targetLanguage": "en-IN",
                "sourceLanguage": "en-IN",
                "title": "Rishikesh Weekend",
                "stops": [{"id": "s1", "title": "Triveni Ghat", "note": "Evening aarti."}],
                "packing": [{"id": "p1", "label": "Warm fleece"}],
            },
        )
        assert same.status_code == 200
        body = same.json()
        assert body["provider"] == "passthrough"
        assert body["model"] == "passthrough"
        assert body["apiCalls"] == 0
        assert body["title"] == "Rishikesh Weekend"

        # Non-identical target when offline MUST return 503 (never fake translations).
        for lang in ("hi-IN", "od-IN"):
            off = client.post(
                "/api/journal/translate",
                json={"targetLanguage": lang, "title": "Rishikesh Weekend"},
            )
            assert off.status_code == 503


def test_translate_sarvam_batch_odia_and_delimiter_fallback(tmp_path, monkeypatch):
    _base_env(tmp_path, monkeypatch, sarvam_on=True)
    seen_requests: list[dict] = []
    call_mode = {"collapse_once": True}

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.sarvam.ai/translate"
        assert request.headers.get("api-subscription-key") == "test-sarvam-key"
        payload = json.loads(request.content.decode())
        seen_requests.append(payload)
        assert payload["model"] == "mayura:v1"
        assert payload["target_language_code"] == "od-IN"
        assert len(payload["input"]) <= 1000
        lines = payload["input"].splitlines()
        if len(lines) > 1 and call_mode["collapse_once"]:
            # Simulate model collapsing newline delimiter to trigger safe per-item retry.
            call_mode["collapse_once"] = False
            return httpx.Response(
                200,
                json={
                    "request_id": "req-1",
                    "translated_text": " | ".join(lines),
                    "source_language_code": "en-IN",
                },
            )
        translated = "\n".join(f"OD:{line}" for line in lines)
        return httpx.Response(
            200,
            json={
                "request_id": "req-ok",
                "translated_text": translated,
                "source_language_code": "en-IN",
            },
        )

    with TestClient(app) as client:
        _create_session(client)
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        res = client.post(
            "/api/journal/translate",
            json={
                "targetLanguage": "od-IN",
                "sourceLanguage": "en-IN",
                "mode": "modern-colloquial",
                "title": "Rishikesh Weekend",
                "stops": [
                    {"id": "s1", "title": "Triveni Ghat", "note": "Arrive before sunset."},
                    {"id": "s2", "title": "Beatles Ashram", "note": ""},
                ],
                "packing": [{"id": "p1", "label": "Warm fleece"}],
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["provider"] == "sarvam"
        assert data["model"] == "mayura:v1"
        assert data["targetLanguage"] == "od-IN"
        assert data["title"] == "OD:Rishikesh Weekend"
        assert data["stops"] == [
            {"id": "s1", "title": "OD:Triveni Ghat", "note": "OD:Arrive before sunset."},
            {"id": "s2", "title": "OD:Beatles Ashram", "note": ""},
        ]
        assert data["packing"] == [{"id": "p1", "label": "OD:Warm fleece"}]
        # 1 collapsed batch call + 5 per-item retry calls = 6 total calls.
        assert data["apiCalls"] == 6
        assert len(seen_requests) == 6


@pytest.mark.parametrize(
    ("upstream_status", "expected_status"), [(402, 503), (429, 429), (403, 502)]
)
def test_translate_upstream_error_mapping_without_retry(
    tmp_path, monkeypatch, upstream_status, expected_status
):
    _base_env(tmp_path, monkeypatch, sarvam_on=True)
    attempts = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        return httpx.Response(upstream_status, json={"detail": "error"})

    with TestClient(app) as client:
        _create_session(client)
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        res = client.post(
            "/api/journal/translate",
            json={"targetLanguage": "hi-IN", "title": "Jaipur"},
        )
        assert res.status_code == expected_status
        assert attempts["count"] == 1  # Never retry 402/429/403.


def test_translate_validation_rejects_empty_and_bad_language(tmp_path, monkeypatch):
    _base_env(tmp_path, monkeypatch, sarvam_on=False)
    with TestClient(app) as client:
        _create_session(client)
        assert (
            client.post("/api/journal/translate", json={"targetLanguage": "hi-IN"}).status_code
            == 422
        )
        assert (
            client.post(
                "/api/journal/translate",
                json={"targetLanguage": "or-IN", "title": "Puri"},
            ).status_code
            == 422
        )


# ---------------------------------------------------------------------------
# 2. POST /api/inspiration/analyze
# ---------------------------------------------------------------------------


def test_inspiration_validation_mime_magic_and_size_bounds(tmp_path, monkeypatch):
    _base_env(tmp_path, monkeypatch, sarvam_on=False)
    with TestClient(app) as client:
        _create_session(client)

        # Fake JPEG bytes rejected.
        bad_magic = client.post(
            "/api/inspiration/analyze",
            json={
                "filename": "fake.jpg",
                "mimeType": "image/jpeg",
                "imageBase64": base64.b64encode(b"not actually a jpeg file").decode("ascii"),
            },
        )
        assert bad_magic.status_code == 400

        # Conflicting data URI MIME vs mimeType rejected.
        conflict = client.post(
            "/api/inspiration/analyze",
            json={
                "filename": "test.png",
                "mimeType": "image/jpeg",
                "imageBase64": f"data:image/png;base64,{base64.b64encode(PNG_BYTES).decode('ascii')}",
            },
        )
        assert conflict.status_code == 400

        # Disallowed GIF rejected.
        gif = client.post(
            "/api/inspiration/analyze",
            json={
                "filename": "anim.gif",
                "imageBase64": "data:image/gif;base64,R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw==",
            },
        )
        assert gif.status_code == 400

        # Image strictly larger than 512 KiB passes bounds middleware on /api/inspiration/analyze!
        medium_png = PNG_BYTES + (b"\x00" * (700 * 1024))
        ok_medium = client.post(
            "/api/inspiration/analyze",
            json={
                "filename": "landour-cabin.png",
                "mimeType": "image/png",
                "imageBase64": base64.b64encode(medium_png).decode("ascii"),
            },
        )
        assert ok_medium.status_code == 200
        assert ok_medium.json()["destinationId"] == "landour"

        # Other /api/ routes still enforce 512 KiB cap.
        oversized_other = client.post(
            "/api/journal/translate",
            json={"targetLanguage": "hi-IN", "title": "A" * (600 * 1024)},
        )
        assert oversized_other.status_code == 413

        # Decoded image > 4 MiB rejected with 413.
        too_big = PNG_BYTES + (b"\x00" * MAX_IMAGE_BYTES)
        over = client.post(
            "/api/inspiration/analyze",
            json={
                "filename": "huge.png",
                "mimeType": "image/png",
                "imageBase64": base64.b64encode(too_big).decode("ascii"),
            },
        )
        assert over.status_code == 413


def test_inspiration_offline_honest_filename_fallback(tmp_path, monkeypatch):
    _base_env(tmp_path, monkeypatch, sarvam_on=False)
    with TestClient(app) as client:
        _create_session(client)

        matched = client.post(
            "/api/inspiration/analyze",
            json={
                "filename": "../../rishikesh-sunset.webp",
                "imageBase64": f"data:image/webp;base64,{base64.b64encode(WEBP_BYTES).decode('ascii')}",
            },
        )
        assert matched.status_code == 200
        m = matched.json()
        assert m["mode"] == "filename_fallback"
        assert m["status"] == "offline_fallback"
        assert m["visionAvailable"] is False
        assert m["model"] is None
        assert m["destinationId"] == "rishikesh"
        assert m["visibleText"] == ""
        assert m["clues"] == []

        unknown = client.post(
            "/api/inspiration/analyze",
            json={
                "filename": "IMG_9821.jpg",
                "mimeType": "image/jpeg",
                "imageBase64": base64.b64encode(JPEG_BYTES).decode("ascii"),
            },
        )
        assert unknown.status_code == 200
        u = unknown.json()
        assert u["destinationId"] is None
        assert u["confidence"] == "none"
        assert u["filenameHint"] is None


def test_inspiration_sarvam_vision_and_hallucination_guard(tmp_path, monkeypatch):
    _base_env(tmp_path, monkeypatch, sarvam_on=True)
    captured: list[dict] = []
    mode = {"reply": "valid"}

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.sarvam.ai/v2/chat/completions"
        assert request.headers.get("api-subscription-key") == "test-sarvam-key"
        body = json.loads(request.content.decode())
        captured.append(body)
        assert body["model"] == "gemma4"
        content_parts = body["messages"][1]["content"]
        assert content_parts[1]["image_url"]["url"].startswith("data:image/png;base64,")

        if mode["reply"] == "valid":
            reply_json = {
                "destinationGuess": "Jaipur, Rajasthan",
                "destinationId": "jaipur",
                "confidence": "high",
                "visibleText": "Hawa Mahal",
                "clues": ["Honeycomb pink sandstone facade"],
                "moodTags": ["heritage", "warm"],
                "summary": "Iconic pink sandstone facade of Hawa Mahal in Jaipur.",
            }
            text = f"```json\n{json.dumps(reply_json)}\n```"
            return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})
        if mode["reply"] == "unknown_id":
            reply_json = {
                "destinationGuess": "Alleppey, Kerala",
                "destinationId": "alleppey",
                "confidence": "high",
                "visibleText": "",
                "clues": ["Houseboat on backwaters"],
                "moodTags": ["calm"],
                "summary": "Kerala backwaters houseboat scene.",
            }
            return httpx.Response(
                200, json={"choices": [{"message": {"content": json.dumps(reply_json)}}]}
            )
        return httpx.Response(402, json={"detail": "credits exhausted"})

    with TestClient(app) as client:
        _create_session(client)
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

        ok = client.post(
            "/api/inspiration/analyze",
            json={
                "filename": "IMG_001.png",
                "mimeType": "image/png",
                "imageBase64": base64.b64encode(PNG_BYTES).decode("ascii"),
            },
        )
        assert ok.status_code == 200
        d = ok.json()
        assert d["mode"] == "sarvam_vision"
        assert d["status"] == "analyzed"
        assert d["visionAvailable"] is True
        assert d["model"] == "gemma4"
        assert d["destinationId"] == "jaipur"
        assert d["destinationName"] == "Jaipur"
        assert d["visibleText"] == "Hawa Mahal"
        assert d["clues"] == ["Honeycomb pink sandstone facade"]

        # Model destinationId outside Safar catalog is sanitized to None.
        mode["reply"] = "unknown_id"
        guard = client.post(
            "/api/inspiration/analyze",
            json={
                "filename": "IMG_002.png",
                "mimeType": "image/png",
                "imageBase64": base64.b64encode(PNG_BYTES).decode("ascii"),
            },
        )
        assert guard.status_code == 200
        g = guard.json()
        assert g["destinationId"] is None
        assert g["destinationName"] is None
        assert g["destinationGuess"] == "Alleppey, Kerala"

        # HTTP 402 falls back honestly to filename hint without fabricating vision output.
        mode["reply"] = "error"
        fb = client.post(
            "/api/inspiration/analyze",
            json={
                "filename": "udaipur-lake.png",
                "mimeType": "image/png",
                "imageBase64": base64.b64encode(PNG_BYTES).decode("ascii"),
            },
        )
        assert fb.status_code == 200
        f = fb.json()
        assert f["mode"] == "filename_fallback"
        assert f["status"] == "unavailable_fallback"
        assert f["destinationId"] == "udaipur"
        assert f["visibleText"] == ""
        assert "402" in f["message"]

        # Confirm no image file written to tmp_path.
        assert not list(tmp_path.glob("*.png"))


# ---------------------------------------------------------------------------
# 3. POST /api/journal/recap-audio
# ---------------------------------------------------------------------------


def test_recap_audio_offline_returns_503_with_script_header(tmp_path, monkeypatch):
    _base_env(tmp_path, monkeypatch, sarvam_on=False)
    with TestClient(app) as client:
        _create_session(client)
        res = client.post(
            "/api/journal/recap-audio",
            json={
                "title": "Rishikesh Reset",
                "destinationName": "Rishikesh",
                "origin": "Delhi",
                "days": 3,
                "travellers": 2,
                "month": "February",
                "budgetPerPerson": 5200,
                "transportMode": "train",
                "stayStyle": "hostel",
                "language": "hi-IN",
                "stops": [{"day": 1, "title": "Triveni Ghat Aarti"}],
            },
        )
        assert res.status_code == 503
        data = res.json()
        assert "Rishikesh" in data["script"]
        assert data["scriptSource"] == "template"
        assert unquote(res.headers["x-safar-recap-script"]) == data["script"]
        assert res.headers["x-safar-recap-source"] == "template"


def test_recap_audio_live_odia_bulbul_v4_flash_and_cors_expose(tmp_path, monkeypatch):
    _base_env(tmp_path, monkeypatch, sarvam_on=True)
    odia_script = "ଆପଣଙ୍କର ଦୁଇ ଦିନର ଋଷିକେଶ ଯାତ୍ରା ପ୍ରସ୍ତୁତ ଅଛି। ତ୍ରିବେଣୀ ଘାଟ ଆରତୀ ଦେଖନ୍ତୁ।"
    ai_stub, chat_stub, tts_stub = _stub_ai(llm_reply=odia_script)

    with TestClient(app) as client:
        _create_session(client)
        app.state.ai = ai_stub
        res = client.post(
            "/api/journal/recap-audio",
            headers={"Origin": "http://localhost:5173"},
            json={
                "title": "Rishikesh",
                "destinationName": "Rishikesh",
                "days": 2,
                "travellers": 2,
                "language": "od-IN",
                "stops": [{"day": 1, "title": "Triveni Ghat"}],
            },
        )
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("audio/wav")
        assert res.content == FAKE_WAV_BYTES
        assert unquote(res.headers["x-safar-recap-script"]) == odia_script
        assert res.headers["x-safar-recap-language"] == "od-IN"
        assert res.headers["x-safar-recap-speaker"] == "rashmita_or_companion"
        assert res.headers["x-safar-recap-model"] == "bulbul:v4-flash"
        assert (
            "x-safar-recap-script" in res.headers.get("access-control-expose-headers", "").lower()
        )

        assert len(chat_stub.calls) == 1
        assert len(tts_stub.calls) == 1
        assert tts_stub.calls[0]["model"] == "bulbul:v4-flash"
        assert tts_stub.calls[0]["speaker"] == "rashmita_or_companion"
        assert tts_stub.calls[0]["enable_preprocessing"] is True
        assert tts_stub.calls[0]["language_code"] == "od-IN"


def test_recap_audio_llm_failure_falls_back_to_english_template(tmp_path, monkeypatch):
    _base_env(tmp_path, monkeypatch, sarvam_on=True)
    ai_stub, _chat_stub, tts_stub = _stub_ai(llm_error=RuntimeError("boom"))

    with TestClient(app) as client:
        _create_session(client)
        app.state.ai = ai_stub
        res = client.post(
            "/api/journal/recap-audio",
            json={
                "destinationName": "Jaipur",
                "days": 2,
                "travellers": 3,
                "language": "ta-IN",
                "stops": [{"day": 1, "title": "Hawa Mahal"}],
            },
        )
        assert res.status_code == 200
        assert res.headers["x-safar-recap-source"] == "template"
        assert res.headers["x-safar-recap-language"] == "en-IN"
        assert tts_stub.calls[0]["language_code"] == "en-IN"
        assert "Jaipur" in unquote(res.headers["x-safar-recap-script"])


def test_translate_hindi_infers_en_source_and_retries_hinglish_output(tmp_path, monkeypatch):
    _base_env(tmp_path, monkeypatch, sarvam_on=True)
    seen_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode())
        seen_payloads.append(payload)
        if payload["model"] == "mayura:v1":
            return httpx.Response(
                200,
                json={
                    "translated_text": "Rishikesh में three days और drop bags रखिए",
                    "source_language_code": "en-IN",
                },
            )
        assert payload["model"] == "sarvam-translate:v1"
        assert payload["mode"] == "formal"
        return httpx.Response(
            200,
            json={
                "translated_text": "ऋषिकेश में तीन दिन और बैग रखिए",
                "source_language_code": "en-IN",
            },
        )

    with TestClient(app) as client:
        _create_session(client)
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        res = client.post(
            "/api/journal/translate",
            json={
                "targetLanguage": "hi-IN",
                "sourceLanguage": "auto",
                "mode": "modern-colloquial",
                "title": "Three days in Rishikesh and drop bags",
            },
        )
    assert res.status_code == 200
    data = res.json()
    assert seen_payloads[0]["source_language_code"] == "auto"
    assert seen_payloads[0]["mode"] == "formal"
    assert seen_payloads[0]["enable_preprocessing"] is True
    assert seen_payloads[1]["source_language_code"] == "en-IN"
    assert seen_payloads[1]["model"] == "sarvam-translate:v1"
    assert seen_payloads[1]["mode"] == "formal"
    assert data["title"] == "ऋषिकेश में तीन दिन और बैग रखिए"
    assert data["model"] == "sarvam-translate:v1"
    assert data["sarvamTrace"]["fallback"] is True
    assert data["apiCalls"] == 2


def test_extras_and_speak_enforce_spend_guard(tmp_path, monkeypatch):
    from safar import spend_guard

    _base_env(tmp_path, monkeypatch, sarvam_on=True)
    monkeypatch.setenv("SARVAM_SPEND_DB", str(tmp_path / "spend.sqlite"))
    monkeypatch.setenv("SARVAM_DAILY_BUDGET_INR", "0.1")
    spend_guard.reset_default_guard()
    try:
        with TestClient(app) as client:
            sid = _create_session(client)
            assert (
                client.post(
                    "/api/voice/speak",
                    headers={"X-Safar-Session": sid},
                    json={"text": "Hello", "language": "en-IN"},
                ).status_code
                == 429
            )
            assert (
                client.post(
                    "/api/journal/translate",
                    json={"targetLanguage": "hi-IN", "title": "Jaipur"},
                ).status_code
                == 429
            )
            assert (
                client.post(
                    "/api/inspiration/analyze",
                    json={
                        "filename": "jaipur.png",
                        "mimeType": "image/png",
                        "imageBase64": base64.b64encode(PNG_BYTES).decode("ascii"),
                    },
                ).status_code
                == 429
            )
            assert (
                client.post(
                    "/api/journal/recap-audio",
                    json={"destinationName": "Jaipur", "days": 2, "language": "en-IN"},
                ).status_code
                == 429
            )
    finally:
        spend_guard.reset_default_guard()


