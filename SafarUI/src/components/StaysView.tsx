import { useEffect, useRef } from 'react';
import { Check, CheckCircle2, Clock3, Compass, CreditCard, FileUp, MapPin, Sparkles } from 'lucide-react';
import type {
  DestinationProfile,
  StayOption,
  StayStyle,
  TransportOption,
  TripState,
} from '../schemas/events';
import type { BookingStatus } from '../store/useSafarStore';
import { formatINR, getNights, isOvernightTransit } from '../services/budget';
import {
  PriceSourceBadge,
  SafeImage,
  buildStaySearchUrl,
  resolveProvenanceStatus,
} from './PriceSourceBadge';
import { StaysViewSkeleton, ThinkingDots } from './Skeleton';

interface StaysViewProps {
  trip: TripState;
  destination: DestinationProfile | null;
  stayOptions: StayOption[];
  activeStay: StayOption | null;
  activeTransport: TransportOption | null;
  activeTargetId?: string | null;
  bookingStatus: BookingStatus;
  bookingRef: string | null;
  onSelectStay: (style: StayStyle) => void;
  onFocusMap: (stayId: string) => void;
  onRequestBookingPreview: () => void;
  onGoExplore: () => void;
  onOpenDocumentImport?: () => void;
  loading?: boolean;
  refreshing?: boolean;
}

/**
 * Dedicated Reservations → Stays view.
 * Lets travellers compare shortlisted stays, see nights saved by overnight transit,
 * focus pins on the map, and distinguish Suggested stays from Confirmed bookings.
 */
export function StaysView({
  trip,
  destination,
  stayOptions,
  activeStay,
  activeTransport,
  activeTargetId = null,
  bookingStatus,
  bookingRef,
  onSelectStay,
  onFocusMap,
  onRequestBookingPreview,
  onGoExplore,
  onOpenDocumentImport,
  loading = false,
  refreshing = false,
}: StaysViewProps) {
  const isConfirmed = bookingStatus === 'confirmed';
  const cardRefs = useRef<Record<string, HTMLElement | null>>({});

  useEffect(() => {
    if (activeTargetId && cardRefs.current[activeTargetId]) {
      cardRefs.current[activeTargetId]?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }, [activeTargetId]);

  if (loading) {
    return <StaysViewSkeleton label="Fetching stay options…" />;
  }

  if (!destination || stayOptions.length === 0) {
    return (
      <div className="rounded-[var(--radius-xl)] border border-dashed border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] p-10 text-center">
        <Compass className="mx-auto h-6 w-6 text-[var(--color-muted)]" aria-hidden="true" />
        <h2 className="font-editorial mt-3 text-[2rem] leading-none text-[var(--color-ink)]">
          No stays shortlisted yet
        </h2>
        <p className="mx-auto mt-2 max-w-[40ch] text-[0.875rem] text-[var(--color-ink-secondary)]">
          Pick a destination in Explore to compare stays matched to your budget and pace.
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

  const nights = activeTransport ? getNights(trip, activeTransport) : Math.max(1, trip.days - 1);
  const savesNight = trip.days >= 3 && isOvernightTransit(activeTransport);

  return (
    <div className="min-w-0 max-w-full space-y-6 pb-4">
      {/* Header + Reservation Status Badge */}
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--color-border)] pb-4">
        <div className="min-w-0">
          <p className="font-eyebrow text-[var(--color-muted)]">
            RESERVATIONS / STAYS
          </p>
          <h2 className="font-editorial mt-0.5 text-[2.45rem] leading-[0.96] text-[var(--color-ink)]">
            Where you’ll stay
          </h2>
          <p className="mt-1.5 text-[0.875rem] text-[var(--color-ink-secondary)]">
            {destination.name} · {nights} {nights === 1 ? 'night' : 'nights'} · {trip.travellers}{' '}
            {trip.travellers === 1 ? 'traveller' : 'travellers'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {onOpenDocumentImport && (
            <button
              type="button"
              onClick={onOpenDocumentImport}
              className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-3 text-[0.75rem] font-medium text-[var(--color-ink)] transition-colors hover:border-[var(--color-ink)]"
            >
              <FileUp className="h-3.5 w-3.5" aria-hidden="true" />
              Import voucher / PDF
            </button>
          )}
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
                Suggested · Estimated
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
          <span>Refreshing stay rates — keeping current shortlist visible…</span>
        </div>
      )}

      {/* Overnight transit savings callout */}
      {savesNight && activeTransport && (
        <div className="flex items-center gap-2.5 rounded-[var(--radius-md)] border border-[var(--color-accent)]/65 bg-[var(--color-accent-soft)] px-4 py-2.5 text-[0.8125rem] text-[var(--color-ink)]">
          <Sparkles className="h-4 w-4 shrink-0 text-[var(--color-accent-text)]" aria-hidden="true" />
          <span>
            {activeTransport.label} covers night one in transit—budgeting{' '}
            <strong className="font-medium">
              {nights} {nights === 1 ? 'night' : 'nights'}
            </strong>{' '}
            instead of {nights + 1}.
          </span>
        </div>
      )}

      {stayOptions.some((s) => s.provenance?.isSandbox || s.provenance?.status === 'sandbox') && (
        <div
          role="status"
          className="rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-4 py-2.5 text-[0.8125rem] text-[var(--color-warning)]"
        >
          Sandbox hotel rates detected. Verify live availability and nightly prices on the property link before booking.
        </div>
      )}

      {/* Stay Option Cards */}
      <div className="grid min-w-0 max-w-full gap-4 sm:grid-cols-2">
        {stayOptions.map((stay) => {
          const selected = activeStay?.id === stay.id;
          const highlighted = activeTargetId === stay.id;
          const totalPerPerson = stay.costPerPersonPerNight * nights;
          const status = resolveProvenanceStatus(stay);
          const stayUrl = buildStaySearchUrl({
            destinationName: `${stay.name} ${destination.name}`,
            stayUrl: stay.bookingUrl,
            startDate: trip.startDate,
            travellers: trip.travellers,
          });
          return (
            <article
              key={stay.id}
              ref={(el) => { cardRefs.current[stay.id] = el; }}
              onMouseEnter={() => onFocusMap(stay.id)}
              className={`flex min-w-0 max-w-full flex-col overflow-hidden rounded-[var(--radius-xl)] border bg-[var(--color-paper-raised)] transition-colors ${
                highlighted
                  ? 'border-[var(--color-accent)] ring-2 ring-[var(--color-accent)]/35 shadow-[var(--shadow-subtle)]'
                  : selected
                    ? 'border-[var(--color-ink)] shadow-[var(--shadow-subtle)]'
                    : 'border-[var(--color-border)] hover:border-[var(--color-border-strong)]'
              }`}
            >
              <div className="relative aspect-[16/10] w-full overflow-hidden bg-[var(--color-surface)]">
                <SafeImage
                  src={stay.image}
                  alt={stay.name}
                  className="h-full w-full object-cover"
                />
                <span
                  className={`font-eyebrow absolute left-3 top-3 rounded-[var(--radius-full)] px-2.5 py-1 text-[0.6rem] ${
                    selected && isConfirmed
                      ? 'bg-[var(--color-forest)] text-[var(--color-forest-ink)]'
                      : selected
                        ? 'bg-[var(--color-ink)] text-[var(--color-paper-raised)]'
                        : 'bg-[var(--color-paper-raised)]/92 text-[var(--color-ink)]'
                  }`}
                >
                  {selected ? (isConfirmed ? 'Sample approved' : 'Selected suggestion') : stay.comfort}
                </span>
              </div>

              <div className="flex min-w-0 flex-1 flex-col p-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <h3 className="break-words text-[1.05rem] font-semibold leading-snug text-[var(--color-ink)]">
                      {stay.name}
                    </h3>
                    <p className="font-eyebrow mt-0.5 text-[0.6rem] text-[var(--color-muted)]">
                      {stay.style} · {stay.area}
                      {stay.rating !== undefined &&
                        Number.isFinite(Number(stay.rating)) &&
                        ` · ${Number(stay.rating).toFixed(1)}/5`}
                    </p>
                  </div>
                  <div className="shrink-0 text-right">
                    <p className="font-meta text-[0.95rem] font-semibold text-[var(--color-ink)]">
                      {status === 'unavailable' ? 'N/A' : formatINR(stay.costPerPersonPerNight)}
                    </p>
                    <p className="font-meta text-[0.6875rem] text-[var(--color-muted)]">
                      / night{stay.roomType ? ` · ${stay.roomType}` : ''}
                    </p>
                  </div>
                </div>

                <div className="mt-2">
                  <PriceSourceBadge
                    provenance={stay.provenance}
                    confidence={stay.confidence}
                    source={stay.source}
                    retrievedAt={stay.retrievedAt}
                    compact
                  />
                </div>

                <p className="mt-2.5 text-[0.8125rem] leading-snug text-[var(--color-ink-secondary)]">
                  {stay.summary}
                </p>

                <div className="mt-3 flex flex-wrap gap-1.5">
                  {stay.amenities.slice(0, 4).map((item) => (
                    <span
                      key={item}
                      className="rounded-[var(--radius-sm)] bg-[var(--color-surface)] px-2 py-0.5 text-[0.72rem] text-[var(--color-ink-secondary)]"
                    >
                      {item}
                    </span>
                  ))}
                </div>

                <div className="mt-auto flex flex-wrap items-center justify-between gap-2 border-t border-[var(--color-border)] pt-3.5">
                  <div className="text-[0.75rem] text-[var(--color-ink-secondary)]">
                    <span className="font-meta font-medium text-[var(--color-ink)]">
                      {status === 'unavailable' ? 'Check link' : formatINR(totalPerPerson)}
                    </span>{' '}
                    {status !== 'unavailable' && `for ${nights}n / person`}
                  </div>

                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => onFocusMap(stay.id)}
                      aria-label={`Locate ${stay.name} on map`}
                      className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-full)] border border-[var(--color-border-strong)] text-[var(--color-ink-secondary)] hover:border-[var(--color-ink)] hover:text-[var(--color-ink)]"
                    >
                      <MapPin className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                    <a
                      href={stayUrl}
                      target="_blank"
                      rel="noreferrer"
                      className="text-[0.75rem] font-medium text-[var(--color-ink-secondary)] underline underline-offset-2 hover:text-[var(--color-ink)] px-1"
                    >
                      Check
                    </a>
                    <button
                      type="button"
                      onClick={() => onSelectStay(stay.style)}
                      className={`inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] px-3.5 text-[0.78rem] font-medium transition-colors ${
                        selected
                          ? 'bg-[var(--color-forest)] text-[var(--color-forest-ink)]'
                          : 'bg-[var(--color-ink)] text-[var(--color-paper-raised)] hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)]'
                      }`}
                    >
                      {selected && <Check className="h-3.5 w-3.5" aria-hidden="true" />}
                      {selected ? 'Selected' : 'Choose stay'}
                    </button>
                  </div>
                </div>
              </div>
            </article>
          );
        })}
      </div>

      {/* Review CTA */}
      <div className="flex min-w-0 max-w-full flex-wrap items-center justify-between gap-3 rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)]/70 px-4 py-3.5">
        <p className="text-[0.8125rem] text-[var(--color-ink-secondary)]">
          {isConfirmed
            ? `Approved sample preview reference ${bookingRef}. No payment was charged.`
            : 'Verify live availability and cancellation terms before confirming any reservation.'}
        </p>
        <a
          className="text-sm underline"
          href={buildStaySearchUrl({
            destinationName: destination.name,
            stayUrl: activeStay?.bookingUrl,
            startDate: trip.startDate,
            travellers: trip.travellers,
          })}
          target="_blank"
          rel="noreferrer"
        >
          Check availability
        </a>
        {!isConfirmed && (
          <button
            type="button"
            onClick={onRequestBookingPreview}
            className="inline-flex h-9 shrink-0 items-center gap-2 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-4 text-[0.8125rem] font-medium text-[var(--color-paper-raised)] hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)]"
          >
            <CreditCard className="h-4 w-4" aria-hidden="true" />
            Review booking summary
          </button>
        )}
      </div>
    </div>
  );
}
