import { AnimatePresence, motion } from 'motion/react';
import { Minus, Plus, Route as RouteIcon, ShieldCheck, Sparkles, Utensils, Sun } from 'lucide-react';
import type { BudgetBreakdown, DestinationProfile, Provenance, TripState, WeatherProfile } from '../types/trip';
import { TravellerFigure, WeatherGlyph } from './DimensionalIcons';
import { PriceSourceBadge } from './PriceSourceBadge';
import { formatINR } from '../services/budget';

interface LiveJourneyBoardProps {
  trip: TripState;
  destination: DestinationProfile;
  weather: WeatherProfile | null;
  budget: BudgetBreakdown;
  pricingProvenance?: Provenance;
  savesNight?: boolean;
  nights?: number;
  onChangeTravellers: (count: number) => void;
  onOpenBudgetControl: () => void;
}

const TONES: ('ink' | 'forest' | 'accent' | 'sand')[] = ['ink', 'forest', 'accent', 'sand'];

/**
 * Dynamic visual storyboard built live during conversation:
 * As the traveller speaks ("4 friends", "from Delhi in February", "₹5,000 each"),
 * tangible visual objects — crew silhouettes, route arc, weather tile, and
 * live budget split — materialize gracefully on the canvas.
 */
export function LiveJourneyBoard({
  trip,
  destination,
  weather,
  budget,
  pricingProvenance,
  savesNight = false,
  nights,
  onChangeTravellers,
  onOpenBudgetControl,
}: LiveJourneyBoardProps) {
  const showCrew = trip.phase !== 'conversation' || trip.travellers !== 2;
  const maxShown = Math.min(trip.travellers, 6);
  const extraCount = trip.travellers - maxShown;
  const distanceKm =
    destination.distanceFromOriginKm ??
    (/^(new )?delhi$/i.test(trip.origin.trim()) ? destination.distanceFromDelhiKm : undefined);

  const total = Math.max(budget.totalPerPerson, 1);
  const segments = [
    { label: 'Transit', value: budget.transportPerPerson, color: 'var(--color-ink)' },
    { label: 'Stay', value: budget.stayPerPerson, color: 'var(--color-forest)' },
    { label: 'Activities', value: budget.activitiesPerPerson, color: 'var(--color-accent)' },
    { label: 'Food', value: budget.foodEstimatePerPerson, color: 'var(--color-muted)' },
  ];

  return (
    <div className="min-w-0 max-w-full space-y-3">
      {/* Dynamic Visual Facts Strip */}
      <div className="grid min-w-0 max-w-full gap-3 sm:grid-cols-3">
        {/* 1. Dynamic Traveller Crew Symbol Builder */}
        <motion.div
          layout
          initial={{ opacity: 0, y: 10, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
          className="flex min-w-0 flex-col justify-between rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] p-3.5"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-[0.75rem] font-medium text-[var(--color-ink-secondary)]">
              {showCrew ? 'Your group' : 'Who is going?'}
            </span>
            <div className="inline-flex items-center gap-0.5 rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-surface)]/70 p-0.5">
              <button
                type="button"
                onClick={() => onChangeTravellers(Math.max(1, trip.travellers - 1))}
                aria-label="Remove one traveller"
                className="inline-flex h-6 w-6 items-center justify-center rounded-[4px] text-[var(--color-ink-secondary)] hover:bg-[var(--color-canvas)] hover:text-[var(--color-ink)]"
              >
                <Minus className="h-3 w-3" aria-hidden="true" />
              </button>
              <span className="font-meta min-w-[2ch] text-center text-[0.75rem] font-semibold text-[var(--color-ink)]">
                {trip.travellers}
              </span>
              <button
                type="button"
                onClick={() => onChangeTravellers(Math.min(12, trip.travellers + 1))}
                aria-label="Add one traveller"
                className="inline-flex h-6 w-6 items-center justify-center rounded-[4px] text-[var(--color-ink-secondary)] hover:bg-[var(--color-canvas)] hover:text-[var(--color-ink)]"
              >
                <Plus className="h-3 w-3" aria-hidden="true" />
              </button>
            </div>
          </div>

          <div className="mt-2.5 flex items-end gap-0.5 min-h-[42px] overflow-hidden">
            <AnimatePresence initial={false}>
              {Array.from({ length: maxShown }, (_, idx) => (
                <motion.div
                  key={`person-${idx}`}
                  initial={{ opacity: 0, y: 12, scale: 0.7 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: 8, scale: 0.7 }}
                  transition={{
                    type: 'spring',
                    stiffness: 320,
                    damping: 22,
                    delay: idx * 0.04,
                  }}
                  style={{ marginLeft: idx > 0 ? '-6px' : '0' }}
                >
                  <TravellerFigure index={idx} tone={TONES[idx % TONES.length]} />
                </motion.div>
              ))}
            </AnimatePresence>
            {extraCount > 0 && (
              <span className="ml-1.5 mb-2 inline-flex h-6 items-center rounded-full bg-[var(--color-surface)] px-2 font-meta text-[0.7rem] font-medium text-[var(--color-ink)]">
                +{extraCount}
              </span>
            )}
          </div>

          <p className="mt-1.5 text-[0.72rem] text-[var(--color-ink-secondary)]">
            {trip.travellers === 1
              ? 'Solo journey'
              : `Split across ${trip.travellers} people`}
          </p>
        </motion.div>

        {/* 2. Route & Season Weather Tile */}
        <motion.div
          layout
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.34, delay: 0.05, ease: [0.22, 1, 0.36, 1] }}
          className="flex flex-col justify-between rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] p-3.5"
        >
          <div className="flex items-start justify-between gap-2">
            <div>
              <span className="text-[0.75rem] font-medium text-[var(--color-ink-secondary)]">
                {weather?.monthLabel || trip.month}
              </span>
              <p className="mt-1 font-meta text-[1.25rem] font-semibold leading-none text-[var(--color-ink)]">
                {weather ? `${weather.tempLow}° to ${weather.tempHigh}°` : 'Mild'}
              </p>
            </div>
            <WeatherGlyph cool={weather ? weather.tempHigh < 22 : true} />
          </div>

          <div className="mt-2.5 flex items-center gap-1.5 text-[0.75rem] text-[var(--color-ink-secondary)]">
            <RouteIcon className="h-3.5 w-3.5 shrink-0 text-[var(--color-accent)]" aria-hidden="true" />
            <span className="truncate font-meta">
              {trip.origin} to {destination.name}
              {distanceKm !== undefined ? ` (${Math.round(distanceKm)} km)` : ''}
            </span>
          </div>
          <p className="mt-1 text-[0.72rem] text-[var(--color-ink-secondary)] leading-snug">
            {weather?.crowdNote ?? 'Comfortable travel season.'}
          </p>
        </motion.div>

        {/* 3. Live Morphing Budget Split Tile */}
        <motion.button
          layout
          type="button"
          onClick={onOpenBudgetControl}
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.38, delay: 0.1, ease: [0.22, 1, 0.36, 1] }}
          className="flex flex-col justify-between rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] p-3.5 text-left transition-colors hover:border-[var(--color-border-strong)]"
        >
          <div className="flex w-full items-baseline justify-between gap-2">
            <span className="text-[0.75rem] font-medium text-[var(--color-ink-secondary)]">
              Est. / person
            </span>
            <span
              className={`font-meta text-[0.7rem] font-medium ${
                budget.isOverBudget ? 'text-[var(--color-danger-text)]' : 'text-[var(--color-forest-text)]'
              }`}
            >
              {budget.isOverBudget
                ? `${formatINR(Math.abs(budget.deltaFromTarget))} over`
                : `${formatINR(budget.deltaFromTarget)} left`}
            </span>
          </div>

          <div className="my-2">
            <p className="font-meta text-[1.35rem] font-semibold leading-none text-[var(--color-ink)]">
              {formatINR(budget.totalPerPerson)}
              <span className="ml-1 text-[0.72rem] font-normal text-[var(--color-muted)]">
                / {formatINR(trip.budgetPerPerson)}
              </span>
            </p>
            <div className="mt-2.5 flex h-2 w-full overflow-hidden rounded-full bg-[var(--color-surface)]">
              {segments.map((seg) => (
                <motion.div
                  key={seg.label}
                  layout
                  style={{
                    width: `${Math.min(100, (seg.value / total) * 100)}%`,
                    backgroundColor: seg.color,
                  }}
                  transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
                />
              ))}
            </div>
          </div>

          <div className="flex w-full items-center justify-between gap-2">
            <p className="font-meta text-[0.72rem] text-[var(--color-ink-secondary)]">
              Group total: {formatINR(budget.groupTotal)}
            </p>
            {pricingProvenance && (
              <PriceSourceBadge
                provenance={pricingProvenance}
                showProvider={false}
                showFreshness={false}
                compact
              />
            )}
          </div>
        </motion.button>
      </div>

      {/* Glanceable high-signal travel essentials strip */}
      <div className="flex flex-wrap items-center gap-2 text-[0.75rem]">
        {savesNight && (
          <span className="inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-[var(--color-accent)]/70 bg-[var(--color-accent-soft)] px-2.5 py-1 font-medium text-[var(--color-ink)]">
            <Sparkles className="h-3.5 w-3.5 shrink-0 text-[var(--color-accent-text)]" aria-hidden="true" />
            <span>
              Overnight bus saves 1 hotel night
              {nights !== undefined ? ` (${nights} ${nights === 1 ? 'night' : 'nights'} budgeted)` : ''}
            </span>
          </span>
        )}
        <span className="inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-surface)]/70 px-2.5 py-1 text-[var(--color-ink-secondary)]">
          <Sun className="h-3.5 w-3.5 text-[var(--color-accent)]" aria-hidden="true" />
          <span>{destination.bestMonths.join(' · ')}</span>
        </span>
        <span className="inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-surface)]/70 px-2.5 py-1 text-[var(--color-ink-secondary)]">
          <Utensils className="h-3.5 w-3.5 text-[var(--color-forest-text)]" aria-hidden="true" />
          <span>{trip.dietary === 'No restriction' ? destination.localFoodNote : destination.dietaryNote}</span>
        </span>
        <span className="inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-surface)]/70 px-2.5 py-1 text-[var(--color-ink-secondary)]">
          <ShieldCheck className="h-3.5 w-3.5 text-[var(--color-ink)]" aria-hidden="true" />
          <span>{destination.accessibilityNote}</span>
        </span>
      </div>
    </div>
  );
}
