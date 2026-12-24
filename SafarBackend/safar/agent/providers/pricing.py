"""Real-time pricing & fallback adapters for flights, hotels, trains, buses, and cabs."""

import os
import re
from datetime import date, timedelta
from urllib.parse import quote_plus

from .base import ServiceProvider, fetch_json, now_iso
from .geo import DEFAULT_IMAGE, fx_to_inr, haversine_km, resolve_iata, safe_image_url, slugify


def _dates(start_date: str | None, days: int) -> tuple[str, str]:
    base = date.today() + timedelta(days=21)
    if start_date:
        try:
            parsed = date.fromisoformat(start_date)
            if parsed >= date.today():
                base = parsed
        except ValueError:
            pass
    return base.isoformat(), (base + timedelta(days=max(1, days))).isoformat()


def _round50(amount: float) -> int:
    return max(50, int(round(amount / 50.0) * 50))


def _iso_duration_label(value: str | int | None) -> str:
    if isinstance(value, int) and value > 0:
        h, m = divmod(value, 60)
        return f"{h}h {m}m" if h and m else f"{h}h" if h else f"{m}m"
    if isinstance(value, str):
        match = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?$", value)
        if match:
            h, m = int(match.group(1) or 0), int(match.group(2) or 0)
            return f"{h}h {m}m" if h and m else f"{h}h" if h else f"{m}m"
        if value.strip():
            return value.strip()[:40]
    return "—"


def _hhmm(value: str | None, default: str) -> str:
    if not value:
        return default
    match = re.search(r"(\d{2}:\d{2})", value)
    return match.group(1) if match else default


def _google_flights_url(origin: str, destination: str, out_date: str, ret_date: str) -> str:
    return "https://www.google.com/travel/flights?q=" + quote_plus(
        f"Flights from {origin} to {destination} {out_date} return {ret_date}"
    )


def _booking_url(name: str, check_in: str, check_out: str, adults: int) -> str:
    return (
        f"https://www.booking.com/searchresults.html?ss={quote_plus(name)}"
        f"&checkin={check_in}&checkout={check_out}&group_adults={adults}"
    )


def _overland_allowed(origin_country: str, dest_country: str, km: float, cap_km: float) -> bool:
    if km <= 20 or km > cap_km:
        return False
    if origin_country == "India" and dest_country == "India":
        return True
    return origin_country.lower() == dest_country.lower() and origin_country != ""


class DuffelFlightsProvider(ServiceProvider):
    """Live flight offers via Duffel Air API v2 (sandbox or production token)."""

    def __init__(self) -> None:
        super().__init__(
            name="duffel-flights",
            label="Duffel Air API",
            capability="flights",
            tier="live_priced",
            priority=10,
            required_env=("DUFFEL_API_KEY",),
            requires_live=True,
            timeout_s=10.0,
        )

    async def query(
        self,
        *,
        origin: str,
        origin_coords: dict,
        dest_id: str,
        dest_name: str,
        dest_coords: dict,
        start_date: str | None = None,
        days: int = 3,
        travellers: int = 2,
        **_,
    ) -> dict | None:
        orig_hub = resolve_iata(origin_coords["lat"], origin_coords["lng"])
        dest_hub = resolve_iata(dest_coords["lat"], dest_coords["lng"])
        if not orig_hub or not dest_hub or orig_hub[0] == dest_hub[0]:
            return None
        out_date, ret_date = _dates(start_date, days)
        token = os.getenv("DUFFEL_API_KEY", "").strip()
        data = await fetch_json(
            "https://api.duffel.com/air/offer_requests",
            method="POST",
            headers={
                "Authorization": f"Bearer {token}",
                "Duffel-Version": "v2",
                "Content-Type": "application/json",
            },
            json_body={
                "data": {
                    "slices": [
                        {
                            "origin": orig_hub[0],
                            "destination": dest_hub[0],
                            "departure_date": out_date,
                        },
                        {
                            "origin": dest_hub[0],
                            "destination": orig_hub[0],
                            "departure_date": ret_date,
                        },
                    ],
                    "passengers": [{"type": "adult"} for _ in range(max(1, min(9, travellers)))],
                    "cabin_class": "economy",
                }
            },
            http_timeout=self.timeout_s,
            ttl=900,
        )
        offers = (data.get("data") or {}).get("offers") or []
        if not offers:
            return None
        best = min(offers, key=lambda o: float(o.get("total_amount") or 1e12))
        total_inr = await fx_to_inr(
            float(best["total_amount"]), str(best.get("total_currency", "USD"))
        )
        per_person = max(500, round(total_inr / max(1, min(9, travellers))))
        slice0 = (best.get("slices") or [{}])[0]
        seg0 = (slice0.get("segments") or [{}])[0]
        seg_last = (slice0.get("segments") or [{}])[-1]
        carrier = ((best.get("owner") or {}).get("name") or "Live airline").strip()
        return {
            "options": [
                {
                    "id": f"{slugify(dest_id)}-flight-duffel",
                    "mode": "flight",
                    "label": f"{carrier} Round-Trip",
                    "operatorNote": f"{orig_hub[0]} → {dest_hub[0]} · Live Duffel offer ({out_date})",
                    "departure": _hhmm(seg0.get("departing_at"), "09:00"),
                    "arrival": _hhmm(seg_last.get("arriving_at"), "12:00"),
                    "duration": _iso_duration_label(slice0.get("duration")),
                    "costPerPersonRoundTrip": per_person,
                    "oneWayCost": round(per_person / 2),
                    "confidence": "verified",
                    "pros": f"Live round-trip fare from {self.label}. Verify baggage & terms.",
                    "routePoints": [origin_coords, dest_coords],
                    "originHub": orig_hub[1],
                    "destinationHub": dest_hub[1],
                    "source": self.label,
                    "retrievedAt": now_iso(),
                    "bookingUrl": _google_flights_url(orig_hub[0], dest_hub[0], out_date, ret_date),
                }
            ],
            "source": self.label,
            "confidence": "verified",
        }


class SerpApiFlightsProvider(ServiceProvider):
    """Live Google Flights pricing via SerpApi."""

    def __init__(self) -> None:
        super().__init__(
            name="serpapi-flights",
            label="Google Flights (SerpApi)",
            capability="flights",
            tier="live_priced",
            priority=20,
            required_env=("SERPAPI_API_KEY",),
            requires_live=True,
            timeout_s=10.0,
        )

    async def query(
        self,
        *,
        origin: str,
        origin_coords: dict,
        dest_id: str,
        dest_name: str,
        dest_coords: dict,
        start_date: str | None = None,
        days: int = 3,
        travellers: int = 2,
        **_,
    ) -> dict | None:
        orig_hub = resolve_iata(origin_coords["lat"], origin_coords["lng"])
        dest_hub = resolve_iata(dest_coords["lat"], dest_coords["lng"])
        if not orig_hub or not dest_hub or orig_hub[0] == dest_hub[0]:
            return None
        out_date, ret_date = _dates(start_date, days)
        data = await fetch_json(
            "https://serpapi.com/search.json",
            params={
                "engine": "google_flights",
                "api_key": os.getenv("SERPAPI_API_KEY", "").strip(),
                "departure_id": orig_hub[0],
                "arrival_id": dest_hub[0],
                "outbound_date": out_date,
                "return_date": ret_date,
                "adults": max(1, min(9, travellers)),
                "currency": "INR",
                "hl": "en",
                "type": 1,
            },
            http_timeout=self.timeout_s,
            ttl=900,
        )
        candidates = (data.get("best_flights") or []) + (data.get("other_flights") or [])
        priced = [f for f in candidates if isinstance(f.get("price"), (int, float))]
        if not priced:
            return None
        best = min(priced, key=lambda f: float(f["price"]))
        legs = best.get("flights") or [{}]
        first_leg, last_leg = legs[0], legs[-1]
        airline = str(first_leg.get("airline") or "Airline")
        per_person = int(round(float(best["price"])))
        stops_label = "Non-stop" if len(legs) == 1 else f"{len(legs) - 1} stop(s)"
        return {
            "options": [
                {
                    "id": f"{slugify(dest_id)}-flight-serpapi",
                    "mode": "flight",
                    "label": f"{airline} ({stops_label})",
                    "operatorNote": f"{orig_hub[0]} → {dest_hub[0]} · Google Flights live ({out_date})",
                    "departure": _hhmm(
                        (first_leg.get("departure_airport") or {}).get("time"), "09:00"
                    ),
                    "arrival": _hhmm((last_leg.get("arrival_airport") or {}).get("time"), "12:00"),
                    "duration": _iso_duration_label(best.get("total_duration")),
                    "costPerPersonRoundTrip": per_person,
                    "oneWayCost": round(per_person / 2),
                    "confidence": "verified",
                    "pros": "Live round-trip quote via Google Flights. Reconfirm before purchase.",
                    "routePoints": [origin_coords, dest_coords],
                    "originHub": orig_hub[1],
                    "destinationHub": dest_hub[1],
                    "source": self.label,
                    "retrievedAt": now_iso(),
                    "bookingUrl": _google_flights_url(orig_hub[0], dest_hub[0], out_date, ret_date),
                }
            ],
            "source": self.label,
            "confidence": "verified",
        }


class EstimatedFlightsProvider(ServiceProvider):
    """Indicative distance-based flight estimate when no live flight API key is configured."""

    def __init__(self) -> None:
        super().__init__(
            name="estimated-flights",
            label="Indicative flight estimate",
            capability="flights",
            tier="estimated",
            priority=99,
            requires_live=False,
        )

    async def query(
        self,
        *,
        origin: str,
        origin_coords: dict,
        dest_id: str,
        dest_name: str,
        dest_coords: dict,
        origin_country: str = "India",
        dest_country: str = "India",
        start_date: str | None = None,
        days: int = 3,
        **_,
    ) -> dict | None:
        km = haversine_km(
            origin_coords["lat"], origin_coords["lng"], dest_coords["lat"], dest_coords["lng"]
        )
        if km < 180:
            return None
        out_date, ret_date = _dates(start_date, days)
        orig_hub = resolve_iata(origin_coords["lat"], origin_coords["lng"], max_km=600)
        dest_hub = resolve_iata(dest_coords["lat"], dest_coords["lng"], max_km=600)
        domestic = origin_country.lower() == dest_country.lower()
        round_trip = _round50(3600 + km * 3.8) if domestic else _round50(14000 + km * 7.2)
        total_min = int(round(60 + km / 13.0))
        h, m = divmod(total_min, 60)
        arr_h = (8 + h) % 24
        return {
            "options": [
                {
                    "id": f"{slugify(dest_id)}-flight-est",
                    "mode": "flight",
                    "label": f"Economy Flight ({'Domestic' if domestic else 'International'})",
                    "operatorNote": f"{origin} to {dest_name} · ~{round(km)} km air corridor",
                    "departure": "08:00",
                    "arrival": f"{arr_h:02d}:{m:02d}",
                    "duration": f"{h}h {m}m",
                    "costPerPersonRoundTrip": round_trip,
                    "oneWayCost": round(round_trip / 2),
                    "confidence": "estimated",
                    "pros": "Fastest option. Configure DUFFEL_API_KEY or SERPAPI_API_KEY for live fares.",
                    "routePoints": [origin_coords, dest_coords],
                    "originHub": orig_hub[1] if orig_hub else f"{origin} Airport",
                    "destinationHub": dest_hub[1] if dest_hub else f"{dest_name} Airport",
                    "source": self.label,
                    "retrievedAt": now_iso(),
                    "bookingUrl": _google_flights_url(
                        orig_hub[0] if orig_hub else origin,
                        dest_hub[0] if dest_hub else dest_name,
                        out_date,
                        ret_date,
                    ),
                }
            ],
            "source": self.label,
            "confidence": "estimated",
        }


class RapidApiIrctcProvider(ServiceProvider):
    """Pluggable RapidAPI Indian Railway / IRCTC fare adapter."""

    def __init__(self) -> None:
        super().__init__(
            name="rapidapi-irctc",
            label="RapidAPI IRCTC",
            capability="trains",
            tier="live_priced",
            priority=10,
            required_env=("RAPIDAPI_IRCTC_KEY", "RAPIDAPI_IRCTC_HOST", "RAPIDAPI_IRCTC_URL"),
            requires_live=True,
            timeout_s=8.0,
        )

    async def query(
        self,
        *,
        origin: str,
        origin_coords: dict,
        dest_id: str,
        dest_name: str,
        dest_coords: dict,
        start_date: str | None = None,
        days: int = 3,
        **_,
    ) -> dict | None:
        out_date, _ = _dates(start_date, days)
        data = await fetch_json(
            os.getenv("RAPIDAPI_IRCTC_URL", "").strip(),
            params={"from": origin, "to": dest_name, "date": out_date},
            headers={
                "X-RapidAPI-Key": os.getenv("RAPIDAPI_IRCTC_KEY", "").strip(),
                "X-RapidAPI-Host": os.getenv("RAPIDAPI_IRCTC_HOST", "").strip(),
            },
            http_timeout=self.timeout_s,
            ttl=900,
        )
        trains = data.get("data") or data.get("trains") or []
        if not isinstance(trains, list) or not trains:
            return None
        row = trains[0]
        fare = row.get("fare") or row.get("price") or row.get("oneWayCost")
        if not isinstance(fare, (int, float)) or fare <= 0:
            return None
        one_way = int(round(float(fare)))
        label = str(row.get("train_name") or row.get("name") or "Express Train")
        number = str(row.get("train_number") or row.get("number") or "").strip()
        return {
            "options": [
                {
                    "id": f"{slugify(dest_id)}-train-live",
                    "mode": "train",
                    "label": f"{label} ({number})" if number else label,
                    "operatorNote": f"{origin} → {dest_name} · Live railway feed",
                    "departure": _hhmm(
                        str(row.get("from_std") or row.get("departure") or ""), "06:45"
                    ),
                    "arrival": _hhmm(str(row.get("to_sta") or row.get("arrival") or ""), "13:30"),
                    "duration": str(row.get("duration") or "—")[:40],
                    "costPerPersonRoundTrip": one_way * 2,
                    "oneWayCost": one_way,
                    "confidence": "verified",
                    "pros": "Live fare returned by configured railway provider.",
                    "routePoints": [origin_coords, dest_coords],
                    "originHub": f"{origin} Jn",
                    "destinationHub": f"{dest_name} Jn",
                    "source": self.label,
                    "retrievedAt": now_iso(),
                    "bookingUrl": "https://www.irctc.co.in/nget/train-search",
                }
            ],
            "source": self.label,
            "confidence": "verified",
        }


class EstimatedTrainsProvider(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="estimated-trains",
            label="Indicative rail estimate",
            capability="trains",
            tier="estimated",
            priority=99,
            requires_live=False,
        )

    async def query(
        self,
        *,
        origin: str,
        origin_coords: dict,
        dest_id: str,
        dest_name: str,
        dest_coords: dict,
        origin_country: str = "India",
        dest_country: str = "India",
        **_,
    ) -> dict | None:
        km = haversine_km(
            origin_coords["lat"], origin_coords["lng"], dest_coords["lat"], dest_coords["lng"]
        )
        if not _overland_allowed(origin_country, dest_country, km, 3200):
            return None
        road_km = km * 1.25
        one_way = _round50(280 + road_km * (1.15 if origin_country == "India" else 3.2))
        total_min = int(round(road_km / 60.0 * 60))
        h, m = divmod(max(60, total_min), 60)
        overnight = h >= 8
        dep = "21:30" if overnight else "06:45"
        arr_h = ((21 if overnight else 6) + h) % 24
        return {
            "options": [
                {
                    "id": f"{slugify(dest_id)}-train-est",
                    "mode": "train",
                    "label": "Overnight Express Rail" if overnight else "Regional Express Train",
                    "operatorNote": f"{origin} to {dest_name} · ~{round(road_km)} km rail corridor",
                    "departure": dep,
                    "arrival": f"{arr_h:02d}:{m:02d}",
                    "duration": f"{h}h {m}m",
                    "costPerPersonRoundTrip": one_way * 2,
                    "oneWayCost": one_way,
                    "confidence": "estimated",
                    "pros": "Comfortable & budget-friendly. Check IRCTC for live seats & fares.",
                    "routePoints": [origin_coords, dest_coords],
                    "originHub": f"{origin} Jn",
                    "destinationHub": f"{dest_name} Station",
                    "source": self.label,
                    "retrievedAt": now_iso(),
                    "bookingUrl": "https://www.irctc.co.in/nget/train-search",
                }
            ],
            "source": self.label,
            "confidence": "estimated",
        }


class BusPartnerApiProvider(ServiceProvider):
    """Pluggable B2B bus aggregator adapter (redBus / AbhiBus / TicketSimply compatible)."""

    def __init__(self) -> None:
        super().__init__(
            name="bus-partner-api",
            label="Bus Partner API",
            capability="buses",
            tier="live_priced",
            priority=10,
            required_env=("BUS_API_URL", "BUS_API_KEY"),
            requires_live=True,
            timeout_s=8.0,
        )

    async def query(
        self,
        *,
        origin: str,
        origin_coords: dict,
        dest_id: str,
        dest_name: str,
        dest_coords: dict,
        start_date: str | None = None,
        days: int = 3,
        **_,
    ) -> dict | None:
        out_date, _ = _dates(start_date, days)
        data = await fetch_json(
            os.getenv("BUS_API_URL", "").strip(),
            params={"origin": origin, "destination": dest_name, "date": out_date},
            headers={"Authorization": f"Bearer {os.getenv('BUS_API_KEY', '').strip()}"},
            http_timeout=self.timeout_s,
            ttl=900,
        )
        buses = data.get("buses") or data.get("data") or []
        if not isinstance(buses, list) or not buses:
            return None
        row = buses[0]
        fare = row.get("fare") or row.get("price") or row.get("oneWayCost")
        if not isinstance(fare, (int, float)) or fare <= 0:
            return None
        one_way = int(round(float(fare)))
        return {
            "options": [
                {
                    "id": f"{slugify(dest_id)}-bus-live",
                    "mode": "bus",
                    "label": str(row.get("label") or row.get("operator") or "AC Volvo Coach")[:120],
                    "operatorNote": f"{origin} → {dest_name} · Live bus feed",
                    "departure": _hhmm(str(row.get("departure") or ""), "22:00"),
                    "arrival": _hhmm(str(row.get("arrival") or ""), "06:00"),
                    "duration": str(row.get("duration") or "—")[:40],
                    "costPerPersonRoundTrip": one_way * 2,
                    "oneWayCost": one_way,
                    "confidence": "verified",
                    "pros": "Live seat fare returned by configured bus partner API.",
                    "routePoints": [origin_coords, dest_coords],
                    "originHub": f"{origin} Bus Hub",
                    "destinationHub": f"{dest_name} Bus Stand",
                    "source": self.label,
                    "retrievedAt": now_iso(),
                    "bookingUrl": "https://www.redbus.in/",
                }
            ],
            "source": self.label,
            "confidence": "verified",
        }


class EstimatedBusesProvider(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="estimated-buses",
            label="Indicative coach estimate",
            capability="buses",
            tier="estimated",
            priority=99,
            requires_live=False,
        )

    async def query(
        self,
        *,
        origin: str,
        origin_coords: dict,
        dest_id: str,
        dest_name: str,
        dest_coords: dict,
        origin_country: str = "India",
        dest_country: str = "India",
        **_,
    ) -> dict | None:
        km = haversine_km(
            origin_coords["lat"], origin_coords["lng"], dest_coords["lat"], dest_coords["lng"]
        )
        if not _overland_allowed(origin_country, dest_country, km, 1400):
            return None
        road_km = km * 1.28
        one_way = _round50(250 + road_km * 2.1)
        total_min = int(round(road_km / 48.0 * 60))
        h, m = divmod(max(60, total_min), 60)
        overnight = h >= 6
        dep = "22:00" if overnight else "07:00"
        arr_h = ((22 if overnight else 7) + h) % 24
        return {
            "options": [
                {
                    "id": f"{slugify(dest_id)}-bus-est",
                    "mode": "bus",
                    "label": "Overnight AC Volvo Bus" if overnight else "Intercity AC Coach",
                    "operatorNote": f"{origin} to {dest_name} · ~{round(road_km)} km by road",
                    "departure": dep,
                    "arrival": f"{arr_h:02d}:{m:02d}",
                    "duration": f"{h}h {m}m",
                    "costPerPersonRoundTrip": one_way * 2,
                    "oneWayCost": one_way,
                    "confidence": "estimated",
                    "pros": (
                        "Saves one stay night on 3+ day trips. Check redBus for live fares."
                        if overnight
                        else "Direct road connection. Check redBus for live fares."
                    ),
                    "routePoints": [origin_coords, dest_coords],
                    "originHub": f"{origin} Bus Hub",
                    "destinationHub": f"{dest_name} Bus Stand",
                    "source": self.label,
                    "retrievedAt": now_iso(),
                    "bookingUrl": "https://www.redbus.in/",
                }
            ],
            "source": self.label,
            "confidence": "estimated",
        }


class EstimatedCabsProvider(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="estimated-cabs",
            label="Indicative cab estimate",
            capability="cabs",
            tier="estimated",
            priority=99,
            requires_live=False,
        )

    async def query(
        self,
        *,
        origin: str,
        origin_coords: dict,
        dest_id: str,
        dest_name: str,
        dest_coords: dict,
        origin_country: str = "India",
        dest_country: str = "India",
        travellers: int = 2,
        **_,
    ) -> dict | None:
        km = haversine_km(
            origin_coords["lat"], origin_coords["lng"], dest_coords["lat"], dest_coords["lng"]
        )
        if not _overland_allowed(origin_country, dest_country, km, 550):
            return None
        road_km = km * 1.28
        car_round_trip = max(1800, road_km * 2 * 13.0)
        per_person = _round50(car_round_trip / max(1, min(4, travellers)))
        total_min = int(round(road_km / 52.0 * 60))
        h, m = divmod(max(45, total_min), 60)
        return {
            "options": [
                {
                    "id": f"{slugify(dest_id)}-cab-est",
                    "mode": "cab",
                    "label": "Private Hatchback / Sedan",
                    "operatorNote": f"Door-to-door ~{round(road_km)} km (split across up to 4)",
                    "departure": "06:30",
                    "arrival": f"{(6 + h) % 24:02d}:{m:02d}",
                    "duration": f"{h}h {m}m",
                    "costPerPersonRoundTrip": per_person,
                    "oneWayCost": round(per_person / 2),
                    "confidence": "estimated",
                    "pros": "Flexible stops and door-to-door pickup.",
                    "routePoints": [origin_coords, dest_coords],
                    "originHub": f"Central {origin}",
                    "destinationHub": dest_name,
                    "source": self.label,
                    "retrievedAt": now_iso(),
                    "bookingUrl": (
                        "https://www.google.com/maps/dir/"
                        f"{quote_plus(origin)}/{quote_plus(dest_name)}"
                    ),
                }
            ],
            "source": self.label,
            "confidence": "estimated",
        }


def _assign_styles(hotels: list[dict]) -> list[dict]:
    """Ensure Safar's three stay styles (hostel/guesthouse/camp) map cleanly across prices."""
    ordered = sorted(hotels, key=lambda h: h["costPerPersonPerNight"])
    styles = ["hostel", "guesthouse", "camp"]
    comforts = ["Budget", "Balanced", "Quiet"]
    for idx, hotel in enumerate(ordered[:3]):
        hotel["style"] = styles[idx]
        hotel["comfort"] = comforts[idx]
    return ordered[:3]


class SerpApiHotelsProvider(ServiceProvider):
    """Live hotel rates via SerpApi Google Hotels engine."""

    def __init__(self) -> None:
        super().__init__(
            name="serpapi-hotels",
            label="Google Hotels (SerpApi)",
            capability="hotels",
            tier="live_priced",
            priority=10,
            required_env=("SERPAPI_API_KEY",),
            requires_live=True,
            timeout_s=10.0,
        )

    async def query(
        self,
        *,
        dest_id: str,
        dest_name: str,
        dest_coords: dict,
        start_date: str | None = None,
        days: int = 3,
        travellers: int = 2,
        default_image: str = DEFAULT_IMAGE,
        **_,
    ) -> dict | None:
        check_in, check_out = _dates(start_date, max(1, days - 1))
        data = await fetch_json(
            "https://serpapi.com/search.json",
            params={
                "engine": "google_hotels",
                "api_key": os.getenv("SERPAPI_API_KEY", "").strip(),
                "q": f"{dest_name} hotels",
                "check_in_date": check_in,
                "check_out_date": check_out,
                "adults": max(1, min(9, travellers)),
                "currency": "INR",
                "hl": "en",
            },
            http_timeout=self.timeout_s,
            ttl=1800,
        )
        props = data.get("properties") or []
        hotels = []
        rooms = max(1, (max(1, travellers) + 1) // 2)
        for idx, prop in enumerate(props):
            rate = (prop.get("rate_per_night") or {}).get("extracted_lowest")
            if not isinstance(rate, (int, float)) or rate <= 0:
                continue
            per_person_night = max(250, int(round((float(rate) * rooms) / max(1, travellers))))
            gps = prop.get("gps_coordinates") or {}
            coords = {
                "lat": float(gps.get("latitude", dest_coords["lat"])),
                "lng": float(gps.get("longitude", dest_coords["lng"])),
            }
            imgs = prop.get("images") or []
            img_url = (
                safe_image_url((imgs[0] or {}).get("thumbnail")) if imgs else None
            ) or default_image
            rating = prop.get("overall_rating")
            summary = f"Live nightly rate on Google Hotels ({check_in})."
            if rating:
                summary = f"Rated {rating}/5 · {summary}"
            hotels.append(
                {
                    "id": f"{slugify(dest_id)}-hotel-{idx}",
                    "style": "guesthouse",
                    "name": str(prop.get("name") or f"{dest_name} Stay")[:120],
                    "area": str(prop.get("neighborhood") or dest_name)[:100],
                    "summary": summary[:360],
                    "costPerPersonPerNight": per_person_night,
                    "confidence": "verified",
                    "coords": coords,
                    "image": img_url,
                    "amenities": [str(a)[:40] for a in (prop.get("amenities") or [])[:5]],
                    "comfort": "Balanced",
                    "source": self.label,
                    "retrievedAt": now_iso(),
                    "bookingUrl": _booking_url(
                        str(prop.get("name") or dest_name), check_in, check_out, travellers
                    ),
                }
            )
            if len(hotels) >= 6:
                break
        if not hotels:
            return None
        return {"hotels": _assign_styles(hotels), "source": self.label, "confidence": "verified"}


class LiteApiHotelsProvider(ServiceProvider):
    """Live hotel rates via LiteAPI v3.0 (Nuitée Connect)."""

    def __init__(self) -> None:
        super().__init__(
            name="liteapi-hotels",
            label="LiteAPI (Nuitée)",
            capability="hotels",
            tier="live_priced",
            priority=20,
            required_env=("LITEAPI_API_KEY",),
            requires_live=True,
            timeout_s=10.0,
        )

    async def query(
        self,
        *,
        dest_id: str,
        dest_name: str,
        dest_coords: dict,
        dest_country: str = "India",
        start_date: str | None = None,
        days: int = 3,
        travellers: int = 2,
        default_image: str = DEFAULT_IMAGE,
        **_,
    ) -> dict | None:
        check_in, check_out = _dates(start_date, max(1, days - 1))
        data = await fetch_json(
            "https://api.liteapi.travel/v3.0/hotels/rates",
            method="POST",
            headers={
                "X-API-Key": os.getenv("LITEAPI_API_KEY", "").strip(),
                "Content-Type": "application/json",
            },
            json_body={
                "checkin": check_in,
                "checkout": check_out,
                "currency": "USD",
                "guestNationality": "IN",
                "cityName": dest_name,
                "countryCode": "IN" if dest_country == "India" else "",
                "occupancies": [{"adults": max(1, min(6, travellers))}],
                "timeout": 5,
            },
            http_timeout=self.timeout_s,
            ttl=1800,
        )
        rows = data.get("data") or []
        nights = max(1, days - 1)
        hotels = []
        for idx, row in enumerate(rows[:6]):
            room_types = row.get("roomTypes") or []
            if not room_types:
                continue
            offer = room_types[0].get("offerRetailRate") or {}
            amount = offer.get("amount")
            currency = str(offer.get("currency") or "USD")
            if not isinstance(amount, (int, float)) or amount <= 0:
                continue
            total_inr = await fx_to_inr(float(amount), currency)
            per_person_night = max(250, int(round(total_inr / (nights * max(1, travellers)))))
            hotels.append(
                {
                    "id": f"{slugify(dest_id)}-lite-{idx}",
                    "style": "guesthouse",
                    "name": str(row.get("name") or f"{dest_name} Hotel")[:120],
                    "area": dest_name,
                    "summary": f"Live room rate via LiteAPI ({check_in} to {check_out}).",
                    "costPerPersonPerNight": per_person_night,
                    "confidence": "verified",
                    "coords": dest_coords,
                    "image": default_image,
                    "amenities": ["Live rate", "Instant check"],
                    "comfort": "Balanced",
                    "source": self.label,
                    "retrievedAt": now_iso(),
                    "bookingUrl": _booking_url(dest_name, check_in, check_out, travellers),
                }
            )
        if not hotels:
            return None
        return {"hotels": _assign_styles(hotels), "source": self.label, "confidence": "verified"}


class OverpassHotelsProvider(ServiceProvider):
    """Zero-key real named accommodations from OpenStreetMap Overpass (indicative rates)."""

    def __init__(self) -> None:
        super().__init__(
            name="osm-overpass-stays",
            label="OpenStreetMap Stays",
            capability="hotels",
            tier="live_open",
            priority=40,
            requires_live=True,
            timeout_s=7.0,
        )

    async def query(
        self,
        *,
        dest_id: str,
        dest_name: str,
        dest_coords: dict,
        dest_country: str = "India",
        start_date: str | None = None,
        days: int = 3,
        travellers: int = 2,
        default_image: str = DEFAULT_IMAGE,
        **_,
    ) -> dict | None:
        check_in, check_out = _dates(start_date, max(1, days - 1))
        lat, lng = dest_coords["lat"], dest_coords["lng"]
        query = (
            f"[out:json][timeout:6];"
            f'node["tourism"~"hotel|hostel|guest_house|camp_site"](around:6000,{lat},{lng});'
            f"out 12;"
        )
        data = await fetch_json(
            "https://overpass-api.de/api/interpreter",
            params={"data": query},
            http_timeout=self.timeout_s,
            ttl=86400,
        )
        is_india = dest_country.lower() == "india"
        base_rates = {
            "hostel": 750 if is_india else 2800,
            "guesthouse": 1600 if is_india else 5200,
            "camp": 2200 if is_india else 6800,
        }
        chosen: dict[str, dict] = {}
        for el in data.get("elements") or []:
            tags = el.get("tags") or {}
            title = str(tags.get("name:en") or tags.get("name") or "").strip()
            if not title:
                continue
            raw_kind = str(tags.get("tourism") or "hotel")
            style = (
                "hostel"
                if raw_kind == "hostel"
                else "camp"
                if raw_kind == "camp_site"
                else "guesthouse"
            )
            if style in chosen:
                # Re-slot extras into missing styles so user gets up to 3 comparisons.
                alt = next((s for s in ("hostel", "guesthouse", "camp") if s not in chosen), None)
                if not alt:
                    continue
                style = alt
            chosen[style] = {
                "id": f"{slugify(dest_id)}-stay-{style}-{el.get('id', len(chosen))}"[:64],
                "style": style,
                "name": title[:120],
                "area": str(tags.get("addr:suburb") or tags.get("addr:city") or dest_name)[:100],
                "summary": "Real property mapped on OpenStreetMap. Check Booking.com for live rates.",
                "costPerPersonPerNight": base_rates[style],
                "confidence": "estimated",
                "coords": {"lat": float(el["lat"]), "lng": float(el["lon"])},
                "image": default_image,
                "amenities": [
                    raw_kind.replace("_", " ").title(),
                    "Indicative est.",
                ],
                "comfort": "Budget"
                if style == "hostel"
                else "Quiet"
                if style == "camp"
                else "Balanced",
                "source": self.label,
                "retrievedAt": now_iso(),
                "bookingUrl": _booking_url(title, check_in, check_out, travellers),
            }
            if len(chosen) >= 3:
                break
        if not chosen:
            return None
        return {"hotels": list(chosen.values()), "source": self.label, "confidence": "estimated"}


class EstimatedHotelsProvider(ServiceProvider):
    """Indicative stay tier fallback when live hotel APIs and Overpass are unavailable."""

    def __init__(self) -> None:
        super().__init__(
            name="estimated-hotels",
            label="Indicative stay estimates",
            capability="hotels",
            tier="estimated",
            priority=99,
            requires_live=False,
        )

    async def query(
        self,
        *,
        dest_id: str,
        dest_name: str,
        dest_coords: dict,
        dest_country: str = "India",
        start_date: str | None = None,
        days: int = 3,
        travellers: int = 2,
        default_image: str = DEFAULT_IMAGE,
        **_,
    ) -> dict:
        check_in, check_out = _dates(start_date, max(1, days - 1))
        is_india = dest_country.lower() == "india"
        tiers = [
            ("hostel", f"{dest_name} Social Hostel", 700 if is_india else 2600, "Budget"),
            ("guesthouse", f"{dest_name} Central Stay", 1500 if is_india else 4900, "Balanced"),
            ("camp", f"{dest_name} Quiet Retreat", 2200 if is_india else 6500, "Quiet"),
        ]
        url = _booking_url(dest_name, check_in, check_out, travellers)
        hotels = [
            {
                "id": f"{slugify(dest_id)}-stay-{style}",
                "style": style,
                "name": name,
                "area": dest_name,
                "summary": "Indicative nightly budget. Set SERPAPI_API_KEY or LITEAPI_API_KEY for live rates.",
                "costPerPersonPerNight": rate,
                "confidence": "estimated",
                "coords": {
                    "lat": dest_coords["lat"] + idx * 0.006,
                    "lng": dest_coords["lng"] + idx * 0.006,
                },
                "image": default_image,
                "amenities": ["Indicative est.", comfort],
                "comfort": comfort,
                "source": self.label,
                "retrievedAt": now_iso(),
                "bookingUrl": url,
            }
            for idx, (style, name, rate, comfort) in enumerate(tiers)
        ]
        return {"hotels": hotels, "source": self.label, "confidence": "estimated"}
