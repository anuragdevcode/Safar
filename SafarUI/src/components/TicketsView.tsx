import { CheckCircle2, Clock3, CreditCard, Compass, FileUp, Route } from 'lucide-react';
import type {
  BookingPreview,
  ConfirmationRequest,
  DestinationProfile,
  TransportMode,
  TransportOption,
  TripState,
} from '../schemas/events';
import type { BookingStatus } from '../store/useSafarStore';
import { formatINR, isOvernightTransit } from '../services/budget';
import { TransitTicket } from './TransitTicket';
import { BookingPreviewPanel } from './BookingPreviewPanel';
import {
  PriceSourceBadge,
  buildBookingDeepLinks,
  resolveProvenanceStatus,
} from './PriceSourceBadge';
import { TicketsViewSkeleton, ThinkingDots } from './Skeleton';

interface TicketsViewProps {
  trip: TripState;
  destination: DestinationProfile | null;
  activeTransport: TransportOption | null;
  options: TransportOption[];
  activeTargetId?: string | null;
  bookingStatus: BookingStatus;
  bookingPreview: BookingPreview | null;
  bookingRef: string | null;
  bookingError: string | null;
  pendingConfirmation: ConfirmationRequest | null;
  onSelectMode: (mode: TransportMode) => void;
  onSelectOption?: (option: TransportOption) => void;
  onRequestBookingPreview: () => void;
  onConfirmBooking: () => void;
  onRejectConfirmation: () => void;
  onDismissBooking: () => void;
  onGoExplore: () => void;
  onOpenDocumentImport?: () => void;
  loading?: boolean;
  refreshing?: boolean;
}

/**
 * Dedicated Reservations → Tickets view.
 * Reuses the untouched `TransitTicket` component alongside comparison details,
 * explicit Suggested vs Confirmed status badges, and the manual booking preview gate.
 */
export function TicketsView({
  trip,
  destination,
  activeTransport,
  options,
  activeTargetId = null,
  bookingStatus,
  bookingPreview,
  bookingRef,
  bookingError,
  pendingConfirmation,
  onSelectMode,
  onSelectOption,
  onRequestBookingPreview,
  onConfirmBooking,
  onRejectConfirmation,
  onDismissBooking,
  onGoExplore,
  onOpenDocumentImport,
  loading = false,
  refreshing = false,
}: TicketsViewProps) {
  const isConfirmed = bookingStatus === 'confirmed';

  if (loading) {
    return <TicketsViewSkeleton label="Fetching transport passes…" />;
  }

  if (!destination || !activeTransport) {
    return (
      <div className="rounded-[var(--radius-xl)] border border-dashed border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] p-10 text-center">
        <Compass className="mx-auto h-6 w-6 text-[var(--color-muted)]" aria-hidden="true" />
        <h2 className="font-editorial mt-3 text-[2rem] leading-none text-[var(--color-ink)]">
          No route selected yet
        </h2>
        <p className="mx-auto mt-2 max-w-[40ch] text-[0.875rem] text-[var(--color-ink-secondary)]">
          Choose a destination in Explore to compare bus, rail, road, and flight passes.
        </p>
        <button
          type="button"
          onClick={onGoExplore}
          className="mt-5 inline-flex h-9 items-center rounded-[var(--radius-full)] bg-[var(--color-ink)] px-5 text-[0.8125rem] font-medium text-[var(--color-paper-raised)] hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)]"
        >
          Go to Explore
        </button>
      </div>
    );
  }

  const savesNight = trip.days >= 3 && isOvernightTransit(activeTransport);
  const hasSandbox = options.some((o) => o.provenance?.isSandbox || o.provenance?.status === 'sandbox');
  const deepLinks = buildBookingDeepLinks({
    origin: trip.origin,
    destinationName: destination.name,
    country: destination.country,
    countryCode: destination.countryCode,
    startDate: trip.startDate,
    travellers: trip.travellers,
  });
  const activeProv = resolveProvenanceStatus(activeTransport);

  return (
    <div className="min-w-0 max-w-full space-y-6 pb-4">
      {/* Header + Reservation Status Badge */}
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--color-border)] pb-4">
        <div className="min-w-0">
          <p className="font-eyebrow text-[var(--color-muted)]">
            RESERVATIONS / TICKETS
          </p>
          <h2 className="font-editorial mt-0.5 text-[2.45rem] leading-[0.96] text-[var(--color-ink)]">
            Transit &amp; passes
          </h2>
          <p className="mt-1.5 text-[0.875rem] text-[var(--color-ink-secondary)]">
            {trip.origin} to {destination.name} · {trip.travellers}{' '}
            {trip.travellers === 1 ? 'traveller' : 'travellers'} · {trip.month}
          </p>
        </div>

        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {onOpenDocumentImport && (
            <button
              type="button"
              onClick={onOpenDocumentImport}
              className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-3 text-[0.75rem] font-medium text-[var(--color-ink)] transition-colors hover:border-[var(--color-ink)]"
            >
              <FileUp className="h-3.5 w-3.5" aria-hidden="true" />
              Import ticket / PDF
            </button>
          )}
          <PriceSourceBadge
            provenance={activeTransport.provenance}
            confidence={activeTransport.confidence}
            available={activeTransport.available}
            source={activeTransport.source}
            retrievedAt={activeTransport.retrievedAt}
          />
          <span
            className={`inline-flex items-center gap-1.5 rounded-[var(--radius-full)] border px-3 py-1 font-eyebrow text-[0.625rem] ${
              isConfirmed
                ? 'border-[var(--color-forest)]/45 bg-[var(--color-forest-soft)] text-[var(--color-forest-text)]'
                : 'border-[var(--color-border-strong)] bg-[var(--color-surface)] text-[var(--color-ink-secondary)]'
            }`}
          >
            {isConfirmed ? (
              <>
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                Sample approved · {bookingRef}
              </>
            ) : (
              <>
                <Clock3 className="h-3.5 w-3.5" aria-hidden="true" />
                {activeProv === 'live' ? 'Live quote · Unbooked' : 'Suggested · Unbooked'}
              </>
            )}
          </span>
        </div>
      </div>

      {refreshing && (
        <div
          role="status"
          aria-live="polite"
          className="safar-skeleton-sun inline-flex items-center gap-2 rounded-[var(--radius-full)] border border-[var(--color-accent)]/45 px-3 py-1 text-[0.75rem] font-medium text-[var(--color-ink)]"
        >
          <ThinkingDots />
          <span>Refreshing live fares — keeping current options visible…</span>
        </div>
      )}

      {hasSandbox && (
        <div
          role="status"
          className="rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-4 py-2.5 text-[0.8125rem] text-[var(--color-warning)]"
        >
          Sandbox test fares detected. Values shown below are test-environment quotes — verify live pricing on the booking links before purchasing.
        </div>
      )}

      {destination.routeGuidance &&
        (destination.routeGuidance.summary ||
          destination.routeGuidance.railNote ||
          destination.routeGuidance.airNote ||
          destination.routeGuidance.roadNote) && (
          <div className="space-y-2 rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)]/70 p-4">
            <p className="flex items-center gap-2 font-eyebrow text-[var(--color-muted)]">
              <Route className="h-3.5 w-3.5" aria-hidden="true" />
              ROUTE REALITY
            </p>
            {destination.routeGuidance.summary && (
              <p className="text-[0.875rem] text-[var(--color-ink)]">
                {destination.routeGuidance.summary}
              </p>
            )}
            <div className="grid gap-2 text-[0.8125rem] text-[var(--color-ink-secondary)] sm:grid-cols-3">
              {destination.routeGuidance.roadNote && (
                <p>
                  <span className="font-medium text-[var(--color-ink)]">Road: </span>
                  {destination.routeGuidance.roadNote}
                </p>
              )}
              {destination.routeGuidance.railNote && (
                <p>
                  <span className="font-medium text-[var(--color-ink)]">Rail: </span>
                  {destination.routeGuidance.railNote}
                </p>
              )}
              {destination.routeGuidance.airNote && (
                <p>
                  <span className="font-medium text-[var(--color-ink)]">Air: </span>
                  {destination.routeGuidance.airNote}
                </p>
              )}
            </div>
          </div>
        )}

      {/* Untouched TransitTicket Pass + Mode Selector */}
      <TransitTicket
        transport={activeTransport}
        options={options}
        originName={trip.origin}
        destName={destination.name}
        travellers={trip.travellers}
        activeTargetId={activeTargetId}
        highlightChanged={Boolean(trip.lastChange?.affectedIds.includes('transport'))}
        savesNight={savesNight}
        onSelectMode={onSelectMode}
      />

      {/* Side-by-side Mode Trade-offs Table */}
      <section className="min-w-0 max-w-full space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-eyebrow text-[var(--color-muted)]">Compare all options</h3>
          <span className="font-meta text-[0.72rem] text-[var(--color-muted)]">
            Round-trip / person est.
          </span>
        </div>

        <div className="w-full max-w-full overflow-x-auto rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-paper-raised)]">
          <table className="w-full min-w-[520px] border-collapse text-left text-[0.8125rem]">
            <thead>
              <tr className="border-b border-[var(--color-border)] text-[var(--color-ink-secondary)]">
                <th className="px-4 py-2.5 font-medium">Option</th>
                <th className="px-4 py-2.5 font-medium">Schedule</th>
                <th className="px-4 py-2.5 font-medium">Duration</th>
                <th className="px-4 py-2.5 font-medium">Fare</th>
                <th className="px-4 py-2.5 text-right font-medium">Status</th>
              </tr>
            </thead>
            <tbody>
              {options.map((opt) => {
                const selected = opt.id === activeTransport.id;
                const isHighlighted = activeTargetId === opt.id;
                const optStatus = resolveProvenanceStatus(opt);
                return (
                  <tr
                    key={opt.id}
                    className={`border-b border-[var(--color-border)]/70 last:border-b-0 ${
                      isHighlighted
                        ? 'bg-[var(--color-accent-soft)] ring-1 ring-inset ring-[var(--color-accent)]'
                        : selected
                          ? 'bg-[var(--color-accent-soft)]/50'
                          : ''
                    }`}
                  >
                    <td className="px-4 py-3">
                      <p className="font-medium text-[var(--color-ink)]">{opt.label}</p>
                      <p className="mt-0.5 text-[0.72rem] text-[var(--color-ink-secondary)]">
                        {optStatus === 'unavailable' && opt.unavailableReason
                          ? opt.unavailableReason
                          : opt.pros}
                      </p>
                      <div className="mt-1.5">
                        <PriceSourceBadge
                          provenance={opt.provenance}
                          confidence={opt.confidence}
                          available={opt.available}
                          source={opt.source}
                          retrievedAt={opt.retrievedAt}
                          compact
                        />
                      </div>
                    </td>
                    <td className="px-4 py-3 font-meta text-[0.78rem] whitespace-nowrap">
                      {optStatus === 'unavailable' ? '—' : `${opt.departure} → ${opt.arrival}`}
                    </td>
                    <td className="px-4 py-3 font-meta text-[0.78rem] whitespace-nowrap">
                      {optStatus === 'unavailable' ? '—' : opt.duration}
                    </td>
                    <td className="px-4 py-3 font-meta font-medium whitespace-nowrap text-[var(--color-ink)]">
                      <span>
                        {optStatus === 'unavailable' ? 'N/A' : formatINR(opt.costPerPersonRoundTrip)}
                      </span>
                      {opt.bookingUrl && (
                        <a
                          href={opt.bookingUrl}
                          target="_blank"
                          rel="noreferrer"
                          className="ml-2 text-[0.7rem] font-normal text-[var(--color-ink-secondary)] underline underline-offset-2 hover:text-[var(--color-ink)]"
                        >
                          Check
                        </a>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right">
                      {selected ? (
                        <span className="inline-flex items-center gap-1 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-2.5 py-1 text-[0.72rem] font-medium text-[var(--color-paper-raised)]">
                          {isConfirmed ? 'Sample approved' : 'Selected'}
                        </span>
                      ) : optStatus === 'unavailable' ? (
                        <span className="text-[0.72rem] text-[var(--color-muted)]">Not offered</span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => (onSelectOption ? onSelectOption(opt) : onSelectMode(opt.mode))}
                          className="inline-flex items-center rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-2.5 py-1 text-[0.72rem] font-medium text-[var(--color-ink)] hover:border-[var(--color-ink)]"
                        >
                          Switch
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* Safety-Gated Booking Preview & Action */}
      <div className="flex min-w-0 max-w-full flex-wrap gap-4 text-sm underline">
        {deepLinks.map((link) => (
          <a key={link.label} href={link.href} target="_blank" rel="noreferrer">
            {link.label}
          </a>
        ))}
      </div>
      <BookingPreviewPanel
        status={bookingStatus}
        preview={bookingPreview}
        bookingRef={bookingRef}
        error={bookingError}
        pendingConfirmation={pendingConfirmation}
        onConfirm={onConfirmBooking}
        onReject={onRejectConfirmation}
        onRetry={onRequestBookingPreview}
        onDismiss={onDismissBooking}
      />

      {bookingStatus === 'idle' && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)]/70 px-4 py-3.5">
          <p className="text-[0.8125rem] text-[var(--color-ink-secondary)]">
            These fares are planning suggestions. Review the itemized summary before confirming anything.
          </p>
          <button
            type="button"
            onClick={onRequestBookingPreview}
            className="inline-flex h-9 shrink-0 items-center gap-2 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-4 text-[0.8125rem] font-medium text-[var(--color-paper-raised)] hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)]"
          >
            <CreditCard className="h-4 w-4" aria-hidden="true" />
            Review booking summary
          </button>
        </div>
      )}
    </div>
  );
}
