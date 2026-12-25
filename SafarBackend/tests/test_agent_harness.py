"""Comprehensive tests for Safar's file-based, DB-authoritative agent harness."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from safar.agent import (
    AgentHarness,
    ContextBudget,
    ContextBuilder,
    HarnessRequest,
    MemoryManager,
    StateManager,
    ToolAuthorizationError,
    ToolContext,
    ToolExecutionError,
    ToolRegistry,
    build_default_tool_registry,
    compact_conversation,
    deduplicate_evidence,
    estimate_tokens,
)
from safar.agent.llm_provider import LLMResponse, ToolCallRequest
from safar.agent.schemas import ResearchEvidence
from safar.agent.tool_registry import EmptyInput, ToolSpec
from safar.main import app
from safar.models import Preferences, Snapshot, Trip
from safar.storage import Store


def _make_store(tmp_path, monkeypatch) -> Store:
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/harness.sqlite")
    monkeypatch.setenv("SAFAR_ENABLE_SARVAM", "false")
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "false")
    return Store()


def _snapshot(
    sid: str = "sess_1",
    trip_id: str = "trip_1",
    *,
    dest: str | None = "rishikesh",
    days: int = 3,
    budget: int = 6000,
    rev: int = 2,
    dietary: str = "No restriction",
) -> Snapshot:
    return Snapshot(
        sessionId=sid,
        stateRevision=rev,
        trip=Trip(
            id=trip_id,
            destinationId=dest,
            days=days,
            budgetPerPerson=budget,
            travellers=4,
            month="March",
            transportMode="bus",
            stayStyle="camp",
        ),
        preferences=Preferences(interests=["trek", "food"], dietary=dietary),
    )


def test_context_construction_and_token_budget_enforcement(tmp_path, monkeypatch):
    store = _make_store(tmp_path, monkeypatch)

    async def run():
        mgr = StateManager(store)
        snap = _snapshot()
        await mgr.commit_goal_from_trip("alice", snap.trip, snap.preferences, revision=2)
        state = await mgr.load_authoritative_state("alice", snap)
        state.evidence = [
            ResearchEvidence(
                evidenceId="ev_1",
                toolName="get_weather",
                source="Open-Meteo",
                summary="March mild weather 15-26C",
                revision=2,
            ),
            ResearchEvidence(
                evidenceId="ev_2",
                toolName="get_weather",
                source="Open-Meteo",
                summary="March mild weather 15-26C",
                revision=3,
            ),
            ResearchEvidence(
                evidenceId="ev_stale",
                toolName="get_weather",
                source="Old",
                summary="Stale reading",
                revision=1,
                stale=True,
            ),
        ]
        builder = ContextBuilder()
        tight_budget = ContextBudget(
            max_context_tokens=1600,
            response_reserve_tokens=300,
            tool_call_reserve_tokens=200,
            conversation_budget_tokens=250,
            evidence_budget_tokens=150,
            tools_budget_tokens=150,
            memory_budget_tokens=100,
        )
        long_convo = [{"role": "user", "text": "x " * 120} for _ in range(12)]
        ctx = builder.build(
            user_message="Check weather and adjust day two.",
            state=state,
            conversation=long_convo,
            tool_schemas=build_default_tool_registry().select_schemas({"weather"}),
            supplementary_memories=["[supplementary] Old vague preference note." * 8],
            budget=tight_budget,
        )
        # Always-include sections survive tight budgets.
        for must_have in ("ROLE.md", "RULES.md", "GOAL.md", "PROGRESS.md"):
            assert must_have in ctx.included_sections
        assert ctx.token_estimate <= tight_budget.input_budget + estimate_tokens("user:") + 10
        assert ctx.reserved_tokens == 500
        # Only relevant weather tool schema loaded (not unrelated playlist/booking tools).
        if ctx.tool_names:
            assert "get_weather" in ctx.tool_names
            assert "confirm_sample_booking" not in ctx.tool_names
        # Deduplication removes duplicate and stale evidence.
        deduped = deduplicate_evidence(state.evidence)
        assert len(deduped) == 1
        assert deduped[0].revision == 3

    asyncio.run(run())


def test_conversation_compaction_keeps_recent_and_bounds_tokens():
    history = [
        {"role": "user" if i % 2 == 0 else "safar", "text": f"Turn {i} planning details " * 8}
        for i in range(16)
    ]
    res = compact_conversation(history, max_tokens=260, keep_recent=4, max_summary_tokens=90)
    assert res.summary.startswith("Supplementary earlier dialogue summary")
    assert len(res.recent) <= 4
    assert res.dropped_count >= 12
    assert res.token_estimate <= 265


def test_state_persistence_restoration_and_summary_deletion(tmp_path, monkeypatch):
    store = _make_store(tmp_path, monkeypatch)

    async def run():
        mgr = StateManager(store)
        mem = MemoryManager(store)
        snap = _snapshot(dest="rishikesh", days=4, budget=8500, rev=5)

        await mgr.commit_user_preferences(
            "owner_a",
            preferred_name="Anurag",
            dietary_requirements="Vegetarian",
            confirmed_fact=("pace", "Relaxed mornings"),
            inferred_hint=("pace", "Fast-paced"),  # Must NOT shadow confirmed fact.
        )
        goal = await mgr.commit_goal_from_trip("owner_a", snap.trip, snap.preferences, revision=5)
        prog = await mgr.load_progress("owner_a", snap.sessionId, snap.trip, task_id=goal.taskId)
        await mgr.commit_progress(
            "owner_a",
            prog,
            stage="researching",
            completed_action="tool:get_weather",
            evidence_ref="ev_weather_5",
            min_revision=5,
        )
        await mem.save_summary(
            "owner_a",
            snap.trip.id,
            "Earlier chat talked about Jaipur for 2 days with budget INR 4,000.",
            revision=2,
        )

        # Simulate brand-new Store connection / restart against the same DB.
        reopened = Store()
        mgr2 = StateManager(reopened)
        mem2 = MemoryManager(reopened)

        restored = await mgr2.load_authoritative_state("owner_a", snap)
        assert restored.user.preferredName == "Anurag"
        assert restored.user.dietaryRequirements == "Vegetarian"
        assert any(
            f.key == "pace" and f.value == "Relaxed mornings"
            for f in restored.user.confirmedPreferences
        )
        assert not any(f.key == "pace" for f in restored.user.inferredPreferences)
        assert "destination=rishikesh" in restored.goal.confirmedDecisions
        assert "days=4" in restored.goal.confirmedDecisions
        assert restored.progress.stage == "researching"
        assert "tool:get_weather" in restored.progress.completedActions

        # Reconciling conflicting supplementary summary flags contradictions without mutating state.
        memories = await mem2.list_memories("owner_a", snap.trip.id)
        notes, conflicts = mem2.reconcile_with_authoritative(memories, restored)
        assert conflicts
        assert any("conflicted" in n for n in notes)

        # Deleting the entire conversation summary MUST leave trip, decisions, goal, and progress intact.
        deleted = await mem2.delete_summaries("owner_a", snap.trip.id)
        assert deleted == 1
        assert await mem2.list_memories("owner_a", snap.trip.id) == []

        after = await mgr2.load_authoritative_state("owner_a", snap)
        assert after.goal.confirmedDecisions == restored.goal.confirmedDecisions
        assert after.goal.primaryObjective == restored.goal.primaryObjective
        assert after.progress.completedActions == restored.progress.completedActions
        assert after.user.preferredName == "Anurag"

    asyncio.run(run())


def test_user_preference_promotion_and_updates(tmp_path, monkeypatch):
    store = _make_store(tmp_path, monkeypatch)

    async def run():
        mgr = StateManager(store)
        s1 = await mgr.commit_user_preferences(
            "owner_p", inferred_hint=("room", "Shared hostel dorm")
        )
        assert any(f.key == "room" for f in s1.inferredPreferences)
        s2 = await mgr.commit_user_preferences(
            "owner_p", confirmed_fact=("room", "Private quiet room")
        )
        assert any(
            f.key == "room" and f.value == "Private quiet room" for f in s2.confirmedPreferences
        )
        assert not any(f.key == "room" for f in s2.inferredPreferences)
        md = mgr.render_markdown_bundle(await mgr.load_authoritative_state("owner_p", _snapshot()))[
            "USER.md"
        ]
        assert "Private quiet room" in md

    asyncio.run(run())


def test_tool_permissions_confirmation_and_validation(tmp_path, monkeypatch):
    store = _make_store(tmp_path, monkeypatch)

    async def run():
        reg = build_default_tool_registry(db=store)
        # Unknown tool denied.
        with pytest.raises(ToolAuthorizationError):
            await reg.execute("drop_database", {}, ToolContext("u1", "s1", "t1", 1))
        # Missing irreversible_booking permission denied.
        with pytest.raises(ToolAuthorizationError):
            await reg.execute(
                "confirm_sample_booking",
                {"confirmationId": "tok_1", "approved": True},
                ToolContext("u1", "s1", "t1", 1, granted_permissions=frozenset({"read_only"})),
            )
        # Permission granted, but explicit confirmation=False still denied!
        with pytest.raises(ToolAuthorizationError):
            await reg.execute(
                "confirm_sample_booking",
                {"confirmationId": "tok_1", "approved": True},
                ToolContext(
                    "u1",
                    "s1",
                    "t1",
                    1,
                    granted_permissions=frozenset({"read_only", "irreversible_booking"}),
                    confirmed=False,
                ),
            )
        # Invalid Pydantic arguments rejected.
        with pytest.raises(ToolExecutionError):
            await reg.execute(
                "search_places",
                {"budget": -100, "interests": [], "month": "March"},
                ToolContext("u1", "s1", "t1", 1),
            )
        # Explicitly confirmed booking succeeds.
        res, rec, replayed = await reg.execute(
            "confirm_sample_booking",
            {"confirmationId": "tok_1", "approved": True},
            ToolContext(
                "u1",
                "s1",
                "t1",
                1,
                granted_permissions=frozenset({"read_only", "irreversible_booking"}),
                confirmed=True,
            ),
        )
        assert res["approved"] is True
        assert rec.status == "succeeded"
        assert replayed is False

    asyncio.run(run())


def test_duplicate_side_effect_prevention_and_stale_result_rejection(tmp_path, monkeypatch):
    store = _make_store(tmp_path, monkeypatch)

    async def run():
        calls = 0

        async def side_effect_fn():
            nonlocal calls
            calls += 1
            return {"source": "internal", "count": calls}

        reg = ToolRegistry(db=store)
        reg.register(
            ToolSpec(
                name="record_choice",
                description="Side-effecting test tool",
                input_model=EmptyInput,
                permission="state_write",
                side_effect=True,
                requires_confirmation=False,
                kind="python",
                handler=side_effect_fn,
            )
        )
        ctx = ToolContext("u1", "s1", "t1", revision=4)
        first, _, replayed1 = await reg.execute("record_choice", {}, ctx)
        second, _, replayed2 = await reg.execute("record_choice", {}, ctx)
        assert first == second == {"source": "internal", "count": 1}
        assert replayed1 is False and replayed2 is True
        assert calls == 1

        # Stale tool execution skipped when state revision moved ahead.
        stale_ctx = ToolContext("u1", "s1", "t1", revision=2, current_revision_fn=lambda: 7)
        res, rec, _ = await reg.execute("record_choice", {}, stale_ctx)
        assert res == {}
        assert rec.status == "skipped"

        # Stale evidence rejected by StateManager.
        mgr = StateManager(store)
        _ev, stored = await mgr.record_evidence(
            "u1",
            "s1",
            "t1",
            tool_name="get_weather",
            source="Open-Meteo",
            summary="Old weather",
            revision=2,
            current_revision=5,
        )
        assert stored is False

    asyncio.run(run())


def test_interrupted_task_recovery_and_concurrent_user_isolation(tmp_path, monkeypatch):
    store = _make_store(tmp_path, monkeypatch)

    async def run():
        mgr = StateManager(store)
        snap_a = _snapshot(sid="s_a", trip_id="t_shared", dest="jaipur", days=2, budget=5000, rev=2)
        snap_b = _snapshot(
            sid="s_b", trip_id="t_shared", dest="gokarna", days=5, budget=14000, rev=2
        )

        await mgr.commit_user_preferences("user_a", preferred_name="Asha")
        await mgr.commit_user_preferences("user_b", preferred_name="Rohan")
        await mgr.commit_goal_from_trip("user_a", snap_a.trip, revision=2)
        await mgr.commit_goal_from_trip("user_b", snap_b.trip, revision=2)

        # Simulate interruption for user_a only.
        await mgr.mark_interrupted("user_a", "s_a", snap_a.trip, "Cancelled during weather check")

        state_a = await mgr.load_authoritative_state("user_a", snap_a)
        state_b = await mgr.load_authoritative_state("user_b", snap_b)

        assert state_a.user.preferredName == "Asha"
        assert state_b.user.preferredName == "Rohan"
        assert "destination=jaipur" in state_a.goal.confirmedDecisions
        assert "destination=gokarna" in state_b.goal.confirmedDecisions
        assert state_a.progress.interrupted is True
        assert state_a.progress.stage == "interrupted"
        assert state_b.progress.interrupted is False

    asyncio.run(run())


def test_agent_loop_12_step_lifecycle_with_replaceable_llm(tmp_path, monkeypatch):
    store = _make_store(tmp_path, monkeypatch)

    class FakeLLM:
        name = "fake-llm"

        def __init__(self):
            self.step = 0

        async def generate_structured(self, messages, *, temperature=0.1, max_tokens=500):
            self.step += 1
            if self.step == 1:
                return LLMResponse(
                    model=self.name,
                    tool_calls=[
                        ToolCallRequest(
                            name="search_places",
                            arguments={"budget": 6000, "interests": ["trek"], "month": "March"},
                        ),
                        ToolCallRequest(
                            name="confirm_sample_booking",
                            arguments={"confirmationId": "x", "approved": True},
                        ),
                    ],
                )
            return LLMResponse(
                model=self.name,
                structured={"reply": "Rishikesh fits your March trekking budget."},
                text="Rishikesh fits your March trekking budget.",
            )

        async def stream_text(self, messages, *, temperature=0.2, max_tokens=400):
            yield "Rishikesh fits your March trekking budget."

    async def run():
        emitted = []

        async def emit(e):
            emitted.append(e)

        harness = AgentHarness(store, llm=FakeLLM())
        long_history = [{"role": "user", "text": f"msg {i} about weekend trek"} for i in range(8)]
        result = await harness.run_turn(
            HarnessRequest(
                owner="owner_loop",
                session_id="sess_loop",
                user_message="Find me a trek spot",
                snapshot=_snapshot(sid="sess_loop", trip_id="trip_loop", rev=3),
                conversation=long_history,
                intent_categories={"compare", "plan", "booking"},
            ),
            emit=emit,
        )
        assert result.reply == "Rishikesh fits your March trekking budget."
        assert len(result.tool_results) == 1
        assert result.tool_results[0]["tool"] == "search_places"
        assert result.denied_tools == ["confirm_sample_booking"]
        assert result.memory_updated is True
        assert any(e["status"] == "idle" for e in emitted)

    asyncio.run(run())


def test_agent_state_endpoint_returns_dynamic_markdown_isolated_per_owner(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/api_state.sqlite")
    monkeypatch.delenv("SAFAR_ENABLE_SARVAM", raising=False)
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "false")
    with TestClient(app) as client:
        r = client.post(
            "/api/sessions",
            json={
                "snapshot": {
                    "sessionId": "pending",
                    "stateRevision": 1,
                    "trip": {"id": "state-trip"},
                }
            },
        )
        sid = r.json()["sessionId"]
        resp = client.get(f"/api/sessions/{sid}/agent-state")
        assert resp.status_code == 200
        docs = resp.json()["documents"]
        assert "USER.md" in docs and "GOAL.md" in docs and "PROGRESS.md" in docs
        assert "# GOAL.md" in docs["GOAL.md"]

        # Unauthenticated caller must receive 401.
        with TestClient(app) as anon:
            assert anon.get(f"/api/sessions/{sid}/agent-state").status_code == 401


def test_workspace_context_dynamic_memory_and_pricing_freshness(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from safar.agent import clear_dynamic_destinations, register_destination
    from safar.storage import is_pricing_fresh

    store = _make_store(tmp_path, monkeypatch)

    async def run():
        register_destination(
            {
                "id": "kyoto",
                "name": "Kyoto",
                "coords": {"lat": 35.01, "lng": 135.76},
                "experiences": [{"id": "exp-fushimi", "title": "Fushimi Inari"}],
                "pricingSummary": {"flights": {"status": "sandbox", "provider": "Duffel"}},
            }
        )
        try:
            mgr = StateManager(store)
            mem = MemoryManager(store)
            snap = Snapshot(
                sessionId="sess_dyn",
                stateRevision=3,
                view="tickets",
                phase="research",
                destinationName="Kyoto",
                isDynamicDestination=True,
                pendingConfirmationId="tok_1",
                budget={"totalPerPerson": 55000, "isOverBudget": True, "deltaFromTarget": -5000},
                trip=Trip(id="trip_dyn", destinationId="kyoto", days=4, budgetPerPerson=50000),
            )
            state = await mgr.load_authoritative_state("owner_dyn", snap)
            assert state.destinationName == "Kyoto"
            assert state.view == "tickets"
            assert "OVER by INR 5,000" in state.budgetSummary
            assert "flights:sandbox" in state.pricingSummary

            tools = build_default_tool_registry(db=store)
            selected_names = {t["name"] for t in tools.select_schemas({"plan", "research"})}
            assert {
                "list_service_pool",
                "search_trains",
                "search_buses",
                "propose_trip_update",
            } <= selected_names

            built = ContextBuilder().build(
                user_message="Switch to cheaper stay",
                state=state,
                tool_schemas=tools.select_schemas({"plan", "research"}),
            )
            assert "workspace_state" in built.included_sections
            prompt = built.messages[0]["content"]
            assert "Active view: tickets" in prompt
            assert "exp-fushimi:Fushimi Inari" in prompt
            assert "flights:sandbox" in prompt

            # Dynamic destination conflict check in MemoryManager.
            await mem.save_summary(
                "owner_dyn", "trip_dyn", "Earlier we discussed Jaipur for 4 days.", revision=1
            )
            notes, conflicts = mem.reconcile_with_authoritative(
                await mem.list_memories("owner_dyn", "trip_dyn"), state
            )
            assert conflicts and any("conflicted" in n for n in notes)

            # Separate pricing TTL check.
            fresh_exp = (datetime.now(UTC) + timedelta(minutes=20)).isoformat()
            stale_exp = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
            assert is_pricing_fresh({"isDynamic": True, "pricingExpiresAt": fresh_exp}) is True
            assert is_pricing_fresh({"isDynamic": True, "pricingExpiresAt": stale_exp}) is False
            assert is_pricing_fresh({"isDynamic": True}) is False
            assert is_pricing_fresh({"isDynamic": False}) is True
        finally:
            clear_dynamic_destinations()

    asyncio.run(run())
