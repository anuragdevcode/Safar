# Safar Evaluation Report Card

> Generated deterministically by `evals/run_offline_evals.py` on commit `d70ff81` (2026-12-26T10:30:57+00:00).
> **Honesty rule:** Every offline check runs with zero API keys. Live Sarvam measurements stay labeled **Not yet live-measured** until `evals/probe_live.py` produces `evals/results/live.json`.

## Offline Suite Summary

| Check | Status | Details |
| --- | --- | --- |
| Language Registry Parity | `PASS` | 11 languages (10 Indian + `en-IN`) across `languages.py`, `models.py`, `languages.ts` |
| Script Detection & Hindi/Marathi | `PASS` | 11/11 native-script samples, Devanagari `mr-IN` preferred fallback=`True`, Hinglish=`True` |
| Odia `od-IN` / `or-IN` Split | `SKIPPED` | Endpoint-aware Odia mappers not yet present in languages.py (missing: tts_lang_code, translate_lang_code, doc_ai_lang_code, stt_realtime_lang_code, dictate_lang_code, dubbing_lang_code). Re-run after backend-core merges. |
| INR Math & Overnight Savings | `PASS` | 25 destination×mode×stay combinations verified; 6/6 overnight-bus cases passed |
| Curated Destinations Sanity | `PASS` | 7 places, 13 transport options, 11 stays, 21 experiences |
| UI Action Registry Parity | `PASS` | 21 registered handlers ↔ 21 Zod schemas in `events.ts` |
| Sarvam Endpoint Static Check | `PASS` | **6/11** products wired in this checkout; 0 forbidden external LLM hits |

## 11-Language Offline Matrix

| Code | Language | Script | Bulbul Speaker | Script Detection | Reply Instruction | `uses_own_script` | `same_numbers` |
| --- | --- | --- | --- | :---: | :---: | :---: | :---: |
| `en-IN` | English (India) | Latin | `simran_en_customer` | Pass | Pass | Skipped | Skipped |
| `hi-IN` | Hindi | Devanagari | `simran_hi_conversation` | Pass | Pass | Skipped | Skipped |
| `bn-IN` | Bengali | Bengali | `arnab_bn_conversation` | Pass | Pass | Skipped | Skipped |
| `ta-IN` | Tamil | Tamil | `nila_ta_customer` | Pass | Pass | Skipped | Skipped |
| `te-IN` | Telugu | Telugu | `kavitha_te_conversation` | Pass | Pass | Skipped | Skipped |
| `gu-IN` | Gujarati | Gujarati | `pooja_gu_customer` | Pass | Pass | Skipped | Skipped |
| `kn-IN` | Kannada | Kannada | `chaitra_kn_conversation` | Pass | Pass | Skipped | Skipped |
| `ml-IN` | Malayalam | Malayalam | `anagha_ml_companion` | Pass | Pass | Skipped | Skipped |
| `mr-IN` | Marathi | Devanagari | `ishita_mr_conversational` | Pass | Pass | Skipped | Skipped |
| `pa-IN` | Punjabi | Gurmukhi | `anand_pa_conversation` | Pass | Pass | Skipped | Skipped |
| `od-IN` | Odia | Odia | `ipsita_or_customer` | Pass | Pass | Skipped | Skipped |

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
| Sarvam 105B | core | `WIRED` | `POST https://api.sarvam.ai/v2/chat/completions` | `SafarBackend/safar/voice_harness/fast_llm.py` |
| Token Factory | core | `WIRED` | `POST https://api.sarvam.ai/v2/chat/completions` | `SafarBackend/safar/sarvam_extras.py` |
| Sarvam Prism | core | `WIRED` | `POST https://api.sarvam.ai/v2/systemone` | `SafarBackend/safar/voice_harness/router.py` |
| Saaras STT | core | `WIRED` | `WSS https://api.sarvam.ai/speech-to-text/ws` | `SafarBackend/safar/voice_harness/asr.py` |
| Bulbul TTS | core | `WIRED` | `WSS/POST https://api.sarvam.ai/text-to-speech` | `SafarBackend/safar/voice_harness/tts.py` |
| Mayura / Sarvam Translate | core | `WIRED` | `POST https://api.sarvam.ai/translate` | `SafarBackend/safar/sarvam_extras.py` |
| Dictate | extension | `PENDING MERGE` | `POST https://api.sarvam.ai/v2/dictate` | *(not in this branch)* |
| Document AI | extension | `PENDING MERGE` | `POST https://api.sarvam.ai/doc-ai/v1/job/{extract,parse}` | *(not in this branch)* |
| Voice Agents (Samvaad) | extension | `PENDING MERGE` | `GET https://apps.sarvam.ai/api/app-runtime/.../url` | *(not in this branch)* |
| Content Studio | extension | `PENDING MERGE` | `POST https://api.sarvam.ai/voices/{create,clone} & /dubbing/jobs` | *(not in this branch)* |
| Cowork (Managed Agents + MCP) | extension | `PENDING MERGE` | `https://chat.sarvamclaw.sarvam.ai + POST /api/mcp` | *(not in this branch)* |

## Live Sarvam Endpoint Probe

**Status:** Not yet live-measured.

Run the low-cost live probe (strict ceiling `< ₹3.00`, never prints keys) when `SARVAM_API_KEY` is configured:

```bash
python evals/probe_live.py --dry-run
python evals/probe_live.py --max-budget-inr 3.0
```

## Reproducing Locally

```bash
PYTHONPATH=SafarBackend python evals/run_offline_evals.py
PYTHONPATH=SafarBackend python evals/run_offline_evals.py --check
```
