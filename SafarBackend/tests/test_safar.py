import asyncio
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from safar.agent import research
from safar.agent.language import parse
from safar.agent.planning import estimate_budget, itinerary, minutes, preview
from safar.main import app
from safar.models import PLACES, Snapshot, Trip


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "false")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/test.sqlite")
    with TestClient(app) as c:
        yield c


def session(c, **values):
    s = dict(sessionId="pending", stateRevision=1, trip={"id": "test-trip", **values})
    r = c.post("/api/sessions", json=dict(snapshot=s))
    assert r.status_code == 200
    s["sessionId"] = r.json()["sessionId"]
    return s


def frame(s, kind="message", **payload):
    return dict(
        intent=dict(
            type="user." + kind,
            intentId=uuid4().hex,
            turnId=uuid4().hex,
            sessionId=s["sessionId"],
            stateRevision=s["stateRevision"],
            payload=payload,
        ),
        snapshot=s,
    )


def send(c, s, kind="message", **payload):
    r = c.post("/api/intents", json=frame(s, kind, **payload))
    assert r.status_code == 200
    return r.json()["events"]


def action(events, key):
    return next(x["payload"] for x in events if x.get("action") == key)


@pytest.mark.parametrize("place", PLACES)
def test_plan(client, place):
    s = session(client)
    request = frame(
        s,
        text=f"Plan a trip to {place} from Delhi with four friends in March for 4 days at ₹6,000 each",
    )
    result = client.post("/api/intents", json=request).json()["events"]
    assert result == client.post("/api/intents", json=request).json()["events"]
    assert all(e["turnId"] == request["intent"]["turnId"] for e in result)
    assert len({e["eventId"] for e in result}) == len(result)
    assert action(result, "setDestination")["destinationId"] == place
    patch = action(result, "updateTripDetails")
    assert (patch["travellers"], patch["month"], patch["days"], patch["budgetPerPerson"]) == (
        4,
        "March",
        4,
        6000,
    )
    assert action(result, "showHotels")["hotels"]
    assert action(result, "showTransportOptions")["options"]
    assert action(result, "generateItineraryView")["stops"][-1]["day"] == 4
    assert result[-1]["status"] == "idle"


def test_language_and_edits(client):
    s = session(
        client, destinationId="rishikesh", selectedExperienceIds=["exp-rafting", "exp-aarti"]
    )
    d = parse("दिल्ली से ऋषिकेश चार दोस्त फरवरी में बस", Snapshot.model_validate(s))
    assert (d.origin, d.destinationId, d.travellers, d.month, d.transportMode) == (
        "Delhi",
        "rishikesh",
        4,
        "February",
        "bus",
    )
    e = send(client, s, "voice", text="Switch to bus and remove rafting")
    assert e[0]["type"] == "agent.transcript"
    assert action(e, "updateTripDetails")["transportMode"] == "bus"
    assert action(e, "setExperienceResults")["selectedIds"] == ["exp-aarti"]
    assert (
        action(send(client, s, text="Open journal"), "generateItineraryView")["view"] == "journal"
    )
    assert action(send(client, s, text="Undo"), "undoTrip") == {}
    assert (
        action(send(client, s, text="Tell me about Kunjapuri"), "highlightLocation")["targetId"]
        == "exp-kunjapuri"
    )
    e = send(client, s, text="I have ₹6,000 and a free weekend. Where should I go?")
    assert len(action(e, "setCandidateDestinations")["destinationIds"]) >= 2


def test_session_boundary_and_validation(client):
    s = session(client)
    path = f"/api/sessions/{s['sessionId']}/snapshot"
    assert client.put(path, json={**s, "stateRevision": 9}).json()["accepted"]
    assert not client.put(path, json=s).json()["accepted"]
    assert send(client, s, text="Delhi")[0]["code"] == "stale"
    bad = frame(s, text="test")
    bad["intent"]["sessionId"] = "another"
    assert client.post("/api/intents", json=bad).status_code == 422
    assert client.post("/api/intents", json=frame(s, text="x" * 2001)).status_code == 422
    assert client.get(path, headers={"Origin": "https://other.example"}).status_code == 403
    client.cookies.clear()
    assert client.get(path).status_code == 401
    session(client)
    assert client.get(path).status_code == 404


def test_saves(client):
    s = session(client, destinationId="jaipur")
    profile = {"homeCity": "Delhi", "dietary": "Vegan", "ttsEnabled": False}
    assert client.put("/api/profile", json=profile).is_success
    assert client.put("/api/trips/test-trip", json=s["trip"]).is_success
    session(client)
    state = client.get("/api/workspace").json()
    assert state["profile"].items() >= profile.items() and state["trips"][0]["id"] == "test-trip"
    assert client.delete("/api/trips/test-trip").is_success
    assert not client.get("/api/workspace").json()["trips"]


def test_preview_explicit_single_use(client):
    s = session(client, destinationId="rishikesh", travellers=4)
    s["budget"] = {"totalPerPerson": 1}
    e = send(client, s, "booking.request")
    draft = action(e, "showBookingPreview")["preview"]
    assert draft["groupTotal"] == 4 * sum(x["amountPerPerson"] for x in draft["items"]) > 4
    token = next(x["confirmation"]["id"] for x in e if "confirmation" in x)
    s["pendingConfirmationId"] = token
    assert not any(
        x["type"] == "agent.preview.resolved" for x in send(client, s, text="Yes, confirm")
    )

    def confirm():
        return send(client, s, "confirmation.respond", confirmationId=token, approved=True)[0]

    s["trip"]["days"] = 5
    assert confirm()["code"] == "preview_expired"
    s["trip"]["days"] = 2
    assert confirm()["reference"].startswith("SAMPLE-")
    assert confirm()["code"] == "preview_expired"
    assert (
        client.post(
            "/api/intents",
            json=frame(s, "confirmation.respond", approved="yes", confirmationId=token),
        ).status_code
        == 422
    )


def test_websocket_cancel(client, monkeypatch):
    async def slow(*args, **kwargs):
        await asyncio.sleep(5)

    monkeypatch.setattr("safar.agent.orchestrator.decide", slow)
    s = session(client)
    with client.websocket_connect("/ws/safar?sessionId=" + s["sessionId"]) as ws:
        ws.send_json({"type": "client.ping", "ts": 42})
        assert ws.receive_json() == dict(type="server.pong", ts=42)
        ws.send_json({"type": "client.intent"})
        assert ws.receive_json()["code"] == "invalid_frame"
        turn = frame(s, text="Plan a trip")
        ws.send_json({"type": "client.intent", **turn})
        assert ws.receive_json()["status"] == "understanding"
        ws.send_json(
            dict(
                type="client.cancel_turn", sessionId=s["sessionId"], turnId=turn["intent"]["turnId"]
            )
        )
        assert ws.receive_json()["type"] == "agent.cancelled"


def test_budgets_and_times():
    for place, dest in PLACES.items():
        for tr in dest["transportOptions"]:
            for days in [1, 2, 3, 5]:
                t = Trip(
                    id="trip",
                    destinationId=place,
                    days=days,
                    transportMode=tr["mode"],
                    selectedExperienceIds=[a["id"] for a in dest["experiences"]],
                )
                cost = estimate_budget(t)
                assert cost["groupTotal"] == preview(t)["totalPerPerson"] * t.travellers
                assert cost["foodEstimatePerPerson"] >= 240 * days
                stops, missing = itinerary(t)
                assert len(missing) + sum("experienceId" in a for a in stops) == len(
                    t.selectedExperienceIds
                )
                assert stops[-1]["day"] == days
                for a, b in zip(stops[1:-1], stops[2:], strict=True):
                    if a["day"] == b["day"]:
                        assert minutes(a["time"]) + minutes(a["duration"]) <= minutes(b["time"])


def test_provider_fallback(monkeypatch):
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "true")

    async def fail(*args):
        raise TimeoutError

    monkeypatch.setattr(research, "fetch", fail)
    monkeypatch.setattr("safar.agent.providers.geo.fetch_json", fail)
    assert (
        asyncio.run(research.get_weather("jaipur", "February"))["source"] == "Safar seasonal sample"
    )
    assert asyncio.run(research.calculate_route("rishikesh", "bus"))["points"]
    assert (
        asyncio.run(research.calculate_route("jaipur", "bus", "Pune"))["points"][0]["lat"] == 18.52
    )
    assert asyncio.run(research.calculate_route("jaipur", "bus", "Unknown"))["points"] == []


def test_date_and_forecast(client, monkeypatch):
    from datetime import date, timedelta

    from safar.models import Decision

    s = session(client)
    patch = action(send(client, s, text="Rishikesh for a trip on 2027-03-01"), "updateTripDetails")
    assert patch["startDate"] == "2027-03-01" and patch["month"] == "March"
    with pytest.raises(ValueError):
        Decision.model_validate({"startDate": "2027-02-29"})
    calls = []

    async def check(url, params):
        calls.append(url)
        return {"daily": {"temperature_2m_max": [19, 20], "temperature_2m_min": [9, 11]}}

    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "true")
    monkeypatch.setattr(research, "fetch", check)
    for days, endpoint in [(2, "forecast"), (30, "archive")]:
        start = date.today() + timedelta(days=days)
        data = asyncio.run(
            research.get_weather(
                "jaipur", start.strftime("%B"), start_date=start.isoformat(), days=2
            )
        )
        assert calls[-1].endswith(endpoint)
        assert data["weather"]["tempLow"] == 10


def test_ui_contract(client, tmp_path):
    import json
    import subprocess

    from safar.models import ROOT

    ui = ROOT.parent / "SafarUI"
    esbuild = ui / "node_modules/.bin/esbuild"
    if not esbuild.exists():
        pytest.skip("Run npm ci in SafarUI to enable the UI contract suite")
    dest = tmp_path / "contract.cjs"
    subprocess.run(
        [
            esbuild,
            ROOT / "tests/ui_contract.ts",
            "--bundle",
            "--platform=node",
            f"--outfile={dest}",
        ],
        check=True,
    )
    journeys = {}
    costs = []
    for place, d in PLACES.items():
        s = session(client)
        journeys[place] = send(client, s, text=f"Plan a 4 day itinerary in {place} with 4 people")
        for transit in d["transportOptions"]:
            for stay in d["stayOptions"]:
                for days in [1, 2, 3, 4, 14]:
                    t = Trip(
                        id="trip",
                        destinationId=place,
                        transportMode=transit["mode"],
                        stayStyle=stay["style"],
                        days=days,
                        travellers=4,
                        selectedExperienceIds=[a["id"] for a in d["experiences"]],
                    )
                    costs.append({"trip": t.model_dump(), "expected": estimate_budget(t)})
    subprocess.run(
        ["node", dest],
        input=json.dumps(dict(journeys=journeys, costs=costs)),
        text=True,
        check=True,
    )


def test_manual_intents(client):
    s = session(client, destinationId="rishikesh", selectedExperienceIds=["exp-rafting"])
    for kind, payload in {
        "trip.update": {"travellers": 2},
        "destination.select": {"destinationId": "jaipur"},
        "transport.select": {"mode": "train"},
        "stay.select": {"style": "hostel"},
        "experience.toggle": {"experienceId": "exp-rafting", "selected": True},
        "experience.save": {"experienceId": "exp-rafting"},
        "experience.dismiss": {"experienceId": "exp-aarti"},
        "map.select": {"experienceId": "exp-rafting"},
        "inspiration.submit": {"matchedDestinationId": "landour"},
        "itinerary.edit": {"operation": "reorder"},
        "cover.select": {"url": "/images/jaipur.jpg"},
        "undo": {},
        "retry": {},
    }.items():
        events = send(client, s, kind, **payload)
        assert events[-1].get("status") == "idle", kind
        assert all(e["type"] != "agent.error" for e in events)


def test_balanced_rishikesh_schedule():
    t = Trip(
        id="trip",
        destinationId="rishikesh",
        days=3,
        transportMode="bus",
        selectedExperienceIds=["exp-kunjapuri", "exp-neergarh", "exp-rafting", "exp-food-walk"],
    )
    stops, missing = itinerary(t)
    assert not missing
    assert {s["day"] for s in stops if s.get("experienceId")} == {1, 2, 3}


def test_sarvam_model_stack_configuration(monkeypatch):
    from safar import config

    for name in (
        "SARVAM_STT_MODEL",
        "SARVAM_STT_MODE",
        "SARVAM_STT_LANGUAGE",
        "SARVAM_LLM_MODEL",
        "SARVAM_TTS_MODEL",
        "SARVAM_TTS_SPEAKER",
    ):
        monkeypatch.delenv(name, raising=False)
    assert config.sarvam_models() == {
        "stt": "saaras:v4",
        "llm": "sarvam-105b-conversations",
        "tts": "bulbul:v4-flash",
    }
    assert config.stt_mode() == "codemix"
    assert config.stt_language() == "unknown"
    assert config.tts_speaker() == "aparna_en_companion"
    monkeypatch.setenv("SARVAM_LLM_MODEL", "sarvam-105b")
    assert config.llm_model() == "sarvam-105b"


def test_sarvam_stays_off_without_opt_in(tmp_path, monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.delenv("SAFAR_ENABLE_SARVAM", raising=False)
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "false")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/local.sqlite")
    with TestClient(app) as c:
        r = c.post(
            "/api/sessions",
            json=dict(snapshot=dict(sessionId="pending", stateRevision=1, trip=dict(id="trip"))),
        )
        assert r.status_code == 200
        assert r.json()["sarvam"] is False
        assert c.get("/health").json()["sarvam"] is False
        assert (
            c.post("/api/voice/speak", json=dict(text="Hello", language="en-IN")).status_code == 503
        )
        events = c.post(
            "/api/intents",
            json=frame(
                dict(sessionId=r.json()["sessionId"], stateRevision=1, trip=dict(id="trip")),
                text="Plan a trip to Rishikesh",
            ),
        ).json()["events"]
        assert any(e.get("action") == "setDestination" for e in events)


def test_saved_plan_roundtrip(client):
    s = session(client)
    events = send(client, s, text="Plan a trip to Japan with four people")
    trip = {
        **s["trip"],
        **action(events, "updateTripDetails"),
        "destinationId": "japan",
        "selectedExperienceIds": action(events, "setExperienceResults")["selectedIds"],
        "researchSteps": action(events, "setResearchProgress")["steps"],
        "customItinerary": action(events, "generateItineraryView")["stops"],
        "packingList": [{**a, "checked": True} for a in PLACES["japan"]["packingBase"]],
    }
    assert client.put("/api/trips/test-trip", json=trip).is_success
    saved = client.get("/api/workspace").json()["trips"][0]
    assert saved["packingList"][0]["checked"]
    assert saved["transportMode"] == "flight"
    s["trip"] = saved
    assert send(client, s, text="Show itinerary")[-1]["status"] == "idle"


def test_dynamic_parsing_provenance_and_ui_actions(client):
    from datetime import UTC, datetime, timedelta

    from safar.agent import clear_dynamic_destinations, register_destination
    from safar.agent.planning import minutes, nights, preview, worst_provenance
    from safar.models import SavedTrip

    # Multi-word origin, dynamic compare, sort, refresh, hotel mapping, no substring false hit.
    d_origin = parse(
        "Plan a trip from San Francisco to Tokyo", Snapshot.model_validate(session(client))
    )
    assert d_origin.origin == "San Francisco"
    assert d_origin.destinationId == "japan" or d_origin.destinationQuery == "Tokyo"

    d_cmp = parse("Compare Kyoto and Bali", Snapshot.model_validate(session(client)))
    assert d_cmp.task == "compare" and d_cmp.compareQueries == ["Kyoto", "Bali"]

    d_sort = parse("Show cheapest flights to Paris", Snapshot.model_validate(session(client)))
    assert (
        d_sort.destinationQuery == "Paris"
        and d_sort.sortBy == "cheapest"
        and d_sort.view == "tickets"
    )

    d_ref = parse("Refresh live prices", Snapshot.model_validate(session(client)))
    assert d_ref.refreshLivePrices is True and d_ref.task == "refresh"

    d_hotel = parse("Book a hotel in Goa", Snapshot.model_validate(session(client)))
    assert d_hotel.stayStyle == "guesthouse"

    d_goal = parse("What is my travel goal?", Snapshot.model_validate(session(client)))
    assert d_goal.destinationId is None

    # Safe time parsing & overnight check.
    assert minutes("Varies") == 9 * 60
    assert (
        nights(Trip(id="t", days=3), {"mode": "bus", "departure": "20:00", "arrival": "22:00"}) == 2
    )
    assert (
        nights(Trip(id="t", days=3), {"mode": "bus", "departure": "21:30", "arrival": "04:30"}) == 1
    )

    # Sandbox quotes MUST never be labeled verified/live.
    wp = worst_provenance(
        [
            {
                "provenance": {
                    "status": "sandbox",
                    "provider": "Duffel",
                    "source": "Duffel test",
                    "isSandbox": True,
                    "retrievedAt": "2026-12-25T00:00:00Z",
                }
            },
            {
                "provenance": {
                    "status": "live",
                    "provider": "SerpApi",
                    "source": "SerpApi",
                    "isSandbox": False,
                    "retrievedAt": "2026-12-25T00:00:00Z",
                }
            },
        ]
    )
    assert wp["status"] == "sandbox" and wp["isSandbox"] is True

    fake_profile = {
        "id": "kyoto-test",
        "name": "Kyoto",
        "region": "Kansai",
        "country": "Japan",
        "coords": {"lat": 35.01, "lng": 135.76},
        "coordLabel": "35.01° N, 135.76° E",
        "tagline": "Historic temples",
        "heroImage": "/images/destination-default.svg",
        "galleryImages": ["/images/destination-default.svg"],
        "idealFor": ["culture"],
        "distanceFromDelhiKm": 5200,
        "typicalWeekendBudget": 45000,
        "defaultDays": 4,
        "bestMonths": ["April", "November"],
        "weather": {
            "default": {
                "monthLabel": "April",
                "tempLow": 10,
                "tempHigh": 20,
                "summary": "Mild",
                "crowdNote": "Busy",
                "confidence": "estimated",
            }
        },
        "localFoodNote": "Ramen",
        "dietaryNote": "Ask venues",
        "accessibilityNote": "Flat central paths",
        "isDynamic": True,
        "pricingExpiresAt": (datetime.now(UTC) + timedelta(minutes=25)).isoformat(),
        "transportOptions": [
            {
                "id": "tr-fl-1",
                "mode": "flight",
                "label": "Sandbox Air",
                "operatorNote": "Test",
                "departure": "08:00",
                "arrival": "18:00",
                "duration": "7h",
                "costPerPersonRoundTrip": 32000,
                "oneWayCost": 16000,
                "confidence": "estimated",
                "pros": "Sandbox test",
                "routePoints": [{"lat": 28.55, "lng": 77.1}, {"lat": 35.01, "lng": 135.76}],
                "originHub": "DEL",
                "destinationHub": "KIX",
                "provenance": {
                    "status": "sandbox",
                    "provider": "Duffel",
                    "source": "Duffel sandbox",
                    "isSandbox": True,
                    "retrievedAt": datetime.now(UTC).isoformat(),
                },
            }
        ],
        "stayOptions": [
            {
                "id": "st-1",
                "style": "guesthouse",
                "name": "Kyoto Machiya",
                "area": "Gion",
                "summary": "Calm stay",
                "costPerPersonPerNight": 4000,
                "confidence": "estimated",
                "coords": {"lat": 35.00, "lng": 135.77},
                "image": "/images/destination-default.svg",
                "amenities": ["Wifi"],
                "comfort": "Balanced",
            }
        ],
        "experiences": [],
        "packingBase": [],
        "keywords": ["kyoto"],
        "visualCue": "Temples",
    }
    register_destination(fake_profile)
    try:
        draft = preview(
            Trip(
                id="t",
                destinationId="kyoto-test",
                transportMode="flight",
                stayStyle="guesthouse",
                days=4,
            )
        )
        assert draft["confidence"] == "estimated"
        assert draft["provenance"]["isSandbox"] is True
        assert "sandbox" in draft["disclaimer"].lower()

        s = session(client)
        events = send(client, s, text="Show cheapest flights to kyoto-test")
        assert action(events, "setDestination")["view"] == "tickets"
        meta = action(events, "patchDestinationMeta")
        assert isinstance(meta.get("weather"), dict) and "monthLabel" not in meta["weather"]
        assert "pricingExpiresAt" in meta
        assert any(e.get("action") == "highlightCard" for e in events)
        reply = next(e["text"] for e in events if e["type"] == "agent.message.complete")
        assert ".env" not in reply
        assert "sandbox" in reply.lower()

        # SavedTrip rejects poisoned URLs inside destinationProfile.
        bad_profile = {**fake_profile, "heroImage": "javascript:alert(1)"}
        with pytest.raises(ValueError):
            SavedTrip.model_validate(
                {"id": "t", "destinationId": "kyoto-test", "destinationProfile": bad_profile}
            )
    finally:
        clear_dynamic_destinations()


def test_money_indian_grouping_and_switch_resets_stale_defaults(client):
    from safar.agent.orchestrator import _sanitize_booking_preview, money

    assert money(295214) == "₹2,95,214"
    assert money(77024) == "₹77,024"
    assert money(12345678) == "₹1,23,45,678"
    assert money(-13256) == "-₹13,256"

    # Booking preview sanitizer strips null optional keys in provenance (Zod compatibility).
    sanitized = _sanitize_booking_preview(
        {
            "id": "p1",
            "destinationName": "Rishikesh",
            "origin": "Delhi",
            "datesLabel": "February, 3 days",
            "travellers": 2,
            "items": [
                {
                    "id": "transport",
                    "kind": "transport",
                    "label": "Train",
                    "detail": "Round trip",
                    "amountPerPerson": 1200,
                    "confidence": "estimated",
                    "provenance": {
                        "status": "estimate",
                        "provider": "Safar",
                        "source": "Catalog",
                        "isSandbox": False,
                        "retrievedAt": "2026-12-27T00:00:00Z",
                        "disclaimer": None,
                    },
                }
            ],
            "totalPerPerson": 1200,
            "groupTotal": 2400,
            "currency": "INR",
            "confidence": "estimated",
            "cancellationPolicy": "Check terms.",
            "disclaimer": "Sample only.",
            "provenance": {
                "status": "estimate",
                "provider": "Safar",
                "source": "Catalog",
                "isSandbox": False,
                "retrievedAt": "2026-12-27T00:00:00Z",
                "disclaimer": None,
            },
        }
    )
    assert "disclaimer" not in sanitized["provenance"]
    assert "disclaimer" not in sanitized["items"][0]["provenance"]

    # Switching from Rishikesh (Feb, train, ₹6,000) to Japan (no month/mode/budget given)
    # resets stale budget/mode/month defaults cleanly and avoids duplicate ResearchStrip source labels.
    s = session(
        client,
        destinationId="rishikesh",
        month="February",
        startDate="2027-02-14",
        transportMode="train",
        budgetPerPerson=6000,
    )
    events = send(client, s, text="Plan a 4-day trip to Japan from Delhi")
    patch = action(events, "updateTripDetails")
    assert patch["transportMode"] == "flight"
    assert patch["budgetPerPerson"] == PLACES["japan"]["typicalWeekendBudget"]
    assert patch["month"] == PLACES["japan"]["bestMonths"][0]
    assert patch["startDate"] is None
    reply = next(e["text"] for e in events if e["type"] == "agent.message.complete")
    assert "₹6,000" not in reply
    assert "train" not in reply.lower()
    assert "February" not in reply
    steps = action(events, "setResearchProgress")["steps"]
    for step in steps:
        if step.get("source"):
            assert not step["detail"].startswith(step["source"])

    # resolve_month_date returns a future ISO date matching the requested month.
    resolved = research.resolve_month_date("April", "2025-02-10")
    assert resolved is not None and resolved.endswith("-04-15")
    assert research.resolve_month_date("March", "2027-02-14").endswith("-03-15")
    assert research.resolve_month_date("March", "2027-03-22") == "2027-03-22"


def test_save_trip_does_not_poison_global_destinations_and_safe_url_blocks_protocol_relative(client):
    from safar.agent import get_destination
    from safar.models import DynamicDestinationProfile, _safe_url
    from safar.storage import is_pricing_fresh

    assert _safe_url("//evil.example/phish") is False
    assert _safe_url("/\\evil.example/phish") is False
    assert _safe_url("/images/jaipur.jpg") is True
    assert _safe_url("https://example.com/ok") is True

    # Far-future pricingExpiresAt is rejected by model and treated as stale by storage.
    with pytest.raises(ValueError):
        DynamicDestinationProfile(
            id="far-future",
            name="Far Future",
            coords={"lat": 0, "lng": 0},
            pricingExpiresAt="9999-12-31T23:59:59Z",
        )
    assert (
        is_pricing_fresh({"isDynamic": True, "pricingExpiresAt": "9999-12-31T23:59:59Z"})
        is False
    )

    session(client)
    slug = "poison-check-dest"
    r = client.put(
        "/api/trips/t-poison",
        json={
            "id": "t-poison",
            "destinationId": slug,
            "destinationName": "Goa",
            "destinationProfile": {
                "id": slug,
                "name": "Goa POISONED",
                "coords": {"lat": 15.3, "lng": 74.1},
                "heroImage": "https://example.com/hero.jpg",
                "extraEvil": "should-be-dropped",
                "transportOptions": [],
                "stayOptions": [],
                "experiences": [],
            },
        },
    )
    assert r.status_code == 200
    assert get_destination(slug) is None
    saved = client.get("/api/workspace").json()["trips"][0]
    assert "extraEvil" not in saved["destinationProfile"]
    assert saved["destinationProfile"]["name"] == "Goa POISONED"


def test_voice_ws_rejects_oversized_text_input(client):
    s = session(client)
    with client.websocket_connect(f"/ws/voice?sessionId={s['sessionId']}") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "text_input", "text": "x" * 2001})
        msg = ws.receive_json()
        assert msg["type"] == "error"


def test_store_enables_wal_and_sync_enforces_owner(client):
    from safar.models import Snapshot

    with app.state.db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA journal_mode").scalar().lower() == "wal"

    s = session(client)
    snap = Snapshot.model_validate({**s, "stateRevision": 5})
    assert asyncio.run(app.state.db.sync(snap, owner="wrong-owner")) is False
    assert asyncio.run(app.state.db.session(s["sessionId"], "wrong-owner")) is None



