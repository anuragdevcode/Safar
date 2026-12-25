# Execution Progress Template (`PROGRESS.md`)

> Dynamic representation rendered **exclusively** from validated PostgreSQL/SQLite records (`agent_progress`). Authoritative source for interruption, cancellation, failure recovery, and cross-session resumption.

- **Task ID:** {{task_id}}
- **Session ID:** {{session_id}}
- **Trip ID:** {{trip_id}}
- **Current stage:** {{stage}}
- **Booking status:** {{booking_status}}
- **Interrupted:** {{interrupted}}
- **State revision:** {{state_revision}}
- **Last updated:** {{last_updated_at}}

## Completed Actions

{{completed_actions}}

## Pending Actions

{{pending_actions}}

## Active Tool Executions

{{active_tool_executions}}

## Retrieved Evidence References

{{retrieved_evidence_refs}}

## Missing Information

{{missing_information}}

## Errors and Blockers

{{errors_and_blockers}}

## Pending User Approvals

{{pending_approvals}}

## Next Action

{{next_action}}
