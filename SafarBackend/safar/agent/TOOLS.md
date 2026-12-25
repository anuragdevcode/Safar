# Tool Catalog & Permissions (`TOOLS.md`)

> Documentation mirror of the runtime-enforced registry in `safar/agent/tool_registry.py`. **Markdown alone never enforces authorization** — every permission, confirmation requirement, Pydantic input validation, timeout, retry, and idempotency check is enforced in Python at runtime.

## Permission Tiers

| Permission | Scope |
| --- | --- |
| `read_only` | Pure lookups and deterministic calculations; no durable mutation |
| `state_write` | Mutates validated trip/goal/progress state inside the caller's own session |
| `booking_preview` | Creates an expiring, single-use sample booking preview token |
| `irreversible_booking` | Approves/finalizes a sample booking reference — **always requires explicit manual confirmation** |

---

## MCP Travel Tools (`safar/agent/research.py`)

| Tool | Description | Input Schema | Expected Output | Permissions | Side Effects | Confirmation | Failure Handling |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `list_service_pool` | Inspect registered travel providers, tiers, and circuit-breaker health | `{}` | `{capabilities, providers, source, retrievedAt}` | `read_only` | None | No | Return empty status dict on error |
| `resolve_destination` | Dynamically resolve any destination worldwide via ServicesPool | `{query, origin, start_date?, days, travellers, month}` | `{destination, isDynamic, sources, source, retrievedAt}` | `read_only` | Caches profile in memory/DB | No | Return `{destination: null}`; prompt alternate city |
| `search_places` | Rank curated catalog places by budget, interests, and season | `{budget, interests[], month}` | `{places[], source, retrievedAt}` | `read_only` | None | No | Return top catalog matches |
| `search_activities` | Rank activities for catalog or dynamically resolved destinations | `{destination, interests[]}` | `{activities[], source, retrievedAt}` | `read_only` | None | No | Return empty list |
| `search_hotels` | Live hotel quotes (SerpApi / LiteAPI) with OSM/catalog fallback | `{destination, start_date?, days, travellers}` | `{hotels[], url, livePriced, source, retrievedAt}` | `read_only` | None | No | Fall back to OSM/catalog stays labeled as estimates |
| `search_flights` | Live flights (Duffel → SerpApi) with distance estimate fallback | `{origin, destination, start_date?, days, travellers}` | `{options[], livePriced, source, retrievedAt}` | `read_only` | None | No | Return indicative flight estimate |
| `search_transport` | Live transport fares where configured across modes, else catalog/estimates | `{destination, mode?, origin, start_date?, days, travellers}` | `{options[], links, livePriced, source, retrievedAt}` | `read_only` | None | No | Fall back to catalog/indicative options |
| `search_trains` | Rail options (live RapidAPI IRCTC if configured, else OSRM-fed slab estimate) | `{destination, origin, start_date?, days?, travellers?}` | `{options[], links, livePriced, source, retrievedAt}` | `read_only` | None | No | Fall back to catalog/indicative rail or explicit unavailable |
| `search_buses` | Bus options (live B2B bus feed if configured, else OSRM-fed slab estimate) | `{destination, origin, start_date?, days?, travellers?}` | `{options[], links, livePriced, source, retrievedAt}` | `read_only` | None | No | Fall back to catalog/indicative bus or explicit unavailable |
| `estimate_budget` | Deterministic INR cost calculation | `{trip: Trip}` | `{transportPerPerson, stayPerPerson, activitiesPerPerson, foodEstimatePerPerson, bufferPerPerson, totalPerPerson, groupTotal, deltaFromTarget, isOverBudget}` | `read_only` | None | No | Raise validation error for unknown destination |
| `get_weather` | Open-Meteo 16-day forecast or prior-year monthly archive average | `{destination, month, today, start_date?, days}` | `{weather, source, retrievedAt}` | `read_only` | None | No | Fall back to seasonal catalog sample |
| `calculate_route` | OSRM driving geometry for bus/cab; indicative corridor for train/flight | `{destination, mode, origin}` | `{points[], km?, minutes?, source, retrievedAt}` | `read_only` | None | No | Return indicative corridor points |
| `suggest_playlist` | Travel listening theme and Spotify search link | `{destination, mode}` | `{theme, duration, url}` | `read_only` | None | No | Return default road-trip theme |

---

## Internal Python Functions (`safar/agent/tool_registry.py`)

| Tool | Description | Input Schema | Expected Output | Permissions | Side Effects | Confirmation | Failure Handling |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `propose_trip_update` | Validate a bounded `Decision` update against Pydantic constraints | `{decision: Decision}` | `{accepted, changes, source}` | `state_write` | None (staging validator only) | No | Reject invalid fields via Pydantic |
| `confirm_sample_booking` | Resolve a sample booking approval using a single-use server token | `{confirmationId, approved}` | `{confirmationId, approved, source}` | `irreversible_booking` | Audited idempotent execution gate (DB token consumed in `orchestrator.booking`/`confirm`) | **YES — required** | Deny immediately if `confirmed=False` or token expired/mismatched |
| `undo_last_change` | Request rollback of the last committed trip change | `{}` | `{undone: true, source}` | `state_write` | Triggers `undoTrip` action | No | Safe no-op if history empty |

---

## Allowlisted Frontend UI Actions (21 Total — Enforced in Zod `SafarUI/src/schemas/events.ts`)

Existing 18 actions: `undoTrip`, `setDestination`, `updateTripDetails`, `focusMap`, `displayRoute`, `showTransportOptions`, `showHotels`, `highlightLocation`, `updateBudget`, `generateItineraryView`, `updateItineraryItem`, `setAgentStatus`, `showBookingPreview`, `requestUserConfirmation`, `setExperienceResults`, `setResearchProgress`, `setCandidateDestinations`, `setCoverImage`.

Added 3 dynamic UI-driving actions:
- `navigateView` — `{view, reason?}` switches workspace tabs without rebuilding itinerary
- `patchDestinationMeta` — `{destinationId, tagline?, heroImage?, gallery?, weather?, sources?, pricingSummary?, distanceFromOriginKm?, countryCode?, photoAttribution?, bestMonths?}` refreshes dynamic metadata & provenance after research
- `highlightCard` — `{targetId, kind: "transport"|"stay"|"experience", view?, label?}` draws attention to a specific researched flight/train/bus/hotel/experience card
