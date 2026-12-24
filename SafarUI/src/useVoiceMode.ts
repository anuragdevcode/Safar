import { useCallback, useEffect, useRef } from 'react';
import { emitUserIntent } from './services/intentRouter';
import { speakReply, stopAllSpeech } from './services/sarvam';
import { useSafarStore } from './store/useSafarStore';
import { useVoiceHarness } from './voice_harness';

const current = useSafarStore.getState;
const language = () => current().preferences.profile.preferredLanguage;

/**
 * Unified voice hook wired directly to the dual-brain voice harness (`/ws/voice`).
 * Pressing the compass or mic button anywhere in Safar hands off straight to the
 * harness; typed-chat replies still honor the optional `ttsEnabled` read-aloud toggle.
 */
export function useVoiceMode() {
  const harness = useVoiceHarness();
  const activeRef = useRef(harness.active);
  const stopText = useRef<(() => void) | undefined>(undefined);

  useEffect(() => {
    activeRef.current = harness.active;
  }, [harness.active]);

  const end = useCallback(() => {
    harness.end();
    stopText.current?.();
    stopText.current = undefined;
  }, [harness.end]);

  useEffect(() => {
    const listen = (event: Event) => {
      const { text } = (event as CustomEvent<{ turnId: string; text: string }>).detail;
      // Never double-speak while the dual-brain voice harness is running.
      if (activeRef.current) return;
      if (current().preferences.profile.ttsEnabled) {
        stopText.current?.();
        stopText.current = speakReply(
          text,
          language(),
          () => current().patchAgent({ status: 'speaking' }),
          () =>
            current().patchAgent({
              status: current().ui.pendingConfirmation ? 'awaiting_confirmation' : 'idle',
            }),
        );
      }
    };
    const unsubscribe = useSafarStore.subscribe(({ preferences, trip }, prev) => {
      if (trip.id !== prev.trip.id) end();
      if (!preferences.profile.ttsEnabled && prev.preferences.profile.ttsEnabled) {
        stopText.current?.();
      }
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

  const toggle = useCallback(() => {
    if (!harness.active) {
      stopText.current?.();
      stopText.current = undefined;
      const { agent } = current();
      if (agent.isResearching || ['understanding', 'speaking'].includes(agent.status)) {
        void emitUserIntent('user.turn.cancel');
      }
    }
    harness.toggle();
  }, [harness.active, harness.toggle]);

  return {
    controls: harness.controls,
    toggle,
    status: harness.status,
    end,
  };
}
