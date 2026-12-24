// Send ~20 ms of real microphone input at a time. The output stays silent.
class VoiceCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.frame = new Float32Array(Math.round(sampleRate / 50));
    this.offset = 0;
  }

  process(inputs) {
    const channel = inputs[0]?.[0];
    if (channel) {
      for (const sample of channel) {
        this.frame[this.offset++] = sample;
        if (this.offset === this.frame.length) {
          const frame = this.frame;
          this.port.postMessage(frame, [frame.buffer]);
          this.frame = new Float32Array(Math.round(sampleRate / 50));
          this.offset = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor('voice-capture', VoiceCapture);
