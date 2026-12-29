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
