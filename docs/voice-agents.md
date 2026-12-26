# Safar + Sarvam Voice Agents (Samvaad) Setup Guide

> **2-minute setup.** Voice Agents (Samvaad) is the **only** Sarvam product of the 11 that requires separate workspace credentials beyond `SARVAM_API_KEY`. When those 4 variables are unset, Safar honestly reports Voice Agents as unconfigured while its built-in **Dual-Brain Voice Harness** (`/ws/voice` on `saaras:v4` + `sarvam-prism` + `sarvam-105b-conversations` + `bulbul:v4-flash`) stays live.

---

## Step 1 — Create the Agent in Samvaad (`apps.sarvam.ai`)

1. Open [apps.sarvam.ai](https://apps.sarvam.ai) (or launch **Voice Agents / Samvaad** from `indus.sarvam.ai`).
2. Create a new Voice Agent named **`Safar Travel Concierge`**.
3. Copy this **System Prompt** verbatim:

```text
You are Safar Travel Concierge, a warm, concise voice assistant helping travelers review and refine their active Safar trip over a live call.

Active trip context (injected per call):
- Trip: {{trip_title}}
- Destination: {{destination}}
- Dates: {{dates}}
- Target budget per person (INR): {{budget_inr}}
- Preferred language: {{language}}
- Highlights summary: {{stops_summary}}
- Session callback token: {{callback_token}}

Rules:
1. Always call the `safar_trip_tool` webhook before quoting specific itinerary stops, INR totals, packing items, or schedule conflicts. Never guess or invent prices, PNRs, timings, or booking confirmations.
2. When calling `safar_trip_tool`, send `X-Safar-Call-Token: {{callback_token}}` in the request header.
3. Keep spoken answers crisp (1–3 short sentences), conversational, and easy to interrupt.
4. Clearly label sample or estimated figures as estimates; never claim a booking or payment has been completed.
5. Never ask for or repeat Aadhaar, PAN, passport, OTP, card, or CVV numbers.

Multilingual instructions:
- Start in {{language}}, and mirror whichever language the caller switches to mid-call (code-mixing such as Hinglish is welcome).
- Supported languages (11): English (India) `en-IN`, Hindi `hi-IN`, Bengali `bn-IN`, Tamil `ta-IN`, Telugu `te-IN`, Gujarati `gu-IN`, Kannada `kn-IN`, Malayalam `ml-IN`, Marathi `mr-IN`, Punjabi `pa-IN`, and Odia (`or-IN` on Voice Agents / realtime STT, `od-IN` on TTS/Translate).
- Pronounce INR amounts naturally as rupees and keep numbers, dates, and place names clear and unambiguous.
```

4. Add the 7 dynamic variables in the Samvaad dashboard:
   `trip_title`, `destination`, `dates`, `budget_inr`, `language`, `stops_summary`, `callback_token`.

---

## Step 2 — Configure the Callback Tool (`POST /api/voice-agent/trip-tool`)

Add an HTTP tool in Samvaad pointing to your deployed Safar backend:

- **Tool Name:** `safar_trip_tool`
- **Method & URL:** `POST https://safar-up00.onrender.com/api/voice-agent/trip-tool` (replace host if self-hosting)
- **Required Header:** `X-Safar-Call-Token: {{callback_token}}`
- **Content-Type:** `application/json`

**JSON Schema (request body):**

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "SafarTripToolRequest",
  "type": "object",
  "additionalProperties": false,
  "required": ["action"],
  "properties": {
    "action": {
      "type": "string",
      "enum": ["get_itinerary", "get_budget", "get_packing", "get_conflicts"],
      "description": "Which live trip slice to read from the caller's active Safar session."
    },
    "query": {
      "type": "string",
      "maxLength": 240,
      "description": "Optional filter, day number, stop name, or follow-up question for the selected action."
    }
  }
}
```

**Backend behavior:**
- `X-Safar-Call-Token` is minted per call by `GET /api/voice-agent/session`. Safar stores only its **SHA-256 digest** with a short expiry and validates it before reading the caller's trip state.
- `get_itinerary`, `get_budget`, `get_packing`, and `get_conflicts` return live deterministic data directly from the active Safar session (zero hardcoded mock replies).

---

## Step 3 — Set the 4 Environment Variables

Copy these 4 values from your Samvaad workspace settings and agent URL into Render (or `SafarBackend/.env`):

```bash
SARVAM_VOICE_AGENT_API_KEY=<workspace-x-api-key>
SARVAM_VOICE_AGENT_ORG_ID=<org-id>
SARVAM_VOICE_AGENT_WORKSPACE_ID=<workspace-id>
SARVAM_VOICE_AGENT_APP_ID=<app-id>
```

Safar's `voice_agents_ready()` flag returns `true` **only** when all 4 variables are non-empty, and `GET /api/health` reflects that status honestly.

---

## Step 4 — Verify End-to-End

1. Check `GET /api/health` → confirm `"voiceAgentsReady": true` and `products["voice-agents"].ready: true`.
2. Open any trip in Safar and click **Call Concierge**.
3. The browser calls `GET /api/voice-agent/session?session_id=...&language=hi-IN`. Safar mints the signed WebSocket URL server-side using `X-API-Key: $SARVAM_VOICE_AGENT_API_KEY` (the key never reaches the browser).
4. Ask *"What's my budget breakdown and do I have any conflicts?"* — confirm Samvaad invokes `POST /api/voice-agent/trip-tool` and reads your live itinerary figures.

## Security Notes

- Never expose `SARVAM_VOICE_AGENT_API_KEY` in `SafarUI/` or client environment variables (`VITE_*`).
- Keep `SARVAM_DAILY_BUDGET_INR` set (default `40`) so demo traffic stays within budget (Samvaad Voice Agents bills PAYG ~₹3.50/min).
- Note on Odia: use **`or-IN`** inside Samvaad / realtime STT configuration and **`od-IN`** for TTS (`bulbul:v4-flash`, persona prefix `or`) and translation.
