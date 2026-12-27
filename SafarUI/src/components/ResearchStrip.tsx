import { motion } from 'motion/react';
import { AlertCircle, Check, Loader2, Square, Circle } from 'lucide-react';
import type { CapabilityPricingSummary, ResearchStep } from '../types/trip';
import { formatFreshness } from './PriceSourceBadge';
import { ResearchStepShimmer } from './Skeleton';

interface ResearchStripProps {
  steps: ResearchStep[];
  pricingSummary?: Record<string, CapabilityPricingSummary>;
  isResearching: boolean;
  onInterrupt: () => void;
  onBuildItinerary: () => void;
  allDone: boolean;
}

export function getResearchStepMeta(step: ResearchStep): string {
  const source = step.source?.trim() ?? '';
  const detail = step.detail?.trim() ?? '';
  const detailStartsWithSource =
    step.status !== 'active' &&
    Boolean(source) &&
    detail.toLowerCase().startsWith(source.toLowerCase());
  const parts = [
    detailStartsWithSource ? '' : source,
    formatFreshness(step.retrievedAt),
  ].filter(Boolean);
  return parts.join(' · ');
}

export function ResearchStrip({
  steps,
  pricingSummary,
  isResearching,
  onInterrupt,
  onBuildItinerary,
  allDone,
}: ResearchStripProps) {
  if (steps.length === 0) return null;

  const summaryValues = pricingSummary ? Object.values(pricingSummary) : [];
  const hasLive = summaryValues.some((v) => v.status === 'live' && !v.isSandbox);
  const hasSandbox = summaryValues.some((v) => v.status === 'sandbox' || v.isSandbox);
  const hasOpen = summaryValues.some((v) => v.status === 'open');
  const hasSources = steps.some((s) => Boolean(s.source));
  const pillText = hasLive
    ? 'Live + estimated'
    : hasSandbox
      ? 'Sandbox + estimated'
      : hasOpen || hasSources
        ? 'Open data + est.'
        : 'Estimated ranges';

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.28 }}
      className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)]/75 p-4"
      aria-busy={isResearching}
      aria-live="polite"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <div className="flex items-center gap-2">
          <span className="text-[0.8125rem] font-medium text-[var(--color-ink)]">
            {isResearching ? 'Researching your journey' : 'Research snapshot'}
          </span>
          <span className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] px-1.5 py-0.5 font-meta text-[0.6875rem] text-[var(--color-ink-secondary)]">
            {pillText}
          </span>
        </div>
        {isResearching ? (
          <button
            type="button"
            onClick={onInterrupt}
            className="inline-flex h-7 items-center gap-1.5 rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-2.5 text-[0.75rem] font-medium text-[var(--color-ink)] hover:border-[var(--color-ink)]"
          >
            <Square className="h-2.5 w-2.5 fill-current" aria-hidden="true" />
            Interrupt
          </button>
        ) : (
          allDone && (
            <button
              type="button"
              onClick={onBuildItinerary}
              className="inline-flex h-8 items-center rounded-[var(--radius-sm)] bg-[var(--color-ink)] px-3 text-[0.8125rem] font-medium text-[var(--color-canvas)] hover:bg-[var(--color-forest)]"
            >
              Arrange itinerary
            </button>
          )
        )}
      </div>

      <div className="grid gap-2 sm:grid-cols-2">
        {steps.map((step) => (
          <div
            key={step.id}
            className={`flex items-start gap-2.5 rounded-[var(--radius-sm)] px-3 py-2 transition-colors ${
              step.status === 'active'
                ? 'border border-[var(--color-accent)]/40 bg-[var(--color-paper-raised)]'
                : step.status === 'interrupted'
                  ? 'border border-[var(--color-warning)]/30 bg-[var(--color-warning-soft)]/55'
                  : 'bg-[var(--color-canvas)]/90'
            }`}
          >
            <span className="mt-0.5 shrink-0">
              {step.status === 'done' ? (
                <Check className="h-3.5 w-3.5 text-[var(--color-forest-text)]" aria-hidden="true" />
              ) : step.status === 'active' ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--color-accent-text)]" aria-hidden="true" />
              ) : step.status === 'interrupted' ? (
                <AlertCircle className="h-3.5 w-3.5 text-[var(--color-warning)]" aria-hidden="true" />
              ) : (
                <Circle className="h-3 w-3 text-[var(--color-muted)]" aria-hidden="true" />
              )}
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-[0.8125rem] font-medium text-[var(--color-ink)] leading-tight">
                {step.label}
              </p>
              {step.status === 'active' ? (
                <ResearchStepShimmer />
              ) : (
                <p className="text-[0.75rem] text-[var(--color-ink-secondary)] leading-snug mt-0.5">
                  {step.detail}
                </p>
              )}
              {(() => {
                const meta = getResearchStepMeta(step);
                return meta ? (
                  <p className="font-meta mt-0.5 text-[0.65rem] text-[var(--color-muted)]">
                    {meta}
                  </p>
                ) : null;
              })()}
            </div>
          </div>
        ))}
      </div>
    </motion.div>
  );
}
