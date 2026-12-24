/**
 * AudioWorkletProcessor that downsamples incoming microphone Float32 audio
 * to 16 kHz mono Int16 PCM (512 samples = 32 ms chunks) for low-latency VAD and ASR.
 */
class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.targetRate = 16000;
    this.chunkSamples = 512;
    this.outBuffer = new Int16Array(this.chunkSamples);
    this.outIndex = 0;
    this.resamplePos = 0;
  }

  process(inputs) {
    const input = inputs[0]?.[0];
    if (!input || input.length === 0) return true;

    const ratio = sampleRate / this.targetRate;
    while (this.resamplePos < input.length) {
      const idx = Math.floor(this.resamplePos);
      const sample = Math.max(-1, Math.min(1, input[idx]));
      this.outBuffer[this.outIndex++] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
      this.resamplePos += ratio;

      if (this.outIndex >= this.chunkSamples) {
        const packet = this.outBuffer;
        this.port.postMessage(packet.buffer, [packet.buffer]);
        this.outBuffer = new Int16Array(this.chunkSamples);
        this.outIndex = 0;
      }
    }
    this.resamplePos -= input.length;
    return true;
  }
}

registerProcessor('pcm-capture-processor', PcmCaptureProcessor);
