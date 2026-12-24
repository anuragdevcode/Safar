import { AlertTriangle, Loader2, RefreshCw } from 'lucide-react';
import type { AsyncStatus } from '../store/useSafarStore';

interface AsyncStateBoundaryProps {
  status: AsyncStatus;
  error?: string | null;
  emptyMessage?: string;
  loadingLabel?: string;
  onRetry?: () => void;
  children: React.ReactNode;
}

/**
 * Reusable dynamic state wrapper ensuring every data-driven widget supports
 * loading, partial, empty, error, retry, and success states consistently.
 */
export function AsyncStateBoundary({
  status,
  error,
  emptyMessage = 'No options available yet.',
  loadingLabel = 'Loading options...',
  onRetry,
  children,
}: AsyncStateBoundaryProps) {
  if (status === 'loading') {
    return (
      <div
        role="status"
        className="flex items-center gap-2.5 rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-4 text-[0.8125rem] text-[var(--color-ink-secondary)]"
      >
        <Loader2 className="h-4 w-4 animate-spin text-[var(--color-ink)]" aria-hidden="true" />
        <span>{loadingLabel}</span>
      </div>
    );
  }

  if (status === 'error') {
    return (
      <div
        role="alert"
        className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-lg)] border border-[var(--color-danger)]/40 bg-[var(--color-danger-soft)] p-4"
      >
        <div className="flex items-start gap-2.5 text-[0.8125rem]">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[var(--color-danger-text)]" aria-hidden="true" />
          <span className="text-[var(--color-ink)]">{error ?? 'Could not load this section right now.'}</span>
        </div>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-3 text-[0.75rem] font-semibold text-[var(--color-ink)] hover:bg-[var(--color-surface)]"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Retry
          </button>
        )}
      </div>
    );
  }

  if (status === 'empty') {
    return (
      <div className="rounded-[var(--radius-lg)] border border-dashed border-[var(--color-border-strong)] p-5 text-center text-[0.8125rem] text-[var(--color-ink-secondary)]">
        <p>{emptyMessage}</p>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="mt-2 font-semibold text-[var(--color-ink)] underline underline-offset-2"
          >
            Reload options
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {status === 'partial' && (
        <div className="inline-flex items-center gap-1.5 rounded-[var(--radius-full)] bg-[var(--color-accent-soft)] px-2.5 py-0.5 text-[0.72rem] font-medium text-[var(--color-ink)]">
          <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
          Updating live results…
        </div>
      )}
      {children}
    </div>
  );
}
