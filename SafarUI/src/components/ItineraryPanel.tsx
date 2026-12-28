import { motion } from 'motion/react';
import {
  ArrowDown,
  ArrowUp,
  Trash2,
  Home,
  FileCheck2,
  Plus,
  CheckCircle2,
  Clock3,
  Route,
  Info,
} from 'lucide-react';
import type {
  BudgetBreakdown,
  DestinationProfile,
  ExperienceItem,
  ItineraryStop,
  Provenance,
  StayOption,
  TransportOption,
  TripState,
} from '../types/trip';
import type { BookingStatus } from '../store/useSafarStore';
import { formatINR, getNights, isOvernightTransit } from '../services/budget';
import { TransitTicket } from './TransitTicket';
import { PriceSourceBadge } from './PriceSourceBadge';

interface ItineraryPanelProps {
  trip: TripState;
  destination: DestinationProfile;
  experiences?: ExperienceItem[];
  stops: ItineraryStop[];
  transport: TransportOption;
  stay: StayOption;
  budget: BudgetBreakdown;
  pricingProvenance?: Provenance;
  activeTargetId: string | null;
  bookingStatus?: BookingStatus;
  bookingRef?: string | null;
  onHoverStop: (id: string | null) => void;
  onMoveStop: (stopId: string, direction: 'up' | 'down') => void;
  onRemoveStop: (stopId: string) => void;
  onSelectTransport: (mode: TransportOption['mode']) => void;
  onSelectStay: (style: StayOption['style']) => void;
  onOpenAddExperience: () => void;
  onCompleteJournal: () => void;
}

export function ItineraryPanel({
  trip,
  destination,
  experiences,
  stops,
  transport,
  stay,
  budget,
  pricingProvenance,
  activeTargetId,
  bookingStatus = 'idle',
  bookingRef = null,
  onHoverStop,
  onMoveStop,
  onRemoveStop,
  onSelectTransport,
  onSelectStay,
  onOpenAddExperience,
  onCompleteJournal,
}: ItineraryPanelProps) {
  const isConfirmed = bookingStatus === 'confirmed';
  const days = Array.from({ length: trip.days }, (_, i) => i + 1);
  const expPool = experiences && experiences.length > 0 ? experiences : destination.experiences;
  const unscheduled = expPool.filter(e => trip.selectedExperienceIds.includes(e.id) &&
    !stops.some(stop => stop.experienceId === e.id));
  const nights = getNights(trip, transport);
  const changedSet = new Set(trip.lastChange?.affectedIds ?? []);
  const savesNight = trip.days >= 3 && isOvernightTransit(transport);

  return (
    <div className="min-w-0 max-w-full space-y-6 pb-2">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--color-border)] pb-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <p className="font-eyebrow text-[var(--color-muted)]">ITINERARY / {trip.month}</p>
            <span
              className={`inline-flex items-center gap-1 rounded-[var(--radius-full)] border px-2 py-0.5 font-eyebrow text-[0.58rem] ${
                isConfirmed
                  ? 'border-[var(--color-forest)]/45 bg-[var(--color-forest-soft)] text-[var(--color-forest-text)]'
                  : 'border-[var(--color-border-strong)] bg-[var(--color-surface)] text-[var(--color-ink-secondary)]'
              }`}
            >
              {isConfirmed ? (
                <>
                  <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                  Sample approved · {bookingRef}
                </>
              ) : (
                <>
                  <Clock3 className="h-3 w-3" aria-hidden="true" />
                  Suggestions · Unbooked
                </>
              )}
            </span>
          </div>
          <h2 className="font-editorial mt-1 text-[2.45rem] leading-[0.96] text-[var(--color-ink)]">
            {destination.name} itinerary
          </h2>
          <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[0.875rem] text-[var(--color-ink-secondary)]">
            <span>{trip.origin} to {destination.name}</span>
            <span>{trip.travellers} travellers</span>
            <span>{trip.days} days</span>
          </p>
        </div>
        <button
          type="button"
          onClick={onCompleteJournal}
          className="inline-flex h-9 items-center gap-2 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-4 text-[0.8125rem] font-medium text-[var(--color-paper-raised)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)]"
        >
          <FileCheck2 className="h-4 w-4" aria-hidden="true" />
          Open travel document
        </button>
      </div>

      {(destination.planningNotes?.length || destination.routeGuidance?.summary) && (
        <div className="space-y-2 rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)]/70 p-4 text-[0.8125rem] text-[var(--color-ink-secondary)]">
          {destination.planningNotes?.map((note) => (
            <p key={note} className="flex items-start gap-2">
              <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--color-forest-text)]" aria-hidden="true" />
              <span>{note}</span>
            </p>
          ))}
          {destination.routeGuidance?.summary && (
            <p className="flex items-start gap-2">
              <Route className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--color-accent)]" aria-hidden="true" />
              <span>{destination.routeGuidance.summary}</span>
            </p>
          )}
        </div>
      )}

      {/* Realistic mode-distinct transit pass */}
      <TransitTicket
        transport={transport}
        options={destination.transportOptions}
        originName={trip.origin}
        destName={destination.name}
        travellers={trip.travellers}
        activeTargetId={activeTargetId}
        highlightChanged={changedSet.has('transport')}
        savesNight={savesNight}
        onSelectMode={onSelectTransport}
      />

      {/* Stay strip */}
      <div
        className={`flex flex-wrap items-center justify-between gap-4 rounded-[var(--radius-lg)] border bg-[var(--color-paper-raised)] p-4 ${
          changedSet.has('stay') ? 'border-[var(--color-accent)]' : 'border-[var(--color-border)]'
        }`}
      >
        <div className="flex items-start gap-3">
          <span className="mt-0.5 inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-[var(--radius-md)] bg-[var(--color-forest-soft)] text-[var(--color-forest-text)]">
            <Home className="h-4 w-4" aria-hidden="true" />
          </span>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-[0.9375rem] font-medium text-[var(--color-ink)]">{stay.name}</p>
              <span className="text-[0.75rem] text-[var(--color-ink-secondary)]">{stay.area}</span>
              <span
                className={`rounded-[var(--radius-full)] px-2 py-0.5 font-eyebrow text-[0.56rem] ${
                  isConfirmed
                    ? 'bg-[var(--color-forest-soft)] text-[var(--color-forest-text)]'
                    : 'bg-[var(--color-surface)] text-[var(--color-muted)]'
                }`}
              >
                {isConfirmed ? 'Sample approved' : 'Suggested'}
              </span>
            </div>
            <p className="text-[0.8125rem] text-[var(--color-ink-secondary)]">{stay.summary}</p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {destination.stayOptions.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => onSelectStay(opt.style)}
                  className={`h-7 rounded-[var(--radius-sm)] border px-2.5 text-[0.75rem] ${
                    opt.style === stay.style
                      ? 'border-[var(--color-forest)] bg-[var(--color-forest-soft)] text-[var(--color-forest-text)] font-medium'
                      : 'border-[var(--color-border)] text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]'
                  }`}
                >
                  {opt.style} ({formatINR(opt.costPerPersonPerNight)}/n)
                </button>
              ))}
            </div>
          </div>
        </div>
        <div className="text-right">
          <p className="font-meta text-[0.9375rem] font-medium text-[var(--color-ink)]">
            {formatINR(stay.costPerPersonPerNight * nights)}
          </p>
          <p className="text-[0.75rem] text-[var(--color-ink-secondary)]">
            {nights} {nights === 1 ? 'night' : 'nights'} / person
          </p>
          {savesNight && (
            <p className="mt-0.5 text-[0.7rem] font-medium text-[var(--color-forest-text)]">
              Overnight bus saves 1 hotel night
            </p>
          )}
        </div>
      </div>

      {unscheduled.length > 0 && (
        <p className="rounded-md bg-[var(--color-surface)] p-3 text-sm" role="status">
          Still in the budget, outside available hours · {unscheduled.map(e => e.title).join(', ')}. Add a day or remove a stop.
        </p>
      )}
      {/* Day-by-day timeline */}
      <div className="space-y-5">
        {days.map((day) => {
          const dayStops = stops.filter((s) => s.day === day);
          return (
            <div key={day} className="space-y-2.5">
              <div className="flex items-center justify-between border-b border-[var(--color-border)] pb-1.5">
                <h3 className="font-eyebrow text-[var(--color-ink)]">
                  Day {String(day).padStart(2, '0')}
                </h3>
                <span className="font-meta text-[0.72rem] text-[var(--color-muted)]">
                  {dayStops.length} {dayStops.length === 1 ? 'stop' : 'stops'}
                </span>
              </div>

              <div className="relative pl-5 space-y-2.5 before:absolute before:left-[7px] before:top-2 before:bottom-2 before:w-px before:bg-[var(--color-border-strong)]">
                {!dayStops.length && <p className="text-sm text-[var(--color-muted)]">Free day</p>}
                {dayStops.map((stop, idx) => {
                  const isHighlighted = activeTargetId === stop.experienceId || activeTargetId === stop.id;
                  const isChanged = Boolean(stop.changedTag) || (stop.experienceId && changedSet.has(stop.experienceId));
                  return (
                    <motion.div
                      key={stop.id}
                      layout
                      onMouseEnter={() => onHoverStop(stop.experienceId ?? stop.id)}
                      onMouseLeave={() => onHoverStop(null)}
                      className={`relative rounded-[var(--radius-md)] border px-3.5 py-3 transition-colors ${
                        isChanged
                          ? 'border-[var(--color-accent)] bg-[var(--color-accent-soft)]/55'
                          : isHighlighted
                            ? 'border-[var(--color-ink)] bg-[var(--color-paper-raised)]'
                            : 'border-[var(--color-border)] bg-[var(--color-paper-raised)]'
                      }`}
                    >
                      <span
                        className={`absolute -left-[18px] top-4 h-2.5 w-2.5 rounded-full border-2 border-[var(--color-canvas)] ${
                          stop.category === 'transit'
                            ? 'bg-[var(--color-accent)]'
                            : stop.category === 'stay'
                              ? 'bg-[var(--color-forest)]'
                              : 'bg-[var(--color-ink)]'
                        }`}
                        aria-hidden="true"
                      />

                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-meta text-[0.75rem] font-medium text-[var(--color-ink-secondary)]">
                              {stop.time}
                            </span>
                            <span className="text-[0.875rem] font-medium text-[var(--color-ink)]">
                              {stop.title}
                            </span>
                            {(stop.category === 'transit' || stop.category === 'stay') ? (
                              <span
                                className={`rounded-[var(--radius-full)] px-1.5 py-0.5 font-eyebrow text-[0.55rem] ${
                                  isConfirmed
                                    ? 'bg-[var(--color-forest-soft)] text-[var(--color-forest-text)]'
                                    : 'bg-[var(--color-surface)] text-[var(--color-muted)]'
                                }`}
                              >
                                {isConfirmed ? 'Sample approved' : 'Suggested'}
                              </span>
                            ) : (
                              <span className="rounded-[var(--radius-full)] bg-[var(--color-surface)] px-1.5 py-0.5 font-eyebrow text-[0.55rem] text-[var(--color-muted)]">
                                {stop.confidence === 'verified' ? 'Verified' : 'Planned'}
                              </span>
                            )}
                            {stop.changedTag && (
                              <span className="rounded-[var(--radius-sm)] bg-[var(--color-accent)] px-1.5 py-0.5 text-[0.6875rem] font-medium text-[var(--color-accent-ink)]">
                                {stop.changedTag}
                              </span>
                            )}
                          </div>
                          <p className="mt-1 text-[0.8125rem] text-[var(--color-ink-secondary)] leading-snug">
                            {stop.note}
                          </p>
                          <div className="mt-1.5 flex flex-wrap items-center gap-3 font-meta text-[0.7rem] text-[var(--color-muted)]">
                            <span>{stop.duration}</span>
                            <span>{stop.costPerPerson > 0 ? `${formatINR(stop.costPerPerson)} est.` : 'Free'}</span>
                            <span>{stop.area}</span>
                          </div>
                        </div>

                        {stop.category !== 'transit' && stop.category !== 'stay' && (
                          <div className="flex shrink-0 items-center gap-0.5">
                            <button
                              type="button"
                              onClick={() => onMoveStop(stop.id, 'up')}
                              disabled={idx === 0 && day === days[0]}
                              aria-label={`Move ${stop.title} earlier`}
                              className="inline-flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] text-[var(--color-ink-secondary)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)] disabled:opacity-30"
                            >
                              <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
                            </button>
                            <button
                              type="button"
                              onClick={() => onMoveStop(stop.id, 'down')}
                              aria-label={`Move ${stop.title} later`}
                              className="inline-flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] text-[var(--color-ink-secondary)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]"
                            >
                              <ArrowDown className="h-3.5 w-3.5" aria-hidden="true" />
                            </button>
                            <button
                              type="button"
                              onClick={() => onRemoveStop(stop.id)}
                              aria-label={`Remove ${stop.title}`}
                              className="inline-flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] text-[var(--color-ink-secondary)] hover:bg-[var(--color-danger-soft)] hover:text-[var(--color-danger-text)]"
                            >
                              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                            </button>
                          </div>
                        )}
                      </div>
                    </motion.div>
                  );
                })}
              </div>
            </div>
          );
        })}

        <button
          type="button"
          onClick={onOpenAddExperience}
          className="inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-[var(--radius-md)] border border-dashed border-[var(--color-border-strong)] px-3.5 text-[0.8125rem] text-[var(--color-ink-secondary)] hover:border-[var(--color-ink)] hover:text-[var(--color-ink)]"
        >
          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
          Add experiences
        </button>
      </div>

      {/* Live Estimated Budget Ledger */}
      <div className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)]/75 p-4 space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-[0.9375rem] font-semibold text-[var(--color-ink)]">
                Estimated expenditure
              </h3>
              {pricingProvenance && (
                <PriceSourceBadge provenance={pricingProvenance} showFreshness={false} compact />
              )}
            </div>
            <p className="text-[0.75rem] text-[var(--color-ink-secondary)]">
              {pricingProvenance?.source ?? 'Verify live fares before booking.'}
            </p>
          </div>
          <div className="text-right">
            <p
              className={`font-meta text-[1.25rem] font-medium ${
                budget.isOverBudget ? 'text-[var(--color-danger-text)]' : 'text-[var(--color-ink)]'
              }`}
            >
              {formatINR(budget.totalPerPerson)}
              <span className="text-[0.75rem] font-normal text-[var(--color-ink-secondary)]"> /person</span>
            </p>
            <p className="font-meta text-[0.75rem] text-[var(--color-ink-secondary)]">
              {formatINR(budget.groupTotal)} total ({trip.travellers})
            </p>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-x-6 gap-y-2 border-t border-[var(--color-border)] pt-3 text-[0.8125rem] sm:grid-cols-3">
          <div className="flex justify-between gap-2">
            <span className="text-[var(--color-ink-secondary)]">Transit</span>
            <span className="font-meta">{formatINR(budget.transportPerPerson)}</span>
          </div>
          <div className="flex justify-between gap-2">
            <span className="text-[var(--color-ink-secondary)]">Stay ({nights}n)</span>
            <span className="font-meta">{formatINR(budget.stayPerPerson)}</span>
          </div>
          <div className="flex justify-between gap-2">
            <span className="text-[var(--color-ink-secondary)]">Activities</span>
            <span className="font-meta">{formatINR(budget.activitiesPerPerson)}</span>
          </div>
          <div className="flex justify-between gap-2">
            <span className="text-[var(--color-ink-secondary)]">Local food</span>
            <span className="font-meta">{formatINR(budget.foodEstimatePerPerson)}</span>
          </div>
          <div className="flex justify-between gap-2">
            <span className="text-[var(--color-ink-secondary)]">Buffer</span>
            <span className="font-meta">{formatINR(budget.bufferPerPerson)}</span>
          </div>
          <div className="flex justify-between gap-2 font-medium">
            <span className={budget.isOverBudget ? 'text-[var(--color-danger-text)]' : 'text-[var(--color-forest-text)]'}>
              {budget.isOverBudget ? 'Over by' : 'Headroom'}
            </span>
            <span className={`font-meta ${budget.isOverBudget ? 'text-[var(--color-danger-text)]' : 'text-[var(--color-forest-text)]'}`}>
              {formatINR(Math.abs(budget.deltaFromTarget))}
            </span>
          </div>
        </div>
      </div>

      {/* Local context notes */}
      <div className="grid gap-3 text-[0.8125rem] text-[var(--color-ink-secondary)] sm:grid-cols-2 border-t border-[var(--color-border)] pt-4">
        <p>
          <strong className="font-medium text-[var(--color-ink)]">Dietary: </strong>
          {destination.dietaryNote}
        </p>
        <p>
          <strong className="font-medium text-[var(--color-ink)]">Access: </strong>
          {destination.accessibilityNote}
        </p>
      </div>
    </div>
  );
}
