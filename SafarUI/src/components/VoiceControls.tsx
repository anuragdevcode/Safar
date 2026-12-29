import { Headphones, Mic, MicOff, PhoneOff, Volume2 } from 'lucide-react';
import type { VoiceHarnessControls } from '../voice_harness';

export type Controls = VoiceHarnessControls;

const labels: Record<Controls['phase'], string> = {
  connecting: 'Starting…',
  listening: 'Listening',
  capturing: 'Listening',
  thinking: 'Thinking',
  speaking: 'Speaking',
};

/**
 * Stable, single-row voice toolbar.
 * Keeps transient telemetry (echo filtering, backchannel tone, job counts) out of
 * the layout so the control never jumps or wraps while a conversation is active.
 */
export function VoiceControls({ voice }: { voice: Controls }) {
  const Icon = voice.muted ? MicOff : Mic;
  const usingHeadphones = voice.audioMode === 'headphones';
  const muted = voice.muted && (voice.phase === 'listening' || voice.phase === 'capturing');
  const label = muted
    ? 'Muted'
    : voice.phase === 'listening' || voice.phase === 'capturing'
      ? voice.activeJobs > 0
        ? 'Updating…'
        : labels[voice.phase]
      : labels[voice.phase];

  return (
    <div
      role="toolbar"
      aria-label="Voice controls"
      className="mx-auto flex h-9 w-fit max-w-full items-center gap-1 rounded-full border border-[var(--color-border)] bg-[var(--color-surface)] px-2 text-[0.7rem] text-[var(--color-ink)]"
    >
      <span role="status" className="flex w-[5.25rem] shrink-0 items-center gap-1.5 pl-0.5">
        <span
          aria-hidden="true"
          className={`h-1.5 w-1.5 shrink-0 rounded-full ${
            voice.muted
              ? 'bg-stone-400'
              : voice.phase === 'speaking' || voice.activeJobs > 0
                ? 'bg-[var(--color-accent)]'
                : 'bg-emerald-600'
          }`}
        />
        <span className="truncate font-medium">{label}</span>
      </span>

      {voice.phase !== 'connecting' && (
        <>
          <span aria-hidden="true" className="mx-0.5 h-4 w-px shrink-0 bg-[var(--color-border)]" />
          <button
            type="button"
            onClick={voice.mute}
            aria-pressed={voice.muted}
            aria-label={voice.muted ? 'Unmute microphone' : 'Mute microphone'}
            title={voice.muted ? 'Unmute' : 'Mute'}
            className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-[var(--color-ink-secondary)] transition-colors hover:bg-[var(--color-paper-raised)] hover:text-[var(--color-ink)]"
          >
            <Icon size={14} aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={() => voice.setAudioMode(usingHeadphones ? 'speakers' : 'headphones')}
            aria-pressed={usingHeadphones}
            aria-label={usingHeadphones ? 'Switch to speakers' : 'Switch to headphones'}
            title={
              usingHeadphones
                ? 'Headphones mode — tap to use speakers'
                : 'Speakers mode — tap to use headphones'
            }
            className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-[var(--color-ink-secondary)] transition-colors hover:bg-[var(--color-paper-raised)] hover:text-[var(--color-ink)]"
          >
            {usingHeadphones ? (
              <Headphones size={14} aria-hidden="true" />
            ) : (
              <Volume2 size={14} aria-hidden="true" />
            )}
          </button>
        </>
      )}

      <button
        type="button"
        onClick={voice.end}
        aria-label="End voice"
        title="End voice"
        className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-red-700 transition-colors hover:bg-red-50"
      >
        <PhoneOff size={14} aria-hidden="true" />
      </button>
    </div>
  );
}
