import { Globe, Headphones, Mic, MicOff, PhoneOff, ShieldCheck, Volume2 } from 'lucide-react';
import { SUPPORTED_LANGUAGES, type LanguageCode } from '../constants/languages';
import type { VoiceHarnessControls } from '../voice_harness';
import { VoiceConciergeButton } from './VoiceConciergeButton';

export type Controls = VoiceHarnessControls;

const labels: Record<Controls['phase'], string> = {
  connecting: 'Starting voice…',
  listening: 'Listening…',
  capturing: 'I’m listening…',
  thinking: 'Thinking…',
  speaking: 'Speaking · interrupt anytime',
};

export function VoiceControls({
  voice,
  sessionId,
}: {
  voice: Controls;
  sessionId?: string;
}) {
  const Icon = voice.muted ? MicOff : Mic;
  const usingHeadphones = voice.audioMode === 'headphones';

  return (
    <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1 rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-1 text-xs text-[var(--color-ink)]">
      <span role="status" className="flex items-center gap-2">
        <span
          className={`h-2 w-2 rounded-full ${
            voice.muted
              ? 'bg-stone-400'
              : voice.phase === 'speaking'
                ? 'bg-[var(--color-accent)]'
                : 'animate-pulse bg-emerald-600'
          }`}
        />
        {voice.muted && voice.phase === 'listening' ? 'Mic muted' : labels[voice.phase]}
      </span>

      {voice.activeJobs > 0 && (
        <span className="rounded-full bg-[var(--color-accent-soft)] px-2 py-0.5 text-[0.68rem] font-medium text-[var(--color-accent-text)]">
          Updating trip…
        </span>
      )}

      {voice.backchannelTone && (
        <span className="rounded-full border border-[var(--color-border)] bg-[var(--color-paper-raised)] px-2 py-0.5 text-[0.68rem] text-[var(--color-ink-secondary)]">
          tone: {voice.backchannelTone}
        </span>
      )}

      {voice.echoBlocked && (
        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[0.68rem] text-emerald-800">
          <ShieldCheck size={12} aria-hidden /> echo filtered
        </span>
      )}

      {voice.phase !== 'connecting' && (
        <>
          <label className="inline-flex min-h-8 items-center gap-1 rounded-full border border-[var(--color-border)] bg-[var(--color-paper-raised)] px-2 text-[var(--color-ink-secondary)]">
            <Globe size={12} aria-hidden />
            <select
              value={voice.language}
              onChange={(e) => voice.setLanguage(e.target.value as LanguageCode)}
              aria-label="Voice language"
              className="bg-transparent text-[0.72rem] font-medium text-[var(--color-ink)] focus:outline-none"
            >
              {SUPPORTED_LANGUAGES.map((lang) => (
                <option key={lang.code} value={lang.code}>
                  {lang.nativeName} · {lang.name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            onClick={() => voice.setAudioMode(usingHeadphones ? 'speakers' : 'headphones')}
            aria-pressed={usingHeadphones}
            title={
              usingHeadphones
                ? 'Headphones mode (instant barge-in)'
                : 'Speakers mode (echo cancellation active)'
            }
            className="inline-flex min-h-8 items-center gap-1 rounded-full border border-[var(--color-border)] bg-[var(--color-paper-raised)] px-2 font-medium text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]"
          >
            {usingHeadphones ? <Headphones size={13} aria-hidden /> : <Volume2 size={13} aria-hidden />}
            {usingHeadphones ? 'Headphones' : 'Speakers'}
          </button>
          <button
            type="button"
            onClick={voice.mute}
            aria-pressed={voice.muted}
            className="inline-flex min-h-9 items-center gap-1 font-medium"
          >
            <Icon size={15} aria-hidden /> {voice.muted ? 'Unmute' : 'Mute'}
          </button>
        </>
      )}

      {sessionId && (
        <VoiceConciergeButton
          sessionId={sessionId}
          language={voice.language}
          compact
        />
      )}

      <button
        type="button"
        onClick={voice.end}
        className="inline-flex min-h-9 items-center gap-1 font-medium text-red-700"
      >
        <PhoneOff size={15} aria-hidden /> End voice
      </button>
    </div>
  );
}
