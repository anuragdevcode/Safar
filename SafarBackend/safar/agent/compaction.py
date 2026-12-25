"""Token estimation, deduplication, and bounded supplementary conversation compaction.

Compacted summaries are strictly supplementary memory — authoritative trip,
user, goal, and progress state ALWAYS live in PostgreSQL/SQLite.
"""

import hashlib
import math
from dataclasses import dataclass
from typing import Any


def estimate_tokens(text: str) -> int:
    """Fast deterministic token estimator (~4 chars/token + small structural floor)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def estimate_messages_tokens(messages: list[dict[str, str]]) -> int:
    return sum(
        4 + estimate_tokens(m.get("role", "")) + estimate_tokens(m.get("content", ""))
        for m in messages
    )


def content_fingerprint(text: str) -> str:
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode()).hexdigest()[:16]


def deduplicate_texts(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        clean = item.strip()
        if not clean:
            continue
        fp = content_fingerprint(clean)
        if fp not in seen:
            seen.add(fp)
            out.append(clean)
    return out


def deduplicate_evidence(evidence: list[Any]) -> list[Any]:
    """Keep only the highest-revision non-stale record per logical evidence content."""
    best: dict[str, Any] = {}
    for item in evidence:
        stale = (
            item.get("stale", False) if isinstance(item, dict) else getattr(item, "stale", False)
        )
        if stale:
            continue
        tool = item.get("toolName", "") if isinstance(item, dict) else getattr(item, "toolName", "")
        summary = (
            item.get("summary", "") if isinstance(item, dict) else getattr(item, "summary", "")
        )
        rev = item.get("revision", 0) if isinstance(item, dict) else getattr(item, "revision", 0)
        key = f"{tool}:{content_fingerprint(summary)}"
        existing = best.get(key)
        existing_rev = (
            (
                existing.get("revision", 0)
                if isinstance(existing, dict)
                else getattr(existing, "revision", 0)
            )
            if existing is not None
            else -1
        )
        if existing is None or rev >= existing_rev:
            best[key] = item
    return sorted(
        best.values(),
        key=lambda x: x.get("revision", 0) if isinstance(x, dict) else getattr(x, "revision", 0),
        reverse=True,
    )


def trim_to_token_budget(text: str, max_tokens: int) -> str:
    if max_tokens <= 0:
        return ""
    if estimate_tokens(text) <= max_tokens:
        return text
    char_limit = max(12, max_tokens * 4 - 16)
    return text[:char_limit].rstrip() + "…"


@dataclass(frozen=True)
class CompactionResult:
    recent: list[dict[str, str]]
    summary: str
    dropped_count: int
    token_estimate: int


def compact_conversation(
    messages: list[dict[str, str]],
    *,
    max_tokens: int = 1200,
    keep_recent: int = 6,
    max_summary_tokens: int = 240,
) -> CompactionResult:
    """Keep recent turns verbatim and compact older turns into a supplementary summary."""
    normalized = [
        {
            "role": str(m.get("role") or "user"),
            "text": str(m.get("text") if "text" in m else m.get("content") or "").strip(),
        }
        for m in messages
        if str(m.get("text") if "text" in m else m.get("content") or "").strip()
    ]
    if not normalized:
        return CompactionResult(recent=[], summary="", dropped_count=0, token_estimate=0)

    total = sum(estimate_tokens(m["text"]) + 4 for m in normalized)
    if total <= max_tokens and len(normalized) <= keep_recent:
        return CompactionResult(
            recent=normalized, summary="", dropped_count=0, token_estimate=total
        )

    tail = normalized[-keep_recent:] if keep_recent > 0 else []
    older = normalized[:-keep_recent] if keep_recent > 0 else normalized
    # Shrink tail if individual recent messages are very long.
    while len(tail) > 1 and sum(estimate_tokens(m["text"]) + 4 for m in tail) > max_tokens:
        older.append(tail.pop(0))

    # Build a deterministic bounded supplementary summary from older turns.
    summary = ""
    if older:
        snippets = deduplicate_texts(
            [f"{m['role']}: {trim_to_token_budget(m['text'], 30)}" for m in older[-10:]]
        )
        raw_summary = (
            "Supplementary earlier dialogue summary (non-authoritative; DB state wins):\n"
            + "\n".join(f"- {s}" for s in snippets)
        )
        summary = trim_to_token_budget(
            raw_summary, min(max_summary_tokens, max(60, max_tokens // 3))
        )

    # Ensure recent messages + summary fit inside max_tokens.
    tail_budget = max(0, max_tokens - estimate_tokens(summary))
    trimmed_tail: list[dict[str, str]] = []
    used = 0
    for msg in reversed(tail):
        cost = estimate_tokens(msg["text"]) + 4
        if used + cost > tail_budget and trimmed_tail:
            break
        piece = trim_to_token_budget(msg["text"], max(20, tail_budget - used - 4))
        trimmed_tail.append({"role": msg["role"], "text": piece})
        used += estimate_tokens(piece) + 4
    trimmed_tail.reverse()

    est = estimate_tokens(summary) + sum(estimate_tokens(m["text"]) + 4 for m in trimmed_tail)
    return CompactionResult(
        recent=trimmed_tail,
        summary=summary,
        dropped_count=len(older) + (len(tail) - len(trimmed_tail)),
        token_estimate=est,
    )
