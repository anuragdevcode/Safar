import { DESTINATIONS } from '../data/destinations';
import type { UserIntent, WorkspaceStateSnapshot } from '../schemas/events';
import { dispatchAgentEvent } from './eventDispatcher';
import { interpretMessage } from './nlu';
import { computeBudget } from './budget';
import { useSafarStore } from '../store/useSafarStore';

const pendingTimers = new Set<number>();

function schedule(fn: () => void, delayMs: number): void {
  const id = window.setTimeout(() => {
    pendingTimers.delete(id);
    fn();
  }, delayMs);
  pendingTimers.add(id);
}

export function clearMockTimers(): void {
  pendingTimers.forEach((id) => window.clearTimeout(id));
  pendingTimers.clear();
}

function makeEventId(): string {
  return `evt_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`;
}

/**
 * Realistic Mock Backend Event Provider.
 * Emits the EXACT same structured `AgentEvent` JSON contract that the future
 * voice-first AI backend will emit over WebSocket/SSE.
 */
export async function processIntentWithMockBackend(
  intent: UserIntent,
  snapshot: WorkspaceStateSnapshot
): Promise<string | null> {
  const store = useSafarStore.getState();
  const sessionId = intent.sessionId;
  const turnId = intent.turnId;
  const now = () => new Date().toISOString();

  if (intent.type === 'user.turn.cancel') {
    clearMockTimers();
    await dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId: String(intent.payload.turnId ?? turnId),
      timestamp: now(),
      source: 'mock',
      type: 'agent.cancelled',
      reason: 'Paused research right where we were. Tell me what to adjust.',
    });
    return null;
  }

  if (intent.type !== 'user.message' && intent.type !== 'user.voice') {
    return null;
  }

  const message = String(intent.payload.text ?? '').trim();
  if (!message) return null;

  await dispatchAgentEvent({
    eventId: makeEventId(),
    sessionId,
    turnId,
    stateRevision: snapshot.stateRevision,
    timestamp: now(),
    source: 'mock',
    type: 'agent.status',
    status: 'understanding',
    message: 'Understanding your request...',
  });

  const result = interpretMessage(message, store.trip);

  if (result.shouldUndo) {
    store.undoTrip();
    const msgId = `s_${Date.now()}`;
    await dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      type: 'agent.message.complete',
      messageId: msgId,
      text: result.reply,
    });
    return msgId;
  }

  // Emit structured UI actions mirroring how the real backend drives Safar
  const p = result.patch;
  if (p.destinationId === null && p.candidateDestinationIds && p.candidateDestinationIds.length > 0) {
    await dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      type: 'agent.action',
      action: 'setCandidateDestinations',
      payload: {
        destinationIds: p.candidateDestinationIds,
        budgetPerPerson: p.budgetPerPerson,
      },
    });
  } else if (p.destinationId) {
    await dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      type: 'agent.action',
      action: 'setDestination',
      payload: {
        destinationId: p.destinationId,
        phase: p.phase,
        view: p.view,
      },
    });
  }

  const detailPatch: Record<string, unknown> = {};
  for (const key of [
    'origin',
    'title',
    'travellers',
    'month',
    'days',
    'dateFlexibility',
    'budgetPerPerson',
    'interests',
    'comfortLevel',
    'transportMode',
    'stayStyle',
    'dietary',
    'accessibility',
    'phase',
    'view',
  ] as const) {
    if (p[key] !== undefined) detailPatch[key] = p[key];
  }

  if (Object.keys(detailPatch).length > 0) {
    await dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      type: 'agent.action',
      action: 'updateTripDetails',
      payload: detailPatch,
    });
  }

  if (p.selectedExperienceIds && (p.destinationId ?? store.trip.destinationId)) {
    const targetDestId = p.destinationId ?? store.trip.destinationId!;
    const dest = store.research.destinationsById[targetDestId] ?? DESTINATIONS[targetDestId];
    if (dest) {
      await dispatchAgentEvent({
        eventId: makeEventId(),
        sessionId,
        turnId,
        timestamp: now(),
        source: 'mock',
        type: 'agent.action',
        action: 'setExperienceResults',
        payload: {
          experiences: dest.experiences,
          selectedIds: p.selectedExperienceIds,
          status: 'success',
        },
      });
    }
  }

  if (p.lastChange) {
    await dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      type: 'agent.action',
      action: 'updateBudget',
      payload: { highlightChange: p.lastChange },
    });
  }

  if (p.transportMode) {
    await dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      type: 'agent.action',
      action: 'displayRoute',
      payload: { transportMode: p.transportMode, visible: true },
    });
  }

  // Emit spoken/typed message immediately as a completed turn
  const msgId = `s_${Date.now() + 1}`;
  await dispatchAgentEvent({
    eventId: makeEventId(),
    sessionId,
    turnId,
    timestamp: now(),
    source: 'mock',
    type: 'agent.message.complete',
    messageId: msgId,
    text: result.reply,
  });

  // Trigger progressive multi-step streaming research when appropriate
  const activeDestId = p.destinationId ?? store.trip.destinationId;
  if (result.triggerResearch && activeDestId) {
    emitProgressiveResearch(sessionId, turnId, activeDestId, p.origin ?? store.trip.origin, p.month ?? store.trip.month);
  } else if (result.awaitingConfirmation) {
    await dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      type: 'agent.status',
      status: 'awaiting_confirmation',
    });
  }

  return msgId;
}

export function emitProgressiveResearch(
  sessionId: string,
  turnId: string,
  destId: string,
  origin: string,
  month: string
): void {
  const dest = useSafarStore.getState().research.destinationsById[destId] ?? DESTINATIONS[destId];
  if (!dest) return;
  const weather = dest.weather[month] ?? dest.weather.default;
  const now = () => new Date().toISOString();

  void dispatchAgentEvent({
    eventId: makeEventId(),
    sessionId,
    turnId,
    timestamp: now(),
    source: 'mock',
    type: 'agent.status',
    status: 'researching',
    isResearching: true,
    message: `Checking ${origin} to ${dest.name}...`,
  });

  void dispatchAgentEvent({
    eventId: makeEventId(),
    sessionId,
    turnId,
    timestamp: now(),
    source: 'mock',
    partial: true,
    type: 'agent.action',
    action: 'setResearchProgress',
    payload: {
      status: 'partial',
      isResearching: true,
      steps: [
        { id: 'transit', label: `Checking travel options from ${origin}`, detail: 'Scanning bus, rail, cab & flight routes', status: 'active' },
        { id: 'stay', label: 'Comparing accommodation', detail: 'Matching comfort & location to budget', status: 'pending' },
        { id: 'weather', label: `Checking ${month} weather`, detail: 'Pulling seasonal temperatures & trail window', status: 'pending' },
        { id: 'budget', label: 'Calculating estimated expenses', detail: 'Summing transit, stay, activities & buffer', status: 'pending' },
      ],
    },
  });

  schedule(() => {
    void dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      partial: true,
      type: 'agent.action',
      action: 'showTransportOptions',
      payload: { options: dest.transportOptions, status: 'success' },
    });
    void dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      type: 'agent.action',
      action: 'displayRoute',
      payload: { destinationId: dest.id, visible: true },
    });
    void dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      partial: true,
      type: 'agent.action',
      action: 'setResearchProgress',
      payload: {
        status: 'partial',
        isResearching: true,
        steps: [
          { id: 'transit', label: `Checking travel options from ${origin}`, detail: `${dest.transportOptions.length} options mapped from ${origin}`, status: 'done' },
          { id: 'stay', label: 'Comparing accommodation', detail: 'Matching comfort & location to budget', status: 'active' },
          { id: 'weather', label: `Checking ${month} weather`, detail: 'Pulling seasonal temperatures & trail window', status: 'pending' },
          { id: 'budget', label: 'Calculating estimated expenses', detail: 'Summing transit, stay, activities & buffer', status: 'pending' },
        ],
      },
    });
  }, 850);

  schedule(() => {
    void dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      partial: true,
      type: 'agent.action',
      action: 'showHotels',
      payload: { hotels: dest.stayOptions, status: 'success' },
    });
    void dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      partial: true,
      type: 'agent.action',
      action: 'setResearchProgress',
      payload: {
        status: 'partial',
        isResearching: true,
        steps: [
          { id: 'transit', label: `Checking travel options from ${origin}`, detail: `${dest.transportOptions.length} options mapped from ${origin}`, status: 'done' },
          { id: 'stay', label: 'Comparing accommodation', detail: `${dest.stayOptions.length} stays shortlisted near main hubs`, status: 'done' },
          { id: 'weather', label: `Checking ${month} weather`, detail: 'Pulling seasonal temperatures & trail window', status: 'active' },
          { id: 'budget', label: 'Calculating estimated expenses', detail: 'Summing transit, stay, activities & buffer', status: 'pending' },
        ],
      },
    });
  }, 1700);

  schedule(() => {
    void dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      partial: true,
      type: 'agent.action',
      action: 'setResearchProgress',
      payload: {
        status: 'partial',
        isResearching: true,
        weather,
        steps: [
          { id: 'transit', label: `Checking travel options from ${origin}`, detail: `${dest.transportOptions.length} options mapped from ${origin}`, status: 'done' },
          { id: 'stay', label: 'Comparing accommodation', detail: `${dest.stayOptions.length} stays shortlisted near main hubs`, status: 'done' },
          { id: 'weather', label: `Checking ${month} weather`, detail: `${weather.tempLow}° to ${weather.tempHigh}°C, ${weather.crowdNote}`, status: 'done' },
          { id: 'budget', label: 'Calculating estimated expenses', detail: 'Summing transit, stay, activities & buffer', status: 'active' },
        ],
      },
    });
  }, 2550);

  schedule(() => {
    void dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      type: 'agent.action',
      action: 'setResearchProgress',
      payload: {
        status: 'success',
        isResearching: false,
        steps: [
          { id: 'transit', label: `Checking travel options from ${origin}`, detail: `${dest.transportOptions.length} options mapped from ${origin}`, status: 'done' },
          { id: 'stay', label: 'Comparing accommodation', detail: `${dest.stayOptions.length} stays shortlisted near main hubs`, status: 'done' },
          { id: 'weather', label: `Checking ${month} weather`, detail: `${weather.tempLow}° to ${weather.tempHigh}°C, ${weather.crowdNote}`, status: 'done' },
          { id: 'budget', label: 'Calculating estimated expenses', detail: 'Estimate live alongside your map and choices', status: 'done' },
        ],
      },
    });
    void dispatchAgentEvent({
      eventId: makeEventId(),
      sessionId,
      turnId,
      timestamp: now(),
      source: 'mock',
      type: 'agent.status',
      status: 'idle',
      isResearching: false,
    });
  }, 3350);
}

/**
 * Scripted end-to-end JSON event sequence demonstrating that the entire Safar
 * application can be driven purely by structured events (including modifications,
 * highlight, itinerary generation, booking preview, and user-confirmation gating).
 */
export function buildScriptedJourneyEvents(sessionId: string): unknown[] {
  const dest = DESTINATIONS.rishikesh;
  const tripDraft = {
    ...useSafarStore.getState().trip,
    origin: 'Delhi',
    destinationId: 'rishikesh',
    travellers: 4,
    month: 'February',
    days: 3,
    budgetPerPerson: 5000,
    transportMode: 'bus' as const,
    stayStyle: 'hostel' as const,
    selectedExperienceIds: ['exp-neergarh', 'exp-food-walk', 'exp-rafting', 'exp-kunjapuri', 'exp-aarti'],
  };
  const budget = computeBudget(tripDraft);
  const now = () => new Date().toISOString();
  const tid = `script_${Date.now().toString(36)}`;

  return [
    {
      eventId: makeEventId(),
      sessionId,
      turnId: tid,
      timestamp: now(),
      source: 'dev-panel',
      type: 'agent.transcript',
      text: 'Plan a trip to Rishikesh for 4 friends from Delhi in February.',
      isFinal: true,
    },
    {
      eventId: makeEventId(),
      sessionId,
      turnId: tid,
      timestamp: now(),
      source: 'dev-panel',
      type: 'agent.action',
      action: 'setDestination',
      payload: { destinationId: 'rishikesh', phase: 'discovery', view: 'explore' },
    },
    {
      eventId: makeEventId(),
      sessionId,
      turnId: tid,
      timestamp: now(),
      source: 'dev-panel',
      type: 'agent.action',
      action: 'updateTripDetails',
      payload: {
        origin: 'Delhi',
        travellers: 4,
        month: 'February',
        days: 3,
        budgetPerPerson: 5000,
        interests: ['trek', 'food', 'adventure'],
      },
    },
    {
      eventId: makeEventId(),
      sessionId,
      turnId: tid,
      timestamp: now(),
      source: 'dev-panel',
      type: 'agent.action',
      action: 'showTransportOptions',
      payload: { options: dest.transportOptions, selectedMode: 'bus', status: 'success' },
    },
    {
      eventId: makeEventId(),
      sessionId,
      turnId: tid,
      timestamp: now(),
      source: 'dev-panel',
      type: 'agent.action',
      action: 'showHotels',
      payload: { hotels: dest.stayOptions, selectedStyle: 'hostel', status: 'success' },
    },
    {
      eventId: makeEventId(),
      sessionId,
      turnId: tid,
      timestamp: now(),
      source: 'dev-panel',
      type: 'agent.action',
      action: 'displayRoute',
      payload: { destinationId: 'rishikesh', transportMode: 'bus', visible: true },
    },
    {
      eventId: makeEventId(),
      sessionId,
      turnId: tid,
      timestamp: now(),
      source: 'dev-panel',
      type: 'agent.action',
      action: 'setExperienceResults',
      payload: {
        experiences: dest.experiences,
        selectedIds: tripDraft.selectedExperienceIds,
        status: 'success',
      },
    },
    {
      eventId: makeEventId(),
      sessionId,
      turnId: tid,
      timestamp: now(),
      source: 'dev-panel',
      type: 'agent.action',
      action: 'updateBudget',
      payload: {
        highlightChange: {
          summary: 'Scripted journey: Overnight AC Volvo Bus + Kunjapuri Sunrise Trek',
          details: ['₹4,810/person est. — within ₹5,000 target'],
          affectedIds: ['transport', 'exp-kunjapuri'],
          timestamp: Date.now(),
        },
      },
    },
    {
      eventId: makeEventId(),
      sessionId,
      turnId: tid,
      timestamp: now(),
      source: 'dev-panel',
      type: 'agent.action',
      action: 'generateItineraryView',
      payload: { view: 'itinerary', phase: 'itinerary' },
    },
    {
      eventId: makeEventId(),
      sessionId,
      turnId: tid,
      timestamp: now(),
      source: 'dev-panel',
      type: 'agent.action',
      action: 'highlightLocation',
      payload: { targetId: 'exp-kunjapuri', durationMs: 4000 },
    },
    {
      eventId: makeEventId(),
      sessionId,
      turnId: tid,
      timestamp: now(),
      source: 'dev-panel',
      type: 'agent.action',
      action: 'showBookingPreview',
      payload: {
        status: 'awaiting_confirmation',
        preview: {
          id: `prev_${Date.now()}`,
          destinationName: dest.name,
          origin: 'Delhi',
          datesLabel: 'February, 3 days',
          travellers: 4,
          items: [
            { id: 'i1', kind: 'transport', label: 'Overnight AC Volvo Bus', detail: 'Delhi ISBT to Rishikesh round-trip', amountPerPerson: budget.transportPerPerson, confidence: 'estimated' },
            { id: 'i2', kind: 'stay', label: 'Tapovan Courtyard Hostel', detail: '1 night (overnight bus saves 1 night)', amountPerPerson: budget.stayPerPerson, confidence: 'estimated' },
            { id: 'i3', kind: 'activity', label: 'Rafting + Kunjapuri + Trails', detail: '5 selected stops', amountPerPerson: budget.activitiesPerPerson, confidence: 'estimated' },
            { id: 'i4', kind: 'taxes_buffer', label: 'Meals & contingency buffer', detail: 'Estimated local food + 4% buffer', amountPerPerson: budget.foodEstimatePerPerson + budget.bufferPerPerson, confidence: 'estimated' },
          ],
          totalPerPerson: budget.totalPerPerson,
          groupTotal: budget.groupTotal,
          currency: 'INR',
          confidence: 'estimated',
          cancellationPolicy: 'Review operator policies before completing any real reservation.',
          disclaimer: 'Scripted sample preview — no payment or booking occurs.',
        },
      },
    },
    {
      eventId: makeEventId(),
      sessionId,
      turnId: tid,
      timestamp: now(),
      source: 'dev-panel',
      type: 'agent.confirmation.requested',
      confirmation: {
        id: `conf_${Date.now()}`,
        kind: 'booking',
        title: 'Confirm sample booking preview?',
        description: `Estimated total is ₹${budget.totalPerPerson.toLocaleString('en-IN')}/person (₹${budget.groupTotal.toLocaleString('en-IN')} for 4). Explicit user approval is required before any reservation.`,
        confirmLabel: 'Approve sample preview',
        rejectLabel: 'Keep editing',
        irreversible: true,
      },
    },
    {
      eventId: makeEventId(),
      sessionId,
      turnId: tid,
      timestamp: now(),
      source: 'dev-panel',
      type: 'agent.message.complete',
      messageId: `msg_${Date.now()}`,
      text: 'Scripted journey complete: transit, stays, route, itinerary, and booking preview are ready for your explicit approval.',
    },
  ];
}
