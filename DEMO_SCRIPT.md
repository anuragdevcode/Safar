# SAFɅR — 2-Minute Demo Video Script

**Target length:** `2:00` (120 seconds, tight pacing — record at 1080p, 30 fps)
**Live URL:** `https://safar-up00.onrender.com` (invite-only; warm up `/health` before hitting Record)
**Hackathon:** [Sarvam AI Year-End Hackathon 2026](https://www.sarvam.ai/year-end-hackathon) · Primary Track: **`Open Initiative`** (natural ties to **`Stop Procrastinating`** & **`Save More Money`**)

---

## Shot-by-Shot Script

| Time | Beat | Screen Action | Spoken Line (natural, confident pace) | On-Screen Callout / Proof |
| :---: | --- | --- | --- | --- |
| **0:00–0:15** | **1. Hook & Problem** | Start on the warm ivory invite-only **Login** screen (`you@safar.com`, fast DM pill visible), sign in smoothly, land on **Explore** canvas. | *"Everyone saves travel reels that die in bookmarks — and group plans stall in chat. This is **Safar**: an AI-native, voice-first travel workspace built on **six Sarvam AI products** and **all ten Indian languages**, turning rough speech or a single photo into a budgeted, scheduled trip."* | `Open Initiative` · `6 Sarvam Products` · `10/10 Indian Languages + English` |
| **0:15–0:45** | **2. Live Voice + Barge-In + Speaker Echo Test** | Keep laptop **speakers ON** (show **Speakers** toggle in `VoiceControls`). Tap the **compass/mic** button. Say: *"Plan a 3-day Rishikesh trip from Delhi for four friends under six thousand rupees each. Take the overnight bus."* Pause briefly as the cached delegation ack plays, then **interrupt mid-sentence**: *"Actually, add rafting too."* Keep speakers audible with zero self-echo abort. | *(User speaks live to Safar — let Safar's voice be heard clearly!)* Quick voiceover after ack: *"Zero LiveKit or Pipecat. `saaras:v4` streams raw PCM while `sarvam-prism` races speculative `sarvam-105b-conversations`. Notice I'm on laptop speakers — three-layer echo rejection stops Safar from interrupting itself, while my barge-in soft-ducks, hard-cancels, and truncates memory to what I actually heard."* | `saaras:v4` · `sarvam-prism` · `bulbul:v4-flash` · `3-Layer Echo Guard` |
| **0:45–1:05** | **3. Live Map, Deterministic Budget & Safety Gate** | Click through **Map** (Leaflet route + OSRM corridor + Open-Meteo weather), **Tickets**, **Stays**, and **Itinerary** (conflict-aware day slots + INR breakdown showing overnight-bus night savings). Click a **Sample Estimate** preview button — show the single-use `SAMPLE-...` confirmation gate (do NOT claim real booking). Briefly switch tab to `/api/sessions/{sid}/agent-state` JSON (optional 2s flash). | *"The LLM never touches UI state or invents fares. A twelve-step, DB-authoritative agent runs thirteen FastMCP tools concurrently, computes every rupee deterministically in Python — including overnight-bus night savings — and pushes Zod-validated events to the exact same 18-action contract manual clicks use. Approving a preview only issues a single-use `SAMPLE` token."* | `13 FastMCP Tools` · `Deterministic INR Math` · `No LangChain / LangGraph` |
| **1:05–1:30** | **4. Regional Language Switch + Journal Translate + Audio Recap** | Open `VoiceControls` language switcher briefly to show **10 Indian languages (+ English)** — switch to **Hindi (`hi-IN`)**, **Tamil (`ta-IN`)**, or **Odia (`od-IN`)**. Open **Journal**. Select the same language in **Translate plan** (`mayura:v1`) — watch the keepsake title, stops, and packing list flip to native script; click **Show English** once and back. Click **Audio recap** — let **4–5 seconds** of the native `bulbul:v4-flash` voice play while the spoken script caption shows underneath. | *"Every Indian language works end-to-end — including Odia (`od-IN`). Inside the Journal, `mayura:v1` translates the entire itinerary and packing list into native script, and `bulbul:v4-flash` reads a crisp `sarvam-105b` trip recap in that language's native persona."* *(pause 4–5s to let the recap audio breathe)* | `mayura:v1` · `bulbul:v4-flash` · `10 Indian Languages` |
| **1:30–1:45** | **5. Photo Inspiration Analysis** | Return to **Explore** and drag/upload a clear travel photo (JPEG/PNG/WebP, e.g., Rishikesh river rafting or Jaipur Hawa Mahal). Show the non-blocking analyzing pill resolve via `POST /api/inspiration/analyze` (`gemma4`), extracting destination clues and updating the trip canvas. | *"Still got screenshots rotting in your camera roll? Drop a travel photo and Sarvam Token Factory's `gemma4` vision extracts destination clues in-memory — never written to disk — and pivots the trip straight onto the canvas."* | `Token Factory · gemma4` · `In-Memory · Never Persisted` |
| **1:45–2:00** | **6. Security, Tech Stack & Close** | End on the populated **Explore / Map** view (or split with `README.md` hero + Sarvam Product Depth Matrix). Show `https://safar-up00.onrender.com` and the GitHub repo URL as clean end-card text. | *"Zero frameworks — just FastAPI, FastMCP, React 19, and six Sarvam products running behind invite-only `scrypt` auth so keys stay protected. All 86 backend checks and the frontend build pass cleanly. Live at `safar-up00.onrender.com` — DM me for judge credentials, or clone and run offline in two minutes."* | `safar-up00.onrender.com` · `DM Anurag for Credentials` |

---

## Pre-Recording Checklist

### Environment & Warm-Up (do 5 min before recording)
- [ ] Hit `https://safar-up00.onrender.com/health` once to wake Render Free tier and confirm `"sarvam": true` (avoids the 20–30s cold start mid-take).
- [ ] Confirm enough Sarvam credits for one live voice loop, one `mayura:v1` translate, one `bulbul:v4-flash` recap audio, and one `gemma4` image analysis.
- [ ] Sign into a clean demo account (avoid exposing personal email/passwords; note login input uses `you@safar.com`).
- [ ] Have a crisp **≤ 2 MB JPEG/PNG** travel photo ready on Desktop for Shot 5 (e.g., Rishikesh/Jaipur/Udaipur landmark).
- [ ] Keep **Speakers** audio mode selected in `VoiceControls` if recording live echo rejection; test room volume once so your mic captures speaker playback without clipping.
- [ ] Close noisy tabs, Slack/Discord notifications, and set browser zoom to **100%–110%** at `1920×1080` (hide bookmarks bar).

### Recording Quality & Honesty Check
- [ ] Capture system audio + microphone on separate tracks (or clean room audio) so both your voice **and** Safar's `bulbul:v4-flash` voice + barge-in soft-duck are crystal clear.
- [ ] Let at least 3–5 seconds of **native-language Audio Recap** play uninterrupted without talking over it.
- [ ] Do **not** cut away from the `SAMPLE-...` disclaimer — keep it obvious no real ticket booking or payment occurs.
- [ ] Only mention the **6 verified Sarvam products** (`Saaras v4`, `Sarvam Prism`, `Sarvam 105B`, `Bulbul v4 Flash`, `Mayura / Sarvam Translate`, `Token Factory gemma4`). Do not claim `Document AI`, `Dictate`, `Voice Agents`, `Content Studio`, or `Cowork`.
- [ ] Trim strictly to **`≤ 2:00`**.

### Backup Plan (if Wi-Fi / API rate-limits during a live take)
- **Translate / Recap returns `503` or `429`:** Do not fake it — show the honest inline error / `Recap script preview (audio offline)` caption, wait 10s, retry once, or record locally against `http://127.0.0.1:8000` with your `SARVAM_API_KEY`.
- **Vision returns `filename_fallback`:** Note honestly on-screen that Safar never fabricates vision output and gracefully falls back to filename matching when credits/network are unavailable.

### Post-Recording Submission Steps
- [ ] Upload video (YouTube unlisted / Loom / Drive public view) and test the link in an incognito window.
- [ ] Verify GitHub repo is public and [`README.md`](README.md) renders cleanly with Mermaid diagrams.
- [ ] Submit final form before **Dec 30, 12 AM IST, 2026** (leaderboard update + final Discord submission link).
- [ ] Optional social bonus points: post demo clip tagging `@SarvamAI`, `@SarvamForDevs`, `#SarvamYearEndHackathon`.
