"""Pydantic schemas and dynamic Markdown renderers for the Safar agent harness.

Dynamic documents (USER.md, GOAL.md, PROGRESS.md) are generated in memory from
these validated structures backed by PostgreSQL/SQLite — never persisted as
shared mutable Markdown files on disk.
"""

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..models import Language

FactSource = Literal["confirmed", "inferred"]
ToolPermission = Literal[
    "read_only",
    "state_write",
    "booking_preview",
    "irreversible_booking",
]
ExecutionStatus = Literal["pending", "running", "succeeded", "failed", "denied", "skipped"]
BookingStatus = Literal["none", "preview_ready", "awaiting_confirmation", "confirmed", "rejected"]
ProgressStage = Literal[
    "idle",
    "understanding",
    "researching",
    "planning",
    "awaiting_confirmation",
    "responding",
    "completed",
    "interrupted",
    "failed",
]


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class UserFact(BaseModel):
    key: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=300)
    source: FactSource = "confirmed"
    updatedAt: str = Field(default_factory=utc_now_iso)


class UserMemoryState(BaseModel):
    """Authoritative user profile facts with confirmed vs inferred separation."""

    preferredName: str = Field(default="Traveller", max_length=100)
    communicationStyle: str = Field(default="Concise, warm, and practical", max_length=200)
    preferredLanguage: Language = "en-IN"
    travelInterests: list[str] = Field(default_factory=list, max_length=20)
    budgetPreferences: str = Field(default="Not specified", max_length=200)
    accommodationPreferences: str = Field(default="Not specified", max_length=200)
    transportationPreferences: str = Field(default="Not specified", max_length=200)
    dietaryRequirements: str = Field(default="No restriction", max_length=200)
    accessibilityRequirements: str = Field(default="Standard access", max_length=200)
    confirmedPreferences: list[UserFact] = Field(default_factory=list, max_length=40)
    inferredPreferences: list[UserFact] = Field(default_factory=list, max_length=40)
    revision: int = Field(default=1, ge=1)
    updatedAt: str = Field(default_factory=utc_now_iso)


class GoalState(BaseModel):
    """Authoritative objective for the active trip-planning task."""

    taskId: str = Field(min_length=1, max_length=120)
    tripId: str = Field(min_length=1, max_length=120)
    primaryObjective: str = Field(default="Explore and plan a trip", max_length=400)
    subgoals: list[str] = Field(default_factory=list, max_length=20)
    successCriteria: list[str] = Field(default_factory=list, max_length=20)
    hardConstraints: list[str] = Field(default_factory=list, max_length=20)
    softPreferences: list[str] = Field(default_factory=list, max_length=20)
    requiredInformation: list[str] = Field(default_factory=list, max_length=20)
    confirmedDecisions: list[str] = Field(default_factory=list, max_length=30)
    completionConditions: list[str] = Field(default_factory=list, max_length=20)
    revision: int = Field(default=1, ge=1)
    updatedAt: str = Field(default_factory=utc_now_iso)


class ToolExecutionRecord(BaseModel):
    """Audit and idempotency record for every tool invocation."""

    idempotencyKey: str = Field(min_length=8, max_length=128)
    toolName: str = Field(min_length=1, max_length=80)
    argumentsHash: str = Field(min_length=8, max_length=128)
    status: ExecutionStatus = "pending"
    resultSummary: str = Field(default="", max_length=600)
    resultPayload: dict[str, Any] = Field(default_factory=dict)
    evidenceRef: str | None = None
    source: str = Field(default="", max_length=160)
    revision: int = Field(default=1, ge=0)
    durationMs: int = Field(default=0, ge=0)
    error: str | None = Field(default=None, max_length=400)
    createdAt: str = Field(default_factory=utc_now_iso)


class ResearchEvidence(BaseModel):
    """Versioned, deduplicable research evidence linked to authoritative state."""

    evidenceId: str = Field(min_length=1, max_length=128)
    toolName: str = Field(min_length=1, max_length=80)
    source: str = Field(min_length=1, max_length=160)
    tier: Literal["live_priced", "live_open", "sandbox", "catalog", "estimated", "unavailable"] = (
        "estimated"
    )
    summary: str = Field(min_length=1, max_length=500)
    data: dict[str, Any] = Field(default_factory=dict)
    contentHash: str = Field(default="", max_length=128)
    revision: int = Field(default=1, ge=0)
    retrievedAt: str = Field(default_factory=utc_now_iso)
    stale: bool = False


class ApprovalRecord(BaseModel):
    approvalId: str = Field(min_length=1, max_length=120)
    kind: str = Field(default="booking", max_length=60)
    title: str = Field(max_length=200)
    status: Literal["pending", "approved", "rejected", "expired"] = "pending"
    revision: int = Field(default=1, ge=0)
    reference: str | None = None
    expiresAt: str | None = None


class ProgressState(BaseModel):
    """Authoritative execution progress supporting cancellation & resumption."""

    taskId: str = Field(min_length=1, max_length=120)
    sessionId: str = Field(min_length=1, max_length=120)
    tripId: str = Field(min_length=1, max_length=120)
    stage: ProgressStage = "idle"
    completedActions: list[str] = Field(default_factory=list, max_length=50)
    pendingActions: list[str] = Field(default_factory=list, max_length=30)
    activeToolExecutions: list[str] = Field(default_factory=list, max_length=20)
    retrievedEvidenceRefs: list[str] = Field(default_factory=list, max_length=40)
    missingInformation: list[str] = Field(default_factory=list, max_length=20)
    errorsAndBlockers: list[str] = Field(default_factory=list, max_length=20)
    pendingApprovals: list[ApprovalRecord] = Field(default_factory=list, max_length=10)
    nextAction: str = Field(default="Await user input", max_length=240)
    bookingStatus: BookingStatus = "none"
    interrupted: bool = False
    stateRevision: int = Field(default=1, ge=1)
    lastUpdatedAt: str = Field(default_factory=utc_now_iso)


class MemoryEntry(BaseModel):
    """Supplementary-only memory (summaries or soft hints). Never authoritative."""

    memoryId: str = Field(min_length=1, max_length=120)
    owner: str = Field(min_length=1, max_length=128)
    tripId: str = Field(min_length=1, max_length=120)
    kind: Literal["summary", "preference_hint", "note"] = "summary"
    content: str = Field(min_length=1, max_length=2000)
    revision: int = Field(default=1, ge=0)
    createdAt: str = Field(default_factory=utc_now_iso)


class AuthoritativeState(BaseModel):
    """Combined authoritative view hydrated from PostgreSQL/SQLite for a single turn."""

    owner: str = Field(min_length=1, max_length=128)
    sessionId: str = Field(min_length=1, max_length=120)
    tripId: str = Field(min_length=1, max_length=120)
    user: UserMemoryState
    goal: GoalState
    progress: ProgressState
    evidence: list[ResearchEvidence] = Field(default_factory=list)
    toolExecutions: list[ToolExecutionRecord] = Field(default_factory=list)
    # Ephemeral UI/workspace awareness hydrated from Snapshot + ServicesPool each turn.
    view: str = "explore"
    phase: str = "arrival"
    destinationName: str | None = None
    isDynamicDestination: bool = False
    pendingConfirmationId: str | None = None
    budgetSummary: str = ""
    pricingSummary: str = ""
    servicePoolSummary: str = ""
    activeDestinationHighlights: str = ""
    availableViews: list[str] = Field(
        default_factory=lambda: ["explore", "map", "tickets", "stays", "itinerary", "journal"]
    )


def _bullets(items: list[str], empty: str = "None") -> str:
    return "\n".join(f"- {item}" for item in items) if items else f"- {empty}"


def render_user_md(user: UserMemoryState, *, include_inferred: bool = True) -> str:
    """Render an ephemeral USER.md representation from validated DB state."""
    confirmed_lines = [f"{f.key}: {f.value}" for f in user.confirmedPreferences]
    lines = [
        "# USER.md (authoritative)",
        "## Confirmed Facts",
        f"- Preferred name: {user.preferredName}",
        f"- Communication style: {user.communicationStyle}",
        f"- Preferred language: {user.preferredLanguage}",
        f"- Travel interests: {', '.join(user.travelInterests) or 'Not specified'}",
        f"- Budget preferences: {user.budgetPreferences}",
        f"- Accommodation preferences: {user.accommodationPreferences}",
        f"- Transportation preferences: {user.transportationPreferences}",
        f"- Dietary requirements: {user.dietaryRequirements}",
        f"- Accessibility requirements: {user.accessibilityRequirements}",
    ]
    if confirmed_lines:
        lines.append("- Previous confirmed preferences:")
        lines.extend(f"  - {item}" for item in confirmed_lines)
    if include_inferred and user.inferredPreferences:
        lines.append("## Inferred Preferences (non-authoritative hints)")
        lines.extend(f"- {f.key}: {f.value}" for f in user.inferredPreferences)
    return "\n".join(lines)


def render_goal_md(goal: GoalState) -> str:
    """Render an ephemeral GOAL.md representation from validated DB state."""
    return "\n".join(
        [
            f"# GOAL.md (task={goal.taskId}, rev={goal.revision})",
            f"Primary objective: {goal.primaryObjective}",
            "## Subgoals",
            _bullets(goal.subgoals),
            "## Success Criteria",
            _bullets(goal.successCriteria),
            "## Hard Constraints",
            _bullets(goal.hardConstraints),
            "## Soft Preferences",
            _bullets(goal.softPreferences),
            "## Required Information",
            _bullets(goal.requiredInformation),
            "## Confirmed Decisions",
            _bullets(goal.confirmedDecisions),
            "## Completion Conditions",
            _bullets(goal.completionConditions),
        ]
    )


def render_progress_md(progress: ProgressState, *, compact: bool = False) -> str:
    """Render an ephemeral PROGRESS.md representation from validated DB state."""
    approvals = [f"{a.approvalId} ({a.kind}: {a.status})" for a in progress.pendingApprovals]
    header = [
        f"# PROGRESS.md (task={progress.taskId}, rev={progress.stateRevision})",
        f"- Stage: {progress.stage} | Booking: {progress.bookingStatus} | Interrupted: {progress.interrupted}",
        f"- Next action: {progress.nextAction}",
        f"- Updated: {progress.lastUpdatedAt}",
    ]
    if compact:
        if progress.missingInformation:
            header.append(f"- Missing: {', '.join(progress.missingInformation)}")
        if progress.errorsAndBlockers:
            header.append(f"- Blockers: {', '.join(progress.errorsAndBlockers)}")
        if approvals:
            header.append(f"- Pending approvals: {', '.join(approvals)}")
        return "\n".join(header)
    return "\n".join(
        [
            *header,
            "## Completed Actions",
            _bullets(progress.completedActions),
            "## Pending Actions",
            _bullets(progress.pendingActions),
            "## Active Tool Executions",
            _bullets(progress.activeToolExecutions),
            "## Retrieved Evidence References",
            _bullets(progress.retrievedEvidenceRefs),
            "## Missing Information",
            _bullets(progress.missingInformation),
            "## Errors and Blockers",
            _bullets(progress.errorsAndBlockers),
            "## Pending User Approvals",
            _bullets(approvals),
        ]
    )
