"""Curated destination guides that enrich dynamic profiles when live POI data is sparse.

Guides are intentionally small and honest: prices remain indicative estimates
from the provider pool, while place names, route realities, areas, and local
context reflect widely verifiable travel knowledge.
"""

from __future__ import annotations

from .geo import slugify

GUIDES: dict[str, dict] = {
    "manali": {
        "name": "Manali",
        "aliases": ("manali", "kullu manali", "old manali"),
        "sourceLabel": "Curated Manali guide",
        "tagline": "Deodar forests, Old Manali cafés and snow-line day trips from Delhi.",
        "idealFor": ["Mountains", "Cafés", "Adventure", "Slow days"],
        "bestMonths": [
            "February",
            "March",
            "April",
            "May",
            "June",
            "September",
            "October",
            "November",
        ],
        "defaultDays": 4,
        "typicalWeekendBudget": 9000,
        "preferredTransportMode": "bus",
        "preferredStayStyle": "guesthouse",
        "localFoodNote": (
            "Try Himachali dham, siddu, trout and Old Manali café breakfasts; "
            "Mall Road and Old Manali have the widest choice for groups."
        ),
        "dietaryNote": (
            "Vegetarian, Jain and eggless options are common in Manali; confirm "
            "trout/meat prep and dairy use with the kitchen."
        ),
        "accessibilityNote": (
            "Mall Road is mostly walkable; Hadimba, Vashisht and Solang have "
            "steps or uneven paths, and hill drives can be winding."
        ),
        "routeGuidance": {
            "summary": (
                "Manali has no railway station. From Delhi, the practical choices are an "
                "overnight Volvo bus (~13–14h), a private cab (~12–13h), or a flight to "
                "Kullu–Bhuntar (KUU) plus a ~1.5h taxi. Rail means going to Chandigarh "
                "or Joginder Nagar and continuing by taxi/bus."
            ),
            "railNote": (
                "No railway station in Manali. Closest options are Chandigarh (CDG, "
                "~310 km) or narrow-gauge Joginder Nagar (~160 km), then taxi/bus."
            ),
            "airNote": (
                "Kullu–Bhuntar (KUU) is ~50 km / 1.5h by taxi; hill flights are "
                "weather-dependent and often have small-aircraft baggage limits."
            ),
            "roadNote": (
                "~530–560 km via Chandigarh–Bilaspur–Mandi; buses usually leave Delhi "
                "in the evening and reach Manali next morning."
            ),
        },
        "roadRoute": "via Chandigarh–Bilaspur–Mandi",
        "roadKm": 540,
        "roadDurationHours": 13.0,
        "returnNote": (
            "Overnight Volvo buses leave Manali bus stand in the evening and reach "
            "Delhi next morning; book return seats early."
        ),
        "railAccess": {
            "hasStation": False,
            "railheadName": "Chandigarh",
            "railheadCode": "CDG",
            "railheadDistanceKm": 250.0,
            "transferRoadKm": 310,
            "transferHours": 7.5,
            "transferCostPerPerson": 900,
            "note": (
                "Manali has no railway station: train to Chandigarh (CDG), then "
                "shared taxi/bus covers ~310 km to Manali in ~7–8h."
            ),
        },
        "airAccess": {
            "hubSuffix": "→ Manali (1.5h taxi)",
            "note": (
                "Fly Delhi → Kullu–Bhuntar (KUU), then ~1.5h taxi to Manali; "
                "hill flights are weather-dependent."
            ),
        },
        "stays": [
            {
                "style": "hostel",
                "name": "Old Manali Hostel",
                "area": "Old Manali",
                "summary": (
                    "Indicative hostel bed near the café lane and Manalsu river; "
                    "sociable and budget-friendly, though winter heating can be basic."
                ),
                "amenities": ["Café lane walk", "Lockers", "Wi-Fi", "Common lounge"],
                "comfort": "Budget",
                "offset": (0.010, -0.004),
            },
            {
                "style": "guesthouse",
                "name": "Mall Road Guesthouse",
                "area": "Mall Road / Aleo",
                "summary": (
                    "Indicative private rooms within walking distance of Mall Road, "
                    "taxis and restaurants; the easiest base for a first 4-day trip."
                ),
                "amenities": ["Private rooms", "Room heater", "Hot water", "Parking"],
                "comfort": "Balanced",
                "offset": (0.002, 0.006),
            },
            {
                "style": "camp",
                "name": "Solang Valley Camp",
                "area": "Solang Valley",
                "summary": (
                    "Indicative tented stay 13 km above town near Solang; great views "
                    "but colder nights and weather-dependent road access."
                ),
                "amenities": ["Tented stay", "Mountain views", "Meals available", "Bonfire"],
                "comfort": "Quiet",
                "offset": (0.074, -0.014),
            },
        ],
        "highlights": [
            {
                "suffix": "mall-road",
                "title": "Mall Road & Tibetan market",
                "area": "Mall Road",
                "category": "food",
                "summary": (
                    "Easy arrival-day wander for woollens, dry fruits and Himachali "
                    "snacks around the town centre."
                ),
                "rationale": "Good low-effort first afternoon after the overnight bus or cab.",
                "duration": "1h 30m",
                "costLabel": "Free to browse",
                "effort": "Easy",
                "bestTime": "15:30",
                "coords": {"lat": 32.2393, "lng": 77.1885},
                "tags": ["Mall Road", "Food", "Manali"],
                "dayHint": 1,
            },
            {
                "suffix": "old-manali",
                "title": "Old Manali café lane & Manu Temple",
                "area": "Old Manali",
                "category": "food",
                "summary": (
                    "Cafés, bakeries and the riverside lane up to Manu Temple along the "
                    "Manalsu; relaxed evening pace for a group."
                ),
                "rationale": "Manali's best café cluster and an easy walk from most stays.",
                "duration": "1h 45m",
                "costLabel": "Pay per café order",
                "effort": "Easy",
                "bestTime": "17:00",
                "coords": {"lat": 32.2528, "lng": 77.1825},
                "tags": ["Old Manali", "Food", "Manali"],
                "dayHint": 1,
            },
            {
                "suffix": "hadimba",
                "title": "Hadimba Devi Temple",
                "area": "Dhungri / Hadimba",
                "category": "culture",
                "summary": (
                    "16th-century cedar-wood temple in a deodar grove; go early to "
                    "avoid tour-bus crowds."
                ),
                "rationale": "Manali's signature heritage stop and an easy morning walk from town.",
                "duration": "1h 15m",
                "costLabel": "Entry fee unverified",
                "effort": "Easy",
                "bestTime": "09:00",
                "coords": {"lat": 32.2426, "lng": 77.1788},
                "tags": ["Dhungri", "Culture", "Manali"],
                "dayHint": 2,
            },
            {
                "suffix": "naggar",
                "title": "Naggar Castle & Roerich Gallery",
                "area": "Naggar",
                "category": "culture",
                "summary": (
                    "Himachali stone-and-timber castle and the nearby Roerich art "
                    "gallery, ~20 km / 45 min down the valley."
                ),
                "rationale": "Quieter heritage half-day with valley views away from Mall Road.",
                "duration": "2h 30m",
                "costLabel": "Entry fee unverified",
                "effort": "Easy",
                "bestTime": "11:00",
                "coords": {"lat": 32.1180, "lng": 77.1767},
                "tags": ["Naggar", "Culture", "Manali"],
                "dayHint": 2,
            },
            {
                "suffix": "solang",
                "title": "Solang Valley",
                "area": "Solang Valley",
                "category": "adventure",
                "summary": (
                    "Paragliding, zorbing and ropeway in summer; snow slopes in winter. "
                    "Bargain and confirm activity prices locally."
                ),
                "rationale": "The classic Manali adventure half-day, 13 km above town.",
                "duration": "3h",
                "costLabel": "Activities priced locally",
                "effort": "Active",
                "bestTime": "09:00",
                "coords": {"lat": 32.3145, "lng": 77.1745},
                "tags": ["Solang Valley", "Adventure", "Manali"],
                "dayHint": 3,
            },
            {
                "suffix": "atal-tunnel",
                "title": "Atal Tunnel & Sissu viewpoint",
                "area": "Atal Tunnel / Sissu",
                "category": "adventure",
                "summary": (
                    "Drive through the 9.02 km Atal Tunnel toward Sissu for Lahaul "
                    "views; check local advisories and snow closures before going."
                ),
                "rationale": "Big mountain scenery beyond Solang without a full Rohtang permit.",
                "duration": "4h",
                "costLabel": "Taxi/entry costs locally",
                "effort": "Moderate",
                "bestTime": "12:30",
                "coords": {"lat": 32.4570, "lng": 77.2050},
                "tags": ["Atal Tunnel", "Adventure", "Manali"],
                "dayHint": 3,
            },
            {
                "suffix": "vashisht",
                "title": "Vashisht Hot Springs",
                "area": "Vashisht",
                "category": "calm",
                "summary": (
                    "Sulfur hot-spring baths in stone enclosures across the Beas; "
                    "separate bathing areas and a relaxed village lane."
                ),
                "rationale": "Low-effort recovery stop after a long hill drive or trek.",
                "duration": "1h",
                "costLabel": "Entry fee unverified",
                "effort": "Easy",
                "bestTime": "16:30",
                "coords": {"lat": 32.2588, "lng": 77.1812},
                "tags": ["Vashisht", "Calm", "Manali"],
                "dayHint": 2,
            },
            {
                "suffix": "jogini",
                "title": "Jogini Falls trek",
                "area": "Vashisht / Jogini",
                "category": "trek",
                "summary": (
                    "3–4 km uphill trail from Vashisht to Jogini waterfall; start early, "
                    "wear grippy shoes and carry water."
                ),
                "rationale": "Short half-day trek near town with a proper waterfall payoff.",
                "duration": "3h",
                "costLabel": "Free trail",
                "effort": "Moderate",
                "bestTime": "07:30",
                "coords": {"lat": 32.2668, "lng": 77.1830},
                "tags": ["Vashisht", "Trek", "Manali"],
                "dayHint": 4,
            },
        ],
    },
}

_ALIAS_TO_SLUG: dict[str, str] = {}
for _slug, _guide in GUIDES.items():
    _ALIAS_TO_SLUG[_slug] = _slug
    _ALIAS_TO_SLUG[slugify(_guide.get("name", _slug))] = _slug
    for _alias in _guide.get("aliases", ()):
        _ALIAS_TO_SLUG[slugify(_alias)] = _slug


def get_guide(destination_id: str | None, name: str | None = None) -> dict | None:
    """Look up a curated guide by slug id or destination name."""
    for candidate in (destination_id, name):
        if not candidate:
            continue
        slug = slugify(str(candidate))
        if slug in _ALIAS_TO_SLUG:
            return GUIDES[_ALIAS_TO_SLUG[slug]]
    return None


__all__ = ["GUIDES", "get_guide"]
