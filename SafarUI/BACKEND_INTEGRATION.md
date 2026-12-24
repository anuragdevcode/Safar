# Safar — Backend Integration Guide

This frontend is ready to connect to a real voice-first AI backend (Sarvam STT/TTS, LLM orchestrator, travel search, and booking APIs) with zero component rewrites.

## Environment Variables

Configure these in `.env` (never place secret API keys in `VITE_*` variables):

```env
# Real-time streaming agent events (preferred)
VITE_SAFAR_WS_URL=wss://api.yourdomain.com/ws/safar

# REST API fallback / session management
VITE_SAFAR_API_URL=https://api.yourdomain.com

# Optional temporary local llama.py test hook (remove once real backend is live)
VITE_LOCAL_LLM_URL=http://127.0.0.1:8000
```

When neither `VITE_SAFAR_WS_URL` nor `VITE_SAFAR_API_URL` is set, `src/services/intentRouter.ts` automatically runs against `src/services/mockBackend.ts`.

## Required Backend Endpoints

### REST (`src/services/apiClient.ts`)
- `GET /health` → `{ "status": "ok", "model": "..." }`
- `POST /api/sessions` → accepts `{ snapshot }`, returns `{ sessionId }`
- `POST /api/intents` → accepts `{ intent, snapshot }`, returns `{ events: AgentEvent[] }`
- `PUT /api/sessions/:sessionId/snapshot` → persists latest client snapshot
- `POST /api/sessions/:sessionId/turns/:turnId/cancel` → aborts in-flight LLM/tool work

### WebSocket (`src/services/wsClient.ts`)
- Connect: `wss://.../ws/safar?sessionId=<sessionId>`
- Receive `client.intent`, `client.cancel_turn`, `client.ping` frames
- Stream `AgentEvent` JSON frames back progressively as tools finish (`showTransportOptions`, `showHotels`, `setResearchProgress`, `agent.message.delta`, `agent.action`, etc.)

## Cancellation, Stale Responses & Recovery

1. **Always echo `turnId`** on every streamed event for that turn. When the user interrupts or starts a new turn, the client sends `client.cancel_turn` and adds `turnId` to `agent.cancelledTurnIds`, dropping late events automatically.
2. **Echo `stateRevision` with `enforceRevision: true`** on state-mutating actions derived from an older snapshot so concurrent manual edits are never overwritten silently.
3. **Emit unique `eventId` values** so retries or reconnects are cleanly deduplicated.
4. **Emit `agent.error`** with `{ code, message, retryable }` when upstream suppliers time out — the UI switches cleanly to `error_recovery` and preserves trip state.

## Booking & Payment Safety Checklist

- Keep all supplier credentials (IRCTC/RedBus/flights/hotels/Sarvam/LLM keys) strictly server-side.
- Clearly tag `confidence` on every fare and stay as `"estimated"`, `"sample"`, or `"verified"`.
- Never treat an `agent.action` as authorization to charge or reserve. Always emit `showBookingPreview` followed by `requestUserConfirmation`, and execute the reservation **only after** receiving a manual `user.confirmation.respond` intent with `{ "approved": true }`.

## Testing Without a Backend

Run `npm run dev` and click the **Events** button in the bottom-left corner (`src/components/DevEventPanel.tsx`, stripped automatically in production builds):
- Click **Run scripted journey** to drive Arrival → Rishikesh → Bus upgrade → Route → Itinerary → Highlight → Booking Preview → Confirmation Gate purely via structured JSON events.
- Switch to the **JSON** tab to dispatch custom `AgentEvent` payloads and verify Zod validation errors.
- Switch to **State** to inspect the exact `WorkspaceStateSnapshot` sent to the backend.
- Switch to **Log** to inspect incoming events, outgoing intents, actions, dropped duplicates/stale events, and blocked unknown actions.

## Removing the Temporary `llama.py` Test Hook

Search for `TEMP LOCAL LLM TEST` across `src/services/intentRouter.ts`, `src/components/DrawerSheet.tsx`, and `llama.py`, remove those marked blocks, and delete `llama.py`.
