import { useRef, useState } from 'react';
import { motion } from 'motion/react';
import { ArrowUpRight, ImagePlus, Link2, Mic, Send, TrendingUp } from 'lucide-react';
import { VoiceControls, type Controls } from './VoiceControls';
import { VoiceCompanion } from './VoiceCompanion';
import { SafarLogo } from './SafarLogo';
import type { CompanionState } from '../types/trip';

interface ArrivalCanvasProps {
  companionState: CompanionState;
  amplitude: number;
  liveTranscript: string;
  latestReply: string;
  inputValue: string;
  onInputChange: (val: string) => void;
  onSubmitText: (text: string) => void;
  voice: Controls | null;
  onToggleMic: () => void;
  onUploadInspiration: (file: File) => void;
  onSubmitLink: (url: string) => void;
  errorBanner: string | null;
  onDismissError: () => void;
  voiceSupported: boolean;
}

const STARTERS = [
  { label: 'Plan a trip to Rishikesh', prompt: "We're planning a trip to Rishikesh." },
  { label: '₹6,000 and a free weekend', prompt: 'I have ₹6,000 and a free weekend. Where should I go?' },
  { label: 'Coast inspiration link', prompt: 'https://safar.example/gokarna-cliff-trail-beach' },
];

export function ArrivalCanvas({
  companionState,
  amplitude,
  liveTranscript,
  latestReply,
  inputValue,
  onInputChange,
  onSubmitText,
  voice,
  onToggleMic,
  onUploadInspiration,
  onSubmitLink,
  errorBanner,
  onDismissError,
  voiceSupported,
}: ArrivalCanvasProps) {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [linkMode, setLinkMode] = useState(false);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = inputValue.trim();
    if (!trimmed) return;
    if (linkMode || /^https?:\/\//i.test(trimmed)) {
      onSubmitLink(trimmed);
      setLinkMode(false);
    } else {
      onSubmitText(trimmed);
    }
    onInputChange('');
  };

  return (
    <motion.section
      key="arrival-canvas"
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -16, scale: 0.985 }}
      transition={{ duration: 0.42, ease: [0.22, 1, 0.36, 1] }}
      className="safar-sunwash relative flex min-h-[100dvh] w-full flex-col items-center justify-center overflow-hidden px-5 pb-14 pt-8"
    >
      {/* Delicate hairline compass rings & editorial dashed arc inspired by Safar brand mockups */}
      <svg
        viewBox="0 0 1120 680"
        preserveAspectRatio="xMidYMid slice"
        className="pointer-events-none absolute inset-0 h-full w-full opacity-55"
        aria-hidden="true"
      >
        <g fill="none" stroke="var(--color-ink)" strokeOpacity="0.14" strokeWidth="1">
          <circle cx="560" cy="340" r="196" />
          <circle cx="560" cy="340" r="286" strokeDasharray="2 7" />
          <circle cx="560" cy="340" r="392" strokeOpacity="0.09" />
          <line x1="560" y1="126" x2="560" y2="144" />
          <line x1="560" y1="536" x2="560" y2="554" />
          <line x1="346" y1="340" x2="364" y2="340" />
          <line x1="756" y1="340" x2="774" y2="340" />
        </g>
        <path
          d="M110 560 C290 540, 390 420, 560 340 S860 155, 1020 130"
          fill="none"
          stroke="var(--color-ink)"
          strokeOpacity="0.14"
          strokeWidth="1.25"
          strokeDasharray="4 7"
        />
        <circle cx="110" cy="560" r="4.5" fill="var(--color-ink)" fillOpacity="0.28" />
        <circle cx="1020" cy="130" r="5" fill="var(--color-canvas)" stroke="var(--color-ink)" strokeOpacity="0.32" strokeWidth="1.5" />
      </svg>

      {/* Subtle corner editorial index marks removed for a cleaner Arrival canvas */}

      <div className="relative z-10 flex w-full max-w-[620px] flex-col items-center text-center">
        {/* Centered Brand Wordmark & AI Travel Agent eyebrow */}
        <div className="mb-3 flex flex-col items-center gap-1.5 text-[var(--color-ink)]">
          <SafarLogo size="sm" />
          <span className="font-eyebrow text-[var(--color-ink-secondary)]">
            Your AI Travel Agent
          </span>
        </div>

        {/* High-contrast editorial serif arrival headline */}
        <h1
          className="font-editorial leading-[0.98] text-[var(--color-ink)] mb-2"
          style={{ fontSize: 'var(--text-display)' }}
        >
          Where to next?
        </h1>
        <p className="mb-7 max-w-[44ch] text-[0.9375rem] text-[var(--color-ink-secondary)]">
          Tell me what kind of trip you’re dreaming of.
        </p>

        {/* Beloved glossy frosted-glass Voice Companion compass — UNCHANGED component */}
        <motion.div layoutId="safar-voice-companion" className="mb-4">
          <VoiceCompanion
            state={companionState}
            size="hero"
            amplitude={amplitude}
            onClick={onToggleMic}
            ariaLabel={voice?.label ?? 'Start voice mode'}
          />
        </motion.div>

        {/* Live spoken caption or subtle instruction */}
        <div className="min-h-[28px] mb-5 max-w-[46ch]">
          {voice && <VoiceControls voice={voice} />}
          {liveTranscript ? (
            <motion.p
              key={liveTranscript}
              initial={{ opacity: 0.4 }}
              animate={{ opacity: 1 }}
              className="text-[1.05rem] font-medium text-[var(--color-ink)] leading-snug"
            >
              “{liveTranscript}”
            </motion.p>
          ) : latestReply ? (
            <p className="mt-2 text-sm leading-relaxed text-[var(--color-ink)]">{latestReply}</p>
          ) : !voice && (
            <p className="text-[0.875rem] text-[var(--color-ink-secondary)]">
              {companionState === 'listening'
                ? 'Listening — speak naturally about where you want to go.'
                : voiceSupported
                  ? 'Tap the compass for a hands-free conversation, or type below.'
                  : 'Voice capture unavailable here — type naturally or pick a starter.'}
            </p>
          )}
        </div>

        {/* Recovery banner if microphone blocked or offline */}
        {errorBanner && (
          <div
            role="status"
            className="mb-4 flex w-full max-w-[520px] items-start justify-between gap-3 rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-3.5 py-2.5 text-left text-[0.8125rem] text-[var(--color-warning)]"
          >
            <span>{errorBanner}</span>
            <button
              type="button"
              onClick={onDismissError}
              className="shrink-0 font-medium underline underline-offset-2"
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Warm ivory frosted input dock with obsidian circular mic button */}
        <form
          onSubmit={handleSubmit}
          className="safar-glass-strong flex w-full max-w-[540px] items-center gap-2 rounded-[var(--radius-full)] p-1.5 focus-within:border-[var(--color-ink)]"
        >
          <button
            type="button"
            onClick={onToggleMic}
            aria-label={voice?.label ?? 'Start voice mode'}
            className={`inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full transition-colors ${
              companionState === 'listening'
                ? 'bg-[var(--color-ink)] text-[var(--color-accent)] ring-2 ring-[var(--color-accent)]'
                : 'bg-[var(--color-accent)] text-[var(--color-accent-ink)] hover:bg-[var(--color-accent-hover)]'
            }`}
          >
            <Mic className="h-4 w-4" aria-hidden="true" />
          </button>

          <input
            type="text"
            value={inputValue}
            onChange={(e) => onInputChange(e.target.value)}
            placeholder={
              linkMode
                ? 'Paste a travel link or reel URL...'
                : 'Just ask or say it…'
            }
            aria-label="Conversation input"
            className="h-10 min-w-0 flex-1 bg-transparent px-1.5 text-[0.9375rem] text-[var(--color-ink)] placeholder:text-[var(--color-muted)] focus:outline-none"
          />

          <input
            ref={fileRef}
            type="file"
            accept="image/*"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) onUploadInspiration(file);
              e.target.value = '';
            }}
          />

          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            title="Plan from a destination photo"
            aria-label="Upload inspiration photo"
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-[var(--color-ink-secondary)] transition-colors hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]"
          >
            <ImagePlus className="h-4 w-4" aria-hidden="true" />
          </button>

          <button
            type="button"
            onClick={() => setLinkMode((v) => !v)}
            title="Paste a travel link"
            aria-label="Toggle travel link input"
            className={`inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full transition-colors ${
              linkMode
                ? 'bg-[var(--color-accent-soft)] text-[var(--color-accent-text)]'
                : 'text-[var(--color-ink-secondary)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]'
            }`}
          >
            <Link2 className="h-4 w-4" aria-hidden="true" />
          </button>

          <button
            type="submit"
            disabled={!inputValue.trim()}
            aria-label="Send message"
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[var(--color-surface)] text-[var(--color-ink)] transition-colors hover:bg-[var(--color-ink)] hover:text-[var(--color-paper-raised)] disabled:opacity-40"
          >
            <Send className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </form>

        {/* Quiet editorial starters */}
        <div className="mt-5 flex flex-wrap items-center justify-center gap-x-5 gap-y-2 text-[0.8125rem] text-[var(--color-ink)]/80">
          {STARTERS.map((s) => (
            <button
              key={s.label}
              type="button"
              onClick={() =>
                s.prompt.startsWith('http') ? onSubmitLink(s.prompt) : onSubmitText(s.prompt)
              }
              className="group inline-flex items-center gap-1 border-b border-[var(--color-ink)]/20 pb-0.5 transition-colors hover:border-[var(--color-ink)] hover:text-[var(--color-ink)]"
            >
              <span>{s.label}</span>
              <ArrowUpRight className="h-3.5 w-3.5 opacity-60 group-hover:opacity-100" aria-hidden="true" />
            </button>
          ))}
        </div>

        {/* Trending inspiration chip */}
        <div className="mt-9">
          <button
            type="button"
            onClick={() => onSubmitText('Plan a trip to Japan.')}
            className="safar-glass inline-flex items-center gap-2 rounded-[var(--radius-full)] px-4 py-2 text-[0.8125rem] text-[var(--color-ink-secondary)] transition-colors hover:border-[var(--color-ink)] hover:text-[var(--color-ink)]"
          >
            <TrendingUp className="h-3.5 w-3.5 text-[var(--color-forest-text)]" aria-hidden="true" />
            <span className="font-eyebrow text-[0.6rem] text-[var(--color-muted)]">Trending</span>
            <span className="font-medium text-[var(--color-ink)]">Trip to Japan</span>
          </button>
        </div>
      </div>
    </motion.section>
  );
}
