# Sarvam Two-Tier Voice Interaction & Async Deep-Work Delegation Harness

A standalone, self-contained **Node.js + TypeScript + Express + `ws`** and **React + Vite + TypeScript + Web Audio API** prototype demonstrating a dual-brain voice loop powered by Sarvam AI's modular stack — with **no LiveKit, Pipecat, Python, or Docker**.

## Architecture

```text
Mic (16kHz PCM AudioWorklet / fallback) ──binary──► /ws/voice (Express + ws)
                                                        │
                     ┌──────────────────────────────────┼─────────────────────────────┐
                     ▼                                  ▼                             ▼
           saaras:v4 ASR Stream             Barge-In Controller              JobManager (Async)
       (interim/final + VAD signals)     (turnId + AbortController)       (non-blocking queue)
                     │                                  │                             │
                     ▼                                  │                             ▼
         sarvam-prism Gate (/v2/systemone)              │                  sarvam-105b Deep LLM
       CONTINUE_LISTENING | QUICK_REPLY |               │                 (reasoning + tool calls)
              DELEGATE_DEEP_WORK                        │                             │
                     │                                  │                             │ job_update
         ┌───────────┴────────────┐                     │                             ▼
         ▼                        ▼                     │                   Idle-Turn Result
  QUICK_REPLY / ACK        Spawn async job ─────────────┘                      Injection
         │                 (do NOT await)                                             │
         ▼                                                                            │
  sarvam-105b-conversations (stream: true) ◄──────────────────────────────────────────┘
         │
         ▼
  SentenceChunker (., ?, !, or ~12-word clause pauses)
         │
         ▼
  bulbul:v4-flash TTS WebSocket stream ──audio_chunk(turnId, seq, base64)──► AudioPlayer
                                                                          (gapless queue +
                                                                           instant flush)
```

## Quick Start

From `sarvam-voice-harness/`:

```sh
# 1. Copy environment file (defaults to MOCK_MODE=true — zero API key required)
cp .env.example .env

# 2. Install root, server, and client dependencies
npm run install:all

# 3. Start backend (port 8787) and frontend (port 5174) concurrently
npm run dev
```

Open [http://localhost:5174](http://localhost:5174).

### Switching to Live Sarvam AI APIs

Edit `sarvam-voice-harness/.env`:

```env
SARVAM_API_KEY=your_sarvam_key
MOCK_MODE=false
```

| Layer | Model ID | Endpoint |
| --- | --- | --- |
| Streaming ASR | `saaras:v4` | `wss://api.sarvam.ai/speech-to-text/ws` |
| Fast Gate | `sarvam-prism` | `POST https://api.sarvam.ai/v2/systemone` |
| Fast Voice LLM | `sarvam-105b-conversations` | `POST https://api.sarvam.ai/v1/chat/completions` (`stream: true`) |
| Deep Work LLM | `sarvam-105b` | `POST https://api.sarvam.ai/v1/chat/completions` (reasoning + tools) |
| Streaming TTS | `bulbul:v4-flash` | `wss://api.sarvam.ai/text-to-speech/ws` |

If `MOCK_MODE=false` and any individual live endpoint rejects an experimental model or key error, the error is surfaced cleanly in the telemetry log without hanging the session.

## Try Every Path

- **Incomplete thought (`CONTINUE_LISTENING`)**: Say or send *"Um, so..."* or *"Wait, I was thinking about..."* — the gate holds silently instead of interrupting.
- **Quick reply (`QUICK_REPLY`)**: Say or send *"Hey, what can you do?"* — answered immediately in short spoken sentences via the fast loop.
- **Async deep work (`DELEGATE_DEEP_WORK`)**: Say or send *"Plan a 5-day Kyoto itinerary under ₹90,000 with flights and hotels"* — immediately acknowledges aloud, runs `sarvam-105b` with demo tools (`calculate_trip_budget`, `lookup_destination_intel`) in the background, updates the Jobs panel live, and **automatically announces the finished result** once the session is idle.
- **Barge-In / Interruption**: Click **Interrupt**, start speaking into the mic, or submit another utterance while status is `SPEAKING` — aborts in-flight LLM/TTS streams for the active `turnId`, emits `{ type: "barge_in", abortedTurnId }`, stops the active `AudioBufferSourceNode`, and flushes all queued audio buffers instantly.

## Scripts

- `npm run install:all` — installs server and client dependencies
- `npm run dev` — runs backend (`8787`) and frontend (`5174`) together
- `npm run build` — compiles `server` (`tsc`) and bundles `client` (`vite build`)
- `npm run test:server` — runs backend unit tests (SentenceChunker, JobManager, router mock, barge-in) using Node's built-in test runner

## Mock Mode Audio Note

In `MOCK_MODE=true`, `bulbul:v4-flash` emits valid **16-bit mono WAV audio buffers** containing gentle harmonic chimes sized to each sentence so the client's real `AudioContext.decodeAudioData` → gapless `AudioBufferSourceNode` scheduling → instant barge-in flush pipeline runs end-to-end with zero external calls.
