"""Binary Int16 PCM frame codec shared with ``SafarUI/src/voice_harness/protocol.ts``."""

import struct

from .settings import AUDIO_HEADER_BYTES, MAX_PCM_CHUNK_BYTES

_HEADER = struct.Struct("<III")


def encode_pcm_frame(turn_id: int, seq: int, sample_rate: int, pcm_bytes: bytes) -> bytes:
    """Pack a single raw Int16 PCM frame with a 12-byte little-endian header."""
    header = _HEADER.pack(turn_id & 0xFFFFFFFF, seq & 0xFFFFFFFF, sample_rate & 0xFFFFFFFF)
    return header + pcm_bytes


def split_and_encode_pcm_frames(
    turn_id: int,
    seq: int,
    sample_rate: int,
    pcm_bytes: bytes,
    max_payload_bytes: int = MAX_PCM_CHUNK_BYTES,
) -> list[bytes]:
    """Split large PCM payloads on 2-byte sample boundaries to stay under WS frame limits."""
    if not pcm_bytes:
        return []
    aligned_max = max(2, max_payload_bytes - (max_payload_bytes % 2))
    aligned_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
    frames: list[bytes] = []
    for offset in range(0, aligned_len, aligned_max):
        chunk = pcm_bytes[offset : min(offset + aligned_max, aligned_len)]
        if chunk:
            frames.append(encode_pcm_frame(turn_id, seq, sample_rate, chunk))
    return frames


def decode_pcm_frame(frame: bytes) -> tuple[int, int, int, bytes] | None:
    """Decode a binary PCM frame into ``(turn_id, seq, sample_rate, pcm_bytes)``."""
    if len(frame) <= AUDIO_HEADER_BYTES:
        return None
    turn_id, seq, sample_rate = _HEADER.unpack_from(frame, 0)
    pcm = frame[AUDIO_HEADER_BYTES:]
    if len(pcm) < 2:
        return None
    return turn_id, seq, sample_rate or 22_050, pcm
