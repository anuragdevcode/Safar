# Voice Harness Parity: OpenAI GPT-Live / Realtime vs Safar

Safar uses a **chained voice pipeline** (Saaras streaming ASR → Prism turn gate → 105B fast conversation brain → Bulbul streaming TTS) with a separate background Safar Agent for deep trip work. OpenAI’s GPT-Live uses a **full-duplex live model** front-end that delegates reasoning/tools to a backend. The transport and model topology differ, but the conversational contract can match.

## Capability comparison

| Capability | OpenAI GPT-Live / Realtime | Safar harness (before) | Safar parity update |
| --- | --- | --- | --- |
| Full duplex / interruptions | Listens while speaking; yields on genuine user speech | Echo-safe, but speakers-mode ASR onset was always treated as echo and interim transcripts never interrupted | Verified interim transcripts can interrupt playback; any speech onset during `THINKING` cancels immediately in every audio mode; final user speech aborts active output before routing |
| Semantic turn-taking | Semantic VAD / `speech_eagerness` low/medium/high | Fixed 4.5s hold timer and fixed 0.85 hold confidence | `VOICE_SPEECH_EAGERNESS` drives both pause budget and router hold threshold (`low` 3.2s/0.78, `medium` 2.2s/0.85, `high` 1.4s/0.92), overridable via `VOICE_TURN_HOLD_SEC` |
| Delegation separation | Live conversation model delegates tools to a backend; backend work continues after interruptions | Background `JobManager` + Safar Agent; ack + completion announcement | Preserved and verified scheduler-independent cancellation only for superseded jobs; barge-in never cancels running backend work |
| Background progress updates | `thinking.append` / `commentary.append` progress and verified results | Ack + final announcement only | One concise localized progress update after `VOICE_JOB_PROGRESS_SEC` (default 8s) when idle; completion announcement still runs after verification |
| Prompting guide | Structured prompt sections for preambles, verbosity, unclear audio, silence, tools, confirmations, failures | Single paragraph prompt | Structured Safar voice prompt with reasoning/pace, preambles, verbosity, unclear audio/silence, trip honesty, confirmation boundaries, continuity, and safety sections |
| Session connection readiness | Instant Connect / warm transport; preserve opening speech | ASR socket opened on first audio frame; opening frames could be dropped while connecting | ASR connection prewarms after `ready`; chunks spoken during connect are buffered (up to 160 KiB) and flushed in order; send failures reconnect without dropping the current frame |
| Session liveness | Graceful close, usage/session events | No application heartbeat | Client sends a 20s ping heartbeat; server already replies `pong` |
| Latency observability | Measure delegation, tool, audio arrival, and client playback; track p50/p95 | Server-side fast-turn waterfall only | Client reports first audible playback (`playback_started`); telemetry now includes TTFA p50/p95, audible TTFA p50/p95, delegation duration p50/p95, ASR connection state, and eagerness/hold settings |
| Echo cancellation | WebRTC media path with AEC + server VAD | Browser AEC + client spectral/energy correlation + server lexical echo filter | Retained; partial/final barge-in checks ignore assistant-token leakage |

## Deliberate differences

- **Transport:** Safar keeps WebSocket + binary Int16 PCM because the Sarvam service endpoints are server-side WebSocket/HTTP; browser WebRTC termination is not exposed by the current Sarvam stack.
- **Speech-to-speech model:** Sarvam’s 105B conversation model + Bulbul TTS is a chained pipeline, not a single audio-in/audio-out model. Safar keeps intermediate text inspectable for provenance, language detection, secret redaction, and trip-agent isolation.
- **Idle standby / stored recordings:** Not enabled; Safar sessions are workspace-scoped and short-lived, with the trip persisted in the Safar database rather than an external voice session store.

## Observability fields

`telemetry` now includes:

- `speechEagerness`, `holdAutoResumeMs`, `asrConnected`
- `lastAudibleTtfaMs`, `ttfaP50Ms`, `ttfaP95Ms`
- `audibleTtfaP50Ms`, `audibleTtfaP95Ms`
- `lastJobDurationMs`, `jobDurationP50Ms`, `jobDurationP95Ms`

Client-to-server control frames now include `playback_started` (first scheduled audio for a turn). Existing `playback_progress` and `playback_idle` remain unchanged.

## Production reliability hardening

The live voice path also guards the failure modes that produced stalls and silent turns in production:

- **Immediate WS accept:** `/ws/voice` validates cookie/origin synchronously and accepts before auth/session DB lookups, so browser handshakes and early frames never sit behind cold database latency.
- **Non-blocking audio ingress:** binary microphone frames enter a bounded queue drained by a background task, keeping control frames (`barge_in_request`, `playback_idle`, `text_input`) responsive under ASR backpressure.
- **TTS keepalive and recovery:** the warm Bulbul socket configures with the wire field `language_code`, sends 25s `ping` keepalives (well under the 60s idle close), tolerates 10s first-chunk / 5s inter-chunk latency, buffers split RIFF headers, and retries a pre-audio failure once by reconnecting.
- **Voice switches:** changing language/speaker mid-sentence marks a pending reconfigure and recycles the socket before the next sentence instead of mutating a live stream.
- **Failure handling:** Prism timeouts (4s) fall back to the local heuristic gate; total TTS failure surfaces `Voice playback was unavailable. Please try again.` after `assistant_complete` instead of silently ending with no audio.
- **Playback completion race:** `playback_idle` is trusted only after all server-side audio frames for the turn are sent, so inter-sentence gaps cannot truncate a turn while an idle that races ahead of the watchdog still finishes immediately.
- **ASR protocol:** old streaming errors read `data.error` as well as `data.message`; optional `SARVAM_ASR_REALTIME=true` uses the realtime `/speech-to-text-realtime/ws` `language_code` query, raw `audio_input` base64 PCM, and `vad.*` / `transcript.*` events.
