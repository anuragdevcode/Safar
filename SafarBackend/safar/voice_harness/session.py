"""Dual-brain voice session controller integrated with Safar's real Agent and FastAPI WS."""

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress
from time import monotonic, perf_counter
from typing import Any
from uuid import uuid4

import httpx

from ..agent.guardrails import StreamingSecretRedactor, redact_secrets
from ..agent.tracing import TurnTrace, get_default_trace_store
from ..languages import detect_language, normalize_language_code, response_instruction_for
from .asr import StreamingAsrAdapter
from .backchannel import generate_backchannel
from .chunker import SentenceChunker
from .fast_llm import build_fast_voice_system_prompt, stream_fast_reply
from .job_manager import DeepRunner, JobManager
from .protocol import split_and_encode_pcm_frames
from .router import mock_route_utterance, route_utterance
from .settings import (
    BACKCHANNEL_TURN_BASE,
    DELEGATION_ACK_BY_LANG,
    DELEGATION_PROGRESS_BY_LANG,
    HINGLISH_DELEGATION_ACK,
    HINGLISH_DELEGATION_PROGRESS,
    voice_settings,
)
from .tts import (
    CachedPhrase,
    PcmFrame,
    PersistentTtsSession,
    is_phrase_cache_ready,
    pick_cached_delegation_ack,
    stream_backchannel_tts,
)

logger = logging.getLogger("safar.voice_harness.session")

SendJson = Callable[[dict[str, Any]], Awaitable[None]]
SendBinary = Callable[[bytes], Awaitable[None]]

# Preserve Latin, digits, and all 10 Indian language Unicode script blocks (Devanagari..Malayalam).
_TOKEN_RE = re.compile(r"[^a-z0-9\s\u0900-\u0DFF]")
MAX_TEXT_INPUT_CHARS = 2_000
MAX_HISTORY_MESSAGES = 20


def tokenize_words(text: str) -> list[str]:
    return [w for w in _TOKEN_RE.sub(" ", text.lower()).split() if len(w) > 1]


def _percentile(values: list[int], pct: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * pct)))
    return ordered[index]


class VoiceHarnessSession:
    """Orchestrates the low-latency Sarvam voice loop plus non-blocking Safar Agent delegation."""

    def __init__(
        self,
        send_json: SendJson,
        send_binary: SendBinary,
        *,
        db: Any = None,
        ai: Any = None,
        session_id: str | None = None,
        user: str | None = None,
        active_registry: dict[str, tuple] | None = None,
        http: httpx.AsyncClient | None = None,
        route_fn: Callable[..., Awaitable[dict[str, Any]]] | None = None,
        fast_fn: Callable[..., AsyncIterator[str]] | None = None,
        backchannel_fn: Callable[..., Awaitable[tuple[str, str] | None]] | None = None,
        backchannel_tts_fn: Callable[[str, str], AsyncIterator[PcmFrame]] | None = None,
        tts_fn: Callable[[str, int, Callable[[bool], None]], AsyncIterator[PcmFrame]] | None = None,
        pick_ack_fn: Callable[[], CachedPhrase | None] | None = None,
        deep_runner: DeepRunner | None = None,
    ) -> None:
        self.session_id = session_id or f"vh_{uuid4().hex[:8]}"
        self._send_json = send_json
        self._send_binary = send_binary
        self._owns_http = http is None
        self._http = http or httpx.AsyncClient(timeout=20.0)

        self._route_fn = route_fn or route_utterance
        self._fast_fn = fast_fn or stream_fast_reply
        self._backchannel_fn = backchannel_fn or generate_backchannel
        self._backchannel_tts_fn = backchannel_tts_fn or stream_backchannel_tts
        self._pick_ack_fn = pick_ack_fn or pick_cached_delegation_ack

        self._tts = PersistentTtsSession()
        # The harness retries a failed sentence once itself, so disable the TTS session's
        # internal retry here to keep one bounded retry (2 attempts total) on outage.
        self._tts_fn = tts_fn or (
            lambda sentence, seq, on_meta: self._tts.stream_sentence(
                sentence, seq, on_meta, retry=False
            )
        )

        self._db = db
        self._user = user
        self._snapshot: dict[str, Any] | None = None
        self._snapshot_revision: int | None = None
        self._pending_snapshot_write: Any = None
        self._snapshot_write_task: asyncio.Task | None = None
        self._jobs = JobManager(
            on_update=self._on_job_update,
            on_complete=self._on_job_complete,
            on_agent_event=self._on_agent_event,
            on_snapshot_updated=self.update_snapshot,
            before_deep_job=self.flush_snapshot_writes,
            active_registry=active_registry,
            runner=deep_runner,
            db=db,
            ai=ai,
            session_id=session_id,
            user=user,
        )

        self._asr = StreamingAsrAdapter(
            on_vad=self._handle_vad,
            on_interim=self._on_asr_interim,
            on_final=self._on_asr_final,
            on_error=self._on_asr_error,
        )

        self._state = "IDLE"
        self._turn_seq = 0
        self._active_turn_id = 0
        self._aborted_turns = 0
        self._active_turn_task: asyncio.Task | None = None
        self._gate_task: asyncio.Task | None = None
        self._spec_task: asyncio.Task | None = None
        self._user_speaking = False
        self._audio_mode = "speakers"
        self._language = voice_settings.tts_language
        self._is_hinglish = False
        self._echo_suppressed_count = 0
        self._backchannel_count = 0
        self._backchannel_seq = 0
        self._backchannel_task: asyncio.Task | None = None
        self._backchannel_timer: asyncio.Task | None = None
        # Negative seed ensures the very first monologue backchannel is never cooled down.
        self._last_backchannel_at = -10_000.0
        self._live_partial = ""
        self._recent_assistant: list[tuple[str, float]] = []
        self._recent_job_notes: list[str] = []
        self._pending_utterance = ""
        self._history: list[dict[str, str]] = []
        self._injection_queue: list[dict[str, Any]] = []
        self._injection_timer: asyncio.Task | None = None
        self._hold_timer: asyncio.Task | None = None
        self._playback_timer: asyncio.Task | None = None
        self._job_progress_timer: asyncio.Task | None = None
        self._job_progress_job_id: str | None = None
        self._pending_ack_history: tuple[int, str] | None = None
        self._awaiting_playback_turn: int | None = None
        self._playback_idle_turn: int | None = None
        self._audio_complete_turn: int | None = None
        self._playback_started_at = 0.0
        self._active_turn_sentences: list[str] = []
        self._active_turn_played_seq = -1
        self._last_gate: dict[str, Any] | None = None
        self._last_ttft_ms: int | None = None
        self._last_ttfa_ms: int | None = None
        self._last_sentence_count: int | None = None
        self._last_waterfall: dict[str, Any] | None = None
        self._turn_created_at: dict[int, float] = {}
        self._ttfa_samples: list[int] = []
        self._audible_samples: list[int] = []
        self._job_duration_samples: list[int] = []
        self._last_audible_ttfa_ms: int | None = None
        self._last_job_duration_ms: int | None = None
        self._closed = False

    def update_snapshot(self, snapshot: dict[str, Any] | None) -> bool:
        """Keep the fast voice brain, router, and backchannel synchronized with live UI state."""
        if not isinstance(snapshot, dict):
            return False
        revision = snapshot.get("stateRevision")
        if (
            isinstance(revision, int)
            and self._snapshot_revision is not None
            and revision < self._snapshot_revision
        ):
            return False
        self._snapshot = snapshot
        if isinstance(revision, int):
            self._snapshot_revision = revision
        return True

    def apply_client_snapshot(self, snapshot: Any) -> bool:
        """Apply a validated sync frame immediately and coalesce its DB write off-loop."""
        payload = snapshot.model_dump() if hasattr(snapshot, "model_dump") else snapshot
        if not self.update_snapshot(payload):
            return False
        if (
            self._db is not None
            and self.session_id
            and self._user
            and hasattr(snapshot, "sessionId")
        ):
            self._pending_snapshot_write = snapshot
            if self._snapshot_write_task is None or self._snapshot_write_task.done():
                self._snapshot_write_task = asyncio.create_task(self._drain_snapshot_writes())
        return True

    async def _drain_snapshot_writes(self) -> None:
        try:
            while self._pending_snapshot_write is not None:
                snapshot = self._pending_snapshot_write
                self._pending_snapshot_write = None
                try:
                    await self._db.sync(snapshot)
                except Exception as exc:
                    logger.warning("Voice snapshot sync failed (%s)", type(exc).__name__)
        finally:
            self._snapshot_write_task = None
            if self._pending_snapshot_write is not None:
                self._snapshot_write_task = asyncio.create_task(self._drain_snapshot_writes())

    async def flush_snapshot_writes(self) -> None:
        """Wait for queued sync_snapshot persistence so deep jobs read the latest revision."""
        while True:
            task = self._snapshot_write_task
            if task is None:
                if self._pending_snapshot_write is None:
                    return
                self._snapshot_write_task = asyncio.create_task(self._drain_snapshot_writes())
                continue
            try:
                await asyncio.shield(task)
            except Exception:
                pass

    def _voice_context(self) -> dict[str, Any]:
        active_jobs, _ = self._jobs.counts()
        snap = self._snapshot or {}
        trip = snap.get("trip") if isinstance(snap.get("trip"), dict) else {}
        budget = snap.get("budget") if isinstance(snap.get("budget"), dict) else {}
        pricing_src = snap.get("loadedPricingSummary")
        pricing_status = ""
        if isinstance(pricing_src, dict):
            bits = []
            for cap, info in list(pricing_src.items())[:5]:
                if isinstance(info, dict):
                    st = "sandbox" if info.get("isSandbox") else (info.get("status") or "estimate")
                    bits.append(f"{cap}:{st}")
            pricing_status = ", ".join(bits)
        return {
            "view": snap.get("view") or "explore",
            "phase": snap.get("phase") or "arrival",
            "destination": (
                snap.get("destinationName")
                or trip.get("destinationName")
                or trip.get("destinationId")
            ),
            "origin": trip.get("origin"),
            "days": trip.get("days"),
            "travellers": trip.get("travellers"),
            "when": trip.get("startDate") or trip.get("month"),
            "budgetPerPerson": trip.get("budgetPerPerson"),
            "transportMode": trip.get("transportMode"),
            "stayStyle": trip.get("stayStyle"),
            "totalPerPerson": budget.get("totalPerPerson"),
            "isOverBudget": budget.get("isOverBudget"),
            "deltaFromTarget": budget.get("deltaFromTarget"),
            "pricingStatus": pricing_status,
            "pendingConfirmation": bool(snap.get("pendingConfirmationId")),
            "activeJobCount": active_jobs,
            "recentJobNotes": list(self._recent_job_notes[-3:]),
        }

    async def init(self, initial_snapshot: dict[str, Any] | None = None) -> None:
        initial = initial_snapshot
        if initial is None and self._db is not None and self.session_id and self._user:
            with suppress(Exception):
                initial = await self._db.session(self.session_id, self._user)
        if isinstance(initial, dict):
            self.update_snapshot(initial)
        self._tts.warmup()
        await self._send_json(
            {"type": "ready", "sessionId": self.session_id, "telemetry": self.snapshot()}
        )
        # Prewarm after `ready` so a transient upstream ASR error cannot arrive
        # before the client's first handshake frame.
        self._asr.prewarm()

    async def handle_binary_audio(self, chunk: bytes) -> None:
        if not self._closed:
            await self._asr.push_pcm16(chunk)

    async def handle_client_message(self, msg: dict[str, Any]) -> None:
        if self._closed:
            return
        msg_type = msg.get("type")
        if msg_type == "ping":
            await self._send_json({"type": "pong", "ts": msg.get("ts", 0)})
        elif msg_type == "start_listening":
            self._asr.start()
            self._tts.warmup()
            if self._state == "IDLE":
                await self._set_state("LISTENING", "Microphone active")
        elif msg_type == "stop_listening":
            await self._asr.flush()
            await self._asr.close()
            self._user_speaking = False
            if self._state == "LISTENING":
                await self._set_state("IDLE", "Microphone stopped")
            self._schedule_idle_injection()
        elif msg_type == "vad_speech_start":
            await self._handle_vad("speech_start", "client")
        elif msg_type == "vad_speech_end":
            await self._handle_vad("speech_end", "client")
        elif msg_type == "barge_in_request":
            await self.trigger_barge_in(str(msg.get("reason") or "Manual interrupt requested"))
        elif msg_type == "set_audio_mode":
            self._audio_mode = "headphones" if msg.get("mode") == "headphones" else "speakers"
            await self._emit_telemetry()
        elif msg_type == "sync_snapshot" and isinstance(msg.get("snapshot"), dict):
            self.update_snapshot(msg["snapshot"])
        elif msg_type == "set_language":
            code = normalize_language_code(str(msg.get("language") or ""))
            self._language = code
            self._is_hinglish = False
            self._asr.set_language(code)
            self._tts.set_language(code, voice_settings.speaker_for(code))
            await self._emit_telemetry()
        elif msg_type == "playback_progress":
            if msg.get("turnId") == self._active_turn_id:
                played = msg.get("playedSeq", -1)
                if isinstance(played, int):
                    self._active_turn_played_seq = max(self._active_turn_played_seq, played)
        elif msg_type == "playback_started":
            turn_id = msg.get("turnId")
            if isinstance(turn_id, int):
                await self._record_playback_started(turn_id)
        elif msg_type == "playback_idle":
            turn_id = msg.get("turnId")
            if not isinstance(turn_id, int):
                return
            # AudioPlayer emits playback_idle during inter-sentence gaps too, so only trust
            # idle once every server-side audio frame for the turn has been queued/sent.
            if self._audio_complete_turn != turn_id:
                return
            if turn_id == self._awaiting_playback_turn:
                self._playback_idle_turn = turn_id
                # Idle can race ahead of _arm_playback_watchdog; remember it so arming
                # completes the playback wait immediately instead of sleeping the watchdog.
                if self._playback_timer is not None:
                    await self._finish_playback_wait()
            elif turn_id == self._active_turn_id and self._active_turn_task is not None:
                self._playback_idle_turn = turn_id
        elif msg_type == "text_input":
            text = str(msg.get("text") or "").strip()
            if not text:
                return
            if len(text) > MAX_TEXT_INPUT_CHARS:
                await self._send_json(
                    {
                        "type": "error",
                        "message": f"Message too long (max {MAX_TEXT_INPUT_CHARS} characters).",
                        "scope": "text_input",
                    }
                )
                return
            if self._state in ("THINKING", "SPEAKING") or self._awaiting_playback_turn is not None:
                await self.trigger_barge_in("New user message interrupted active turn")
            self._launch_utterance(text, bool(msg.get("simulateIncomplete")))
        elif msg_type == "reset_session":
            await self.trigger_barge_in("Session reset")
            self._cancel_task("_hold_timer")
            self._cancel_task("_backchannel_timer")
            self._cancel_task("_backchannel_task")
            self._cancel_task("_job_progress_timer")
            self._job_progress_job_id = None
            self._pending_ack_history = None
            self._pending_utterance = ""
            self._live_partial = ""
            self._recent_assistant.clear()
            self._recent_job_notes.clear()
            self._history.clear()
            self._injection_queue.clear()
            self._jobs.clear()
            self._echo_suppressed_count = 0
            self._backchannel_count = 0
            self._last_gate = None
            self._last_ttft_ms = None
            self._last_ttfa_ms = None
            self._last_sentence_count = None
            self._last_waterfall = None
            await self._set_state("IDLE", "Session cleared")
            await self._emit_telemetry()

    def _append_history(self, role: str, content: str) -> None:
        self._history.append({"role": role, "content": content})
        if len(self._history) > MAX_HISTORY_MESSAGES:
            self._history = self._history[-MAX_HISTORY_MESSAGES:]

    async def trigger_barge_in(self, reason: str = "User speech detected") -> None:
        turn_task = self._active_turn_task
        gate_task = self._gate_task
        spec_task = self._spec_task
        bc_task = self._backchannel_task
        was_playing = self._awaiting_playback_turn is not None
        if not turn_task and not gate_task and not spec_task and not bc_task and not was_playing:
            return

        aborted_turn_id = self._active_turn_id if (turn_task or was_playing) else 0
        if aborted_turn_id > 0 and self._active_turn_sentences:
            heard = self._active_turn_played_seq + 1 if self._active_turn_played_seq >= 0 else 0
            if heard > 0:
                heard_text = " ".join(self._active_turn_sentences[:heard]).strip()
                if heard_text:
                    self._append_history("assistant", f"{heard_text} [interrupted]")
            self._active_turn_sentences = []
            self._active_turn_played_seq = -1

        self._pending_ack_history = None
        self._cancel_task("_job_progress_timer")
        self._job_progress_job_id = None
        self._cancel_task("_playback_timer")
        self._awaiting_playback_turn = None
        self._playback_idle_turn = None
        self._audio_complete_turn = None
        self._active_turn_task = None
        self._gate_task = None
        self._spec_task = None
        self._backchannel_task = None

        current = asyncio.current_task()
        for task in (spec_task, turn_task, gate_task, bc_task):
            if task and task is not current and not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

        if aborted_turn_id > 0:
            self._aborted_turns += 1
        await self._send_json(
            {"type": "barge_in", "abortedTurnId": aborted_turn_id, "reason": reason}
        )
        await self._set_state(
            "LISTENING" if self._user_speaking else "IDLE", "Barge-in flushed output"
        )
        await self._emit_telemetry()

    def is_lexical_echo(self, transcript: str) -> bool:
        """Detect assistant speech leaked back through speakers into ``saaras:v4``."""
        if self._audio_mode != "speakers":
            return False
        now = monotonic()
        recent = [txt for txt, at in self._recent_assistant if now - at < 7.0]
        if not recent:
            return False
        spoken = tokenize_words(transcript)
        if len(spoken) < 2:
            return False
        assistant_tokens = tokenize_words(" ".join(recent))
        assistant_set = set(assistant_tokens)
        hits = sum(1 for tok in spoken if tok in assistant_set)
        if hits / len(spoken) >= 0.65:
            return True
        return " ".join(spoken) in " ".join(assistant_tokens)

    def _record_assistant_spoken(self, text: str) -> None:
        clean = text.strip()
        if not clean:
            return
        now = monotonic()
        self._recent_assistant.append((clean, now))
        self._recent_assistant = [(t, at) for t, at in self._recent_assistant if now - at < 8.0]

    def _remember_turn_created(self, turn_id: int) -> None:
        self._turn_created_at = {
            tid: created
            for tid, created in self._turn_created_at.items()
            if tid == turn_id or len(self._turn_created_at) <= 20 or tid > turn_id - 20
        }

    def _record_ttfa_sample(self, ttfa_ms: int | None) -> None:
        if ttfa_ms is None:
            return
        self._ttfa_samples.append(max(0, round(ttfa_ms)))
        self._ttfa_samples = self._ttfa_samples[-100:]

    async def _record_playback_started(self, turn_id: int) -> None:
        created = self._turn_created_at.get(turn_id)
        if created is None:
            return
        audible_ms = max(0, round((perf_counter() - created) * 1000))
        self._last_audible_ttfa_ms = audible_ms
        self._audible_samples.append(audible_ms)
        self._audible_samples = self._audible_samples[-100:]
        await self._emit_telemetry()

    def _cancel_task(self, attr: str) -> None:
        task: asyncio.Task | None = getattr(self, attr, None)
        setattr(self, attr, None)
        if task and not task.done() and task is not asyncio.current_task():
            task.cancel()

    async def _on_job_update(self, job: dict[str, Any]) -> None:
        if self._closed:
            return
        if job.get("status") == "running":
            self._arm_job_progress(job)
        elif job.get("status") in ("completed", "failed"):
            if job.get("jobId") == self._job_progress_job_id:
                self._cancel_task("_job_progress_timer")
                self._job_progress_job_id = None
        await self._send_json({"type": "job_update", "job": job})
        await self._emit_telemetry()

    def _arm_job_progress(self, job: dict[str, Any]) -> None:
        """Send one concise spoken progress update if a deep job runs noticeably long."""
        self._cancel_task("_job_progress_timer")
        delay = voice_settings.job_progress_sec
        if delay <= 0 or self._closed:
            self._job_progress_job_id = None
            return
        job_id = str(job.get("jobId") or "")
        self._job_progress_job_id = job_id

        async def _tick() -> None:
            await asyncio.sleep(delay)
            if self._closed:
                return
            active_jobs, _ = self._jobs.counts()
            if active_jobs <= 0:
                return
            if (
                self._user_speaking
                or self._state != "IDLE"
                or self._active_turn_task
                or self._awaiting_playback_turn is not None
                or self._injection_queue
                or self._injection_timer
            ):
                return
            if self._is_hinglish:
                text = HINGLISH_DELEGATION_PROGRESS
            else:
                text = DELEGATION_PROGRESS_BY_LANG.get(
                    self._language, DELEGATION_PROGRESS_BY_LANG["en-IN"]
                )
            await self._play_localized_status(job_id, text, 0, mode="job_progress")

        self._job_progress_timer = asyncio.create_task(_tick())

    async def _on_job_complete(self, job: dict[str, Any]) -> None:
        if self._closed:
            return
        if job.get("jobId") == self._job_progress_job_id:
            self._cancel_task("_job_progress_timer")
            self._job_progress_job_id = None
        duration = job.get("durationMs")
        if isinstance(duration, (int, float)):
            rounded = max(0, round(duration))
            self._last_job_duration_ms = rounded
            self._job_duration_samples.append(rounded)
            self._job_duration_samples = self._job_duration_samples[-100:]
        note = (
            f"Job {job['jobId']} completed: {job['result']['summary']}"
            if job.get("status") == "completed" and job.get("result")
            else f"Job {job['jobId']} failed: {job.get('error') or 'Unknown error'}"
        )
        # Keep system-level job notes out of mid-conversation role='system' messages.
        self._recent_job_notes.append(redact_secrets(note[:220])[0])
        self._recent_job_notes = self._recent_job_notes[-4:]
        self._injection_queue.append(job)
        await self._emit_telemetry()
        self._schedule_idle_injection()

    async def _on_agent_event(self, evt: dict[str, Any]) -> None:
        if not self._closed:
            await self._send_json({"type": "agent_event", "event": evt})

    async def _on_asr_interim(self, text: str) -> None:
        if self._closed:
            return
        self._live_partial = text
        await self._send_json({"type": "transcript", "text": text, "isFinal": False})
        if (
            voice_settings.interim_barge_in
            and (self._state in ("SPEAKING", "THINKING") or self._awaiting_playback_turn)
            and self._is_barge_in_partial(text)
        ):
            await self.trigger_barge_in("Barge-in confirmed by interim transcript")

    def _is_barge_in_partial(self, transcript: str) -> bool:
        """Fast full-duplex interruption check that ignores leaked assistant audio."""
        spoken = tokenize_words(transcript)
        if len(spoken) < 2:
            return False
        if self.is_lexical_echo(transcript):
            return False
        if self._audio_mode == "speakers":
            now = monotonic()
            recent = [txt for txt, at in self._recent_assistant if now - at < 7.0]
            if recent:
                assistant_tokens = set(tokenize_words(" ".join(recent)))
                if all(tok in assistant_tokens for tok in spoken):
                    return False
        return True

    async def _on_asr_final(self, text: str) -> None:
        self._launch_utterance(text, False)

    async def _on_asr_error(self, message: str) -> None:
        if not self._closed:
            await self._send_json({"type": "error", "message": message, "scope": "asr"})

    def _launch_utterance(self, text: str, simulate_incomplete: bool) -> None:
        self._cancel_task("_gate_task")
        self._gate_task = asyncio.create_task(
            self.handle_final_utterance(text, simulate_incomplete=simulate_incomplete)
        )

    async def _handle_vad(self, event: str, source: str) -> None:
        if self._closed:
            return
        await self._send_json({"type": "vad", "event": event, "source": source})
        if event == "speech_start":
            self._user_speaking = True
            self._cancel_task("_hold_timer")
            self._cancel_task("_injection_timer")
            is_playing = self._state == "SPEAKING" or self._awaiting_playback_turn is not None
            if is_playing:
                if self._audio_mode == "headphones":
                    age_ms = (monotonic() - self._playback_started_at) * 1000
                    if source == "asr" and age_ms > 200:
                        await self.trigger_barge_in("Barge-in confirmed by ASR (headphones)")
                elif source == "asr":
                    self._echo_suppressed_count += 1
                    await self._send_json(
                        {
                            "type": "echo_suppressed",
                            "source": "asr",
                            "reason": "Ignored bare ASR onset during speaker playback",
                        }
                    )
                    await self._emit_telemetry()
                return
            if self._state == "THINKING":
                # No assistant audio is playing yet while thinking, so any speech onset
                # (ASR or client-confirmed) is a genuine interruption in every audio mode.
                await self.trigger_barge_in("Barge-in triggered by speech onset while thinking")
                return
            if self._state == "IDLE":
                await self._set_state("LISTENING", f"Speech started ({source})")
            self._arm_long_monologue_backchannel()
        else:
            self._user_speaking = False
            self._cancel_task("_backchannel_timer")
            if self._state == "LISTENING":
                if self._pending_utterance:
                    self._arm_hold_auto_resume()
                await self._set_state("IDLE", f"Speech ended ({source})")
            self._schedule_idle_injection()

    def _arm_long_monologue_backchannel(self) -> None:
        self._cancel_task("_backchannel_timer")

        async def _tick() -> None:
            await asyncio.sleep(voice_settings.backchannel_monologue_sec)
            if self._closed or not self._user_speaking:
                return
            context = " ".join(x for x in (self._pending_utterance, self._live_partial) if x)
            if context.strip():
                await self._maybe_emit_backchannel(context)
            if self._user_speaking and not self._closed:
                self._arm_long_monologue_backchannel()

        self._backchannel_timer = asyncio.create_task(_tick())

    async def _maybe_emit_backchannel(self, context_text: str) -> None:
        if self._closed or (self._backchannel_task and not self._backchannel_task.done()):
            return
        if (
            self._active_turn_task
            or self._awaiting_playback_turn is not None
            or self._state == "SPEAKING"
        ):
            return
        if monotonic() - self._last_backchannel_at < voice_settings.backchannel_cooldown_sec:
            return
        if len(context_text.split()) < 4:
            return

        async def _run() -> None:
            try:
                try:
                    result = await self._backchannel_fn(
                        context_text,
                        self._http,
                        language_code=self._language,
                        is_hinglish=self._is_hinglish,
                        state_context=self._voice_context(),
                    )
                except TypeError:
                    try:
                        result = await self._backchannel_fn(
                            context_text,
                            self._http,
                            language_code=self._language,
                            is_hinglish=self._is_hinglish,
                        )
                    except TypeError:
                        result = await self._backchannel_fn(context_text, self._http)
                if not result or self._closed:
                    return
                if self._active_turn_task or self._awaiting_playback_turn is not None:
                    return
                text, tone = result
                self._backchannel_seq += 1
                bc_turn = BACKCHANNEL_TURN_BASE + self._backchannel_seq
                self._last_backchannel_at = monotonic()
                self._backchannel_count += 1
                self._record_assistant_spoken(text)
                await self._send_json(
                    {
                        "type": "assistant_start",
                        "turnId": bc_turn,
                        "mode": "backchannel",
                        "tone": tone,
                    }
                )
                await self._send_json(
                    {"type": "llm_delta", "turnId": bc_turn, "delta": text, "text": text}
                )
                await self._send_json(
                    {"type": "sentence_queued", "turnId": bc_turn, "seq": 0, "sentence": text}
                )
                if self._backchannel_tts_fn is stream_backchannel_tts:
                    stream_bc = stream_backchannel_tts(text, tone, language_code=self._language)
                else:
                    stream_bc = self._backchannel_tts_fn(text, tone)
                bc_aborted = False
                async for frame in stream_bc:
                    if (
                        self._closed
                        or self._active_turn_task
                        or self._awaiting_playback_turn is not None
                    ):
                        bc_aborted = True
                        break
                    for pkt in split_and_encode_pcm_frames(
                        bc_turn, 0, frame.sample_rate, frame.pcm
                    ):
                        await self._send_binary(pkt)
                if (
                    not self._closed
                    and not bc_aborted
                    and not self._active_turn_task
                    and self._awaiting_playback_turn is None
                ):
                    await self._send_json(
                        {"type": "assistant_complete", "turnId": bc_turn, "text": text}
                    )
                    await self._emit_telemetry()
            except asyncio.CancelledError:
                return
            except Exception:
                # Backchannels are strictly best-effort and never interrupt the user.
                return

        self._backchannel_task = asyncio.create_task(_run())

    def _arm_hold_auto_resume(self) -> None:
        self._cancel_task("_hold_timer")

        async def _resume() -> None:
            await asyncio.sleep(voice_settings.hold_auto_resume_sec)
            if (
                self._closed
                or self._user_speaking
                or self._active_turn_task
                or not self._pending_utterance
            ):
                return
            buffered = self._pending_utterance
            self._pending_utterance = ""
            self._append_history("user", buffered)
            self._start_fast_turn(mode="quick_reply")

        self._hold_timer = asyncio.create_task(_resume())

    async def _finish_playback_wait(self) -> None:
        self._cancel_task("_playback_timer")
        pending_ack = self._pending_ack_history
        self._pending_ack_history = None
        if pending_ack and pending_ack[0] == self._awaiting_playback_turn:
            self._append_history("assistant", pending_ack[1])
        self._awaiting_playback_turn = None
        self._playback_idle_turn = None
        if self._active_turn_task or self._closed:
            return
        await self._set_state("LISTENING" if self._user_speaking else "IDLE", "Playback finished")
        await self._emit_telemetry()
        self._schedule_idle_injection()

    async def _arm_playback_watchdog(self, turn_id: int, delay_sec: float) -> None:
        self._cancel_task("_playback_timer")
        self._awaiting_playback_turn = turn_id
        if self._playback_idle_turn == turn_id:
            # Playback already drained before the server reached completion; finish immediately.
            await self._finish_playback_wait()
            return

        async def _watch() -> None:
            await asyncio.sleep(delay_sec)
            if self._awaiting_playback_turn == turn_id:
                await self._finish_playback_wait()

        self._playback_timer = asyncio.create_task(_watch())

    async def _start_speculative_llm(
        self, combined: str, queue: asyncio.Queue[str | Exception | None]
    ) -> None:
        lang_hint = response_instruction_for(self._language, is_hinglish=self._is_hinglish)
        messages = [
            {
                "role": "system",
                "content": build_fast_voice_system_prompt(lang_hint, self._voice_context()),
            },
            *self._history[-10:],
            {"role": "user", "content": combined},
        ]
        try:
            async for delta in self._fast_fn(messages, self._http, mode="quick_reply"):
                await queue.put(delta)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await queue.put(exc)
        finally:
            await queue.put(None)

    async def handle_final_utterance(self, text: str, simulate_incomplete: bool = False) -> None:
        if self._closed:
            return
        self._cancel_task("_backchannel_timer")
        self._live_partial = ""

        if not simulate_incomplete and self.is_lexical_echo(text):
            self._echo_suppressed_count += 1
            await self._send_json(
                {
                    "type": "echo_suppressed",
                    "source": "transcript",
                    "reason": f'Filtered speaker echo: "{text[:48]}"',
                }
            )
            await self._emit_telemetry()
            return

        # Genuine user speech transcribed while a turn is still thinking or playing
        # must stop that output before the new utterance is routed.
        if (
            self._active_turn_task is not None
            or self._awaiting_playback_turn is not None
            or self._state == "SPEAKING"
        ):
            await self.trigger_barge_in("User speech transcribed during assistant turn")

        self._cancel_task("_spec_task")
        combined = " ".join(x for x in (self._pending_utterance, text) if x).strip()
        detected_lang, is_hinglish = detect_language(combined, self._language)
        self._language = detected_lang
        self._is_hinglish = is_hinglish
        self._tts.set_language(
            detected_lang,
            voice_settings.speaker_for(detected_lang, is_hinglish=is_hinglish),
        )
        await self._send_json({"type": "transcript", "text": text, "isFinal": True})
        await self._set_state("THINKING", "Evaluating sarvam-prism gate (speculative)")

        spec_queue: asyncio.Queue[str | Exception | None] | None = None
        spec_task: asyncio.Task | None = None
        if voice_settings.speculative_llm and not simulate_incomplete:
            spec_queue = asyncio.Queue()
            spec_task = asyncio.create_task(self._start_speculative_llm(combined, spec_queue))
            self._spec_task = spec_task

        recent_context = " | ".join(f"{m['role']}: {m['content']}" for m in self._history[-4:])
        try:
            try:
                gate = await self._route_fn(
                    combined,
                    recent_context,
                    self._http,
                    simulate_incomplete=simulate_incomplete,
                    state_context=self._voice_context(),
                )
            except TypeError:
                gate = await self._route_fn(
                    combined, recent_context, self._http, simulate_incomplete=simulate_incomplete
                )
        except asyncio.CancelledError:
            self._cancel_task("_spec_task")
            raise
        except Exception as exc:
            # Never leave the user in silence if the router is slow/unavailable:
            # fall back to the deterministic local heuristic gate and continue the turn.
            logger.warning("sarvam-prism gate failed (%s); using local fallback", type(exc).__name__)
            gate = mock_route_utterance(combined, simulate_incomplete=simulate_incomplete)
            gate["model"] = "local-heuristic-fallback"
            gate["fallback"] = True
            gate["reason"] = f"sarvam-prism error fallback ({type(exc).__name__})"
        finally:
            if self._gate_task is asyncio.current_task():
                self._gate_task = None

        if self._closed:
            self._cancel_task("_spec_task")
            return

        self._last_gate = gate
        await self._send_json({"type": "gate_decision", "utterance": combined, "gate": gate})
        await self._emit_telemetry()

        decision = gate["decision"]
        if decision == "CONTINUE_LISTENING":
            self._cancel_task("_spec_task")
            self._pending_utterance = combined
            await self._set_state("LISTENING", "Holding turn — active listening")
            self._arm_hold_auto_resume()
            await self._maybe_emit_backchannel(combined)
            await self._emit_telemetry()
            return

        self._cancel_task("_hold_timer")
        self._cancel_task("_backchannel_task")
        self._pending_utterance = ""
        self._append_history("user", combined)

        if decision == "DELEGATE_DEEP_WORK":
            self._cancel_task("_spec_task")
            job = self._jobs.enqueue(
                combined, language=self._language, is_hinglish=self._is_hinglish
            )
            if self._language == "en-IN" and not self._is_hinglish:
                cached = self._pick_ack_fn()
                if cached:
                    await self._play_cached_ack(job["jobId"], cached, gate["latencyMs"])
                    return
            else:
                ack_text = (
                    HINGLISH_DELEGATION_ACK
                    if self._is_hinglish
                    else DELEGATION_ACK_BY_LANG.get(self._language, DELEGATION_ACK_BY_LANG["en-IN"])
                )
                await self._play_localized_ack(job["jobId"], ack_text, gate["latencyMs"])
                return
            self._start_fast_turn(
                mode="delegation_ack",
                job_id=job["jobId"],
                gate_ms=gate["latencyMs"],
                extra_note=(
                    f"A background Safar trip update ({job['jobId']}) just started for: "
                    f'"{combined}". Acknowledge briefly in 1 short spoken sentence and invite '
                    "the user to keep chatting while it runs."
                ),
            )
            return

        self._spec_task = None
        self._start_fast_turn(
            mode="quick_reply",
            gate_ms=gate["latencyMs"],
            spec_queue=spec_queue,
            spec_task=spec_task,
        )

    async def _play_cached_ack(self, job_id: str, cached: CachedPhrase, gate_ms: int) -> None:
        if self._active_turn_task or self._awaiting_playback_turn is not None:
            await self.trigger_barge_in("Superseded by delegation ack")
        self._turn_seq += 1
        turn_id = self._turn_seq
        self._active_turn_id = turn_id
        self._active_turn_sentences = [cached.text]
        self._active_turn_played_seq = -1
        self._playback_idle_turn = None
        self._audio_complete_turn = None
        started = perf_counter()
        self._turn_created_at[turn_id] = started
        self._remember_turn_created(turn_id)
        # Mark playback active before streaming so barge-in can abort mid-clip.
        self._awaiting_playback_turn = turn_id
        total_audio_ms = 0.0

        await self._send_json(
            {
                "type": "assistant_start",
                "turnId": turn_id,
                "mode": "delegation_ack",
                "jobId": job_id,
            }
        )
        await self._send_json(
            {"type": "llm_delta", "turnId": turn_id, "delta": cached.text, "text": cached.text}
        )
        await self._send_json(
            {"type": "sentence_queued", "turnId": turn_id, "seq": 0, "sentence": cached.text}
        )
        self._playback_started_at = monotonic()
        await self._set_state("SPEAKING", "Playing pre-cached delegation ack")

        for frame in cached.frames:
            if self._closed or self._awaiting_playback_turn != turn_id:
                return
            for pkt in split_and_encode_pcm_frames(turn_id, 0, frame.sample_rate, frame.pcm):
                await self._send_binary(pkt)
            total_audio_ms += (len(frame.pcm) / 2 / frame.sample_rate) * 1000
        if self._closed or self._awaiting_playback_turn != turn_id:
            return
        self._audio_complete_turn = turn_id

        ttfa_ms = round((perf_counter() - started) * 1000)
        self._record_ttfa_sample(ttfa_ms)
        waterfall = {
            "turnId": turn_id,
            "mode": "delegation_ack",
            "gateMs": gate_ms,
            "speculativeLlmUsed": False,
            "llmTtftMs": 0,
            "ttsFirstByteMs": ttfa_ms,
            "ttsWarmHit": True,
            "phraseCacheHit": True,
            "ttfaMs": ttfa_ms,
            "sentenceCount": 1,
        }
        self._last_ttft_ms = 0
        self._last_ttfa_ms = ttfa_ms
        self._last_sentence_count = 1
        self._last_waterfall = waterfall
        self._pending_ack_history = (turn_id, cached.text)
        self._record_assistant_spoken(cached.text)
        await self._send_json(
            {
                "type": "assistant_complete",
                "turnId": turn_id,
                "text": cached.text,
                "ttftMs": 0,
                "ttfaMs": ttfa_ms,
                "waterfall": waterfall,
            }
        )
        await self._emit_telemetry()
        if total_audio_ms <= 0:
            await self._finish_playback_wait()
            return
        await self._arm_playback_watchdog(
            turn_id, max(0.4, (total_audio_ms + 450) / 1000)
        )

    async def _play_localized_ack(self, job_id: str, ack_text: str, gate_ms: int) -> None:
        """Synthesize and stream a native-script delegation ack in the user's active language."""
        await self._play_localized_status(job_id, ack_text, gate_ms, mode="delegation_ack")

    async def _play_localized_status(
        self,
        job_id: str,
        ack_text: str,
        gate_ms: int,
        *,
        mode: str = "delegation_ack",
    ) -> None:
        """Speak a short status phrase directly (localized ack or long-job progress)."""
        if self._active_turn_task or self._awaiting_playback_turn is not None:
            await self.trigger_barge_in(f"Superseded by {mode}")
        self._turn_seq += 1
        turn_id = self._turn_seq
        self._active_turn_id = turn_id
        self._active_turn_sentences = [ack_text]
        self._active_turn_played_seq = -1
        self._playback_idle_turn = None
        self._audio_complete_turn = None
        started = perf_counter()
        self._turn_created_at[turn_id] = started
        self._remember_turn_created(turn_id)
        self._awaiting_playback_turn = turn_id
        total_audio_ms = 0.0
        tts_warm_hit = False

        def _on_meta(warm: bool) -> None:
            nonlocal tts_warm_hit
            tts_warm_hit = warm

        await self._send_json(
            {
                "type": "assistant_start",
                "turnId": turn_id,
                "mode": mode,
                "jobId": job_id,
                "language": self._language,
            }
        )
        await self._send_json(
            {"type": "llm_delta", "turnId": turn_id, "delta": ack_text, "text": ack_text}
        )
        await self._send_json(
            {"type": "sentence_queued", "turnId": turn_id, "seq": 0, "sentence": ack_text}
        )
        self._playback_started_at = monotonic()
        await self._set_state("SPEAKING", f"Playing localized {mode} ({self._language})")

        async def _stream_status() -> None:
            nonlocal total_audio_ms
            tts_failed = False
            for attempt in range(2):
                yielded_any = total_audio_ms > 0
                try:
                    async for frame in self._tts_fn(ack_text, 0, _on_meta):
                        if self._closed or self._awaiting_playback_turn != turn_id:
                            return
                        yielded_any = True
                        for pkt in split_and_encode_pcm_frames(
                            turn_id, 0, frame.sample_rate, frame.pcm
                        ):
                            await self._send_binary(pkt)
                        total_audio_ms += (len(frame.pcm) / 2 / frame.sample_rate) * 1000
                    break
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if attempt == 0 and not yielded_any:
                        logger.warning(
                            "Localized %s TTS failed; retrying once (%s)",
                            mode,
                            type(exc).__name__,
                        )
                        continue
                    tts_failed = True
                    logger.warning("Localized %s TTS failed (%s)", mode, type(exc).__name__)
                    break
            if self._closed or self._awaiting_playback_turn != turn_id:
                return
            self._audio_complete_turn = turn_id

            ttfa_ms = round((perf_counter() - started) * 1000)
            self._record_ttfa_sample(ttfa_ms)
            waterfall = {
                "turnId": turn_id,
                "mode": mode,
                "gateMs": gate_ms,
                "speculativeLlmUsed": False,
                "llmTtftMs": 0,
                "ttsFirstByteMs": ttfa_ms,
                "ttsWarmHit": tts_warm_hit,
                "phraseCacheHit": False,
                "localizedAck": mode == "delegation_ack",
                "language": self._language,
                "ttfaMs": ttfa_ms,
                "sentenceCount": 1,
            }
            self._last_ttft_ms = 0
            self._last_ttfa_ms = ttfa_ms
            self._last_sentence_count = 1
            self._last_waterfall = waterfall
            self._pending_ack_history = (turn_id, ack_text)
            self._record_assistant_spoken(ack_text)
            await self._send_json(
                {
                    "type": "assistant_complete",
                    "turnId": turn_id,
                    "text": ack_text,
                    "ttftMs": 0,
                    "ttfaMs": ttfa_ms,
                    "waterfall": waterfall,
                }
            )
            if tts_failed and total_audio_ms <= 0:
                await self._send_json(
                    {
                        "type": "error",
                        "message": "Voice playback was unavailable. Please try again.",
                        "scope": "tts",
                    }
                )
            await self._emit_telemetry()
            if total_audio_ms <= 0:
                await self._finish_playback_wait()
                return
            await self._arm_playback_watchdog(
                turn_id, max(0.4, (total_audio_ms + 450) / 1000)
            )

        status_task = asyncio.create_task(_stream_status())
        self._active_turn_task = status_task
        try:
            await status_task
        except asyncio.CancelledError:
            caller = asyncio.current_task()
            if caller is not None and caller.cancelling():
                status_task.cancel()
                with suppress(asyncio.CancelledError):
                    await status_task
                raise
        finally:
            if self._active_turn_task is status_task:
                self._active_turn_task = None

    def _start_fast_turn(
        self,
        *,
        mode: str,
        job_id: str | None = None,
        canvas_message_sent: bool = False,
        gate_ms: int | None = None,
        extra_note: str | None = None,
        mock_text_override: str | None = None,
        spec_queue: asyncio.Queue[str | Exception | None] | None = None,
        spec_task: asyncio.Task | None = None,
    ) -> None:
        self._cancel_task("_active_turn_task")
        self._active_turn_task = asyncio.create_task(
            self._run_fast_turn(
                mode=mode,
                job_id=job_id,
                canvas_message_sent=canvas_message_sent,
                gate_ms=gate_ms,
                extra_note=extra_note,
                mock_text_override=mock_text_override,
                spec_queue=spec_queue,
                spec_task=spec_task,
            )
        )

    async def _run_fast_turn(
        self,
        *,
        mode: str,
        job_id: str | None,
        canvas_message_sent: bool,
        gate_ms: int | None,
        extra_note: str | None,
        mock_text_override: str | None,
        spec_queue: asyncio.Queue[str | Exception | None] | None,
        spec_task: asyncio.Task | None,
    ) -> None:
        if self._closed:
            return
        self._turn_seq += 1
        turn_id = self._turn_seq
        self._active_turn_id = turn_id
        self._active_turn_sentences = []
        self._active_turn_played_seq = -1
        self._playback_idle_turn = None
        self._audio_complete_turn = None

        started = perf_counter()
        self._turn_created_at[turn_id] = started
        self._remember_turn_created(turn_id)
        ttft_ms: int | None = None
        ttfa_ms: int | None = None
        tts_first_byte_ms: int | None = None
        tts_warm_hit = False
        tts_error_count = 0
        spec_fallback = False
        seq = 0
        full_text = ""
        total_audio_ms = 0.0
        chunker = SentenceChunker(voice_settings.clause_words, voice_settings.first_clause_words)
        tts_queue: asyncio.Queue[tuple[int, str] | None] = asyncio.Queue()

        async def _tts_worker() -> None:
            nonlocal ttfa_ms, tts_first_byte_ms, tts_warm_hit, total_audio_ms, tts_error_count
            while True:
                item = await tts_queue.get()
                if item is None:
                    return
                my_seq, sentence = item
                tts_started = perf_counter()

                def _meta(warm: bool, idx: int = my_seq) -> None:
                    nonlocal tts_warm_hit
                    if idx == 0:
                        tts_warm_hit = warm

                for attempt in range(2):
                    yielded_any = False
                    try:
                        async for frame in self._tts_fn(sentence, my_seq, _meta):
                            if self._closed or self._active_turn_id != turn_id:
                                return
                            yielded_any = True
                            if tts_first_byte_ms is None:
                                tts_first_byte_ms = round((perf_counter() - tts_started) * 1000)
                            if ttfa_ms is None:
                                ttfa_ms = round((perf_counter() - started) * 1000)
                                self._last_ttfa_ms = ttfa_ms
                                self._record_ttfa_sample(ttfa_ms)
                                self._playback_started_at = monotonic()
                                await self._set_state("SPEAKING", f"Streaming PCM chunk #{my_seq}")
                            total_audio_ms += (len(frame.pcm) / 2 / frame.sample_rate) * 1000
                            for pkt in split_and_encode_pcm_frames(
                                turn_id, my_seq, frame.sample_rate, frame.pcm
                            ):
                                await self._send_binary(pkt)
                        break
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        if attempt == 0 and not yielded_any:
                            logger.warning(
                                "Voice TTS chunk %d failed; retrying once (%s)",
                                my_seq,
                                type(exc).__name__,
                            )
                            continue
                        # Isolate single-sentence TTS glitches so text streaming still finishes.
                        tts_error_count += 1
                        logger.warning(
                            "Voice TTS chunk %d failed (%s)", my_seq, type(exc).__name__
                        )
                        break

        tts_worker = asyncio.create_task(_tts_worker())
        completed_normally = False

        async def _enqueue(sentence: str) -> None:
            nonlocal seq
            my_seq = seq
            seq += 1
            self._active_turn_sentences.append(sentence)
            self._record_assistant_spoken(sentence)
            await self._send_json(
                {"type": "sentence_queued", "turnId": turn_id, "seq": my_seq, "sentence": sentence}
            )
            await tts_queue.put((my_seq, sentence))

        try:
            await self._set_state("THINKING", f"Turn #{turn_id} ({mode})")
            start_msg: dict[str, Any] = {"type": "assistant_start", "turnId": turn_id, "mode": mode}
            if job_id:
                start_msg["jobId"] = job_id
            if canvas_message_sent:
                start_msg["canvasMessageSent"] = True
            await self._send_json(start_msg)
            await self._emit_telemetry()

            redactor = StreamingSecretRedactor()

            async def _emit_safe_delta(safe_delta: str) -> None:
                nonlocal full_text
                if not safe_delta:
                    return
                full_text += safe_delta
                await self._send_json(
                    {
                        "type": "llm_delta",
                        "turnId": turn_id,
                        "delta": safe_delta,
                        "text": full_text,
                    }
                )
                for sentence in chunker.push(safe_delta):
                    await _enqueue(sentence)

            if spec_queue is not None:
                while True:
                    delta = await spec_queue.get()
                    if delta is None:
                        break
                    if isinstance(delta, Exception):
                        if full_text:
                            raise delta
                        # Speculative stream failed before emitting text; fall back once cleanly.
                        redactor = StreamingSecretRedactor()
                        spec_fallback = True
                        break
                    if ttft_ms is None:
                        ttft_ms = round((perf_counter() - started) * 1000)
                        self._last_ttft_ms = ttft_ms
                    await _emit_safe_delta(redactor.feed(delta))

            if spec_queue is None or spec_fallback:
                lang_hint = response_instruction_for(self._language, is_hinglish=self._is_hinglish)
                system_prompt = build_fast_voice_system_prompt(
                    lang_hint, self._voice_context(), extra_note
                )
                messages = [{"role": "system", "content": system_prompt}, *self._history[-10:]]
                if mode == "job_announcement" and (
                    len(messages) == 1 or messages[-1]["role"] != "user"
                ):
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"Background update {job_id or ''} finished. Share the update briefly."
                            ).strip(),
                        }
                    )
                async for delta in self._fast_fn(
                    messages,
                    self._http,
                    mode=mode,
                    mock_text_override=mock_text_override,
                ):
                    if ttft_ms is None:
                        ttft_ms = round((perf_counter() - started) * 1000)
                        self._last_ttft_ms = ttft_ms
                    await _emit_safe_delta(redactor.feed(delta))

            await _emit_safe_delta(redactor.flush())
            for sentence in chunker.flush():
                await _enqueue(sentence)
            await tts_queue.put(None)
            await tts_worker

            if self._closed or self._active_turn_id != turn_id:
                return
            if total_audio_ms > 0:
                self._audio_complete_turn = turn_id
            completed_normally = True
            self._last_sentence_count = seq
            waterfall = {
                "turnId": turn_id,
                "mode": mode,
                "gateMs": gate_ms,
                "speculativeLlmUsed": spec_queue is not None and not spec_fallback,
                "speculativeFallback": spec_fallback,
                "llmTtftMs": ttft_ms,
                "ttsFirstByteMs": tts_first_byte_ms,
                "ttsWarmHit": tts_warm_hit,
                "ttsErrorCount": tts_error_count,
                "phraseCacheHit": False,
                "ttfaMs": ttfa_ms,
                "sentenceCount": seq,
            }
            self._last_waterfall = waterfall
            cleaned, _ = redact_secrets(full_text.strip())
            if cleaned:
                self._append_history("assistant", cleaned)
            if self._user:
                get_default_trace_store().record(
                    self._user,
                    self.session_id,
                    TurnTrace(
                        sessionId=self.session_id,
                        turnId=f"vf_{turn_id}",
                        channel="voice_fast",
                        model=voice_settings.fast_llm_model,
                        fallbackUsed=spec_fallback or tts_error_count > 0,
                        durationMs=round((perf_counter() - started) * 1000),
                        outcome="completed",
                        metadata={
                            "mode": mode,
                            "gateMs": gate_ms,
                            "ttftMs": ttft_ms,
                            "ttfaMs": ttfa_ms,
                            "language": self._language,
                            "speculativeFallback": spec_fallback,
                            "ttsErrorCount": tts_error_count,
                        },
                    ),
                )
            await self._send_json(
                {
                    "type": "assistant_complete",
                    "turnId": turn_id,
                    "text": cleaned,
                    "ttftMs": ttft_ms,
                    "ttfaMs": ttfa_ms,
                    "waterfall": waterfall,
                }
            )
            if tts_error_count > 0 and total_audio_ms <= 0 and cleaned:
                await self._send_json(
                    {
                        "type": "error",
                        "message": "Voice playback was unavailable. Please try again.",
                        "scope": "tts",
                    }
                )
        except asyncio.CancelledError:
            if spec_task and not spec_task.done():
                spec_task.cancel()
            tts_worker.cancel()
            with suppress(asyncio.CancelledError):
                await tts_worker
            raise
        except Exception as exc:
            tts_worker.cancel()
            with suppress(asyncio.CancelledError):
                await tts_worker
            logger.warning("Fast voice turn failed (%s)", type(exc).__name__)
            safe_err, _ = redact_secrets(str(exc))
            await self._send_json({"type": "error", "message": safe_err, "scope": "fast_turn"})
        finally:
            if spec_task and not spec_task.done():
                spec_task.cancel()
            if self._active_turn_task is asyncio.current_task():
                self._active_turn_task = None
                if completed_normally and total_audio_ms > 0:
                    elapsed_ms = (perf_counter() - started) * 1000
                    remaining_sec = max(0.25, (total_audio_ms - elapsed_ms + 450) / 1000)
                    await self._arm_playback_watchdog(turn_id, remaining_sec)
                    await self._emit_telemetry()
                else:
                    await self._set_state(
                        "LISTENING" if self._user_speaking else "IDLE", f"Turn #{turn_id} complete"
                    )
                    await self._emit_telemetry()
                    self._schedule_idle_injection()

    def _schedule_idle_injection(self) -> None:
        if self._closed or not self._injection_queue or self._injection_timer:
            return
        if (
            self._user_speaking
            or self._state != "IDLE"
            or self._active_turn_task
            or self._awaiting_playback_turn is not None
        ):
            return

        async def _inject() -> None:
            try:
                await asyncio.sleep(0.32)
                if (
                    self._closed
                    or self._user_speaking
                    or self._state != "IDLE"
                    or self._active_turn_task
                    or self._awaiting_playback_turn is not None
                ):
                    return
                if not self._injection_queue:
                    return
                job = self._injection_queue.pop(0)
                summary = (
                    job["result"]["summary"]
                    if job.get("status") == "completed" and job.get("result")
                    else f"Just a heads up, background update {job['jobId']} could not finish."
                )
                self._start_fast_turn(
                    mode="job_announcement",
                    job_id=job["jobId"],
                    canvas_message_sent=bool(job.get("canvasMessageSent")),
                    extra_note=(
                        f"Announce the completed background trip update ({job['jobId']}) naturally "
                        f"in 1-2 short spoken sentences: {summary}"
                    ),
                    mock_text_override=summary,
                )
            finally:
                self._injection_timer = None

        self._injection_timer = asyncio.create_task(_inject())

    async def _set_state(self, nxt: str, reason: str | None = None) -> None:
        if self._state == nxt:
            return
        self._state = nxt
        await self._send_json(
            {"type": "state_change", "state": nxt, "turnId": self._active_turn_id, "reason": reason}
        )

    def snapshot(self) -> dict[str, Any]:
        active_jobs, completed_jobs = self._jobs.counts()
        return {
            "mockMode": voice_settings.mock_mode,
            "activeTurnId": self._active_turn_id,
            "abortedTurns": self._aborted_turns,
            "lastGate": self._last_gate,
            "lastTtftMs": self._last_ttft_ms,
            "lastTtfaMs": self._last_ttfa_ms,
            "lastSentenceCount": self._last_sentence_count,
            "lastWaterfall": self._last_waterfall,
            "ttsWarm": self._tts.is_warm() or voice_settings.mock_mode,
            "phraseCacheReady": is_phrase_cache_ready(),
            "speculativeEnabled": voice_settings.speculative_llm,
            "audioMode": self._audio_mode,
            "language": self._language,
            "asrLanguage": self._asr.effective_language,
            "activeAsrLanguage": self._asr.active_language,
            "ttsSpeaker": voice_settings.speaker_for(
                self._language,
                is_hinglish=self._is_hinglish,
            ),
            "echoSuppressedCount": self._echo_suppressed_count,
            "backchannelCount": self._backchannel_count,
            "activeJobCount": active_jobs,
            "completedJobCount": completed_jobs,
            "queuedInjectionCount": len(self._injection_queue),
            "speechEagerness": voice_settings.speech_eagerness,
            "holdAutoResumeMs": round(voice_settings.hold_auto_resume_sec * 1000),
            "asrConnected": self._asr.is_connected,
            "lastAudibleTtfaMs": self._last_audible_ttfa_ms,
            "ttfaP50Ms": _percentile(self._ttfa_samples, 0.5),
            "ttfaP95Ms": _percentile(self._ttfa_samples, 0.95),
            "audibleTtfaP50Ms": _percentile(self._audible_samples, 0.5),
            "audibleTtfaP95Ms": _percentile(self._audible_samples, 0.95),
            "lastJobDurationMs": self._last_job_duration_ms,
            "jobDurationP50Ms": _percentile(self._job_duration_samples, 0.5),
            "jobDurationP95Ms": _percentile(self._job_duration_samples, 0.95),
            "models": voice_settings.models,
        }

    async def _emit_telemetry(self) -> None:
        if not self._closed:
            await self._send_json({"type": "telemetry", "telemetry": self.snapshot()})

    async def close(self) -> None:
        self._closed = True
        for attr in (
            "_hold_timer",
            "_backchannel_timer",
            "_backchannel_task",
            "_job_progress_timer",
            "_injection_timer",
            "_playback_timer",
            "_spec_task",
            "_gate_task",
            "_active_turn_task",
        ):
            self._cancel_task(attr)
        await self._jobs.close()
        await self.flush_snapshot_writes()
        await self._tts.close()
        await self._asr.close()
        if self._owns_http:
            await self._http.aclose()
