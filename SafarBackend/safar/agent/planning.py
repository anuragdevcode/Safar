"""Deterministic INR estimates and activity schedules, independent of the LLM."""

import math
import re
from uuid import uuid4

from ..models import Trip
from .providers import get_destination


def _require_dest(destination_id: str | None) -> dict:
    dest = get_destination(destination_id)
    if not dest:
        raise KeyError(f"Unknown destination: {destination_id}")
    return dest


def choices(
    t: Trip,
    *,
    transport_options: list[dict] | None = None,
    stay_options: list[dict] | None = None,
    experiences: list[dict] | None = None,
):
    dest = _require_dest(t.destinationId)
    tr_pool = transport_options or dest["transportOptions"]
    st_pool = stay_options or dest["stayOptions"]
    exp_pool = experiences or dest["experiences"]
    transit = next((x for x in tr_pool if x["mode"] == t.transportMode), tr_pool[0])
    stay = next((x for x in st_pool if x["style"] == t.stayStyle), st_pool[0])
    picks = [x for x in exp_pool if x["id"] in t.selectedExperienceIds]
    return transit, stay, picks


def nights(t, transport):
    return max(
        0,
        t.days
        - 1
        - int(transport["mode"] == "bus" and t.days >= 3 and transport["departure"] >= "20:00"),
    )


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
    fare = transit["costPerPersonRoundTrip"]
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
    """Recalculate a trip estimate in INR from the destination's active options."""
    return estimate_budget_with_live(trip)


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
    all_verified = tr.get("confidence") == "verified" and stay.get("confidence") == "verified"

    def item(kind, label, detail, amount, confidence="estimated"):
        return dict(
            id=kind,
            kind=kind,
            label=label,
            detail=detail,
            amountPerPerson=amount,
            confidence=confidence,
        )

    return dict(
        id=uuid4().hex,
        destinationName=dest["name"],
        origin=t.origin,
        datesLabel=f"{t.startDate or t.month}, {t.days} days",
        travellers=t.travellers,
        items=[
            item(
                "transport",
                tr["label"],
                f"{tr['originHub']} to {tr['destinationHub']} round trip",
                cost["transportPerPerson"],
                tr.get("confidence", "estimated"),
            ),
            item(
                "stay",
                stay["name"],
                f"{nights(t, tr)} nights in {stay['area']}",
                cost["stayPerPerson"],
                stay.get("confidence", "estimated"),
            ),
            item(
                "activity",
                f"{len(acts)} selected experiences",
                "Guides and entry",
                cost["activitiesPerPerson"],
                "estimated",
            ),
            item(
                "taxes_buffer",
                "Meals and contingency",
                "Meals plus rounded 4% buffer",
                cost["foodEstimatePerPerson"] + cost["bufferPerPerson"],
                "estimated",
            ),
        ],
        currency="INR",
        confidence="verified" if all_verified else "estimated",
        totalPerPerson=cost["totalPerPerson"],
        groupTotal=cost["groupTotal"],
        cancellationPolicy="Check the operator’s current terms and availability.",
        disclaimer="Sample estimate only. Approval saves a reference. No reservation or payment.",
    )


def minutes(value):
    if ":" in value:
        h, m = value.split(":")
        return int(h) * 60 + int(m)
    return sum(int(n) * (60 if u == "h" else 1) for n, u in re.findall(r"(\d+)([hm])", value))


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
    transit, stay, activities = choices(
        t,
        transport_options=transport_options,
        stay_options=stay_options,
        experiences=experiences,
    )
    overnight = transit["arrival"] < transit["departure"]
    end = dest["coords"]
    start = transit["routePoints"][0] if transit.get("routePoints") else end
    back = "21:30" if t.transportMode == "bus" else "18:00"
    stops = [
        dict(
            id="stop-dep-" + transit["id"],
            day=1,
            time=transit["departure"],
            title=("Previous evening · " if overnight else "")
            + transit["originHub"]
            + " → "
            + transit["destinationHub"],
            area=transit["label"],
            note=transit["pros"],
            duration=transit["duration"],
            costPerPerson=transit["oneWayCost"],
            category="transit",
            coords=start,
            confidence=transit["confidence"],
        )
    ]
    if nights(t, transit):
        stops.append(
            dict(
                id="stop-stay-" + stay["id"],
                day=1,
                time=transit["arrival"],
                title="Drop bags at " + stay["name"],
                area=stay["area"],
                note=stay["summary"],
                duration="45m",
                costPerPerson=stay["costPerPersonPerNight"] * nights(t, transit),
                category="stay",
                coords=stay["coords"],
                confidence=stay["confidence"],
            )
        )
    # Reserve transfer and boarding time. Never silently overlap two selected stops.
    for day in range(1, t.days + 1):
        clock = minutes(transit["arrival"]) + 45 if day == 1 else 4 * 60
        loc = stay["coords"] if nights(t, transit) else end
        limit = minutes(back) - 45 if day == t.days else 21 * 60
        capacity = math.ceil(len(activities) / (t.days - day + 1))
        for _ in range(capacity):
            candidates = []
            for a in activities:
                target = minutes(a["slotHint"])
                travel = transfer(loc, a["coords"])
                begin = max(target, clock + travel)
                finish = begin + minutes(a["duration"])
                if (
                    finish + transfer(a["coords"], end if day == t.days else stay["coords"]) > limit
                    or begin > target + 60
                ):
                    continue
                candidates.append(
                    (
                        begin + travel // 2 + max(0, a["dayHint"] - day) * 360,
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
            stops.append(
                dict(
                    id="stop-" + a["id"],
                    day=day,
                    time=f"{begin // 60:02d}:{begin % 60:02d}",
                    title=a["title"],
                    area=(a["tags"] or [dest["region"]])[0],
                    note=f"Allow ~{travel} min to get here. {a['summary']}"[:400],
                    duration=a["duration"],
                    costPerPerson=a["costPerPerson"],
                    category=a["category"],
                    experienceId=a["id"],
                    coords=loc,
                    confidence=a["confidence"],
                )
            )
    stops.append(
        dict(
            id="stop-ret-" + transit["id"],
            day=t.days,
            time=back,
            title="Return to " + t.origin,
            area=transit["destinationHub"],
            note="Proposed departure. Check return schedules before booking.",
            duration=transit["duration"],
            costPerPerson=transit["oneWayCost"],
            category="transit",
            coords=end,
            confidence="estimated",
        )
    )
    return stops, [a["title"] for a in activities]
