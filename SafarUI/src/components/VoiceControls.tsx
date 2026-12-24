import { Mic, MicOff, PhoneOff } from 'lucide-react';
import type { VoiceState } from '../services/voiceSession';

export interface Controls extends VoiceState {
  label: string;
  end: () => void;
  mute: () => void;
}

const labels = {
  connecting: 'Starting voice…',
  listening: 'Listening…',
  capturing: 'I’m listening…',
  transcribing: 'Transcribing…',
  thinking: 'Thinking…',
  preparing: 'Getting ready to speak…',
  speaking: 'Speaking · interrupt anytime',
};

export function VoiceControls({ voice }: { voice: Controls }) {
  const Icon = voice.muted ? MicOff : Mic;
  return (
    <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1 rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-1 text-xs text-[var(--color-ink)]">
      <span role="status" className="flex items-center gap-2">
        <span className={`h-2 w-2 rounded-full ${voice.muted ? 'bg-stone-400' : 'animate-pulse bg-emerald-600'}`} />
        {voice.muted && voice.phase === 'listening' ? 'Mic muted' : labels[voice.phase]}
      </span>
      {voice.phase !== 'connecting' && (
        <button type="button" onClick={voice.mute} aria-pressed={voice.muted}
          className="inline-flex min-h-9 items-center gap-1 font-medium">
          <Icon size={15} aria-hidden /> {voice.muted ? 'Unmute' : 'Mute'}
        </button>
      )}
      <button type="button" onClick={voice.end}
        className="inline-flex min-h-9 items-center gap-1 font-medium text-red-700">
        <PhoneOff size={15} aria-hidden /> End voice
      </button>
    </div>
  );
}
