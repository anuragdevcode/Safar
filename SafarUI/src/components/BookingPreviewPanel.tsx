import { AnimatePresence, motion } from 'motion/react';
import { CheckCircle2, ShieldAlert, X } from 'lucide-react';
import type { BookingPreview, ConfirmationRequest } from '../schemas/events';
import type { BookingStatus } from '../store/useSafarStore';
import { formatINR } from '../services/budget';
import { AsyncStateBoundary } from './AsyncStateBoundary';
import { PriceSourceBadge } from './PriceSourceBadge';
import { BookingPreviewSkeleton } from './Skeleton';

interface BookingPreviewPanelProps {
  status: BookingStatus;
  preview: BookingPreview | null;
  bookingRef: string | null;
  error: string | null;
  pendingConfirmation: ConfirmationRequest | null;
  onConfirm: () => void;
  onReject: () => void;
  onRetry: () => void;
  onDismiss: () => void;
}

/**
 * Safety-gated booking preview & explicit user confirmation surface.
 * No agent event can mark a booking confirmed or process payment — only
 * the server can acknowledge a matching manual approval.
 */
export function BookingPreviewPanel({
  status,
  preview,
  bookingRef,
  error,
  pendingConfirmation,
  onConfirm,
  onReject,
  onRetry,
  onDismiss,
}: BookingPreviewPanelProps) {
  const showPanel = status !== 'idle' || Boolean(pendingConfirmation);

  const asyncStatus =
    status === 'loading'
      ? 'loading'
      : status === 'error'
        ? 'error'
        : status === 'partial'
          ? 'partial'
          : 'success';

  return (
    <AnimatePresence>
      {showPanel && (
      <motion.section
        key="booking-preview-panel"
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: -8 }}
        transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
        className="min-w-0 max-w-full space-y-3 rounded-[var(--radius-xl)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] p-4 sm:p-5 shadow-[var(--shadow-subtle)]"
        aria-label="Booking preview and confirmation"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="text-[1rem] font-semibold text-[var(--color-ink)]">
              {status === 'confirmed'
                ? 'Sample preview approved'
                : pendingConfirmation
                  ? pendingConfirmation.title
                  : 'Booking preview'}
            </h3>
            <p className="text-[0.8125rem] text-[var(--color-ink-secondary)]">
              {status === 'confirmed'
                ? `Recorded sample reference ${bookingRef}. No payment was charged.`
                : pendingConfirmation
                  ? pendingConfirmation.description
                  : 'Review itemized estimates before taking any booking action.'}
            </p>
          </div>
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Close booking preview"
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-[var(--color-muted)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <AsyncStateBoundary
          status={asyncStatus}
          error={error}
          loadingLabel="Preparing itemized booking preview..."
          skeleton={<BookingPreviewSkeleton />}
          onRetry={onRetry}
        >
          {preview ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-md)] bg-[var(--color-surface)] px-3.5 py-2.5 text-[0.8125rem]">
                <span className="font-semibold text-[var(--color-ink)]">
                  {preview.origin} to {preview.destinationName}
                </span>
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  {preview.provenance && (
                    <PriceSourceBadge provenance={preview.provenance} showFreshness compact />
                  )}
                  <span className="font-meta text-[var(--color-ink-secondary)]">
                    {preview.datesLabel}, {preview.travellers} travellers
                  </span>
                </div>
              </div>

              <div className="divide-y divide-[var(--color-border)]">
                {preview.items.map((item) => (
                  <div key={item.id} className="flex items-center justify-between gap-3 py-2.5 text-[0.8125rem]">
                    <div className="min-w-0">
                      <p className="font-medium text-[var(--color-ink)]">{item.label}</p>
                      <p className="text-[0.75rem] text-[var(--color-ink-secondary)]">{item.detail}</p>
                    </div>
                    <span className="shrink-0 font-meta font-semibold text-[var(--color-ink)]">
                      {formatINR(item.amountPerPerson)}
                    </span>
                  </div>
                ))}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--color-border-strong)] pt-3">
                <div className="min-w-0">
                  <p className="text-[0.75rem] text-[var(--color-ink-secondary)]">Estimated total</p>
                  <p className="font-meta text-[1.25rem] font-bold text-[var(--color-ink)]">
                    {formatINR(preview.totalPerPerson)}
                    <span className="ml-1 text-[0.75rem] font-normal text-[var(--color-ink-secondary)]">
                      /person ({formatINR(preview.groupTotal)} group)
                    </span>
                  </p>
                </div>

                {status === 'confirmed' ? (
                  <span className="inline-flex items-center gap-1.5 rounded-[var(--radius-md)] bg-[var(--color-forest-soft)] px-3 py-2 text-[0.8125rem] font-semibold text-[var(--color-forest-text)]">
                    <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                    Approved ({bookingRef})
                  </span>
                ) : (
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={onReject}
                      className="inline-flex h-9 items-center rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-3.5 text-[0.8125rem] font-medium text-[var(--color-ink)] hover:bg-[var(--color-surface)]"
                    >
                      {pendingConfirmation?.rejectLabel ?? 'Keep editing'}
                    </button>
                    <button
                      type="button"
                      onClick={onConfirm}
                      className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] bg-[var(--color-accent)] px-4 text-[0.8125rem] font-semibold text-[var(--color-accent-ink)] hover:bg-[var(--color-accent-hover)]"
                    >
                      <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
                      {pendingConfirmation?.confirmLabel ?? 'Approve preview'}
                    </button>
                  </div>
                )}
              </div>

              <p className="text-[0.72rem] text-[var(--color-ink-secondary)]">
                {preview.disclaimer} {preview.cancellationPolicy}
              </p>
            </div>
          ) : pendingConfirmation && status !== 'confirmed' ? (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface)] px-3.5 py-3">
              <p className="text-[0.8125rem] text-[var(--color-ink-secondary)]">
                Itemized breakdown is unavailable right now. You can retry the preview or respond below.
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={onReject}
                  className="inline-flex h-9 items-center rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-3.5 text-[0.8125rem] font-medium text-[var(--color-ink)] hover:bg-[var(--color-surface)]"
                >
                  {pendingConfirmation.rejectLabel ?? 'Keep editing'}
                </button>
                <button
                  type="button"
                  onClick={onConfirm}
                  className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] bg-[var(--color-accent)] px-4 text-[0.8125rem] font-semibold text-[var(--color-accent-ink)] hover:bg-[var(--color-accent-hover)]"
                >
                  <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
                  {pendingConfirmation.confirmLabel ?? 'Approve preview'}
                </button>
              </div>
            </div>
          ) : null}
        </AsyncStateBoundary>
      </motion.section>
      )}
    </AnimatePresence>
  );
}
