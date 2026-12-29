"""Deterministic INR estimates and activity schedules, independent of the LLM."""

import math
import re
from datetime import UTC, datetime
from uuid import uuid4

from ..models import Trip
from .providers import get_destination
from .providers.guides import get_guide

_PROVENANCE_SEVERITY = {
    "live": 0,
    "open": 1,
    "sandbox": 2,
    "estimate": 3,
    "unavailable": 4,
}


def _require_dest(destination_id: str | None) -> dict:
    dest = get_destination(destination_id)
    if not dest:
        raise KeyError(f"Unknown destination: {destination_id}")
    return dest


def _utc_iso() -> str:
    return datetime.now(UTC).isoformat()


def _safe_hhmm(value: object, fallback: str = "09:00") -> str:
    if isinstance(value, str):
        m = re.match(r"^\s*([01]?[0-9]|2[0-3]):([0-5][0-9])", value)
        if m:
            return f"{int(m.group(1)):02d}:{m.group(2)}"
    return fallback


def format_inr(amount: int | float) -> str:
    """Format an INR amount with Indian en-IN lakh/crore grouping (e.g. ₹2,95,214)."""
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


def item_provenance(item: dict | None, *, default_source: str = "Safar estimate") -> dict:
    """Return normalized provenance dict for any transport/stay/activity/stop option."""
    if not isinstance(item, dict):
        return {
            "status": "unavailable",
            "provider": "Unavailable",
            "source": default_source,
            "isSandbox": False,
            "retrievedAt": _utc_iso(),
        }
    raw = item.get("provenance")
    if isinstance(raw, dict) and raw.get("status") in _PROVENANCE_SEVERITY:
        is_sandbox = bool(raw.get("isSandbox")) or raw["status"] == "sandbox"
        cleaned = {
            k: v
            for k, v in raw.items()
            if not (
                k in ("currencyOriginal", "priceOriginal", "fxRate", "disclaimer") and v is None
            )
        }
        return {
            **cleaned,
            "status": "sandbox" if is_sandbox else cleaned["status"],
            "isSandbox": is_sandbox,
        }
    if item.get("available") is False:
        return {
            "status": "unavailable",
            "provider": str(item.get("source") or "Unavailable")[:120],
            "source": str(item.get("unavailableReason") or "Unavailable for this route")[:160],
            "isSandbox": False,
            "retrievedAt": str(item.get("retrievedAt") or _utc_iso()),
        }
    conf = item.get("confidence", "estimated")
    src = str(item.get("source") or default_source)[:160]
    status = "live" if conf == "verified" else "estimate"
    return {
        "status": status,
        "provider": src[:120],
        "source": src,
        "isSandbox": False,
        "retrievedAt": str(item.get("retrievedAt") or _utc_iso()),
    }


def is_truly_live(item: dict | None) -> bool:
    prov = item_provenance(item)
    return prov["status"] == "live" and not prov.get("isSandbox")


def worst_provenance(items: list[dict], *, default_source: str = "Safar estimate") -> dict:
    """Aggregate provenance conservatively: never upgrade sandbox/open/estimate to live."""
    if not items:
        return {
            "status": "estimate",
            "provider": "Safar",
            "source": default_source,
            "isSandbox": False,
            "retrievedAt": _utc_iso(),
        }
    provs = [item_provenance(it, default_source=default_source) for it in items]
    worst = max(provs, key=lambda p: _PROVENANCE_SEVERITY.get(p["status"], 3))
    any_sandbox = any(p.get("isSandbox") for p in provs)
    result = {
        "status": "sandbox"
        if any_sandbox and worst["status"] in ("live", "open")
        else worst["status"],
        "provider": worst["provider"],
        "source": worst["source"],
        "isSandbox": any_sandbox,
        "retrievedAt": worst["retrievedAt"],
    }
    disclaimer = worst.get("disclaimer")
    if isinstance(disclaimer, str) and disclaimer.strip():
        result["disclaimer"] = disclaimer
    return result


def _unavailable_transport(mode: str, origin: str, dest_name: str) -> dict:
    return {
        "id": f"unavail-{mode}",
        "mode": mode,
        "label": f"{mode.title()} unavailable",
        "operatorNote": "No scheduled option returned for this route.",
        "departure": "09:00",
        "arrival": "09:00",
        "duration": "0m",
        "costPerPersonRoundTrip": 0,
        "oneWayCost": 0,
        "confidence": "estimated",
        "available": False,
        "unavailableReason": f"No {mode} option is available from {origin} to {dest_name}.",
        "pros": "Select an available mode such as flight.",
        "routePoints": [],
        "originHub": origin,
        "destinationHub": dest_name,
        "provenance": {
            "status": "unavailable",
            "provider": "Safar",
            "source": "Route unavailable",
            "isSandbox": False,
            "retrievedAt": _utc_iso(),
        },
    }


def _unavailable_stay(style: str, dest: dict) -> dict:
    return {
        "id": f"unavail-{style}",
        "style": style,
        "name": f"No {style} listed",
        "area": dest.get("region") or dest.get("name") or "",
        "summary": "No stay option matched right now. Check booking partners for current rooms.",
        "costPerPersonPerNight": 0,
        "confidence": "estimated",
        "coords": dest["coords"],
        "image": dest.get("heroImage") or "/images/destination-default.svg",
        "amenities": [],
        "comfort": "Balanced",
        "provenance": {
            "status": "unavailable",
            "provider": "Safar",
            "source": "Stay unavailable",
            "isSandbox": False,
            "retrievedAt": _utc_iso(),
        },
    }


def choices(
    t: Trip,
    *,
    transport_options: list[dict] | None = None,
    stay_options: list[dict] | None = None,
    experiences: list[dict] | None = None,
):
    dest = _require_dest(t.destinationId)
    tr_pool = (
        transport_options if transport_options is not None else dest.get("transportOptions", [])
    )
    st_pool = stay_options if stay_options is not None else dest.get("stayOptions", [])
    exp_pool = experiences if experiences is not None else dest.get("experiences", [])
    avail_tr = [x for x in tr_pool if x.get("available", True) is not False]
    if tr_pool:
        transit = next(
            (x for x in avail_tr if x["mode"] == t.transportMode),
            avail_tr[0] if avail_tr else tr_pool[0],
        )
    else:
        transit = _unavailable_transport(t.transportMode, t.origin, dest["name"])
    if st_pool:
        stay = next((x for x in st_pool if x["style"] == t.stayStyle), st_pool[0])
    else:
        stay = _unavailable_stay(t.stayStyle, dest)
    picks = [x for x in exp_pool if x["id"] in t.selectedExperienceIds]
    return transit, stay, picks


def nights(t, transport):
    dep = _safe_hhmm(transport.get("departure"), "09:00")
    arr = _safe_hhmm(transport.get("arrival"), "09:00")
    dur_parts = re.findall(r"(\d+(?:\.\d+)?)\s*([hm])", str(transport.get("duration") or "").lower())
    dur_min = round(sum(float(n) * (60 if u == "h" else 1) for n, u in dur_parts))
    early_long_overnight = dep >= "18:00" and dur_min >= 8 * 60
    is_overnight = (
        transport.get("available", True) is not False
        and transport.get("mode") == "bus"
        and t.days >= 3
        and arr < dep
        and (dep >= "20:00" or early_long_overnight)
    )
    return max(0, t.days - 1 - int(is_overnight))


def estimate_budget_with_live(
    trip: Trip,
    *,
    transport_options: list[dict] | None = None,
    stay_options: list[dict] | None = None,
    experiences: list[dict] | None = None,
) -> dict:
    """Recalculate a trip estimate in INR using catalog or live-fetched provider quotes."""
    dest = _require_dest(trip.destinationId)
    transit, stay, activities = choices(
        trip,
        transport_options=transport_options,
        stay_options=stay_options,
        experiences=experiences,
    )
    fare = transit["costPerPersonRoundTrip"] if transit.get("available", True) is not False else 0
    rooms = stay["costPerPersonPerNight"] * nights(trip, transit)
    activity = sum(a["costPerPerson"] for a in activities)
    daily = dest.get("dailyMeals", 240 if any(a["category"] == "food" for a in activities) else 380)
    food = max(350, daily * trip.days)
    base = fare + rooms + activity + food
    buffer = math.floor(base * 0.04 / 50 + 0.5) * 50
    total = base + buffer
    return dict(
        transportPerPerson=fare,
        stayPerPerson=rooms,
        activitiesPerPerson=activity,
        foodEstimatePerPerson=food,
        bufferPerPerson=buffer,
        totalPerPerson=total,
        groupTotal=total * trip.travellers,
        deltaFromTarget=trip.budgetPerPerson - total,
        isOverBudget=total > trip.budgetPerPerson,
    )


def estimate_budget(trip: Trip) -> dict:
    """Recalculate a trip estimate in INR from the destination's active options.

    Note: Exact 9-key shape is asserted by ``tests/ui_contract.ts`` against ``budget.ts``.
    """
    return estimate_budget_with_live(trip)


def budget_provenance(
    trip: Trip,
    *,
    transport_options: list[dict] | None = None,
    stay_options: list[dict] | None = None,
    experiences: list[dict] | None = None,
) -> dict:
    """Return conservative worst-case provenance across selected transport, stay, and activities."""
    transit, stay, activities = choices(
        trip,
        transport_options=transport_options,
        stay_options=stay_options,
        experiences=experiences,
    )
    return worst_provenance([transit, stay, *activities], default_source="Safar estimate")


def preview(
    t: Trip,
    *,
    transport_options: list[dict] | None = None,
    stay_options: list[dict] | None = None,
    experiences: list[dict] | None = None,
):
    dest = _require_dest(t.destinationId)
    cost = estimate_budget_with_live(
        t,
        transport_options=transport_options,
        stay_options=stay_options,
        experiences=experiences,
    )
    tr, stay, acts = choices(
        t,
        transport_options=transport_options,
        stay_options=stay_options,
        experiences=experiences,
    )
    tr_prov = item_provenance(tr)
    stay_prov = item_provenance(stay)
    act_prov = (
        worst_provenance(acts, default_source="Activity estimates")
        if acts
        else item_provenance({"confidence": "estimated", "source": "No activities selected"})
    )
    buf_prov = item_provenance({"confidence": "estimated", "source": "Meal & 4% buffer estimate"})
    overall_prov = worst_provenance([tr, stay, *acts], default_source="Safar estimate")
    all_live = is_truly_live(tr) and is_truly_live(stay)

    def item(kind, label, detail, amount, prov):
        conf = "verified" if prov["status"] == "live" and not prov.get("isSandbox") else "estimated"
        return dict(
            id=kind,
            kind=kind,
            label=str(label)[:160],
            detail=str(detail)[:240],
            amountPerPerson=amount,
            confidence=conf,
            provenance=prov,
        )

    disclaimer = (
        "Includes sandbox test quotes (not live bookable fares). Approval saves a sample reference only."
        if overall_prov.get("isSandbox")
        else "Sample estimate only. Approval saves a reference. No reservation or payment."
    )
    return dict(
        id=uuid4().hex,
        destinationName=str(dest["name"])[:120],
        origin=str(t.origin)[:120],
        datesLabel=f"{t.startDate or t.month}, {t.days} days"[:120],
        travellers=t.travellers,
        items=[
            item(
                "transport",
                tr["label"],
                f"{tr['originHub']} to {tr['destinationHub']} round trip",
                cost["transportPerPerson"],
                tr_prov,
            ),
            item(
                "stay",
                stay["name"],
                f"{nights(t, tr)} nights in {stay['area']}",
                cost["stayPerPerson"],
                stay_prov,
            ),
            item(
                "activity",
                f"{len(acts)} selected experiences",
                "Guides and entry",
                cost["activitiesPerPerson"],
                act_prov,
            ),
            item(
                "taxes_buffer",
                "Meals and contingency",
                "Meals plus rounded 4% buffer",
                cost["foodEstimatePerPerson"] + cost["bufferPerPerson"],
                buf_prov,
            ),
        ],
        currency="INR",
        confidence="verified" if all_live else "estimated",
        provenance=overall_prov,
        totalPerPerson=cost["totalPerPerson"],
        groupTotal=cost["groupTotal"],
        cancellationPolicy="Check the operator’s current terms and availability.",
        disclaimer=disclaimer,
    )


def minutes(value):
    text = str(value or "").strip()
    hhmm = re.match(r"^([01]?[0-9]|2[0-3]):([0-5][0-9])", text)
    if hhmm:
        return int(hhmm.group(1)) * 60 + int(hhmm.group(2))
    parts = re.findall(r"(\d+)([hm])", text.lower())
    if parts:
        return sum(int(n) * (60 if u == "h" else 1) for n, u in parts)
    return 9 * 60


def transfer(a, b):
    # Local travel estimate, including a minimum handoff between activities.
    km = 111 * math.hypot(
        a["lat"] - b["lat"], (a["lng"] - b["lng"]) * math.cos(math.radians(a["lat"]))
    )
    return max(15, math.ceil(km / 20 * 4) * 15)


def itinerary(
    t: Trip,
    *,
    transport_options: list[dict] | None = None,
    stay_options: list[dict] | None = None,
    experiences: list[dict] | None = None,
):
    dest = _require_dest(t.destinationId)
    guide = get_guide(t.destinationId, dest.get("name")) or {}
    transit, stay, activities = choices(
        t,
        transport_options=transport_options,
        stay_options=stay_options,
        experiences=experiences,
    )
    dep = _safe_hhmm(transit.get("departure"), "09:00")
    arr = _safe_hhmm(transit.get("arrival"), "11:00")
    overnight = arr < dep and transit.get("available", True) is not False
    end = dest["coords"]
    start = transit["routePoints"][0] if transit.get("routePoints") else end
    back = (
        "21:30" if t.transportMode == "bus" and dest.get("country", "India") == "India" else "18:00"
    )
    has_early_slot = any(minutes(a.get("slotHint", "09:00")) < 8 * 60 for a in activities)
    day_start = 4 * 60 if has_early_slot else 8 * 60
    tr_prov = item_provenance(transit)
    stay_prov = item_provenance(stay)
    tr_conf = "verified" if is_truly_live(transit) else "estimated"
    stay_conf = "verified" if is_truly_live(stay) else "estimated"

    stops = [
        dict(
            id="stop-dep-" + transit["id"],
            day=1,
            time=dep,
            title=("Previous evening · " if overnight else "")
            + transit["originHub"]
            + " → "
            + transit["destinationHub"],
            area=transit["label"],
            note=(transit.get("unavailableReason") or transit["pros"])[:400],
            duration=transit["duration"] if transit["duration"] != "0m" else "1h",
            costPerPerson=transit["oneWayCost"],
            category="transit",
            coords=start,
            confidence=tr_conf,
            bookingUrl=transit.get("bookingUrl"),
            provenance=tr_prov,
        )
    ]
    stay_nights = nights(t, transit)
    if stay_nights:
        stops.append(
            dict(
                id="stop-stay-" + stay["id"],
                day=1,
                time=arr,
                title="Drop bags at " + stay["name"],
                area=stay["area"],
                note=stay["summary"][:400],
                duration="45m",
                costPerPerson=stay["costPerPersonPerNight"] * stay_nights,
                category="stay",
                coords=stay["coords"],
                confidence=stay_conf,
                bookingUrl=stay.get("bookingUrl"),
                provenance=stay_prov,
            )
        )
    # Reserve transfer and boarding time. Never silently overlap two selected stops.
    for day in range(1, t.days + 1):
        clock = minutes(arr) + 45 if day == 1 else day_start
        loc = stay["coords"] if stay_nights else end
        limit = minutes(back) - 45 if day == t.days else 21 * 60
        capacity = math.ceil(len(activities) / (t.days - day + 1))
        for _ in range(capacity):
            candidates = []
            for a in activities:
                target = minutes(a.get("slotHint", "09:00"))
                travel = transfer(loc, a["coords"])
                begin = max(target, clock + travel)
                finish = begin + minutes(a["duration"])
                if (
                    finish + transfer(a["coords"], end if day == t.days else stay["coords"]) > limit
                    or begin > target + 300
                ):
                    continue
                candidates.append(
                    (
                        abs(begin - target)
                        + travel // 2
                        + abs(int(a.get("dayHint") or 1) - day) * 300,
                        begin,
                        finish,
                        travel,
                        a,
                    )
                )
            if not candidates:
                break
            _, begin, clock, travel, a = min(candidates, key=lambda c: c[0])
            loc = a["coords"]
            activities.remove(a)
            act_prov = item_provenance(a)
            stops.append(
                dict(
                    id="stop-" + a["id"],
                    day=day,
                    time=f"{begin // 60:02d}:{begin % 60:02d}",
                    title=a["title"],
                    area=(a.get("tags") or [dest.get("region", "")])[0],
                    note=f"Allow ~{travel} min to get here. {a['summary']}"[:400],
                    duration=a["duration"],
                    costPerPerson=a["costPerPerson"],
                    category=a["category"],
                    experienceId=a["id"],
                    coords=loc,
                    confidence=a.get("confidence", "estimated"),
                    bookingUrl=a.get("bookingUrl"),
                    provenance=act_prov,
                )
            )
    stops.append(
        dict(
            id="stop-ret-" + transit["id"],
            day=t.days,
            time=back,
            title="Return to " + t.origin,
            area=transit["destinationHub"],
            note=(
                (str(guide.get("returnNote")).strip() + " " if guide.get("returnNote") else "")
                + "Proposed departure. Check return schedules before booking."
            )[:400],
            duration=transit["duration"] if transit["duration"] != "0m" else "1h",
            costPerPerson=transit["oneWayCost"],
            category="transit",
            coords=end,
            confidence="estimated",
            bookingUrl=transit.get("bookingUrl"),
            provenance={
                "status": "estimate",
                "provider": tr_prov["provider"],
                "source": "Return schedule estimate",
                "isSandbox": tr_prov.get("isSandbox", False),
                "retrievedAt": tr_prov["retrievedAt"],
            },
        )
    )
    return stops, [a["title"] for a in activities]
