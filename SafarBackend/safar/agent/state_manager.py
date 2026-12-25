"""Authoritative state manager backed by PostgreSQL/SQLite via ``Store``.

Conversation summaries never mutate or override records managed here.
Dynamic USER.md, GOAL.md, and PROGRESS.md representations are rendered on demand
per owner/session/trip with zero shared mutable Markdown files on disk.
"""

import hashlib
from typing import Any

from ..languages import LANGUAGE_CODES
from ..models import PLACES, Preferences, Snapshot, Trip
from .providers import get_destination, pool
from .schemas import (
    ApprovalRecord,
    AuthoritativeState,
    BookingStatus,
    GoalState,
    ProgressStage,
    ProgressState,
    ResearchEvidence,
    ToolExecutionRecord,
    UserFact,
    UserMemoryState,
    render_goal_md,
    render_progress_md,
    render_user_md,
    utc_now_iso,
)


def _merge_facts(existing: list[UserFact], key: str, value: str, source: str) -> list[UserFact]:
    clean = value.strip()
    if not clean:
        return existing
    now = utc_now_iso()
    updated = [f for f in existing if f.key != key]
    updated.append(UserFact(key=key, value=clean[:300], source=source, updatedAt=now))  # type: ignore[arg-type]
    return updated[-40:]


def _derive_missing_info(trip: Trip) -> list[str]:
    missing: list[str] = []
    if not trip.destinationId:
        missing.append("destination")
    if not trip.startDate and not trip.month:
        missing.append("travel month or start date")
    if not trip.origin:
        missing.append("origin city")
    return missing


def _derive_confirmed_decisions(trip: Trip) -> list[str]:
    decisions: list[str] = []
    if trip.destinationId:
        decisions.append(f"destination={trip.destinationId}")
    decisions.append(f"origin={trip.origin}")
    decisions.append(f"travellers={trip.travellers}")
    decisions.append(f"days={trip.days}")
    decisions.append(f"when={trip.startDate or trip.month}")
    decisions.append(f"budget_per_person=INR {trip.budgetPerPerson}")
    decisions.append(f"transport={trip.transportMode}")
    decisions.append(f"stay={trip.stayStyle}")
    if trip.selectedExperienceIds:
        decisions.append(f"selected_experiences={len(trip.selectedExperienceIds)}")
    return decisions


class StateManager:
    """Validates and persists authoritative agent state per owner/session/trip."""

    def __init__(self, db: Any) -> None:
        self._db = db

    async def load_user_state(
        self,
        owner: str,
        preferences: Preferences | None = None,
        trip: Trip | None = None,
    ) -> UserMemoryState:
        raw = await self._db.load_user_state(owner)
        state = UserMemoryState.model_validate(raw) if raw else UserMemoryState()
        if preferences is not None:
            state.preferredLanguage = preferences.preferredLanguage
            if preferences.dietary and preferences.dietary != "No restriction":
                state.dietaryRequirements = preferences.dietary
            if preferences.accessibility and preferences.accessibility != "Standard access":
                state.accessibilityRequirements = preferences.accessibility
            if preferences.interests:
                state.travelInterests = list(
                    dict.fromkeys([*state.travelInterests, *preferences.interests])
                )[:20]
        if trip is not None and trip.budgetPerPerson:
            state.budgetPreferences = f"Around INR {trip.budgetPerPerson:,} per person"
        return state

    async def commit_user_preferences(
        self,
        owner: str,
        *,
        preferred_name: str | None = None,
        communication_style: str | None = None,
        preferred_language: str | None = None,
        travel_interests: list[str] | None = None,
        budget_preferences: str | None = None,
        accommodation_preferences: str | None = None,
        transportation_preferences: str | None = None,
        dietary_requirements: str | None = None,
        accessibility_requirements: str | None = None,
        confirmed_fact: tuple[str, str] | None = None,
        inferred_hint: tuple[str, str] | None = None,
    ) -> UserMemoryState:
        state = await self.load_user_state(owner)
        if preferred_name:
            state.preferredName = preferred_name.strip()[:100]
        if communication_style:
            state.communicationStyle = communication_style.strip()[:200]
        if preferred_language in LANGUAGE_CODES:
            state.preferredLanguage = preferred_language  # type: ignore[assignment]
        if travel_interests is not None:
            state.travelInterests = list(dict.fromkeys(travel_interests))[:20]
        if budget_preferences:
            state.budgetPreferences = budget_preferences.strip()[:200]
        if accommodation_preferences:
            state.accommodationPreferences = accommodation_preferences.strip()[:200]
        if transportation_preferences:
            state.transportationPreferences = transportation_preferences.strip()[:200]
        if dietary_requirements:
            state.dietaryRequirements = dietary_requirements.strip()[:200]
        if accessibility_requirements:
            state.accessibilityRequirements = accessibility_requirements.strip()[:200]
        if confirmed_fact:
            key, val = confirmed_fact
            state.confirmedPreferences = _merge_facts(
                state.confirmedPreferences, key, val, "confirmed"
            )
            # Promote out of inferred hints once explicitly confirmed.
            state.inferredPreferences = [f for f in state.inferredPreferences if f.key != key]
        if inferred_hint:
            key, val = inferred_hint
            # Never shadow an explicitly confirmed fact with an inferred hint.
            if not any(f.key == key for f in state.confirmedPreferences):
                state.inferredPreferences = _merge_facts(
                    state.inferredPreferences, key, val, "inferred"
                )
        state.revision += 1
        state.updatedAt = utc_now_iso()
        await self._db.save_user_state(owner, state.model_dump(), state.revision)
        return state

    async def load_goal(
        self, owner: str, trip: Trip, *, destination_name: str | None = None
    ) -> GoalState:
        raw = await self._db.load_goal(owner, trip.id)
        if raw:
            return GoalState.model_validate(raw)
        dest_label = (
            destination_name
            or trip.destinationName
            or (
                (get_destination(trip.destinationId) or {}).get("name")
                if trip.destinationId
                else None
            )
            or (trip.destinationId.replace("-", " ").title() if trip.destinationId else None)
        )
        objective = (
            f"Plan a {trip.days}-day trip to {dest_label} "
            f"from {trip.origin} for {trip.travellers} traveller(s)"
            if dest_label
            else "Discover and plan a personalized trip"
        )
        return GoalState(
            taskId=f"task_{trip.id}",
            tripId=trip.id,
            primaryObjective=objective,
            subgoals=[
                "Confirm destination, dates, and travellers",
                "Gather transport, stay, weather, and activity options",
                "Build a conflict-free itinerary and INR budget estimate",
            ],
            successCriteria=[
                "All costs calculated deterministically from validated options",
                "Estimates clearly distinguished from verified live quotes",
                "Booking previews require explicit manual approval",
            ],
            hardConstraints=[f"Budget <= INR {trip.budgetPerPerson:,} per person"],
            requiredInformation=_derive_missing_info(trip),
            confirmedDecisions=_derive_confirmed_decisions(trip),
            completionConditions=[
                "Itinerary reviewed or saved to journal",
                "Any sample preview explicitly approved or dismissed",
            ],
            revision=1,
        )

    async def commit_goal_from_trip(
        self,
        owner: str,
        trip: Trip,
        preferences: Preferences | None = None,
        *,
        destination_name: str | None = None,
        objective_override: str | None = None,
        revision: int | None = None,
    ) -> GoalState:
        dest_label = (
            destination_name
            or trip.destinationName
            or (
                (get_destination(trip.destinationId) or {}).get("name")
                if trip.destinationId
                else None
            )
            or (trip.destinationId.replace("-", " ").title() if trip.destinationId else None)
        )
        current = await self.load_goal(owner, trip, destination_name=dest_label)
        next_rev = max(current.revision + 1, revision or 0)
        objective = objective_override or (
            f"Plan a {trip.days}-day trip to {dest_label} "
            f"from {trip.origin} for {trip.travellers} traveller(s)"
            if dest_label
            else "Discover and plan a personalized trip"
        )
        hard: list[str] = [f"Budget <= INR {trip.budgetPerPerson:,} per person"]
        if preferences:
            if preferences.dietary and preferences.dietary != "No restriction":
                hard.append(f"Dietary: {preferences.dietary}")
            if preferences.accessibility and preferences.accessibility != "Standard access":
                hard.append(f"Accessibility: {preferences.accessibility}")
        soft = [f"Interest: {cat}" for cat in (preferences.interests if preferences else [])]
        updated = current.model_copy(
            update={
                "primaryObjective": objective[:400],
                "hardConstraints": hard[:20],
                "softPreferences": soft[:20],
                "requiredInformation": _derive_missing_info(trip),
                "confirmedDecisions": _derive_confirmed_decisions(trip),
                "revision": next_rev,
                "updatedAt": utc_now_iso(),
            }
        )
        await self._db.save_goal(owner, trip.id, updated.taskId, updated.model_dump(), next_rev)
        return updated

    async def load_progress(
        self, owner: str, session_id: str, trip: Trip, *, task_id: str | None = None
    ) -> ProgressState:
        raw = await self._db.load_progress(owner, session_id, trip.id)
        if raw:
            return ProgressState.model_validate(raw)
        return ProgressState(
            taskId=task_id or f"task_{trip.id}",
            sessionId=session_id,
            tripId=trip.id,
            missingInformation=_derive_missing_info(trip),
            stateRevision=1,
        )

    async def commit_progress(
        self,
        owner: str,
        progress: ProgressState,
        *,
        stage: ProgressStage | None = None,
        completed_action: str | None = None,
        pending_actions: list[str] | None = None,
        active_tools: list[str] | None = None,
        evidence_ref: str | None = None,
        missing_info: list[str] | None = None,
        error: str | None = None,
        approval: ApprovalRecord | None = None,
        next_action: str | None = None,
        booking_status: BookingStatus | None = None,
        interrupted: bool | None = None,
        min_revision: int | None = None,
    ) -> ProgressState:
        if stage is not None:
            progress.stage = stage
        if completed_action:
            progress.completedActions = [*progress.completedActions, completed_action[:200]][-50:]
        if pending_actions is not None:
            progress.pendingActions = pending_actions[:30]
        if active_tools is not None:
            progress.activeToolExecutions = active_tools[:20]
        if evidence_ref and evidence_ref not in progress.retrievedEvidenceRefs:
            progress.retrievedEvidenceRefs = [*progress.retrievedEvidenceRefs, evidence_ref][-40:]
        if missing_info is not None:
            progress.missingInformation = missing_info[:20]
        if error:
            progress.errorsAndBlockers = [*progress.errorsAndBlockers, error[:300]][-20:]
        if approval is not None:
            others = [a for a in progress.pendingApprovals if a.approvalId != approval.approvalId]
            progress.pendingApprovals = [*others, approval][-10:]
        if next_action is not None:
            progress.nextAction = next_action[:240]
        if booking_status is not None:
            progress.bookingStatus = booking_status
        if interrupted is not None:
            progress.interrupted = interrupted
        progress.stateRevision = max(progress.stateRevision + 1, min_revision or 0)
        progress.lastUpdatedAt = utc_now_iso()
        await self._db.save_progress(
            owner,
            progress.sessionId,
            progress.tripId,
            progress.taskId,
            progress.model_dump(),
            progress.stateRevision,
        )
        return progress

    async def mark_interrupted(
        self, owner: str, session_id: str, trip: Trip, reason: str
    ) -> ProgressState:
        progress = await self.load_progress(owner, session_id, trip)
        return await self.commit_progress(
            owner,
            progress,
            stage="interrupted",
            active_tools=[],
            interrupted=True,
            error=reason,
            next_action="Resume interrupted turn or accept latest user instruction",
        )

    async def record_evidence(
        self,
        owner: str,
        session_id: str,
        trip_id: str,
        *,
        tool_name: str,
        source: str,
        summary: str,
        revision: int,
        tier: str = "estimated",
        data: dict[str, Any] | None = None,
        current_revision: int | None = None,
    ) -> tuple[ResearchEvidence, bool]:
        """Persist research evidence; rejects stale writes when ``revision < current_revision``."""
        digest = hashlib.sha256(f"{tool_name}:{source}:{summary}".encode()).hexdigest()[:16]
        evidence_id = f"ev_{trip_id}_{tool_name}_{digest}"
        is_stale = current_revision is not None and revision < current_revision
        allowed_tiers = (
            "live_priced",
            "live_open",
            "sandbox",
            "catalog",
            "estimated",
            "unavailable",
        )
        ev = ResearchEvidence(
            evidenceId=evidence_id,
            toolName=tool_name,
            source=source[:160],
            tier=tier if tier in allowed_tiers else "estimated",  # type: ignore[arg-type]
            summary=summary[:500],
            data=data or {},
            contentHash=digest,
            revision=revision,
            stale=is_stale,
        )
        if is_stale:
            return ev, False
        await self._db.save_evidence(
            evidence_id,
            owner,
            session_id,
            trip_id,
            tool_name,
            revision,
            ev.model_dump(),
        )
        return ev, True

    async def load_authoritative_state(
        self,
        owner: str,
        snapshot: Snapshot,
    ) -> AuthoritativeState:
        user = await self.load_user_state(owner, snapshot.preferences, snapshot.trip)
        goal = await self.load_goal(owner, snapshot.trip)
        progress = await self.load_progress(
            owner, snapshot.sessionId, snapshot.trip, task_id=goal.taskId
        )
        raw_evidence = await self._db.list_evidence(owner, snapshot.trip.id, limit=30)
        raw_execs = await self._db.list_tool_executions(
            owner, snapshot.sessionId, snapshot.trip.id, limit=20
        )
        current_rev = max(snapshot.stateRevision, progress.stateRevision)
        evidence: list[ResearchEvidence] = []
        for item in raw_evidence:
            parsed = ResearchEvidence.model_validate(item)
            if parsed.revision < current_rev - 5:
                parsed.stale = True
            evidence.append(parsed)
        execs = [ToolExecutionRecord.model_validate(item) for item in raw_execs]
        dest = get_destination(snapshot.trip.destinationId)
        dest_name = (
            snapshot.destinationName
            or snapshot.trip.destinationName
            or (dest.get("name") if dest else None)
        )
        is_dynamic = bool(
            snapshot.isDynamicDestination
            if snapshot.isDynamicDestination is not None
            else (snapshot.trip.destinationId and snapshot.trip.destinationId not in PLACES)
        )
        budget_summary = ""
        if isinstance(snapshot.budget, dict) and snapshot.budget.get("totalPerPerson") is not None:
            total = snapshot.budget.get("totalPerPerson")
            over = snapshot.budget.get("isOverBudget")
            delta = snapshot.budget.get("deltaFromTarget")
            budget_summary = (
                f"INR {total:,}/person (target INR {snapshot.trip.budgetPerPerson:,})"
                if isinstance(total, (int, float))
                else ""
            )
            if over and isinstance(delta, (int, float)):
                budget_summary += f" OVER by INR {abs(round(delta)):,}"
        pricing_src = snapshot.loadedPricingSummary or (
            dest.get("pricingSummary") if dest else None
        )
        pricing_summary = ""
        if isinstance(pricing_src, dict):
            parts = []
            for cap, info in list(pricing_src.items())[:6]:
                if isinstance(info, dict):
                    st = info.get("status") or ("sandbox" if info.get("isSandbox") else "estimate")
                    prov = info.get("provider") or ""
                    parts.append(f"{cap}:{st}" + (f"({prov})" if prov else ""))
            pricing_summary = ", ".join(parts)
        highlights = ""
        if dest and dest.get("experiences"):
            exps = [f"{e.get('id')}:{e.get('title')}" for e in dest["experiences"][:10]]
            highlights = "; ".join(exps)
        pool_parts = []
        for cap, info in pool.summary_by_capability().items():
            best = info.get("best") or "none"
            tier = info.get("bestTier") or "unavailable"
            pool_parts.append(f"{cap}={best}({tier})")
        return AuthoritativeState(
            owner=owner,
            sessionId=snapshot.sessionId,
            tripId=snapshot.trip.id,
            user=user,
            goal=goal,
            progress=progress,
            evidence=evidence,
            toolExecutions=execs,
            view=snapshot.view,
            phase=snapshot.phase,
            destinationName=dest_name,
            isDynamicDestination=is_dynamic,
            pendingConfirmationId=snapshot.pendingConfirmationId,
            budgetSummary=budget_summary,
            pricingSummary=pricing_summary,
            servicePoolSummary=", ".join(pool_parts),
            activeDestinationHighlights=highlights,
            availableViews=list(
                snapshot.availableViews
                or ["explore", "map", "tickets", "stays", "itinerary", "journal"]
            ),
        )

    @staticmethod
    def render_markdown_bundle(state: AuthoritativeState) -> dict[str, str]:
        return {
            "USER.md": render_user_md(state.user),
            "GOAL.md": render_goal_md(state.goal),
            "PROGRESS.md": render_progress_md(state.progress),
        }
