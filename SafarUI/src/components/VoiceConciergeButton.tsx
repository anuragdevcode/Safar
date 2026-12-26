import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { Loader2, Mic, MicOff, Phone, PhoneOff, X } from 'lucide-react';
import type { LanguageCode } from '../constants/languages';
import {
  fetchVoiceAgentSession,
  type VoiceAgentSession,
} from '../services/sarvamProducts';

interface VoiceConciergeButtonProps {
  sessionId: string;
  language: LanguageCode;
  onStartDualBrainVoice?: () => void;
  compact?: boolean;
  className?: string;
}

/**
 * Samvaad Voice Agents call mode client (`GET /api/voice-agent/session`).
 * Shows an honest unconfigured fallback pointing users to live Dual-Brain Voice
 * when Samvaad workspace keys are absent.
 */
export function VoiceConciergeButton({
  sessionId,
  language,
  onStartDualBrainVoice,
  compact = false,
  className = '',
}: VoiceConciergeButtonProps) {
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<'idle' | 'loading' | 'unconfigured' | 'connected' | 'error'>('idle');
  const [session, setSession] = useState<VoiceAgentSession | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [muted, setMuted] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [liveNote, setLiveNote] = useState('');

  const wsRef = useRef<WebSocket | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<number | null>(null);

  const hangup = () => {
    if (timerRef.current) window.clearInterval(timerRef.current);
    timerRef.current = null;
    wsRef.current?.close();
    wsRef.current = null;
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    setMuted(false);
    setSeconds(0);
  };

  useEffect(() => hangup, []);

  const connectCall = async () => {
    setOpen(true);
    setStatus('loading');
    setError(null);
    setLiveNote('');

    const res = await fetchVoiceAgentSession(sessionId, language);
    if (!res.ok) {
      if (res.status === 503) {
        setSession({ ready: false, setup_hint: res.error });
        setStatus('unconfigured');
      } else {
        setError(res.error);
        setStatus('error');
      }
      return;
    }

    setSession(res.data);
    if (!res.data.ready || !res.data.url) {
      setStatus('unconfigured');
      return;
    }

    try {
      const ws = new WebSocket(res.data.url);
      wsRef.current = ws;

      ws.onopen = async () => {
        setStatus('connected');
        setLiveNote('Connected to Samvaad Travel Concierge.');
        timerRef.current = window.setInterval(() => setSeconds((s) => s + 1), 1000);
        try {
          const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
          streamRef.current = stream;
        } catch {
          setLiveNote('Call connected without mic permission — audio listening only.');
        }
      };

      ws.onmessage = (evt) => {
        if (typeof evt.data === 'string') {
          try {
            const parsed = JSON.parse(evt.data) as { text?: string; transcript?: string; message?: string };
            const snippet = parsed.transcript || parsed.text || parsed.message;
            if (snippet) setLiveNote(snippet);
          } catch {
            setLiveNote(evt.data.slice(0, 140));
          }
        }
      };

      ws.onerror = () => {
        setError('Samvaad call connection dropped.');
        setStatus('error');
        hangup();
      };

      ws.onclose = () => {
        hangup();
        setStatus((prev) => (prev === 'connected' ? 'idle' : prev));
      };
    } catch {
      setError('Could not open Samvaad WebSocket.');
      setStatus('error');
    }
  };

  const toggleMute = () => {
    const next = !muted;
    setMuted(next);
    streamRef.current?.getAudioTracks().forEach((t) => {
      t.enabled = !next;
    });
  };

  const closePanel = () => {
    hangup();
    setOpen(false);
    setStatus('idle');
  };

  return (
    <div className={`relative inline-flex ${className}`}>
      <button
        type="button"
        onClick={() => (open && status === 'connected' ? closePanel() : void connectCall())}
        aria-label="Samvaad Voice Concierge Call"
        title="Voice Agents (Samvaad) concierge call mode"
        className={`inline-flex h-8 shrink-0 items-center gap-1.5 rounded-[var(--radius-full)] border px-2.5 text-[0.72rem] font-medium transition-colors ${
          status === 'connected'
            ? 'border-[var(--color-forest)] bg-[var(--color-forest)] text-[var(--color-forest-ink)]'
            : 'border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] text-[var(--color-ink)] hover:border-[var(--color-ink)]'
        }`}
      >
        <Phone className="h-3.5 w-3.5" aria-hidden="true" />
        {!compact && <span>{status === 'connected' ? `Call ${seconds}s` : 'Concierge Call'}</span>}
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, y: 6, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 4, scale: 0.98 }}
            transition={{ duration: 0.16 }}
            role="dialog"
            aria-label="Samvaad Voice Concierge"
            className="absolute right-0 top-[calc(100%+8px)] z-[var(--z-popover)] w-[300px] max-w-[88vw] rounded-[var(--radius-lg)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] p-4 text-left shadow-[var(--shadow-float)]"
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <p className="font-eyebrow text-[0.58rem] text-[var(--color-muted)]">
                  Sarvam Voice Agents · Samvaad
                </p>
                <p className="mt-0.5 text-[0.9rem] font-semibold text-[var(--color-ink)]">
                  Concierge Call Mode
                </p>
              </div>
              <button
                type="button"
                onClick={closePanel}
                aria-label="Close concierge dialog"
                className="text-[var(--color-muted)] hover:text-[var(--color-ink)]"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <div className="mt-3 space-y-3 text-[0.78rem]">
              {status === 'loading' && (
                <div className="flex items-center gap-2 text-[var(--color-ink-secondary)]">
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  <span>Checking Samvaad call session…</span>
                </div>
              )}

              {status === 'unconfigured' && (
                <div className="space-y-2.5">
                  <p className="rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-3 py-2 text-[var(--color-warning)] leading-relaxed">
                    Add Samvaad workspace keys to enable call mode — live Dual-Brain Voice is active now.
                  </p>
                  {session?.setup_hint && (
                    <p className="font-meta text-[0.66rem] text-[var(--color-muted)]">
                      {session.setup_hint}
                    </p>
                  )}
                  {onStartDualBrainVoice && (
                    <button
                      type="button"
                      onClick={() => {
                        closePanel();
                        onStartDualBrainVoice();
                      }}
                      className="inline-flex h-8 w-full items-center justify-center gap-1.5 rounded-[var(--radius-full)] bg-[var(--color-ink)] text-[0.75rem] font-medium text-[var(--color-paper-raised)] hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)]"
                    >
                      <Mic className="h-3.5 w-3.5" aria-hidden="true" />
                      Launch Dual-Brain Voice
                    </button>
                  )}
                </div>
              )}

              {status === 'connected' && (
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between font-meta text-[0.7rem] text-[var(--color-forest-text)]">
                    <span className="inline-flex items-center gap-1.5">
                      <span className="h-2 w-2 animate-pulse rounded-full bg-[var(--color-forest)]" />
                      Live · {seconds}s
                    </span>
                    {session?.reference_id && <span>ref {session.reference_id.slice(0, 8)}</span>}
                  </div>
                  {liveNote && (
                    <p className="rounded-[var(--radius-sm)] bg-[var(--color-surface)] px-2.5 py-2 text-[0.75rem] text-[var(--color-ink-secondary)]">
                      {liveNote}
                    </p>
                  )}
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={toggleMute}
                      className="inline-flex h-8 flex-1 items-center justify-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] text-[0.75rem] font-medium text-[var(--color-ink)]"
                    >
                      {muted ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
                      {muted ? 'Unmute' : 'Mute'}
                    </button>
                    <button
                      type="button"
                      onClick={closePanel}
                      className="inline-flex h-8 flex-1 items-center justify-center gap-1.5 rounded-[var(--radius-full)] bg-[var(--color-danger)] text-[0.75rem] font-medium text-white"
                    >
                      <PhoneOff className="h-3.5 w-3.5" />
                      End call
                    </button>
                  </div>
                </div>
              )}

              {status === 'error' && (
                <p className="rounded-[var(--radius-md)] border border-[var(--color-danger)]/35 bg-[var(--color-danger-soft)] px-3 py-2 text-[var(--color-danger-text)]">
                  {error || 'Could not start concierge call.'}
                </p>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
