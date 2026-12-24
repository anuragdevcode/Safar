"""Geocoding, airport IATA lookup, distance math, safe URL filtering, and FX conversion."""

import math
import re
from urllib.parse import urlparse

from .base import ServiceProvider, fetch_json, live_research_enabled

DEFAULT_IMAGE = "/images/destination-default.svg"

# Curated coordinates for fast origin/city lookup when live geocoding is disabled or offline.
KNOWN_CITIES: dict[str, tuple[float, float, str, str, str]] = {
    "delhi": (28.6692, 77.2295, "Delhi", "India", "Asia/Kolkata"),
    "new delhi": (28.6139, 77.2090, "Delhi", "India", "Asia/Kolkata"),
    "mumbai": (19.0760, 72.8777, "Maharashtra", "India", "Asia/Kolkata"),
    "pune": (18.5204, 73.8567, "Maharashtra", "India", "Asia/Kolkata"),
    "bengaluru": (12.9716, 77.5946, "Karnataka", "India", "Asia/Kolkata"),
    "bangalore": (12.9716, 77.5946, "Karnataka", "India", "Asia/Kolkata"),
    "hyderabad": (17.3850, 78.4867, "Telangana", "India", "Asia/Kolkata"),
    "kolkata": (22.5726, 88.3639, "West Bengal", "India", "Asia/Kolkata"),
    "chennai": (13.0827, 80.2707, "Tamil Nadu", "India", "Asia/Kolkata"),
    "ahmedabad": (23.0225, 72.5714, "Gujarat", "India", "Asia/Kolkata"),
    "chandigarh": (30.7333, 76.7794, "Chandigarh", "India", "Asia/Kolkata"),
    "dehradun": (30.3165, 78.0322, "Uttarakhand", "India", "Asia/Kolkata"),
    "jaipur": (26.9124, 75.7873, "Rajasthan", "India", "Asia/Kolkata"),
    "lucknow": (26.8467, 80.9462, "Uttar Pradesh", "India", "Asia/Kolkata"),
    "kochi": (9.9312, 76.2673, "Kerala", "India", "Asia/Kolkata"),
    "goa": (15.2993, 74.1240, "Goa", "India", "Asia/Kolkata"),
    "manali": (32.2396, 77.1887, "Himachal Pradesh", "India", "Asia/Kolkata"),
    "shimla": (31.1048, 77.1734, "Himachal Pradesh", "India", "Asia/Kolkata"),
    "varanasi": (25.3176, 82.9739, "Uttar Pradesh", "India", "Asia/Kolkata"),
    "agra": (27.1767, 78.0081, "Uttar Pradesh", "India", "Asia/Kolkata"),
    "amritsar": (31.6340, 74.8723, "Punjab", "India", "Asia/Kolkata"),
    "leh": (34.1526, 77.5771, "Ladakh", "India", "Asia/Kolkata"),
    "darjeeling": (27.0410, 88.2663, "West Bengal", "India", "Asia/Kolkata"),
    "shillong": (25.5788, 91.8933, "Meghalaya", "India", "Asia/Kolkata"),
    "coorg": (12.3375, 75.8069, "Karnataka", "India", "Asia/Kolkata"),
    "munnar": (10.0889, 77.0595, "Kerala", "India", "Asia/Kolkata"),
    "paris": (48.8566, 2.3522, "Île-de-France", "France", "Europe/Paris"),
    "london": (51.5072, -0.1276, "England", "United Kingdom", "Europe/London"),
    "dubai": (25.2048, 55.2708, "Dubai", "United Arab Emirates", "Asia/Dubai"),
    "singapore": (1.3521, 103.8198, "Singapore", "Singapore", "Asia/Singapore"),
    "bangkok": (13.7563, 100.5018, "Bangkok", "Thailand", "Asia/Bangkok"),
    "bali": (-8.4095, 115.1889, "Bali", "Indonesia", "Asia/Makassar"),
    "kyoto": (35.0116, 135.7681, "Kyoto", "Japan", "Asia/Tokyo"),
    "tokyo": (35.6762, 139.6503, "Kantō", "Japan", "Asia/Tokyo"),
    "new york": (40.7128, -74.0060, "New York", "United States", "America/New_York"),
    "rome": (41.9028, 12.4964, "Lazio", "Italy", "Europe/Rome"),
    "zurich": (47.3769, 8.5417, "Zurich", "Switzerland", "Europe/Zurich"),
    "istanbul": (41.0082, 28.9784, "Istanbul", "Turkey", "Europe/Istanbul"),
    "kathmandu": (27.7172, 85.3240, "Bagmati", "Nepal", "Asia/Kathmandu"),
    "colombo": (6.9271, 79.8612, "Western", "Sri Lanka", "Asia/Colombo"),
    "sydney": (-33.8688, 151.2093, "New South Wales", "Australia", "Australia/Sydney"),
    "hanoi": (21.0278, 105.8342, "Red River Delta", "Vietnam", "Asia/Ho_Chi_Minh"),
    "seoul": (37.5665, 126.9780, "Seoul", "South Korea", "Asia/Seoul"),
    "amsterdam": (52.3676, 4.9041, "North Holland", "Netherlands", "Europe/Amsterdam"),
    "barcelona": (41.3874, 2.1686, "Catalonia", "Spain", "Europe/Madrid"),
}

# Nearest major IATA hub for live flight pricing queries (Duffel / SerpApi Google Flights).
AIRPORTS: list[tuple[str, str, float, float]] = [
    ("DEL", "Delhi IGI", 28.5562, 77.1000),
    ("BOM", "Mumbai CSMIA", 19.0896, 72.8656),
    ("BLR", "Bengaluru KIA", 13.1986, 77.7066),
    ("HYD", "Hyderabad RGIA", 17.2403, 78.4294),
    ("MAA", "Chennai MAA", 12.9941, 80.1709),
    ("CCU", "Kolkata CCU", 22.6547, 88.4467),
    ("PNQ", "Pune PNQ", 18.5822, 73.9197),
    ("AMD", "Ahmedabad AMD", 23.0772, 72.6347),
    ("GOI", "Goa Dabolim", 15.3808, 73.8314),
    ("COK", "Kochi COK", 10.1520, 76.4019),
    ("JAI", "Jaipur JAI", 26.8242, 75.8122),
    ("UDR", "Udaipur UDR", 24.6177, 73.8961),
    ("DED", "Dehradun DED", 30.1897, 78.1803),
    ("IXC", "Chandigarh IXC", 30.6735, 76.7885),
    ("KUU", "Kullu-Manali KUU", 31.8767, 77.1544),
    ("ATQ", "Amritsar ATQ", 31.7096, 74.7973),
    ("IXL", "Leh IXL", 34.1359, 77.5465),
    ("VNS", "Varanasi VNS", 25.4524, 82.8593),
    ("LKO", "Lucknow LKO", 26.7606, 80.8893),
    ("IXB", "Bagdogra IXB", 26.6812, 88.3286),
    ("GAU", "Guwahati GAU", 26.1061, 91.5859),
    ("SXR", "Srinagar SXR", 33.9871, 74.7743),
    ("TRV", "Thiruvananthapuram TRV", 8.4821, 76.9201),
    ("DXB", "Dubai DXB", 25.2532, 55.3657),
    ("SIN", "Singapore Changi", 1.3644, 103.9915),
    ("BKK", "Bangkok BKK", 13.6900, 100.7501),
    ("DPS", "Bali Denpasar", -8.7482, 115.1672),
    ("HND", "Tokyo Haneda", 35.5494, 139.7798),
    ("NRT", "Tokyo Narita", 35.7720, 140.3929),
    ("KIX", "Osaka Kansai", 34.4347, 135.2441),
    ("ICN", "Seoul Incheon", 37.4602, 126.4407),
    ("HAN", "Hanoi Noi Bai", 21.2212, 105.8072),
    ("KTM", "Kathmandu KTM", 27.6966, 85.3591),
    ("CMB", "Colombo CMB", 7.1808, 79.8841),
    ("LHR", "London Heathrow", 51.4700, -0.4543),
    ("CDG", "Paris CDG", 49.0097, 2.5479),
    ("AMS", "Amsterdam AMS", 52.3105, 4.7683),
    ("BCN", "Barcelona BCN", 41.2974, 2.0833),
    ("FCO", "Rome FCO", 41.8003, 12.2389),
    ("ZRH", "Zurich ZRH", 47.4647, 8.5492),
    ("IST", "Istanbul IST", 41.2753, 28.7519),
    ("JFK", "New York JFK", 40.6413, -73.7781),
    ("LAX", "Los Angeles LAX", 33.9416, -118.4085),
    ("SFO", "San Francisco SFO", 37.6213, -122.3790),
    ("SYD", "Sydney SYD", -33.9399, 151.1753),
]

# Approximate fallback FX rates into INR when Frankfurter API is offline.
FALLBACK_FX_TO_INR: dict[str, float] = {
    "INR": 1.0,
    "USD": 85.0,
    "EUR": 92.0,
    "GBP": 108.0,
    "AED": 23.1,
    "SGD": 63.5,
    "THB": 2.45,
    "JPY": 0.56,
    "CHF": 96.0,
    "AUD": 55.0,
    "CAD": 61.0,
}


def slugify(name: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", name.lower().strip()).strip("-")
    return (value or "destination")[:80]


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))


def coord_label(lat: float, lng: float) -> str:
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lng >= 0 else "W"
    return f"{abs(lat):.2f}° {ns}, {abs(lng):.2f}° {ew}"


def safe_image_url(url: str | None) -> str | None:
    if not url or not isinstance(url, str):
        return None
    if url.startswith("/"):
        return url
    parsed = urlparse(url)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return url[:1000]
    return None


def resolve_iata(lat: float, lng: float, max_km: float = 450.0) -> tuple[str, str] | None:
    """Return nearest major airport (IATA, name) within max_km."""
    best = min(
        ((haversine_km(lat, lng, alat, alng), code, name) for code, name, alat, alng in AIRPORTS),
        key=lambda row: row[0],
    )
    if best[0] <= max_km:
        return best[1], best[2]
    return None


async def fx_to_inr(amount: float, currency: str) -> float:
    """Convert foreign currency live quote into INR via Frankfurter API (with safe fallback)."""
    cur = currency.upper().strip()
    if cur == "INR":
        return float(amount)
    if live_research_enabled():
        try:
            data = await fetch_json(
                "https://api.frankfurter.dev/v1/latest",
                params={"base": cur, "symbols": "INR"},
                http_timeout=4.0,
                ttl=43200,
            )
            rate = data.get("rates", {}).get("INR")
            if isinstance(rate, (int, float)) and rate > 0:
                return float(amount) * float(rate)
        except Exception:
            pass
    rate = FALLBACK_FX_TO_INR.get(cur, FALLBACK_FX_TO_INR["USD"])
    return float(amount) * rate


def lookup_known_city(query: str) -> dict | None:
    key = query.lower().strip()
    entry = KNOWN_CITIES.get(key)
    if not entry:
        return None
    lat, lng, region, country, timezone = entry
    return {
        "id": slugify(query),
        "name": query.strip().title() if query.islower() else query.strip(),
        "region": region,
        "country": country,
        "coords": {"lat": lat, "lng": lng},
        "timezone": timezone,
        "source": "Built-in city index",
        "confidence": "estimated",
    }


class OpenMeteoGeocoder(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="open-meteo-geocoding",
            label="Open-Meteo Geocoding",
            capability="geocode",
            tier="live_open",
            priority=10,
            requires_live=True,
            timeout_s=5.0,
        )

    async def query(self, *, query: str, **_) -> dict | None:
        clean = query.strip()
        if not clean:
            return None
        data = await fetch_json(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": clean, "count": 5, "language": "en", "format": "json"},
            http_timeout=self.timeout_s,
            ttl=86400,
        )
        results = data.get("results") or []
        if not results:
            return None
        # Prefer exact match; otherwise require query prefix and reject bogus 0-pop hits.
        exact = [r for r in results if str(r.get("name", "")).lower() == clean.lower()]
        pool = exact or [
            r
            for r in results
            if clean.lower() in str(r.get("name", "")).lower() and int(r.get("population") or 0) > 0
        ]
        if not pool:
            return None
        best = max(pool, key=lambda r: int(r.get("population") or 0))
        lat, lng = float(best["latitude"]), float(best["longitude"])
        name = str(best.get("name") or clean.title())
        return {
            "id": slugify(name),
            "name": name,
            "region": str(best.get("admin1") or best.get("country") or "World"),
            "country": str(best.get("country") or "World"),
            "coords": {"lat": lat, "lng": lng},
            "timezone": str(best.get("timezone") or "UTC"),
            "population": int(best.get("population") or 0),
            "source": self.label,
            "confidence": "verified",
        }


class KnownCityGeocoder(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="known-city-index",
            label="Built-in city index",
            capability="geocode",
            tier="estimated",
            priority=90,
            requires_live=False,
        )

    async def query(self, *, query: str, **_) -> dict | None:
        return lookup_known_city(query)
