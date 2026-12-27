import { useEffect, useState } from 'react';

/**
 * Anti-flash delay hook (Linear/Stripe pattern): skips skeleton rendering for fast
 * cached transitions (< delayMs) so the UI never flickers.
 */
export function useDelayedLoading(loading: boolean, delayMs = 180): boolean {
  const [visible, setVisible] = useState(loading && delayMs <= 0);

  useEffect(() => {
    if (!loading) {
      setVisible(false);
      return;
    }
    if (delayMs <= 0) {
      setVisible(true);
      return;
    }
    const timer = window.setTimeout(() => setVisible(true), delayMs);
    return () => window.clearTimeout(timer);
  }, [loading, delayMs]);

  return loading && visible;
}

interface SkeletonBlockProps {
  className?: string;
  variant?: 'linen' | 'sun';
}

export function SkeletonBlock({ className = '', variant = 'linen' }: SkeletonBlockProps) {
  const base = variant === 'sun' ? 'safar-skeleton-sun' : 'safar-skeleton';
  return <div aria-hidden="true" className={`rounded-[var(--radius-sm)] ${base} ${className}`} />;
}

interface SkeletonTextProps {
  lines?: number;
  className?: string;
  lineHeightClass?: string;
}

const LINE_WIDTHS = ['w-full', 'w-[92%]', 'w-[78%]', 'w-[86%]', 'w-[62%]'];

export function SkeletonText({
  lines = 2,
  className = '',
  lineHeightClass = 'h-3',
}: SkeletonTextProps) {
  return (
    <div aria-hidden="true" className={`space-y-2 ${className}`}>
      {Array.from({ length: lines }).map((_, idx) => (
        <SkeletonBlock
          key={idx}
          className={`${lineHeightClass} ${idx === lines - 1 ? LINE_WIDTHS[(idx + 2) % LINE_WIDTHS.length] : LINE_WIDTHS[idx % LINE_WIDTHS.length]}`}
        />
      ))}
    </div>
  );
}

/** Gentle 3-dot breathing wave shown in CompanionDock before streamed tokens arrive. */
export function ThinkingDots({ className = '' }: { className?: string }) {
  return (
    <span aria-hidden="true" className={`inline-flex items-center gap-1 ${className}`}>
      <span className="safar-thinking-dot" />
      <span className="safar-thinking-dot" />
      <span className="safar-thinking-dot" />
    </span>
  );
}

/** Inline shimmer bar for active rows inside ResearchStrip. */
export function ResearchStepShimmer() {
  return (
    <div aria-hidden="true" className="mt-1.5 flex items-center gap-2">
      <SkeletonBlock variant="sun" className="h-2.5 w-28" />
      <SkeletonBlock className="h-2 w-12 opacity-70" />
    </div>
  );
}

/** Signature perforated boarding-pass skeleton matching TransitTicket geometry. */
export function TransitTicketSkeleton({ label = 'Fetching transport passes…' }: { label?: string }) {
  return (
    <div role="status" aria-busy="true" aria-live="polite" className="space-y-2.5">
      <span className="sr-only">{label}</span>

      {/* Mode selector strip matching TransitTicket's 4 cards */}
      <div aria-hidden="true" className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {Array.from({ length: 4 }).map((_, idx) => (
          <div
            key={idx}
            className="rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] px-3 py-2.5"
          >
            <SkeletonBlock className="h-2.5 w-12" />
            <SkeletonBlock className="mt-2 h-4 w-16" variant={idx === 0 ? 'sun' : 'linen'} />
          </div>
        ))}
      </div>

      {/* Perforated pass silhouette with circular side notches */}
      <div
        aria-hidden="true"
        className="relative overflow-hidden rounded-[var(--radius-xl)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] shadow-[var(--shadow-subtle)]"
      >
        <div className="flex items-center justify-between bg-[var(--color-sand)]/70 px-5 py-3">
          <SkeletonBlock className="h-3 w-28" />
          <SkeletonBlock className="h-5 w-16 rounded-[var(--radius-full)]" variant="sun" />
        </div>

        <div className="relative px-5 py-5">
          {/* Origin •••→ Destination flight/rail corridor */}
          <div className="flex items-center justify-between gap-4">
            <div className="space-y-1.5">
              <SkeletonBlock className="h-7 w-16" />
              <SkeletonBlock className="h-2.5 w-20" />
            </div>
            <div className="flex flex-1 items-center gap-2">
              <span className="h-2 w-2 shrink-0 rounded-full bg-[var(--color-border-strong)]" />
              <div className="h-0 flex-1 border-t border-dashed border-[var(--color-border-strong)]" />
              <SkeletonBlock className="h-4 w-12 rounded-[var(--radius-full)]" variant="sun" />
              <div className="h-0 flex-1 border-t border-dashed border-[var(--color-border-strong)]" />
              <span className="h-2 w-2 shrink-0 rounded-full bg-[var(--color-accent)]/60" />
            </div>
            <div className="flex flex-col items-end space-y-1.5">
              <SkeletonBlock className="h-7 w-16" />
              <SkeletonBlock className="h-2.5 w-20" />
            </div>
          </div>

          {/* Perforated tear divider + side notches */}
          <div className="ticket-divider relative my-4">
            <span className="absolute -left-[29px] -top-[9px] h-[18px] w-[18px] rounded-full border border-[var(--color-border-strong)] bg-[var(--color-canvas)]" />
            <span className="absolute -right-[29px] -top-[9px] h-[18px] w-[18px] rounded-full border border-[var(--color-border-strong)] bg-[var(--color-canvas)]" />
          </div>

          <div className="grid grid-cols-3 gap-4">
            {Array.from({ length: 3 }).map((_, idx) => (
              <div key={idx} className="space-y-1.5">
                <SkeletonBlock className="h-2.5 w-14" />
                <SkeletonBlock className="h-4 w-20" />
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

/** Matches TicketsView header + TransitTicket + 4-row fare comparison table. */
export function TicketsViewSkeleton({ label = 'Loading tickets…' }: { label?: string }) {
  return (
    <div role="status" aria-busy="true" aria-live="polite" className="space-y-6 pb-4">
      <span className="sr-only">{label}</span>

      <div aria-hidden="true" className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--color-border)] pb-4">
        <div className="space-y-2">
          <SkeletonBlock className="h-2.5 w-32" />
          <SkeletonBlock className="h-9 w-56" />
          <SkeletonBlock className="h-3.5 w-64" />
        </div>
        <div className="flex items-center gap-2">
          <SkeletonBlock className="h-8 w-28 rounded-[var(--radius-full)]" />
          <SkeletonBlock className="h-7 w-32 rounded-[var(--radius-full)]" variant="sun" />
        </div>
      </div>

      <TransitTicketSkeleton label={label} />

      <div aria-hidden="true" className="space-y-3">
        <div className="flex items-center justify-between">
          <SkeletonBlock className="h-2.5 w-32" />
          <SkeletonBlock className="h-2.5 w-28" />
        </div>
        <div className="overflow-hidden rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-paper-raised)]">
          <div className="grid grid-cols-5 gap-3 border-b border-[var(--color-border)] px-4 py-3">
            {Array.from({ length: 5 }).map((_, idx) => (
              <SkeletonBlock key={idx} className="h-3 w-16" />
            ))}
          </div>
          {Array.from({ length: 4 }).map((_, idx) => (
            <div
              key={idx}
              className="grid grid-cols-5 items-center gap-3 border-b border-[var(--color-border)]/70 px-4 py-3.5 last:border-b-0"
            >
              <div className="space-y-1.5">
                <SkeletonBlock className="h-3.5 w-28" />
                <SkeletonBlock className="h-2.5 w-20" />
              </div>
              <SkeletonBlock className="h-3 w-20" />
              <SkeletonBlock className="h-3 w-12" />
              <SkeletonBlock className="h-3.5 w-16" />
              <SkeletonBlock className="ml-auto h-6 w-16 rounded-[var(--radius-full)]" variant={idx === 0 ? 'sun' : 'linen'} />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

/** Matches StaysView 2×2 postcard grid geometry. */
export function StaysViewSkeleton({ label = 'Loading stays…' }: { label?: string }) {
  return (
    <div role="status" aria-busy="true" aria-live="polite" className="space-y-6 pb-4">
      <span className="sr-only">{label}</span>

      <div aria-hidden="true" className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--color-border)] pb-4">
        <div className="space-y-2">
          <SkeletonBlock className="h-2.5 w-28" />
          <SkeletonBlock className="h-9 w-52" />
          <SkeletonBlock className="h-3.5 w-56" />
        </div>
        <SkeletonBlock className="h-7 w-36 rounded-[var(--radius-full)]" variant="sun" />
      </div>

      <div aria-hidden="true" className="grid gap-4 sm:grid-cols-2">
        {Array.from({ length: 4 }).map((_, idx) => (
          <div
            key={idx}
            className="flex flex-col overflow-hidden rounded-[var(--radius-xl)] border border-[var(--color-border)] bg-[var(--color-paper-raised)]"
          >
            <div className="relative aspect-[16/10] w-full">
              <SkeletonBlock className="h-full w-full rounded-none" />
              <SkeletonBlock className="absolute left-3 top-3 h-5 w-24 rounded-[var(--radius-full)]" />
            </div>
            <div className="space-y-3 p-4">
              <div className="flex items-start justify-between gap-3">
                <div className="space-y-1.5 flex-1">
                  <SkeletonBlock className="h-4 w-36" />
                  <SkeletonBlock className="h-2.5 w-24" />
                </div>
                <div className="space-y-1.5 items-end flex flex-col">
                  <SkeletonBlock className="h-4 w-16" variant={idx === 0 ? 'sun' : 'linen'} />
                  <SkeletonBlock className="h-2.5 w-12" />
                </div>
              </div>
              <SkeletonBlock className="h-5 w-28 rounded-[var(--radius-full)]" />
              <SkeletonText lines={2} lineHeightClass="h-2.5" />
              <div className="flex gap-1.5">
                <SkeletonBlock className="h-5 w-14" />
                <SkeletonBlock className="h-5 w-16" />
                <SkeletonBlock className="h-5 w-12" />
              </div>
              <div className="flex items-center justify-between border-t border-[var(--color-border)] pt-3">
                <SkeletonBlock className="h-3.5 w-24" />
                <SkeletonBlock className="h-8 w-24 rounded-[var(--radius-full)]" />
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Matches ExperienceCards filter strip + 2-column / mobile-snap postcard grid. */
export function ExperienceCardsSkeleton({
  count = 4,
  label = 'Discovering local experiences…',
}: {
  count?: number;
  label?: string;
}) {
  return (
    <div role="status" aria-busy="true" aria-live="polite" className="space-y-3">
      <span className="sr-only">{label}</span>

      <div aria-hidden="true" className="flex items-center gap-2 overflow-hidden">
        {Array.from({ length: 5 }).map((_, idx) => (
          <SkeletonBlock
            key={idx}
            variant={idx === 0 ? 'sun' : 'linen'}
            className="h-7 w-16 shrink-0 rounded-[var(--radius-full)]"
          />
        ))}
      </div>

      <div
        aria-hidden="true"
        className="flex gap-4 overflow-hidden pb-2 sm:grid sm:grid-cols-2 sm:overflow-visible sm:pb-0"
      >
        {Array.from({ length: count }).map((_, idx) => (
          <div
            key={idx}
            className="flex w-[84vw] max-w-[360px] shrink-0 flex-col overflow-hidden rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] sm:w-auto sm:max-w-none"
          >
            <div className="relative aspect-[16/10] w-full">
              <SkeletonBlock className="h-full w-full rounded-none" />
              <SkeletonBlock className="absolute left-3 top-3 h-6 w-6 rounded-full" />
            </div>
            <div className="space-y-2.5 p-4">
              <SkeletonBlock className="h-4 w-3/4" />
              <SkeletonText lines={2} lineHeightClass="h-2.5" />
              <div className="flex items-center justify-between pt-2">
                <SkeletonBlock className="h-3.5 w-20" />
                <SkeletonBlock className="h-8 w-20 rounded-[var(--radius-full)]" />
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Matches BookingPreviewPanel exact 4-itemized-row + total INR + button geometry. */
export function BookingPreviewSkeleton({
  label = 'Preparing itemized booking preview…',
}: {
  label?: string;
}) {
  return (
    <div role="status" aria-busy="true" aria-live="polite" className="space-y-3">
      <span className="sr-only">{label}</span>

      <div
        aria-hidden="true"
        className="flex items-center justify-between rounded-[var(--radius-md)] bg-[var(--color-surface)] px-3.5 py-2.5"
      >
        <SkeletonBlock className="h-4 w-36" />
        <SkeletonBlock className="h-4 w-28 rounded-[var(--radius-full)]" variant="sun" />
      </div>

      <div aria-hidden="true" className="divide-y divide-[var(--color-border)]">
        {Array.from({ length: 4 }).map((_, idx) => (
          <div key={idx} className="flex items-center justify-between gap-3 py-2.5">
            <div className="space-y-1.5">
              <SkeletonBlock className="h-3.5 w-36" />
              <SkeletonBlock className="h-2.5 w-48" />
            </div>
            <SkeletonBlock className="h-4 w-16" />
          </div>
        ))}
      </div>

      <div
        aria-hidden="true"
        className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--color-border-strong)] pt-3"
      >
        <div className="space-y-1.5">
          <SkeletonBlock className="h-2.5 w-24" />
          <SkeletonBlock className="h-6 w-40" variant="sun" />
        </div>
        <div className="flex items-center gap-2">
          <SkeletonBlock className="h-9 w-24 rounded-[var(--radius-md)]" />
          <SkeletonBlock className="h-9 w-32 rounded-[var(--radius-md)]" variant="sun" />
        </div>
      </div>
    </div>
  );
}

/** Matches ItineraryPanel header + day tabs + vertical timeline rail. */
export function ItineraryViewSkeleton({ label = 'Loading itinerary…' }: { label?: string }) {
  return (
    <div role="status" aria-busy="true" aria-live="polite" className="space-y-5 pb-4">
      <span className="sr-only">{label}</span>

      <div aria-hidden="true" className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--color-border)] pb-4">
        <div className="space-y-2">
          <SkeletonBlock className="h-2.5 w-24" />
          <SkeletonBlock className="h-9 w-48" />
        </div>
        <div className="flex gap-1.5">
          {Array.from({ length: 3 }).map((_, idx) => (
            <SkeletonBlock
              key={idx}
              variant={idx === 0 ? 'sun' : 'linen'}
              className="h-8 w-16 rounded-[var(--radius-full)]"
            />
          ))}
        </div>
      </div>

      <div aria-hidden="true" className="relative space-y-4 pl-6">
        <span className="absolute bottom-3 left-[7px] top-3 w-px border-l border-dashed border-[var(--color-border-strong)]" />
        {Array.from({ length: 4 }).map((_, idx) => (
          <div key={idx} className="relative">
            <span className="absolute -left-[22px] top-4 h-3 w-3 rounded-full border-2 border-[var(--color-canvas)] bg-[var(--color-sand)]" />
            <div className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] p-4">
              <div className="flex items-start justify-between gap-3">
                <div className="space-y-1.5 flex-1">
                  <div className="flex items-center gap-2">
                    <SkeletonBlock className="h-4 w-14 rounded-[var(--radius-full)]" variant={idx === 0 ? 'sun' : 'linen'} />
                    <SkeletonBlock className="h-3 w-20" />
                  </div>
                  <SkeletonBlock className="h-4 w-2/3" />
                  <SkeletonBlock className="h-2.5 w-5/6" />
                </div>
                <SkeletonBlock className="h-4 w-14" />
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Matches JournalDocument editorial masthead + postcard + two-column packing/route sheets. */
export function JournalViewSkeleton({ label = 'Loading travel journal…' }: { label?: string }) {
  return (
    <div role="status" aria-busy="true" aria-live="polite" className="space-y-5 pb-4">
      <span className="sr-only">{label}</span>

      <div
        aria-hidden="true"
        className="rounded-[var(--radius-xl)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] p-5 sm:p-6 space-y-5"
      >
        <div className="flex items-end justify-between border-b border-[var(--color-border)] pb-4">
          <div className="space-y-2">
            <SkeletonBlock className="h-2.5 w-28" />
            <SkeletonBlock className="h-10 w-64" />
          </div>
          <SkeletonBlock className="h-8 w-28 rounded-[var(--radius-full)]" variant="sun" />
        </div>

        <SkeletonBlock className="aspect-[16/6] w-full rounded-[var(--radius-lg)]" />

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2.5 rounded-[var(--radius-lg)] bg-[var(--color-surface)]/55 p-4">
            <SkeletonBlock className="h-3 w-24" />
            <SkeletonText lines={4} lineHeightClass="h-2.5" />
          </div>
          <div className="space-y-2.5 rounded-[var(--radius-lg)] bg-[var(--color-surface)]/55 p-4">
            <SkeletonBlock className="h-3 w-28" />
            <SkeletonText lines={4} lineHeightClass="h-2.5" />
          </div>
        </div>
      </div>
    </div>
  );
}

/** Editorial cartography skeleton with contour lines, dashed arc, and pulsing ghost pins. */
export function MapSkeleton({ label = 'Loading map…' }: { label?: string }) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      className="safar-skeleton-map relative flex h-full min-h-[300px] w-full items-center justify-center overflow-hidden rounded-[var(--radius-xl)] border border-[var(--color-border)]"
    >
      <span className="sr-only">{label}</span>

      {/* Faint topographic contour rings + dashed travel corridor */}
      <svg
        aria-hidden="true"
        viewBox="0 0 400 280"
        className="pointer-events-none absolute inset-0 h-full w-full opacity-55"
        preserveAspectRatio="xMidYMid slice"
      >
        <ellipse cx="105" cy="185" rx="78" ry="44" fill="none" stroke="var(--color-map-contour)" strokeWidth="1.2" />
        <ellipse cx="105" cy="185" rx="52" ry="28" fill="none" stroke="var(--color-map-contour)" strokeWidth="1" />
        <ellipse cx="295" cy="86" rx="86" ry="48" fill="none" stroke="var(--color-map-contour)" strokeWidth="1.2" />
        <ellipse cx="295" cy="86" rx="54" ry="28" fill="none" stroke="var(--color-map-contour)" strokeWidth="1" />
        <path
          d="M 105 185 Q 200 110 295 86"
          fill="none"
          stroke="var(--color-ink)"
          strokeOpacity="0.22"
          strokeWidth="1.6"
          strokeDasharray="4 5"
        />
      </svg>

      {/* Ghost route pins with calm pulsing halo */}
      <div aria-hidden="true" className="absolute left-[26%] top-[64%]">
        <span className="safar-pin-pulse absolute -inset-2 rounded-full bg-[var(--color-ink)]/20" />
        <span className="relative block h-3 w-3 rounded-full border-2 border-[var(--color-paper-raised)] bg-[var(--color-ink)]/60" />
      </div>
      <div aria-hidden="true" className="absolute left-[73%] top-[30%]">
        <span className="safar-pin-pulse absolute -inset-2 rounded-full bg-[var(--color-accent)]/40" />
        <span className="relative block h-3.5 w-3.5 rounded-full border-2 border-[var(--color-paper-raised)] bg-[var(--color-accent)]" />
      </div>

      {/* Frosted glass caption pill */}
      <div className="safar-glass relative z-10 inline-flex items-center gap-2 rounded-[var(--radius-full)] px-3.5 py-1.5 text-[0.78rem] font-medium text-[var(--color-ink-secondary)]">
        <ThinkingDots />
        <span>Drafting map route…</span>
      </div>
    </div>
  );
}

/** Matches CoworkBriefPanel tool trace chips + split-bill table + brief prose + WhatsApp card. */
export function CoworkBriefSkeleton({ label = 'Running Cowork agent tools…' }: { label?: string }) {
  return (
    <div role="status" aria-busy="true" aria-live="polite" className="space-y-4">
      <span className="sr-only">{label}</span>

      <div aria-hidden="true" className="flex flex-wrap items-center gap-1.5">
        <SkeletonBlock className="h-3 w-20" />
        <SkeletonBlock className="h-5 w-24 rounded-[var(--radius-full)]" variant="sun" />
        <SkeletonBlock className="h-5 w-28 rounded-[var(--radius-full)]" />
        <SkeletonBlock className="h-5 w-20 rounded-[var(--radius-full)]" />
      </div>

      <div aria-hidden="true" className="overflow-hidden rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-canvas)]">
        <div className="flex items-center justify-between border-b border-[var(--color-border)] bg-[var(--color-surface)]/55 px-3.5 py-2.5">
          <SkeletonBlock className="h-3 w-40" />
          <SkeletonBlock className="h-4 w-24 rounded-[var(--radius-full)]" variant="sun" />
        </div>
        {Array.from({ length: 3 }).map((_, idx) => (
          <div
            key={idx}
            className="flex items-center justify-between border-b border-[var(--color-border)]/70 px-3.5 py-2.5 last:border-b-0"
          >
            <SkeletonBlock className="h-3 w-28" />
            <div className="flex gap-8">
              <SkeletonBlock className="h-3 w-14" />
              <SkeletonBlock className="h-3 w-16" />
            </div>
          </div>
        ))}
      </div>

      <div aria-hidden="true" className="rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-canvas)] p-4 space-y-2.5">
        <SkeletonBlock className="h-2.5 w-28" />
        <SkeletonText lines={4} lineHeightClass="h-2.5" />
      </div>

      <div aria-hidden="true" className="rounded-[var(--radius-md)] border border-[var(--color-forest)]/20 bg-[var(--color-forest-soft)]/45 p-4 space-y-2">
        <SkeletonBlock className="h-2.5 w-32" />
        <SkeletonText lines={2} lineHeightClass="h-2.5" />
      </div>
    </div>
  );
}

/** Matches DocumentImportModal PII banner + extracted booking card + OCR pipeline steps. */
export function DocumentImportSkeleton({
  label = 'Extracting booking with Document AI…',
}: {
  label?: string;
}) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      className="space-y-3 border-t border-[var(--color-border)] pt-4"
    >
      <span className="sr-only">{label}</span>

      <div aria-hidden="true" className="flex items-center gap-2 text-[0.72rem] text-[var(--color-ink-secondary)]">
        <ThinkingDots />
        <span className="font-meta">Uploading → Masking PII → Parsing schema</span>
      </div>

      <div
        aria-hidden="true"
        className="flex items-center justify-between rounded-[var(--radius-md)] border border-[var(--color-forest)]/25 bg-[var(--color-forest-soft)]/60 px-3.5 py-2.5"
      >
        <SkeletonBlock className="h-3.5 w-40" />
        <SkeletonBlock className="h-3 w-24" />
      </div>

      <div
        aria-hidden="true"
        className="rounded-[var(--radius-lg)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] p-4 space-y-3"
      >
        <div className="flex items-start justify-between gap-2">
          <div className="space-y-1.5">
            <SkeletonBlock className="h-2.5 w-28" variant="sun" />
            <SkeletonBlock className="h-4 w-44" />
            <SkeletonBlock className="h-3 w-36" />
          </div>
          <SkeletonBlock className="h-5 w-16" variant="sun" />
        </div>
        <div className="flex gap-4">
          <SkeletonBlock className="h-2.5 w-28" />
          <SkeletonBlock className="h-2.5 w-24" />
        </div>
        <div className="flex justify-end border-t border-[var(--color-border)] pt-2.5">
          <SkeletonBlock className="h-8 w-28 rounded-[var(--radius-full)]" />
        </div>
      </div>
    </div>
  );
}

/** Inline postcard-match placeholder shown on Explore while analyzing an inspiration photo. */
export function PhotoMatchBannerSkeleton() {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      className="flex items-center gap-3.5 rounded-[var(--radius-lg)] border border-[var(--color-accent)]/45 bg-[var(--color-accent-soft)]/45 p-3"
    >
      <span className="sr-only">Matching destination from inspiration photo…</span>
      <SkeletonBlock variant="sun" className="h-14 w-20 shrink-0 rounded-[var(--radius-md)]" />
      <div aria-hidden="true" className="min-w-0 flex-1 space-y-2">
        <div className="flex items-center gap-2">
          <ThinkingDots />
          <span className="font-eyebrow text-[0.625rem] text-[var(--color-accent-text)]">
            Matching postcard vibe…
          </span>
        </div>
        <SkeletonBlock className="h-3.5 w-3/4" />
      </div>
    </div>
  );
}
