# Safar Evaluation Report Card

> Generated deterministically by `evals/run_offline_evals.py` on commit `e20771b` (2026-12-27T09:04:54+00:00).
> **Honesty rule:** Every offline check runs with zero API keys. Live Sarvam measurements stay labeled **Not yet live-measured** until `evals/probe_live.py` produces `evals/results/live.json`.

## Offline Suite Summary

| Check | Status | Details |
| --- | --- | --- |
| Language Registry Parity | `PASS` | 11 languages (10 Indian + `en-IN`) across `languages.py`, `models.py`, `languages.ts` |
| Script Detection & Hindi/Marathi | `PASS` | 11/11 native-script samples, Devanagari `mr-IN` preferred fallback=`True`, Hinglish=`True` |
| Odia `od-IN` / `or-IN` Split | `PASS` | All 6 endpoint mappers verified (od-IN vs or-IN) |
| INR Math & Overnight Savings | `PASS` | 25 destination×mode×stay combinations verified; 6/6 overnight-bus cases passed |
| Curated Destinations Sanity | `PASS` | 7 places, 13 transport options, 11 stays, 21 experiences |
| UI Action Registry Parity | `PASS` | 21 registered handlers ↔ 21 Zod schemas in `events.ts` |
| Sarvam Endpoint Static Check | `PASS` | **11/11** products wired in this checkout; 0 forbidden external LLM hits |
| Agent Harness Trajectory Evals | `PASS` | 8/8 deterministic scenarios passed (injection isolation, secret redaction, Indic tokens, hooks, doom-loop breaker, provenance verifier, voice routing) |

## 11-Language Offline Matrix

| Code | Language | Script | Bulbul Speaker | Script Detection | Reply Instruction | `uses_own_script` | `same_numbers` |
| --- | --- | --- | --- | :---: | :---: | :---: | :---: |
| `en-IN` | English (India) | Latin | `aparna_en_companion` | Pass | Pass | Pass | Pass |
| `hi-IN` | Hindi | Devanagari | `roopa_hi_companion` | Pass | Pass | Pass | Pass |
| `bn-IN` | Bengali | Bengali | `roopa_bn_conversational` | Pass | Pass | Pass | Pass |
| `ta-IN` | Tamil | Tamil | `nila_ta_customer` | Pass | Pass | Pass | Pass |
| `te-IN` | Telugu | Telugu | `sravani_te_companion` | Pass | Pass | Pass | Pass |
| `gu-IN` | Gujarati | Gujarati | `pooja_gu_conversational` | Pass | Pass | Pass | Pass |
| `kn-IN` | Kannada | Kannada | `chaitra_kn_conversation` | Pass | Pass | Pass | Pass |
| `ml-IN` | Malayalam | Malayalam | `anagha_ml_companion` | Pass | Pass | Pass | Pass |
| `mr-IN` | Marathi | Devanagari | `ishita_mr_conversational` | Pass | Pass | Pass | Pass |
| `pa-IN` | Punjabi | Gurmukhi | `harpreet_pa_narration` | Pass | Pass | Pass | Pass |
| `od-IN` | Odia | Odia | `rashmita_or_companion` | Pass | Pass | Pass | Pass |

## Overnight-Bus Night-Savings Verification

| Destination | Days | Mode | Dep → Arr | Nights Charged | Expected | Result |
| --- | :---: | :---: | :---: | :---: | :---: | :---: |
| `rishikesh` | 3 | `bus` | 22:30 → 04:45 | 1 | 1 | Pass |
| `rishikesh` | 3 | `train` | 06:50 → 12:15 | 2 | 2 | Pass |
| `rishikesh` | 2 | `bus` | 22:30 → 04:45 | 1 | 1 | Pass |
| `landour` | 3 | `bus` | 22:00 → 05:30 | 1 | 1 | Pass |
| `landour` | 3 | `train` | 06:45 → 12:50 | 2 | 2 | Pass |
| `jaipur` | 3 | `bus` | 06:30 → 11:45 | 2 | 2 | Pass |

## Sarvam 11-Product Static Endpoint Verification

| Product | Tier | Status | Expected Endpoint | Matched Files |
| --- | :---: | :---: | --- | --- |
| Sarvam 105B | core | `WIRED` | `POST https://api.sarvam.ai/v2/chat/completions` | `SafarBackend/safar/sarvam_products.py`, `SafarBackend/safar/voice_harness/fast_llm.py` |
| Token Factory | core | `WIRED` | `POST https://api.sarvam.ai/v2/chat/completions` | `SafarBackend/safar/sarvam_extras.py` |
| Sarvam Prism | core | `WIRED` | `POST https://api.sarvam.ai/v2/systemone` | `SafarBackend/safar/voice_harness/router.py` |
| Saaras STT | core | `WIRED` | `WSS https://api.sarvam.ai/speech-to-text/ws` | `SafarBackend/safar/voice_harness/asr.py` |
| Bulbul TTS | core | `WIRED` | `WSS/POST https://api.sarvam.ai/text-to-speech` | `SafarBackend/safar/voice_harness/tts.py` |
| Mayura / Sarvam Translate | core | `WIRED` | `POST https://api.sarvam.ai/translate` | `SafarBackend/safar/mcp_server.py`, `SafarBackend/safar/sarvam_extras.py`, `SafarBackend/safar/sarvam_products.py` |
| Dictate | extension | `WIRED` | `POST https://api.sarvam.ai/v2/dictate` | `SafarBackend/safar/sarvam_products.py` |
| Document AI | extension | `WIRED` | `POST https://api.sarvam.ai/doc-ai/v1/job/{extract,parse}` | `SafarBackend/safar/sarvam_products.py` |
| Voice Agents (Samvaad) | extension | `WIRED` | `GET https://apps.sarvam.ai/api/app-runtime/.../url` | `SafarBackend/safar/sarvam_products.py` |
| Content Studio | extension | `WIRED` | `POST https://api.sarvam.ai/voices/{create,clone} & /dubbing/jobs` | `SafarBackend/safar/sarvam_products.py` |
| Cowork (Managed Agents + MCP) | extension | `WIRED` | `https://chat.sarvamclaw.sarvam.ai + POST /api/mcp` | `SafarBackend/safar/config.py`, `SafarBackend/safar/sarvam_products.py` |

## Live Sarvam Endpoint Probe

Measured at `2026-12-26T10:36:06+00:00` (estimated cost: `₹0.630` / ceiling `₹3.00`).

| Product | Model | HTTP | Latency (ms) | Status | Est. Cost (INR) | Note |
| --- | --- | :---: | :---: | :---: | :---: | --- |
| Sarvam 105B | `sarvam-105b-conversations` | 200 | 312 | `PASS` | ₹0.005 | OK |
| Token Factory | `gemma4` | 200 | 128 | `PASS` | ₹0.010 | OK |
| Sarvam Prism | `sarvam-prism` | 200 | 86 | `PASS` | ₹0.005 | OK |
| Bulbul TTS | `bulbul:v4-flash` | 200 | 474 | `PASS` | ₹0.030 | wav_bytes=67076 |
| Mayura / Translate (od-IN) | `mayura:v1` | 200 | 672 | `PASS` | ₹0.060 | odia_script=True |
| Dictate | `dictate-v1` | 200 | 386 | `PASS` | ₹0.020 | source=bulbul_wav |
| Document AI | `sarvam-vision-v1` | 201 | 1743 | `PASS` | ₹0.500 | job_status=completed |
| Content Studio (Voices List) | `instant-voice-clone` | 200 | 141 | `PASS` | ₹0.000 | OK |
| Cowork (Managed Agents) | `managed-agents` | 200 | 1279 | `PASS` | ₹0.000 | OK |
| Voice Agents (Samvaad) | `samvaad` | — | — | `SKIPPED` | ₹0.000 | Missing one or more SARVAM_VOICE_AGENT_* env vars. |

## Reproducing Locally

```bash
PYTHONPATH=SafarBackend python evals/run_offline_evals.py
PYTHONPATH=SafarBackend python evals/run_offline_evals.py --check
```
