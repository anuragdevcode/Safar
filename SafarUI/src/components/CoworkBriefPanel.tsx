import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  Copy,
  Loader2,
  ShieldCheck,
  Sparkles,
  Wrench,
} from 'lucide-react';
import type { LanguageCode } from '../constants/languages';
import { formatINR } from '../services/budget';
import {
  generateCoworkBrief,
  normalizeSplitBill,
  type CoworkBriefResult,
} from '../services/sarvamProducts';
import { BriefMarkdown } from './BriefMarkdown';
import { CoworkBriefSkeleton } from './Skeleton';

interface CoworkBriefPanelProps {
  sessionId: string;
  travellersCount: number;
  language: LanguageCode;
  destinationName: string;
}

/**
 * Sarvam Cowork Group Trip Brief panel (`POST /api/cowork/brief`).
 * Displays tool-call trace, conflicts, deterministic split-bill table,
 * numeric check badge ("Verified against math" / "Fallback: 105B"), and
 * WhatsApp-ready copy draft.
 */
export function CoworkBriefPanel({
  sessionId,
  travellersCount,
  language,
  destinationName,
}: CoworkBriefPanelProps) {
  const defaultGoal = `Align our group of ${travellersCount} on ${destinationName} with clear split costs & action items.`;
  const [goal, setGoal] = useState(defaultGoal);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<CoworkBriefResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copiedWa, setCopiedWa] = useState(false);
  const requestSeqRef = useRef(0);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    requestSeqRef.current += 1;
    setLoading(false);
    setResult(null);
    setError(null);
    setCopiedWa(false);
    setGoal(defaultGoal);
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = null;
    }
  }, [sessionId, destinationName, travellersCount, defaultGoal]);

  useEffect(() => {
    return () => {
      requestSeqRef.current += 1;
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const handleGenerate = async () => {
    const reqId = ++requestSeqRef.current;
    setLoading(true);
    setError(null);
    const res = await generateCoworkBrief({
      session_id: sessionId,
      travellers_count: travellersCount,
      language,
      goal: goal.trim() || undefined,
    });
    if (reqId !== requestSeqRef.current) return;
    setLoading(false);
    if (!res.ok) {
      setError(res.error);
      return;
    }
    setResult(res.data);
  };

  const handleCopyWhatsApp = async () => {
    if (!result?.whatsapp_draft) return;
    try {
      await navigator.clipboard.writeText(result.whatsapp_draft);
      setCopiedWa(true);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => setCopiedWa(false), 2000);
    } catch {
      setCopiedWa(false);
    }
  };

  const numericPassed: boolean | null =
    typeof result?.numeric_check === 'boolean'
      ? result.numeric_check
      : typeof result?.numeric_check?.passed === 'boolean'
        ? result.numeric_check.passed
        : null;

  const splitBill = result
    ? normalizeSplitBill(result.split_bill, travellersCount)
    : null;
  const hasSplitSummary =
    splitBill !== null &&
    (splitBill.groupTotalInr !== null || splitBill.perPersonInr !== null || splitBill.rows.length > 0);

  return (
    <section
      id="cowork-brief-panel"
      aria-label="Cowork Group Trip Brief"
      className="no-print space-y-4 rounded-[var(--radius-xl)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] p-5 sm:p-6"
    >
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--color-border)] pb-3">
        <div>
          <p className="font-eyebrow text-[var(--color-muted)]">
            Sarvam Cowork · Managed Agent + MCP
          </p>
          <h3 className="font-editorial mt-0.5 text-[1.95rem] leading-none text-[var(--color-ink)]">
            Group Trip Brief
          </h3>
        </div>

        {result && !loading && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span
              className={`inline-flex items-center gap-1 rounded-[var(--radius-full)] border px-2.5 py-0.5 font-meta text-[0.68rem] font-medium ${
                numericPassed === true
                  ? 'border-[var(--color-forest)]/35 bg-[var(--color-forest-soft)] text-[var(--color-forest-text)]'
                  : numericPassed === false
                    ? 'border-[var(--color-danger)]/35 bg-[var(--color-danger-soft)] text-[var(--color-danger-text)]'
                    : 'border-[var(--color-border-strong)] bg-[var(--color-surface)] text-[var(--color-ink-secondary)]'
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
              {numericPassed === true
                ? 'Verified against math'
                : numericPassed === false
                  ? 'Numeric check flagged'
                  : 'Math check unverified'}
            </span>
            {result.used_fallback && (
              <span className="rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-2.5 py-0.5 font-meta text-[0.68rem] font-medium text-[var(--color-warning)]">
                Fallback: 105B
              </span>
            )}
          </div>
        )}
      </div>

      <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center">
        <input
          type="text"
          value={goal}
          onChange={(e) => setGoal(e.target.value)}
          aria-label="Group brief goal"
          placeholder="Optional focus (e.g. vegetarian cafés, train booking deadline)"
          className="h-10 flex-1 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-4 text-[0.85rem] text-[var(--color-ink)] focus:border-[var(--color-ink)] focus:outline-none"
        />
        <button
          type="button"
          disabled={loading}
          onClick={() => void handleGenerate()}
          className="inline-flex h-10 shrink-0 items-center justify-center gap-1.5 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-5 text-[0.8125rem] font-medium text-[var(--color-paper-raised)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)] disabled:opacity-50"
        >
          {loading ? (
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          ) : (
            <Sparkles className="h-4 w-4" aria-hidden="true" />
          )}
          {loading ? 'Running agent tools…' : 'Cowork Group Trip Brief'}
        </button>
      </div>

      {error && (
        <p
          role="status"
          className="rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-3.5 py-2.5 text-[0.8rem] text-[var(--color-warning)]"
        >
          {error}
        </p>
      )}

      {loading && <CoworkBriefSkeleton />}

      {result && !loading && (
        <div className="space-y-4">
          {/* Tool-Call Trace */}
          {Array.isArray(result.tool_calls) && result.tool_calls.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="inline-flex items-center gap-1 font-eyebrow mr-1 text-[0.58rem] text-[var(--color-muted)]">
                <Wrench className="h-3 w-3" aria-hidden="true" />
                Tools called
              </span>
              {result.tool_calls.map((tc, idx) => {
                const name = typeof tc === 'string' ? tc : tc.name || tc.tool || `tool_${idx + 1}`;
                const latency = typeof tc === 'string' ? undefined : tc.latency_ms;
                return (
                  <span
                    key={`${name}-${idx}`}
                    className="rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-surface)] px-2.5 py-0.5 font-meta text-[0.68rem] text-[var(--color-ink)]"
                  >
                    {name}
                    {latency !== undefined ? ` · ${Math.round(latency)}ms` : ''}
                  </span>
                );
              })}
            </div>
          )}

          {/* Conflicts */}
          {Array.isArray(result.conflicts) && result.conflicts.length > 0 && (
            <div className="rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-3.5 py-3 space-y-1.5">
              <p className="inline-flex items-center gap-1.5 text-[0.78rem] font-semibold text-[var(--color-warning)]">
                <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                Open conflicts to resolve
              </p>
              <ul className="list-disc pl-5 text-[0.78rem] text-[var(--color-ink-secondary)] space-y-0.5">
                {result.conflicts.map((c, idx) => (
                  <li key={idx}>
                    {typeof c === 'string' ? c : c.message || c.type || 'Trip conflict detected.'}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Split-Bill Table */}
          {splitBill && hasSplitSummary && (
            <div className="overflow-hidden rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-canvas)]">
              <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-[var(--color-border)] bg-[var(--color-surface)]/55 px-3.5 py-2.5">
                <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[0.78rem]">
                  <span className="font-meta text-[0.72rem] text-[var(--color-ink-secondary)]">
                    {splitBill.travellers}{' '}
                    {splitBill.travellers === 1 ? 'traveller' : 'travellers'}
                  </span>
                  {splitBill.perPersonInr !== null && (
                    <span className="text-[var(--color-ink-secondary)]">
                      Per person:{' '}
                      <strong className="font-meta font-semibold text-[var(--color-ink)]">
                        {formatINR(splitBill.perPersonInr)}
                      </strong>
                    </span>
                  )}
                  {splitBill.groupTotalInr !== null && (
                    <span className="text-[var(--color-ink-secondary)]">
                      Group total:{' '}
                      <strong className="font-meta font-semibold text-[var(--color-ink)]">
                        {formatINR(splitBill.groupTotalInr)}
                      </strong>
                    </span>
                  )}
                </div>
                {splitBill.remainderInr !== 0 && (
                  <span className="rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-2 py-0.5 font-meta text-[0.68rem] font-medium text-[var(--color-warning)]">
                    +{formatINR(splitBill.remainderInr)} rounding remainder
                  </span>
                )}
              </div>

              {splitBill.rows.length > 0 && (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[360px] border-collapse text-left text-[0.8rem]">
                    <thead>
                      <tr className="border-b border-[var(--color-border)] text-[var(--color-ink-secondary)]">
                        <th className="px-3.5 py-2 font-medium">Category</th>
                        <th className="px-3.5 py-2 text-right font-medium">Per person</th>
                        <th className="px-3.5 py-2 text-right font-medium">
                          Group ({splitBill.travellers})
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {splitBill.rows.map((row, idx) => (
                        <tr
                          key={`${row.label}-${idx}`}
                          className="border-b border-[var(--color-border)]/70 last:border-b-0"
                        >
                          <td className="px-3.5 py-2 font-medium text-[var(--color-ink)]">
                            {row.label}
                          </td>
                          <td className="px-3.5 py-2 text-right font-meta text-[var(--color-ink)]">
                            {formatINR(row.perPersonInr)}
                          </td>
                          <td className="px-3.5 py-2 text-right font-meta text-[var(--color-ink-secondary)]">
                            {formatINR(row.totalInr)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                    {(splitBill.perPersonInr !== null || splitBill.groupTotalInr !== null) && (
                      <tfoot>
                        <tr className="border-t border-[var(--color-border-strong)] bg-[var(--color-surface)]/45 font-medium text-[var(--color-ink)]">
                          <td className="px-3.5 py-2">
                            Total
                            {splitBill.remainderInr !== 0
                              ? ` (incl. +${formatINR(splitBill.remainderInr)} remainder)`
                              : ''}
                          </td>
                          <td className="px-3.5 py-2 text-right font-meta">
                            {splitBill.perPersonInr !== null
                              ? formatINR(splitBill.perPersonInr)
                              : '—'}
                          </td>
                          <td className="px-3.5 py-2 text-right font-meta">
                            {splitBill.groupTotalInr !== null
                              ? formatINR(splitBill.groupTotalInr)
                              : '—'}
                          </td>
                        </tr>
                      </tfoot>
                    )}
                  </table>
                </div>
              )}
            </div>
          )}

          {/* Brief Markdown rendered safely as formatted React JSX blocks */}
          {result.brief_markdown && (
            <div className="rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-canvas)] p-4">
              <p className="font-eyebrow mb-2 text-[0.58rem] text-[var(--color-muted)]">
                Coordinator Brief
              </p>
              <BriefMarkdown content={result.brief_markdown} />
            </div>
          )}

          {/* WhatsApp-ready Draft */}
          {result.whatsapp_draft && (
            <div className="rounded-[var(--radius-md)] border border-[var(--color-forest)]/30 bg-[var(--color-forest-soft)]/55 p-4">
              <div className="mb-2 flex items-center justify-between gap-2">
                <p className="font-eyebrow text-[0.58rem] text-[var(--color-forest-text)]">
                  WhatsApp Group Draft
                </p>
                <button
                  type="button"
                  onClick={() => void handleCopyWhatsApp()}
                  className="inline-flex h-7 items-center gap-1 rounded-[var(--radius-full)] border border-[var(--color-forest)]/35 bg-[var(--color-paper-raised)] px-3 text-[0.72rem] font-medium text-[var(--color-forest-text)] hover:bg-[var(--color-forest)] hover:text-[var(--color-forest-ink)]"
                >
                  {copiedWa ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                  {copiedWa ? 'Copied' : 'Copy for WhatsApp'}
                </button>
              </div>
              <pre className="whitespace-pre-wrap font-sans text-[0.8rem] leading-relaxed text-[var(--color-ink)]">
                {result.whatsapp_draft}
              </pre>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
