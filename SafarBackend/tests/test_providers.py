"""Offline tests for the ServicesPool, live/sandbox/open/estimate adapters, and dynamic destinations."""

import asyncio
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from safar import config
from safar.agent import clear_dynamic_destinations, research
from safar.agent.language import parse
from safar.agent.planning import estimate_budget_with_live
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
                "search_metadata": {
                    "google_flights_url": "https://www.google.com/travel/flights/s/abc"
                },
                "best_flights": [
                    {
                        "price": 7850,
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
