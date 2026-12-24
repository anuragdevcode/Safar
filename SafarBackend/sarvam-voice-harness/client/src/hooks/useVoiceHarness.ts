import { useCallback, useEffect, useRef, useState } from 'react';
import type {
  ClientMessage,
  DeepWorkJob,
  GateResult,
  ServerMessage,
  SessionState,
  TelemetrySnapshot,
} from '../../../shared/protocol';
import { AudioPlayer } from '../audio/AudioPlayer';
import { MicStreamer } from '../audio/MicStreamer';

export interface TranscriptEntry {
  id: string;
  role: 'user' | 'assistant' | 'system';
  text: string;
  turnId?: number;
  mode?: 'quick_reply' | 'delegation_ack' | 'job_announcement';
  gate?: GateResult['decision'];
  aborted?: boolean;
  timestamp: string;
}

export interface EventLogEntry {
  id: number;
  timestamp: string;
  direction: 'in' | 'out';
  type: string;
  detail: string;
}

function nowLabel(): string {
  return new Date().toLocaleTimeString('en-IN', {
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function useVoiceHarness() {
  const [connected, setConnected] = useState(false);
  const [sessionId, setSessionId] = useState('');
  const [state, setState] = useState<SessionState>('IDLE');
  const [micActive, setMicActive] = useState(false);
  const [micLevel, setMicLevel] = useState(0);
  const [interimTranscript, setInterimTranscript] = useState('');
  const [transcript, setTranscript] = useState<TranscriptEntry[]>([]);
  const [jobs, setJobs] = useState<DeepWorkJob[]>([]);
  const [telemetry, setTelemetry] = useState<TelemetrySnapshot | null>(null);
  const [eventLog, setEventLog] = useState<EventLogEntry[]>([]);
  const [error, setError] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const playerRef = useRef<AudioPlayer | null>(null);
  const micRef = useRef<MicStreamer | null>(null);
  const stateRef = useRef<SessionState>('IDLE');
  const logSeq = useRef(0);

  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  const pushLog = useCallback((direction: 'in' | 'out', type: string, detail: string) => {
    setEventLog((prev) => [
      { id: ++logSeq.current, timestamp: nowLabel(), direction, type, detail },
      ...prev.slice(0, 79),
    ]);
  }, []);

  const sendJson = useCallback(
    (msg: ClientMessage) => {
      const ws = wsRef.current;
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      ws.send(JSON.stringify(msg));
      if (msg.type !== 'ping') {
        const detail =
          msg.type === 'text_input'
            ? msg.text.slice(0, 56)
            : msg.type === 'barge_in_request'
              ? msg.reason ?? 'manual'
              : '';
        pushLog('out', msg.type, detail);
      }
    },
    [pushLog],
  );

  const handleServerMessage = useCallback(
    (msg: ServerMessage) => {
      switch (msg.type) {
        case 'ready':
          setSessionId(msg.sessionId);
          setTelemetry(msg.telemetry);
          pushLog('in', 'ready', msg.sessionId);
          break;
        case 'state_change':
          setState(msg.state);
          pushLog('in', 'state_change', `${msg.state}${msg.reason ? ` · ${msg.reason}` : ''}`);
          break;
        case 'vad':
          pushLog('in', `vad:${msg.event}`, msg.source);
          break;
        case 'transcript':
          if (!msg.isFinal) {
            setInterimTranscript(msg.text);
          } else {
            setInterimTranscript('');
            setTranscript((prev) => [
              ...prev,
              {
                id: `u_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
                role: 'user',
                text: msg.text,
                timestamp: nowLabel(),
              },
            ]);
          }
          pushLog('in', msg.isFinal ? 'transcript:final' : 'transcript:interim', msg.text.slice(0, 56));
          break;
        case 'gate_decision':
          setTranscript((prev) => {
            const copy = [...prev];
            for (let i = copy.length - 1; i >= 0; i--) {
              if (copy[i].role === 'user' && !copy[i].gate) {
                copy[i] = { ...copy[i], gate: msg.gate.decision };
                break;
              }
            }
            return copy;
          });
          if (msg.gate.decision === 'CONTINUE_LISTENING') {
            setTranscript((prev) => [
              ...prev,
              {
                id: `sys_${Date.now()}`,
                role: 'system',
                text: `sarvam-prism held turn (CONTINUE_LISTENING · ${Math.round(msg.gate.probabilities.CONTINUE_LISTENING * 100)}%)`,
                timestamp: nowLabel(),
              },
            ]);
          }
          pushLog('in', 'gate_decision', `${msg.gate.decision} (${msg.gate.latencyMs}ms)`);
          break;
        case 'assistant_start':
          setTranscript((prev) => [
            ...prev,
            {
              id: `a_${msg.turnId}`,
              role: 'assistant',
              text: '',
              turnId: msg.turnId,
              mode: msg.mode,
              timestamp: nowLabel(),
            },
          ]);
          pushLog('in', 'assistant_start', `turn=#${msg.turnId} mode=${msg.mode}`);
          break;
        case 'llm_delta':
          setTranscript((prev) =>
            prev.map((entry) =>
              entry.turnId === msg.turnId && entry.role === 'assistant'
                ? { ...entry, text: msg.text }
                : entry,
            ),
          );
          break;
        case 'sentence_queued':
          pushLog('in', 'sentence_queued', `t${msg.turnId}#${msg.seq} ${msg.sentence.slice(0, 42)}`);
          break;
        case 'audio_chunk':
          void playerRef.current?.enqueue(msg.turnId, msg.audioBase64);
          pushLog('in', 'audio_chunk', `t${msg.turnId}#${msg.seq} (${msg.audioBase64.length} b64)`);
          break;
        case 'assistant_complete':
          setTranscript((prev) =>
            prev.map((entry) =>
              entry.turnId === msg.turnId && entry.role === 'assistant'
                ? { ...entry, text: msg.text }
                : entry,
            ),
          );
          pushLog(
            'in',
            'assistant_complete',
            `turn=#${msg.turnId} ttft=${msg.ttftMs ?? '—'}ms ttfa=${msg.ttfaMs ?? '—'}ms`,
          );
          break;
        case 'barge_in':
          playerRef.current?.flush(msg.abortedTurnId);
          setTranscript((prev) =>
            prev.map((entry) =>
              entry.turnId === msg.abortedTurnId && entry.role === 'assistant'
                ? { ...entry, aborted: true }
                : entry,
            ),
          );
          pushLog('in', 'barge_in', `aborted turn=#${msg.abortedTurnId} (${msg.reason})`);
          break;
        case 'job_update':
          setJobs((prev) => {
            const idx = prev.findIndex((j) => j.jobId === msg.job.jobId);
            if (idx >= 0) {
              return prev.map((j, i) => (i === idx ? msg.job : j));
            }
            return [msg.job, ...prev];
          });
          pushLog('in', 'job_update', `${msg.job.jobId} → ${msg.job.status}`);
          break;
        case 'telemetry':
          setTelemetry(msg.telemetry);
          break;
        case 'error':
          setError(msg.message);
          pushLog('in', 'error', `${msg.scope ?? 'server'}: ${msg.message}`);
          break;
        case 'pong':
          break;
      }
    },
    [pushLog],
  );

  useEffect(() => {
    playerRef.current = new AudioPlayer();
    let closed = false;
    let reconnectTimer: number | null = null;
    let pingTimer: number | null = null;

    const connect = () => {
      if (closed) return;
      const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws';
      const ws = new WebSocket(`${protocol}://${window.location.host}/ws/voice`);
      wsRef.current = ws;

      ws.onopen = () => {
        setConnected(true);
        setError(null);
        pingTimer = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'ping', ts: Date.now() }));
          }
        }, 20000);
      };

      ws.onmessage = (event) => {
        try {
          handleServerMessage(JSON.parse(String(event.data)) as ServerMessage);
        } catch {
          // Ignore malformed server payload.
        }
      };

      ws.onclose = () => {
        setConnected(false);
        if (pingTimer) clearInterval(pingTimer);
        if (!closed) {
          reconnectTimer = window.setTimeout(connect, 1500);
        }
      };

      ws.onerror = () => {
        setError('WebSocket connection interrupted.');
      };
    };

    connect();

    return () => {
      closed = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (pingTimer) clearInterval(pingTimer);
      micRef.current?.stop();
      playerRef.current?.dispose();
      wsRef.current?.close();
    };
  }, [handleServerMessage]);

  const toggleMic = useCallback(async () => {
    playerRef.current?.unlock();
    if (micActive) {
      micRef.current?.stop();
      micRef.current = null;
      setMicActive(false);
      sendJson({ type: 'stop_listening' });
      return;
    }

    const streamer = new MicStreamer(
      {
        onPcmChunk: (pcm16) => {
          const ws = wsRef.current;
          if (ws?.readyState === WebSocket.OPEN) {
            ws.send(pcm16);
          }
        },
        onLevel: setMicLevel,
        onSpeechStart: (energy) => {
          if (stateRef.current === 'SPEAKING' || playerRef.current?.isPlaying()) {
            playerRef.current?.flush();
          }
          sendJson({ type: 'vad_speech_start', energy });
        },
        onSpeechEnd: () => {
          sendJson({ type: 'vad_speech_end' });
        },
        onError: (message) => {
          setError(message);
          setMicActive(false);
        },
      },
      () => stateRef.current === 'SPEAKING' || Boolean(playerRef.current?.isPlaying()),
    );

    micRef.current = streamer;
    await streamer.start();
    setMicActive(true);
    sendJson({ type: 'start_listening' });
  }, [micActive, sendJson]);

  const sendText = useCallback(
    (text: string, simulateIncomplete = false) => {
      const clean = text.trim();
      if (!clean) return;
      playerRef.current?.unlock();
      if (stateRef.current === 'SPEAKING' || playerRef.current?.isPlaying()) {
        playerRef.current?.flush();
      }
      sendJson({ type: 'text_input', text: clean, simulateIncomplete });
    },
    [sendJson],
  );

  const interrupt = useCallback(() => {
    playerRef.current?.flush();
    sendJson({ type: 'barge_in_request', reason: 'Manual interrupt button' });
  }, [sendJson]);

  const reset = useCallback(() => {
    playerRef.current?.flush();
    setTranscript([]);
    setJobs([]);
    setEventLog([]);
    setInterimTranscript('');
    setError(null);
    sendJson({ type: 'reset_session' });
  }, [sendJson]);

  return {
    connected,
    sessionId,
    state,
    micActive,
    micLevel,
    interimTranscript,
    transcript,
    jobs,
    telemetry,
    eventLog,
    error,
    toggleMic,
    sendText,
    interrupt,
    reset,
  };
}
