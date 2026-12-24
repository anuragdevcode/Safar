"""Capability-based ServicesPool that automatically picks the best available provider."""

import asyncio
import time

from .activities import (
    OverpassActivitiesProvider,
    StarterActivitiesProvider,
    WikipediaActivitiesProvider,
)
from .base import TIER_RANK, Capability, ServiceProvider, now_iso
from .geo import (
    DEFAULT_IMAGE,
    KnownCityGeocoder,
    OpenMeteoGeocoder,
    coord_label,
    haversine_km,
    lookup_known_city,
)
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
)


def _seasonal_weather(lat: float, month: str) -> dict:
    """Rough latitude-based fallback climate estimate when Open-Meteo is offline."""
    abs_lat = abs(lat)
    temp_base = 29 if abs_lat < 18 else 22 if abs_lat < 35 else 14
    winter_shift = -8 if month in ("December", "January", "February") else 0
    summer_shift = 5 if month in ("April", "May", "June") else 0
    low = max(-10, temp_base + winter_shift + summer_shift - 5)
    high = min(45, low + 10)
    return {
        "monthLabel": f"{month} (est.)",
        "tempLow": low,
        "tempHigh": high,
        "summary": "Indicative seasonal range. Enable live research for Open-Meteo data.",
        "crowdNote": "Check local festivals and peak weekends before booking.",
        "confidence": "estimated",
    }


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
                async with asyncio.timeout(provider.timeout_s + 1.0):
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

    async def gather_images(self, *, place: str, lat: float, lng: float, count: int = 5) -> dict:
        """Collect up to `count` real photos and an optional summary from the image pool."""
        images: list[str] = []
        summary = ""
        sources: list[str] = []
        for provider in self.providers_for("images"):
            if len(images) >= count and summary:
                break
            if images and provider.tier == "estimated":
                break
            started = time.monotonic()
            try:
                async with asyncio.timeout(provider.timeout_s + 1.0):
                    result = await provider.query(place=place, lat=lat, lng=lng, count=count)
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
        start_date: str | None = None,
        days: int = 3,
        travellers: int = 2,
        mode: str | None = None,
    ) -> dict:
        caps: list[Capability] = (
            [{"flight": "flights", "train": "trains", "bus": "buses", "cab": "cabs"}[mode]]
            if mode in ("flight", "train", "bus", "cab")
            else ["buses", "trains", "cabs", "flights"]
        )
        args = dict(
            origin=origin,
            origin_coords=origin_coords,
            origin_country=origin_country,
            dest_id=dest_id,
            dest_name=dest_name,
            dest_coords=dest_coords,
            dest_country=dest_country,
            start_date=start_date,
            days=days,
            travellers=travellers,
        )
        results = await asyncio.gather(*(self.execute(cap, **args) for cap in caps))
        options = []
        sources = []
        for res in results:
            if not res:
                continue
            options.extend(res.get("options") or [])
            src = res.get("source")
            if src and src not in sources:
                sources.append(src)
        return {
            "options": options,
            "source": " · ".join(sources) if sources else "Indicative estimates",
            "retrievedAt": now_iso(),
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
        # Prefer curated coordinates for ambiguous famous travel destinations (e.g. Manali, HP vs Manali, TN).
        geo = lookup_known_city(query) or await self.execute("geocode", query=query)
        if not geo:
            return None
        origin_geo = (
            lookup_known_city(origin)
            or await self.execute("geocode", query=origin)
            or lookup_known_city("delhi")
        )
        origin_coords = origin_geo["coords"] if origin_geo else {"lat": 28.6692, "lng": 77.2295}
        origin_country = origin_geo["country"] if origin_geo else "India"

        dest_id = geo["id"]
        name = geo["name"]
        coords = geo["coords"]
        country = geo["country"]
        region = geo["region"]
        delhi_km = round(haversine_km(28.6692, 77.2295, coords["lat"], coords["lng"]))

        media, transport_res = await asyncio.gather(
            self.gather_images(place=name, lat=coords["lat"], lng=coords["lng"], count=5),
            self.search_transport(
                origin=origin,
                origin_coords=origin_coords,
                origin_country=origin_country,
                dest_id=dest_id,
                dest_name=name,
                dest_coords=coords,
                dest_country=country,
                start_date=start_date,
                days=days,
                travellers=travellers,
            ),
        )
        hero = media["images"][0]
        stays_res, acts_res = await asyncio.gather(
            self.execute(
                "hotels",
                dest_id=dest_id,
                dest_name=name,
                dest_coords=coords,
                dest_country=country,
                start_date=start_date,
                days=days,
                travellers=travellers,
                default_image=hero,
            ),
            self.execute(
                "activities",
                destination_id=dest_id,
                name=name,
                lat=coords["lat"],
                lng=coords["lng"],
                default_image=hero,
            ),
        )

        transport_options = (transport_res or {}).get("options") or []
        stay_options = (stays_res or {}).get("hotels") or []
        experiences = (acts_res or {}).get("activities") or []

        if not transport_options:
            # Guarantee at least one fallback option even for very short local trips.
            fallback_tr = await EstimatedFlightsProvider().query(
                origin=origin,
                origin_coords=origin_coords,
                dest_id=dest_id,
                dest_name=name,
                dest_coords={"lat": coords["lat"] + 2, "lng": coords["lng"] + 2},
                origin_country=origin_country,
                dest_country=country,
                start_date=start_date,
                days=days,
            )
            transport_options = (fallback_tr or {}).get("options") or []

        cheapest_tr = min((t["costPerPersonRoundTrip"] for t in transport_options), default=3500)
        cheapest_stay = min((s["costPerPersonPerNight"] for s in stay_options), default=1200)
        is_india = country.lower() == "india"
        daily_meals = 420 if is_india else 1400
        typical_budget = int(round((cheapest_tr + cheapest_stay * 2 + daily_meals * 3) / 100) * 100)

        tagline = (
            media["summary"][:180].rstrip()
            if media["summary"]
            else f"Dynamically researched destination in {region}, {country}."
        )
        weather_default = _seasonal_weather(coords["lat"], month)
        return {
            "id": dest_id,
            "name": name,
            "region": region,
            "country": country,
            "coords": coords,
            "coordLabel": coord_label(coords["lat"], coords["lng"]),
            "tagline": tagline,
            "heroImage": hero,
            "galleryImages": media["images"][:6],
            "idealFor": ["culture", "food", "calm"],
            "distanceFromDelhiKm": delhi_km,
            "dailyMeals": daily_meals,
            "typicalWeekendBudget": max(1500, typical_budget),
            "defaultDays": 3 if delhi_km < 1200 else 4,
            "bestMonths": ["October", "November", "February", "March"],
            "weather": {"default": weather_default, month: weather_default},
            "localFoodNote": f"Explore local neighbourhood eateries and markets in {name}.",
            "dietaryNote": "Confirm vegetarian, vegan, or allergen options directly with venues.",
            "accessibilityNote": "Verify step-free access at local sights and stays before travel.",
            "transportOptions": transport_options,
            "stayOptions": stay_options,
            "experiences": experiences,
            "packingBase": [
                {
                    "id": f"pk-{dest_id[:16]}-id",
                    "label": "Government ID / Passport & tickets",
                    "group": "Documents",
                    "reason": "Needed for check-in and transit boarding.",
                },
                {
                    "id": f"pk-{dest_id[:16]}-shoes",
                    "label": "Comfortable walking shoes",
                    "group": "Gear",
                    "reason": f"Handy for exploring {name} on foot.",
                },
                {
                    "id": f"pk-{dest_id[:16]}-layer",
                    "label": "Weather-appropriate layer",
                    "group": "Clothing",
                    "reason": f"Check Open-Meteo forecast for {name} before packing.",
                },
                {
                    "id": f"pk-{dest_id[:16]}-charger",
                    "label": "Phone charger & power bank",
                    "group": "Essentials",
                    "reason": "Maps and digital passes drain battery on travel days.",
                },
            ],
            "keywords": [name.lower(), region.lower(), country.lower()],
            "visualCue": f"Researched via {media['source']}",
            "timezone": geo.get("timezone", "UTC"),
            "isDynamic": True,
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
        """Concise live-capability summary exposed to the LLM and MCP clients."""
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
