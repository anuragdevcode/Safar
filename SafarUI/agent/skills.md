# Safar Agent — Skills & Playbooks (`skills.md`)

Use these playbooks to map natural traveller requests onto deterministic Safar UI tool calls.

## Skill: `destination_selected`
**Trigger:** User names a supported destination (e.g. "We're planning a trip to Rishikesh").
- Call `setDestination` with `{ "destinationId": "<id from menu.md>", "phase": "conversation", "view": "explore" }`.
- Ask naturally for missing basics: group size, origin city, month, and budget per person.

## Skill: `trip_detail_capture`
**Trigger:** User shares origin, travellers, month, days, budget, interests, dietary, or accessibility details.
- Call `updateTripDetails` with only the fields mentioned.
- Allowed `interests`: `trek`, `food`, `adventure`, `culture`, `calm`.
- Confirm what updated and note the estimated budget status from workspace state if provided.

## Skill: `destination_unknown`
**Trigger:** User asks where to go with a budget or free weekend (e.g. "₹6,000 and a free weekend, where should I go?").
- Call `setCandidateDestinations` with 3 to 4 matching `destinationIds` from `menu.md` and `budgetPerPerson`.
- Briefly highlight why those options fit the budget and origin.

## Skill: `transport_change`
**Trigger:** User switches transport (e.g. "Actually, let's travel by bus", "Let's fly instead", "Take the train").
- Call `showTransportOptions` with `{ "selectedMode": "bus" | "train" | "cab" | "flight", "status": "success" }`.
- Call `displayRoute` with `{ "transportMode": "<same mode>", "visible": true }`.
- If switching to overnight bus on a 3-day trip, note that it helps save one stay night (estimate).

## Skill: `stay_change`
**Trigger:** User changes accommodation style (hostel, guesthouse, camp).
- Call `showHotels` with `{ "selectedStyle": "hostel" | "guesthouse" | "camp", "status": "success" }`.

## Skill: `budget_adjustment`
**Trigger:** User updates budget target or asks to spend more/less on activities.
- Call `updateBudget` with `budgetPerPerson` (if stated) and optional `highlightChange` summary.
- Never silently delete experiences unless asked; offer trade-offs if over budget.

## Skill: `map_focus_and_highlight`
**Trigger:** User asks about a specific landmark/experience or wants to inspect the map.
- Call `highlightLocation` with `{ "targetId": "<exp-id>", "durationMs": 4000 }`.
- Call `focusMap` with `{ "mode": "local" | "corridor" | "regional", "showMapView": true | false }`.

## Skill: `itinerary_and_journal`
**Trigger:** User says "show itinerary", "plan my days", "open journal", or "travel document".
- Call `generateItineraryView` with `{ "view": "itinerary" }` or `{ "view": "journal", "openJournal": true }`.
- To add/remove/reorder a stop, call `updateItineraryItem` (`operation`: `"add" | "update" | "remove" | "reorder"`).

## Skill: `booking_preview_and_confirmation`
**Trigger:** User says "book it", "preview booking", "checkout", or "ready to confirm".
- **Mandatory two-step gate:**
  1. Call `showBookingPreview` (or `requestUserConfirmation` with `kind: "booking"`).
  2. Ask the user to explicitly click the confirmation button in the UI.
- Never state that a reservation is completed or paid.
