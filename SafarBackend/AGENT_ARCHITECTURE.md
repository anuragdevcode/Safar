# Safar Agent Architecture (`AGENT_ARCHITECTURE.md`)

Safar separates **agent identity, behavioural rules, user knowledge, goals, execution progress, memory, and runtime tool permissions** from the underlying language model (`sarvam-105b-conversations` / replaceable `LLMProvider`).

No LangChain, LangGraph, or vector database is used — everything runs cleanly on FastAPI, Pydantic v2, SQLAlchemy (Supabase PostgreSQL or local SQLite), FastMCP, and Sarvam AI.

---

## 1. File Map (`SafarBackend/safar/agent/`)

| File | Type | Purpose |
| --- | --- | --- |
| `ROLE.md` | Static instruction | Defines Safar's identity, responsibilities, capabilities, and operational boundaries |
| `RULES.md` | Static instruction | Permanent non-overridable rules (no fabrication, verified vs estimate, confirmation gates, untrusted external content, no credential leaks) |
| `PERSONALITY.md` | Static instruction | Communication style, live-voice brevity vs text mode, multilingual EN/HI/Hinglish adaptability |
| `USER.md` | Markdown template | Structure for user-approved facts vs non-authoritative inferred preferences |
| `GOAL.md` | Markdown template | Structure for task objective, subgoals, constraints, required info, and confirmed decisions |
| `PROGRESS.md` | Markdown template | Structure for stage, completed/pending/active tools, evidence refs, errors, approvals, revision, and interruption status |
| `TOOLS.md` | Documentation | Human-readable catalog of all 13 MCP tools and internal Python functions (mirror of `tool_registry.py`) |
| `CONTEXT_POLICY.md` | Policy doc | Selective loading rules, token budgets, response/tool reserves, deduplication, and compaction policy |
| `schemas.py` | Python / Pydantic | Validated schemas (`UserMemoryState`, `GoalState`, `ProgressState`, `ToolExecutionRecord`, `ResearchEvidence`, `ApprovalRecord`, `MemoryEntry`, `AuthoritativeState`) + ephemeral Markdown renderers |
| `llm_provider.py` | Python | Replaceable `LLMProvider` protocol, `SarvamLLMProvider`, and `NullLLMProvider` |
| `state_manager.py` | Python | Authoritative CRUD against PostgreSQL/SQLite, stale-evidence rejection, interruption/resume support, and dynamic `USER.md` / `GOAL.md` / `PROGRESS.md` rendering |
| `memory_manager.py` | Python | Supplementary-only summaries/notes with conflict detection against authoritative state and safe summary deletion |
| `compaction.py` | Python | Script-aware token estimator (English + 10 Indian scripts), `prune_tool_output()`, deduplication, and pinned-signal bounded conversation compaction |
| `guardrails.py` | Python | Indirect prompt-injection sanitization, XML delimiter escaping (`<untrusted_data>`), secret redaction, `LoopDetector` doom-loop circuit breaker, and deterministic `PlanVerifier` |
| `tracing.py` | Python | Secret-redacted, owner-scoped bounded `TraceStore` recording `TurnTrace` trajectories across text, voice, fast voice, and harness runs |
| `tool_registry.py` | Python | Runtime-enforced authorization, host-only confirmation gates, taint checks, composable `PreToolUse`/`PostToolUse` hooks, Pydantic validation, idempotency, timeouts, transient-only retries, and stale-revision checks for MCP + Python tools |
| `context_builder.py` | Python | Cache-friendly (static-prefix-first), instruction-hierarchy-safe, script-aware token-budgeted context assembly keeping untrusted data outside `role="system"` |
| `agent_loop.py` | Python | Bounded 12-step execution harness (`AgentHarness`) with `LoopDetector`, taint tracking, real pruned tool observations, wall-clock/call budgets, checkpointing, `PlanVerifier`, and `TurnTrace` |
| `orchestrator.py` | Python | Production turn orchestrator (`Agent`) with isolated partial-failure research, `LoopDetector`, taint tracking, `PlanVerifier`, `TurnTrace`, FastMCP tools, and event stream |
| `language.py` | Python | Sarvam 105B structured `decide()` / streaming `narrate()` with `system_prefix` injection and EN/HI/Hinglish local fallback parser |
| `planning.py` | Python | Deterministic INR budgeting, transfer-aware scheduling, and itemized booking preview builder |
| `research.py` | Python | FastMCP server exposing 13 read-only travel tools backed by `providers/` |
| `providers/` | Package | Capability-based `ServicesPool` (live priced, live open, catalog, estimated fallbacks) |

---

## 2. State Ownership (Authoritative vs Supplementary)

```text
PostgreSQL / SQLite (safar/storage.py)  ── AUTHORITATIVE SOURCE OF TRUTH
├── agent_user_profiles    → UserMemoryState  (rendered → ephemeral USER.md)
├── agent_goals            → GoalState        (rendered → ephemeral GOAL.md)
├── agent_progress         → ProgressState    (rendered → ephemeral PROGRESS.md)
├── agent_tool_executions  → ToolExecutionRecord (audit log + idempotency dedup)
├── agent_evidence         → ResearchEvidence (revision-tagged, stale rejected)
├── sessions / previews    → Trip Snapshot & single-use booking approvals
└── workspace              → Persistent saved trip journals & user profile

agent_memories             ── SUPPLEMENTARY MEMORY ONLY
└── summaries / soft notes → Deleting rows here NEVER affects trip, goal,
                             confirmed decisions, tool executions, or progress.
```

- **No shared mutable Markdown files:** `USER.md`, `GOAL.md`, and `PROGRESS.md` on disk are **read-only templates**. At runtime, `StateManager.render_markdown_bundle()` generates isolated in-memory strings per `(owner, sessionId, tripId)`.
- **Conflict resolution:** `MemoryManager.reconcile_with_authoritative()` flags contradictions (budget, days, destination) inside supplementary summaries and marks them `[supplementary·conflicted]`. Authoritative database state always wins.
- **Proposal vs commit:** The LLM only proposes structured `Decision` / tool call JSON. The backend validates, executes, recalculates INR math, and persists before treating any change as committed.

---

## 3. Execution Lifecycle (12 Steps)

```mermaid
flowchart TD
    A["1. Receive user input (REST / /ws/safar / /ws/voice)"] --> B["2. Identify owner, sessionId, tripId, taskId"]
    B --> C["3. Load AuthoritativeState (PostgreSQL/SQLite)"]
    C --> D["4. Build token-budgeted context (ContextBuilder)"]
    D --> E["5. Invoke replaceable LLMProvider (Sarvam 105B)"]
    E --> F["6. Parse structured Decision & tool calls"]
    F --> G["7. Validate permissions, confirmation & Pydantic args (ToolRegistry)"]
    G --> H["8. Execute authorized MCP/Python tools (timeout, retry, idempotency)"]
    H --> I["9. Reject stale revisions, persist state & ResearchEvidence"]
    I --> J["10. Emit validated AgentEvent stream to frontend"]
    J --> K["11. Stream concise conversational response (voice or text)"]
    K --> L["12. Compact & store supplementary memory when history grows"]
```

On cancellation (`asyncio.CancelledError`), `StateManager.mark_interrupted()` persists `stage="interrupted"` and `interrupted=True` so the next turn or session resumes cleanly without losing confirmed decisions.

---

## 4. Context Assembly, Instruction Hierarchy & Guardrails

`ContextBuilder` enforces `CONTEXT_POLICY.md` with prompt-prefix caching and strict instruction-data separation:

- **Total budget:** `6000` tokens (text) / `3600` tokens (voice), reserving `response_reserve_tokens` + `tool_call_reserve_tokens` up front.
- **Script-aware counting:** `compaction.estimate_tokens()` accounts for dense Indic scripts (Devanagari through Malayalam at ~1.7 chars/token vs ASCII ~4 chars/token) so all 11 languages fit accurately.
- **Stable prefix & authority order (`role="system"`):** `ROLE.md` → `RULES.md` → `PERSONALITY.md` → intent-filtered `tool_schemas` → authoritative `GOAL.md`, `PROGRESS.md`, `workspace_state`, and `USER.md`.
- **Untrusted quarantine (`untrusted_context` / user-side payload):** Deduplicated non-stale `ResearchEvidence`, compacted recent conversation, and supplementary memories are sanitized (`guardrails.sanitize_untrusted_text()`), stripped of invisible smuggling chars, scrubbed for leaked credentials, and wrapped in XML delimiters (`<untrusted_data>` / `<supplementary_memory>`) outside `role="system"`.

---

## 5. Tool Execution, Hooks & Verification Lifecycle

Markdown (`TOOLS.md`) **never** enforces authorization. `ToolRegistry.execute()` checks in order:

1. **Allowlist lookup** — rejects unknown tool names with `ToolAuthorizationError`.
2. **Permission check** — verifies `spec.permission in ctx.granted_permissions`.
3. **Host-only confirmation & taint gate** — rejects `requires_confirmation=True` tools (`confirm_sample_booking`) unless trusted host `ctx.confirmed=True` (LLM-supplied `call.confirmed` is never trusted).
4. **Pydantic validation** — validates arguments against `spec.input_model`.
5. **`PreToolUse` hooks** — composable async policy/argument/taint hooks before execution.
6. **Idempotency** — for `side_effect=True` tools, checks `agent_tool_executions` by `(owner, session, trip, revision, tool, canonical_args_hash)` so duplicate calls replay the stored result without re-executing.
7. **Bounded timeout & transient-only retry** — wraps execution in `asyncio.timeout`; retries only transient network/timeout/429/5xx errors on read-only tools.
8. **`PostToolUse` hooks & stale-revision guard** — runs output hooks and skips committing results if `ctx.revision < ctx.current_revision_fn()`.
9. **Pruned audit persistence** — stores compact `prune_tool_output()` summary and redacted error fields in `agent_tool_executions`.

Per turn, `AgentHarness` and `orchestrator.Agent` also enforce `LoopDetector` (doom-loop circuit breaker on repeated identical calls, repeated failures, and total call caps), isolated partial-failure research (one failing provider marks only that step interrupted instead of aborting sibling lookups), deterministic `PlanVerifier` checks (INR math invariants, non-overlapping itinerary stops, 21-action allowlist, sandbox provenance honesty, outbound secret redaction), and bounded redacted `TurnTrace` capture.

---

## 6. Integration with Voice, API & Frontend

- **REST / WebSocket:** `safar/main.py` passes `owner=digest(cookie)` to every `Agent` invocation on `POST /api/intents` and `WS /ws/safar`.
- **Inspection endpoint:** `GET /api/sessions/{sid}/agent-state` returns the authenticated owner's dynamically rendered `USER.md`, `GOAL.md`, `PROGRESS.md`, `revision`, `toolExecutionCount`, `evidenceCount`, and bounded redacted `recentTraces`.
- **Voice Harness (`safar/voice_harness/`):** `saaras:v4` ASR, `sarvam-prism` gate (with Hinglish & 10-Indic-language delegation guards), speculative `sarvam-105b-conversations` (with clean non-speculative fallback and abbreviation/double-danda-safe `SentenceChunker`), and warm `bulbul:v4-flash` binary PCM TTS (with per-sentence error isolation) run in the low-latency loop. Background job notes stay in the leading system workspace block (never mid-history `role="system"` messages), stale `sync_snapshot` frames are rejected before updating voice state, and outbound replies pass secret redaction. On trip-mutating intents, `JobManager` invokes the real `Agent` with `owner=self._user`, streaming live `AgentEvent` JSON frames into `SafarUI`'s `dispatchAgentEvent()`.
- **Frontend contracts:** Zero breaking changes — all emitted events conform verbatim to `SafarUI/src/schemas/events.ts`.
