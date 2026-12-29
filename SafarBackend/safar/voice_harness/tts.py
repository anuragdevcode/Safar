"""Persistent warm ``bulbul:v4-flash`` WebSocket TTS with phrase cache and prosody controls."""

import asyncio
import base64
import json
import logging
import math
import struct
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from dataclasses import dataclass
from urllib.parse import urlencode

import websockets

from .settings import DELEGATION_ACK_PHRASES, PROSODY_FOR_TONE, voice_settings

logger = logging.getLogger("safar.voice_harness.tts")

# Sarvam closes idle TTS sockets after 60s; ping well before that and recover stale sockets.
TTS_KEEPALIVE_SECONDS = 25.0
TTS_FIRST_CHUNK_TIMEOUT_SEC = 10.0
TTS_CHUNK_IDLE_TIMEOUT_SEC = 5.0


@dataclass(frozen=True)
class PcmFrame:
    pcm: bytes
    sample_rate: int
    channels: int = 1
    bits_per_sample: int = 16


@dataclass(frozen=True)
class CachedPhrase:
    text: str
    frames: list[PcmFrame]


def _build_mock_pcm_frame(sentence: str, seq: int) -> PcmFrame:
    """Gentle warm harmonic PCM clip for mock mode and tests."""
    sample_rate = 22_050
    duration_sec = min(1.8, max(0.55, len(sentence) * 0.018))
    num_samples = int(sample_rate * duration_sec)
    base_freq = (293.66, 329.63, 392.0, 349.23)[seq % 4]
    out = bytearray(num_samples * 2)
    for i in range(num_samples):
        t = i / sample_rate
        attack = min(1.0, t / 0.03)
        release = min(1.0, (duration_sec - t) / 0.12)
        pulse = 0.65 + 0.35 * math.sin(2 * math.pi * 3.1 * t)
        env = attack * release * pulse * 0.11
        wave = (
            math.sin(2 * math.pi * base_freq * t) * 0.72
            + math.sin(2 * math.pi * base_freq * 1.5 * t) * 0.28
        )
        struct.pack_into("<h", out, i * 2, int(max(-1.0, min(1.0, wave * env)) * 32767))
    return PcmFrame(pcm=bytes(out), sample_rate=sample_rate)


class PersistentTtsSession:
    """Keeps one TLS/WSS ``bulbul:v4-flash`` connection warm across sentences and turns.

    Strips the initial 44-byte RIFF header once, preserves 2-byte sample alignment across chunks,
    and recycles the socket on abort/error so stale frames never bleed into the next turn.
    """

    def __init__(
        self,
        prosody: dict[str, float] | None = None,
        *,
        language_code: str | None = None,
        speaker: str | None = None,
    ) -> None:
        self._prosody = prosody or {}
        self._language = language_code or voice_settings.tts_language
        self._speaker = speaker or voice_settings.speaker_for(self._language)
        self._ws = None
        self._connect_lock = asyncio.Lock()
        self._warm_task: asyncio.Task | None = None
        self._keepalive_task: asyncio.Task | None = None
        self._sample_rate = voice_settings.tts_sample_rate
        self._channels = 1
        self._bits_per_sample = 16
        self._odd_byte = b""
        self._header_checked = False
        self._header_pending = b""
        self._disposed = False
        self._busy = False
        self._pending_reconfigure = False
        self._stream_lock = asyncio.Lock()

    def set_language(self, language_code: str, speaker: str | None = None) -> bool:
        """Switch TTS language/persona; recycles the warm socket when the voice changes."""
        next_speaker = speaker or voice_settings.speaker_for(language_code)
        if language_code == self._language and next_speaker == self._speaker:
            return False
        self._language = language_code
        self._speaker = next_speaker
        ws = self._ws
        if ws is not None:
            if self._busy:
                # Never mutate config on a live socket mid-sentence; recycle before the next turn.
                self._pending_reconfigure = True
            else:
                self._drop_socket(ws)
                if not self._disposed:
                    self.warmup()
        return True

    @staticmethod
    async def _close_quietly(ws) -> None:
        with suppress(Exception):
            await ws.close()

    def _reset_stream_framing(self) -> None:
        self._odd_byte = b""
        self._header_checked = False
        self._header_pending = b""

    def _drop_socket(self, ws) -> None:
        if self._ws is ws:
            self._ws = None
        self._reset_stream_framing()
        self._stop_keepalive()
        if ws is not None:
            asyncio.create_task(self._close_quietly(ws))

    def _stop_keepalive(self) -> None:
        task = self._keepalive_task
        self._keepalive_task = None
        if task and task is not asyncio.current_task() and not task.done():
            task.cancel()

    def _start_keepalive(self, ws) -> None:
        self._stop_keepalive()

        async def _ping_loop() -> None:
            try:
                while not self._disposed and self._ws is ws:
                    await asyncio.sleep(TTS_KEEPALIVE_SECONDS)
                    if self._disposed or self._ws is not ws:
                        return
                    await ws.send(json.dumps({"type": "ping"}))
            except asyncio.CancelledError:
                return
            except Exception:
                if self._ws is ws:
                    self._drop_socket(ws)
                    if not self._disposed and not self._busy:
                        self.warmup()

        self._keepalive_task = asyncio.create_task(_ping_loop())

    def is_warm(self) -> bool:
        return (
            self._ws is not None
            and getattr(self._ws, "state", None) is not None
            and str(self._ws.state).endswith("OPEN")
        )

    def warmup(self) -> None:
        if voice_settings.mock_mode or self._disposed:
            return
        if self._warm_task and not self._warm_task.done():
            return
        self._warm_task = asyncio.create_task(self._safe_warm())

    async def _safe_warm(self) -> None:
        with suppress(Exception):
            await self._ensure_connected()

    async def _ensure_connected(self):
        if self.is_warm():
            return self._ws
        async with self._connect_lock:
            if self.is_warm():
                return self._ws
            if self._disposed:
                raise RuntimeError("TTS session disposed")
            query = urlencode({"model": voice_settings.tts_model, "send_completion_event": "true"})
            url = f"wss://api.sarvam.ai/text-to-speech/ws?{query}"
            for _ in range(3):
                language = self._language
                speaker = self._speaker
                ws = await websockets.connect(
                    url,
                    additional_headers={"Api-Subscription-Key": voice_settings.api_key},
                    max_size=4 * 1024 * 1024,
                    open_timeout=10,
                )
                try:
                    self._sample_rate = voice_settings.tts_sample_rate
                    self._channels = 1
                    self._bits_per_sample = 16
                    self._reset_stream_framing()
                    config_data: dict[str, object] = {
                        "language_code": language,
                        "speaker": speaker,
                        "pace": self._prosody.get("pace", 1.05),
                        "speech_sample_rate": voice_settings.tts_sample_rate,
                        "output_audio_codec": "wav",
                        "enable_preprocessing": True,
                    }
                    for key in ("pitch", "loudness", "temperature"):
                        if key in self._prosody:
                            config_data[key] = self._prosody[key]
                    await ws.send(json.dumps({"type": "config", "data": config_data}))
                    if self._disposed:
                        await ws.close()
                        raise RuntimeError("TTS session disposed")
                    if language == self._language and speaker == self._speaker:
                        self._ws = ws
                        self._pending_reconfigure = False
                        self._start_keepalive(ws)
                        return ws
                    # Language/voice changed while the handshake was in flight; config is stale.
                    await ws.close()
                except Exception:
                    with suppress(Exception):
                        await ws.close()
                    raise
            raise RuntimeError("TTS voice configuration changed during connect")

    def _normalize_bytes(self, raw_bytes: bytes) -> PcmFrame | None:
        if not raw_bytes:
            return None
        payload = raw_bytes
        if not self._header_checked:
            combined_header = self._header_pending + payload
            if len(combined_header) < 4 and b"RIFF".startswith(combined_header):
                self._header_pending = combined_header
                return None
            if combined_header[:4] == b"RIFF":
                if len(combined_header) < 44:
                    self._header_pending = combined_header
                    return None
                self._header_pending = b""
                self._header_checked = True
                self._sample_rate = (
                    struct.unpack_from("<I", combined_header, 24)[0] or self._sample_rate
                )
                self._channels = (
                    struct.unpack_from("<H", combined_header, 22)[0] or self._channels
                )
                self._bits_per_sample = (
                    struct.unpack_from("<H", combined_header, 34)[0] or self._bits_per_sample
                )
                payload = combined_header[44:]
                if not payload:
                    return None
            else:
                self._header_pending = b""
                self._header_checked = True
                payload = combined_header

        combined = self._odd_byte + payload
        sample_bytes = max(1, (self._channels * self._bits_per_sample) // 8)
        rem = len(combined) % sample_bytes
        if rem:
            aligned = combined[:-rem]
            self._odd_byte = combined[-rem:]
        else:
            aligned = combined
            self._odd_byte = b""
        if not aligned:
            return None
        return PcmFrame(
            pcm=aligned,
            sample_rate=self._sample_rate,
            channels=self._channels,
            bits_per_sample=self._bits_per_sample,
        )

    async def _recycle_socket(self, ws) -> None:
        if self._ws is ws:
            self._ws = None
        self._stop_keepalive()
        self._reset_stream_framing()
        if ws is not None:
            with suppress(Exception):
                await ws.close()
        if not self._disposed:
            self.warmup()

    async def _recycle_pending_reconfigure(self) -> None:
        if not self._pending_reconfigure or self._busy:
            return
        self._pending_reconfigure = False
        ws = self._ws
        if ws is not None:
            self._drop_socket(ws)
            if not self._disposed:
                self.warmup()

    async def stream_sentence(
        self,
        sentence: str,
        seq: int,
        on_meta: Callable[[bool], None] | None = None,
        *,
        retry: bool = True,
    ) -> AsyncIterator[PcmFrame]:
        clean = sentence.strip()
        if not clean:
            return
        if voice_settings.mock_mode:
            if on_meta:
                on_meta(True)
            await asyncio.sleep(0.03)
            yield _build_mock_pcm_frame(clean, seq)
            return

        async with self._stream_lock:
            await self._recycle_pending_reconfigure()
            warm_hit = self.is_warm() and not self._busy
            if on_meta:
                on_meta(warm_hit)

            last_error: Exception | None = None
            attempts = 2 if retry else 1
            for attempt in range(attempts):
                ws = await self._ensure_connected()
                self._busy = True
                completed_normally = False
                yielded_any = False
                try:
                    await ws.send(json.dumps({"type": "text", "data": {"text": clean}}))
                    await ws.send(json.dumps({"type": "flush"}))
                    idle_timeout = TTS_FIRST_CHUNK_TIMEOUT_SEC
                    while True:
                        raw = await asyncio.wait_for(ws.recv(), timeout=idle_timeout)
                        idle_timeout = TTS_CHUNK_IDLE_TIMEOUT_SEC
                        if isinstance(raw, (bytes, bytearray)):
                            frame = self._normalize_bytes(bytes(raw))
                            if frame:
                                yielded_any = True
                                yield frame
                            continue
                        try:
                            msg = json.loads(raw)
                        except ValueError:
                            continue
                        msg_type = msg.get("type")
                        data = msg.get("data") if isinstance(msg.get("data"), dict) else {}
                        if msg_type == "audio" and data.get("audio"):
                            frame = self._normalize_bytes(base64.b64decode(data["audio"]))
                            if frame:
                                yielded_any = True
                                yield frame
                        elif msg_type == "event" and data.get("event_type") == "final":
                            completed_normally = True
                            if self._pending_reconfigure and self._ws is ws:
                                self._pending_reconfigure = False
                                self._drop_socket(ws)
                                self.warmup()
                            return
                        elif msg_type == "error":
                            code = data.get("code")
                            message = str(data.get("message") or "bulbul:v4-flash TTS error")
                            raise RuntimeError(f"{message} (code={code})" if code else message)
                except asyncio.CancelledError:
                    # Recycle socket on barge-in so stale in-flight audio never leaks into the next turn.
                    await self._recycle_socket(ws)
                    raise
                except GeneratorExit:
                    await self._recycle_socket(ws)
                    raise
                except TimeoutError as exc:
                    await self._recycle_socket(ws)
                    last_error = RuntimeError("bulbul:v4-flash TTS stream timed out")
                    last_error.__cause__ = exc
                    if yielded_any:
                        raise last_error from exc
                except Exception as exc:
                    await self._recycle_socket(ws)
                    last_error = exc
                    if yielded_any:
                        raise
                else:
                    # Completed without explicit final event; still recycle to avoid stale frame bleed.
                    if not completed_normally:
                        await self._recycle_socket(ws)
                finally:
                    self._busy = False
                    if not completed_normally and self._ws is ws:
                        self._reset_stream_framing()
                if attempt + 1 < attempts:
                    logger.warning(
                        "TTS sentence failed before audio; retrying once (%s)",
                        type(last_error).__name__ if last_error else "unknown",
                    )
            raise last_error or RuntimeError("bulbul:v4-flash TTS failed")

    async def close(self) -> None:
        self._disposed = True
        self._stop_keepalive()
        if self._warm_task and not self._warm_task.done():
            self._warm_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._warm_task
        self._warm_task = None
        if self._ws is not None:
            ws = self._ws
            self._ws = None
            with suppress(Exception):
                await ws.close()


async def stream_backchannel_tts(
    text: str, tone: str, *, language_code: str | None = None
) -> AsyncIterator[PcmFrame]:
    """Synthesize a short tone-matched backchannel on its own socket so main TTS stays warm."""
    prosody = PROSODY_FOR_TONE.get(tone, PROSODY_FOR_TONE["warm"])
    session = PersistentTtsSession(prosody=prosody, language_code=language_code)
    try:
        async for frame in session.stream_sentence(text, 0):
            yield frame
    finally:
        await session.close()


_cached_acks: list[CachedPhrase] = []
_ack_cursor = 0
_warming_task: asyncio.Task | None = None


def is_phrase_cache_ready() -> bool:
    return bool(_cached_acks)


def pick_cached_delegation_ack() -> CachedPhrase | None:
    global _ack_cursor
    if not _cached_acks:
        return None
    item = _cached_acks[_ack_cursor % len(_cached_acks)]
    _ack_cursor += 1
    return item


def reset_phrase_cache() -> None:
    global _ack_cursor
    _cached_acks.clear()
    _ack_cursor = 0


async def warm_delegation_ack_cache() -> None:
    """Pre-synthesize short delegation ack clips at startup for ~0ms background handoff."""
    global _warming_task
    if _cached_acks:
        return
    if _warming_task and not _warming_task.done():
        await _warming_task
        return

    async def _run() -> None:
        session = PersistentTtsSession()
        try:
            loaded: list[CachedPhrase] = []
            for idx, text in enumerate(DELEGATION_ACK_PHRASES):
                frames = [frame async for frame in session.stream_sentence(text, idx)]
                if frames:
                    loaded.append(CachedPhrase(text=text, frames=frames))
            if loaded:
                _cached_acks[:] = loaded
                if not voice_settings.mock_mode:
                    logger.info("Pre-cached %d delegation ack clips", len(loaded))
        except Exception as exc:
            logger.warning("Phrase cache warm-up skipped (%s)", type(exc).__name__)
        finally:
            await session.close()

    task = asyncio.create_task(_run())
    _warming_task = task
    try:
        await task
    except asyncio.CancelledError:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        raise
    finally:
        if _warming_task is task:
            _warming_task = None
