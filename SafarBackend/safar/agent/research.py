"""Read-only travel tools & ServicesPool bridge shared by the app and the stdio MCP server."""

import asyncio
import calendar
import os
from datetime import UTC, date, datetime, timedelta
from time import monotonic
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from ..models import PLACES, ROOT, Category, Mode
from .planning import estimate_budget
from .providers import get_destination, pool, register_destination
from .providers.geo import lookup_known_city

load_dotenv(ROOT / ".env")
mcp = FastMCP("Safar travel")
mcp.tool()(estimate_budget)
_cache = {}
_limits = {}


def live():
    return os.getenv("SAFAR_LIVE_RESEARCH", "true").lower() in ("1", "true", "yes")


def source(label, **fields):
    return dict(source=label, retrievedAt=datetime.now(UTC).isoformat(), **fields)


async def fetch(url, params):
    key = (url, tuple(sorted(params.items())))
    if key in _cache and monotonic() - _cache[key][0] < 3600:
        return _cache[key][1]
    service = httpx.URL(url).host
    if monotonic() - _limits.get(service, 0) < 1:
        raise ValueError("Provider cooling down")
    _limits[service] = monotonic()
    async with httpx.AsyncClient(
        timeout=4, headers={"User-Agent": "SafarTripPlanner/1.0"}
    ) as client:
        r = await client.get(url, params=params)
        r.raise_for_status()
        data = r.json()
    if len(_cache) >= 128:
        _cache.pop(next(iter(_cache)))
    _cache[key] = (monotonic(), data)
    return data


async def _origin_geo(origin: str) -> dict | None:
    hit = await pool.execute("geocode", query=origin)
    if hit:
        return hit
    return lookup_known_city(origin)


def _merge_live_transport(catalog_opts: list[dict], live_opts: list[dict]) -> list[dict]:
    """Replace catalog modes whenever a live_priced provider returned a verified quote."""
    by_mode = {opt["mode"]: dict(opt) for opt in catalog_opts}
    for opt in live_opts:
        if opt.get("confidence") == "verified" or opt["mode"] not in by_mode:
            by_mode[opt["mode"]] = opt
    return list(by_mode.values())


@mcp.tool()
def list_service_pool() -> dict:
    """Inspect all registered travel service providers, tiers, and live availability."""
    return source(
        "Safar services pool",
        capabilities=pool.summary_by_capability(),
        providers=pool.status(),
    )


@mcp.tool()
async def resolve_destination(
    query: str,
    origin: str = "Delhi",
    start_date: str | None = None,
    days: int = 3,
    travellers: int = 2,
    month: str = "February",
) -> dict:
    """Resolve ANY destination worldwide via the ServicesPool (geocode, images, POIs, stays, transit)."""
    clean = query.strip()
    if not clean:
        return source("Empty query", destination=None)
    low = clean.lower()
    if low in PLACES:
        return source("Safar catalog", destination=PLACES[low], isDynamic=False)
    for key, dest in PLACES.items():
        if dest["name"].lower() == low:
            return source("Safar catalog", destination=PLACES[key], isDynamic=False)
    profile = await pool.build_destination_profile(
        clean,
        origin=origin,
        start_date=start_date,
        days=days,
        travellers=travellers,
        month=month,
    )
    if not profile:
        return source("Destination not found", destination=None)
    register_destination(profile)
    return source(
        "Safar services pool",
        destination=profile,
        isDynamic=True,
        sources=profile.get("sources", {}),
    )


@mcp.tool()
def search_places(budget: int, interests: list[Category], month: str) -> dict:
    """Compare curated places by activity fit, season and indicative weekend cost."""

    def score(d):
        match = len(set(interests) & {a["category"] for a in d["experiences"]})
        diff = d["typicalWeekendBudget"] - budget
        return (diff > 0, -match, month not in d["bestMonths"], abs(diff))

    ranked = sorted(PLACES.values(), key=score)
    return source(
        "Safar catalog",
        places=[
            {k: d[k] for k in ("id", "name", "typicalWeekendBudget", "bestMonths", "coords")}
            for d in ranked[:4]
        ],
    )


@mcp.tool()
def search_activities(destination: str, interests: list[Category]) -> dict:
    """Rank activities in any catalog or dynamically resolved destination."""
    d = get_destination(destination)
    if not d:
        return source("Unknown destination", activities=[])
    label = "Safar catalog" if destination in PLACES else "Safar services pool"
    return source(
        label,
        activities=sorted(
            d["experiences"],
            key=lambda a: a["category"] not in interests,
        ),
    )


@mcp.tool()
async def search_hotels(
    destination: str,
    start_date: str | None = None,
    days: int = 3,
    travellers: int = 2,
) -> dict:
    """Return live hotel quotes when configured (SerpApi / LiteAPI), else OSM or catalog stays."""
    d = get_destination(destination)
    if not d:
        return source("Unknown destination", hotels=[])
    url = "https://www.booking.com/searchresults.html?ss=" + quote_plus(d["name"])
    # Check if a live_priced hotel provider is available in the pool.
    live_hotels = [p for p in pool.providers_for("hotels") if p.tier == "live_priced"]
    if live() and live_hotels:
        res = await pool.execute(
            "hotels",
            dest_id=d["id"],
            dest_name=d["name"],
            dest_coords=d["coords"],
            dest_country=d.get("country", "India"),
            start_date=start_date,
            days=days,
            travellers=travellers,
            default_image=d.get("heroImage", "/images/destination-default.svg"),
        )
        if res and res.get("hotels"):
            return source(res["source"], hotels=res["hotels"], url=url, livePriced=True)
    if destination in PLACES:
        return source("Safar catalog", hotels=d["stayOptions"], url=url, livePriced=False)
    return source(
        (d.get("sources") or {}).get("stays") or "Safar services pool",
        hotels=d["stayOptions"],
        url=url,
        livePriced=any(s.get("confidence") == "verified" for s in d["stayOptions"]),
    )


@mcp.tool()
async def search_flights(
    origin: str,
    destination: str,
    start_date: str | None = None,
    days: int = 3,
    travellers: int = 2,
) -> dict:
    """Search live flights (Duffel -> SerpApi Google Flights) or indicative estimate."""
    d = get_destination(destination)
    dest_geo = (
        {"id": d["id"], "name": d["name"], "coords": d["coords"], "country": d["country"]}
        if d
        else await pool.execute("geocode", query=destination)
    )
    orig_geo = await _origin_geo(origin)
    if not dest_geo or not orig_geo:
        return source("Route unavailable", options=[])
    res = await pool.execute(
        "flights",
        origin=origin,
        origin_coords=orig_geo["coords"],
        origin_country=orig_geo["country"],
        dest_id=dest_geo["id"],
        dest_name=dest_geo["name"],
        dest_coords=dest_geo["coords"],
        dest_country=dest_geo["country"],
        start_date=start_date,
        days=days,
        travellers=travellers,
    )
    if not res:
        return source("No flight estimate available", options=[])
    return source(
        res["source"],
        options=res["options"],
        livePriced=res.get("confidence") == "verified",
    )


@mcp.tool()
async def search_transport(
    destination: str,
    mode: Mode | None = None,
    origin: str = "Delhi",
    start_date: str | None = None,
    days: int = 3,
    travellers: int = 2,
) -> dict:
    """Return live transport fares where configured, seamlessly backed by catalog or estimates."""
    d = get_destination(destination)
    links = dict(
        bus="https://www.redbus.in/",
        train="https://www.irctc.co.in/nget/train-search",
        flight="https://www.google.com/travel/flights",
        cab="https://www.google.com/maps/dir/",
    )
    if not d:
        return source("Unknown destination", options=[], links=links)

    base_opts = [t for t in d["transportOptions"] if not mode or t["mode"] == mode]
    is_catalog_delhi = destination in PLACES and origin.lower() in ("delhi", "new delhi")
    has_live_pricing = any(
        p.tier == "live_priced"
        for cap in ("flights", "trains", "buses")
        for p in pool.providers_for(cap)
    )

    if live() and (has_live_pricing or not is_catalog_delhi):
        orig_geo = await _origin_geo(origin)
        if orig_geo:
            res = await pool.search_transport(
                origin=origin,
                origin_coords=orig_geo["coords"],
                origin_country=orig_geo["country"],
                dest_id=d["id"],
                dest_name=d["name"],
                dest_coords=d["coords"],
                dest_country=d.get("country", "India"),
                start_date=start_date,
                days=days,
                travellers=travellers,
                mode=mode,
            )
            if is_catalog_delhi:
                merged = _merge_live_transport(base_opts, res["options"])
                live_hit = any(o.get("confidence") == "verified" for o in merged)
                return source(
                    res["source"] if live_hit else "Safar catalog",
                    options=merged,
                    links=links,
                    livePriced=live_hit,
                )
            if res["options"]:
                return source(
                    res["source"],
                    options=res["options"],
                    links=links,
                    livePriced=any(o.get("confidence") == "verified" for o in res["options"]),
                )

    return source(
        "Safar catalog" if destination in PLACES else "Indicative estimates",
        options=base_opts,
        links=links,
        livePriced=any(o.get("confidence") == "verified" for o in base_opts),
    )


@mcp.tool()
async def search_trains(destination: str, origin: str = "Delhi") -> dict:
    """Search rail options (live RapidAPI IRCTC if configured, else catalog/estimate)."""
    return await search_transport(destination, "train", origin=origin)


@mcp.tool()
async def search_buses(destination: str, origin: str = "Delhi") -> dict:
    """Search bus options (live B2B partner API if configured, else catalog/estimate)."""
    return await search_transport(destination, "bus", origin=origin)


@mcp.tool()
async def get_weather(
    destination: str, month: str, today: bool = False, start_date: str | None = None, days: int = 1
) -> dict:
    """Forecast complete trips within 16 days. Otherwise use a past month as a seasonal reference."""
    d = get_destination(destination)
    if not d:
        return source("Unknown destination", weather=None)
    seasonal = d["weather"].get(month, d["weather"]["default"])
    fallback = source("Safar seasonal sample", weather=seasonal)
    if not live():
        return fallback
    try:
        tz_name = d.get("timezone") or (
            "Asia/Tokyo" if d.get("country") == "Japan" else "Asia/Kolkata"
        )
        now = datetime.now(ZoneInfo(tz_name)).date()
        start = date.fromisoformat(start_date) if start_date else None
        end = start + timedelta(days=days - 1) if start else None
        m = list(calendar.month_name).index(month)
        year = now.year - 1
        params = dict(
            latitude=d["coords"]["lat"],
            longitude=d["coords"]["lng"],
            daily="temperature_2m_max,temperature_2m_min",
            timezone="auto",
        )
        if today:
            url = "https://api.open-meteo.com/v1/forecast"
            params["forecast_days"] = 1
            label = "Today’s forecast"
        elif start and now <= start <= end < now + timedelta(days=16):
            url = "https://api.open-meteo.com/v1/forecast"
            params.update(start_date=start.isoformat(), end_date=end.isoformat())
            label = "Trip forecast average"
        else:
            url = "https://archive-api.open-meteo.com/v1/archive"
            params.update(
                start_date=date(year, m, 1).isoformat(),
                end_date=date(year, m, calendar.monthrange(year, m)[1]).isoformat(),
            )
            label = f"{month} {year} historical average"
        async with asyncio.timeout(5):
            daily = (await fetch(url, params))["daily"]

        def mean(field):
            nums = [v for v in daily[field] if isinstance(v, (int, float)) and -60 <= v <= 60]
            if not nums:
                raise ValueError("No observations")
            return round(sum(nums) / len(nums))

        return source(
            "Open-Meteo",
            weather=dict(
                monthLabel=label,
                tempLow=mean("temperature_2m_min"),
                tempHigh=mean("temperature_2m_max"),
                confidence="estimated",
                summary=f"{label} · Open-Meteo",
                crowdNote=seasonal["crowdNote"],
            ),
        )
    except (
        TimeoutError,
        httpx.HTTPError,
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        OverflowError,
    ):
        return fallback


@mcp.tool()
async def calculate_route(destination: str, mode: Mode, origin: str = "Delhi") -> dict:
    """Obtain approximate road geometry for surface vehicles. Rail and air use corridors."""
    d = get_destination(destination)
    if not d:
        return source("Unknown destination", points=[])
    catalog_opts = [t for t in d["transportOptions"] if t["mode"] == mode]
    points = catalog_opts[0]["routePoints"] if catalog_opts else []
    if origin.lower() not in ("delhi", "new delhi"):
        cities = {
            "mumbai": (19.076, 72.878),
            "pune": (18.52, 73.857),
            "jaipur": (26.912, 75.787),
            "bengaluru": (12.972, 77.595),
            "chandigarh": (30.733, 76.779),
            "kolkata": (22.572, 88.364),
            "hyderabad": (17.385, 78.487),
            "dehradun": (30.317, 78.032),
        }
        coords = cities.get(origin.lower())
        if not coords and live():
            orig_geo = await pool.execute("geocode", query=origin)
            if orig_geo and orig_geo["name"].lower() == origin.lower():
                coords = (orig_geo["coords"]["lat"], orig_geo["coords"]["lng"])
        if not coords or origin.lower() == destination:
            return source("No corridor for this origin", points=[])
        points = [dict(lat=coords[0], lng=coords[1]), d["coords"]]
    fallback = source("Safar indicative corridor", points=points)
    if not live() or mode not in ("bus", "cab") or not points:
        return fallback
    a, b = points[0], d["coords"]
    url = f"https://router.project-osrm.org/route/v1/driving/{a['lng']},{a['lat']};{b['lng']},{b['lat']}"
    try:
        async with asyncio.timeout(5):
            route = (await fetch(url, dict(overview="simplified", geometries="geojson")))["routes"][
                0
            ]
        coords = route["geometry"]["coordinates"]
        if len(coords) < 2:
            return fallback
        step = max(1, (len(coords) + 198) // 199)
        pts = [
            dict(lat=y, lng=x)
            for x, y in coords[:-1:step] + [coords[-1]]
            if -90 <= y <= 90 and -180 <= x <= 180
        ]
        if len(pts) < 2:
            return fallback
        return source(
            "OSRM / OpenStreetMap",
            points=pts,
            km=round(route["distance"] / 1000),
            minutes=round(route["duration"] / 60),
        )
    except (
        TimeoutError,
        httpx.HTTPError,
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        OverflowError,
    ):
        return fallback


@mcp.tool()
def suggest_playlist(destination: str, mode: Mode) -> dict:
    """Suggest a listening theme for the selected journey without downloading media."""
    d = get_destination(destination)
    opts = d["transportOptions"] if d else []
    tr = next((t for t in opts if t["mode"] == mode), opts[0] if opts else None)
    if not tr:
        theme, duration = "morning road trip indie", "—"
    else:
        theme = (
            "overnight acoustic travel"
            if tr["arrival"] < tr["departure"]
            else "morning road trip indie"
        )
        duration = tr["duration"]
    return dict(
        theme=theme,
        duration=duration,
        url="https://open.spotify.com/search/" + quote_plus(theme),
    )


if __name__ == "__main__":
    mcp.run()
