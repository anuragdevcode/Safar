import { useCallback, useEffect, useRef, useState } from 'react';
import { emitUserIntent, initRealtimeTransport } from './services/intentRouter';
import { speakReply, stopAllSpeech } from './services/sarvam';
import { VoiceSession, type VoiceState } from './services/voiceSession';
import { useSafarStore } from './store/useSafarStore';
import type { CompanionState } from './types/trip';

const current = useSafarStore.getState;
const language = () => current().preferences.profile.preferredLanguage;
const error = (message: string) => current().patchUi({ errorBanner: message });

export function useVoiceMode() {
  const session = useRef<VoiceSession | null>(null);
  const stopText = useRef<(() => void) | undefined>(undefined);
  const [voice, setVoice] = useState<VoiceState | null>(null);

  const end = useCallback(() => {
    session.current?.close();
    stopText.current?.();
    stopText.current = undefined;
  }, []);

  useEffect(() => {
    const listen = (event: Event) => {
      const { turnId, text } = (event as CustomEvent<{turnId: string; text: string}>).detail;
      if (session.current) {
        session.current.reply(turnId, text);
      } else if (current().preferences.profile.ttsEnabled) {
        stopText.current?.();
        stopText.current = speakReply(text, language(),
          () => current().patchAgent({ status: 'speaking' }),
          () => current().patchAgent({ status: current().ui.pendingConfirmation ? 'awaiting_confirmation' : 'idle' }));
      }
    };
    const unsubscribe = useSafarStore.subscribe(({ agent, preferences, trip }, prev) => {
      if (trip.id !== prev.trip.id) end();
      if (!preferences.profile.ttsEnabled && prev.preferences.profile.ttsEnabled) stopText.current?.();
      session.current?.observe(agent.activeTurnId, agent.status === 'error_recovery');
    });
    window.addEventListener('safar:reply', listen);
    window.addEventListener('pagehide', end);
    return () => {
      unsubscribe();
      window.removeEventListener('safar:reply', listen);
      window.removeEventListener('pagehide', end);
      end();
      stopAllSpeech();
    };
  }, [end]);

  const canInterrupt = !!voice && ['thinking', 'preparing', 'speaking'].includes(voice.phase);
  const toggle = () => {
    if (session.current) {
      if (canInterrupt) session.current.interrupt();
      else end();
      return;
    }
    end();
    const { agent, patchUi, patchAgent } = current();
    if (agent.isResearching || ['understanding', 'speaking'].includes(agent.status)) {
      void emitUserIntent('user.turn.cancel');
    }
    patchUi({ errorBanner: null });
    patchAgent({ status: 'idle', liveTranscript: '', error: null });
    const instance = new VoiceSession({
      ready: initRealtimeTransport,
      language,
      error,
      amplitude: amplitude => current().patchAgent({ amplitude }),
      caption: liveTranscript => current().patchAgent({ liveTranscript }),
      change: state => {
        if (!state) session.current = null;
        setVoice(state);
      },
      submit: (text, unfinished) => {
        current().patchUi({ errorBanner: null });
        void emitUserIntent('user.voice', { text, source: 'voice', unfinished });
        return current().agent.activeTurnId;
      },
      cancel: id => {
        if (id === current().agent.activeTurnId) void emitUserIntent('user.turn.cancel');
      },
    });
    session.current = instance;
    void instance.start();
  };

  const status: CompanionState | undefined = !voice ? undefined
    : voice.phase === 'speaking' ? 'speaking'
    : voice.phase === 'listening' || voice.phase === 'capturing' ? (voice.muted ? 'idle' : 'listening')
    : 'understanding';
  const controls = voice && {
    ...voice, end, mute: () => session.current?.toggleMute(),
    label: canInterrupt ? 'Interrupt Safar' : 'End voice mode',
  };
  return { controls, toggle, status, end };
}
