import { useCallback, useEffect, useRef, useState } from 'react';
import type { LanguageCode } from '../constants/languages';
import { dispatchAgentEvent } from '../services/eventDispatcher';
import { initRealtimeTransport } from '../services/intentRouter';
import { useSafarStore } from '../store/useSafarStore';
import type { CompanionState } from '../types/trip';
import { AudioPlayer } from './AudioPlayer';
import { MicStreamer } from './MicStreamer';
import {
  resolveVoiceWsUrl,
  type AudioOutputMode,
  type BackchannelTone,
  type ServerMessage,
  type VoicePhase,
  type VoiceState,
} from './protocol';

const getStore = useSafarStore.getState;

function nowLabel(): string {
  return new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' });
}

export interface VoiceHarnessControls extends VoiceState {
  label: string;
  end: () => void;
  mute: () => void;
  setAudioMode: (mode: AudioOutputMode) => void;
  setLanguage: (language: LanguageCode) => void;
  interrupt: () => void;
}

/**
 * Primary hands-free voice harness hook wired to FastAPI `/ws/voice`.
 * Connects microphone capture (32 ms 16 kHz PCM + adaptive echo rejection),
 * gapless Int16 PCM playback, dynamic tone-matched backchannels, and live
 * `agent_event` dispatching into Safar's Zustand store & UI action registry.
 */
export function useVoiceHarness() {
  const wsRef = useRef<WebSocket | null>(null);
  const micRef = useRef<MicStreamer | null>(null);
  const playerRef = useRef<AudioPlayer | null>(null);
  const toneTimerRef = useRef<number | null>(null);
  const echoTimerRef = useRef<number | null>(null);
  const syncUnsubRef = useRef<(() => void) | null>(null);
  const activeRef = useRef(false);
  const turnModesRef = useRef<Map<number, string>>(new Map());
  const voiceTurnIdsRef = useRef<Map<number, string>>(new Map());
  const suppressedCanvasTurnsRef = useRef<Set<number>>(new Set());
  const cancelledJobTurnsRef = useRef<Set<string>>(new Set());
  const acceptedJobTurnRevsRef = useRef<Map<string, number>>(new Map());
  const activeJobIdsRef = useRef<Set<string>>(new Set());
  const eventQueueRef = useRef<Promise<void>>(Promise.resolve());
  const heartbeatRef = useRef<number | null>(null);
  const audioModeRef = useRef<AudioOutputMode>('speakers');
  const lastSentLangRef = useRef<LanguageCode | null>(null);
  const mutedRef = useRef(false);

  const [voice, setVoice] = useState<VoiceState | null>(null);

  const clearTimers = () => {
    if (toneTimerRef.current) window.clearTimeout(toneTimerRef.current);
    if (echoTimerRef.current) window.clearTimeout(echoTimerRef.current);
    toneTimerRef.current = null;
    echoTimerRef.current = null;
  };

  const sendJson = useCallback((payload: Record<string, unknown>) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(payload));
    }
  }, []);

  const syncSnapshot = useCallback(() => {
    sendJson({ type: 'sync_snapshot', snapshot: getStore().serializeWorkspaceState() });
  }, [sendJson]);

  const stop = useCallback(() => {
    activeRef.current = false;
    clearTimers();
    if (heartbeatRef.current !== null) {
      window.clearInterval(heartbeatRef.current);
      heartbeatRef.current = null;
    }
    syncUnsubRef.current?.();
    syncUnsubRef.current = null;
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'stop_listening' }));
    }
    micRef.current?.stop();
    micRef.current = null;
    playerRef.current?.dispose();
    playerRef.current = null;
    wsRef.current?.close();
    wsRef.current = null;
    turnModesRef.current.clear();
    voiceTurnIdsRef.current.clear();
    suppressedCanvasTurnsRef.current.clear();
    cancelledJobTurnsRef.current.clear();
    acceptedJobTurnRevsRef.current.clear();
    activeJobIdsRef.current.clear();
    lastSentLangRef.current = null;
    eventQueueRef.current = Promise.resolve();
    mutedRef.current = false;
    setVoice(null);
    getStore().patchAgent({ amplitude: 0, liveTranscript: '', isResearching: false });
  }, []);

  const interrupt = useCallback(() => {
    if (!activeRef.current) return;
    playerRef.current?.flush();
    sendJson({ type: 'barge_in_request', reason: 'User tapped compass to interrupt' });
    setVoice((prev) => (prev ? { ...prev, phase: 'listening' } : prev));
  }, [sendJson]);

  const mute = useCallback(() => {
    if (!activeRef.current) return;
    const next = !mutedRef.current;
    mutedRef.current = next;
    micRef.current?.setMuted(next);
    setVoice((prev) => (prev ? { ...prev, muted: next } : prev));
  }, []);

  const setAudioMode = useCallback(
    (mode: AudioOutputMode) => {
      audioModeRef.current = mode;
      micRef.current?.setAudioMode(mode);
      sendJson({ type: 'set_audio_mode', mode });
      setVoice((prev) => (prev ? { ...prev, audioMode: mode } : prev));
    },
    [sendJson],
  );

  const setLanguage = useCallback(
    (language: LanguageCode) => {
      lastSentLangRef.current = language;
      getStore().updateProfile({ preferredLanguage: language });
      sendJson({ type: 'set_language', language });
      setVoice((prev) => (prev ? { ...prev, language } : prev));
    },
    [sendJson],
  );

  const handleServerMessage = useCallback(
    (msg: ServerMessage) => {
      const store = getStore();
      switch (msg.type) {
        case 'ready':
          syncSnapshot();
          setVoice((prev) =>
            prev
              ? {
                  ...prev,
                  phase: 'listening',
                  activeJobs: msg.telemetry.activeJobCount,
                }
              : prev,
          );
          break;

        case 'state_change': {
          const phase: VoicePhase =
            msg.state === 'SPEAKING'
              ? 'speaking'
              : msg.state === 'THINKING'
                ? 'thinking'
                : msg.state === 'LISTENING'
                  ? 'capturing'
                  : 'listening';
          setVoice((prev) => (prev ? { ...prev, phase } : prev));
          break;
        }

        case 'transcript':
          store.patchAgent({ liveTranscript: msg.isFinal ? '' : msg.text });
          if (msg.isFinal && msg.text.trim()) {
            store.appendTurn({
              id: `vu_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 5)}`,
              role: 'user',
              text: msg.text.trim(),
              timestamp: nowLabel(),
              source: 'voice',
            });
          }
          break;

        case 'echo_suppressed':
          setVoice((prev) => (prev ? { ...prev, echoBlocked: true } : prev));
          if (echoTimerRef.current) window.clearTimeout(echoTimerRef.current);
          echoTimerRef.current = window.setTimeout(() => {
            setVoice((prev) => (prev ? { ...prev, echoBlocked: false } : prev));
          }, 1100);
          break;

        case 'assistant_start':
          turnModesRef.current.set(msg.turnId, msg.mode);
          if (msg.mode === 'backchannel' && msg.tone) {
            setVoice((prev) =>
              prev ? { ...prev, backchannelTone: msg.tone as BackchannelTone } : prev,
            );
            if (toneTimerRef.current) window.clearTimeout(toneTimerRef.current);
            toneTimerRef.current = window.setTimeout(() => {
              setVoice((prev) => (prev ? { ...prev, backchannelTone: null } : prev));
            }, 2200);
          } else if (msg.canvasMessageSent) {
            suppressedCanvasTurnsRef.current.add(msg.turnId);
          } else {
            const uiId = `va_${msg.turnId}_${Date.now().toString(36)}`;
            voiceTurnIdsRef.current.set(msg.turnId, uiId);
            store.appendTurn({
              id: uiId,
              role: 'safar',
              text: '',
              timestamp: nowLabel(),
              meta:
                msg.mode === 'delegation_ack' || msg.mode === 'job_progress'
                  ? 'Safar Voice · Updating trip'
                  : msg.mode === 'job_announcement'
                    ? 'Safar Voice · Trip update'
                    : 'Safar Voice',
            });
          }
          break;

        case 'llm_delta': {
          if (
            turnModesRef.current.get(msg.turnId) === 'backchannel' ||
            suppressedCanvasTurnsRef.current.has(msg.turnId)
          ) {
            return;
          }
          const uiId = voiceTurnIdsRef.current.get(msg.turnId);
          if (uiId) store.updateTurn(uiId, { text: msg.text });
          break;
        }

        case 'assistant_complete': {
          const mode = turnModesRef.current.get(msg.turnId);
          turnModesRef.current.delete(msg.turnId);
          if (suppressedCanvasTurnsRef.current.delete(msg.turnId) || mode === 'backchannel') {
            return;
          }
          const uiId = voiceTurnIdsRef.current.get(msg.turnId);
          voiceTurnIdsRef.current.delete(msg.turnId);
          if (uiId) store.updateTurn(uiId, { text: msg.text });
          break;
        }

        case 'barge_in':
          playerRef.current?.flush(msg.abortedTurnId > 0 ? msg.abortedTurnId : undefined);
          setVoice((prev) => (prev ? { ...prev, phase: 'listening' } : prev));
          break;

        case 'job_update': {
          const running = msg.job.status === 'queued' || msg.job.status === 'running';
          if (running) activeJobIdsRef.current.add(msg.job.jobId);
          else {
            activeJobIdsRef.current.delete(msg.job.jobId);
            if (msg.job.cancelled || msg.job.status === 'failed') {
              cancelledJobTurnsRef.current.add(`vt_${msg.job.jobId}`);
              acceptedJobTurnRevsRef.current.delete(`vt_${msg.job.jobId}`);
            }
          }
          const count = activeJobIdsRef.current.size;
          const shortPrompt = msg.job.prompt ? msg.job.prompt.slice(0, 72) : 'trip research';
          store.patchAgent({
            isResearching: count > 0,
            statusMessage:
              count > 0
                ? `Researching: ${shortPrompt}…`
                : msg.job.status === 'failed'
                  ? msg.job.error || 'Background research encountered an issue.'
                  : msg.job.result?.summary?.slice(0, 120) || '',
          });
          setVoice((prev) => (prev ? { ...prev, activeJobs: count } : prev));
          break;
        }

        case 'agent_event': {
          // Real Safar Agent events execute in strict FIFO order on the canvas while voice stays open.
          // Enforce cancellation & revision checks before passing source='ws' (prevents legacy speakReply).
          const turnKey = typeof msg.event.turnId === 'string' ? msg.event.turnId : '';
          const evtRev =
            typeof msg.event.stateRevision === 'number' ? msg.event.stateRevision : undefined;
          const isErrorEvt = msg.event.type === 'agent.error';
          eventQueueRef.current = eventQueueRef.current
            .then(async () => {
              if (!activeRef.current) return;
              if (turnKey && cancelledJobTurnsRef.current.has(turnKey) && !isErrorEvt) return;
              if (evtRev !== undefined && !isErrorEvt) {
                const acceptedRev = turnKey ? acceptedJobTurnRevsRef.current.get(turnKey) : undefined;
                const currentRev = getStore().agent.stateRevision;
                if (acceptedRev === undefined) {
                  if (evtRev < currentRev) return;
                  if (turnKey) acceptedJobTurnRevsRef.current.set(turnKey, evtRev);
                } else if (evtRev < acceptedRev) {
                  return;
                }
              }
              const evt = { ...msg.event, enforceRevision: false, source: 'ws' };
              await dispatchAgentEvent(evt);
              if (activeRef.current) syncSnapshot();
            })
            .catch(() => {
              // Keep subsequent queued events flowing.
            });
          break;
        }

        case 'telemetry':
          setVoice((prev) =>
            prev
              ? {
                  ...prev,
                  activeJobs: msg.telemetry.activeJobCount,
                  audioMode: msg.telemetry.audioMode,
                  language: msg.telemetry.language ?? prev.language,
                }
              : prev,
          );
          break;

        case 'error':
          store.patchUi({ errorBanner: msg.message });
          break;

        default:
          break;
      }
    },
    [syncSnapshot],
  );

  const start = useCallback(async () => {
    if (activeRef.current) return;
    window.dispatchEvent(new CustomEvent('safar:voice-claim', { detail: { source: 'harness' } }));
    activeRef.current = true;
    mutedRef.current = false;

    const store = getStore();
    store.patchUi({ errorBanner: null });
    store.patchAgent({ liveTranscript: '', error: null });
    setVoice({
      phase: 'connecting',
      muted: false,
      audioMode: audioModeRef.current,
      language: store.preferences.profile.preferredLanguage,
      backchannelTone: null,
      echoBlocked: false,
      activeJobs: 0,
    });

    const player = new AudioPlayer({
      onFirstPlay: (turnId) => {
        // Backchannels use ids >= 100000 and are not measured as main turns.
        if (turnId < 100_000) sendJson({ type: 'playback_started', turnId });
      },
      onPlaybackProgress: (turnId, playedSeq) =>
        sendJson({ type: 'playback_progress', turnId, playedSeq }),
      onPlaybackIdle: (turnId) => sendJson({ type: 'playback_idle', turnId }),
    });
    player.unlock();
    playerRef.current = player;

    // Acquire microphone & capture AudioContext synchronously inside the tap gesture
    // BEFORE any network await (fixes iOS Safari / Chrome-on-iOS NotAllowedError).
    const mic = new MicStreamer(
      {
        onPcmChunk: (chunk) => {
          const socket = wsRef.current;
          if (socket?.readyState === WebSocket.OPEN) socket.send(chunk);
        },
        onLevel: (level) => {
          getStore().patchAgent({ amplitude: level });
        },
        onPossibleSpeech: () => player.setDucking(true),
        onFalseAlarm: () => player.setDucking(false),
        onEchoSuppressed: () => {
          setVoice((prev) => (prev ? { ...prev, echoBlocked: true } : prev));
          if (echoTimerRef.current) window.clearTimeout(echoTimerRef.current);
          echoTimerRef.current = window.setTimeout(() => {
            setVoice((prev) => (prev ? { ...prev, echoBlocked: false } : prev));
          }, 1100);
        },
        onSpeechStart: (energy) => sendJson({ type: 'vad_speech_start', energy }),
        onConfirmedBargeIn: () => {
          player.flush();
          sendJson({ type: 'barge_in_request', reason: 'Echo-verified user speech' });
        },
        onSpeechEnd: () => sendJson({ type: 'vad_speech_end' }),
        onError: (message) => {
          getStore().patchUi({ errorBanner: message });
          stop();
        },
      },
      () => player.isInEchoWindow(),
      () => player.getPlaybackRms(),
      () => player.getPlaybackAgeMs(),
    );
    mic.setAudioMode(audioModeRef.current);
    micRef.current = mic;
    const micPromise = mic.start();

    const ok = await initRealtimeTransport();
    if (!activeRef.current || !ok) {
      if (activeRef.current) {
        stop();
        getStore().patchUi({ errorBanner: 'Cannot reach Safar backend for voice mode.' });
      }
      return;
    }

    // Open the voice socket as soon as the session exists instead of waiting on mic permission.
    const sessionId = getStore().agent.sessionId;
    const configuredWs = (import.meta as ImportMeta & { env?: Record<string, string | undefined> })
      .env?.VITE_SAFAR_WS_URL;
    const ws = new WebSocket(resolveVoiceWsUrl(sessionId, configuredWs, window.location.origin));
    ws.binaryType = 'arraybuffer';
    wsRef.current = ws;

    ws.onopen = () => {
      if (!activeRef.current || wsRef.current !== ws) return;
      const initialLang = getStore().preferences.profile.preferredLanguage;
      lastSentLangRef.current = initialLang;
      sendJson({ type: 'set_audio_mode', mode: audioModeRef.current });
      sendJson({ type: 'set_language', language: initialLang });
      syncSnapshot();
      sendJson({ type: 'start_listening' });
      setVoice((prev) => (prev ? { ...prev, phase: 'listening' } : prev));
      // Keep idle proxies and load balancers from dropping a live voice session.
      if (heartbeatRef.current !== null) window.clearInterval(heartbeatRef.current);
      heartbeatRef.current = window.setInterval(() => {
        sendJson({ type: 'ping', ts: Date.now() });
      }, 20_000);
    };

    ws.onmessage = (event) => {
      if (!activeRef.current) return;
      if (event.data instanceof ArrayBuffer) {
        player.enqueueBinaryFrame(event.data);
        return;
      }
      try {
        handleServerMessage(JSON.parse(String(event.data)) as ServerMessage);
      } catch {
        // Ignore malformed control frame.
      }
    };

    ws.onerror = () => {
      if (activeRef.current) {
        getStore().patchUi({ errorBanner: 'Voice connection interrupted. Tap the compass to retry.' });
      }
    };

    ws.onclose = (event) => {
      if (wsRef.current === ws && activeRef.current) {
        if (event.code !== 1000 && event.code !== 1001) {
          getStore().patchUi({
            errorBanner: 'Voice connection closed unexpectedly. Tap the compass to retry.',
          });
        }
        stop();
      }
    };

    let syncTimer = 0;
    const unsubStore = useSafarStore.subscribe((next, prev) => {
      if (next.preferences.profile.preferredLanguage !== prev.preferences.profile.preferredLanguage) {
        const lang = next.preferences.profile.preferredLanguage;
        if (activeRef.current && lang !== lastSentLangRef.current) {
          lastSentLangRef.current = lang;
          sendJson({ type: 'set_language', language: lang });
          setVoice((v) => (v ? { ...v, language: lang } : v));
        }
      }
      if (next.trip !== prev.trip) {
        window.clearTimeout(syncTimer);
        syncTimer = window.setTimeout(() => {
          if (activeRef.current) syncSnapshot();
        }, 250);
      }
    });
    syncUnsubRef.current = () => {
      window.clearTimeout(syncTimer);
      unsubStore();
    };

    const micStarted = await micPromise;
    if (!activeRef.current || !micStarted) {
      if (activeRef.current) stop();
      return;
    }
  }, [handleServerMessage, sendJson, stop, syncSnapshot]);

  useEffect(() => {
    const onClaim = (event: Event) => {
      const source = (event as CustomEvent<{ source?: string }>).detail?.source;
      if (source && source !== 'harness' && activeRef.current) stop();
    };
    window.addEventListener('safar:voice-claim', onClaim);
    return () => {
      window.removeEventListener('safar:voice-claim', onClaim);
      stop();
    };
  }, [stop]);

  const canInterrupt = !!voice && ['thinking', 'speaking'].includes(voice.phase);
  const toggle = useCallback(() => {
    if (activeRef.current) {
      if (canInterrupt) interrupt();
      else stop();
      return;
    }
    void start();
  }, [canInterrupt, interrupt, start, stop]);

  const status: CompanionState | undefined = !voice
    ? undefined
    : voice.phase === 'speaking'
      ? 'speaking'
      : voice.phase === 'listening' || voice.phase === 'capturing'
        ? voice.muted
          ? 'idle'
          : 'listening'
        : 'understanding';

  const controls: VoiceHarnessControls | null = voice
    ? {
        ...voice,
        end: stop,
        mute,
        setAudioMode,
        setLanguage,
        interrupt,
        label: canInterrupt ? 'Interrupt Safar' : 'End voice mode',
      }
    : null;

  return {
    controls,
    toggle,
    end: stop,
    status,
    active: activeRef.current || voice !== null,
  };
}
