import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import {
  CheckCircle2,
  FileText,
  Loader2,
  Plus,
  ShieldCheck,
  Upload,
  X,
} from 'lucide-react';
import type { LanguageCode } from '../constants/languages';
import {
  importTravelDocument,
  normalizeExtractedBookings,
  type DocumentImportResult,
  type ExtractedBooking,
} from '../services/sarvamProducts';
import { formatINR } from '../services/budget';
import { DocumentImportSkeleton } from './Skeleton';

interface DocumentImportModalProps {
  open: boolean;
  onClose: () => void;
  language: LanguageCode;
  sessionId?: string;
  onAddBooking: (booking: ExtractedBooking) => void;
}

const MAX_DOC_BYTES = 20_000_000;

const ACCEPTED_DOCS =
  '.pdf,.jpg,.jpeg,.png,.webp,.docx,application/pdf,image/jpeg,image/png,image/webp,application/vnd.openxmlformats-officedocument.wordprocessingml.document';

/**
 * Sarvam Document AI modal for importing flight/train/hotel confirmations,
 * receipts, and visa PDFs. Supports Basic vs Advanced extraction modes,
 * displays PII-masked notice, structured booking cards, and "Add to Trip".
 */
export function DocumentImportModal({
  open,
  onClose,
  language,
  sessionId,
  onAddBooking,
}: DocumentImportModalProps) {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [mode, setMode] = useState<'basic' | 'advanced'>('basic');
  const [strategy, setStrategy] = useState<'extract' | 'parse'>('extract');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<DocumentImportResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showMarkdown, setShowMarkdown] = useState(false);
  const [addedKeys, setAddedKeys] = useState<Record<number, boolean>>({});
  const reqSeqRef = useRef(0);

  useEffect(() => {
    if (!open) {
      reqSeqRef.current += 1;
      setSubmitting(false);
      return;
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const bookings = result ? normalizeExtractedBookings(result.extracted) : [];

  const handleFilePick = (file: File | undefined) => {
    if (!file) return;
    reqSeqRef.current += 1;
    setSubmitting(false);
    setError(null);
    setResult(null);
    setAddedKeys({});
    if (file.size > MAX_DOC_BYTES) {
      setError('File exceeds the 20 MB Document AI upload limit.');
      return;
    }
    setSelectedFile(file);
  };

  const handleAnalyze = async () => {
    if (!selectedFile) return;
    const reqId = ++reqSeqRef.current;
    setSubmitting(true);
    setError(null);
    setResult(null);
    setAddedKeys({});
    const res = await importTravelDocument(selectedFile, language, {
      sessionId,
      mode,
      strategy,
    });
    if (reqId !== reqSeqRef.current) return;
    setSubmitting(false);
    if (!res.ok) {
      setError(res.error);
      return;
    }
    setResult(res.data);
  };

  const handleReset = () => {
    reqSeqRef.current += 1;
    setSubmitting(false);
    setSelectedFile(null);
    setResult(null);
    setError(null);
    setShowMarkdown(false);
    setAddedKeys({});
  };

  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div
            key="doc-modal-backdrop"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
            className="no-print fixed inset-0 z-[var(--z-drawer)] bg-[var(--color-ink)]/30 backdrop-blur-[2px]"
          />
          <motion.div
            key="doc-modal-panel"
            role="dialog"
            aria-modal="true"
            aria-label="Import travel ticket or booking document"
            initial={{ opacity: 0, y: 16, scale: 0.985 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 12, scale: 0.985 }}
            transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
            className="no-print fixed inset-x-4 top-[6vh] z-[var(--z-modal)] mx-auto flex max-h-[88dvh] max-w-[600px] flex-col overflow-hidden rounded-[var(--radius-xl)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] shadow-[var(--shadow-float)]"
          >
            <div className="flex items-center justify-between border-b border-[var(--color-border)] px-5 py-4">
              <div>
                <p className="font-eyebrow text-[0.58rem] text-[var(--color-muted)]">
                  Sarvam Document AI · sarvam-vision-v1
                </p>
                <h2 className="font-editorial text-[1.85rem] leading-none text-[var(--color-ink)]">
                  Import ticket or booking
                </h2>
              </div>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close document importer"
                className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] text-[var(--color-ink-secondary)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto p-5 safar-scroll">
              {/* Mode & Strategy Toggle */}
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <p className="font-eyebrow mb-1.5 text-[0.58rem] text-[var(--color-muted)]">
                    Extraction mode
                  </p>
                  <div className="grid grid-cols-2 gap-1.5 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface)] p-1">
                    <button
                      type="button"
                      onClick={() => setMode('basic')}
                      className={`rounded-[var(--radius-sm)] px-2.5 py-1.5 text-[0.75rem] font-medium transition-colors ${
                        mode === 'basic'
                          ? 'bg-[var(--color-ink)] text-[var(--color-paper-raised)]'
                          : 'text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]'
                      }`}
                    >
                      Basic
                    </button>
                    <button
                      type="button"
                      onClick={() => setMode('advanced')}
                      className={`rounded-[var(--radius-sm)] px-2.5 py-1.5 text-[0.75rem] font-medium transition-colors ${
                        mode === 'advanced'
                          ? 'bg-[var(--color-ink)] text-[var(--color-paper-raised)]'
                          : 'text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]'
                      }`}
                    >
                      Advanced
                    </button>
                  </div>
                </div>

                <div>
                  <p className="font-eyebrow mb-1.5 text-[0.58rem] text-[var(--color-muted)]">
                    Pipeline
                  </p>
                  <div className="grid grid-cols-2 gap-1.5 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface)] p-1">
                    <button
                      type="button"
                      onClick={() => setStrategy('extract')}
                      className={`rounded-[var(--radius-sm)] px-2.5 py-1.5 text-[0.75rem] font-medium transition-colors ${
                        strategy === 'extract'
                          ? 'bg-[var(--color-paper-raised)] text-[var(--color-ink)] shadow-[var(--shadow-subtle)]'
                          : 'text-[var(--color-ink-secondary)]'
                      }`}
                    >
                      Schema Extract
                    </button>
                    <button
                      type="button"
                      onClick={() => setStrategy('parse')}
                      className={`rounded-[var(--radius-sm)] px-2.5 py-1.5 text-[0.75rem] font-medium transition-colors ${
                        strategy === 'parse'
                          ? 'bg-[var(--color-paper-raised)] text-[var(--color-ink)] shadow-[var(--shadow-subtle)]'
                          : 'text-[var(--color-ink-secondary)]'
                      }`}
                    >
                      Parse OCR
                    </button>
                  </div>
                </div>
              </div>

              {/* Drop zone */}
              <div
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  handleFilePick(e.dataTransfer.files?.[0]);
                }}
                className="flex flex-col items-center justify-center rounded-[var(--radius-lg)] border border-dashed border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-5 py-6 text-center"
              >
                <input
                  ref={fileRef}
                  type="file"
                  accept={ACCEPTED_DOCS}
                  className="hidden"
                  onChange={(e) => {
                    handleFilePick(e.target.files?.[0]);
                    e.target.value = '';
                  }}
                />
                {selectedFile ? (
                  <div className="flex flex-wrap items-center justify-center gap-3">
                    <FileText className="h-5 w-5 text-[var(--color-ink)]" aria-hidden="true" />
                    <div className="text-left">
                      <p className="text-[0.875rem] font-medium text-[var(--color-ink)]">
                        {selectedFile.name}
                      </p>
                      <p className="font-meta text-[0.7rem] text-[var(--color-muted)]">
                        {(selectedFile.size / 1024).toFixed(0)} KB · {mode === 'advanced' ? 'Advanced' : 'Basic'}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={handleReset}
                      className="text-[0.75rem] text-[var(--color-ink-secondary)] underline underline-offset-2"
                    >
                      Change
                    </button>
                  </div>
                ) : (
                  <>
                    <Upload className="h-6 w-6 text-[var(--color-muted)]" aria-hidden="true" />
                    <p className="mt-2 text-[0.875rem] font-medium text-[var(--color-ink)]">
                      Drop a flight PDF, IRCTC ticket, hotel voucher, or receipt
                    </p>
                    <p className="mt-1 text-[0.75rem] text-[var(--color-muted)]">
                      PDF, JPG, PNG, WebP, or DOCX (max 20 MB). Aadhaar, PAN &amp; card digits are masked before preview.
                    </p>
                    <button
                      type="button"
                      onClick={() => fileRef.current?.click()}
                      className="mt-3 inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-4 text-[0.78rem] font-medium text-[var(--color-ink)] hover:border-[var(--color-ink)]"
                    >
                      Choose file
                    </button>
                  </>
                )}
              </div>

              {selectedFile && !result && (
                <div className="flex items-center justify-end gap-2">
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => void handleAnalyze()}
                    className="inline-flex h-9 items-center gap-2 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-5 text-[0.8125rem] font-medium text-[var(--color-paper-raised)] hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)] disabled:opacity-50"
                  >
                    {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
                    {submitting ? 'Extracting booking…' : 'Extract with Document AI'}
                  </button>
                </div>
              )}

              {error && (
                <p
                  role="alert"
                  className="rounded-[var(--radius-md)] border border-[var(--color-danger)]/35 bg-[var(--color-danger-soft)] px-3.5 py-2.5 text-[0.8125rem] text-[var(--color-danger-text)]"
                >
                  {error}
                </p>
              )}

              {submitting && !result && <DocumentImportSkeleton />}

              {result && (
                <div className="space-y-3 border-t border-[var(--color-border)] pt-4">
                  {/* PII Notice + Cost Meta */}
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-md)] border border-[var(--color-forest)]/35 bg-[var(--color-forest-soft)] px-3.5 py-2 text-[0.78rem] text-[var(--color-forest-text)]">
                    <span className="inline-flex items-center gap-1.5 font-medium">
                      <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
                      {result.pii_redacted_count} sensitive{' '}
                      {result.pii_redacted_count === 1 ? 'item' : 'items'} redacted
                    </span>
                    <span className="font-meta text-[0.7rem]">
                      {result.strategy}
                    </span>
                  </div>

                  {/* Structured Booking Cards */}
                  {bookings.length > 0 && (
                    <div className="space-y-2.5">
                      {bookings.map((b, idx) => {
                        const isAdded = Boolean(addedKeys[idx]);
                        return (
                          <div
                            key={`${b.reference_code ?? 'booking'}-${idx}`}
                            className="rounded-[var(--radius-lg)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] p-4"
                          >
                            <div className="flex flex-wrap items-start justify-between gap-2">
                              <div>
                                <p className="font-eyebrow text-[0.58rem] text-[var(--color-muted)]">
                                  {(b.booking_type || 'booking').toUpperCase()}
                                  {b.reference_code ? ` · PNR ${b.reference_code}` : ''}
                                </p>
                                <p className="mt-0.5 text-[0.95rem] font-semibold text-[var(--color-ink)]">
                                  {b.provider || 'Extracted reservation'}
                                </p>
                                {(b.origin || b.destination) && (
                                  <p className="mt-0.5 text-[0.8125rem] text-[var(--color-ink-secondary)]">
                                    {[b.origin, b.destination].filter(Boolean).join(' → ')}
                                  </p>
                                )}
                              </div>
                              {typeof b.amount_inr === 'number' && b.amount_inr > 0 && (
                                <span className="font-meta text-[0.9375rem] font-semibold text-[var(--color-ink)]">
                                  {formatINR(b.amount_inr)}
                                </span>
                              )}
                            </div>

                            <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 font-meta text-[0.7rem] text-[var(--color-muted)]">
                              {b.start_datetime && <span>From: {b.start_datetime}</span>}
                              {b.end_datetime && <span>To: {b.end_datetime}</span>}
                              {b.passengers !== undefined && b.passengers !== '' && (
                                <span>
                                  Pax: {Array.isArray(b.passengers) ? b.passengers.join(', ') : String(b.passengers)}
                                </span>
                              )}
                            </div>
                            {b.notes && (
                              <p className="mt-1.5 text-[0.76rem] text-[var(--color-ink-secondary)]">
                                {b.notes}
                              </p>
                            )}

                            <div className="mt-3 flex justify-end border-t border-[var(--color-border)] pt-2.5">
                              <button
                                type="button"
                                disabled={isAdded}
                                onClick={() => {
                                  onAddBooking(b);
                                  setAddedKeys((prev) => ({ ...prev, [idx]: true }));
                                }}
                                className={`inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] px-3.5 text-[0.78rem] font-medium transition-colors ${
                                  isAdded
                                    ? 'bg-[var(--color-forest-soft)] text-[var(--color-forest-text)]'
                                    : 'bg-[var(--color-ink)] text-[var(--color-paper-raised)] hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)]'
                                }`}
                              >
                                {isAdded ? (
                                  <>
                                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                                    Added to trip
                                  </>
                                ) : (
                                  <>
                                    <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                                    Add to Trip
                                  </>
                                )}
                              </button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {/* Masked Markdown Preview */}
                  {result.raw_markdown_masked && (
                    <div className="rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface)]/65">
                      <button
                        type="button"
                        onClick={() => setShowMarkdown((v) => !v)}
                        className="flex w-full items-center justify-between px-3.5 py-2 text-[0.75rem] font-medium text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]"
                      >
                        <span>Masked OCR text preview</span>
                        <span>{showMarkdown ? 'Hide' : 'Show'}</span>
                      </button>
                      {showMarkdown && (
                        <pre className="max-h-[180px] overflow-auto border-t border-[var(--color-border)] px-3.5 py-2.5 font-meta text-[0.68rem] leading-relaxed whitespace-pre-wrap text-[var(--color-ink-secondary)] safar-scroll">
                          {result.raw_markdown_masked}
                        </pre>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </motion.div>
        </>
      )}
    </AnimatePresence>
  );
}
