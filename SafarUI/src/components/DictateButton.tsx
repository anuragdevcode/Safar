import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { Check, Loader2, Mic, Square, X } from 'lucide-react';
import type { LanguageCode } from '../constants/languages';
import {
  isMediaRecorderSupported,
  startClipRecorder,
  type ActiveClipRecorder,
} from '../services/audioRecorder';
import { submitDictation, type DictateResult } from '../services/sarvamProducts';

const MAX_DICTATE_SECONDS = 30;

interface DictateButtonProps {
  language: LanguageCode;
  sessionId?: string;
  outputRules?: string;
  onResult: (text: string, result: DictateResult) => void;
  compact?: boolean;
  label?: string;
  className?: string;
}

/**
 * Push-to-talk Sarvam Dictate button (<=30s recording timer, 16 kHz mono WAV upload,
 * cleaned text vs raw transcript preview, and dynamic trip vocabulary badge).
 */
export function DictateButton({
  language,
  sessionId,
  outputRules,
  onResult,
  compact = false,
  label = 'Dictate',
  className = '',
}: DictateButtonProps) {
  const [phase, setPhase] = useState<'idle' | 'recording' | 'uploading'>('idle');
  const [elapsed, setElapsed] = useState(0);
  const [preview, setPreview] = useState<DictateResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const recorderRef = useRef<ActiveClipRecorder | null>(null);
  const timerRef = useRef<number | null>(null);
  const autoStopRef = useRef<number | null>(null);
  const attemptRef = useRef(0);
  const startingRef = useRef(false);

  const clearTimers = () => {
    if (timerRef.current) window.clearInterval(timerRef.current);
    if (autoStopRef.current) window.clearTimeout(autoStopRef.current);
    timerRef.current = null;
    autoStopRef.current = null;
  };

  useEffect(() => {
    const onClaim = (event: Event) => {
      const source = (event as CustomEvent<{ source?: string }>).detail?.source;
      if (source && source !== 'dictate') {
        attemptRef.current += 1;
        startingRef.current = false;
        clearTimers();
        recorderRef.current?.cancel();
        recorderRef.current = null;
        setPhase('idle');
        setElapsed(0);
      }
    };
    window.addEventListener('safar:voice-claim', onClaim);
    return () => {
      window.removeEventListener('safar:voice-claim', onClaim);
      attemptRef.current += 1;
      startingRef.current = false;
      clearTimers();
      recorderRef.current?.cancel();
      recorderRef.current = null;
    };
  }, []);

  const stopAndUpload = async () => {
    const rec = recorderRef.current;
    if (!rec) return;
    const uploadAttempt = ++attemptRef.current;
    startingRef.current = false;
    recorderRef.current = null;
    clearTimers();
    setPhase('uploading');
    setError(null);

    try {
      const clip = await rec.stop();
      if (uploadAttempt !== attemptRef.current) return;
      const res = await submitDictation(clip.blob, language, {
        sessionId,
        outputRules,
        filename: clip.filename,
      });
      if (uploadAttempt !== attemptRef.current) return;
      if (!res.ok) {
        setError(res.error);
        setPhase('idle');
        return;
      }
      setPreview(res.data);
      setPhase('idle');
    } catch (err) {
      if (uploadAttempt !== attemptRef.current) return;
      setError(err instanceof Error ? err.message : 'Dictation failed.');
      setPhase('idle');
    }
  };

  const startRecording = async () => {
    if (startingRef.current || recorderRef.current || phase !== 'idle') return;
    if (!isMediaRecorderSupported()) {
      setError('Microphone recording is unavailable in this browser.');
      return;
    }
    window.dispatchEvent(new CustomEvent('safar:voice-claim', { detail: { source: 'dictate' } }));
    const attempt = ++attemptRef.current;
    startingRef.current = true;
    setPreview(null);
    setError(null);
    setElapsed(0);
    try {
      const rec = await startClipRecorder();
      if (attempt !== attemptRef.current) {
        rec.cancel();
        return;
      }
      recorderRef.current = rec;
      setPhase('recording');
      timerRef.current = window.setInterval(() => {
        setElapsed((prev) => Math.min(MAX_DICTATE_SECONDS, prev + 1));
      }, 1000);
      autoStopRef.current = window.setTimeout(() => {
        void stopAndUpload();
      }, MAX_DICTATE_SECONDS * 1000);
    } catch (err) {
      if (attempt !== attemptRef.current) return;
      setError(
        err instanceof Error && err.message.toLowerCase().includes('denied')
          ? 'Microphone permission denied.'
          : 'Could not start microphone for dictation.',
      );
      setPhase('idle');
    } finally {
      if (attempt === attemptRef.current) {
        startingRef.current = false;
      }
    }
  };

  const cancelRecording = () => {
    attemptRef.current += 1;
    startingRef.current = false;
    clearTimers();
    recorderRef.current?.cancel();
    recorderRef.current = null;
    setPhase('idle');
    setElapsed(0);
  };

  const applyText = (value: string) => {
    const clean = value.trim();
    if (clean && preview) {
      onResult(clean, preview);
    }
    setPreview(null);
  };

  return (
    <div className={`relative inline-flex items-center ${className}`}>
      {phase === 'recording' ? (
        <div className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-danger)]/50 bg-[var(--color-danger-soft)] px-2.5 text-[0.72rem] font-medium text-[var(--color-danger-text)]">
          <span className="h-2 w-2 animate-pulse rounded-full bg-[var(--color-danger)]" aria-hidden="true" />
          <span className="font-meta tabular-nums">
            {elapsed}s/{MAX_DICTATE_SECONDS}s
          </span>
          <button
            type="button"
            onClick={() => void stopAndUpload()}
            aria-label="Finish dictation"
            title="Stop and transcribe"
            className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-[var(--color-ink)] text-[var(--color-paper-raised)]"
          >
            <Square className="h-2.5 w-2.5 fill-current" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={cancelRecording}
            aria-label="Cancel dictation"
            title="Cancel"
            className="inline-flex h-5 w-5 items-center justify-center rounded-full hover:bg-[var(--color-paper-raised)]"
          >
            <X className="h-3 w-3" aria-hidden="true" />
          </button>
        </div>
      ) : phase === 'uploading' ? (
        <span className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-surface)] px-2.5 text-[0.72rem] text-[var(--color-ink-secondary)]">
          <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--color-accent-text)]" aria-hidden="true" />
          {!compact && <span>Cleaning…</span>}
        </span>
      ) : (
        <button
          type="button"
          onClick={() => void startRecording()}
          title="Sarvam Dictate — speak up to 30s for cleaned text with trip vocabulary"
          aria-label={label}
          className={
            compact
              ? 'inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-[var(--color-ink-secondary)] transition-colors hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]'
              : 'inline-flex h-8 shrink-0 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-3 text-[0.78rem] font-medium text-[var(--color-ink)] transition-colors hover:border-[var(--color-ink)]'
          }
        >
          <Mic className="h-3.5 w-3.5" aria-hidden="true" />
          {!compact && <span>{label}</span>}
        </button>
      )}

      <AnimatePresence>
        {(preview || error) && (
          <motion.div
            initial={{ opacity: 0, y: 6, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 4, scale: 0.98 }}
            transition={{ duration: 0.16 }}
            role="dialog"
            aria-label="Dictation result"
            className="absolute bottom-[calc(100%+8px)] right-0 z-[var(--z-popover)] w-[290px] max-w-[85vw] rounded-[var(--radius-lg)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] p-3 text-left shadow-[var(--shadow-float)]"
          >
            {error ? (
              <div className="flex items-start justify-between gap-2 text-[0.78rem] text-[var(--color-danger-text)]">
                <span>{error}</span>
                <button
                  type="button"
                  onClick={() => setError(null)}
                  aria-label="Dismiss dictation error"
                  className="shrink-0 text-[var(--color-muted)] hover:text-[var(--color-ink)]"
                >
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            ) : (
              preview && (
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-eyebrow text-[0.58rem] text-[var(--color-muted)]">
                      Dictate · {preview.language_code || language}
                    </span>
                    <button
                      type="button"
                      onClick={() => setPreview(null)}
                      aria-label="Close dictation preview"
                      className="text-[var(--color-muted)] hover:text-[var(--color-ink)]"
                    >
                      <X className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>

                  <div>
                    <p className="text-[0.66rem] font-medium text-[var(--color-muted)]">Cleaned</p>
                    <p className="mt-0.5 text-[0.83rem] font-medium leading-snug text-[var(--color-ink)]">
                      {preview.text || preview.transcript}
                    </p>
                  </div>

                  {preview.transcript && preview.transcript !== preview.text && (
                    <div className="rounded-[var(--radius-sm)] bg-[var(--color-surface)] px-2.5 py-1.5">
                      <p className="text-[0.64rem] text-[var(--color-muted)]">Raw transcript</p>
                      <p className="text-[0.75rem] text-[var(--color-ink-secondary)]">
                        {preview.transcript}
                      </p>
                    </div>
                  )}

                  {preview.vocabulary_used?.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      <span className="font-eyebrow text-[0.54rem] text-[var(--color-muted)] self-center mr-0.5">
                        Vocab:
                      </span>
                      {preview.vocabulary_used.slice(0, 6).map((word) => (
                        <span
                          key={word}
                          className="rounded-[var(--radius-full)] border border-[var(--color-forest)]/30 bg-[var(--color-forest-soft)] px-2 py-0.5 text-[0.64rem] font-medium text-[var(--color-forest-text)]"
                        >
                          {word}
                        </span>
                      ))}
                    </div>
                  )}

                  <div className="flex items-center justify-end gap-2 border-t border-[var(--color-border)] pt-2">
                    {preview.transcript && preview.transcript !== preview.text && (
                      <button
                        type="button"
                        onClick={() => applyText(preview.transcript)}
                        className="rounded-[var(--radius-full)] border border-[var(--color-border-strong)] px-2.5 py-1 text-[0.72rem] text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]"
                      >
                        Use raw
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => applyText(preview.text || preview.transcript)}
                      className="inline-flex items-center gap-1 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-3 py-1 text-[0.72rem] font-medium text-[var(--color-paper-raised)] hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)]"
                    >
                      <Check className="h-3 w-3" aria-hidden="true" />
                      Insert
                    </button>
                  </div>
                </div>
              )
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
