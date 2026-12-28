"""Activity / POI providers: Wikipedia Geosearch -> OSM Overpass (nwr + mirror) -> starter highlights."""

import re
from urllib.parse import quote, quote_plus

from .base import ServiceProvider, fetch_json, make_provenance, safe_booking_url
from .geo import DEFAULT_IMAGE, haversine_km, safe_image_url, slugify
from .guides import get_guide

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
    "taluk",
    "tehsil",
    "electoral",
    "assembly",
    "police station",
    "fire station",
    "power station",
    "hospital",
    "medical college",
    "high school",
    "elementary school",
    "middle school",
    "primary school",
    "secondary school",
    "industrial estate",
    "subdivision",
    "census town",
    "railway division",
)

# Title-level exclusions using word boundaries so e.g. "Haridwar" or "Nijō Castle" never false-match.
_NOISY_TITLE_RE = re.compile(
    r"\b("
    r"battle|battles|siege|rebellion|uprising|insurrection|war|civil war|massacre|"
    r"riot|riots|skirmish|ambush|assassination|execution|coup|mutiny|raid|campaign|"
    r"invasion|incident|conspiracy|bombing|attack|terrorist|disaster|earthquake|"
    r"flood|tsunami|famine|epidemic|pandemic|derailment|plane crash|train wreck|"
    r"genocide|atrocity|pogrom|slaughter|affair|purge|revolt|conflict|"
    r"station|eki|junction|terminus|bus stop|bus stand|depot|interchange|yard|airport|"
    r"school|college|academy|university|institute|kindergarten|preschool|"
    r"clinic|hospital|medical center|medical centre|nursing home|sanatorium|dispensary|"
    r"company|corporation|corp|inc\.?|ltd\.?|holdings|prefectural office|city hall|"
    r"municipal office|ward office|ward|prefecture|district|borough|parish|county|municipality"
    r")\b",
    re.IGNORECASE,
)

# Definitional extract patterns (won't drop a real castle/memorial whose history mentions a past war).
_NOISY_EXTRACT_RE = re.compile(
    r"\b("
    r"(?:was|is)\s+(?:a|an|the)\s+(?:[\w\s,-]{0,40}\s+)?"
    r"(?:battle|siege|rebellion|uprising|insurrection|war|civil war|armed conflict|military conflict|"
    r"massacre|riot|skirmish|ambush|assassination|coup|mutiny|raid|incident|conspiracy|"
    r"bombing|attack|terrorist attack|disaster|earthquake|flood|fire|tsunami|famine|derailment|"
    r"railway station|rail station|train station|metro station|subway station|underground station|"
    r"tram stop|bus station|bus terminal|rapid transit station|transit station|interchange station|"
    r"school|high school|middle school|elementary school|primary school|secondary school|"
    r"private school|public school|university|college|hospital|clinic|medical center|medical centre|"
    r"company|corporation|conglomerate|subsidiary|multinational|business enterprise|bank|"
    r"ward|special ward|administrative division|city district|electoral constituency|municipality|borough)|"
    r"headquartered\s+in|"
    r"is\s+a\s+[\w\s-]{0,30}company\b|"
    r"is\s+a\s+[\w\s-]{0,30}station\s+on\s+the\b"
    r")",
    re.IGNORECASE,
)

_LANDMARK_TITLE_RE = re.compile(
    r"\b(temple|shrine|taisha|dera|ji|castle|palace|museum|gallery|garden|park|market|"
    r"tower|waterfall|falls|lake|bridge|beach|peak|viewpoint|fort|monument|gate|ghat|"
    r"sanctuary|pavilion|pagoda|cathedral|basilica|mosque|stupa|grove|forest|trail)\b",
    re.IGNORECASE,
)


def _is_travel_poi(title: str, extract: str) -> bool:
    title_clean = title.strip()
    extract_clean = extract.strip()
    title_low = title_clean.lower()
    blob = f"{title_clean} {extract_clean}".lower()
    if any(word in blob for word in NOISY_POI_WORDS):
        return False
    # Allow explicit "hill station" references, while rejecting railway/metro/bus/police stations.
    if _NOISY_TITLE_RE.search(title_clean):
        if "hill station" in title_low and not re.search(
            r"\b(railway|rail|train|metro|subway|bus|police|fire)\s+station\b", title_low
        ):
            return True
        return False
    if extract_clean and _NOISY_EXTRACT_RE.search(extract_clean):
        return False
    return True


def _clean_extract(text: str, fallback: str, max_len: int = 300) -> str:
    """Normalize Wikipedia extract text and trim cleanly on sentence/word boundaries."""
    clean = " ".join((text or "").split())
    # Drop trailing dangling ellipsis or broken fragment left by MediaWiki's exsentences cutoff.
    clean = re.sub(r"\s*(?:\.{3,}|…)\s*$", "", clean).strip()
    if not clean:
        return fallback
    if len(clean) <= max_len:
        return clean if clean[-1] in ".!?" else f"{clean}."
    window = clean[:max_len]
    last_sent = max(window.rfind(". "), window.rfind("! "), window.rfind("? "))
    if last_sent >= max(80, max_len // 3):
        return window[: last_sent + 1].strip()
    clipped = window.rsplit(" ", 1)[0].rstrip(" ,;:-–—(")
    return f"{clipped}…" if clipped else f"{window.rstrip()}…"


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
                "ggslimit": 40,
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
                bool(_LANDMARK_TITLE_RE.search(title)),
                bool(thumb),
                len(extract) >= 60,
                -round(dist_km, 1),
            )
            category, effort, slot = _classify(f"{title} {extract}")
            wiki_url = f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
            summary = _clean_extract(extract, f"Notable landmark near {name}.", max_len=300)
            scored.append(
                (
                    score,
                    {
                        "id": f"{slugify(destination_id)}-{slugify(title)[:36]}"[:64],
                        "destinationId": destination_id,
                        "title": title[:120],
                        "category": category,
                        "summary": summary,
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
        guide = get_guide(destination_id, name)
        if guide and guide.get("highlights"):
            source_label = guide.get("sourceLabel") or f"Curated {name} guide"
            prov = make_provenance(
                status="estimate",
                provider=source_label,
                source=source_label,
                disclaimer=(
                    f"Curated {name} highlight with indicative timing and zero entry cost; "
                    "verify fees and opening hours locally."
                ),
            )
            items = []
            for highlight in guide["highlights"]:
                coords = highlight.get("coords") or {"lat": lat, "lng": lng}
                title = str(highlight["title"])[:120]
                maps_url = "https://www.google.com/maps/search/?api=1&query=" + quote_plus(
                    f"{title} {name}"
                )
                items.append(
                    {
                        "id": f"{slugify(destination_id)}-{highlight['suffix']}"[:64],
                        "destinationId": destination_id,
                        "title": title,
                        "category": highlight["category"],
                        "summary": highlight["summary"],
                        "rationale": highlight["rationale"],
                        "duration": highlight["duration"],
                        "costPerPerson": 0,
                        "costLabel": highlight.get("costLabel") or "Verify cost locally",
                        "confidence": "estimated",
                        "effort": highlight.get("effort", "Easy"),
                        "bestTime": highlight.get("bestTime", "09:00"),
                        "coords": coords,
                        "image": default_image,
                        "tags": highlight.get("tags") or [highlight.get("area") or name, name],
                        "dayHint": int(highlight.get("dayHint", 1)),
                        "slotHint": highlight.get("bestTime", "09:00"),
                        "source": source_label,
                        "bookingUrl": maps_url,
                        "provenance": prov,
                    }
                )
            if len(items) >= 2:
                return {
                    "activities": items,
                    "source": source_label,
                    "confidence": "estimated",
                    "provenance": prov,
                }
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
