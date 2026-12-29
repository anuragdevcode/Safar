import { create } from 'zustand';
import {
  DESTINATIONS,
  createBlankTrip,
  createSavedUdaipurTrip,
} from '../data/destinations';
import type {
  BookingPreview,
  CompanionState,
  ConfirmationRequest,
  ConversationTurn,
  DestinationProfile,
  ExperienceCategory,
  ExperienceItem,
  ResearchStep,
  StayOption,
  TransportOption,
  TripSnapshot,
  TripState,
  UserProfile,
  WeatherProfile,
  WorkspaceStateSnapshot,
} from '../schemas/events';
import { computeBudget, detectBudgetConflict } from '../services/budget';
import type { DrawerKind } from '../components/DrawerSheet';

export type AsyncStatus = 'idle' | 'loading' | 'partial' | 'success' | 'empty' | 'error';

export type BookingStatus =
  | 'idle'
  | 'loading'
  | 'partial'
  | 'ready'
  | 'awaiting_confirmation'
  | 'confirmed'
  | 'error';

export interface EventLogEntry {
  id: string;
  timestamp: string;
  direction: 'in' | 'out' | 'action' | 'dropped' | 'error';
  label: string;
  detail?: string;
}

const DEFAULT_PROFILE: UserProfile = {
  name: 'Traveller',
  homeCity: 'Delhi',
  travelStyle: 'Balanced explorer',
  dietary: 'No restriction',
  accessibility: 'Standard access',
  voiceEnabled: true,
  ttsEnabled: false,
  preferredLanguage: 'en-IN',
};

function readStorage<T>(key: string, fallback: T): T {
  if (typeof window === 'undefined') return fallback;
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

const MAX_SAVED_CONVERSATION_TURNS = 100;

function writeStorage<T>(key: string, value: T): boolean {
  if (typeof window === 'undefined') return true;
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch (err) {
    console.error(`[Safar] Failed to persist ${key} to localStorage:`, err);
    return false;
  }
}

function removeStorage(key: string): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.removeItem(key);
  } catch {
    // ignore storage access errors
  }
}

function makeSessionId(): string {
  return `sess_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
}

export interface AgentSlice {
  status: CompanionState;
  statusMessage: string;
  sessionId: string;
  activeTurnId: string | null;
  cancelledTurnIds: string[];
  lastEventId: string | null;
  processedEventIds: string[];
  stateRevision: number;
  provider: 'mock' | 'ws' | 'rest';
  connectionStatus: 'disconnected' | 'connecting' | 'connected' | 'error';
  isResearching: boolean;
  liveTranscript: string;
  amplitude: number;
  error: string | null;
}

export interface ConversationSlice {
  turns: ConversationTurn[];
  quickPrompts: string[];
}

export interface PreferencesSlice {
  profile: UserProfile;
  interests: ExperienceCategory[];
  comfortLevel: TripState['comfortLevel'];
  dietary: string;
  accessibility: string;
}

export interface ResearchSlice {
  status: AsyncStatus;
  steps: ResearchStep[];
  weather: WeatherProfile | null;
  transportStatus: AsyncStatus;
  transportOptions: TransportOption[];
  transportError: string | null;
  hotelsStatus: AsyncStatus;
  stayOptions: StayOption[];
  hotelsError: string | null;
  experiencesStatus: AsyncStatus;
  experiences: ExperienceItem[];
  experiencesError: string | null;
  destinationsById: Record<string, DestinationProfile>;
  error: string | null;
  lastUpdatedAt: string | null;
}

export interface MapSlice {
  center: { lat: number; lng: number };
  zoom: number;
  mode: 'regional' | 'corridor' | 'local';
  activeTargetId: string | null;
  highlightedTargetId: string | null;
  pointerTarget: { x: number; y: number } | null;
  showRoute: boolean;
  routePoints: { lat: number; lng: number }[];
  mobilePane: 'canvas' | 'map';
}

export interface UiSlice {
  openDrawer: DrawerKind;
  pendingConfirmation: ConfirmationRequest | null;
  inputValue: string;
  errorBanner: string | null;
  showDevPanel: boolean;
  history: TripSnapshot[];
  savedTrips: TripState[];
  eventLog: EventLogEntry[];
}

export interface BookingSlice {
  status: BookingStatus;
  preview: BookingPreview | null;
  confirmedAt: string | null;
  bookingRef: string | null;
  error: string | null;
}

export interface SafarStoreState {
  agent: AgentSlice;
  conversation: ConversationSlice;
  preferences: PreferencesSlice;
  trip: TripState;
  research: ResearchSlice;
  map: MapSlice;
  ui: UiSlice;
  booking: BookingSlice;

  // Store mutation helpers (called by UI Action Registry & Event Dispatcher)
  patchAgent: (patch: Partial<AgentSlice>) => void;
  startTurn: (turnId?: string) => string;
  cancelTurn: (turnId?: string, reason?: string) => void;
  recordEventId: (eventId: string) => void;
  bumpRevision: () => number;
  appendLog: (entry: Omit<EventLogEntry, 'id' | 'timestamp'>) => void;
  clearLog: () => void;

  setConversationTurns: (turns: ConversationTurn[]) => void;
  appendTurn: (turn: ConversationTurn) => void;
  updateTurn: (id: string, patch: Partial<ConversationTurn>) => void;
  setQuickPrompts: (prompts: string[]) => void;

  updateProfile: (patch: Partial<UserProfile>) => void;
  updatePreferences: (patch: Partial<Omit<PreferencesSlice, 'profile'>>) => void;

  commitTrip: (patch: Partial<TripState>, label: string, skipHistory?: boolean) => void;
  loadTrip: (trip: TripState) => void;
  resetTrip: () => void;
  resetUserState: () => void;
  undoTrip: () => boolean;
  saveCurrentTrip: () => void;
  deleteSavedTrip: (id: string) => void;

  patchResearch: (patch: Partial<ResearchSlice>) => void;
  upsertDestination: (dest: DestinationProfile) => void;
  patchDestinationMeta: (
    destinationId: string,
    patch: Partial<
      Pick<
        DestinationProfile,
        | 'tagline'
        | 'heroImage'
        | 'galleryImages'
        | 'weather'
        | 'sources'
        | 'pricingSummary'
        | 'pricingExpiresAt'
        | 'distanceFromOriginKm'
        | 'countryCode'
        | 'photoAttribution'
        | 'bestMonths'
      >
    >
  ) => void;
  syncResearchFromDestination: (destinationId: string | null, month?: string) => void;

  patchMap: (patch: Partial<MapSlice>) => void;
  patchUi: (patch: Partial<UiSlice>) => void;
  patchBooking: (patch: Partial<BookingSlice>) => void;
  clearConfirmation: () => void;

  serializeWorkspaceState: () => WorkspaceStateSnapshot;
}

function nowTime(): string {
  return new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' });
}

// A streamed turn can contain several synchronous registry writes. They share
// one undo snapshot and retain the revision of the initiating user intent.
let applyingTurn: string | undefined;
let lastUndoTurn: string | undefined;
export function applyServerAction<T>(turn: string, action: () => T, manual: boolean): T {
  if (manual) lastUndoTurn = turn;
  applyingTurn = turn;
  try { return action(); } finally { applyingTurn = undefined; }
}

function blankWithProfile(profile: UserProfile) {
  return { ...createBlankTrip(), origin: profile.homeCity.trim() || 'Delhi',
    accessibility: profile.accessibility, dietary: profile.dietary };
}

const initialProfile = readStorage<UserProfile>('safar.profile.v1', DEFAULT_PROFILE);
const initialSavedTrips = readStorage<TripState[]>('safar.trips.v1', [createSavedUdaipurTrip()]);

export const useSafarStore = create<SafarStoreState>((set, get) => ({
  agent: {
    status: 'idle',
    statusMessage: '',
    sessionId: makeSessionId(),
    activeTurnId: null,
    cancelledTurnIds: [],
    lastEventId: null,
    processedEventIds: [],
    stateRevision: 1,
    provider: 'mock',
    connectionStatus: 'connected',
    isResearching: false,
    liveTranscript: '',
    amplitude: 0,
    error: null,
  },

  conversation: {
    turns: [],
    quickPrompts: [],
  },

  preferences: {
    profile: initialProfile,
    interests: [],
    comfortLevel: 'Balanced',
    dietary: initialProfile.dietary,
    accessibility: initialProfile.accessibility,
  },

  trip: blankWithProfile(initialProfile),

  research: {
    status: 'idle',
    steps: [],
    weather: null,
    transportStatus: 'idle',
    transportOptions: [],
    transportError: null,
    hotelsStatus: 'idle',
    stayOptions: [],
    hotelsError: null,
    experiencesStatus: 'idle',
    experiences: [],
    experiencesError: null,
    destinationsById: { ...DESTINATIONS },
    error: null,
    lastUpdatedAt: null,
  },

  map: {
    center: { lat: 26.8, lng: 77.2 },
    zoom: 5,
    mode: 'regional',
    activeTargetId: null,
    highlightedTargetId: null,
    pointerTarget: null,
    showRoute: false,
    routePoints: [],
    mobilePane: 'canvas',
  },

  ui: {
    openDrawer: null,
    pendingConfirmation: null,
    inputValue: '',
    errorBanner: null,
    showDevPanel: false,
    history: [],
    savedTrips: initialSavedTrips,
    eventLog: [],
  },

  booking: {
    status: 'idle',
    preview: null,
    confirmedAt: null,
    bookingRef: null,
    error: null,
  },

  patchAgent: (patch) =>
    set((s) => ({ agent: { ...s.agent, ...patch } })),

  startTurn: (turnId) => {
    const id = turnId ?? `turn_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 5)}`;
    set((s) => ({
      agent: {
        ...s.agent,
        activeTurnId: id,
        error: null,
        stateRevision: s.agent.stateRevision + 1,
      },
    }));
    return id;
  },

  cancelTurn: (turnId, reason) =>
    set((s) => {
      const target = turnId ?? s.agent.activeTurnId;
      const cancelled = target && !s.agent.cancelledTurnIds.includes(target)
        ? [...s.agent.cancelledTurnIds.slice(-30), target]
        : s.agent.cancelledTurnIds;
      return {
        agent: {
          ...s.agent,
          activeTurnId: target === s.agent.activeTurnId ? null : s.agent.activeTurnId,
          cancelledTurnIds: cancelled,
          isResearching: false,
          status: 'interrupted',
          statusMessage: reason ?? 'Interrupted by user.',
        },
        research: {
          ...s.research,
          steps: s.research.steps.map((step) =>
            step.status === 'active' || step.status === 'pending'
              ? { ...step, status: 'interrupted', detail: reason ?? 'Paused for your update' }
              : step
          ),
        },
      };
    }),

  recordEventId: (eventId) =>
    set((s) => ({
      agent: {
        ...s.agent,
        lastEventId: eventId,
        processedEventIds: [...s.agent.processedEventIds.slice(-120), eventId],
      },
    })),

  bumpRevision: () => {
    const next = get().agent.stateRevision + 1;
    set((s) => ({ agent: { ...s.agent, stateRevision: next } }));
    return next;
  },

  appendLog: (entry) =>
    set((s) => ({
      ui: {
        ...s.ui,
        eventLog: [
          {
            id: `log_${Date.now()}_${Math.random().toString(36).slice(2, 5)}`,
            timestamp: nowTime(),
            ...entry,
          },
          ...s.ui.eventLog.slice(0, 79),
        ],
      },
    })),

  clearLog: () => set((s) => ({ ui: { ...s.ui, eventLog: [] } })),

  setConversationTurns: (turns) =>
    set((s) => ({
      conversation: { ...s.conversation, turns },
      trip: { ...s.trip, conversation: turns },
    })),

  appendTurn: (turn) =>
    set((s) => {
      const turns = [...s.conversation.turns, turn];
      return {
        conversation: { ...s.conversation, turns },
        trip: { ...s.trip, conversation: turns },
      };
    }),

  updateTurn: (id, patch) =>
    set((s) => {
      const turns = s.conversation.turns.map((t) => (t.id === id ? { ...t, ...patch } : t));
      return {
        conversation: { ...s.conversation, turns },
        trip: { ...s.trip, conversation: turns },
      };
    }),

  setQuickPrompts: (prompts) =>
    set((s) => ({ conversation: { ...s.conversation, quickPrompts: prompts } })),

  updateProfile: (patch) =>
    set((s) => {
      const next = { ...s.preferences.profile, ...patch };
      const persisted = writeStorage('safar.profile.v1', next);
      return {
        ...(s.trip.phase === 'arrival' ? { trip: { ...s.trip, origin: next.homeCity.trim() || 'Delhi',
          dietary: next.dietary, accessibility: next.accessibility } } : {}),
        preferences: {
          ...s.preferences,
          profile: next,
          dietary: patch.dietary ?? s.preferences.dietary,
          accessibility: patch.accessibility ?? s.preferences.accessibility,
        },
        ...(persisted ? {} : { ui: { ...s.ui, errorBanner: 'Device storage is full; profile changes are kept for this session only.' } }),
      };
    }),

  updatePreferences: (patch) =>
    set((s) => ({
      preferences: { ...s.preferences, ...patch },
      trip: {
        ...s.trip,
        ...(patch.interests ? { interests: patch.interests } : {}),
        ...(patch.comfortLevel ? { comfortLevel: patch.comfortLevel } : {}),
        ...(patch.dietary ? { dietary: patch.dietary } : {}),
        ...(patch.accessibility ? { accessibility: patch.accessibility } : {}),
      },
    })),

  commitTrip: (patch, label, skipHistory = false) =>
    set((s) => {
      const nextTrip: TripState = {
        ...s.trip,
        ...(patch.month && patch.month !== s.trip.month ? { startDate: null } : {}),
        ...patch,
        updatedAt: 'Just now',
      };
      const tracked = applyingTurn ? applyingTurn !== lastUndoTurn : !skipHistory;
      if (applyingTurn) lastUndoTurn = applyingTurn;
      const invalidates = ['destinationId', 'days', 'month', 'startDate', 'origin', 'travellers', 'transportMode',
        'stayStyle', 'selectedExperienceIds', 'budgetPerPerson', 'dateFlexibility'].some(key => key in patch);
      const nextHistory =
        tracked && s.trip.phase !== 'arrival'
          ? [...s.ui.history.slice(-14), { trip: s.trip, label }]
          : s.ui.history;

      const syncedTurns = patch.conversation ?? s.conversation.turns;
      return {
        trip: { ...nextTrip, conversation: syncedTurns },
        ...('destinationId' in patch || 'transportMode' in patch || 'origin' in patch
          ? { map: { ...s.map, routePoints: [] } } : {}),
        conversation: { ...s.conversation, turns: syncedTurns },
        preferences: {
          ...s.preferences,
          interests: nextTrip.interests,
          comfortLevel: nextTrip.comfortLevel,
          dietary: nextTrip.dietary,
          accessibility: nextTrip.accessibility,
        },
        agent: {
          ...s.agent,
          stateRevision: s.agent.stateRevision + (applyingTurn ? 0 : 1),
          ...(invalidates && s.agent.status === 'awaiting_confirmation'
            ? { status: 'idle' as const, statusMessage: '' }
            : {}),
        },
        ui: { ...s.ui, history: nextHistory, ...(invalidates ? { pendingConfirmation: null } : {}) },
        ...(invalidates ? { booking: { status: 'idle' as const, bookingRef: null, preview: null, confirmedAt: null, error: null } } : {}),
      };
    }),

  loadTrip: (loaded) => {
    if (loaded.destinationProfile) {
      get().upsertDestination(loaded.destinationProfile);
    }
    const dest = loaded.destinationId ? get().research.destinationsById[loaded.destinationId] : null;
    set((s) => ({
      trip: { ...loaded },
      conversation: { turns: loaded.conversation ?? [], quickPrompts: [] },
      preferences: {
        ...s.preferences,
        interests: loaded.interests,
        comfortLevel: loaded.comfortLevel,
        dietary: loaded.dietary,
        accessibility: loaded.accessibility,
      },
      research: {
        ...s.research,
        status: dest ? 'success' : 'idle',
        steps: loaded.researchSteps ?? [],
        weather: dest ? dest.weather[loaded.month] ?? dest.weather.default : null,
        transportStatus: dest ? 'success' : 'idle',
        transportOptions: dest?.transportOptions ?? [],
        hotelsStatus: dest ? 'success' : 'idle',
        stayOptions: dest?.stayOptions ?? [],
        experiencesStatus: dest ? 'success' : 'idle',
        experiences: dest?.experiences ?? [],
        error: null,
      },
      map: {
        ...s.map,
        activeTargetId: null,
        highlightedTargetId: null,
        pointerTarget: null,
        routePoints: [],
        center: dest?.coords ?? { lat: 26.8, lng: 77.2 },
        showRoute: Boolean(dest),
        mode: dest ? 'corridor' : 'regional',
      },
      booking: {
        status: 'idle',
        preview: null,
        confirmedAt: null,
        bookingRef: null,
        error: null,
      },
      agent: {
        ...s.agent,
        status: 'idle',
        statusMessage: '',
        activeTurnId: null,
        liveTranscript: '',
        error: null,
        isResearching: false,
        stateRevision: s.agent.stateRevision + 1,
      },
      ui: {
        ...s.ui,
        inputValue: '',
        history: [],
        pendingConfirmation: null,
        errorBanner: null,
      },
    }));
  },

  resetTrip: () =>
    set((s) => ({
      trip: blankWithProfile(s.preferences.profile),
      preferences: { ...s.preferences, interests: [], comfortLevel: 'Balanced',
        dietary: s.preferences.profile.dietary, accessibility: s.preferences.profile.accessibility },
      conversation: { turns: [], quickPrompts: [] },
      research: {
        ...s.research,
        status: 'idle',
        steps: [],
        weather: null,
        transportStatus: 'idle',
        transportOptions: [],
        transportError: null,
        hotelsStatus: 'idle',
        stayOptions: [],
        hotelsError: null,
        experiencesStatus: 'idle',
        experiences: [],
        experiencesError: null,
        error: null,
      },
      map: {
        ...s.map,
        activeTargetId: null,
        highlightedTargetId: null,
        pointerTarget: null,
        showRoute: false,
        routePoints: [],
        mode: 'regional',
      },
      booking: {
        status: 'idle',
        preview: null,
        confirmedAt: null,
        bookingRef: null,
        error: null,
      },
      agent: {
        ...s.agent,
        status: 'idle',
        statusMessage: '',
        activeTurnId: null,
        isResearching: false,
        liveTranscript: '',
        error: null,
        stateRevision: s.agent.stateRevision + 1,
      },
      ui: {
        ...s.ui,
        history: [],
        pendingConfirmation: null,
        errorBanner: null,
      },
    })),

  resetUserState: () => {
    removeStorage('safar.profile.v1');
    removeStorage('safar.trips.v1');
    set(() => ({
      agent: {
        status: 'idle',
        statusMessage: '',
        sessionId: makeSessionId(),
        activeTurnId: null,
        cancelledTurnIds: [],
        lastEventId: null,
        processedEventIds: [],
        stateRevision: 1,
        provider: 'mock',
        connectionStatus: 'disconnected',
        isResearching: false,
        liveTranscript: '',
        amplitude: 0,
        error: null,
      },
      conversation: {
        turns: [],
        quickPrompts: [],
      },
      preferences: {
        profile: { ...DEFAULT_PROFILE },
        interests: [],
        comfortLevel: 'Balanced',
        dietary: DEFAULT_PROFILE.dietary,
        accessibility: DEFAULT_PROFILE.accessibility,
      },
      trip: blankWithProfile(DEFAULT_PROFILE),
      research: {
        status: 'idle',
        steps: [],
        weather: null,
        transportStatus: 'idle',
        transportOptions: [],
        transportError: null,
        hotelsStatus: 'idle',
        stayOptions: [],
        hotelsError: null,
        experiencesStatus: 'idle',
        experiences: [],
        experiencesError: null,
        destinationsById: { ...DESTINATIONS },
        error: null,
        lastUpdatedAt: null,
      },
      map: {
        center: { lat: 26.8, lng: 77.2 },
        zoom: 5,
        mode: 'regional',
        activeTargetId: null,
        highlightedTargetId: null,
        pointerTarget: null,
        showRoute: false,
        routePoints: [],
        mobilePane: 'canvas',
      },
      ui: {
        openDrawer: null,
        pendingConfirmation: null,
        inputValue: '',
        errorBanner: null,
        showDevPanel: false,
        history: [],
        savedTrips: [createSavedUdaipurTrip()],
        eventLog: [],
      },
      booking: {
        status: 'idle',
        preview: null,
        confirmedAt: null,
        bookingRef: null,
        error: null,
      },
    }));
  },

  undoTrip: () => {
    const { history } = get().ui;
    if (history.length === 0) return false;
    const last = history[history.length - 1];
    set((s) => ({
      trip: { ...last.trip, conversation: s.conversation.turns },
      preferences: { ...s.preferences, interests: last.trip.interests, comfortLevel: last.trip.comfortLevel,
        dietary: last.trip.dietary, accessibility: last.trip.accessibility },
      booking: { status: 'idle', bookingRef: null, preview: null, confirmedAt: null, error: null },
      map: { ...s.map, routePoints: [], showRoute: Boolean(last.trip.destinationId) },
      conversation: { ...s.conversation, turns: s.conversation.turns },
      ui: { ...s.ui, pendingConfirmation: null, history: history.slice(0, -1) },
      agent: { ...s.agent, status: 'idle', stateRevision: s.agent.stateRevision + 1 },
    }));
    get().syncResearchFromDestination(last.trip.destinationId, last.trip.month);
    return true;
  },

  saveCurrentTrip: () =>
    set((s) => {
      const dest = s.trip.destinationId ? s.research.destinationsById[s.trip.destinationId] : null;
      const isDynamic = Boolean(dest && !DESTINATIONS[dest.id]);
      const next: TripState = {
        ...s.trip,
        conversation: s.conversation.turns.slice(-MAX_SAVED_CONVERSATION_TURNS),
        researchSteps: s.research.steps,
        pendingInspiration: null,
        destinationProfile: isDynamic ? dest : null,
        updatedAt: 'Saved just now',
      };
      const idx = s.ui.savedTrips.findIndex((t) => t.id === next.id);
      const savedTrips =
        idx >= 0
          ? s.ui.savedTrips.map((item, i) => (i === idx ? next : item))
          : [next, ...s.ui.savedTrips];
      const persisted = writeStorage('safar.trips.v1', savedTrips);
      return {
        ui: {
          ...s.ui,
          savedTrips,
          ...(persisted ? {} : { errorBanner: 'Device storage is full; this trip is kept for this session only.' }),
        },
      };
    }),

  deleteSavedTrip: (id) =>
    set((s) => {
      const savedTrips = s.ui.savedTrips.filter((t) => t.id !== id);
      const persisted = writeStorage('safar.trips.v1', savedTrips);
      return {
        ui: {
          ...s.ui,
          savedTrips,
          ...(persisted ? {} : { errorBanner: 'Device storage could not be updated.' }),
        },
      };
    }),

  patchResearch: (patch) =>
    set((s) => ({
      research: { ...s.research, ...patch, lastUpdatedAt: nowTime() },
      ...(patch.steps ? { trip: { ...s.trip, researchSteps: patch.steps } } : {}),
    })),

  upsertDestination: (dest) =>
    set((s) => ({
      research: {
        ...s.research,
        destinationsById: {
          ...s.research.destinationsById,
          [dest.id]: dest,
        },
      },
    })),

  patchDestinationMeta: (destinationId, patch) =>
    set((s) => {
      const existing = s.research.destinationsById[destinationId];
      if (!existing) return s;
      const mergedWeather = patch.weather
        ? { ...existing.weather, ...patch.weather }
        : existing.weather;
      const mergedSources = patch.sources
        ? { ...(existing.sources ?? {}), ...patch.sources }
        : existing.sources;
      const mergedPricing = patch.pricingSummary
        ? { ...(existing.pricingSummary ?? {}), ...patch.pricingSummary }
        : existing.pricingSummary;
      const updated: DestinationProfile = {
        ...existing,
        ...patch,
        weather: mergedWeather,
        sources: mergedSources,
        pricingSummary: mergedPricing,
      };
      const isActive = s.trip.destinationId === destinationId;
      const activeWeather = isActive
        ? mergedWeather[s.trip.month] ?? mergedWeather.default ?? s.research.weather
        : s.research.weather;
      return {
        research: {
          ...s.research,
          destinationsById: {
            ...s.research.destinationsById,
            [destinationId]: updated,
          },
          weather: activeWeather,
          lastUpdatedAt: nowTime(),
        },
      };
    }),

  syncResearchFromDestination: (destinationId, month) =>
    set((s) => {
      if (!destinationId) {
        return {
          research: {
            ...s.research,
            weather: null,
            transportOptions: [],
            stayOptions: [],
            experiences: [],
            transportStatus: 'idle',
            hotelsStatus: 'idle',
            experiencesStatus: 'idle',
          },
        };
      }
      const dest = s.research.destinationsById[destinationId];
      if (!dest) return s;
      const effectiveMonth = month ?? s.trip.month;
      return {
        research: {
          ...s.research,
          weather: dest.weather[effectiveMonth] ?? dest.weather.default ?? null,
          transportOptions: dest.transportOptions,
          transportStatus: dest.transportOptions.length > 0 ? 'success' : 'empty',
          stayOptions: dest.stayOptions,
          hotelsStatus: dest.stayOptions.length > 0 ? 'success' : 'empty',
          experiences: dest.experiences,
          experiencesStatus: dest.experiences.length > 0 ? 'success' : 'empty',
          error: null,
        },
      };
    }),

  patchMap: (patch) =>
    set((s) => ({ map: { ...s.map, ...patch } })),

  patchUi: (patch) =>
    set((s) => ({ ui: { ...s.ui, ...patch } })),

  patchBooking: (patch) =>
    set((s) => ({ booking: { ...s.booking, ...patch } })),

  clearConfirmation: () =>
    set((s) => ({
      ui: { ...s.ui, pendingConfirmation: null },
      agent: {
        ...s.agent,
        status: s.agent.status === 'awaiting_confirmation' ? 'idle' : s.agent.status,
        statusMessage: s.agent.status === 'awaiting_confirmation' ? '' : s.agent.statusMessage,
      },
    })),

  serializeWorkspaceState: () => {
    const s = get();
    const dest = s.trip.destinationId ? s.research.destinationsById[s.trip.destinationId] : null;
    const budget = computeBudget(s.trip, s.research.destinationsById);
    const conflict = detectBudgetConflict(s.trip, s.research.destinationsById);
    const isDynamicDestination = Boolean(dest && (dest.isDynamic || !DESTINATIONS[dest.id]));
    const transportList =
      s.research.transportOptions.length > 0
        ? s.research.transportOptions
        : dest?.transportOptions ?? [];
    const stayList =
      s.research.stayOptions.length > 0
        ? s.research.stayOptions
        : dest?.stayOptions ?? [];
    const expList =
      s.research.experiences.length > 0
        ? s.research.experiences
        : dest?.experiences ?? [];

    return {
      sessionId: s.agent.sessionId,
      stateRevision: s.agent.stateRevision,
      activeTurnId: s.agent.activeTurnId,
      agentStatus: s.agent.status,
      phase: s.trip.phase,
      view: s.trip.view,
      destinationName: dest?.name ?? null,
      isDynamicDestination,
      loadedPricingSummary: dest?.pricingSummary ?? null,
      availableViews: ['explore', 'map', 'itinerary', 'tickets', 'stays', 'journal'],
      highlightedTargetId: s.map.highlightedTargetId ?? s.map.activeTargetId,
      shownTransportModes: Array.from(new Set(transportList.map((t) => t.mode))),
      shownStayIds: stayList.slice(0, 12).map((st) => st.id),
      shownExperienceIds: expList.slice(0, 20).map((e) => e.id),
      trip: {
        id: s.trip.id,
        title: s.trip.title,
        origin: s.trip.origin,
        destinationId: s.trip.destinationId,
        destinationName: dest?.name ?? null,
        candidateDestinationIds: s.trip.candidateDestinationIds,
        travellers: s.trip.travellers,
        month: s.trip.month,
        startDate: s.trip.startDate,
        days: s.trip.days,
        dateFlexibility: s.trip.dateFlexibility,
        budgetPerPerson: s.trip.budgetPerPerson,
        transportMode: s.trip.transportMode,
        stayStyle: s.trip.stayStyle,
        selectedExperienceIds: s.trip.selectedExperienceIds,
        customItinerary: s.trip.customItinerary,
        savedExperienceIds: s.trip.savedExperienceIds,
        dismissedExperienceIds: s.trip.dismissedExperienceIds,
      },
      preferences: {
        interests: s.preferences.interests,
        comfortLevel: s.preferences.comfortLevel,
        dietary: s.preferences.dietary,
        accessibility: s.preferences.accessibility,
        preferredLanguage: s.preferences.profile.preferredLanguage,
      },
      budget,
      hasConflict: Boolean(conflict),
      conflict,
      map: {
        activeTargetId: s.map.activeTargetId,
        showRoute: s.map.showRoute,
        mode: s.map.mode,
      },
      booking: {
        status: s.booking.status,
        hasPreview: Boolean(s.booking.preview),
        bookingRef: s.booking.bookingRef,
      },
      pendingConfirmationId: s.ui.pendingConfirmation?.id ?? null,
      recentConversation: s.conversation.turns.slice(-8).map((t) => ({
        role: t.role,
        text: t.text,
        source: t.source,
      })),
    };
  },
}));
