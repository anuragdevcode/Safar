<div align="center">

# SAFɅR

**Stop procrastinating on the trips you save — voice-plan, budget, and organize them in 10 Indian languages (+ English).**

[![CI](https://github.com/anuragdevcode/Safar/actions/workflows/ci.yml/badge.svg)](https://github.com/anuragdevcode/Safar/actions/workflows/ci.yml)
[![Live Demo](https://img.shields.io/badge/Live_Demo-safar--up00.onrender.com-191814?style=flat-square)](https://safar-up00.onrender.com)
[![Sarvam AI](https://img.shields.io/badge/Sarvam_AI-11%2F11_Wired-FED415?style=flat-square)](docs/report-card.md)
[![Languages](https://img.shields.io/badge/Languages-10%2B1_Indian-009688?style=flat-square)](#10-indian-languages--english)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](LICENSE)

[**Try Live (No Login)**](https://safar-up00.onrender.com) · [**Report Card**](docs/report-card.md) · [**Cowork MCP**](docs/cowork.md) · [**Voice Agents Setup**](docs/voice-agents.md) · [**Demo Script**](DEMO_SCRIPT.md)

<img src="docs/screenshots/01-arrival-demo.png" alt="Safar arrival screen — Stop saving reels. Go. with Try Live Demo (No Login) and Sarvam AI 10/11 ready strip" width="100%" />

</div>

> **Demo video link:** _Not yet recorded — see the 2-minute beat-by-beat storyboard in [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md)._
>
> **Zero login required.** Open [`safar-up00.onrender.com`](https://safar-up00.onrender.com) and click **Try Live Demo (No Login)** to enter an isolated guest sandbox protected by a SQLite-backed daily ₹ spend cap. Render Free tier wakes from idle in ~20–30 s. **Zero OpenAI, Anthropic, or Gemini fallback anywhere** — all AI features run on Sarvam AI.

---

## Try It in 60 Seconds (Zero Login)

1. **Launch the guest sandbox:** Open [`safar-up00.onrender.com`](https://safar-up00.onrender.com) and tap **Try Live Demo (No Login)** — works responsively on phones and laptops with no signup wall.
2. **Speak or type in Hindi, Odia, Tamil, or English:** Tap the compass mic for hands-free streaming voice (`saaras:v4` + barge-in + 3-layer speaker echo guard), use the **Dictate** mic for trip-vocabulary cleanup, or drop a travel photo (`gemma4` vision).
3. **Open "Who checked this":** Inspect live readiness across all 11 Sarvam products (`10/11` live with `SARVAM_API_KEY`; Samvaad honestly shows awaiting dashboard IDs) and the 4-step Dual-Brain Voice Waterfall.
4. **Import a ticket PDF or open Journal → Cowork Brief:** Parse bookings with Document AI (`sarvam-vision-v1`, PII-scrubbed before LLM), translate plans (`mayura:v1`), explore **Story Studio** (consented voice cloning + capped dubbing), or generate a tool-calling **Cowork Group Trip Brief** with split INR math.

---

## Screenshots

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/01-arrival-demo.png" alt="Safar arrival landing screen with Try Live Demo button" width="100%" /><br />
      <sub><b>1. Arrival (No Login):</b> "Stop saving reels. Go." hero, 11-product status strip, and 11-language switcher.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/02-workspace-guest.png" alt="Safar guest sandbox workspace with compass voice UI" width="100%" /><br />
      <sub><b>2. Guest Workspace:</b> Compass voice trigger, Dictate / Photo / Ticket / Link compose bar, and Cowork Brief.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/03-sarvam-drawer.png" alt="Who checked this live transparency drawer" width="100%" /><br />
      <sub><b>3. "Who checked this" Drawer:</b> Live <code>10/11</code> Sarvam badges, endpoints, and 4-step Dual-Brain Voice Waterfall.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/04-mobile-hindi.png" alt="Safar mobile responsive UI in Hindi" width="100%" /><br />
      <sub><b>4. Mobile Responsive (Hindi):</b> Full mobile UI in हिन्दी (<i>"सिर्फ़ रील सेव न करें। निकल पड़ें।"</i>) — no desktop-only lock.</sub>
    </td>
  </tr>
  <tr>
    <td colspan="2" align="center">
      <img src="docs/screenshots/05-journal-studio.png" alt="Rishikesh journal with Cowork Brief INR split and Leaflet route map" width="100%" /><br />
      <sub><b>5. Journal &amp; Cowork Brief:</b> Tool calls (<code>get_trip_state</code>, <code>compute_split_bill</code>, <code>check_packing_and_conflicts</code>), deterministic INR split (<code>₹4,610</code>/person · <code>₹9,220</code> group), packing privacy note, and Leaflet route map.</sub>
    </td>
  </tr>
</table>

---

## Architecture

Safar pairs a **Dual-Brain Voice Waterfall** with a deterministic Python backend and a **21-action** Zod-validated UI contract shared by both clicks and AI turns. Live turns execute in `safar.agent.orchestrator.Agent` (the standalone `AgentHarness` loop in `agent_loop.py` is unit-tested separately and does not run live turns).

```mermaid
flowchart LR
    subgraph Client["SafarUI (React 19 + Vite + Mobile/Desktop)"]
        UI["Views, Story Studio, Cowork Brief"]
        VHClient["pcm-worklet + 3-Layer Echo Guard"]
        Contract["Zod Event Dispatcher -> 21-Action Registry"]
        Store["Zustand Store (8 slices)"]
        UI --> Contract --> Store --> UI
        VHClient <-->|"Binary Int16 PCM + JSON"| VoiceWS
    end

    subgraph Backend["SafarBackend (FastAPI, Python 3.13, 1 worker)"]
        VoiceWS["WS /ws/voice · Dual-Brain Harness"]
        Agent["orchestrator.Agent + 13 FastMCP Tools"]
        Extras["sarvam_extras.py · sarvam_products.py"]
        MCP["POST /api/mcp (5 JSON-RPC tools)"]
        Guard["SQLite: Spend Guard + Guest Sandbox + Owners"]
        VoiceWS -->|"JobManager (async)"| Agent
        Agent --> Guard
        Extras --> Guard
        MCP --> Guard
    end

    subgraph Sarvam["All 11 Sarvam AI Products (0 External LLMs)"]
        Core["105B · Token Factory · Prism · Saaras · Bulbul · Mayura"]
        Ext["Dictate · Doc AI · Content Studio · Cowork · Samvaad*"]
    end

    subgraph Data["Open & Optional Travel Data"]
        Open["Open-Meteo · OSRM · Wikipedia / Wikimedia"]
        Opt["Optional: SerpApi · Duffel · LiteAPI · Unsplash"]
    end

    UI <-->|"REST /api/* + WS /ws/safar"| Agent
    UI <-->|"REST /api/*"| Extras
    VoiceWS <--> Core
    Agent <--> Core
    Extras <--> Core
    Extras <--> Ext
    Agent --> Open
    Agent -.-> Opt
```

---

## All 11 Sarvam Products Matrix

**10 / 11 verified live** with `SARVAM_API_KEY` (**9 / 9** callable probe calls returned HTTP `200`/`201` for **₹0.630** total in [`evals/results/live.json`](evals/results/live.json), plus Saaras realtime WS running the core voice loop). **Samvaad Voice Agents** is the only product requiring 4 separate dashboard env vars ([`docs/voice-agents.md`](docs/voice-agents.md)). Zero OpenAI, Anthropic, or Gemini fallback anywhere.

| # | Product | Tier | Model / Endpoint | Primary File(s) | Without it | Status |
| :---: | --- | :---: | --- | --- | --- | :---: |
| 1 | **Sarvam 105B** | core | `sarvam-105b-conversations` / `sarvam-105b` · `POST /v2/chat/completions` | [`voice_harness/fast_llm.py`](SafarBackend/safar/voice_harness/fast_llm.py), [`agent/language.py`](SafarBackend/safar/agent/language.py), [`sarvam_products.py`](SafarBackend/safar/sarvam_products.py) | Regex/alias EN/HI/Hinglish parser only; no free-form narration or backchannels | `LIVE · 200 (312 ms)` |
| 2 | **Token Factory** | core | `gemma4` · `POST /v2/chat/completions` | [`sarvam_extras.py`](SafarBackend/safar/sarvam_extras.py) | Travel photo upload falls back to filename matching only | `LIVE · 200 (128 ms)` |
| 3 | **Sarvam Prism** | core | `sarvam-prism` · `POST /v2/systemone` | [`voice_harness/router.py`](SafarBackend/safar/voice_harness/router.py), [`sarvam_products.py`](SafarBackend/safar/sarvam_products.py) | No calibrated turn gate or spoken voice-clone consent verification | `LIVE · 200 (86 ms)` |
| 4 | **Saaras STT** | core | `saaras:v4` · `WSS /speech-to-text/ws` + batch | [`voice_harness/asr.py`](SafarBackend/safar/voice_harness/asr.py), [`sarvam_products.py`](SafarBackend/safar/sarvam_products.py) | Energy-only mock VAD (`VOICE_MOCK_MODE=true`); no multilingual speech input | `LIVE · Core WS` |
| 5 | **Bulbul TTS** | core | `bulbul:v4-flash` · `WSS/POST /text-to-speech` | [`voice_harness/tts.py`](SafarBackend/safar/voice_harness/tts.py), [`sarvam_extras.py`](SafarBackend/safar/sarvam_extras.py) | Harmonic tone placeholder; no native-persona replies or journal audio recap | `LIVE · 200 (474 ms)` |
| 6 | **Mayura / Translate** | core | `mayura:v1` (+ `sarvam-translate:v1` fallback) · `POST /translate` | [`sarvam_extras.py`](SafarBackend/safar/sarvam_extras.py), [`mcp_server.py`](SafarBackend/safar/mcp_server.py) | Honest `503` notice; no cross-script journal or MCP phrase translation | `LIVE · 200 (672 ms)` |
| 7 | **Dictate** | ext | `dictate-v1` · `POST /v2/dictate` (vocab + style rules) | [`sarvam_products.py`](SafarBackend/safar/sarvam_products.py) | No structured voice note cleanup with destination/trip vocabulary | `LIVE · 200 (386 ms)` |
| 8 | **Document AI** | ext | `sarvam-vision-v1` · `POST /doc-ai/v1/job/{extract,parse}` | [`sarvam_products.py`](SafarBackend/safar/sarvam_products.py) | Travelers must type ticket/hotel PDF details manually | `LIVE · 201 (1743 ms)` |
| 9 | **Content Studio** | ext | `instant-voice-clone` · `POST /voices/{create,clone}` & `/dubbing/jobs` | [`sarvam_products.py`](SafarBackend/safar/sarvam_products.py), [`TravelStoryStudio.tsx`](SafarUI/src/components/TravelStoryStudio.tsx) | No consented custom-voice narration or ≤30 s reel dubbing | `LIVE · 200 (141 ms)`¹ |
| 10 | **Cowork** | ext | Managed Agents `chat.sarvamclaw.sarvam.ai` + `POST /api/mcp` | [`sarvam_products.py`](SafarBackend/safar/sarvam_products.py), [`mcp_server.py`](SafarBackend/safar/mcp_server.py), [`BriefMarkdown.tsx`](SafarUI/src/components/BriefMarkdown.tsx) | Group trip brief falls back to `sarvam-105b` (flagged `used_fallback: true`) | `LIVE · 200 (1279 ms)`² |
| 11 | **Voice Agents (Samvaad)** | ext | `GET apps.sarvam.ai/api/app-runtime/.../url` + `/api/voice-agent/trip-tool` | [`sarvam_products.py`](SafarBackend/safar/sarvam_products.py), [`docs/voice-agents.md`](docs/voice-agents.md) | Concierge Call button stays disabled; built-in `/ws/voice` stays live | `Needs 4 env vars` |

<sub>¹ Probe verified `GET /voices` (HTTP `200`, `141 ms`, ₹0.000). Dubbing (`POST /dubbing/jobs`) is wired in-app with a ≤30 s cap and explicit confirmation, and was skipped during the probe to conserve credits (₹40/min per target language).<br />² Full live Managed Agents loop also verified end-to-end on `sarvam-105b`: `POST /v2/agents` `201` → `/versions` `201` → `/deploy` `200` → `POST /v1/conversations` `201` → `POST /v1/responses` `202` → `POST /tool-results` `202` (`get_trip_state`, `compute_split_bill`, `check_packing_and_conflicts`) → `GET .../responses/{id}` `200` → `DELETE /v1/conversations/{id}` `204` (`used_fallback: false`, `numeric_check: 15/15 passed`, `7,407 ms`). Rendered safely via zero-dependency JSX in [`BriefMarkdown.tsx`](SafarUI/src/components/BriefMarkdown.tsx) (zero `dangerouslySetInnerHTML`).</sub>

> **Odia `od-IN` / `or-IN` API split (handled cleanly across all 6 mappers):** [`safar/languages.py`](SafarBackend/safar/languages.py) keeps **`od-IN`** for Bulbul TTS, Mayura / Sarvam Translate, and Document AI, and automatically maps **`or-IN`** for Saaras realtime WS, Dictate v1, Content Studio Dubbing, and Samvaad Voice Agents — verified in [`docs/report-card.md`](docs/report-card.md).

---

## 10 Indian Languages (+ English)

All **11 languages** share one parity-checked registry across [`languages.py`](SafarBackend/safar/languages.py), `models.py`, and [`languages.ts`](SafarUI/src/constants/languages.ts). Translation uses **`mayura:v1`** with automatic fallback to **`sarvam-translate:v1`**, and **`same_numbers()`** normalizes Indic and fullwidth digits to verify that INR amounts, dates, and times survive translation intact.

| Code | Language | Native | Script | Bulbul Speaker | Script Detect | UI `i18n.ts` | Voice Ack | API Notes |
| --- | --- | --- | --- | --- | :---: | :---: | :---: | --- |
| `hi-IN` | Hindi | हिन्दी | Devanagari | `roopa_hi_companion` | Yes | Yes | Yes | Default Devanagari + Hinglish (`simran_enhi_companion`) |
| `bn-IN` | Bengali | বাংলা | Bengali | `roopa_bn_conversational` | Yes | Yes | Yes | `mayura:v1` + `sarvam-translate:v1` |
| `ta-IN` | Tamil | தமிழ் | Tamil | `nila_ta_customer` | Yes | Yes | Yes | `mayura:v1` + `sarvam-translate:v1` |
| `te-IN` | Telugu | తెలుగు | Telugu | `sravani_te_companion` | Yes | Yes | Yes | `mayura:v1` + `sarvam-translate:v1` |
| `gu-IN` | Gujarati | ગુજરાતી | Gujarati | `pooja_gu_conversational` | Yes | Yes | Yes | `mayura:v1` + `sarvam-translate:v1` |
| `kn-IN` | Kannada | ಕನ್ನಡ | Kannada | `chaitra_kn_conversation` | Yes | Yes | Yes | `mayura:v1` + `sarvam-translate:v1` |
| `ml-IN` | Malayalam | മലയാളം | Malayalam | `anagha_ml_companion` | Yes | Yes | Yes | `mayura:v1` + `sarvam-translate:v1` |
| `mr-IN` | Marathi | मराठी | Devanagari | `ishita_mr_conversational` | Yes | Yes | Yes | Marathi markers + preferred fallback |
| `pa-IN` | Punjabi | ਪੰਜਾਬੀ | Gurmukhi | `harpreet_pa_narration` | Yes | Yes | Yes | `mayura:v1` + `sarvam-translate:v1` |
| `od-IN` | Odia | ଓଡ଼ିଆ | Odia | `rashmita_or_companion` | Yes | Yes | Yes | `od-IN` (TTS/Translate/Doc AI) · `or-IN` (WS/Dictate/Dub/Samvaad) |
| `en-IN` | English (India) | English | Latin | `aparna_en_companion` | Yes | Yes | Yes | Latin script default |

<sub>Note: Localized UI strings (`SafarUI/src/constants/i18n.ts`) and voice delegation acks (`voice_harness/settings.py`) exist for all 11 languages; native-speaker proofreading is still pending for regional strings.</sub>

---

## Verified Report Card & Costs

Every metric below is reproducible from committed tests, CI workflows, and eval outputs — zero inflated projections. Full matrix in [`docs/report-card.md`](docs/report-card.md).

| Suite | Command / Source | Result |
| --- | --- | --- |
| **Backend tests** | `cd SafarBackend && pytest -q` (incl. `ui_contract.ts`) | **126 passed, 0 failed, 0 skipped** |
| **Backend lint** | `cd SafarBackend && ruff check .` | **0 errors** |
| **Frontend types & tests** | `cd SafarUI && npx tsc --noEmit && npm test` | **0 TS errors · 15 passed, 0 failed** |
| **Frontend build** | `cd SafarUI && npm run build` | **0 >500 kB warnings** (main `index` `300.16 kB` / `74.78 kB` gz · lazy `JournalDocument` `54.93 kB`) |
| **Offline evals** | `PYTHONPATH=SafarBackend python evals/run_offline_evals.py --strict-11` | **7 / 7 PASS** (11/11 wired, 21 actions, 6/6 overnight-bus cases, 0 external LLMs) |
| **Live Sarvam probe** | `evals/results/live.json` (`evals/probe_live.py`) | **9 passed, 0 failed, 1 skipped** (**₹0.630** / ₹3.00 ceiling) |

### Honest Limits & Costs

- **Render Free-tier cold start:** First visit after idle takes ~20–30 s to wake (surfaced clearly with a cold-start message).
- **Estimates vs live bookings:** Fares and stays are curated/partner estimates (including deterministic overnight-bus night savings, e.g., Rishikesh 3-day bus charges 1 night vs 2) unless optional live travel keys are set. Approval issues only a single-use `SAMPLE-...` preview — zero payments or real bookings execute.
- **Samvaad Voice Agents:** Requires 4 separate workspace credentials from `apps.sarvam.ai`; honestly marked unconfigured until set ([`docs/voice-agents.md`](docs/voice-agents.md)).
- **Content Studio Dubbing cost:** ₹40/min per target language; capped at ≤30 s in-app with explicit cost confirmation, and skipped during automated probes.
- **Cowork fallback:** Full Managed Agents tool loop is live-verified on `sarvam-105b` (`used_fallback: false`, `numeric_check: 15/15 passed` with non-currency unit guard for e.g. `10,000 mAh`), and falls back transparently to `sarvam-105b` (flagged via `used_fallback: true` and `/api/sarvam/trace`) if Managed Agents is unreachable or times out.
- **Regional UI review:** Non-English UI strings (`i18n.ts`) and delegation acks await native-speaker review.
- **Single-worker state:** Uvicorn runs `--workers 1` for consistent turn cancellation; daily ₹ spend guard, guest quotas, and resource ownership persist in SQLite (`safar/spend_guard.py`).

---

## Quickstart (4 Commands, Offline-Ready)

Works completely offline with zero API keys (`SAFAR_ENABLE_SARVAM=false`).

```bash
# 1. Clone and enter the repo
git clone https://github.com/anuragdevcode/Safar.git && cd Safar

# 2. Install backend dependencies & run API (Python 3.12/3.13)
python3 -m venv .venv && . .venv/bin/activate && pip install -r SafarBackend/requirements-dev.txt

# 3. Install & build the React 19 UI (Node 22+)
(cd SafarUI && npm ci && npm run build)

# 4. Launch Safar (serves built UI + API + WS at http://127.0.0.1:8000)
SAFAR_ENABLE_SARVAM=false SAFAR_LIVE_RESEARCH=false VOICE_MOCK_MODE=true \
  PYTHONPATH=SafarBackend uvicorn safar.main:app --host 127.0.0.1 --port 8000
```

> Verify evals anytime: `PYTHONPATH=SafarBackend python evals/run_offline_evals.py --check`.

### Key Environment Variables

Full template in [`SafarBackend/.env.example`](SafarBackend/.env.example).

| Variable | Default | Purpose |
| --- | --- | --- |
| `SARVAM_API_KEY` | *(required for live AI)* | Reused across 10/11 products (`api-subscription-key` & Cowork `Bearer`) |
| `SAFAR_ENABLE_SARVAM` | `true` | Set `false` for zero-credit offline mode |
| `SARVAM_LLM_MODEL` / `SARVAM_VISION_MODEL` | `sarvam-105b-conversations` / `gemma4` | Chat/voice brain & Token Factory vision |
| `SARVAM_STT_MODEL` / `SARVAM_TTS_MODEL` | `saaras:v4` / `bulbul:v4-flash` | Streaming ASR & TTS (uses persona IDs) |
| `SARVAM_DICTATE_MODEL` / `SARVAM_DOC_AI_MODEL` | `dictate-v1` / `sarvam-vision-v1` | Voice cleanup & ticket/PDF extraction |
| `SARVAM_MANAGED_AGENTS_URL` / `SARVAM_COWORK_AGENT_ID` | `https://chat.sarvamclaw.sarvam.ai` / auto | Managed Agents loop (auto-deploys by SHA hash if blank) |
| `SARVAM_VOICE_AGENT_{API_KEY,ORG_ID,WORKSPACE_ID,APP_ID}` | *(unset)* | Optional 4 workspace credentials for Samvaad Voice Agents |
| `SARVAM_DAILY_BUDGET_INR` / `GUEST_DAILY_LIMIT` | `40.0` / `30` | SQLite-persisted daily ₹ spend cap & guest sandbox quota |
| `AUTH_REQUIRED` / `DEMO_GUEST_ENABLED` | `true` / `true` | Invite-only login + one-click isolated guest demo sandbox |
| `SAFAR_LIVE_RESEARCH` | `true` | Zero-key Open-Meteo, OSRM, Wikipedia/Wikimedia, OSM Overpass |
| `SERPAPI_API_KEY` / `DUFFEL_API_KEY` / `LITEAPI_API_KEY` | *(unset)* | Optional live/sandbox flights & hotels (strictly server-side) |
| `DATABASE_URL` | local SQLite | Optional PostgreSQL DSN for multi-session persistence |

---

## Indus Cowork MCP · Samvaad · Render Deploy

- **Indus Cowork Remote MCP (`POST /api/mcp`):** Attach `https://safar-up00.onrender.com/api/mcp` in `indus.sarvam.ai` alongside [`cowork/SKILL.md`](cowork/SKILL.md). Exposes 5 JSON-RPC 2.0 tools: `list_supported_languages`, `plan_trip_estimate`, `split_group_budget`, `translate_travel_phrase`, and `get_trip_summary` (auth-scoped). Full guide in [`docs/cowork.md`](docs/cowork.md).

  ```bash
  curl -sS -X POST https://safar-up00.onrender.com/api/mcp \
    -H "Content-Type: application/json" \
    -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
  ```

- **Internal FastMCP Server:** [`SafarBackend/safar/agent/research.py`](SafarBackend/safar/agent/research.py) exposes **12** read-only travel research tools (destination resolution, places, activities, hotels, flights, trains, buses, transport, weather, routing, playlist, and service pool).
- **Samvaad Voice Agents:** Copy the system prompt and `safar_trip_tool` webhook schema (`POST /api/voice-agent/trip-tool`) from [`docs/voice-agents.md`](docs/voice-agents.md), then set the 4 `SARVAM_VOICE_AGENT_*` vars.
- **Render Docker Deploy:** Single-service multi-stage build ([`Dockerfile`](Dockerfile), Node 22 SPA builder + Python 3.13 slim non-root runtime) wired via [`render.yaml`](render.yaml) with `/api/health` checks and `--workers 1 --ws-max-size 131072`.

---

## Security & Privacy

- **Isolated Guest Sandbox:** One-click demo sessions (`POST /api/auth/guest`) isolate state per guest under `GUEST_DAILY_LIMIT` (default `30`/day) with zero cross-user data leakage.
- **PII Scrubbing Before LLM:** `scrub_pii()` / `scrub_pii_recursive()` in [`sarvam_products.py`](SafarBackend/safar/sarvam_products.py) redact Aadhaar, PAN, passport numbers, Luhn-valid cards, and OTP/CVV/PIN values before Document AI output touches any model. Uploaded inspiration photos are analyzed in-memory and never written to disk.
- **Spoken Consent Gate for Voice Cloning:** Instant voice cloning requires a **Saaras + Sarvam Prism** spoken consent verification (`PRISM_CONSENT_THRESHOLD = 0.70`) issuing an ephemeral HMAC permit before `/voices/clone` runs.
- **Persistent Ownership & Spend Guard:** SQLite tables (`daily_spend`, `guest_daily_usage`, `resource_owners` in [`spend_guard.py`](SafarBackend/safar/spend_guard.py)) enforce per-owner trip isolation and daily ₹ budget caps (`SARVAM_DAILY_BUDGET_INR`).
- **Session, Origin & Secret Hygiene:** `HttpOnly` + `SameSite=Strict` cookies (`auth/router.py`), per-call SHA-256 hashed Samvaad callback tokens (900 s TTL), invite-only `scrypt` password auth (public signup disabled), and automated key-pattern scanning in [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

---

## Further Docs & License

- [`docs/report-card.md`](docs/report-card.md) — Deterministic offline & live Sarvam evaluation report card
- [`docs/cowork.md`](docs/cowork.md) · [`cowork/SKILL.md`](cowork/SKILL.md) — Indus Cowork MCP connector & Managed Agents loop
- [`docs/voice-agents.md`](docs/voice-agents.md) — 2-minute Samvaad Voice Agents setup guide
- [`SafarBackend/AGENT_ARCHITECTURE.md`](SafarBackend/AGENT_ARCHITECTURE.md) — DB-authoritative agent harness architecture
- [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md) — 2-minute demo video storyboard
- **License:** [MIT](LICENSE) © 2026 Anurag Kumar Singh
