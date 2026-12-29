"""Bounded, secret-redacted trajectory tracing for Safar's agent and voice harnesses."""

from __future__ import annotations

from collections import OrderedDict, deque
from datetime import UTC, datetime
from threading import Lock
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from .guardrails import VerificationCheck, redact_secrets


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _redact_value(value: Any) -> Any:
    """Recursively redact secrets from strings, lists, tuples, and dict values."""
    if isinstance(value, str):
        return redact_secrets(value)[0]
    if isinstance(value, dict):
        return {k: _redact_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(v) for v in value]
    if isinstance(value, tuple):
        return [_redact_value(v) for v in value]
    return value


class ToolTraceEntry(BaseModel):
    """Per-tool telemetry captured during a single turn."""

    toolName: str
    status: Literal["succeeded", "failed", "denied", "skipped", "loop_blocked", "partial_fallback"]
    durationMs: int = 0
    replayed: bool = False
    hookBlocked: bool = False
    tier: str | None = None
    error: str | None = None


class TurnTrace(BaseModel):
    """Complete redacted execution trajectory for debugging, UI inspection, and CI evals."""

    traceId: str = Field(default_factory=lambda: f"tr_{uuid4().hex[:12]}")
    sessionId: str
    tripId: str = ""
    turnId: str = ""
    channel: Literal["text", "voice", "harness", "voice_fast"] = "text"
    revision: int = 0
    model: str = "catalog"
    fallbackUsed: bool = False
    tainted: bool = False
    resumedFromInterrupted: bool = False
    promptTokensEst: int = 0
    inputBudgetTokens: int = 0
    includedSections: list[str] = Field(default_factory=list)
    skippedSections: list[str] = Field(default_factory=list)
    steps: int = 0
    toolCalls: list[ToolTraceEntry] = Field(default_factory=list)
    loopDetections: list[str] = Field(default_factory=list)
    injectionFlags: list[str] = Field(default_factory=list)
    verificationPassed: bool = True
    verificationChecks: list[dict[str, Any]] = Field(default_factory=list)
    remediations: list[str] = Field(default_factory=list)
    outcome: Literal["completed", "awaiting_confirmation", "interrupted", "failed"] = "completed"
    durationMs: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)
    createdAt: str = Field(default_factory=_utc_now)

    def add_tool(
        self,
        *,
        tool_name: str,
        status: Literal[
            "succeeded", "failed", "denied", "skipped", "loop_blocked", "partial_fallback"
        ],
        duration_ms: int = 0,
        replayed: bool = False,
        hook_blocked: bool = False,
        tier: str | None = None,
        error: str | None = None,
    ) -> None:
        clean_err = redact_secrets(error[:240])[0] if error else None
        self.toolCalls.append(
            ToolTraceEntry(
                toolName=tool_name,
                status=status,
                durationMs=max(0, duration_ms),
                replayed=replayed,
                hookBlocked=hook_blocked,
                tier=tier,
                error=clean_err,
            )
        )

    def set_verification(self, checks: list[VerificationCheck], remediations: list[str]) -> None:
        self.verificationPassed = all(c.passed for c in checks)
        self.verificationChecks = [
            {
                "name": c.name,
                "passed": c.passed,
                "severity": c.severity,
                "detail": redact_secrets(c.detail[:200])[0],
            }
            for c in checks
        ]
        self.remediations = list(remediations)

    def to_summary(self) -> dict[str, Any]:
        return {
            "traceId": self.traceId,
            "turnId": self.turnId,
            "channel": self.channel,
            "revision": self.revision,
            "model": self.model,
            "fallbackUsed": self.fallbackUsed,
            "tainted": self.tainted,
            "resumedFromInterrupted": self.resumedFromInterrupted,
            "promptTokensEst": self.promptTokensEst,
            "inputBudgetTokens": self.inputBudgetTokens,
            "steps": self.steps,
            "toolCount": len(self.toolCalls),
            "tools": [
                {
                    "toolName": t.toolName,
                    "status": t.status,
                    "durationMs": t.durationMs,
                    "replayed": t.replayed,
                    "tier": t.tier,
                }
                for t in self.toolCalls
            ],
            "loopDetections": _redact_value(self.loopDetections),
            "injectionFlags": self.injectionFlags,
            "verificationPassed": self.verificationPassed,
            "remediations": self.remediations,
            "outcome": self.outcome,
            "durationMs": self.durationMs,
            "createdAt": self.createdAt,
            **({"metadata": _redact_value(self.metadata)} if self.metadata else {}),
        }


class TraceStore:
    """Thread-safe bounded in-memory ring buffer of redacted TurnTraces scoped by (owner, session)."""

    def __init__(self, *, max_sessions: int = 200, max_traces_per_session: int = 25) -> None:
        self._max_sessions = max(10, max_sessions)
        self._max_per_session = max(5, max_traces_per_session)
        self._buckets: OrderedDict[tuple[str, str], deque[TurnTrace]] = OrderedDict()
        self._lock = Lock()

    def record(self, owner: str, session_id: str, trace: TurnTrace) -> None:
        key = (owner, session_id)
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque(maxlen=self._max_per_session)
                self._buckets[key] = bucket
            self._buckets.move_to_end(key)
            bucket.append(trace)
            while len(self._buckets) > self._max_sessions:
                self._buckets.popitem(last=False)

    def recent(self, owner: str, session_id: str, *, limit: int = 10) -> list[dict[str, Any]]:
        key = (owner, session_id)
        with self._lock:
            bucket = self._buckets.get(key)
            if not bucket:
                return []
            items = list(bucket)[-max(1, limit) :]
            items.reverse()
            return [t.to_summary() for t in items]

    def clear_session(self, owner: str, session_id: str) -> None:
        with self._lock:
            self._buckets.pop((owner, session_id), None)


_DEFAULT_TRACE_STORE = TraceStore()


def get_default_trace_store() -> TraceStore:
    return _DEFAULT_TRACE_STORE
