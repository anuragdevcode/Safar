"""Streaming ASR adapter targeting Sarvam ``saaras:v4`` WebSocket with VAD signals."""

import asyncio
import base64
import json
import math
import struct
from collections import deque
from collections.abc import Awaitable, Callable
from contextlib import suppress
from time import monotonic
from urllib.parse import urlencode

import websockets

from ..languages import stt_realtime_lang_code
from .settings import voice_settings

ASR_BACKOFF_BASE_SEC = 0.5
ASR_BACKOFF_MAX_SEC = 15.0
ASR_MAX_CONSECUTIVE_FAILURES = 5


def wrap_pcm16_as_wav(pcm: bytes, sample_rate: int = 16_000) -> bytes:
    """Wrap raw 16 kHz mono Int16 PCM inside a 44-byte RIFF/WAVE header.

    Sarvam's ``/speech-to-text/ws`` endpoint validates ``audio.encoding == 'audio/wav'``.
    """
    riff_size = 36 + len(pcm)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        riff_size,
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        sample_rate * 2,
        2,
        16,
        b"data",
        len(pcm),
    )
    return header + pcm


class StreamingAsrAdapter:
    """Pipes 16 kHz Int16 PCM chunks into Sarvam ``saaras:v4`` streaming ASR."""

    def __init__(
        self,
        on_vad: Callable[[str, str], Awaitable[None]],
        on_interim: Callable[[str], Awaitable[None]],
        on_final: Callable[[str], Awaitable[None]],
        on_error: Callable[[str], Awaitable[None]],
    ) -> None:
        self._on_vad = on_vad
        self._on_interim = on_interim
        self._on_final = on_final
        self._on_error = on_error
        self._ws = None
        self._reader_task: asyncio.Task | None = None
        self._connect_task: asyncio.Task | None = None
        self._closed = False
        self._mock_speaking = False
        self._mock_speech_frames = 0
        self._mock_silence_frames = 0
        self._mock_chunks = 0
        self._pending_chunks: deque[bytes] = deque()
        self._pending_bytes = 0
        self._max_pending_bytes = 160 * 1024
        self._language = stt_realtime_lang_code(voice_settings.asr_language)
        self._active_language = self._language
        self._realtime = voice_settings.asr_realtime
        self._consecutive_failures = 0
        self._next_connect_at = 0.0
        self._reconnect_exhausted = False

    @property
    def is_connected(self) -> bool:
        return self._ws is not None or voice_settings.mock_mode

    @property
    def effective_language(self) -> str:
        return self._language

    @property
    def active_language(self) -> str:
        return self._active_language

    def set_language(self, language_code: str | None) -> str:
        """Track active ASR language; update socket code (mapping ``od-IN`` -> ``or-IN``) when explicit."""
        mapped = stt_realtime_lang_code(language_code)
        self._active_language = mapped
        configured = voice_settings.asr_language
        if configured and configured.lower() != "unknown":
            if mapped != self._language:
                self._language = mapped
                self._reset_backoff()
                ct = self._connect_task
                self._connect_task = None
                if ct and not ct.done():
                    ct.cancel()
                ws = self._ws
                if ws is not None:
                    self._ws = None
                    asyncio.create_task(self._close_quietly(ws))
        else:
            self._language = "unknown"
        return self._language

    def _reset_backoff(self) -> None:
        self._consecutive_failures = 0
        self._next_connect_at = 0.0
        self._reconnect_exhausted = False

    async def _record_connect_failure(self, message: str, *, notify: bool = True) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures >= ASR_MAX_CONSECUTIVE_FAILURES:
            self._reconnect_exhausted = True
            self._next_connect_at = monotonic() + ASR_BACKOFF_MAX_SEC
            if notify and not self._closed:
                await self._on_error(
                    f"{message} (reconnect paused after {ASR_MAX_CONSECUTIVE_FAILURES} failures)"
                )
            return
        delay = min(ASR_BACKOFF_MAX_SEC, ASR_BACKOFF_BASE_SEC * (2 ** (self._consecutive_failures - 1)))
        self._next_connect_at = monotonic() + delay
        if notify and not self._closed and self._consecutive_failures == 1:
            await self._on_error(message)

    def _ensure_connecting(self) -> None:
        if self._closed or voice_settings.mock_mode or self._reconnect_exhausted:
            return
        if self._ws is not None or (self._connect_task and not self._connect_task.done()):
            return
        if monotonic() < self._next_connect_at:
            return
        self._connect_task = asyncio.create_task(self._connect())

    @staticmethod
    async def _close_quietly(ws) -> None:
        with suppress(Exception):
            await ws.close()

    def start(self) -> None:
        self._closed = False
        self._mock_speaking = False
        self._mock_speech_frames = 0
        self._mock_silence_frames = 0
        self._mock_chunks = 0
        self._reset_backoff()
        if voice_settings.mock_mode:
            return
        if self._ws is not None or (self._connect_task and not self._connect_task.done()):
            return
        self._connect_task = asyncio.create_task(self._connect())

    def prewarm(self) -> None:
        """Open the streaming ASR socket before the first microphone frame arrives."""
        if not self._closed and not voice_settings.mock_mode:
            self.start()

    def _queue_pending(self, chunk: bytes) -> None:
        payload = bytes(chunk)
        self._pending_chunks.append(payload)
        self._pending_bytes += len(payload)
        while self._pending_bytes > self._max_pending_bytes and self._pending_chunks:
            dropped = self._pending_chunks.popleft()
            self._pending_bytes -= len(dropped)

    def _wire_language(self) -> str:
        if self._realtime:
            return "auto" if self._language in ("", "unknown") else self._language
        return stt_realtime_lang_code(self._language)

    async def _send_audio_chunk(self, ws, chunk: bytes) -> bool:
        try:
            if self._realtime:
                payload = {
                    "event": "audio_input",
                    "audio": base64.b64encode(chunk).decode("ascii"),
                }
            else:
                wav = wrap_pcm16_as_wav(chunk, voice_settings.asr_sample_rate)
                payload = {
                    "audio": {
                        "data": base64.b64encode(wav).decode("ascii"),
                        "sample_rate": voice_settings.asr_sample_rate,
                        "encoding": "audio/wav",
                    }
                }
            await ws.send(json.dumps(payload))
            return True
        except Exception:
            if self._ws is ws:
                self._ws = None
            with suppress(Exception):
                await ws.close()
            return False

    async def _flush_pending(self, ws) -> None:
        while self._pending_chunks and self._ws is ws and not self._closed:
            chunk = self._pending_chunks.popleft()
            self._pending_bytes -= len(chunk)
            if not await self._send_audio_chunk(ws, chunk):
                self._pending_chunks.appendleft(chunk)
                self._pending_bytes += len(chunk)
                return

    async def _connect(self) -> None:
        connect_lang = self._language
        self._realtime = voice_settings.asr_realtime
        if self._realtime:
            endpoint = "wss://api.sarvam.ai/speech-to-text-realtime/ws"
            params = urlencode(
                {
                    "language_code": self._wire_language(),
                    "model": voice_settings.asr_model,
                    "mode": voice_settings.asr_mode,
                    "stream_type": "fast",
                    "encoding": "linear16",
                    "sample_rate": str(voice_settings.asr_sample_rate),
                }
            )
        else:
            endpoint = "wss://api.sarvam.ai/speech-to-text/ws"
            params = urlencode(
                {
                    "model": voice_settings.asr_model,
                    "language-code": self._wire_language(),
                    "mode": voice_settings.asr_mode,
                    "sample_rate": str(voice_settings.asr_sample_rate),
                    "vad_signals": "true",
                }
            )
        url = f"{endpoint}?{params}"
        try:
            ws = await websockets.connect(
                url,
                additional_headers={"Api-Subscription-Key": voice_settings.api_key},
                max_size=2 * 1024 * 1024,
                open_timeout=10,
            )
            if self._closed or connect_lang != self._language:
                await ws.close()
                return
            self._ws = ws
            self._reset_backoff()
            self._reader_task = asyncio.create_task(self._read_loop(ws))
            # Flush speech buffered while the socket was connecting so the opening
            # words are never dropped (parity with instant-connect voice transports).
            await self._flush_pending(ws)
        except Exception as exc:
            if not self._closed:
                await self._record_connect_failure(f"saaras:v4 connection error: {type(exc).__name__}")

    async def _read_loop(self, ws) -> None:
        try:
            async for raw in ws:
                if self._closed or self._ws is not ws:
                    return
                try:
                    msg = json.loads(raw)
                except (TypeError, ValueError):
                    await self._on_error("Malformed ASR frame received from saaras:v4.")
                    continue
                if not isinstance(msg, dict):
                    continue
                if self._realtime:
                    event = str(msg.get("event") or "")
                    if event == "error":
                        await self._on_error(
                            str(
                                msg.get("message")
                                or msg.get("code")
                                or "saaras:v4 realtime pipeline error."
                            )
                        )
                    elif event == "vad.speech_start":
                        await self._on_vad("speech_start", "asr")
                    elif event == "vad.speech_end":
                        await self._on_vad("speech_end", "asr")
                    elif event == "transcript.partial":
                        text = str(msg.get("text") or "").strip()
                        if text:
                            await self._on_interim(text)
                    elif event == "transcript.final":
                        text = str(msg.get("text") or "").strip()
                        if text:
                            await self._on_final(text)
                    continue
                msg_type = str(msg.get("type") or "")
                data = msg.get("data") if isinstance(msg.get("data"), dict) else msg
                if msg_type == "error":
                    await self._on_error(
                        str(
                            data.get("message")
                            or data.get("error")
                            or "saaras:v4 pipeline error."
                        )
                    )
                    continue
                signal = str(data.get("signal_type") or data.get("event") or msg_type)
                if signal in ("START_SPEECH", "speech_start"):
                    await self._on_vad("speech_start", "asr")
                    continue
                if signal in ("END_SPEECH", "speech_end"):
                    await self._on_vad("speech_end", "asr")
                    continue
                transcript = str(data.get("transcript") or data.get("text") or "").strip()
                if not transcript:
                    continue
                explicit_partial = (
                    msg_type in ("partial", "interim")
                    or data.get("is_final") is False
                    or data.get("transcript_type") in ("partial", "interim")
                )
                # Sarvam `/speech-to-text/ws` emits final post-VAD transcripts as `type == "data"`.
                is_final = not explicit_partial and (
                    msg_type in ("data", "transcript")
                    or data.get("is_final") is True
                    or data.get("transcript_type") == "final"
                )
                if is_final:
                    await self._on_final(transcript)
                else:
                    await self._on_interim(transcript)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            if not self._closed:
                await self._record_connect_failure(f"saaras:v4 stream error: {type(exc).__name__}")
        else:
            if not self._closed and self._ws is ws:
                await self._record_connect_failure("saaras:v4 stream closed unexpectedly", notify=False)
        finally:
            if self._ws is ws:
                self._ws = None

    async def push_pcm16(self, chunk: bytes) -> None:
        if self._closed or len(chunk) < 2:
            return
        if voice_settings.mock_mode:
            await self._process_mock_vad(chunk)
            return
        ws = self._ws
        if ws is None:
            self._ensure_connecting()
            self._queue_pending(chunk)
            return
        if not await self._send_audio_chunk(ws, chunk):
            # Reconnect with backoff on the next frame while preserving this frame's audio.
            self._queue_pending(chunk)
            await self._record_connect_failure("saaras:v4 send error", notify=False)
            self._ensure_connecting()

    async def flush(self) -> None:
        if voice_settings.mock_mode:
            was_speaking = self._mock_speaking
            self._mock_speaking = False
            self._mock_speech_frames = 0
            self._mock_silence_frames = 0
            self._mock_chunks = 0
            if was_speaking:
                await self._on_vad("speech_end", "asr")
                await self._on_final("Plan a 3-day Rishikesh trip for 4 friends under ₹6,000.")
            return
        if self._ws is not None and not self._realtime:
            with suppress(Exception):
                await self._ws.send(json.dumps({"type": "flush"}))

    async def _process_mock_vad(self, chunk: bytes) -> None:
        count = len(chunk) // 2
        if count == 0:
            return
        samples = struct.unpack_from(f"<{count}h", chunk)
        rms = math.sqrt(sum((s / 32768.0) ** 2 for s in samples) / count)
        if rms > 0.028:
            self._mock_speech_frames += 1
            self._mock_silence_frames = 0
            if not self._mock_speaking and self._mock_speech_frames >= 2:
                self._mock_speaking = True
                self._mock_chunks = 0
                await self._on_vad("speech_start", "asr")
            if self._mock_speaking:
                self._mock_chunks += 1
                if self._mock_chunks == 3:
                    await self._on_interim("Listening to live microphone input…")
        elif self._mock_speaking:
            self._mock_silence_frames += 1
            if self._mock_silence_frames >= 12:
                self._mock_speaking = False
                self._mock_speech_frames = 0
                self._mock_silence_frames = 0
                await self._on_vad("speech_end", "asr")
                await self._on_final("Plan a weekend trip to Rishikesh for two.")
        else:
            self._mock_speech_frames = 0

    async def close(self) -> None:
        self._closed = True
        self._mock_speaking = False
        self._mock_speech_frames = 0
        self._mock_silence_frames = 0
        self._mock_chunks = 0
        self._pending_chunks.clear()
        self._pending_bytes = 0
        self._reset_backoff()
        if self._connect_task and not self._connect_task.done():
            self._connect_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._connect_task
        self._connect_task = None
        if self._reader_task and not self._reader_task.done():
            self._reader_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._reader_task
        self._reader_task = None
        if self._ws is not None:
            ws = self._ws
            self._ws = None
            with suppress(Exception):
                await ws.close()
