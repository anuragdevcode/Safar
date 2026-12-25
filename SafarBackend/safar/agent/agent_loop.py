"""Bounded 12-step agent execution harness integrating state, context, tools, and memory.

Lifecycle:
 1. Receive user input.
 2. Identify user, session, trip, and active task.
 3. Retrieve authoritative state from PostgreSQL/SQLite.
 4. Construct selective token-budgeted context.
 5. Invoke replaceable LLMProvider (Sarvam 105B by default).
 6. Interpret structured output and requested tool calls.
 7. Validate permissions and arguments via ToolRegistry.
 8. Execute authorized tools (bounded loop, timeouts, retries, idempotency).
 9. Validate results, reject stale revisions, persist state changes & evidence.
10. Emit frontend events.
11. Generate conversational response.
12. Update supplementary memory when compaction is warranted.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from ..models import Snapshot
from .context_builder import BuiltContext, ContextBudget, ContextBuilder
from .llm_provider import LLMProvider, NullLLMProvider, ToolCallRequest
from .memory_manager import MemoryManager
from .schemas import AuthoritativeState, ToolPermission
from .state_manager import StateManager
from .tool_registry import (
    ToolAuthorizationError,
    ToolContext,
    ToolExecutionError,
    ToolRegistry,
    build_default_tool_registry,
)

EventEmitter = Callable[[dict[str, Any]], Awaitable[None]]


def _derive_evidence_tier(payload: dict[str, Any]) -> str:
    """Classify a tool result into an honest provenance tier (sandbox != live_priced)."""
    items = payload.get("options") or payload.get("hotels") or payload.get("activities") or []
    statuses: set[str] = set()
    for item in items:
        if isinstance(item, dict):
            prov = item.get("provenance")
            if isinstance(prov, dict) and prov.get("status"):
                statuses.add("sandbox" if prov.get("isSandbox") else str(prov["status"]))
    if "unavailable" in statuses and len(statuses) == 1:
        return "unavailable"
    if "live" in statuses:
        return "live_priced"
    if "sandbox" in statuses:
        return "sandbox"
    if "open" in statuses:
        return "live_open"
    if payload.get("livePriced"):
        return "live_priced"
    src = str(payload.get("source") or "").lower()
    if "catalog" in src:
        return "catalog"
    return "estimated"


@dataclass(frozen=True)
class HarnessRequest:
    owner: str
    session_id: str
    user_message: str
    snapshot: Snapshot
    conversation: list[dict[str, str]] = field(default_factory=list)
    voice: bool = False
    confirmed: bool = False
    intent_categories: set[str] = field(default_factory=lambda: {"plan", "research"})
    granted_permissions: frozenset[ToolPermission] = frozenset(
        {"read_only", "state_write", "booking_preview"}
    )
    max_steps: int = 4
    budget: ContextBudget | None = None


@dataclass
class HarnessResult:
    reply: str
    state: AuthoritativeState
    context: BuiltContext
    tool_results: list[dict[str, Any]] = field(default_factory=list)
    denied_tools: list[str] = field(default_factory=list)
    stale_skipped: int = 0
    memory_updated: bool = False
    interrupted: bool = False


class AgentHarness:
    """Orchestrates the 12-step replaceable tool-calling harness over Safar's shared core.

    Live turns in ``orchestrator.Agent`` reuse the same ``StateManager``, ``ContextBuilder``,
    ``ToolRegistry``, and ``MemoryManager`` components while translating validated ``Decision``
    objects into allowlisted UI actions.
    """

    def __init__(
        self,
        db: Any,
        *,
        llm: LLMProvider | None = None,
        state_manager: StateManager | None = None,
        memory_manager: MemoryManager | None = None,
        tool_registry: ToolRegistry | None = None,
        context_builder: ContextBuilder | None = None,
    ) -> None:
        self.db = db
        self.llm: LLMProvider = llm or NullLLMProvider()
        self.state = state_manager or StateManager(db)
        self.memory = memory_manager or MemoryManager(db)
        self.tools = tool_registry or build_default_tool_registry(db=db)
        self.context_builder = context_builder or ContextBuilder()

    async def run_turn(
        self,
        req: HarnessRequest,
        *,
        emit: EventEmitter | None = None,
        current_revision_fn: Callable[[], int] | None = None,
    ) -> HarnessResult:
        # Step 1-3: Identify scope and hydrate authoritative DB state.
        auth_state = await self.state.load_authoritative_state(req.owner, req.snapshot)
        progress = await self.state.commit_progress(
            req.owner,
            auth_state.progress,
            stage="understanding",
            interrupted=False,
            next_action="Build context and consult model",
            min_revision=req.snapshot.stateRevision,
        )
        auth_state.progress = progress

        memories = await self.memory.list_memories(req.owner, req.snapshot.trip.id, limit=6)
        memory_notes, memory_conflicts = self.memory.reconcile_with_authoritative(
            memories, auth_state
        )

        # Step 4: Construct selective, token-budgeted context.
        tool_schemas = self.tools.select_schemas(req.intent_categories)
        built_ctx = self.context_builder.build(
            user_message=req.user_message,
            state=auth_state,
            conversation=req.conversation,
            tool_schemas=tool_schemas,
            supplementary_memories=memory_notes,
            memory_conflicts=memory_conflicts,
            voice=req.voice,
            budget=req.budget,
        )

        tool_results: list[dict[str, Any]] = []
        denied_tools: list[str] = []
        stale_skipped = 0
        final_reply = ""
        revision = max(req.snapshot.stateRevision, auth_state.progress.stateRevision)

        try:
            # Step 5-8: Bounded LLM -> permission check -> tool execution loop.
            messages = list(built_ctx.messages)
            for _step in range(max(1, req.max_steps)):
                llm_resp = await self.llm.generate_structured(
                    messages,
                    temperature=0.1,
                    max_tokens=req.budget.tool_call_reserve_tokens + 300 if req.budget else 500,
                )
                calls: list[ToolCallRequest] = list(llm_resp.tool_calls)
                if not calls:
                    final_reply = (
                        (llm_resp.structured or {}).get("reply")
                        if isinstance(llm_resp.structured, dict)
                        else None
                    ) or llm_resp.text
                    break

                await self.state.commit_progress(
                    req.owner,
                    auth_state.progress,
                    stage="researching",
                    active_tools=[c.name for c in calls],
                    next_action="Execute authorized tools",
                )

                for call in calls:
                    tool_ctx = ToolContext(
                        owner=req.owner,
                        session_id=req.session_id,
                        trip_id=req.snapshot.trip.id,
                        revision=revision,
                        granted_permissions=req.granted_permissions,
                        confirmed=req.confirmed or call.confirmed,
                        current_revision_fn=current_revision_fn,
                    )
                    try:
                        payload, record, replayed = await self.tools.execute(
                            call.name, call.arguments, tool_ctx
                        )
                        if record.status == "skipped":
                            stale_skipped += 1
                            continue
                        tool_results.append(
                            {"tool": call.name, "replayed": replayed, "result": payload}
                        )
                        tier = _derive_evidence_tier(payload)
                        ev, stored = await self.state.record_evidence(
                            req.owner,
                            req.session_id,
                            req.snapshot.trip.id,
                            tool_name=call.name,
                            source=record.source or call.name,
                            summary=record.resultSummary or call.name,
                            revision=revision,
                            tier=tier,
                            data={},
                            current_revision=current_revision_fn() if current_revision_fn else None,
                        )
                        if stored:
                            auth_state.evidence.append(ev)
                        await self.state.commit_progress(
                            req.owner,
                            auth_state.progress,
                            completed_action=f"tool:{call.name}",
                            evidence_ref=ev.evidenceId if stored else None,
                            active_tools=[],
                        )
                        if emit:
                            await emit(
                                {
                                    "type": "agent.status",
                                    "status": "researching",
                                    "message": f"Completed {call.name}",
                                    "isResearching": True,
                                }
                            )
                        messages.append(
                            {
                                "role": "user",
                                "content": f"Tool result ({call.name}): {record.resultSummary}",
                            }
                        )
                    except ToolAuthorizationError as exc:
                        denied_tools.append(call.name)
                        await self.state.commit_progress(
                            req.owner,
                            auth_state.progress,
                            error=str(exc),
                            active_tools=[],
                        )
                    except ToolExecutionError as exc:
                        await self.state.commit_progress(
                            req.owner,
                            auth_state.progress,
                            error=str(exc),
                            active_tools=[],
                        )

            # Step 9-11: Commit authoritative completion state & emit status.
            await self.state.commit_goal_from_trip(
                req.owner,
                req.snapshot.trip,
                req.snapshot.preferences,
                destination_name=auth_state.destinationName,
                revision=revision,
            )
            await self.state.commit_progress(
                req.owner,
                auth_state.progress,
                stage="completed",
                active_tools=[],
                interrupted=False,
                next_action="Await user input",
            )
            if emit:
                await emit({"type": "agent.status", "status": "idle", "message": ""})

            # Step 12: Update supplementary memory only when dialogue grows beyond recent window.
            memory_updated = False
            if len(req.conversation) > 6:
                saved = await self.memory.compact_and_store(
                    req.owner,
                    req.snapshot.trip.id,
                    req.conversation,
                    revision=revision,
                )
                memory_updated = saved is not None

            return HarnessResult(
                reply=(final_reply or "").strip(),
                state=auth_state,
                context=built_ctx,
                tool_results=tool_results,
                denied_tools=denied_tools,
                stale_skipped=stale_skipped,
                memory_updated=memory_updated,
                interrupted=False,
            )
        except asyncio.CancelledError:
            await self.state.mark_interrupted(
                req.owner,
                req.session_id,
                req.snapshot.trip,
                "Turn cancelled by user or newer request",
            )
            raise
