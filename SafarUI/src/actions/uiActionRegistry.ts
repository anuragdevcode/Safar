import { z } from 'zod';
import {
  UI_ACTION_SCHEMAS,
  type UiActionName,
  type UiActionPayloadMap,
} from '../schemas/events';
import { useSafarStore } from '../store/useSafarStore';
import { buildItinerary, formatINR } from '../services/budget';

export interface ActionExecutionResult {
  ok: boolean;
  action: string;
  error?: string;
  stateRevision?: number;
}

export interface ActionHandlerEntry<T = unknown> {
  schema: z.ZodType<T>;
  description: string;
  requiresUserConfirmation?: boolean;
  execute: (payload: T) => void | Promise<void>;
}

const registry = new Map<string, ActionHandlerEntry>();

/**
 * Extensible registration helper so future Safar capabilities can register
 * strictly validated UI actions without changing the dispatcher core.
 */
export function registerUiAction<T>(name: string, entry: ActionHandlerEntry<T>): void {
  if (!/^[a-zA-Z][a-zA-Z0-9_]*$/.test(name)) {
    throw new Error(`Invalid UI action name: ${name}`);
  }
  registry.set(name, entry as ActionHandlerEntry);
}

export function listRegisteredUiActions(): { name: string; description: string; requiresUserConfirmation: boolean }[] {
  return Array.from(registry.entries()).map(([name, entry]) => ({
    name,
    description: entry.description,
    requiresUserConfirmation: Boolean(entry.requiresUserConfirmation),
  }));
}

/**
 * Executes a predefined, Zod-validated UI action against the centralized Zustand store.
 * Unknown actions and malformed payloads are rejected safely — never executes dynamic code.
 */
export async function executeUiAction(
  name: string,
  rawPayload: unknown = {},
  source: string = 'agent'
): Promise<ActionExecutionResult> {
  const entry = registry.get(name);
  if (!entry) {
    const error = `Rejected unknown UI action: "${name}".`;
    useSafarStore.getState().appendLog({
      direction: 'error',
      label: `Blocked action: ${name}`,
      detail: error,
    });
    return { ok: false, action: name, error };
  }

  const parsed = entry.schema.safeParse(rawPayload);
  if (!parsed.success) {
    const error = `Invalid payload for "${name}": ${parsed.error.issues
      .map((i) => `${i.path.join('.') || 'root'} ${i.message}`)
      .join('; ')}`;
    useSafarStore.getState().appendLog({
      direction: 'error',
      label: `Invalid payload: ${name}`,
      detail: error,
    });
    return { ok: false, action: name, error };
  }

  await entry.execute(parsed.data);
  const revision = useSafarStore.getState().agent.stateRevision;

  useSafarStore.getState().appendLog({
    direction: 'action',
    label: `${name}()`,
    detail: `source=${source} rev=${revision}`,
  });

  return { ok: true, action: name, stateRevision: revision };
}

/** Typed convenience helper for frontend code invoking registered actions. */
export function runUiAction<K extends UiActionName>(
  name: K,
  payload: UiActionPayloadMap[K],
  source: string = 'ui'
): Promise<ActionExecutionResult> {
  return executeUiAction(name, payload, source);
}

/* -------------------------------------------------------------------------- */
/* Built-in Core UI Actions (13 Required + Data-Driven Extensions)            */
/* -------------------------------------------------------------------------- */

let highlightTimer: number | null = null;

function bootstrapCoreActions(): void {
  registerUiAction('undoTrip', {
    schema: UI_ACTION_SCHEMAS.undoTrip,
    description: 'Undo the last change to this trip.',
    execute: () => { useSafarStore.getState().undoTrip(); },
  });

  // 1. setDestination()
  registerUiAction('setDestination', {
    schema: UI_ACTION_SCHEMAS.setDestination,
    description: 'Set active destination profile (or clear to compare candidates) and sync research/map state.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      if (payload.destination) {
        store.upsertDestination(payload.destination);
      }

      if (!payload.destinationId) {
        store.commitTrip(
          {
            destinationId: null,
            phase: payload.phase ?? 'discovery',
            view: payload.view ?? 'explore',
            customItinerary: null,
          },
          'Cleared destination'
        );
        store.syncResearchFromDestination(null);
        store.patchResearch({ steps: [], weather: null, error: null });
        store.patchMap({ showRoute: false, mode: 'regional' });
        return;
      }

      const isSwitch = store.trip.destinationId !== payload.destinationId;
      const dest = useSafarStore.getState().research.destinationsById[payload.destinationId];
      const nextPhase =
        payload.phase ??
        (store.trip.phase === 'arrival' ? 'conversation' : store.trip.phase);
      const shouldSeedExperiences =
        Boolean(dest?.experiences?.length) &&
        (isSwitch || store.trip.selectedExperienceIds.length === 0);
      const shouldSeedPacking =
        Boolean(dest?.packingBase?.length) &&
        (isSwitch || store.trip.packingList.length === 0);

      store.commitTrip(
        {
          destinationId: payload.destinationId,
          candidateDestinationIds: [payload.destinationId],
          title: dest ? `${dest.name} getaway` : store.trip.title,
          days: isSwitch && dest ? dest.defaultDays : store.trip.days,
          phase: nextPhase,
          view: payload.view ?? (isSwitch ? 'explore' : store.trip.view),
          customItinerary: isSwitch ? null : store.trip.customItinerary,
          customCoverImage: isSwitch ? null : store.trip.customCoverImage,
          selectedExperienceIds: shouldSeedExperiences && dest
            ? dest.experiences.slice(0, 3).map((e) => e.id)
            : store.trip.selectedExperienceIds,
          packingList: shouldSeedPacking && dest
            ? dest.packingBase.map((p) => ({ ...p, checked: false }))
            : store.trip.packingList,
        },
        payload.reason ?? `Destination: ${dest?.name ?? payload.destinationId}`
      );

      if (isSwitch) {
        store.patchResearch({
          steps: [],
          weather: null,
          transportError: null,
          hotelsError: null,
          experiencesError: null,
          error: null,
        });
      }
      store.syncResearchFromDestination(payload.destinationId, store.trip.month);
      if (dest) {
        store.patchMap({
          center: dest.coords,
          mode: isSwitch ? 'local' : store.map.mode,
          highlightedTargetId: isSwitch ? null : store.map.highlightedTargetId,
        });
      }
    },
  });

  // 2. updateTripDetails()
  registerUiAction('updateTripDetails', {
    schema: UI_ACTION_SCHEMAS.updateTripDetails,
    description: 'Patch origin, travellers, dates, budget, preferences, or transit/stay details.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      const { label, ...rest } = payload;
      store.commitTrip(
        {
          ...rest,
          ...(rest.days !== undefined ? { customItinerary: null } : {}),
        },
        label ?? 'Updated trip details'
      );
      if (payload.month || payload.destinationId !== undefined) {
        store.syncResearchFromDestination(
          payload.destinationId !== undefined ? payload.destinationId : store.trip.destinationId,
          payload.month ?? store.trip.month
        );
      }
    },
  });

  // 3. focusMap()
  registerUiAction('focusMap', {
    schema: UI_ACTION_SCHEMAS.focusMap,
    description: 'Pan/zoom map, switch map mode, or optionally open the full map view.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      store.patchMap({
        ...(payload.targetId !== undefined ? { activeTargetId: payload.targetId } : {}),
        ...(payload.center ? { center: payload.center } : {}),
        ...(payload.zoom !== undefined ? { zoom: payload.zoom } : {}),
        ...(payload.mode ? { mode: payload.mode } : {}),
      });
      if (payload.showMapView) {
        store.commitTrip({ view: 'map' }, 'Opened full map', true);
      }
    },
  });

  // 4. displayRoute()
  registerUiAction('displayRoute', {
    schema: UI_ACTION_SCHEMAS.displayRoute,
    description: 'Display or hide an origin-to-destination route polyline on the map.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      const destId = payload.destinationId ?? store.trip.destinationId;
      const dest = destId ? store.research.destinationsById[destId] : null;
      const mode = payload.transportMode ?? store.trip.transportMode;
      const matched = dest?.transportOptions.find((t) => t.mode === mode);
      const pts = payload.routePoints ?? matched?.routePoints ?? [];

      if (payload.transportMode) {
        store.commitTrip({ transportMode: payload.transportMode }, `Route: ${payload.transportMode}`, true);
      }
      store.patchMap({
        showRoute: payload.visible,
        routePoints: pts,
        mode: payload.visible ? 'corridor' : 'local',
      });
    },
  });

  // 5. showTransportOptions()
  registerUiAction('showTransportOptions', {
    schema: UI_ACTION_SCHEMAS.showTransportOptions,
    description: 'Update transport options list, loading/error state, and selected mode.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      if (payload.options !== undefined && store.trip.destinationId) {
        const currentDest = store.research.destinationsById[store.trip.destinationId];
        if (currentDest) {
          store.upsertDestination({ ...currentDest, transportOptions: payload.options });
        }
      }
      store.patchResearch({
        ...(payload.options !== undefined ? { transportOptions: payload.options } : {}),
        transportStatus: payload.status ?? (payload.options?.length === 0 ? 'empty' : 'success'),
        transportError: payload.error ?? null,
      });
      if (payload.selectedMode) {
        store.commitTrip(
          {
            transportMode: payload.selectedMode,
            customItinerary: null,
            lastChange: {
              summary: `Switched transit to ${payload.selectedMode}`,
              details: ['Updated ticket pass, route line, and budget estimate'],
              affectedIds: ['transport'],
              timestamp: Date.now(),
            },
          },
          `Transit: ${payload.selectedMode}`
        );
      }
    },
  });

  // 6. showHotels()
  registerUiAction('showHotels', {
    schema: UI_ACTION_SCHEMAS.showHotels,
    description: 'Update accommodation options, async state, and selected stay style.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      if (payload.hotels !== undefined && store.trip.destinationId) {
        const currentDest = store.research.destinationsById[store.trip.destinationId];
        if (currentDest) {
          store.upsertDestination({ ...currentDest, stayOptions: payload.hotels });
        }
      }
      store.patchResearch({
        ...(payload.hotels !== undefined ? { stayOptions: payload.hotels } : {}),
        hotelsStatus: payload.status ?? (payload.hotels?.length === 0 ? 'empty' : 'success'),
        hotelsError: payload.error ?? null,
      });
      if (payload.selectedStyle) {
        store.commitTrip(
          {
            stayStyle: payload.selectedStyle,
            customItinerary: null,
            lastChange: {
              summary: `Stay updated to ${payload.selectedStyle}`,
              details: ['Recalculated per-night cost'],
              affectedIds: ['stay'],
              timestamp: Date.now(),
            },
          },
          `Stay: ${payload.selectedStyle}`
        );
      }
    },
  });

  // 7. highlightLocation()
  registerUiAction('highlightLocation', {
    schema: UI_ACTION_SCHEMAS.highlightLocation,
    description: 'Temporarily highlight a destination, stay, or experience across map and canvas.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      store.patchMap({
        activeTargetId: payload.targetId,
        highlightedTargetId: payload.targetId,
      });
      if (highlightTimer) window.clearTimeout(highlightTimer);
      if (payload.durationMs) {
        highlightTimer = window.setTimeout(() => {
          useSafarStore.getState().patchMap({ highlightedTargetId: null });
        }, payload.durationMs);
      }
    },
  });

  // 8. updateBudget()
  registerUiAction('updateBudget', {
    schema: UI_ACTION_SCHEMAS.updateBudget,
    description: 'Update budget target and optionally show a highlighted change summary.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      store.commitTrip(
        {
          ...(payload.budgetPerPerson !== undefined
            ? { budgetPerPerson: payload.budgetPerPerson }
            : {}),
          ...(payload.highlightChange !== undefined
            ? { lastChange: payload.highlightChange }
            : {}),
        },
        payload.budgetPerPerson !== undefined
          ? `Budget: ${formatINR(payload.budgetPerPerson)}`
          : 'Updated budget highlight'
      );
    },
  });

  // 9. generateItineraryView()
  registerUiAction('generateItineraryView', {
    schema: UI_ACTION_SCHEMAS.generateItineraryView,
    description: 'Transition the workspace into Itinerary or Journal view with optional stop list.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      const targetView = payload.openJournal ? 'journal' : payload.view;
      const targetPhase =
        payload.phase ??
        (targetView === 'journal'
          ? 'journal'
          : targetView === 'itinerary'
            ? 'itinerary'
            : store.trip.phase);
      store.commitTrip(
        {
          view: targetView,
          phase: targetPhase,
          isComplete: targetView === 'journal' ? true : store.trip.isComplete,
          ...(payload.stops ? { customItinerary: payload.stops } : {}),
        },
        targetView === 'journal'
          ? 'Opened travel document'
          : targetView === 'tickets'
            ? 'Opened tickets view'
            : targetView === 'stays'
              ? 'Opened stays view'
              : 'Generated itinerary view'
      );
    },
  });

  // 10. updateItineraryItem()
  registerUiAction('updateItineraryItem', {
    schema: UI_ACTION_SCHEMAS.updateItineraryItem,
    description: 'Add, update, remove, or reorder an itinerary stop.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      const current = [...buildItinerary(store.trip, store.research.destinationsById)];

      if (payload.operation === 'add' && payload.item) {
        current.push(payload.item);
        current.sort((a, b) => a.day - b.day || a.time.localeCompare(b.time));
        store.commitTrip(
          {
            customItinerary: current,
            ...(payload.item.experienceId
              ? {
                  selectedExperienceIds: Array.from(
                    new Set([...store.trip.selectedExperienceIds, payload.item.experienceId])
                  ),
                }
              : {}),
            lastChange: {
              summary: `Added ${payload.item.title}`,
              details: [`Day ${payload.item.day} at ${payload.item.time}`],
              affectedIds: [payload.item.experienceId ?? payload.item.id],
              timestamp: Date.now(),
            },
          },
          `Added ${payload.item.title}`
        );
        return;
      }

      if (payload.operation === 'update' && payload.item) {
        const next = current.map((s) => (s.id === payload.item!.id ? payload.item! : s));
        store.commitTrip({ customItinerary: next }, `Updated ${payload.item.title}`);
        return;
      }

      if (payload.operation === 'remove' && (payload.stopId || payload.experienceId)) {
        const targetStop = current.find(
          (s) => s.id === payload.stopId || (payload.experienceId && s.experienceId === payload.experienceId)
        );
        if (!targetStop) return;
        const expId = payload.experienceId ?? targetStop.experienceId;
        store.commitTrip(
          {
            customItinerary: current.filter((s) => s.id !== targetStop.id),
            ...(expId
              ? {
                  selectedExperienceIds: store.trip.selectedExperienceIds.filter((id) => id !== expId),
                }
              : {}),
            lastChange: {
              summary: `Removed ${targetStop.title}`,
              details: ['Budget and timeline updated'],
              affectedIds: expId ? [expId] : [],
              timestamp: Date.now(),
            },
          },
          'Removed itinerary stop'
        );
        return;
      }

      if (payload.operation === 'reorder' && payload.stopId && payload.direction) {
        const idx = current.findIndex((s) => s.id === payload.stopId);
        if (idx === -1) return;
        if (current[idx].category === 'transit' || current[idx].category === 'stay') return;
        const swapIdx = payload.direction === 'up' ? idx - 1 : idx + 1;
        if (swapIdx < 0 || swapIdx >= current.length) return;
        if (current[swapIdx].category === 'transit' || current[swapIdx].category === 'stay') return;

        const tmpDay = current[idx].day;
        const tmpTime = current[idx].time;
        current[idx] = { ...current[idx], day: current[swapIdx].day, time: current[swapIdx].time };
        current[swapIdx] = { ...current[swapIdx], day: tmpDay, time: tmpTime };
        [current[idx], current[swapIdx]] = [current[swapIdx], current[idx]];
        store.commitTrip({ customItinerary: current }, 'Reordered itinerary stop');
      }
    },
  });

  // 11. setAgentStatus()
  registerUiAction('setAgentStatus', {
    schema: UI_ACTION_SCHEMAS.setAgentStatus,
    description: 'Update companion state, status caption, researching indicator, or error state.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      store.patchAgent({
        status: payload.status,
        ...(payload.message !== undefined ? { statusMessage: payload.message } : {}),
        ...(payload.activeTurnId !== undefined ? { activeTurnId: payload.activeTurnId } : {}),
        ...(payload.isResearching !== undefined ? { isResearching: payload.isResearching } : {}),
        ...(payload.error !== undefined ? { error: payload.error } : {}),
      });
    },
  });

  // 12. showBookingPreview() — read-only preview; NEVER confirms booking or charges payment
  registerUiAction('showBookingPreview', {
    schema: UI_ACTION_SCHEMAS.showBookingPreview,
    description: 'Display an itemized booking preview card. Confirmation always requires explicit user action.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      if (!payload.preview) {
        const nextStatus = payload.status ?? 'idle';
        const preservePreview =
          (nextStatus === 'awaiting_confirmation' || nextStatus === 'ready') &&
          Boolean(store.booking.preview);
        store.patchBooking({
          status: nextStatus,
          ...(preservePreview ? {} : { preview: null }),
          error: payload.error ?? null,
        });
        return;
      }
      store.patchBooking({
        status: payload.status ?? 'ready',
        preview: payload.preview,
        confirmedAt: null,
        bookingRef: null,
        error: payload.error ?? null,
      });
    },
  });

  // 13. requestUserConfirmation() — safety gate for bookings, payments, trade-offs, irreversible changes
  registerUiAction('requestUserConfirmation', {
    schema: UI_ACTION_SCHEMAS.requestUserConfirmation,
    description: 'Prompt the user for explicit approval before irreversible actions, bookings, or payments.',
    requiresUserConfirmation: true,
    execute: (payload) => {
      const store = useSafarStore.getState();
      store.patchUi({ pendingConfirmation: payload.confirmation });
      if (payload.confirmation.kind === 'booking' || payload.confirmation.kind === 'payment') {
        store.patchBooking({ status: 'awaiting_confirmation' });
      }
      store.patchAgent({ status: 'awaiting_confirmation', statusMessage: payload.confirmation.title });
    },
  });

  // Extensible helpers
  registerUiAction('setExperienceResults', {
    schema: UI_ACTION_SCHEMAS.setExperienceResults,
    description: 'Populate dynamic experience recommendations and optional selection list.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      if (store.trip.destinationId) {
        const currentDest = store.research.destinationsById[store.trip.destinationId];
        if (currentDest) {
          store.upsertDestination({ ...currentDest, experiences: payload.experiences });
        }
      }
      store.patchResearch({
        experiences: payload.experiences,
        experiencesStatus: payload.status ?? (payload.experiences.length === 0 ? 'empty' : 'success'),
        experiencesError: payload.error ?? null,
      });
      if (payload.selectedIds) {
        store.commitTrip({ selectedExperienceIds: payload.selectedIds }, 'Updated selected experiences', true);
      }
    },
  });

  registerUiAction('setResearchProgress', {
    schema: UI_ACTION_SCHEMAS.setResearchProgress,
    description: 'Stream partial progressive research step updates and weather context.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      store.patchResearch({
        steps: payload.steps,
        ...(payload.weather !== undefined ? { weather: payload.weather } : {}),
        ...(payload.status ? { status: payload.status } : {}),
        error: payload.error ?? null,
      });
      if (payload.isResearching !== undefined) {
        store.patchAgent({ isResearching: payload.isResearching });
      }
    },
  });

  registerUiAction('setCandidateDestinations', {
    schema: UI_ACTION_SCHEMAS.setCandidateDestinations,
    description: 'Populate candidate destinations for comparison during Destination Unknown discovery.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      payload.destinations?.forEach((d) => store.upsertDestination(d));
      store.commitTrip(
        {
          destinationId: null,
          candidateDestinationIds: payload.destinationIds,
          phase: 'discovery',
          view: 'explore',
          ...(payload.budgetPerPerson ? { budgetPerPerson: payload.budgetPerPerson } : {}),
        },
        'Compared destination candidates'
      );
      store.syncResearchFromDestination(null);
      store.patchMap({ mode: 'regional', showRoute: false });
    },
  });

  registerUiAction('setCoverImage', {
    schema: UI_ACTION_SCHEMAS.setCoverImage,
    description: 'Swap the AI-selected destination cover image.',
    execute: (payload) => {
      useSafarStore.getState().commitTrip({ customCoverImage: payload.url }, 'Updated cover image', true);
    },
  });

  // 19. navigateView()
  registerUiAction('navigateView', {
    schema: UI_ACTION_SCHEMAS.navigateView,
    description: 'Navigate the workspace to explore, map, tickets, stays, itinerary, or journal.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      const nextPhase =
        payload.view === 'journal'
          ? 'journal'
          : payload.view === 'itinerary'
            ? 'itinerary'
            : store.trip.phase === 'arrival'
              ? 'discovery'
              : store.trip.phase;
      store.commitTrip(
        {
          view: payload.view,
          phase: nextPhase,
          ...(payload.view === 'journal' ? { isComplete: true } : {}),
        },
        payload.reason ?? `Opened ${payload.view} view`
      );
      store.patchMap({ mobilePane: payload.view === 'map' ? 'map' : 'canvas' });
    },
  });

  // 20. patchDestinationMeta()
  registerUiAction('patchDestinationMeta', {
    schema: UI_ACTION_SCHEMAS.patchDestinationMeta,
    description: 'Incrementally patch destination tagline, photos, weather, sources, pricing summary, or origin distance.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      const { destinationId, gallery, galleryImages, ...rest } = payload;
      const mergedGallery = galleryImages ?? gallery;
      store.patchDestinationMeta(destinationId, {
        ...rest,
        ...(mergedGallery ? { galleryImages: mergedGallery } : {}),
      });
    },
  });

  // 21. highlightCard()
  registerUiAction('highlightCard', {
    schema: UI_ACTION_SCHEMAS.highlightCard,
    description: 'Highlight (and optionally open the view containing) a researched transport, stay, or experience card.',
    execute: (payload) => {
      const store = useSafarStore.getState();
      if (payload.view) {
        const nextPhase =
          payload.view === 'journal'
            ? 'journal'
            : payload.view === 'itinerary'
              ? 'itinerary'
              : store.trip.phase === 'arrival'
                ? 'discovery'
                : store.trip.phase;
        store.commitTrip(
          { view: payload.view, phase: nextPhase },
          payload.label ?? `Focused ${payload.kind}`,
          true
        );
        store.patchMap({ mobilePane: payload.view === 'map' ? 'map' : 'canvas' });
      }
      store.patchMap({
        activeTargetId: payload.targetId,
        highlightedTargetId: payload.targetId,
      });
      if (highlightTimer) window.clearTimeout(highlightTimer);
      if (payload.durationMs) {
        highlightTimer = window.setTimeout(() => {
          useSafarStore.getState().patchMap({ highlightedTargetId: null });
        }, payload.durationMs);
      }
    },
  });
}

bootstrapCoreActions();
