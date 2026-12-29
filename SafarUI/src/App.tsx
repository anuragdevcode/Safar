import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AnimatePresence, LayoutGroup, MotionConfig, motion } from 'motion/react';
import {
  Map as MapIcon,
  Check,
  Globe,
  Loader2,
  X,
  CreditCard,
  Menu,
} from 'lucide-react';
import { DESTINATIONS } from './data/destinations';
import { SUPPORTED_LANGUAGES, type LanguageCode } from './constants/languages';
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
  getNights,
  getSelectedStay,
  getSelectedTransport,
  isOvernightTransit,
  summarizeTripProvenance,
} from './services/budget';
import { matchInspiration } from './services/nlu';
import { analyzeInspirationImage, isVoiceRecognitionSupported } from './services/sarvam';
import {
  computeReadinessSummary,
  type ExtractedBooking,
  type SarvamHealthPayload,
} from './services/sarvamProducts';
import { useVoiceMode } from './useVoiceMode';
import { useSafarStore } from './store/useSafarStore';
import { runUiAction } from './actions/uiActionRegistry';
import {
  disposeRealtimeTransport,
  emitUserIntent,
  initRealtimeTransport,
} from './services/intentRouter';
import { SafarLogo } from './components/SafarLogo';
import { ArrivalCanvas } from './components/ArrivalCanvas';
import { CompanionDock } from './components/CompanionDock';
import { ContextualControls } from './components/ContextualControls';
import { ExperienceCards } from './components/ExperienceCards';
import { ResearchStrip } from './components/ResearchStrip';
import { DestinationCompare } from './components/DestinationCompare';
import { DestinationCover } from './components/DestinationCover';
import { LiveJourneyBoard } from './components/LiveJourneyBoard';
import { TransitTicket } from './components/TransitTicket';
import { BookingPreviewPanel } from './components/BookingPreviewPanel';
import { AsyncStateBoundary } from './components/AsyncStateBoundary';
import {
  ExperienceCardsSkeleton,
  ItineraryViewSkeleton,
  JournalViewSkeleton,
  MapSkeleton,
  PhotoMatchBannerSkeleton,
  StaysViewSkeleton,
  TicketsViewSkeleton,
  TransitTicketSkeleton,
} from './components/Skeleton';
import { SidebarNav } from './components/SidebarNav';
import { DrawerSheet } from './components/DrawerSheet';
import { SarvamStackDrawer, SarvamStackPill } from './components/SarvamStackDrawer';
import { DocumentImportModal } from './components/DocumentImportModal';
import { VoiceConciergeButton } from './components/VoiceConciergeButton';

// Code-split heavy secondary views & Leaflet cartography so initial chunk stays well under 500 kB
const SafarMap = lazy(() =>
  import('./components/SafarMap').then((m) => ({ default: m.SafarMap })),
);
const ItineraryPanel = lazy(() =>
  import('./components/ItineraryPanel').then((m) => ({ default: m.ItineraryPanel })),
);
const JournalDocument = lazy(() =>
  import('./components/JournalDocument').then((m) => ({ default: m.JournalDocument })),
);
const TicketsView = lazy(() =>
  import('./components/TicketsView').then((m) => ({ default: m.TicketsView })),
);
const StaysView = lazy(() =>
  import('./components/StaysView').then((m) => ({ default: m.StaysView })),
);

const IS_DEV = Boolean(
  (import.meta as ImportMeta & { env?: { DEV?: boolean } }).env?.DEV
);

const DevEventPanel = IS_DEV
  ? lazy(() =>
      import('./components/DevEventPanel').then((m) => ({ default: m.DevEventPanel })),
    )
  : null;

interface AppProps {
  initialHealth?: SarvamHealthPayload | null;
  isGuestUser?: boolean;
}

export default function App({ initialHealth = null, isGuestUser = false }: AppProps = {}) {
  // Centralized Zustand store — single source of truth across all 8 slices
  const agent = useSafarStore((s) => s.agent);
  const conversation = useSafarStore((s) => s.conversation);
  const preferences = useSafarStore((s) => s.preferences);
  const trip = useSafarStore((s) => s.trip);
  const research = useSafarStore((s) => s.research);
  const mapState = useSafarStore((s) => s.map);
  const ui = useSafarStore((s) => s.ui);
  const booking = useSafarStore((s) => s.booking);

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
  const clearConfirmation = useSafarStore((s) => s.clearConfirmation);

  const { controls, toggle: handleToggleMic, status: voiceStatus, end: endVoice } = useVoiceMode();
  const voiceSupported = useMemo(() => isVoiceRecognitionSupported(), []);
  const [sidebarMobileOpen, setSidebarMobileOpen] = useState(false);
  const [mapDayFilter, setMapDayFilter] = useState<number | 'all'>('all');
  const [selectedTransportId, setSelectedTransportId] = useState<string | null>(null);
  const [analyzingPhoto, setAnalyzingPhoto] = useState(false);
  const [sarvamHealth, setSarvamHealth] = useState<SarvamHealthPayload | null>(initialHealth);
  const [sarvamDrawerOpen, setSarvamDrawerOpen] = useState(false);
  const [docImportOpen, setDocImportOpen] = useState(false);
  const inspirationReqRef = useRef(0);
  const mountedRef = useRef(true);
  const coworkScrollCleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      inspirationReqRef.current += 1;
      coworkScrollCleanupRef.current?.();
      coworkScrollCleanupRef.current = null;
    };
  }, []);

  useEffect(() => {
    setSelectedTransportId(null);
  }, [trip.destinationId]);

  useEffect(() => {
    setSarvamHealth(initialHealth);
  }, [initialHealth]);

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
    () => buildItinerary(trip, destinationCatalog, research.experiences),
    [trip, destinationCatalog, research.experiences]
  );
  const pricingProvenance = useMemo(
    () => summarizeTripProvenance(trip, destinationCatalog),
    [trip, destinationCatalog]
  );

  const mapExperiences = useMemo(() => {
    const scheduled = new Map(itineraryStops.filter(s => s.experienceId).map(s => [s.experienceId, s]));
    return research.experiences.map(exp => {
      const stop = scheduled.get(exp.id);
      return stop ? { ...exp, dayHint: stop.day, slotHint: stop.time } : exp;
    });
  }, [itineraryStops, research.experiences]);

  const availableMapDays = useMemo(() => {
    return Array.from({length: trip.days}, (_, i) => i + 1);
  }, [trip.days]);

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
      (selectedTransportId
        ? activeTransportOptions.find(
            (t) =>
              t.id === selectedTransportId &&
              t.mode === trip.transportMode &&
              t.available !== false
          )
        : undefined) ??
      activeTransportOptions.find((t) => t.mode === trip.transportMode && t.available !== false) ??
      activeTransportOptions.find((t) => t.available !== false) ??
      activeTransportOptions.find((t) => t.mode === trip.transportMode) ??
      activeTransportOptions[0] ??
      getSelectedTransport(trip, destination)
    );
  }, [destination, activeTransportOptions, selectedTransportId, trip]);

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
    };
  }, []);

  const inspirationPhoto = trip.pendingInspiration?.previewUrl;
  useEffect(() => () => {
    if (inspirationPhoto) URL.revokeObjectURL(inspirationPhoto);
  }, [inspirationPhoto]);

  // Keyboard escape closes drawers/modals or stops listening
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (docImportOpen) return;
        if (sarvamDrawerOpen) setSarvamDrawerOpen(false);
        else if (ui.openDrawer) patchUi({ openDrawer: null });
        else endVoice();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [docImportOpen, sarvamDrawerOpen, ui.openDrawer, patchUi, endVoice]);

  const handleUserMessage = useCallback(
    (text: string, source: 'text' | 'action' = 'text') => {
      const clean = text.trim();
      if (!clean) return;
      if (clean.length > 2000) { patchUi({ errorBanner: 'Please keep messages under 2,000 characters.' }); return; }
      endVoice();
      patchUi({ errorBanner: null });
      void emitUserIntent('user.message', { text: clean, source });
    }, [patchUi, endVoice]
  );

  const handleInterrupt = useCallback(() => {
    endVoice();
    void emitUserIntent('user.turn.cancel');
  }, [endVoice]);

  const handleUploadInspiration = useCallback(
    (file: File) => {
      const reqId = ++inspirationReqRef.current;
      const previewUrl = URL.createObjectURL(file);
      patchUi({ errorBanner: null });
      setAnalyzingPhoto(true);

      const attachDestination = (destinationId: string, confidenceNote: string, reason: string) => {
        const dest = destinationCatalog[destinationId] ?? DESTINATIONS[destinationId];
        if (!dest) {
          URL.revokeObjectURL(previewUrl);
          return false;
        }
        void runUiAction('setDestination', {
          destinationId: dest.id,
          destination: dest,
          phase: 'conversation',
          view: 'explore',
          reason,
        });
        commitTrip(
          {
            pendingInspiration: {
              sourceType: 'image',
              label: file.name,
              previewUrl,
              matchedDestinationId: dest.id,
              confidenceNote,
            },
          },
          'Inspiration photo attached',
          true
        );
        void emitUserIntent('user.inspiration.submit', {
          sourceType: 'image',
          matchedDestinationId: dest.id,
        });
        return true;
      };

      void (async () => {
        try {
          const res = await analyzeInspirationImage(file);
          if (!mountedRef.current || reqId !== inspirationReqRef.current) {
            URL.revokeObjectURL(previewUrl);
            return;
          }

          if (res.ok) {
            const data = res.data;
            const confident = Boolean(
              data.destinationId && (data.confidence === 'high' || data.confidence === 'medium')
            );
            if (confident && data.destinationId) {
              const noteParts =
                data.mode === 'sarvam_vision'
                  ? [
                      data.summary || `Matched via Sarvam Vision (${data.confidence} confidence).`,
                      data.clues.length ? `Clues: ${data.clues.slice(0, 3).join(', ')}.` : '',
                    ]
                  : [data.message || `Possible match from filename (${data.filenameHint ?? file.name}).`];
              if (
                attachDestination(
                  data.destinationId,
                  noteParts.filter(Boolean).join(' '),
                  data.mode === 'sarvam_vision'
                    ? 'Inspiration photo analyzed'
                    : 'Inspiration photo matched'
                )
              ) {
                return;
              }
            }

            if (data.mode === 'filename_fallback') {
              if (
                data.destinationId &&
                attachDestination(
                  data.destinationId,
                  data.message || `Possible match from filename (${data.filenameHint ?? file.name}).`,
                  'Inspiration photo matched'
                )
              ) {
                return;
              }
              const localMatch = matchInspiration({ sourceType: 'image', label: file.name });
              if (localMatch && attachDestination(localMatch.destinationId, localMatch.confidenceNote, 'Inspiration photo matched')) {
                return;
              }
            }

            URL.revokeObjectURL(previewUrl);
            const hint =
              data.destinationGuess
                ? `Detected "${data.destinationGuess}", which isn't in Safar's quick catalog yet. Try typing that city to plan it.`
                : data.message || 'Could not match a destination from that photo. Try naming the place or uploading another angle.';
            patchUi({ errorBanner: hint });
            void emitUserIntent('user.inspiration.submit', { sourceType: 'image' });
            return;
          }

          if (res.status === 400 || res.status === 413) {
            URL.revokeObjectURL(previewUrl);
            patchUi({ errorBanner: res.error });
            void emitUserIntent('user.inspiration.submit', { sourceType: 'image' });
            return;
          }

          // Offline / 503 / network fallback to filename matching.
          const fallback = matchInspiration({ sourceType: 'image', label: file.name });
          if (fallback && attachDestination(fallback.destinationId, fallback.confidenceNote, 'Inspiration photo matched')) {
            return;
          }

          URL.revokeObjectURL(previewUrl);
          patchUi({
            errorBanner:
              'Could not analyze that photo right now. Try typing the destination or uploading a smaller JPG, PNG, or WebP.',
          });
          void emitUserIntent('user.inspiration.submit', { sourceType: 'image' });
        } finally {
          if (reqId === inspirationReqRef.current) {
            setAnalyzingPhoto(false);
          }
        }
      })();
    },
    [destinationCatalog, commitTrip, patchUi]
  );

  const handleSubmitLink = useCallback(
    (url: string) => {
      const match = matchInspiration({ sourceType: 'link', label: url.split(/[?#]/)[0] });
      if (!match) {
        void emitUserIntent('user.inspiration.submit', { sourceType: 'link' });
        return;
      }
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
    if (trip.view === 'stays' || trip.view === 'map') void runUiAction('generateItineraryView', { view: 'tickets' }, 'user');
    patchBooking({ status: 'loading', error: null });
    void emitUserIntent('user.booking.request', { destinationId: trip.destinationId });
  }, [trip.destinationId, trip.view, patchBooking]);

  const respondToPreview = (approved: boolean) => {
    if (!ui.pendingConfirmation || booking.status === 'loading') return;
    patchBooking({ status: 'loading' });
    void emitUserIntent('user.confirmation.respond', { approved, confirmationId: ui.pendingConfirmation.id });
  };
  const handleConfirmBooking = () => respondToPreview(true);
  const handleRejectConfirmation = () => respondToPreview(false);
  const dismissBooking = () => {
    clearConfirmation();
    patchBooking({ status: 'idle', preview: null, bookingRef: null });
  };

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
      return [`2 travellers from ${trip.origin} in ${trip.month} for ${trip.days} days.`];
    }
    if (trip.phase === 'details') {
      return ['Show local food, culture, and top highlights.'];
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
    trip.days,
    trip.transportMode,
    candidateDestinations,
    destination,
    activeTransportOptions,
  ]);

  const showWorkspaceChrome = trip.phase !== 'arrival';
  const isDynamicTrip = Boolean(destination && (destination.isDynamic || !DESTINATIONS[destination.id]));
  const showDelhiOriginNotice =
    Boolean(destination) &&
    !isDynamicTrip &&
    !/^(new )?delhi$/i.test(trip.origin) &&
    pricingProvenance?.status !== 'live';
  const showRouteOnMap =
    Boolean(activeTransport) &&
    (mapState.routePoints.length > 1 || (activeTransport?.routePoints?.length ?? 0) > 1 || /^(new )?delhi$/i.test(trip.origin)) &&
    !(mapState.mode === 'local' && mapState.highlightedTargetId) &&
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
      void emitUserIntent('user.trip.update', { view });
    },
    [patchMap, trip.phase]
  );

  const handleOpenCoworkBrief = useCallback(() => {
    const nextDest =
      destination ??
      candidateDestinations[0] ??
      Object.values(destinationCatalog)[0];
    if (!destination && nextDest) {
      void runUiAction('setDestination', {
        destinationId: nextDest.id,
        destination: nextDest,
        phase: 'journal',
        view: 'journal',
        reason: 'Opened Cowork Group Brief',
      }, 'user');
    } else {
      void runUiAction('generateItineraryView', { view: 'journal', phase: 'journal' }, 'user');
    }
    patchMap({ mobilePane: 'canvas' });

    coworkScrollCleanupRef.current?.();
    let done = false;
    let rafId = 0;
    let timeoutId = 0;
    let observer: MutationObserver | null = null;

    const cleanup = () => {
      if (rafId) window.cancelAnimationFrame(rafId);
      if (timeoutId) window.clearTimeout(timeoutId);
      observer?.disconnect();
      observer = null;
      if (coworkScrollCleanupRef.current === cleanup) {
        coworkScrollCleanupRef.current = null;
      }
    };

    const tryScroll = () => {
      if (done) return true;
      const el = document.getElementById('cowork-brief-panel');
      if (!el) return false;
      done = true;
      cleanup();
      rafId = window.requestAnimationFrame(() => {
        el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
      return true;
    };

    coworkScrollCleanupRef.current = cleanup;
    rafId = window.requestAnimationFrame(() => {
      if (tryScroll()) return;
      observer = new MutationObserver(() => {
        tryScroll();
      });
      observer.observe(document.body, { childList: true, subtree: true });
      timeoutId = window.setTimeout(cleanup, 6000);
    });
  }, [destination, candidateDestinations, destinationCatalog, patchMap]);

  const handleImportBooking = useCallback(
    (bookingItem: ExtractedBooking) => {
      const targetDest = destination ?? candidateDestinations[0] ?? Object.values(destinationCatalog)[0];
      const titleParts = [
        bookingItem.booking_type ? bookingItem.booking_type.toUpperCase() : 'BOOKING',
        bookingItem.provider || bookingItem.destination || 'Reservation',
      ];
      const noteParts = [
        bookingItem.reference_code ? `PNR ${bookingItem.reference_code}` : '',
        bookingItem.origin && bookingItem.destination
          ? `${bookingItem.origin} → ${bookingItem.destination}`
          : '',
        bookingItem.start_datetime ? `Starts ${bookingItem.start_datetime}` : '',
        bookingItem.notes || '',
      ].filter(Boolean);
      const timeMatch = bookingItem.start_datetime?.match(/\b(\d{1,2}:\d{2})\b/);
      const rawTime = timeMatch ? timeMatch[1].padStart(5, '0') : '09:00';
      const stopTime = /^([01][0-9]|2[0-3]):[0-5][0-9]$/.test(rawTime) ? rawTime : '09:00';
      const dateMatch = bookingItem.start_datetime?.match(/\b(\d{4}-\d{2}-\d{2})\b/);
      let stopDay = 1;
      if (dateMatch && trip.startDate) {
        const startMs = Date.parse(`${trip.startDate}T00:00:00Z`);
        const itemMs = Date.parse(`${dateMatch[1]}T00:00:00Z`);
        if (Number.isFinite(startMs) && Number.isFinite(itemMs)) {
          const offset = Math.round((itemMs - startMs) / 86_400_000) + 1;
          stopDay = Math.max(1, Math.min(Math.max(1, trip.days), offset));
        }
      }
      const amount = typeof bookingItem.amount_inr === 'number' && bookingItem.amount_inr > 0
        ? Math.round(bookingItem.amount_inr / Math.max(1, trip.travellers))
        : 0;
      const category = bookingItem.booking_type?.toLowerCase().includes('hotel') ||
        bookingItem.booking_type?.toLowerCase().includes('stay')
        ? 'stay'
        : bookingItem.booking_type?.toLowerCase().includes('flight') ||
            bookingItem.booking_type?.toLowerCase().includes('train') ||
            bookingItem.booking_type?.toLowerCase().includes('bus')
          ? 'transit'
          : 'culture';

      if (!destination && targetDest) {
        void runUiAction('setDestination', {
          destinationId: targetDest.id,
          destination: targetDest,
          phase: 'itinerary',
          view: 'itinerary',
          reason: 'Added imported booking',
        }, 'user');
      }
      if (bookingItem.origin && !trip.origin) {
        commitTrip({ origin: bookingItem.origin }, 'Updated origin from ticket', true);
      }
      void runUiAction(
        'updateItineraryItem',
        {
          operation: 'add',
          item: {
            id: `doc_${Date.now().toString(36)}`,
            day: stopDay,
            time: stopTime,
            title: titleParts.join(' · ').slice(0, 90),
            area: bookingItem.destination || targetDest?.name || 'Imported',
            note: noteParts.join(' · ').slice(0, 260) || 'Imported via Sarvam Document AI',
            duration: 'Confirmed',
            costPerPerson: amount,
            category,
            coords: targetDest?.coords ?? { lat: 28.6139, lng: 77.209 },
            confidence: 'verified',
            changedTag: 'Imported PDF',
          },
        },
        'document-ai',
      );
      patchUi({
        errorBanner: `Added "${titleParts.join(' · ')}" from Document AI to Day ${stopDay} of your itinerary.`,
      });
    },
    [destination, candidateDestinations, destinationCatalog, trip.travellers, trip.origin, trip.startDate, trip.days, commitTrip, patchUi],
  );

  const renderCompanionDock = (centered = false) => (
    <CompanionDock
      companionState={voiceStatus ?? agent.status}
      amplitude={agent.amplitude}
      targetPoint={mapState.pointerTarget}
      liveTranscript={agent.liveTranscript}
      latestReply={trip.view === 'explore' && destination ? '' : latestReply}
      inputValue={ui.inputValue}
      ttsEnabled={preferences.profile.ttsEnabled}
      isResearching={agent.isResearching}
      quickPrompts={quickPrompts}
      showQuickPrompts={trip.view === 'explore'}
      centered={centered}
      language={preferences.profile.preferredLanguage}
      sessionId={agent.sessionId}
      onInputChange={(v) => patchUi({ inputValue: v })}
      onSubmitText={(t) => handleUserMessage(t, 'text')}
      voice={controls}
      onToggleMic={handleToggleMic}
      onInterrupt={controls && voiceStatus === 'understanding' ? handleToggleMic : handleInterrupt}
      onToggleTts={() =>
        updateProfile({ ttsEnabled: !preferences.profile.ttsEnabled })
      }
      onUploadInspiration={handleUploadInspiration}
      onOpenDocumentImport={() => setDocImportOpen(true)}
      onOpenCoworkBrief={handleOpenCoworkBrief}
      onSubmitLink={handleSubmitLink}
      onOpenTranscript={() => patchUi({ openDrawer: 'transcript' })}
    />
  );

  const sarvamSummary = useMemo(
    () => computeReadinessSummary(sarvamHealth),
    [sarvamHealth]
  );
  const sarvamCompactDotClass = !sarvamHealth?.products
    ? 'bg-[var(--color-muted)]'
    : sarvamSummary.readyCount === sarvamSummary.total
      ? 'bg-[var(--color-forest)]'
      : sarvamSummary.readyCount > 0
        ? 'bg-[var(--color-accent)] ring-1 ring-[var(--color-ink)]/30'
        : 'bg-[var(--color-danger)]';
  const savesNight = trip.days >= 3 && isOvernightTransit(activeTransport);
  const budgetedNights = getNights(trip, activeTransport);

  return (
    <MotionConfig reducedMotion="user">
      <LayoutGroup>
        <div
          className={`safar-paper-surface flex w-full max-w-full flex-col overflow-x-clip text-[var(--color-ink)] lg:flex-row ${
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
            language={preferences.profile.preferredLanguage}
            isGuestUser={isGuestUser}
            health={sarvamHealth}
            onCloseMobile={() => setSidebarMobileOpen(false)}
            onSelectView={handleSelectView}
            onOpenCoworkBrief={handleOpenCoworkBrief}
            onOpenSarvamDrawer={() => setSarvamDrawerOpen(true)}
            onLoadTrip={(loaded) => { handleInterrupt(); loadTrip(loaded); }}
            onNewTrip={() => {
              handleInterrupt();
              resetTrip();
            }}
            onOpenTripsDrawer={() => patchUi({ openDrawer: 'trips' })}
            onOpenSavedDrawer={() => patchUi({ openDrawer: 'saved' })}
            onOpenProfileDrawer={() => patchUi({ openDrawer: 'profile' })}
          />

          {/* Right Continuous Content Column */}
          <div className="relative flex min-h-0 min-w-0 max-w-full flex-1 flex-col overflow-x-clip">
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
                className="no-print sticky top-0 z-[var(--z-header)] flex h-[54px] w-full min-w-0 max-w-full items-center justify-between gap-2 overflow-x-clip border-b border-[var(--color-border)] px-3 lg:hidden"
                style={{
                  backgroundColor: 'var(--glass-bg)',
                  backdropFilter: 'blur(18px) saturate(140%)',
                  WebkitBackdropFilter: 'blur(18px) saturate(140%)',
                }}
              >
                <div className="flex min-w-0 items-center gap-1.5 sm:gap-2">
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
                      handleInterrupt();
                      resetTrip();
                    }}
                    className="inline-flex shrink-0 items-center text-[var(--color-ink)]"
                    aria-label="Safar home"
                  >
                    <SafarLogo size="sm" />
                  </button>
                </div>

                <div className="flex shrink-0 items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setSarvamDrawerOpen(true)}
                    aria-label={`Open Sarvam stack readiness (${sarvamSummary.label})`}
                    className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-2 text-[0.72rem] font-medium text-[var(--color-ink)] shadow-[var(--shadow-subtle)] sm:hidden"
                  >
                    <span className={`h-2 w-2 shrink-0 rounded-full ${sarvamCompactDotClass}`} aria-hidden="true" />
                    <span className="font-meta whitespace-nowrap">
                      {sarvamHealth?.products ? `${sarvamSummary.readyCount}/${sarvamSummary.total}` : '…'}
                    </span>
                  </button>
                  <div className="hidden shrink-0 sm:inline-flex">
                    <SarvamStackPill
                      health={sarvamHealth}
                      onClick={() => setSarvamDrawerOpen(true)}
                    />
                  </div>
                  <VoiceConciergeButton
                    sessionId={agent.sessionId}
                    language={preferences.profile.preferredLanguage}
                    onStartDualBrainVoice={handleToggleMic}
                    compact
                  />
                  <button
                    type="button"
                    onClick={() => {
                      if (mapState.mobilePane === 'map') {
                        if (trip.view === 'map') handleSelectView('explore');
                        else patchMap({ mobilePane: 'canvas' });
                      } else {
                        patchMap({ mobilePane: 'map' });
                      }
                    }}
                    aria-pressed={mapState.mobilePane === 'map'}
                    className={`inline-flex h-8 shrink-0 items-center gap-1.5 rounded-[var(--radius-full)] border px-2.5 text-[0.75rem] font-medium sm:px-3 ${
                      mapState.mobilePane === 'map'
                        ? 'border-[var(--color-ink)] bg-[var(--color-ink)] text-[var(--color-paper-raised)]'
                        : 'border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] text-[var(--color-ink)]'
                    }`}
                  >
                    <MapIcon className="h-3.5 w-3.5" aria-hidden="true" />
                    {mapState.mobilePane === 'map' ? 'Explore' : 'Map'}
                  </button>
                </div>
              </header>
            )}

            {/* Slim Desktop Workspace Utility Strip (Language + Concierge Call + Sarvam 11/11 pill) */}
            {showWorkspaceChrome && (
              <div className="no-print hidden items-center justify-end gap-2 border-b border-[var(--color-border)]/75 bg-[var(--color-canvas)]/90 px-6 py-2 lg:flex">
                <label className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] px-2.5 text-[0.72rem] font-medium text-[var(--color-ink)]">
                  <Globe className="h-3.5 w-3.5 text-[var(--color-ink-secondary)]" aria-hidden="true" />
                  <select
                    value={preferences.profile.preferredLanguage}
                    onChange={(e) =>
                      updateProfile({ preferredLanguage: e.target.value as LanguageCode })
                    }
                    aria-label="Interface language"
                    className="bg-transparent pr-0.5 text-[0.72rem] font-medium text-[var(--color-ink)] focus:outline-none"
                  >
                    {SUPPORTED_LANGUAGES.map((lang) => (
                      <option key={lang.code} value={lang.code}>
                        {lang.nativeName} · {lang.name}
                      </option>
                    ))}
                  </select>
                </label>
                <VoiceConciergeButton
                  sessionId={agent.sessionId}
                  language={preferences.profile.preferredLanguage}
                  onStartDualBrainVoice={handleToggleMic}
                />
                <SarvamStackPill
                  health={sarvamHealth}
                  onClick={() => setSarvamDrawerOpen(true)}
                />
              </div>
            )}

            <AnimatePresence mode="wait">
              {trip.phase === 'arrival' ? (
                <main key="arrival-main" className="relative z-[var(--z-canvas)] w-full min-w-0 max-w-full flex-1 overflow-x-clip">
                  <ArrivalCanvas
                    companionState={voiceStatus ?? agent.status}
                    amplitude={agent.amplitude}
                    liveTranscript={agent.liveTranscript}
                    inputValue={ui.inputValue}
                    sessionId={agent.sessionId}
                    language={preferences.profile.preferredLanguage}
                    health={sarvamHealth}
                    onChangeLanguage={(lang) => updateProfile({ preferredLanguage: lang })}
                    onInputChange={(v) => patchUi({ inputValue: v })}
                    onSubmitText={(t) => handleUserMessage(t, 'text')}
                    voice={controls}
                    onToggleMic={handleToggleMic}
                    onUploadInspiration={handleUploadInspiration}
                    onOpenDocumentImport={() => setDocImportOpen(true)}
                    onOpenSarvamDrawer={() => setSarvamDrawerOpen(true)}
                    onSubmitLink={handleSubmitLink}
                    errorBanner={ui.errorBanner}
                    onDismissError={() => patchUi({ errorBanner: null })}
                    latestReply={latestReply}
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
                  className="relative z-[var(--z-canvas)] flex min-h-0 w-full min-w-0 max-w-full flex-1 flex-col overflow-hidden overflow-x-clip"
                >
                  {/* Unified Non-Occluding Split Workspace:
                      - Content pane scrolls independently ABOVE the docked CompanionDock (zero overlap).
                      - SafarMap fills its full column height untouched on split views (zero overlap).
                      - Same SafarMap instance stays mounted across Explore, Map, Itinerary, Tickets, Stays & Journal. */}
                  <div
                    className={
                      trip.view === 'map'
                        ? 'flex min-h-0 w-full min-w-0 max-w-full flex-1 flex-col overflow-x-clip'
                        : trip.view === 'journal'
                          ? 'flex min-h-0 w-full min-w-0 max-w-full flex-1 flex-col overflow-x-clip lg:grid lg:grid-cols-[minmax(0,1fr)_380px]'
                          : 'flex min-h-0 w-full min-w-0 max-w-full flex-1 flex-col overflow-x-clip lg:grid lg:grid-cols-[minmax(0,1.22fr)_minmax(0,0.78fr)]'
                    }
                  >
                    {/* Pane 1: Scrollable content column + docked composer footer (or compact top controls bar on Map view) */}
                    <div
                      className={
                        trip.view === 'map'
                          ? 'min-w-0 max-w-full shrink-0 max-h-[28vh] overflow-y-auto overflow-x-clip safar-scroll px-4 pt-3 pb-2 sm:px-6 lg:max-h-[210px] lg:px-7'
                          : `${
                              mapState.mobilePane === 'map' ? 'hidden lg:flex' : 'flex'
                            } min-h-0 min-w-0 max-w-full flex-1 flex-col overflow-x-clip`
                      }
                    >
                      <div
                        className={
                          trip.view === 'map'
                            ? 'min-w-0 max-w-full space-y-2'
                            : 'min-w-0 max-w-full flex-1 overflow-y-auto overflow-x-clip safar-scroll space-y-5 px-4 pt-5 pb-10 sm:px-6 lg:px-7'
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
                            language={preferences.profile.preferredLanguage}
                            destinationsById={destinationCatalog}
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

                        {showDelhiOriginNotice && (
                          <p role="status" className="text-sm text-[var(--color-warning)]">
                            Curated catalog estimates use Delhi examples. Ask Safar to research live routes from {trip.origin} or verify separately.
                          </p>
                        )}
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
                        {(trip.view !== 'tickets' ||
                          research.transportStatus === 'loading' ||
                          !destination ||
                          !activeTransport) && (
                          <BookingPreviewPanel
                            status={booking.status}
                            preview={booking.preview}
                            bookingRef={booking.bookingRef}
                            error={booking.error}
                            pendingConfirmation={ui.pendingConfirmation}
                            onConfirm={handleConfirmBooking}
                            onReject={handleRejectConfirmation}
                            onRetry={handleRequestBookingPreview}
                            onDismiss={dismissBooking}
                          />
                        )}
                        {trip.view === 'tickets' ? (
                          <Suspense fallback={<TicketsViewSkeleton />}>
                            <TicketsView
                              trip={trip}
                              destination={destination}
                              activeTransport={activeTransport}
                              options={activeTransportOptions}
                              activeTargetId={mapState.highlightedTargetId ?? mapState.activeTargetId}
                              bookingStatus={booking.status}
                              bookingPreview={booking.preview}
                              bookingRef={booking.bookingRef}
                              bookingError={booking.error}
                              pendingConfirmation={ui.pendingConfirmation}
                              loading={research.transportStatus === 'loading'}
                              refreshing={agent.isResearching && research.transportStatus === 'partial'}
                              onSelectMode={(mode) => {
                                setSelectedTransportId(null);
                                void runUiAction('showTransportOptions', { selectedMode: mode }, 'user');
                                void emitUserIntent('user.transport.select', { mode });
                              }}
                              onSelectOption={(opt) => {
                                setSelectedTransportId(opt.id);
                                void runUiAction('showTransportOptions', { selectedMode: opt.mode }, 'user');
                                void emitUserIntent('user.transport.select', { mode: opt.mode });
                              }}
                              onRequestBookingPreview={handleRequestBookingPreview}
                              onConfirmBooking={handleConfirmBooking}
                              onRejectConfirmation={handleRejectConfirmation}
                              onDismissBooking={dismissBooking}
                              onGoExplore={() => handleSelectView('explore')}
                              onOpenDocumentImport={() => setDocImportOpen(true)}
                            />
                          </Suspense>
                        ) : trip.view === 'stays' ? (
                          <Suspense fallback={<StaysViewSkeleton />}>
                            <StaysView
                              trip={trip}
                              destination={destination}
                              stayOptions={activeStayOptions}
                              activeStay={activeStay}
                              activeTransport={activeTransport}
                              activeTargetId={mapState.highlightedTargetId ?? mapState.activeTargetId}
                              bookingStatus={booking.status}
                              bookingRef={booking.bookingRef}
                              loading={research.hotelsStatus === 'loading'}
                              refreshing={agent.isResearching && research.hotelsStatus === 'partial'}
                              onSelectStay={(style) => {
                                void runUiAction('showHotels', { selectedStyle: style }, 'user');
                                void emitUserIntent('user.stay.select', { style });
                              }}
                              onFocusMap={(stayId) => {
                                void runUiAction('highlightLocation', { targetId: stayId }, 'user');
                              }}
                              onRequestBookingPreview={handleRequestBookingPreview}
                              onGoExplore={() => handleSelectView('explore')}
                              onOpenDocumentImport={() => setDocImportOpen(true)}
                            />
                          </Suspense>
                        ) : trip.view === 'journal' && destination && activeTransport && activeStay ? (
                        <motion.div
                          key="view-journal"
                          initial={{ opacity: 0, y: 8 }}
                          animate={{ opacity: 1, y: 0 }}
                          transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
                          className="space-y-6"
                        >
                          <Suspense fallback={<JournalViewSkeleton />}>
                            <JournalDocument
                              trip={trip}
                              destination={destination}
                              experiences={activeExperiences}
                              stops={itineraryStops}
                              transport={activeTransport}
                              stay={activeStay}
                              budget={budget}
                              pricingProvenance={pricingProvenance}
                              preferredLanguage={preferences.profile.preferredLanguage}
                              sessionId={agent.sessionId}
                              isSavedTrip={isSavedTrip}
                              onSaveTrip={saveCurrentTrip}
                              onBackToEdit={() =>
                                handleSelectView('itinerary')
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
                          </Suspense>
                        </motion.div>
                      ) : trip.view === 'map' ? null : (
                        <>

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
                                  handleUserMessage(`Plan ${destination.name} from ${trip.origin} for ${trip.days} days.`, 'action');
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
                            <Suspense fallback={<ItineraryViewSkeleton />}>
                              <ItineraryPanel
                                trip={trip}
                                destination={{
                                  ...destination,
                                  transportOptions: activeTransportOptions,
                                  stayOptions: activeStayOptions,
                                }}
                                experiences={activeExperiences}
                                stops={itineraryStops}
                                transport={activeTransport}
                                stay={activeStay}
                                budget={budget}
                                pricingProvenance={pricingProvenance}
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
                                  handleSelectView('journal')
                                }
                              />
                            </Suspense>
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
                            month={trip.month}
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

                            {analyzingPhoto && <PhotoMatchBannerSkeleton />}

                            <LiveJourneyBoard
                              trip={trip}
                              destination={destination}
                              weather={weather}
                              budget={budget}
                              pricingProvenance={pricingProvenance}
                              savesNight={savesNight}
                              nights={budgetedNights}
                              onChangeTravellers={(count) =>
                                handleUpdateTripDetails({ travellers: count }, `Group size: ${count}`)
                              }
                              onOpenBudgetControl={() =>
                                handleSelectView('itinerary')
                              }
                            />

                            <ResearchStrip
                              steps={research.steps}
                              pricingSummary={destination.pricingSummary}
                              isResearching={agent.isResearching}
                              onInterrupt={handleInterrupt}
                              allDone={
                                research.steps.length > 0 &&
                                research.steps.every((s) => s.status === 'done')
                              }
                              onBuildItinerary={() =>
                                handleSelectView('itinerary')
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
                                  skeleton={<TransitTicketSkeleton />}
                                  delayMs={140}
                                  onRetry={() => void emitUserIntent('user.retry')}
                                >
                                  <TransitTicket
                                    transport={activeTransport}
                                    options={activeTransportOptions}
                                    originName={trip.origin}
                                    destName={destination.name}
                                    travellers={trip.travellers}
                                    activeTargetId={mapState.highlightedTargetId ?? mapState.activeTargetId}
                                    highlightChanged={Boolean(
                                      trip.lastChange?.affectedIds.includes('transport')
                                    )}
                                    savesNight={trip.days >= 3 && isOvernightTransit(activeTransport)}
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
                              skeleton={<ExperienceCardsSkeleton />}
                              delayMs={140}
                              onRetry={() => void emitUserIntent('user.retry')}
                            >
                              <ExperienceCards
                                experiences={activeExperiences}
                                fallbackImage={destination.heroImage || undefined}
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
                          ? 'flex min-h-[340px] flex-1 flex-col lg:min-h-[420px]'
                          : mapState.mobilePane === 'map'
                            ? 'flex min-h-0 flex-1 flex-col lg:flex'
                            : 'hidden lg:flex lg:min-h-0 lg:flex-col'
                      } min-w-0 max-w-full overflow-x-clip`}
                    >
                      <div
                        className={
                          trip.view === 'map'
                            ? 'min-h-[340px] flex-1 px-4 pt-2 pb-2 sm:px-6 lg:min-h-[420px] lg:px-7'
                            : 'min-h-0 flex-1 p-4 lg:p-5 lg:pl-0'
                        }
                      >
                        <Suspense fallback={<MapSkeleton />}>
                          <SafarMap
                            destination={destination}
                            candidateDestinations={trip.view === 'map' ? destinationList : candidateDestinations}
                            experiences={
                              trip.view === 'journal'
                                ? mapExperiences.filter((e) => trip.selectedExperienceIds.includes(e.id))
                                : mapExperiences
                            }
                            savedExperienceIds={trip.savedExperienceIds}
                            selectedExperienceIds={trip.selectedExperienceIds}
                            activeTargetId={mapState.highlightedTargetId ?? mapState.activeTargetId}
                            activeTransport={activeTransport && mapState.routePoints.length > 1 && mapState.showRoute
                              ? { ...activeTransport, originHub: trip.origin, routePoints: mapState.routePoints } : activeTransport}
                            activeStay={activeStay}
                            showRoute={showRouteOnMap}
                            changedIds={trip.lastChange?.affectedIds ?? []}
                            dayFilter={trip.view === 'map' ? mapDayFilter : 'all'}
                            availableDays={availableMapDays}
                            onChangeDayFilter={setMapDayFilter}
                            showLegend={trip.view === 'map'}
                            onSelectDestination={handleSelectDestination}
                            onSelectExperience={(exp: ExperienceItem, pt) => {
                              patchMap({ activeTargetId: exp.id, pointerTarget: pt ?? null });
                              if (trip.view === 'journal') {
                                void emitUserIntent('user.map.select', { experienceId: exp.id });
                              } else if (trip.view === 'map') {
                                handleUserMessage(`Tell me about ${exp.title}`, 'action');
                              } else {
                                handleToggleExperience(exp.id);
                                void runUiAction('highlightLocation', { targetId: exp.id, durationMs: 3000 }, 'user');
                              }
                            }}
                            onHoverTarget={(id, pt) =>
                              patchMap({ activeTargetId: id, pointerTarget: pt ?? null })
                            }
                          />
                        </Suspense>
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
            destinationsById={destinationCatalog}
            savedExperienceIds={trip.savedExperienceIds}
            profile={preferences.profile}
            conversation={conversation.turns}
            isGuestUser={isGuestUser}
            onLoadTrip={(loaded) => { handleInterrupt(); loadTrip(loaded); }}
            onDeleteTrip={(id) => deleteSavedTrip(id)}
            onAddSavedToTrip={(expId, destId) => {
              if (trip.destinationId !== destId) {
                handleSelectDestination(destId);
                return;
              }
              if (!trip.selectedExperienceIds.includes(expId)) {
                handleToggleExperience(expId);
              }
              handleSelectView('itinerary');
            }}
            onUpdateProfile={(patch) => updateProfile(patch)}
          />

          <SarvamStackDrawer
            open={sarvamDrawerOpen}
            onClose={() => setSarvamDrawerOpen(false)}
            health={sarvamHealth}
            onRefreshHealth={setSarvamHealth}
          />

          <DocumentImportModal
            open={docImportOpen}
            onClose={() => setDocImportOpen(false)}
            language={preferences.profile.preferredLanguage}
            sessionId={agent.sessionId}
            onAddBooking={handleImportBooking}
          />

          {/* Dev-only Event Testing & State Inspector Panel */}
          {DevEventPanel && (
            <Suspense fallback={null}>
              <DevEventPanel />
            </Suspense>
          )}

          {analyzingPhoto && (
            <div
              role="status"
              aria-live="polite"
              className="no-print safar-glass-strong fixed left-1/2 top-4 z-[var(--z-popover)] inline-flex -translate-x-1/2 items-center gap-2 rounded-[var(--radius-full)] px-4 py-2 text-[0.8125rem] font-medium text-[var(--color-ink)] shadow-[var(--shadow-float)]"
            >
              <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--color-accent-text)]" aria-hidden="true" />
              <span>Analyzing inspiration photo…</span>
            </div>
          )}
        </div>
      </LayoutGroup>
    </MotionConfig>
  );
}
