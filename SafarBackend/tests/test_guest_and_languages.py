"""Tests for Guest Demo Sandbox, 10-language hardening, Sarvam 11-product config, and /api/health."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from safar import config
from safar.agent.language import deep_llm_model
from safar.auth import reset_rate_limits
from safar.auth.router import is_admin
from safar.languages import (
    SUPPORTED_LANGUAGES,
    dictate_lang_code,
    doc_ai_lang_code,
    dubbing_lang_code,
    same_numbers,
    stt_realtime_lang_code,
    translate_lang_code,
    tts_lang_code,
    uses_own_script,
)
from safar.main import app
from safar.sarvam_extras import detect_text_language_lid
from safar.voice_harness import VoiceHarnessSession, warm_delegation_ack_cache
from safar.voice_harness.asr import StreamingAsrAdapter
from safar.voice_harness.settings import DELEGATION_ACK_BY_LANG


@pytest.fixture(autouse=True)
def _reset_env(tmp_path, monkeypatch):
    reset_rate_limits()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/guest_lang.sqlite")
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("AUTH_ADMIN_EMAIL", "owner@safar.com")
    monkeypatch.setenv("AUTH_ADMIN_PASSWORD", "Owner@2026!")
    monkeypatch.setenv("AUTH_OWNER_NAME", "Owner")
    monkeypatch.delenv("DEMO_GUEST_ENABLED", raising=False)
    monkeypatch.delenv("GUEST_DAILY_LIMIT", raising=False)
    monkeypatch.delenv("SARVAM_DAILY_BUDGET_INR", raising=False)
    monkeypatch.delenv("SAFAR_ENABLE_SARVAM", raising=False)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    for name in (
        "SARVAM_VOICE_AGENT_API_KEY",
        "SARVAM_VOICE_AGENT_ORG_ID",
        "SARVAM_VOICE_AGENT_WORKSPACE_ID",
        "SARVAM_VOICE_AGENT_APP_ID",
        "VOICE_DEEP_LLM_MODEL",
        "VOICE_ASR_LANGUAGE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "false")


# ---------------------------------------------------------------------------
# 1. Config helpers & Voice Agents readiness
# ---------------------------------------------------------------------------


def test_extended_config_defaults_and_voice_agents_ready(monkeypatch):
    assert config.dictate_model() == "dictate-v1"
    assert config.doc_ai_model() == "sarvam-vision-v1"
    assert config.managed_agents_url() == "https://chat.sarvamclaw.sarvam.ai"
    assert config.cowork_agent_id() == ""
    assert config.demo_guest_enabled() is True
    assert config.guest_daily_limit() == 30
    assert config.daily_budget_inr() == 40.0
    assert config.voice_agents_ready() is False

    monkeypatch.setenv("DEMO_GUEST_ENABLED", "false")
    assert config.demo_guest_enabled() is False
    monkeypatch.setenv("DEMO_GUEST_ENABLED", "true")
    assert config.demo_guest_enabled() is True
    monkeypatch.setenv("GUEST_DAILY_LIMIT", "15")
    assert config.guest_daily_limit() == 15
    monkeypatch.setenv("SARVAM_DAILY_BUDGET_INR", "25.5")
    assert config.daily_budget_inr() == 25.5

    # All 4 Voice Agent vars must be non-empty before reporting ready.
    vars_list = [
        "SARVAM_VOICE_AGENT_API_KEY",
        "SARVAM_VOICE_AGENT_ORG_ID",
        "SARVAM_VOICE_AGENT_WORKSPACE_ID",
        "SARVAM_VOICE_AGENT_APP_ID",
    ]
    for i, var in enumerate(vars_list):
        monkeypatch.setenv(var, f"val_{i}")
        assert config.voice_agents_ready() is (i == len(vars_list) - 1)


def test_voice_deep_llm_model_is_honored(monkeypatch):
    monkeypatch.setenv("SARVAM_LLM_MODEL", "sarvam-105b-conversations")
    assert deep_llm_model() == "sarvam-105b-conversations"
    monkeypatch.setenv("VOICE_DEEP_LLM_MODEL", "sarvam-105b")
    assert deep_llm_model() == "sarvam-105b"


# ---------------------------------------------------------------------------
# 2. One-click Guest / Demo Sandbox & admin guards
# ---------------------------------------------------------------------------


def test_guest_sandbox_lifecycle_isolation_and_admin_rejection():
    with TestClient(app) as client:
        for status_path in ("/api/auth/me", "/api/auth/status"):
            status = client.get(status_path)
            assert status.status_code == 200
            payload = status.json()
            assert payload["demoGuestEnabled"] is True
            assert payload["authenticated"] is False

        # One-click guest login over simulated HTTPS sets HttpOnly + SameSite=Strict + Secure cookie.
        g_https = client.post(
            "/api/auth/guest",
            headers={"x-forwarded-proto": "https"},
        )
        assert g_https.status_code == 200
        cookie_hdr = g_https.headers.get("set-cookie", "").lower()
        assert "httponly" in cookie_hdr
        assert "samesite=strict" in cookie_hdr
        assert "secure" in cookie_hdr

    # Separate guest clients get isolated user IDs and isolated workspaces.
    with TestClient(app) as guest_a, TestClient(app) as guest_b:
        ra = guest_a.post("/api/auth/guest")
        assert ra.status_code == 200
        ua = ra.json()["user"]
        assert ua["role"] == "guest"
        assert ua["isGuest"] is True
        assert ua["email"].startswith("guest-") and ua["email"].endswith("@demo.safar.local")
        assert ra.json()["isGuest"] is True
        assert is_admin(ua) is False

        # Re-posting /api/auth/guest with existing cookie reuses the exact same guest row.
        ra_again = guest_a.post("/api/auth/guest")
        assert ra_again.status_code == 200
        assert ra_again.json()["user"]["id"] == ua["id"]

        # Guest can access normal REST & WS endpoints, but is rejected with 403 on admin endpoints.
        created = guest_a.post(
            "/api/sessions",
            json={"snapshot": {"sessionId": "pending", "stateRevision": 1, "trip": {"id": "ga-1"}}},
        )
        assert created.status_code == 200
        sid_a = created.json()["sessionId"]
        assert guest_a.get("/api/workspace").status_code == 200
        assert guest_a.get("/api/auth/admin/users").status_code == 403
        with guest_a.websocket_connect(f"/ws/voice?sessionId={sid_a}") as ws:
            assert ws.receive_json()["type"] == "ready"

        # Guest B gets a completely different user row and cannot read Guest A's session.
        rb = guest_b.post("/api/auth/guest")
        assert rb.status_code == 200
        ub = rb.json()["user"]
        assert ub["id"] != ua["id"]
        assert ub["email"] != ua["email"]
        assert guest_b.get(f"/api/sessions/{sid_a}/snapshot").status_code == 404

        # Logout revokes guest session immediately.
        assert guest_a.post("/api/auth/logout").status_code == 200
        assert guest_a.get("/api/workspace").status_code == 401

    # Owner CAN access admin endpoint.
    with TestClient(app) as owner:
        login = owner.post(
            "/api/auth/login",
            json={"email": "owner@safar.com", "password": "Owner@2026!"},
        )
        assert login.status_code == 200
        owner_user = login.json()["user"]
        assert owner_user["isGuest"] is False
        assert is_admin(owner_user) is True
        admin_res = owner.get("/api/auth/admin/users")
        assert admin_res.status_code == 200
        emails = {u["email"] for u in admin_res.json()["users"]}
        assert "owner@safar.com" in emails


def test_guest_disabled_and_rate_limited(monkeypatch):
    monkeypatch.setenv("DEMO_GUEST_ENABLED", "false")
    with TestClient(app) as client:
        assert client.get("/api/auth/status").json()["demoGuestEnabled"] is False
        assert client.post("/api/auth/guest").status_code == 403

    monkeypatch.setenv("DEMO_GUEST_ENABLED", "true")
    statuses = []
    for _ in range(22):
        with TestClient(app) as c:
            statuses.append(c.post("/api/auth/guest").status_code)
    assert statuses.count(200) == 20
    assert 429 in statuses


# ---------------------------------------------------------------------------
# 3. 10-Indian-language hardening (Odia split, script check, number check)
# ---------------------------------------------------------------------------


def test_odia_endpoint_code_split():
    assert tts_lang_code("od-IN") == "od-IN"
    assert translate_lang_code("od-IN") == "od-IN"
    assert doc_ai_lang_code("od-IN") == "od-IN"
    assert stt_realtime_lang_code("od-IN") == "or-IN"
    assert dictate_lang_code("od-IN") == "or-IN"
    assert dubbing_lang_code("od-IN") == "or-IN"

    # Preserve auto-detection tokens and normalize other languages cleanly.
    assert stt_realtime_lang_code("unknown") == "unknown"
    assert dictate_lang_code("auto") == "auto"
    assert tts_lang_code("or-IN") == "od-IN"
    assert stt_realtime_lang_code("hi-IN") == "hi-IN"
    assert dubbing_lang_code("ta-IN") == "ta-IN"


def test_uses_own_script_and_delegation_ack_coverage():
    assert set(DELEGATION_ACK_BY_LANG.keys()) == {lang.code for lang in SUPPORTED_LANGUAGES}
    for code, phrase in DELEGATION_ACK_BY_LANG.items():
        assert uses_own_script(phrase, code), f"Ack phrase for {code} failed script check"
    assert not uses_own_script("Hello world", "hi-IN")
    assert not uses_own_script("नमस्ते", "ta-IN")
    assert not uses_own_script("", "en-IN")
    assert not uses_own_script("1234 ₹!!!", "hi-IN")


def test_same_numbers_with_indic_digits():
    assert same_numbers("3 days for 4 friends under ₹5,200", "3 दिन, 4 दोस्त, ₹5200 से कम")
    assert same_numbers("3 days for 4 friends under ₹5,200", "३ दिन, ४ दोस्त, ₹५,२०० से कम")
    assert same_numbers("4 travellers", "৪ জন ভ্রমণকারী")
    assert same_numbers("2 nights, 10:00", "୨ ରାତି, ୧୦:୦୦")
    assert same_numbers("No digits here", "यहाँ कोई अंक नहीं है")
    assert not same_numbers("3 days under ₹5,200", "3 दिन ₹52,000 से कम")
    assert not same_numbers("4 friends for 3 days", "3 दिन")


# ---------------------------------------------------------------------------
# 4. Translation sarvam-translate:v1 fallback, numberCheckPassed & /text-lid
# ---------------------------------------------------------------------------


def test_translate_falls_back_to_sarvam_translate_and_checks_numbers(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setenv("SAFAR_ENABLE_SARVAM", "true")
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    models_seen: list[str] = []
    sources_seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://api.sarvam.ai/text-lid":
            return httpx.Response(200, json={"language_code": "mr-IN"})
        payload = json.loads(request.content.decode())
        models_seen.append(payload["model"])
        sources_seen.append(payload["source_language_code"])
        if payload["model"] == "mayura:v1":
            return httpx.Response(500, json={"detail": "upstream error"})
        return httpx.Response(
            200,
            json={
                "translated_text": "3 दिन, 4 दोस्त, ₹5,200",
                "source_language_code": "en-IN",
            },
        )

    with TestClient(app) as client:
        assert (
            client.post(
                "/api/sessions",
                json={"snapshot": {"sessionId": "pending", "stateRevision": 1, "trip": {"id": "tr"}}},
            ).status_code
            == 200
        )
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        res = client.post(
            "/api/journal/translate",
            json={
                "targetLanguage": "hi-IN",
                "title": "3 days, 4 friends, ₹5200",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert models_seen == ["mayura:v1", "sarvam-translate:v1"]
        assert sources_seen[0] == "auto"
        assert body["model"] == "sarvam-translate:v1"
        assert body["numberCheckPassed"] is True
        assert body["sarvamTrace"]["product"] == "mayura-translate"
        assert body["sarvamTrace"]["model"] == "sarvam-translate:v1"
        assert body["sarvamTrace"]["fallback"] is True
        assert body["sarvamTrace"]["latencyMs"] >= 0

        lid = asyncio.run(detect_text_language_lid(app.state.http, "पुणे प्रवास पाहिजे आहे"))
        assert lid == "mr-IN"


# ---------------------------------------------------------------------------
# 5. Voice harness localized delegation acks & ASR set_language
# ---------------------------------------------------------------------------


def test_voice_harness_localized_delegation_ack_and_asr_language(monkeypatch):
    monkeypatch.setenv("VOICE_MOCK_MODE", "true")

    async def run():
        await warm_delegation_ack_cache()
        events: list[dict] = []

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        async def fake_runner(_job_id, _prompt, _emit):
            return "Updated your trip."

        async def fake_route(*_args, **_kwargs):
            return {
                "decision": "DELEGATE_DEEP_WORK",
                "confidence": 0.96,
                "reason": "Trip planning request",
                "latencyMs": 12,
                "model": "sarvam-prism",
            }

        session = VoiceHarnessSession(
            send_json, send_binary, route_fn=fake_route, deep_runner=fake_runner
        )
        await session.init()
        await session.handle_client_message({"type": "set_language", "language": "od-IN"})
        snap = session.snapshot()
        assert snap["asrLanguage"] == "unknown"
        assert snap["activeAsrLanguage"] == "or-IN"

        await session.handle_final_utterance("ଋଷିକେଶ ଯାତ୍ରା ଯୋଜନା କରନ୍ତୁ")
        for _ in range(30):
            if any(
                e.get("type") == "assistant_complete"
                and e.get("waterfall", {}).get("mode") == "delegation_ack"
                for e in events
            ):
                break
            await asyncio.sleep(0.03)
        ack = next(
            e
            for e in events
            if e.get("type") == "assistant_complete"
            and e.get("waterfall", {}).get("mode") == "delegation_ack"
        )
        assert ack["text"] == DELEGATION_ACK_BY_LANG["od-IN"]
        assert uses_own_script(ack["text"], "od-IN")
        assert ack["waterfall"]["localizedAck"] is True
        assert ack["waterfall"]["phraseCacheHit"] is False
        await session.close()

    asyncio.run(run())

    # When VOICE_ASR_LANGUAGE is explicit, set_language updates effective_language and maps od-IN -> or-IN.
    monkeypatch.setenv("VOICE_ASR_LANGUAGE", "hi-IN")

    async def noop(*_args):
        return None

    closed_sockets: list[bool] = []

    class FakeWs:
        async def close(self):
            closed_sockets.append(True)

    async def run_explicit():
        adapter = StreamingAsrAdapter(noop, noop, noop, noop)
        assert adapter.effective_language == "hi-IN"
        adapter._ws = FakeWs()
        assert adapter.set_language("od-IN") == "or-IN"
        assert adapter.effective_language == "or-IN"
        assert adapter.active_language == "or-IN"
        await asyncio.sleep(0)
        assert closed_sockets == [True]

    asyncio.run(run_explicit())


# ---------------------------------------------------------------------------
# 6. /api/health, /api/services, auth exemptions, and upload size caps
# ---------------------------------------------------------------------------


def test_api_health_services_and_middleware_exemptions():
    with TestClient(app) as client:
        # /api/health must be public even when AUTH_REQUIRED=true.
        health = client.get("/api/health")
        assert health.status_code == 200
        h = health.json()
        assert h["status"] == "ok"
        assert h["demoGuestEnabled"] is True
        assert h["sarvamReady"] is False
        assert h["voiceAgentsReady"] is False
        assert len(h["products"]) == 11
        for key in (
            "sarvam-105b",
            "token-factory",
            "sarvam-prism",
            "saaras",
            "bulbul",
            "mayura-translate",
            "dictate",
            "document-ai",
            "voice-agents",
            "content-studio",
            "cowork",
        ):
            assert key in h["products"]
            assert isinstance(h["products"][key]["ready"], bool)

        # /api/sarvam/trace and /api/mcp now require authentication when AUTH_REQUIRED=true;
        # /api/voice-agent/trip-tool stays exempt from cookie middleware and checks call tokens.
        assert client.get("/api/sarvam/trace").status_code == 401
        assert (
            client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code
            == 401
        )
        assert h["products"]["cowork"]["endpoint"] == (
            "https://chat.sarvamclaw.sarvam.ai/v2/agents + /v1/responses"
        )
        assert h["products"]["content-studio"]["endpoint"] == (
            "/voices/create, /voices/clone, /dubbing/jobs"
        )
        trip_tool = client.post("/api/voice-agent/trip-tool", json={"action": "get_budget"})
        assert trip_tool.status_code == 401
        assert "call token" in trip_tool.json().get("detail", "").lower()

        # Authenticate as guest to inspect /api/sarvam/trace, /api/mcp, /api/services & upload bounds.
        assert client.post("/api/auth/guest").status_code == 200
        trace = client.get("/api/sarvam/trace")
        assert trace.status_code == 200
        tb = trace.json()
        assert "entries" in tb and "products" in tb and "spend" in tb
        assert (
            client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code
            == 200
        )
        svc = client.get("/api/services")
        assert svc.status_code == 200
        sb = svc.json()
        assert "config" in sb
        assert sb["demoGuestEnabled"] is True
        assert sb["voiceAgentsReady"] is False
        assert sb["sarvamReady"] is False

        # Upload paths allow > 512 KiB past bounds middleware (returns 404 if unmounted, NOT 413).
        for upload_path in (
            "/api/dictate",
            "/api/documents/import",
            "/api/content-studio/voices",
            "/api/content-studio/dub",
        ):
            r = client.post(upload_path, content=b"x" * (600 * 1024))
            assert r.status_code != 413, f"{upload_path} unexpectedly rejected >512KiB with 413"

        # Non-upload paths still reject > 512 KiB with 413.
        r_small = client.post("/api/journal/translate", content=b"x" * (600 * 1024))
        assert r_small.status_code == 413

        # Voice cloning allows up to 64 MiB (50 MB ref + 10 MB consent + multipart overhead).
        r_voice_ok_cap = client.post(
            "/api/content-studio/voices",
            headers={"Content-Length": str(62 * 1024 * 1024)},
            content=b"",
        )
        assert r_voice_ok_cap.status_code != 413
        r_voice_over_cap = client.post(
            "/api/content-studio/voices",
            headers={"Content-Length": str(65 * 1024 * 1024)},
            content=b"",
        )
        assert r_voice_over_cap.status_code == 413


def test_same_origin_allowed_and_cross_origin_rejected():
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        ok_health = client.get("/api/health", headers={"Origin": "http://127.0.0.1:8765"})
        assert ok_health.status_code == 200
        ok_guest = client.post("/api/auth/guest", headers={"Origin": "http://127.0.0.1:8765"})
        assert ok_guest.status_code == 200

        for bad_origin in (
            "https://evil.example",
            "http://127.0.0.1:8765.evil.example",
            "http://127.0.0.1:9999",
            "https://127.0.0.1:8765",
            "null",
        ):
            denied = client.post("/api/auth/guest", headers={"Origin": bad_origin})
            assert denied.status_code == 403, f"Expected 403 for Origin={bad_origin}"
            assert denied.json()["detail"] == "Origin denied"

        # Raw spoofed X-Forwarded-Proto over HTTP is rejected (proxy config must use
        # RENDER_EXTERNAL_URL / SAFAR_ORIGINS or trusted FORWARDED_ALLOW_IPS).
        spoofed_proxied = client.post(
            "/api/auth/guest",
            headers={
                "Origin": "https://127.0.0.1:8765",
                "X-Forwarded-Proto": "https",
            },
        )
        assert spoofed_proxied.status_code == 403

    from safar import main as main_mod

    configured_origin = "https://safar-render.example"
    orig_origins = list(main_mod.origins)
    main_mod.origins.append(configured_origin)
    try:
        with TestClient(app, base_url="http://127.0.0.1:8765") as client:
            assert (
                client.get("/api/health", headers={"Origin": configured_origin}).status_code == 200
            )
    finally:
        main_mod.origins[:] = orig_origins
