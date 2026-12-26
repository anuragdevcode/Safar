---
name: safar-travel-planner
description: Plan India and international trips in 11 languages (10 Indian languages + English), compute deterministic INR budgets and group splits, translate travel phrases, and summarize active Safar trips via Safar's remote HTTP MCP endpoint (/api/mcp).
---

# Safar Travel Planner (Indus Cowork Skill)

Use this skill whenever the user asks to estimate a trip budget, split group costs in INR, check supported Indian languages, translate a travel phrase, or summarize an existing Safar trip.

## Remote MCP Connection

- **Endpoint:** `POST https://<your-safar-host>/api/mcp`
  - Default live deployment: `https://safar-up00.onrender.com/api/mcp`
- **Protocol:** JSON-RPC 2.0 over HTTP (`Content-Type: application/json`)
- **Supported lifecycle methods:** `initialize`, `ping`, `tools/list`, `tools/call`
- **Auth:** Public read/estimate tools work without credentials. Private trip lookups via `get_trip_summary` require a matching session token/cookie so private trips are never exposed across users.

## Available MCP Tools

| Tool | Purpose | Key Arguments |
| --- | --- | --- |
| `list_supported_languages` | Lists all 11 supported languages (`en-IN` + 10 Indian languages) with scripts, native names, and Bulbul persona IDs. | *(none)* |
| `plan_trip_estimate` | Returns a deterministic INR budget breakdown (transit, stay, activities, food, 4% rounded buffer, per-person and group totals, overnight-bus night savings) and provenance metadata. | `destination_id` (e.g. `rishikesh`, `jaipur`, `landour`, `kasol`, `gokarna`, `udaipur`, `japan`), `days`, `travellers`, `transport_mode` (`train`/`bus`/`flight`/`cab`), `stay_style` (`hostel`/`guesthouse`/`camp`), optional `budget_per_person` |
| `split_group_budget` | Splits a trip total cleanly across travellers in INR (handling integer remainder distribution deterministically). | `total_inr` (or trip estimate fields), `travellers`, optional `contributions` |
| `translate_travel_phrase` | Translates a travel phrase into any of the 11 Sarvam languages (`mayura:v1` with `sarvam-translate:v1` fallback) and preserves numeric tokens. | `text`, `target_language` (BCP-47, e.g. `hi-IN`, `ta-IN`, `od-IN`), optional `source_language` (`auto` default) |
| `get_trip_summary` | Returns a structured summary (destination, dates, stops, budget, packing status, conflicts) for an authorized Safar trip session. | `session_id` (with matching session authorization) |

## Operating Rules (Follow Strictly)

1. **Deterministic math first:** Always call `plan_trip_estimate` and `split_group_budget` instead of doing mental arithmetic for INR totals, per-person shares, buffers, or overnight-bus night savings.
2. **Report provenance honestly:** If a tool marks a fare or rate as `estimate`, `sandbox`, or `open`, say so explicitly. Never claim a sample estimate is a confirmed live booking or invent PNRs, flight numbers, or ticket availability.
3. **Verify language codes:** Call `list_supported_languages` before claiming support. Use **`od-IN`** for translation/TTS/Document AI requests (Odia voice/realtime STT/dubbing endpoints use `or-IN` internally inside Safar).
4. **Preserve numbers when translating:** After calling `translate_travel_phrase`, verify that INR amounts, dates, and times match the original text.
5. **Respect privacy & scope:** Never ask users to paste Aadhaar, PAN, passport, CVV, or API keys. If `get_trip_summary` returns unauthorized or not found, explain that private trips require the owning session token and offer to run `plan_trip_estimate` instead.
6. **Booking safety:** Safar never executes payments or bookings automatically. Present estimates and checklists as proposals for the traveler to review.

## Example Workflows

### 1. Weekend group trip in Hindi
1. Call `plan_trip_estimate` with `destination_id: "rishikesh"`, `days: 3`, `travellers: 4`, `transport_mode: "bus"`, `stay_style: "hostel"`.
2. Call `split_group_budget` with the returned `groupTotal` and `travellers: 4`.
3. Note explicitly that the overnight bus (`22:30 -> 04:45`) reduces hotel nights from `2` to `1`.
4. Call `translate_travel_phrase` (`target_language: "hi-IN"`) for any traveler-ready summary phrase requested in Hindi.

### 2. Regional-language phrase card (Odia / Tamil / Bengali)
1. Call `list_supported_languages` to confirm the exact BCP-47 code (e.g., `od-IN` for Odia).
2. Call `translate_travel_phrase` with `source_language: "auto"` and the target BCP-47 code.
3. Reply with both the translated native script and the original English reference, preserving all INR amounts and times.

### 3. Existing trip briefing
1. Call `get_trip_summary` with the user's authorized `session_id`.
2. Highlight budget variance, unresolved schedule conflicts, and unchecked packing items.
3. If the session isn't authorized, gracefully fall back to `plan_trip_estimate` with the parameters the user shares.

## Error Handling

- If `/api/mcp` is waking from a free-tier cold start (~20–30s), retry once before reporting unavailability.
- On JSON-RPC error or `503` (e.g., Sarvam credits exhausted / rate limited), surface the exact tool message rather than inventing an answer.
