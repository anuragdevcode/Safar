# SAFɅR — 2-Minute Demo Video Script

**Target length:** `2:00` (120 seconds, tight pacing — record at 1080p, 30 fps)
**Live URL:** `https://safar-up00.onrender.com` (zero login — click **Try Live Demo (No Login)**)
**Repo:** `https://github.com/anuragdevcode/Safar` · **License:** MIT
**Framing:** *Stop procrastinating on the trips you save — voice-plan, budget, and organize them in 10 Indian languages (+ English).*

---

## Shot-by-Shot Storyboard (120 Seconds)

| Time | Beat | Screen Action | Spoken Line (natural, confident pace) | On-Screen Callout / Proof |
| :---: | --- | --- | --- | --- |
| **0:00–0:15** | **1. Hook & Zero-Login Arrival** | Start on `https://safar-up00.onrender.com` (**"Stop saving reels. Go."**). Click **Try Live Demo (No Login)** — land straight inside the isolated guest sandbox. Briefly flash a mobile viewport switched to Hindi (`हिन्दी`: *"सिर्फ़ रील सेव न करें। निकल पड़ें।"*). | *"Everyone saves travel reels and never books the trip. This is **Safar** — a voice-first travel workspace wired to **all 11 Sarvam AI products** and **10 Indian languages plus English**, with zero OpenAI, Anthropic, or Gemini fallbacks. And there's no login wall — hit Try Live Demo on phone or laptop."* | `Zero Login` · `11/11 Sarvam Wired` · `Mobile + Desktop` |
| **0:15–0:40** | **2. Live Voice + Echo Guard + Dictate** | Keep laptop **speakers ON**. Tap the **compass mic** and say: *"Plan a 3-day Rishikesh trip from Delhi for 4 friends under ₹6,000 each by overnight bus."* Interrupt mid-reply: *"Add rafting too."* Then tap the **Dictate** mic button and speak a quick self-correcting packing note. | *(Let Safar's native `bulbul:v4-flash` voice be heard!)* *"The Dual-Brain Voice Waterfall streams `saaras:v4` PCM, gates turns with `sarvam-prism`, races speculative `sarvam-105b-conversations`, and plays warm `bulbul:v4-flash` audio with 3-layer speaker echo rejection and instant barge-in. For crisp notes, `dictate-v1` cleans speech using live trip vocabulary."* | `saaras:v4` · `sarvam-prism` · `105B` · `bulbul:v4-flash` · `dictate-v1` |
| **0:40–1:00** | **3. Spatial Workspace & Live Transparency** | Click through **Map** (Leaflet + OSRM corridor + Open-Meteo weather), **Itinerary** (overnight-bus night savings: 1 night charged instead of 2 on Rishikesh 3-day bus), and a `SAMPLE-...` confirmation preview. Open **"Who checked this"** drawer to show `10/11` live badges and the 4-step waterfall. | *"Every click and AI turn flows through the exact same **21-action** Zod-validated contract and **12** read-only FastMCP tools. Python computes every rupee deterministically — including overnight-bus night savings. And **Who checked this** shows honest live status: 10 of 11 products active, with Samvaad honestly awaiting dashboard keys."* | `21-Action Contract` · `12 FastMCP Tools` · `Who checked this (10/11)` |
| **1:00–1:20** | **4. Document AI & Photo Inspiration** | Drop a sample train/hotel PDF into **Import Ticket** (`POST /api/documents/import` via `sarvam-vision-v1`) — highlight the PII-scrubbed fields landing cleanly. Then drop a travel photo (`POST /api/inspiration/analyze` via Token Factory `gemma4`). | *"Drop a ticket PDF and **Document AI** parses it with Aadhaar, PAN, passport, card, and OTP values scrubbed before any LLM sees them. Got an old screenshot instead? **Token Factory `gemma4`** extracts destination clues in-memory — never written to disk."* | `Document AI` · `PII Scrubbed` · `Token Factory gemma4` |
| **1:20–1:45** | **5. 10+1 Languages, Story Studio & Cowork Brief** | Switch language (e.g., **Odia `od-IN`** or **Hindi `hi-IN`**). Open **Journal**: click **Translate** (`mayura:v1` with `sarvam-translate:v1` fallback + `same_numbers()`), play 3–4 s of **Audio Recap**, flash **Story Studio** (Saaras + Prism consent gate for voice cloning & ≤30 s dubbing), then click **Cowork Brief** showing `get_trip_state`, `compute_split_bill`, `check_packing_and_conflicts`, formatted Markdown (`BriefMarkdown.tsx`, zero `dangerouslySetInnerHTML`), green numeric verification (`15/15 passed`), and the INR split table (`₹4,610` / `₹9,220` for 2 travellers). | *"All 11 languages work end-to-end — including the Odia `od-IN` / `or-IN` API split. **Mayura** preserves every rupee amount when translating. **Story Studio** gates instant voice cloning with spoken Saaras + Prism consent and caps dubbing at 30 seconds. And **Cowork** runs a live-verified Managed Agents tool loop on `sarvam-105b` (`used_fallback: false`) — also exposed at `/api/mcp` for Indus Cowork."* | `od-IN / or-IN Split` · `Content Studio` · `Cowork Live + /api/mcp` |
| **1:45–2:00** | **6. Verified Proof & Close** | Flash `docs/report-card.md` (`7/7 PASS`, live probe `₹0.630`) and CI badge, ending on `safar-up00.onrender.com` + `github.com/anuragdevcode/Safar` (MIT License). | *"126 backend tests, 15 frontend tests, 7/7 offline evals, zero >500 kB warnings, and 9/9 callable live Sarvam probes passing for **₹0.630** total. Try it now with zero login at `safar-up00.onrender.com`, or run offline in 4 commands from GitHub."* | `126 Pytest · 15 UI · 7/7 Evals` · `₹0.630 Live Probe` · `MIT` |

---

## Pre-Recording Checklist

### Warm-Up & Setup (5 min before recording)
- [ ] Hit `https://safar-up00.onrender.com/api/health` once to wake Render Free tier (avoids the 20–30 s cold start mid-take).
- [ ] Confirm `SARVAM_DAILY_BUDGET_INR` has room for one voice turn, one `dictate-v1` clip, one `sarvam-vision-v1` PDF import, one `gemma4` photo, one `mayura:v1` translate, one `bulbul:v4-flash` recap, and one Cowork Brief.
- [ ] Prepare a synthetic/redacted sample **ticket PDF** (no real Aadhaar/PAN/PNR!) and a **≤ 2 MB JPEG/PNG** landmark photo on Desktop.
- [ ] Record at `1920×1080`, `30 fps`, zoom `100–110%`, hide bookmarks bar and desktop notifications.
- [ ] Keep **Speakers** selected in voice controls if capturing live echo rejection; test levels so Safar's voice is clear without clipping.

### Honesty Guardrails During Recording
- [ ] Keep the `SAMPLE-...` disclaimer visible — never imply a real payment or confirmed booking took place.
- [ ] State honestly that **10 / 11** Sarvam products are live out of the box with `SARVAM_API_KEY`, and **Samvaad Voice Agents** needs 4 separate dashboard env vars ([`docs/voice-agents.md`](docs/voice-agents.md)).
- [ ] Note that Content Studio Dubbing bills **₹40/min per target language** (capped ≤30 s with explicit confirmation) — do not silently skip the cost warning.
- [ ] If Managed Agents falls back to `sarvam-105b`, mention `used_fallback: true` openly rather than hiding it.
- [ ] Trim final cut strictly to **`≤ 2:00`**.

### Backup Plan (if Wi-Fi or rate-limits hit during a take)
- **Translate / Recap returns `503` or `429`:** Show the honest inline status notice, wait 10 s and retry once, or record locally against `http://127.0.0.1:8000`.
- **Cowork Brief slow or unavailable:** Let the transparent `sarvam-105b` fallback complete and note the trace in `/api/sarvam/trace`.

### Post-Recording Steps
- [ ] Upload the finished video (YouTube unlisted / Loom / Drive public view) and verify playback in an incognito window.
- [ ] Replace the `Demo video link:` placeholder in [`README.md`](README.md) with the real URL.
- [ ] Confirm GitHub CI badge is green on `main` (`pytest`, `ruff`, `evals --check`, `tsc`, `npm test`, `vite build`, secret hygiene).
