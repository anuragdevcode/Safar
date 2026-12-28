"""Real-time pricing & honest fallback adapters for flights, hotels, trains, buses, and cabs."""

import calendar
import math
import os
import re
from datetime import date, timedelta
from urllib.parse import quote_plus, urlparse

from .activities import OVERPASS_ENDPOINTS
from .base import (
    ServiceProvider,
    fetch_json,
    is_duffel_sandbox_key,
    is_liteapi_sandbox_key,
    make_provenance,
    now_iso,
    safe_booking_url,
)
from .geo import (
    DEFAULT_IMAGE,
    convert_to_inr,
    cost_tier,
    country_stay_rates,
    haversine_km,
    resolve_country_code,
    resolve_iata,
    resolve_station_code,
    safe_image_url,
    slugify,
)
from .guides import get_guide

# Real cross-border rail/bus clusters where overland connections genuinely exist.
_CROSS_BORDER_OVERLAND_CLUSTERS: tuple[frozenset[str], ...] = (
    frozenset({"IN", "NP", "BT"}),
    frozenset({"SG", "MY", "TH", "KH", "VN"}),
    frozenset(
        {
            "FR",
            "GB",
            "BE",
            "NL",
            "DE",
            "CH",
            "AT",
            "IT",
            "ES",
            "PT",
            "CZ",
            "HU",
            "PL",
            "DK",
            "NO",
            "SE",
        }
    ),
    frozenset({"US", "CA"}),
)


_UNRELIABLE_IMAGE_HOST_RE = re.compile(
    r"(^|\.)(lh\d+\.googleusercontent\.com|encrypted-tbn\d*\.gstatic\.com|streetviewpixels-pa\.googleapis\.com)$",
    re.IGNORECASE,
)

_HOSTEL_KEYWORDS_RE = re.compile(
    r"\b(hostel|dorm|dormitory|capsule|pod\s+hotel|bunk|backpacker|zostel)\b",
    re.IGNORECASE,
)
_CAMP_KEYWORDS_RE = re.compile(
    r"\b(camp|camping|campsite|camp\s+site|tent|tented|glamp|glamping|eco[\s-]?lodge|forest\s+lodge|cabin|chalet|ryokan|farmstay|homestay\s+retreat|nature\s+retreat|quiet\s+retreat|wilderness)\b",
    re.IGNORECASE,
)
_HOTEL_OVERRIDE_RE = re.compile(
    r"\b(hotel|resort|suite|suites|inn|apartment|apart-hotel|aparthotel|condotel|residence|motel|palace\s+hotel|plaza|tower|business\s+hotel|grand\s+hotel|[345][\s-]?star)\b",
    re.IGNORECASE,
)


def _format_inr(amount: int | float) -> str:
    """Format an INR amount with Indian en-IN lakh/crore grouping (e.g. ₹1,34,158)."""
    rounded = int(round(float(amount)))
    sign = "-" if rounded < 0 else ""
    digits = str(abs(rounded))
    if len(digits) <= 3:
        return f"{sign}₹{digits}"
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.append(head[-2:])
        head = head[:-2]
    if head:
        groups.append(head)
    return f"{sign}₹{','.join(reversed(groups))},{tail}"


def _parse_month_number(month: str | None) -> int | None:
    if not month or not isinstance(month, str):
        return None
    norm = month.strip().lower()
    for idx in range(1, 13):
        if norm in (calendar.month_name[idx].lower(), calendar.month_abbr[idx].lower()):
            return idx
    return None


def resolve_travel_dates(
    start_date: str | None,
    days: int,
    month: str | None = None,
    *,
    today: date | None = None,
) -> tuple[str, str]:
    """Resolve outbound/return ISO dates inside the requested month (never defaulting to Jan for Feb)."""
    ref_today = today or date.today()
    base: date | None = None
    if start_date:
        try:
            parsed = date.fromisoformat(start_date)
            if parsed >= ref_today:
                base = parsed
        except ValueError:
            pass
    if base is None:
        target_month = _parse_month_number(month)
        if target_month is not None:
            if target_month > ref_today.month:
                year = ref_today.year
                day = min(15, calendar.monthrange(year, target_month)[1])
            elif target_month < ref_today.month:
                year = ref_today.year + 1
                day = min(15, calendar.monthrange(year, target_month)[1])
            else:
                last_day = calendar.monthrange(ref_today.year, target_month)[1]
                candidate_day = max(15, ref_today.day + 7)
                if candidate_day <= last_day:
                    year, day = ref_today.year, candidate_day
                else:
                    year = ref_today.year + 1
                    day = min(15, calendar.monthrange(year, target_month)[1])
            base = date(year, target_month, day)
        else:
            base = ref_today + timedelta(days=21)
    return base.isoformat(), (base + timedelta(days=max(1, days))).isoformat()


def _dates(start_date: str | None, days: int, month: str | None = None) -> tuple[str, str]:
    return resolve_travel_dates(start_date, days, month=month)


def _is_reliable_image_url(url: str | None) -> bool:
    """Reject blocked/flaky Googleusercontent & gstatic hotlinks while allowing relative or CDN HTTPS URLs."""
    cleaned = safe_image_url(url)
    if not cleaned:
        return False
    if cleaned.startswith("/"):
        return True
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    if not host or _UNRELIABLE_IMAGE_HOST_RE.search(host):
        return False
    return parsed.scheme == "https"


def _pick_reliable_hotel_image(images: list | None, default_image: str) -> str:
    """Pick the first reliable HTTPS thumbnail/original image, else fall back to the destination hero."""
    if not isinstance(images, list):
        return default_image
    for key in ("thumbnail", "original_image"):
        for img in images:
            if not isinstance(img, dict):
                continue
            candidate = safe_image_url(img.get(key))
            if candidate and _is_reliable_image_url(candidate):
                return candidate
    return default_image


def _classify_stay_style(
    name: str,
    room_type: str | None = None,
    amenities: list[str] | None = None,
) -> str:
    """Classify a property into Safar's wire enum (hostel/guesthouse/camp) honestly."""
    primary_blob = f"{name} {room_type or ''}"
    if _HOSTEL_KEYWORDS_RE.search(primary_blob):
        return "hostel"
    # Urban 3/4/5-star hotels, resorts, and suites must never be mislabeled as camps.
    if _CAMP_KEYWORDS_RE.search(primary_blob) and not _HOTEL_OVERRIDE_RE.search(primary_blob):
        return "camp"
    if _CAMP_KEYWORDS_RE.search(name) and "hotel" not in (room_type or "").lower():
        if not re.search(r"\b[345][\s-]?star\b|\bsuite\b|\bresort\b", primary_blob, re.IGNORECASE):
            return "camp"
    return "guesthouse"


def _assign_styles(hotels: list[dict]) -> list[dict]:
    """Select up to 3 price-ordered stays while keeping honest hostel/guesthouse/camp classification."""
    if not hotels:
        return []
    ordered = sorted(hotels, key=lambda h: h["costPerPersonPerNight"])
    for hotel in ordered:
        hotel["style"] = _classify_stay_style(
            str(hotel.get("name") or ""),
            hotel.get("roomType"),
            hotel.get("amenities"),
        )
    # Prefer distinct natural styles when genuinely present, never relabeling hotels into camps/hostels.
    chosen: list[dict] = []
    seen_ids: set[str] = set()
    for target_style in ("hostel", "guesthouse", "camp"):
        match = next((h for h in ordered if h["style"] == target_style), None)
        if match and match["id"] not in seen_ids:
            chosen.append(match)
            seen_ids.add(match["id"])
    for hotel in ordered:
        if len(chosen) >= 3:
            break
        if hotel["id"] not in seen_ids:
            chosen.append(hotel)
            seen_ids.add(hotel["id"])
    chosen.sort(key=lambda h: h["costPerPersonPerNight"])
    comforts = ["Budget", "Balanced", "Quiet"]
    for idx, hotel in enumerate(chosen):
        hotel["comfort"] = comforts[min(idx, len(comforts) - 1)]
    return chosen


def _round50(amount: float) -> int:
    return max(50, int(round(amount / 50.0) * 50))


def _iso_duration_minutes(value: str | int | None) -> int | None:
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, str):
        match = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?$", value)
        if match:
            return int(match.group(1) or 0) * 60 + int(match.group(2) or 0)
    return None


def _iso_duration_label(value: str | int | None) -> str:
    mins = _iso_duration_minutes(value)
    if mins and mins > 0:
        h, m = divmod(mins, 60)
        return f"{h}h {m}m" if h and m else f"{h}h" if h else f"{m}m"
    if isinstance(value, str) and value.strip():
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


def _rail_booking_url(origin: str, dest: str, is_india: bool) -> str:
    if is_india:
        return "https://www.irctc.co.in/nget/train-search"
    return f"https://www.rome2rio.com/s/{quote_plus(origin)}/{quote_plus(dest)}"


def _bus_booking_url(origin: str, dest: str, is_india: bool) -> str:
    if is_india:
        return f"https://www.redbus.in/bus-tickets/{slugify(origin)}-to-{slugify(dest)}"
    return f"https://www.rome2rio.com/s/{quote_plus(origin)}/{quote_plus(dest)}"


def _overland_allowed(
    origin_country: str,
    dest_country: str,
    km: float,
    cap_km: float,
    *,
    origin_country_code: str | None = None,
    dest_country_code: str | None = None,
) -> bool:
    if km <= 20 or km > cap_km:
        return False
    oc = (origin_country_code or resolve_country_code(origin_country) or "").upper()
    dc = (dest_country_code or resolve_country_code(dest_country) or "").upper()
    if oc and dc and oc == dc:
        return True
    if origin_country and origin_country.lower() == dest_country.lower():
        return True
    if oc and dc and km <= 1400:
        return any(oc in cluster and dc in cluster for cluster in _CROSS_BORDER_OVERLAND_CLUSTERS)
    return False


def unavailable_transport_option(
    *,
    dest_id: str,
    origin: str,
    dest_name: str,
    origin_coords: dict,
    dest_coords: dict,
    mode: str,
    reason: str,
) -> dict:
    """Honest unavailable card when a mode cannot serve a route (never fabricates fake fares)."""
    retrieved_at = now_iso()
    return {
        "id": f"{slugify(dest_id)}-{mode}-unavailable",
        "mode": mode,
        "label": f"{mode.title()} unavailable",
        "operatorNote": f"{origin} to {dest_name} · {reason}",
        "departure": "00:00",
        "arrival": "00:00",
        "duration": "—",
        "costPerPersonRoundTrip": 0,
        "oneWayCost": 0,
        "confidence": "estimated",
        "available": False,
        "unavailableReason": reason[:200],
        "pros": reason[:200],
        "routePoints": [origin_coords, dest_coords],
        "originHub": origin,
        "destinationHub": dest_name,
        "source": "Route availability check",
        "retrievedAt": retrieved_at,
        "provenance": make_provenance(
            status="unavailable",
            provider="Route check",
            source="Overland corridor unavailable",
            retrieved_at=retrieved_at,
            disclaimer=reason,
        ),
    }


def _pick_top_flight_offers(offers: list[dict], limit: int = 3) -> list[dict]:
    """Keep distinct Cheapest, Fastest, and Non-stop offers for side-by-side comparison."""
    if not offers:
        return []
    by_price = sorted(offers, key=lambda o: o["costPerPersonRoundTrip"])
    chosen: list[dict] = []
    seen_sigs: set[tuple] = set()

    def _add(item: dict) -> None:
        sig = (
            item.get("carrier"),
            item.get("costPerPersonRoundTrip"),
            item.get("duration"),
            item.get("stops"),
        )
        if sig in seen_sigs or len(chosen) >= limit:
            return
        seen_sigs.add(sig)
        chosen.append(item)

    _add(by_price[0])
    non_stops = [o for o in by_price if o.get("stops") == 0]
    if non_stops:
        _add(non_stops[0])
    by_dur = sorted(
        offers,
        key=lambda o: (o.get("_dur_min") or 10**6, o["costPerPersonRoundTrip"]),
    )
    _add(by_dur[0])
    for item in by_price:
        if len(chosen) >= limit:
            break
        _add(item)
    for item in chosen:
        item.pop("_dur_min", None)
    return chosen


class DuffelFlightsProvider(ServiceProvider):
    """Live or test-sandbox flight offers via Duffel Air API v2 (never mislabels sandbox as live)."""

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
        month: str | None = None,
        days: int = 3,
        travellers: int = 2,
        **_,
    ) -> dict | None:
        orig_hub = resolve_iata(origin_coords["lat"], origin_coords["lng"])
        dest_hub = resolve_iata(dest_coords["lat"], dest_coords["lng"])
        if not orig_hub or not dest_hub or orig_hub[0] == dest_hub[0]:
            return None
        out_date, ret_date = _dates(start_date, days, month=month)
        token = os.getenv("DUFFEL_API_KEY", "").strip()
        is_sandbox = is_duffel_sandbox_key(token)
        pax = max(1, min(9, travellers))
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
                    "passengers": [{"type": "adult"} for _ in range(pax)],
                    "cabin_class": "economy",
                }
            },
            http_timeout=self.timeout_s,
            ttl=900,
        )
        raw_offers = (data.get("data") or {}).get("offers") or []
        if not raw_offers:
            return None
        retrieved_at = now_iso()
        fallback_url = _google_flights_url(orig_hub[0], dest_hub[0], out_date, ret_date)
        parsed_offers: list[dict] = []
        for idx, offer in enumerate(
            sorted(raw_offers, key=lambda o: float(o.get("total_amount") or 1e12))[:12]
        ):
            raw_total = offer.get("total_amount")
            cur = str(offer.get("total_currency") or "USD").upper()
            try:
                raw_float = float(raw_total)
            except (TypeError, ValueError):
                continue
            converted = await convert_to_inr(raw_float, cur)
            if converted is None:
                continue  # Refuse to fabricate FX conversion for unknown currencies.
            total_inr, fx_rate, _ = converted
            per_person = max(500, round(total_inr / pax))
            slice0 = (offer.get("slices") or [{}])[0]
            segs = slice0.get("segments") or [{}]
            seg0, seg_last = segs[0], segs[-1]
            carrier = ((offer.get("owner") or {}).get("name") or "Airline").strip()
            flight_no = str(seg0.get("marketing_carrier_flight_number") or "").strip()
            carrier_code = str(
                ((seg0.get("marketing_carrier") or {}).get("iata_code") or "")
            ).strip()
            service_num = f"{carrier_code} {flight_no}".strip() or None
            stops = max(0, len(segs) - 1)
            stops_label = "Non-stop" if stops == 0 else f"{stops} stop{'s' if stops > 1 else ''}"
            label_suffix = " (Sandbox)" if is_sandbox else ""
            source_label = "Duffel Air API (Test Sandbox)" if is_sandbox else self.label
            prov = make_provenance(
                status="sandbox" if is_sandbox else "live",
                provider="Duffel (Sandbox)" if is_sandbox else "Duffel",
                source=source_label,
                is_sandbox=is_sandbox,
                retrieved_at=retrieved_at,
                currency_original=cur,
                price_original=raw_float / pax,
                fx_rate=fx_rate,
                disclaimer=(
                    "Synthetic Duffel test-mode fare — not a real bookable price."
                    if is_sandbox
                    else "Live round-trip fare quote. Verify baggage & rules before booking."
                ),
            )
            item = {
                "id": f"{slugify(dest_id)}-flight-duffel-{idx}"[:64],
                "mode": "flight",
                "label": f"{carrier} ({stops_label}){label_suffix}",
                "operatorNote": (
                    f"{orig_hub[0]} → {dest_hub[0]} · "
                    f"{'Sandbox test offer' if is_sandbox else 'Live Duffel offer'} ({out_date})"
                ),
                "departure": _hhmm(seg0.get("departing_at"), "09:00"),
                "arrival": _hhmm(seg_last.get("arriving_at"), "12:00"),
                "duration": _iso_duration_label(slice0.get("duration")),
                "_dur_min": _iso_duration_minutes(slice0.get("duration")),
                "costPerPersonRoundTrip": per_person,
                "oneWayCost": round(per_person / 2),
                "confidence": "estimated" if is_sandbox else "verified",
                "available": True,
                "carrier": carrier[:80],
                "stops": stops,
                "pros": (
                    "Duffel sandbox fare for testing only — check Google Flights for real prices."
                    if is_sandbox
                    else f"Live round-trip fare from {self.label}. Verify baggage & terms."
                ),
                "routePoints": [origin_coords, dest_coords],
                "originHub": orig_hub[1],
                "destinationHub": dest_hub[1],
                "source": source_label,
                "retrievedAt": retrieved_at,
                "bookingUrl": fallback_url,
                "provenance": prov,
            }
            if service_num:
                item["serviceNumber"] = service_num[:40]
            parsed_offers.append(item)
        selected = _pick_top_flight_offers(parsed_offers, limit=3)
        if not selected:
            return None
        return {
            "options": selected,
            "source": selected[0]["source"],
            "confidence": "estimated" if is_sandbox else "verified",
            "isSandbox": is_sandbox,
            "pricingStatus": "sandbox" if is_sandbox else "live",
            "provenance": selected[0]["provenance"],
        }


class SerpApiFlightsProvider(ServiceProvider):
    """Live Google Flights pricing via SerpApi (returns up to 3 distinct offers in INR)."""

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
        month: str | None = None,
        days: int = 3,
        travellers: int = 2,
        **_,
    ) -> dict | None:
        orig_hub = resolve_iata(origin_coords["lat"], origin_coords["lng"])
        dest_hub = resolve_iata(dest_coords["lat"], dest_coords["lng"])
        if not orig_hub or not dest_hub or orig_hub[0] == dest_hub[0]:
            return None
        out_date, ret_date = _dates(start_date, days, month=month)
        pax = max(1, min(9, travellers))
        req_type = 1
        data = await fetch_json(
            "https://serpapi.com/search.json",
            params={
                "engine": "google_flights",
                "api_key": os.getenv("SERPAPI_API_KEY", "").strip(),
                "departure_id": orig_hub[0],
                "arrival_id": dest_hub[0],
                "outbound_date": out_date,
                "return_date": ret_date,
                "adults": pax,
                "currency": "INR",
                "hl": "en",
                "type": req_type,
            },
            http_timeout=self.timeout_s,
            ttl=900,
        )
        raw_adults = (data.get("search_parameters") or {}).get("adults")
        try:
            effective_adults = (
                max(1, int(raw_adults))
                if raw_adults is not None and not isinstance(raw_adults, bool)
                else pax
            )
        except (TypeError, ValueError):
            effective_adults = pax
        candidates = (data.get("best_flights") or []) + (data.get("other_flights") or [])
        priced = [
            f
            for f in candidates
            if isinstance(f.get("price"), (int, float))
            and not isinstance(f.get("price"), bool)
            and math.isfinite(float(f["price"]))
            and float(f["price"]) > 0
        ]
        if not priced:
            return None
        meta_url = safe_booking_url((data.get("search_metadata") or {}).get("google_flights_url"))
        booking_url = meta_url or _google_flights_url(orig_hub[0], dest_hub[0], out_date, ret_date)
        retrieved_at = now_iso()
        parsed_offers: list[dict] = []
        for idx, flight in enumerate(sorted(priced, key=lambda f: float(f["price"]))[:12]):
            legs = flight.get("flights") or [{}]
            first_leg, last_leg = legs[0], legs[-1]
            airline = str(first_leg.get("airline") or "Airline").strip()
            flight_no = str(first_leg.get("flight_number") or "").strip() or None
            # Google Flights (SerpApi) quotes the total fare for all requested `adults`.
            group_fare = float(flight["price"])
            per_person_quote = group_fare / effective_adults
            flight_type = str(flight.get("type") or "").strip().lower()
            is_one_way = req_type == 2 or "one way" in flight_type
            if is_one_way:
                one_way = max(100, int(round(per_person_quote)))
                round_trip = one_way * 2
            else:
                round_trip = max(100, int(round(per_person_quote)))
                one_way = round(round_trip / 2)
            stops = max(0, len(legs) - 1)
            stops_label = "Non-stop" if stops == 0 else f"{stops} stop{'s' if stops > 1 else ''}"
            disclaimer = (
                f"Live round-trip fare ({_format_inr(round_trip)}/person from "
                f"{_format_inr(group_fare)} total for {effective_adults} adults) via Google Flights. "
                "Reconfirm before purchase."
                if effective_adults > 1 and not is_one_way
                else (
                    f"One-way fare ({_format_inr(one_way)}/person) doubled for round-trip estimate "
                    "via Google Flights. Reconfirm before purchase."
                    if is_one_way
                    else "Live round-trip fare via Google Flights. Reconfirm before purchase."
                )
            )
            op_note = f"{orig_hub[0]} → {dest_hub[0]} · Google Flights live ({out_date})" + (
                f" · per person from {effective_adults}-adult quote" if effective_adults > 1 else ""
            )
            prov = make_provenance(
                status="live",
                provider="SerpApi",
                source=self.label,
                is_sandbox=False,
                retrieved_at=retrieved_at,
                currency_original="INR",
                price_original=round_trip,
                fx_rate=1.0,
                disclaimer=disclaimer,
            )
            item = {
                "id": f"{slugify(dest_id)}-flight-serpapi-{idx}"[:64],
                "mode": "flight",
                "label": f"{airline} ({stops_label})",
                "operatorNote": op_note[:320],
                "departure": _hhmm((first_leg.get("departure_airport") or {}).get("time"), "09:00"),
                "arrival": _hhmm((last_leg.get("arrival_airport") or {}).get("time"), "12:00"),
                "duration": _iso_duration_label(flight.get("total_duration")),
                "_dur_min": _iso_duration_minutes(flight.get("total_duration")),
                "costPerPersonRoundTrip": round_trip,
                "oneWayCost": one_way,
                "confidence": "verified",
                "available": True,
                "carrier": airline[:80],
                "stops": stops,
                "pros": disclaimer[:320],
                "routePoints": [origin_coords, dest_coords],
                "originHub": orig_hub[1],
                "destinationHub": dest_hub[1],
                "source": self.label,
                "retrievedAt": retrieved_at,
                "bookingUrl": booking_url,
                "provenance": prov,
            }
            if flight_no:
                item["serviceNumber"] = flight_no[:40]
            parsed_offers.append(item)
        selected = _pick_top_flight_offers(parsed_offers, limit=3)
        return {
            "options": selected,
            "source": self.label,
            "confidence": "verified",
            "isSandbox": False,
            "pricingStatus": "live",
            "provenance": selected[0]["provenance"],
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
        month: str | None = None,
        days: int = 3,
        **_,
    ) -> dict | None:
        km = haversine_km(
            origin_coords["lat"], origin_coords["lng"], dest_coords["lat"], dest_coords["lng"]
        )
        if km < 180:
            return None
        out_date, ret_date = _dates(start_date, days, month=month)
        orig_hub = resolve_iata(origin_coords["lat"], origin_coords["lng"], max_km=600)
        dest_hub = resolve_iata(dest_coords["lat"], dest_coords["lng"], max_km=600)
        domestic = origin_country.lower() == dest_country.lower()
        guide = get_guide(dest_id, dest_name)
        air_access = guide.get("airAccess") if guide else None
        round_trip = _round50(3600 + km * 3.8) if domestic else _round50(14000 + km * 7.2)
        total_min = int(round(60 + km / 13.0))
        h, m = divmod(total_min, 60)
        arr_h = (8 + h) % 24
        retrieved_at = now_iso()
        prov = make_provenance(
            status="estimate",
            provider="Corridor est.",
            source=self.label,
            retrieved_at=retrieved_at,
            disclaimer="Distance-based estimate. Configure SERPAPI_API_KEY or DUFFEL_API_KEY for live fares.",
        )
        dest_hub_label = dest_hub[1] if dest_hub else f"{dest_name} Airport"
        air_note = str((air_access or {}).get("note") or "").strip()
        if air_access and air_access.get("hubSuffix"):
            dest_hub_label = f"{dest_hub_label} {air_access['hubSuffix']}"[:120]
        pros = "Fastest option. Configure SERPAPI_API_KEY or DUFFEL_API_KEY for live fares."
        if air_note:
            pros = f"{air_note} Configure SERPAPI_API_KEY or DUFFEL_API_KEY for live fares."[:320]
        return {
            "options": [
                {
                    "id": f"{slugify(dest_id)}-flight-est",
                    "mode": "flight",
                    "label": f"Economy Flight ({'Domestic' if domestic else 'International'})",
                    "operatorNote": f"{origin} to {dest_name} · ~{round(km)} km air corridor"
                    + (f" · {air_note}" if air_note else ""),
                    "departure": "08:00",
                    "arrival": f"{arr_h:02d}:{m:02d}",
                    "duration": f"{h}h {m}m",
                    "costPerPersonRoundTrip": round_trip,
                    "oneWayCost": round(round_trip / 2),
                    "confidence": "estimated",
                    "available": True,
                    "pros": pros[:320],
                    "routePoints": [origin_coords, dest_coords],
                    "originHub": orig_hub[1] if orig_hub else f"{origin} Airport",
                    "destinationHub": dest_hub_label,
                    "source": self.label,
                    "retrievedAt": retrieved_at,
                    "bookingUrl": _google_flights_url(
                        orig_hub[0] if orig_hub else origin,
                        dest_hub[0] if dest_hub else dest_name,
                        out_date,
                        ret_date,
                    ),
                    "provenance": prov,
                }
            ],
            "source": self.label,
            "confidence": "estimated",
            "pricingStatus": "estimate",
            "provenance": prov,
        }


class RapidApiIrctcProvider(ServiceProvider):
    """Pluggable RapidAPI Indian Railway / IRCTC fare adapter with station-code lookup."""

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
        month: str | None = None,
        days: int = 3,
        **_,
    ) -> dict | None:
        out_date, _ = _dates(start_date, days, month=month)
        from_code = resolve_station_code(origin) or origin
        to_code = resolve_station_code(dest_name) or dest_name
        raw_url = os.getenv("RAPIDAPI_IRCTC_URL", "").strip()
        if "{" in raw_url and "}" in raw_url:
            url = raw_url.format(
                origin=quote_plus(origin),
                destination=quote_plus(dest_name),
                from_code=quote_plus(from_code),
                to_code=quote_plus(to_code),
                date=quote_plus(out_date),
            )
            params = None
        else:
            url = raw_url
            params = {
                "from": origin,
                "to": dest_name,
                "fromStationCode": from_code,
                "toStationCode": to_code,
                "date": out_date,
            }
        data = await fetch_json(
            url,
            params=params,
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
        retrieved_at = now_iso()
        options = []
        for idx, row in enumerate(trains[:3]):
            fare = row.get("fare") or row.get("price") or row.get("oneWayCost")
            if not isinstance(fare, (int, float)) or fare <= 0:
                continue
            one_way = int(round(float(fare)))
            label = str(row.get("train_name") or row.get("name") or "Express Train")
            number = str(row.get("train_number") or row.get("number") or "").strip()
            prov = make_provenance(
                status="live",
                provider="RapidAPI IRCTC",
                source=self.label,
                retrieved_at=retrieved_at,
                currency_original="INR",
                price_original=one_way * 2,
                fx_rate=1.0,
                disclaimer="Live fare returned by configured railway feed. Confirm seat availability on IRCTC.",
            )
            entry = {
                "id": f"{slugify(dest_id)}-train-live-{idx}"[:64],
                "mode": "train",
                "label": f"{label} ({number})" if number else label,
                "operatorNote": f"{from_code} → {to_code} · Live railway feed ({out_date})",
                "departure": _hhmm(str(row.get("from_std") or row.get("departure") or ""), "06:45"),
                "arrival": _hhmm(str(row.get("to_sta") or row.get("arrival") or ""), "13:30"),
                "duration": str(row.get("duration") or "—")[:40],
                "costPerPersonRoundTrip": one_way * 2,
                "oneWayCost": one_way,
                "confidence": "verified",
                "available": True,
                "carrier": label[:80],
                "pros": "Live fare returned by configured railway provider.",
                "routePoints": [origin_coords, dest_coords],
                "originHub": f"{origin} ({from_code})" if from_code != origin else f"{origin} Jn",
                "destinationHub": (
                    f"{dest_name} ({to_code})" if to_code != dest_name else f"{dest_name} Jn"
                ),
                "source": self.label,
                "retrievedAt": retrieved_at,
                "bookingUrl": "https://www.irctc.co.in/nget/train-search",
                "provenance": prov,
            }
            if number:
                entry["serviceNumber"] = number[:40]
            options.append(entry)
        if not options:
            return None
        return {
            "options": options,
            "source": self.label,
            "confidence": "verified",
            "pricingStatus": "live",
            "provenance": options[0]["provenance"],
        }


def _india_rail_fares(road_km: float) -> list[tuple[str, str, int]]:
    """Indicative Indian Railways slab fares (one-way per person): (class_label, suffix, fare_inr)."""
    ac3 = _round50(450 + min(road_km, 400) * 1.65 + max(0.0, road_km - 400) * 1.15)
    sleeper = _round50(180 + min(road_km, 400) * 0.65 + max(0.0, road_km - 400) * 0.48)
    if road_km < 550:
        chair = _round50(380 + road_km * 1.85)
        return [("AC Chair Car Express", "cc", chair), ("3A AC Express", "3a", ac3)]
    return [("3A AC Overnight Express", "3a", ac3), ("Sleeper Express (SL)", "sl", sleeper)]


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
        origin_country_code: str | None = None,
        dest_country_code: str | None = None,
        road_km: float | None = None,
        **_,
    ) -> dict | None:
        km = haversine_km(
            origin_coords["lat"], origin_coords["lng"], dest_coords["lat"], dest_coords["lng"]
        )
        if not _overland_allowed(
            origin_country,
            dest_country,
            km,
            3500,
            origin_country_code=origin_country_code,
            dest_country_code=dest_country_code,
        ):
            return None
        rail_km = float(road_km) * 0.98 if road_km and road_km > 20 else km * 1.25
        oc = (origin_country_code or resolve_country_code(origin_country) or "").upper()
        dc = (dest_country_code or resolve_country_code(dest_country) or "").upper()
        is_india = oc == "IN" and dc == "IN"
        guide = get_guide(dest_id, dest_name)
        rail_access = guide.get("railAccess") if guide else None
        no_station = bool(is_india and rail_access and rail_access.get("hasStation") is False)
        transfer_hours = 0.0
        transfer_cost = 0
        railhead_name = ""
        railhead_code = ""
        transfer_road_km = 0
        dest_stn = resolve_station_code(dest_name) if is_india else None
        if no_station:
            railhead_name = str(rail_access.get("railheadName") or "nearest railhead")
            railhead_code = str(rail_access.get("railheadCode") or "")
            transfer_hours = float(rail_access.get("transferHours") or 0.0)
            transfer_cost = int(rail_access.get("transferCostPerPerson") or 0)
            transfer_road_km = int(rail_access.get("transferRoadKm") or 0)
            rail_km = float(rail_access.get("railheadDistanceKm") or rail_km)
            dest_stn = railhead_code or None
        total_min = int(round(rail_km / (64.0 if is_india else 95.0) * 60))
        if no_station:
            total_min += int(round(transfer_hours * 60))
        h, m = divmod(max(60, total_min), 60)
        overnight = h >= 8
        dep = "06:30" if no_station else ("21:30" if overnight else "06:45")
        dep_h = 6 if no_station else (21 if overnight else 6)
        arr_h = (dep_h + h) % 24
        orig_stn = resolve_station_code(origin) if is_india else None
        retrieved_at = now_iso()
        booking_url = _rail_booking_url(origin, dest_name, is_india)
        rail_note = str((rail_access or {}).get("note") or "").strip()
        if no_station:
            disclaimer = (
                f"Slab-based rail + road transfer estimate; {dest_name} has no railway station. "
                "Check IRCTC and local taxi/bus fares."
            )[:320]
        elif is_india:
            disclaimer = "Slab-based corridor estimate. Official IRCTC API requires commercial partnership — check IRCTC for live fares."
        else:
            disclaimer = "Distance-based rail corridor estimate. Check local rail operator or Rome2Rio for live fares."
        prov = make_provenance(
            status="estimate",
            provider="Corridor est.",
            source=self.label,
            retrieved_at=retrieved_at,
            disclaimer=disclaimer,
        )
        if is_india:
            bands = _india_rail_fares(rail_km)
        else:
            per_km = {
                "budget_asia": 1.6,
                "india": 1.3,
                "mid_tier": 3.4,
                "high_cost": 6.8,
            }[cost_tier(dc, dest_country)]
            bands = [("Regional / Intercity Rail", "std", _round50(420 + rail_km * per_km))]
        options = []
        for label, suffix, one_way in bands:
            final_one_way = one_way + transfer_cost if no_station else one_way
            option_label = f"{label} to {railhead_name} + taxi/bus" if no_station else label
            if no_station:
                operator_note = (
                    f"{origin} to {railhead_name} rail + ~{transfer_road_km} km taxi/bus "
                    f"to {dest_name} · {rail_note}"
                )[:320]
                pros = f"{rail_note} Check IRCTC and local taxi/bus rates."[:320]
                destination_hub = (
                    f"{railhead_name} ({railhead_code}) → {dest_name} (taxi/bus)"
                    if railhead_code
                    else f"{railhead_name} → {dest_name} (taxi/bus)"
                )[:120]
            else:
                operator_note = f"{origin} to {dest_name} · ~{round(rail_km)} km rail corridor" + (
                    " (OSRM road ref)" if road_km else ""
                )
                pros = (
                    "Check IRCTC or ConfirmTkt for live seat availability and exact fares."
                    if is_india
                    else "Check local rail operator or Rome2Rio for live timetables and fares."
                )
                destination_hub = (
                    f"{dest_name} ({dest_stn})" if dest_stn else f"{dest_name} Station"
                )
            options.append(
                {
                    "id": f"{slugify(dest_id)}-train-est-{suffix}"[:64],
                    "mode": "train",
                    "label": option_label,
                    "operatorNote": operator_note,
                    "departure": dep,
                    "arrival": f"{arr_h:02d}:{m:02d}",
                    "duration": f"{h}h {m}m",
                    "costPerPersonRoundTrip": final_one_way * 2,
                    "oneWayCost": final_one_way,
                    "confidence": "estimated",
                    "available": True,
                    "pros": pros,
                    "routePoints": [origin_coords, dest_coords],
                    "originHub": f"{origin} ({orig_stn})" if orig_stn else f"{origin} Station",
                    "destinationHub": destination_hub,
                    "source": self.label,
                    "retrievedAt": retrieved_at,
                    "bookingUrl": booking_url,
                    "provenance": prov,
                }
            )
        return {
            "options": options,
            "source": self.label,
            "confidence": "estimated",
            "pricingStatus": "estimate",
            "provenance": prov,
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
        month: str | None = None,
        days: int = 3,
        **_,
    ) -> dict | None:
        out_date, _ = _dates(start_date, days, month=month)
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
        retrieved_at = now_iso()
        options = []
        for idx, row in enumerate(buses[:3]):
            fare = row.get("fare") or row.get("price") or row.get("oneWayCost")
            if not isinstance(fare, (int, float)) or fare <= 0:
                continue
            one_way = int(round(float(fare)))
            label = str(row.get("label") or row.get("operator") or "AC Volvo Coach")[:120]
            prov = make_provenance(
                status="live",
                provider="Bus Partner API",
                source=self.label,
                retrieved_at=retrieved_at,
                currency_original="INR",
                price_original=one_way * 2,
                fx_rate=1.0,
                disclaimer="Live seat fare returned by configured bus partner feed.",
            )
            options.append(
                {
                    "id": f"{slugify(dest_id)}-bus-live-{idx}"[:64],
                    "mode": "bus",
                    "label": label,
                    "operatorNote": f"{origin} → {dest_name} · Live bus feed ({out_date})",
                    "departure": _hhmm(str(row.get("departure") or ""), "22:00"),
                    "arrival": _hhmm(str(row.get("arrival") or ""), "06:00"),
                    "duration": str(row.get("duration") or "—")[:40],
                    "costPerPersonRoundTrip": one_way * 2,
                    "oneWayCost": one_way,
                    "confidence": "verified",
                    "available": True,
                    "carrier": label[:80],
                    "pros": "Live seat fare returned by configured bus partner API.",
                    "routePoints": [origin_coords, dest_coords],
                    "originHub": f"{origin} Bus Hub",
                    "destinationHub": f"{dest_name} Bus Stand",
                    "source": self.label,
                    "retrievedAt": retrieved_at,
                    "bookingUrl": _bus_booking_url(origin, dest_name, True),
                    "provenance": prov,
                }
            )
        if not options:
            return None
        return {
            "options": options,
            "source": self.label,
            "confidence": "verified",
            "pricingStatus": "live",
            "provenance": options[0]["provenance"],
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
        origin_country_code: str | None = None,
        dest_country_code: str | None = None,
        road_km: float | None = None,
        **_,
    ) -> dict | None:
        km = haversine_km(
            origin_coords["lat"], origin_coords["lng"], dest_coords["lat"], dest_coords["lng"]
        )
        if not _overland_allowed(
            origin_country,
            dest_country,
            km,
            1400,
            origin_country_code=origin_country_code,
            dest_country_code=dest_country_code,
        ):
            return None
        guide = get_guide(dest_id, dest_name)
        guide_road_km = (guide or {}).get("roadKm")
        actual_road_km = (
            float(road_km)
            if road_km and road_km > 20
            else float(guide_road_km)
            if guide_road_km
            else km * 1.28
        )
        oc = (origin_country_code or resolve_country_code(origin_country) or "").upper()
        dc = (dest_country_code or resolve_country_code(dest_country) or "").upper()
        is_india = oc == "IN" and dc == "IN"
        per_km = {
            "india": 2.0,
            "budget_asia": 1.7,
            "mid_tier": 2.8,
            "high_cost": 4.5,
        }[cost_tier(dc, dest_country)]
        guide_hours = float((guide or {}).get("roadDurationHours") or 0.0)
        total_min = (
            int(round(guide_hours * 60)) if guide_hours else int(round(actual_road_km / 48.0 * 60))
        )
        h, m = divmod(max(60, total_min), 60)
        overnight = h >= 6
        dep = "22:00" if overnight else "07:00"
        arr_h = ((22 if overnight else 7) + h) % 24
        retrieved_at = now_iso()
        booking_url = _bus_booking_url(origin, dest_name, is_india)
        route_note = str((guide or {}).get("roadRoute") or "").strip()
        route_text = f" {route_note}" if route_note else ""
        prov = make_provenance(
            status="estimate",
            provider="Corridor est.",
            source=self.label,
            retrieved_at=retrieved_at,
            disclaimer=(
                "Distance-based bus estimate. redBus/AbhiBus require commercial partner access — check redBus for live fares."
                if is_india
                else "Distance-based coach estimate. Check local coach operators or Rome2Rio for live fares."
            ),
        )
        india_bands = [
            (
                "AC Seater Coach",
                "seater",
                _round50(220 + actual_road_km * (per_km * 0.8)),
            ),
            (
                "Overnight AC Volvo Sleeper" if overnight else "Volvo Multi-Axle AC",
                "volvo",
                _round50(320 + actual_road_km * (per_km * 1.25)),
            ),
        ]
        if overnight and guide:
            # On long curated overnight routes, a sleeper Volvo is the more practical default.
            india_bands = [india_bands[1], india_bands[0]]
        bands = (
            india_bands
            if is_india
            else [("Intercity Coach", "coach", _round50(280 + actual_road_km * per_km))]
        )
        options = [
            {
                "id": f"{slugify(dest_id)}-bus-est-{suffix}"[:64],
                "mode": "bus",
                "label": label,
                "operatorNote": (
                    f"{origin} to {dest_name} · ~{round(actual_road_km)} km by road{route_text}"
                    + (" (OSRM)" if road_km else "")
                )[:320],
                "departure": dep,
                "arrival": f"{arr_h:02d}:{m:02d}",
                "duration": f"{h}h {m}m",
                "costPerPersonRoundTrip": one_way * 2,
                "oneWayCost": one_way,
                "confidence": "estimated",
                "available": True,
                "pros": (
                    "Saves one stay night on 3+ day trips. Check redBus for live seats & fares."
                    if overnight and is_india
                    else "Direct road connection. Verify live fares before booking."
                )[:320],
                "routePoints": [origin_coords, dest_coords],
                "originHub": f"{origin} Bus Hub",
                "destinationHub": f"{dest_name} Bus Stand",
                "source": self.label,
                "retrievedAt": retrieved_at,
                "bookingUrl": booking_url,
                "provenance": prov,
            }
            for label, suffix, one_way in bands
        ]
        return {
            "options": options,
            "source": self.label,
            "confidence": "estimated",
            "pricingStatus": "estimate",
            "provenance": prov,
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
        origin_country_code: str | None = None,
        dest_country_code: str | None = None,
        road_km: float | None = None,
        travellers: int = 2,
        **_,
    ) -> dict | None:
        km = haversine_km(
            origin_coords["lat"], origin_coords["lng"], dest_coords["lat"], dest_coords["lng"]
        )
        if not _overland_allowed(
            origin_country,
            dest_country,
            km,
            550,
            origin_country_code=origin_country_code,
            dest_country_code=dest_country_code,
        ):
            return None
        guide = get_guide(dest_id, dest_name)
        guide_road_km = (guide or {}).get("roadKm")
        actual_road_km = (
            float(road_km)
            if road_km and road_km > 20
            else float(guide_road_km)
            if guide_road_km
            else km * 1.28
        )
        per_km = {
            "india": 13.0,
            "budget_asia": 18.0,
            "mid_tier": 38.0,
            "high_cost": 72.0,
        }[cost_tier(dest_country_code, dest_country)]
        car_round_trip = max(1800, actual_road_km * 2 * per_km)
        per_person = _round50(car_round_trip / max(1, min(4, travellers)))
        guide_hours = float((guide or {}).get("roadDurationHours") or 0.0)
        total_min = (
            int(round(guide_hours * 60)) if guide_hours else int(round(actual_road_km / 52.0 * 60))
        )
        h, m = divmod(max(45, total_min), 60)
        retrieved_at = now_iso()
        route_note = str((guide or {}).get("roadRoute") or "").strip()
        prov = make_provenance(
            status="estimate",
            provider="Corridor est.",
            source=self.label,
            retrieved_at=retrieved_at,
            disclaimer="Indicative private-car rate split across travellers; excludes tolls/parking.",
        )
        return {
            "options": [
                {
                    "id": f"{slugify(dest_id)}-cab-est",
                    "mode": "cab",
                    "label": "Private Hatchback / Sedan",
                    "operatorNote": (
                        f"Door-to-door ~{round(actual_road_km)} km"
                        + (f" {route_note}" if route_note else "")
                        + (" (OSRM)" if road_km else "")
                        + " · split up to 4"
                    )[:320],
                    "departure": "06:30",
                    "arrival": f"{(6 + h) % 24:02d}:{m:02d}",
                    "duration": f"{h}h {m}m",
                    "costPerPersonRoundTrip": per_person,
                    "oneWayCost": round(per_person / 2),
                    "confidence": "estimated",
                    "available": True,
                    "pros": (
                        "Flexible stops and door-to-door pickup."
                        + (
                            " Long hill drive — break for tea and check weather."
                            if guide_hours >= 10
                            else ""
                        )
                    )[:320],
                    "routePoints": [origin_coords, dest_coords],
                    "originHub": f"Central {origin}",
                    "destinationHub": dest_name,
                    "source": self.label,
                    "retrievedAt": retrieved_at,
                    "bookingUrl": (
                        "https://www.google.com/maps/dir/"
                        f"{quote_plus(origin)}/{quote_plus(dest_name)}"
                    ),
                    "provenance": prov,
                }
            ],
            "source": self.label,
            "confidence": "estimated",
            "pricingStatus": "estimate",
            "provenance": prov,
        }


def _format_hotel_room_type(prop: dict) -> str | None:
    raw_type = str(prop.get("type") or "").strip()
    hotel_class = prop.get("hotel_class")
    star_num: int | None = None
    if isinstance(hotel_class, (int, float)) and not isinstance(hotel_class, bool):
        val = int(hotel_class)
        if 1 <= val <= 5:
            star_num = val
    elif isinstance(hotel_class, str):
        m = re.search(r"\b([1-5])[\s-]*star\b", hotel_class, re.IGNORECASE)
        if m:
            star_num = int(m.group(1))
    if star_num is not None and raw_type.lower() in ("", "hotel"):
        return f"{star_num}-star hotel"
    return raw_type[:60] or None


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
        month: str | None = None,
        days: int = 3,
        travellers: int = 2,
        default_image: str = DEFAULT_IMAGE,
        **_,
    ) -> dict | None:
        nights = max(1, days - 1)
        check_in, check_out = _dates(start_date, nights, month=month)
        pax = max(1, min(9, travellers))
        data = await fetch_json(
            "https://serpapi.com/search.json",
            params={
                "engine": "google_hotels",
                "api_key": os.getenv("SERPAPI_API_KEY", "").strip(),
                "q": f"{dest_name} hotels",
                "check_in_date": check_in,
                "check_out_date": check_out,
                "adults": pax,
                "currency": "INR",
                "hl": "en",
            },
            http_timeout=self.timeout_s,
            ttl=1800,
        )
        props = data.get("properties") or []
        meta_url = safe_booking_url((data.get("search_metadata") or {}).get("google_hotels_url"))
        retrieved_at = now_iso()
        hotels = []
        for idx, prop in enumerate(props):
            rate = (prop.get("rate_per_night") or {}).get("extracted_lowest")
            if not isinstance(rate, (int, float)) or isinstance(rate, bool) or rate <= 0:
                total_ext = (prop.get("total_rate") or {}).get("extracted_lowest")
                if (
                    isinstance(total_ext, (int, float))
                    and not isinstance(total_ext, bool)
                    and total_ext > 0
                ):
                    rate = float(total_ext) / nights
            if not isinstance(rate, (int, float)) or isinstance(rate, bool) or rate <= 0:
                continue
            # Google Hotels quotes `rate_per_night` for the requested `adults` occupancy; split per person.
            per_person_night = max(250, int(round(float(rate) / pax)))
            gps = prop.get("gps_coordinates") or {}
            coords = {
                "lat": float(gps.get("latitude", dest_coords["lat"])),
                "lng": float(gps.get("longitude", dest_coords["lng"])),
            }
            img_url = _pick_reliable_hotel_image(prop.get("images"), default_image)
            raw_rating = prop.get("overall_rating")
            rating_val: float | None = None
            if (
                isinstance(raw_rating, (int, float))
                and not isinstance(raw_rating, bool)
                and 0 < float(raw_rating) <= 5.0
            ):
                rating_val = round(float(raw_rating), 1)
            reviews = prop.get("reviews")
            room_type = _format_hotel_room_type(prop)
            summary = f"Live nightly rate on Google Hotels ({check_in})."
            if rating_val is not None:
                summary = f"Rated {rating_val:.1f}/5 · {summary}"
            prop_name = str(prop.get("name") or f"{dest_name} Stay")[:120]
            booking_url = (
                safe_booking_url(prop.get("link"))
                or meta_url
                or _booking_url(prop_name, check_in, check_out, pax)
            )
            disclaimer = (
                f"Live nightly rate from Google Hotels for {pax} adults "
                f"({_format_inr(rate)}/night split per person); confirm room count & taxes at checkout."
                if pax > 1
                else "Live nightly rate from Google Hotels; taxes/fees may apply at checkout."
            )
            prov = make_provenance(
                status="live",
                provider="SerpApi",
                source=self.label,
                is_sandbox=False,
                retrieved_at=retrieved_at,
                currency_original="INR",
                price_original=per_person_night,
                fx_rate=1.0,
                disclaimer=disclaimer,
            )
            entry = {
                "id": f"{slugify(dest_id)}-hotel-{idx}"[:64],
                "style": "guesthouse",
                "name": prop_name,
                "area": str(prop.get("neighborhood") or dest_name)[:100],
                "summary": summary[:360],
                "costPerPersonPerNight": per_person_night,
                "confidence": "verified",
                "coords": coords,
                "image": img_url,
                "amenities": [str(a)[:40] for a in (prop.get("amenities") or [])[:5]],
                "comfort": "Balanced",
                "source": self.label,
                "retrievedAt": retrieved_at,
                "bookingUrl": booking_url,
                "provenance": prov,
            }
            if rating_val is not None:
                entry["rating"] = rating_val
            if isinstance(reviews, int) and not isinstance(reviews, bool) and reviews >= 0:
                entry["reviewCount"] = reviews
            if room_type:
                entry["roomType"] = room_type
            hotels.append(entry)
            if len(hotels) >= 12:
                break
        if not hotels:
            return None
        styled = _assign_styles(hotels)
        return {
            "hotels": styled,
            "source": self.label,
            "confidence": "verified",
            "isSandbox": False,
            "pricingStatus": "live",
            "provenance": styled[0]["provenance"],
        }


class LiteApiHotelsProvider(ServiceProvider):
    """Live or sandbox hotel rates via LiteAPI v3.0 (Nuitée Connect)."""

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
        dest_country_code: str | None = None,
        start_date: str | None = None,
        month: str | None = None,
        days: int = 3,
        travellers: int = 2,
        default_image: str = DEFAULT_IMAGE,
        **_,
    ) -> dict | None:
        nights = max(1, days - 1)
        check_in, check_out = _dates(start_date, nights, month=month)
        pax = max(1, min(6, travellers))
        token = os.getenv("LITEAPI_API_KEY", "").strip()
        is_sandbox = is_liteapi_sandbox_key(token)
        country_code = resolve_country_code(dest_country, dest_country_code)
        body: dict[str, object] = {
            "checkin": check_in,
            "checkout": check_out,
            "currency": "USD",
            "guestNationality": "IN",
            "cityName": dest_name,
            "occupancies": [{"adults": pax}],
            "timeout": 5,
        }
        if country_code:
            body["countryCode"] = country_code
        data = await fetch_json(
            "https://api.liteapi.travel/v3.0/hotels/rates",
            method="POST",
            headers={
                "X-API-Key": token,
                "Content-Type": "application/json",
            },
            json_body=body,
            http_timeout=self.timeout_s,
            ttl=1800,
        )
        rows = data.get("data") or []
        retrieved_at = now_iso()
        source_label = "LiteAPI (Sandbox)" if is_sandbox else self.label
        hotels = []
        for idx, row in enumerate(rows[:12]):
            room_types = row.get("roomTypes") or []
            if not room_types:
                continue
            offer = room_types[0].get("offerRetailRate") or {}
            amount = offer.get("amount")
            currency = str(offer.get("currency") or "USD").upper()
            if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
                continue
            converted = await convert_to_inr(float(amount), currency)
            if converted is None:
                continue  # Never fabricate FX rate for unknown currencies.
            total_inr, fx_rate, _ = converted
            per_person_night = max(250, int(round(total_inr / (nights * pax))))
            hotel_name = str(row.get("name") or f"{dest_name} Hotel")[:120]
            lat_val = row.get("latitude")
            lng_val = row.get("longitude")
            coords = (
                {"lat": float(lat_val), "lng": float(lng_val)}
                if isinstance(lat_val, (int, float)) and isinstance(lng_val, (int, float))
                else dest_coords
            )
            raw_photo = safe_image_url(row.get("main_photo") or row.get("thumbnail"))
            photo = raw_photo if _is_reliable_image_url(raw_photo) else default_image
            room_type = str(room_types[0].get("name") or "").strip()[:60] or None
            prov = make_provenance(
                status="sandbox" if is_sandbox else "live",
                provider="LiteAPI (Sandbox)" if is_sandbox else "LiteAPI",
                source=source_label,
                is_sandbox=is_sandbox,
                retrieved_at=retrieved_at,
                currency_original=currency,
                price_original=float(amount) / (nights * pax),
                fx_rate=fx_rate,
                disclaimer=(
                    "Synthetic LiteAPI sandbox rate — not a real bookable hotel price."
                    if is_sandbox
                    else "Live room rate via LiteAPI. Reconfirm taxes & cancellation policy."
                ),
            )
            entry = {
                "id": f"{slugify(dest_id)}-lite-{idx}"[:64],
                "style": "guesthouse",
                "name": hotel_name,
                "area": str(row.get("address") or dest_name)[:100],
                "summary": (
                    f"{'Sandbox rate' if is_sandbox else 'Live room rate'} via LiteAPI ({check_in} to {check_out})."
                ),
                "costPerPersonPerNight": per_person_night,
                "confidence": "estimated" if is_sandbox else "verified",
                "coords": coords,
                "image": photo,
                "amenities": ["Sandbox rate" if is_sandbox else "Live rate", "Instant check"],
                "comfort": "Balanced",
                "source": source_label,
                "retrievedAt": retrieved_at,
                "bookingUrl": _booking_url(hotel_name, check_in, check_out, pax),
                "provenance": prov,
            }
            raw_rating = (
                row.get("starRating") if row.get("starRating") is not None else row.get("rating")
            )
            if (
                isinstance(raw_rating, (int, float))
                and not isinstance(raw_rating, bool)
                and 0 < float(raw_rating) <= 5.0
            ):
                entry["rating"] = round(float(raw_rating), 1)
            if room_type:
                entry["roomType"] = room_type
            hotels.append(entry)
        if not hotels:
            return None
        styled = _assign_styles(hotels)
        return {
            "hotels": styled,
            "source": source_label,
            "confidence": "estimated" if is_sandbox else "verified",
            "isSandbox": is_sandbox,
            "pricingStatus": "sandbox" if is_sandbox else "live",
            "provenance": styled[0]["provenance"],
        }


class OverpassHotelsProvider(ServiceProvider):
    """Zero-key real named accommodations from OSM Overpass (`nwr` + mirror) with regional rate est."""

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
        dest_country_code: str | None = None,
        start_date: str | None = None,
        month: str | None = None,
        days: int = 3,
        travellers: int = 2,
        default_image: str = DEFAULT_IMAGE,
        **_,
    ) -> dict | None:
        check_in, check_out = _dates(start_date, max(1, days - 1), month=month)
        lat, lng = dest_coords["lat"], dest_coords["lng"]
        query = (
            f"[out:json][timeout:6];"
            f'nwr["tourism"~"hotel|hostel|guest_house|camp_site"](around:7000,{lat},{lng});'
            f"out center 20;"
        )
        data = None
        last_exc: Exception | None = None
        for endpoint in OVERPASS_ENDPOINTS:
            try:
                data = await fetch_json(
                    endpoint,
                    params={"data": query},
                    http_timeout=self.timeout_s,
                    ttl=86400,
                )
                break
            except Exception as exc:
                last_exc = exc
        if not data:
            if last_exc:
                raise last_exc
            return None

        base_rates = country_stay_rates(dest_country_code, dest_country)
        retrieved_at = now_iso()
        prov = make_provenance(
            status="open",
            provider="OSM Overpass",
            source="OpenStreetMap Stays (real venue · est. rate)",
            retrieved_at=retrieved_at,
            disclaimer="Real property on OpenStreetMap; nightly rate is a regional estimate — verify live prices on Booking.com.",
        )
        candidates: list[dict] = []
        seen_names: set[str] = set()
        for el in data.get("elements") or []:
            tags = el.get("tags") or {}
            title = str(tags.get("name:en") or tags.get("name") or "").strip()
            center = el.get("center") or {}
            elat = el.get("lat", center.get("lat"))
            elng = el.get("lon", center.get("lon"))
            if not title or elat is None or elng is None or title.lower() in seen_names:
                continue
            seen_names.add(title.lower())
            raw_kind = str(tags.get("tourism") or "hotel")
            style = (
                "hostel"
                if raw_kind == "hostel"
                else "camp"
                if raw_kind == "camp_site"
                else "guesthouse"
            )
            website = safe_booking_url(tags.get("website") or tags.get("contact:website"))
            stars_raw = str(tags.get("stars") or "").strip()
            room_type = raw_kind.replace("_", " ").title()
            entry = {
                "id": f"{slugify(dest_id)}-stay-{style}-{el.get('id', len(candidates))}"[:64],
                "style": style,
                "name": title[:120],
                "area": str(tags.get("addr:suburb") or tags.get("addr:city") or dest_name)[:100],
                "summary": "Real property mapped on OpenStreetMap. Check Booking.com for live rates.",
                "costPerPersonPerNight": base_rates[style],
                "confidence": "estimated",
                "coords": {"lat": float(elat), "lng": float(elng)},
                "image": default_image,
                "amenities": [
                    room_type,
                    "Indicative rate",
                ],
                "comfort": (
                    "Budget" if style == "hostel" else "Quiet" if style == "camp" else "Balanced"
                ),
                "roomType": room_type[:60],
                "source": self.label,
                "retrievedAt": retrieved_at,
                "bookingUrl": website or _booking_url(title, check_in, check_out, travellers),
                "provenance": prov,
            }
            if stars_raw.replace(".", "", 1).isdigit():
                val = float(stars_raw)
                if 1.0 <= val <= 5.0:
                    entry["rating"] = round(val, 1)
            candidates.append(entry)
        if not candidates:
            return None
        # Prefer diverse natural property styles without ever mislabeling a hotel as camp/hostel.
        chosen: list[dict] = []
        seen_ids: set[str] = set()
        for target_style in ("hostel", "guesthouse", "camp"):
            match = next((h for h in candidates if h["style"] == target_style), None)
            if match and match["id"] not in seen_ids:
                chosen.append(match)
                seen_ids.add(match["id"])
        for entry in candidates:
            if len(chosen) >= 3:
                break
            if entry["id"] not in seen_ids:
                chosen.append(entry)
                seen_ids.add(entry["id"])
        return {
            "hotels": chosen,
            "source": self.label,
            "confidence": "estimated",
            "pricingStatus": "open",
            "provenance": prov,
        }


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
        dest_country_code: str | None = None,
        start_date: str | None = None,
        month: str | None = None,
        days: int = 3,
        travellers: int = 2,
        default_image: str = DEFAULT_IMAGE,
        **_,
    ) -> dict:
        check_in, check_out = _dates(start_date, max(1, days - 1), month=month)
        rates = country_stay_rates(dest_country_code, dest_country)
        guide = get_guide(dest_id, dest_name)
        guide_stays = {
            str(item.get("style")): item
            for item in (guide or {}).get("stays", [])
            if item.get("style")
        }
        tiers = [
            ("hostel", f"{dest_name} Social Hostel", rates["hostel"], "Budget"),
            ("guesthouse", f"{dest_name} Central Stay", rates["guesthouse"], "Balanced"),
            ("camp", f"{dest_name} Quiet Retreat", rates["camp"], "Quiet"),
        ]
        url = _booking_url(dest_name, check_in, check_out, travellers)
        retrieved_at = now_iso()
        guide_label = str((guide or {}).get("sourceLabel") or "").strip()
        prov = make_provenance(
            status="estimate",
            provider="Curated guide + regional est." if guide_stays else "Regional est.",
            source=self.label,
            retrieved_at=retrieved_at,
            disclaimer=(
                "Curated stay areas with indicative regional nightly rates. "
                "Set SERPAPI_API_KEY or LITEAPI_API_KEY for live rates."
                if guide_stays
                else "Indicative regional nightly estimate. Set SERPAPI_API_KEY or LITEAPI_API_KEY for live rates."
            ),
        )
        hotels = []
        for idx, (style, name, rate, comfort) in enumerate(tiers):
            guided = guide_stays.get(style) or {}
            offset = guided.get("offset") or (0.006, 0.006)
            lat = dest_coords["lat"] + float(offset[0]) + (0 if guided else idx * 0.006)
            lng = dest_coords["lng"] + float(offset[1]) + (0 if guided else idx * 0.006)
            summary = str(
                guided.get("summary")
                or (
                    f"{dest_name} base with an indicative regional nightly rate. "
                    "Set SERPAPI_API_KEY or LITEAPI_API_KEY for live rates."
                )
            )[:320]
            hotels.append(
                {
                    "id": f"{slugify(dest_id)}-stay-{style}",
                    "style": style,
                    "name": str(guided.get("name") or name)[:120],
                    "area": str(guided.get("area") or dest_name)[:120],
                    "summary": summary,
                    "costPerPersonPerNight": rate,
                    "confidence": "estimated",
                    "coords": {"lat": lat, "lng": lng},
                    "image": default_image,
                    "amenities": list(guided.get("amenities") or ["Indicative est.", comfort])[:8],
                    "comfort": str(guided.get("comfort") or comfort)[:40],
                    "source": guide_label if guided and guide_label else self.label,
                    "retrievedAt": retrieved_at,
                    "bookingUrl": url,
                    "provenance": prov,
                }
            )
        return {
            "hotels": hotels,
            "source": self.label,
            "confidence": "estimated",
            "pricingStatus": "estimate",
            "provenance": prov,
        }
