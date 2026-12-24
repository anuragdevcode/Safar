"""Activity / POI providers: Wikipedia Geosearch -> OSM Overpass -> starter highlights."""

from .base import ServiceProvider, fetch_json
from .geo import DEFAULT_IMAGE, safe_image_url, slugify


def _classify(text: str) -> tuple[str, str, str]:
    low = text.lower()
    if any(k in low for k in ("mountain", "peak", "hill", "trek", "ridge", "trail", "valley")):
        return "trek", "Moderate", "06:30"
    if any(k in low for k in ("raft", "kayak", "ski", "climb", "safari", "adventure", "park")):
        return "adventure", "Active", "09:30"
    if any(k in low for k in ("food", "market", "bazaar", "cafe", "restaurant", "street")):
        return "food", "Easy", "17:00"
    if any(k in low for k in ("lake", "beach", "garden", "river", "waterfall", "ghat", "sunset")):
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
                "ggslimit": 18,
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
        items = []
        seen_titles = set()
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
            category, effort, slot = _classify(f"{title} {extract}")
            thumb = safe_image_url((page.get("thumbnail") or {}).get("source")) or default_image
            idx = len(items)
            items.append(
                {
                    "id": f"{slugify(destination_id)}-{slugify(title)[:36]}"[:64],
                    "destinationId": destination_id,
                    "title": title[:120],
                    "category": category,
                    "summary": (extract or f"Notable landmark near {name}.")[:360],
                    "rationale": f"Discovered via Wikipedia Geosearch near {name}.",
                    "duration": "2h" if category != "food" else "1h 30m",
                    "costPerPerson": 0 if category in ("calm", "trek") else 250,
                    "costLabel": "Free entry (verify)"
                    if category in ("calm", "trek")
                    else "~₹250 est.",
                    "confidence": "estimated",
                    "effort": effort,
                    "bestTime": slot,
                    "coords": {"lat": plat, "lng": plng},
                    "image": thumb,
                    "tags": [name, category.title()],
                    "dayHint": (idx % 3) + 1,
                    "slotHint": slot,
                    "source": self.label,
                }
            )
            if len(items) >= 6:
                break
        if len(items) < 2:
            return None
        return {"activities": items, "source": self.label, "confidence": "verified"}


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
            f'node["tourism"~"attraction|viewpoint|museum"](around:9000,{lat},{lng});'
            f'node["natural"~"peak|waterfall|beach"](around:9000,{lat},{lng});'
            f");out 12;"
        )
        data = await fetch_json(
            "https://overpass-api.de/api/interpreter",
            method="GET",
            params={"data": query},
            http_timeout=self.timeout_s,
            ttl=86400,
        )
        items = []
        seen = set()
        for el in data.get("elements") or []:
            tags = el.get("tags") or {}
            title = str(tags.get("name:en") or tags.get("name") or "").strip()
            if not title or title.lower() in seen:
                continue
            seen.add(title.lower())
            kind = str(tags.get("tourism") or tags.get("natural") or "attraction")
            category, effort, slot = _classify(f"{kind} {title}")
            idx = len(items)
            items.append(
                {
                    "id": f"{slugify(destination_id)}-osm-{el.get('id', idx)}"[:64],
                    "destinationId": destination_id,
                    "title": title[:120],
                    "category": category,
                    "summary": f"{kind.replace('_', ' ').title()} mapped on OpenStreetMap in {name}.",
                    "rationale": f"Real {kind.replace('_', ' ')} POI near {name}.",
                    "duration": "2h",
                    "costPerPerson": 0,
                    "costLabel": "Verify entry locally",
                    "confidence": "estimated",
                    "effort": effort,
                    "bestTime": slot,
                    "coords": {"lat": float(el["lat"]), "lng": float(el["lon"])},
                    "image": default_image,
                    "tags": [name, kind.replace("_", " ").title()],
                    "dayHint": (idx % 3) + 1,
                    "slotHint": slot,
                    "source": self.label,
                }
            )
            if len(items) >= 6:
                break
        if not items:
            return None
        return {"activities": items, "source": self.label, "confidence": "verified"}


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
            ("old-town", f"{name} heritage walk", "culture", "Easy", "09:30", 0, 1),
            ("food-trail", f"Local food trail in {name}", "food", "Easy", "17:30", 400, 1),
            ("viewpoint", f"Sunrise viewpoint near {name}", "calm", "Moderate", "06:30", 0, 2),
        ]
        items = [
            {
                "id": f"{slugify(destination_id)}-{suffix}"[:64],
                "destinationId": destination_id,
                "title": title,
                "category": cat,
                "summary": f"Suggested starter highlight while exploring {name}.",
                "rationale": "Fallback suggestion when live POI lookup is disabled or unavailable.",
                "duration": "2h",
                "costPerPerson": cost,
                "costLabel": "Free (est.)" if cost == 0 else f"~₹{cost} est.",
                "confidence": "estimated",
                "effort": effort,
                "bestTime": slot,
                "coords": {"lat": lat + (idx - 1) * 0.012, "lng": lng + (idx - 1) * 0.012},
                "image": default_image,
                "tags": [name, cat.title()],
                "dayHint": day_hint,
                "slotHint": slot,
                "source": self.label,
            }
            for idx, (suffix, title, cat, effort, slot, cost, day_hint) in enumerate(templates)
        ]
        return {"activities": items, "source": self.label, "confidence": "estimated"}
