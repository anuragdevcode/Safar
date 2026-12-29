import { useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import {
  Users,
  Calendar,
  Wallet,
  MapPin,
  SlidersHorizontal,
  Minus,
  Plus,
  Undo2,
  AlertTriangle,
} from 'lucide-react';
import { DESTINATION_LIST } from '../data/destinations';
import type { LanguageCode } from '../constants/languages';
import { getStrings } from '../constants/i18n';
import type {
  BudgetBreakdown,
  BudgetConflict,
  DestinationProfile,
  ExperienceCategory,
  TransportMode,
  TripState,
} from '../types/trip';
import { formatINR } from '../services/budget';

interface ContextualControlsProps {
  trip: TripState;
  budget: BudgetBreakdown;
  conflict: BudgetConflict | null;
  canUndo: boolean;
  language?: LanguageCode;
  destinationsById?: Record<string, DestinationProfile>;
  onUpdate: (patch: Partial<TripState>, label: string) => void;
  onApplyConflictAlternative: (alt: BudgetConflict['alternatives'][number]) => void;
  onUndo: () => void;
  onToggleInterest: (cat: ExperienceCategory) => void;
  onChangeDestination: (destId: string) => void;
}

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const INTERESTS: { id: ExperienceCategory; label: string }[] = [
  { id: 'trek', label: 'Trekking' },
  { id: 'food', label: 'Local food' },
  { id: 'adventure', label: 'Adventure' },
  { id: 'culture', label: 'Culture' },
  { id: 'calm', label: 'Quiet spots' },
];
const TRANSPORT_LABELS: { id: TransportMode; label: string }[] = [
  { id: 'bus', label: 'Bus' },
  { id: 'train', label: 'Train' },
  { id: 'cab', label: 'Cab' },
  { id: 'flight', label: 'Flight' },
];

export function ContextualControls({
  trip,
  budget,
  conflict,
  canUndo,
  language = 'en-IN',
  destinationsById,
  onUpdate,
  onApplyConflictAlternative,
  onUndo,
  onToggleInterest,
  onChangeDestination,
}: ContextualControlsProps) {
  const t = getStrings(language);
  const [openPopover, setOpenPopover] = useState<'route' | 'travellers' | 'date' | 'budget' | 'prefs' | null>(null);
  const destinationList = destinationsById
    ? Object.values(destinationsById)
    : DESTINATION_LIST;
  const currentDest =
    (trip.destinationId
      ? (destinationsById?.[trip.destinationId] ?? destinationList.find((d) => d.id === trip.destinationId))
      : null) ?? null;
  const maxSlider = Math.max(
    18000,
    Math.ceil(Math.max(trip.budgetPerPerson, budget.totalPerPerson, currentDest?.typicalWeekendBudget ?? 0) * 1.6 / 1000) * 1000
  );
  const durationPresets = Array.from(new Set([2, 3, 5, 7, trip.days])).sort((a, b) => a - b).slice(0, 5);

  const toggle = (key: typeof openPopover) => {
    setOpenPopover((prev) => (prev === key ? null : key));
  };

  return (
    <div className="relative z-30 min-w-0 max-w-full space-y-2.5">
      {/* Compact inline trip context bar — only shows confirmed & relevant fields */}
      <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => toggle('route')}
          className={`inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border px-3 text-[0.8125rem] transition-colors ${
            openPopover === 'route'
              ? 'border-[var(--color-ink)] bg-[var(--color-ink)] text-[var(--color-canvas)]'
              : 'border-[var(--color-border)] bg-[var(--color-paper-raised)] text-[var(--color-ink)] hover:border-[var(--color-border-strong)]'
          }`}
        >
          <MapPin className="h-3.5 w-3.5 opacity-75" aria-hidden="true" />
          <span className="font-medium">
            {trip.origin} → {currentDest ? currentDest.name : t.anywhere}
          </span>
        </button>

        <button
          type="button"
          onClick={() => toggle('travellers')}
          className={`inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border px-3 text-[0.8125rem] transition-colors ${
            openPopover === 'travellers'
              ? 'border-[var(--color-ink)] bg-[var(--color-ink)] text-[var(--color-canvas)]'
              : 'border-[var(--color-border)] bg-[var(--color-paper-raised)] text-[var(--color-ink)] hover:border-[var(--color-border-strong)]'
          }`}
        >
          <Users className="h-3.5 w-3.5 opacity-75" aria-hidden="true" />
          <span className="tabular-nums">
            {trip.travellers} {trip.travellers === 1 ? t.traveller : t.travellers}
          </span>
        </button>

        <button
          type="button"
          onClick={() => toggle('date')}
          className={`inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border px-3 text-[0.8125rem] transition-colors ${
            openPopover === 'date'
              ? 'border-[var(--color-ink)] bg-[var(--color-ink)] text-[var(--color-canvas)]'
              : 'border-[var(--color-border)] bg-[var(--color-paper-raised)] text-[var(--color-ink)] hover:border-[var(--color-border-strong)]'
          }`}
        >
          <Calendar className="h-3.5 w-3.5 opacity-75" aria-hidden="true" />
          <span>
            {trip.startDate || trip.month}, {trip.days}d
          </span>
        </button>

        <button
          type="button"
          onClick={() => toggle('budget')}
          className={`inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border px-3 text-[0.8125rem] transition-colors ${
            budget.isOverBudget
              ? 'border-[var(--color-danger)] bg-[var(--color-danger-soft)] text-[var(--color-danger-text)]'
              : openPopover === 'budget'
                ? 'border-[var(--color-ink)] bg-[var(--color-ink)] text-[var(--color-canvas)]'
                : 'border-[var(--color-border)] bg-[var(--color-paper-raised)] text-[var(--color-ink)] hover:border-[var(--color-border-strong)]'
          }`}
        >
          <Wallet className="h-3.5 w-3.5 opacity-75" aria-hidden="true" />
          <span className="font-meta">{formatINR(trip.budgetPerPerson)}</span>
          <span className="opacity-70">{t.perPerson}</span>
        </button>

        <button
          type="button"
          onClick={() => toggle('prefs')}
          className={`inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border px-3 text-[0.8125rem] transition-colors ${
            openPopover === 'prefs'
              ? 'border-[var(--color-ink)] bg-[var(--color-ink)] text-[var(--color-canvas)]'
              : 'border-[var(--color-border)] bg-[var(--color-surface)] text-[var(--color-ink-secondary)] hover:border-[var(--color-border-strong)] hover:text-[var(--color-ink)]'
          }`}
        >
          <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{t.preferences}</span>
        </button>

        {canUndo && !trip.lastChange && (
          <button
            type="button"
            onClick={onUndo}
            className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-canvas)] px-2.5 text-[0.8125rem] text-[var(--color-ink-secondary)] transition-colors hover:border-[var(--color-ink)] hover:text-[var(--color-ink)]"
          >
            <Undo2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t.undo}</span>
          </button>
        )}
      </div>

      {/* Inline expandable control surface — disappears when closed */}
      <AnimatePresence mode="wait">
        {openPopover && (
          <motion.div
            key={openPopover}
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
            className="rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] p-4 shadow-[var(--shadow-subtle)]"
          >
            {openPopover === 'route' && (
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label className="block text-[0.75rem] text-[var(--color-ink-secondary)] mb-1.5">
                    Departing from
                  </label>
                  <input
                    type="text"
                    list="safar-origin-cities"
                    maxLength={100}
                    defaultValue={trip.origin}
                    key={trip.origin}
                    onBlur={(e) => {
                      const next = e.target.value.trim();
                      if (next && next !== trip.origin) {
                        onUpdate({ origin: next }, `Origin: ${next}`);
                      }
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        const next = e.currentTarget.value.trim();
                        if (next && next !== trip.origin) {
                          onUpdate({ origin: next }, `Origin: ${next}`);
                        }
                        e.currentTarget.blur();
                      }
                    }}
                    placeholder="Any city (e.g. Kochi, Delhi, London)"
                    className="h-9 w-full rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] px-2.5 text-[0.875rem] text-[var(--color-ink)]"
                  />
                  <datalist id="safar-origin-cities">
                    {['Delhi', 'Mumbai', 'Bengaluru', 'Hyderabad', 'Chennai', 'Kolkata', 'Kochi', 'Chandigarh', 'Jaipur', 'Pune', 'Ahmedabad', 'London', 'Singapore', 'Dubai'].map((city) => (
                      <option key={city} value={city} />
                    ))}
                  </datalist>
                </div>
                <div>
                  <label className="block text-[0.75rem] text-[var(--color-ink-secondary)] mb-1.5">
                    Destination
                  </label>
                  <select
                    value={trip.destinationId ?? ''}
                    onChange={(e) => {
                      if (e.target.value) onChangeDestination(e.target.value);
                    }}
                    className="h-9 w-full rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] px-2.5 text-[0.875rem] text-[var(--color-ink)]"
                  >
                    <option value="">Open to suggestions</option>
                    {destinationList.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.name}, {d.region}{d.country && d.country !== d.region ? ` (${d.country})` : ''}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            )}

            {openPopover === 'travellers' && (
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div>
                  <p className="text-[0.875rem] font-medium text-[var(--color-ink)]">Group size</p>
                  <p className="text-[0.75rem] text-[var(--color-ink-secondary)]">
                    Total group estimate: <span className="font-meta">{formatINR(budget.groupTotal)}</span>
                  </p>
                </div>
                <div className="inline-flex items-center gap-3 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-canvas)] p-1">
                  <button
                    type="button"
                    onClick={() =>
                      onUpdate({ travellers: Math.max(1, trip.travellers - 1) }, 'Updated group size')
                    }
                    aria-label="Decrease travellers"
                    className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] hover:bg-[var(--color-surface)]"
                  >
                    <Minus className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                  <span className="font-meta min-w-[2ch] text-center text-[0.9375rem] font-medium">
                    {trip.travellers}
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      onUpdate({ travellers: Math.min(12, trip.travellers + 1) }, 'Updated group size')
                    }
                    aria-label="Increase travellers"
                    className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] hover:bg-[var(--color-surface)]"
                  >
                    <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              </div>
            )}

            {openPopover === 'date' && (
              <div className="space-y-3">
                <div className="flex flex-wrap gap-1.5">
                  <label className="flex w-full items-center justify-between text-sm">
                    First day at destination
                    <input type="date" value={trip.startDate ?? ''} className="rounded-md border p-1"
                      onChange={e => {
                        const date = e.target.value;
                        onUpdate({ startDate: date || null, month: date ? MONTHS[Number(date.slice(5,7))-1] : trip.month }, 'Changed travel date');
                      }} />
                  </label>
                  {MONTHS.map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => onUpdate({ month: m, startDate: null }, `Month: ${m}`)}
                      className={`h-8 rounded-[var(--radius-sm)] border px-3 text-[0.8125rem] transition-colors ${
                        trip.month === m
                          ? 'border-[var(--color-ink)] bg-[var(--color-ink)] text-[var(--color-canvas)]'
                          : 'border-[var(--color-border)] bg-[var(--color-canvas)] text-[var(--color-ink)] hover:border-[var(--color-border-strong)]'
                      }`}
                    >
                      {m}
                    </button>
                  ))}
                </div>
                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--color-border)] pt-3">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[0.8125rem] text-[var(--color-ink-secondary)] mr-0.5">Duration</span>
                    <button
                      type="button"
                      onClick={() => onUpdate({ days: Math.max(1, trip.days - 1), customItinerary: null }, `${Math.max(1, trip.days - 1)} days`)}
                      aria-label="Decrease days"
                      className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] text-[var(--color-ink)] hover:border-[var(--color-border-strong)]"
                    >
                      <Minus className="h-3 w-3" aria-hidden="true" />
                    </button>
                    {durationPresets.map((d) => (
                      <button
                        key={d}
                        type="button"
                        onClick={() => onUpdate({ days: d, customItinerary: null }, `${d} days`)}
                        className={`h-8 rounded-[var(--radius-sm)] border px-2.5 text-[0.8125rem] font-meta ${
                          trip.days === d
                            ? 'border-[var(--color-forest)] bg-[var(--color-forest)] text-[var(--color-forest-ink)]'
                            : 'border-[var(--color-border)] bg-[var(--color-canvas)] text-[var(--color-ink)]'
                        }`}
                      >
                        {d}d
                      </button>
                    ))}
                    <button
                      type="button"
                      onClick={() => onUpdate({ days: Math.min(30, trip.days + 1), customItinerary: null }, `${Math.min(30, trip.days + 1)} days`)}
                      aria-label="Increase days"
                      className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] text-[var(--color-ink)] hover:border-[var(--color-border-strong)]"
                    >
                      <Plus className="h-3 w-3" aria-hidden="true" />
                    </button>
                  </div>
                  <select
                    value={trip.dateFlexibility}
                    onChange={(e) =>
                      onUpdate(
                        { dateFlexibility: e.target.value as TripState['dateFlexibility'] },
                        'Updated date flexibility'
                      )
                    }
                    className="h-8 rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] px-2 text-[0.8125rem]"
                  >
                    <option value="Fixed dates">Fixed dates</option>
                    <option value="Flexible ±2 days">Flexible ±2 days</option>
                    <option value="Any weekend">Any weekend</option>
                  </select>
                </div>
              </div>
            )}

            {openPopover === 'budget' && (
              <div className="space-y-3">
                <div className="flex items-baseline justify-between gap-4">
                  <label htmlFor="safar-budget-slider" className="text-[0.875rem] font-medium">
                    Target per person
                  </label>
                  <span className="font-meta text-[1.05rem] font-medium text-[var(--color-ink)]">
                    {formatINR(trip.budgetPerPerson)}
                  </span>
                </div>
                <input
                  id="safar-budget-slider"
                  type="range"
                  min={500}
                  max={maxSlider}
                  step={maxSlider > 50000 ? 1000 : 250}
                  value={trip.budgetPerPerson}
                  onChange={(e) =>
                    onUpdate({ budgetPerPerson: Number(e.target.value) }, 'Adjusted budget')
                  }
                  className="safar-range"
                />
                <div className="flex items-center justify-between text-[0.75rem] text-[var(--color-ink-secondary)]">
                  <span>Estimated now: <strong className="font-meta text-[var(--color-ink)]">{formatINR(budget.totalPerPerson)}</strong>/person</span>
                  <span className="font-meta">Group total {formatINR(budget.groupTotal)}</span>
                </div>
              </div>
            )}

            {openPopover === 'prefs' && (
              <div className="space-y-3.5">
                <div>
                  <p className="text-[0.75rem] text-[var(--color-ink-secondary)] mb-1.5">Interests</p>
                  <div className="flex flex-wrap gap-1.5">
                    {INTERESTS.map((item) => {
                      const active = trip.interests.includes(item.id);
                      return (
                        <button
                          key={item.id}
                          type="button"
                          onClick={() => onToggleInterest(item.id)}
                          className={`h-8 rounded-[var(--radius-sm)] border px-2.5 text-[0.8125rem] transition-colors ${
                            active
                              ? 'border-[var(--color-forest)] bg-[var(--color-forest-soft)] text-[var(--color-forest-text)] font-medium'
                              : 'border-[var(--color-border)] bg-[var(--color-canvas)] text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]'
                          }`}
                        >
                          {item.label}
                        </button>
                      );
                    })}
                  </div>
                </div>

                {currentDest && (
                  <div className="grid gap-3 border-t border-[var(--color-border)] pt-3 sm:grid-cols-2">
                    <div>
                      <p className="text-[0.75rem] text-[var(--color-ink-secondary)] mb-1.5">Transport preference</p>
                      <div className="flex flex-wrap gap-1.5">
                        {TRANSPORT_LABELS.filter((m) =>
                          currentDest.transportOptions.some((o) => o.mode === m.id)
                        ).map((m) => (
                          <button
                            key={m.id}
                            type="button"
                            onClick={() =>
                              onUpdate(
                                {
                                  transportMode: m.id,
                                  customItinerary: null,
                                  lastChange: {
                                    summary: `Switched transit to ${m.label}`,
                                    details: ['Recalculated estimated round-trip fare & timeline'],
                                    affectedIds: ['transport'],
                                    timestamp: Date.now(),
                                  },
                                },
                                `Transit: ${m.label}`
                              )
                            }
                            className={`h-8 rounded-[var(--radius-sm)] border px-2.5 text-[0.8125rem] ${
                              trip.transportMode === m.id
                                ? 'border-[var(--color-accent)] bg-[var(--color-accent)] text-[var(--color-accent-ink)] font-medium'
                                : 'border-[var(--color-border)] bg-[var(--color-canvas)] text-[var(--color-ink)]'
                            }`}
                          >
                            {m.label}
                          </button>
                        ))}
                      </div>
                    </div>
                    <div>
                      <label className="block text-[0.75rem] text-[var(--color-ink-secondary)] mb-1.5">
                        Dietary & access notes
                      </label>
                      <input
                        type="text"
                        maxLength={200}
                        value={trip.dietary}
                        onChange={(e) => onUpdate({ dietary: e.target.value }, 'Updated dietary note')}
                        placeholder="e.g. Vegetarian, step-free stay"
                        className="h-8 w-full rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] px-2.5 text-[0.8125rem]"
                      />
                    </div>
                  </div>
                )}
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>

      {/* Surgical Change Highlight + Undo bar (State 06) */}
      <AnimatePresence>
        {trip.lastChange && (
          <motion.div
            key={trip.lastChange.timestamp}
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.25 }}
            className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-md)] border border-[var(--color-accent)]/60 bg-[var(--color-accent-soft)] px-3.5 py-2 text-[0.8125rem]"
          >
            <div className="min-w-0 break-words">
              <span className="font-medium text-[var(--color-ink)]">{trip.lastChange.summary}</span>
              {trip.lastChange.details[0] && (
                <span className="ml-2 text-[var(--color-ink-secondary)]">
                  {trip.lastChange.details[0]}
                </span>
              )}
            </div>
            <div className="flex items-center gap-2">
              {canUndo && (
                <button
                  type="button"
                  onClick={onUndo}
                  className="inline-flex items-center gap-1 rounded-[var(--radius-sm)] bg-[var(--color-canvas)] px-2.5 py-1 text-[0.75rem] font-medium text-[var(--color-ink)] border border-[var(--color-border-strong)] hover:border-[var(--color-ink)]"
                >
                  <Undo2 className="h-3 w-3" aria-hidden="true" />
                  Undo
                </button>
              )}
              <button
                type="button"
                onClick={() => onUpdate({ lastChange: null }, 'Dismissed change notice')}
                className="text-[0.75rem] text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]"
              >
                Hide
              </button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Budget Conflict Resolver (alternative flow) */}
      <AnimatePresence>
        {conflict && (
          <motion.div
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            className="rounded-[var(--radius-md)] border border-[var(--color-danger)]/50 bg-[var(--color-danger-soft)] p-3.5"
          >
            <div className="flex items-start gap-2.5">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[var(--color-danger-text)]" aria-hidden="true" />
              <div className="min-w-0 flex-1 space-y-2.5">
                <div>
                  <p className="text-[0.875rem] font-medium text-[var(--color-ink)]">
                    Budget trade-off needed ({formatINR(conflict.shortfallPerPerson)}/person over)
                  </p>
                  <p className="text-[0.8125rem] text-[var(--color-ink-secondary)]">{conflict.reason}</p>
                </div>
                <div className="grid gap-2 sm:grid-cols-3">
                  {conflict.alternatives.map((alt) => (
                    <button
                      key={alt.id}
                      type="button"
                      onClick={() => onApplyConflictAlternative(alt)}
                      className="rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-3 py-2 text-left transition-colors hover:border-[var(--color-ink)]"
                    >
                      <p className="text-[0.8125rem] font-medium text-[var(--color-ink)]">{alt.label}</p>
                      <p className="mt-0.5 text-[0.75rem] text-[var(--color-ink-secondary)]">
                        {alt.savingsPerPerson > 0
                          ? `Saves ${formatINR(alt.savingsPerPerson)}/person est.`
                          : alt.detail}
                      </p>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
