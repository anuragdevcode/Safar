import { decodePcmFrame } from './protocol';

export interface PlayerCallbacks {
  onPlaybackProgress?: (turnId: number, playedSeq: number) => void;
  onPlaybackIdle?: (turnId: number) => void;
  onFirstPlay?: (turnId: number) => void;
}

/**
 * Direct Int16 PCM AudioBuffer scheduler with:
 * - Zero container decode overhead (instant Float32Array scheduling)
 * - Separate gain path for soft active-listening backchannels (72% level)
 * - Soft-ducking (28%) on possible barge-in + 5 ms anti-click fade on flush
 * - AnalyserNode downlink RMS feed for 3-layer speaker echo correlation
 */
export class AudioPlayer {
  private context: AudioContext | null = null;
  private masterGain: GainNode | null = null;
  private backchannelGain: GainNode | null = null;
  private analyser: AnalyserNode | null = null;
  private analyserData: Float32Array<ArrayBuffer> = new Float32Array(new ArrayBuffer(256 * 4));
  private nextStartTime = 0;
  private bcNextStartTime = 0;
  private activeTurnId: number | null = null;
  private abortedTurns = new Set<number>();
  private playingSources = new Set<AudioBufferSourceNode>();
  private backchannelSources = new Set<AudioBufferSourceNode>();
  private firstPlayedTurns = new Set<number>();
  private firstPlayStartedAt = 0;
  private echoTailUntil = 0;
  private ducked = false;
  private fadeTimer: number | null = null;

  constructor(private readonly callbacks: PlayerCallbacks = {}) {}

  private ensureContext(): { ctx: AudioContext; gain: GainNode; bcGain: GainNode } {
    if (!this.context) {
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!AudioCtx) {
        throw new Error('Web Audio is not supported in this browser.');
      }
      this.context = new AudioCtx();
      this.masterGain = this.context.createGain();
      this.backchannelGain = this.context.createGain();
      this.analyser = this.context.createAnalyser();
      this.analyser.fftSize = 512;
      this.analyserData = new Float32Array(new ArrayBuffer(this.analyser.fftSize * 4));
      this.masterGain.gain.value = 1;
      this.backchannelGain.gain.value = 0.72;
      this.masterGain.connect(this.analyser);
      this.backchannelGain.connect(this.analyser);
      this.analyser.connect(this.context.destination);
    }
    if (this.context.state === 'suspended') {
      void this.context.resume().catch(() => {});
    }
    return { ctx: this.context, gain: this.masterGain!, bcGain: this.backchannelGain! };
  }

  unlock(): void {
    try {
      const { ctx } = this.ensureContext();
      // iOS Safari / WKWebView unlocks Web Audio playback only when a buffer starts inside the tap gesture.
      const silent = ctx.createBuffer(1, 1, ctx.sampleRate);
      const src = ctx.createBufferSource();
      src.buffer = silent;
      src.connect(ctx.destination);
      src.start(0);
    } catch {
      // Ignore unlock failures; playback surfaces errors if needed.
    }
  }

  isPlaying(): boolean {
    return this.playingSources.size > 0;
  }

  isInEchoWindow(): boolean {
    return (
      this.playingSources.size > 0 ||
      this.backchannelSources.size > 0 ||
      performance.now() < this.echoTailUntil
    );
  }

  getPlaybackRms(): number {
    if (!this.analyser || (this.playingSources.size === 0 && this.backchannelSources.size === 0)) {
      return 0;
    }
    this.analyser.getFloatTimeDomainData(this.analyserData);
    let sumSq = 0;
    for (let i = 0; i < this.analyserData.length; i++) {
      sumSq += this.analyserData[i] * this.analyserData[i];
    }
    return Math.sqrt(sumSq / this.analyserData.length);
  }

  getPlaybackAgeMs(): number {
    return this.playingSources.size === 0 ? Infinity : performance.now() - this.firstPlayStartedAt;
  }

  setDucking(duck: boolean): void {
    if (this.ducked === duck || !this.context || !this.masterGain) return;
    this.ducked = duck;
    const now = this.context.currentTime;
    this.masterGain.gain.cancelScheduledValues(now);
    this.masterGain.gain.setValueAtTime(this.masterGain.gain.value, now);
    this.masterGain.gain.linearRampToValueAtTime(duck ? 0.28 : 1, now + (duck ? 0.035 : 0.14));
  }

  private markAborted(turnId: number): void {
    this.abortedTurns.add(turnId);
    if (this.abortedTurns.size > 50) {
      const first = this.abortedTurns.values().next().value;
      if (first !== undefined) this.abortedTurns.delete(first);
    }
  }

  enqueueBinaryFrame(frameBuffer: ArrayBuffer): { turnId: number; seq: number; bytes: number } | null {
    const decoded = decodePcmFrame(frameBuffer);
    if (!decoded) return null;
    const { turnId, seq, sampleRate, pcm } = decoded;
    if (this.abortedTurns.has(turnId)) return null;

    if (turnId >= 100000) {
      const { ctx, bcGain } = this.ensureContext();
      const audioBuffer = ctx.createBuffer(1, pcm.length, sampleRate);
      const channel = audioBuffer.getChannelData(0);
      for (let i = 0; i < pcm.length; i++) channel[i] = pcm[i] / 32768;
      const source = ctx.createBufferSource();
      source.buffer = audioBuffer;
      source.connect(bcGain);
      const startAt = Math.max(ctx.currentTime + 0.01, this.bcNextStartTime);
      this.bcNextStartTime = startAt + audioBuffer.duration;
      this.backchannelSources.add(source);
      source.onended = () => {
        this.backchannelSources.delete(source);
        try {
          source.disconnect();
        } catch {
          // Ignore disconnect errors.
        }
        if (this.backchannelSources.size === 0) {
          this.echoTailUntil = Math.max(this.echoTailUntil, performance.now() + 300);
        }
      };
      source.start(startAt);
      return { turnId, seq, bytes: pcm.byteLength };
    }

    if (this.activeTurnId !== null && turnId < this.activeTurnId) return null;
    if (this.activeTurnId !== turnId) {
      this.activeTurnId = turnId;
      if (this.fadeTimer !== null) {
        window.clearTimeout(this.fadeTimer);
        this.fadeTimer = null;
      }
      if (this.context && this.masterGain) {
        const t = this.context.currentTime;
        this.masterGain.gain.cancelScheduledValues(t);
        this.masterGain.gain.setValueAtTime(1, t);
      }
      this.ducked = false;
    }

    const { ctx, gain } = this.ensureContext();
    const audioBuffer = ctx.createBuffer(1, pcm.length, sampleRate);
    const channel = audioBuffer.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) {
      channel[i] = pcm[i] / 32768;
    }

    const source = ctx.createBufferSource();
    source.buffer = audioBuffer;
    source.connect(gain);

    const startAt = Math.max(ctx.currentTime + 0.01, this.nextStartTime);
    this.nextStartTime = startAt + audioBuffer.duration;
    this.playingSources.add(source);

    if (!this.firstPlayedTurns.has(turnId)) {
      this.firstPlayedTurns.add(turnId);
      this.firstPlayStartedAt = performance.now();
      if (this.firstPlayedTurns.size > 60) {
        const first = this.firstPlayedTurns.values().next().value;
        if (first !== undefined) this.firstPlayedTurns.delete(first);
      }
      this.callbacks.onFirstPlay?.(turnId);
    }

    source.onended = () => {
      this.playingSources.delete(source);
      try {
        source.disconnect();
      } catch {
        // Already disconnected by flush.
      }
      if (!this.abortedTurns.has(turnId)) {
        this.callbacks.onPlaybackProgress?.(turnId, seq);
      }
      if (this.playingSources.size === 0) {
        this.echoTailUntil = performance.now() + 320;
        this.setDucking(false);
        if (this.activeTurnId === turnId) {
          this.activeTurnId = null;
          this.callbacks.onPlaybackIdle?.(turnId);
        }
      }
    };

    source.start(startAt);
    return { turnId, seq, bytes: pcm.byteLength };
  }

  private stopSourcesWithFade(): void {
    if (this.fadeTimer !== null) {
      window.clearTimeout(this.fadeTimer);
      this.fadeTimer = null;
    }
    const sources = Array.from(this.playingSources);
    this.playingSources.clear();
    if (sources.length === 0) {
      this.nextStartTime = this.context?.currentTime ?? 0;
      return;
    }
    const ctx = this.context;
    const gain = this.masterGain;
    if (ctx && gain) {
      const now = ctx.currentTime;
      gain.gain.cancelScheduledValues(now);
      gain.gain.setValueAtTime(gain.gain.value, now);
      gain.gain.linearRampToValueAtTime(0.0001, now + 0.005);
      this.fadeTimer = window.setTimeout(() => {
        this.fadeTimer = null;
        for (const s of sources) {
          try {
            s.stop(0);
            s.disconnect();
          } catch {
            // Already stopped.
          }
        }
        if (this.context && this.masterGain) {
          const t = this.context.currentTime;
          this.masterGain.gain.cancelScheduledValues(t);
          this.masterGain.gain.setValueAtTime(1, t);
          this.ducked = false;
        }
      }, 10);
      this.nextStartTime = ctx.currentTime;
    } else {
      for (const s of sources) {
        try {
          s.stop(0);
          s.disconnect();
        } catch {
          // Already stopped.
        }
      }
    }
  }

  flush(abortedTurnId?: number): void {
    if (abortedTurnId !== undefined) {
      this.markAborted(abortedTurnId);
    } else if (this.activeTurnId !== null) {
      this.markAborted(this.activeTurnId);
    }
    this.echoTailUntil = performance.now() + 250;
    this.backchannelSources.forEach((s) => {
      try {
        s.stop(0);
        s.disconnect();
      } catch {
        // Ignore already stopped.
      }
    });
    this.backchannelSources.clear();
    this.bcNextStartTime = this.context?.currentTime ?? 0;
    this.stopSourcesWithFade();
    if (abortedTurnId === undefined || this.activeTurnId === abortedTurnId) {
      this.activeTurnId = null;
    }
  }

  dispose(): void {
    if (this.fadeTimer !== null) {
      window.clearTimeout(this.fadeTimer);
      this.fadeTimer = null;
    }
    this.abortedTurns.clear();
    this.firstPlayedTurns.clear();
    this.backchannelSources.forEach((s) => {
      try {
        s.stop(0);
        s.disconnect();
      } catch {
        // Ignore already stopped.
      }
    });
    this.backchannelSources.clear();
    this.bcNextStartTime = this.context?.currentTime ?? 0;
    this.stopSourcesWithFade();
    this.activeTurnId = null;
    void this.context?.close().catch(() => {});
    this.context = null;
    this.masterGain = null;
  }
}
