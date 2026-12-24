import { randomUUID } from 'node:crypto';
import type {
  ClientMessage,
  DeepWorkJob,
  GateResult,
  ServerMessage,
  SessionState,
  TelemetrySnapshot,
} from '../../../shared/protocol.js';
import { StreamingAsrAdapter } from '../sarvam/asr.js';
import { config } from '../sarvam/config.js';
import { runDeepWork } from '../sarvam/deepLlm.js';
import { FAST_VOICE_SYSTEM_PROMPT, streamFastReply, type ChatMessage } from '../sarvam/fastLlm.js';
import { routeUtterance } from '../sarvam/router.js';
import { streamTtsSentence } from '../sarvam/tts.js';
import { JobManager } from './JobManager.js';
import { SentenceChunker } from './SentenceChunker.js';

export type SendFn = (msg: ServerMessage) => void;

export interface SessionDependencies {
  route?: typeof routeUtterance;
  streamFast?: typeof streamFastReply;
  streamTts?: typeof streamTtsSentence;
  deepWork?: typeof runDeepWork;
}

/**
 * Dual-brain voice session controller managing:
 * - State machine: IDLE | LISTENING | THINKING | SPEAKING
 * - Monotonic `turnId` & per-session `AbortController` for instant barge-in
 * - `sarvam-prism` gate (CONTINUE_LISTENING | QUICK_REPLY | DELEGATE_DEEP_WORK)
 * - Fast streaming LLM -> SentenceChunker -> streaming `bulbul:v4-flash` TTS
 * - Non-blocking `JobManager` + idle-turn result injection
 */
export class VoiceSession {
  readonly sessionId = `vh_${randomUUID().slice(0, 8)}`;

  private state: SessionState = 'IDLE';
  private turnSeq = 0;
  private activeTurnId = 0;
  private abortedTurns = 0;
  private abortController: AbortController | null = null;
  private gateController: AbortController | null = null;
  private userSpeaking = false;
  private pendingUtterance = '';
  private history: ChatMessage[] = [];
  private injectionQueue: DeepWorkJob[] = [];
  private injectionTimer: NodeJS.Timeout | null = null;
  private lastGate?: GateResult;
  private lastTtftMs?: number;
  private lastTtfaMs?: number;
  private lastSentenceCount?: number;
  private closed = false;

  private readonly asr: StreamingAsrAdapter;
  private readonly jobs: JobManager;
  private readonly deps: Required<SessionDependencies>;

  constructor(
    private readonly send: SendFn,
    deps: SessionDependencies = {},
  ) {
    this.deps = {
      route: deps.route ?? routeUtterance,
      streamFast: deps.streamFast ?? streamFastReply,
      streamTts: deps.streamTts ?? streamTtsSentence,
      deepWork: deps.deepWork ?? runDeepWork,
    };

    this.jobs = new JobManager(this.deps.deepWork, {
      onUpdate: (job) => {
        if (this.closed) return;
        this.send({ type: 'job_update', job });
        this.emitTelemetry();
      },
      onComplete: (job) => {
        if (this.closed) return;
        const note =
          job.status === 'completed' && job.result
            ? `[Background job ${job.jobId} completed] ${job.result.summary}`
            : `[Background job ${job.jobId} failed] ${job.error ?? 'Unknown error'}`;
        this.history.push({ role: 'system', content: note });
        this.injectionQueue.push(job);
        this.emitTelemetry();
        this.scheduleIdleInjection();
      },
    });

    this.asr = new StreamingAsrAdapter({
      onVad: (event, source) => this.handleVad(event, source),
      onInterim: (text) => {
        if (this.closed) return;
        this.send({ type: 'transcript', text, isFinal: false });
      },
      onFinal: (text) => {
        void this.handleFinalUtterance(text);
      },
      onError: (message) => {
        if (!this.closed) this.send({ type: 'error', message, scope: 'asr' });
      },
    });
  }

  init(): void {
    this.send({ type: 'ready', sessionId: this.sessionId, telemetry: this.snapshot() });
  }

  handleBinaryAudio(chunk: Buffer): void {
    if (this.closed) return;
    this.asr.pushPcm16(chunk);
  }

  handleClientMessage(msg: ClientMessage): void {
    if (this.closed) return;
    switch (msg.type) {
      case 'ping':
        this.send({ type: 'pong', ts: msg.ts });
        break;
      case 'start_listening':
        this.asr.start();
        if (this.state === 'IDLE') this.setState('LISTENING', 'Microphone active');
        break;
      case 'stop_listening':
        this.asr.flush();
        this.asr.close();
        this.userSpeaking = false;
        if (this.state === 'LISTENING') this.setState('IDLE', 'Microphone stopped');
        this.scheduleIdleInjection();
        break;
      case 'vad_speech_start':
        this.handleVad('speech_start', 'client');
        break;
      case 'vad_speech_end':
        this.handleVad('speech_end', 'client');
        break;
      case 'barge_in_request':
        this.triggerBargeIn(msg.reason ?? 'Manual interrupt requested');
        break;
      case 'text_input': {
        const text = msg.text.trim();
        if (!text) return;
        if (this.state === 'THINKING' || this.state === 'SPEAKING') {
          this.triggerBargeIn('New user message interrupted active turn');
        }
        void this.handleFinalUtterance(text, Boolean(msg.simulateIncomplete));
        break;
      }
      case 'reset_session':
        this.triggerBargeIn('Session reset');
        if (this.injectionTimer) {
          clearTimeout(this.injectionTimer);
          this.injectionTimer = null;
        }
        this.pendingUtterance = '';
        this.history = [];
        this.injectionQueue = [];
        this.jobs.clear();
        this.lastGate = undefined;
        this.lastTtftMs = undefined;
        this.lastTtfaMs = undefined;
        this.lastSentenceCount = undefined;
        this.setState('IDLE', 'Session cleared');
        this.emitTelemetry();
        break;
    }
  }

  triggerBargeIn(reason = 'User speech detected'): void {
    const turnController = this.abortController;
    const gateController = this.gateController;
    if (!turnController && !gateController) return;

    const abortedTurnId = this.activeTurnId;
    this.abortController = null;
    this.gateController = null;
    turnController?.abort();
    gateController?.abort();
    this.abortedTurns += 1;
    this.send({ type: 'barge_in', abortedTurnId, reason });
    this.setState(this.userSpeaking ? 'LISTENING' : 'IDLE', 'Barge-in flushed output');
    this.emitTelemetry();
    this.scheduleIdleInjection();
  }

  private handleVad(event: 'speech_start' | 'speech_end', source: 'asr' | 'client'): void {
    if (this.closed) return;
    this.send({ type: 'vad', event, source });
    if (event === 'speech_start') {
      this.userSpeaking = true;
      if (this.injectionTimer) {
        clearTimeout(this.injectionTimer);
        this.injectionTimer = null;
      }
      if (this.state === 'THINKING' || this.state === 'SPEAKING') {
        this.triggerBargeIn(`Barge-in triggered by ${source} VAD`);
      } else if (this.state === 'IDLE') {
        this.setState('LISTENING', `Speech started (${source})`);
      }
    } else {
      this.userSpeaking = false;
      if (this.state === 'LISTENING') {
        this.setState('IDLE', `Speech ended (${source})`);
      }
      this.scheduleIdleInjection();
    }
  }

  private async handleFinalUtterance(text: string, simulateIncomplete = false): Promise<void> {
    if (this.closed) return;
    const combined = [this.pendingUtterance, text].filter(Boolean).join(' ').trim();
    this.send({ type: 'transcript', text, isFinal: true });
    this.setState('THINKING', 'Evaluating sarvam-prism gate');

    // Supersede any in-flight gate request so stale decisions can never win a race.
    this.gateController?.abort();
    const gateAbort = new AbortController();
    this.gateController = gateAbort;
    const recentContext = this.history
      .slice(-4)
      .map((m) => `${m.role}: ${m.content}`)
      .join(' | ');

    let gate: GateResult;
    try {
      gate = await this.deps.route(combined, recentContext, gateAbort.signal, simulateIncomplete);
    } catch (err) {
      if (gateAbort.signal.aborted || this.closed) return;
      if (this.gateController === gateAbort) this.gateController = null;
      this.send({
        type: 'error',
        message: err instanceof Error ? err.message : 'sarvam-prism gate error',
        scope: 'router',
      });
      this.setState('IDLE', 'Gate failed');
      this.scheduleIdleInjection();
      return;
    }

    if (this.gateController === gateAbort) this.gateController = null;
    if (gateAbort.signal.aborted || this.closed) return;
    this.lastGate = gate;
    this.send({ type: 'gate_decision', utterance: combined, gate });
    this.emitTelemetry();

    if (gate.decision === 'CONTINUE_LISTENING') {
      this.pendingUtterance = combined;
      this.setState('LISTENING', 'Holding turn — awaiting completion');
      this.emitTelemetry();
      return;
    }

    this.pendingUtterance = '';
    this.history.push({ role: 'user', content: combined });
    if (this.history.length > 20) this.history = this.history.slice(-20);

    if (gate.decision === 'DELEGATE_DEEP_WORK') {
      // Spawn async deep work without awaiting it in the voice loop.
      const job = this.jobs.enqueue(combined);
      await this.runFastTurn({
        mode: 'delegation_ack',
        jobId: job.jobId,
        extraSystemNote:
          `A background sarvam-105b job (${job.jobId}) just started for the user's request: "${combined}". ` +
          'Acknowledge briefly in 1-2 short spoken sentences and invite the user to keep chatting while it runs.',
      });
      return;
    }

    await this.runFastTurn({ mode: 'quick_reply' });
  }

  private async runFastTurn(opts: {
    mode: 'quick_reply' | 'delegation_ack' | 'job_announcement';
    jobId?: string;
    extraSystemNote?: string;
    mockTextOverride?: string;
  }): Promise<void> {
    if (this.closed) return;

    // Cancel any overlapping turn before starting the next monotonic turnId.
    if (this.abortController || this.gateController) {
      this.triggerBargeIn('Superseded by newer turn');
    }

    const turnId = ++this.turnSeq;
    this.activeTurnId = turnId;
    const controller = new AbortController();
    this.abortController = controller;
    const signal = controller.signal;

    const turnStartedMs = performance.now();
    let ttftMs: number | undefined;
    let ttfaMs: number | undefined;
    let seq = 0;
    let fullText = '';
    const chunker = new SentenceChunker(12);
    let ttsChain: Promise<void> = Promise.resolve();
    let ttsError: unknown;

    this.setState('THINKING', `Turn #${turnId} (${opts.mode})`);
    this.send({ type: 'assistant_start', turnId, mode: opts.mode, jobId: opts.jobId });
    this.emitTelemetry();

    const enqueueSentence = (sentence: string) => {
      const mySeq = seq++;
      this.send({ type: 'sentence_queued', turnId, seq: mySeq, sentence });
      ttsChain = ttsChain
        .then(async () => {
          if (signal.aborted || this.closed || this.activeTurnId !== turnId) return;
          for await (const audio of this.deps.streamTts(sentence, mySeq, signal)) {
            if (signal.aborted || this.closed || this.activeTurnId !== turnId) return;
            if (ttfaMs === undefined) {
              ttfaMs = Math.round(performance.now() - turnStartedMs);
              this.lastTtfaMs = ttfaMs;
              this.setState('SPEAKING', `Streaming audio chunk #${mySeq}`);
            }
            this.send({
              type: 'audio_chunk',
              turnId,
              seq: mySeq,
              audioBase64: audio.audioBase64,
              mimeType: audio.mimeType,
              sentence: mySeq === 0 ? sentence : undefined,
            });
          }
        })
        .catch((err) => {
          if (signal.aborted || this.closed || this.activeTurnId !== turnId) return;
          if (err instanceof Error && err.name === 'AbortError') return;
          ttsError ??= err;
        });
    };

    const messages: ChatMessage[] = [
      {
        role: 'system',
        content: opts.extraSystemNote
          ? `${FAST_VOICE_SYSTEM_PROMPT}\n${opts.extraSystemNote}`
          : FAST_VOICE_SYSTEM_PROMPT,
      },
      ...this.history.slice(-10),
    ];

    try {
      for await (const delta of this.deps.streamFast(messages, signal, {
        mode: opts.mode,
        mockTextOverride: opts.mockTextOverride,
      })) {
        if (signal.aborted || this.closed) break;
        if (ttftMs === undefined) {
          ttftMs = Math.round(performance.now() - turnStartedMs);
          this.lastTtftMs = ttftMs;
        }
        fullText += delta;
        this.send({ type: 'llm_delta', turnId, delta, text: fullText });
        for (const sentence of chunker.push(delta)) {
          enqueueSentence(sentence);
        }
      }

      if (!signal.aborted && !this.closed) {
        for (const sentence of chunker.flush()) {
          enqueueSentence(sentence);
        }
        await ttsChain;
        if (ttsError) throw ttsError;
      }

      if (signal.aborted || this.closed || this.activeTurnId !== turnId) {
        return;
      }

      this.lastSentenceCount = seq;
      const cleaned = fullText.trim();
      if (cleaned) this.history.push({ role: 'assistant', content: cleaned });
      this.send({ type: 'assistant_complete', turnId, text: cleaned, ttftMs, ttfaMs });
    } catch (err) {
      if (signal.aborted || (err instanceof Error && err.name === 'AbortError')) {
        return;
      }
      this.send({
        type: 'error',
        message: err instanceof Error ? err.message : 'Fast voice turn error',
        scope: 'fast_turn',
      });
    } finally {
      if (this.abortController === controller) {
        this.abortController = null;
        this.setState('IDLE', `Turn #${turnId} complete`);
        this.emitTelemetry();
        this.scheduleIdleInjection();
      }
    }
  }

  private scheduleIdleInjection(): void {
    if (this.closed || this.injectionQueue.length === 0) return;
    if (this.userSpeaking || this.state !== 'IDLE' || this.abortController || this.gateController) {
      return;
    }
    if (this.injectionTimer) return;

    this.injectionTimer = setTimeout(() => {
      this.injectionTimer = null;
      if (
        this.closed ||
        this.userSpeaking ||
        this.state !== 'IDLE' ||
        this.abortController ||
        this.gateController
      ) {
        return;
      }
      const job = this.injectionQueue.shift();
      if (!job) return;
      const announcement =
        job.status === 'completed' && job.result
          ? job.result.summary
          : `Just a heads up, the background job ${job.jobId} hit an error and could not finish.`;
      void this.runFastTurn({
        mode: 'job_announcement',
        jobId: job.jobId,
        extraSystemNote:
          `Announce the completed background task (${job.jobId}) naturally in 1-2 short spoken sentences: ${announcement}`,
        mockTextOverride: announcement,
      });
    }, 280);
  }

  private setState(next: SessionState, reason?: string): void {
    if (this.state === next) return;
    this.state = next;
    this.send({ type: 'state_change', state: next, turnId: this.activeTurnId, reason });
  }

  snapshot(): TelemetrySnapshot {
    const counts = this.jobs.counts();
    return {
      mockMode: config.mockMode,
      activeTurnId: this.activeTurnId,
      abortedTurns: this.abortedTurns,
      lastGate: this.lastGate,
      lastTtftMs: this.lastTtftMs,
      lastTtfaMs: this.lastTtfaMs,
      lastSentenceCount: this.lastSentenceCount,
      activeJobCount: counts.active,
      completedJobCount: counts.completed,
      queuedInjectionCount: this.injectionQueue.length,
      models: { ...config.models },
    };
  }

  private emitTelemetry(): void {
    if (!this.closed) this.send({ type: 'telemetry', telemetry: this.snapshot() });
  }

  close(): void {
    this.closed = true;
    if (this.injectionTimer) {
      clearTimeout(this.injectionTimer);
      this.injectionTimer = null;
    }
    this.abortController?.abort();
    this.abortController = null;
    this.gateController?.abort();
    this.gateController = null;
    this.asr.close();
    this.jobs.clear();
  }
}
