import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import {
  BedDouble,
  Bookmark,
  BookOpen,
  CalendarDays,
  Check,
  ChevronDown,
  Compass,
  Map as MapIcon,
  Plus,
  Sparkles,
  Ticket,
  User,
  X,
} from 'lucide-react';
import type { LanguageCode } from '../constants/languages';
import { getStrings } from '../constants/i18n';
import type { SarvamHealthPayload } from '../services/sarvamProducts';
import type { DestinationProfile, TripState, WorkspaceView } from '../types/trip';
import { SafarLogo } from './SafarLogo';
import { SarvamStackPill } from './SarvamStackDrawer';

interface SidebarNavProps {
  activeView: WorkspaceView | null;
  activeTrip: TripState;
  activeDestination: DestinationProfile | null;
  savedTrips: TripState[];
  destinationsById: Record<string, DestinationProfile>;
  savedCount: number;
  bookingConfirmed: boolean;
  mobileOpen: boolean;
  language: LanguageCode;
  isGuestUser?: boolean;
  health: SarvamHealthPayload | null;
  onCloseMobile: () => void;
  onSelectView: (view: WorkspaceView) => void;
  onOpenCoworkBrief: () => void;
  onOpenSarvamDrawer: () => void;
  onLoadTrip: (trip: TripState) => void;
  onNewTrip: () => void;
  onOpenTripsDrawer: () => void;
  onOpenSavedDrawer: () => void;
  onOpenProfileDrawer: () => void;
}

interface NavGroup {
  heading: string;
  items: {
    id: WorkspaceView;
    label: string;
    icon: typeof Compass;
    showConfirmedDot?: boolean;
  }[];
}

const _LEGACY_HEADING_REMOVED = 0;
void _LEGACY_HEADING_REMOVED;

function SidebarContent({
  activeView,
  activeTrip,
  activeDestination,
  savedTrips,
  destinationsById,
  savedCount,
  bookingConfirmed,
  language,
  isGuestUser = false,
  health,
  onCloseMobile,
  onSelectView,
  onOpenCoworkBrief,
  onOpenSarvamDrawer,
  onLoadTrip,
  onNewTrip,
  onOpenTripsDrawer,
  onOpenSavedDrawer,
  onOpenProfileDrawer,
  isMobileDrawer = false,
}: Omit<SidebarNavProps, 'mobileOpen'> & { isMobileDrawer?: boolean }) {
  const t = getStrings(language);
  const [switcherOpen, setSwitcherOpen] = useState(false);
  const switcherRef = useRef<HTMLDivElement | null>(null);

  const navGroups: NavGroup[] = [
    {
      heading: t.navPlan,
      items: [
        { id: 'explore', label: t.explore, icon: Compass },
        { id: 'map', label: t.map, icon: MapIcon },
        { id: 'itinerary', label: t.itinerary, icon: CalendarDays },
      ],
    },
    {
      heading: t.navReservations,
      items: [
        { id: 'tickets', label: t.tickets, icon: Ticket, showConfirmedDot: true },
        { id: 'stays', label: t.stays, icon: BedDouble, showConfirmedDot: true },
      ],
    },
    {
      heading: t.navReflect,
      items: [{ id: 'journal', label: t.journal, icon: BookOpen }],
    },
  ];

  useEffect(() => {
    if (!switcherOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (switcherRef.current && !switcherRef.current.contains(e.target as Node)) {
        setSwitcherOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setSwitcherOpen(false);
    };
    document.addEventListener('mousedown', onDocClick);
    window.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      window.removeEventListener('keydown', onKey);
    };
  }, [switcherOpen]);

  const currentTripLabel = activeDestination
    ? activeDestination.name
    : activeTrip.phase === 'arrival'
      ? t.newTrip
      : activeTrip.title !== 'Untitled journey'
        ? activeTrip.title
        : 'Open search';

  return (
    <div className="flex h-full flex-col bg-[var(--color-surface)] px-4 pb-4 pt-5 text-[var(--color-ink)]">
      {/* Brand header */}
      <div className="flex items-start justify-between gap-2 px-1">
        <button
          type="button"
          onClick={() => {
            onNewTrip();
            onCloseMobile();
          }}
          className="inline-flex flex-col items-start text-left text-[var(--color-ink)] hover:opacity-80"
          aria-label="Safar home — start a new journey"
        >
          <SafarLogo size="md" />
          <span className="font-eyebrow mt-1.5 text-[0.58rem] tracking-[0.14em] text-[var(--color-ink-secondary)]">
            {t.tagline}
          </span>
        </button>

        {isMobileDrawer && (
          <button
            type="button"
            onClick={onCloseMobile}
            aria-label="Close navigation menu"
            className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] text-[var(--color-ink-secondary)] hover:bg-[var(--color-sand)] hover:text-[var(--color-ink)]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        )}
      </div>

      {isGuestUser && (
        <div className="mt-3 px-1">
          <span className="inline-flex items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-accent)]/60 bg-[var(--color-accent-soft)] px-2.5 py-0.5 font-eyebrow text-[0.56rem] text-[var(--color-accent-text)]">
            {t.guestBadge}
          </span>
        </div>
      )}

      {/* Trip Switcher Dropdown Card */}
      <div ref={switcherRef} className="relative mt-4">
        <button
          type="button"
          onClick={() => setSwitcherOpen((v) => !v)}
          aria-expanded={switcherOpen}
          aria-haspopup="listbox"
          className="flex w-full items-center justify-between gap-2 rounded-[var(--radius-lg)] border border-[var(--color-border-strong)]/80 bg-[var(--color-paper-raised)] px-3.5 py-2.5 text-left transition-colors hover:border-[var(--color-ink)]"
        >
          <div className="min-w-0">
            <p className="font-eyebrow text-[0.6rem] text-[var(--color-muted)]">
              {t.myTrips}
            </p>
            <p className="mt-0.5 truncate text-[0.9375rem] font-semibold leading-tight text-[var(--color-ink)]">
              {currentTripLabel}
            </p>
          </div>
          <ChevronDown
            className={`h-4 w-4 shrink-0 text-[var(--color-ink-secondary)] transition-transform ${
              switcherOpen ? 'rotate-180' : ''
            }`}
            aria-hidden="true"
          />
        </button>

        <AnimatePresence>
          {switcherOpen && (
            <motion.div
              role="listbox"
              aria-label="Switch trip"
              initial={{ opacity: 0, y: -4, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -4, scale: 0.98 }}
              transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
              className="absolute inset-x-0 top-[calc(100%+6px)] z-50 overflow-hidden rounded-[var(--radius-lg)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] p-1.5 shadow-[var(--shadow-float)]"
            >
              {/* Active unsaved trip */}
              {!savedTrips.some((t) => t.id === activeTrip.id) && (
                <div className="flex items-center justify-between gap-2 rounded-[var(--radius-sm)] bg-[var(--color-surface)] px-2.5 py-2 text-[0.8125rem]">
                  <div className="min-w-0">
                    <p className="truncate font-semibold text-[var(--color-ink)]">
                      {currentTripLabel}
                    </p>
                    <p className="font-meta truncate text-[0.6875rem] text-[var(--color-muted)]">
                      {activeTrip.travellers} pax · {activeTrip.days}d · Current
                    </p>
                  </div>
                  <Check className="h-3.5 w-3.5 shrink-0 text-[var(--color-forest-text)]" aria-hidden="true" />
                </div>
              )}

              {savedTrips.map((trip) => {
                const dest = trip.destinationProfile ?? (trip.destinationId ? destinationsById[trip.destinationId] : null);
                const isActive = trip.id === activeTrip.id;
                return (
                  <button
                    key={trip.id}
                    type="button"
                    role="option"
                    aria-selected={isActive}
                    onClick={() => {
                      onLoadTrip(trip);
                      setSwitcherOpen(false);
                      onCloseMobile();
                    }}
                    className={`flex w-full items-center justify-between gap-2 rounded-[var(--radius-sm)] px-2.5 py-2 text-left text-[0.8125rem] transition-colors ${
                      isActive
                        ? 'bg-[var(--color-surface)] font-semibold text-[var(--color-ink)]'
                        : 'text-[var(--color-ink)] hover:bg-[var(--color-surface)]/70'
                    }`}
                  >
                    <div className="min-w-0">
                      <p className="truncate font-medium">{dest?.name ?? trip.title}</p>
                      <p className="font-meta truncate text-[0.6875rem] text-[var(--color-muted)]">
                        {trip.origin} → {dest?.name ?? 'Open'} · {trip.days}d
                      </p>
                    </div>
                    {isActive && (
                      <Check className="h-3.5 w-3.5 shrink-0 text-[var(--color-forest-text)]" aria-hidden="true" />
                    )}
                  </button>
                );
              })}

              <div className="mt-1 border-t border-[var(--color-border)] pt-1 space-y-0.5">
                <button
                  type="button"
                  onClick={() => {
                    setSwitcherOpen(false);
                    onNewTrip();
                    onCloseMobile();
                  }}
                  className="flex w-full items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-[0.78rem] font-medium text-[var(--color-ink)] hover:bg-[var(--color-surface)]"
                >
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  {t.startNewTrip}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setSwitcherOpen(false);
                    onOpenTripsDrawer();
                    onCloseMobile();
                  }}
                  className="flex w-full items-center justify-between rounded-[var(--radius-sm)] px-2.5 py-1.5 text-[0.75rem] text-[var(--color-ink-secondary)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]"
                >
                  <span>{t.manageTrips}</span>
                  <span className="font-meta text-[0.6875rem]">{savedTrips.length}</span>
                </button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      {/* Primary Grouped Navigation */}
      <nav aria-label="Workspace navigation" className="mt-6 flex-1 space-y-5 overflow-y-auto safar-scroll">
        {navGroups.map((group) => (
          <div key={group.heading} className="space-y-1">
            <p className="font-eyebrow px-3 pb-1 text-[0.625rem] text-[var(--color-muted)]">
              {group.heading}
            </p>
            <div className="space-y-0.5">
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = activeView === item.id;
                const layoutId = isMobileDrawer
                  ? 'safar-sidebar-active-mobile'
                  : 'safar-sidebar-active';

                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      onSelectView(item.id);
                      onCloseMobile();
                    }}
                    aria-current={active ? 'page' : undefined}
                    className={`relative flex w-full items-center justify-between gap-2.5 rounded-[var(--radius-md)] px-3 py-2.5 text-[0.875rem] transition-colors ${
                      active
                        ? 'font-medium text-[var(--color-paper-raised)]'
                        : 'text-[var(--color-ink-secondary)] hover:bg-[var(--color-sand)]/70 hover:text-[var(--color-ink)]'
                    }`}
                  >
                    {active && (
                      <motion.span
                        layoutId={layoutId}
                        className="absolute inset-0 rounded-[var(--radius-md)] bg-[var(--color-ink)] shadow-[var(--shadow-subtle)]"
                        transition={{ type: 'spring', stiffness: 380, damping: 32 }}
                      />
                    )}
                    <span className="relative z-10 inline-flex items-center gap-2.5">
                      <Icon
                        className={`h-4 w-4 ${active ? 'text-[var(--color-accent)]' : ''}`}
                        aria-hidden="true"
                      />
                      <span>{item.label}</span>
                    </span>

                    <span className="relative z-10 flex items-center gap-1.5">
                      {!active && item.showConfirmedDot && bookingConfirmed && (
                        <span
                          className="h-1.5 w-1.5 rounded-full bg-[var(--color-forest)]"
                          title="Approved sample preview"
                        />
                      )}
                      {active && (
                        <span
                          className="h-1.5 w-1.5 rounded-full bg-[var(--color-accent)]"
                          aria-hidden="true"
                        />
                      )}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        ))}
        <div className="space-y-1 pt-1">
          <button
            type="button"
            onClick={() => {
              onOpenCoworkBrief();
              onCloseMobile();
            }}
            className="flex w-full items-center gap-2.5 rounded-[var(--radius-md)] border border-[var(--color-border-strong)]/70 bg-[var(--color-paper-raised)] px-3 py-2 text-[0.8125rem] font-medium text-[var(--color-ink)] transition-colors hover:border-[var(--color-ink)]"
          >
            <Sparkles className="h-3.5 w-3.5 text-[var(--color-accent-text)]" aria-hidden="true" />
            <span>{t.coworkBrief}</span>
          </button>
        </div>
      </nav>

      {/* Sarvam Transparency Pill (mobile/tablet only; desktop shows it in top-right header) */}
      <div className="mt-3 pt-2 lg:hidden">
        <SarvamStackPill
          health={health}
          onClick={() => {
            onOpenSarvamDrawer();
            onCloseMobile();
          }}
          className="w-full justify-center"
        />
      </div>

      {/* Clean Bottom Utility Row (Saved & Profile) */}
      <div className="mt-2.5 flex items-center justify-between gap-1 border-t border-[var(--color-border-strong)]/80 pt-3">
        <button
          type="button"
          onClick={() => {
            onOpenSavedDrawer();
            onCloseMobile();
          }}
          className="inline-flex h-9 flex-1 items-center justify-center gap-1.5 rounded-[var(--radius-sm)] px-2 text-[0.8125rem] text-[var(--color-ink-secondary)] transition-colors hover:bg-[var(--color-sand)]/70 hover:text-[var(--color-ink)]"
        >
          <Bookmark className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{t.saved}</span>
          {savedCount > 0 && (
            <span className="font-meta rounded-full bg-[var(--color-paper-raised)] px-1.5 py-0.2 text-[0.6875rem] font-medium text-[var(--color-ink)]">
              {savedCount}
            </span>
          )}
        </button>
        <button
          type="button"
          onClick={() => {
            onOpenProfileDrawer();
            onCloseMobile();
          }}
          className="inline-flex h-9 flex-1 items-center justify-center gap-1.5 rounded-[var(--radius-sm)] px-2 text-[0.8125rem] text-[var(--color-ink-secondary)] transition-colors hover:bg-[var(--color-sand)]/70 hover:text-[var(--color-ink)]"
        >
          <User className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{t.profile}</span>
        </button>
      </div>
    </div>
  );
}

/**
 * Persistent left navigation rail on desktop (lg+) and slide-over drawer on mobile (< lg).
 * Intentionally omits the Ask Safar card because CompanionDock remains visible in the workspace.
 */
export function SidebarNav(props: SidebarNavProps) {
  return (
    <>
      {/* Desktop Sticky Rail */}
      <aside
        aria-label="Primary sidebar navigation"
        className="no-print hidden lg:flex lg:w-[244px] lg:shrink-0 lg:flex-col lg:sticky lg:top-0 lg:h-[100dvh] lg:border-r lg:border-[var(--color-border-strong)]/80"
      >
        <SidebarContent {...props} />
      </aside>

      {/* Mobile Slide-over Drawer */}
      <AnimatePresence>
        {props.mobileOpen && (
          <>
            <motion.div
              key="sidebar-backdrop"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={props.onCloseMobile}
              className="no-print fixed inset-0 z-[var(--z-drawer)] bg-[var(--color-ink)]/28 backdrop-blur-[1px] lg:hidden"
            />
            <motion.aside
              key="sidebar-mobile-drawer"
              role="dialog"
              aria-modal="true"
              aria-label="Navigation menu"
              initial={{ x: '-100%' }}
              animate={{ x: 0 }}
              exit={{ x: '-100%' }}
              transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
              className="no-print fixed inset-y-0 left-0 z-[var(--z-modal)] w-[276px] max-w-[84vw] border-r border-[var(--color-border-strong)] shadow-[var(--shadow-sheet)] lg:hidden"
            >
              <SidebarContent {...props} isMobileDrawer />
            </motion.aside>
          </>
        )}
      </AnimatePresence>
    </>
  );
}
