"""Safar AI agent package: harness, guardrails, tracing, identity docs, language, planning, MCP tools, and service pool."""

from .agent_loop import AgentHarness, HarnessRequest, HarnessResult
from .compaction import (
    compact_conversation,
    deduplicate_evidence,
    estimate_tokens,
    prune_tool_output,
)
from .context_builder import ContextBudget, ContextBuilder
from .guardrails import (
    ALLOWED_UI_ACTIONS,
    LoopDetector,
    PlanVerifier,
    VerificationReport,
    redact_secrets,
    sanitize_untrusted_text,
    wrap_untrusted_data,
)
from .language import MODEL, decide, narrate, parse
from .llm_provider import LLMProvider, NullLLMProvider, SarvamLLMProvider
from .memory_manager import MemoryManager
from .orchestrator import Agent, event
from .planning import choices, estimate_budget, estimate_budget_with_live, itinerary, preview
from .providers import (
    clear_dynamic_destinations,
    get_destination,
    is_known_destination,
    known_destinations,
    pool,
    register_destination,
)
from .schemas import (
    AuthoritativeState,
    GoalState,
    MemoryEntry,
    ProgressState,
    ResearchEvidence,
    ToolExecutionRecord,
    UserMemoryState,
    render_goal_md,
    render_progress_md,
    render_user_md,
)
from .state_manager import StateManager
from .tool_registry import (
    HookDecision,
    ToolAuthorizationError,
    ToolContext,
    ToolExecutionError,
    ToolRegistry,
    build_default_tool_registry,
)
from .tracing import TraceStore, TurnTrace, get_default_trace_store

__all__ = [
    "ALLOWED_UI_ACTIONS",
    "Agent",
    "AgentHarness",
    "AuthoritativeState",
    "ContextBudget",
    "ContextBuilder",
    "GoalState",
    "HarnessRequest",
    "HarnessResult",
    "HookDecision",
    "LLMProvider",
    "LoopDetector",
    "MODEL",
    "MemoryEntry",
    "MemoryManager",
    "NullLLMProvider",
    "PlanVerifier",
    "ProgressState",
    "ResearchEvidence",
    "SarvamLLMProvider",
    "StateManager",
    "ToolAuthorizationError",
    "ToolContext",
    "ToolExecutionError",
    "ToolExecutionRecord",
    "ToolRegistry",
    "TraceStore",
    "TurnTrace",
    "UserMemoryState",
    "VerificationReport",
    "build_default_tool_registry",
    "choices",
    "clear_dynamic_destinations",
    "compact_conversation",
    "decide",
    "deduplicate_evidence",
    "estimate_budget",
    "estimate_budget_with_live",
    "estimate_tokens",
    "event",
    "get_default_trace_store",
    "get_destination",
    "is_known_destination",
    "itinerary",
    "known_destinations",
    "narrate",
    "parse",
    "pool",
    "preview",
    "prune_tool_output",
    "redact_secrets",
    "register_destination",
    "render_goal_md",
    "render_progress_md",
    "render_user_md",
    "sanitize_untrusted_text",
    "wrap_untrusted_data",
]
