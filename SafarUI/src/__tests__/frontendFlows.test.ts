import test from 'node:test';
import assert from 'node:assert/strict';
import { executeUiAction } from '../actions/uiActionRegistry';
import { resolveDisplayEndpoint } from '../components/TransitTicket';
import { getResearchStepMeta } from '../components/ResearchStrip';
import {
  BookingPreviewSchema,
  DestinationProfileSchema,
  PatchDestinationMetaPayloadSchema,
  ProvenanceSchema,
  type WorkspaceStateSnapshot,
} from '../schemas/events';
import { SafarApiClient } from '../services/apiClient';
import { detectBudgetConflict, formatINR } from '../services/budget';
import { useSafarStore } from '../store/useSafarStore';

function makeSnapshot(sessionId: string, stateRevision: number): WorkspaceStateSnapshot {
  const base = useSafarStore.getState().serializeWorkspaceState();
  return { ...base, sessionId, stateRevision };
}

test('ProvenanceSchema and showBookingPreview accept null disclaimer from backend', async () => {
  const rawBackendProvenance: unknown = {
    status: 'estimate',
    provider: 'Safar',
    source: 'Safar estimate',
    isSandbox: false,
    retrievedAt: new Date().toISOString(),
    currencyOriginal: null,
    priceOriginal: null,
    fxRate: null,
    disclaimer: null,
  };
  const parsedProv = ProvenanceSchema.parse(rawBackendProvenance);
  assert.equal(parsedProv.disclaimer, undefined);
  assert.equal(parsedProv.currencyOriginal, undefined);
  assert.equal('disclaimer' in parsedProv, false);

  const preview: unknown = {
    id: 'prev-1',
    destinationName: 'Rishikesh',
    origin: 'Delhi',
    datesLabel: 'February, 3 days',
    travellers: 4,
    items: [
      {
        id: 'transport',
        kind: 'transport' as const,
        label: 'AC Volvo',
        detail: 'Delhi ISBT to Rishikesh round trip',
        amountPerPerson: 1600,
        confidence: 'estimated' as const,
      },
    ],
    totalPerPerson: 19256,
    groupTotal: 77024,
    currency: 'INR' as const,
    confidence: 'estimated' as const,
    provenance: {
      status: 'estimate' as const,
      provider: 'Safar',
      source: 'Safar estimate',
      isSandbox: false,
      retrievedAt: new Date().toISOString(),
      disclaimer: null,
    },
    cancellationPolicy: 'Check terms.',
    disclaimer: 'Sample estimate only.',
  };

  assert.doesNotThrow(() => BookingPreviewSchema.parse(preview));

  const res = await executeUiAction('showBookingPreview', {
    preview,
    status: 'awaiting_confirmation',
  });
  assert.equal(res.ok, true, res.error);
  assert.equal(useSafarStore.getState().booking.preview?.groupTotal, 77024);
  assert.equal(useSafarStore.getState().booking.status, 'awaiting_confirmation');

  // Empty null preview while awaiting_confirmation should not wipe the existing preview
  const preserveRes = await executeUiAction('showBookingPreview', {
    preview: null,
    status: 'awaiting_confirmation',
  });
  assert.equal(preserveRes.ok, true);
  assert.equal(useSafarStore.getState().booking.preview?.id, 'prev-1');
});

test('clearConfirmation and invalidating commitTrip reset awaiting_confirmation statusMessage', () => {
  const store = useSafarStore.getState();
  store.patchUi({
    pendingConfirmation: {
      id: 'conf-1',
      kind: 'booking',
      title: 'Approve this sample estimate?',
      description: '₹77,024 for the group.',
      confirmLabel: 'Approve',
      rejectLabel: 'Cancel',
      irreversible: false,
    },
  });
  store.patchAgent({
    status: 'awaiting_confirmation',
    statusMessage: 'Approve this sample estimate?',
  });

  store.clearConfirmation();
  assert.equal(useSafarStore.getState().ui.pendingConfirmation, null);
  assert.equal(useSafarStore.getState().agent.status, 'idle');
  assert.equal(useSafarStore.getState().agent.statusMessage, '');

  // Also test commitTrip invalidating a pending confirmation
  useSafarStore.getState().patchUi({
    pendingConfirmation: {
      id: 'conf-2',
      kind: 'booking',
      title: 'Approve?',
      description: 'Pending',
      confirmLabel: 'Approve',
      rejectLabel: 'Cancel',
      irreversible: false,
    },
  });
  useSafarStore.getState().patchAgent({
    status: 'awaiting_confirmation',
    statusMessage: 'Review your estimate',
  });
  useSafarStore.getState().commitTrip({ travellers: 6 }, 'Updated travellers');
  assert.equal(useSafarStore.getState().ui.pendingConfirmation, null);
  assert.equal(useSafarStore.getState().agent.status, 'idle');
  assert.equal(useSafarStore.getState().agent.statusMessage, '');
});

test('formatINR and detectBudgetConflict use Indian en-IN lakh/crore grouping', () => {
  assert.equal(formatINR(295214), '₹2,95,214');
  assert.equal(formatINR(1180856), '₹11,80,856');
  assert.equal(formatINR(0), '₹0');
  assert.equal(formatINR(-1250), '-₹1,250');

  const store = useSafarStore.getState();
  const rishikesh = store.research.destinationsById.rishikesh;
  const conflict = detectBudgetConflict(
    {
      ...store.trip,
      destinationId: 'rishikesh',
      travellers: 4,
      days: 3,
      budgetPerPerson: 1000,
      transportMode: 'cab',
      stayStyle: 'camp',
      selectedExperienceIds: rishikesh.experiences.slice(0, 3).map((e) => e.id),
    },
    store.research.destinationsById
  );
  assert.ok(conflict, 'Expected budget conflict');
  assert.match(conflict.reason, /₹[\d,]+/);
  for (const alt of conflict.alternatives) {
    if (alt.patch.budgetPerPerson) {
      assert.ok(alt.label.includes(formatINR(alt.patch.budgetPerPerson)));
    }
  }
});

test('TransitTicket resolveDisplayEndpoint avoids inventing fake airport codes', () => {
  assert.deepEqual(resolveDisplayEndpoint('Delhi IGI (T3)', 'Delhi', 'flight'), {
    primary: 'DEL',
    secondary: 'Delhi IGI (T3)',
    isCode: true,
  });
  assert.deepEqual(resolveDisplayEndpoint('Kansai (KIX)', 'Kyoto', 'flight'), {
    primary: 'KIX',
    secondary: 'Kansai (KIX)',
    isCode: true,
  });
  assert.deepEqual(resolveDisplayEndpoint('KIX', 'Kyoto', 'flight'), {
    primary: 'KIX',
    secondary: 'Kyoto',
    isCode: true,
  });
  assert.deepEqual(resolveDisplayEndpoint('Rishikesh ISBT', 'Rishikesh', 'bus'), {
    primary: 'Rishikesh',
    secondary: 'Rishikesh ISBT',
    isCode: false,
  });
  assert.deepEqual(resolveDisplayEndpoint('RSH', 'Rishikesh', 'bus'), {
    primary: 'Rishikesh',
    secondary: null,
    isCode: false,
  });
  assert.deepEqual(resolveDisplayEndpoint('RSH', 'Rishikesh', 'flight'), {
    primary: 'Rishikesh',
    secondary: null,
    isCode: false,
  });
  assert.deepEqual(resolveDisplayEndpoint('Kyoto Station', 'Kyoto', 'train'), {
    primary: 'Kyoto',
    secondary: 'Kyoto Station',
    isCode: false,
  });
});

test('ResearchStrip getResearchStepMeta deduplicates source when detail starts with source', () => {
  assert.equal(
    getResearchStepMeta({
      id: 'r1',
      label: 'Weather',
      detail: 'Open-Meteo: 18-26°C clear skies',
      source: 'Open-Meteo',
      status: 'done',
    }),
    ''
  );
  assert.equal(
    getResearchStepMeta({
      id: 'r2',
      label: 'Weather',
      detail: '18-26°C clear skies',
      source: 'Open-Meteo',
      status: 'done',
    }),
    'Open-Meteo'
  );
  assert.equal(
    getResearchStepMeta({
      id: 'r3',
      label: 'Weather',
      detail: 'Open-Meteo: fetching',
      source: 'Open-Meteo',
      status: 'active',
    }),
    'Open-Meteo'
  );
});

test('SafarApiClient.syncSnapshot serializes and coalesces overlapping PUT requests', async () => {
  const originalFetch = globalThis.fetch;
  let inFlight = 0;
  let maxInFlight = 0;
  const sentRevisions: number[] = [];
  const resolvers: Array<() => void> = [];

  globalThis.fetch = (async (_url: string | URL | Request, init?: RequestInit) => {
    inFlight += 1;
    maxInFlight = Math.max(maxInFlight, inFlight);
    const body = JSON.parse(String(init?.body ?? '{}')) as { stateRevision: number };
    sentRevisions.push(body.stateRevision);
    await new Promise<void>((resolve) => resolvers.push(resolve));
    inFlight -= 1;
    return new Response(JSON.stringify({ accepted: true }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }) as typeof fetch;

  try {
    const client = new SafarApiClient({ baseUrl: 'http://localhost:8000', retries: 0 });
    const p1 = client.syncSnapshot(makeSnapshot('sess_coal', 1));
    const p2 = client.syncSnapshot(makeSnapshot('sess_coal', 2));
    const p3 = client.syncSnapshot(makeSnapshot('sess_coal', 4));
    const p4 = client.syncSnapshot(makeSnapshot('sess_coal', 3)); // stale compared to 4

    assert.equal(sentRevisions.length, 1);
    assert.equal(maxInFlight, 1);

    resolvers.shift()?.();
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(sentRevisions.length, 2);
    assert.equal(sentRevisions[1], 4);
    assert.equal(maxInFlight, 1);

    resolvers.shift()?.();
    const results = await Promise.all([p1, p2, p3, p4]);
    assert.ok(results.every((r) => r.ok));
    assert.deepEqual(sentRevisions, [1, 4]);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('DestinationProfileSchema and meta patch preserve route guidance, notes and preferences', () => {
  const guidance = {
    summary: 'Manali has no railway station. Take an overnight bus or fly to KUU.',
    railNote: 'Train to Chandigarh (CDG), then taxi/bus.',
    airNote: 'Fly to Kullu-Bhuntar (KUU).',
    roadNote: '~540 km via Chandigarh-Bilaspur-Mandi.',
  };
  const parsedPatch = PatchDestinationMetaPayloadSchema.parse({
    destinationId: 'manali',
    routeGuidance: guidance,
    travelNotes: ['Try Himachali dham.'],
    planningNotes: ['I have assumed February for this plan.'],
    localFoodNote: 'Try Himachali dham.',
    preferredTransportMode: 'bus',
    preferredStayStyle: 'guesthouse',
  });
  assert.equal(parsedPatch.routeGuidance?.railNote, guidance.railNote);
  assert.deepEqual(parsedPatch.planningNotes, ['I have assumed February for this plan.']);

  const parsedProfile = DestinationProfileSchema.parse({
    id: 'manali',
    name: 'Manali',
    region: 'Himachal Pradesh',
    country: 'India',
    countryCode: 'IN',
    coords: { lat: 32.2396, lng: 77.1887 },
    coordLabel: '32.24 N, 77.19 E',
    tagline: 'Deodar forests and Old Manali cafes.',
    heroImage: '/images/destination-default.svg',
    galleryImages: [],
    idealFor: ['Mountains'],
    distanceFromDelhiKm: 400,
    typicalWeekendBudget: 9000,
    defaultDays: 4,
    bestMonths: ['February', 'March'],
    weather: {
      default: {
        monthLabel: 'February (est.)',
        tempLow: 4,
        tempHigh: 14,
        summary: 'Cold nights.',
        crowdNote: 'Check snow advisories.',
        confidence: 'estimated',
      },
    },
    localFoodNote: 'Try Himachali dham.',
    dietaryNote: 'Ask venues.',
    accessibilityNote: 'Hill steps.',
    transportOptions: [],
    stayOptions: [],
    experiences: [],
    packingBase: [],
    keywords: ['manali'],
    visualCue: 'Researched via Wikipedia',
    isDynamic: true,
    routeGuidance: guidance,
    travelNotes: ['Try Himachali dham.'],
    planningNotes: ['I have assumed February for this plan.'],
    preferredTransportMode: 'bus',
    preferredStayStyle: 'guesthouse',
  });
  assert.equal(parsedProfile.routeGuidance?.summary, guidance.summary);
  assert.equal(parsedProfile.preferredTransportMode, 'bus');
  assert.deepEqual(parsedProfile.planningNotes, ['I have assumed February for this plan.']);
});
