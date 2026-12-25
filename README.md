<div align="center">

# SAFɅR

**Travel that plans itself.**

A voice-first, AI-native travel planning workspace pairing a React 19 spatial UI with a FastAPI, FastMCP, and Sarvam AI backend — where both human clicks and AI turns drive the exact same validated event contract.

![Python](https://img.shields.io/badge/Python-3.13+-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.168-009688?style=flat-square&logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-5.8-3178C6?style=flat-square&logo=typescript&logoColor=white)
![Vite](https://img.shields.io/badge/Vite-6-646CFF?style=flat-square&logo=vite&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind-4-06B6D4?style=flat-square&logo=tailwindcss&logoColor=white)
![Sarvam AI](https://img.shields.io/badge/Sarvam_AI-Saaras_v4_·_Prism_·_105B_·_Bulbul_v4_Flash-FED415?style=flat-square)
![Languages](https://img.shields.io/badge/Indian_Languages-10_%2B_English-009688?style=flat-square)
![MCP](https://img.shields.io/badge/FastMCP-stdio_%26_in--process-191814?style=flat-square)

</div>

---

## Supported Indian Languages (10 / 10 + English)

Safar supports **all 10 Indian languages enabled by Sarvam AI** (plus Indian English — **11 languages total**) end-to-end across **Speech-to-Text (`saaras:v4`)**, **LLM understanding & native-script replies (`sarvam-105b-conversations`)**, and **Text-to-Speech (`bulbul:v4-flash`)** with native per-language personas and automatic script detection:

| # | Language | Native Script | Code | Verified `bulbul:v4-flash` Voice | ASR (`saaras:v4`) | LLM (`sarvam-105b`) | TTS (`bulbul:v4-flash`) |
| :---: | --- | --- | :---: | --- | :---: | :---: | :---: |
| 1 | **Hindi** | हिन्दी | `hi-IN` | `simran_hi_conversation` | Yes (auto-detect + Hinglish) | Yes | Yes |
| 2 | **Bengali** | বাংলা | `bn-IN` | `arnab_bn_conversation` | Yes | Yes | Yes |
| 3 | **Tamil** | தமிழ் | `ta-IN` | `nila_ta_customer` | Yes | Yes | Yes |
| 4 | **Telugu** | తెలుగు | `te-IN` | `kavitha_te_conversation` | Yes | Yes | Yes |
| 5 | **Gujarati** | ગુજરાતી | `gu-IN` | `pooja_gu_customer` | Yes | Yes | Yes |
| 6 | **Kannada** | ಕನ್ನಡ | `kn-IN` | `chaitra_kn_conversation` | Yes | Yes | Yes |
| 7 | **Malayalam** | മലയാളം | `ml-IN` | `anagha_ml_companion` | Yes | Yes | Yes |
| 8 | **Marathi** | मराठी | `mr-IN` | `ishita_mr_conversational` | Yes | Yes | Yes |
| 9 | **Punjabi** | ਪੰਜਾਬੀ | `pa-IN` | `anand_pa_conversation` | Yes | Yes | Yes |
| 10 | **Odia** | ଓଡ଼ିଆ | `od-IN` | `ipsita_or_customer` | Yes | Yes | Yes |
| + | **English (India)** | English | `en-IN` | `simran_en_customer` | Yes | Yes | Yes |

> Switch languages anytime via the **Profile drawer** or directly inside the live **VoiceControls** pill (`set_language` over `/ws/voice`), or simply speak in any of the 10 Indian languages — Safar auto-detects the script and switches to that language's native `bulbul:v4-flash` persona. Note: Odia uses BCP-47 code `od-IN` with Sarvam `_or_` voice IDs. Inspect the live registry via `GET /api/languages`.

---

## Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Architecture](#architecture)
  - [System Overview](#system-overview)
  - [Turn Lifecycle & Streaming](#turn-lifecycle--streaming)
  - [Design Principles & Safety Guarantees](#design-principles--safety-guarantees)
- [Frontend Architecture (`SafarUI`)](#frontend-architecture-safarui)
- [Backend Architecture (`SafarBackend`)](#backend-architecture-safarbackend)
- [Voice Pipeline](#voice-pipeline)
- [MCP Travel Tools](#mcp-travel-tools)
- [Catalog Coverage](#catalog-coverage)
- [Data Storage & Session Model](#data-storage--session-model)
- [API & WebSocket Reference](#api--websocket-reference)
- [Getting Started](#getting-started)
- [Try a Journey](#try-a-journey)
- [Project Structure](#project-structure)
- [Testing & Verification](#testing--verification)
- [Limitations & Production Checklist](#limitations--production-checklist)
- [Further Documentation](#further-documentation)

---

## Overview

**Safar** turns natural speech or text in **all 10 Indian languages** (Hindi, Bengali, Tamil, Telugu, Gujarati, Kannada, Malayalam, Marathi, Punjabi, Odia) plus **English & Hinglish** into an interactive, editable travel workspace. Say *"Plan a trip to Rishikesh from Delhi for four friends in February"* and Safar progressively researches transport, stays, activities, weather, and road routes — updating a live Leaflet map, INR budget breakdown, transit tickets, day-by-day schedule, and keepsake travel journal in real time.

Instead of letting an LLM mutate UI state directly or invent prices, Safar enforces a strict split:

- The **language model** only proposes a bounded, Pydantic-validated `Decision` (trip field patches, task, and catalog activity IDs) and streams plain-text narration.
- **Python** independently executes FastMCP research tools, recalculates every INR figure and itinerary time slot deterministically, and emits allowlisted `AgentEvent` envelopes.
- The **browser** validates every incoming event with Zod, deduplicates and rejects stale/cancelled turns, and routes mutations through an allowlisted **18-action UI Action Registry** into a single **8-slice Zustand store**.

---

## Key Features

| Area | What It Does |
| --- | --- |
| **Dual-Brain Voice Harness** | Pressing the compass or mic launches a low-latency full-stack voice harness (`saaras:v4` streaming ASR, `sarvam-prism` gate, speculative `sarvam-105b-conversations`, warm `bulbul:v4-flash` binary PCM TTS, dynamic tone-matched backchannels, and 3-layer speaker echo rejection) that delegates trip actions asynchronously to the real `safar.agent.Agent`. |
| **Unified Spatial Workspace** | Six synchronized views: **Explore** (cover, live journey board, research strip, experience cards), **Map** (interactive Leaflet map with regional/corridor/local modes and day filtering), **Tickets** (transit passes), **Stays**, **Itinerary** (conflict-aware scheduler with transfer time estimates and manual reordering), and **Journal** (packing checklist, transcript, save/update). |
| **Destination Discovery** | Plans **any destination worldwide** dynamically via the **ServicesPool** (geocoding, real photos, POIs, weather, stays, transit) alongside 7 curated catalog destinations and a **Destination Compare** view for open-ended prompts. |
| **Deterministic INR Budgeting** | Computes transport, overnight-bus night savings, stay, activity, daily meals, and a rounded 4% contingency buffer. Flags budget conflicts with one-click cheaper alternatives and undo history. |
| **Progressive Live Research** | Runs transport, stay, activity, weather (**Open-Meteo** forecast or prior-year historical average), and road geometry (**OSRM / OpenStreetMap**) lookups concurrently via `asyncio.TaskGroup`, streaming each result into the UI as soon as it lands. |
| **Safety-Gated Sample Previews** | Generates itemized sample estimates with single-use, 10-minute confirmation tokens. Only a manual button click can approve a sample reference (`SAMPLE-...`). No real bookings or payments ever occur. |
| **Keepsake Exports** | Export any journal as a plain-text summary, downloadable `.ics` calendar file (floating destination-local times, overnight departure adjustment), or print view. |
| **Offline & Local-First Mode** | Setting `SAFAR_ENABLE_SARVAM=false` and `SAFAR_LIVE_RESEARCH=false` runs the entire app with zero paid API calls or external backend requests using the catalog parser, local planner, and browser speech. |

---

## Architecture

### System Overview

```mermaid
flowchart LR
    subgraph Browser["SafarUI (React 19 + TypeScript + Vite)"]
        direction TB
        Voice["voice_harness/ (pcm-worklet + Echo Guard + PCM Player)"]
        UI["Workspace Views & Manual Controls"]
        Router["intentRouter.ts (emitUserIntent)"]
        Clients["wsClient.ts / apiClient.ts"]
        Dispatch["eventDispatcher.ts (Zod + dedup + turn/rev guard)"]
        Registry["uiActionRegistry.ts (18 allowlisted actions)"]
        Store["useSafarStore.ts (8 Zustand slices)"]

        Voice --> Router
        UI --> Router
        Router --> Clients
        Dispatch --> Registry
        Registry --> Store
        Store --> UI
    end

    subgraph Server["SafarBackend (FastAPI + Python 3.13)"]
        direction TB
        Main["main.py (REST, WS, cookies, rate limits, cancellation)"]
        DB["storage.py (SQLAlchemy: SQLite / PostgreSQL)"]
        subgraph AgentPkg["safar/agent/"]
            Agent["orchestrator.py (Turn orchestration & event emitter)"]
            Lang["language.py (Sarvam 105B Decision + local parser)"]
            Plan["planning.py (INR math, scheduler, previews)"]
            MCP["research.py (FastMCP: 13 read-only tools)"]
            Pool["providers/ (ServicesPool: live, open, catalog, fallback)"]
        end

        subgraph VoicePkg["safar/voice_harness/"]
            VH["session.py (ASR + Prism + Speculative Fast LLM + Warm TTS + Jobs)"]
        end
        Main --> VH
        VH -->|"non-blocking JobManager"| Agent
        Agent --> Lang
        Agent --> Plan
        Agent --> MCP
        MCP --> Pool
        Main --> DB
        Agent --> DB
    end

    subgraph Shared["Single Source of Truth"]
        Catalog["SafarBackend/data/places.json"]
    end

    subgraph External["Optional External Services"]
        Sarvam["Sarvam AI (Saaras v4 · 105B · Bulbul v3)"]
        Meteo["Open-Meteo (Weather & Geocoding)"]
        Wiki["Wikipedia / Wikimedia / OSM Overpass"]
        LivePricing["Optional: Duffel · SerpApi · LiteAPI · Unsplash · Pexels"]
        OSRM["OSRM / OpenStreetMap (Road Routes)"]
    end

    Clients <-->|"JSON over WS /ws/safar & REST /api/*"| Main
    Voice <-->|"Binary Int16 PCM + JSON over WS /ws/voice"| VH
    Main -->|"AgentEvent envelopes"| Dispatch
    VH -.-> Sarvam
    Lang -.-> Sarvam
    Main -.-> Sarvam
    MCP -.-> Meteo
    MCP -.-> OSRM
    Pool -.-> Wiki
    Pool -.-> LivePricing
    Catalog -.-> Browser
    Catalog -.-> Server
```

### Turn Lifecycle & Streaming

Every voice utterance, chat message, and manual UI control emits a `UserIntent` paired with a `WorkspaceStateSnapshot`. When a new turn arrives on the same session, any older in-flight task is cancelled immediately.

```mermaid
sequenceDiagram
    participant U as User / UI
    participant D as eventDispatcher (Zod)
    participant API as FastAPI (main.py)
    participant A as Agent (agent.py)
    participant L as LLM / Parser (language.py)
    participant T as FastMCP Tools (research.py)
    participant DB as SQLAlchemy (storage.py)

    U->>API: client.intent (UserIntent + Snapshot)
    API->>DB: Check replay(sessionId, intentId)
    alt Already completed intent
        DB-->>API: Stored events
        API-->>D: Replay exact events
    else New turn
        API->>DB: sync(snapshot) if revision >= stored
        API->>A: Start turn (cancels prior active task)
        A-->>D: agent.status (understanding)
        A->>L: decide(text, snapshot, history)
        L-->>A: Validated Decision JSON
        A-->>D: agent.action (setDestination / updateTripDetails / ...)
        par Concurrent Research (asyncio.TaskGroup)
            A->>T: search_transport / search_hotels / search_activities
            A->>T: get_weather (Open-Meteo / catalog)
            A->>T: calculate_route (OSRM / corridor)
        and Progressive UI Updates
            T-->>A: Tool result
            A-->>D: agent.action (partial: true) + setResearchProgress
        end
        A-->>D: agent.message.delta (streamed narration)
        A-->>D: agent.message.complete + agent.status (idle)
        A->>DB: Atomically store replay events & conversation history
    end
    D->>U: Validate, guard revision/turn, execute allowlisted action
```

### Design Principles & Safety Guarantees

1. **Same contract for humans and AI** — Manual clicks, voice commands, scripted dev replays, and live backend responses all travel through `emitUserIntent()` and `dispatchAgentEvent()` using shared JSON envelopes.
2. **Server-authoritative math & permissions** — The model's `Decision` schema uses `extra="forbid"` and only accepts validated catalog IDs and trip parameters. Client-provided totals and permissions are ignored; `planning.py` recomputes every INR breakdown and schedule from `places.json`.
3. **Zero-trust client dispatcher** — `eventDispatcher.ts` enforces five gates before mutating state:
   - Runtime **Zod schema validation** (rejecting malformed envelopes and unsafe URLs outside `/`, `http(s)://`, or `blob:`)
   - **`eventId` deduplication**
   - **`sessionId` verification** (`"*"` allowed only in dev scripts)
   - **Cancelled-turn suppression** (`cancelledTurnIds`) and **superseded-turn / stale `stateRevision` rejection**
   - **Allowlisted action execution** across 18 registered UI actions (unknown actions are rejected and logged)
4. **Explicit confirmation gating** — Sample preview approvals require a server-issued, single-use token (10-minute expiry) tied to the exact trip selection. The store only marks a preview confirmed when `agent.preview.resolved` matches the active prompt after a manual user click (`user.confirmation.respond`). Changing any priced input invalidates the preview.
5. **Single shared catalog** — Both `SafarBackend` and `SafarUI` (via Vite's `server.fs.allow`) import `SafarBackend/data/places.json`, eliminating catalog drift.
6. **Bounded memory & graceful cancellation** — Text and voice share up to **12 completed exchanges (24 messages)** per `(session, trip)` pair. One active turn runs per session; starting a new turn, speaking over Safar, changing trips, or disconnecting cancels the previous turn cleanly.

---

## Frontend Architecture (`SafarUI`)

Built with **React 19**, **TypeScript 5.8**, **Vite 6**, **Tailwind CSS 4**, **Zustand 5**, **Zod 4**, **Leaflet 1.9**, **Motion 12**, and **Lucide icons**. Styled with an editorial warm-ivory, obsidian-ink, and sunlit-yellow design system (`src/styles/tokens.css`, typography pairing Bodoni Moda, Instrument Serif, Urbanist, and IBM Plex Mono).

### Zustand Store — 8 Shared Slices (`src/store/useSafarStore.ts`)

| Slice | Contents |
| --- | --- |
| `agent` | `status` (8 companion states), `sessionId`, `activeTurnId`, `cancelledTurnIds`, `processedEventIds`, `stateRevision`, `provider`, `connectionStatus`, `isResearching`, `liveTranscript`, `amplitude`, `error` |
| `conversation` | Message `turns` and contextual `quickPrompts` |
| `preferences` | `profile` (home city, dietary, accessibility, language, TTS toggle), `interests`, `comfortLevel` |
| `trip` | Active trip metadata, origin, destination, dates (`month` + optional `startDate`), budget, transport/stay choices, selected/saved/dismissed/compare experiences, `customItinerary`, packing list, undo-able change highlights |
| `research` | `destinationsById` catalog, async statuses/errors for transport, hotels, and experiences, research `steps`, `weather` |
| `map` | Camera `center`, `zoom`, `mode` (`regional` / `corridor` / `local`), active/highlighted target, `routePoints`, mobile pane state |
| `ui` | `openDrawer`, `pendingConfirmation`, `errorBanner`, `showDevPanel`, undo `history`, `savedTrips`, `eventLog` |
| `booking` | Sample preview `status`, itemized `preview`, `confirmedAt`, `bookingRef`, `error` |

### Allowlisted UI Action Registry (`src/actions/uiActionRegistry.ts`)

All 18 agent-callable UI actions are Zod-validated before execution:

- **Planning & Trip State:** `setDestination`, `updateTripDetails`, `updateBudget`, `undoTrip`, `setCandidateDestinations`, `setCoverImage`
- **Research & Options:** `showTransportOptions`, `showHotels`, `setExperienceResults`, `setResearchProgress`
- **Map & Navigation:** `focusMap`, `displayRoute`, `highlightLocation`, `generateItineraryView`, `updateItineraryItem`
- **Agent & Safety UX:** `setAgentStatus`, `showBookingPreview`, `requestUserConfirmation`

### Transport & Dev Tooling

- **`wsClient.ts`** connects to `/ws/safar?sessionId=...` with exponential-backoff reconnect (up to 5 attempts), 25s heartbeat pings (`client.ping` / `server.pong`), turn cancellation frames, and automatic turn cleanup on socket drop.
- **`apiClient.ts`** handles session creation, workspace hydration, profile/trip persistence, snapshot sync, and falls back to `POST /api/intents` whenever the WebSocket is unavailable.
- **`DevEventPanel.tsx`** (`import.meta.env.DEV` only) lets developers trigger individual actions, paste raw `AgentEvent` JSON, inspect live snapshots/logs, and replay scripted journeys from `mockBackend.ts`. Normal runtime traffic never uses `mockBackend.ts`.

---

## Backend Architecture (`SafarBackend`)

Built with **Python 3.13+**, **FastAPI**, **Pydantic v2**, **SQLAlchemy 2**, **FastMCP (`mcp`)**, **httpx**, and the **Sarvam AI SDK (`sarvamai`)**.

| Module | Responsibility |
| --- | --- |
| `safar/main.py` | FastAPI app lifespan, HTTP-only workspace cookie ownership, origin checks, request size caps (512 KiB JSON / 4 MiB audio / 128 KiB WS frame), in-memory sliding-window rate limits, REST + WebSocket endpoints, per-session active-task cancellation registry, voice STT/TTS routes, and static serving of `SafarUI/dist`. |
| `safar/config.py` | Loads `SafarBackend/.env` and exposes explicit opt-in gating (`SAFAR_ENABLE_SARVAM` + `SARVAM_API_KEY`) plus configurable Sarvam model IDs. |
| `safar/models.py` | Pydantic wire contracts (`Trip`, `Snapshot`, `Intent`, `RequestTurn`, `Decision`, `SavedTrip`, `Profile`, `Speech`). Validates post-edit manual intent consistency, destination/month/date consistency, and forbids extra fields in `Decision` and `Profile`. |
| `safar/agent/language.py` | Dual-mode understanding: **Sarvam 105B** JSON-object extraction (`decide`) + streamed narration (`narrate` with English/Hindi/Hinglish matching and voice-length tuning), paired with a deterministic regex/alias parser (`parse`) supporting English, Hindi Devanagari, and Hinglish (e.g., *"char dost"*, *"dilli"*, *"mausam"*). Resolves short numeric follow-ups against the previous question. |
| `safar/agent/orchestrator.py` | Turn orchestrator (`Agent`). Merges `Decision` without clobbering manual choices (`revise`), executes FastMCP tools concurrently via `asyncio.TaskGroup`, trims incomplete streamed sentences before TTS, manages undo tags, enforces Delhi-only sample previews for unverified catalog routes, and emits every `AgentEvent`. |
| `safar/agent/planning.py` | Deterministic INR cost engine (`estimate_budget`), overnight-bus night deduction, itinerary scheduler (`itinerary`) with Haversine-style transfer time buffering and overflow warnings, and itemized preview builder (`preview`). |
| `safar/agent/providers/` | Capability-based **ServicesPool** with tier ranking (`live_priced` > `live_open` > `catalog` > `estimated`), circuit-breaker fallback, TTL caching, and FX conversion to INR. Adapters for **Duffel Air v2**, **SerpApi Google Flights/Hotels**, **LiteAPI v3.0**, **RapidAPI IRCTC**, pluggable B2B bus feeds, **Unsplash**, **Pexels**, **Open-Meteo Geocoding**, **Wikipedia/Wikimedia Commons**, **OSM Overpass**, and distance-based indicative fallbacks. |
| `safar/agent/research.py` | Shared **FastMCP** server (`"Safar travel"`) bridging the **ServicesPool** to both the app (in-process) and external MCP clients (stdio). |
| `safar/storage.py` | Transactional SQLAlchemy repository running blocking DB calls off the event loop via `asyncio.to_thread()`. Manages SQLite (`0600` permissions) or PostgreSQL upserts, atomic commit of replay events + conversation history, single-use preview updates, and hourly TTL cleanup. |
| `data/places.json` | Curated catalog shared directly by both backend and frontend. |

### Sarvam AI Model Stack

| Variable | Default | Role |
| --- | --- | --- |
| `SARVAM_STT_MODEL` | `saaras:v4` | Speech-to-text for English, Hindi, and Hinglish (`SARVAM_STT_MODE=codemix`, `SARVAM_STT_LANGUAGE=unknown`) |
| `SARVAM_LLM_MODEL` | `sarvam-105b-conversations` | Low-latency structured decisions, tool orchestration, and streamed narration (set `sarvam-105b` for the full 128K reasoning variant) |
| `SARVAM_TTS_MODEL` | `bulbul:v4-flash` | Conversational WAV text-to-speech (`SARVAM_TTS_SPEAKER=simran_en_customer`) |

> Paid Sarvam requests only run when **both** `SAFAR_ENABLE_SARVAM=true` and `SARVAM_API_KEY` are set in `SafarBackend/.env`. The key never enters the frontend bundle.

---

## Voice Architecture (`safar/voice_harness/` + `SafarUI/src/voice_harness/`)

Pressing the **compass or microphone button** anywhere in Safar hands off directly to the integrated **Dual-Brain Voice Harness** over `WS /ws/voice?sessionId=...` (authenticated with the same `safar_workspace` HTTP-only cookie and origin checks as `/ws/safar`). All voice harness files and settings are isolated in dedicated folders:

- **Backend:** `SafarBackend/safar/voice_harness/` (`settings.py`, `protocol.py`, `chunker.py`, `asr.py`, `router.py`, `backchannel.py`, `fast_llm.py`, `tts.py`, `job_manager.py`, `session.py`)
- **Frontend:** `SafarUI/src/voice_harness/` (`protocol.ts`, `MicStreamer.ts`, `AudioPlayer.ts`, `useVoiceHarness.ts`) + `SafarUI/public/pcm-worklet.js`

### How the Dual-Brain Loop Works

1. **Continuous Streaming ASR (`saaras:v4`)** — `MicStreamer` captures 16 kHz mono Int16 PCM (`512` samples = `32 ms` via `AudioWorkletNode`, with `ScriptProcessor` fallback) and streams binary chunks to `safar/voice_harness/asr.py`, wrapped as `audio/wav` for Sarvam's streaming WebSocket (`SARVAM_ASR_REALTIME=true` switches to `/speech-to-text-realtime/ws`).
2. **3-Layer Speaker Echo Rejection & Audio Mode Toggle** — `MicStreamer` runs real-time Pearson cross-correlation (`0..320 ms` room delay) against live downlink speaker energy (`AnalyserNode`) plus adaptive room echo-gain estimation, zeroing correlated echo frames before uploading to `saaras:v4`. The server adds a lexical self-echo overlap filter and ignores bare ASR onset during speaker playback. Toggle between **Speakers** (echo guard active) and **Headphones** (instant barge-in) directly in `VoiceControls`.
3. **Fast Interaction Gate (`sarvam-prism`) + Speculative LLM** — Every final utterance hits `POST /v2/systemone` (`CONTINUE_LISTENING` | `QUICK_REPLY` | `DELEGATE_DEEP_WORK`) **in parallel** with speculative `sarvam-105b-conversations` streaming to hide gate latency on quick replies. Low-confidence holds and questions/explicit continue requests automatically resolve to `QUICK_REPLY`, with a 4.5 s hold auto-resume timer.
4. **Warm Streaming TTS (`bulbul:v4-flash`) + Binary PCM** — Keeps one pre-warmed WebSocket per session (`send_completion_event=true`), chunks the first speakable clause early (`~5` words), pre-caches delegation ack clips at startup (`ttfa ≈ 0 ms`), strips the 44-byte RIFF header once, and streams raw **binary Int16 PCM** (12-byte header, split ≤ `60 KB` per frame) straight into Web Audio `Float32Array` buffers.
5. **Dynamic Tone-Matched Active Listening** — During long monologues or `CONTINUE_LISTENING` pauses, `backchannel.py` asks `sarvam-105b-conversations` (JSON mode) for a 1–5 word reaction matched to the speaker's content and tone (`warm`, `curious`, `empathetic`, `excited`, `thoughtful`, `calm`), synthesized with matching `bulbul:v4-flash` prosody on a gentle 72% secondary gain bus.
6. **Non-Blocking Delegation to Real `safar.agent.Agent`** — On `DELEGATE_DEEP_WORK` (or any trip-mutating command), `JobManager` speaks a cached ack immediately and executes the real `safar.agent.Agent` asynchronously against the live DB snapshot. Real `AgentEvent` frames stream back as `{ "type": "agent_event", "event": ... }` into `dispatchAgentEvent()` so the map, cover, tickets, stays, itinerary, and journal update live while you keep talking; once `playback_idle` fires, the voice loop naturally announces the summary.
7. **Soft-Duck → Hard-Cancel Barge-In & Context Truncation** — Ducks playback to 28% on suspected speech, hard-aborts with a 5 ms anti-click fade-out on confirmed speech, recycles the TTS socket so stale frames never leak, and truncates conversation history to heard sentences tagged `[interrupted]`.

> Typed-chat replies keep their separate optional `ttsEnabled` read-aloud toggle via `POST /api/voice/speak` (`bulbul:v4-flash` or browser `SpeechSynthesis`). When `SAFAR_ENABLE_SARVAM=false` (or `VOICE_MOCK_MODE=true`), the entire `/ws/voice` harness runs locally with zero paid API calls.

---

## MCP Travel Tools

`SafarBackend/safar/agent/research.py` exposes **13 read-only tools** via [FastMCP](https://github.com/modelcontextprotocol/python-sdk). The web app invokes them in-process; any external MCP client can also launch them over stdio (working directory set to `SafarBackend/`):

```sh
.venv/bin/python -m safar.agent.research
```

| Tool | Purpose | Source Tier |
| --- | --- | --- |
| `list_service_pool` | Reports every registered provider, capability tier, enabled state, and circuit-breaker health | Internal |
| `resolve_destination` | Dynamically resolves **any destination worldwide** (geocode, photos, POIs, stays, transit, packing) | **ServicesPool** |
| `search_flights` | Searches live round-trip flights (Duffel → SerpApi Google Flights → indicative estimate) | Live / Estimate |
| `search_places` | Ranks curated destinations by budget fit, interest match, and season | Catalog |
| `search_activities` | Ranks activities for any catalog or dynamically resolved destination | Catalog / Wiki / OSM |
| `search_hotels` | Live hotel rates (SerpApi / LiteAPI), else OSM Overpass named stays or catalog/estimate | Live / Open / Est. |
| `search_transport` | Live fares where configured across modes, seamlessly backed by catalog or estimates | Live / Catalog / Est. |
| `search_trains` | Rail options (pluggable RapidAPI IRCTC if configured, else catalog/estimate) | Live / Catalog / Est. |
| `search_buses` | Bus options (pluggable B2B partner API if configured, else catalog/estimate) | Live / Catalog / Est. |
| `estimate_budget` | Deterministic INR calculation (`planning.estimate_budget`) | Deterministic |
| `get_weather` | 16-day forecast (for dated trips), today's forecast, or prior-year monthly archive average | **Open-Meteo** |
| `calculate_route` | Road geometry, distance, and drive duration for bus/cab; indicative corridors for train/flight | **OSRM / OSM** |
| `suggest_playlist` | Travel listening theme and Spotify search link (no media streamed or downloaded) | Catalog |

---

## Catalog Coverage

All curated data lives in [`SafarBackend/data/places.json`](SafarBackend/data/places.json):

| ID | Destination | Region / Country | Default Days | Typical Weekend Budget | Transit Modes | Stay Styles | Experiences |
| --- | --- | --- | :---: | :---: | --- | --- | :---: |
| `rishikesh` | Rishikesh | Uttarakhand, India | 3 | ₹4,900 | Bus, Train, Cab, Flight | Hostel, Guesthouse, Camp | 8 |
| `landour` | Landour | Uttarakhand, India | 2 | ₹5,400 | Bus, Train | Guesthouse, Hostel | 2 |
| `jaipur` | Jaipur | Rajasthan, India | 2 | ₹4,800 | Bus, Train | Hostel, Guesthouse | 3 |
| `kasol` | Kasol | Himachal Pradesh, India | 3 | ₹5,800 | Bus | Hostel | 1 |
| `gokarna` | Gokarna | Karnataka, India | 3 | ₹9,400 | Train, Flight | Hostel | 1 |
| `udaipur` | Udaipur | Rajasthan, India | 2 | ₹7,400 | Train | Guesthouse | 2 |
| `japan` | Tokyo | Kantō, Japan | 4 | ₹75,000 | Flight | Hostel | 4 |

---

## Data Storage & Session Model

SQLAlchemy (`SafarBackend/safar/storage.py`) defaults to a local SQLite database (`SafarBackend/safar.sqlite`, mode `0600`) and supports PostgreSQL via `DATABASE_URL=postgresql+psycopg://...`. Tables are created automatically on startup.

| Table | Purpose | Retention |
| --- | --- | --- |
| `sessions` | Owner hash, revision number, and latest `Snapshot` JSON | 24 hours inactivity |
| `turns` | Idempotent `(session, intent)` replay log of emitted `AgentEvent` arrays | 24 hours |
| `conversations` | Per-`(session, trip)` working chat/voice memory (up to 24 messages / 12 exchanges) | 24 hours inactivity |
| `workspace` | Persistent user profile and saved trip journals (keyed by owner hash) | Persistent |
| `destinations` | Cached dynamically resolved `DestinationProfile` JSON (also embedded in `SavedTrip.destinationProfile`) | 30 days |
| `previews` | Server-issued booking preview snapshots, selection fingerprint, single-use token, and sample reference | 10 min approval / 24h cleanup |

- Workspace ownership uses a random, `HttpOnly`, `SameSite=Strict` cookie (`safar_workspace`, renewed for 90 days; `Secure` on HTTPS). Only the SHA-256 digest is stored.
- A saved trip opened in a fresh session can seed up to 8 recent user/assistant messages from its saved transcript (system messages are never imported).
- Cleanup runs on startup and hourly in the background.

---

## API & WebSocket Reference

When `SafarUI/dist/index.html` exists, FastAPI serves the built SPA at `/` alongside the API. Interactive OpenAPI docs are available at `http://127.0.0.1:8000/docs`.

| Method / Path | Description |
| --- | --- |
| `GET /health` | Service status, active LLM mode (`catalog` or configured model), Sarvam status, and configured model IDs |
| `GET /api/services` | Read-only ServicesPool status by capability, tier, and circuit-breaker health (no secrets exposed) |
| `POST /api/sessions` | Create a session from `{ snapshot }`, issue workspace cookie, return `{ sessionId, sarvam }` |
| `GET /api/sessions/{sid}/snapshot` | Read the current session snapshot |
| `PUT /api/sessions/{sid}/snapshot` | Sync a snapshot if `stateRevision` is monotonic |
| `POST /api/sessions/{sid}/turns/{tid}/cancel` | Cancel an in-flight turn over HTTP |
| `POST /api/intents` | Submit a `RequestTurn` (`{ intent, snapshot }`) and receive ordered `{ events }` (HTTP fallback) |
| `GET /api/workspace` | Hydrate saved `profile` and `trips` for the cookie owner |
| `PUT /api/profile` | Persist profile edits |
| `PUT /api/trips/{key}` | Save or update a trip journal |
| `DELETE /api/trips/{key}` | Delete a saved trip journal |
| `POST /api/voice/speak` | Synthesize `{ text, language }` to `audio/wav` for optional typed-chat read-aloud (requires `X-Safar-Session`) |
| `WS /ws/safar?sessionId=...` | Real-time structured intent & `AgentEvent` channel (≤ 128 KiB/frame) |
| `WS /ws/voice?sessionId=...` | Dual-brain voice harness WebSocket: binary Int16 PCM audio + JSON control, telemetry, and live `agent_event` frames (≤ 128 KiB/frame) |

**WebSocket client frames:**
- `{ "type": "client.intent", "intent": UserIntent, "snapshot": WorkspaceStateSnapshot }`
- `{ "type": "client.cancel_turn", "sessionId": "...", "turnId": "...", "timestamp": "..." }`
- `{ "type": "client.ping", "ts": 1766504000000 }` → replies with `{ "type": "server.pong", "ts": ... }` (bypasses event dispatcher)

**Rate limits (in-memory, per minute):** 300 API requests/IP · 200 WebSocket frames/owner · 120 turns/owner · 30 voice requests/owner.

---

## Getting Started

### Prerequisites

- **Python 3.13+**
- **Node.js 22+** and `npm`
- *(Optional)* A **Sarvam AI** API key for live speech and Sarvam 105B reasoning

### 1. Install & Build

From the repository root:

```sh
# Build the React frontend
cd SafarUI
npm ci
npm run build

# Set up the Python backend
cd ../SafarBackend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

# Create local environment file
test -f .env || cp .env.example .env
chmod 600 .env
```

### 2. Configure Environment

Edit `SafarBackend/.env`:

| Variable | Default | Description |
| --- | --- | --- |
| `SARVAM_API_KEY` | *(empty)* | Server-side Sarvam API key (never place in frontend env) |
| `SAFAR_ENABLE_SARVAM` | `true` | Set `false` to disable all paid Sarvam calls and use local planner + browser speech |
| `SARVAM_STT_MODEL` | `saaras:v4` | Speech-to-text model |
| `SARVAM_STT_MODE` | `codemix` | Handles mixed Hindi/English speech |
| `SARVAM_STT_LANGUAGE` | `unknown` | Auto-detect language code |
| `SARVAM_LLM_MODEL` | `sarvam-105b-conversations` | Low-latency voice/chat model (`sarvam-105b` for full 128K reasoning) |
| `SARVAM_TTS_MODEL` | `bulbul:v4-flash` | Text-to-speech model |
| `SARVAM_TTS_SPEAKER` | `simran_en_customer` | Bulbul v4 Flash persona ID |
| `SAFAR_LIVE_RESEARCH` | `true` | Set `false` to disable Open-Meteo, OSRM, Wikipedia/OSM, and live pricing requests |
| `DUFFEL_API_KEY` | *(empty)* | Optional: live flight offers via **Duffel Air API v2** (free sandbox available) |
| `SERPAPI_API_KEY` | *(empty)* | Optional: live **Google Flights** & **Google Hotels** pricing via SerpApi |
| `LITEAPI_API_KEY` | *(empty)* | Optional: live hotel room rates via **LiteAPI v3.0 / Nuitée** (free sandbox available) |
| `UNSPLASH_ACCESS_KEY` / `PEXELS_API_KEY` | *(empty)* | Optional: high-res destination photos (falls back to Wikipedia / Wikimedia Commons) |
| `RAPIDAPI_IRCTC_KEY` / `HOST` / `URL` | *(empty)* | Optional: pluggable Indian Railways / IRCTC RapidAPI gateway |
| `BUS_API_URL` / `BUS_API_KEY` | *(empty)* | Optional: pluggable B2B bus partner feed (redBus / AbhiBus / TicketSimply compatible) |
| `DATABASE_URL` | *(SQLite file)* | Optional SQLAlchemy URL (e.g., `postgresql+psycopg://...`) |
| `SAFAR_ORIGINS` | `localhost`/`127.0.0.1` ports `5173,8000,4173` | Comma-separated allowed CORS and WebSocket origins |

Optional frontend overrides (only needed when serving UI and API from separate origins on the same site): `VITE_SAFAR_API_URL` and `VITE_SAFAR_WS_URL`.

### 3. Run the App

**Single-origin production mode** (serves API + built UI on [http://127.0.0.1:8000](http://127.0.0.1:8000)):

```sh
cd SafarBackend
.venv/bin/python -m uvicorn safar.main:app --host 127.0.0.1 --port 8000 --ws-max-size 131072
```

> Use a single Uvicorn worker because active turn cancellation and rate-limit buckets are process-local.

**UI development mode** (with hot reload on port `5173`; Vite proxies `/api`, `/health`, and `/ws/safar` to port `8000`):

```sh
# Terminal 1 — backend
cd SafarBackend
.venv/bin/python -m uvicorn safar.main:app --host 127.0.0.1 --port 8000 --ws-max-size 131072

# Terminal 2 — frontend
cd SafarUI
npm run dev
```

Rebuild `SafarUI` (`npm run build`) before serving the production bundle through FastAPI again.

*(Optional)* Check your Sarvam API key with a single paid completion via `SafarBackend/.venv/bin/python chat.py` (from `SafarBackend/`).

---

## Try a Journey

1. Ask *"Plan a trip to Rishikesh from Delhi for four friends in February."*
2. Follow up with *"Three days, ₹6,000 each. We like trekking and local food. Take the bus."*
3. Try *"Show Kunjapuri on the map"*, *"Show itinerary"*, and *"Open journal"* — or pick an exact `YYYY-MM-DD` start date in chat or the date control.
4. Open a sample estimate from **Tickets**, **Stays**, or **Itinerary**. Approving issues a `SAMPLE-...` reference; editing any priced field invalidates the preview.
5. Save from **Journal**, reopen from **My Trips**, and export as text, `.ics` calendar, or print view.

---

## Project Structure

```text
Safar/
├── README.md
├── SafarBackend/
│   ├── .env.example                 # Environment template (Sarvam, live research, DB, origins)
│   ├── README.md                    # Backend-focused setup and limits guide
│   ├── chat.py                      # Standalone paid Sarvam connectivity smoke test
│   ├── pyproject.toml               # pytest & Ruff configuration
│   ├── requirements.txt             # Runtime dependencies
│   ├── requirements-dev.txt         # pytest & Ruff dev dependencies
│   ├── data/
│   │   └── places.json              # Shared 7-destination catalog (used by backend & UI)
│   ├── safar/
│   │   ├── main.py                  # FastAPI REST/WS server (/ws/safar, /ws/voice), cookies, rate limits
│   │   ├── config.py                # Env loading, Sarvam opt-in gate, package layout paths
│   │   ├── models.py                # Pydantic wire contracts & strict validation
│   │   ├── storage.py               # SQLAlchemy repository (sessions, replay, memory, saves, previews, destinations)
│   │   ├── voice_harness/           # Dedicated dual-brain voice harness package (all voice settings & adapters)
│   │   │   ├── settings.py          # Voice models, prosody map, chunk/hold/backchannel thresholds
│   │   │   ├── protocol.py          # 12-byte binary Int16 PCM frame codec (≤ 60 KB chunks)
│   │   │   ├── chunker.py           # Early first-clause sentence chunker
│   │   │   ├── asr.py               # saaras:v4 streaming WebSocket adapter (+ mock VAD)
│   │   │   ├── router.py            # sarvam-prism System-1 gate + confidence/question guard
│   │   │   ├── backchannel.py       # Dynamic tone-matched active-listening reactions
│   │   │   ├── fast_llm.py          # sarvam-105b-conversations SSE streamer
│   │   │   ├── tts.py               # Persistent warm bulbul:v4-flash WSS + phrase cache
│   │   │   ├── job_manager.py       # Non-blocking queue executing real safar.agent.Agent
│   │   │   └── session.py           # Dual-brain state machine, echo filter, barge-in truncation
│   │   └── agent/                   # Dedicated AI agent package (all backend agent calls go here)
│   │       ├── __init__.py          # Public agent exports (Agent, event, pool, planning, language)
│   │       ├── orchestrator.py      # Turn orchestration, concurrent research, event emission
│   │       ├── language.py          # Sarvam 105B decide/narrate + EN/HI/Hinglish fallback parser
│   │       ├── planning.py          # Deterministic INR math, scheduling, preview builder
│   │       ├── research.py          # FastMCP read-only tools (in-process + stdio server)
│   │       └── providers/           # ServicesPool (base, geo, images, activities, pricing, pool)
│   └── tests/
│       ├── test_safar.py            # API, WS cancellation, budgets, previews, fallback, config tests
│       ├── test_conversation.py     # Shared voice/text memory & follow-up resolution tests
│       ├── test_providers.py        # ServicesPool, circuit breaker, live adapters, dynamic destinations
│       ├── test_voice_harness.py    # Dual-brain voice harness, echo guard, backchannel, /ws/voice tests
│       └── ui_contract.ts           # Bundled contract test against the real UI dispatcher
└── SafarUI/
    ├── package.json                 # React 19, Vite 6, Tailwind 4, Zustand 5, Zod 4, Leaflet
    ├── vite.config.ts               # Dev proxy (/api, /health, /ws/safar, /ws/voice) & shared catalog access
    ├── FRONTEND_ARCHITECTURE.md     # Detailed UI layers & store slices
    ├── BACKEND_INTEGRATION.md       # Session lifecycle & wire integration notes
    ├── EVENT_CONTRACTS.md           # AgentEvent & UserIntent JSON contract specs
    ├── AGENT_ACTIONS.md             # UI Action Registry payload reference
    ├── public/
    │   ├── images/                  # Destination imagery & paper texture
    │   └── pcm-worklet.js           # AudioWorkletProcessor emitting 32 ms 16 kHz mono Int16 PCM frames
    ├── src/
    │   ├── App.tsx                  # Workspace shell & view composition
    │   ├── useVoiceMode.ts          # Unified voice hook delegating compass/mic directly to voice_harness
    │   ├── voice_harness/           # Dedicated frontend voice harness module
    │   │   ├── protocol.ts          # Shared types & 12-byte binary PCM frame decoder
    │   │   ├── MicStreamer.ts       # 32 ms PCM capture + Pearson cross-correlation echo rejection
    │   │   ├── AudioPlayer.ts       # Gapless Float32 PCM scheduler + soft-duck + backchannel bus
    │   │   └── useVoiceHarness.ts   # /ws/voice hook dispatching live agent_event frames
    │   ├── actions/
    │   │   └── uiActionRegistry.ts  # 18 allowlisted, Zod-validated UI action handlers
    │   ├── components/              # 23 UI components (ArrivalCanvas, CompanionDock, SafarMap,
    │   │                            #   TicketsView, StaysView, ItineraryPanel, JournalDocument,
    │   │                            #   BookingPreviewPanel, VoiceCompanion, VoiceControls, etc.)
    │   ├── data/destinations.ts     # Imports SafarBackend/data/places.json & trip factories
    │   ├── schemas/events.ts        # Zod schemas & TS types for events, intents, actions, previews
    │   ├── services/                # apiClient, wsClient, eventDispatcher, intentRouter, budget,
    │   │                            #   export, nlu, sarvam (typed-chat TTS), mockBackend (dev)
    │   ├── store/useSafarStore.ts   # 8-slice Zustand store with undo history & serialization
    │   └── styles/                  # Brand tokens (tokens.css) & global styles (global.css)
    └── llama.py                     # Legacy standalone local-LLM test script (unused by the app)
```

---

## Testing & Verification

All automated tests run offline against temporary SQLite databases with Sarvam and external HTTP requests disabled.

```sh
cd SafarBackend
.venv/bin/python -m pip install -r requirements-dev.txt

# Backend tests (includes voice harness & UI contract parity) + lint + formatting
.venv/bin/python -m pytest -q
.venv/bin/ruff check safar tests
.venv/bin/ruff format --check safar tests
```

`test_ui_contract` in `tests/test_safar.py` bundles `tests/ui_contract.ts` against the real frontend `eventDispatcher` and `budget` modules to verify event acceptance, stale-edit rejection, and exact Python/TypeScript budget parity (skipped automatically if frontend dependencies aren't installed).

---

## Limitations & Production Checklist

- **Indicative catalog data:** Transit schedules and sample fares originate from Delhi only. Other supported origins display indicative corridors (or require manual fare checks) and cannot issue sample preview approvals. No live ticket inventory, reservation, or payment integration is included.
- **Inspiration uploads:** Link and photo hints match locally against link text and filenames; the backend does not fetch external URLs or send image bytes to vision models.
- **Time zones & tiles:** Day 1 is the first day at the destination (overnight departures begin the prior evening). Calendar `.ics` events use floating local times — recheck cross-time-zone trips (e.g., Tokyo) and manual reorders before travel. Browser map tiles still require network access even when `SAFAR_LIVE_RESEARCH=false`.
- **Single-worker & identity scope:** Active turn cancellation and rate limits live in process memory (run one Uvicorn worker). Saved trips are scoped to an HTTP-only browser cookie (plus a local browser copy) with no cross-device account login.
- **Public routing & privacy:** The public OSRM endpoint is intended for light development use. When Sarvam is enabled, microphone clips, trip context, recent dialogue, and TTS text are sent to Sarvam AI.
- **Before public deployment:** Configure HTTPS, exact comma-separated `SAFAR_ORIGINS`, PostgreSQL via `DATABASE_URL`, user authentication/access control, shared distributed rate limits/cancellation, and production routing & supplier APIs.

---

## Private Login & Render Deployment

Safar includes an isolated, invite-only authentication system in [`SafarBackend/safar/auth/`](SafarBackend/safar/auth/__init__.py) (login/logout only — public signup is disabled):

- Passwords are stored salted with `scrypt` in `auth_users`; revocable session tokens are stored hashed in `auth_sessions` using `HttpOnly`, `SameSite=Strict`, `Secure` (HTTPS) cookies (`safar_auth`).
- All `/api/*` routes (except `/api/auth/*` and `/api/languages`) and both WebSockets (`/ws/safar`, `/ws/voice`) require a valid auth session when `AUTH_REQUIRED=true` (the default).
- Set `AUTH_ADMIN_EMAIL`, `AUTH_ADMIN_PASSWORD`, `AUTH_OWNER_NAME`, and `AUTH_CONTACT_HINT` in `SafarBackend/.env` locally or in Render Environment Variables. Add/remove extra judge accounts via:
  ```sh
  cd SafarBackend
  .venv/bin/python -m safar.auth.manage create --email judge@safar.com --password '...' --name Judge
  .venv/bin/python -m safar.auth.manage list
  ```
- **Deploy on Render:** Push to GitHub and create a **Blueprint** or **Docker Web Service** from [`render.yaml`](render.yaml) / [`Dockerfile`](Dockerfile). Set `AUTH_ADMIN_EMAIL`, `AUTH_ADMIN_PASSWORD`, `SARVAM_API_KEY`, and `DATABASE_URL` (Render Postgres or Supabase PostgreSQL) in Render Dashboard. `.dockerignore` blocks `.env`, `*.sqlite*`, keys, tests, and dev artifacts from the image.

---

## Further Documentation

- [`SafarBackend/README.md`](SafarBackend/README.md) — Backend setup, voice mode behavior, data limits, and verification commands
- [`SafarUI/FRONTEND_ARCHITECTURE.md`](SafarUI/FRONTEND_ARCHITECTURE.md) — Frontend layers, state slices, and safety model
- [`SafarUI/BACKEND_INTEGRATION.md`](SafarUI/BACKEND_INTEGRATION.md) — Session lifecycle and wire integration
- [`SafarUI/EVENT_CONTRACTS.md`](SafarUI/EVENT_CONTRACTS.md) — `AgentEvent`, `UserIntent`, and WebSocket envelope specifications
- [`SafarUI/AGENT_ACTIONS.md`](SafarUI/AGENT_ACTIONS.md) — Full reference and payload examples for the UI Action Registry
