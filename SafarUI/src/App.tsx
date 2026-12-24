import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AnimatePresence, LayoutGroup, MotionConfig, motion } from 'motion/react';
import {
  Map as MapIcon,
  Check,
  X,
  CreditCard,
  Menu,
} from 'lucide-react';
import { DESTINATIONS } from './data/destinations';
import type {
  BudgetConflict,
  ExperienceCategory,
  ExperienceItem,
  TripState,
  WorkspaceView,
} from './schemas/events';
import {
  buildItinerary,
  computeBudget,
  detectBudgetConflict,
  getDestination,
  getSelectedStay,
  getSelectedTransport,
} from './services/budget';
import { matchInspiration } from './services/nlu';
import {
  isVoiceRecognitionSupported,
  speakReply,
  startVoiceCapture,
  stopAllSpeech,
  type SpeechSessionHandle,
} from './services/sarvam';
import { useSafarStore } from './store/useSafarStore';
import { buildCurrentBookingPreview, runUiAction } from './actions/uiActionRegistry';
import {
  disposeRealtimeTransport,
  emitUserIntent,
  initRealtimeTransport,
} from './services/intentRouter';
import { SafarLogo } from './components/SafarLogo';
import { ArrivalCanvas } from './components/ArrivalCanvas';
import { CompanionDock } from './components/CompanionDock';
import { ContextualControls } from './components/ContextualControls';
import { SafarMap } from './components/SafarMap';
import { ExperienceCards } from './components/ExperienceCards';
import { ResearchStrip } from './components/ResearchStrip';
import { DestinationCompare } from './components/DestinationCompare';
import { ItineraryPanel } from './components/ItineraryPanel';
import { JournalDocument } from './components/JournalDocument';
import { DrawerSheet } from './components/DrawerSheet';
import { DestinationCover } from './components/DestinationCover';
import { LiveJourneyBoard } from './components/LiveJourneyBoard';
import { TransitTicket } from './components/TransitTicket';
import { BookingPreviewPanel } from './components/BookingPreviewPanel';
import { AsyncStateBoundary } from './components/AsyncStateBoundary';
import { DevEventPanel } from './components/DevEventPanel';
import { SidebarNav } from './components/SidebarNav';
import { TicketsView } from './components/TicketsView';
import { StaysView } from './components/StaysView';

const IS_DEV = Boolean(
  (import.meta as ImportMeta & { env?: { DEV?: boolean } }).env?.DEV
);

export default function App() {
  // Centralized Zustand store — single source of truth across all 8 slices
  const agent = useSafarStore((s) => s.agent);
  const conversation = useSafarStore((s) => s.conversation);
  const preferences = useSafarStore((s) => s.preferences);
  const trip = useSafarStore((s) => s.trip);
  const research = useSafarStore((s) => s.research);
  const mapState = useSafarStore((s) => s.map);
  const ui = useSafarStore((s) => s.ui);
  const booking = useSafarStore((s) => s.booking);

  const patchAgent = useSafarStore((s) => s.patchAgent);
  const patchMap = useSafarStore((s) => s.patchMap);
  const patchUi = useSafarStore((s) => s.patchUi);
  const patchBooking = useSafarStore((s) => s.patchBooking);
  const updateProfile = useSafarStore((s) => s.updateProfile);
  const commitTrip = useSafarStore((s) => s.commitTrip);
  const loadTrip = useSafarStore((s) => s.loadTrip);
  const resetTrip = useSafarStore((s) => s.resetTrip);
  const undoTrip = useSafarStore((s) => s.undoTrip);
  const saveCurrentTrip = useSafarStore((s) => s.saveCurrentTrip);
  const deleteSavedTrip = useSafarStore((s) => s.deleteSavedTrip);
  const syncResearchFromDestination = useSafarStore((s) => s.syncResearchFromDestination);
  const confirmBookingExplicitly = useSafarStore((s) => s.confirmBookingExplicitly);
  const clearConfirmation = useSafarStore((s) => s.clearConfirmation);

  const speechHandleRef = useRef<SpeechSessionHandle | null>(null);
  const stopSpeakRef = useRef<(() => void) | null>(null);
  const voiceSupported = useMemo(() => isVoiceRecognitionSupported(), []);
  const [sidebarMobileOpen, setSidebarMobileOpen] = useState(false);
  const [mapDayFilter, setMapDayFilter] = useState<number | 'all'>('all');

  const destinationCatalog = research.destinationsById;
  const destinationList = useMemo(
    () => Object.values(destinationCatalog),
    [destinationCatalog]
  );

  const destination = useMemo(
    () => getDestination(trip, destinationCatalog),
    [trip, destinationCatalog]
  );
  const budget = useMemo(
    () => computeBudget(trip, destinationCatalog),
    [trip, destinationCatalog]
  );
  const conflict = useMemo(
    () => detectBudgetConflict(trip, destinationCatalog),
    [trip, destinationCatalog]
  );
  const itineraryStops = useMemo(
    () => buildItinerary(trip, destinationCatalog),
    [trip, destinationCatalog]
  );

  const availableMapDays = useMemo(() => {
    const days = Array.from(
      new Set([
        ...itineraryStops.map((s) => s.day),
        ...(trip.destinationId
          ? (destinationCatalog[trip.destinationId]?.experiences ?? []).map((e) => e.dayHint)
          : []),
      ])
    ).sort((a, b) => a - b);
    return days;
  }, [itineraryStops, trip.destinationId, destinationCatalog]);

  // Use event-supplied dynamic transport/stay lists when available, falling back to active destination catalog
  const activeTransportOptions =
    research.transportOptions.length > 0
      ? research.transportOptions
      : destination?.transportOptions ?? [];
  const activeStayOptions =
    research.stayOptions.length > 0
      ? research.stayOptions
      : destination?.stayOptions ?? [];
  const activeExperiences =
    research.experiences.length > 0
      ? research.experiences
      : destination?.experiences ?? [];

  const activeTransport = useMemo(() => {
    if (!destination) return null;
    return (
      activeTransportOptions.find((t) => t.mode === trip.transportMode) ??
      activeTransportOptions[0] ??
      getSelectedTransport(trip, destination)
    );
  }, [destination, activeTransportOptions, trip]);

  const activeStay = useMemo(() => {
    if (!destination) return null;
    return (
      activeStayOptions.find((s) => s.style === trip.stayStyle) ??
      activeStayOptions[0] ??
      getSelectedStay(trip, destination)
    );
  }, [destination, activeStayOptions, trip]);

  const candidateDestinations = useMemo(() => {
    if (trip.candidateDestinationIds.length > 0) {
      return trip.candidateDestinationIds
        .map((id) => destinationCatalog[id])
        .filter(Boolean);
    }
    return destinationList;
  }, [trip.candidateDestinationIds, destinationCatalog, destinationList]);

  const latestReply = useMemo(() => {
    for (let i = conversation.turns.length - 1; i >= 0; i -= 1) {
      if (conversation.turns[i].role === 'safar') return conversation.turns[i].text;
    }
    return '';
  }, [conversation.turns]);

  const weather = useMemo(() => {
    if (research.weather) return research.weather;
    if (!destination) return null;
    return destination.weather[trip.month] ?? destination.weather.default ?? null;
  }, [research.weather, destination, trip.month]);

  const isSavedTrip = ui.savedTrips.some((t) => t.id === trip.id);

  // Lifecycle: connect transport adapter on mount, clean up speech/timers on unmount
  useEffect(() => {
    initRealtimeTransport();
    return () => {
      disposeRealtimeTransport();
      speechHandleRef.current?.cancel();
      stopAllSpeech();
    };
  }, []);

  // Keyboard escape closes drawers or stops listening
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (ui.openDrawer) patchUi({ openDrawer: null });
        else if (agent.status === 'listening') {
          speechHandleRef.current?.stop();
          patchAgent({ status: 'idle', liveTranscript: '' });
        }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [ui.openDrawer, agent.status, patchUi, patchAgent]);

  const sayReply = useCallback(
    (replyText: string, awaitingConfirmation?: boolean) => {
      stopSpeakRef.current?.();
      stopSpeakRef.current = speakReply(
        replyText,
        preferences.profile.ttsEnabled,
        preferences.profile.preferredLanguage,
        () => patchAgent({ status: 'speaking' }),
        () =>
          patchAgent({
            status: awaitingConfirmation ? 'awaiting_confirmation' : 'idle',
          })
      );
    },
    [preferences.profile.ttsEnabled, preferences.profile.preferredLanguage, patchAgent]
  );

  // Unified handler for voice transcripts and chat box input -> structured intent funnel
  const handleUserMessage = useCallback(
    (text: string, source: 'voice' | 'text' | 'action' = 'text') => {
      const clean = text.trim();
      if (!clean) return;
      patchUi({ errorBanner: null });
      patchAgent({ liveTranscript: '' });

      void emitUserIntent(source === 'voice' ? 'user.voice' : 'user.message', { text: clean, source }, {
        onLocalReply: (reply) => sayReply(reply),
      });
    },
    [patchUi, patchAgent, sayReply]
  );

  const handleToggleMic = useCallback(() => {
    if (agent.status === 'listening') {
      speechHandleRef.current?.stop();
      patchAgent({ status: 'idle' });
      return;
    }

    stopSpeakRef.current?.();
    patchUi({ errorBanner: null });
    patchAgent({ liveTranscript: '', status: 'listening' });

    speechHandleRef.current = startVoiceCapture(preferences.profile.preferredLanguage, {
      onInterim: (interim) => patchAgent({ liveTranscript: interim }),
      onFinal: (finalText) => {
        patchAgent({ liveTranscript: '' });
        speechHandleRef.current?.stop();
        handleUserMessage(finalText, 'voice');
      },
      onAmplitude: (level) => patchAgent({ amplitude: level }),
      onError: (_code, message) => {
        patchAgent({ amplitude: 0, liveTranscript: '', status: 'error_recovery', error: message });
        patchUi({ errorBanner: message });
      },
      onEnd: () => {
        patchAgent({ amplitude: 0 });
        if (useSafarStore.getState().agent.status === 'listening') {
          patchAgent({ status: 'idle' });
        }
      },
    });
  }, [agent.status, preferences.profile.preferredLanguage, handleUserMessage, patchAgent, patchUi]);

  const handleInterrupt = useCallback(() => {
    void emitUserIntent('user.turn.cancel', { turnId: agent.activeTurnId });
  }, [agent.activeTurnId]);

  const handleUploadInspiration = useCallback(
    (file: File) => {
      const previewUrl = URL.createObjectURL(file);
      const match = matchInspiration({ sourceType: 'image', label: file.name });
      const dest = destinationCatalog[match.destinationId] ?? DESTINATIONS[match.destinationId];
      if (!dest) return;

      void runUiAction('setDestination', {
        destinationId: dest.id,
        destination: dest,
        phase: 'conversation',
        view: 'explore',
        reason: 'Inspiration photo matched',
      });
      commitTrip(
        {
          pendingInspiration: {
            sourceType: 'image',
            label: file.name,
            previewUrl,
            matchedDestinationId: dest.id,
            confidenceNote: match.confidenceNote,
          },
        },
        'Inspiration photo attached',
        true
      );
      void emitUserIntent('user.inspiration.submit', {
        sourceType: 'image',
        label: file.name,
        matchedDestinationId: dest.id,
      });
    },
    [destinationCatalog, commitTrip]
  );

  const handleSubmitLink = useCallback(
    (url: string) => {
      const match = matchInspiration({ sourceType: 'link', label: url, rawInput: url });
      const dest = destinationCatalog[match.destinationId] ?? DESTINATIONS[match.destinationId];
      if (!dest) return;

      void runUiAction('setDestination', {
        destinationId: dest.id,
        destination: dest,
        phase: 'conversation',
        view: 'explore',
        reason: 'Inspiration link matched',
      });
      commitTrip(
        {
          pendingInspiration: {
            sourceType: 'link',
            label: url,
            rawInput: url,
            matchedDestinationId: dest.id,
            confidenceNote: match.confidenceNote,
          },
        },
        'Inspiration link attached',
        true
      );
      void emitUserIntent('user.inspiration.submit', {
        sourceType: 'link',
        url,
        matchedDestinationId: dest.id,
      });
    },
    [destinationCatalog, commitTrip]
  );

  const handleSelectDestination = useCallback(
    (destId: string) => {
      const dest = destinationCatalog[destId];
      if (!dest) return;
      void runUiAction('setDestination', {
        destinationId: destId,
        destination: dest,
        phase: 'discovery',
        view: 'explore',
      }, 'user');
      void emitUserIntent('user.destination.select', { destinationId: destId });
    },
    [destinationCatalog]
  );

  const handleToggleExperience = useCallback(
    (id: string) => {
      const exists = trip.selectedExperienceIds.includes(id);
      const next = exists
        ? trip.selectedExperienceIds.filter((x) => x !== id)
        : [...trip.selectedExperienceIds, id];
      commitTrip(
        {
          selectedExperienceIds: next,
          customItinerary: null,
          lastChange: {
            summary: exists ? 'Removed stop from journey' : 'Added stop to journey',
            details: ['Itinerary and estimated budget updated immediately'],
            affectedIds: [id],
            timestamp: Date.now(),
          },
        },
        exists ? 'Removed experience' : 'Added experience'
      );
      void emitUserIntent('user.experience.toggle', { experienceId: id, selected: !exists });
    },
    [trip.selectedExperienceIds, commitTrip]
  );

  const handleMoveStop = useCallback(
    (stopId: string, direction: 'up' | 'down') => {
      void runUiAction('updateItineraryItem', { operation: 'reorder', stopId, direction }, 'user');
      void emitUserIntent('user.itinerary.edit', { operation: 'reorder', stopId, direction });
    },
    []
  );

  const handleApplyConflictAlternative = useCallback(
    (alt: BudgetConflict['alternatives'][number]) => {
      if (alt.patch.transportMode) {
        void runUiAction('showTransportOptions', { selectedMode: alt.patch.transportMode }, 'user');
      }
      if (alt.patch.stayStyle) {
        void runUiAction('showHotels', { selectedStyle: alt.patch.stayStyle }, 'user');
      }
      if (alt.patch.budgetPerPerson) {
        void runUiAction('updateBudget', { budgetPerPerson: alt.patch.budgetPerPerson }, 'user');
      }
      if (alt.patch.removeExpId) {
        void runUiAction('updateItineraryItem', {
          operation: 'remove',
          experienceId: alt.patch.removeExpId,
        }, 'user');
      }
      void emitUserIntent('user.trip.update', { alternativeId: alt.id, patch: alt.patch });
    },
    []
  );

  const handleRequestBookingPreview = useCallback(() => {
    buildCurrentBookingPreview();
    void emitUserIntent('user.booking.request', { destinationId: trip.destinationId });
  }, [trip.destinationId]);

  const handleConfirmBooking = useCallback(() => {
    const res = confirmBookingExplicitly();
    void emitUserIntent('user.confirmation.respond', {
      approved: res.ok,
      bookingRef: res.ref ?? null,
    });
  }, [confirmBookingExplicitly]);

  const handleRejectConfirmation = useCallback(() => {
    clearConfirmation();
    if (booking.status === 'awaiting_confirmation') {
      patchBooking({ status: 'ready' });
    }
    void emitUserIntent('user.confirmation.respond', { approved: false });
  }, [clearConfirmation, booking.status, patchBooking]);

  const handleUpdateTripDetails = useCallback(
    (patch: Partial<TripState>, label: string) => {
      commitTrip(patch, label);
      void emitUserIntent('user.trip.update', patch as Record<string, unknown>);
    },
    [commitTrip]
  );

  // Data-driven contextual quick prompts (never hardcoded to one destination)
  const quickPrompts = useMemo(() => {
    if (conversation.quickPrompts.length > 0) return conversation.quickPrompts;

    if (!trip.destinationId && trip.phase === 'discovery') {
      return candidateDestinations.slice(0, 3).map((d) => `Plan a trip to ${d.name}`);
    }
    if (trip.phase === 'conversation' && destination) {
      return [`Four friends travelling from ${trip.origin} in ${trip.month}. We have around ₹5,000 each.`];
    }
    if (trip.phase === 'details') {
      return ['We like trekking, local food and adventure.'];
    }
    if (trip.phase === 'discovery' || trip.phase === 'research') {
      const prompts: string[] = [];
      if (trip.transportMode !== 'bus' && activeTransportOptions.some((o) => o.mode === 'bus')) {
        prompts.push("Actually, let's travel by bus and spend more on activities.");
      }
      prompts.push('Show itinerary');
      if (trip.transportMode !== 'flight' && activeTransportOptions.some((o) => o.mode === 'flight')) {
        prompts.push("Let's fly instead");
      }
      return prompts;
    }
    if (trip.phase === 'decision') {
      return ['Show itinerary', 'Undo'];
    }
    if (trip.phase === 'itinerary') {
      return ['Add a friend', 'Open journal'];
    }
    if (trip.phase === 'journal') {
      return ['Show itinerary'];
    }
    return [];
  }, [
    conversation.quickPrompts,
    trip.destinationId,
    trip.phase,
    trip.origin,
    trip.month,
    trip.transportMode,
    candidateDestinations,
    destination,
    activeTransportOptions,
  ]);

  const showWorkspaceChrome = trip.phase !== 'arrival';
  const showRouteOnMap =
    Boolean(activeTransport) &&
    (mapState.showRoute ||
      trip.phase === 'research' ||
      trip.phase === 'decision' ||
      trip.phase === 'itinerary' ||
      trip.phase === 'journal' ||
      trip.view === 'map');

  const handleSelectView = useCallback(
    (view: WorkspaceView) => {
      patchMap({ mobilePane: view === 'map' ? 'map' : 'canvas' });
      if (view !== 'map') setMapDayFilter('all');
      const nextPhase =
        view === 'journal'
          ? 'journal'
          : view === 'itinerary'
            ? 'itinerary'
            : trip.phase === 'arrival'
              ? 'discovery'
              : trip.phase;
      void runUiAction(
        'generateItineraryView',
        {
          view,
          phase: nextPhase,
        },
        'user'
      );
    },
    [patchMap, trip.phase]
  );

  const renderCompanionDock = (centered = false) => (
    <CompanionDock
      companionState={agent.status}
      amplitude={agent.amplitude}
      targetPoint={mapState.pointerTarget}
      liveTranscript={agent.liveTranscript}
      latestReply={latestReply}
      inputValue={ui.inputValue}
      ttsEnabled={preferences.profile.ttsEnabled}
      isResearching={agent.isResearching}
      quickPrompts={quickPrompts}
      showQuickPrompts={trip.view === 'explore'}
      centered={centered}
      onInputChange={(v) => patchUi({ inputValue: v })}
      onSubmitText={(t) => handleUserMessage(t, 'text')}
      onToggleMic={handleToggleMic}
      onInterrupt={handleInterrupt}
      onToggleTts={() =>
        updateProfile({ ttsEnabled: !preferences.profile.ttsEnabled })
      }
      onUploadInspiration={handleUploadInspiration}
      onSubmitLink={handleSubmitLink}
      onOpenTranscript={() => patchUi({ openDrawer: 'transcript' })}
    />
  );

  return (
    <MotionConfig reducedMotion="user">
      <LayoutGroup>
        <div
          className={`safar-paper-surface flex w-full flex-col text-[var(--color-ink)] lg:flex-row ${
            showWorkspaceChrome ? 'h-[100dvh] overflow-hidden' : 'min-h-[100dvh]'
          }`}
        >
          {/* Persistent Sidebar mounted across ALL pages (Arrival + Workspace) for seamless continuous transitions */}
          <SidebarNav
            activeView={showWorkspaceChrome ? trip.view : null}
            activeTrip={trip}
            activeDestination={destination}
            savedTrips={ui.savedTrips}
            destinationsById={destinationCatalog}
            savedCount={trip.savedExperienceIds.length}
            bookingConfirmed={booking.status === 'confirmed'}
            mobileOpen={sidebarMobileOpen}
            onCloseMobile={() => setSidebarMobileOpen(false)}
            onSelectView={handleSelectView}
            onLoadTrip={(loaded) => loadTrip(loaded)}
            onNewTrip={() => {
              void emitUserIntent('user.turn.cancel');
              resetTrip();
            }}
            onOpenTripsDrawer={() => patchUi({ openDrawer: 'trips' })}
            onOpenSavedDrawer={() => patchUi({ openDrawer: 'saved' })}
            onOpenProfileDrawer={() => patchUi({ openDrawer: 'profile' })}
          />

          {/* Right Continuous Content Column */}
          <div className="relative flex min-h-0 min-w-0 flex-1 flex-col">
            {/* Mobile-only floating menu button on Arrival (no top nav bar) */}
            {!showWorkspaceChrome && (
              <button
                type="button"
                onClick={() => setSidebarMobileOpen(true)}
                aria-label="Open navigation menu"
                className="no-print safar-glass fixed left-3.5 top-3.5 z-[var(--z-header)] inline-flex h-9 w-9 items-center justify-center rounded-[var(--radius-md)] text-[var(--color-ink)] lg:hidden"
              >
                <Menu className="h-4 w-4" aria-hidden="true" />
              </button>
            )}

            {/* Slim Mobile-Only Workspace Bar to open Sidebar drawer & toggle Map */}
            {showWorkspaceChrome && (
              <header
                className="no-print sticky top-0 z-[var(--z-header)] flex h-[54px] items-center justify-between gap-2 border-b border-[var(--color-border)] px-3.5 lg:hidden"
                style={{
                  backgroundColor: 'var(--glass-bg)',
                  backdropFilter: 'blur(18px) saturate(140%)',
                  WebkitBackdropFilter: 'blur(18px) saturate(140%)',
                }}
              >
                <div className="flex items-center gap-2 min-w-0">
                  <button
                    type="button"
                    onClick={() => setSidebarMobileOpen(true)}
                    aria-label="Open navigation menu"
                    className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] text-[var(--color-ink)]"
                  >
                    <Menu className="h-4 w-4" aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      void emitUserIntent('user.turn.cancel');
                      resetTrip();
                    }}
                    className="inline-flex items-center text-[var(--color-ink)]"
                    aria-label="Safar home"
                  >
                    <SafarLogo size="sm" />
                  </button>
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() =>
                      patchMap({
                        mobilePane: mapState.mobilePane === 'map' ? 'canvas' : 'map',
                      })
                    }
                    className={`inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border px-3 text-[0.75rem] font-medium ${
                      mapState.mobilePane === 'map'
                        ? 'border-[var(--color-ink)] bg-[var(--color-ink)] text-[var(--color-paper-raised)]'
                        : 'border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] text-[var(--color-ink)]'
                    }`}
                  >
                    <MapIcon className="h-3.5 w-3.5" aria-hidden="true" />
                    {mapState.mobilePane === 'map' ? 'Canvas' : 'Map'}
                  </button>
                </div>
              </header>
            )}

            <AnimatePresence mode="wait">
              {trip.phase === 'arrival' ? (
                <main key="arrival-main" className="relative z-[var(--z-canvas)] w-full flex-1">
                  <ArrivalCanvas
                    companionState={agent.status}
                    amplitude={agent.amplitude}
                    liveTranscript={agent.liveTranscript}
                    inputValue={ui.inputValue}
                    onInputChange={(v) => patchUi({ inputValue: v })}
                    onSubmitText={(t) => handleUserMessage(t, 'text')}
                    onToggleMic={handleToggleMic}
                    onUploadInspiration={handleUploadInspiration}
                    onSubmitLink={handleSubmitLink}
                    errorBanner={ui.errorBanner}
                    onDismissError={() => patchUi({ errorBanner: null })}
                    voiceSupported={voiceSupported}
                  />
                </main>
              ) : (
                <motion.main
                  key="active-workspace"
                  initial={{ opacity: 0, y: 12 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  transition={{ duration: 0.34, ease: [0.22, 1, 0.36, 1] }}
                  className="relative z-[var(--z-canvas)] flex min-h-0 flex-1 flex-col overflow-hidden"
                >
                  {/* Unified Non-Occluding Split Workspace:
                      - Content pane scrolls independently ABOVE the docked CompanionDock (zero overlap).
                      - SafarMap fills its full column height untouched on split views (zero overlap).
                      - Same SafarMap instance stays mounted across Explore, Map, Itinerary, Tickets, Stays & Journal. */}
                  <div
                    className={
                      trip.view === 'map'
                        ? 'flex min-h-0 flex-1 flex-col'
                        : trip.view === 'journal'
                          ? 'flex min-h-0 flex-1 flex-col lg:grid lg:grid-cols-[minmax(0,1fr)_380px]'
                          : 'flex min-h-0 flex-1 flex-col lg:grid lg:grid-cols-[minmax(0,1.22fr)_minmax(0,0.78fr)]'
                    }
                  >
                    {/* Pane 1: Scrollable content column + docked composer footer (or top controls bar on Map view) */}
                    <div
                      className={
                        trip.view === 'map'
                          ? 'shrink-0 px-4 pt-4 pb-2 sm:px-6 lg:px-7'
                          : `${
                              mapState.mobilePane === 'map' ? 'hidden lg:flex' : 'flex'
                            } min-h-0 min-w-0 flex-1 flex-col`
                      }
                    >
                      <div
                        className={
                          trip.view === 'map'
                            ? 'space-y-3'
                            : 'flex-1 overflow-y-auto safar-scroll space-y-5 px-4 pt-5 pb-10 sm:px-6 lg:px-7'
                        }
                      >
                        {trip.view === 'explore' && destination && (
                          <DestinationCover
                            destination={destination}
                            coverImage={trip.customCoverImage || destination.heroImage}
                            weather={weather}
                            month={trip.month}
                            onSelectCover={(url) => {
                              void runUiAction('setCoverImage', { url }, 'user');
                              void emitUserIntent('user.cover.select', { url });
                            }}
                          />
                        )}

                        {trip.view !== 'journal' && (
                          <ContextualControls
                            trip={trip}
                            budget={budget}
                            conflict={conflict}
                            canUndo={ui.history.length > 0}
                            onUpdate={handleUpdateTripDetails}
                            onApplyConflictAlternative={handleApplyConflictAlternative}
                            onUndo={() => {
                              undoTrip();
                              void emitUserIntent('user.undo');
                            }}
                            onChangeDestination={handleSelectDestination}
                            onToggleInterest={(cat: ExperienceCategory) => {
                              const exists = trip.interests.includes(cat);
                              handleUpdateTripDetails(
                                {
                                  interests: exists
                                    ? trip.interests.filter((c) => c !== cat)
                                    : [...trip.interests, cat],
                                  ...(trip.phase === 'details' ? { phase: 'discovery' as const } : {}),
                                },
                                'Updated interests'
                              );
                            }}
                          />
                        )}

                        {trip.view === 'tickets' ? (
                          <TicketsView
                            trip={trip}
                            destination={destination}
                            activeTransport={activeTransport}
                            options={activeTransportOptions}
                            bookingStatus={booking.status}
                            bookingPreview={booking.preview}
                            bookingRef={booking.bookingRef}
                            bookingError={booking.error}
                            pendingConfirmation={ui.pendingConfirmation}
                            onSelectMode={(mode) => {
                              void runUiAction('showTransportOptions', { selectedMode: mode }, 'user');
                              void emitUserIntent('user.transport.select', { mode });
                            }}
                            onRequestBookingPreview={handleRequestBookingPreview}
                            onConfirmBooking={handleConfirmBooking}
                            onRejectConfirmation={handleRejectConfirmation}
                            onDismissBooking={() => patchBooking({ status: 'idle', preview: null })}
                            onGoExplore={() => handleSelectView('explore')}
                          />
                        ) : trip.view === 'stays' ? (
                          <StaysView
                            trip={trip}
                            destination={destination}
                            stayOptions={activeStayOptions}
                            activeStay={activeStay}
                            activeTransport={activeTransport}
                            bookingStatus={booking.status}
                            bookingRef={booking.bookingRef}
                            onSelectStay={(style) => {
                              void runUiAction('showHotels', { selectedStyle: style }, 'user');
                              void emitUserIntent('user.stay.select', { style });
                            }}
                            onFocusMap={(stayId) => {
                              void runUiAction('highlightLocation', { targetId: stayId }, 'user');
                            }}
                            onRequestBookingPreview={handleRequestBookingPreview}
                            onGoExplore={() => handleSelectView('explore')}
                          />
                        ) : trip.view === 'journal' && destination && activeTransport && activeStay ? (
                        <motion.div
                          key="view-journal"
                          initial={{ opacity: 0, y: 8 }}
                          animate={{ opacity: 1, y: 0 }}
                          transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
                          className="space-y-6"
                        >
                          <JournalDocument
                            trip={trip}
                            destination={destination}
                            stops={itineraryStops}
                            transport={activeTransport}
                            stay={activeStay}
                            budget={budget}
                            isSavedTrip={isSavedTrip}
                            onSaveTrip={saveCurrentTrip}
                            onBackToEdit={() =>
                              void runUiAction('generateItineraryView', { view: 'itinerary' }, 'user')
                            }
                            onTogglePacking={(id) =>
                              commitTrip(
                                {
                                  packingList: trip.packingList.map((i) =>
                                    i.id === id ? { ...i, checked: !i.checked } : i
                                  ),
                                },
                                'Toggled packing item',
                                true
                              )
                            }
                            onAddPackingItem={(label) =>
                              commitTrip(
                                {
                                  packingList: [
                                    ...trip.packingList,
                                    { id: `custom-${Date.now()}`, label, group: 'Essentials', checked: false },
                                  ],
                                },
                                'Added packing item',
                                true
                              )
                            }
                          />
                          <BookingPreviewPanel
                            status={booking.status}
                            preview={booking.preview}
                            bookingRef={booking.bookingRef}
                            error={booking.error}
                            pendingConfirmation={ui.pendingConfirmation}
                            onConfirm={handleConfirmBooking}
                            onReject={handleRejectConfirmation}
                            onRetry={handleRequestBookingPreview}
                            onDismiss={() => patchBooking({ status: 'idle', preview: null })}
                          />
                        </motion.div>
                      ) : trip.view === 'map' ? null : (
                        <>

                        {ui.errorBanner && (
                          <div
                            role="status"
                            className="flex items-start justify-between gap-3 rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-3.5 py-2.5 text-[0.8125rem] text-[var(--color-warning)]"
                          >
                            <span>{ui.errorBanner}</span>
                            <button
                              type="button"
                              onClick={() => patchUi({ errorBanner: null })}
                              className="font-medium underline"
                            >
                              Dismiss
                            </button>
                          </div>
                        )}

                        {/* Safety-gated booking preview & confirmation surface */}
                        <BookingPreviewPanel
                          status={booking.status}
                          preview={booking.preview}
                          bookingRef={booking.bookingRef}
                          error={booking.error}
                          pendingConfirmation={ui.pendingConfirmation}
                          onConfirm={handleConfirmBooking}
                          onReject={handleRejectConfirmation}
                          onRetry={handleRequestBookingPreview}
                          onDismiss={() => patchBooking({ status: 'idle', preview: null })}
                        />

                        {trip.pendingInspiration && destination && (
                          <div className="flex flex-wrap items-center gap-4 rounded-[var(--radius-lg)] border border-[var(--color-accent)]/60 bg-[var(--color-paper-raised)] p-3.5">
                            {trip.pendingInspiration.previewUrl && (
                              <img
                                src={trip.pendingInspiration.previewUrl}
                                alt="Uploaded inspiration"
                                className="h-16 w-20 rounded-[var(--radius-sm)] object-cover"
                              />
                            )}
                            <div className="min-w-0 flex-1">
                              <p className="text-[0.875rem] font-medium text-[var(--color-ink)]">
                                Matched {destination.name}, {destination.region}
                              </p>
                              <p className="text-[0.75rem] text-[var(--color-ink-secondary)]">
                                {trip.pendingInspiration.confidenceNote}
                              </p>
                            </div>
                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => {
                                  commitTrip({ pendingInspiration: null, phase: 'discovery' }, 'Confirmed inspiration');
                                  handleUserMessage(`We like trekking, local food and adventure.`, 'action');
                                }}
                                className="inline-flex h-8 items-center gap-1 rounded-[var(--radius-sm)] bg-[var(--color-accent)] px-3 text-[0.75rem] font-semibold text-[var(--color-accent-ink)]"
                              >
                                <Check className="h-3.5 w-3.5" aria-hidden="true" />
                                Plan this
                              </button>
                              <button
                                type="button"
                                onClick={() => commitTrip({ pendingInspiration: null }, 'Dismissed banner')}
                                aria-label="Dismiss match"
                                className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] text-[var(--color-muted)] hover:bg-[var(--color-surface)]"
                              >
                                <X className="h-3.5 w-3.5" aria-hidden="true" />
                              </button>
                            </div>
                          </div>
                        )}

                        {trip.view === 'itinerary' && destination && activeTransport && activeStay ? (
                          <div className="space-y-4">
                            <ItineraryPanel
                              trip={trip}
                              destination={{
                                ...destination,
                                transportOptions: activeTransportOptions,
                                stayOptions: activeStayOptions,
                              }}
                              stops={itineraryStops}
                              transport={activeTransport}
                              stay={activeStay}
                              budget={budget}
                              activeTargetId={mapState.highlightedTargetId ?? mapState.activeTargetId}
                              bookingStatus={booking.status}
                              bookingRef={booking.bookingRef}
                              onHoverStop={(id) => patchMap({ activeTargetId: id })}
                              onMoveStop={handleMoveStop}
                              onRemoveStop={(stopId) => {
                                const found = itineraryStops.find((s) => s.id === stopId);
                                if (found?.experienceId) handleToggleExperience(found.experienceId);
                              }}
                              onSelectTransport={(mode) => {
                                void runUiAction('showTransportOptions', { selectedMode: mode }, 'user');
                                void emitUserIntent('user.transport.select', { mode });
                              }}
                              onSelectStay={(style) => {
                                void runUiAction('showHotels', { selectedStyle: style }, 'user');
                                void emitUserIntent('user.stay.select', { style });
                              }}
                              onOpenAddExperience={() =>
                                void runUiAction('generateItineraryView', { view: 'explore', phase: 'discovery' }, 'user')
                              }
                              onCompleteJournal={() =>
                                void runUiAction('generateItineraryView', { view: 'journal', openJournal: true }, 'user')
                              }
                            />
                            <div className="flex justify-end">
                              <button
                                type="button"
                                onClick={handleRequestBookingPreview}
                                className="inline-flex h-9 items-center gap-2 rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-4 text-[0.8125rem] font-semibold text-[var(--color-ink)] hover:bg-[var(--color-surface)]"
                              >
                                <CreditCard className="h-4 w-4" aria-hidden="true" />
                                Preview booking summary
                              </button>
                            </div>
                          </div>
                        ) : !destination ? (
                          <DestinationCompare
                            destinations={candidateDestinations}
                            budgetPerPerson={trip.budgetPerPerson}
                            origin={trip.origin}
                            activeId={mapState.activeTargetId}
                            onHover={(id) => patchMap({ activeTargetId: id })}
                            onChoose={handleSelectDestination}
                          />
                        ) : (
                          <div className="space-y-5">
                            {conversation.turns.length > 0 && (
                              <div className="space-y-1.5 px-0.5">
                                <p className="text-[1.05rem] text-[var(--color-ink)] leading-snug">
                                  “{conversation.turns.filter((c) => c.role === 'user').slice(-1)[0]?.text}”
                                </p>
                                <p className="text-[0.875rem] text-[var(--color-ink-secondary)] leading-relaxed max-w-[66ch]">
                                  {latestReply}
                                </p>
                              </div>
                            )}

                            <LiveJourneyBoard
                              trip={trip}
                              destination={destination}
                              weather={weather}
                              budget={budget}
                              onChangeTravellers={(count) =>
                                handleUpdateTripDetails({ travellers: count }, `Group size: ${count}`)
                              }
                              onOpenBudgetControl={() =>
                                void runUiAction('generateItineraryView', { view: 'itinerary' }, 'user')
                              }
                            />

                            <ResearchStrip
                              steps={research.steps}
                              isResearching={agent.isResearching}
                              onInterrupt={handleInterrupt}
                              allDone={
                                research.steps.length > 0 &&
                                research.steps.every((s) => s.status === 'done')
                              }
                              onBuildItinerary={() =>
                                void runUiAction('generateItineraryView', { view: 'itinerary' }, 'user')
                              }
                            />

                            {(research.steps.length > 0 ||
                              trip.phase === 'decision' ||
                              trip.phase === 'details') &&
                              activeTransport && (
                                <AsyncStateBoundary
                                  status={research.transportStatus === 'idle' ? 'success' : research.transportStatus}
                                  error={research.transportError}
                                  emptyMessage="No transport routes loaded yet."
                                  loadingLabel="Fetching transport passes..."
                                  onRetry={() => syncResearchFromDestination(destination.id, trip.month)}
                                >
                                  <TransitTicket
                                    transport={activeTransport}
                                    options={activeTransportOptions}
                                    originName={trip.origin}
                                    destName={destination.name}
                                    travellers={trip.travellers}
                                    highlightChanged={Boolean(
                                      trip.lastChange?.affectedIds.includes('transport')
                                    )}
                                    savesNight={
                                      activeTransport.mode === 'bus' &&
                                      trip.days >= 3 &&
                                      activeTransport.departure >= '20:00'
                                    }
                                    onSelectMode={(mode) => {
                                      void runUiAction('showTransportOptions', { selectedMode: mode }, 'user');
                                      void emitUserIntent('user.transport.select', { mode });
                                    }}
                                  />
                                </AsyncStateBoundary>
                              )}

                            <AsyncStateBoundary
                              status={research.experiencesStatus === 'idle' ? 'success' : research.experiencesStatus}
                              error={research.experiencesError}
                              emptyMessage="No recommended experiences yet."
                              loadingLabel="Discovering local experiences..."
                              onRetry={() => syncResearchFromDestination(destination.id, trip.month)}
                            >
                              <ExperienceCards
                                experiences={activeExperiences}
                                selectedIds={trip.selectedExperienceIds}
                                savedIds={trip.savedExperienceIds}
                                dismissedIds={trip.dismissedExperienceIds}
                                compareIds={trip.compareExperienceIds}
                                changedIds={trip.lastChange?.affectedIds ?? []}
                                activeTargetId={mapState.highlightedTargetId ?? mapState.activeTargetId}
                                onToggleSelect={handleToggleExperience}
                                onToggleSave={(id) => {
                                  const next = trip.savedExperienceIds.includes(id)
                                    ? trip.savedExperienceIds.filter((x) => x !== id)
                                    : [...trip.savedExperienceIds, id];
                                  commitTrip({ savedExperienceIds: next }, 'Saved experience', true);
                                  void emitUserIntent('user.experience.save', { experienceId: id });
                                }}
                                onDismiss={(id) => {
                                  commitTrip(
                                    {
                                      dismissedExperienceIds: [...trip.dismissedExperienceIds, id],
                                      selectedExperienceIds: trip.selectedExperienceIds.filter(
                                        (x) => x !== id
                                      ),
                                    },
                                    'Dismissed experience'
                                  );
                                  void emitUserIntent('user.experience.dismiss', { experienceId: id });
                                }}
                                onRestoreDismissed={() =>
                                  commitTrip({ dismissedExperienceIds: [] }, 'Restored experiences', true)
                                }
                                onToggleCompare={(id) =>
                                  commitTrip(
                                    {
                                      compareExperienceIds: trip.compareExperienceIds.includes(id)
                                        ? trip.compareExperienceIds.filter((x) => x !== id)
                                        : [...trip.compareExperienceIds.slice(-2), id],
                                    },
                                    'Toggled compare',
                                    true
                                  )
                                }
                                onClearCompare={() =>
                                  commitTrip({ compareExperienceIds: [] }, 'Cleared compare', true)
                                }
                                onHover={(id, e) =>
                                  patchMap({
                                    activeTargetId: id,
                                    pointerTarget: e ? { x: e.clientX, y: e.clientY } : null,
                                  })
                                }
                              />
                            </AsyncStateBoundary>
                          </div>
                        )}
                        </>
                      )}
                      </div>

                      {/* Docked strictly inside the left content column on all split views — never overlaps SafarMap or cards */}
                      {trip.view !== 'map' && renderCompanionDock(false)}
                    </div>

                    {/* Single Persistent Spatial Map Anchor — NEVER unmounts across Explore, Map, Itinerary, Tickets, Stays, or Journal */}
                    <aside
                      className={`no-print ${
                        trip.view === 'map'
                          ? 'flex min-h-0 flex-1 flex-col'
                          : mapState.mobilePane === 'map'
                            ? 'flex min-h-0 flex-1 flex-col lg:flex'
                            : 'hidden lg:flex lg:min-h-0 lg:flex-col'
                      } min-w-0`}
                    >
                      <div
                        className={
                          trip.view === 'map'
                            ? 'min-h-0 flex-1 px-4 pt-2 pb-3 sm:px-6 lg:px-7'
                            : 'min-h-0 flex-1 p-4 lg:p-5 lg:pl-0'
                        }
                      >
                        <SafarMap
                          destination={destination}
                          candidateDestinations={trip.view === 'map' ? destinationList : candidateDestinations}
                          experiences={
                            trip.view === 'journal'
                              ? activeExperiences.filter((e) => trip.selectedExperienceIds.includes(e.id))
                              : activeExperiences
                          }
                          savedExperienceIds={trip.savedExperienceIds}
                          selectedExperienceIds={trip.selectedExperienceIds}
                          activeTargetId={mapState.highlightedTargetId ?? mapState.activeTargetId}
                          activeTransport={activeTransport}
                          activeStay={activeStay}
                          showRoute={trip.view === 'journal' ? true : showRouteOnMap}
                          changedIds={trip.lastChange?.affectedIds ?? []}
                          dayFilter={trip.view === 'map' ? mapDayFilter : 'all'}
                          availableDays={availableMapDays}
                          onChangeDayFilter={setMapDayFilter}
                          showLegend={trip.view === 'map'}
                          onSelectDestination={handleSelectDestination}
                          onSelectExperience={(exp: ExperienceItem, pt) => {
                            patchMap({ activeTargetId: exp.id, pointerTarget: pt ?? null });
                            if (trip.view === 'journal') {
                              void runUiAction('highlightLocation', { targetId: exp.id }, 'user');
                            } else if (trip.view === 'map') {
                              handleUserMessage(`Tell me about ${exp.title}`, 'action');
                            } else {
                              handleToggleExperience(exp.id);
                              void emitUserIntent('user.map.select', { experienceId: exp.id });
                            }
                          }}
                          onHoverTarget={(id, pt) =>
                            patchMap({ activeTargetId: id, pointerTarget: pt ?? null })
                          }
                        />
                      </div>

                      {/* In full Map view (or mobile Map pane), dock slim centered composer cleanly BELOW the map */}
                      {trip.view === 'map'
                        ? renderCompanionDock(true)
                        : mapState.mobilePane === 'map' && (
                            <div className="lg:hidden">{renderCompanionDock(false)}</div>
                          )}
                    </aside>
                  </div>
                </motion.main>
              )}
            </AnimatePresence>
          </div>

          {/* Contextual Overlays: My Trips / Saved / Profile / Transcript */}
          <DrawerSheet
            openDrawer={ui.openDrawer}
            onClose={() => patchUi({ openDrawer: null })}
            savedTrips={ui.savedTrips}
            activeTrip={trip}
            savedExperienceIds={trip.savedExperienceIds}
            profile={preferences.profile}
            conversation={conversation.turns}
            onLoadTrip={(loaded) => loadTrip(loaded)}
            onDeleteTrip={(id) => deleteSavedTrip(id)}
            onAddSavedToTrip={(expId, destId) => {
              if (trip.destinationId !== destId) {
                handleSelectDestination(destId);
                return;
              }
              if (!trip.selectedExperienceIds.includes(expId)) {
                handleToggleExperience(expId);
              }
              void runUiAction('generateItineraryView', { view: 'itinerary' }, 'user');
            }}
            onUpdateProfile={(patch) => updateProfile(patch)}
          />

          {/* Dev-only Event Testing & State Inspector Panel */}
          {IS_DEV && <DevEventPanel />}
        </div>
      </LayoutGroup>
    </MotionConfig>
  );
}
