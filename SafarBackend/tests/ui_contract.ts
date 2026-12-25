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

  // Verify dynamic non-catalog destination, provenance, and the 3 new UI actions.
  const store = useSafarStore.getState;
  store().resetTrip();
  const sid = store().agent.sessionId;
  const retrievedAt = new Date().toISOString();
  const dynamicDest = DestinationProfileSchema.parse({
    id: 'kyoto-test',
    name: 'Kyoto',
    region: 'Kansai',
    country: 'Japan',
    countryCode: 'JP',
    coords: { lat: 35.0116, lng: 135.7681 },
    coordLabel: '35.01° N, 135.77° E',
    tagline: 'Cedar temples and quiet gardens.',
    heroImage: '/images/destination-default.svg',
    galleryImages: ['/images/destination-default.svg'],
    idealFor: ['culture', 'calm'],
    distanceFromDelhiKm: 5400,
    distanceFromOriginKm: 5400,
    typicalWeekendBudget: 68000,
    defaultDays: 4,
    bestMonths: ['April', 'October'],
    isDynamic: true,
    weather: {
      default: {
        monthLabel: 'April',
        tempLow: 11,
        tempHigh: 21,
        summary: 'Mild spring skies',
        crowdNote: 'Arrive early',
        confidence: 'verified',
        source: 'Open-Meteo',
        retrievedAt,
        provenance: {
          status: 'open',
          provider: 'Open-Meteo',
          source: 'Archive',
          isSandbox: false,
          retrievedAt,
        },
      },
    },
    localFoodNote: 'Soba and matcha',
    dietaryNote: 'Vegetarian options available',
    accessibilityNote: 'Flat riverside paths',
    transportOptions: [],
    stayOptions: [],
    experiences: [],
    packingBase: [],
    keywords: ['kyoto'],
    visualCue: 'Torii gates',
  });

  // Empty dynamic options must never crash computeBudget, and switching clears stale steps/weather.
  store().patchResearch({
    steps: [{ id: 'old', label: 'Old', detail: 'Old detail', status: 'done' }],
    weather: { monthLabel: 'Old', tempLow: 1, tempHigh: 2, summary: 'Old', crowdNote: 'Old', confidence: 'sample' },
  });
  assert.equal((await dispatchAgentEvent({
    eventId: 'dyn_set', sessionId: sid, timestamp: retrievedAt, source: 'ws',
    type: 'agent.action', action: 'setDestination',
    payload: { destinationId: 'kyoto-test', destination: dynamicDest, phase: 'discovery', view: 'explore' },
  })).accepted, true);
  assert.equal(store().research.steps.length, 0);
  assert.equal(store().research.weather?.monthLabel, 'April');
  assert.equal(computeBudget(store().trip, store().research.destinationsById).transportPerPerson, 0);

  // setExperienceResults must also upsert into destinationsById.
  const exp = {
    id: 'kyoto-exp-1', destinationId: 'kyoto-test', title: 'Fushimi Inari', category: 'culture',
    summary: 'Dawn torii walk', rationale: 'Quiet light', duration: '2h', costPerPerson: 0,
    costLabel: 'Free', confidence: 'verified', effort: 'Moderate', bestTime: '06:30',
    coords: { lat: 34.9671, lng: 135.7727 }, image: '/images/destination-default.svg',
    tags: ['Fushimi'], dayHint: 1, slotHint: '06:30',
    provenance: { status: 'open', provider: 'OSM Overpass', source: 'Open POI', isSandbox: false, retrievedAt },
  };
  assert.equal((await dispatchAgentEvent({
    eventId: 'dyn_exp', sessionId: sid, timestamp: retrievedAt, source: 'ws',
    type: 'agent.action', action: 'setExperienceResults',
    payload: { experiences: [exp], selectedIds: ['kyoto-exp-1'], status: 'success' },
  })).accepted, true);
  assert.equal(store().research.destinationsById['kyoto-test'].experiences.length, 1);

  // patchDestinationMeta merges gallery/tagline/pricingSummary without clobbering.
  assert.equal((await dispatchAgentEvent({
    eventId: 'dyn_meta', sessionId: sid, timestamp: retrievedAt, source: 'ws',
    type: 'agent.action', action: 'patchDestinationMeta',
    payload: {
      destinationId: 'kyoto-test',
      tagline: 'Spring lanterns and cedar trails.',
      gallery: ['/images/destination-default.svg', '/images/tokyo.svg'],
      pricingSummary: { flights: { status: 'sandbox', provider: 'Duffel Sandbox', isSandbox: true, retrievedAt } },
    },
  })).accepted, true);
  assert.equal(store().research.destinationsById['kyoto-test'].tagline, 'Spring lanterns and cedar trails.');
  assert.equal(store().research.destinationsById['kyoto-test'].galleryImages.length, 2);

  // navigateView + highlightCard drive views and highlighted card target cleanly.
  assert.equal((await dispatchAgentEvent({
    eventId: 'dyn_nav', sessionId: sid, timestamp: retrievedAt, source: 'ws',
    type: 'agent.action', action: 'navigateView',
    payload: { view: 'stays', reason: 'Inspect stays' },
  })).accepted, true);
  assert.equal(store().trip.view, 'stays');
  assert.equal((await dispatchAgentEvent({
    eventId: 'dyn_hi', sessionId: sid, timestamp: retrievedAt, source: 'ws',
    type: 'agent.action', action: 'highlightCard',
    payload: { targetId: 'kyoto-exp-1', kind: 'experience', view: 'explore' },
  })).accepted, true);
  assert.equal(store().trip.view, 'explore');
  assert.equal(store().map.highlightedTargetId, 'kyoto-exp-1');
  assert.equal(store().serializeWorkspaceState().isDynamicDestination, true);
  assert.equal(store().serializeWorkspaceState().highlightedTargetId, 'kyoto-exp-1');
  assert.deepEqual(store().serializeWorkspaceState().shownExperienceIds, ['kyoto-exp-1']);
}
main().catch(error => { console.error(error); process.exitCode = 1; });
