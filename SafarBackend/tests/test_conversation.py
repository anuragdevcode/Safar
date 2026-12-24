"""Offline checks. No HTTP client, microphone, provider or live travel lookup."""

import asyncio

from safar.agent.language import decide
from safar.models import Intent, Message, Snapshot, Trip
from safar.storage import Store


def snapshot(session="session", trip="trip"):
    return Snapshot(sessionId=session, stateRevision=0, trip=Trip(id=trip))


def test_voice_and_chat_share_bounded_trip_memory(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/memory.sqlite")

    async def scenario():
        store = Store()
        s = snapshot()
        for n in range(14):
            i = Intent(
                type="user.voice" if n % 2 else "user.message",
                sessionId=s.sessionId,
                intentId=f"i{n}",
                turnId=f"t{n}",
                stateRevision=n,
                payload={"text": f"message {n}"},
            )
            events = [{"type": "agent.message.complete", "text": f"reply {n}"}]
            await store.finish(i, events, s.trip.id, await store.history(s))
            await store.finish(i, events, s.trip.id, await store.history(s))
        store.engine.dispose()
        # Reopening the database keeps history even when the client omits it.
        store = Store()
        messages = await store.history(s)
        assert len(messages) == 24
        assert messages[0] == {"role": "user", "text": "message 2"}
        assert messages[-1] == {"role": "safar", "text": "reply 13"}
        assert not await store.history(snapshot(trip="other"))
        assert not await store.history(snapshot(session="other"))
        i.intentId = "partial"
        await store.finish(
            i, [{"type": "agent.message.delta", "delta": "cut"}], s.trip.id, messages
        )
        assert await store.history(s) == messages
        s.recentConversation = [Message(role="user", text="old copy")]
        assert await store.history(s) == messages
        monkeypatch.setattr("safar.storage.time.time", lambda: 9_999_999_999)
        store.cleanup()
        assert not await store.history(snapshot())
        store.engine.dispose()

    asyncio.run(scenario())


def test_short_answers_follow_the_question():
    async def answer(text, question):
        history = [{"role": "safar", "text": question}]
        decision, _ = await decide(None, text, snapshot(), history)
        return decision

    assert asyncio.run(answer("Four.", "How many people are travelling?")).travellers == 4
    assert asyncio.run(answer("चार", "कितने दिन?")).days == 4
    assert asyncio.run(answer("6,000", "What's your budget per person?")).budgetPerPerson == 6000
    assert asyncio.run(answer("Four", "How many days?")).travellers is None
    assert asyncio.run(answer("four", "Is that right?")).days is None
