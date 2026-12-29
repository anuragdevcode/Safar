"""Capability-based ServicesPool that ranks live, sandbox, open, and estimated providers honestly."""

import asyncio
import calendar
import time
from datetime import UTC, datetime, timedelta

from ...config import service_config_status
from .activities import (
    OverpassActivitiesProvider,
    StarterActivitiesProvider,
    WikipediaActivitiesProvider,
)
from .base import (
    TIER_RANK,
    Capability,
    ServiceProvider,
    fetch_json,
    live_research_enabled,
    make_provenance,
    now_iso,
)
from .geo import (
    DEFAULT_IMAGE,
    KnownCityGeocoder,
    NominatimGeocoder,
    OpenMeteoGeocoder,
    coord_label,
    country_meal_rate,
    haversine_km,
    lookup_known_city,
    resolve_country_code,
)
from .guides import get_guide
from .images import (
    FallbackImageProvider,
    PexelsImageProvider,
    UnsplashImageProvider,
    WikimediaCommonsImageProvider,
    WikipediaSummaryProvider,
)
from .pricing import (
    BusPartnerApiProvider,
    DuffelFlightsProvider,
    EstimatedBusesProvider,
    EstimatedCabsProvider,
    EstimatedFlightsProvider,
    EstimatedHotelsProvider,
    EstimatedTrainsProvider,
    LiteApiHotelsProvider,
    OverpassHotelsProvider,
    RapidApiIrctcProvider,
    SerpApiFlightsProvider,
    SerpApiHotelsProvider,
    unavailable_transport_option,
)


def _hemisphere_best_months(lat: float) -> list[str]:
    if abs(lat) < 15:
        return ["January", "February", "March", "December"]
    if lat < 0:
        return ["March", "April", "September", "October"]
    if abs(lat) > 40:
        return ["May", "June", "September", "October"]
    return ["October", "November", "February", "March"]


async def _compute_best_months(lat: float, lng: float) -> list[str]:
    """Infer comfortable travel months from last year's Open-Meteo archive (cached 24h)."""
    if not live_research_enabled():
        return _hemisphere_best_months(lat)
    year = datetime.now(UTC).year - 1
    try:
        data = await fetch_json(
            "https://archive-api.open-meteo.com/v1/archive",
            params={
                "latitude": round(lat, 3),
                "longitude": round(lng, 3),
                "start_date": f"{year}-01-01",
                "end_date": f"{year}-12-31",
                "daily": "temperature_2m_max,precipitation_sum",
                "timezone": "auto",
            },
            http_timeout=5.0,
            ttl=86400,
        )
        daily = data.get("daily") or {}
        dates = daily.get("time") or []
        tmax = daily.get("temperature_2m_max") or []
        rain = daily.get("precipitation_sum") or []
        buckets: dict[int, list[tuple[float, float]]] = {}
        for d_str, hi, pr in zip(dates, tmax, rain, strict=False):
            if not isinstance(hi, (int, float)):
                continue
            month_num = int(str(d_str).split("-")[1])
            buckets.setdefault(month_num, []).append(
                (float(hi), float(pr) if isinstance(pr, (int, float)) else 0.0)
            )
        if len(buckets) < 12:
            return _hemisphere_best_months(lat)
        scored = []
        for m_num, vals in buckets.items():
            avg_hi = sum(v[0] for v in vals) / len(vals)
            avg_rain = sum(v[1] for v in vals) / len(vals)
            # Mild pleasant temperature (~22°C ideal) with lower daily precipitation.
            comfort_penalty = abs(avg_hi - 22.0) + min(avg_rain * 1.4, 20.0)
            scored.append((comfort_penalty, m_num))
        scored.sort(key=lambda pair: pair[0])
        top = sorted(m for _, m in scored[:4])
        return [calendar.month_name[m] for m in top]
    except Exception:
        return _hemisphere_best_months(lat)


async def _driving_distance_km(origin_coords: dict, dest_coords: dict) -> float | None:
    """Fetch real OSRM road distance once so bus/train/cab estimates reflect actual roads."""
    if not live_research_enabled():
        return None
    straight = haversine_km(
        origin_coords["lat"], origin_coords["lng"], dest_coords["lat"], dest_coords["lng"]
    )
    if straight < 20 or straight > 3200:
        return None
    url = (
        "https://router.project-osrm.org/route/v1/driving/"
        f"{origin_coords['lng']},{origin_coords['lat']};{dest_coords['lng']},{dest_coords['lat']}"
    )
    try:
        data = await fetch_json(url, params={"overview": "false"}, http_timeout=4.0, ttl=86400)
        dist_m = ((data.get("routes") or [{}])[0]).get("distance")
        if isinstance(dist_m, (int, float)) and dist_m > 0:
            return round(float(dist_m) / 1000.0, 1)
    except Exception:
        return None
    return None


def _seasonal_weather(lat: float, month: str) -> dict:
    """Rough latitude-based fallback climate estimate when Open-Meteo is offline."""
    abs_lat = abs(lat)
    is_south = lat < 0
    winter_months = ("June", "July", "August") if is_south else ("December", "January", "February")
    summer_months = ("December", "January", "February") if is_south else ("April", "May", "June")
    temp_base = 29 if abs_lat < 18 else 22 if abs_lat < 35 else 14
    winter_shift = -8 if month in winter_months else 0
    summer_shift = 5 if month in summer_months else 0
    low = max(-10, temp_base + winter_shift + summer_shift - 5)
    high = min(45, low + 10)
    retrieved_at = now_iso()
    return {
        "monthLabel": f"{month} (est.)",
        "tempLow": low,
        "tempHigh": high,
        "summary": "Indicative seasonal range. Enable live research for Open-Meteo data.",
        "crowdNote": "Check local festivals and peak weekends before booking.",
        "confidence": "estimated",
        "source": "Latitude seasonal estimate",
        "retrievedAt": retrieved_at,
        "provenance": make_provenance(
            status="estimate",
            provider="Seasonal est.",
            source="Latitude seasonal estimate",
            retrieved_at=retrieved_at,
            disclaimer="Indicative climate band used when Open-Meteo is offline.",
        ),
    }


def _clean_tagline(text: str, fallback: str, max_len: int = 180) -> str:
    clean = " ".join(text.split())
    if not clean:
        return fallback
    if len(clean) <= max_len:
        return clean
    clipped = clean[:max_len].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{clipped}…" if clipped else clean[:max_len]


def _build_packing_base(
    dest_id: str, name: str, weather: dict, is_international: bool
) -> list[dict]:
    items = [
        {
            "id": f"pk-{dest_id[:16]}-id",
            "label": "Passport & visa copies" if is_international else "Government ID & tickets",
            "group": "Documents",
            "reason": (
                f"Required for international travel to {name}."
                if is_international
                else "Needed for check-in and transit boarding."
            ),
        },
        {
            "id": f"pk-{dest_id[:16]}-shoes",
            "label": "Comfortable walking shoes",
            "group": "Gear",
            "reason": f"Handy for exploring {name} on foot.",
        },
    ]
    if is_international:
        items.append(
            {
                "id": f"pk-{dest_id[:16]}-adapter",
                "label": "Universal travel adapter & FX card",
                "group": "Essentials",
                "reason": "Power sockets and payment rails vary outside India.",
            }
        )
    if weather.get("tempLow", 20) < 12:
        items.append(
            {
                "id": f"pk-{dest_id[:16]}-warm",
                "label": "Insulated jacket & warm layer",
                "group": "Clothing",
                "reason": f"Expected lows near {weather['tempLow']}°C in {name}.",
            }
        )
    elif weather.get("tempHigh", 25) >= 29:
        items.append(
            {
                "id": f"pk-{dest_id[:16]}-sun",
                "label": "Breathable layers & sunscreen",
                "group": "Clothing",
                "reason": f"Daytime highs near {weather['tempHigh']}°C in {name}.",
            }
        )
    else:
        items.append(
            {
                "id": f"pk-{dest_id[:16]}-layer",
                "label": "Light weather-appropriate layer",
                "group": "Clothing",
                "reason": f"Check Open-Meteo forecast for {name} before packing.",
            }
        )
    items.append(
        {
            "id": f"pk-{dest_id[:16]}-charger",
            "label": "Phone charger & power bank",
            "group": "Essentials",
            "reason": "Maps and digital passes drain battery on travel days.",
        }
    )
    return items


class ServicesPool:
    """Registry of travel service providers with tier ranking and circuit-breaker fallback."""

    def __init__(self, providers: list[ServiceProvider] | None = None) -> None:
        self._providers: list[ServiceProvider] = []
        for provider in providers or []:
            self.register(provider)

    def register(self, provider: ServiceProvider) -> None:
        self._providers.append(provider)

    def providers_for(self, capability: Capability) -> list[ServiceProvider]:
        ranked = [p for p in self._providers if p.capability == capability and p.is_available()]
        return sorted(ranked, key=lambda p: (TIER_RANK[p.tier], p.priority))

    async def execute(self, capability: Capability, **kwargs) -> dict | None:
        """Try the highest-ranked available providers until one returns a non-empty result."""
        for provider in self.providers_for(capability):
            started = time.monotonic()
            try:
                async with asyncio.timeout(provider.timeout_s + 2.0):
                    result = await provider.query(**kwargs)
                if result:
                    provider.record_success((time.monotonic() - started) * 1000.0)
                    result.setdefault("provider", provider.name)
                    result.setdefault("tier", provider.tier)
                    result.setdefault("retrievedAt", now_iso())
                    return result
            except Exception as exc:
                provider.record_failure(type(exc).__name__)
        return None

    async def gather_images(
        self,
        *,
        place: str,
        lat: float,
        lng: float,
        region: str = "",
        country: str = "",
        count: int = 5,
    ) -> dict:
        """Collect up to `count` real photos, summary, and attribution from the image pool."""
        images: list[str] = []
        summary = ""
        sources: list[str] = []
        attributions: list[str] = []
        for provider in self.providers_for("images"):
            if len(images) >= count and summary:
                break
            if images and provider.tier == "estimated":
                break
            started = time.monotonic()
            try:
                async with asyncio.timeout(provider.timeout_s + 2.0):
                    result = await provider.query(
                        place=place,
                        lat=lat,
                        lng=lng,
                        region=region,
                        country=country,
                        count=count,
                    )
                if not result:
                    continue
                provider.record_success((time.monotonic() - started) * 1000.0)
                if result.get("summary") and not summary:
                    summary = str(result["summary"])
                added = False
                for url in result.get("images") or []:
                    if url not in images and (url != DEFAULT_IMAGE or not images):
                        images.append(url)
                        added = True
                if added and result["source"] not in sources:
                    sources.append(result["source"])
                attr = str(result.get("attribution") or "").strip()
                if added and attr and attr not in attributions:
                    attributions.append(attr)
                if len(images) >= count and images[0] != DEFAULT_IMAGE:
                    break
            except Exception as exc:
                provider.record_failure(type(exc).__name__)
        if not images:
            images = [DEFAULT_IMAGE]
        return {
            "images": images[:count],
            "summary": summary,
            "source": " + ".join(sources) if sources else "Safar default artwork",
            "photoAttribution": (
                " · ".join(attributions) if attributions else "Safar fallback art"
            )[:240],
            "retrievedAt": now_iso(),
        }

    async def search_transport(
        self,
        *,
        origin: str,
        origin_coords: dict,
        origin_country: str,
        dest_id: str,
        dest_name: str,
        dest_coords: dict,
        dest_country: str,
        origin_country_code: str | None = None,
        dest_country_code: str | None = None,
        road_km: float | None = None,
        start_date: str | None = None,
        month: str | None = None,
        days: int = 3,
        travellers: int = 2,
        mode: str | None = None,
    ) -> dict:
        caps: list[Capability] = (
            [{"flight": "flights", "train": "trains", "bus": "buses", "cab": "cabs"}[mode]]
            if mode in ("flight", "train", "bus", "cab")
            else ["buses", "trains", "cabs", "flights"]
        )
        oc = origin_country_code or resolve_country_code(origin_country)
        dc = dest_country_code or resolve_country_code(dest_country)
        guide = get_guide(dest_id, dest_name)
        is_delhi_origin = (origin or "").strip().lower() in ("delhi", "new delhi")
        if road_km is None and is_delhi_origin and guide and guide.get("roadKm"):
            road_km = float(guide["roadKm"])
        if road_km is None and set(caps) & {"buses", "trains", "cabs"}:
            road_km = await _driving_distance_km(origin_coords, dest_coords)
        args = dict(
            origin=origin,
            origin_coords=origin_coords,
            origin_country=origin_country,
            origin_country_code=oc,
            dest_id=dest_id,
            dest_name=dest_name,
            dest_coords=dest_coords,
            dest_country=dest_country,
            dest_country_code=dc,
            road_km=road_km,
            start_date=start_date,
            month=month,
            days=days,
            travellers=travellers,
        )
        results = await asyncio.gather(*(self.execute(cap, **args) for cap in caps))
        options: list[dict] = []
        sources: list[str] = []
        unavailable_modes: list[str] = []
        for cap, res in zip(caps, results, strict=False):
            mode_name = {"flights": "flight", "trains": "train", "buses": "bus", "cabs": "cab"}[cap]
            if not res:
                unavailable_modes.append(mode_name)
                continue
            options.extend(res.get("options") or [])
            src = res.get("source")
            if src and src not in sources:
                sources.append(src)
        # If a specific unavailable mode was requested (or no options at all exist), return an honest unavailable card.
        if mode in unavailable_modes or (not options and unavailable_modes):
            target_mode = mode if mode in unavailable_modes else unavailable_modes[0]
            reason = f"No practical {target_mode} route available between {origin} and {dest_name}."
            options.append(
                unavailable_transport_option(
                    dest_id=dest_id,
                    origin=origin,
                    dest_name=dest_name,
                    origin_coords=origin_coords,
                    dest_coords=dest_coords,
                    mode=target_mode,
                    reason=reason,
                )
            )
        return {
            "options": options,
            "unavailableModes": unavailable_modes,
            "roadKm": road_km,
            "source": " · ".join(sources) if sources else "Route availability check",
            "retrievedAt": now_iso(),
        }

    def _cap_pricing_entry(self, items: list[dict], *, fallback_provider: str) -> dict:
        if not items:
            return {
                "status": "unavailable",
                "provider": fallback_provider,
                "isSandbox": False,
                "retrievedAt": now_iso(),
            }
        # Pick the highest-trust status among available items (live > open > sandbox > estimate > unavailable).
        order = {"live": 0, "open": 1, "sandbox": 2, "estimate": 3, "unavailable": 4}
        ranked = sorted(
            items,
            key=lambda x: order.get((x.get("provenance") or {}).get("status", "estimate"), 3),
        )
        prov = ranked[0].get("provenance") or {}
        return {
            "status": prov.get("status", "estimate"),
            "provider": prov.get("provider", fallback_provider),
            "isSandbox": bool(prov.get("isSandbox", False)),
            "retrievedAt": prov.get("retrievedAt", now_iso()),
        }

    async def build_destination_profile(
        self,
        query: str,
        *,
        origin: str = "Delhi",
        start_date: str | None = None,
        days: int = 3,
        travellers: int = 2,
        month: str = "February",
    ) -> dict | None:
        """Assemble a complete DestinationProfile for any city/place worldwide."""
        # Prefer curated coordinates for ambiguous famous travel destinations (e.g. Manali HP vs TN).
        known_geo = lookup_known_city(query)
        known_origin = lookup_known_city(origin)
        if known_geo:
            geo = known_geo
            origin_geo = (
                known_origin
                or await self.execute("geocode", query=origin)
                or lookup_known_city("delhi")
            )
        elif known_origin:
            geo = await self.execute("geocode", query=query)
            origin_geo = known_origin
        else:
            geo, origin_geo = await asyncio.gather(
                self.execute("geocode", query=query),
                self.execute("geocode", query=origin),
            )
            origin_geo = origin_geo or lookup_known_city("delhi")
        if not geo:
            return None
        origin_coords = origin_geo["coords"] if origin_geo else {"lat": 28.6692, "lng": 77.2295}
        origin_country = origin_geo["country"] if origin_geo else "India"
        origin_cc = resolve_country_code(origin_country, (origin_geo or {}).get("countryCode"))

        dest_id = geo["id"]
        name = geo["name"]
        coords = geo["coords"]
        country = geo["country"]
        region = geo["region"]
        dest_cc = resolve_country_code(country, geo.get("countryCode"))
        guide = get_guide(dest_id, name)
        delhi_km = round(haversine_km(28.6692, 77.2295, coords["lat"], coords["lng"]))
        origin_km = round(
            haversine_km(origin_coords["lat"], origin_coords["lng"], coords["lat"], coords["lng"])
        )

        async def _resolve_road_km() -> float | None:
            if (
                (origin or "").strip().lower() in ("delhi", "new delhi")
                and guide
                and guide.get("roadKm")
            ):
                return float(guide["roadKm"])
            return await _driving_distance_km(origin_coords, coords)

        async def _resolve_best_months() -> list[str]:
            if guide and guide.get("bestMonths"):
                return list(guide["bestMonths"])
            return await _compute_best_months(coords["lat"], coords["lng"])

        media_task = asyncio.create_task(
            self.gather_images(
                place=name,
                lat=coords["lat"],
                lng=coords["lng"],
                region=region,
                country=country,
                count=5,
            )
        )
        road_task = asyncio.create_task(_resolve_road_km())
        months_task = asyncio.create_task(_resolve_best_months())

        async def _transport_with_road() -> dict:
            return await self.search_transport(
                origin=origin,
                origin_coords=origin_coords,
                origin_country=origin_country,
                origin_country_code=origin_cc,
                dest_id=dest_id,
                dest_name=name,
                dest_coords=coords,
                dest_country=country,
                dest_country_code=dest_cc,
                road_km=await road_task,
                start_date=start_date,
                month=month,
                days=days,
                travellers=travellers,
            )

        async def _stays_and_activities() -> tuple[dict | None, dict | None]:
            hero_image = (await media_task)["images"][0]
            stays, acts = await asyncio.gather(
                self.execute(
                    "hotels",
                    dest_id=dest_id,
                    dest_name=name,
                    dest_coords=coords,
                    dest_country=country,
                    dest_country_code=dest_cc,
                    start_date=start_date,
                    month=month,
                    days=days,
                    travellers=travellers,
                    default_image=hero_image,
                ),
                self.execute(
                    "activities",
                    destination_id=dest_id,
                    name=name,
                    lat=coords["lat"],
                    lng=coords["lng"],
                    default_image=hero_image,
                ),
            )
            return stays, acts

        try:
            transport_res, stays_and_acts, media, best_months = await asyncio.gather(
                _transport_with_road(),
                _stays_and_activities(),
                media_task,
                months_task,
            )
        finally:
            for task in (media_task, road_task, months_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(media_task, road_task, months_task, return_exceptions=True)
        stays_res, acts_res = stays_and_acts
        hero = media["images"][0]

        transport_options = (transport_res or {}).get("options") or []
        stay_options = (stays_res or {}).get("hotels") or []
        experiences = (acts_res or {}).get("activities") or []

        # Zero fabrication: if no route exists (e.g. same city / unserved corridor), mark unavailable.
        avail_tr = [t for t in transport_options if t.get("available", True)]
        cheapest_tr = min((t["costPerPersonRoundTrip"] for t in avail_tr), default=0)
        cheapest_stay = min((s["costPerPersonPerNight"] for s in stay_options), default=0)
        daily_meals = country_meal_rate(dest_cc, country)
        typical_budget = int(round((cheapest_tr + cheapest_stay * 2 + daily_meals * 3) / 100) * 100)
        if (
            (origin or "").strip().lower() in ("delhi", "new delhi")
            and guide
            and guide.get("typicalWeekendBudget")
        ):
            typical_budget = int(guide["typicalWeekendBudget"])

        tagline = _clean_tagline(
            (guide or {}).get("tagline") or media["summary"],
            f"Dynamically researched destination in {region}, {country}.",
        )
        local_food_note = str(
            (guide or {}).get("localFoodNote")
            or f"Explore local neighbourhood eateries and markets in {name}."
        )[:400]
        dietary_note = str(
            (guide or {}).get("dietaryNote")
            or "Confirm vegetarian, vegan, or allergen options directly with venues."
        )[:400]
        accessibility_note = str(
            (guide or {}).get("accessibilityNote")
            or "Verify step-free access at local sights and stays before travel."
        )[:400]
        route_guidance = dict((guide or {}).get("routeGuidance") or {})
        travel_notes = [
            note
            for note in (
                (guide or {}).get("localFoodNote"),
                (guide or {}).get("dietaryNote"),
                (guide or {}).get("returnNote"),
            )
            if isinstance(note, str) and note.strip()
        ]
        weather_default = _seasonal_weather(coords["lat"], month)
        is_international = bool(origin_cc and dest_cc and origin_cc != dest_cc)

        by_mode = {
            m: [t for t in transport_options if t.get("mode") == m]
            for m in ("flight", "train", "bus")
        }
        cfg = service_config_status()
        pricing_summary = {
            "flights": {
                **self._cap_pricing_entry(by_mode["flight"], fallback_provider="Flights"),
                "configured": cfg["serpapi"] or cfg["duffel"],
            },
            "hotels": {
                **self._cap_pricing_entry(stay_options, fallback_provider="Hotels"),
                "configured": cfg["serpapi"] or cfg["liteapi"],
            },
            "trains": {
                **self._cap_pricing_entry(by_mode["train"], fallback_provider="Rail"),
                "configured": cfg["irctcApi"],
            },
            "buses": {
                **self._cap_pricing_entry(by_mode["bus"], fallback_provider="Bus"),
                "configured": cfg["busApi"],
            },
            "activities": self._cap_pricing_entry(experiences, fallback_provider="Activities"),
            "weather": {
                "status": (weather_default.get("provenance") or {}).get("status", "estimate"),
                "provider": (weather_default.get("provenance") or {}).get(
                    "provider", "Seasonal est."
                ),
                "isSandbox": False,
                "retrievedAt": weather_default.get("retrievedAt", now_iso()),
            },
        }
        has_time_sensitive = any(
            pricing_summary[k]["status"] in ("live", "sandbox")
            for k in ("flights", "hotels", "trains", "buses")
        )
        ttl_delta = timedelta(minutes=30) if has_time_sensitive else timedelta(hours=24)
        pricing_expires_at = (datetime.now(UTC) + ttl_delta).isoformat()

        return {
            "id": dest_id,
            "name": name,
            "region": region,
            "country": country,
            "countryCode": dest_cc,
            "coords": coords,
            "coordLabel": coord_label(coords["lat"], coords["lng"]),
            "tagline": tagline,
            "heroImage": hero,
            "galleryImages": media["images"][:6],
            "photoAttribution": media.get("photoAttribution"),
            "idealFor": list((guide or {}).get("idealFor") or ["culture", "food", "calm"]),
            "distanceFromDelhiKm": delhi_km,
            "distanceFromOriginKm": origin_km,
            "dailyMeals": daily_meals,
            "typicalWeekendBudget": max(1500, typical_budget),
            "defaultDays": int((guide or {}).get("defaultDays") or (3 if origin_km < 1200 else 5)),
            "bestMonths": best_months,
            "weather": {"default": weather_default, month: weather_default},
            "localFoodNote": local_food_note,
            "dietaryNote": dietary_note,
            "accessibilityNote": accessibility_note,
            "routeGuidance": route_guidance,
            "travelNotes": travel_notes[:8],
            **(
                {"preferredTransportMode": guide["preferredTransportMode"]}
                if guide and guide.get("preferredTransportMode")
                else {}
            ),
            **(
                {"preferredStayStyle": guide["preferredStayStyle"]}
                if guide and guide.get("preferredStayStyle")
                else {}
            ),
            "transportOptions": transport_options,
            "stayOptions": stay_options,
            "experiences": experiences,
            "packingBase": _build_packing_base(dest_id, name, weather_default, is_international),
            "keywords": [name.lower(), region.lower(), country.lower()],
            "visualCue": f"Researched via {media['source']}",
            "timezone": geo.get("timezone", "UTC"),
            "isDynamic": True,
            "pricingSummary": pricing_summary,
            "pricingExpiresAt": pricing_expires_at,
            "sources": {
                "geocode": geo.get("source"),
                "images": media.get("source"),
                "transport": transport_res.get("source"),
                "stays": (stays_res or {}).get("source"),
                "activities": (acts_res or {}).get("source"),
            },
        }

    def status(self) -> list[dict]:
        return [
            p.status()
            for p in sorted(
                self._providers, key=lambda x: (x.capability, TIER_RANK[x.tier], x.priority)
            )
        ]

    def summary_by_capability(self) -> dict[str, dict]:
        """Concise live-capability summary exposed to the LLM and MCP clients (no secrets)."""
        out: dict[str, dict] = {}
        for p in sorted(self._providers, key=lambda x: (TIER_RANK[x.tier], x.priority)):
            entry = out.setdefault(
                p.capability,
                {"best": None, "bestTier": None, "livePriced": False, "providers": []},
            )
            if p.is_available() and entry["best"] is None:
                entry["best"] = p.name
                entry["bestTier"] = p.tier
                entry["livePriced"] = p.tier == "live_priced"
            entry["providers"].append({"name": p.name, "tier": p.tier, "enabled": p.is_enabled()})
        return out


def create_default_pool() -> ServicesPool:
    return ServicesPool(
        [
            # Geocoding
            OpenMeteoGeocoder(),
            NominatimGeocoder(),
            KnownCityGeocoder(),
            # Images
            UnsplashImageProvider(),
            PexelsImageProvider(),
            WikipediaSummaryProvider(),
            WikimediaCommonsImageProvider(),
            FallbackImageProvider(),
            # Activities / POIs
            WikipediaActivitiesProvider(),
            OverpassActivitiesProvider(),
            StarterActivitiesProvider(),
            # Flights
            DuffelFlightsProvider(),
            SerpApiFlightsProvider(),
            EstimatedFlightsProvider(),
            # Hotels / Stays
            SerpApiHotelsProvider(),
            LiteApiHotelsProvider(),
            OverpassHotelsProvider(),
            EstimatedHotelsProvider(),
            # Trains
            RapidApiIrctcProvider(),
            EstimatedTrainsProvider(),
            # Buses
            BusPartnerApiProvider(),
            EstimatedBusesProvider(),
            # Cabs
            EstimatedCabsProvider(),
        ]
    )


pool = create_default_pool()
