"""Script-aware token estimation, tool output pruning, deduplication, and compaction.

Compacted summaries are strictly supplementary memory — authoritative trip,
user, goal, and progress state ALWAYS live in PostgreSQL/SQLite.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from typing import Any

# Indic script blocks (Devanagari, Bengali, Gurmukhi, Gujarati, Odia, Tamil, Telugu, Kannada, Malayalam)
# tokenize ~2-3x denser per character than English ASCII.
_INDIC_CHAR_RE = re.compile(r"[\u0900-\u0DFF]")
_PINNED_SIGNAL_RE = re.compile(
    r"(?:₹|rs\.?|inr)\s*[\d,]+|\b20\d\d-\d\d-\d\d\b|\b\d{1,2}\s*(?:days?|din|friends?|people|travell?ers)\b"
    r"|\b(?:vegetarian|vegan|jain|gluten[- ]free|wheelchair|step[- ]free)\b",
    re.IGNORECASE,
)


def estimate_tokens(text: str) -> int:
    """Script-aware deterministic token estimator for English + all 10 Indian scripts."""
    if not text:
        return 0
    indic_count = len(_INDIC_CHAR_RE.findall(text))
    other_non_ascii = 0
    ascii_count = 0
    for ch in text:
        code = ord(ch)
        if code < 128:
            ascii_count += 1
        elif not (0x0900 <= code <= 0x0DFF):
            other_non_ascii += 1
    est = (ascii_count / 4.0) + (indic_count / 1.7) + (other_non_ascii / 2.0)
    return max(1, math.ceil(est))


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
    """Trim text cleanly to fit within `max_tokens` even for dense Indic scripts."""
    if max_tokens <= 0 or not text:
        return ""
    if estimate_tokens(text) <= max_tokens:
        return text
    # Binary-search the longest prefix whose script-aware token estimate fits (+1 ellipsis token).
    target = max(1, max_tokens - 1)
    lo, hi = 0, len(text)
    best = 0
    while lo <= hi:
        mid = (lo + hi) // 2
        if estimate_tokens(text[:mid]) <= target:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
    if best <= 0:
        return "…"
    clipped = text[:best].rstrip()
    return (clipped + "…") if clipped else "…"


def _item_prov_tag(item: dict[str, Any]) -> str:
    prov = item.get("provenance") if isinstance(item.get("provenance"), dict) else {}
    if prov.get("isSandbox"):
        return "sandbox"
    return str(prov.get("status") or item.get("confidence") or "estimate")


def prune_tool_output(
    tool_name: str,
    payload: dict[str, Any],
    *,
    max_tokens: int = 220,
) -> tuple[str, dict[str, Any]]:
    """Extract high-signal facts from a tool payload into a compact summary and facts dict.

    Prevents both blind discarding (returning only source label) and raw 10 KB context bloat.
    """
    if not isinstance(payload, dict):
        return str(tool_name), {}
    src = str(payload.get("source") or tool_name)[:120]
    facts: dict[str, Any] = {"source": src}
    lines: list[str] = [f"source={src}"]

    if payload.get("isSandbox"):
        facts["isSandbox"] = True
        lines.append("provenance=sandbox (non-bookable test data)")
    elif payload.get("livePriced"):
        facts["livePriced"] = True
        lines.append("provenance=live")

    if tool_name == "get_weather" and isinstance(payload.get("weather"), dict):
        w = payload["weather"]
        lo, hi = w.get("tempLow"), w.get("tempHigh")
        label = str(w.get("monthLabel") or "")[:60]
        facts.update({"monthLabel": label, "tempLow": lo, "tempHigh": hi})
        lines.append(f"weather={label}: {lo}-{hi}C")
    elif tool_name == "calculate_route":
        km, mins = payload.get("km"), payload.get("minutes")
        pts = payload.get("points") or []
        facts.update({"pointCount": len(pts), "km": km, "minutes": mins})
        if km is not None:
            lines.append(f"route=~{km} km, {mins} min ({len(pts)} pts)")
        else:
            lines.append(f"corridor={len(pts)} pts")
    elif tool_name == "search_places" and isinstance(payload.get("places"), list):
        places = [
            f"{p.get('name')} (~INR {p.get('typicalWeekendBudget')})"
            for p in payload["places"][:5]
            if isinstance(p, dict)
        ]
        facts["count"] = len(payload["places"])
        facts["places"] = [p.get("id") for p in payload["places"][:5] if isinstance(p, dict)]
        lines.append("places=" + "; ".join(places))
    elif isinstance(payload.get("options"), list):
        opts = [o for o in payload["options"] if isinstance(o, dict)]
        facts["count"] = len(opts)
        snippets = []
        for o in opts[:4]:
            if o.get("available") is False:
                snippets.append(f"{o.get('mode')}: unavailable")
            else:
                snippets.append(
                    f"{o.get('mode')}/{o.get('label', '')[:28]}: INR {o.get('costPerPersonRoundTrip')} "
                    f"({o.get('duration', '?')}, {_item_prov_tag(o)})"
                )
        facts["topOptions"] = snippets
        if snippets:
            lines.append("options=" + "; ".join(snippets))
    elif isinstance(payload.get("hotels"), list):
        hotels = [h for h in payload["hotels"] if isinstance(h, dict)]
        facts["count"] = len(hotels)
        snippets = [
            f"{h.get('name', '')[:30]} ({h.get('style')}): INR {h.get('costPerPersonPerNight')}/night "
            f"({_item_prov_tag(h)})"
            for h in hotels[:4]
        ]
        facts["topHotels"] = snippets
        if snippets:
            lines.append("stays=" + "; ".join(snippets))
    elif isinstance(payload.get("activities"), list):
        acts = [a for a in payload["activities"] if isinstance(a, dict)]
        facts["count"] = len(acts)
        titles = [f"{a.get('title', '')[:32]} ({a.get('category')})" for a in acts[:6]]
        facts["topActivities"] = titles
        if titles:
            lines.append("activities=" + "; ".join(titles))
    elif tool_name == "resolve_destination" and isinstance(payload.get("destination"), dict):
        d = payload["destination"]
        facts.update(
            {
                "destinationId": d.get("id"),
                "name": d.get("name"),
                "country": d.get("country"),
                "isDynamic": bool(payload.get("isDynamic")),
            }
        )
        lines.append(
            f"destination={d.get('name')} ({d.get('country')}, id={d.get('id')}, dynamic={bool(payload.get('isDynamic'))})"
        )
    elif tool_name == "estimate_budget" and payload.get("totalPerPerson") is not None:
        facts.update(
            {
                "totalPerPerson": payload.get("totalPerPerson"),
                "groupTotal": payload.get("groupTotal"),
                "isOverBudget": payload.get("isOverBudget"),
            }
        )
        lines.append(
            f"budget=INR {payload.get('totalPerPerson')}/person, group INR {payload.get('groupTotal')}, "
            f"over={payload.get('isOverBudget')}"
        )
    elif tool_name == "list_service_pool" and isinstance(payload.get("capabilities"), dict):
        caps = [
            f"{k}={v.get('best')}({v.get('bestTier')})"
            for k, v in list(payload["capabilities"].items())[:8]
            if isinstance(v, dict)
        ]
        facts["capabilities"] = caps
        lines.append("pool=" + ", ".join(caps))
    elif tool_name == "suggest_playlist":
        facts["theme"] = payload.get("theme")
        lines.append(f"playlist={payload.get('theme')} ({payload.get('duration')})")
    else:
        raw = json.dumps(payload, ensure_ascii=False, default=str)
        if len(raw) > 280:
            raw = raw[:280] + "…"
        lines.append(raw)

    summary = trim_to_token_budget(" | ".join(lines), max_tokens)
    return summary, facts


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

    # Build a deterministic bounded supplementary summary from older turns + pinned constraints.
    summary = ""
    if older:
        pinned_hits = deduplicate_texts(
            [m.group(0) for turn in older for m in _PINNED_SIGNAL_RE.finditer(turn["text"])]
        )[:6]
        snippets = deduplicate_texts(
            [f"{m['role']}: {trim_to_token_budget(m['text'], 30)}" for m in older[-10:]]
        )
        header = "Supplementary earlier dialogue summary (non-authoritative; DB state wins):"
        if pinned_hits:
            header += "\n- Mentioned constraints/dates: " + ", ".join(pinned_hits)
        raw_summary = header + "\n" + "\n".join(f"- {s}" for s in snippets)
        summary = trim_to_token_budget(
            raw_summary, min(max_summary_tokens, max(16, max_tokens // 3))
        )

    # Ensure recent messages + summary fit inside max_tokens.
    tail_budget = max(0, max_tokens - estimate_tokens(summary))
    trimmed_tail: list[dict[str, str]] = []
    used = 0
    for msg in reversed(tail):
        cost = estimate_tokens(msg["text"]) + 4
        if used + cost > tail_budget and trimmed_tail:
            break
        remaining_for_piece = tail_budget - used - 4
        if remaining_for_piece <= 0:
            if trimmed_tail:
                break
            piece = ""
        else:
            piece = trim_to_token_budget(msg["text"], remaining_for_piece)
        if piece:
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
