// Bundle with the existing UI toolchain and run the actual Zod + Zustand event consumer.
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { dispatchAgentEvent } from '../../SafarUI/src/services/eventDispatcher';
import { useSafarStore } from '../../SafarUI/src/store/useSafarStore';
import { computeBudget } from '../../SafarUI/src/services/budget';
import { DestinationProfileSchema } from '../../SafarUI/src/schemas/events';
import { DESTINATIONS } from '../../SafarUI/src/data/destinations';

async function main() {
  Object.assign(globalThis, { window: new EventTarget() });
  const { journeys, costs } = JSON.parse(readFileSync(0, 'utf8'));
  for (const dest of Object.values(DESTINATIONS)) DestinationProfileSchema.parse(dest);
  for (const { trip, expected } of costs) assert.deepEqual(computeBudget(trip), expected);
  for (const [place, events] of Object.entries(journeys) as [string, any[]][]) {
    const store = useSafarStore.getState;
    store().resetTrip();
    const first = events[0];
    store().patchAgent({sessionId: first.sessionId, activeTurnId: first.turnId, stateRevision: first.stateRevision});
    for (const event of events) {
      const result = await dispatchAgentEvent(event);
      assert.ok(result.accepted, place + ' ' + event.action + ' ' + result.reason);
    }
    assert.equal(store().trip.destinationId, place);
    assert.equal(store().trip.travellers, 4);
    assert.equal(store().trip.days, 4);
    assert.equal(store().trip.view, 'itinerary');
    assert.equal(store().research.status, 'success');
    assert.equal(store().agent.status, 'idle');
    assert.equal(store().trip.customItinerary?.at(-1)?.day, 4);
    assert.equal((await dispatchAgentEvent(first)).reason, 'duplicate_event_id');
    store().commitTrip({ travellers: 3 }, 'Manual edit');
    const stale = await dispatchAgentEvent({ ...first, eventId: 'late_'+place, type: 'agent.action',
      action: 'updateTripDetails', payload: {travellers: 10} });
    assert.equal(stale.reason, 'stale_revision');
    assert.equal(store().trip.travellers, 3);
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
