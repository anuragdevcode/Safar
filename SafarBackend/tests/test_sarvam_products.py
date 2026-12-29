"""Comprehensive mocked unit tests for Safar's 5 new Sarvam products, MCP server & spend guard.

Zero live API calls or credits are consumed — all outbound HTTP goes through ``httpx.MockTransport``.
"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from safar import mcp_server, sarvam_products, sarvam_products_router, spend_guard
from safar.spend_guard import SpendGuard

FAKE_SARVAM_KEY = "test-sarvam-key-not-real"
FAKE_VOICE_KEY = "test-voice-agent-key-not-real"
WORKSPACE_TOKEN = "ws-owner-alpha-token"
OTHER_WORKSPACE_TOKEN = "ws-owner-beta-token"
SESSION_ID = "sess_alpha_123"


class FakeStore:
    """Minimal async session store matching ``Store.session(sid, owner)``."""

    def __init__(self, sessions: dict[tuple[str, str], dict[str, Any]]):
        self._sessions = sessions

    async def session(self, sid: str, owner: str) -> dict[str, Any] | None:
        return self._sessions.get((sid, owner))


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _sample_snapshot() -> dict[str, Any]:
    return {
        "sessionId": SESSION_ID,
        "stateRevision": 1,
        "phase": "itinerary",
        "view": "itinerary",
        "destinationName": "Rishikesh",
        "travellerNames": ["Ananya", "Kabir"],
        "trip": {
            "id": "trip-rishikesh-1",
            "origin": "Delhi",
            "destinationId": "rishikesh",
            "destinationName": "Rishikesh",
            "travellers": 3,
            "days": 2,
            "month": "February",
            "budgetPerPerson": 5000,
            "transportMode": "train",
            "stayStyle": "hostel",
            "selectedExperienceIds": [],
            "customItinerary": [
                {
                    "id": "stop-1",
                    "day": 1,
                    "time": "10:00",
                    "title": "Triveni Ghat Aarti",
                    "area": "Triveni Ghat",
                    "note": "Evening river ceremony",
                    "duration": "2h",
                    "costPerPerson": 0,
                    "category": "culture",
                    "coords": {"lat": 30.1033, "lng": 78.2948},
                    "confidence": "estimated",
                },
                {
                    "id": "stop-2",
                    "day": 1,
                    "time": "11:00",
                    "title": "Shivpuri Rafting",
                    "area": "Shivpuri",
                    "note": "Overlaps on purpose for conflict test",
                    "duration": "2h",
                    "costPerPerson": 1200,
                    "category": "adventure",
                    "coords": {"lat": 30.138, "lng": 78.387},
                    "confidence": "estimated",
                },
            ],
        },
    }


def _make_app(transport: httpx.MockTransport) -> FastAPI:
    app = FastAPI()
    app.state.db = FakeStore({(SESSION_ID, _digest(WORKSPACE_TOKEN)): _sample_snapshot()})
    app.state.http = httpx.AsyncClient(transport=transport, timeout=15.0)
    app.include_router(sarvam_products_router.router)
    app.include_router(mcp_server.router)
    return app


@pytest.fixture(autouse=True)
def _isolate_env(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFAR_ENABLE_SARVAM", "true")
    monkeypatch.setenv("SARVAM_API_KEY", FAKE_SARVAM_KEY)
    monkeypatch.setenv("SARVAM_SPEND_DB", str(tmp_path / "spend.sqlite"))
    monkeypatch.setenv("SARVAM_DAILY_BUDGET_INR", "100.0")
    monkeypatch.setenv("GUEST_DAILY_LIMIT", "30")
    for var in (
        "SARVAM_VOICE_AGENT_API_KEY",
        "SARVAM_VOICE_AGENT_ORG_ID",
        "SARVAM_VOICE_AGENT_WORKSPACE_ID",
        "SARVAM_VOICE_AGENT_APP_ID",
        "SARVAM_COWORK_AGENT_ID",
    ):
        monkeypatch.delenv(var, raising=False)
    spend_guard.reset_default_guard()
    sarvam_products.clear_traces()
    sarvam_products.clear_call_tokens()
    sarvam_products.clear_cowork_agent_cache()
    yield
    spend_guard.reset_default_guard()
    sarvam_products.clear_traces()
    sarvam_products.clear_call_tokens()
    sarvam_products.clear_cowork_agent_cache()


# ---------------------------------------------------------------------------
# 1. Spend Guard persistence & caps
# ---------------------------------------------------------------------------


def test_spend_guard_persists_and_enforces_budget_and_guest_caps(tmp_path, monkeypatch):
    db_file = tmp_path / "guard.sqlite"
    monkeypatch.setenv("SARVAM_DAILY_BUDGET_INR", "5.0")
    monkeypatch.setenv("GUEST_DAILY_LIMIT", "2")

    g1 = SpendGuard(db_file)
    ok, info = g1.check_and_record("dictate", 2.0, guest_id="guest-a")
    assert ok is True
    assert info["spent_inr"] == 2.0
    assert info["guest_calls"] == 1

    # Fresh instance simulating server restart must still see prior spend & guest usage.
    g2 = SpendGuard(db_file)
    ok, info = g2.check_and_record("document-ai", 2.5, guest_id="guest-a")
    assert ok is True
    assert info["spent_inr"] == 4.5
    assert info["guest_calls"] == 2

    # Guest A hit daily call limit (even with tiny cost).
    ok, info = g2.check_and_record("dictate", 0.1, guest_id="guest-a")
    assert ok is False
    assert info["reason"] == "guest_daily_limit_exceeded"

    # Guest B is blocked by shared daily INR budget without mutating total spent.
    ok, info = g2.check_and_record("document-ai", 1.0, guest_id="guest-b")
    assert ok is False
    assert info["reason"] == "daily_budget_exceeded"

    status = g2.get_spend_status()
    assert status["spent_inr"] == 4.5
    assert status["total_calls"] == 2
    assert status["buckets"]["dictate"]["calls"] == 1
    assert status["buckets"]["document-ai"]["spent_inr"] == 2.5

    with pytest.raises(ValueError):
        g2.check_and_record("dictate", -1.0)
    with pytest.raises(ValueError):
        g2.check_and_record("", 1.0)


# ---------------------------------------------------------------------------
# 2. PII Scrubber & Numeric Verifier
# ---------------------------------------------------------------------------


def test_pii_scrubber_redacts_sensitive_ids_without_mangling_prices():
    sample = (
        "Passenger PAN ABCDE1234F, Aadhaar 2345 6789 0123, Passport K1234567, "
        "Card 4111 1111 1111 1111, OTP: 482910. Fare INR 4,500 on train 12055."
    )
    masked, count = sarvam_products.scrub_pii(sample)
    assert count >= 5
    assert "ABCDE1234F" not in masked
    assert "2345 6789 0123" not in masked
    assert "K1234567" not in masked
    assert "4111 1111 1111 1111" not in masked
    assert "482910" not in masked
    assert "[PAN_REDACTED]" in masked
    assert "[AADHAAR_REDACTED]" in masked
    assert "[PASSPORT_REDACTED]" in masked
    assert "[CARD_REDACTED]" in masked
    assert "[SECRET_REDACTED]" in masked
    assert "INR 4,500" in masked

    nested, n_nested = sarvam_products.scrub_pii_recursive(
        {"notes": "PAN ZZZZZ9999Z", "passengers": ["Aarav 3456-7890-1234"], "amount_inr": 2500}
    )
    assert n_nested == 2
    assert nested["amount_inr"] == 2500
    assert "ZZZZZ9999Z" not in nested["notes"]
    assert "3456-7890-1234" not in nested["passengers"][0]


def test_verify_numbers_against_trip_catches_invented_amounts():
    allowed = {3, 2, 5000, 15000, 1200}
    ok_check = sarvam_products.verify_numbers_against_trip(
        "2-day trip for 3 travellers in 2026: total ₹15,000 (₹5,000 each), rafting ₹1,200.",
        allowed,
    )
    assert ok_check["passed"] is True
    assert ok_check["unverified_amounts"] == []

    bad_check = sarvam_products.verify_numbers_against_trip(
        "Total ₹15,000 plus a special booking fee of ₹9,999.",
        allowed,
    )
    assert bad_check["passed"] is False
    assert 9999 in bad_check["unverified_amounts"]


def test_verify_numbers_ignores_non_currency_units_and_packing_context():
    allowed = {2, 4610, 9220}
    unit_text = (
        "2 travellers · Group total ₹9,220 (₹4,610 each). "
        "Pack a 10,000 mAh power bank, 1,500 ml bottle, 2,500 ft trek layer, "
        "1,200 g dry bag, 1,000 kg limit, 1,200 km drive, 1,000 m climb, "
        "1,200 hrs buffer, 1,000 hours, 1,200 min / 1,500 mins, "
        "1000 AM / 1000 PM, 1,000 W adapter, 1,000 V, 1,000 MP, 1,024 GB card."
    )
    unit_check = sarvam_products.verify_numbers_against_trip(unit_text, allowed)
    assert unit_check["passed"] is True
    assert unit_check["unverified_amounts"] == []

    # Verbatim numbers in deterministic packing/trip context are whitelisted.
    snapshot = _sample_snapshot()
    split_bill = sarvam_products.compute_split_bill(snapshot, 3)
    conflicts_info = {
        "packing": ["Phone charger + 10,000 mAh power bank", "Backup code 45678"],
        "conflicts": [],
    }
    ctx_allowed = sarvam_products._allowed_numbers_from_trip(snapshot, split_bill, conflicts_info)
    assert 10000 in ctx_allowed
    assert 45678 in ctx_allowed

    # Invented rupee amounts and bare un-united large amounts MUST still be flagged!
    invented_inr = sarvam_products.verify_numbers_against_trip(
        "Pack a 10,000 mAh power bank. Surprise fee: ₹99,999.",
        ctx_allowed,
    )
    assert invented_inr["passed"] is False
    assert 99999 in invented_inr["unverified_amounts"]
    assert 10000 not in invented_inr["unverified_amounts"]

    invented_bare = sarvam_products.verify_numbers_against_trip(
        "Extra surcharge 99,999 due at check-in.",
        ctx_allowed,
    )
    assert invented_bare["passed"] is False
    assert 99999 in invented_bare["unverified_amounts"]


# ---------------------------------------------------------------------------
# 3. Dictate (od-IN -> or-IN, trip vocabulary, output.text precedence)
# ---------------------------------------------------------------------------


def test_dictate_endpoint_maps_odia_and_injects_trip_vocabulary():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v2/dictate"
        assert request.headers["api-subscription-key"] == FAKE_SARVAM_KEY
        body_text = request.content.decode("latin-1", errors="ignore")
        captured["body"] = body_text
        return httpx.Response(
            200,
            json={
                "transcript": "uh go to rishikesh and spend five thousand rupees",
                "text": "Go to Rishikesh and spend ₹5,000.",
                "output": {"text": "Budget: ₹5,000 for Rishikesh."},
                "language_code": "or-IN",
                "model": "dictate-v1",
            },
        )

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        resp = client.post(
            "/api/dictate",
            data={
                "language": "od-IN",
                "session_id": SESSION_ID,
                "output_rules": "Summarize as short budget note.",
            },
            files={"file": ("note.webm", b"fake-audio-bytes", "audio/webm")},
        )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["text"] == "Budget: ₹5,000 for Rishikesh."
    assert payload["transcript"] == "uh go to rishikesh and spend five thousand rupees"
    assert payload["language_code"] == "or-IN"
    assert "Rishikesh" in payload["vocabulary_used"]
    assert "Triveni Ghat Aarti" in payload["vocabulary_used"]
    assert "Ananya" in payload["vocabulary_used"]
    assert "or-IN" in captured["body"]
    assert "dictate-v1" in captured["body"]
    assert payload["sarvamTrace"]["product"] == "dictate"


# ---------------------------------------------------------------------------
# 4. Document AI (extract, od-IN kept, Idempotency-Key, parse fallback, PII)
# ---------------------------------------------------------------------------


def test_document_ai_extract_keeps_odia_and_scrubs_pii():
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/doc-ai/v1/job/extract":
            seen["idem"] = request.headers.get("idempotency-key")
            seen["body"] = request.content.decode("latin-1", errors="ignore")
            return httpx.Response(200, json={"job_id": "doc_123", "status": "pending"})
        if request.url.path == "/doc-ai/v1/job/doc_123/status":
            return httpx.Response(200, json={"job_id": "doc_123", "status": "completed"})
        if request.url.path == "/doc-ai/v1/job/doc_123/results":
            return httpx.Response(
                200,
                json={
                    "extracted": {
                        "booking_type": "train",
                        "provider": "IRCTC",
                        "reference_code": "PNR445566",
                        "origin": "Delhi",
                        "destination": "Haridwar",
                        "start_datetime": "2026-02-10T06:45",
                        "end_datetime": "2026-02-10T11:30",
                        "passengers": ["Ravi PAN ABCDE1234F"],
                        "amount_inr": 1450,
                        "notes": "Aadhaar 2345 6789 0123",
                    },
                    "markdown": "Ticket PAN ABCDE1234F fare INR 1450",
                },
            )
        return httpx.Response(404)

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        resp = client.post(
            "/api/documents/import",
            data={"language": "od-IN", "mode": "advanced", "strategy": "extract"},
            files={"file": ("ticket.pdf", b"%PDF-1.4 fake", "application/pdf")},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["strategy"] == "extract"
    assert data["cost_estimate_inr"] == 2.5
    assert data["language_code"] == "od-IN"
    assert "od-IN" in seen["body"]
    assert seen["idem"] and len(seen["idem"]) > 32
    assert data["pii_redacted_count"] == 3
    assert "ABCDE1234F" not in data["raw_markdown_masked"]
    assert "2345 6789 0123" not in data["extracted"]["notes"]


def test_document_ai_falls_back_to_parse_on_extract_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/doc-ai/v1/job/extract":
            return httpx.Response(400, json={"error": "schema unsupported"})
        if request.url.path == "/doc-ai/v1/job/parse":
            return httpx.Response(200, json={"job_id": "parse_99", "status": "pending"})
        if request.url.path == "/doc-ai/v1/job/parse_99/status":
            return httpx.Response(200, json={"status": "completed"})
        if request.url.path == "/doc-ai/v1/job/parse_99/results":
            return httpx.Response(200, json={"markdown": "Hotel voucher ₹3,200"})
        return httpx.Response(404)

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        resp = client.post(
            "/api/documents/import",
            data={"language": "hi-IN", "session_id": SESSION_ID},
            files={"file": ("voucher.png", b"\x89PNG\r\n\x1a\n", "image/png")},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["strategy"] == "parse"
    assert data["sarvamTrace"]["fallback"] is True
    assert data["cost_estimate_inr"] == 0.5
    assert "₹3,200" in data["raw_markdown_masked"]

    # Cross-user session isolation check.
    with TestClient(app) as other_client:
        other_client.cookies.set("safar_workspace", OTHER_WORKSPACE_TOKEN)
        denied = other_client.post(
            "/api/documents/import",
            data={"language": "en-IN", "session_id": SESSION_ID},
            files={"file": ("voucher.png", b"\x89PNG\r\n\x1a\n", "image/png")},
        )
    assert denied.status_code == 404


# ---------------------------------------------------------------------------
# 5. Voice Agents (Samvaad) & live trip callback tool
# ---------------------------------------------------------------------------


def test_voice_agent_unconfigured_is_honest_503():
    app = _make_app(httpx.MockTransport(lambda req: httpx.Response(500)))
    assert sarvam_products.voice_agents_ready() is False
    assert sarvam_products.get_product_readiness()["voice-agents"]["ready"] is False
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        resp = client.get(f"/api/voice-agent/session?session_id={SESSION_ID}&language=hi-IN")
    assert resp.status_code == 503
    data = resp.json()
    assert data["ready"] is False
    assert data["url"] is None
    assert "SARVAM_VOICE_AGENT_API_KEY" in data["setup_hint"]


def test_voice_agent_session_and_trip_tool_use_separate_key_and_hashed_token(monkeypatch):
    monkeypatch.setenv("SARVAM_VOICE_AGENT_API_KEY", FAKE_VOICE_KEY)
    monkeypatch.setenv("SARVAM_VOICE_AGENT_ORG_ID", "org_1")
    monkeypatch.setenv("SARVAM_VOICE_AGENT_WORKSPACE_ID", "ws_1")
    monkeypatch.setenv("SARVAM_VOICE_AGENT_APP_ID", "app_1")

    seen_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.update(dict(request.headers))
        assert request.url.host == "apps.sarvam.ai"
        assert "/orgs/org_1/workspaces/ws_1/apps/app_1/url" in request.url.path
        assert request.url.params["interaction_type"] == "call"
        assert "agent_variables" not in request.url.params
        return httpx.Response(
            200,
            json={"url": "wss://apps.sarvam.ai/signed-call", "reference_id": "ref_42"},
        )

    app = _make_app(httpx.MockTransport(handler))
    assert sarvam_products.voice_agents_ready() is True
    assert sarvam_products.get_product_readiness()["voice-agents"]["ready"] is True

    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        sess_resp = client.get(f"/api/voice-agent/session?session_id={SESSION_ID}&language=od-IN")
        assert sess_resp.status_code == 200
        sess = sess_resp.json()
        assert sess["ready"] is True
        assert sess["url"].startswith("wss://apps.sarvam.ai/signed-call?")
        assert "user_identifier_type=custom" in sess["url"]
        assert "input_sample_rate=16000" in sess["url"]
        assert "output_sample_rate=22050" in sess["url"]
        assert "interaction_type=call" in sess["url"]
        assert sess["initial_language_name"] == "Odia"
        assert sess["max_duration_seconds"] == 180
        assert sess["agent_variables"]["destination"] == "Rishikesh"
        assert sess["agent_variables"]["language"] == "or-IN"
        assert "callback_token" not in sess["agent_variables"]
        call_token = sess["call_token"]
        assert call_token.startswith("sva_")
        assert seen_headers["x-api-key"] == FAKE_VOICE_KEY
        assert "api-subscription-key" not in seen_headers
        # Only SHA-256 hash stored in memory, never plaintext token!
        assert call_token not in sarvam_products._CALL_TOKENS
        assert _digest(call_token) in sarvam_products._CALL_TOKENS

        # Callback tool works WITHOUT workspace cookie using X-Safar-Call-Token!
        client.cookies.clear()
        for action, key in (
            ("get_itinerary", "stops"),
            ("get_budget", "budget"),
            ("get_packing", "packing"),
            ("get_conflicts", "conflicts"),
        ):
            tool_resp = client.post(
                "/api/voice-agent/trip-tool",
                headers={"X-Safar-Call-Token": call_token},
                json={"action": action},
            )
            assert tool_resp.status_code == 200
            assert key in tool_resp.json()
        assert client.post(
            "/api/voice-agent/trip-tool",
            headers={"X-Safar-Call-Token": call_token},
            json={"action": "get_conflicts"},
        ).json()["conflict_count"] >= 1

        # Invalid token denied.
        bad = client.post(
            "/api/voice-agent/trip-tool",
            headers={"X-Safar-Call-Token": "sva_invalid_token_xyz"},
            json={"action": "get_budget"},
        )
        assert bad.status_code == 401


def test_voice_agent_strips_quotes_and_redacts_key_on_401(monkeypatch):
    monkeypatch.setenv("SARVAM_VOICE_AGENT_API_KEY", f'"Bearer {FAKE_VOICE_KEY}"')
    monkeypatch.setenv("SARVAM_VOICE_AGENT_ORG_ID", '"org_1"')
    monkeypatch.setenv("SARVAM_VOICE_AGENT_WORKSPACE_ID", "ws_1")
    monkeypatch.setenv("SARVAM_VOICE_AGENT_APP_ID", "app_1")

    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["x-api-key"] = request.headers.get("x-api-key", "")
        return httpx.Response(401, json={"detail": f"Invalid key {FAKE_VOICE_KEY}"})

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        resp = client.get(f"/api/voice-agent/session?session_id={SESSION_ID}&language=en-IN")
    assert seen["x-api-key"] == FAKE_VOICE_KEY
    assert resp.status_code == 502
    body = resp.json()
    assert FAKE_VOICE_KEY not in json.dumps(body)
    assert "[REDACTED]" in body["detail"]
    assert "Settings -> API Key" in body["detail"]


# ---------------------------------------------------------------------------
# 6. Content Studio (consent gate, voice CRUD, narrate, dubbing cost guard)
# ---------------------------------------------------------------------------


def test_content_studio_consent_gate_rejects_and_never_creates_voice():
    called_create = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called_create
        if request.url.path == "/speech-to-text":
            return httpx.Response(200, json={"transcript": "I do not agree to clone my own voice."})
        if request.url.path == "/v2/systemone":
            return httpx.Response(200, json={"answers": {"consent": {"noul": 0.92}}})
        if request.url.path == "/voices/create":
            called_create = True
            return httpx.Response(200, json={"voice_id": "svc-should-not-happen"})
        return httpx.Response(404)

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        resp = client.post(
            "/api/content-studio/voices",
            data={"name": "Ananya", "language": "od-IN"},
            files={
                "ref_audio": ("ref.wav", b"RIFFrefaudio", "audio/wav"),
                "consent_audio": ("consent.wav", b"RIFFconsent", "audio/wav"),
            },
        )
    assert resp.status_code == 403
    assert called_create is False


def test_content_studio_consent_pass_crud_and_narrate_keep_odia():
    seen_langs: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/speech-to-text":
            return httpx.Response(
                200, json={"transcript": "I agree to clone my own voice for Safar narration."}
            )
        if request.url.path == "/v2/systemone":
            return httpx.Response(200, json={"answers": {"consent": {"noul": 0.95}}})
        if request.url.path == "/voices/create":
            seen_langs["create"] = request.content.decode("latin-1", errors="ignore")
            return httpx.Response(200, json={"voice_id": "svc-ananya-01"})
        if request.url.path == "/voices":
            return httpx.Response(200, json={"voices": [{"voice_id": "svc-ananya-01", "name": "Ananya"}]})
        if request.url.path == "/voices/clone":
            body = json.loads(request.content)
            seen_langs["narrate"] = body["language_code"]
            return httpx.Response(
                200,
                json={"audio_b64": base64.b64encode(b"RIFFWAVEBYTES").decode("ascii")},
            )
        if request.url.path == "/voices/delete/svc-ananya-01":
            return httpx.Response(200, json={"deleted": True})
        return httpx.Response(404)

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        created = client.post(
            "/api/content-studio/voices",
            data={"name": "Ananya", "language": "od-IN"},
            files={
                "ref_audio": ("ref.wav", b"RIFFrefaudio", "audio/wav"),
                "consent_audio": ("consent.wav", b"RIFFconsent", "audio/wav"),
            },
        )
        assert created.status_code == 200
        cdata = created.json()
        assert cdata["voice_id"] == "svc-ananya-01"
        assert len(cdata["permit_hash"]) == 64
        assert "od-IN" in seen_langs["create"]

        listed = client.get("/api/content-studio/voices")
        assert listed.status_code == 200
        assert listed.json()["max_voices"] == 50
        assert len(listed.json()["voices"]) == 1

        narrated = client.post(
            "/api/content-studio/narrate",
            json={"voice_id": "svc-ananya-01", "text": "ନମସ୍କାର", "language": "od-IN"},
        )
        assert narrated.status_code == 200
        assert narrated.json()["content_type"] == "audio/wav"
        assert seen_langs["narrate"] == "od-IN"

        deleted = client.delete("/api/content-studio/voices/svc-ananya-01")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True


def test_dubbing_cost_guard_duration_limit_and_blob_upload_without_api_key():
    upload_headers: dict[str, str] = {}
    create_body: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/dubbing/jobs" and request.method == "POST":
            create_body.update(json.loads(request.content))
            return httpx.Response(
                200,
                json={"job_id": "dub_77", "upload_url": "https://blob.example.test/upload/clip?sig=1"},
            )
        if request.url.host == "blob.example.test" and request.method == "PUT":
            upload_headers.update(dict(request.headers))
            return httpx.Response(201)
        if request.url.path == "/dubbing/jobs/dub_77/start":
            return httpx.Response(200, json={"status": "started"})
        if request.url.path == "/dubbing/jobs/dub_77/live-status":
            return httpx.Response(200, json={"status": "processing", "progress": 80})
        if request.url.path == "/dubbing/jobs/dub_77/export-status":
            return httpx.Response(
                200,
                json={"status": "completed", "exports": [{"format": "srt", "download_url": "https://dl.test/1.srt"}]},
            )
        return httpx.Response(404)

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        # Reject >30s clip.
        too_long = client.post(
            "/api/content-studio/dub",
            data={
                "source_language": "en-IN",
                "target_language": "od-IN",
                "duration_seconds": "45",
                "confirm_cost": "true",
            },
            files={"file": ("clip.mp4", b"mp4bytes", "video/mp4")},
        )
        assert too_long.status_code == 400

        # Reject missing explicit cost confirmation without charging spend guard.
        unconfirmed = client.post(
            "/api/content-studio/dub",
            data={
                "source_language": "en-IN",
                "target_language": "od-IN",
                "duration_seconds": "30",
                "confirm_cost": "false",
            },
            files={"file": ("clip.mp4", b"mp4bytes", "video/mp4")},
        )
        assert unconfirmed.status_code == 400
        assert unconfirmed.json()["cost_estimate_inr"] == 20.0
        assert spend_guard.get_spend_status()["spent_inr"] == 0.0

        # Confirmed call maps od-IN -> or-IN and omits api-subscription-key on Blob PUT!
        ok = client.post(
            "/api/content-studio/dub",
            data={
                "source_language": "en-IN",
                "target_language": "od-IN",
                "duration_seconds": "30",
                "confirm_cost": "true",
            },
            files={"file": ("clip.mp4", b"mp4bytes", "video/mp4")},
        )
        assert ok.status_code == 200
        assert ok.json()["job_id"] == "dub_77"
        assert ok.json()["cost_estimate_inr"] == 20.0
        assert create_body["target_langs"] == ["or-IN"]
        assert upload_headers["x-ms-blob-type"] == "BlockBlob"
        assert "api-subscription-key" not in upload_headers

        status = client.get("/api/content-studio/dub/dub_77")
        assert status.status_code == 200
        assert status.json()["status"] == "completed"
        assert status.json()["exports"][0]["format"] == "srt"


# ---------------------------------------------------------------------------
# 7. Cowork (Managed Agents tool loop + DELETE cleanup + 105B fallback)
# ---------------------------------------------------------------------------


def test_cowork_runs_requires_action_tool_loop_and_deletes_conversation():
    events: list[str] = []
    seen_idem: list[str] = []
    status_polls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        events.append(f"{request.method} {request.url.path}")
        assert request.headers["authorization"] == f"Bearer {FAKE_SARVAM_KEY}"
        assert request.headers["x-panja-origin"] == "managed_agents"

        if request.method == "GET" and request.url.path == "/v2/agents":
            assert request.url.params.get("limit") == "100"
            return httpx.Response(200, json={"data": []})
        if request.method == "POST" and request.url.path == "/v2/agents":
            body = json.loads(request.content)
            assert body["name"].startswith("safar-trip-cowork-")
            assert body["instructions"] == sarvam_products.COWORK_INSTRUCTIONS
            assert body["settings"]["version"] == 1
            assert body["settings"]["model"] == "sarvam-105b"
            assert len(body["settings"]["functions"]) == 3
            return httpx.Response(201, json={"id": "agent_123"})
        if request.method == "POST" and request.url.path == "/v2/agents/agent_123/versions":
            body = json.loads(request.content)
            assert "note" in body
            return httpx.Response(201, json={"version": 1})
        if request.method == "POST" and request.url.path == "/v2/agents/agent_123/deploy":
            assert json.loads(request.content) == {}
            return httpx.Response(200, json={"deployed": True})
        if request.method == "POST" and request.url.path == "/v1/conversations":
            assert json.loads(request.content) == {"agentId": "agent_123"}
            return httpx.Response(201, json={"id": "conv_999"})
        if request.method == "POST" and request.url.path == "/v1/responses":
            body = json.loads(request.content)
            assert body["id"] == "conv_999"
            assert body["stream"] is False
            assert body["message"]["role"] == "user"
            assert body["message"]["parts"][0]["type"] == "text"
            assert "conversation_id" not in body
            assert "input" not in body
            return httpx.Response(202, json={"responseId": "resp_1"})
        if request.method == "GET" and request.url.path == "/v1/conversations/conv_999/responses/resp_1/status":
            status_polls["count"] += 1
            if status_polls["count"] == 1:
                return httpx.Response(
                    200,
                    json={
                        "status": "requires_action",
                        "requiredActions": [
                            {
                                "type": "function_call",
                                "requestId": "req_batch_1",
                                "toolCallId": "tc_1",
                                "name": "get_trip_state",
                                "arguments": {},
                            },
                            {
                                "type": "function_call",
                                "requestId": "req_batch_1",
                                "toolCallId": "tc_2",
                                "name": "compute_split_bill",
                                "arguments": {"travellers_count": 3},
                            },
                            {
                                "type": "function_call",
                                "requestId": "req_batch_1",
                                "toolCallId": "tc_3",
                                "name": "check_packing_and_conflicts",
                                "arguments": "{}",
                            },
                        ],
                    },
                )
            return httpx.Response(200, json={"status": "completed"})
        if request.method == "POST" and request.url.path == "/v1/conversations/conv_999/tool-results":
            seen_idem.append(request.headers.get("idempotency-key", ""))
            body = json.loads(request.content)
            assert body["requestId"] == "req_batch_1"
            assert body["stream"] is False
            assert len(body["results"]) == 3
            assert all(r["isError"] is False for r in body["results"])
            return httpx.Response(202, json={"responseId": "resp_1"})
        if request.method == "GET" and request.url.path == "/v1/conversations/conv_999/responses/resp_1":
            return httpx.Response(
                200,
                json={
                    "output": [
                        {
                            "role": "assistant",
                            "parts": [
                                {
                                    "type": "text",
                                    "text": "Rishikesh group brief for 3 travellers. Total ₹15,000, wait verify ₹99,999 flagged.",
                                }
                            ],
                        }
                    ]
                },
            )
        if request.method == "DELETE" and request.url.path == "/v1/conversations/conv_999":
            return httpx.Response(204)
        return httpx.Response(404)

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        resp = client.post(
            "/api/cowork/brief",
            json={"session_id": SESSION_ID, "travellers_count": 3, "language": "en-IN"},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["used_fallback"] is False
    assert data["agent_id"] == "agent_123"
    assert [tc["tool"] for tc in data["tool_calls"]] == [
        "get_trip_state",
        "compute_split_bill",
        "check_packing_and_conflicts",
    ]
    assert seen_idem == ["req_batch_1"]
    assert "DELETE /v1/conversations/conv_999" in events
    assert data["numeric_check"]["passed"] is False
    assert 99999 in data["numeric_check"]["unverified_amounts"]


def test_cowork_cleans_up_conversation_and_falls_back_to_105b():
    deleted_conv = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal deleted_conv
        if request.url.host == "chat.sarvamclaw.sarvam.ai":
            if request.url.path == "/v2/agents":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "ag_1",
                                "name": f"safar-trip-cowork-{sarvam_products._cowork_spec_hash()}",
                                "liveVersion": 1,
                                "deployState": "deployed",
                            }
                        ]
                    },
                )
            if request.url.path == "/v1/conversations" and request.method == "POST":
                return httpx.Response(201, json={"id": "conv_fail"})
            if request.url.path == "/v1/responses":
                return httpx.Response(503, json={"error": f"overloaded {FAKE_SARVAM_KEY}"})
            if request.url.path == "/v1/conversations/conv_fail" and request.method == "DELETE":
                deleted_conv = True
                return httpx.Response(204)
        if request.url.host == "api.sarvam.ai" and request.url.path == "/v2/chat/completions":
            body = json.loads(request.content)
            assert body["model"].startswith("sarvam-105b")
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "Rishikesh brief ready for 3 travellers."}}]},
            )
        return httpx.Response(404)

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        resp = client.post(
            "/api/cowork/brief",
            json={"session_id": SESSION_ID, "travellers_count": 3},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert deleted_conv is True
    assert data["used_fallback"] is True
    assert data["sarvamTrace"]["fallback"] is True
    assert data["numeric_check"]["passed"] is True
    assert "Rishikesh brief ready" in data["brief_markdown"]
    traces = sarvam_products.get_recent_traces(10)
    ma_trace = next(t for t in traces if t["endpoint"] == "/v1/responses")
    assert ma_trace["status"] == "503"
    assert "HTTP 503" in ma_trace["error"]
    assert "overloaded" in ma_trace["error"]
    assert FAKE_SARVAM_KEY not in ma_trace["error"]


# ---------------------------------------------------------------------------
# 8. Readiness matrix, trace ring buffer & budget 429 enforcement
# ---------------------------------------------------------------------------


def test_readiness_lists_all_11_and_trace_caps_at_50_without_secrets(monkeypatch):
    products = sarvam_products.get_product_readiness()
    expected = {
        "sarvam-105b",
        "token-factory",
        "sarvam-prism",
        "saaras",
        "bulbul",
        "dictate",
        "mayura-translate",
        "document-ai",
        "voice-agents",
        "content-studio",
        "cowork",
    }
    assert set(products.keys()) == expected
    assert products["voice-agents"]["ready"] is False
    assert products["dictate"]["ready"] is True

    for i in range(65):
        sarvam_products.record_trace(
            product="dictate",
            model="dictate-v1",
            endpoint=f"/v2/dictate/{i}",
            latency_ms=100 + i,
            status=200,
        )
    app = _make_app(httpx.MockTransport(lambda req: httpx.Response(200)))
    with TestClient(app) as client:
        resp = client.get("/api/sarvam/trace")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["entries"]) == 50
    assert FAKE_SARVAM_KEY not in json.dumps(data)

    # Budget exhaustion returns HTTP 429.
    monkeypatch.setenv("SARVAM_DAILY_BUDGET_INR", "0.2")
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        blocked = client.post(
            "/api/dictate",
            data={"language": "en-IN"},
            files={"file": ("a.webm", b"audio", "audio/webm")},
        )
    assert blocked.status_code == 429


# ---------------------------------------------------------------------------
# 9. MCP Server (JSON-RPC 2.0 + 5 tools + private session scoping)
# ---------------------------------------------------------------------------


def test_mcp_server_jsonrpc_and_all_5_tools():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/translate":
            return httpx.Response(
                200,
                json={"translated_text": "ନମସ୍କାର", "source_language_code": "en-IN"},
            )
        return httpx.Response(404)

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        # Invalid JSON-RPC
        assert client.post("/api/mcp", json={"foo": "bar"}).status_code == 400
        # Initialize & ping & notification
        init = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}).json()
        assert init["result"]["serverInfo"]["name"] == "safar-mcp"
        assert client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "ping"}).json()["result"] == {}
        notif = client.post("/api/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert notif.status_code == 204
        # Unknown method
        unk = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 3, "method": "nope"}).json()
        assert unk["error"]["code"] == -32601

        # tools/list returns exact 5 tools
        tools_res = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 4, "method": "tools/list"}).json()
        names = [t["name"] for t in tools_res["result"]["tools"]]
        assert names == [
            "list_supported_languages",
            "plan_trip_estimate",
            "split_group_budget",
            "translate_travel_phrase",
            "get_trip_summary",
        ]

        # 1. list_supported_languages
        langs = client.post(
            "/api/mcp",
            json={"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "list_supported_languages", "arguments": {}}},
        ).json()["result"]["structuredContent"]
        assert langs["totalCount"] == 11
        odia = next(item for item in langs["languages"] if item["code"] == "od-IN")
        assert odia["codesByEndpoint"]["dubbing"] == "or-IN"
        assert odia["codesByEndpoint"]["tts"] == "od-IN"

        # 2. plan_trip_estimate
        est = client.post(
            "/api/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "plan_trip_estimate", "arguments": {"destination_id": "rishikesh", "days": 2, "travellers": 2}},
            },
        ).json()["result"]["structuredContent"]
        assert est["currency"] == "INR"
        assert est["estimate"]["groupTotal"] == est["estimate"]["totalPerPerson"] * 2

        # 3. split_group_budget
        split = client.post(
            "/api/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "split_group_budget", "arguments": {"total_inr": 1000, "travellers": 3}},
            },
        ).json()["result"]["structuredContent"]
        assert split["per_person_inr"] == 333
        assert split["remainder_inr"] == 1
        assert split["check_sum_inr"] == 1000

        # 4. translate_travel_phrase
        tr = client.post(
            "/api/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {"name": "translate_travel_phrase", "arguments": {"phrase": "hello", "target_language": "od-IN"}},
            },
        ).json()["result"]["structuredContent"]
        assert tr["translated_text"] == "ନମସ୍କାର"
        assert tr["live"] is True

        # 5. get_trip_summary scoping: demo vs denied vs valid token
        demo = client.post(
            "/api/mcp",
            json={"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "get_trip_summary", "arguments": {}}},
        ).json()["result"]["structuredContent"]
        assert demo["scope"] == "demo"

        denied_no_tok = client.post(
            "/api/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "get_trip_summary", "arguments": {"session_id": SESSION_ID}},
            },
        ).json()["result"]
        assert denied_no_tok["isError"] is True

        denied_bad_tok = client.post(
            "/api/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "get_trip_summary",
                    "arguments": {"session_id": SESSION_ID, "session_token": OTHER_WORKSPACE_TOKEN},
                },
            },
        ).json()["result"]
        assert denied_bad_tok["isError"] is True

        allowed = client.post(
            "/api/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "get_trip_summary",
                    "arguments": {"session_id": SESSION_ID, "session_token": WORKSPACE_TOKEN},
                },
            },
        ).json()["result"]
        assert allowed["isError"] is False
        assert allowed["structuredContent"]["scope"] == "session"
        assert allowed["structuredContent"]["destination"] == "Rishikesh"


# ---------------------------------------------------------------------------
# 10. Content Studio owner-scoping, restart persistence & sanitized traces
# ---------------------------------------------------------------------------


def test_content_studio_owner_scoping_persists_and_blocks_cross_user_access(tmp_path, monkeypatch):
    db_file = tmp_path / "ownership.sqlite"
    monkeypatch.setenv("SARVAM_SPEND_DB", str(db_file))
    spend_guard.reset_default_guard()

    created_seq = {"voice": 0, "dub": 0}
    upstream_mutated: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/speech-to-text":
            return httpx.Response(
                200, json={"transcript": "I agree to clone my own voice for Safar narration."}
            )
        if request.url.path == "/v2/systemone":
            return httpx.Response(200, json={"answers": {"consent": {"noul": 0.95}}})
        if request.url.path == "/voices/create":
            created_seq["voice"] += 1
            vid = {1: "svc-guest-a", 2: "svc-guest-b", 3: "svc-owner-1"}[created_seq["voice"]]
            return httpx.Response(200, json={"voice_id": vid})
        if request.url.path == "/voices":
            return httpx.Response(
                200,
                json={
                    "voices": [
                        {"voice_id": "svc-guest-a", "name": "Guest A"},
                        {"voice_id": "svc-guest-b", "name": "Guest B"},
                        {"voice_id": "svc-owner-1", "name": "Owner"},
                        {"voice_id": "svc-legacy", "name": "Pre-existing"},
                    ]
                },
            )
        if request.url.path == "/voices/clone":
            body = json.loads(request.content)
            upstream_mutated.append(f"narrate:{body['voice_id']}")
            return httpx.Response(
                200, json={"audio_b64": base64.b64encode(b"RIFFWAVE").decode("ascii")}
            )
        if request.url.path.startswith("/voices/delete/"):
            upstream_mutated.append(f"delete:{request.url.path.split('/')[-1]}")
            return httpx.Response(200, json={"deleted": True})
        if request.url.path == "/dubbing/jobs" and request.method == "POST":
            created_seq["dub"] += 1
            jid = {1: "dub-guest-a", 2: "dub-guest-b"}[created_seq["dub"]]
            return httpx.Response(
                200, json={"job_id": jid, "upload_url": "https://blob.example.test/up"}
            )
        if request.url.host == "blob.example.test" and request.method == "PUT":
            return httpx.Response(201)
        if request.url.path.endswith("/start"):
            return httpx.Response(200, json={"status": "started"})
        if request.url.path.endswith("/live-status"):
            return httpx.Response(200, json={"status": "completed"})
        if request.url.path.endswith("/export-status"):
            return httpx.Response(200, json={"status": "completed", "exports": []})
        return httpx.Response(404)

    users = {
        "guest-a": {"id": "guest-a", "role": "guest", "isGuest": True},
        "guest-b": {"id": "guest-b", "role": "guest", "isGuest": True},
        "owner-1": {"id": "owner-1", "role": "owner", "isGuest": False},
    }

    app = FastAPI()
    app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=15.0)

    @app.middleware("http")
    async def inject_user(request, call_next):
        uid = request.headers.get("X-Test-User")
        if uid in users:
            # Mirror main.py populating request.state.auth_user.
            request.state.auth_user = users[uid]
            request.state.user_id = uid
        return await call_next(request)

    app.include_router(sarvam_products_router.router)

    def _voice_files():
        return {
            "ref_audio": ("ref.wav", b"RIFFref", "audio/wav"),
            "consent_audio": ("consent.wav", b"RIFFcon", "audio/wav"),
        }

    with TestClient(app) as client:
        # Guest A, Guest B, and Owner create voices & dub jobs.
        assert client.post(
            "/api/content-studio/voices",
            headers={"X-Test-User": "guest-a"},
            data={"name": "A", "language": "en-IN"},
            files=_voice_files(),
        ).json()["voice_id"] == "svc-guest-a"
        assert client.post(
            "/api/content-studio/voices",
            headers={"X-Test-User": "guest-b"},
            data={"name": "B", "language": "en-IN"},
            files=_voice_files(),
        ).json()["voice_id"] == "svc-guest-b"
        assert client.post(
            "/api/content-studio/voices",
            headers={"X-Test-User": "owner-1"},
            data={"name": "Owner", "language": "en-IN"},
            files=_voice_files(),
        ).json()["voice_id"] == "svc-owner-1"

        assert client.post(
            "/api/content-studio/dub",
            headers={"X-Test-User": "guest-a"},
            data={"duration_seconds": "5", "confirm_cost": "true"},
            files={"file": ("a.mp4", b"mp4", "video/mp4")},
        ).json()["job_id"] == "dub-guest-a"
        assert client.post(
            "/api/content-studio/dub",
            headers={"X-Test-User": "guest-b"},
            data={"duration_seconds": "5", "confirm_cost": "true"},
            files={"file": ("b.mp4", b"mp4", "video/mp4")},
        ).json()["job_id"] == "dub-guest-b"

        # Simulate process restart: clear cached guard so SQLite reloads fresh from disk.
        spend_guard.reset_default_guard()

        # Guest A sees ONLY Guest A's voice; Guest B sees ONLY Guest B's voice.
        a_list = client.get("/api/content-studio/voices", headers={"X-Test-User": "guest-a"}).json()
        assert [v["voice_id"] for v in a_list["voices"]] == ["svc-guest-a"]
        b_list = client.get("/api/content-studio/voices", headers={"X-Test-User": "guest-b"}).json()
        assert [v["voice_id"] for v in b_list["voices"]] == ["svc-guest-b"]

        # Guest A CANNOT narrate or delete Guest B's, Owner's, or pre-existing voices.
        for forbidden_vid in ("svc-guest-b", "svc-owner-1", "svc-legacy"):
            assert client.post(
                "/api/content-studio/narrate",
                headers={"X-Test-User": "guest-a"},
                json={"voice_id": forbidden_vid, "text": "Hi"},
            ).status_code == 403
            assert client.delete(
                f"/api/content-studio/voices/{forbidden_vid}",
                headers={"X-Test-User": "guest-a"},
            ).status_code == 403
        assert upstream_mutated == []

        # Guest A CAN narrate own voice and read own dub job, NOT Guest B's or unknown dubs.
        assert client.post(
            "/api/content-studio/narrate",
            headers={"X-Test-User": "guest-a"},
            json={"voice_id": "svc-guest-a", "text": "Hi"},
        ).status_code == 200
        assert client.get(
            "/api/content-studio/dub/dub-guest-a", headers={"X-Test-User": "guest-a"}
        ).status_code == 200
        assert client.get(
            "/api/content-studio/dub/dub-guest-b", headers={"X-Test-User": "guest-a"}
        ).status_code == 403
        assert client.get(
            "/api/content-studio/dub/dub-missing", headers={"X-Test-User": "guest-a"}
        ).status_code == 404

        # Owner sees all voices and can narrate, inspect dubs, and delete Guest A's voice.
        o_list = client.get("/api/content-studio/voices", headers={"X-Test-User": "owner-1"}).json()
        assert {v["voice_id"] for v in o_list["voices"]} == {
            "svc-guest-a",
            "svc-guest-b",
            "svc-owner-1",
            "svc-legacy",
        }
        assert client.post(
            "/api/content-studio/narrate",
            headers={"X-Test-User": "owner-1"},
            json={"voice_id": "svc-guest-a", "text": "Admin check"},
        ).status_code == 200
        assert client.get(
            "/api/content-studio/dub/dub-guest-b", headers={"X-Test-User": "owner-1"}
        ).status_code == 200
        assert client.delete(
            "/api/content-studio/voices/svc-guest-a", headers={"X-Test-User": "owner-1"}
        ).status_code == 200
        assert spend_guard.get_resource_owner("voice", "svc-guest-a") is None

        # Public trace never leaks resource IDs (voice_id / job_id).
        trace_dump = json.dumps(client.get("/api/sarvam/trace").json())
        assert "svc-guest-a" not in trace_dump
        assert "dub-guest-a" not in trace_dump
        assert "dub-guest-b" not in trace_dump


def test_content_studio_workspace_cookie_isolation_without_auth_user():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/speech-to-text":
            return httpx.Response(
                200, json={"transcript": "I agree to clone my own voice for Safar narration."}
            )
        if request.url.path == "/v2/systemone":
            return httpx.Response(200, json={"answers": {"consent": {"noul": 0.95}}})
        if request.url.path == "/voices/create":
            return httpx.Response(200, json={"voice_id": "svc-alpha"})
        if request.url.path == "/voices":
            return httpx.Response(200, json={"voices": [{"voice_id": "svc-alpha", "name": "Alpha"}]})
        return httpx.Response(404)

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client_a:
        client_a.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        assert client_a.post(
            "/api/content-studio/voices",
            data={"name": "Alpha", "language": "en-IN"},
            files={
                "ref_audio": ("ref.wav", b"RIFFref", "audio/wav"),
                "consent_audio": ("consent.wav", b"RIFFcon", "audio/wav"),
            },
        ).status_code == 200
        assert len(client_a.get("/api/content-studio/voices").json()["voices"]) == 1

    with TestClient(app) as client_b:
        client_b.cookies.set("safar_workspace", OTHER_WORKSPACE_TOKEN)
        assert client_b.get("/api/content-studio/voices").json()["voices"] == []
        assert client_b.post(
            "/api/content-studio/narrate",
            json={"voice_id": "svc-alpha", "text": "Steal"},
        ).status_code == 403
        assert client_b.delete("/api/content-studio/voices/svc-alpha").status_code == 403


def test_cowork_uses_live_snapshot_budget_and_flags_contradictions():
    live_snap = _sample_snapshot()
    live_snap["trip"]["travellers"] = 4
    live_snap["trip"]["budgetPerPerson"] = 6000
    live_snap["budget"] = {
        "transportPerPerson": 2400,
        "stayPerPerson": 14336,
        "activitiesPerPerson": 250,
        "foodEstimatePerPerson": 1520,
        "bufferPerPerson": 750,
        "totalPerPerson": 19256,
        "groupTotal": 77024,
        "deltaFromTarget": -13256,
        "isOverBudget": True,
    }

    split = sarvam_products.compute_split_bill(live_snap, 4)
    assert split["source"] == "snapshot_live_budget"
    assert split["per_person_inr"] == 19256
    assert split["group_total_inr"] == 77024
    assert split["breakdown_per_person_inr"]["stay"] == 14336
    assert split["breakdown_per_person_inr"]["buffer"] == 750
    assert split["target_per_person_inr"] == 6000
    assert split["is_over_budget"] is True
    assert split["math_verified"] is True

    conflicts = sarvam_products.compute_packing_and_conflicts(live_snap)
    assert any(
        c["type"] == "budget_overrun" and "₹13,256" in c["message"]
        for c in conflicts["conflicts"]
    )

    # Stale catalog amount (₹5,610) or false "within budget" claim MUST fail verification.
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "chat.sarvamclaw.sarvam.ai":
            return httpx.Response(503, json={"error": "down"})
        if request.url.host == "api.sarvam.ai" and request.url.path == "/v2/chat/completions":
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": "Split is ₹5,610/person and well within your ₹6,000 budget."
                            }
                        }
                    ]
                },
            )
        return httpx.Response(404)

    app = FastAPI()
    app.state.db = FakeStore({(SESSION_ID, _digest(WORKSPACE_TOKEN)): live_snap})
    app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=15.0)
    app.include_router(sarvam_products_router.router)
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        resp = client.post(
            "/api/cowork/brief",
            json={"session_id": SESSION_ID, "travellers_count": 4, "language": "en-IN"},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["split_bill"]["per_person_inr"] == 19256
    assert data["split_bill"]["group_total_inr"] == 77024
    assert data["numeric_check"]["passed"] is False
    assert 5610 in data["numeric_check"]["unverified_amounts"]
    assert data["numeric_check"]["budget_contradiction"] is True


def test_spend_guard_engine_mode_and_refund(tmp_path, monkeypatch):
    from sqlalchemy import create_engine

    monkeypatch.setenv("SARVAM_DAILY_BUDGET_INR", "5.0")
    monkeypatch.setenv("GUEST_DAILY_LIMIT", "2")
    engine = create_engine(f"sqlite:///{tmp_path}/shared.sqlite")
    try:
        g1 = SpendGuard(engine=engine)
        ok, info = g1.check_and_record("dictate", 3.0, guest_id="guest-e")
        assert ok is True
        assert info["spent_inr"] == 3.0
        assert info["guest_calls"] == 1

        # Restart simulation on same engine.
        g2 = SpendGuard(engine=engine)
        assert g2.get_spend_status()["spent_inr"] == 3.0
        ok2, _ = g2.check_and_record("dictate", 2.5, guest_id="guest-e")
        assert ok2 is False

        # Refund restores both INR spend and guest call count.
        g2.refund("dictate", 3.0, guest_id="guest-e", day=info["day"])
        st = g2.get_spend_status()
        assert st["spent_inr"] == 0.0
        assert st["total_calls"] == 0
        ok3, info3 = g2.check_and_record("dictate", 4.0, guest_id="guest-e")
        assert ok3 is True
        assert info3["guest_calls"] == 1

        # Resource ownership works on engine mode too.
        g2.record_resource_owner("voice", "v-1", "u-1")
        assert g2.get_resource_owner("voice", "v-1") == "u-1"
        assert g2.list_owned_resources("voice", "u-1") == {"v-1"}
        g2.delete_resource_owner("voice", "v-1")
        assert g2.get_resource_owner("voice", "v-1") is None
    finally:
        engine.dispose()


def test_prevalidation_refund_nan_dub_and_pdf_page_count():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/dictate":
            return httpx.Response(502, json={"error": "upstream down"})
        if request.url.path == "/doc-ai/v1/job/extract":
            return httpx.Response(200, json={"job_id": "doc_pages", "status": "pending"})
        if request.url.path == "/doc-ai/v1/job/doc_pages/status":
            return httpx.Response(200, json={"status": "completed"})
        if request.url.path == "/doc-ai/v1/job/doc_pages/results":
            return httpx.Response(200, json={"extracted": {"booking_type": "other"}, "markdown": "ok"})
        return httpx.Response(404)

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)

        # Invalid voice creation MUST NOT burn spend guard quota.
        bad_voice = client.post(
            "/api/content-studio/voices",
            data={"name": "   ", "language": "en-IN"},
            files={
                "ref_audio": ("r.wav", b"", "audio/wav"),
                "consent_audio": ("c.wav", b"", "audio/wav"),
            },
        )
        assert bad_voice.status_code == 400
        assert spend_guard.get_spend_status()["total_calls"] == 0
        assert spend_guard.get_spend_status()["spent_inr"] == 0.0

        # NaN duration_seconds MUST be rejected with 400 before charging.
        nan_dub = client.post(
            "/api/content-studio/dub",
            data={"duration_seconds": "nan", "confirm_cost": "true"},
            files={"file": ("clip.mp4", b"mp4bytes", "video/mp4")},
        )
        assert nan_dub.status_code == 400
        assert spend_guard.get_spend_status()["total_calls"] == 0

        # Upstream 502 on dictate MUST refund the provisional charge.
        fail_dict = client.post(
            "/api/dictate",
            data={"language": "en-IN"},
            files={"file": ("note.webm", b"audio", "audio/webm")},
        )
        assert fail_dict.status_code == 502
        assert spend_guard.get_spend_status()["total_calls"] == 0
        assert spend_guard.get_spend_status()["spent_inr"] == 0.0

        # Multi-page PDF MUST be billed conservatively for >1 page, not hardcoded pages=1.
        multi_pdf = b"%PDF-1.4\n1 0 obj << /Type /Pages /Count 5 >> endobj\n" + (
            b"2 0 obj << /Type /Page >> endobj\n" * 5
        )
        doc = client.post(
            "/api/documents/import",
            data={"language": "en-IN", "mode": "basic", "strategy": "extract"},
            files={"file": ("multi.pdf", multi_pdf, "application/pdf")},
        )
        assert doc.status_code == 200
        assert doc.json()["cost_estimate_inr"] == 5.0
        assert spend_guard.get_spend_status()["spent_inr"] == 5.0


def test_mcp_translate_enforces_spend_guard(monkeypatch):
    monkeypatch.setenv("SARVAM_DAILY_BUDGET_INR", "0.1")

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Should not call Sarvam translate when budget exceeded")

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        res = client.post(
            "/api/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {
                    "name": "translate_travel_phrase",
                    "arguments": {"phrase": "hello", "target_language": "hi-IN"},
                },
            },
        ).json()["result"]
        assert res["isError"] is True


def test_duration_parser_doc_idempotency_wav_dictate_and_cowork_lock():
    import asyncio
    import struct

    # Decimal hours and spaced minutes.
    assert sarvam_products._parse_duration_minutes("1.5h") == 90
    assert sarvam_products._parse_duration_minutes("0.5h") == 30
    assert sarvam_products._parse_duration_minutes("2.5 hours") == 150
    assert sarvam_products._parse_duration_minutes("45 min") == 45

    # Build a minimal uncompressed 32-second WAV (byte_rate=100, data_size=3200).
    fmt_chunk = b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, 100, 100, 1, 8)
    data_chunk = b"data" + struct.pack("<I", 3200) + (b"\x00" * 3200)
    wav_32s = b"RIFF" + struct.pack("<I", 4 + len(fmt_chunk) + len(data_chunk)) + b"WAVE" + fmt_chunk + data_chunk
    assert sarvam_products.inspect_wav_duration_seconds(wav_32s) == 32.0

    # Dictate rejects >30s WAV before charging spend guard; Document AI rejects extensionless
    # non-document MIME and includes language in Idempotency-Key.
    seen_doc_idem: list[str] = []
    create_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal create_calls
        if request.url.path == "/doc-ai/v1/job/extract":
            seen_doc_idem.append(request.headers["idempotency-key"])
            return httpx.Response(200, json={"job_id": "d1", "status": "completed"})
        if request.url.path == "/doc-ai/v1/job/d1/status":
            return httpx.Response(200, json={"status": "completed"})
        if request.url.path == "/doc-ai/v1/job/d1/results":
            return httpx.Response(200, json={"extracted": {}, "markdown": "ok"})
        if request.url.path == "/v2/agents" and request.method == "GET":
            return httpx.Response(200, json={"data": []})
        if request.url.path == "/v2/agents" and request.method == "POST":
            create_calls += 1
            return httpx.Response(201, json={"id": "ag_once", "liveVersion": 1})
        return httpx.Response(404)

    app = _make_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        client.cookies.set("safar_workspace", WORKSPACE_TOKEN)
        assert (
            client.post(
                "/api/dictate",
                data={"language": "en-IN"},
                files={"file": ("long.wav", wav_32s, "audio/wav")},
            ).status_code
            == 400
        )
        assert spend_guard.get_spend_status()["total_calls"] == 0

        assert (
            client.post(
                "/api/documents/import",
                data={"language": "en-IN"},
                files={"file": ("mystery", b"bytes", "application/octet-stream")},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/documents/import",
                data={"language": "hi-IN"},
                files={"file": ("t.pdf", b"%PDF-1.4", "application/pdf")},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/documents/import",
                data={"language": "ta-IN"},
                files={"file": ("t.pdf", b"%PDF-1.4", "application/pdf")},
            ).status_code
            == 200
        )
    assert len(seen_doc_idem) == 2 and seen_doc_idem[0] != seen_doc_idem[1]

    # Concurrent _ensure_cowork_agent calls create exactly one agent.
    async def run_concurrent():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            ids = await asyncio.gather(
                sarvam_products._ensure_cowork_agent(c, "https://cowork.test"),
                sarvam_products._ensure_cowork_agent(c, "https://cowork.test"),
            )
            return ids

    assert asyncio.run(run_concurrent()) == ["ag_once", "ag_once"]
    assert create_calls == 1



