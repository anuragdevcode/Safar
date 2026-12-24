"""Offline tests for the ServicesPool, live pricing adapters, and dynamic destinations."""

import asyncio
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from safar.agent import clear_dynamic_destinations, research
from safar.agent.language import parse
from safar.agent.planning import estimate_budget_with_live
from safar.agent.providers.base import ServiceProvider
from safar.agent.providers.pool import ServicesPool
from safar.agent.providers.pricing import (
    DuffelFlightsProvider,
    LiteApiHotelsProvider,
    SerpApiFlightsProvider,
    SerpApiHotelsProvider,
)
from safar.main import app
from safar.models import SavedTrip, Snapshot, Trip


@pytest.fixture(autouse=True)
def reset_dynamic():
    clear_dynamic_destinations()
    yield
    clear_dynamic_destinations()


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "false")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/providers.sqlite")
    with TestClient(app) as c:
        yield c


def _session(c, **trip_values):
    snap = dict(sessionId="pending", stateRevision=1, trip={"id": "dyn-trip", **trip_values})
    res = c.post("/api/sessions", json={"snapshot": snap})
    assert res.status_code == 200
    snap["sessionId"] = res.json()["sessionId"]
    return snap


def _send(c, snap, text):
    body = {
        "intent": {
            "type": "user.message",
            "intentId": uuid4().hex,
            "turnId": uuid4().hex,
            "sessionId": snap["sessionId"],
            "stateRevision": snap["stateRevision"],
            "payload": {"text": text},
        },
        "snapshot": snap,
    }
    res = c.post("/api/intents", json=body)
    assert res.status_code == 200
    return res.json()["events"]


def _action(events, name):
    return next(e["payload"] for e in events if e.get("action") == name)


class _DummyProvider(ServiceProvider):
    def __init__(self, name, tier, priority, behavior):
        super().__init__(name=name, label=name, capability="flights", tier=tier, priority=priority)
        self.behavior = behavior
        self.calls = 0

    async def query(self, **_):
        self.calls += 1
        return await self.behavior()


def test_pool_ranking_fallback_and_circuit_breaker():
    async def fail():
        raise TimeoutError("boom")

    async def live_ok():
        return {"options": [{"mode": "flight", "costPerPersonRoundTrip": 4200}], "source": "live"}

    async def est_ok():
        return {"options": [{"mode": "flight", "costPerPersonRoundTrip": 9000}], "source": "est"}

    bad = _DummyProvider("flaky-live", "live_priced", 5, fail)
    fallback = _DummyProvider("fallback-est", "estimated", 99, est_ok)
    test_pool = ServicesPool([fallback, bad])

    first = asyncio.run(test_pool.execute("flights"))
    second = asyncio.run(test_pool.execute("flights"))
    third = asyncio.run(test_pool.execute("flights"))

    assert first["source"] == "est"
    assert second["source"] == "est"
    assert third["source"] == "est"
    # Circuit breaker opens after 2 consecutive failures, skipping bad on call 3.
    assert bad.calls == 2
    assert bad.status()["circuitOpen"] is True

    live_backup = _DummyProvider("good-live", "live_priced", 20, live_ok)
    test_pool.register(live_backup)
    fourth = asyncio.run(test_pool.execute("flights"))
    assert fourth["source"] == "live"
    assert test_pool.summary_by_capability()["flights"]["livePriced"] is True


def test_language_parser_detects_global_destinations():
    snap = Snapshot(sessionId="sess_1", stateRevision=1, trip=Trip(id="t1"))
    assert (
        parse("Plan a trip to Manali from Delhi for 4 friends", snap).destinationQuery == "Manali"
    )
    assert parse("Paris for 5 days in March", snap).destinationQuery == "Paris"
    assert parse("Bali jana hai with 2 friends", snap).destinationQuery == "Bali"
    assert parse("मनाली चार दोस्त", snap).destinationQuery == "Manali"
    # Existing catalog & commands must not mis-trigger dynamic resolution.
    assert parse("Plan a trip to Rishikesh", snap).destinationId == "rishikesh"
    assert parse("Plan a trip to Rishikesh", snap).destinationQuery is None
    assert parse("Undo", snap).task == "undo"
    assert parse("Where should I go for a weekend?", snap).destinationQuery is None
    assert parse("Open journal", snap).destinationQuery is None


def test_dynamic_destination_end_to_end_and_persistence(client):
    snap = _session(client)
    events = _send(client, snap, "Plan a trip to Manali from Delhi for 3 days with 4 friends")
    dest_payload = _action(events, "setDestination")
    assert dest_payload["destinationId"] == "manali"
    profile = dest_payload["destination"]
    assert profile["name"] == "Manali"
    assert profile["isDynamic"] is True
    assert profile["transportOptions"]
    assert profile["stayOptions"]
    assert profile["experiences"]
    assert _action(events, "showTransportOptions")["options"]
    assert _action(events, "showHotels")["hotels"]
    assert _action(events, "generateItineraryView")["stops"][-1]["day"] == 3
    assert events[-1]["status"] == "idle"

    # Save dynamic trip with https cover URL and reload via workspace API.
    saved_payload = {
        **snap["trip"],
        "destinationId": "manali",
        "destinationProfile": profile,
        "customCoverImage": "https://upload.wikimedia.org/example.jpg",
        "selectedExperienceIds": _action(events, "setExperienceResults")["selectedIds"],
        "researchSteps": _action(events, "setResearchProgress")["steps"],
        "customItinerary": _action(events, "generateItineraryView")["stops"],
    }
    assert client.put("/api/trips/dyn-trip", json=saved_payload).status_code == 200
    saved = client.get("/api/workspace").json()["trips"][0]
    assert saved["destinationId"] == "manali"
    assert saved["destinationProfile"]["name"] == "Manali"

    # Unsafe image URLs must still be rejected.
    with pytest.raises(ValueError):
        SavedTrip.model_validate({**saved_payload, "customCoverImage": "javascript:alert(1)"})

    # Follow-up message against the dynamic trip works smoothly.
    snap["trip"] = {k: saved[k] for k in snap["trip"] if k in saved}
    follow = _send(client, snap, "Show itinerary")
    assert follow[-1]["status"] == "idle"


def test_services_endpoint_and_mcp_never_leak_secrets(client, monkeypatch):
    monkeypatch.setenv("DUFFEL_API_KEY", "super-secret-token-value")
    monkeypatch.setenv("SERPAPI_API_KEY", "another-secret")
    resp = client.get("/api/services")
    assert resp.status_code == 200
    text = resp.text
    assert "super-secret-token-value" not in text
    assert "another-secret" not in text
    body = resp.json()
    assert "flights" in body["capabilities"]
    assert "hotels" in body["capabilities"]
    assert "images" in body["capabilities"]
    mcp_status = research.list_service_pool()
    assert "capabilities" in mcp_status


def test_live_pricing_adapters_normalize_verified_quotes(monkeypatch):
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "true")
    monkeypatch.setenv("DUFFEL_API_KEY", "test-duffel")
    monkeypatch.setenv("SERPAPI_API_KEY", "test-serp")
    monkeypatch.setenv("LITEAPI_API_KEY", "test-lite")

    async def fake_fetch(url, **kwargs):
        if "frankfurter" in url:
            return {"rates": {"INR": 84.0}}
        if "duffel.com" in url:
            return {
                "data": {
                    "offers": [
                        {
                            "total_amount": "200.00",
                            "total_currency": "USD",
                            "owner": {"name": "Air India"},
                            "slices": [
                                {
                                    "duration": "PT2H15M",
                                    "segments": [
                                        {
                                            "departing_at": "2027-02-10T09:10:00",
                                            "arriving_at": "2027-02-10T11:25:00",
                                        }
                                    ],
                                }
                            ],
                        }
                    ]
                }
            }
        if "serpapi.com" in url and kwargs["params"]["engine"] == "google_flights":
            return {
                "best_flights": [
                    {
                        "price": 7850,
                        "total_duration": 135,
                        "flights": [
                            {
                                "airline": "IndiGo",
                                "departure_airport": {"time": "2027-02-10 08:00"},
                                "arrival_airport": {"time": "2027-02-10 10:15"},
                            }
                        ],
                    }
                ]
            }
        if "serpapi.com" in url and kwargs["params"]["engine"] == "google_hotels":
            return {
                "properties": [
                    {
                        "name": "Taj Lakefront",
                        "neighborhood": "Old City",
                        "overall_rating": 4.7,
                        "rate_per_night": {"extracted_lowest": 6000},
                        "gps_coordinates": {"latitude": 15.3, "longitude": 74.1},
                        "amenities": ["Pool", "Wi-Fi"],
                    }
                ]
            }
        if "liteapi.travel" in url:
            return {
                "data": [
                    {
                        "name": "Grand Stay",
                        "roomTypes": [{"offerRetailRate": {"amount": 100.0, "currency": "USD"}}],
                    }
                ]
            }
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr("safar.agent.providers.pricing.fetch_json", fake_fetch)
    monkeypatch.setattr("safar.agent.providers.geo.fetch_json", fake_fetch)

    common = dict(
        origin="Delhi",
        origin_coords={"lat": 28.6692, "lng": 77.2295},
        dest_id="goa",
        dest_name="Goa",
        dest_coords={"lat": 15.2993, "lng": 74.124},
        start_date="2027-02-10",
        days=3,
        travellers=2,
    )
    duffel = asyncio.run(DuffelFlightsProvider().query(**common))
    assert duffel["confidence"] == "verified"
    assert duffel["options"][0]["costPerPersonRoundTrip"] == 8400
    assert duffel["options"][0]["bookingUrl"].startswith("https://www.google.com/travel/flights")

    serp_fl = asyncio.run(SerpApiFlightsProvider().query(**common))
    assert serp_fl["confidence"] == "verified"
    assert serp_fl["options"][0]["costPerPersonRoundTrip"] == 7850

    serp_ht = asyncio.run(SerpApiHotelsProvider().query(**common))
    assert serp_ht["confidence"] == "verified"
    assert serp_ht["hotels"][0]["costPerPersonPerNight"] == 3000

    lite_ht = asyncio.run(LiteApiHotelsProvider().query(**common))
    assert lite_ht["confidence"] == "verified"
    assert lite_ht["hotels"][0]["costPerPersonPerNight"] == 2100

    # Verify live quotes drive deterministic INR budget calculation.
    t = Trip(
        id="live-budget",
        destinationId="rishikesh",
        days=3,
        travellers=2,
        transportMode="flight",
        stayStyle="hostel",
    )
    cost = estimate_budget_with_live(
        t, transport_options=serp_fl["options"], stay_options=serp_ht["hotels"]
    )
    assert cost["transportPerPerson"] == 7850
    assert cost["stayPerPerson"] == 6000


def test_manali_disambiguation_and_poi_noise_filter(client):
    from safar.agent.providers.activities import _is_travel_poi

    snap = _session(client)
    events = _send(client, snap, "Plan a trip to Manali from Delhi for 3 days")
    profile = _action(events, "setDestination")["destination"]
    assert profile["region"] == "Himachal Pradesh"
    assert abs(profile["coords"]["lat"] - 32.2396) < 0.05
    assert not _is_travel_poi("Chennai North Lok Sabha constituency", "Electoral area")
    assert not _is_travel_poi("Manali Refinery", "Petrochemical complex")
    assert _is_travel_poi("Hidimba Devi Temple", "Ancient cave temple surrounded by cedar forest.")
