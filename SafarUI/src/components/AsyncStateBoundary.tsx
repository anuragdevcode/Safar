import { Component, type ErrorInfo, type ReactNode } from 'react';
import { AlertTriangle, Loader2, RefreshCw } from 'lucide-react';
import type { AsyncStatus } from '../store/useSafarStore';
import { SkeletonText, useDelayedLoading } from './Skeleton';

interface SafarErrorBoundaryProps {
  children: ReactNode;
}

interface SafarErrorBoundaryState {
  hasError: boolean;
}

export class SafarErrorBoundary extends Component<
  SafarErrorBoundaryProps,
  SafarErrorBoundaryState
> {
  state: SafarErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): SafarErrorBoundaryState {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('[Safar] Uncaught render error:', error, info.componentStack);
  }

  render() {
    if (this.state.hasError) {
      return (
        <main className="safar-sunwash flex min-h-[100dvh] flex-col items-center justify-center gap-4 px-6 text-center text-[var(--color-ink)]">
          <AlertTriangle className="h-7 w-7 text-[var(--color-danger-text)]" aria-hidden="true" />
          <div className="max-w-[42ch] space-y-1.5">
            <h1 className="font-editorial text-[2rem] leading-tight">Something interrupted Safar</h1>
            <p className="text-[0.875rem] text-[var(--color-ink-secondary)]">
              An unexpected display error occurred. Reload to restore your workspace.
            </p>
          </div>
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="inline-flex h-10 items-center gap-2 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-5 text-[0.875rem] font-medium text-[var(--color-paper-raised)] hover:opacity-90"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            Reload Safar
          </button>
        </main>
      );
    }
    return this.props.children;
  }
}

interface AsyncStateBoundaryProps {
  status: AsyncStatus;
  error?: string | null;
  emptyMessage?: string;
  loadingLabel?: string;
  skeleton?: React.ReactNode;
  delayMs?: number;
  onRetry?: () => void;
  children: React.ReactNode;
}

/**
 * Reusable dynamic state wrapper ensuring every data-driven widget supports
 * shape-matched skeletons, non-destructive partial refreshes, empty, error,
 * retry, and accessible aria-busy/aria-live semantics.
 */
export function AsyncStateBoundary({
  status,
  error,
  emptyMessage = 'No options available yet.',
  loadingLabel = 'Loading options...',
  skeleton,
  delayMs = 0,
  onRetry,
  children,
}: AsyncStateBoundaryProps) {
  const showSkeleton = useDelayedLoading(status === 'loading', delayMs);

  if (status === 'loading') {
    if (!showSkeleton) {
      return (
        <div role="status" aria-busy="true" aria-live="polite" className="min-h-[48px]">
          <span className="sr-only">{loadingLabel}</span>
        </div>
      );
    }
    if (skeleton) {
      return (
        <div aria-busy="true" aria-live="polite">
          {skeleton}
        </div>
      );
    }
    return (
      <div
        role="status"
        aria-busy="true"
        aria-live="polite"
        className="space-y-2.5 rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] p-4"
      >
        <span className="sr-only">{loadingLabel}</span>
        <SkeletonText lines={2} lineHeightClass="h-3" />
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
    <div className="space-y-2" aria-busy={status === 'partial'}>
      {status === 'partial' && (
        <div
          role="status"
          aria-live="polite"
          className="safar-skeleton-sun inline-flex items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-accent)]/40 px-2.5 py-0.5 text-[0.72rem] font-medium text-[var(--color-ink)]"
        >
          <Loader2 className="h-3 w-3 animate-spin text-[var(--color-accent-text)]" aria-hidden="true" />
          Updating live results…
        </div>
      )}
      {children}
    </div>
  );
}
