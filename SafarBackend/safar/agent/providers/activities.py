"""Activity / POI providers: Wikipedia Geosearch -> OSM Overpass (nwr + mirror) -> starter highlights."""

from urllib.parse import quote, quote_plus

from .base import ServiceProvider, fetch_json, make_provenance, safe_booking_url
from .geo import DEFAULT_IMAGE, haversine_km, safe_image_url, slugify

OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)


def _classify(text: str) -> tuple[str, str, str]:
    low = text.lower()
    if any(
        k in low
        for k in ("mountain", "peak", "hill", "trek", "ridge", "trail", "valley", "pass", "glacier")
    ):
        return "trek", "Moderate", "06:30"
    if any(
        k in low
        for k in ("raft", "kayak", "ski", "climb", "safari", "adventure", "national park", "zoo")
    ):
        return "adventure", "Active", "09:30"
    if any(
        k in low for k in ("food", "market", "bazaar", "cafe", "restaurant", "street", "bakery")
    ):
        return "food", "Easy", "17:00"
    if any(
        k in low
        for k in ("lake", "beach", "garden", "river", "waterfall", "ghat", "sunset", "island")
    ):
        return "calm", "Easy", "16:30"
    return "culture", "Easy", "10:00"


NOISY_POI_WORDS = (
    "constituency",
    "lok sabha",
    "vidhan sabha",
    "refinery",
    "municipality",
    "municipal",
    "district",
    "taluk",
    "tehsil",
    "electoral",
    "assembly",
    "police station",
    "hospital",
    "medical college",
    "high school",
    "university",
    "industrial",
    "subdivision",
    "census town",
    "railway division",
)


def _is_travel_poi(title: str, extract: str) -> bool:
    blob = f"{title} {extract}".lower()
    return not any(word in blob for word in NOISY_POI_WORDS)


class WikipediaActivitiesProvider(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="wikipedia-geosearch",
            label="Wikipedia Geosearch",
            capability="activities",
            tier="live_open",
            priority=15,
            requires_live=True,
            timeout_s=6.0,
        )

    async def query(
        self,
        *,
        destination_id: str,
        name: str,
        lat: float,
        lng: float,
        default_image: str = DEFAULT_IMAGE,
        **_,
    ) -> dict | None:
        data = await fetch_json(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "geosearch",
                "ggscoord": f"{lat}|{lng}",
                "ggsradius": 10000,
                "ggslimit": 24,
                "prop": "pageimages|extracts|coordinates",
                "piprop": "thumbnail",
                "pithumbsize": 640,
                "exintro": 1,
                "explaintext": 1,
                "exsentences": 2,
                "format": "json",
            },
            http_timeout=self.timeout_s,
            ttl=86400,
        )
        pages = list(((data.get("query") or {}).get("pages") or {}).values())
        scored: list[tuple[tuple, dict]] = []
        seen_titles: set[str] = set()
        for page in pages:
            title = str(page.get("title") or "").strip()
            coords_list = page.get("coordinates") or []
            if (
                not title
                or title.lower() == name.lower()
                or title.lower() in seen_titles
                or not coords_list
            ):
                continue
            extract = str(page.get("extract") or "").strip()
            if not _is_travel_poi(title, extract):
                continue
            seen_titles.add(title.lower())
            plat = float(coords_list[0]["lat"])
            plng = float(coords_list[0]["lon"])
            dist_km = haversine_km(lat, lng, plat, plng)
            thumb = safe_image_url((page.get("thumbnail") or {}).get("source"))
            score = (
                bool(thumb),
                len(extract) >= 60,
                -round(dist_km, 1),
            )
            category, effort, slot = _classify(f"{title} {extract}")
            wiki_url = f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
            scored.append(
                (
                    score,
                    {
                        "id": f"{slugify(destination_id)}-{slugify(title)[:36]}"[:64],
                        "destinationId": destination_id,
                        "title": title[:120],
                        "category": category,
                        "summary": (extract or f"Notable landmark near {name}.")[:360],
                        "rationale": f"Discovered via Wikipedia Geosearch (~{dist_km:.1f} km from {name}).",
                        "duration": "2h" if category != "food" else "1h 30m",
                        "costPerPerson": 0,
                        "costLabel": "Entry fee unverified",
                        "confidence": "estimated",
                        "effort": effort,
                        "bestTime": slot,
                        "coords": {"lat": plat, "lng": plng},
                        "image": thumb or default_image,
                        "tags": [name, category.title()],
                        "dayHint": 1,
                        "slotHint": slot,
                        "source": self.label,
                        "bookingUrl": wiki_url,
                        "provenance": make_provenance(
                            status="open",
                            provider="Wikipedia Geosearch",
                            source=self.label,
                            disclaimer="Real landmark; verify entry fees and opening hours locally.",
                        ),
                    },
                )
            )
        if len(scored) < 2:
            return None
        scored.sort(key=lambda pair: pair[0], reverse=True)
        items = []
        for idx, (_, item) in enumerate(scored[:6]):
            item["dayHint"] = (idx // 2) + 1
            items.append(item)
        return {
            "activities": items,
            "source": self.label,
            "confidence": "verified",
            "provenance": make_provenance(
                status="open",
                provider="Wikipedia Geosearch",
                source=self.label,
            ),
        }


class OverpassActivitiesProvider(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="osm-overpass-pois",
            label="OpenStreetMap Overpass POIs",
            capability="activities",
            tier="live_open",
            priority=25,
            requires_live=True,
            timeout_s=7.0,
        )

    async def query(
        self,
        *,
        destination_id: str,
        name: str,
        lat: float,
        lng: float,
        default_image: str = DEFAULT_IMAGE,
        **_,
    ) -> dict | None:
        query = (
            f"[out:json][timeout:6];("
            f'nwr["tourism"~"attraction|viewpoint|museum|gallery|theme_park"](around:10000,{lat},{lng});'
            f'nwr["historic"~"monument|castle|fort|palace|ruins"](around:10000,{lat},{lng});'
            f'nwr["natural"~"peak|waterfall|beach"](around:10000,{lat},{lng});'
            f");out center 24;"
        )
        data = None
        last_exc: Exception | None = None
        for endpoint in OVERPASS_ENDPOINTS:
            try:
                data = await fetch_json(
                    endpoint,
                    method="GET",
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

        items = []
        seen: set[str] = set()
        for el in data.get("elements") or []:
            tags = el.get("tags") or {}
            title = str(tags.get("name:en") or tags.get("name") or "").strip()
            if not title or title.lower() in seen or not _is_travel_poi(title, ""):
                continue
            center = el.get("center") or {}
            elat = el.get("lat", center.get("lat"))
            elng = el.get("lon", center.get("lon"))
            if elat is None or elng is None:
                continue
            seen.add(title.lower())
            kind = str(
                tags.get("tourism") or tags.get("historic") or tags.get("natural") or "attraction"
            )
            category, effort, slot = _classify(f"{kind} {title}")
            addr_parts = [
                str(tags.get(k) or "").strip()
                for k in ("addr:street", "addr:suburb", "addr:city")
                if tags.get(k)
            ]
            address = ", ".join(addr_parts)[:120] if addr_parts else None
            opening = str(tags.get("opening_hours") or "").strip()[:80] or None
            website = safe_booking_url(tags.get("website") or tags.get("contact:website"))
            maps_url = (
                f"https://www.google.com/maps/search/?api=1&query={quote_plus(f'{title} {name}')}"
            )
            idx = len(items)
            entry = {
                "id": f"{slugify(destination_id)}-osm-{el.get('type', 'n')[0]}{el.get('id', idx)}"[
                    :64
                ],
                "destinationId": destination_id,
                "title": title[:120],
                "category": category,
                "summary": f"{kind.replace('_', ' ').title()} mapped on OpenStreetMap near {name}.",
                "rationale": f"Real {kind.replace('_', ' ')} POI near {name}.",
                "duration": "2h",
                "costPerPerson": 0,
                "costLabel": "Entry fee unverified",
                "confidence": "estimated",
                "effort": effort,
                "bestTime": slot,
                "coords": {"lat": float(elat), "lng": float(elng)},
                "image": default_image,
                "tags": [name, kind.replace("_", " ").title()],
                "dayHint": (idx // 2) + 1,
                "slotHint": slot,
                "source": self.label,
                "bookingUrl": website or maps_url,
                "provenance": make_provenance(
                    status="open",
                    provider="OSM Overpass",
                    source=self.label,
                    disclaimer="Real place on OpenStreetMap; verify fees and hours locally.",
                ),
            }
            if address:
                entry["address"] = address
            if opening:
                entry["openingHours"] = opening
            items.append(entry)
            if len(items) >= 6:
                break
        if not items:
            return None
        return {
            "activities": items,
            "source": self.label,
            "confidence": "verified",
            "provenance": make_provenance(
                status="open",
                provider="OSM Overpass",
                source=self.label,
            ),
        }


class StarterActivitiesProvider(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="starter-activities",
            label="Safar starter highlights",
            capability="activities",
            tier="estimated",
            priority=99,
            requires_live=False,
        )

    async def query(
        self,
        *,
        destination_id: str,
        name: str,
        lat: float,
        lng: float,
        default_image: str = DEFAULT_IMAGE,
        **_,
    ) -> dict:
        templates = [
            ("old-town", f"{name} heritage walk", "culture", "Easy", "09:30", 1),
            ("food-trail", f"Local food trail in {name}", "food", "Easy", "17:30", 1),
            ("viewpoint", f"Sunrise viewpoint near {name}", "calm", "Moderate", "06:30", 2),
        ]
        prov = make_provenance(
            status="estimate",
            provider="Starter template",
            source=self.label,
            disclaimer="Generic starter ideas shown when live POI search is disabled or unavailable.",
        )
        items = [
            {
                "id": f"{slugify(destination_id)}-{suffix}"[:64],
                "destinationId": destination_id,
                "title": title,
                "category": cat,
                "summary": f"Suggested starter highlight while exploring {name}.",
                "rationale": "Fallback suggestion when live POI lookup is disabled or unavailable.",
                "duration": "2h",
                "costPerPerson": 0,
                "costLabel": "Verify cost locally",
                "confidence": "estimated",
                "effort": effort,
                "bestTime": slot,
                "coords": {"lat": lat + (idx - 1) * 0.012, "lng": lng + (idx - 1) * 0.012},
                "image": default_image,
                "tags": [name, cat.title()],
                "dayHint": day_hint,
                "slotHint": slot,
                "source": self.label,
                "provenance": prov,
            }
            for idx, (suffix, title, cat, effort, slot, day_hint) in enumerate(templates)
        ]
        return {
            "activities": items,
            "source": self.label,
            "confidence": "estimated",
            "provenance": prov,
        }
