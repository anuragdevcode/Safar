import { useEffect, useRef, useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import {
  Bookmark,
  Check,
  ExternalLink,
  GitCompare,
  Plus,
  X,
  Clock,
  Mountain,
} from 'lucide-react';
import type { ExperienceCategory, ExperienceItem } from '../types/trip';
import { DEFAULT_DESTINATION_IMAGE, PriceSourceBadge, SafeImage } from './PriceSourceBadge';

interface ExperienceCardsProps {
  experiences: ExperienceItem[];
  fallbackImage?: string;
  selectedIds: string[];
  savedIds: string[];
  dismissedIds: string[];
  compareIds: string[];
  changedIds: string[];
  activeTargetId: string | null;
  onToggleSelect: (id: string) => void;
  onToggleSave: (id: string) => void;
  onDismiss: (id: string) => void;
  onRestoreDismissed: () => void;
  onToggleCompare: (id: string) => void;
  onHover: (id: string | null, e?: React.MouseEvent) => void;
  onClearCompare: () => void;
}

const CAT_LABELS: Record<ExperienceCategory | 'all', string> = {
  all: 'All picks',
  trek: 'Trekking',
  food: 'Local food',
  adventure: 'Adventure',
  culture: 'Culture',
  calm: 'Quiet spots',
};

export function ExperienceCards({
  experiences,
  fallbackImage,
  selectedIds,
  savedIds,
  dismissedIds,
  compareIds,
  changedIds,
  activeTargetId,
  onToggleSelect,
  onToggleSave,
  onDismiss,
  onRestoreDismissed,
  onToggleCompare,
  onHover,
  onClearCompare,
}: ExperienceCardsProps) {
  const [filter, setFilter] = useState<ExperienceCategory | 'all'>('all');
  const [showCompare, setShowCompare] = useState(false);
  const cardRefs = useRef<Record<string, HTMLElement | null>>({});
  const destinationScope = experiences[0]?.destinationId ?? '';

  useEffect(() => {
    setFilter('all');
    setShowCompare(false);
  }, [destinationScope]);

  useEffect(() => {
    if (activeTargetId && cardRefs.current[activeTargetId]) {
      cardRefs.current[activeTargetId]?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }, [activeTargetId]);

  const availableCats = Array.from(new Set(experiences.map((e) => e.category)));
  const visible = experiences.filter((e) => {
    if (dismissedIds.includes(e.id)) return false;
    if (filter !== 'all' && e.category !== filter) return false;
    return true;
  });

  const comparedItems = experiences.filter((e) => compareIds.includes(e.id));
  const defaultFallback =
    (fallbackImage && fallbackImage.trim()) || DEFAULT_DESTINATION_IMAGE;

  return (
    <div className="w-full min-w-0 max-w-full space-y-4 overflow-x-clip">
      {/* Subtle inline filter row */}
      <div className="flex min-w-0 max-w-full flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => setFilter('all')}
            className={`h-8 rounded-[var(--radius-sm)] border px-2.5 text-[0.8125rem] transition-colors ${
              filter === 'all'
                ? 'border-[var(--color-ink)] bg-[var(--color-ink)] text-[var(--color-canvas)] font-medium'
                : 'border-[var(--color-border)] bg-[var(--color-canvas)] text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]'
            }`}
          >
            {CAT_LABELS.all}
          </button>
          {availableCats.map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setFilter(cat)}
              className={`h-8 rounded-[var(--radius-sm)] border px-2.5 text-[0.8125rem] transition-colors ${
                filter === cat
                  ? 'border-[var(--color-ink)] bg-[var(--color-ink)] text-[var(--color-canvas)] font-medium'
                  : 'border-[var(--color-border)] bg-[var(--color-canvas)] text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]'
              }`}
            >
              {CAT_LABELS[cat]}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          {dismissedIds.length > 0 && (
            <button
              type="button"
              onClick={onRestoreDismissed}
              className="text-[0.75rem] text-[var(--color-ink-secondary)] underline underline-offset-2 hover:text-[var(--color-ink)]"
            >
              Restore {dismissedIds.length} hidden
            </button>
          )}
          {compareIds.length >= 2 && (
            <button
              type="button"
              onClick={() => setShowCompare((v) => !v)}
              className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-sm)] border border-[var(--color-forest)] bg-[var(--color-forest-soft)] px-2.5 text-[0.8125rem] font-medium text-[var(--color-forest-text)]"
            >
              <GitCompare className="h-3.5 w-3.5" aria-hidden="true" />
              Compare ({compareIds.length})
            </button>
          )}
        </div>
      </div>

      {/* Inline comparison view */}
      <AnimatePresence>
        {showCompare && comparedItems.length >= 2 && (
          <motion.div
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            className="w-full min-w-0 max-w-full overflow-x-auto rounded-[var(--radius-lg)] border border-[var(--color-forest)]/40 bg-[var(--color-paper-raised)] p-4"
          >
            <div className="mb-3 flex items-center justify-between">
              <h4 className="text-[0.875rem] font-semibold text-[var(--color-ink)]">
                Comparing experiences
              </h4>
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => {
                    onClearCompare();
                    setShowCompare(false);
                  }}
                  className="text-[0.75rem] text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]"
                >
                  Clear
                </button>
                <button
                  type="button"
                  onClick={() => setShowCompare(false)}
                  aria-label="Close comparison"
                  className="text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </div>
            <table className="w-full min-w-[440px] border-collapse text-left text-[0.8125rem]">
              <thead>
                <tr className="border-b border-[var(--color-border)] text-[var(--color-ink-secondary)]">
                  <th className="py-2 pr-4 font-medium">Option</th>
                  <th className="py-2 pr-4 font-medium">Cost</th>
                  <th className="py-2 pr-4 font-medium">Duration</th>
                  <th className="py-2 pr-4 font-medium">Effort</th>
                  <th className="py-2 font-medium">Best time</th>
                </tr>
              </thead>
              <tbody>
                {comparedItems.map((item) => (
                  <tr key={item.id} className="border-b border-[var(--color-border)]/60 last:border-b-0">
                    <td className="py-2.5 pr-4 font-medium text-[var(--color-ink)]">{item.title}</td>
                    <td className="py-2.5 pr-4 font-meta">{item.costLabel}</td>
                    <td className="py-2.5 pr-4 font-meta">{item.duration}</td>
                    <td className="py-2.5 pr-4">{item.effort}</td>
                    <td className="py-2.5 font-meta">{item.bestTime}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Empty filter state */}
      {visible.length === 0 ? (
        <div className="rounded-[var(--radius-lg)] border border-dashed border-[var(--color-border-strong)] p-8 text-center">
          <p className="text-[0.875rem] text-[var(--color-ink-secondary)]">
            No visible experiences in this category right now.
          </p>
          <button
            type="button"
            onClick={() => {
              setFilter('all');
              onRestoreDismissed();
            }}
            className="mt-3 text-[0.8125rem] font-medium text-[var(--color-accent-text)] underline underline-offset-2"
          >
            Show all recommendations
          </button>
        </div>
      ) : (
        <div className="flex w-full min-w-0 max-w-full gap-3 overflow-x-auto pb-2 safar-snap-row safar-scroll sm:grid sm:grid-cols-2 sm:gap-4 sm:overflow-visible sm:pb-0">
          {visible.map((exp, idx) => {
            const selected = selectedIds.includes(exp.id);
            const saved = savedIds.includes(exp.id);
            const comparing = compareIds.includes(exp.id);
            const changed = changedIds.includes(exp.id);
            const highlighted = activeTargetId === exp.id;
            const cardImage = (exp.image && exp.image.trim()) || defaultFallback;

            return (
              <motion.article
                key={exp.id}
                ref={(el) => { cardRefs.current[exp.id] = el; }}
                layout
                onMouseEnter={(e) => onHover(exp.id, e)}
                onMouseLeave={() => onHover(null)}
                className={`safar-snap-card flex min-w-0 w-[calc(100%-24px)] max-w-[330px] shrink-0 flex-col overflow-hidden rounded-[var(--radius-lg)] border bg-[var(--color-paper-raised)] transition-colors sm:w-auto sm:max-w-none ${
                  changed
                    ? 'border-[var(--color-accent)]'
                    : highlighted
                      ? 'border-[var(--color-accent)] ring-2 ring-[var(--color-accent)]/30'
                      : selected
                        ? 'border-[var(--color-forest)]/70'
                        : 'border-[var(--color-border)]'
                }`}
              >
                <div className="relative aspect-[16/10] w-full overflow-hidden bg-[var(--color-surface)]">
                  <SafeImage
                    src={cardImage}
                    fallbackSrc={defaultFallback}
                    alt={exp.title}
                    className="h-full w-full object-cover"
                    loading="eager"
                    decoding="async"
                  />
                  <span className="absolute left-3 top-3 inline-flex h-6 min-w-6 items-center justify-center rounded-full bg-[var(--color-canvas)]/92 px-1.5 font-meta text-[0.7rem] font-medium text-[var(--color-ink)]">
                    {idx + 1}
                  </span>
                  {changed && (
                    <span className="absolute right-3 top-3 rounded-[var(--radius-sm)] bg-[var(--color-accent)] px-2 py-0.5 text-[0.7rem] font-medium text-[var(--color-accent-ink)]">
                      Updated
                    </span>
                  )}
                </div>

                <div className="flex flex-1 flex-col p-4">
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="text-[0.95rem] font-semibold leading-snug text-[var(--color-ink)]">
                      {exp.title}
                    </h3>
                    <button
                      type="button"
                      onClick={() => onDismiss(exp.id)}
                      aria-label={`Dismiss ${exp.title}`}
                      className="shrink-0 rounded-[var(--radius-sm)] p-1 text-[var(--color-muted)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]"
                    >
                      <X className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>

                  <p className="mt-1.5 text-[0.8125rem] text-[var(--color-ink-secondary)] leading-snug">
                    {exp.rationale}
                  </p>

                  <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 font-meta text-[0.72rem] text-[var(--color-ink-secondary)]">
                    <span className="inline-flex items-center gap-1">
                      <Clock className="h-3 w-3 opacity-75" aria-hidden="true" />
                      {exp.duration}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Mountain className="h-3 w-3 opacity-75" aria-hidden="true" />
                      {exp.effort}
                    </span>
                    <span className="font-medium text-[var(--color-ink)]">{exp.costLabel}</span>
                    {exp.rating !== undefined && (
                      <span>{exp.rating.toFixed(1)}/10</span>
                    )}
                  </div>

                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                    <PriceSourceBadge
                      provenance={exp.provenance}
                      confidence={exp.confidence}
                      source={exp.source}
                      retrievedAt={exp.retrievedAt}
                      showFreshness={false}
                      compact
                    />
                    {exp.bookingUrl && (
                      <a
                        href={exp.bookingUrl}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-[0.72rem] font-medium text-[var(--color-ink-secondary)] underline underline-offset-2 hover:text-[var(--color-ink)]"
                      >
                        Details
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </a>
                    )}
                  </div>

                  <div className="mt-auto flex flex-wrap items-center justify-between gap-2 border-t border-[var(--color-border)]/70 pt-4">
                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => onToggleSave(exp.id)}
                        aria-label={saved ? `Unsave ${exp.title}` : `Save ${exp.title}`}
                        className={`inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] border transition-colors ${
                          saved
                            ? 'border-[var(--color-forest)] bg-[var(--color-forest-soft)] text-[var(--color-forest-text)]'
                            : 'border-[var(--color-border)] text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]'
                        }`}
                      >
                        <Bookmark className={`h-3.5 w-3.5 ${saved ? 'fill-current' : ''}`} aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        onClick={() => onToggleCompare(exp.id)}
                        aria-label={comparing ? `Remove ${exp.title} from comparison` : `Compare ${exp.title}`}
                        className={`inline-flex h-8 items-center gap-1 rounded-[var(--radius-sm)] border px-2 text-[0.75rem] transition-colors ${
                          comparing
                            ? 'border-[var(--color-ink)] bg-[var(--color-surface)] text-[var(--color-ink)] font-medium'
                            : 'border-[var(--color-border)] text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]'
                        }`}
                      >
                        <GitCompare className="h-3 w-3" aria-hidden="true" />
                        Compare
                      </button>
                    </div>

                    <button
                      type="button"
                      onClick={() => onToggleSelect(exp.id)}
                      className={`inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-sm)] px-3 text-[0.8125rem] font-medium transition-colors ${
                        selected
                          ? 'bg-[var(--color-forest)] text-[var(--color-forest-ink)] hover:bg-[var(--color-ink)]'
                          : 'bg-[var(--color-ink)] text-[var(--color-canvas)] hover:bg-[var(--color-accent)] hover:text-[var(--color-accent-ink)]'
                      }`}
                    >
                      {selected ? (
                        <>
                          <Check className="h-3.5 w-3.5" aria-hidden="true" />
                          In trip
                        </>
                      ) : (
                        <>
                          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                          Add
                        </>
                      )}
                    </button>
                  </div>
                </div>
              </motion.article>
            );
          })}
        </div>
      )}
    </div>
  );
}
