"""Safar dual-brain voice harness package.

All voice harness settings, adapters, phrase caching, echo filtering, and the
WebSocket session controller live strictly in ``safar.voice_harness``. Trip
planning and tool execution stay isolated in ``safar.agent``.
"""

from .chunker import SentenceChunker
from .job_manager import JobManager
from .protocol import decode_pcm_frame, encode_pcm_frame, split_and_encode_pcm_frames
from .router import mock_route_utterance, route_utterance
from .session import VoiceHarnessSession
from .settings import voice_settings
from .tts import (
    is_phrase_cache_ready,
    pick_cached_delegation_ack,
    reset_phrase_cache,
    warm_delegation_ack_cache,
)

__all__ = [
    "JobManager",
    "SentenceChunker",
    "VoiceHarnessSession",
    "decode_pcm_frame",
    "encode_pcm_frame",
    "is_phrase_cache_ready",
    "mock_route_utterance",
    "pick_cached_delegation_ack",
    "reset_phrase_cache",
    "route_utterance",
    "split_and_encode_pcm_frames",
    "voice_settings",
    "warm_delegation_ack_cache",
]
