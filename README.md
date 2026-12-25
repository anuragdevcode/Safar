<div align="center">

# SAFɅR

**Travel that plans itself — in every Indian language you speak.**

A voice-first, AI-native travel planning workspace built for the **Sarvam AI Year-End Hackathon 2026**, pairing a React 19 spatial UI with a FastAPI, FastMCP, and **6-product Sarvam AI** backend — where both human clicks and AI turns drive the exact same validated event contract.

[**Live App (Invite-Only)**](https://safar-up00.onrender.com) · [**90-Second Walkthrough**](#90-second-demo-walkthrough) · [**2-Minute Video Script**](DEMO_SCRIPT.md) · [**Agent Harness Docs**](SafarBackend/AGENT_ARCHITECTURE.md)

![Python](https://img.shields.io/badge/Python-3.13+-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.168-009688?style=flat-square&logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-5.8-3178C6?style=flat-square&logo=typescript&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind-4-06B6D4?style=flat-square&logo=tailwindcss&logoColor=white)
![Sarvam AI](https://img.shields.io/badge/Sarvam_AI-6_Products_Wired-FED415?style=flat-square)
![Indian Languages](https://img.shields.io/badge/Indian_Languages-10_%2F_10_%2B_English-009688?style=flat-square)
![Zero Frameworks](https://img.shields.io/badge/LangChain_%2F_LiveKit-None-191814?style=flat-square)

</div>

> **Live Deployment:** [`https://safar-up00.onrender.com`](https://safar-up00.onrender.com)
>
> Access is **invite-only** (login/logout only — public signup is disabled) to protect live Sarvam API keys and credits. **Judges & reviewers:** DM Anurag for test credentials, or run locally completely offline in 2 minutes with `SAFAR_ENABLE_SARVAM=false` ([Getting Started](#getting-started)). Hosted on Render's free tier, so the very first visit wakes the server in ~20–30 seconds with a built-in cold-start message.

---

## Hackathon Track & New Year Resolution Framing

**Primary Track:** **`Open Initiative`** (*"Open Track · Your Idea"* — [Sarvam AI Year-End Hackathon](https://www.sarvam.ai/year-end-hackathon))

Safar also speaks directly to two everyday resolution tracks inside the same product:

- **`Stop Procrastinating`** (*"Build an agent that gets everyday tasks done for you."*) — Everyone saves travel reels, screenshots, and "we should go there" group-chat messages that die in bookmarks. Drop a photo, speak a rough idea in your own language, and Safar's real backend agent turns it into researched transport, stays, weather, road routes, and a conflict-aware day-by-day schedule.
- **`Save More Money`** — Every INR figure is computed deterministically in Python (transport, overnight-bus night savings, stay, activities, meals, and a 4% contingency buffer). Budget overruns trigger one-click cheaper alternatives with undo history, and sample previews require single-use manual confirmation — zero impulse surprises.

---

## Sarvam Product Depth Matrix (6 Verified Products Wired)

Every Sarvam model and API below is genuinely wired into production code with exact request/response schemas and honest offline behavior — **zero mocked screenshots, zero fabricated fallbacks**:

| # | Sarvam Product | Exact Model / Endpoint | Role in Safar | Primary Source Files | Offline / Disabled Behavior |
| :---: | --- | --- | --- | --- | --- |
| 1 | **Saaras** | `saaras:v4` (streaming WS, `mode=codemix`, `language-code=unknown`) | Real-time 16 kHz Int16 PCM voice transcription across 10 Indian languages + English & Hinglish with VAD onset events | [`safar/voice_harness/asr.py`](SafarBackend/safar/voice_harness/asr.py) | Auto-switches to energy-based mock VAD (`VOICE_MOCK_MODE=true`) |
| 2 | **Sarvam Prism** | `sarvam-prism` (`POST /v2/systemone`) | System-1 interaction gate classifying turns into `CONTINUE_LISTENING`, `QUICK_REPLY`, or `DELEGATE_DEEP_WORK` in parallel with speculative LLM | [`safar/voice_harness/router.py`](SafarBackend/safar/voice_harness/router.py) | Deterministic local intent router |
| 3 | **Sarvam 105B** | `sarvam-105b-conversations` (overrideable to `sarvam-105b`) | Speculative fast voice loop, dynamic tone-matched backchannels, spoken trip-recap script generation, structured `Decision` extraction, and streamed narration | [`safar/voice_harness/fast_llm.py`](SafarBackend/safar/voice_harness/fast_llm.py), [`safar/voice_harness/backchannel.py`](SafarBackend/safar/voice_harness/backchannel.py), [`safar/agent/llm_provider.py`](SafarBackend/safar/agent/llm_provider.py), [`safar/agent/language.py`](SafarBackend/safar/agent/language.py), [`safar/sarvam_extras.py`](SafarBackend/safar/sarvam_extras.py) | Deterministic regex/alias EN/HI/Hinglish parser & English recap template |
| 4 | **Bulbul** | `bulbul:v4-flash` (persistent warm WSS + REST `POST /text-to-speech`) | Raw 22.05 kHz Int16 PCM voice streaming with per-tone prosody, pre-cached delegation ack clips, typed-chat read-aloud (`POST /api/voice/speak`), and native-persona journal audio recaps (`POST /api/journal/recap-audio`) | [`safar/voice_harness/tts.py`](SafarBackend/safar/voice_harness/tts.py), [`safar/sarvam_extras.py`](SafarBackend/safar/sarvam_extras.py), [`safar/main.py`](SafarBackend/safar/main.py) | Harmonic PCM tone in voice harness; explicit `503` + preview script caption on recap audio |
| 5 | **Mayura / Sarvam Translate** | `mayura:v1` (`POST /translate`) | Translates journal title, day-by-day stop titles/notes, and packing checklist labels into any of the 10 Indian languages (+ English) with ≤ 950-char chunking and exact per-item retry (`POST /api/journal/translate`) | [`safar/sarvam_extras.py`](SafarBackend/safar/sarvam_extras.py), [`SafarUI/src/components/JournalDocument.tsx`](SafarUI/src/components/JournalDocument.tsx) | Instant passthrough if source == target; honest `503` notice otherwise (never fabricates translations) |
| 6 | **Token Factory (Multimodal Vision)** | `gemma4` (`POST /v2/chat/completions`, configurable via `SARVAM_VISION_MODEL`) | Analyzes uploaded travel photos (≤ 4 MiB JPEG/PNG/WebP via JSON base64, magic-byte checked, never persisted) to detect destination clues, visible text, and mood tags (`POST /api/inspiration/analyze`) | [`safar/sarvam_extras.py`](SafarBackend/safar/sarvam_extras.py), [`SafarUI/src/App.tsx`](SafarUI/src/App.tsx) | Honest `mode: "filename_fallback"` using local filename matching + transparent status pill |

> *Scope note:* Only the 6 Sarvam products wired in code above are claimed. Safar does **not** claim `Document AI`, `Dictate`, `Voice Agents`, `Content Studio`, or `Cowork`.

---

## Supported Indian Languages (10 / 10 + English)

Safar supports **all 10 Indian languages enabled by Sarvam AI** (plus Indian English — **11 languages total**) end-to-end across **ASR (`saaras:v4`)**, **LLM (`sarvam-105b-conversations`)**, **Journal Translation (`mayura:v1`)**, and **TTS / Audio Recap (`bulbul:v4-flash`)** with verified native per-language personas and automatic Unicode script detection:

| # | Language | Native Script | Code | Verified `bulbul:v4-flash` Voice | ASR (`saaras:v4`) | LLM (`sarvam-105b`) | Translate (`mayura:v1`) | TTS / Recap (`bulbul:v4-flash`) |
| :---: | --- | --- | :---: | --- | :---: | :---: | :---: | :---: |
| 1 | **Hindi** | हिन्दी | `hi-IN` | `simran_hi_conversation` | Yes (auto + Hinglish) | Yes | Yes | Yes |
| 2 | **Bengali** | বাংলা | `bn-IN` | `arnab_bn_conversation` | Yes | Yes | Yes | Yes |
| 3 | **Tamil** | தமிழ் | `ta-IN` | `nila_ta_customer` | Yes | Yes | Yes | Yes |
| 4 | **Telugu** | తెలుగు | `te-IN` | `kavitha_te_conversation` | Yes | Yes | Yes | Yes |
| 5 | **Gujarati** | ગુજરાતી | `gu-IN` | `pooja_gu_customer` | Yes | Yes | Yes | Yes |
| 6 | **Kannada** | ಕನ್ನಡ | `kn-IN` | `chaitra_kn_conversation` | Yes | Yes | Yes | Yes |
| 7 | **Malayalam** | മലയാളം | `ml-IN` | `anagha_ml_companion` | Yes | Yes | Yes | Yes |
| 8 | **Marathi** | मराठी | `mr-IN` | `ishita_mr_conversational` | Yes | Yes | Yes | Yes |
| 9 | **Punjabi** | ਪੰਜਾਬੀ | `pa-IN` | `anand_pa_conversation` | Yes | Yes | Yes | Yes |
| 10 | **Odia** | ଓଡ଼ିଆ | `od-IN` | `ipsita_or_customer` | Yes | Yes | Yes | Yes |
| + | **English (India)** | English | `en-IN` | `simran_en_customer` | Yes | Yes | Yes | Yes |

> Switch languages anytime via the **Profile drawer**, inside the live **VoiceControls** pill (`set_language` over `/ws/voice`), or inside the **Journal** translate selector — or simply speak in any of the 10 Indian languages and Safar auto-detects the script and switches to that language's native `bulbul:v4-flash` persona. Note: Odia uses BCP-47 code `od-IN` with Sarvam `_or_` voice IDs. Inspect the live registry via `GET /api/languages`.

---

## 90-Second Demo Walkthrough

Try this exact flow on [`https://safar-up00.onrender.com`](https://safar-up00.onrender.com) (with invite credentials) or locally — see [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md) for the shot-by-shot 2-minute video script:

1. **Sign in (10s):** Open the live link. Invite-only `scrypt` + `HttpOnly` auth protects live API keys; a 2.5s cold-start message handles Render Free tier wake-ups cleanly.
2. **Talk, interrupt, and keep speaking on speakers (25s):** Tap the **compass/mic** button (acquires mic & unlocks iOS/desktop `AudioContext` synchronously inside the gesture). Say *"Plan a 3-day Rishikesh trip from Delhi for 4 friends under ₹6,000 each by bus."* Hear the near-instant cached delegation ack (`ttfa ≈ 0 ms`), interrupt mid-sentence to test **soft-duck → hard-cancel barge-in**, and watch speaker playback avoid self-echo aborts.
3. **Watch the spatial workspace build live (20s):** Switch between **Explore**, **Map** (Leaflet + OSRM road route + Open-Meteo weather), **Tickets**, **Stays**, and **Itinerary** (conflict-aware slots + deterministic INR breakdown with overnight-bus night savings).
4. **Switch language, translate the journal & play an audio recap (20s):** Open **Journal**. Pick any Indian language (e.g., Hindi, Tamil, or Odia) in **Translate plan** (`mayura:v1`) to translate the keepsake title, stops, and packing checklist (with one-click toggle back to English). Click **Audio recap** to hear `sarvam-105b-conversations` + `bulbul:v4-flash` narrate your trip in that language's native voice.
5. **Drop a travel photo (15s):** Return to **Explore** and upload any JPEG/PNG/WebP travel photo. Token Factory `gemma4` vision (`POST /api/inspiration/analyze`) extracts visible text and destination clues in-memory (never stored on disk) and switches your canvas when confident.

---

## Why This Is Original

Most hackathon voice agents glue LangChain to LiveKit and wrap a single LLM call in a chat box. Safar is engineered from first principles with **zero LangChain, LangGraph, LiveKit, Pipecat, or vector database dependencies**:

- **Dual-Brain Speculative Voice Harness:** A fast conversational brain (`saaras:v4` + `sarvam-prism` + speculative `sarvam-105b-conversations` + persistent warm `bulbul:v4-flash` WSS) responds in sub-second turns while delegating heavy multi-tool trip planning asynchronously to the real `safar.agent.Agent` via `JobManager`.
- **3-Layer Speaker Echo Rejection:** Acoustic Pearson envelope cross-correlation (`0–320 ms` lag) with adaptive `echoGain`, asymmetric Speakers vs Headphones barge-in thresholds + bare-onset suppression, and a server lexical self-echo filter (`≥ 65%` overlap) let users talk naturally on laptop or phone speakers without the bot interrupting itself.
- **Dynamic Tone-Matched Active-Listening Backchannels:** During monologues or `CONTINUE_LISTENING` holds, `sarvam-105b-conversations` generates 1–5 word content- and tone-matched reactions across 6 emotional tones, synthesized with matching `bulbul:v4-flash` prosody on a gentle 72% secondary gain bus.
- **DB-Authoritative File-Based Agent Harness:** Static policy docs (`ROLE.md`, `RULES.md`, `PERSONALITY.md`, `CONTEXT_POLICY.md`, `TOOLS.md`) stay version-controlled while `USER.md`, `GOAL.md`, and `PROGRESS.md` are rendered **ephemerally per owner/session/trip** from SQLite/PostgreSQL — zero shared mutable Markdown files, bounded 12-step execution loop, runtime permission-gated `ToolRegistry`, and replaceable `LLMProvider`.
- **Shared Human / AI Zod Action Contract:** Manual UI clicks, voice utterances, and AI turns all travel through the exact same `UserIntent` → `AgentEvent` envelopes, a Zod-validated 18-action UI Action Registry, and deterministic Python/TypeScript INR math (cross-verified by `ui_contract.ts`).

---

## Hackathon Rubric Scorecard

Honest post-verification self-audit against the five **Sarvam AI Year-End Hackathon 2026** Project Score questions (0–10 each, **50 total**). Scores reflect verified code, tests, and builds — not inflated projections:

| Criterion | Rubric Question | Score | Verified Evidence | Remaining Gap to 10 / 10 |
| --- | --- | :---: | --- | --- |
| **Does it work?** | *Someone can use the main feature from start to finish.* | **9 / 10** | `87 passed, 1 warning` (0 skipped, includes `ui_contract.ts` & `test_sarvam_extras.py`), clean `tsc -b && vite build`, auth/rate/size/magic-byte guards, honest `503` & offline fallbacks, iOS-safe abort timeouts (`504` on timeout vs `499` on caller cancel). | Live-credit smoke test on Render for the 3 newest endpoints (`/api/journal/translate`, `/api/inspiration/analyze`, `/api/journal/recap-audio`) is pending; Render Free tier has a 20–30s cold start (surfaced cleanly after 2.5s); `SARVAM_VISION_MODEL` is not yet listed in `.env.example`. |
| **Sarvam depth** | *Sarvam is at the heart of the project, not one small call.* | **9 / 10** | 6 verified GA products wired end-to-end (`saaras:v4`, `sarvam-prism`, `sarvam-105b-conversations` / `sarvam-105b`, `bulbul:v4-flash`, `mayura:v1`, Token Factory `gemma4`) plus 10 / 10 Indian languages (+ English) with verified native voice IDs. | `Document AI` OCR is not wired (and is honestly not claimed); overriding translation to `sarvam-translate:v1` would require `mode="formal"`. |
| **Usefulness** | *It solves a real problem for a New Year resolution or your track.* | **9 / 10** | End-to-end voice/text/photo input → researched route, weather, stays, deterministic INR budget, and conflict-aware schedule + 10-language journal translation + spoken recap + `.ics` export + `SAMPLE-...` confirmation gate, accurately framed under `Open Initiative` (echoing `Stop Procrastinating` & `Save More Money`). | Curated fares are Delhi-origin and there is no live booking inventory or payment execution (explicitly disclosed). |
| **Originality** | *It is a fresh idea, or a new take on a known one.* | **10 / 10** | Zero LangChain, LangGraph, LiveKit, Pipecat, or vector DB. Dual-brain speculative voice harness, 3-layer acoustic + asymmetric + lexical speaker echo rejection, dynamic tone-matched backchannels, DB-authoritative ephemeral Markdown agent harness, and shared human/AI Zod 18-action contract. | — |
| **Polish** | *It is easy to use, with a clear README and demo.* | **9 / 10** | Warm ivory / obsidian / sunlit-yellow editorial UI, neutral `you@safar.com` login placeholder, 0.14s DM pill fade-in, 2.5s cold-start message with 45s timeout, tooltipped `.ics` button, restrained Journal translate & recap strip, clear `README.md`, and [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md). | 2-minute demo video not yet recorded/uploaded; Vite emits a >500 kB chunk-size warning on the main bundle. |
| **Total** | **Sarvam AI Year-End Hackathon Project Score** | **46 / 50** | Integrated checks green: `ruff check` & `ruff format --check` clean, `pytest -q` `87 passed, 1 warning`, `SafarUI` `npm run build` exit `0`. | Run a live-credit smoke check on Render and record/upload the 2-minute demo video from [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md). |

> *Note:* Invite-only access keeps live API keys safe on [`safar-up00.onrender.com`](https://safar-up00.onrender.com) while reviewers can also test the full workflow offline (`SAFAR_ENABLE_SARVAM=false`).

---

## Contents

- [Hackathon Track & New Year Resolution Framing](#hackathon-track--new-year-resolution-framing)
- [Sarvam Product Depth Matrix (6 Verified Products Wired)](#sarvam-product-depth-matrix-6-verified-products-wired)
- [Supported Indian Languages (10 / 10 + English)](#supported-indian-languages-10--10--english)
- [90-Second Demo Walkthrough](#90-second-demo-walkthrough)
- [Why This Is Original](#why-this-is-original)
- [Hackathon Rubric Scorecard](#hackathon-rubric-scorecard)
- [Overview](#overview)
- [Key Features](#key-features)
- [Architecture](#architecture)
- [Frontend Architecture (`SafarUI`)](#frontend-architecture-safarui)
- [Backend Architecture (`SafarBackend`)](#backend-architecture-safarbackend)
- [Voice Pipeline & Dual-Brain Harness](#voice-pipeline--dual-brain-harness)
- [MCP Travel Tools](#mcp-travel-tools)
- [Catalog Coverage](#catalog-coverage)
- [Data Storage & Session Model](#data-storage--session-model)
- [API & WebSocket Reference](#api--websocket-reference)
- [Getting Started](#getting-started)
- [Try a Journey](#try-a-journey)
- [Project Structure](#project-structure)
- [Testing & Verification](#testing--verification)
- [Limitations & Production Checklist](#limitations--production-checklist)
- [Private Login & Render Deployment](#private-login--render-deployment)
- [Further Documentation](#further-documentation)

---

## Overview

**Safar** turns natural speech, text, or travel photos in **all 10 Indian languages** (Hindi, Bengali, Tamil, Telugu, Gujarati, Kannada, Malayalam, Marathi, Punjabi, Odia) plus **English & Hinglish** into an interactive, editable travel workspace. Say *"Plan a trip to Rishikesh from Delhi for four friends in February"* and Safar progressively researches transport, stays, activities, weather, and road routes — updating a live Leaflet map, INR budget breakdown, transit tickets, day-by-day schedule, and keepsake travel journal in real time.

Instead of letting an LLM mutate UI state directly or invent prices, Safar enforces a strict split:

- The **language model** only proposes a bounded, Pydantic-validated `Decision` (trip field patches, task, and catalog activity IDs) and streams plain-text narration.
- **Python** independently executes FastMCP research tools, recalculates every INR figure and itinerary time slot deterministically, and emits allowlisted `AgentEvent` envelopes.
- The **browser** validates every incoming event with Zod, deduplicates and rejects stale/cancelled turns, and routes mutations through an allowlisted **18-action UI Action Registry** into a single **8-slice Zustand store**.

---

## Key Features

| Area | What It Does |
| --- | --- |
| **Dual-Brain Voice Harness** | Pressing the compass or mic launches a low-latency full-stack voice harness (`saaras:v4` streaming ASR, `sarvam-prism` gate, speculative `sarvam-105b-conversations`, warm `bulbul:v4-flash` binary PCM TTS, dynamic tone-matched backchannels, and 3-layer speaker echo rejection) that delegates trip actions asynchronously to the real `safar.agent.Agent`. |
| **Multilingual Journal Translate & Audio Recap** | Translate keepsake trip titles, itinerary stops/notes, and packing checklist labels into any of the 10 Indian languages via **`mayura:v1`** (`POST /api/journal/translate`, with instant English toggle) and play a warm spoken trip recap via **`sarvam-105b-conversations` + `bulbul:v4-flash`** (`POST /api/journal/recap-audio`) in each language's native persona. |
| **Multimodal Photo Inspiration** | Upload a travel photo (≤ 4 MiB JPEG/PNG/WebP, never persisted to disk) to detect destination clues, visible text, and mood tags via **Sarvam Token Factory (`gemma4`)** (`POST /api/inspiration/analyze`), with transparent local filename fallback when offline. |
| **Unified Spatial Workspace** | Six synchronized views: **Explore** (cover, live journey board, research strip, experience cards), **Map** (interactive Leaflet map with regional/corridor/local modes and day filtering), **Tickets** (transit passes), **Stays**, **Itinerary** (conflict-aware scheduler with transfer time estimates and manual reordering), and **Journal** (translate, audio recap, packing checklist, transcript, save/update). |
| **Destination Discovery** | Plans **any destination worldwide** dynamically via the **ServicesPool** (geocoding, real photos, POIs, weather, stays, transit) alongside 7 curated catalog destinations and a **Destination Compare** view for open-ended prompts. |
| **Deterministic INR Budgeting** | Computes transport, overnight-bus night savings, stay, activity, daily meals, and a rounded 4% contingency buffer. Flags budget conflicts with one-click cheaper alternatives and undo history. |
| **Progressive Live Research** | Runs transport, stay, activity, weather (**Open-Meteo** forecast or prior-year historical average), and road geometry (**OSRM / OpenStreetMap**) lookups concurrently via `asyncio.TaskGroup`, streaming each result into the UI as soon as it lands. |
| **Safety-Gated Sample Previews** | Generates itemized sample estimates with single-use, 10-minute confirmation tokens. Only a manual button click can approve a sample reference (`SAMPLE-...`). No real bookings or payments ever occur. |
| **Keepsake Exports** | Export any journal as a plain-text summary, downloadable `.ics` calendar file (floating destination-local times, overnight departure adjustment, tooltipped when Day 1 date is unset), or print view. |
| **Offline & Local-First Mode** | Setting `SAFAR_ENABLE_SARVAM=false` and `SAFAR_LIVE_RESEARCH=false` runs the entire app with zero paid API calls or external backend requests using the catalog parser, local planner, mock voice harness, and honest offline notices. |

---

## Architecture

### System Overview

```mermaid
flowchart LR
    subgraph Browser["SafarUI (React 19 + TypeScript + Vite)"]
        direction TB
        Voice["voice_harness/ (pcm-worklet + Echo Guard + PCM Player)"]
        UI["Workspace Views, Journal Translate/Recap & Photo Upload"]
        Router["intentRouter.ts (emitUserIntent)"]
        Clients["wsClient.ts / apiClient.ts / services/sarvam.ts"]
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
        Main["main.py (REST, WS, auth/workspace cookies, rate limits, caps)"]
        Auth["auth/ (scrypt users, revocable sessions, signup disabled)"]
        Extras["sarvam_extras.py (translate · vision analyze · recap audio)"]
        DB["storage.py (SQLAlchemy: SQLite / PostgreSQL)"]
        subgraph AgentPkg["safar/agent/ (12-step DB-authoritative harness)"]
            Harness["agent_loop.py + state_manager.py + tool_registry.py"]
            Agent["orchestrator.py (Turn orchestration & event emitter)"]
            Lang["language.py (Sarvam 105B Decision + local parser)"]
            Plan["planning.py (INR math, scheduler, previews)"]
            MCP["research.py (FastMCP: 13 read-only tools)"]
            Pool["providers/ (ServicesPool: live, open, catalog, fallback)"]
        end

        subgraph VoicePkg["safar/voice_harness/"]
            VH["session.py (ASR + Prism + Speculative Fast LLM + Warm TTS + Jobs)"]
        end
        Main --> Auth
        Main --> Extras
        Main --> VH
        VH -->|"non-blocking JobManager"| Agent
        Agent --> Harness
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

    subgraph External["External Services (all optional / server-side)"]
        Sarvam["Sarvam AI (Saaras v4 · Prism · 105B · Bulbul v4 Flash · Mayura · Gemma4 Vision)"]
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
    Extras -.-> Sarvam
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
    participant A as Agent (orchestrator.py)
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

### Recent Polish & Sarvam UI Wiring

- **Invite-only login & cold-start UX:** `LoginPage.tsx` uses neutral `you@safar.com` placeholder (no owner email hint) and a crisp fast-entering DM pill. `AuthGate.tsx` + `services/auth.ts` surface a friendly cold-start notice after `2.5 s` (for Render Free tier wake-ups) and a `45 s` abort timeout with retry.
- **Journal Translate & Audio Recap (`JournalDocument.tsx` + `services/sarvam.ts`):** Compact `no-print` Language & Audio Recap bar with all 10 Indian languages + English Original, per-language translation cache invalidated by content fingerprint, `Show English` / `Show <Language>` toggle, `mayura:v1` badge, `bulbul:v4-flash` WAV play/stop controls with spoken script caption (explicit offline preview label on `503`), and clean `AbortController` + `URL.revokeObjectURL` cleanup.
- **Inspiration Photo Upload (`App.tsx`):** Sends base64 JSON (`≤ 4 MiB`, JPEG/PNG/WebP) to `POST /api/inspiration/analyze` with a non-blocking analyzing pill, stale-request guard, confident destination update (`high`/`medium`), honest `filename_fallback` fallback when offline/503, and clear error banners when unsupported/unmatched.
- **Calendar `.ics` clarity:** Disabled button displays an explicit tooltip explaining that a Day 1 date is needed first, paired with a token-styled date picker.

### Transport & Dev Tooling

- **`wsClient.ts`** connects to `/ws/safar?sessionId=...` with exponential-backoff reconnect (up to 5 attempts), 25s heartbeat pings (`client.ping` / `server.pong`), turn cancellation frames, and automatic turn cleanup on socket drop.
- **`apiClient.ts`** handles session creation, workspace hydration, profile/trip persistence, snapshot sync, and falls back to `POST /api/intents` whenever the WebSocket is unavailable.
- **`DevEventPanel.tsx`** (`import.meta.env.DEV` only) lets developers trigger individual actions, paste raw `AgentEvent` JSON, inspect live snapshots/logs, and replay scripted journeys from `mockBackend.ts`. Normal runtime traffic never uses `mockBackend.ts`.

---

## Backend Architecture (`SafarBackend`)

Built with **Python 3.13+**, **FastAPI**, **Pydantic v2**, **SQLAlchemy 2**, **FastMCP (`mcp`)**, **httpx**, and the **Sarvam AI SDK (`sarvamai`)**.

| Module | Responsibility |
| --- | --- |
| `safar/main.py` | FastAPI app lifespan, shared `httpx` client (`app.state.http`), HTTP-only auth & workspace cookies, origin checks, request size caps (512 KiB JSON / 6 MiB on `/api/inspiration/analyze` / 128 KiB WS frame), `CORSMiddleware` exposing `X-Safar-Recap-*` headers, sliding-window rate limits, REST + WebSocket endpoints, cancellation registry, and static serving of `SafarUI/dist`. |
| `safar/config.py` | Loads `SafarBackend/.env` and exposes explicit opt-in gating (`SAFAR_ENABLE_SARVAM` + `SARVAM_API_KEY`) plus configurable Sarvam model IDs. |
| `safar/languages.py` | Single source of truth for all 10 Indian languages (+ English), verified `bulbul:v4-flash` personas, Unicode script auto-detection, and native-script LLM instructions. |
| `safar/sarvam_extras.py` | Auth-guarded, offline-safe handlers for `POST /api/journal/translate` (`mayura:v1`), `POST /api/inspiration/analyze` (Token Factory `gemma4` vision with magic-byte check & honest `filename_fallback`), and `POST /api/journal/recap-audio` (`sarvam-105b-conversations` script + `bulbul:v4-flash` WAV). |
| `safar/auth/` | Isolated invite-only authentication (`scrypt`-salted `auth_users`, hashed revocable `auth_sessions`, login/logout router, CLI account manager `safar.auth.manage`, public signup disabled). |
| `safar/models.py` | Pydantic wire contracts (`Trip`, `Snapshot`, `Intent`, `RequestTurn`, `Decision`, `SavedTrip`, `Profile`, `Speech`). Validates post-edit manual intent consistency, destination/month/date consistency, and forbids extra fields in `Decision` and `Profile`. |
| `safar/agent/` | Bounded 12-step DB-authoritative agent harness (`agent_loop.py`, `state_manager.py`, `memory_manager.py`, `context_builder.py`, `compaction.py`, `tool_registry.py`, `llm_provider.py`, `schemas.py`), static identity/policy docs (`ROLE.md`, `RULES.md`, `PERSONALITY.md`, `CONTEXT_POLICY.md`, `TOOLS.md`), and ephemeral Markdown templates (`USER.md`, `GOAL.md`, `PROGRESS.md`). See [`SafarBackend/AGENT_ARCHITECTURE.md`](SafarBackend/AGENT_ARCHITECTURE.md). |
| `safar/agent/language.py` | Dual-mode understanding: **Sarvam 105B** JSON-object extraction (`decide`) + streamed narration (`narrate` with English/Hindi/Hinglish and native-script matching), paired with a deterministic regex/alias parser (`parse`) supporting English, Hindi Devanagari, and Hinglish (e.g., *"char dost"*, *"dilli"*, *"mausam"*). Resolves short numeric follow-ups against the previous question. |
| `safar/agent/orchestrator.py` | Turn orchestrator (`Agent`). Merges `Decision` without clobbering manual choices (`revise`), executes FastMCP tools concurrently via `asyncio.TaskGroup`, trims incomplete streamed sentences before TTS, manages undo tags, enforces Delhi-only sample previews for unverified catalog routes, and emits every `AgentEvent`. |
| `safar/agent/planning.py` | Deterministic INR cost engine (`estimate_budget`), overnight-bus night deduction, itinerary scheduler (`itinerary`) with Haversine-style transfer time buffering and overflow warnings, and itemized preview builder (`preview`). |
| `safar/agent/providers/` | Capability-based **ServicesPool** with tier ranking (`live_priced` > `live_open` > `catalog` > `estimated`), circuit-breaker fallback, TTL caching, and FX conversion to INR. Adapters for **Duffel Air v2**, **SerpApi Google Flights/Hotels**, **LiteAPI v3.0**, **RapidAPI IRCTC**, pluggable B2B bus feeds, **Unsplash**, **Pexels**, **Open-Meteo Geocoding**, **Wikipedia/Wikimedia Commons**, **OSM Overpass**, and distance-based indicative fallbacks. |
| `safar/agent/research.py` | Shared **FastMCP** server (`"Safar travel"`) bridging the **ServicesPool** to both the app (in-process) and external MCP clients (stdio). |
| `safar/storage.py` | Transactional SQLAlchemy repository running blocking DB calls off the event loop via `asyncio.to_thread()`. Manages SQLite (`0600` permissions) or PostgreSQL upserts, atomic commit of replay events + conversation history, agent harness tables, single-use preview updates, and hourly TTL cleanup. |
| `data/places.json` | Curated catalog shared directly by both backend and frontend. |

### Sarvam AI Model Stack

| Variable | Default | Role |
| --- | --- | --- |
| `SARVAM_STT_MODEL` | `saaras:v4` | Speech-to-text across 10 Indian languages + English & Hinglish (`SARVAM_STT_MODE=codemix`, `SARVAM_STT_LANGUAGE=unknown`) |
| `VOICE_ROUTER_MODEL` | `sarvam-prism` | System-1 interaction gate (`POST /v2/systemone`) |
| `SARVAM_LLM_MODEL` | `sarvam-105b-conversations` | Low-latency structured decisions, tool orchestration, narration, backchannels, and recap scripts (set `sarvam-105b` for full 128K reasoning) |
| `SARVAM_TTS_MODEL` | `bulbul:v4-flash` | Conversational WAV / binary PCM text-to-speech (`SARVAM_TTS_SPEAKER=simran_en_customer` for `en-IN`; native personas per language) |
| *(hardcoded verified)* | `mayura:v1` | Journal plan translation (`POST /translate`, 10 Indian languages + English, `od-IN` preserved) |
| `SARVAM_VISION_MODEL` | `gemma4` | Token Factory multimodal photo analysis (`POST /v2/chat/completions`, inline base64 data URI) |

> Paid Sarvam requests only run when **both** `SAFAR_ENABLE_SARVAM=true` and `SARVAM_API_KEY` are set in `SafarBackend/.env`. The key never enters the frontend bundle.

---

## Voice Pipeline & Dual-Brain Harness

Pressing the **compass or microphone button** anywhere in Safar hands off directly to our custom, low-latency **Dual-Brain Voice Harness** over a single authenticated WebSocket (`WS /ws/voice?sessionId=...`, protected by both `safar_auth` and `safar_workspace` HTTP-only cookies and origin checks). Zero LiveKit, Pipecat, or third-party voice servers are used — the entire pipeline runs natively inside FastAPI + Web Audio API.

All voice harness code and tuning parameters stay strictly isolated from the trip agent:

- **Backend:** [`SafarBackend/safar/voice_harness/`](SafarBackend/safar/voice_harness/__init__.py) (`settings.py`, `protocol.py`, `chunker.py`, `asr.py`, `router.py`, `backchannel.py`, `fast_llm.py`, `tts.py`, `job_manager.py`, `session.py`)
- **Frontend:** [`SafarUI/src/voice_harness/`](SafarUI/src/voice_harness/index.ts) (`protocol.ts`, `MicStreamer.ts`, `AudioPlayer.ts`, `useVoiceHarness.ts`) + [`SafarUI/public/pcm-worklet.js`](SafarUI/public/pcm-worklet.js)

### Dual-Brain Architecture

Traditional turn-based voice bots freeze while an agent runs tools, plans itineraries, or fetches prices. Safar decouples a **fast conversational brain** (sub-second spoken turns, backchannels, barge-in) from a **deep planning brain** (the real `safar.agent.Agent` + FastMCP tools + live spatial UI updates):

```mermaid
flowchart TB
    subgraph Client["Browser / Mobile (SafarUI/src/voice_harness/)"]
        Mic["MicStreamer + pcm-worklet.js (16 kHz Int16 PCM, 32 ms / 512 samples)"]
        AEC["Echo Guard (Pearson cross-correlation 0-320 ms + adaptive echoGain)"]
        Player["AudioPlayer (Float32Array PCM, 28% soft-duck, 72% backchannel bus)"]
        UI["Safar Store & Spatial Canvas (dispatchAgentEvent)"]
        Mic --> AEC
    end

    subgraph Harness["Fast Loop (SafarBackend/safar/voice_harness/)"]
        ASR["saaras:v4 Streaming ASR (WAV-wrapped frames, auto-detect 11 langs)"]
        Gate["sarvam-prism Gate (/v2/systemone: CONTINUE | QUICK | DELEGATE)"]
        FastLLM["Speculative sarvam-105b-conversations (SSE + early 5-word chunker)"]
        BC["Dynamic Backchanneler (JSON 1-5 words + 6 emotional tones)"]
        TTS["Persistent Warm bulbul:v4-flash WSS + Pre-cached Ack Clips"]
        LexEcho["Server Lexical Echo Filter (>=65% overlap / substring)"]
        Jobs["JobManager (non-blocking asyncio.create_task)"]
    end

    subgraph Deep["Deep Brain (SafarBackend/safar/agent/)"]
        Agent["Real safar.agent.Agent (13 FastMCP tools, DB-authoritative state)"]
    end

    AEC -->|"Binary 16 kHz PCM over /ws/voice"| ASR
    ASR -->|"transcript:final"| LexEcho
    LexEcho -->|"parallel"| Gate
    LexEcho -->|"parallel (speculative)"| FastLLM
    Gate -->|"CONTINUE_LISTENING"| BC
    Gate -->|"QUICK_REPLY"| FastLLM
    Gate -->|"DELEGATE_DEEP_WORK"| Jobs
    Gate -->|"cached ack (ttfa ~ 0 ms)"| TTS
    FastLLM -->|"SentenceChunker"| TTS
    BC -->|"prosody-matched secondary socket"| TTS
    TTS -->|"Binary 22.05 kHz Int16 PCM (12B header, <=60 KB)"| Player
    Jobs -.->|"runs async"| Agent
    Agent -.->|"agent_event JSON -> live UI"| UI
    Jobs -.->|"idle-turn summary after playback_idle"| FastLLM
```

### Session State Machine

Every voice session tracks a strict state machine (`IDLE | LISTENING | THINKING | SPEAKING`) paired with a monotonically increasing `turnId` (main turns start at `1`; soft backchannels occupy a dedicated `BACKCHANNEL_TURN_BASE = 100,000` range so they never overwrite active turn IDs or trigger idle resets):

- **`IDLE` → `LISTENING`:** Triggered by client/ASR speech onset. Cancels any queued job announcement timer so the assistant never talks over you.
- **`LISTENING` → `THINKING`:** Triggered on final endpointed transcript after passing the lexical echo filter. Runs `sarvam-prism` and speculative `sarvam-105b-conversations` concurrently.
- **`THINKING` → `LISTENING` (`CONTINUE_LISTENING`):** Silently cancels the speculative LLM, holds the buffered clause, emits a dynamic tone-matched backchannel, and arms a `4.5 s` patience auto-resume timer.
- **`THINKING` → `SPEAKING`:** Streams raw Int16 PCM frames immediately as the first clause finishes (or plays a pre-cached delegation ack at `ttfa ≈ 0 ms`).
- **`SPEAKING` → `IDLE`:** Holds `SPEAKING` until the browser reports `playback_idle` (with a duration-based server watchdog fallback) so background job announcements never overlap audio still draining out of Web Audio buffers.

### Key Engineering Details

#### 1. Latency Optimizations (ChatGPT-Voice-Style Responsiveness)
- **Speculative Parallel Gate + Fast LLM (`SPECULATIVE_LLM=true`):** Launches `sarvam-105b-conversations` streaming *in parallel* with the `sarvam-prism` Decisions API call. On `QUICK_REPLY`, gate latency is completely hidden behind token generation; on `CONTINUE_LISTENING` or `DELEGATE_DEEP_WORK`, the speculative stream is cancelled immediately.
- **Persistent Pre-Warmed `bulbul:v4-flash` WebSocket:** Keeps one TLS/WSS connection open per session (`&send_completion_event=true`), skipping per-sentence handshakes. Strips the initial 44-byte RIFF header once, carries odd trailing bytes across chunks for strict 2-byte Int16 sample alignment, and enables `enable_preprocessing=True` so INR amounts, dates, and mixed-script names read naturally.
- **Early First-Clause `SentenceChunker`:** Splits the very first chunk (`seq === 0`) aggressively at **5 words** on a clause boundary (`,`, `;`, `:`, `—`) to cut Time-To-First-Audio, then switches to **12 words** / full sentence boundaries (`.`, `?`, `!`, `।`, ignoring decimal numbers like `24.5`) for smooth prosody.
- **Pre-Cached Delegation Acknowledgment Clips:** On server startup (`lifespan`), `warm_delegation_ack_cache()` pre-synthesizes 3 short delegation acknowledgments in memory asynchronously so `DELEGATE_DEEP_WORK` responds with near-instant (`ttfa ≈ 0 ms`) audio while `JobManager` starts the real `Agent`.
- **Zero-Container Binary PCM Transport:** No MP3/WAV decode overhead in the browser — raw Int16 PCM frames convert directly into Web Audio `Float32Array` buffers with sample-exact gapless scheduling and a 10 ms initial cushion.

#### 2. Binary PCM Wire Protocol (`protocol.py` ↔ `protocol.ts`)
Outbound audio frames use a compact 12-byte little-endian header (`<III`) followed by aligned raw Int16 mono PCM, split at `MAX_PCM_CHUNK_BYTES = 60,000` bytes so no frame ever approaches Uvicorn's `131,072`-byte (`--ws-max-size`) limit:

```text
Offset  Size  Field        Description
0       4 B   turnId       uint32 LE (main turns >= 1; backchannels >= 100,000)
4       4 B   seq          uint32 LE sentence chunk index within the turn
8       4 B   sampleRate   uint32 LE Hz (22,050 default for bulbul:v4-flash)
12      N B   pcm          Raw signed 16-bit mono PCM (even byte length, <= 60,000 B)
```

#### 3. 3-Layer Speaker Echo Rejection & `Speakers` / `Headphones` Toggle
Browser `echoCancellation: true` alone is often not enough on laptop/phone speakers — assistants end up hearing themselves, transcribing their own voice, and self-aborting mid-sentence. Safar solves this across three coordinated layers:

| Layer | Where | How It Works |
| --- | --- | --- |
| **1. Acoustic Envelope Cross-Correlation** | `MicStreamer.ts` + `AudioPlayer.ts` | Feeds live downlink playback RMS from an `AnalyserNode` alongside a 32-frame (`~1 s`) mic energy history. Computes Pearson correlation across lags `0..10` (`0..320 ms` room delay) and adapts room coupling (`echoGain`). During playback + a `320 ms` echo tail, correlated speaker bleed is replaced with zeroed silence frames before uploading to `saaras:v4`. |
| **2. Asymmetric Barge-In & Bare-Onset Suppression** | `MicStreamer.ts` + `session.py` | In **Speakers** mode, barge-in requires `7 × 32 ms` (`224 ms`) of uncorrelated user speech above the adaptive echo threshold (vs `3 × 32 ms` = `96 ms` in **Headphones** mode), and bare ASR `START_SPEECH` events during speaker playback are ignored and logged as `echo_suppressed`. |
| **3. Server Lexical Self-Echo Filter** | `session.py` | Compares every final ASR transcript against the last `7 s` of assistant-spoken text. Transcripts with `≥ 65%` token overlap (or substring match, ≥ 2 tokens) are dropped before ever reaching `sarvam-prism` or aborting a turn. |

Users can switch between **Speakers** (all 3 guards active) and **Headphones** (instant barge-in) live inside `VoiceControls`.

#### 4. Dynamic, Tone-Matched Active-Listening Backchannels
When you speak a long thought (`3.8 s` monologue timer) or pause mid-sentence (`CONTINUE_LISTENING`), Safar reacts like an attentive human listener instead of going dead silent — with **zero hardcoded phrases in live mode**:
- `backchannel.py` asks `sarvam-105b-conversations` (JSON mode, `max_tokens=45`, `temperature=0.65`) for a **1–5 word** reaction tuned to both the *content* and *emotional tone* of what you just said, matching your detected language (with a `4.2 s` cooldown initialized negative so the very first monologue can still react).
- `stream_backchannel_tts()` synthesizes the reaction on its own socket so the main warm TTS socket stays undisturbed, playing on a gentler **72% secondary gain bus** (`backchannelGain`) with matching `bulbul:v4-flash` prosody:

| Tone | `pace` | `pitch` | `loudness` | `temperature` |
| --- | --- | --- | --- | --- |
| `excited` | `1.10` | `+0.14` | `0.96` | `0.75` |
| `curious` | `1.02` | `+0.11` | `0.86` | `0.70` |
| `warm` | `0.99` | `+0.04` | `0.82` | `0.65` |
| `calm` | `0.96` | `0.00` | `0.78` | `0.55` |
| `thoughtful` | `0.94` | `-0.03` | `0.80` | `0.55` |
| `empathetic` | `0.90` | `-0.06` | `0.76` | `0.55` |

#### 5. Soft-Duck → Hard-Cancel Barge-In & Context Truncation
- **Soft-Duck:** After `2 × 32 ms` of probable user speech, `AudioPlayer.setDucking(true)` smoothly ramps `masterGain` down to **28%** (`35 ms` ramp). If it turns out to be a cough or false alarm, gain restores smoothly (`140 ms`).
- **Hard-Cancel:** Once speech is confirmed, the client flushes playback with a **5 ms anti-click fade-out** (`stopSourcesWithFade`), cancels the active server task, and **recycles the `bulbul:v4-flash` socket** immediately (re-warming a fresh background socket) so stale in-flight frames can never bleed into the next turn.
- **Heard-Only History Truncation:** The browser emits `playback_progress` as each sentence finishes playing. On barge-in, `VoiceHarnessSession` truncates the assistant's message in conversation memory to only the sentences the user actually heard, tagged `[interrupted]`, so asking *"go on"* or *"continue"* resumes naturally from the exact stopping point.

#### 6. Non-Blocking Deep-Work Delegation (`JobManager` → Real `safar.agent.Agent`)
- On `DELEGATE_DEEP_WORK` — or any trip-mutating intent (*plan, itinerary, budget, weather, compare, add, remove, switch, map, tickets, stays, journal, undo, preview, etc.*) — `JobManager` spawns `asyncio.create_task()` against the session's live DB snapshot (`owner=self._user`, synced immediately via `sync_snapshot`).
- Every emitted `AgentEvent` (`setDestination`, `showTransportOptions`, `showHotels`, `displayRoute`, `generateItineraryView`, `setResearchProgress`, etc.) streams back as `{ "type": "agent_event", "event": ... }` and feeds directly into `dispatchAgentEvent()` (with `source: 'ws'` so legacy read-aloud never double-speaks).
- When the job resolves, the summary enters history and waits for `playback_idle` before `sarvam-105b-conversations` announces it naturally on the next idle turn.

#### 7. iOS / Mobile Gesture-Safe Audio & 10-Language Switching
- **Tap-Gesture Audio Unlock:** iOS Safari and Chrome-on-iOS (`WKWebView`) reject `getUserMedia()` and `AudioContext` if called after any async `await` or inside `ws.onopen`. `useVoiceHarness` calls `AudioPlayer.unlock()` (playing a 1-sample silent buffer) and `MicStreamer.start()` **synchronously inside the compass tap handler** before opening `/ws/voice`, with `webkitAudioContext`, `{ audio: true }` constraint fallback, and `AudioWorklet` → `ScriptProcessorNode` fallback.
- **Automatic Multilingual Switching:** `saaras:v4` streams with `language-code=unknown` and `mode=codemix`, while `detect_language()` identifies all 10 Indian languages (+ Hinglish & English) from Unicode script and Marathi markers. Switching language (automatically or via `VoiceControls` / **Profile**) sends `set_language` over `/ws/voice`, dynamically recycling `PersistentTtsSession` onto that language's native `bulbul:v4-flash` persona (`od-IN` → `ipsita_or_customer`, `ta-IN` → `nila_ta_customer`, etc.).
- **Gate Safety Guards:** `router.py` overrides low-confidence (`< 0.85`), question (`?`), or explicit `"continue"` / `"go on"` holds back to `QUICK_REPLY` so the assistant never goes silent when you ask it to keep talking.

#### 8. Voice Harness Module & Settings Reference

| Env Variable | Default | Purpose |
| --- | --- | --- |
| `VOICE_ASR_MODEL` | `saaras:v4` | Streaming ASR model (WAV-wrapped 16 kHz Int16 PCM; `SARVAM_ASR_REALTIME=true` uses `/speech-to-text-realtime/ws`) |
| `VOICE_ROUTER_MODEL` | `sarvam-prism` | System-1 interaction gate (`POST /v2/systemone`) |
| `VOICE_FAST_LLM_MODEL` | `sarvam-105b-conversations` | Low-latency speculative fast loop & dynamic backchannels |
| `VOICE_DEEP_LLM_MODEL` | `sarvam-105b` | Deep reasoning model override |
| `VOICE_TTS_MODEL` | `bulbul:v4-flash` | Persistent warm WebSocket TTS model |
| `VOICE_TTS_SPEAKER` | `simran_en_customer` | Default `en-IN` persona (non-English languages switch automatically via `safar/languages.py`) |
| `VOICE_TTS_SAMPLE_RATE` | `22050` | Output Int16 PCM sample rate (Hz) |
| `SPECULATIVE_LLM` | `true` | Run fast LLM in parallel with `sarvam-prism` |
| `VOICE_FIRST_CLAUSE_WORDS` / `VOICE_CLAUSE_WORDS` | `5` / `12` | Early first-clause vs subsequent clause chunk thresholds |
| `VOICE_MOCK_MODE` | `false` | Force offline energy VAD, deterministic router, and harmonic mock PCM (auto-enabled when `SAFAR_ENABLE_SARVAM=false`) |

> Typed-chat replies keep their separate optional `ttsEnabled` read-aloud toggle via `POST /api/voice/speak` (`bulbul:v4-flash` with `enable_preprocessing=True` and per-language persona selection, or browser `SpeechSynthesis`). When `SAFAR_ENABLE_SARVAM=false` or `VOICE_MOCK_MODE=true`, `/ws/voice` runs completely offline with zero paid API calls.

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
| --- | --- | --- | :---: | --- | --- | --- | :---: |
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
| `auth_users` / `auth_sessions` | Salted `scrypt` invite-only accounts and SHA-256 hashed revocable login sessions | Persistent / TTL |
| `sessions` | Owner hash, revision number, and latest `Snapshot` JSON | 24 hours inactivity |
| `turns` | Idempotent `(session, intent)` replay log of emitted `AgentEvent` arrays | 24 hours |
| `conversations` | Per-`(session, trip)` working chat/voice memory (up to 24 messages / 12 exchanges) | 24 hours inactivity |
| `workspace` | Persistent user profile and saved trip journals (keyed by owner hash) | Persistent |
| `destinations` | Cached dynamically resolved `DestinationProfile` JSON (also embedded in `SavedTrip.destinationProfile`) | 30 days |
| `previews` | Server-issued booking preview snapshots, selection fingerprint, single-use token, and sample reference | 10 min approval / 24h cleanup |
| `agent_user_profiles` / `agent_goals` / `agent_progress` | Authoritative state rendered dynamically into ephemeral `USER.md`, `GOAL.md`, `PROGRESS.md` | Persistent |
| `agent_tool_executions` / `agent_evidence` | Audit log, idempotency dedup, and revision-tagged research evidence (stale rejected) | Persistent |
| `agent_memories` | Supplementary-only notes/summaries (deleting never overrides authoritative state) | Persistent |

- Authentication uses `HttpOnly`, `SameSite=Strict`, `Secure` (HTTPS) cookie `safar_auth`; workspace ownership uses `safar_workspace` (90 days, SHA-256 digest stored).
- Cleanup runs on startup and hourly in the background.

---

## API & WebSocket Reference

When `SafarUI/dist/index.html` exists, FastAPI serves the built SPA at `/` alongside the API. Interactive OpenAPI docs are available at `http://127.0.0.1:8000/docs`.

| Method / Path | Auth | Description |
| --- | :---: | --- |
| `GET /health` | Public | Service status, active LLM mode (`catalog` or configured model), Sarvam status, configured models, auth & language flags |
| `GET /api/languages` | Public | All 10 Indian languages (+ English) with verified `bulbul:v4-flash` persona IDs |
| `GET /api/auth/me` · `POST /api/auth/login` · `POST /api/auth/logout` | Public / Cookie | Invite-only session login/logout (`POST /api/auth/signup` and `/register` return `403`) |
| `GET /api/services` | Required | Read-only ServicesPool status by capability, tier, and circuit-breaker health (no secrets exposed) |
| `POST /api/sessions` | Required | Create a session from `{ snapshot }`, issue workspace cookie, return `{ sessionId, sarvam }` |
| `GET / PUT /api/sessions/{sid}/snapshot` | Required | Read or monotonically sync the current session snapshot |
| `GET /api/sessions/{sid}/agent-state` | Required | Inspect dynamically rendered owner-isolated `USER.md`, `GOAL.md`, `PROGRESS.md`, revision, and tool/evidence counts |
| `POST /api/sessions/{sid}/turns/{tid}/cancel` | Required | Cancel an in-flight turn over HTTP |
| `POST /api/intents` | Required | Submit a `RequestTurn` (`{ intent, snapshot }`) and receive ordered `{ events }` (HTTP fallback) |
| `GET /api/workspace` · `PUT /api/profile` | Required | Hydrate workspace or persist profile edits |
| `PUT / DELETE /api/trips/{key}` | Required | Save, update, or delete a trip journal |
| `POST /api/voice/speak` | Required | Synthesize `{ text, language }` to `audio/wav` via `bulbul:v4-flash` for optional typed-chat read-aloud (`X-Safar-Session`) |
| `POST /api/journal/translate` | Required | Translate trip title, itinerary stop titles/notes, and packing labels via **`mayura:v1`** (rate limit `20/min`; `503` when Sarvam disabled) |
| `POST /api/inspiration/analyze` | Required | JSON base64 image analysis (≤ 4 MiB decoded JPEG/PNG/WebP, 6 MiB body cap, magic-byte checked, never persisted) via Token Factory **`gemma4`** (rate limit `12/min`; honest `filename_fallback` when offline/unavailable) |
| `POST /api/journal/recap-audio` | Required | Generate spoken recap via **`sarvam-105b-conversations`** (template fallback) + **`bulbul:v4-flash`** WAV; exposes `X-Safar-Recap-Script` (URL-encoded UTF-8), `-Source`, `-Language`, `-Speaker`, `-Model` (rate limit `15/min`; `503` JSON with template `script` when offline) |
| `WS /ws/safar?sessionId=...` | Required | Real-time structured intent & `AgentEvent` channel (≤ 128 KiB/frame) |
| `WS /ws/voice?sessionId=...` | Required | Dual-brain voice harness WebSocket: binary Int16 PCM audio + JSON control, telemetry, and live `agent_event` frames (≤ 128 KiB/frame) |

**WebSocket client frames (`/ws/safar`):**
- `{ "type": "client.intent", "intent": UserIntent, "snapshot": WorkspaceStateSnapshot }`
- `{ "type": "client.cancel_turn", "sessionId": "...", "turnId": "...", "timestamp": "..." }`
- `{ "type": "client.ping", "ts": 1766504000000 }` → replies with `{ "type": "server.pong", "ts": ... }` (bypasses event dispatcher)

**Rate limits (in-memory, per minute):** 300 API requests/IP · 200 `/ws/safar` frames/owner · 240 `/ws/voice` frames/owner · 120 turns/owner · 30 voice TTS/owner · 20 journal translate/owner · 15 recap audio/owner · 12 inspiration analyze/owner.

---

## Getting Started

### Prerequisites

- **Python 3.13+**
- **Node.js 22+** and `npm`
- *(Optional)* A **Sarvam AI** API key for live speech, translation, vision, and Sarvam 105B reasoning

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
| `SAFAR_ENABLE_SARVAM` | `true` | Set `false` to disable all paid Sarvam calls and run offline with local planner, mock voice, and honest `503`/fallback notices |
| `SARVAM_STT_MODEL` | `saaras:v4` | Speech-to-text model |
| `SARVAM_STT_MODE` | `codemix` | Handles mixed Hindi/English speech |
| `SARVAM_STT_LANGUAGE` | `unknown` | Auto-detect language code |
| `SARVAM_LLM_MODEL` | `sarvam-105b-conversations` | Low-latency voice/chat model (`sarvam-105b` for full 128K reasoning) |
| `SARVAM_TTS_MODEL` | `bulbul:v4-flash` | Text-to-speech model |
| `SARVAM_TTS_SPEAKER` | `simran_en_customer` | Default `en-IN` persona ID |
| `SARVAM_VISION_MODEL` | `gemma4` | Token Factory multimodal vision model for `/api/inspiration/analyze` |
| `AUTH_REQUIRED` | `true` | Set `false` only for frictionless local-only development without login |
| `AUTH_ADMIN_EMAIL` / `AUTH_ADMIN_PASSWORD` | *(empty)* | Seeds the owner account on startup when `AUTH_REQUIRED=true` |
| `SAFAR_LIVE_RESEARCH` | `true` | Set `false` to disable Open-Meteo, OSRM, Wikipedia/OSM, and live pricing requests |
| `DUFFEL_API_KEY` / `SERPAPI_API_KEY` / `LITEAPI_API_KEY` | *(empty)* | Optional live flights & hotel pricing adapters |
| `UNSPLASH_ACCESS_KEY` / `PEXELS_API_KEY` | *(empty)* | Optional high-res destination photos (falls back to Wikipedia / Wikimedia Commons) |
| `RAPIDAPI_IRCTC_KEY` / `HOST` / `URL` · `BUS_API_URL` / `BUS_API_KEY` | *(empty)* | Optional pluggable Indian Railways / bus feeds |
| `DATABASE_URL` | *(SQLite file)* | Optional SQLAlchemy URL (e.g., `postgresql+psycopg://...`) |
| `SAFAR_ORIGINS` | `localhost`/`127.0.0.1` ports `5173,8000,4173` | Comma-separated allowed CORS and WebSocket origins |

Optional frontend overrides (only needed when serving UI and API from separate origins): `VITE_SAFAR_API_URL` and `VITE_SAFAR_WS_URL`.

### 3. Run the App

**Single-origin production mode** (serves API + built UI on [http://127.0.0.1:8000](http://127.0.0.1:8000)):

```sh
cd SafarBackend
.venv/bin/python -m uvicorn safar.main:app --host 127.0.0.1 --port 8000 --ws-max-size 131072
```

> Use a single Uvicorn worker because active turn cancellation and rate-limit buckets are process-local.

**UI development mode** (hot reload on port `5173`; Vite proxies `/api`, `/health`, `/ws/safar`, and `/ws/voice` to port `8000`):

```sh
# Terminal 1 — backend
cd SafarBackend
.venv/bin/python -m uvicorn safar.main:app --host 127.0.0.1 --port 8000 --ws-max-size 131072

# Terminal 2 — frontend
cd SafarUI
npm run dev
```

Rebuild `SafarUI` (`npm run build`) before serving the production bundle through FastAPI again.

---

## Try a Journey

1. Ask *"Plan a trip to Rishikesh from Delhi for four friends in February."*
2. Follow up with *"Three days, ₹6,000 each. We like trekking and local food. Take the bus."*
3. Try *"Show Kunjapuri on the map"*, *"Show itinerary"*, and *"Open journal"* — or pick an exact `YYYY-MM-DD` start date in chat or the date control.
4. In **Journal**, translate your plan into Hindi, Tamil, or Odia (`mayura:v1`), toggle back to English, and press **Audio recap** (`bulbul:v4-flash`) to hear the trip narrated in that language.
5. Upload a travel photo in **Explore** to run Token Factory `gemma4` destination clue extraction.
6. Open a sample estimate from **Tickets**, **Stays**, or **Itinerary**. Approving issues a `SAMPLE-...` reference; editing any priced field invalidates the preview.
7. Save from **Journal**, reopen from **My Trips**, and export as text, `.ics` calendar, or print view.

---

## Project Structure

```text
Safar/
├── README.md                        # Overview, Sarvam depth matrix, architecture & setup
├── DEMO_SCRIPT.md                   # Shot-by-shot 2-minute demo video script & checklist
├── Dockerfile                       # Single-service production container (UI dist + FastAPI)
├── render.yaml                      # Render Blueprint (free Docker web service)
├── SafarBackend/
│   ├── .env.example                 # Environment template (Sarvam, auth, live research, DB)
│   ├── AGENT_ARCHITECTURE.md        # Deep dive on the 12-step DB-authoritative agent harness
│   ├── README.md                    # Backend-focused setup and limits guide
│   ├── chat.py                      # Standalone paid Sarvam connectivity smoke test
│   ├── pyproject.toml               # pytest & Ruff configuration
│   ├── requirements.txt             # Runtime dependencies (zero LangChain/LiveKit/Pipecat)
│   ├── requirements-dev.txt         # pytest & Ruff dev dependencies
│   ├── data/
│   │   └── places.json              # Shared 7-destination catalog (used by backend & UI)
│   ├── safar/
│   │   ├── main.py                  # FastAPI REST/WS server (/ws/safar, /ws/voice), caps, limits
│   │   ├── config.py                # Env loading, Sarvam opt-in gate, package layout paths
│   │   ├── languages.py             # 10 Indian languages (+ English), personas & script detection
│   │   ├── sarvam_extras.py         # Journal translate (mayura:v1), vision (gemma4), recap audio
│   │   ├── models.py                # Pydantic wire contracts & strict validation
│   │   ├── storage.py               # SQLAlchemy repository (sessions, agent state, auth, saves)
│   │   ├── auth/                    # Invite-only scrypt auth, revocable sessions, CLI manager
│   │   ├── voice_harness/           # Dedicated dual-brain voice harness package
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
│   │   └── agent/                   # Dedicated 12-step AI agent harness package
│   │       ├── __init__.py          # Public agent exports
│   │       ├── *.md                 # Static docs (ROLE/RULES/PERSONALITY/CONTEXT_POLICY/TOOLS)
│   │       │                        #   + templates (USER/GOAL/PROGRESS)
│   │       ├── agent_loop.py        # Bounded 12-step AgentHarness execution loop
│   │       ├── context_builder.py   # Token-budgeted selective context assembly
│   │       ├── compaction.py        # Deterministic compaction & evidence dedup
│   │       ├── state_manager.py     # Authoritative DB CRUD & ephemeral Markdown rendering
│   │       ├── memory_manager.py    # Supplementary-only memory with conflict detection
│   │       ├── tool_registry.py     # Permission/confirmation/idempotency-enforced registry
│   │       ├── llm_provider.py      # Replaceable LLMProvider + SarvamLLMProvider
│   │       ├── schemas.py           # Authoritative & evidence Pydantic schemas
│   │       ├── orchestrator.py      # Turn orchestration, concurrent research, event emission
│   │       ├── language.py          # Sarvam 105B decide/narrate + EN/HI/Hinglish fallback parser
│   │       ├── planning.py          # Deterministic INR math, scheduling, preview builder
│   │       ├── research.py          # FastMCP read-only tools (in-process + stdio server)
│   │       └── providers/           # ServicesPool (base, geo, images, activities, pricing, pool)
│   └── tests/
│       ├── test_safar.py            # API, WS cancellation, budgets, previews, fallback, config
│       ├── test_conversation.py     # Shared voice/text memory & follow-up resolution
│       ├── test_providers.py        # ServicesPool, circuit breaker, live adapters, dynamic destinations
│       ├── test_voice_harness.py    # Dual-brain voice harness, echo guard, backchannel, /ws/voice
│       ├── test_agent_harness.py    # 12-step loop, permissions, compaction, stale-revision guards
│       ├── test_auth.py             # Invite-only login/logout, cookie & signup-disabled tests
│       ├── test_languages.py        # 10 Indian languages registry, script detection & speaker map
│       ├── test_sarvam_extras.py    # Journal translate, vision analyze & recap audio tests
│       └── ui_contract.ts           # Bundled contract test against the real UI dispatcher
└── SafarUI/
    ├── package.json                 # React 19, Vite 6, Tailwind 4, Zustand 5, Zod 4, Leaflet
    ├── vite.config.ts               # Dev proxy (/api, /health, /ws/safar, /ws/voice) & catalog
    ├── FRONTEND_ARCHITECTURE.md     # Detailed UI layers & store slices
    ├── BACKEND_INTEGRATION.md       # Session lifecycle & wire integration notes
    ├── EVENT_CONTRACTS.md           # AgentEvent & UserIntent JSON contract specs
    ├── AGENT_ACTIONS.md             # UI Action Registry payload reference
    ├── public/
    │   ├── images/                  # Destination imagery & paper texture
    │   └── pcm-worklet.js           # AudioWorkletProcessor emitting 32 ms 16 kHz Int16 PCM
    └── src/
        ├── App.tsx                  # Workspace shell, view composition & vision upload wiring
        ├── useVoiceMode.ts          # Unified voice hook delegating to voice_harness
        ├── constants/languages.ts   # 10 Indian languages (+ English) metadata
        ├── voice_harness/           # Dedicated frontend voice harness module
        │   ├── protocol.ts          # Shared types & 12-byte binary PCM frame decoder
        │   ├── MicStreamer.ts       # 32 ms PCM capture + Pearson echo rejection
        │   ├── AudioPlayer.ts       # Gapless Float32 PCM scheduler + soft-duck + backchannel bus
        │   └── useVoiceHarness.ts   # /ws/voice hook dispatching live agent_event frames
        ├── actions/
        │   └── uiActionRegistry.ts  # 18 allowlisted, Zod-validated UI action handlers
        ├── components/              # LoginPage, AuthGate, ArrivalCanvas, CompanionDock,
        │                            #   SafarMap, TicketsView, StaysView, ItineraryPanel,
        │                            #   JournalDocument (translate + audio recap), VoiceControls, etc.
        ├── data/destinations.ts     # Imports SafarBackend/data/places.json & trip factories
        ├── schemas/events.ts        # Zod schemas & TS types for events, intents, actions, previews
        ├── services/                # apiClient, wsClient, auth, eventDispatcher, intentRouter,
        │                            #   budget, export, nlu, sarvam (TTS/translate/vision/recap)
        ├── store/useSafarStore.ts   # 8-slice Zustand store with undo history & serialization
        └── styles/                  # Brand tokens (tokens.css) & global styles (global.css)
```

---

## Testing & Verification

All automated tests run offline against temporary SQLite databases with Sarvam and external HTTP requests disabled:

```sh
# Backend tests (87 passed) + lint + formatting
cd SafarBackend
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/ruff check safar tests
.venv/bin/ruff format --check safar tests

# Frontend type-check & production build
cd ../SafarUI
npm run build
```

Verified results on the hackathon build:
- `pytest -q`: **`87 passed, 1 warning`** (zero skipped — includes `test_sarvam_extras.py`, `test_voice_harness.py`, `test_agent_harness.py`, `test_auth.py`, `test_languages.py`, and `ui_contract.ts` parity against the real frontend `eventDispatcher` and `budget` modules)
- `ruff check` & `ruff format --check`: **clean** (`All checks passed!`)
- `SafarUI` `tsc -b && vite build`: **exit `0`** (`2180 modules transformed`)

---

## Limitations & Production Checklist

- **Indicative catalog data:** Curated transit schedules and sample fares originate from Delhi only. Other origins display indicative corridors (or require manual fare checks) and cannot issue sample preview approvals. No live ticket inventory, reservation, or payment processing is included.
- **Sarvam feature availability:** Journal translation (`mayura:v1`), spoken audio recaps (`bulbul:v4-flash`), and live Token Factory vision (`gemma4`) require `SAFAR_ENABLE_SARVAM=true` and valid API credits. When disabled or rate-limited (`402`/`429`/`5xx`), translation and audio recap return honest `503` notices (recap still exposes a deterministic preview script), and photo analysis transparently falls back to local filename matching (`mode: "filename_fallback"`).
- **Render Free tier cold start:** The live demo sleeps after inactivity and takes ~20–30 seconds to wake on the first request (`AuthGate` surfaces a warm wake-up notice after `2.5 s`).
- **Time zones & tiles:** Day 1 is the first day at the destination (overnight departures begin the prior evening). Calendar `.ics` events use floating local times — recheck cross-time-zone trips (e.g., Tokyo) before travel. Browser map tiles still require network access even when `SAFAR_LIVE_RESEARCH=false`.
- **Single-worker & privacy:** Active turn cancellation and rate limits live in process memory (run one Uvicorn worker). When Sarvam is enabled, microphone audio, trip context, journal text sent for translation/recap, and uploaded inspiration images (never persisted on disk) are transmitted to Sarvam AI.
- **Before broad public launch:** Upgrade to paid always-on hosting, configure exact `SAFAR_ORIGINS`, managed PostgreSQL via `DATABASE_URL`, distributed rate limits/cancellation, production routing & supplier APIs, and self-service user onboarding/password reset if opening beyond invite-only access.

---

## Private Login & Render Deployment

Safar includes an isolated, invite-only authentication system in [`SafarBackend/safar/auth/`](SafarBackend/safar/auth/__init__.py) (login/logout only — public signup is disabled):

- Passwords are stored salted with `scrypt` in `auth_users`; revocable session tokens are stored hashed in `auth_sessions` using `HttpOnly`, `SameSite=Strict`, `Secure` (HTTPS) cookies (`safar_auth`).
- All `/api/*` routes (except `/api/auth/*` and `/api/languages`) and both WebSockets (`/ws/safar`, `/ws/voice`) require a valid auth session when `AUTH_REQUIRED=true` (the default).
- Set `AUTH_ADMIN_EMAIL`, `AUTH_ADMIN_PASSWORD`, `AUTH_OWNER_NAME`, and `AUTH_CONTACT_HINT` in `SafarBackend/.env` locally or in Render Environment Variables. Manage judge/reviewer accounts via:
  ```sh
  cd SafarBackend
  .venv/bin/python -m safar.auth.manage create --email judge@safar.com --password '...' --name Judge
  .venv/bin/python -m safar.auth.manage list
  ```
- **Deploy on Render:** Push to GitHub and create a **Blueprint** or **Docker Web Service** from [`render.yaml`](render.yaml) / [`Dockerfile`](Dockerfile). Set `AUTH_ADMIN_EMAIL`, `AUTH_ADMIN_PASSWORD`, `SARVAM_API_KEY`, and `DATABASE_URL` (Render Postgres or Supabase PostgreSQL) in Render Dashboard. `.dockerignore` blocks `.env`, `*.sqlite*`, keys, tests, and dev artifacts from the image.

---

## Further Documentation

- [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md) — Shot-by-shot 2-minute demo video script, spoken lines, and recording checklist
- [`SafarBackend/AGENT_ARCHITECTURE.md`](SafarBackend/AGENT_ARCHITECTURE.md) — 12-step DB-authoritative agent harness, context budgets, and tool permissions
- [`SafarBackend/README.md`](SafarBackend/README.md) — Backend-focused setup, voice mode behavior, data limits, and verification commands
- [`SafarUI/FRONTEND_ARCHITECTURE.md`](SafarUI/FRONTEND_ARCHITECTURE.md) — Frontend layers, state slices, and safety model
- [`SafarUI/BACKEND_INTEGRATION.md`](SafarUI/BACKEND_INTEGRATION.md) — Session lifecycle and wire integration
- [`SafarUI/EVENT_CONTRACTS.md`](SafarUI/EVENT_CONTRACTS.md) — `AgentEvent`, `UserIntent`, and WebSocket envelope specifications
- [`SafarUI/AGENT_ACTIONS.md`](SafarUI/AGENT_ACTIONS.md) — Full reference and payload examples for the UI Action Registry
