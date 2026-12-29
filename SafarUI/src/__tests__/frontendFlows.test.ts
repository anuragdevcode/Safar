import test from 'node:test';
import assert from 'node:assert/strict';
import { executeUiAction } from '../actions/uiActionRegistry';
import { resolveDisplayEndpoint } from '../components/TransitTicket';
import { getResearchStepMeta } from '../components/ResearchStrip';
import {
  BookingPreviewSchema,
  DestinationProfileSchema,
  ItineraryStopSchema,
  PatchDestinationMetaPayloadSchema,
  ProvenanceSchema,
  SafeUrlSchema,
  type DestinationProfile,
  type WorkspaceStateSnapshot,
} from '../schemas/events';
import { SafarApiClient } from '../services/apiClient';
import { computeBudget, detectBudgetConflict, formatINR, getNights, getSelectedTransport, isOvernightTransit } from '../services/budget';
import { downloadCalendarIcs, formatShareSummary } from '../services/export';
import { dispatchAgentEvent, resetEventDispatcherState } from '../services/eventDispatcher';
import { emitUserIntent } from '../services/intentRouter';
import { buildDynamicDestinationDemoEvents } from '../services/mockBackend';
import { matchInspiration } from '../services/nlu';
import { clearSarvamTrace, getSarvamTraceSnapshot, recordSarvamTrace } from '../services/sarvamProducts';
import { resolveWsUrl } from '../services/wsClient';
import { createBlankTrip, createSavedUdaipurTrip } from '../data/destinations';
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

function makeDynamicKyoto(): DestinationProfile {
  return {
    id: 'kyoto-wave1',
    name: 'Kyoto',
    region: 'Kansai',
    country: 'Japan',
    coords: { lat: 35.0116, lng: 135.7681 },
    coordLabel: '35.01° N, 135.77° E',
    tagline: 'Temples and quiet gardens.',
    heroImage: '/images/destination-default.svg',
    galleryImages: [],
    idealFor: ['culture'],
    distanceFromDelhiKm: 5400,
    typicalWeekendBudget: 68000,
    defaultDays: 4,
    bestMonths: ['April'],
    weather: {},
    localFoodNote: '',
    dietaryNote: '',
    accessibilityNote: '',
    transportOptions: [
      {
        id: 'kyoto-flight',
        mode: 'flight',
        label: 'ANA',
        operatorNote: '',
        departure: '10:00',
        arrival: '20:00',
        duration: '10h',
        costPerPersonRoundTrip: 44800,
        oneWayCost: 22400,
        confidence: 'estimated',
        pros: '',
        routePoints: [],
        originHub: 'DEL',
        destinationHub: 'KIX',
      },
      {
        id: 'kyoto-bus-na',
        mode: 'bus',
        label: 'Overland bus',
        operatorNote: '',
        departure: '—',
        arrival: '—',
        duration: '—',
        costPerPersonRoundTrip: 0,
        oneWayCost: 0,
        confidence: 'estimated',
        pros: '',
        routePoints: [],
        originHub: 'DEL',
        destinationHub: 'KIX',
        available: false,
      },
    ],
    stayOptions: [
      {
        id: 'kyoto-stay',
        style: 'guesthouse',
        name: 'Machiya Inn',
        area: 'Gion',
        summary: '',
        costPerPersonPerNight: 4900,
        confidence: 'estimated',
        coords: { lat: 35.0, lng: 135.77 },
        image: '/images/destination-default.svg',
        amenities: [],
        comfort: 'Quiet',
      },
    ],
    experiences: [],
    packingBase: [],
    keywords: ['kyoto'],
    visualCue: 'Torii',
    isDynamic: true,
  };
}

test('resetUserState, resetEventDispatcherState, and clearSarvamTrace wipe cross-user data', async () => {
  const removed: string[] = [];
  const origStorage = window.localStorage;
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    value: {
      getItem: () => null,
      setItem: () => {},
      removeItem: (k: string) => { removed.push(k); },
    },
  });
  try {
    const store = useSafarStore.getState();
    const oldSessionId = store.agent.sessionId;
    store.updateProfile({ name: 'User A', homeCity: 'Mumbai' });
    store.upsertDestination(makeDynamicKyoto());
    store.appendTurn({ id: 'u1', role: 'user', text: 'secret trip', timestamp: '10:00' });
    store.recordEventId('evt_user_a');
    store.cancelTurn('turn_a', 'cancelled');
    store.saveCurrentTrip();
    recordSarvamTrace({ product: 'sarvam-105b', latency_ms: 120 });

    await dispatchAgentEvent({
      eventId: 'evt_delta_a',
      sessionId: oldSessionId,
      timestamp: new Date().toISOString(),
      source: 'ws',
      type: 'agent.message.delta',
      messageId: 'msg_shared',
      delta: 'User A partial ',
    });

    resetEventDispatcherState();
    clearSarvamTrace();
    useSafarStore.getState().resetUserState();

    const after = useSafarStore.getState();
    assert.deepEqual(removed.sort(), ['safar.profile.v1', 'safar.trips.v1']);
    assert.notEqual(after.agent.sessionId, oldSessionId);
    assert.deepEqual(after.agent.processedEventIds, []);
    assert.deepEqual(after.agent.cancelledTurnIds, []);
    assert.equal(after.preferences.profile.name, 'Traveller');
    assert.equal(after.conversation.turns.length, 0);
    assert.equal(after.research.destinationsById['kyoto-wave1'], undefined);
    assert.equal(getSarvamTraceSnapshot().length, 0);

    // After resetting delta buffer, reusing the same messageId must not prepend User A's text.
    await dispatchAgentEvent({
      eventId: 'evt_delta_b',
      sessionId: after.agent.sessionId,
      timestamp: new Date().toISOString(),
      source: 'ws',
      type: 'agent.message.delta',
      messageId: 'msg_shared',
      delta: 'User B clean',
    });
    assert.equal(
      useSafarStore.getState().conversation.turns.find((t) => t.id === 'msg_shared')?.text,
      'User B clean',
    );
  } finally {
    Object.defineProperty(window, 'localStorage', { configurable: true, value: origStorage });
  }
});

test('formatShareSummary includes dynamic destination costs and matches computeBudget', () => {
  const dest = makeDynamicKyoto();
  const trip = {
    ...createBlankTrip(),
    destinationId: dest.id,
    transportMode: 'flight' as const,
    stayStyle: 'guesthouse' as const,
    days: 4,
    travellers: 2,
  };
  const expected = computeBudget(trip, { [dest.id]: dest });
  const summary = formatShareSummary(trip, dest, []);
  assert.ok(expected.totalPerPerson > 0);
  assert.ok(summary.includes(formatINR(expected.totalPerPerson)));
  assert.ok(summary.includes(formatINR(expected.groupTotal)));
});

test('getSelectedTransport and computeBudget skip unavailable transport modes', () => {
  const dest = makeDynamicKyoto();
  const trip = {
    ...createBlankTrip(),
    destinationId: dest.id,
    transportMode: 'bus' as const,
    stayStyle: 'guesthouse' as const,
    days: 4,
    travellers: 2,
  };
  const selected = getSelectedTransport(trip, dest);
  assert.equal(selected?.id, 'kyoto-flight');
  assert.equal(computeBudget(trip, { [dest.id]: dest }).transportPerPerson, 44800);
});

test('SafarApiClient does not retry non-idempotent POST and handles 204/empty responses', async () => {
  const originalFetch = globalThis.fetch;
  let postCalls = 0;
  let getCalls = 0;
  let deleteCalls = 0;

  globalThis.fetch = (async (url: string | URL | Request, init?: RequestInit) => {
    const u = String(url);
    if (u.endsWith('/api/intents')) {
      postCalls += 1;
      return new Response('Bad Gateway', { status: 502 });
    }
    if ((init?.method ?? 'GET').toUpperCase() === 'GET') {
      getCalls += 1;
      return getCalls === 1
        ? new Response('Temp error', { status: 502 })
        : new Response(JSON.stringify({ status: 'ok' }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          });
    }
    deleteCalls += 1;
    return new Response(null, { status: 204 });
  }) as typeof fetch;

  try {
    const client = new SafarApiClient({ baseUrl: 'http://example.test', retries: 1 });
    const postRes = await client.sendIntent(
      {
        intentId: 'i1',
        sessionId: 's1',
        turnId: 't1',
        stateRevision: 1,
        timestamp: new Date().toISOString(),
        type: 'user.message',
        payload: { text: 'hi' },
      },
      makeSnapshot('s1', 1),
    );
    assert.equal(postRes.ok, false);
    assert.equal(postCalls, 1);

    const healthRes = await client.fetchHealth();
    assert.equal(healthRes.ok, true);
    assert.equal(getCalls, 2);

    const delRes = await client.deleteTrip('t1');
    assert.equal(delRes.ok, true);
    assert.equal(delRes.status, 204);
    assert.equal(deleteCalls, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('ItineraryStopSchema enforces backend 24-hour HH:MM time format', () => {
  const baseStop = {
    id: 'doc_1',
    day: 1,
    title: 'Flight DEL → KIX',
    area: 'DEL',
    note: 'Imported',
    duration: 'Confirmed',
    costPerPerson: 0,
    category: 'transit' as const,
    coords: { lat: 28.55, lng: 77.1 },
    confidence: 'verified' as const,
  };
  assert.equal(ItineraryStopSchema.safeParse({ ...baseStop, time: '09:00' }).success, true);
  assert.equal(ItineraryStopSchema.safeParse({ ...baseStop, time: '23:59' }).success, true);
  assert.equal(ItineraryStopSchema.safeParse({ ...baseStop, time: '25:99' }).success, false);
  assert.equal(ItineraryStopSchema.safeParse({ ...baseStop, time: '9:00' }).success, false);
  assert.equal(ItineraryStopSchema.safeParse({ ...baseStop, time: '24:00' }).success, false);
});

test('resolveWsUrl derives from VITE_SAFAR_API_URL before falling back to window.location.origin', () => {
  assert.equal(
    resolveWsUrl({ VITE_SAFAR_API_URL: 'https://api.safar.example/v1' }, 'https://app.safar.example'),
    'wss://api.safar.example/ws/safar',
  );
  assert.equal(
    resolveWsUrl(
      { VITE_SAFAR_API_URL: 'https://api.safar.example', VITE_SAFAR_WS_URL: 'wss://ws.safar.example/custom' },
      'https://app.safar.example',
    ),
    'wss://ws.safar.example/custom',
  );
  assert.equal(
    resolveWsUrl({}, 'http://localhost:5173'),
    'ws://localhost:5173/ws/safar',
  );
});

test('downloadCalendarIcs parses decimal hours and spaced minutes accurately', () => {
  let captured = '';
  const origBlob = globalThis.Blob;
  const origUrl = globalThis.URL;
  const origDoc = (globalThis as { document?: unknown }).document;
  globalThis.Blob = class {
    constructor(parts: BlobPart[]) {
      captured = parts.map(String).join('');
    }
  } as unknown as typeof Blob;
  globalThis.URL = { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} } as unknown as typeof URL;
  (globalThis as { document?: unknown }).document = {
    createElement: () => ({ click() {}, remove() {}, href: '', download: '' }),
    body: { appendChild() {} },
  };
  try {
    const dest = makeDynamicKyoto();
    const stops = [
      { id: 's1', day: 1, time: '10:00', title: 'DecimalHour', area: 'A', note: '', duration: '1.5h', costPerPerson: 0, category: 'culture' as const, coords: { lat: 0, lng: 0 }, confidence: 'sample' as const },
      { id: 's2', day: 1, time: '10:00', title: 'SpacedMin', area: 'A', note: '', duration: '45 min', costPerPerson: 0, category: 'culture' as const, coords: { lat: 0, lng: 0 }, confidence: 'sample' as const },
    ];
    downloadCalendarIcs({ ...createBlankTrip(), id: 't', month: 'May' }, dest, stops, '2026-05-01');
    const lines = captured.split('\r\n').filter((l) => l.startsWith('DTEND'));
    assert.deepEqual(lines, ['DTEND:20260501T113000', 'DTEND:20260501T104500']);
  } finally {
    globalThis.Blob = origBlob;
    globalThis.URL = origUrl;
    (globalThis as { document?: unknown }).document = origDoc;
  }
});

test('SafeUrlSchema rejects protocol-relative, backslash-relative, and whitespace/control URLs', () => {
  assert.equal(SafeUrlSchema.safeParse('//evil.example/phish').success, false);
  assert.equal(SafeUrlSchema.safeParse('/\\evil.example/phish').success, false);
  assert.equal(SafeUrlSchema.safeParse('/images/a\nb.svg').success, false);
  assert.equal(SafeUrlSchema.safeParse('/images/tokyo.svg').success, true);
  assert.equal(SafeUrlSchema.safeParse('https://example.com/ok').success, true);
});

test('matchInspiration matches keywords on token boundaries only', () => {
  assert.equal(matchInspiration({ sourceType: 'link', label: 'https://example.com/research-paper' }), null);
  assert.equal(matchInspiration({ sourceType: 'link', label: 'https://example.com/chemistry-guide' }), null);
  assert.equal(matchInspiration({ sourceType: 'image', label: 'pineapple.jpg' }), null);
  assert.equal(matchInspiration({ sourceType: 'link', label: 'https://en.wikivoyage.org/wiki/Gokarna' })?.destinationId, 'gokarna');
  assert.equal(matchInspiration({ sourceType: 'image', label: 'pine-ridge.jpg' })?.destinationId, 'landour');
});

test('updateItineraryItem skips unmatched remove and blocks reordering transit/stay stops', async () => {
  const s = useSafarStore.getState();
  s.resetUserState();
  await executeUiAction('setDestination', { destinationId: 'rishikesh', phase: 'itinerary', view: 'itinerary' });
  const histBefore = useSafarStore.getState().ui.history.length;
  await executeUiAction('updateItineraryItem', { operation: 'remove', stopId: 'missing-id' });
  assert.equal(useSafarStore.getState().ui.history.length, histBefore);

  const firstDep = useSafarStore.getState().research.destinationsById.rishikesh.transportOptions[0].id;
  await executeUiAction('updateItineraryItem', { operation: 'reorder', stopId: `stop-dep-${firstDep}`, direction: 'down' });
  assert.equal(useSafarStore.getState().trip.customItinerary, null);
});

test('loadTrip clears stale turn/map/input fields and emitUserIntent ignores blank chat text', async () => {
  const s = useSafarStore.getState();
  s.resetUserState();
  s.patchAgent({ activeTurnId: 'turn_old', liveTranscript: 'old voice', error: 'old error' });
  s.patchMap({ activeTargetId: 'old-pin', highlightedTargetId: 'old-pin' });
  s.patchUi({ inputValue: 'draft for old trip' });
  s.loadTrip(createSavedUdaipurTrip());
  const after = useSafarStore.getState();
  assert.equal(after.agent.activeTurnId, null);
  assert.equal(after.agent.liveTranscript, '');
  assert.equal(after.agent.error, null);
  assert.equal(after.map.highlightedTargetId, null);
  assert.equal(after.ui.inputValue, '');

  const turnsBefore = after.conversation.turns.length;
  await emitUserIntent('user.message', {});
  await emitUserIntent('user.message', { text: '   ' });
  assert.equal(useSafarStore.getState().conversation.turns.length, turnsBefore);
});

test('saveCurrentTrip caps persisted conversation turns, surfaces storage quota error, and mock ratings stay <= 5', () => {
  const events = buildDynamicDestinationDemoEvents('s1') as Array<{ payload?: { destination?: { stayOptions?: Array<{ rating?: number }> } } }>;
  const rating = events[0]?.payload?.destination?.stayOptions?.[0]?.rating ?? 0;
  assert.ok(rating > 0 && rating <= 5);

  const origStorage = window.localStorage;
  const origConsoleError = console.error;
  console.error = () => {};
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    value: {
      getItem: () => null,
      setItem: () => { throw new Error('QuotaExceededError'); },
      removeItem: () => {},
    },
  });
  try {
    const s = useSafarStore.getState();
    s.resetUserState();
    s.setConversationTurns(
      Array.from({ length: 130 }, (_, i) => ({
        id: `m${i}`,
        role: i % 2 === 0 ? 'user' : 'safar',
        text: `msg ${i}`,
        timestamp: '10:00',
      })),
    );
    s.saveCurrentTrip();
    const after = useSafarStore.getState();
    const saved = after.ui.savedTrips.find((t) => t.id === after.trip.id);
    assert.equal(saved?.conversation.length, 100);
    assert.ok(after.ui.errorBanner?.includes('storage is full'));
  } finally {
    console.error = origConsoleError;
    Object.defineProperty(window, 'localStorage', { configurable: true, value: origStorage });
  }
});

test('isOvernightTransit and getNights match backend parity for early long overnight buses', () => {
  const kasolBus = {
    id: 'kasol-bus',
    mode: 'bus' as const,
    label: 'Overnight Volvo',
    operatorNote: '',
    departure: '18:30',
    arrival: '07:45',
    duration: '13h 15m',
    costPerPersonRoundTrip: 2200,
    oneWayCost: 1100,
    confidence: 'estimated' as const,
    pros: '',
    routePoints: [],
    originHub: 'Delhi',
    destinationHub: 'Kasol',
  };
  const shortEarlyBus = {
    ...kasolBus,
    id: 'short-bus',
    arrival: '01:00',
    duration: '6h 30m',
  };
  const trip3d = { ...createBlankTrip(), days: 3, transportMode: 'bus' as const };
  assert.equal(isOvernightTransit(kasolBus), true);
  assert.equal(getNights(trip3d, kasolBus), 1);
  assert.equal(isOvernightTransit(shortEarlyBus), false);
  assert.equal(getNights(trip3d, shortEarlyBus), 2);
});
