import type { AudioOutputMode } from './protocol';

export interface MicCallbacks {
  onPcmChunk: (pcm16: ArrayBuffer) => void;
  onLevel: (level: number) => void;
  onPossibleSpeech: () => void;
  onFalseAlarm: () => void;
  onEchoSuppressed: () => void;
  onSpeechStart: (energy: number) => void;
  onConfirmedBargeIn: (energy: number) => void;
  onSpeechEnd: () => void;
  onError: (message: string) => void;
}

const HISTORY_LEN = 32;
const CORR_WINDOW = 14;
const MAX_ECHO_LAG = 10;

function pearsonCorr(a: number[], b: number[], lag: number, len: number): number {
  const end = a.length;
  const start = Math.max(lag, end - len);
  const n = end - start;
  if (n < 6) return 0;
  let meanA = 0;
  let meanB = 0;
  for (let i = start; i < end; i++) {
    meanA += a[i];
    meanB += b[i - lag];
  }
  meanA /= n;
  meanB /= n;
  let num = 0;
  let denA = 0;
  let denB = 0;
  for (let i = start; i < end; i++) {
    const da = a[i] - meanA;
    const db = b[i - lag] - meanB;
    num += da * db;
    denA += da * da;
    denB += db * db;
  }
  const denom = Math.sqrt(denA * denB);
  return denom > 1e-7 ? num / denom : 0;
}

/**
 * 32 ms frame (512 samples @ 16 kHz) microphone capture with adaptive speaker echo rejection.
 * In `speakers` mode, correlates mic energy against live downlink playback across 0..320 ms
 * room delays and zeroes correlated echo frames before uploading to `saaras:v4`.
 */
export class MicStreamer {
  private stream: MediaStream | null = null;
  private context: AudioContext | null = null;
  private source: MediaStreamAudioSourceNode | null = null;
  private worklet: AudioWorkletNode | null = null;
  private legacyNode: ScriptProcessorNode | null = null;
  private silentGain: GainNode | null = null;
  private speaking = false;
  private ducked = false;
  private muted = false;
  private onsetCount = 0;
  private quietCount = 0;
  private noiseFloor = 0.008;
  private echoGain = 0.35;
  private micHistory: number[] = [];
  private spkHistory: number[] = [];
  private lastEchoLogMs = 0;
  private mutedFrame: ArrayBuffer = new ArrayBuffer(1024);
  private audioMode: AudioOutputMode = 'speakers';
  private active = false;
  private startSeq = 0;
  private legacyResamplePos = 0;

  constructor(
    private readonly callbacks: MicCallbacks,
    private readonly isInEchoWindow: () => boolean,
    private readonly getPlaybackRms: () => number = () => 0,
    private readonly getPlaybackAgeMs: () => number = () => Infinity,
  ) {}

  setAudioMode(mode: AudioOutputMode): void {
    this.audioMode = mode;
    if (mode === 'headphones') {
      this.ducked = false;
      this.callbacks.onFalseAlarm();
    }
  }

  setMuted(muted: boolean): void {
    this.muted = muted;
    if (muted && this.speaking) {
      this.speaking = false;
      this.ducked = false;
      this.onsetCount = 0;
      this.quietCount = 0;
      this.callbacks.onFalseAlarm();
      this.callbacks.onSpeechEnd();
    }
    if (muted) this.callbacks.onLevel(0);
  }

  async start(): Promise<boolean> {
    if (this.active) return true;
    if (!navigator.mediaDevices?.getUserMedia) {
      this.callbacks.onError('Microphone capture is not supported in this browser.');
      return false;
    }

    // Create/resume AudioContext synchronously inside the tap gesture before any await
    // so iOS Safari and Chrome on iOS (WKWebView) do not drop user activation.
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) {
      this.callbacks.onError('Web Audio is not supported in this browser.');
      return false;
    }

    let context: AudioContext | null = null;
    let stream: MediaStream | null = null;
    const attempt = ++this.startSeq;
    try {
      context = new AudioCtx();
      if (context.state === 'suspended') {
        void context.resume().catch(() => {});
      }

      // Invoke getUserMedia immediately inside the tap gesture; fall back if mobile rejects constraints.
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: {
            channelCount: 1,
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          },
        });
      } catch (constraintErr) {
        if (
          constraintErr instanceof DOMException &&
          (constraintErr.name === 'OverconstrainedError' ||
            constraintErr.name === 'ConstraintNotSatisfiedError')
        ) {
          stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        } else {
          throw constraintErr;
        }
      }

      if (attempt !== this.startSeq) {
        stream.getTracks().forEach((track) => track.stop());
        void context.close().catch(() => {});
        return false;
      }

      if (context.state === 'suspended') {
        await context.resume().catch(() => {});
      }
      if (attempt !== this.startSeq) {
        stream.getTracks().forEach((track) => track.stop());
        void context.close().catch(() => {});
        return false;
      }

      const source = context.createMediaStreamSource(stream);
      const silentGain = context.createGain();
      silentGain.gain.value = 0;
      silentGain.connect(context.destination);

      this.stream = stream;
      this.context = context;
      this.source = source;
      this.silentGain = silentGain;
      this.active = true;

      let workletAttached = false;
      if (context.audioWorklet) {
        try {
          await context.audioWorklet.addModule('/pcm-worklet.js');
          if (!this.active || attempt !== this.startSeq) {
            if (attempt === this.startSeq) {
              this.stop();
            } else {
              stream.getTracks().forEach((track) => track.stop());
              void context.close().catch(() => {});
            }
            return false;
          }
          const worklet = new AudioWorkletNode(context, 'pcm-capture-processor');
          worklet.port.onmessage = (event) => {
            this.handlePcmFrame(event.data as ArrayBuffer);
          };
          source.connect(worklet);
          worklet.connect(silentGain);
          this.worklet = worklet;
          workletAttached = true;
        } catch {
          if (!this.active || attempt !== this.startSeq) {
            if (attempt !== this.startSeq) {
              stream.getTracks().forEach((track) => track.stop());
              void context.close().catch(() => {});
            }
            return false;
          }
          // Fall back smoothly to ScriptProcessorNode on older iOS / WebView builds.
          workletAttached = false;
        }
      }

      if (!workletAttached) {
        this.legacyResamplePos = 0;
        const processor = context.createScriptProcessor(2048, 1, 1);
        processor.onaudioprocess = (event) => {
          const input = event.inputBuffer.getChannelData(0);
          const ratio = context!.sampleRate / 16000;
          const samples: number[] = [];
          while (this.legacyResamplePos < input.length) {
            const sample = Math.max(-1, Math.min(1, input[Math.floor(this.legacyResamplePos)]));
            samples.push(sample < 0 ? sample * 0x8000 : sample * 0x7fff);
            this.legacyResamplePos += ratio;
          }
          this.legacyResamplePos -= input.length;
          if (samples.length === 0) return;
          const pcm = Int16Array.from(samples);
          this.handlePcmFrame(pcm.buffer);
        };
        source.connect(processor);
        processor.connect(silentGain);
        this.legacyNode = processor;
      }
      return true;
    } catch (err) {
      stream?.getTracks().forEach((track) => track.stop());
      if (attempt !== this.startSeq) {
        if (context) void context.close().catch(() => {});
        return false;
      }
      if (!this.context && context) {
        void context.close().catch(() => {});
      }
      this.stop();
      this.callbacks.onError(this.formatMicError(err));
      return false;
    }
  }

  private formatMicError(err: unknown): string {
    if (err instanceof DOMException) {
      if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError') {
        return 'Microphone access is blocked. Allow microphone permission for this site in your browser settings, then tap the compass again.';
      }
      if (err.name === 'NotFoundError' || err.name === 'DevicesNotFoundError') {
        return 'No microphone was found on this device.';
      }
      if (err.name === 'NotReadableError' || err.name === 'TrackStartError') {
        return 'Your microphone is busy in another app. Close it and tap the compass again.';
      }
    }
    return err instanceof Error ? err.message : 'Unable to access microphone.';
  }

  private handlePcmFrame(buffer: ArrayBuffer): void {
    if (!this.active || this.muted) return;
    const pcm = new Int16Array(buffer);
    if (pcm.length === 0) return;

    let sumSq = 0;
    for (let i = 0; i < pcm.length; i++) {
      const n = pcm[i] / 32768;
      sumSq += n * n;
    }
    const rms = Math.sqrt(sumSq / pcm.length);
    const playbackRms = this.getPlaybackRms();
    const echoActive = this.audioMode === 'speakers' && this.isInEchoWindow();

    this.micHistory.push(rms);
    this.spkHistory.push(playbackRms);
    if (this.micHistory.length > HISTORY_LEN) this.micHistory.shift();
    if (this.spkHistory.length > HISTORY_LEN) this.spkHistory.shift();

    this.callbacks.onLevel(Math.min(1, rms * 10));

    let bestCorr = 0;
    let delayedSpk = playbackRms;
    if (echoActive && this.micHistory.length >= 12) {
      for (let lag = 0; lag <= MAX_ECHO_LAG; lag++) {
        if (lag >= this.spkHistory.length - 4) break;
        const c = pearsonCorr(this.micHistory, this.spkHistory, lag, CORR_WINDOW);
        if (c > bestCorr) {
          bestCorr = c;
          delayedSpk = this.spkHistory[this.spkHistory.length - 1 - lag] ?? playbackRms;
        }
      }
      const recentPeakSpk = Math.max(...this.spkHistory.slice(-10));
      delayedSpk = Math.max(delayedSpk, recentPeakSpk * 0.7);
      if (bestCorr >= 0.65 && delayedSpk > 0.02) {
        const instantGain = Math.min(0.95, Math.max(0.05, rms / delayedSpk));
        this.echoGain = this.echoGain * 0.9 + instantGain * 0.1;
      }
    }

    const predictedEcho = delayedSpk * this.echoGain;
    const isLikelyEcho =
      echoActive &&
      (this.getPlaybackAgeMs() < 340 ||
        (bestCorr >= 0.6 && rms <= Math.max(0.095, predictedEcho * 2.2)) ||
        rms <= Math.max(0.055, predictedEcho * 1.65));

    const onsetThreshold = echoActive
      ? Math.max(0.072, predictedEcho * 2.05, this.noiseFloor * 5.0)
      : Math.max(0.022, this.noiseFloor * 2.8);
    const quietThreshold = Math.max(0.015, this.noiseFloor * 1.85);

    let outbound = buffer;
    if (isLikelyEcho && rms > this.noiseFloor * 2.0) {
      if (this.mutedFrame.byteLength !== buffer.byteLength) {
        this.mutedFrame = new ArrayBuffer(buffer.byteLength);
      }
      outbound = this.mutedFrame;
      if (performance.now() - this.lastEchoLogMs > 1200) {
        this.lastEchoLogMs = performance.now();
        this.callbacks.onEchoSuppressed();
      }
    }

    if (!this.speaking) {
      const clearlyUser =
        !isLikelyEcho &&
        rms >= onsetThreshold &&
        (!echoActive || bestCorr < 0.56 || rms > Math.max(0.095, predictedEcho * 2.3));

      if (clearlyUser) {
        this.onsetCount += 1;
        if (echoActive && !this.ducked && this.onsetCount >= 2) {
          this.ducked = true;
          this.callbacks.onPossibleSpeech();
        }
        const needed = echoActive ? 7 : 3;
        if (this.onsetCount >= needed) {
          this.speaking = true;
          this.ducked = false;
          this.quietCount = 0;
          if (echoActive || (this.audioMode === 'headphones' && this.isInEchoWindow())) {
            // Always announce speech onset so the server tracks `_user_speaking` and state,
            // then send the echo-verified barge-in request.
            this.callbacks.onSpeechStart(rms);
            this.callbacks.onConfirmedBargeIn(rms);
          } else {
            this.callbacks.onSpeechStart(rms);
          }
        }
      } else {
        if (this.ducked) {
          this.ducked = false;
          this.callbacks.onFalseAlarm();
        }
        this.onsetCount = 0;
        if (!echoActive) {
          this.noiseFloor = Math.min(0.025, this.noiseFloor * 0.94 + rms * 0.06);
        }
      }
    } else if (rms < quietThreshold || (isLikelyEcho && rms < onsetThreshold)) {
      this.quietCount += 1;
      if (this.quietCount >= 22) {
        this.speaking = false;
        this.onsetCount = 0;
        this.quietCount = 0;
        this.callbacks.onSpeechEnd();
      }
    } else {
      this.quietCount = 0;
    }

    this.callbacks.onPcmChunk(outbound);
  }

  stop(): void {
    this.startSeq += 1;
    this.active = false;
    this.speaking = false;
    this.ducked = false;
    this.onsetCount = 0;
    this.quietCount = 0;
    this.micHistory = [];
    this.spkHistory = [];
    this.legacyResamplePos = 0;
    if (this.worklet) this.worklet.port.onmessage = null;
    this.worklet?.disconnect();
    this.legacyNode?.disconnect();
    this.source?.disconnect();
    this.silentGain?.disconnect();
    this.stream?.getTracks().forEach((track) => track.stop());
    void this.context?.close().catch(() => {});
    this.worklet = null;
    this.legacyNode = null;
    this.source = null;
    this.silentGain = null;
    this.stream = null;
    this.context = null;
    this.callbacks.onLevel(0);
  }
}
