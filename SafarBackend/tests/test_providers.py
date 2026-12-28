"""Offline tests for the ServicesPool, live/sandbox/open/estimate adapters, and dynamic destinations."""

import asyncio
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from safar import config
from safar.agent import clear_dynamic_destinations, research
from safar.agent.language import parse
from safar.agent.planning import (
    estimate_budget,
    estimate_budget_with_live,
    format_inr,
    preview,
    worst_provenance,
)
from safar.agent.providers import activities, base, geo, images, pricing
from safar.agent.providers.base import ServiceProvider
from safar.agent.providers.pool import ServicesPool
from safar.agent.providers.pricing import (
    DuffelFlightsProvider,
    EstimatedBusesProvider,
    EstimatedTrainsProvider,
    LiteApiHotelsProvider,
    OverpassHotelsProvider,
    RapidApiIrctcProvider,
    SerpApiFlightsProvider,
    SerpApiHotelsProvider,
)
from safar.main import app
from safar.models import SavedTrip, Snapshot, Trip


@pytest.fixture(autouse=True)
def reset_dynamic():
    clear_dynamic_destinations()
    base.clear_caches()
    yield
    clear_dynamic_destinations()
    base.clear_caches()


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
    assert bad.calls == 2
    assert bad.status()["circuitOpen"] is True

    live_backup = _DummyProvider("good-live", "live_priced", 20, live_ok)
    test_pool.register(live_backup)
    fourth = asyncio.run(test_pool.execute("flights"))
    assert fourth["source"] == "live"
    assert test_pool.summary_by_capability()["flights"]["livePriced"] is True


def test_parallel_same_host_pacing_never_trips_cooldown(monkeypatch):
    calls = []

    class _FakeResponse:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    class _FakeClient:
        def __init__(self, *_, **__):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def request(self, method, url, params=None, json=None):
            calls.append((url, params))
            await asyncio.sleep(0.02)
            return _FakeResponse({"ok": True, "engine": (params or {}).get("engine")})

    monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)

    async def run():
        return await asyncio.gather(
            base.fetch_json(
                "https://serpapi.com/search.json",
                params={"engine": "google_flights"},
                cache=False,
            ),
            base.fetch_json(
                "https://serpapi.com/search.json",
                params={"engine": "google_hotels"},
                cache=False,
            ),
        )

    res_a, res_b = asyncio.run(run())
    assert res_a["engine"] == "google_flights"
    assert res_b["engine"] == "google_hotels"
    assert len(calls) == 2


def test_language_parser_detects_global_destinations():
    snap = Snapshot(sessionId="sess_1", stateRevision=1, trip=Trip(id="t1"))
    assert (
        parse("Plan a trip to Manali from Delhi for 4 friends", snap).destinationQuery == "Manali"
    )
    assert parse("Paris for 5 days in March", snap).destinationQuery == "Paris"
    assert parse("Bali jana hai with 2 friends", snap).destinationQuery == "Bali"
    assert parse("मनाली चार दोस्त", snap).destinationQuery == "Manali"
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
    assert profile["countryCode"] == "IN"
    assert profile["distanceFromOriginKm"] > 300
    assert profile["pricingSummary"]["flights"]["status"] == "estimate"
    assert profile["pricingSummary"]["hotels"]["status"] == "estimate"
    assert profile["pricingExpiresAt"]
    assert profile["transportOptions"]
    assert profile["stayOptions"]
    assert profile["experiences"]
    assert all(t["provenance"]["status"] == "estimate" for t in profile["transportOptions"])
    assert all(s["provenance"]["status"] == "estimate" for s in profile["stayOptions"])
    assert all(a["costPerPerson"] == 0 for a in profile["experiences"])
    assert _action(events, "showTransportOptions")["options"]
    assert _action(events, "showHotels")["hotels"]
    assert _action(events, "generateItineraryView")["stops"][-1]["day"] == 3
    assert events[-1]["status"] == "idle"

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

    with pytest.raises(ValueError):
        SavedTrip.model_validate({**saved_payload, "customCoverImage": "javascript:alert(1)"})

    snap["trip"] = {k: saved[k] for k in snap["trip"] if k in saved}
    follow = _send(client, snap, "Show itinerary")
    assert follow[-1]["status"] == "idle"


def test_manali_benchmark_plan_uses_curated_route_and_rich_itinerary(client):
    snap = _session(client)
    events = _send(client, snap, "Plan me 4 four day trip from Delhi to Manali for 4 people")
    profile = _action(events, "setDestination")["destination"]

    # Honest route reality: Manali has no railway station, so rail goes to a real railhead.
    guidance = profile["routeGuidance"]
    assert "no railway station" in guidance["summary"].lower()
    assert all(
        "Manali Station" not in str(t["destinationHub"]) for t in profile["transportOptions"]
    )
    rail = next(t for t in profile["transportOptions"] if t["mode"] == "train")
    assert "Chandigarh" in rail["destinationHub"] and "taxi/bus" in rail["destinationHub"]
    assert "no railway station" in rail["operatorNote"].lower()
    bus = next(o for o in profile["transportOptions"] if o["mode"] == "bus")
    assert "Chandigarh" in bus["operatorNote"] or "Bilaspur" in bus["operatorNote"]
    flight = next(o for o in profile["transportOptions"] if o["mode"] == "flight")
    assert "KUU" in flight["destinationHub"] and "taxi" in flight["destinationHub"].lower()

    # Curated stays and real POIs replace generic placeholders.
    stay_names = {s["name"] for s in profile["stayOptions"]}
    assert "Old Manali Hostel" in stay_names and "Mall Road Guesthouse" in stay_names
    assert all(s["area"] != "Manali" for s in profile["stayOptions"])
    assert len(profile["experiences"]) >= 6
    titles = " | ".join(e["title"] for e in profile["experiences"])
    assert "Hadimba Devi Temple" in titles and "Solang Valley" in titles
    assert "Manali heritage walk" not in titles

    patch = _action(events, "updateTripDetails")
    assert patch["transportMode"] == "bus"
    assert patch["stayStyle"] == "guesthouse"
    assert patch["budgetPerPerson"] == 9000

    meta = _action(events, "patchDestinationMeta")
    assert meta["routeGuidance"]["summary"] == guidance["summary"]
    assert any("assumed February" in note for note in meta["planningNotes"])

    stops = _action(events, "generateItineraryView")["stops"]
    assert len(stops) >= 8
    assert stops[-1]["day"] == 4 and stops[-1]["category"] == "transit"
    experience_stops = [s for s in stops if s.get("experienceId")]
    assert len(experience_stops) >= 5
    assert len({s["day"] for s in experience_stops}) >= 3
    assert all("Manali Station" not in s["title"] for s in stops)
    assert "return" not in stops[0]["note"].lower()

    reply = _action_message(events)
    assert "assumed February" in reply["text"]
    assert "no railway station" in reply["text"].lower()
    assert "Hadimba" in reply["text"]
    assert reply["quickPrompts"]


def _action_message(events):
    return next(e for e in events if e.get("type") == "agent.message.complete")


def test_services_endpoint_config_flags_and_mcp_never_leak_secrets(client, monkeypatch):
    monkeypatch.setenv("DUFFEL_API_KEY", "duffel_test_super-secret-token")
    monkeypatch.setenv("SERPAPI_API_KEY", "another-secret")
    monkeypatch.setenv("LITEAPI_API_KEY", "sand_lite_secret")
    flags = config.service_config_status()
    assert flags["duffel"] is True
    assert flags["duffelSandbox"] is True
    assert flags["liteapiSandbox"] is True
    assert all(isinstance(v, bool) for v in flags.values())

    resp = client.get("/api/services")
    assert resp.status_code == 200
    text = resp.text
    assert "duffel_test_super-secret-token" not in text
    assert "another-secret" not in text
    assert "sand_lite_secret" not in text
    body = resp.json()
    assert "flights" in body["capabilities"]
    assert "hotels" in body["capabilities"]
    assert "images" in body["capabilities"]
    mcp_status = research.list_service_pool()
    assert "configured" in mcp_status
    assert mcp_status["configured"]["duffelSandbox"] is True


def test_live_and_sandbox_pricing_adapters_provenance(monkeypatch):
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "true")
    monkeypatch.setenv("DUFFEL_API_KEY", "duffel_live_testkey")
    monkeypatch.setenv("SERPAPI_API_KEY", "test-serp")
    monkeypatch.setenv("LITEAPI_API_KEY", "prod_lite_key")
    captured_lite_body = {}

    async def fake_fetch(url, **kwargs):
        if "frankfurter" in url:
            if kwargs.get("params", {}).get("base") == "ZZZ":
                return {"rates": {}}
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
                                            "marketing_carrier": {"iata_code": "AI"},
                                            "marketing_carrier_flight_number": "880",
                                            "departing_at": "2027-02-10T09:10:00",
                                            "arriving_at": "2027-02-10T11:25:00",
                                        }
                                    ],
                                }
                            ],
                        },
                        {
                            "total_amount": "180.00",
                            "total_currency": "USD",
                            "owner": {"name": "IndiGo"},
                            "slices": [
                                {
                                    "duration": "PT4H30M",
                                    "segments": [
                                        {
                                            "marketing_carrier": {"iata_code": "6E"},
                                            "marketing_carrier_flight_number": "101",
                                            "departing_at": "2027-02-10T06:00:00",
                                            "arriving_at": "2027-02-10T08:00:00",
                                        },
                                        {
                                            "marketing_carrier": {"iata_code": "6E"},
                                            "marketing_carrier_flight_number": "202",
                                            "departing_at": "2027-02-10T09:00:00",
                                            "arriving_at": "2027-02-10T10:30:00",
                                        },
                                    ],
                                }
                            ],
                        },
                        {
                            "total_amount": "999.00",
                            "total_currency": "ZZZ",  # Unknown currency must be skipped!
                            "owner": {"name": "Fake Air"},
                            "slices": [{"duration": "PT2H", "segments": [{}]}],
                        },
                    ]
                }
            }
        if "serpapi.com" in url and kwargs["params"]["engine"] == "google_flights":
            return {
                "search_parameters": {"adults": kwargs["params"]["adults"], "type": 1},
                "search_metadata": {
                    "google_flights_url": "https://www.google.com/travel/flights/s/abc"
                },
                "best_flights": [
                    {
                        "price": 15700,
                        "type": "Round trip",
                        "total_duration": 135,
                        "flights": [
                            {
                                "airline": "IndiGo",
                                "flight_number": "6E 501",
                                "departure_airport": {"time": "2027-02-10 08:00"},
                                "arrival_airport": {"time": "2027-02-10 10:15"},
                            }
                        ],
                    }
                ],
            }
        if "serpapi.com" in url and kwargs["params"]["engine"] == "google_hotels":
            return {
                "properties": [
                    {
                        "name": "Taj Lakefront",
                        "type": "Hotel",
                        "neighborhood": "Old City",
                        "overall_rating": 4.7,
                        "reviews": 412,
                        "link": "https://example.com/taj-lakefront",
                        "rate_per_night": {"extracted_lowest": 6000},
                        "gps_coordinates": {"latitude": 15.3, "longitude": 74.1},
                        "amenities": ["Pool", "Wi-Fi"],
                    }
                ]
            }
        if "liteapi.travel" in url:
            captured_lite_body.update(kwargs["json_body"])
            return {
                "data": [
                    {
                        "name": "Grand Stay",
                        "latitude": 35.02,
                        "longitude": 135.77,
                        "main_photo": "https://cdn.example.com/grand.jpg",
                        "roomTypes": [
                            {
                                "name": "Deluxe Twin",
                                "offerRetailRate": {"amount": 100.0, "currency": "USD"},
                            }
                        ],
                    },
                    {
                        "name": "Bad FX Hotel",
                        "roomTypes": [{"offerRetailRate": {"amount": 100.0, "currency": "ZZZ"}}],
                    },
                ]
            }
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(pricing, "fetch_json", fake_fetch)
    monkeypatch.setattr(geo, "fetch_json", fake_fetch)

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
    assert duffel["pricingStatus"] == "live"
    assert duffel["isSandbox"] is False
    assert len(duffel["options"]) == 2  # Cheapest 1-stop + fastest non-stop; ZZZ skipped
    assert duffel["options"][0]["provenance"]["status"] == "live"
    assert duffel["options"][0]["costPerPersonRoundTrip"] == 7560
    assert duffel["options"][1]["stops"] == 0
    assert duffel["options"][1]["serviceNumber"] == "AI 880"

    # Sandbox key MUST downgrade status to sandbox & confidence to estimated.
    monkeypatch.setenv("DUFFEL_API_KEY", "duffel_test_sandboxtoken")
    duffel_sb = asyncio.run(DuffelFlightsProvider().query(**common))
    assert duffel_sb["confidence"] == "estimated"
    assert duffel_sb["pricingStatus"] == "sandbox"
    assert duffel_sb["isSandbox"] is True
    assert duffel_sb["options"][0]["provenance"]["status"] == "sandbox"
    assert duffel_sb["options"][0]["provenance"]["isSandbox"] is True
    assert "(Sandbox)" in duffel_sb["options"][0]["label"]

    serp_fl = asyncio.run(SerpApiFlightsProvider().query(**common))
    assert serp_fl["confidence"] == "verified"
    assert serp_fl["options"][0]["costPerPersonRoundTrip"] == 7850
    assert serp_fl["options"][0]["bookingUrl"] == "https://www.google.com/travel/flights/s/abc"
    assert serp_fl["options"][0]["provenance"]["status"] == "live"

    serp_ht = asyncio.run(SerpApiHotelsProvider().query(**common))
    assert serp_ht["confidence"] == "verified"
    assert serp_ht["hotels"][0]["costPerPersonPerNight"] == 3000
    assert serp_ht["hotels"][0]["bookingUrl"] == "https://example.com/taj-lakefront"
    assert serp_ht["hotels"][0]["reviewCount"] == 412
    assert serp_ht["hotels"][0]["roomType"] == "Hotel"

    lite_ht = asyncio.run(
        LiteApiHotelsProvider().query(
            **{**common, "dest_name": "Kyoto", "dest_country": "Japan", "dest_country_code": "JP"}
        )
    )
    assert captured_lite_body["countryCode"] == "JP"
    assert len(lite_ht["hotels"]) == 1  # ZZZ hotel skipped
    assert lite_ht["hotels"][0]["costPerPersonPerNight"] == 2100
    assert lite_ht["hotels"][0]["coords"] == {"lat": 35.02, "lng": 135.77}
    assert lite_ht["hotels"][0]["image"] == "https://cdn.example.com/grand.jpg"
    assert lite_ht["hotels"][0]["provenance"]["status"] == "live"

    monkeypatch.setenv("LITEAPI_API_KEY", "sand_abc123")
    lite_sb = asyncio.run(
        LiteApiHotelsProvider().query(**{**common, "dest_name": "Kyoto", "dest_country": "Japan"})
    )
    assert lite_sb["pricingStatus"] == "sandbox"
    assert lite_sb["isSandbox"] is True
    assert lite_sb["confidence"] == "estimated"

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


def test_unknown_fx_currency_refused_and_asia_fx_supported(monkeypatch):
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "false")
    assert asyncio.run(geo.convert_to_inr(100, "ZZZ")) is None
    with pytest.raises(ValueError):
        asyncio.run(geo.fx_to_inr(100, "ZZZ"))
    idr_val, idr_rate, src = asyncio.run(geo.convert_to_inr(100000, "IDR"))
    assert src == "fallback_table"
    assert 400 < idr_val < 700
    assert idr_rate == geo.FALLBACK_FX_TO_INR["IDR"]


def test_low_pop_geocoding_and_airport_expansion(monkeypatch):
    async def fake_geo(url, **kwargs):
        return {
            "results": [
                {
                    "name": "Hampi",
                    "admin1": "Karnataka",
                    "country": "India",
                    "country_code": "IN",
                    "latitude": 15.335,
                    "longitude": 76.46,
                    "population": 0,
                    "feature_code": "PPL",
                    "timezone": "Asia/Kolkata",
                }
            ]
        }

    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "true")
    monkeypatch.setattr(geo, "fetch_json", fake_geo)
    hit = asyncio.run(geo.OpenMeteoGeocoder().query(query="Hampi"))
    assert hit["countryCode"] == "IN"
    assert hit["provenance"]["status"] == "open"
    assert geo.resolve_iata(15.73, 73.87)[0] == "GOX"  # Goa Mopa
    assert geo.resolve_iata(64.14, -21.94)[0] == "KEF"  # Reykjavik
    assert geo.resolve_iata(-33.92, 18.42)[0] == "CPT"  # Cape Town
    assert geo.resolve_station_code("Delhi") == "NDLS"
    assert geo.resolve_station_code("Rishikesh") == "YNRK"
    assert geo.lookup_known_city("Bombay")["name"] == "Mumbai"


def test_overpass_nwr_mirror_fallback_and_wiki_disambiguation(monkeypatch):
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "true")
    seen_urls = []

    async def fake_overpass(url, **kwargs):
        seen_urls.append(url)
        if "overpass-api.de" in url:
            raise TimeoutError("primary busy")
        return {
            "elements": [
                {
                    "type": "way",
                    "id": 99,
                    "center": {"lat": 26.92, "lon": 75.82},
                    "tags": {"name": "Amber Palace Hotel", "tourism": "hotel", "stars": "4"},
                }
            ]
        }

    monkeypatch.setattr(pricing, "fetch_json", fake_overpass)
    res = asyncio.run(
        OverpassHotelsProvider().query(
            dest_id="jaipur",
            dest_name="Jaipur",
            dest_coords={"lat": 26.91, "lng": 75.78},
            dest_country="India",
            dest_country_code="IN",
        )
    )
    assert len(seen_urls) == 2
    assert "kumi.systems" in seen_urls[1]
    assert res["pricingStatus"] == "open"
    assert res["hotels"][0]["provenance"]["status"] == "open"
    assert res["hotels"][0]["rating"] == 4.0

    async def fake_wiki(url, **kwargs):
        if "Manali%2C_Himachal_Pradesh" in url:
            return {
                "type": "standard",
                "extract": "High-altitude Himalayan resort town.",
                "originalimage": {"source": "https://upload.wikimedia.org/manali.jpg"},
            }
        return {"type": "disambiguation", "extract": "Manali may refer to:"}

    monkeypatch.setattr(images, "fetch_json", fake_wiki)
    wiki = asyncio.run(
        images.WikipediaSummaryProvider().query(
            place="Manali", region="Himachal Pradesh", country="India"
        )
    )
    assert wiki["images"] == ["https://upload.wikimedia.org/manali.jpg"]
    assert wiki["provenance"]["status"] == "open"


def test_corridor_slabs_cross_border_unavailable_and_irctc_codes(monkeypatch):
    # Indian slabs + OSRM road_km.
    tr = asyncio.run(
        EstimatedTrainsProvider().query(
            origin="Delhi",
            origin_coords={"lat": 28.6692, "lng": 77.2295},
            dest_id="jaipur",
            dest_name="Jaipur",
            dest_coords={"lat": 26.9124, "lng": 75.7873},
            origin_country="India",
            dest_country="India",
            origin_country_code="IN",
            dest_country_code="IN",
            road_km=281.0,
        )
    )
    assert len(tr["options"]) == 2
    assert "NDLS" in tr["options"][0]["originHub"]
    assert "JP" in tr["options"][0]["destinationHub"]
    assert "OSRM" in tr["options"][0]["operatorNote"]

    # Cross-border Europe overland allowed (London -> Paris).
    eu_tr = asyncio.run(
        EstimatedTrainsProvider().query(
            origin="London",
            origin_coords={"lat": 51.5072, "lng": -0.1276},
            dest_id="paris",
            dest_name="Paris",
            dest_coords={"lat": 48.8566, "lng": 2.3522},
            origin_country="United Kingdom",
            dest_country="France",
            origin_country_code="GB",
            dest_country_code="FR",
        )
    )
    assert eu_tr is not None
    assert "rome2rio.com" in eu_tr["options"][0]["bookingUrl"]

    # India -> India bus bands.
    bs = asyncio.run(
        EstimatedBusesProvider().query(
            origin="Delhi",
            origin_coords={"lat": 28.6692, "lng": 77.2295},
            dest_id="manali",
            dest_name="Manali",
            dest_coords={"lat": 32.2396, "lng": 77.1887},
            origin_country="India",
            dest_country="India",
            road_km=540.0,
        )
    )
    assert len(bs["options"]) == 2
    assert "redbus.in" in bs["options"][0]["bookingUrl"]

    # Oceanic train MUST return honest unavailable card (never fake +2 deg flight).
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "false")
    test_pool = ServicesPool([EstimatedTrainsProvider()])
    ocean = asyncio.run(
        test_pool.search_transport(
            origin="Delhi",
            origin_coords={"lat": 28.6692, "lng": 77.2295},
            origin_country="India",
            dest_id="tokyo",
            dest_name="Tokyo",
            dest_coords={"lat": 35.6762, "lng": 139.6503},
            dest_country="Japan",
            mode="train",
        )
    )
    assert ocean["options"][0]["available"] is False
    assert ocean["options"][0]["provenance"]["status"] == "unavailable"
    assert "train" in ocean["unavailableModes"]

    # IRCTC template URL resolves station codes cleanly.
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "true")
    monkeypatch.setenv("RAPIDAPI_IRCTC_KEY", "k")
    monkeypatch.setenv("RAPIDAPI_IRCTC_HOST", "h")
    monkeypatch.setenv(
        "RAPIDAPI_IRCTC_URL",
        "https://rail.example.com/trains?from={from_code}&to={to_code}&date={date}",
    )
    hit_urls = []

    async def fake_rail(url, **kwargs):
        hit_urls.append(url)
        return {
            "data": [
                {
                    "train_name": "Jan Shatabdi",
                    "train_number": "12055",
                    "fare": 620,
                    "from_std": "15:20",
                    "to_sta": "21:15",
                    "duration": "5h 55m",
                }
            ]
        }

    monkeypatch.setattr(pricing, "fetch_json", fake_rail)
    irctc = asyncio.run(
        RapidApiIrctcProvider().query(
            origin="Delhi",
            origin_coords={"lat": 28.6692, "lng": 77.2295},
            dest_id="rishikesh",
            dest_name="Rishikesh",
            dest_coords={"lat": 30.0869, "lng": 78.2676},
            start_date="2027-02-10",
            days=3,
        )
    )
    assert "from=NDLS&to=YNRK" in hit_urls[0]
    assert irctc["options"][0]["serviceNumber"] == "12055"
    assert irctc["options"][0]["provenance"]["status"] == "live"


def test_manali_disambiguation_and_poi_noise_filter(client):
    snap = _session(client)
    events = _send(client, snap, "Plan a trip to Manali from Delhi for 3 days")
    profile = _action(events, "setDestination")["destination"]
    assert profile["region"] == "Himachal Pradesh"
    assert abs(profile["coords"]["lat"] - 32.2396) < 0.05
    assert not activities._is_travel_poi("Chennai North Lok Sabha constituency", "Electoral area")
    assert not activities._is_travel_poi("Manali Refinery", "Petrochemical complex")
    assert activities._is_travel_poi(
        "Hidimba Devi Temple", "Ancient cave temple surrounded by cedar forest."
    )


def test_kyoto_flight_group_pricing_one_way_and_indian_formatting(monkeypatch):
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "true")
    monkeypatch.setenv("SERPAPI_API_KEY", "test-serp")

    async def fake_flights(url, **kwargs):
        assert kwargs["params"]["type"] == 1
        assert kwargs["params"]["adults"] == 4
        return {
            "search_parameters": {"adults": 4, "type": 1},
            "best_flights": [
                {
                    "price": 134158,
                    "type": "Round trip",
                    "total_duration": 615,
                    "flights": [
                        {
                            "airline": "Thai AirAsia X",
                            "flight_number": "XJ 231",
                            "departure_airport": {"time": "2027-02-15 21:00"},
                            "arrival_airport": {"time": "2027-02-16 09:30"},
                        }
                    ],
                },
                {
                    "price": 80000,
                    "type": "One way",
                    "total_duration": 540,
                    "flights": [
                        {
                            "airline": "Air India",
                            "flight_number": "AI 306",
                            "departure_airport": {"time": "2027-02-15 10:00"},
                            "arrival_airport": {"time": "2027-02-15 19:00"},
                        }
                    ],
                },
            ],
        }

    monkeypatch.setattr(pricing, "fetch_json", fake_flights)
    res = asyncio.run(
        SerpApiFlightsProvider().query(
            origin="Delhi",
            origin_coords={"lat": 28.6692, "lng": 77.2295},
            dest_id="kyoto",
            dest_name="Kyoto",
            dest_coords={"lat": 35.0116, "lng": 135.7681},
            month="February",
            days=4,
            travellers=4,
        )
    )
    by_carrier = {opt["carrier"]: opt for opt in res["options"]}
    airasia = by_carrier["Thai AirAsia X"]
    # INR 1,34,158 for 4 adults round-trip => INR 33,540/person round-trip, never doubled to 2,68,316.
    assert airasia["costPerPersonRoundTrip"] == 33540
    assert airasia["oneWayCost"] == 16770
    assert "₹33,540/person" in airasia["provenance"]["disclaimer"]
    assert "₹1,34,158" in airasia["provenance"]["disclaimer"]
    assert "4-adult quote" in airasia["operatorNote"]

    # Explicit one-way quote for 4 adults (80,000 total => 20,000 one-way => 40,000 round-trip).
    air_india = by_carrier["Air India"]
    assert air_india["oneWayCost"] == 20000
    assert air_india["costPerPersonRoundTrip"] == 40000

    assert format_inr(0) == "₹0"
    assert format_inr(500) == "₹500"
    assert format_inr(134158) == "₹1,34,158"
    assert format_inr(295214) == "₹2,95,214"
    assert format_inr(1180856) == "₹11,80,856"
    assert format_inr(-1200) == "-₹1,200"


def test_stays_occupancy_rating_tiering_and_reliable_images(monkeypatch):
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "true")
    monkeypatch.setenv("SERPAPI_API_KEY", "test-serp")
    hero = "https://upload.wikimedia.org/wikipedia/commons/kyoto-hero.jpg"

    async def fake_hotels(url, **kwargs):
        assert kwargs["params"]["check_in_date"].startswith("2027-02-")
        assert kwargs["params"]["adults"] == 4
        return {
            "properties": [
                {
                    "name": "Cross Hotel Kyoto",
                    "type": "Hotel",
                    "hotel_class": 4,
                    "neighborhood": "Nakagyo Ward",
                    "overall_rating": 4.425,
                    "reviews": 1200,
                    "rate_per_night": {"extracted_lowest": 24000},
                    "images": [
                        {"thumbnail": "https://lh3.googleusercontent.com/blocked-1"},
                        {"original_image": "https://lh5.googleusercontent.com/blocked-2"},
                    ],
                },
                {
                    "name": "The Thousand Kyoto",
                    "type": "Hotel",
                    "hotel_class": 5,
                    "neighborhood": "Shimogyo Ward",
                    "overall_rating": 4.78,
                    "reviews": 980,
                    "rate_per_night": {"extracted_lowest": 40000},
                    "images": [
                        {"thumbnail": "https://lh3.googleusercontent.com/blocked-thumb"},
                        {"original_image": "https://cf.bstatic.com/images/hotel/thousand.jpg"},
                    ],
                },
                {
                    "name": "Kyoto Luxury Suites & Resort",
                    "type": "Resort",
                    "hotel_class": 4,
                    "neighborhood": "Higashiyama",
                    "overall_rating": 4.6,
                    "rate_per_night": {"extracted_lowest": 32000},
                    "images": [{"thumbnail": "https://images.trvl-cdn.com/suites.jpg"}],
                },
            ]
        }

    monkeypatch.setattr(pricing, "fetch_json", fake_hotels)
    res = asyncio.run(
        SerpApiHotelsProvider().query(
            dest_id="kyoto",
            dest_name="Kyoto",
            dest_coords={"lat": 35.0116, "lng": 135.7681},
            month="February",
            days=4,
            travellers=4,
            default_image=hero,
        )
    )
    hotels = res["hotels"]
    assert len(hotels) == 3
    # 4-star/5-star hotels and resorts must never be mislabeled as camps or hostels.
    assert all(h["style"] == "guesthouse" for h in hotels)
    assert [h["comfort"] for h in hotels] == ["Budget", "Balanced", "Quiet"]
    # Nightly rate for adults=4 splits cleanly per person (24000 / 4 = 6000, not doubled by rooms=2).
    assert hotels[0]["costPerPersonPerNight"] == 6000
    assert hotels[0]["rating"] == 4.4
    assert "4.4/5" in hotels[0]["summary"]
    assert "4.425" not in hotels[0]["summary"]
    assert hotels[0]["roomType"] == "4-star hotel"
    # Dead lh*.googleusercontent.com URLs fall back to destination hero or reliable non-Google CDN.
    assert hotels[0]["image"] == hero
    assert hotels[1]["image"] == "https://images.trvl-cdn.com/suites.jpg"
    assert hotels[2]["image"] == "https://cf.bstatic.com/images/hotel/thousand.jpg"

    # Real hostel & camp/ryokan still classify properly when genuinely present.
    assert pricing._classify_stay_style("Piece Hostel Sanjo", "Hostel") == "hostel"
    assert pricing._classify_stay_style("Shivpuri Riverside Camp", "Camp site") == "camp"
    assert pricing._classify_stay_style("Arashiyama Ryokan", "Traditional inn") == "camp"
    assert pricing._classify_stay_style("Four Points 4-Star Hotel", "4-star hotel") == "guesthouse"
    assert pricing._classify_stay_style("Mountain Resort & Suites", "Resort") == "guesthouse"

    # Overpass never relabels 3 hotels as hostel/camp.
    async def fake_overpass(url, **kwargs):
        return {
            "elements": [
                {
                    "type": "node",
                    "id": i,
                    "lat": 35.01 + i * 0.001,
                    "lon": 135.76,
                    "tags": {"name": f"Kyoto Hotel {i}", "tourism": "hotel", "stars": "4.25"},
                }
                for i in range(3)
            ]
        }

    monkeypatch.setattr(pricing, "fetch_json", fake_overpass)
    osm = asyncio.run(
        OverpassHotelsProvider().query(
            dest_id="kyoto",
            dest_name="Kyoto",
            dest_coords={"lat": 35.0116, "lng": 135.7681},
            dest_country="Japan",
            dest_country_code="JP",
            month="February",
        )
    )
    assert all(h["style"] == "guesthouse" for h in osm["hotels"])
    assert osm["hotels"][0]["rating"] == 4.2


def test_resolve_travel_dates_respects_requested_month():
    from datetime import date

    ref = date(2026, 12, 27)
    out_feb, ret_feb = pricing.resolve_travel_dates(None, 4, month="February", today=ref)
    assert out_feb == "2027-02-15"
    assert ret_feb == "2027-02-19"

    # Same month late in the month rolls forward to next year inside the same month.
    out_dec, ret_dec = pricing.resolve_travel_dates(None, 3, month="December", today=ref)
    assert out_dec == "2027-12-15"
    assert ret_dec == "2027-12-18"

    # Same month with >=7 days left stays in the current year & month.
    out_dec_early, _ = pricing.resolve_travel_dates(
        None, 3, month="December", today=date(2026, 12, 5)
    )
    assert out_dec_early == "2026-12-15"

    # Explicit valid future start_date still takes precedence.
    out_exp, ret_exp = pricing.resolve_travel_dates("2027-03-04", 2, month="February", today=ref)
    assert (out_exp, ret_exp) == ("2027-03-04", "2027-03-06")

    # Past start_date is ignored and falls back to requested month.
    out_past, _ = pricing.resolve_travel_dates("2025-01-10", 3, month="March", today=ref)
    assert out_past == "2027-03-15"


def test_wikipedia_poi_filter_blocks_conflicts_stations_and_cleans_extracts(monkeypatch):
    noisy_cases = [
        ("Hōgen rebellion", "The Hōgen rebellion was a short civil war fought in Kyoto."),
        ("Siege of Sanjō Palace", "The Siege of Sanjō Palace was a decisive battle of 1160."),
        ("Battle of Toba–Fushimi", "A battle fought between imperial and shogunate forces."),
        ("Ikedaya incident", "An armed encounter in Kyoto in 1864."),
        ("Sanjō Keihan Station", "Sanjō Keihan Station is a railway station in Kyoto."),
        ("Kyoto University Hospital", "Teaching hospital in Sakyo Ward."),
        ("Nintendo", "Nintendo Co., Ltd. is a Japanese multinational video game company."),
        ("Nakagyō Ward", "Nakagyō Ward is a ward of Kyoto."),
        ("Kamo Elementary School", "Public elementary school in Kyoto."),
        ("Great Kyoto Earthquake", "Major disaster in historical Japan."),
    ]
    for title, extract in noisy_cases:
        assert not activities._is_travel_poi(title, extract), f"Should reject: {title}"

    # Legitimate landmarks (including ones mentioning war/district in history) MUST stay.
    keep_cases = [
        ("Kiyomizu-dera", "A historic Buddhist temple in eastern Kyoto overlooking cherry trees."),
        ("Gion", "Gion is Kyoto's most famous geisha district filled with wooden machiya houses."),
        ("Nijō Castle", "A historic castle built in 1603; site of the end of the civil war."),
        ("Nishiki Market", "A lively five-block food market in central Kyoto."),
        ("Haridwar", "Ancient pilgrimage city along the Ganges river."),
        ("Kodaikanal Hill Station", "Misty hill station in Tamil Nadu known for its lake."),
    ]
    for title, extract in keep_cases:
        assert activities._is_travel_poi(title, extract), f"Should keep: {title}"

    long_extract = (
        "Kiyomizu-dera is an independent Buddhist temple in eastern Kyoto. "
        "The temple is part of the Historic Monuments of Ancient Kyoto UNESCO World Heritage site "
        "and was founded in 778 during the early Heian period, overlooking forested hillsides and..."
    )
    cleaned = activities._clean_extract(long_extract, "Fallback.", max_len=140)
    assert len(cleaned) <= 141
    assert not cleaned.endswith("and...")
    assert cleaned.endswith((".", "…"))

    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "true")

    async def fake_wiki(url, **kwargs):
        return {
            "query": {
                "pages": {
                    "1": {
                        "title": "Battle of Toba–Fushimi",
                        "extract": "Battle in Kyoto.",
                        "coordinates": [{"lat": 34.94, "lon": 135.75}],
                    },
                    "2": {
                        "title": "Sanjō Keihan Station",
                        "extract": "Railway station.",
                        "coordinates": [{"lat": 35.01, "lon": 135.77}],
                    },
                    "3": {
                        "title": "Kiyomizu-dera",
                        "extract": "Historic hilltop temple founded in 778 overlooking Kyoto...",
                        "coordinates": [{"lat": 34.9949, "lon": 135.785}],
                        "thumbnail": {"source": "https://upload.wikimedia.org/kiyomizu.jpg"},
                    },
                    "4": {
                        "title": "Nishiki Market",
                        "extract": "Five-block traditional food market in central Kyoto",
                        "coordinates": [{"lat": 35.005, "lon": 135.7649}],
                        "thumbnail": {"source": "https://upload.wikimedia.org/nishiki.jpg"},
                    },
                }
            }
        }

    monkeypatch.setattr(activities, "fetch_json", fake_wiki)
    res = asyncio.run(
        activities.WikipediaActivitiesProvider().query(
            destination_id="kyoto",
            name="Kyoto",
            lat=35.0116,
            lng=135.7681,
        )
    )
    assert res["source"] == "Wikipedia Geosearch"
    titles = [a["title"] for a in res["activities"]]
    assert set(titles) == {"Kiyomizu-dera", "Nishiki Market"}
    assert "Battle of Toba–Fushimi" not in titles
    assert "Sanjō Keihan Station" not in titles
    assert all(not a["summary"].endswith("...") for a in res["activities"])


def test_planning_worst_provenance_omits_null_disclaimer_and_keeps_9_keys():
    prov = worst_provenance(
        [
            {
                "provenance": {
                    "status": "live",
                    "provider": "SerpApi",
                    "source": "Google Flights (SerpApi)",
                    "isSandbox": False,
                    "retrievedAt": "2026-12-27T09:00:00+00:00",
                    "disclaimer": None,
                }
            }
        ]
    )
    assert "disclaimer" not in prov

    t = Trip(id="contract-check", destinationId="rishikesh", days=3, travellers=2)
    budget = estimate_budget(t)
    assert set(budget.keys()) == {
        "transportPerPerson",
        "stayPerPerson",
        "activitiesPerPerson",
        "foodEstimatePerPerson",
        "bufferPerPerson",
        "totalPerPerson",
        "groupTotal",
        "deltaFromTarget",
        "isOverBudget",
    }
    pv = preview(t)
    assert "disclaimer" not in pv["provenance"] or isinstance(pv["provenance"]["disclaimer"], str)
    assert all(
        "disclaimer" not in item["provenance"] or isinstance(item["provenance"]["disclaimer"], str)
        for item in pv["items"]
    )

def test_manali_guide_skips_redundant_road_and_best_month_lookups(monkeypatch):
    import importlib

    pool_module = importlib.import_module("safar.agent.providers.pool")

    async def fail_lookup(*_args, **_kwargs):
        raise AssertionError("curated guide supplies this value")

    monkeypatch.setattr(pool_module, "_driving_distance_km", fail_lookup)
    monkeypatch.setattr(pool_module, "_compute_best_months", fail_lookup)
    profile = asyncio.run(
        ServicesPool().build_destination_profile(
            "Manali", origin="Delhi", days=3, travellers=4, month="February"
        )
    )
    assert profile is not None
    assert profile["id"] == "manali"
    assert "September" in profile["bestMonths"]


def test_unknown_origin_and_destination_geocodes_start_concurrently(monkeypatch):
    async def run():
        both_started = asyncio.Event()
        started: set[str] = set()

        async def fake_execute(capability, **kwargs):
            if capability != "geocode":
                return None
            query = str(kwargs.get("query"))
            started.add(query)
            if len(started) >= 2:
                both_started.set()
            try:
                await asyncio.wait_for(both_started.wait(), timeout=1.0)
            except TimeoutError as exc:
                raise AssertionError("origin and destination geocodes ran sequentially") from exc
            if query == "Nowhere City":
                return {
                    "id": "nowhere-city",
                    "name": "Nowhere City",
                    "region": "Test Region",
                    "country": "India",
                    "countryCode": "IN",
                    "coords": {"lat": 12.3, "lng": 45.6},
                    "source": "Fake geocoder",
                }
            return {
                "id": "test-destination",
                "name": "Test Destination",
                "region": "Test Region",
                "country": "India",
                "countryCode": "IN",
                "coords": {"lat": 13.4, "lng": 46.7},
                "source": "Fake geocoder",
            }

        async def fake_images(**_kwargs):
            return {
                "images": ["https://example.test/hero.jpg"],
                "summary": "A test destination.",
                "source": "Fake images",
                "photoAttribution": "Fake attribution",
            }

        pool = ServicesPool()
        monkeypatch.setattr(pool, "execute", fake_execute)
        monkeypatch.setattr(pool, "gather_images", fake_images)
        profile = await pool.build_destination_profile(
            "Test Destination", origin="Nowhere City", days=2, travellers=2
        )
        assert profile is not None
        assert profile["distanceFromOriginKm"] > 0
        assert started == {"Test Destination", "Nowhere City"}

    asyncio.run(run())
