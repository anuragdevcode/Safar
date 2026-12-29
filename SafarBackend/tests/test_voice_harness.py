"""Unit and integration tests for the integrated dual-brain voice harness."""

import asyncio
import base64
import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from safar.main import app
from safar.models import Snapshot
from safar.voice_harness import (
    SentenceChunker,
    VoiceHarnessSession,
    decode_pcm_frame,
    encode_pcm_frame,
    mock_route_utterance,
    reset_phrase_cache,
    route_utterance,
    split_and_encode_pcm_frames,
    warm_delegation_ack_cache,
)
from safar.voice_harness.settings import (
    DELEGATION_PROGRESS_BY_LANG,
    HINGLISH_DELEGATION_PROGRESS,
    voice_settings,
)
from safar.voice_harness.tts import PcmFrame


@pytest.fixture(autouse=True)
def _force_voice_mock(monkeypatch):
    monkeypatch.setenv("VOICE_MOCK_MODE", "true")
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "false")
    reset_phrase_cache()
    yield
    reset_phrase_cache()


def test_sentence_chunker_early_first_clause_and_decimals():
    chunker = SentenceChunker(clause_word_threshold=12, first_clause_word_threshold=5)
    emitted = []
    for delta in [
        "Sounds great, ",
        "Rishikesh is lovely ",
        "in March at 24.5 ",
        "degrees! ",
        "Enjoy the river.",
    ]:
        emitted.extend(chunker.push(delta))
    emitted.extend(chunker.flush())
    assert emitted == [
        "Sounds great,",
        "Rishikesh is lovely in March at 24.5 degrees!",
        "Enjoy the river.",
    ]


def test_sentence_chunker_splits_first_clause_early():
    chunker = SentenceChunker(clause_word_threshold=12, first_clause_word_threshold=5)
    first = chunker.push("Sure thing I can help, ")
    first.extend(chunker.push("and we can book trains later."))
    assert first == ["Sure thing I can help,", "and we can book trains later."]


def test_pcm_codec_alignment_and_frame_splitting():
    payload = bytes(range(256)) * 600  # 153,600 bytes (> 60,000 chunk cap)
    frames = split_and_encode_pcm_frames(7, 2, 22_050, payload, max_payload_bytes=60_000)
    assert len(frames) == 3
    reconstructed = bytearray()
    for pkt in frames:
        assert len(pkt) <= 60_012
        decoded = decode_pcm_frame(pkt)
        assert decoded is not None
        turn_id, seq, rate, pcm = decoded
        assert (turn_id, seq, rate) == (7, 2, 22_050)
        assert len(pcm) % 2 == 0
        reconstructed.extend(pcm)
    assert bytes(reconstructed) == payload

    tiny = encode_pcm_frame(1, 0, 16_000, b"\x01\x02\x03\x04")
    assert decode_pcm_frame(tiny) == (1, 0, 16_000, b"\x01\x02\x03\x04")


def test_mock_router_decisions():
    assert mock_route_utterance("uh...")["decision"] == "CONTINUE_LISTENING"
    assert mock_route_utterance("hmm")["decision"] == "CONTINUE_LISTENING"
    assert mock_route_utterance("hello there how are you")["decision"] == "QUICK_REPLY"
    assert mock_route_utterance("Plan a 3-day trip to Rishikesh")["decision"] == (
        "DELEGATE_DEEP_WORK"
    )
    assert mock_route_utterance("Switch to bus please")["decision"] == "DELEGATE_DEEP_WORK"


def test_live_router_overrides_low_confidence_hold_and_questions(monkeypatch):
    monkeypatch.setenv("VOICE_MOCK_MODE", "false")
    monkeypatch.setenv("SAFAR_ENABLE_SARVAM", "true")
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")

    class FakeResp:
        status_code = 200

        def __init__(self, payload):
            self._payload = payload

        def json(self):
            return self._payload

    class FakeHttp:
        def __init__(self, choice, probs):
            self._payload = {"answers": {"gate": {"choice": choice, "probabilities": probs}}}

        async def post(self, *args, **kwargs):
            return FakeResp(self._payload)

    res = asyncio.run(
        route_utterance(
            "uh, can you continue?",
            "",
            FakeHttp(
                "CONTINUE_LISTENING",
                {"CONTINUE_LISTENING": 0.69, "QUICK_REPLY": 0.25, "DELEGATE_DEEP_WORK": 0.06},
            ),
        )
    )
    assert res["decision"] == "QUICK_REPLY"

    promoted = asyncio.run(
        route_utterance(
            "Plan a trip to Jaipur",
            "",
            FakeHttp(
                "QUICK_REPLY",
                {"CONTINUE_LISTENING": 0.02, "QUICK_REPLY": 0.88, "DELEGATE_DEEP_WORK": 0.10},
            ),
        )
    )
    assert promoted["decision"] == "DELEGATE_DEEP_WORK"


def test_session_delegates_to_agent_with_cached_ack_and_idle_injection():
    async def run():
        await warm_delegation_ack_cache()
        events: list[dict] = []
        audio: list[bytes] = []

        async def send_json(msg):
            events.append(msg)

        async def send_binary(frame):
            audio.append(frame)

        async def fake_runner(job_id, prompt, emit):
            await emit(
                {
                    "eventId": f"ev_{job_id}",
                    "sessionId": "sess_test",
                    "turnId": f"vt_{job_id}",
                    "timestamp": "2026-12-24T00:00:00Z",
                    "type": "agent.status",
                    "source": "agent",
                    "status": "idle",
                }
            )
            return "Rishikesh is set for 3 days with rafting and camp stays."

        session = VoiceHarnessSession(
            send_json,
            send_binary,
            session_id="sess_test",
            deep_runner=fake_runner,
        )
        await session.init()
        await session.handle_client_message(
            {"type": "text_input", "text": "Plan a 3-day trip to Rishikesh"}
        )

        # Wait for cached ack + background job completion.
        for _ in range(30):
            if any(
                e.get("type") == "job_update" and e["job"]["status"] == "completed" for e in events
            ):
                break
            await asyncio.sleep(0.03)

        assert any(
            e.get("type") == "assistant_start" and e.get("mode") == "delegation_ack" for e in events
        )
        assert any(e.get("type") == "agent_event" for e in events)
        ack_done = next(e for e in events if e.get("type") == "assistant_complete")
        assert ack_done["waterfall"]["phraseCacheHit"] is True

        # Signal playback completion so idle-turn job announcement fires without overlap.
        await session.handle_client_message({"type": "playback_idle", "turnId": ack_done["turnId"]})
        for _ in range(40):
            if any(
                e.get("type") == "assistant_start" and e.get("mode") == "job_announcement"
                for e in events
            ):
                break
            await asyncio.sleep(0.03)
        await asyncio.sleep(0.15)
        assert any(
            e.get("type") == "assistant_start" and e.get("mode") == "job_announcement"
            for e in events
        )
        assert audio
        await session.close()

    asyncio.run(run())


def test_session_echo_filter_and_backchannel_tone():
    async def run():
        events: list[dict] = []

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        async def fake_bc(_text, _http):
            return ("Oh nice, keep going!", "excited")

        async def fake_bc_tts(_text, _tone):
            yield PcmFrame(pcm=b"\x00\x00" * 100, sample_rate=22_050)

        session = VoiceHarnessSession(
            send_json,
            send_binary,
            backchannel_fn=fake_bc,
            backchannel_tts_fn=fake_bc_tts,
        )
        await session.init()
        session._record_assistant_spoken("I'm doing well thanks how can I help you today")
        assert session.is_lexical_echo("doing well thanks how can I help")
        await session.handle_final_utterance("doing well thanks how can I help")
        assert any(
            e.get("type") == "echo_suppressed" and e.get("source") == "transcript" for e in events
        )

        # Bare ASR onset during speaker playback must not abort the active turn.
        session._state = "SPEAKING"
        await session._handle_vad("speech_start", "asr")
        assert any(e.get("type") == "echo_suppressed" and e.get("source") == "asr" for e in events)

        # Dynamic tone-matched backchannel fires cleanly on CONTINUE_LISTENING.
        session._state = "IDLE"
        session._active_turn_task = None
        session._awaiting_playback_turn = None
        await session.handle_final_utterance(
            "We are really excited about visiting Goa and...",
            simulate_incomplete=True,
        )
        for _ in range(20):
            if any(
                e.get("type") == "assistant_start" and e.get("mode") == "backchannel"
                for e in events
            ):
                break
            await asyncio.sleep(0.02)
        bc = next(
            e
            for e in events
            if e.get("type") == "assistant_start" and e.get("mode") == "backchannel"
        )
        assert bc["tone"] == "excited"
        assert bc["turnId"] >= 100_000

        # Switching to headphones mode bypasses lexical echo suppression.
        await session.handle_client_message({"type": "set_audio_mode", "mode": "headphones"})
        assert session.is_lexical_echo("doing well thanks how can I help") is False
        await session.close()

    asyncio.run(run())


def test_barge_in_truncates_heard_context():
    async def run():
        events: list[dict] = []

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        session = VoiceHarnessSession(send_json, send_binary)
        await session.init()
        session._active_turn_id = 3
        session._active_turn_sentences = ["First sentence.", "Second sentence.", "Third sentence."]
        session._active_turn_played_seq = 0
        session._awaiting_playback_turn = 3

        await session.trigger_barge_in("User spoke")
        assert session._history[-1] == {
            "role": "assistant",
            "content": "First sentence. [interrupted]",
        }
        assert any(e.get("type") == "barge_in" and e.get("abortedTurnId") == 3 for e in events)
        await session.close()

    asyncio.run(run())


def test_ws_voice_requires_cookie_and_runs_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/voice.sqlite")
    monkeypatch.delenv("SAFAR_ENABLE_SARVAM", raising=False)
    with TestClient(app) as client:
        # Unauthenticated WS must be rejected.
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect("/ws/voice?sessionId=sess_missing"):
                pass
        assert exc_info.value.code == 1008

        # Create authenticated session and connect to /ws/voice.
        created = client.post(
            "/api/sessions",
            json={
                "snapshot": {
                    "sessionId": "pending",
                    "stateRevision": 1,
                    "trip": {"id": "voice-trip"},
                }
            },
        )
        assert created.status_code == 200
        sid = created.json()["sessionId"]

        with client.websocket_connect(f"/ws/voice?sessionId={sid}") as ws:
            ready = ws.receive_json()
            assert ready["type"] == "ready"
            assert ready["sessionId"] == sid

            ws.send_text(json.dumps({"type": "ping", "ts": 42}))
            assert ws.receive_json() == {"type": "pong", "ts": 42}

            ws.send_text(json.dumps({"type": "text_input", "text": "hello"}))
            seen_complete = False
            seen_binary = False
            for _ in range(80):
                pkt = ws.receive()
                if pkt.get("bytes") is not None:
                    decoded = decode_pcm_frame(pkt["bytes"])
                    assert decoded is not None
                    seen_binary = True
                elif pkt.get("text"):
                    data = json.loads(pkt["text"])
                    if data.get("type") == "assistant_complete":
                        seen_complete = True
                        break
            assert seen_complete
            assert seen_binary


def test_indic_lexical_echo_tokenization_and_snapshot_context():
    async def run():
        events: list[dict] = []
        seen_state_contexts: list[dict | None] = []

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        async def fake_router(utt, ctx, http, simulate_incomplete=False, state_context=None):
            seen_state_contexts.append(state_context)
            return mock_route_utterance(utt, simulate_incomplete=simulate_incomplete)

        session = VoiceHarnessSession(send_json, send_binary, route_fn=fake_router)
        await session.init()
        # Lexical echo rejection works across non-Devanagari Indian scripts (Tamil, Bengali, Odia).
        for phrase in (
            "நான் உங்கள் பயணத்தை புதுப்பிக்கிறேன்",
            "আমি আপনার ভ্রমণ পরিকল্পনা আপডেট করছি",
            "ମୁଁ ଆପଣଙ୍କ ଯାତ୍ରା ଯୋଜନା ଅପଡେଟ୍ କରୁଛି",
        ):
            session._recent_assistant.clear()
            session._record_assistant_spoken(phrase)
            assert session.is_lexical_echo(phrase), phrase

        await session.handle_client_message(
            {
                "type": "sync_snapshot",
                "snapshot": {
                    "view": "tickets",
                    "phase": "research",
                    "destinationName": "Kyoto",
                    "pendingConfirmationId": "tok_9",
                    "trip": {
                        "origin": "Mumbai",
                        "days": 5,
                        "travellers": 2,
                        "month": "April",
                        "budgetPerPerson": 60000,
                    },
                    "budget": {"totalPerPerson": 54000},
                    "loadedPricingSummary": {"flights": {"status": "sandbox", "isSandbox": True}},
                },
            }
        )
        await session.handle_final_utterance("Compare Kyoto and Bali flights")
        assert seen_state_contexts
        sc = seen_state_contexts[-1]
        assert sc is not None
        assert sc["view"] == "tickets"
        assert sc["destination"] == "Kyoto"
        assert sc["origin"] == "Mumbai"
        assert sc["pendingConfirmation"] is True
        assert "flights:sandbox" in sc["pricingStatus"]
        await session.close()

    asyncio.run(run())


def test_router_delegates_dynamic_pricing_compare_and_voice_prompt():
    from safar.voice_harness.fast_llm import build_fast_voice_system_prompt

    for q in (
        "Compare Kyoto and Bali",
        "What are the live flight prices to Paris?",
        "Show me the cheapest stay",
        "Refresh fares please",
    ):
        assert mock_route_utterance(q)["decision"] == "DELEGATE_DEEP_WORK", q

    prompt = build_fast_voice_system_prompt(
        "Respond in English.",
        {
            "view": "stays",
            "destination": "Bali",
            "origin": "Bengaluru",
            "days": 4,
            "budgetPerPerson": 35000,
            "pricingStatus": "flights:sandbox",
            "pendingConfirmation": True,
        },
    )
    assert "ANY destination worldwide" in prompt
    assert "view=stays" in prompt
    assert "destination=Bali" in prompt
    assert "flights:sandbox" in prompt
    assert "booking_preview_awaiting_manual_button=true" in prompt


def test_job_manager_emits_agent_error_on_failure():
    async def run():
        events: list[dict] = []

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        async def failing_runner(_job_id, _prompt, _emit):
            raise RuntimeError("boom")

        session = VoiceHarnessSession(
            send_json, send_binary, session_id="sess_err", deep_runner=failing_runner
        )
        await session.init()
        session._jobs.enqueue("Plan a trip to Rome")
        for _ in range(30):
            if any(
                e.get("type") == "job_update" and e["job"]["status"] == "failed" for e in events
            ):
                break
            await asyncio.sleep(0.02)
        assert any(
            e.get("type") == "agent_event"
            and e["event"].get("type") == "agent.error"
            and e["event"].get("retryable") is True
            for e in events
        )
        await session.close()

    asyncio.run(run())


def test_multilingual_router_chunker_abbreviations_and_job_notes():
    from safar.voice_harness.fast_llm import build_fast_voice_system_prompt

    # Hinglish and Indic script trip commands promote cleanly to DELEGATE_DEEP_WORK.
    for utt in (
        "Manali jana hai sasta hotel dikhao",
        "ऋषिकेश के लिए बस और होटल दिखाओ",
        "গোয়ার আবহাওয়া কেমন?",
        "சென்னைக்கு ரயில் டிக்கெட்",
        "ଜୟପୁର ପାଣିପାଗ ଦେଖାଅ",
    ):
        assert mock_route_utterance(utt)["decision"] == "DELEGATE_DEEP_WORK", utt

    # Chunker must not split mid-sentence on Rs., Dr., or Devanagari double danda.
    chunker = SentenceChunker(clause_word_threshold=12, first_clause_word_threshold=5)
    parts = chunker.push("Budget is Rs. 5,000 with Dr. Rao. Enjoy your trip!")
    parts.extend(chunker.flush())
    assert parts == ["Budget is Rs. 5,000 with Dr. Rao.", "Enjoy your trip!"]

    prompt = build_fast_voice_system_prompt(
        "Respond in English.",
        {
            "view": "itinerary",
            "destination": "Goa",
            "transportMode": "flight",
            "stayStyle": "guesthouse",
            "isOverBudget": True,
            "deltaFromTarget": -2500,
            "recentJobNotes": ["Job job_1 completed: Added Goa beaches."],
        },
    )
    assert "transport=flight" in prompt
    assert "over_budget_by=INR 2500" in prompt
    assert "Job job_1 completed: Added Goa beaches." in prompt


def test_speculative_fallback_tts_isolation_and_no_mid_history_system():
    async def run():
        events: list[dict] = []
        calls = 0

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        async def flaky_fast(messages, _http, mode, mock_text_override=None):
            nonlocal calls
            calls += 1
            # Ensure background job notes are NOT injected as mid-history role="system" messages.
            assert all(m["role"] != "system" for m in messages[1:])
            if calls == 1:
                raise RuntimeError("speculative hiccup")
            fake_sk = "sk_" + "ZzYyXx9876543210WwVv"
            yield f"Recovered reply. Secret {fake_sk}."

        async def failing_tts(_sentence, _seq, _on_meta):
            raise RuntimeError("tts glitch")
            yield PcmFrame(pcm=b"", sample_rate=22_050)  # pragma: no cover

        session = VoiceHarnessSession(
            send_json,
            send_binary,
            user="u_voice_test",
            fast_fn=flaky_fast,
            tts_fn=failing_tts,
        )
        await session.init()
        await session._on_job_complete(
            {
                "jobId": "job_42",
                "status": "completed",
                "result": {"summary": "Updated Rishikesh stays."},
            }
        )
        await session.handle_final_utterance("Hi there how are you doing today")
        for _ in range(40):
            if any(e.get("type") == "assistant_complete" for e in events):
                break
            await asyncio.sleep(0.02)
        done = next(e for e in events if e.get("type") == "assistant_complete")
        assert done["waterfall"]["speculativeFallback"] is True
        assert done["waterfall"]["ttsErrorCount"] >= 1
        assert "sk_" not in done["text"]
        assert "Recovered reply." in done["text"]
        await session.close()

    asyncio.run(run())

def test_voice_snapshot_sync_coalesces_stale_frames_and_flushes_before_jobs(monkeypatch):
    import importlib

    job_manager_module = importlib.import_module("safar.voice_harness.job_manager")

    async def run():
        events: list[dict] = []

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        class FakeDb:
            def __init__(self):
                self.current = {
                    "sessionId": "sess_sync",
                    "stateRevision": 1,
                    "trip": {"id": "sync-trip"},
                }
                self.sync_calls: list[int] = []
                self.session_calls = 0
                self.block_next_sync = True
                self.sync_started = asyncio.Event()
                self.sync_gate = asyncio.Event()

            async def session(self, _session_id, _user):
                self.session_calls += 1
                return dict(self.current)

            async def sync(self, snap):
                self.sync_calls.append(snap.stateRevision)
                if self.block_next_sync:
                    self.block_next_sync = False
                    self.sync_started.set()
                    await self.sync_gate.wait()
                if snap.stateRevision < self.current["stateRevision"]:
                    return False
                self.current = snap.model_dump()
                return True

            async def finish(self, *_args, **_kwargs):
                return None

        seen_revisions: list[int] = []

        class FakeAgent:
            def __init__(self, frame, *_args, **_kwargs):
                seen_revisions.append(frame.snapshot.stateRevision)
                self.events = []
                self.history = []
                self.last_snapshot = None

            async def run(self):
                return None

        monkeypatch.setattr(job_manager_module, "Agent", FakeAgent)
        db = FakeDb()
        session = VoiceHarnessSession(
            send_json,
            send_binary,
            db=db,
            session_id="sess_sync",
            user="u_sync",
        )
        await session.init()
        assert db.session_calls == 1
        assert session._snapshot["stateRevision"] == 1

        # Stale frames are rejected before mutating local voice state or persistence.
        stale = Snapshot.model_validate(
            {"sessionId": "sess_sync", "stateRevision": 0, "trip": {"id": "sync-trip"}}
        )
        assert session.apply_client_snapshot(stale) is False
        assert session._snapshot["stateRevision"] == 1
        assert db.sync_calls == []

        snap2 = Snapshot.model_validate(
            {"sessionId": "sess_sync", "stateRevision": 2, "trip": {"id": "sync-trip"}}
        )
        assert session.apply_client_snapshot(snap2) is True
        await asyncio.wait_for(db.sync_started.wait(), timeout=1.0)

        # Frames arriving while a write is in flight coalesce to the latest revision.
        snap3 = Snapshot.model_validate(
            {"sessionId": "sess_sync", "stateRevision": 3, "trip": {"id": "sync-trip"}}
        )
        snap4 = Snapshot.model_validate(
            {"sessionId": "sess_sync", "stateRevision": 4, "trip": {"id": "sync-trip"}}
        )
        assert session.apply_client_snapshot(snap3) is True
        assert session.apply_client_snapshot(snap4) is True
        assert session._snapshot["stateRevision"] == 4

        db.sync_gate.set()
        await session.flush_snapshot_writes()
        assert db.sync_calls == [2, 4]
        assert db.current["stateRevision"] == 4

        # Deep jobs wait for the pending snapshot write before reading persisted state.
        db.sync_started = asyncio.Event()
        db.sync_gate = asyncio.Event()
        db.block_next_sync = True
        db.session_calls = 0
        snap5 = Snapshot.model_validate(
            {"sessionId": "sess_sync", "stateRevision": 5, "trip": {"id": "sync-trip"}}
        )
        assert session.apply_client_snapshot(snap5) is True
        await asyncio.wait_for(db.sync_started.wait(), timeout=1.0)
        job = asyncio.create_task(session._jobs._run_safar_agent("job_sync", "Plan a trip"))
        await asyncio.sleep(0.02)
        assert db.session_calls == 0
        db.sync_gate.set()
        result = await asyncio.wait_for(job, timeout=1.0)
        assert result[0]
        assert db.session_calls == 1
        assert seen_revisions == [5]
        await session.close()

    asyncio.run(run())


def test_streaming_asr_prewarms_and_buffers_opening_audio(monkeypatch):
    import safar.voice_harness.asr as asr_module

    monkeypatch.setenv("VOICE_MOCK_MODE", "false")
    monkeypatch.setenv("SAFAR_ENABLE_SARVAM", "true")
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")

    async def run():
        sent: list[bytes] = []
        gate = asyncio.Event()

        class FakeWs:
            def __init__(self):
                self._stop = asyncio.Event()

            async def send(self, raw):
                sent.append(raw)

            async def close(self):
                self._stop.set()

            def __aiter__(self):
                return self

            async def __anext__(self):
                await self._stop.wait()
                raise StopAsyncIteration

        async def fake_connect(*_args, **_kwargs):
            await gate.wait()
            return FakeWs()

        monkeypatch.setattr(asr_module.websockets, "connect", fake_connect)

        async def noop(*_args):
            return None

        adapter = asr_module.StreamingAsrAdapter(noop, noop, noop, noop)
        adapter.prewarm()
        await adapter.push_pcm16(b"\x01\x00" * 512)
        await adapter.push_pcm16(b"\x02\x00" * 512)
        assert sent == []
        gate.set()
        for _ in range(60):
            if len(sent) >= 2:
                break
            await asyncio.sleep(0.01)
        assert len(sent) == 2
        first = base64.b64decode(json.loads(sent[0])["audio"]["data"])
        second = base64.b64decode(json.loads(sent[1])["audio"]["data"])
        assert first[44:46] == b"\x01\x00"
        assert second[44:46] == b"\x02\x00"
        assert adapter.is_connected is True
        await adapter.close()

    asyncio.run(run())


def test_full_duplex_barge_in_from_interim_and_while_thinking():
    async def run():
        events: list[dict] = []

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        session = VoiceHarnessSession(send_json, send_binary)
        await session.init()
        session._record_assistant_spoken("I am checking your itinerary right now")
        session._state = "SPEAKING"
        session._active_turn_id = 4
        session._awaiting_playback_turn = 4
        session._active_turn_sentences = ["I am checking your itinerary right now"]
        session._active_turn_played_seq = -1

        # Leaked assistant audio in a partial transcript must not interrupt playback.
        await session._on_asr_interim("checking your itinerary")
        assert not any(e.get("type") == "barge_in" for e in events)

        # Genuine user speech interrupts immediately from the interim transcript.
        await session._on_asr_interim("show me hotels")
        assert any(e.get("type") == "barge_in" and e["abortedTurnId"] == 4 for e in events)

        # In speakers mode, ASR onset while thinking has no playback to echo so it barges in.
        events.clear()
        session._state = "THINKING"
        session._active_turn_id = 5
        task = asyncio.create_task(asyncio.sleep(10))
        session._active_turn_task = task
        await session._handle_vad("speech_start", "asr")
        assert any(e.get("type") == "barge_in" and e["abortedTurnId"] == 5 for e in events)
        await asyncio.sleep(0)
        assert task.cancelled() or task.done()
        await session.close()

    asyncio.run(run())


def test_voice_latency_telemetry_tracks_audible_playback():
    async def run():
        events: list[dict] = []

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        session = VoiceHarnessSession(send_json, send_binary)
        await session.init()
        await session.handle_final_utterance("hello there how are you")
        for _ in range(60):
            if any(e.get("type") == "assistant_complete" for e in events):
                break
            await asyncio.sleep(0.02)
        done = next(e for e in events if e.get("type") == "assistant_complete")
        assert done["waterfall"]["ttfaMs"] is not None
        await session.handle_client_message(
            {"type": "playback_started", "turnId": done["turnId"]}
        )
        snap = session.snapshot()
        assert snap["lastAudibleTtfaMs"] is not None
        assert snap["audibleTtfaP50Ms"] == snap["lastAudibleTtfaMs"]
        assert snap["ttfaP50Ms"] == done["waterfall"]["ttfaMs"]
        assert snap["speechEagerness"] in ("low", "medium", "high")
        await session.close()

    asyncio.run(run())


def test_long_job_emits_one_localized_progress_update(monkeypatch):
    monkeypatch.setenv("VOICE_JOB_PROGRESS_SEC", "0.12")

    async def run():
        events: list[dict] = []

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        async def instant_fast(_messages, _http, mode, mock_text_override=None):
            yield "Got it, working on that in the background."

        async def slow_runner(_job_id, _prompt, _emit):
            await asyncio.sleep(0.5)
            return "Trip updated with live stays."

        session = VoiceHarnessSession(
            send_json,
            send_binary,
            fast_fn=instant_fast,
            deep_runner=slow_runner,
        )
        await session.init()
        await session.handle_client_message(
            {"type": "text_input", "text": "Plan a 3-day trip to Rishikesh"}
        )
        for _ in range(80):
            if any(e.get("type") == "assistant_complete" for e in events):
                break
            await asyncio.sleep(0.02)
        ack = next(e for e in events if e.get("type") == "assistant_complete")
        await session.handle_client_message({"type": "playback_idle", "turnId": ack["turnId"]})

        for _ in range(100):
            if any(
                e.get("type") == "assistant_start" and e.get("mode") == "job_progress"
                for e in events
            ):
                break
            await asyncio.sleep(0.02)
        progress = next(
            e
            for e in events
            if e.get("type") == "assistant_start" and e.get("mode") == "job_progress"
        )
        assert progress["language"] == "en-IN"
        for _ in range(100):
            if any(
                e.get("type") == "assistant_complete" and e.get("turnId") == progress["turnId"]
                for e in events
            ):
                break
            await asyncio.sleep(0.02)
        update = next(
            e
            for e in events
            if e.get("type") == "assistant_complete" and e.get("turnId") == progress["turnId"]
        )
        assert update["text"] == DELEGATION_PROGRESS_BY_LANG["en-IN"]
        assert sum(1 for e in events if e.get("mode") == "job_progress") == 1

        for _ in range(100):
            if any(
                e.get("type") == "job_update" and e["job"]["status"] == "completed"
                for e in events
            ):
                break
            await asyncio.sleep(0.02)
        snap = session.snapshot()
        assert snap["lastJobDurationMs"] is not None
        assert snap["jobDurationP50Ms"] is not None
        await session.close()

    asyncio.run(run())


def test_speech_eagerness_and_prompt_sections(monkeypatch):
    from safar.voice_harness.fast_llm import build_fast_voice_system_prompt

    monkeypatch.setenv("VOICE_SPEECH_EAGERNESS", "high")
    assert voice_settings.speech_eagerness == "high"
    assert voice_settings.hold_auto_resume_sec < 2.2
    assert voice_settings.router_continue_threshold > 0.85
    assert HINGLISH_DELEGATION_PROGRESS

    prompt = build_fast_voice_system_prompt("Respond only in English.")
    for section in (
        "# Role and Objective",
        "# Reasoning and Pace",
        "# Preambles",
        "# Verbosity",
        "# Unclear Audio and Silence",
        "# Trip Data and Honesty",
    ):
        assert section in prompt


def test_barge_in_keeps_background_delegation_running():
    async def run():
        events: list[dict] = []
        started = asyncio.Event()
        release = asyncio.Event()

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        async def slow_runner(_job_id, _prompt, _emit):
            started.set()
            await release.wait()
            return "Background trip updated."

        session = VoiceHarnessSession(send_json, send_binary, deep_runner=slow_runner)
        await session.init()
        job = session._jobs.enqueue("Plan a trip to Manali")
        await asyncio.wait_for(started.wait(), timeout=1.0)

        session._state = "THINKING"
        session._active_turn_id = 9
        active = asyncio.create_task(asyncio.sleep(10))
        session._active_turn_task = active
        await session.trigger_barge_in("User spoke")
        await asyncio.sleep(0)
        assert active.cancelled() or active.done()

        release.set()
        for _ in range(80):
            if any(
                e.get("type") == "job_update"
                and e["job"]["jobId"] == job["jobId"]
                and e["job"]["status"] == "completed"
                for e in events
            ):
                break
            await asyncio.sleep(0.02)
        assert any(
            e.get("type") == "job_update"
            and e["job"]["jobId"] == job["jobId"]
            and e["job"]["status"] == "completed"
            for e in events
        )
        await session.close()

    asyncio.run(run())


# ---------------------------------------------------------------------------
# Live voice-path protocol reliability regressions
# ---------------------------------------------------------------------------


def _live_voice_env(monkeypatch):
    monkeypatch.setenv("VOICE_MOCK_MODE", "false")
    monkeypatch.setenv("SAFAR_ENABLE_SARVAM", "true")
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")


def test_tts_config_uses_language_code_and_sends_keepalive_ping(monkeypatch):
    import safar.voice_harness.tts as tts_module

    _live_voice_env(monkeypatch)
    monkeypatch.setattr(tts_module, "TTS_KEEPALIVE_SECONDS", 0.01)

    async def run():
        connected: list[tuple[str, object]] = []

        class FakeWs:
            def __init__(self):
                self.state = "OPEN"
                self.sent: list[dict] = []
                self.closed = False

            async def send(self, raw):
                self.sent.append(json.loads(raw))

            async def recv(self):
                await asyncio.Event().wait()

            async def close(self):
                self.state = "CLOSED"
                self.closed = True

        async def fake_connect(url, **_kwargs):
            ws = FakeWs()
            connected.append((url, ws))
            return ws

        monkeypatch.setattr(tts_module.websockets, "connect", fake_connect)
        session = tts_module.PersistentTtsSession(
            language_code="hi-IN", speaker="simran_hi_companion"
        )
        try:
            ws = await session._ensure_connected()
            url, _ = connected[0]
            assert "send_completion_event=true" in url
            config = ws.sent[0]
            assert config["type"] == "config"
            assert config["data"]["language_code"] == "hi-IN"
            assert config["data"]["speaker"] == "simran_hi_companion"
            assert "target_language_code" not in config["data"]
            for _ in range(60):
                if {"type": "ping"} in ws.sent:
                    break
                await asyncio.sleep(0.01)
            assert {"type": "ping"} in ws.sent
        finally:
            await session.close()
        assert ws.closed is True

    asyncio.run(run())


def test_tts_recovers_stale_socket_and_split_wav_header(monkeypatch):
    import safar.voice_harness.tts as tts_module
    from safar.voice_harness.asr import wrap_pcm16_as_wav

    _live_voice_env(monkeypatch)

    async def run():
        wav = wrap_pcm16_as_wav(b"\x01\x00\x02\x00", 22_050)
        assert len(wav) > 44

        class StaleWs:
            def __init__(self):
                self.state = "OPEN"
                self.closed = False

            async def send(self, _raw):
                return None

            async def recv(self):
                raise ConnectionError("stale idle socket")

            async def close(self):
                self.state = "CLOSED"
                self.closed = True

        class RecoveredWs:
            def __init__(self):
                self.state = "OPEN"
                self.sent: list[dict] = []
                self.closed = False
                self._script = [
                    {"type": "audio", "data": {"audio": base64.b64encode(wav[:20]).decode()}},
                    {"type": "audio", "data": {"audio": base64.b64encode(wav[20:]).decode()}},
                    {"type": "event", "data": {"event_type": "final"}},
                ]

            async def send(self, raw):
                self.sent.append(json.loads(raw))

            async def recv(self):
                if self._script:
                    return json.dumps(self._script.pop(0))
                await asyncio.Event().wait()

            async def close(self):
                self.state = "CLOSED"
                self.closed = True

        stale_ws = StaleWs()
        recovered_ws = RecoveredWs()
        sockets = [stale_ws, recovered_ws]
        connect_calls = 0

        async def fake_connect(*_args, **_kwargs):
            nonlocal connect_calls
            connect_calls += 1
            return sockets.pop(0)

        monkeypatch.setattr(tts_module.websockets, "connect", fake_connect)
        session = tts_module.PersistentTtsSession(language_code="en-IN")
        try:
            frames = [frame async for frame in session.stream_sentence("Hello there.", 0)]
            assert connect_calls >= 2
            assert len(frames) == 1
            assert frames[0].pcm == b"\x01\x00\x02\x00"
            assert frames[0].sample_rate == 22_050
            assert any(m.get("type") == "text" for m in recovered_ws.sent)
            assert stale_ws.closed is True
        finally:
            await session.close()

    asyncio.run(run())


def test_tts_set_language_while_busy_recycles_before_next_sentence(monkeypatch):
    import safar.voice_harness.tts as tts_module
    from safar.voice_harness.asr import wrap_pcm16_as_wav

    _live_voice_env(monkeypatch)

    async def run():
        class OldWs:
            def __init__(self):
                self.state = "OPEN"
                self.sent: list[dict] = []
                self.closed = False

            async def send(self, raw):
                self.sent.append(json.loads(raw))

            async def recv(self):
                await asyncio.Event().wait()

            async def close(self):
                self.state = "CLOSED"
                self.closed = True

        wav = wrap_pcm16_as_wav(b"\x05\x00", 22_050)

        class NewWs:
            def __init__(self):
                self.state = "OPEN"
                self.sent: list[dict] = []
                self.closed = False
                self._script = [
                    {"type": "audio", "data": {"audio": base64.b64encode(wav).decode()}},
                    {"type": "event", "data": {"event_type": "final"}},
                ]

            async def send(self, raw):
                self.sent.append(json.loads(raw))

            async def recv(self):
                if self._script:
                    return json.dumps(self._script.pop(0))
                await asyncio.Event().wait()

            async def close(self):
                self.state = "CLOSED"
                self.closed = True

        old_ws = OldWs()
        new_ws = NewWs()

        async def fake_connect(*_args, **_kwargs):
            return new_ws

        monkeypatch.setattr(tts_module.websockets, "connect", fake_connect)
        session = tts_module.PersistentTtsSession(
            language_code="en-IN", speaker="aparna_en_companion"
        )
        try:
            session._ws = old_ws
            session._busy = True
            assert session.set_language("hi-IN", "simran_hi_companion") is True
            # Mid-sentence switch must not mutate or close the active socket.
            assert old_ws.closed is False
            assert old_ws.sent == []
            assert session._pending_reconfigure is True

            session._busy = False
            frames = [frame async for frame in session.stream_sentence("नमस्ते।", 0)]
            await asyncio.sleep(0)
            assert old_ws.closed is True
            assert len(frames) == 1
            config = new_ws.sent[0]
            assert config["type"] == "config"
            assert config["data"]["language_code"] == "hi-IN"
            assert config["data"]["speaker"] == "simran_hi_companion"
        finally:
            await session.close()

    asyncio.run(run())


def test_tts_chunk_idle_timeout_tolerates_slow_chunks(monkeypatch):
    import safar.voice_harness.tts as tts_module
    from safar.voice_harness.asr import wrap_pcm16_as_wav

    assert tts_module.TTS_CHUNK_IDLE_TIMEOUT_SEC >= 4.0
    assert tts_module.TTS_FIRST_CHUNK_TIMEOUT_SEC >= 8.0
    _live_voice_env(monkeypatch)

    async def run():
        wav = wrap_pcm16_as_wav(b"\x03\x00", 22_050)

        class SlowWs:
            def __init__(self):
                self.state = "OPEN"
                self.closed = False
                self._script = [
                    {
                        "delay": 0.0,
                        "msg": {
                            "type": "audio",
                            "data": {"audio": base64.b64encode(wav).decode()},
                        },
                    },
                    {
                        "delay": 1.75,
                        "msg": {
                            "type": "audio",
                            "data": {"audio": base64.b64encode(b"\x04\x00").decode()},
                        },
                    },
                    {"delay": 0.0, "msg": {"type": "event", "data": {"event_type": "final"}}},
                ]

            async def send(self, _raw):
                return None

            async def recv(self):
                step = self._script.pop(0)
                if step["delay"]:
                    await asyncio.sleep(step["delay"])
                return json.dumps(step["msg"])

            async def close(self):
                self.state = "CLOSED"
                self.closed = True

        async def fake_connect(*_args, **_kwargs):
            return SlowWs()

        monkeypatch.setattr(tts_module.websockets, "connect", fake_connect)
        session = tts_module.PersistentTtsSession(language_code="en-IN")
        try:
            frames = [frame async for frame in session.stream_sentence("A slow sentence.", 0)]
            assert b"".join(frame.pcm for frame in frames) == b"\x03\x00\x04\x00"
        finally:
            await session.close()

    asyncio.run(run())


def test_voice_tts_total_failure_surfaces_error_and_retry_recovers():
    async def run():
        async def send_json(_msg):
            return None

        async def send_binary(_frame):
            return None

        async def fast_reply(_messages, _http, mode, mock_text_override=None):
            yield "Hello there, I am right here."

        async def always_failing_tts(_sentence, _seq, _on_meta):
            raise RuntimeError("bulbul down")
            yield PcmFrame(pcm=b"", sample_rate=22_050)  # pragma: no cover

        events_fail: list[dict] = []

        async def send_json_fail(msg):
            events_fail.append(msg)

        failing = VoiceHarnessSession(
            send_json_fail,
            send_binary,
            fast_fn=fast_reply,
            tts_fn=always_failing_tts,
        )
        await failing.init()
        await failing.handle_final_utterance("hello there how are you")
        for _ in range(80):
            if any(
                e.get("type") == "error" and e.get("scope") == "tts" for e in events_fail
            ):
                break
            await asyncio.sleep(0.02)
        complete_idx = next(
            i for i, e in enumerate(events_fail) if e.get("type") == "assistant_complete"
        )
        error_idx = next(
            i
            for i, e in enumerate(events_fail)
            if e.get("type") == "error" and e.get("scope") == "tts"
        )
        assert error_idx > complete_idx
        await failing.close()

        tts_calls = 0

        async def flaky_tts(_sentence, _seq, _on_meta):
            nonlocal tts_calls
            tts_calls += 1
            if tts_calls == 1:
                raise RuntimeError("transient tts glitch")
            yield PcmFrame(pcm=b"\x01\x00" * 120, sample_rate=22_050)

        events_ok: list[dict] = []
        audio_ok: list[bytes] = []

        async def send_json_ok(msg):
            events_ok.append(msg)

        async def send_binary_ok(frame):
            audio_ok.append(frame)

        recovering = VoiceHarnessSession(
            send_json_ok,
            send_binary_ok,
            fast_fn=fast_reply,
            tts_fn=flaky_tts,
        )
        await recovering.init()
        await recovering.handle_final_utterance("hello there how are you")
        for _ in range(80):
            if any(e.get("type") == "assistant_complete" for e in events_ok):
                break
            await asyncio.sleep(0.02)
        assert any(e.get("type") == "assistant_complete" for e in events_ok)
        assert not any(e.get("type") == "error" and e.get("scope") == "tts" for e in events_ok)
        assert tts_calls == 2
        assert audio_ok
        await recovering.close()

    asyncio.run(run())


def test_router_failure_falls_back_to_local_heuristic_without_silence():
    async def run():
        events: list[dict] = []
        audio: list[bytes] = []

        async def send_json(msg):
            events.append(msg)

        async def send_binary(frame):
            audio.append(frame)

        async def failing_router(*_args, **_kwargs):
            raise TimeoutError("sarvam-prism timed out")

        async def fast_reply(_messages, _http, mode, mock_text_override=None):
            yield "Hey there, I am listening."

        session = VoiceHarnessSession(
            send_json,
            send_binary,
            route_fn=failing_router,
            fast_fn=fast_reply,
        )
        await session.init()
        await session.handle_final_utterance("hello there how are you")
        for _ in range(80):
            if any(e.get("type") == "assistant_complete" for e in events):
                break
            await asyncio.sleep(0.02)
        gate_msg = next(e for e in events if e.get("type") == "gate_decision")
        assert gate_msg["gate"]["fallback"] is True
        assert gate_msg["gate"]["model"] == "local-heuristic-fallback"
        assert gate_msg["gate"]["decision"] == "QUICK_REPLY"
        assert any(e.get("type") == "assistant_complete" for e in events)
        assert audio
        assert not any(
            e.get("type") == "error" and e.get("scope") == "router" for e in events
        )
        await session.close()

    asyncio.run(run())


def test_playback_idle_before_watchdog_arms_finishes_turn_immediately():
    from time import monotonic

    async def run():
        events: list[dict] = []
        audio: list[bytes] = []
        holder: dict[str, VoiceHarnessSession] = {}

        async def send_json(msg):
            events.append(msg)
            session = holder.get("session")
            if session is not None and msg.get("type") == "assistant_complete":
                # Simulate the client draining playback before the server arms its watchdog.
                await session.handle_client_message(
                    {"type": "playback_idle", "turnId": msg["turnId"]}
                )

        async def send_binary(frame):
            audio.append(frame)

        async def fast_reply(_messages, _http, mode, mock_text_override=None):
            yield "Sure thing."

        async def slow_audio_tts(_sentence, _seq, _on_meta):
            # 4 seconds of nominal audio => ~4.45s watchdog if idle is missed.
            yield PcmFrame(pcm=b"\x00\x00" * 400, sample_rate=100)

        session = VoiceHarnessSession(
            send_json,
            send_binary,
            fast_fn=fast_reply,
            tts_fn=slow_audio_tts,
        )
        holder["session"] = session
        await session.init()
        started = monotonic()
        await session.handle_final_utterance("hello there how are you")
        for _ in range(80):
            if any(e.get("type") == "assistant_complete" for e in events):
                break
            await asyncio.sleep(0.01)
        assert any(e.get("type") == "assistant_complete" for e in events)
        assert audio
        for _ in range(80):
            if session._state == "IDLE" and session._awaiting_playback_turn is None:
                break
            await asyncio.sleep(0.01)
        elapsed = monotonic() - started
        assert session._state == "IDLE"
        assert session._awaiting_playback_turn is None
        assert elapsed < 1.5
        await session.close()

    asyncio.run(run())


def test_playback_idle_midstream_does_not_truncate_later_sentences():
    async def run():
        events: list[dict] = []
        audio: list[bytes] = []
        release_second = asyncio.Event()

        async def send_json(msg):
            events.append(msg)

        async def send_binary(frame):
            audio.append(frame)

        async def staged_fast(_messages, _http, mode, mock_text_override=None):
            yield "First sentence."
            await release_second.wait()
            yield " Second sentence."

        session = VoiceHarnessSession(
            send_json,
            send_binary,
            fast_fn=staged_fast,
        )
        await session.init()
        await session.handle_final_utterance("hello there how are you")
        for _ in range(80):
            if audio and session._active_turn_id:
                break
            await asyncio.sleep(0.01)
        turn_id = session._active_turn_id
        assert turn_id > 0
        # Client drains sentence 1 during the LLM gap; server must not end the turn yet.
        await session.handle_client_message({"type": "playback_idle", "turnId": turn_id})
        assert session._playback_idle_turn is None
        assert session._awaiting_playback_turn is None
        assert not any(e.get("type") == "assistant_complete" for e in events)
        release_second.set()
        for _ in range(100):
            if any(e.get("type") == "assistant_complete" for e in events):
                break
            await asyncio.sleep(0.01)
        complete = next(e for e in events if e.get("type") == "assistant_complete")
        assert complete["turnId"] == turn_id
        assert len(session._active_turn_sentences) == 2
        assert len(audio) >= 2
        await session.close()

    asyncio.run(run())


def test_asr_parses_streaming_error_data_error_field(monkeypatch):
    import safar.voice_harness.asr as asr_module

    _live_voice_env(monkeypatch)

    async def run():
        vad_events: list[tuple[str, str]] = []
        errors: list[str] = []
        stop = asyncio.Event()

        class FakeWs:
            def __init__(self):
                self.messages = [
                    json.dumps({"type": "events", "data": {"signal_type": "START_SPEECH"}}),
                    json.dumps(
                        {
                            "type": "error",
                            "data": {"error": "Invalid subscription key", "code": "401"},
                        }
                    ),
                ]

            async def send(self, _raw):
                return None

            async def close(self):
                stop.set()

            def __aiter__(self):
                return self

            async def __anext__(self):
                if self.messages:
                    return self.messages.pop(0)
                await stop.wait()
                raise StopAsyncIteration

        async def fake_connect(*_args, **_kwargs):
            return FakeWs()

        monkeypatch.setattr(asr_module.websockets, "connect", fake_connect)

        async def on_vad(event, source):
            vad_events.append((event, source))

        async def on_interim(_text):
            return None

        async def on_final(_text):
            return None

        async def on_error(message):
            errors.append(message)

        adapter = asr_module.StreamingAsrAdapter(on_vad, on_interim, on_final, on_error)
        adapter.start()
        for _ in range(80):
            if errors:
                break
            await asyncio.sleep(0.01)
        assert vad_events == [("speech_start", "asr")]
        assert errors == ["Invalid subscription key"]
        await adapter.close()

    asyncio.run(run())


def test_asr_realtime_protocol_event_schema_and_query(monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    import safar.voice_harness.asr as asr_module

    _live_voice_env(monkeypatch)
    monkeypatch.setenv("SARVAM_ASR_REALTIME", "true")
    monkeypatch.setenv("VOICE_ASR_LANGUAGE", "hi-IN")

    async def run():
        vad_events: list[tuple[str, str]] = []
        interims: list[str] = []
        finals: list[str] = []
        errors: list[str] = []
        sent: list[dict] = []
        connected_url: list[str] = []
        stop = asyncio.Event()

        class FakeWs:
            def __init__(self):
                self.messages = [
                    json.dumps({"event": "vad.speech_start", "utterance_idx": 0}),
                    json.dumps({"event": "transcript.partial", "text": "plan a trip"}),
                    json.dumps({"event": "vad.speech_end", "utterance_idx": 0}),
                    json.dumps({"event": "transcript.final", "text": "plan a trip to Goa"}),
                    json.dumps(
                        {
                            "event": "error",
                            "code": "invalid_config",
                            "is_fatal": False,
                            "message": "bad config",
                        }
                    ),
                ]

            async def send(self, raw):
                sent.append(json.loads(raw))

            async def close(self):
                stop.set()

            def __aiter__(self):
                return self

            async def __anext__(self):
                if self.messages:
                    return self.messages.pop(0)
                await stop.wait()
                raise StopAsyncIteration

        async def fake_connect(url, **_kwargs):
            connected_url.append(url)
            return FakeWs()

        monkeypatch.setattr(asr_module.websockets, "connect", fake_connect)

        async def on_vad(event, source):
            vad_events.append((event, source))

        async def on_interim(text):
            interims.append(text)

        async def on_final(text):
            finals.append(text)

        async def on_error(message):
            errors.append(message)

        adapter = asr_module.StreamingAsrAdapter(on_vad, on_interim, on_final, on_error)
        adapter.start()
        for _ in range(80):
            if errors:
                break
            await asyncio.sleep(0.01)
        assert connected_url
        parts = urlsplit(connected_url[0])
        query = parse_qs(parts.query)
        assert parts.path.endswith("/speech-to-text-realtime/ws")
        assert query["language_code"] == ["hi-IN"]
        assert "language-code" not in query
        assert query["stream_type"] == ["fast"]
        assert query["encoding"] == ["linear16"]
        assert query["sample_rate"] == ["16000"]

        raw_chunk = b"\x01\x00" * 100
        await adapter.push_pcm16(raw_chunk)
        payload = sent[-1]
        assert payload["event"] == "audio_input"
        assert base64.b64decode(payload["audio"]) == raw_chunk
        before_flush = len(sent)
        await adapter.flush()
        assert len(sent) == before_flush
        assert vad_events == [("speech_start", "asr"), ("speech_end", "asr")]
        assert interims == ["plan a trip"]
        assert finals == ["plan a trip to Goa"]
        assert errors == ["bad config"]
        await adapter.close()

    asyncio.run(run())


def test_ws_voice_authenticates_before_accept(monkeypatch):
    import safar.main as main_module

    async def run():
        order: list[str] = []

        class FakeWs:
            def __init__(self, cookie: str | None = "tok_123"):
                self.cookies = {"safar_workspace": cookie} if cookie else {}
                self.headers: dict[str, str] = {}
                self.accepted = False
                self.closed_code: int | None = None
                self.sent: list[dict] = []

            async def accept(self):
                order.append("accept")
                self.accepted = True

            async def close(self, code: int = 1000):
                order.append(f"close:{code}")
                self.closed_code = code

            async def send_json(self, payload):
                self.sent.append(payload)

            async def send_bytes(self, _frame):
                return None

            async def receive(self):
                return {"type": "websocket.disconnect"}

        class FakeDb:
            async def session(self, session_id, _user):
                order.append("db_session")
                assert not current_ws.accepted
                return {
                    "sessionId": session_id,
                    "stateRevision": 1,
                    "trip": {"id": "accept-order-trip"},
                }

        async def fake_auth(_ws):
            order.append("auth")
            assert not current_ws.accepted
            return {"id": "u_accept"}

        current_ws = FakeWs()
        monkeypatch.setattr(main_module, "is_authenticated_ws", fake_auth)
        monkeypatch.setattr(main_module.app.state, "db", FakeDb(), raising=False)
        monkeypatch.setattr(main_module.app.state, "ai", None, raising=False)
        monkeypatch.setattr(main_module.app.state, "active", {}, raising=False)
        await main_module.voice_socket(current_ws, "sess_accept")
        assert order[:3] == ["auth", "db_session", "accept"]
        assert current_ws.closed_code is None
        assert any(m.get("type") == "ready" for m in current_ws.sent)

        # Unauthenticated WS must be rejected with 1008 before accept().
        order.clear()
        current_ws = FakeWs()

        async def deny_auth(_ws):
            order.append("auth_denied")
            return None

        monkeypatch.setattr(main_module, "is_authenticated_ws", deny_auth)
        await main_module.voice_socket(current_ws, "sess_accept")
        assert current_ws.accepted is False
        assert current_ws.closed_code == 1008

    asyncio.run(run())


def test_text_input_rejects_oversized_payload_without_history_or_llm():
    events: list[dict] = []
    routed: list[str] = []

    async def run():
        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        async def fake_route(utterance, _ctx, _http, **_kwargs):
            routed.append(utterance)
            return {
                "decision": "QUICK_REPLY",
                "probabilities": {
                    "CONTINUE_LISTENING": 0.0,
                    "QUICK_REPLY": 1.0,
                    "DELEGATE_DEEP_WORK": 0.0,
                },
                "reason": "test",
                "model": "mock",
                "latencyMs": 1,
            }

        session = VoiceHarnessSession(send_json, send_binary, route_fn=fake_route)
        await session.handle_client_message({"type": "text_input", "text": "A" * 5_000})
        await asyncio.sleep(0.05)
        assert routed == []
        assert session._history == []
        assert any(e.get("type") == "error" for e in events)
        await session.close()

    asyncio.run(run())


def test_persistent_tts_serializes_concurrent_stream_sentence(monkeypatch):
    from safar.voice_harness import tts as tts_module

    async def run():
        active_recvs = 0
        collided = False

        class FakeWs:
            state = "State.OPEN"

            async def send(self, _data):
                return None

            async def recv(self):
                nonlocal active_recvs, collided
                active_recvs += 1
                if active_recvs > 1:
                    collided = True
                    active_recvs -= 1
                    raise RuntimeError("cannot call recv concurrently")
                await asyncio.sleep(0.04)
                active_recvs -= 1
                return json.dumps({"type": "event", "data": {"event_type": "final"}})

            async def close(self):
                self.state = "State.CLOSED"

        monkeypatch.setenv("SAFAR_ENABLE_SARVAM", "1")
        monkeypatch.setenv("SARVAM_API_KEY", "sk_dummy_not_real_0000000000000000")
        monkeypatch.setenv("VOICE_MOCK_MODE", "0")

        tts = tts_module.PersistentTtsSession()
        tts._ws = FakeWs()

        async def drain(text: str):
            async for _ in tts.stream_sentence(text, 0, retry=False):
                pass

        await asyncio.gather(drain("First sentence."), drain("Second sentence."))
        await tts.close()
        assert collided is False

    asyncio.run(run())


def test_barge_in_cancels_localized_status_tts_and_progress_timer():
    from safar.voice_harness.tts import PcmFrame

    async def run():
        entered_ack = asyncio.Event()
        ack_cancelled = asyncio.Event()
        events: list[dict] = []

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            return None

        async def fake_route(_u, _ctx, _http, **_kwargs):
            return {
                "decision": "DELEGATE_DEEP_WORK",
                "probabilities": {
                    "CONTINUE_LISTENING": 0.0,
                    "QUICK_REPLY": 0.0,
                    "DELEGATE_DEEP_WORK": 1.0,
                },
                "reason": "test",
                "model": "mock",
                "latencyMs": 1,
            }

        async def fake_tts(sentence, _seq, _on_meta):
            if sentence != "Second turn.":
                entered_ack.set()
                try:
                    await asyncio.sleep(5)
                except asyncio.CancelledError:
                    ack_cancelled.set()
                    raise
            yield PcmFrame(pcm=b"\x00\x00" * 100, sample_rate=22_050)

        async def fake_deep(_job_id, _prompt, _emit):
            await asyncio.sleep(5)
            return "done"

        session = VoiceHarnessSession(
            send_json,
            send_binary,
            route_fn=fake_route,
            tts_fn=fake_tts,
            deep_runner=fake_deep,
        )
        session._language = "hi-IN"
        session._job_progress_timer = asyncio.create_task(asyncio.sleep(10))
        progress_timer = session._job_progress_timer

        ack_task = asyncio.create_task(session.handle_final_utterance("गोवा का प्लान बनाओ"))
        await asyncio.wait_for(entered_ack.wait(), timeout=2.0)
        await session.trigger_barge_in("user interrupted")
        await asyncio.wait_for(ack_cancelled.wait(), timeout=2.0)
        await asyncio.wait_for(ack_task, timeout=2.0)
        assert progress_timer.cancelled() or progress_timer.done()
        assert any(e.get("type") == "barge_in" for e in events)
        await session.close()

    asyncio.run(run())


def test_streaming_asr_reconnect_backoff_and_failure_cap(monkeypatch):
    from safar.voice_harness import asr as asr_module

    async def run():
        connect_calls = 0
        errors: list[str] = []

        async def fail_connect(*_args, **_kwargs):
            nonlocal connect_calls
            connect_calls += 1
            raise OSError("network down")

        async def noop(*_args):
            return None

        async def on_error(msg):
            errors.append(msg)

        now = [100.0]
        monkeypatch.setenv("SAFAR_ENABLE_SARVAM", "1")
        monkeypatch.setenv("SARVAM_API_KEY", "sk_dummy_not_real_0000000000000000")
        monkeypatch.setenv("VOICE_MOCK_MODE", "0")
        monkeypatch.setattr(asr_module.websockets, "connect", fail_connect)
        monkeypatch.setattr(asr_module, "monotonic", lambda: now[0], raising=False)

        adapter = asr_module.StreamingAsrAdapter(noop, noop, noop, on_error)
        chunk = b"\x00\x00" * 512

        # 5 rapid frames immediately after failure must only attempt 1 connect (no hot loop).
        for _ in range(5):
            await adapter.push_pcm16(chunk)
            await asyncio.sleep(0.01)
        assert connect_calls == 1
        assert len(errors) == 1

        # Advance clock past each backoff window until failure cap (5) pauses retries.
        for step in range(4):
            now[0] += 30.0
            await adapter.push_pcm16(chunk)
            await asyncio.sleep(0.01)
            assert connect_calls == step + 2

        # Past exhaustion, even advancing time far ahead must not auto-reconnect.
        now[0] += 600.0
        for _ in range(5):
            await adapter.push_pcm16(chunk)
            await asyncio.sleep(0.01)
        assert connect_calls == 5
        assert any("paused" in msg.lower() for msg in errors)

        # Explicit start() resets backoff and allows reconnecting again.
        adapter.start()
        await asyncio.sleep(0.01)
        assert connect_calls == 6
        await adapter.close()

    asyncio.run(run())


def test_streamed_split_secret_is_redacted_before_emit_and_tts():
    from safar.voice_harness.tts import PcmFrame

    async def run():
        emitted_events: list[dict] = []
        spoken_sentences: list[str] = []
        secret_part_a = "sk_1234567890"
        secret_part_b = "abcdefghijklmno"
        full_secret = secret_part_a + secret_part_b

        async def send_json(msg):
            emitted_events.append(msg)

        async def send_binary(_frame):
            return None

        async def fake_fast(_msgs, _http, mode="quick_reply", mock_text_override=None):
            yield f"Key is {secret_part_a}"
            yield f"{secret_part_b}. "
            yield "All set."

        async def fake_tts(sentence, _seq, _on_meta):
            spoken_sentences.append(sentence)
            yield PcmFrame(pcm=b"\x00\x00" * 50, sample_rate=22_050)

        session = VoiceHarnessSession(
            send_json,
            send_binary,
            fast_fn=fake_fast,
            tts_fn=fake_tts,
        )
        session._start_fast_turn(mode="quick_reply")
        await asyncio.sleep(0.08)
        assert spoken_sentences
        for evt in emitted_events:
            if evt.get("type") in ("llm_delta", "sentence_queued", "assistant_complete"):
                for field in ("delta", "sentence", "text"):
                    val = str(evt.get(field) or "")
                    assert full_secret not in val
                    assert secret_part_a not in val
                    assert secret_part_b not in val
        for sentence in spoken_sentences:
            assert full_secret not in sentence
        assert any("[REDACTED]" in sentence for sentence in spoken_sentences)
        complete = next(e for e in emitted_events if e.get("type") == "assistant_complete")
        assert complete["text"] == "Key is [REDACTED]. All set."
        await session.close()

    asyncio.run(run())


def test_router_tight_deep_work_regex_and_invalid_json(monkeypatch):
    from safar.voice_harness import router as router_module

    # Casual chat with bare nouns ("book", "friends", "days") stays QUICK_REPLY.
    assert mock_route_utterance("What is a good book to read while resting?")["decision"] == (
        "QUICK_REPLY"
    )
    assert mock_route_utterance("Oh nice, my friends love mountains!")["decision"] == "QUICK_REPLY"
    assert mock_route_utterance("Two days ago I talked to Mom")["decision"] == "QUICK_REPLY"
    # Spaced rupee amounts now match properly.
    assert mock_route_utterance("something under ₹ 5,000")["decision"] == "DELEGATE_DEEP_WORK"
    assert mock_route_utterance("book a hotel in Jaipur")["decision"] == "DELEGATE_DEEP_WORK"

    class BadJsonResp:
        status_code = 200

        def json(self):
            raise ValueError("bad json")

    class FakeHttp:
        async def post(self, *_args, **_kwargs):
            return BadJsonResp()

    monkeypatch.setenv("SAFAR_ENABLE_SARVAM", "1")
    monkeypatch.setenv("SARVAM_API_KEY", "sk_dummy_not_real_0000000000000000")
    monkeypatch.setenv("VOICE_MOCK_MODE", "0")

    async def run():
        try:
            await router_module.route_utterance("hello", "", FakeHttp())
        except RuntimeError as exc:
            assert "invalid json" in str(exc).lower()
        else:
            raise AssertionError("expected RuntimeError on invalid JSON")

    asyncio.run(run())


def test_asr_set_language_cancels_stale_connect(monkeypatch):
    from safar.voice_harness import asr as asr_module

    async def run():
        entered = asyncio.Event()
        release = asyncio.Event()
        closed_urls: list[str] = []

        class FakeWs:
            def __init__(self, url: str):
                self.url = url

            def __aiter__(self):
                return self

            async def __anext__(self):
                await asyncio.sleep(5)
                raise StopAsyncIteration

            async def close(self):
                closed_urls.append(self.url)

        async def fake_connect(url, **_kwargs):
            entered.set()
            await release.wait()
            return FakeWs(url)

        async def noop(*_args):
            return None

        monkeypatch.setenv("SAFAR_ENABLE_SARVAM", "1")
        monkeypatch.setenv("SARVAM_API_KEY", "sk_dummy_not_real_0000000000000000")
        monkeypatch.setenv("VOICE_MOCK_MODE", "0")
        monkeypatch.setenv("VOICE_ASR_LANGUAGE", "hi-IN")
        monkeypatch.setattr(asr_module.websockets, "connect", fake_connect)

        adapter = asr_module.StreamingAsrAdapter(noop, noop, noop, noop)
        adapter.start()
        await asyncio.wait_for(entered.wait(), timeout=1.0)
        adapter.set_language("ta-IN")
        release.set()
        await asyncio.sleep(0.05)
        assert adapter._ws is None
        assert adapter.effective_language == "ta-IN"
        await adapter.close()

    asyncio.run(run())


def test_backchannel_stops_on_main_turn_and_job_cancel_preserves_timer(monkeypatch):
    from safar.voice_harness.tts import CachedPhrase, PcmFrame

    async def run():
        events: list[dict] = []
        bc_started = asyncio.Event()
        bc_release = asyncio.Event()

        async def send_json(msg):
            events.append(msg)

        async def send_binary(_frame):
            if int.from_bytes(_frame[:4], "little") >= 100_000:
                events.append({"type": "bc_bin"})

        async def fake_bc(_ctx, _http, **_kw):
            return ("Oh nice!", "warm")

        async def fake_bc_tts(_text, _tone):
            bc_started.set()
            await bc_release.wait()
            yield PcmFrame(pcm=b"\x00\x00" * 50, sample_rate=22_050)

        async def fake_fast(_msgs, _http, mode="quick_reply", mock_text_override=None):
            yield "Main reply."

        async def fake_tts(_sentence, _seq, _on_meta):
            yield PcmFrame(pcm=b"\x00\x00" * 50, sample_rate=22_050)

        monkeypatch.setenv("VOICE_JOB_PROGRESS_SEC", "5")
        session = VoiceHarnessSession(
            send_json,
            send_binary,
            backchannel_fn=fake_bc,
            backchannel_tts_fn=fake_bc_tts,
            fast_fn=fake_fast,
            tts_fn=fake_tts,
        )
        await session._maybe_emit_backchannel("I am planning a long trip to Ladakh")
        await asyncio.wait_for(bc_started.wait(), timeout=1.0)
        session._start_fast_turn(mode="quick_reply")
        bc_release.set()
        await asyncio.sleep(0.05)
        assert not any(e.get("type") == "bc_bin" for e in events)

        # Job 1 cancellation must not clear Job 2's progress timer.
        await session._on_job_update({"jobId": "job_2", "status": "running", "prompt": "new"})
        timer_before = session._job_progress_timer
        await session._on_job_update(
            {"jobId": "job_1", "status": "failed", "cancelled": True, "prompt": "old"}
        )
        assert session._job_progress_timer is timer_before and timer_before is not None

        # Cached ack history is only committed on normal completion, not duplicated on barge-in.
        session._history.clear()
        phrase = CachedPhrase(
            text="Got it, putting that together now.",
            frames=[PcmFrame(pcm=b"\x00\x00" * 22_050, sample_rate=22_050)],
        )
        await session._play_cached_ack("job_3", phrase, 5)
        session._active_turn_played_seq = 0
        await session.trigger_barge_in("user spoke")
        assert len(session._history) == 1
        assert session._history[0]["content"].endswith("[interrupted]")
        await session.close()

    asyncio.run(run())


def test_history_cap_job_announcement_user_role_and_redacted_fast_error():
    from safar.voice_harness.tts import PcmFrame

    async def run():
        seen_last_roles: list[str] = []
        errors: list[str] = []

        async def send_json(msg):
            if msg.get("type") == "error":
                errors.append(msg.get("message", ""))

        async def send_binary(_frame):
            return None

        async def fake_tts(_sentence, _seq, _on_meta):
            yield PcmFrame(pcm=b"\x00\x00" * 20, sample_rate=22_050)

        async def fake_fast(msgs, _http, mode="quick_reply", mock_text_override=None):
            seen_last_roles.append(msgs[-1]["role"])
            if mode == "quick_reply":
                raise RuntimeError("boom " + "sk_" + "1234567890abcdefghijklmnop")
            yield "Announcement complete."

        session = VoiceHarnessSession(send_json, send_binary, fast_fn=fake_fast, tts_fn=fake_tts)
        for i in range(25):
            session._append_history("assistant", f"note {i}")
        assert len(session._history) == 20
        session._start_fast_turn(mode="job_announcement", job_id="job_9", extra_note="done")
        await asyncio.sleep(0.05)
        assert seen_last_roles[-1] == "user"
        assert len(session._history) == 20

        session._start_fast_turn(mode="quick_reply")
        await asyncio.sleep(0.05)
        assert errors and "sk_1234567890" not in errors[-1]
        assert "[REDACTED]" in errors[-1]
        await session.close()

    asyncio.run(run())


def test_chunker_holds_split_decimal_and_abbreviation_fragments():
    decimal_chunker = SentenceChunker(clause_word_threshold=12, first_clause_word_threshold=5)
    assert decimal_chunker.push("It takes around 3.") == []
    assert decimal_chunker.push("5 hours by bus.") == ["It takes around 3.5 hours by bus."]

    abbr_chunker = SentenceChunker(clause_word_threshold=12, first_clause_word_threshold=5)
    assert abbr_chunker.push("Pack warm clothes, e.") == []
    assert abbr_chunker.push("g.") == []
    assert abbr_chunker.push(" a jacket.") == ["Pack warm clothes, e.g. a jacket."]


def test_job_manager_bounds_retained_completed_jobs():
    from safar.voice_harness.job_manager import MAX_RETAINED_JOBS, JobManager

    async def run():
        async def noop(_payload):
            return None

        async def fast_runner(_jid, _prompt, _emit):
            return "ok"

        mgr = JobManager(
            on_update=noop,
            on_complete=noop,
            on_agent_event=noop,
            runner=fast_runner,
        )
        total = MAX_RETAINED_JOBS + 10
        for i in range(total):
            mgr.enqueue(f"trip {i}")
        for _ in range(100):
            active, completed = mgr.counts()
            if active == 0 and completed == total:
                break
            await asyncio.sleep(0.01)
        active, completed = mgr.counts()
        assert active == 0
        assert completed == total
        assert len(mgr._jobs) <= MAX_RETAINED_JOBS
        await mgr.close()

    asyncio.run(run())
