"""Read-only travel tools & ServicesPool bridge shared by the app and the stdio MCP server."""

import asyncio
import calendar
from datetime import UTC, date, datetime, timedelta
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from ..config import service_config_status
from ..models import PLACES, ROOT, Category, Mode
from .planning import estimate_budget
from .providers import cache_destination_fares, get_destination, pool, register_destination
from .providers.base import (
    fetch_json,
    live_research_enabled,
    make_provenance,
)
from .providers.base import resolve_month_date as _base_resolve_month_date
from .providers.geo import lookup_known_city, resolve_country_code

load_dotenv(ROOT / ".env")
mcp = FastMCP("Safar travel")
mcp.tool()(estimate_budget)


def resolve_month_date(
    month: str | None,
    start_date: str | None = None,
    *,
    today: date | None = None,
) -> str | None:
    """Return a future ISO date matching ``month`` when ``start_date`` is missing, stale, or mismatched."""
    return _base_resolve_month_date(month, start_date, today=today)


def live() -> bool:
    return live_research_enabled()


async def fetch(url: str, params: dict) -> dict:
    """Thin shim over base.fetch_json (paced LRU cache) preserving test monkeypatch seam."""
    return await fetch_json(url, params=params, http_timeout=5.0, ttl=3600)


def source(label: str, **fields) -> dict:
    return dict(source=label, retrievedAt=datetime.now(UTC).isoformat(), **fields)


async def _origin_geo(origin: str) -> dict | None:
    return lookup_known_city(origin) or await pool.execute("geocode", query=origin)


def _has_verified_live(items: list[dict]) -> bool:
    return any(
        (item.get("provenance") or {}).get("status") == "live"
        and not (item.get("provenance") or {}).get("isSandbox")
        for item in items
    )


def _has_sandbox(items: list[dict]) -> bool:
    return any(bool((item.get("provenance") or {}).get("isSandbox")) for item in items)


def _merge_live_transport(catalog_opts: list[dict], live_opts: list[dict]) -> list[dict]:
    """Replace catalog modes when a live or sandbox provider returned quotes; preserve multi-offer lists."""
    live_by_mode: dict[str, list[dict]] = {}
    for opt in live_opts:
        prov_status = (opt.get("provenance") or {}).get("status")
        if opt.get("confidence") == "verified" or prov_status == "sandbox":
            live_by_mode.setdefault(opt["mode"], []).append(opt)
    merged: list[dict] = []
    seen_modes: set[str] = set()
    for cat_opt in catalog_opts:
        m = cat_opt["mode"]
        if m in live_by_mode:
            merged.extend(live_by_mode[m])
            seen_modes.add(m)
        else:
            merged.append(dict(cat_opt))
            seen_modes.add(m)
    for opt in live_opts:
        if opt["mode"] not in seen_modes:
            merged.append(opt)
    return merged


@mcp.tool()
def list_service_pool() -> dict:
    """Inspect all registered travel service providers, tiers, and live availability (no secrets)."""
    return source(
        "Safar services pool",
        configured=service_config_status(),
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
    resolved_date = resolve_month_date(month, start_date)
    profile = await pool.build_destination_profile(
        clean,
        origin=origin,
        start_date=resolved_date,
        days=days,
        travellers=travellers,
        month=month,
    )
    if not profile:
        return source("Destination not found", destination=None)
    # Scope origin/date/pax-specific fares in _FARE_CACHE; keep global _DYNAMIC static only.
    cache_destination_fares(
        profile["id"],
        origin=origin,
        start_date=resolved_date,
        days=days,
        travellers=travellers,
        transport_options=profile.get("transportOptions"),
        stay_options=profile.get("stayOptions"),
        weather=profile.get("weather"),
        month=month,
        pricing_summary=profile.get("pricingSummary"),
        pricing_expires_at=profile.get("pricingExpiresAt"),
        sources=profile.get("sources"),
    )
    static_profile = {
        **profile,
        "transportOptions": [],
        "stayOptions": [],
        "pricingSummary": {},
        "pricingExpiresAt": None,
    }
    register_destination(static_profile)
    return source(
        "Safar services pool",
        destination=profile,
        isDynamic=True,
        sources=profile.get("sources", {}),
        pricingSummary=profile.get("pricingSummary", {}),
    )


@mcp.tool()
def search_places(budget: int, interests: list[Category], month: str) -> dict:
    """Compare curated catalog places by activity fit, season, and indicative weekend cost."""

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
    month: str | None = None,
) -> dict:
    """Return live hotel quotes when configured (SerpApi / LiteAPI), else OSM or catalog stays."""
    d = get_destination(destination)
    if not d:
        return source("Unknown destination", hotels=[])
    resolved_date = resolve_month_date(month, start_date)
    url = "https://www.booking.com/searchresults.html?ss=" + quote_plus(d["name"])
    live_hotels = [p for p in pool.providers_for("hotels") if p.tier == "live_priced"]
    if live() and live_hotels:
        res = await pool.execute(
            "hotels",
            dest_id=d["id"],
            dest_name=d["name"],
            dest_coords=d["coords"],
            dest_country=d.get("country", "India"),
            dest_country_code=d.get("countryCode") or resolve_country_code(d.get("country")),
            start_date=resolved_date,
            days=days,
            travellers=travellers,
            default_image=d.get("heroImage", "/images/destination-default.svg"),
        )
        if res and res.get("hotels"):
            items = res["hotels"]
            return source(
                res["source"],
                hotels=items,
                url=url,
                livePriced=_has_verified_live(items),
                isSandbox=_has_sandbox(items),
                pricingStatus=res.get("pricingStatus", "live"),
            )
    if destination in PLACES:
        return source(
            "Safar catalog",
            hotels=d["stayOptions"],
            url=url,
            livePriced=False,
            isSandbox=False,
            pricingStatus="estimate",
        )
    stays = d["stayOptions"]
    return source(
        (d.get("sources") or {}).get("stays") or "Safar services pool",
        hotels=stays,
        url=url,
        livePriced=_has_verified_live(stays),
        isSandbox=_has_sandbox(stays),
        pricingStatus=(stays[0].get("provenance") or {}).get("status", "estimate")
        if stays
        else "unavailable",
    )


@mcp.tool()
async def search_flights(
    origin: str,
    destination: str,
    start_date: str | None = None,
    days: int = 3,
    travellers: int = 2,
    month: str | None = None,
) -> dict:
    """Search live flights (Duffel -> SerpApi Google Flights) or indicative estimate."""
    resolved_date = resolve_month_date(month, start_date)
    d = get_destination(destination)
    dest_geo = (
        {
            "id": d["id"],
            "name": d["name"],
            "coords": d["coords"],
            "country": d["country"],
            "countryCode": d.get("countryCode") or resolve_country_code(d.get("country")),
        }
        if d
        else await pool.execute("geocode", query=destination)
    )
    orig_geo = await _origin_geo(origin)
    if not dest_geo or not orig_geo:
        return source("Route unavailable", options=[], livePriced=False, isSandbox=False)
    res = await pool.execute(
        "flights",
        origin=origin,
        origin_coords=orig_geo["coords"],
        origin_country=orig_geo["country"],
        origin_country_code=orig_geo.get("countryCode")
        or resolve_country_code(orig_geo.get("country")),
        dest_id=dest_geo["id"],
        dest_name=dest_geo["name"],
        dest_coords=dest_geo["coords"],
        dest_country=dest_geo["country"],
        dest_country_code=dest_geo.get("countryCode")
        or resolve_country_code(dest_geo.get("country")),
        start_date=resolved_date,
        days=days,
        travellers=travellers,
    )
    if not res:
        return source("No flight option available", options=[], livePriced=False, isSandbox=False)
    opts = res["options"]
    return source(
        res["source"],
        options=opts,
        livePriced=_has_verified_live(opts),
        isSandbox=_has_sandbox(opts),
        pricingStatus=res.get("pricingStatus", "estimate"),
    )


@mcp.tool()
async def search_transport(
    destination: str,
    mode: Mode | None = None,
    origin: str = "Delhi",
    start_date: str | None = None,
    days: int = 3,
    travellers: int = 2,
    month: str | None = None,
) -> dict:
    """Return live/sandbox transport fares where configured, seamlessly backed by catalog or estimates."""
    resolved_date = resolve_month_date(month, start_date)
    d = get_destination(destination)
    is_india = (d.get("countryCode") or resolve_country_code((d or {}).get("country"))) == "IN"
    links = (
        dict(
            bus="https://www.redbus.in/",
            train="https://www.irctc.co.in/nget/train-search",
            flight="https://www.google.com/travel/flights",
            cab="https://www.google.com/maps/dir/",
        )
        if is_india
        else dict(
            bus="https://www.rome2rio.com/",
            train="https://www.rome2rio.com/",
            flight="https://www.google.com/travel/flights",
            cab="https://www.google.com/maps/dir/",
        )
    )
    if not d:
        return source("Unknown destination", options=[], links=links, livePriced=False)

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
                origin_country_code=orig_geo.get("countryCode")
                or resolve_country_code(orig_geo.get("country")),
                dest_id=d["id"],
                dest_name=d["name"],
                dest_coords=d["coords"],
                dest_country=d.get("country", "India"),
                dest_country_code=d.get("countryCode") or resolve_country_code(d.get("country")),
                start_date=resolved_date,
                days=days,
                travellers=travellers,
                mode=mode,
            )
            if is_catalog_delhi:
                merged = _merge_live_transport(base_opts, res["options"])
                live_hit = _has_verified_live(merged)
                sandbox_hit = _has_sandbox(merged)
                return source(
                    res["source"] if (live_hit or sandbox_hit) else "Safar catalog",
                    options=merged,
                    links=links,
                    livePriced=live_hit,
                    isSandbox=sandbox_hit,
                )
            if res["options"]:
                opts = res["options"]
                return source(
                    res["source"],
                    options=opts,
                    links=links,
                    unavailableModes=res.get("unavailableModes", []),
                    livePriced=_has_verified_live(opts),
                    isSandbox=_has_sandbox(opts),
                )

    if destination in PLACES and not is_catalog_delhi and not live():
        adjusted = []
        for opt in base_opts:
            prov = dict(opt.get("provenance") or {})
            prov.setdefault("status", "estimate")
            prov.setdefault("provider", "Safar catalog")
            prov["source"] = "Safar catalog (Delhi reference)"
            prov["disclaimer"] = (
                f"Delhi-reference estimate shown for {origin} while live research is disabled; "
                "enable live research for origin-specific fares."
            )
            adjusted.append(
                {
                    **opt,
                    "originHub": f"{origin} (Delhi ref)",
                    "source": "Safar catalog (Delhi reference)",
                    "provenance": prov,
                }
            )
        return source(
            "Safar catalog (Delhi reference)",
            options=adjusted,
            links=links,
            livePriced=False,
            isSandbox=False,
        )

    return source(
        "Safar catalog" if destination in PLACES else "Indicative estimates",
        options=base_opts,
        links=links,
        livePriced=_has_verified_live(base_opts),
        isSandbox=_has_sandbox(base_opts),
    )


@mcp.tool()
async def search_trains(
    destination: str,
    origin: str = "Delhi",
    start_date: str | None = None,
    days: int = 3,
    travellers: int = 2,
) -> dict:
    """Search rail options (live RapidAPI IRCTC if configured, else catalog/slab estimate)."""
    return await search_transport(
        destination,
        "train",
        origin=origin,
        start_date=start_date,
        days=days,
        travellers=travellers,
    )


@mcp.tool()
async def search_buses(
    destination: str,
    origin: str = "Delhi",
    start_date: str | None = None,
    days: int = 3,
    travellers: int = 2,
) -> dict:
    """Search bus options (live B2B partner API if configured, else catalog/corridor estimate)."""
    return await search_transport(
        destination,
        "bus",
        origin=origin,
        start_date=start_date,
        days=days,
        travellers=travellers,
    )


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
        async with asyncio.timeout(6):
            daily = (await fetch(url, params))["daily"]

        def mean(field: str) -> int:
            nums = [v for v in daily[field] if isinstance(v, (int, float)) and -60 <= v <= 60]
            if not nums:
                raise ValueError("No observations")
            return round(sum(nums) / len(nums))

        retrieved_at = datetime.now(UTC).isoformat()
        return source(
            "Open-Meteo",
            weather=dict(
                monthLabel=label,
                tempLow=mean("temperature_2m_min"),
                tempHigh=mean("temperature_2m_max"),
                confidence="estimated",
                summary=f"{label} · Open-Meteo",
                crowdNote=seasonal["crowdNote"],
                source="Open-Meteo",
                retrievedAt=retrieved_at,
                provenance=make_provenance(
                    status="open",
                    provider="Open-Meteo",
                    source=f"Open-Meteo ({label})",
                    retrieved_at=retrieved_at,
                ),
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
        orig_geo = lookup_known_city(origin) or (
            await pool.execute("geocode", query=origin) if live() else None
        )
        if not orig_geo:
            return source("No corridor for this origin", points=[])
        if orig_geo["id"] == d["id"]:
            return source("Origin matches destination", points=[])
        points = [orig_geo["coords"], d["coords"]]
    fallback = source("Safar indicative corridor", points=points)
    if not live() or mode not in ("bus", "cab") or not points:
        return fallback
    a, b = points[0], d["coords"]
    url = (
        f"https://router.project-osrm.org/route/v1/driving/"
        f"{a['lng']},{a['lat']};{b['lng']},{b['lat']}"
    )
    try:
        async with asyncio.timeout(6):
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
