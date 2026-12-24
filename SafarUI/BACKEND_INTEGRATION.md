# Safar UI integration

See the [backend setup and verification guide](../SafarBackend/README.md). Build with `npm run build` for same-origin serving through FastAPI, or use `npm run dev` with the FastAPI server on port 8000. Vite proxies `/api`, `/health`, `/ws/safar` and `/ws/voice`. For an explicit endpoint set both `VITE_SAFAR_API_URL` and `VITE_SAFAR_WS_URL` on the same site. Keep all supplier and Sarvam credentials in the backend.

## Session lifecycle

1. POST `/api/sessions` with `{ snapshot }`. Retain the HTTP-only workspace cookie and replace the provisional ID with the returned `sessionId`.
2. GET `/api/workspace` to hydrate saved trips and profile. Save profile edits with PUT `/api/profile`. Save and delete journals with PUT or DELETE `/api/trips/{tripId}`.
3. Connect to `/ws/safar?sessionId=…`. Send `client.intent`, `client.cancel_turn` and `client.ping`. The client consumes `server.pong` directly. All agent events go through the Zod dispatcher. When the socket is unavailable, POST `/api/intents` returns the same ordered events. Manual intents include the state after the local edit.
4. GET or PUT `/api/sessions/{sessionId}/snapshot` reads or updates the current session. To cancel over HTTP, POST `/api/sessions/{sessionId}/turns/{turnId}/cancel`.
5. Hands-free voice connects to `/ws/voice?sessionId=…` (dual-brain harness: binary 16 kHz Int16 PCM mic frames up, raw 22.05 kHz Int16 PCM + JSON control and live `agent_event` frames down). Optional typed-chat read-aloud posts `{ text, language }` with `X-Safar-Session` to `/api/voice/speak` for WAV output.

## Confirmation and safety

A sample preview and a ten-minute confirmation ID arrive from the server. Send `user.confirmation.respond` with a boolean `approved` value and the matching `confirmationId` only on a manual choice. The dispatcher accepts `agent.preview.resolved` only for the current prompt. Changes to price inputs invalidate the preview. No payments or reservations are performed.

The dev-only Events panel still supports scripted event playback. The application no longer routes normal requests through the simulator or llama.py.
