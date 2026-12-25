"""Supplementary-only memory manager backed by ``agent_memories``.

CRITICAL: Summaries and notes stored here are NEVER authoritative.
If a memory conflicts with validated database state (``AuthoritativeState``),
authoritative state always takes precedence and deleting memories never
affects trips, goals, confirmed decisions, or progress.
"""

import re
from typing import Any
from uuid import uuid4

from .compaction import compact_conversation
from .providers import known_destinations
from .schemas import AuthoritativeState, MemoryEntry

_INR_RE = re.compile(r"(?:₹|rs\.?|inr)\s*([\d,]+)", re.IGNORECASE)
_DAYS_RE = re.compile(r"\b(\d{1,2})\s*days?\b", re.IGNORECASE)


class MemoryManager:
    """Reads, compacts, reconciles, and deletes supplementary conversation memories."""

    def __init__(self, db: Any) -> None:
        self._db = db

    async def save_summary(
        self, owner: str, trip_id: str, content: str, *, revision: int, kind: str = "summary"
    ) -> MemoryEntry:
        clean = content.strip()[:2000]
        memory_id = f"mem_{uuid4().hex[:12]}"
        entry = MemoryEntry(
            memoryId=memory_id,
            owner=owner,
            tripId=trip_id,
            kind=kind if kind in ("summary", "preference_hint", "note") else "summary",  # type: ignore[arg-type]
            content=clean,
            revision=revision,
        )
        await self._db.save_memory(memory_id, owner, trip_id, entry.kind, clean, revision)
        return entry

    async def list_memories(self, owner: str, trip_id: str, *, limit: int = 8) -> list[MemoryEntry]:
        rows = await self._db.list_memories(owner, trip_id, limit=limit)
        return [MemoryEntry.model_validate(r) for r in rows]

    async def compact_and_store(
        self,
        owner: str,
        trip_id: str,
        messages: list[dict[str, str]],
        *,
        revision: int,
        keep_recent: int = 6,
    ) -> MemoryEntry | None:
        result = compact_conversation(messages, keep_recent=keep_recent)
        if not result.summary:
            return None
        return await self.save_summary(owner, trip_id, result.summary, revision=revision)

    @staticmethod
    def reconcile_with_authoritative(
        memories: list[MemoryEntry], state: AuthoritativeState
    ) -> tuple[list[str], list[str]]:
        """Tag supplementary memories and flag contradictions against authoritative state.

        Returns ``(accepted_notes, conflict_warnings)``. Authoritative state is never mutated.
        """
        notes: list[str] = []
        conflicts: list[str] = []
        decisions_text = " ".join(state.goal.confirmedDecisions).lower()

        auth_budget_match = _INR_RE.search(decisions_text) or re.search(
            r"budget_per_person=inr\s*(\d+)", decisions_text
        )
        auth_days_match = re.search(r"days=(\d+)", decisions_text)
        auth_dest_match = re.search(r"destination=([a-z0-9_-]+)", decisions_text)

        for mem in memories:
            text = mem.content
            flagged = False
            if auth_budget_match:
                auth_budget = int(auth_budget_match.group(1).replace(",", ""))
                for m in _INR_RE.finditer(text):
                    mem_budget = int(m.group(1).replace(",", ""))
                    if mem_budget != auth_budget and 500 <= mem_budget <= 500_000:
                        conflicts.append(
                            f"Memory {mem.memoryId} cites INR {mem_budget:,}, overridden by authoritative INR {auth_budget:,}."
                        )
                        flagged = True
                        break
            if auth_days_match:
                auth_days = int(auth_days_match.group(1))
                for m in _DAYS_RE.finditer(text):
                    mem_days = int(m.group(1))
                    if mem_days != auth_days:
                        conflicts.append(
                            f"Memory {mem.memoryId} cites {mem_days} days, overridden by authoritative {auth_days} days."
                        )
                        flagged = True
                        break
            if auth_dest_match:
                dest = auth_dest_match.group(1)
                low = text.lower()
                # Check all registered catalog + dynamically resolved destinations.
                rivals: dict[str, str] = {}
                for dest_id, info in known_destinations().items():
                    rivals[dest_id.lower()] = dest_id
                    name = str(info.get("name") or "").lower().strip()
                    if name:
                        rivals[name] = dest_id
                rivals.setdefault("tokyo", "japan")
                for token, rival_id in rivals.items():
                    if len(token) < 3 or rival_id == dest:
                        continue
                    if dest == "japan" and token == "tokyo":
                        continue
                    if re.search(rf"\b{re.escape(token)}\b", low):
                        conflicts.append(
                            f"Memory {mem.memoryId} mentions {token}, overridden by authoritative destination {dest}."
                        )
                        flagged = True
                        break
            prefix = "[supplementary·conflicted] " if flagged else "[supplementary] "
            notes.append(f"{prefix}{text[:360]}")
        return notes, conflicts

    async def delete_summaries(self, owner: str, trip_id: str) -> int:
        """Delete supplementary summaries without touching any authoritative trip/goal/progress table."""
        return await self._db.delete_trip_memories(owner, trip_id)
