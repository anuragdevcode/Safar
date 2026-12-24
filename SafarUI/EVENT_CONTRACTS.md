# Safar — Event Contracts

Both the mock provider (`src/services/mockBackend.ts`) and the future AI backend communicate with Safar using identical JSON envelopes validated in `src/schemas/events.ts`.

## 1. Backend → Frontend (`AgentEvent`)

### Common Envelope Fields

| Field | Type | Required | Purpose |
| --- | --- | --- | --- |
| `eventId` | `string` | Yes | Globally unique ID used for deduplication. |
| `sessionId` | `string` | Yes | Must match active session (`"*"` allowed only in local dev scripts). |
| `turnId` | `string` | No | Turn identifier used for interruption and cancellation dropping. |
| `stateRevision` | `number` | No | Monotonic client state revision at generation time. |
| `timestamp` | `string` | Yes | ISO-8601 timestamp. |
| `partial` | `boolean` | No | Marks progressive partial tool outputs. |
| `enforceRevision` | `boolean` | No | When `true`, dispatcher drops events with `stateRevision < current`. |
| `source` | `enum` | Default `"agent"` | `"agent" | "mock" | "ws" | "rest" | "dev-panel" | "user"`. |

### Event Types

- **`agent.status`**: `{ status, message?, isResearching? }`
- **`agent.transcript`**: `{ text, isFinal }`
- **`agent.message.delta`**: `{ messageId, delta }` (progressive streaming text)
- **`agent.message.complete`**: `{ messageId, text, meta?, quickPrompts? }`
- **`agent.action`**: `{ action, payload }` (routed to `uiActionRegistry`)
- **`agent.confirmation.requested`**: `{ confirmation }` (gates irreversible actions)
- **`agent.cancelled`**: `{ reason? }` (marks turn cancelled & pauses research)
- **`agent.error`**: `{ code, message, retryable }` (surfaces recovery UI)

### Example `agent.action` JSON

```json
{
  "eventId": "evt_01J9XK2",
  "sessionId": "sess_abc123",
  "turnId": "turn_4",
  "stateRevision": 12,
  "enforceRevision": true,
  "timestamp": "2026-12-23T16:00:00.000Z",
  "source": "ws",
  "type": "agent.action",
  "action": "displayRoute",
  "payload": {
    "destinationId": "rishikesh",
    "transportMode": "bus",
    "visible": true
  }
}
```

### Example Progressive Streaming Sequence

1. `agent.status` → `{ "status": "researching", "isResearching": true }`
2. `agent.action` (`partial: true`) → `setResearchProgress` (step 1 active)
3. `agent.action` (`partial: true`) → `showTransportOptions` (real results as soon as ready)
4. `agent.action` (`partial: true`) → `showHotels`
5. `agent.message.delta` → `"I found "` / `"an overnight Volvo bus..."`
6. `agent.message.complete` → final reply + optional `quickPrompts`
7. `agent.status` → `{ "status": "idle", "isResearching": false }`

## 2. Frontend → Backend (`UserIntent`)

Every voice command and manual interaction emits a `UserIntent` wrapped with the current `WorkspaceStateSnapshot`:

```json
{
  "intent": {
    "intentId": "int_m1x9p2",
    "sessionId": "sess_abc123",
    "turnId": "turn_5",
    "stateRevision": 13,
    "timestamp": "2026-12-23T16:01:02.000Z",
    "type": "user.transport.select",
    "payload": { "mode": "bus" }
  },
  "snapshot": {
    "sessionId": "sess_abc123",
    "stateRevision": 13,
    "phase": "discovery",
    "view": "explore",
    "trip": {
      "origin": "Delhi",
      "destinationId": "rishikesh",
      "travellers": 4,
      "month": "February",
      "days": 3,
      "budgetPerPerson": 5000,
      "transportMode": "bus",
      "stayStyle": "hostel"
    },
    "budget": {
      "totalPerPerson": 4810,
      "groupTotal": 19240,
      "isOverBudget": false
    },
    "hasConflict": false
  }
}
```

Supported `UserIntent.type` values: `user.message`, `user.voice`, `user.trip.update`, `user.destination.select`, `user.transport.select`, `user.stay.select`, `user.experience.toggle`, `user.experience.save`, `user.experience.dismiss`, `user.itinerary.edit`, `user.cover.select`, `user.booking.request`, `user.confirmation.respond`, `user.turn.cancel`, `user.undo`, `user.inspiration.submit`, `user.map.select`, `user.retry`.

## 3. WebSocket Client Frames

- Client intent frame: `{ "type": "client.intent", "intent": UserIntent, "snapshot": WorkspaceStateSnapshot }`
- Client turn cancel frame: `{ "type": "client.cancel_turn", "sessionId": "...", "turnId": "...", "timestamp": "..." }`
- Heartbeat ping: `{ "type": "client.ping", "ts": 1766504000000 }`

## Live backend additions

- Create a session first and use its assigned ID. See [integration](BACKEND_INTEGRATION.md).
- Each intent starts a new turn. The server echoes its origin in `originIntent`. State-changing events from that turn retain the initiating revision so one stream can make several changes. A new manual edit advances the revision.
- Optional `trip.startDate` holds the first day at the destination in YYYY-MM-DD format. `trip.customItinerary` carries any reordered stops. Research steps can include `source` and `retrievedAt`.
- Incoming `agent.preview.resolved` carries `confirmationId`, `approved`, and a nullable sample `reference`. Approval must match the current prompt.
- The socket responds to heartbeat frames with `server.pong`. This frame does not enter the agent dispatcher.
