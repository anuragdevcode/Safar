# Safar — UI Action Registry Reference

All agent-initiated and programmatic UI changes go through `src/actions/uiActionRegistry.ts`. Every action is validated against a Zod schema in `src/schemas/events.ts`.

## Core Actions

### 1. `setDestination(payload)`
Sets the active destination profile (or `null` for candidate comparison) and syncs research and map focus.
```json
{
  "destinationId": "rishikesh",
  "phase": "discovery",
  "view": "explore",
  "reason": "Matched user voice query"
}
```
Pass an optional full `destination` (`DestinationProfile`) object to load destinations that do not exist in the local seed catalog.

### 2. `updateTripDetails(payload)`
Patches trip parameters without resetting unaffected fields.
```json
{
  "origin": "Delhi",
  "travellers": 4,
  "month": "February",
  "days": 3,
  "budgetPerPerson": 5000,
  "interests": ["trek", "food", "adventure"],
  "transportMode": "bus",
  "stayStyle": "hostel",
  "dietary": "Vegetarian"
}
```

### 3. `focusMap(payload)`
Moves the map target/camera, switches map mode, or opens the full map tab.
```json
{
  "targetId": "exp-kunjapuri",
  "center": { "lat": 30.1456, "lng": 78.3082 },
  "zoom": 13,
  "mode": "local",
  "showMapView": false
}
```

### 4. `displayRoute(payload)`
Draws or hides an origin-to-destination route polyline.
```json
{
  "destinationId": "rishikesh",
  "transportMode": "bus",
  "visible": true
}
```

### 5. `showTransportOptions(payload)`
Updates dynamic transport passes, async loading/error states, and selected mode.
```json
{
  "selectedMode": "bus",
  "status": "success",
  "options": [
    {
      "id": "rish-bus",
      "mode": "bus",
      "label": "Overnight AC Volvo Bus",
      "operatorNote": "Kashmiri Gate ISBT to Rishikesh",
      "departure": "22:30",
      "arrival": "04:45",
      "duration": "6h 15m",
      "costPerPersonRoundTrip": 1280,
      "oneWayCost": 640,
      "confidence": "estimated",
      "pros": "Saves one hotel night.",
      "originHub": "Delhi ISBT",
      "destinationHub": "Rishikesh Bus Stand",
      "routePoints": [
        { "lat": 28.6692, "lng": 77.2295 },
        { "lat": 30.0869, "lng": 78.2676 }
      ]
    }
  ]
}
```

### 6. `showHotels(payload)`
Updates stay options, async status, and selected stay style.
```json
{
  "selectedStyle": "hostel",
  "status": "success"
}
```

### 7. `highlightLocation(payload)`
Highlights a destination, stay, or experience across map markers and cards (with optional auto-clear).
```json
{
  "targetId": "exp-kunjapuri",
  "label": "Kunjapuri Sunrise Trek",
  "durationMs": 4000
}
```

### 8. `updateBudget(payload)`
Updates target budget per person and/or shows a surgical change highlight banner with Undo.
```json
{
  "budgetPerPerson": 5000,
  "highlightChange": {
    "summary": "Switched to overnight bus",
    "details": ["Saves ₹180/person fare and 1 stay night"],
    "affectedIds": ["transport"],
    "timestamp": 1766504000000
  }
}
```

### 9. `generateItineraryView(payload)`
Transitions workspace view to `explore`, `map`, `itinerary`, or `journal`, optionally supplying generated stops.
```json
{
  "view": "itinerary",
  "phase": "itinerary"
}
```

### 10. `updateItineraryItem(payload)`
Supports `operation`: `"add" | "update" | "remove" | "reorder"`.
```json
{
  "operation": "reorder",
  "stopId": "stop-exp-kunjapuri",
  "direction": "up"
}
```

### 11. `setAgentStatus(payload)`
Drives the Voice Companion lens across all 8 states (`idle`, `listening`, `understanding`, `researching`, `speaking`, `interrupted`, `awaiting_confirmation`, `error_recovery`).
```json
{
  "status": "researching",
  "message": "Checking transit from Delhi...",
  "isResearching": true
}
```

### 12. `showBookingPreview(payload)`
Populates the itemized booking preview card. **Never** executes bookings or charges payments.
```json
{
  "status": "awaiting_confirmation",
  "preview": {
    "id": "prev_1",
    "destinationName": "Rishikesh",
    "origin": "Delhi",
    "datesLabel": "February, 3 days",
    "travellers": 4,
    "items": [],
    "totalPerPerson": 4810,
    "groupTotal": 19240,
    "currency": "INR",
    "confidence": "estimated",
    "cancellationPolicy": "Verify operator policy before booking.",
    "disclaimer": "Sample preview — no payment occurs."
  }
}
```

### 13. `requestUserConfirmation(payload)`
Opens an explicit confirmation prompt requiring a manual user button click.
```json
{
  "confirmation": {
    "id": "conf_1",
    "kind": "booking",
    "title": "Confirm sample booking preview?",
    "description": "Estimated total is ₹4,810/person.",
    "confirmLabel": "Approve sample preview",
    "rejectLabel": "Keep editing",
    "irreversible": true
  }
}
```

## Helper Actions
- `setExperienceResults`: loads dynamic experience cards (`loading | partial | empty | error | success`) and optional selection IDs.
- `setResearchProgress`: streams progressive step completion and seasonal weather data.
- `setCandidateDestinations`: populates Destination Unknown comparison cards and regional pins.
- `setCoverImage`: swaps the AI-selected destination cover URL.

## Registering Future Actions

```ts
import { z } from 'zod';
import { registerUiAction } from './actions/uiActionRegistry';

registerUiAction('showWeatherAlert', {
  schema: z.object({ title: z.string(), severity: z.enum(['info', 'warn']) }),
  description: 'Display a route or trail weather advisory banner.',
  execute: (payload) => {
    // update Zustand store slice safely
  },
});
```
