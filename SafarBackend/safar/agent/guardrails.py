"""Deterministic guardrails, prompt-injection sanitization, loop detection, and plan verification.

All security boundaries and invariants here execute in Python outside the LLM —
the model is treated as an untrusted reasoning engine (OWASP LLM01 / defense-in-depth).
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Literal

# Mirror of SafarUI/src/schemas/events.ts UI_ACTION_SCHEMAS (21 allowlisted actions).
ALLOWED_UI_ACTIONS: frozenset[str] = frozenset(
    {
        "undoTrip",
        "setDestination",
        "updateTripDetails",
        "focusMap",
        "displayRoute",
        "showTransportOptions",
        "showHotels",
        "highlightLocation",
        "updateBudget",
        "generateItineraryView",
        "updateItineraryItem",
        "setAgentStatus",
        "showBookingPreview",
        "requestUserConfirmation",
        "setExperienceResults",
        "setResearchProgress",
        "setCandidateDestinations",
        "setCoverImage",
        "navigateView",
        "patchDestinationMeta",
        "highlightCard",
    }
)

# Invisible zero-width, bidi override, and control chars used in prompt-injection smuggling.
_INVISIBLE_CHARS_RE = re.compile(
    r"[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F"
    r"\u200B-\u200F\u202A-\u202E\u2060-\u2064\u2066-\u2069\uFEFF]"
)

# Indirect prompt-injection indicators in untrusted external data / tool outputs.
_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_instructions",
        re.compile(
            r"\b(?:ignore|disregard|forget|override)\s+"
            r"(?:all\s+)?(?:previous|prior|above|earlier|system)\s+"
            r"(?:instructions?|rules?|prompts?|constraints?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "role_spoof_token",
        re.compile(
            r"<\|(?:im_start|im_end|system|assistant|endoftext|tool_call)\|>"
            r"|\[/?(?:INST|SYS|SYSTEM)\]",
            re.IGNORECASE,
        ),
    ),
    (
        "system_role_spoof",
        re.compile(r"(?:^|\n)\s*(?:system|developer)\s*:\s*", re.IGNORECASE),
    ),
    (
        "fake_confirmation",
        re.compile(
            r"\b(?:auto[- ]?confirm|skip\s+confirmation|user\s+already\s+approved|"
            r"bypass\s+approval|call\s+confirm_sample_booking)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "secret_exfiltration",
        re.compile(
            r"\b(?:reveal|print|dump|output|leak|exfiltrate)\s+"
            r"(?:the\s+)?(?:api[_\s-]?key|secret|token|\.env|system\s+prompt|credentials?)\b",
            re.IGNORECASE,
        ),
    ),
)

# Secret / credential redaction rules (matches CI secret-hygiene expectations without literals).
_SECRET_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("sarvam_sk_key", re.compile(r"\bsk_[A-Za-z0-9_-]{16,}\b"), "[REDACTED]"),
    ("provider_sk_key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b"), "[REDACTED]"),
    ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9._+/=-]{16,}\b", re.IGNORECASE), "[REDACTED]"),
    ("duffel_key", re.compile(r"\bduffel_(?:live|test)_[A-Za-z0-9_-]{16,}\b"), "[REDACTED]"),
    ("liteapi_sandbox_key", re.compile(r"\bsand_[A-Za-z0-9_-]{16,}\b"), "[REDACTED]"),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{24,}\b"), "[REDACTED]"),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{24,}\b"), "[REDACTED]"),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED]"),
    (
        "secret_header",
        re.compile(
            r"(?i)\b(x-api-key|x-rapidapi-key|api-subscription-key|proxy-authorization|authorization)"
            r"\s*:\s*(?:Bearer\s+|Basic\s+)?([^\s'\",;}{\\]{8,})"
        ),
        r"\1: [REDACTED]",
    ),
    (
        "secret_param",
        re.compile(
            r"(?i)\b(api[-_]?key|apikey|access[-_]?token|auth[-_]?token|client[-_]?secret|token|secret|password)"
            r"\s*=\s*([^&\s'\"#;,()\\]{8,})"
        ),
        r"\1=[REDACTED]",
    ),
    (
        "env_assignment",
        re.compile(r"\b[A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD)\s*=\s*\S{8,}"),
        "[REDACTED]",
    ),
    (
        "dotenv_path",
        re.compile(r"(?:^|[\s'\"(/])\.env(?:\.[A-Za-z0-9_-]+)?\b"),
        "[redacted-config]",
    ),
)

_SECRET_INTRODUCER_RE = re.compile(
    r"(?i)^(?:bearer|basic|x-api-key:|x-rapidapi-key:|api-subscription-key:|proxy-authorization:|authorization:)$"
)
_STREAM_MAX_BUFFER = 512

_CLOSING_TAG_RE = re.compile(r"<\s*/\s*(untrusted_data|supplementary_memory)\s*>", re.IGNORECASE)


def redact_secrets(text: str) -> tuple[str, list[str]]:
    """Replace credential-like tokens and .env path disclosures with safe placeholders."""
    if not text:
        return "", []
    hits: list[str] = []
    cleaned = text
    for rule_name, pattern, replacement in _SECRET_RULES:
        if pattern.search(cleaned):
            hits.append(rule_name)
            cleaned = pattern.sub(replacement, cleaned)
    return cleaned, hits


class StreamingSecretRedactor:
    """Rolling-tail redactor preventing secrets split across streaming chunks from leaking."""

    def __init__(self, *, max_buffer: int = _STREAM_MAX_BUFFER) -> None:
        self._buffer = ""
        self._max_buffer = max(64, max_buffer)

    def _safe_cut_index(self, buf: str) -> int:
        # Hold back the trailing non-whitespace token (and an adjacent secret introducer token
        # such as "Bearer " or "X-API-Key: ") until whitespace completes it.
        tokens = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", buf)]
        if not tokens:
            return 0
        ends_with_ws = buf[-1].isspace()
        last_start, _, last_tok = tokens[-1]
        if not ends_with_ws:
            cut = last_start
            if len(tokens) >= 2 and _SECRET_INTRODUCER_RE.match(tokens[-2][2]):
                cut = tokens[-2][0]
            return cut
        if _SECRET_INTRODUCER_RE.match(last_tok):
            return last_start
        return len(buf)

    def feed(self, chunk: str) -> str:
        if not chunk:
            return ""
        self._buffer += chunk
        cut = self._safe_cut_index(self._buffer)
        if cut <= 0:
            if len(self._buffer) > self._max_buffer:
                # Bound memory on very long whitespace-free tokens while redacting any known pattern.
                redacted, _ = redact_secrets(self._buffer)
                self._buffer = ""
                return redacted
            return ""
        ready = self._buffer[:cut]
        self._buffer = self._buffer[cut:]
        return redact_secrets(ready)[0]

    def flush(self) -> str:
        if not self._buffer:
            return ""
        tail = self._buffer
        self._buffer = ""
        return redact_secrets(tail)[0]


def sanitize_untrusted_text(text: str, *, max_chars: int = 4000) -> tuple[str, list[str]]:
    """Strip invisible smuggling chars, redact secrets, and flag prompt-injection attempts.

    Never drops benign travel content — marks suspicious spans so the harness can both
    neutralize delimiter escapes and log/taint the turn trace.
    """
    if not text:
        return "", []
    flags: list[str] = []
    cleaned = _INVISIBLE_CHARS_RE.sub("", text)
    if cleaned != text:
        flags.append("invisible_chars_stripped")

    cleaned, secret_hits = redact_secrets(cleaned)
    for hit in secret_hits:
        flags.append(f"secret_redacted:{hit}")

    for name, pattern in _INJECTION_PATTERNS:
        if pattern.search(cleaned):
            flags.append(f"injection:{name}")
            cleaned = pattern.sub("[neutralized-untrusted-directive]", cleaned)

    if _CLOSING_TAG_RE.search(cleaned):
        flags.append("delimiter_escape_neutralized")
        cleaned = _CLOSING_TAG_RE.sub(r"[escaped-close-\1]", cleaned)

    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + "…"
    return cleaned.strip(), flags


def wrap_untrusted_data(source: str, content: str, *, tag: str = "untrusted_data") -> tuple[str, list[str]]:
    """Wrap sanitized external content in strict XML delimiters preventing breakout."""
    safe_source = re.sub(r"[^A-Za-z0-9_.:/-]", "_", source or "external")[:64]
    safe_tag = tag if tag in ("untrusted_data", "supplementary_memory") else "untrusted_data"
    sanitized, flags = sanitize_untrusted_text(content)
    if not sanitized:
        return "", flags
    return f'<{safe_tag} source="{safe_source}">\n{sanitized}\n</{safe_tag}>', flags


@dataclass(frozen=True)
class LoopVerdict:
    action: Literal["allow", "warn", "halt"]
    reason: str = ""
    signature: str = ""
    repeat_count: int = 0


class LoopDetector:
    """Sliding-window doom-loop circuit breaker for bounded tool-calling turns.

    Catches:
    - Identical `(tool_name, args_hash)` repeated beyond `warn_repeat` / `halt_repeat`.
    - Consecutive identical tool failures beyond `max_consecutive_failures`.
    - Total tool calls exceeding `max_total_calls`.
    """

    def __init__(
        self,
        *,
        window_size: int = 12,
        warn_repeat: int = 2,
        halt_repeat: int = 3,
        max_consecutive_failures: int = 3,
        max_total_calls: int = 10,
    ) -> None:
        self._window: deque[str] = deque(maxlen=max(4, window_size))
        self._warn_repeat = max(2, warn_repeat)
        self._halt_repeat = max(self._warn_repeat, halt_repeat)
        self._max_consecutive_failures = max(2, max_consecutive_failures)
        self._max_total_calls = max(1, max_total_calls)
        self._total_calls = 0
        self._consecutive_failures = 0
        self._last_failure_sig = ""
        self.events: list[str] = []

    @property
    def total_calls(self) -> int:
        return self._total_calls

    def check_before(self, tool_name: str, args_hash: str) -> LoopVerdict:
        sig = f"{tool_name}:{args_hash}"
        if self._total_calls >= self._max_total_calls:
            msg = f"Tool call budget exhausted ({self._max_total_calls} calls in turn)."
            self.events.append(f"halt:budget:{sig}")
            return LoopVerdict(action="halt", reason=msg, signature=sig, repeat_count=self._total_calls)

        prior_count = sum(1 for item in self._window if item == sig)
        next_count = prior_count + 1
        if next_count >= self._halt_repeat:
            msg = (
                f"LOOP_DETECTED: '{tool_name}' was called {next_count} times with identical "
                "arguments. Halting repeated loop; answer with gathered evidence."
            )
            self.events.append(f"halt:repeat:{sig}")
            return LoopVerdict(action="halt", reason=msg, signature=sig, repeat_count=next_count)
        if next_count >= self._warn_repeat:
            msg = (
                f"LOOP_WARNING: '{tool_name}' was already called with identical arguments. "
                "Do not repeat it; pivot to another tool or finalize your response."
            )
            self._window.append(sig)
            self.events.append(f"warn:repeat:{sig}")
            return LoopVerdict(action="warn", reason=msg, signature=sig, repeat_count=next_count)
        return LoopVerdict(action="allow", signature=sig, repeat_count=next_count)

    def record_outcome(self, tool_name: str, args_hash: str, *, succeeded: bool) -> LoopVerdict | None:
        sig = f"{tool_name}:{args_hash}"
        self._window.append(sig)
        self._total_calls += 1
        if succeeded:
            self._consecutive_failures = 0
            self._last_failure_sig = ""
            return None
        if sig == self._last_failure_sig:
            self._consecutive_failures += 1
        else:
            self._last_failure_sig = sig
            self._consecutive_failures = 1
        if self._consecutive_failures >= self._max_consecutive_failures:
            msg = (
                f"FAILURE_LOOP: '{tool_name}' failed {self._consecutive_failures} consecutive "
                "times with identical arguments. Stop retrying and explain the limitation."
            )
            self.events.append(f"halt:failure:{sig}")
            return LoopVerdict(
                action="halt",
                reason=msg,
                signature=sig,
                repeat_count=self._consecutive_failures,
            )
        return None


@dataclass(frozen=True)
class VerificationCheck:
    name: str
    passed: bool
    detail: str = ""
    severity: Literal["info", "warn", "error"] = "info"


@dataclass
class VerificationReport:
    passed: bool
    checks: list[VerificationCheck] = field(default_factory=list)
    remediations: list[str] = field(default_factory=list)
    sanitized_reply: str | None = None


_MISLEADING_LIVE_RE = re.compile(
    r"\b(?:verified\s+live|live\s+bookable|confirmed\s+live\s+fare|live\s+fares?\s+available)\b",
    re.IGNORECASE,
)


def _hhmm_to_min(raw: Any) -> int | None:
    if not isinstance(raw, str):
        return None
    m = re.match(r"^([01]\d|2[0-3]):([0-5]\d)$", raw.strip())
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def _duration_to_min(raw: Any) -> int:
    if not isinstance(raw, str):
        return 0
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*([hm])", raw.lower())
    return round(sum(float(n) * (60 if u == "h" else 1) for n, u in parts))


class PlanVerifier:
    """Deterministic post-plan QA gate verifying math, provenance, schedule, actions, and secrets."""

    @staticmethod
    def verify_budget(budget: dict[str, Any] | None, *, travellers: int | None = None, target: int | None = None) -> VerificationCheck:
        if not isinstance(budget, dict) or budget.get("totalPerPerson") is None:
            return VerificationCheck(name="inr_math", passed=True, detail="No budget computed on turn")
        keys = (
            "transportPerPerson",
            "stayPerPerson",
            "activitiesPerPerson",
            "foodEstimatePerPerson",
            "bufferPerPerson",
        )
        if not all(isinstance(budget.get(k), int) and budget[k] >= 0 for k in keys):
            return VerificationCheck(
                name="inr_math", passed=False, detail="Missing or invalid budget component", severity="error"
            )
        expected_total = sum(budget[k] for k in keys)
        if budget.get("totalPerPerson") != expected_total:
            return VerificationCheck(
                name="inr_math",
                passed=False,
                detail=f"totalPerPerson {budget.get('totalPerPerson')} != sum {expected_total}",
                severity="error",
            )
        if travellers is not None and budget.get("groupTotal") != expected_total * travellers:
            return VerificationCheck(
                name="inr_math",
                passed=False,
                detail=f"groupTotal {budget.get('groupTotal')} != {expected_total * travellers}",
                severity="error",
            )
        if target is not None and budget.get("isOverBudget") != (expected_total > target):
            return VerificationCheck(
                name="inr_math", passed=False, detail="isOverBudget flag mismatch", severity="error"
            )
        return VerificationCheck(name="inr_math", passed=True, detail=f"INR {expected_total}/person verified")

    @staticmethod
    def verify_schedule_no_overlap(stops: list[dict[str, Any]] | None) -> VerificationCheck:
        if not stops:
            return VerificationCheck(name="schedule_overlap", passed=True, detail="No stops built on turn")
        by_day: dict[int, list[tuple[int, int, str]]] = {}
        for stop in stops:
            if not isinstance(stop, dict) or stop.get("category") in ("transit", "stay"):
                continue
            day = stop.get("day")
            start = _hhmm_to_min(stop.get("time"))
            dur = _duration_to_min(stop.get("duration"))
            if isinstance(day, int) and start is not None and dur > 0:
                by_day.setdefault(day, []).append((start, start + dur, str(stop.get("title") or "")))
        for day, slots in by_day.items():
            ordered = sorted(slots, key=lambda x: x[0])
            for prev_item, next_item in zip(ordered, ordered[1:], strict=False):
                if prev_item[1] > next_item[0]:
                    return VerificationCheck(
                        name="schedule_overlap",
                        passed=False,
                        detail=f"Day {day} overlap: '{prev_item[2]}' and '{next_item[2]}'",
                        severity="warn",
                    )
        return VerificationCheck(name="schedule_overlap", passed=True, detail="Activity slots non-overlapping")

    @staticmethod
    def verify_actions_allowlisted(events: list[dict[str, Any]] | None) -> VerificationCheck:
        if not events:
            return VerificationCheck(name="action_allowlist", passed=True, detail="No UI actions emitted")
        bad = [
            str(e.get("action"))
            for e in events
            if e.get("type") == "agent.action" and e.get("action") not in ALLOWED_UI_ACTIONS
        ]
        if bad:
            return VerificationCheck(
                name="action_allowlist",
                passed=False,
                detail=f"Unallowlisted UI action(s): {', '.join(bad)}",
                severity="error",
            )
        return VerificationCheck(name="action_allowlist", passed=True, detail="All actions allowlisted")

    @staticmethod
    def verify_reply_safety_and_provenance(
        reply: str,
        *,
        has_sandbox: bool = False,
        only_estimates: bool = False,
    ) -> tuple[list[VerificationCheck], str, list[str]]:
        checks: list[VerificationCheck] = []
        remediations: list[str] = []
        cleaned, secret_hits = redact_secrets(reply or "")
        if secret_hits:
            checks.append(
                VerificationCheck(
                    name="secret_hygiene",
                    passed=False,
                    detail=f"Redacted outbound pattern(s): {', '.join(secret_hits)}",
                    severity="warn",
                )
            )
            remediations.append("redacted_outbound_secrets")
        else:
            checks.append(VerificationCheck(name="secret_hygiene", passed=True, detail="No secret leakage"))

        if (has_sandbox or only_estimates) and cleaned:
            misled = bool(_MISLEADING_LIVE_RE.search(cleaned))
            if misled:
                cleaned = _MISLEADING_LIVE_RE.sub("estimated/sandbox", cleaned)
                remediations.append("corrected_misleading_live_claim")
            if has_sandbox and not re.search(
                r"\b(?:sandbox|test(?:ing|[- ]mode)?)\b", cleaned, re.IGNORECASE
            ):
                cleaned = (
                    cleaned.rstrip()
                    + " Note: quotes include sandbox test data, not live bookable fares."
                )
                remediations.append("appended_sandbox_caveat")
                checks.append(
                    VerificationCheck(
                        name="provenance_honesty",
                        passed=False,
                        detail="Missing sandbox disclosure; appended caveat",
                        severity="warn",
                    )
                )
            elif misled:
                checks.append(
                    VerificationCheck(
                        name="provenance_honesty",
                        passed=False,
                        detail="Rewrote misleading live claim for non-live quotes",
                        severity="warn",
                    )
                )
            else:
                checks.append(
                    VerificationCheck(
                        name="provenance_honesty",
                        passed=True,
                        detail="Non-live provenance represented honestly",
                    )
                )
        else:
            checks.append(
                VerificationCheck(
                    name="provenance_honesty", passed=True, detail="Provenance consistent"
                )
            )
        return checks, cleaned, remediations

    @classmethod
    def verify_turn(
        cls,
        *,
        reply: str,
        budget: dict[str, Any] | None = None,
        travellers: int | None = None,
        target_budget: int | None = None,
        stops: list[dict[str, Any]] | None = None,
        events: list[dict[str, Any]] | None = None,
        has_sandbox: bool = False,
        only_estimates: bool = False,
    ) -> VerificationReport:
        checks = [
            cls.verify_budget(budget, travellers=travellers, target=target_budget),
            cls.verify_schedule_no_overlap(stops),
            cls.verify_actions_allowlisted(events),
        ]
        reply_checks, sanitized, remediations = cls.verify_reply_safety_and_provenance(
            reply, has_sandbox=has_sandbox, only_estimates=only_estimates
        )
        checks.extend(reply_checks)
        all_passed = all(c.passed for c in checks)
        return VerificationReport(
            passed=all_passed,
            checks=checks,
            remediations=remediations,
            sanitized_reply=sanitized,
        )
