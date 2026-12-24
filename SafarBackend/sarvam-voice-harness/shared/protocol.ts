export type SessionState = 'IDLE' | 'LISTENING' | 'THINKING' | 'SPEAKING';

export type GateDecision = 'CONTINUE_LISTENING' | 'QUICK_REPLY' | 'DELEGATE_DEEP_WORK';

export type JobStatus = 'queued' | 'running' | 'completed' | 'failed';

export interface ToolCallTrace {
  tool: string;
  args: Record<string, unknown>;
  output: Record<string, unknown>;
  durationMs: number;
}

export interface DeepWorkResult {
  summary: string;
  reasoning?: string;
  plan?: string[];
  structured?: Record<string, unknown>;
  toolCalls: ToolCallTrace[];
  model: string;
}

export interface DeepWorkJob {
  jobId: string;
  status: JobStatus;
  prompt: string;
  startedAt: string;
  completedAt?: string;
  durationMs?: number;
  result?: DeepWorkResult;
  error?: string;
}

export interface GateProbabilities {
  CONTINUE_LISTENING: number;
  QUICK_REPLY: number;
  DELEGATE_DEEP_WORK: number;
}

export interface GateResult {
  decision: GateDecision;
  probabilities: GateProbabilities;
  reason: string;
  model: string;
  latencyMs: number;
}

export interface TelemetrySnapshot {
  mockMode: boolean;
  activeTurnId: number;
  abortedTurns: number;
  lastGate?: GateResult;
  lastTtftMs?: number;
  lastTtfaMs?: number;
  lastSentenceCount?: number;
  activeJobCount: number;
  completedJobCount: number;
  queuedInjectionCount: number;
  models: {
    asr: string;
    router: string;
    fastLlm: string;
    deepLlm: string;
    tts: string;
  };
}

export type ClientMessage =
  | { type: 'start_listening' }
  | { type: 'stop_listening' }
  | { type: 'vad_speech_start'; energy?: number }
  | { type: 'vad_speech_end' }
  | { type: 'barge_in_request'; reason?: string }
  | { type: 'text_input'; text: string; simulateIncomplete?: boolean }
  | { type: 'reset_session' }
  | { type: 'ping'; ts: number };

export type ServerMessage =
  | { type: 'ready'; sessionId: string; telemetry: TelemetrySnapshot }
  | { type: 'state_change'; state: SessionState; turnId: number; reason?: string }
  | { type: 'vad'; event: 'speech_start' | 'speech_end'; source: 'asr' | 'client' }
  | { type: 'transcript'; text: string; isFinal: boolean; turnId?: number }
  | { type: 'gate_decision'; utterance: string; gate: GateResult }
  | {
      type: 'assistant_start';
      turnId: number;
      mode: 'quick_reply' | 'delegation_ack' | 'job_announcement';
      jobId?: string;
    }
  | { type: 'llm_delta'; turnId: number; delta: string; text: string }
  | { type: 'sentence_queued'; turnId: number; seq: number; sentence: string }
  | {
      type: 'audio_chunk';
      turnId: number;
      seq: number;
      audioBase64: string;
      mimeType: string;
      sentence?: string;
    }
  | { type: 'assistant_complete'; turnId: number; text: string; ttftMs?: number; ttfaMs?: number }
  | { type: 'barge_in'; abortedTurnId: number; reason: string }
  | { type: 'job_update'; job: DeepWorkJob }
  | { type: 'telemetry'; telemetry: TelemetrySnapshot }
  | { type: 'error'; message: string; scope?: string }
  | { type: 'pong'; ts: number };
