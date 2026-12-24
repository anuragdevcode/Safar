# Safar — Frontend Architecture

Safar is a voice-first, AI-native travel and booking workspace structured so both **human users** and a **future AI backend** drive the exact same single source of truth through validated events and typed UI actions.

## Architectural Layers

```
Voice (Web Speech / Sarvam STT) ─┐
Manual UI (clicks, inputs, map) ─┼─► emitUserIntent() ─► WS / REST / Mock Provider
                                 │                              │
                                 │   AgentEvent JSON stream ◄───┘
                                 ▼
                    dispatchAgentEvent() (Zod validation, dedup, turn/revision guard)
                                 │
                                 ▼
                     UI Action Registry (allowlisted, validated handlers)
                                 │
                                 ▼
                       Zustand Store (8 shared slices)
                                 │
                                 ▼
          Dynamic React Components (Cover, Board, Tickets, Map, Itinerary, Journal)
```

## Module Layout

| Path | Responsibility |
| --- | --- |
| `src/schemas/events.ts` | Zod runtime validation schemas + TypeScript interfaces for events, intents, actions, booking previews, confirmations, and state snapshots. |
| `src/store/useSafarStore.ts` | Centralized Zustand store containing 8 slices (`agent`, `conversation`, `preferences`, `trip`, `research`, `map`, `ui`, `booking`), undo history, `stateRevision` counter, cancelled-turn tracking, and `serializeWorkspaceState()`. |
| `src/actions/uiActionRegistry.ts` | Allowlisted, extensible UI Action Registry with runtime Zod validation and explicit confirmation gating for bookings/payments/irreversible actions. |
| `src/services/eventDispatcher.ts` | Validates incoming `AgentEvent` envelopes, deduplicates `eventId`, checks `sessionId`, drops cancelled turns and stale revisions, buffers streaming `agent.message.delta` chunks, and executes registered UI actions. |
| `src/services/intentRouter.ts` | Single bidirectional funnel converting voice transcripts and manual UI interactions into structured `UserIntent` payloads paired with a serialized `WorkspaceStateSnapshot`. |
| `src/services/apiClient.ts` | REST client (`SafarApiClient`) with timeout, retries, `AbortController` cancellation, and zero secrets in the browser. |
| `src/services/wsClient.ts` | WebSocket client (`SafarWsClient`) with exponential-backoff reconnect, heartbeat pings, turn cancellation frames, and direct handoff into `dispatchAgentEvent()`. |
| `src/services/mockBackend.ts` | Development event provider sharing the exact same `AgentEvent` JSON contract as the real backend, plus `buildScriptedJourneyEvents()` for end-to-end scripted verification. |
| `src/components/AsyncStateBoundary.tsx` | Shared `loading`, `partial`, `empty`, `error`, `retry`, and `success` wrapper for data-driven sections. |
| `src/components/BookingPreviewPanel.tsx` | Safety-gated booking preview and explicit user confirmation card. |
| `src/components/DevEventPanel.tsx` | Dev-only (`import.meta.env.DEV`) Agent Event Console to trigger actions, run the scripted journey, paste raw JSON events, simulate interruptions/errors, and inspect live state snapshots & logs. |

## State Slices (`useSafarStore`)

1. **`agent`**: `status`, `statusMessage`, `sessionId`, `activeTurnId`, `cancelledTurnIds`, `lastEventId`, `processedEventIds`, `stateRevision`, `provider` (`mock | ws | rest`), `connectionStatus`, `isResearching`, `liveTranscript`, `amplitude`, `error`.
2. **`conversation`**: `turns`, `quickPrompts`.
3. **`preferences`**: `profile`, `interests`, `comfortLevel`, `dietary`, `accessibility`.
4. **`trip`**: active trip metadata, route, dates, budget, selected/saved/dismissed/compare experience IDs, custom itinerary, packing checklist, cover override, change highlights.
5. **`research`**: dynamic `destinationsById` catalog, async statuses & errors for transport/hotels/experiences, `steps`, `weather`.
6. **`map`**: `center`, `zoom`, `mode` (`regional | corridor | local`), `activeTargetId`, `highlightedTargetId`, `pointerTarget`, `showRoute`, `routePoints`, `mobilePane`.
7. **`ui`**: `openDrawer`, `pendingConfirmation`, `inputValue`, `errorBanner`, `showDevPanel`, undo `history`, `savedTrips`, `eventLog`.
8. **`booking`**: `status`, `preview`, `confirmedAt`, `bookingRef`, `error`.

## Safety Guarantees

- **Strict allowlist**: Only registered Zod-validated UI actions can execute. Unknown actions (e.g. `executeArbitraryJs`) are rejected and logged.
- **No arbitrary code/HTML**: Incoming strings render as escaped React text; URLs are restricted to relative `/`, `http(s)://`, or `blob:`.
- **Explicit confirmation gate**: `booking.status === 'confirmed'` can only be set by `confirmBookingExplicitly()` triggered from a manual user click — never directly by an agent event.
- **No secrets in frontend**: API keys for Sarvam, LLMs, and booking suppliers remain strictly on the backend.
- **Stale response protection**: Events carrying duplicate `eventId`, wrong `sessionId`, a cancelled `turnId`, or an older `stateRevision` (when `enforceRevision: true`) are dropped safely.
