import { useState } from 'react';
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
  type CoworkBriefResult,
  type CoworkSplitRow,
} from '../services/sarvamProducts';

interface CoworkBriefPanelProps {
  sessionId: string;
  travellersCount: number;
  language: LanguageCode;
  destinationName: string;
}

function normalizeSplitRows(split: CoworkBriefResult['split_bill']): CoworkSplitRow[] {
  if (Array.isArray(split)) return split;
  if (split && typeof split === 'object') {
    const nested = (split as { items?: unknown; rows?: unknown; categories?: unknown });
    if (Array.isArray(nested.items)) return nested.items as CoworkSplitRow[];
    if (Array.isArray(nested.rows)) return nested.rows as CoworkSplitRow[];
    if (Array.isArray(nested.categories)) return nested.categories as CoworkSplitRow[];
    return Object.entries(split)
      .filter(([, v]) => typeof v === 'number')
      .map(([label, amount]) => ({ label, total_inr: amount as number }));
  }
  return [];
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
  const [goal, setGoal] = useState(
    `Align our group of ${travellersCount} on ${destinationName} with clear split costs & action items.`,
  );
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<CoworkBriefResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copiedWa, setCopiedWa] = useState(false);

  const handleGenerate = async () => {
    setLoading(true);
    setError(null);
    const res = await generateCoworkBrief({
      session_id: sessionId,
      travellers_count: travellersCount,
      language,
      goal: goal.trim() || undefined,
    });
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
      window.setTimeout(() => setCopiedWa(false), 2000);
    } catch {
      setCopiedWa(false);
    }
  };

  const numericPassed =
    typeof result?.numeric_check === 'boolean'
      ? result.numeric_check
      : result?.numeric_check?.passed ?? true;

  const splitRows = result ? normalizeSplitRows(result.split_bill) : [];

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

        {result && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span
              className={`inline-flex items-center gap-1 rounded-[var(--radius-full)] border px-2.5 py-0.5 font-meta text-[0.68rem] font-medium ${
                numericPassed
                  ? 'border-[var(--color-forest)]/35 bg-[var(--color-forest-soft)] text-[var(--color-forest-text)]'
                  : 'border-[var(--color-danger)]/35 bg-[var(--color-danger-soft)] text-[var(--color-danger-text)]'
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
              {numericPassed ? 'Verified against math' : 'Numeric check flagged'}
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

      {result && (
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
                  <li key={idx}>{c}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Split-Bill Table */}
          {splitRows.length > 0 && (
            <div className="overflow-x-auto rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-canvas)]">
              <table className="w-full min-w-[360px] border-collapse text-left text-[0.8rem]">
                <thead>
                  <tr className="border-b border-[var(--color-border)] text-[var(--color-ink-secondary)]">
                    <th className="px-3.5 py-2 font-medium">Category</th>
                    <th className="px-3.5 py-2 text-right font-medium">Per person</th>
                    <th className="px-3.5 py-2 text-right font-medium">Group ({travellersCount})</th>
                  </tr>
                </thead>
                <tbody>
                  {splitRows.map((row, idx) => {
                    const label = row.label || row.category || `Item ${idx + 1}`;
                    const total = row.total_inr ?? row.amount_inr ?? 0;
                    const perPerson =
                      row.per_person_inr ??
                      row.share_inr ??
                      (travellersCount > 0 ? Math.round(total / travellersCount) : total);
                    return (
                      <tr key={`${label}-${idx}`} className="border-b border-[var(--color-border)]/70 last:border-b-0">
                        <td className="px-3.5 py-2 font-medium text-[var(--color-ink)]">{label}</td>
                        <td className="px-3.5 py-2 text-right font-meta text-[var(--color-ink)]">
                          {formatINR(perPerson)}
                        </td>
                        <td className="px-3.5 py-2 text-right font-meta text-[var(--color-ink-secondary)]">
                          {formatINR(total)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* Brief Markdown rendered safely as text blocks */}
          {result.brief_markdown && (
            <div className="rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-canvas)] p-4">
              <p className="font-eyebrow mb-2 text-[0.58rem] text-[var(--color-muted)]">
                Coordinator Brief
              </p>
              <div className="whitespace-pre-wrap text-[0.83rem] leading-relaxed text-[var(--color-ink)]">
                {result.brief_markdown}
              </div>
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
