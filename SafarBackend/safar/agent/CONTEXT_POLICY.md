# Context Assembly Policy (`CONTEXT_POLICY.md`)

`safar/agent/context_builder.py` enforces this policy before every LLM invocation. Context assembly is deterministic, selective, deduplicated, and token-budgeted.

## Token Budget Allocation

Default ceiling (`ContextBudget`):

| Slot | Default Tokens | Purpose |
| --- | ---: | --- |
| `max_context_tokens` | `6000` | Total prompt + output ceiling |
| `response_reserve_tokens` | `800` | Reserved for assistant reply generation |
| `tool_call_reserve_tokens` | `300` | Reserved for structured JSON / tool call outputs |
| **Available input budget** | **`4900`** | Hard cap for assembled system + user messages |

## Priority Tiers

### Always Included (Priority 1 — Never Dropped)

1. Essential `ROLE.md` identity summary (dual-brain voice + global dynamic agent mission)
2. Core `RULES.md` behavioural constraints (incl. `live`/`sandbox`/`open`/`estimate`/`unavailable` provenance honesty)
3. Current authoritative `GOAL.md` (rendered from DB with resolved destination display name)
4. Authoritative `PROGRESS.md` snapshot (current stage, missing info, blockers, pending approvals, revision)
5. Compact **Live Workspace & Capabilities** block (active `view`/`phase`, `destinationName`, dynamic vs catalog flag, budget/overrun summary, active destination experience IDs, `pricingSummary`, `pendingConfirmationId`, and active `servicePool` capabilities)

### Conditionally Included (Priority 2..6 — Added While Budget Allows)

| Priority | Section | Condition |
| ---: | --- | --- |
| 2 | `USER.md` | Include confirmed user facts; include inferred hints only if budget allows |
| 3 | Recent conversation | Last `N` turns verbatim; older turns compacted via `compaction.py` when exceeding slice budget |
| 4 | Relevant tool definitions | Only tools matching the detected intent category, with compact required/optional parameter names |
| 5 | Selected research evidence | Only latest-revision, non-stale `ResearchEvidence` relevant to the active trip |
| 6 | Historical memories | Supplementary-only summaries from `agent_memories`, explicitly labeled non-authoritative |

### Dual-Brain Voice Harness Sharing

- `VoiceHarnessSession` holds the latest synced `Snapshot` (pushed via `/ws/voice` `sync_snapshot` and updated post-job).
- `fast_llm`, `sarvam-prism` router, and `backchannel.py` each receive a compact slice of this live state (`destination`, `view`, `phase`, `budget`, `pricingSummary`, `pendingConfirmation`, `activeJobs`, `servicePool`).

### Channel Adjustments

- **Voice Mode (`voice=True`):** Uses tighter input budget (`3200` tokens), concise `PERSONALITY.md` voice instructions, and prioritizes ultra-low latency.
- **Text Mode (`voice=False`):** Full `6000`-token default budget.

## Deduplication & Compaction Rules

- Deduplicate repeated evidence items by normalized content hash, retaining the highest `revision` and newest `retrievedAt`.
- When conversation history exceeds its slice budget (default `1200` tokens), keep the most recent `6` turns verbatim and compact older turns into a short supplementary summary.
- **Invariant:** Compaction output is strictly supplementary memory. Deleting or truncating a summary never alters `USER.md`, `GOAL.md`, `PROGRESS.md`, `ResearchEvidence`, or `bookingStatus`.
