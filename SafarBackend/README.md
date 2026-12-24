# Safar backend

Run the API and the built React application together on [localhost](http://127.0.0.1:8000/). [Interactive API reference](http://127.0.0.1:8000/docs) and [health check](http://127.0.0.1:8000/health) are also available there.

## Run locally

Use Python 3.13 and Node 22 or newer. From the repository root, install and build on a fresh checkout.

```sh
cd SafarUI
npm ci
npm run build
cd ../SafarBackend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
chmod 600 .env
```

Configure the Sarvam stack in `SafarBackend/.env`:

| Setting | Value | Purpose |
| --- | --- | --- |
| `SARVAM_API_KEY` | your key | Server-side authentication; never put this in the frontend |
| `SAFAR_ENABLE_SARVAM` | `true` | Explicit opt-in for paid Sarvam requests; set `false` for local planner + browser speech |
| `SARVAM_STT_MODEL` | `saaras:v4` | Speech-to-text for Hindi, English and Hinglish (`SARVAM_STT_MODE=codemix`) |
| `SARVAM_LLM_MODEL` | `sarvam-105b-conversations` | Sarvam 105B decisions, reasoning, narration and tool orchestration (set `sarvam-105b` for the full 128K reasoning variant) |
| `SARVAM_TTS_MODEL` | `bulbul:v3` | Conversational text-to-speech (`SARVAM_TTS_SPEAKER=shubh`) |

Restart after changing the file. Never put the key in the frontend environment. The standalone `chat.py` runs a single paid model check only when invoked with a configured key and Sarvam enabled.

For subsequent runs, from `SafarBackend` use

```sh
.venv/bin/python -m uvicorn safar.main:app --host 127.0.0.1 --port 8000 --ws-max-size 131072
```

For UI development, run `npm run dev` in `SafarUI` alongside FastAPI. Open port 5173. Vite proxies REST and WebSocket requests. Rebuild the frontend before serving its production bundle again.

## Try a journey

1. Ask “Plan a trip to Rishikesh from Delhi for four friends in February.”
2. Add “Three days, ₹6,000 each. We like trekking and local food. Take the bus.”
3. Try “Show Kunjapuri on the map”, “Show itinerary” and “Open journal”. Use the date control for an exact first day. A date in YYYY-MM-DD format also works in chat.
4. Review the sample estimate from Tickets, Stays or Itinerary. Approval generates a sample reference. Change a priced item to clear the preview. There is no purchase, payment or supplier reservation.
5. Save from Journal. Reopen from My Trips in the same browser. Update the saved copy by saving again. The journal also exports text, calendar events and a print view.

## Voice mode

Tap the compass or microphone once, allow microphone access and wait for **Listening**. Say “Plan a trip to Rishikesh.” Pause for a reply, then say “Four friends” and “Make that five.” The call keeps looping: listen, plan, speak aloud, then listen again automatically. Profile controls read-aloud for typed chat separately.

- With Sarvam enabled, Saaras v4 handles speech recognition, Sarvam 105B plans and narrates, and Bulbul v3 speaks replies. A single microphone stream stays open across turns and screen changes. Safar detects a pause of about 1.6 seconds. Long utterances are split into short WAV clips and combined into one message. Transcription, planning and speech synthesis take time after each pause.
- When `SAFAR_ENABLE_SARVAM=false` (local mode), no Sarvam requests are made. Supported browsers use browser speech recognition and speech synthesis, and the backend uses its local planner and template replies. Recognition pauses during replies, so tap the compass to interrupt. Sending typed text, changing trips, pressing Escape outside a drawer or leaving the page ends the call.
- Speak over Safar or tap the compass while it is thinking or speaking to interrupt. **Mute** discards unfinished microphone input. **End voice** releases the mic. Headphones help if speakers trigger interruptions.
- Use a current browser on localhost or HTTPS. Browser speech may use the browser vendor’s service.
- Text and voice share up to 12 completed exchanges per session and trip, stored in the backend database. The working history expires after 24 hours of inactivity. Starting voice again on the same trip keeps that context. New trips have separate histories. A saved trip opened in a fresh session can supply up to eight recent messages from its saved transcript. The server does not retain raw mic recordings.

## Architecture

| Component | Responsibility |
| --- | --- |
| `safar/main.py` | FastAPI REST, sockets, session ownership, throttling, cancellation and audio |
| `safar/models.py` | Pydantic contracts for snapshots, changes, stops and saved work |
| `safar/config.py` | Runtime env settings, Sarvam stack config, and `AGENT_PACKAGE` / `AGENT_MCP_MODULE` paths |
| `safar/agent/language.py` | Sarvam structured decisions, streamed narration and fallback commands |
| `safar/agent/orchestrator.py` | Trip changes, progressive tool execution, UI events and preview workflow |
| `safar/agent/planning.py` | INR arithmetic, activity scheduling, transfer allowances and preview totals |
| `safar/agent/research.py` | FastMCP registry, bounded HTTP lookups, cache and fallbacks |
| `safar/agent/providers/` | Capability-based ServicesPool for geocoding, images, POIs, flights, hotels, trains, buses, and cabs |
| `safar/storage.py` | SQLAlchemy repository for sessions, event replay, saved documents and approvals |
| `data/places.json` | Shared catalog imported by both the app and Python |

The model proposes validated trip fields and tasks. Python issues allowlisted events. It recalculates costs independently of the model and ignores client-provided totals. Manual edits arrive with post-edit snapshots. One active task per session can be interrupted. A completed intent ID replays its original events. The browser drops duplicates, obsolete revisions and late turns. A new conversational action group shares one undo entry.

The app calls tools in-process. An external MCP client can launch the same read-only travel registry with `.venv/bin/python -m safar.agent.research` over stdio, with its working directory set to SafarBackend. Tools cover destination comparison, dynamic global resolution, live flights/hotels where configured, activities, weather, corridors, budget estimates, transport and stays, and playlist themes. No music is streamed or downloaded.

## Data and limits

- Full plans cover Rishikesh, Landour, Jaipur, Kasol, Gokarna, Udaipur and Tokyo. Link and photo hints use local link text and filenames. The app does not fetch submitted links or send photo bytes for vision analysis.
- Transit, hotels, meals and activities are planning estimates. Schedules and fares use the Delhi catalog. Other supported origins can display indicative routes but require separate fare checks. Sample approvals are restricted to Delhi routes. Links open independent provider searches.
- [Open-Meteo](https://open-meteo.com/) supplies weather. A complete dated trip within the next 16 days can use a forecast. Month-only or later trips use a prior year's average for the month. The catalog fallback is labeled. [OSRM](https://project-osrm.org/) and [OpenStreetMap](https://www.openstreetmap.org/copyright) provide approximate road routes. Air and rail lines are indicative. Set `SAFAR_LIVE_RESEARCH=false` to disable server weather and road requests. Browser map tiles still need a connection.
- The scheduler estimates transfers and flags activities outside available hours. Day 1 is the first day at the destination. Overnight departures start on the preceding evening. Calendar times are floating local times. Recheck cross-time-zone trips and any manual reorder before travel.
- [Sarvam](https://docs.sarvam.ai/api/getting-started/welcome) receives microphone clips for transcription, trip context and recent messages for language processing, and reply text when speech is enabled. It may bill those requests. The server does not save audio. Session snapshots and replay events expire after 24 hours of inactivity or age respectively, with hourly cleanup. Sample confirmations expire in ten minutes.
- The workspace uses a random, HTTP-only, same-site browser cookie renewed for 90 days. Saved trips and profile data persist separately from transient sessions in the local SQLite file. Saved trips also have a browser copy. Use the same hostname and browser to resume. Clearing cookies loses access to the server copy. There is no cross-device account login.
- For PostgreSQL, set `DATABASE_URL` to a SQLAlchemy `postgresql+psycopg://` URL. Tables are created on startup. The default tested configuration uses SQLite. Use one Uvicorn worker because turn cancellation and rate limits are process-local. Before public deployment configure HTTPS, exact comma-separated `SAFAR_ORIGINS`, durable storage, identity/access controls, shared quotas, and production routing and inventory providers. The included public routing endpoint is for light development use.

## Verification

From SafarBackend, after installing the UI dependencies, run

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/ruff check safar tests
.venv/bin/ruff format --check safar tests
```

To check voice turn handling offline, run these commands from SafarBackend.

```sh
.venv/bin/python -m pytest -q tests/test_conversation.py
../SafarUI/node_modules/.bin/esbuild tests/voice_session.ts --bundle --platform=node --format=esm --outfile=/tmp/safar-voice-session.mjs
node /tmp/safar-voice-session.mjs
```

Tests use temporary SQLite databases, disable Sarvam and avoid external network requests. The contract test bundles the real UI dispatcher and checks event acceptance, stale edits and budget agreement. It skips when the frontend toolchain is absent.
