"""Safar AI agent package: harness, identity docs, language, planning, MCP tools, and service pool."""

from .agent_loop import AgentHarness, HarnessRequest, HarnessResult
from .compaction import compact_conversation, deduplicate_evidence, estimate_tokens
from .context_builder import ContextBudget, ContextBuilder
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
    ToolAuthorizationError,
    ToolContext,
    ToolExecutionError,
    ToolRegistry,
    build_default_tool_registry,
)

__all__ = [
    "Agent",
    "AgentHarness",
    "AuthoritativeState",
    "ContextBudget",
    "ContextBuilder",
    "GoalState",
    "HarnessRequest",
    "HarnessResult",
    "LLMProvider",
    "MODEL",
    "MemoryEntry",
    "MemoryManager",
    "NullLLMProvider",
    "ProgressState",
    "ResearchEvidence",
    "SarvamLLMProvider",
    "StateManager",
    "ToolAuthorizationError",
    "ToolContext",
    "ToolExecutionError",
    "ToolExecutionRecord",
    "ToolRegistry",
    "UserMemoryState",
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
    "get_destination",
    "is_known_destination",
    "itinerary",
    "known_destinations",
    "narrate",
    "parse",
    "pool",
    "preview",
    "register_destination",
    "render_goal_md",
    "render_progress_md",
    "render_user_md",
]
