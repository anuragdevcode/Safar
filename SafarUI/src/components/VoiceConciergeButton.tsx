import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { Loader2, Mic, MicOff, Phone, PhoneOff, X } from 'lucide-react';
import type { LanguageCode } from '../constants/languages';
import {
  fetchVoiceAgentSession,
  type VoiceAgentSession,
} from '../services/sarvamProducts';

const IN_SAMPLE_RATE = 16_000;
const OUT_SAMPLE_RATE = 22_050;
const CHUNK_SAMPLES = 480; // 30 ms at 16 kHz
const JITTER_AHEAD_SEC = 0.3;
const CONNECT_TIMEOUT_MS = 15_000;
const CAPTURE_WORKLET = `registerProcessor("safar-samvaad-capture", class extends AudioWorkletProcessor {
  process(inputs) {
    const ch = inputs[0]?.[0];
    if (ch) this.port.postMessage(ch.slice(0));
    return true;
  }
});`;

function bytesToBase64(bytes: Uint8Array): string {
  let raw = '';
  for (let i = 0; i < bytes.length; i++) raw += String.fromCharCode(bytes[i]);
  return btoa(raw);
}

function pcmBase64ToFloat32(b64: string): Float32Array<ArrayBuffer> {
  let binary: string;
  try {
    binary = atob(b64);
  } catch {
    return new Float32Array(0);
  }
  let bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  if (
    bytes.length > 44 &&
    bytes[0] === 0x52 && // R
    bytes[1] === 0x49 && // I
    bytes[2] === 0x46 && // F
    bytes[3] === 0x46 // F
  ) {
    bytes = bytes.slice(44);
  }
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const out = new Float32Array(bytes.byteLength >> 1);
  for (let i = 0; i < out.length; i++) out[i] = view.getInt16(i * 2, true) / 32768;
  return out;
}

interface SamvaadServerMessage {
  type?: string;
  event_id?: string | number;
  audio_base64?: string;
  sample_rate?: number;
  role?: string;
  content?: string;
  transcript?: string;
  text?: string;
  message?: string;
}

interface VoiceConciergeButtonProps {
  sessionId: string;
  language: LanguageCode;
  onStartDualBrainVoice?: () => void;
  compact?: boolean;
  className?: string;
}

/**
 * Live two-way Samvaad Voice Agents call client (`GET /api/voice-agent/session`).
 * Streams 16 kHz Int16 PCM mic chunks over AudioWorklet and plays 22.05 kHz
 * jitter-buffered audio responses with barge-in interrupt support.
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
  const [callPhase, setCallPhase] = useState<'connecting' | 'listening' | 'looking' | 'speaking'>('connecting');
  const [session, setSession] = useState<VoiceAgentSession | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [muted, setMuted] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [liveNote, setLiveNote] = useState('');

  const wsRef = useRef<WebSocket | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const inCtxRef = useRef<AudioContext | null>(null);
  const outCtxRef = useRef<AudioContext | null>(null);
  const timerRef = useRef<number | null>(null);
  const connectTimerRef = useRef<number | null>(null);
  const limitTimerRef = useRef<number | null>(null);
  const settleTimerRef = useRef<number | null>(null);
  const playingRef = useRef<Set<AudioBufferSourceNode>>(new Set());
  const nextPlayAtRef = useRef(0);
  const spokenToRef = useRef(0);
  const calmSecRef = useRef(0);
  const mutedRef = useRef(false);
  const overRef = useRef(true);
  const readyRef = useRef(false);
  const callAttemptRef = useRef(0);
  const connectingRef = useRef(false);

  const hush = () => {
    for (const node of playingRef.current) {
      try {
        node.stop();
      } catch {
        // Node may already have ended.
      }
    }
    playingRef.current.clear();
    nextPlayAtRef.current = 0;
    spokenToRef.current = 0;
    calmSecRef.current = 0;
    if (settleTimerRef.current) {
      window.clearTimeout(settleTimerRef.current);
      settleTimerRef.current = null;
    }
  };

  const hangup = () => {
    callAttemptRef.current += 1;
    connectingRef.current = false;
    overRef.current = true;
    readyRef.current = false;
    if (timerRef.current) window.clearInterval(timerRef.current);
    if (connectTimerRef.current) window.clearTimeout(connectTimerRef.current);
    if (limitTimerRef.current) window.clearTimeout(limitTimerRef.current);
    timerRef.current = null;
    connectTimerRef.current = null;
    limitTimerRef.current = null;
    hush();
    wsRef.current?.close();
    wsRef.current = null;
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    if (inCtxRef.current && inCtxRef.current.state !== 'closed') {
      void inCtxRef.current.close();
    }
    if (outCtxRef.current && outCtxRef.current.state !== 'closed') {
      void outCtxRef.current.close();
    }
    inCtxRef.current = null;
    outCtxRef.current = null;
    mutedRef.current = false;
    setMuted(false);
    setSeconds(0);
  };

  useEffect(() => {
    const onClaim = (event: Event) => {
      const source = (event as CustomEvent<{ source?: string }>).detail?.source;
      if (source && source !== 'concierge') {
        hangup();
        setOpen(false);
        setStatus('idle');
      }
    };
    window.addEventListener('safar:voice-claim', onClaim);
    return () => {
      window.removeEventListener('safar:voice-claim', onClaim);
      hangup();
    };
  }, []);

  const connectCall = async () => {
    if (connectingRef.current) return;
    window.dispatchEvent(new CustomEvent('safar:voice-claim', { detail: { source: 'concierge' } }));
    hangup();
    const attempt = ++callAttemptRef.current;
    connectingRef.current = true;
    overRef.current = false;
    readyRef.current = false;
    setOpen(true);
    setStatus('loading');
    setCallPhase('connecting');
    setError(null);
    setLiveNote('');

    // Create/resume AudioContexts synchronously inside the tap gesture for iOS Safari/WKWebView.
    let inCtx: AudioContext | null = null;
    let outCtx: AudioContext | null = null;
    const cleanupAudioContexts = () => {
      if (inCtx && inCtx.state !== 'closed') void inCtx.close().catch(() => {});
      if (outCtx && outCtx.state !== 'closed') void outCtx.close().catch(() => {});
      if (inCtxRef.current === inCtx) inCtxRef.current = null;
      if (outCtxRef.current === outCtx) outCtxRef.current = null;
    };

    try {
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!AudioCtx) {
        setError('Web Audio is not supported in this browser.');
        setStatus('error');
        return;
      }
      inCtx = new AudioCtx();
      outCtx = new AudioCtx({ sampleRate: OUT_SAMPLE_RATE });
      inCtxRef.current = inCtx;
      outCtxRef.current = outCtx;
      void inCtx.resume().catch(() => {});
      void outCtx.resume().catch(() => {});

      const res = await fetchVoiceAgentSession(sessionId, language);
      if (attempt !== callAttemptRef.current || overRef.current) {
        cleanupAudioContexts();
        return;
      }
      if (!res.ok) {
        cleanupAudioContexts();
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
        cleanupAudioContexts();
        setStatus('unconfigured');
        return;
      }

      let mic: MediaStream;
      try {
        mic = await navigator.mediaDevices.getUserMedia({
          audio: {
            channelCount: 1,
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          },
        });
      } catch {
        cleanupAudioContexts();
        if (attempt !== callAttemptRef.current || overRef.current) return;
        setError('Allow microphone access to start the Samvaad call.');
        setStatus('error');
        return;
      }

      if (attempt !== callAttemptRef.current || overRef.current) {
        mic.getTracks().forEach((t) => t.stop());
        cleanupAudioContexts();
        return;
      }

      streamRef.current = mic;

      const sendClient = (type: string, extra: Record<string, unknown>) => {
        if (wsRef.current?.readyState === WebSocket.OPEN && !overRef.current) {
          wsRef.current.send(
            JSON.stringify({
              type,
              origin: 'client',
              timestamp: Date.now() / 1000,
              ...extra,
            }),
          );
        }
      };

      const workletUrl = URL.createObjectURL(
        new Blob([CAPTURE_WORKLET], { type: 'application/javascript' }),
      );
      await inCtx.audioWorklet
        .addModule(workletUrl)
        .finally(() => URL.revokeObjectURL(workletUrl));

      if (attempt !== callAttemptRef.current || overRef.current) {
        mic.getTracks().forEach((t) => t.stop());
        cleanupAudioContexts();
        return;
      }

      const ws = new WebSocket(res.data.url);
      wsRef.current = ws;

      const source = inCtx.createMediaStreamSource(mic);
      const tap = new AudioWorkletNode(inCtx, 'safar-samvaad-capture');
      const silent = inCtx.createGain();
      silent.gain.value = 0;

      const step = inCtx.sampleRate / IN_SAMPLE_RATE;
      let at = 0;
      let last = 0;
      let chunk = new DataView(new ArrayBuffer(CHUNK_SAMPLES * 2));
      let count = 0;

      tap.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
        if (overRef.current || ws.readyState !== WebSocket.OPEN) return;
        for (; at < data.length; at += step) {
          const i = Math.floor(at);
          const prev = i > 0 ? data[i - 1] : last;
          const sample = mutedRef.current ? 0 : prev + (data[i] - prev) * (at - i);
          chunk.setInt16(count++ * 2, Math.max(-1, Math.min(1, sample)) * 32767, true);
          if (count === CHUNK_SAMPLES) {
            sendClient('client.media.audio_chunk', {
              audio_base64: bytesToBase64(new Uint8Array(chunk.buffer)),
              format: 'audio/wav',
              sample_rate: IN_SAMPLE_RATE,
            });
            chunk = new DataView(new ArrayBuffer(CHUNK_SAMPLES * 2));
            count = 0;
          }
        }
        at -= data.length;
        if (data.length > 0) last = data[data.length - 1];
      };
      source.connect(tap).connect(silent).connect(inCtx.destination);

      const scheduleSettle = (fn: () => void) => {
        if (settleTimerRef.current) window.clearTimeout(settleTimerRef.current);
        const remainingMs = Math.max(0, spokenToRef.current - outCtx!.currentTime) * 1000 + 700;
        settleTimerRef.current = window.setTimeout(() => {
          settleTimerRef.current = null;
          if (!overRef.current) fn();
        }, remainingMs);
      };

      const playChunk = (samples: Float32Array<ArrayBuffer>, sampleRate: number) => {
        if (!samples.length || overRef.current) return;
        let sumSq = 0;
        for (let i = 0; i < samples.length; i++) sumSq += samples[i] * samples[i];
        const faint = Math.sqrt(sumSq / samples.length) < 0.03;
        if (faint && !nextPlayAtRef.current) return;

        const now = outCtx!.currentTime;
        calmSecRef.current = faint ? calmSecRef.current + samples.length / sampleRate : 0;
        const buffer = outCtx!.createBuffer(1, samples.length, sampleRate);
        buffer.copyToChannel(samples, 0);
        if (nextPlayAtRef.current < now) nextPlayAtRef.current = now + JITTER_AHEAD_SEC;

        do {
          const src = outCtx!.createBufferSource();
          src.buffer = buffer;
          src.connect(outCtx!.destination);
          src.onended = () => playingRef.current.delete(src);
          playingRef.current.add(src);
          src.start(nextPlayAtRef.current);
          nextPlayAtRef.current += buffer.duration;
        } while (calmSecRef.current > 0.25 && nextPlayAtRef.current < now + JITTER_AHEAD_SEC);

        if (faint) return;
        spokenToRef.current = nextPlayAtRef.current;
        setCallPhase('speaking');
        scheduleSettle(() => setCallPhase('listening'));
      };

      connectTimerRef.current = window.setTimeout(() => {
        if (!readyRef.current && !overRef.current) {
          setError('Samvaad call timed out while connecting. Please try again.');
          setStatus('error');
          hangup();
        }
      }, CONNECT_TIMEOUT_MS);

      ws.onopen = () => {
        const agentVariables: Record<string, string> = {
          ...(res.data.agent_variables || {}),
          ...(res.data.call_token ? { callback_token: res.data.call_token } : {}),
        };
        sendClient('client.action.interaction_start', {
          agent_variables: agentVariables,
          ...(res.data.initial_language_name
            ? { initial_language_name: res.data.initial_language_name }
            : {}),
        });
        setLiveNote('Connecting audio with Samvaad Travel Concierge…');
      };

      ws.onmessage = (evt) => {
        if (overRef.current || typeof evt.data !== 'string') return;
        let msg: SamvaadServerMessage;
        try {
          msg = JSON.parse(evt.data) as SamvaadServerMessage;
        } catch {
          return;
        }
        const kind = msg.type?.split('.').at(-1);
        if (kind === 'ping') {
          sendClient('client.system.pong', { event_id: msg.event_id });
        } else if (kind === 'interaction_connected') {
          readyRef.current = true;
          if (connectTimerRef.current) window.clearTimeout(connectTimerRef.current);
          connectTimerRef.current = null;
          setStatus('connected');
          setCallPhase('listening');
          setLiveNote('Connected — speak naturally about your trip.');
          timerRef.current = window.setInterval(() => setSeconds((s) => s + 1), 1000);
          const maxSec = res.data.max_duration_seconds || 180;
          limitTimerRef.current = window.setTimeout(() => {
            hangup();
            setStatus('idle');
          }, maxSec * 1000);
        } else if (kind === 'audio_chunk' && msg.audio_base64) {
          playChunk(pcmBase64ToFloat32(msg.audio_base64), msg.sample_rate || OUT_SAMPLE_RATE);
        } else if (kind === 'user_interrupt') {
          hush();
          setCallPhase('listening');
        } else if (kind === 'tool_call') {
          setCallPhase((prev) => (prev === 'speaking' ? prev : 'looking'));
          setLiveNote('Checking your live Safar itinerary & budget…');
        } else if (kind === 'transcription') {
          const text = (msg.content || msg.transcript || msg.text || '').trim();
          if (text) setLiveNote(msg.role === 'user' ? `You: ${text}` : text);
        } else if (kind === 'interaction_end') {
          scheduleSettle(() => {
            hangup();
            setStatus('idle');
          });
        }
      };

      ws.onerror = () => {
        if (overRef.current) return;
        setError('Samvaad call connection dropped.');
        setStatus('error');
        hangup();
      };

      ws.onclose = () => {
        if (connectTimerRef.current) window.clearTimeout(connectTimerRef.current);
        connectTimerRef.current = null;
        if (overRef.current) return;
        if (readyRef.current) {
          scheduleSettle(() => {
            hangup();
            setStatus('idle');
          });
        } else {
          setError('Samvaad call could not connect. Check workspace keys and agent version.');
          setStatus('error');
          hangup();
        }
      };
    } catch {
      if (attempt !== callAttemptRef.current || overRef.current) return;
      setError('Could not initialize Samvaad live audio.');
      setStatus('error');
      hangup();
    } finally {
      if (attempt === callAttemptRef.current) {
        connectingRef.current = false;
      }
    }
  };

  const toggleMute = () => {
    const next = !muted;
    mutedRef.current = next;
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

  const phaseLabel =
    callPhase === 'speaking'
      ? 'Speaking'
      : callPhase === 'looking'
        ? 'Checking trip'
        : callPhase === 'listening'
          ? 'Listening'
          : 'Connecting';

  return (
    <div className={`relative inline-flex ${className}`}>
      <button
        type="button"
        onClick={() => (open && (status === 'connected' || status === 'loading') ? closePanel() : void connectCall())}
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
                  <span>{liveNote || 'Checking Samvaad call session…'}</span>
                </div>
              )}

              {status === 'unconfigured' && (
                <div className="space-y-2.5">
                  <p className="rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-3 py-2 leading-relaxed text-[var(--color-warning)]">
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
                      {phaseLabel} · {seconds}s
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
