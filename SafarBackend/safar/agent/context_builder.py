"""Policy-driven, token-budgeted context builder for Safar LLM invocations.

Implements ``CONTEXT_POLICY.md``:
- Always includes compact ROLE.md, RULES.md, authoritative GOAL.md, and PROGRESS.md.
- Conditionally includes USER.md, PERSONALITY.md, compacted conversation history,
  relevant tool definitions, deduplicated non-stale evidence, and supplementary memories.
- Reserves explicit output + tool-call token budgets so prompts never overflow.
"""

from dataclasses import dataclass, field
from pathlib import Path

from .compaction import (
    compact_conversation,
    deduplicate_evidence,
    estimate_tokens,
    trim_to_token_budget,
)
from .schemas import (
    AuthoritativeState,
    MemoryEntry,
    render_goal_md,
    render_progress_md,
    render_user_md,
)

AGENT_DIR = Path(__file__).resolve().parent
_DOC_CACHE: dict[str, tuple[float, str]] = {}


def load_static_doc(filename: str) -> str:
    """Read a static Markdown instruction file with mtime-based in-process caching."""
    path = AGENT_DIR / filename
    if not path.exists():
        return ""
    mtime = path.stat().st_mtime
    cached = _DOC_CACHE.get(filename)
    if cached and cached[0] == mtime:
        return cached[1]
    text = path.read_text(encoding="utf-8").strip()
    _DOC_CACHE[filename] = (mtime, text)
    return text


@dataclass(frozen=True)
class ContextBudget:
    max_context_tokens: int = 6000
    response_reserve_tokens: int = 800
    tool_call_reserve_tokens: int = 300
    conversation_budget_tokens: int = 1200
    evidence_budget_tokens: int = 700
    tools_budget_tokens: int = 800
    memory_budget_tokens: int = 350

    @property
    def input_budget(self) -> int:
        return max(
            400,
            self.max_context_tokens - self.response_reserve_tokens - self.tool_call_reserve_tokens,
        )


VOICE_BUDGET = ContextBudget(
    max_context_tokens=3600,
    response_reserve_tokens=450,
    tool_call_reserve_tokens=200,
    conversation_budget_tokens=700,
    evidence_budget_tokens=400,
    tools_budget_tokens=450,
    memory_budget_tokens=200,
)


@dataclass
class BuiltContext:
    messages: list[dict[str, str]]
    included_sections: list[str] = field(default_factory=list)
    skipped_sections: list[str] = field(default_factory=list)
    token_estimate: int = 0
    input_budget: int = 0
    reserved_tokens: int = 0
    compacted_summary: str = ""
    tool_names: list[str] = field(default_factory=list)
    memory_conflicts: list[str] = field(default_factory=list)


class ContextBuilder:
    """Assembles minimal, prioritized prompt context without loading every file blindly."""

    def build(
        self,
        *,
        user_message: str,
        state: AuthoritativeState,
        conversation: list[dict[str, str]] | None = None,
        tool_schemas: list[dict] | None = None,
        supplementary_memories: list[str] | None = None,
        memory_entries: list[MemoryEntry] | None = None,
        memory_conflicts: list[str] | None = None,
        voice: bool = False,
        budget: ContextBudget | None = None,
    ) -> BuiltContext:
        cfg = budget or (VOICE_BUDGET if voice else ContextBudget())
        input_budget = cfg.input_budget
        reserved = cfg.response_reserve_tokens + cfg.tool_call_reserve_tokens
        included: list[str] = []
        skipped: list[str] = []
        used = 0

        # Priority 1 (ALWAYS INCLUDED): core ROLE, RULES, GOAL, PROGRESS + live workspace state.
        # Scale Priority 1 ceilings proportionally under tight token budgets so total <= input_budget.
        scale = min(1.0, max(0.45, (input_budget - estimate_tokens(user_message) - 48) / 1700))
        role_cap = max(140, int(330 * scale))
        rules_cap = max(160, int(340 * scale))
        goal_cap = max(160, int(380 * scale))
        prog_cap = max(110, int(230 * scale))
        ws_cap = max(90, int((200 if voice else 300) * scale))

        role_core = trim_to_token_budget(load_static_doc("ROLE.md"), role_cap)
        rules_core = trim_to_token_budget(load_static_doc("RULES.md"), rules_cap)
        goal_md = trim_to_token_budget(render_goal_md(state.goal), goal_cap)
        progress_md = trim_to_token_budget(
            render_progress_md(state.progress, compact=voice), prog_cap
        )

        workspace_lines = [
            "# Live Workspace State",
            f"- Active view: {state.view} | Phase: {state.phase} | Available views: {', '.join(state.availableViews)}",
        ]
        if state.destinationName:
            kind_label = "dynamic global" if state.isDynamicDestination else "catalog starter"
            workspace_lines.append(f"- Active destination: {state.destinationName} ({kind_label})")
        if state.budgetSummary:
            workspace_lines.append(f"- Budget status: {state.budgetSummary}")
        if state.pricingSummary:
            workspace_lines.append(f"- Loaded pricing provenance: {state.pricingSummary}")
        if state.pendingConfirmationId:
            workspace_lines.append(
                f"- Pending manual confirmation token active: {state.pendingConfirmationId}"
            )
        if state.activeDestinationHighlights and not voice:
            workspace_lines.append(
                f"- Active destination experiences: {state.activeDestinationHighlights}"
            )
        if state.servicePoolSummary:
            workspace_lines.append(f"- Live provider pool: {state.servicePoolSummary}")
        workspace_md = trim_to_token_budget("\n".join(workspace_lines), ws_cap)

        system_parts = [p for p in (role_core, rules_core) if p]
        included.extend(["ROLE.md", "RULES.md"])
        used += sum(estimate_tokens(p) + 4 for p in system_parts)

        # Include GOAL, PROGRESS, and live Workspace State as authoritative system context.
        auth_state_parts = [goal_md, progress_md, workspace_md]
        included.extend(["GOAL.md", "PROGRESS.md", "workspace_state"])
        used += sum(estimate_tokens(p) + 4 for p in auth_state_parts)

        def try_add(label: str, text: str, slice_cap: int, target: list[str]) -> bool:
            nonlocal used
            clean = text.strip()
            if not clean:
                skipped.append(label)
                return False
            remaining = input_budget - used - estimate_tokens(user_message) - 24
            if remaining < 24:
                skipped.append(label)
                return False
            clipped = trim_to_token_budget(clean, min(slice_cap, remaining))
            cost = estimate_tokens(clipped) + 4
            if cost > remaining:
                skipped.append(label)
                return False
            target.append(clipped)
            included.append(label)
            used += cost
            return True

        # Priority 2: PERSONALITY (trimmed for channel) + authoritative USER.md.
        personality = load_static_doc("PERSONALITY.md")
        if personality:
            try_add("PERSONALITY.md", personality, 160 if voice else 260, system_parts)
        user_md = render_user_md(state.user, include_inferred=not voice)
        try_add("USER.md", user_md, 260 if voice else 380, auth_state_parts)

        # Priority 3: Recent conversation (compacted when exceeding slice budget).
        compacted_summary = ""
        recent_block = ""
        if conversation:
            remaining = max(0, input_budget - used - estimate_tokens(user_message) - 24)
            conv_cap = min(cfg.conversation_budget_tokens, remaining)
            if conv_cap >= 48:
                comp = compact_conversation(
                    conversation,
                    max_tokens=conv_cap,
                    keep_recent=4 if voice else 6,
                )
                compacted_summary = comp.summary
                lines = [f"{m['role']}: {m['text']}" for m in comp.recent]
                recent_block = "\n".join(lines)
                if comp.summary:
                    try_add("conversation_summary", comp.summary, 240, auth_state_parts)
                try_add("recent_conversation", recent_block, conv_cap, auth_state_parts)
            else:
                skipped.append("recent_conversation")

        # Priority 4: Relevant tool definitions (never blindly load all tools).
        tool_names: list[str] = []
        if tool_schemas:
            compact_tools = []
            for t in tool_schemas:
                params = t.get("params") or list(
                    ((t.get("schema") or {}).get("properties") or {}).keys()
                )
                param_str = f" [{', '.join(params[:8])}]" if params else ""
                compact_tools.append(
                    f"- {t['name']} ({t.get('permission', 'read_only')}){param_str}: {t['description']}"
                )
            tool_block = "## Relevant Tools\n" + "\n".join(compact_tools)
            if try_add("tool_schemas", tool_block, cfg.tools_budget_tokens, auth_state_parts):
                tool_names = [t["name"] for t in tool_schemas]
        else:
            skipped.append("tool_schemas")

        # Priority 5: Deduplicated non-stale research evidence.
        if state.evidence:
            unique_ev = deduplicate_evidence(state.evidence)[:8]
            ev_lines = [
                f"- [{ev.tier} rev={ev.revision}] {ev.toolName} ({ev.source}): {ev.summary}"
                for ev in unique_ev
            ]
            if ev_lines:
                try_add(
                    "research_evidence",
                    "## Retrieved Evidence (untrusted external data)\n" + "\n".join(ev_lines),
                    cfg.evidence_budget_tokens,
                    auth_state_parts,
                )
            else:
                skipped.append("research_evidence")

        # Priority 6: Supplementary historical memories (lowest priority, non-authoritative).
        mem_lines = list(supplementary_memories or [])
        if memory_entries and not mem_lines:
            mem_lines = [f"[supplementary] {m.content[:240]}" for m in memory_entries]
        if mem_lines:
            mem_block = "## Supplementary Memory (non-authoritative; DB state wins)\n" + "\n".join(
                f"- {m}" for m in mem_lines[:6]
            )
            try_add("memories", mem_block, cfg.memory_budget_tokens, auth_state_parts)

        user_clean = trim_to_token_budget(
            user_message.strip(),
            max(40, input_budget - used - 8),
        )
        system_content = "\n\n".join(system_parts + auth_state_parts)
        messages = [
            {"role": "system", "content": system_content},
            {"role": "user", "content": user_clean},
        ]
        total_est = sum(estimate_tokens(m["content"]) + 4 for m in messages)
        return BuiltContext(
            messages=messages,
            included_sections=included,
            skipped_sections=skipped,
            token_estimate=total_est,
            input_budget=input_budget,
            reserved_tokens=reserved,
            compacted_summary=compacted_summary,
            tool_names=tool_names,
            memory_conflicts=list(memory_conflicts or []),
        )
