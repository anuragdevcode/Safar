import { useCallback, useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import {
  Activity,
  CheckCircle2,
  Cpu,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react';
import {
  SARVAM_PRODUCT_CATALOG,
  computeReadinessSummary,
  fetchSarvamHealth,
  fetchServerSarvamTrace,
  useSarvamTrace,
  type SarvamHealthPayload,
} from '../services/sarvamProducts';

interface SarvamProductStripProps {
  health: SarvamHealthPayload | null;
  compact?: boolean;
  onInspect?: () => void;
}

/**
 * Compact, honest 11-Sarvam-product strip for LoginPage, cold-start wake screen,
 * and ArrivalCanvas. Never fakes "live" before /api/health confirms readiness.
 */
export function SarvamProductStrip({
  health,
  compact = false,
  onInspect,
}: SarvamProductStripProps) {
  const { readyCount, total } = computeReadinessSummary(health);
  const products = health?.products;

  return (
    <div
      className={`w-full ${compact ? 'space-y-2' : 'space-y-2.5'}`}
      aria-label="Sarvam AI 11-product stack"
    >
      <div className="flex items-center justify-between gap-2 px-0.5">
        <span className="font-mono uppercase font-medium whitespace-nowrap shrink-0 text-[0.58rem] sm:text-[0.625rem] tracking-[0.06em] sm:tracking-[0.11em] leading-[1.25] text-[var(--color-muted)]">
          Sarvam AI · {health?.products ? `${readyCount}/${total} Ready` : `${total} Products`}
        </span>
        {onInspect && (
          <button
            type="button"
            onClick={onInspect}
            className="font-mono uppercase font-medium whitespace-nowrap shrink-0 text-[0.58rem] sm:text-[0.625rem] tracking-[0.06em] sm:tracking-[0.11em] leading-[1.25] text-[var(--color-ink-secondary)] underline underline-offset-2 hover:text-[var(--color-ink)]"
          >
            Who checked this
          </button>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-center gap-1.5">
        {SARVAM_PRODUCT_CATALOG.map((item) => {
          const entry = products?.[item.key];
          const dotClass = !products
            ? 'bg-[var(--color-muted)]/60'
            : entry?.ready
              ? 'bg-[var(--color-forest)]'
              : 'bg-[var(--color-warning)]';
          const statusTitle = !products
            ? `${item.label} — ${item.role} (checking live server…)`
            : entry?.ready
              ? `${item.label} — Live (${entry.endpoint || item.endpoint})`
              : `${item.label} — Needs keys or fallback active`;

          return (
            <span
              key={item.key}
              title={statusTitle}
              className={`inline-flex items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)]/80 bg-[var(--color-paper-raised)]/85 text-[var(--color-ink)] ${
                compact ? 'px-2 py-0.5 text-[0.66rem]' : 'px-2.5 py-1 text-[0.72rem]'
              } font-medium`}
            >
              <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${dotClass}`} aria-hidden="true" />
              <span>{item.shortLabel}</span>
            </span>
          );
        })}
      </div>
    </div>
  );
}

interface SarvamStackPillProps {
  health: SarvamHealthPayload | null;
  onClick: () => void;
  className?: string;
}

export function SarvamStackPill({ health, onClick, className = '' }: SarvamStackPillProps) {
  const { readyCount, total, label } = computeReadinessSummary(health);
  const dotClass = !health?.products
    ? 'bg-[var(--color-muted)]'
    : readyCount === total
      ? 'bg-[var(--color-forest)]'
      : readyCount > 0
        ? 'bg-[var(--color-accent)] ring-1 ring-[var(--color-ink)]/30'
        : 'bg-[var(--color-danger)]';

  return (
    <button
      type="button"
      onClick={onClick}
      aria-label="Open Sarvam stack readiness and call trace"
      className={`inline-flex h-8 shrink-0 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-2.5 text-[0.72rem] font-medium text-[var(--color-ink)] shadow-[var(--shadow-subtle)] transition-colors hover:border-[var(--color-ink)] ${className}`}
    >
      <span className={`h-2 w-2 shrink-0 rounded-full ${dotClass}`} aria-hidden="true" />
      <span className="font-meta whitespace-nowrap">{label}</span>
    </button>
  );
}

interface SarvamStackDrawerProps {
  open: boolean;
  onClose: () => void;
  health: SarvamHealthPayload | null;
  onRefreshHealth?: (next: SarvamHealthPayload) => void;
}

function formatTraceTime(ts?: string): string {
  if (!ts) return '';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

/**
 * "Who checked this" transparency drawer:
 * - Honest live readiness of all 11 Sarvam products
 * - Dual-brain voice waterfall summary (Saaras -> Prism/105B race -> Bulbul)
 * - Live latency trace ring buffer synced with GET /api/sarvam/trace
 */
export function SarvamStackDrawer({
  open,
  onClose,
  health,
  onRefreshHealth,
}: SarvamStackDrawerProps) {
  const traceEntries = useSarvamTrace();
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState<string | null>(null);

  const refreshAll = useCallback(async () => {
    setRefreshing(true);
    setRefreshError(null);
    const [hRes, tRes] = await Promise.all([
      fetchSarvamHealth(),
      fetchServerSarvamTrace(),
    ]);
    if (hRes.ok && onRefreshHealth) {
      onRefreshHealth(hRes.data);
    }
    if (!hRes.ok && !tRes.ok) {
      setRefreshError('Could not reach live Sarvam health/trace endpoints.');
    }
    setRefreshing(false);
  }, [onRefreshHealth]);

  useEffect(() => {
    if (!open) return;
    void refreshAll();
  }, [open, refreshAll]);

  const { readyCount, total } = computeReadinessSummary(health);

  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div
            key="sarvam-drawer-backdrop"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
            className="no-print fixed inset-0 z-[var(--z-drawer)] bg-[var(--color-ink)]/22 backdrop-blur-[1px]"
          />
          <motion.aside
            key="sarvam-drawer-panel"
            role="dialog"
            aria-modal="true"
            aria-label="Who checked this — Sarvam AI stack and live trace"
            initial={{ x: '100%' }}
            animate={{ x: 0 }}
            exit={{ x: '100%' }}
            transition={{ duration: 0.26, ease: [0.22, 1, 0.36, 1] }}
            className="no-print fixed inset-y-0 right-0 z-[var(--z-modal)] flex w-full max-w-[440px] flex-col border-l border-[var(--color-border-strong)] bg-[var(--color-canvas)] shadow-[var(--shadow-sheet)]"
          >
            <div className="flex h-[var(--header-height)] items-center justify-between border-b border-[var(--color-border)] px-5">
              <div className="min-w-0">
                <p className="font-eyebrow text-[0.58rem] text-[var(--color-muted)]">
                  Live Transparency
                </p>
                <h2 className="font-editorial text-[1.45rem] leading-none text-[var(--color-ink)]">
                  Who checked this
                </h2>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => void refreshAll()}
                  disabled={refreshing}
                  aria-label="Refresh Sarvam status and trace"
                  className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)] disabled:opacity-50"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} aria-hidden="true" />
                </button>
                <button
                  type="button"
                  onClick={onClose}
                  aria-label="Close transparency drawer"
                  className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] text-[var(--color-ink-secondary)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </div>

            <div className="flex-1 space-y-6 overflow-y-auto p-5 safar-scroll">
              {refreshError && (
                <p
                  role="status"
                  className="rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-3 py-2 text-[0.78rem] text-[var(--color-warning)]"
                >
                  {refreshError}
                </p>
              )}

              {/* Honest summary banner */}
              <section className="rounded-[var(--radius-lg)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] p-4">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <p className="font-eyebrow text-[0.6rem] text-[var(--color-muted)]">
                      Readiness Snapshot
                    </p>
                    <p className="mt-1 font-editorial text-[2rem] leading-none text-[var(--color-ink)]">
                      {health?.products ? `${readyCount} / ${total}` : 'Checking…'}
                      <span className="ml-2 font-sans text-[0.8125rem] font-normal text-[var(--color-ink-secondary)]">
                        Sarvam products live
                      </span>
                    </p>
                  </div>
                  <ShieldCheck className="h-5 w-5 shrink-0 text-[var(--color-forest-text)]" aria-hidden="true" />
                </div>
                <p className="mt-2 text-[0.78rem] leading-relaxed text-[var(--color-ink-secondary)]">
                  No OpenAI, Anthropic, or Gemini fallback anywhere in Safar. Every model slot reports its real server status — unconfigured services degrade honestly.
                </p>
              </section>

              {/* Dual-Brain Voice Waterfall Summary */}
              <section className="space-y-2.5">
                <div className="flex items-center gap-2">
                  <Cpu className="h-4 w-4 text-[var(--color-ink-secondary)]" aria-hidden="true" />
                  <h3 className="font-eyebrow text-[0.625rem] text-[var(--color-muted)]">
                    Dual-Brain Voice Waterfall
                  </h3>
                </div>
                <div className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)]/70 p-3.5 text-[0.78rem]">
                  <ol className="space-y-2">
                    <li className="flex items-start justify-between gap-2">
                      <span className="font-medium text-[var(--color-ink)]">1. Mic + 3-Layer Echo Guard</span>
                      <span className="font-meta text-[0.68rem] text-[var(--color-muted)]">32 ms PCM</span>
                    </li>
                    <li className="flex items-start justify-between gap-2">
                      <span className="font-medium text-[var(--color-ink)]">2. Saaras v4 Streaming ASR</span>
                      <span className="font-meta text-[0.68rem] text-[var(--color-muted)]">codemix</span>
                    </li>
                    <li className="flex items-start justify-between gap-2">
                      <span className="font-medium text-[var(--color-ink)]">3. Prism System-1 Gate ∥ 105B</span>
                      <span className="font-meta text-[0.68rem] text-[var(--color-muted)]">speculative</span>
                    </li>
                    <li className="flex items-start justify-between gap-2">
                      <span className="font-medium text-[var(--color-ink)]">4. Bulbul v4 Flash + Background Tools</span>
                      <span className="font-meta text-[0.68rem] text-[var(--color-muted)]">gapless WS</span>
                    </li>
                  </ol>
                </div>
              </section>

              {/* All 11 Sarvam Products */}
              <section className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Sparkles className="h-4 w-4 text-[var(--color-ink-secondary)]" aria-hidden="true" />
                    <h3 className="font-eyebrow text-[0.625rem] text-[var(--color-muted)]">
                      All 11 Sarvam Products
                    </h3>
                  </div>
                  <span className="font-meta text-[0.68rem] text-[var(--color-muted)]">
                    Zero fakes
                  </span>
                </div>

                <div className="space-y-2">
                  {SARVAM_PRODUCT_CATALOG.map((item) => {
                    const live = health?.products?.[item.key];
                    const isReady = Boolean(live?.ready);
                    const hasHealth = Boolean(health?.products);

                    return (
                      <div
                        key={item.key}
                        className="rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] px-3 py-2.5"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <p className="text-[0.83rem] font-semibold text-[var(--color-ink)]">
                              {live?.label || item.label}
                            </p>
                            <p className="mt-0.5 text-[0.72rem] text-[var(--color-ink-secondary)]">
                              {item.role}
                            </p>
                          </div>
                          <span
                            className={`inline-flex shrink-0 items-center gap-1 rounded-[var(--radius-full)] border px-2 py-0.5 font-meta text-[0.64rem] font-medium ${
                              !hasHealth
                                ? 'border-[var(--color-border)] bg-[var(--color-surface)] text-[var(--color-muted)]'
                                : isReady
                                  ? 'border-[var(--color-forest)]/35 bg-[var(--color-forest-soft)] text-[var(--color-forest-text)]'
                                  : 'border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] text-[var(--color-warning)]'
                            }`}
                          >
                            {isReady && <CheckCircle2 className="h-3 w-3" aria-hidden="true" />}
                            {!hasHealth ? 'Checking' : isReady ? 'Live' : 'Needs key'}
                          </span>
                        </div>
                        <p className="font-meta mt-1.5 truncate text-[0.65rem] text-[var(--color-muted)]">
                          {item.model} · {live?.endpoint || item.endpoint}
                        </p>
                      </div>
                    );
                  })}
                </div>
              </section>

              {/* Live Latency Trace */}
              <section className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Activity className="h-4 w-4 text-[var(--color-ink-secondary)]" aria-hidden="true" />
                    <h3 className="font-eyebrow text-[0.625rem] text-[var(--color-muted)]">
                      Recent API Trace
                    </h3>
                  </div>
                  <span className="font-meta text-[0.68rem] text-[var(--color-muted)]">
                    {traceEntries.length} events
                  </span>
                </div>

                {traceEntries.length === 0 ? (
                  <p className="rounded-[var(--radius-md)] border border-dashed border-[var(--color-border-strong)] px-3.5 py-4 text-center text-[0.78rem] text-[var(--color-muted)]">
                    Run a voice turn, dictate a note, import a PDF, translate a journal, or generate a Cowork brief to inspect live Sarvam calls.
                  </p>
                ) : (
                  <div className="space-y-1.5">
                    {traceEntries.slice(0, 20).map((entry, idx) => (
                      <div
                        key={`${entry.product}-${entry.ts ?? idx}-${idx}`}
                        className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] px-3 py-2 text-[0.72rem]"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-[var(--color-ink)]">
                            {entry.product}
                          </span>
                          <div className="flex items-center gap-1.5 font-meta text-[0.65rem]">
                            {entry.fallback && (
                              <span className="rounded bg-[var(--color-warning-soft)] px-1.5 py-0.5 text-[var(--color-warning)]">
                                fallback
                              </span>
                            )}
                            {entry.latency_ms !== undefined && (
                              <span className="text-[var(--color-ink-secondary)]">
                                {Math.round(entry.latency_ms)} ms
                              </span>
                            )}
                            {entry.status !== undefined && (
                              <span className="text-[var(--color-muted)]">{String(entry.status)}</span>
                            )}
                          </div>
                        </div>
                        <p className="font-meta mt-0.5 truncate text-[0.64rem] text-[var(--color-muted)]">
                          {[entry.model, entry.endpoint, formatTraceTime(entry.ts)].filter(Boolean).join(' · ')}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}
