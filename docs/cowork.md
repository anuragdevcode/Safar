# Safar + Sarvam Cowork Integration

Safar integrates with **Sarvam Cowork** in two complementary ways:

1. **Indus Cowork Custom Remote MCP Connector** — Attach Safar's live `/api/mcp` endpoint in [`indus.sarvam.ai`](https://indus.sarvam.ai) with [`cowork/SKILL.md`](../cowork/SKILL.md).
2. **Backend Managed Agents Loop** — `POST /api/cowork/brief` calls Sarvam Managed Agents (`https://chat.sarvamclaw.sarvam.ai`) with a real `requires_action` tool-calling loop against Safar's deterministic trip math and SQLite state.

---

## 1. Attach Safar as a Remote HTTP MCP Connector in Indus Cowork

1. **Verify your MCP endpoint is reachable** (default live deployment or your own URL):

   ```bash
   curl -sS -X POST https://safar-up00.onrender.com/api/mcp \
     -H "Content-Type: application/json" \
     -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"indus-cowork","version":"1.0"}}}'
   ```

   Then list available tools:

   ```bash
   curl -sS -X POST https://safar-up00.onrender.com/api/mcp \
     -H "Content-Type: application/json" \
     -d '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}'
   ```

   Expected tools:
   - `list_supported_languages`
   - `plan_trip_estimate`
   - `split_group_budget`
   - `translate_travel_phrase`
   - `get_trip_summary`

2. **Add the connector in `indus.sarvam.ai`:**
   - Open **Indus Cowork** → **Connectors** → **Add Custom Connector** (Remote HTTP MCP).
   - **Name:** `Safar Travel Planner`
   - **Endpoint URL:** `https://safar-up00.onrender.com/api/mcp` (or `https://<your-host>/api/mcp`).
   - **Transport:** Streamable HTTP / JSON-RPC 2.0 POST.
   - **Auth:** None required for public estimation, language list, and translation tools. Private trip reads (`get_trip_summary`) enforce session ownership so private data cannot leak across users.

3. **Attach the skill file:**
   - Upload or paste [`cowork/SKILL.md`](../cowork/SKILL.md) into your Cowork Agent / Workspace instructions so Cowork follows Safar's deterministic math, provenance honesty, and 11-language rules.

4. **Test prompt:**
   > "Use Safar to estimate a 3-day Rishikesh trip for 4 friends by overnight bus staying in a hostel, split the total in INR, and translate a short Hindi WhatsApp invite."

---

## 2. How Safar's Backend Managed Agents Loop Works

When a traveler clicks **Cowork Group Trip Brief** (calling `POST /api/cowork/brief`), Safar runs a stateful multi-step loop against Sarvam's Managed Agents API using the existing `SARVAM_API_KEY` — no extra key required:

- **Base URL:** `SARVAM_MANAGED_AGENTS_URL` (default: `https://chat.sarvamclaw.sarvam.ai`)
- **Headers:**
  - `Authorization: Bearer $SARVAM_API_KEY`
  - `X-Panja-Origin: managed_agents`
  - `Content-Type: application/json`

### Step-by-Step Execution

1. **Agent resolution / auto-deploy:** Uses `SARVAM_COWORK_AGENT_ID` if configured; otherwise computes a content-hashed agent name (`safar-trip-cowork-<sha8>`) and ensures it is created, versioned, and deployed via `/v2/agents`, `/versions`, and `/deploy`.
2. **Conversation lifecycle:** Opens a fresh conversation via `POST /v1/conversations` and sends the trip brief prompt to `POST /v1/responses`.
3. **`requires_action` tool-callback loop:** When the agent pauses with `status: "requires_action"`, Safar executes the requested local tool against the authorized session and posts results back to `/tool-results` with an `Idempotency-Key` header:
   - `get_trip_state` — live destination, dates, itinerary stops, budget target, and provenance
   - `compute_split_bill` — exact integer INR per-person and group share calculation
   - `check_packing_and_conflicts` — schedule overlaps, tight transfers, and unchecked packing items
4. **Deterministic numeric verifier:** Runs `verify_numbers_against_trip()` over the generated brief and WhatsApp draft so any invented INR figure not grounded in deterministic trip math is caught and surfaced honestly.
5. **Cleanup & fallback:** Always deletes the temporary conversation (`DELETE /v1/conversations/{id}`) inside a `finally` block. If Managed Agents is unreachable or times out, Safar transparently falls back to `sarvam-105b`, sets `used_fallback: true`, and records the fallback event in `/api/sarvam/trace`.

---

## Optional Environment Variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `SARVAM_API_KEY` | *(required for live calls)* | Reused for Managed Agents (`Authorization: Bearer`) |
| `SARVAM_MANAGED_AGENTS_URL` | `https://chat.sarvamclaw.sarvam.ai` | Managed Agents API base URL |
| `SARVAM_COWORK_AGENT_ID` | `""` *(auto-deploy by hash)* | Optional pre-deployed agent ID to reuse directly |
| `SARVAM_DAILY_BUDGET_INR` | `40` | Shared SQLite daily spend cap protecting live credits |
