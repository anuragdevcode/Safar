export interface MicCallbacks {
  onPcmChunk: (pcm16: ArrayBuffer) => void;
  onLevel: (level: number) => void;
  onSpeechStart: (energy: number) => void;
  onSpeechEnd: () => void;
  onError: (message: string) => void;
}

/**
 * Captures 16 kHz mono Int16 PCM via AudioWorkletNode (with ScriptProcessorNode fallback)
 * and runs a lightweight client-side energy VAD for instant barge-in detection.
 */
export class MicStreamer {
  private stream: MediaStream | null = null;
  private context: AudioContext | null = null;
  private source: MediaStreamAudioSourceNode | null = null;
  private worklet: AudioWorkletNode | null = null;
  private legacyNode: ScriptProcessorNode | null = null;
  private silentGain: GainNode | null = null;
  private speaking = false;
  private onsetCount = 0;
  private quietCount = 0;
  private noiseFloor = 0.008;
  private active = false;

  constructor(
    private readonly callbacks: MicCallbacks,
    private readonly isAssistantSpeaking: () => boolean,
  ) {}

  async start(): Promise<void> {
    if (this.active) return;
    if (!navigator.mediaDevices?.getUserMedia) {
      this.callbacks.onError('Microphone capture is not supported in this browser.');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      const context = new AudioContext();
      await context.resume();

      const source = context.createMediaStreamSource(stream);
      const silentGain = context.createGain();
      silentGain.gain.value = 0;
      silentGain.connect(context.destination);

      this.stream = stream;
      this.context = context;
      this.source = source;
      this.silentGain = silentGain;
      this.active = true;

      if (context.audioWorklet) {
        await context.audioWorklet.addModule('/pcm-worklet.js');
        const worklet = new AudioWorkletNode(context, 'pcm-capture-processor');
        worklet.port.onmessage = (event) => {
          this.handlePcmFrame(event.data as ArrayBuffer);
        };
        source.connect(worklet);
        worklet.connect(silentGain);
        this.worklet = worklet;
      } else {
        // Legacy ScriptProcessorNode fallback for older browsers without AudioWorklet.
        const processor = context.createScriptProcessor(4096, 1, 1);
        processor.onaudioprocess = (event) => {
          const input = event.inputBuffer.getChannelData(0);
          const ratio = context.sampleRate / 16000;
          const outLen = Math.floor(input.length / ratio);
          const pcm = new Int16Array(outLen);
          for (let i = 0; i < outLen; i++) {
            const sample = Math.max(-1, Math.min(1, input[Math.floor(i * ratio)]));
            pcm[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
          }
          this.handlePcmFrame(pcm.buffer);
        };
        source.connect(processor);
        processor.connect(silentGain);
        this.legacyNode = processor;
      }
    } catch (err) {
      this.stop();
      this.callbacks.onError(
        err instanceof Error ? err.message : 'Unable to access microphone.',
      );
    }
  }

  private handlePcmFrame(buffer: ArrayBuffer): void {
    if (!this.active) return;
    const pcm = new Int16Array(buffer);
    if (pcm.length === 0) return;

    let sumSq = 0;
    for (let i = 0; i < pcm.length; i++) {
      const n = pcm[i] / 32768;
      sumSq += n * n;
    }
    const rms = Math.sqrt(sumSq / pcm.length);
    this.callbacks.onLevel(Math.min(1, rms * 10));

    // Adaptive noise floor + higher barge-in threshold when speakers may be active.
    const assistantActive = this.isAssistantSpeaking();
    const onsetThreshold = Math.max(
      assistantActive ? 0.055 : 0.022,
      this.noiseFloor * (assistantActive ? 4.5 : 2.8),
    );
    const quietThreshold = Math.max(0.015, this.noiseFloor * 1.9);

    if (!this.speaking) {
      if (rms >= onsetThreshold) {
        this.onsetCount += 1;
        if (this.onsetCount >= (assistantActive ? 3 : 2)) {
          this.speaking = true;
          this.quietCount = 0;
          this.callbacks.onSpeechStart(rms);
        }
      } else {
        this.onsetCount = 0;
        if (!assistantActive) {
          this.noiseFloor = Math.min(0.025, this.noiseFloor * 0.94 + rms * 0.06);
        }
      }
    } else if (rms < quietThreshold) {
      this.quietCount += 1;
      if (this.quietCount >= 14) {
        this.speaking = false;
        this.onsetCount = 0;
        this.quietCount = 0;
        this.callbacks.onSpeechEnd();
      }
    } else {
      this.quietCount = 0;
    }

    this.callbacks.onPcmChunk(buffer);
  }

  stop(): void {
    this.active = false;
    this.speaking = false;
    this.onsetCount = 0;
    this.quietCount = 0;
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
