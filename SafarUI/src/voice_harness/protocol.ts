import type { LanguageCode } from '../constants/languages';

export type SessionState = 'IDLE' | 'LISTENING' | 'THINKING' | 'SPEAKING';

export type GateDecision = 'CONTINUE_LISTENING' | 'QUICK_REPLY' | 'DELEGATE_DEEP_WORK';

export type JobStatus = 'queued' | 'running' | 'completed' | 'failed';

export type BackchannelTone =
  | 'warm'
  | 'curious'
  | 'empathetic'
  | 'excited'
  | 'thoughtful'
  | 'calm';

export type AudioOutputMode = 'speakers' | 'headphones';

export type VoicePhase =
  | 'connecting'
  | 'listening'
  | 'capturing'
  | 'thinking'
  | 'speaking';

export interface VoiceState {
  phase: VoicePhase;
  muted: boolean;
  audioMode: AudioOutputMode;
  language: LanguageCode;
  backchannelTone: BackchannelTone | null;
  echoBlocked: boolean;
  activeJobs: number;
}

export const AUDIO_HEADER_BYTES = 12;

export function decodePcmFrame(buffer: ArrayBuffer): {
  turnId: number;
  seq: number;
  sampleRate: number;
  pcm: Int16Array;
} | null {
  if (buffer.byteLength <= AUDIO_HEADER_BYTES) return null;
  const view = new DataView(buffer);
  const turnId = view.getUint32(0, true);
  const seq = view.getUint32(4, true);
  const sampleRate = view.getUint32(8, true) || 22050;
  const pcmLen = Math.floor((buffer.byteLength - AUDIO_HEADER_BYTES) / 2);
  if (pcmLen <= 0) return null;
  const pcm = new Int16Array(pcmLen);
  for (let i = 0; i < pcmLen; i++) {
    pcm[i] = view.getInt16(AUDIO_HEADER_BYTES + i * 2, true);
  }
  return { turnId, seq, sampleRate, pcm };
}

export interface DeepWorkJob {
  jobId: string;
  status: JobStatus;
  cancelled?: boolean;
  prompt: string;
  startedAt: string;
  completedAt?: string;
  durationMs?: number;
  result?: { summary: string };
  error?: string;
}

export interface GateResult {
  decision: GateDecision;
  probabilities: Record<GateDecision, number>;
  reason: string;
  model: string;
  latencyMs: number;
}

export interface LatencyWaterfall {
  turnId: number;
  mode: 'quick_reply' | 'delegation_ack' | 'job_progress' | 'job_announcement';
  gateMs?: number;
  speculativeLlmUsed: boolean;
  llmTtftMs?: number;
  ttsFirstByteMs?: number;
  ttsWarmHit: boolean;
  phraseCacheHit: boolean;
  ttfaMs?: number;
  sentenceCount: number;
}

export interface TelemetrySnapshot {
  mockMode: boolean;
  activeTurnId: number;
  abortedTurns: number;
  lastGate?: GateResult;
  lastTtftMs?: number;
  lastTtfaMs?: number;
  lastSentenceCount?: number;
  lastWaterfall?: LatencyWaterfall;
  ttsWarm: boolean;
  phraseCacheReady: boolean;
  speculativeEnabled: boolean;
  audioMode: AudioOutputMode;
  language?: LanguageCode;
  ttsSpeaker?: string;
  echoSuppressedCount: number;
  backchannelCount: number;
  activeJobCount: number;
  completedJobCount: number;
  queuedInjectionCount: number;
  speechEagerness?: 'low' | 'medium' | 'high';
  holdAutoResumeMs?: number;
  asrConnected?: boolean;
  lastAudibleTtfaMs?: number | null;
  ttfaP50Ms?: number | null;
  ttfaP95Ms?: number | null;
  audibleTtfaP50Ms?: number | null;
  audibleTtfaP95Ms?: number | null;
  lastJobDurationMs?: number | null;
  jobDurationP50Ms?: number | null;
  jobDurationP95Ms?: number | null;
  models: {
    asr: string;
    router: string;
    fastLlm: string;
    deepLlm: string;
    tts: string;
  };
}

export type ServerMessage =
  | { type: 'ready'; sessionId: string; telemetry: TelemetrySnapshot }
  | { type: 'state_change'; state: SessionState; turnId: number; reason?: string }
  | { type: 'vad'; event: 'speech_start' | 'speech_end'; source: 'asr' | 'client' }
  | { type: 'transcript'; text: string; isFinal: boolean; turnId?: number }
  | { type: 'gate_decision'; utterance: string; gate: GateResult }
  | {
      type: 'assistant_start';
      turnId: number;
      mode:
        | 'quick_reply'
        | 'delegation_ack'
        | 'job_progress'
        | 'job_announcement'
        | 'backchannel';
      jobId?: string;
      tone?: BackchannelTone;
      canvasMessageSent?: boolean;
      language?: LanguageCode;
    }
  | { type: 'echo_suppressed'; source: 'client' | 'asr' | 'transcript'; reason: string }
  | { type: 'llm_delta'; turnId: number; delta: string; text: string }
  | { type: 'sentence_queued'; turnId: number; seq: number; sentence: string }
  | {
      type: 'assistant_complete';
      turnId: number;
      text: string;
      ttftMs?: number;
      ttfaMs?: number;
      waterfall?: LatencyWaterfall;
    }
  | { type: 'barge_in'; abortedTurnId: number; reason: string }
  | { type: 'job_update'; job: DeepWorkJob }
  | { type: 'agent_event'; event: Record<string, unknown> }
  | { type: 'telemetry'; telemetry: TelemetrySnapshot }
  | { type: 'error'; message: string; scope?: string }
  | { type: 'pong'; ts: number };

export function resolveVoiceWsUrl(
  sessionId: string,
  configured?: string,
  origin?: string,
): string {
  const fallbackOrigin =
    origin ?? (typeof window !== 'undefined' ? window.location.origin : 'http://localhost:5173');
  if (configured) {
    try {
      const parsed = new URL(configured, fallbackOrigin);
      if (parsed.protocol === 'http:') parsed.protocol = 'ws:';
      else if (parsed.protocol === 'https:') parsed.protocol = 'wss:';
      parsed.pathname = '/ws/voice';
      parsed.searchParams.set('sessionId', sessionId);
      return parsed.toString();
    } catch {
      const base = configured.replace(/\/ws\/safar\/?$/, '/ws/voice');
      return `${base}${base.includes('?') ? '&' : '?'}sessionId=${encodeURIComponent(sessionId)}`;
    }
  }
  const url = new URL('/ws/voice', fallbackOrigin.replace(/^http/, 'ws'));
  url.searchParams.set('sessionId', sessionId);
  return url.toString();
}
