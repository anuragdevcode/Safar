// All durations here are measured in 20 ms microphone frames, independent of UI timers.
export class SpeechGate {
  private noise = 0.003;
  private onset = 0;
  private quiet = 0;
  private duration = 0;
  private floor = Infinity;

  reset() {
    this.onset = this.quiet = this.duration = 0;
    this.floor = Infinity;
  }

  step(level: number, playback: boolean) {
    if (!this.duration) {
      const threshold = Math.max(playback ? 0.04 : 0.011, this.noise * (playback ? 5 : 3));
      if (level >= threshold) this.onset++;
      else {
        this.onset = Math.max(0, this.onset - 2);
        if (!playback) this.noise = Math.min(0.02, this.noise * 0.97 + level * 0.03);
      }
      if (this.onset < (playback ? 12 : 6)) return 'wait';
      this.duration = this.onset;
      return 'start';
    }
    this.duration++;
    // Re-estimate the room floor from the quietest frame in each second.
    // A steady fan should not keep an utterance open indefinitely.
    this.floor = Math.min(this.floor, level);
    if (this.duration % 50 === 0) {
      this.noise = Math.min(0.02, this.floor);
      this.floor = Infinity;
    }
    this.quiet = level < Math.max(0.007, this.noise * 1.8) ? this.quiet + 1 : 0;
    if (this.quiet >= 80) {
      this.reset();
      return 'finish';
    }
    // Prefer a short gap for splitting long speech. A split never ends a user turn.
    if (this.duration >= 1250 || (this.duration >= 1000 && this.quiet === 10)) {
      this.duration = 1;
      return 'split';
    }
    return 'continue';
  }
}

// Encode mono mic samples at 16 kHz, 16-bit PCM for the existing WAV endpoint.
function wav(frames: Float32Array[], rate: number): Blob {
  const samples = new Float32Array(frames.length * frames[0].length);
  frames.forEach((frame, i) => samples.set(frame, i * frame.length));
  const count = Math.floor(samples.length * 16000 / rate);
  const data = new DataView(new ArrayBuffer(44 + count * 2));
  const label = (offset: number, value: string) => {
    for (let i = 0; i < value.length; i++) data.setUint8(offset + i, value.charCodeAt(i));
  };
  label(0, 'RIFF');
  data.setUint32(4, data.byteLength - 8, true);
  label(8, 'WAVEfmt ');
  data.setUint32(16, 16, true);
  data.setUint16(20, 1, true);
  data.setUint16(22, 1, true);
  data.setUint32(24, 16000, true);
  data.setUint32(28, 32000, true);
  data.setUint16(32, 2, true);
  data.setUint16(34, 16, true);
  label(36, 'data');
  data.setUint32(40, count * 2, true);
  for (let i = 0; i < count; i++) {
    const from = Math.floor(i * rate / 16000);
    const to = Math.max(from + 1, Math.floor((i + 1) * rate / 16000));
    let sum = 0;
    for (let j = from; j < to; j++) sum += samples[j];
    data.setInt16(44 + i * 2, Math.min(1, Math.max(-1, sum / (to - from))) * 32767, true);
  }
  return new Blob([data], { type: 'audio/wav' });
}

interface InputEvents {
  playback: () => boolean;
  amplitude: (value: number) => void;
  start: () => void;
  chunk: (audio: Blob | null, final: boolean) => void;
  disconnected: () => void;
}

export class VoiceInput {
  private gate = new SpeechGate();
  private frames: Float32Array[] = [];
  private stream?: MediaStream;
  private node?: AudioWorkletNode;
  private closed = false;
  private muted = false;
  private ticks = 0;

  constructor(private context: AudioContext, private events: InputEvents) {}

  async open() {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    });
    if (this.closed) {
      stream.getTracks().forEach(t => t.stop());
      return;
    }
    this.stream = stream;
    const track = stream.getAudioTracks()[0];
    track.enabled = !this.muted;
    track.onended = () => this.events.disconnected();
    await this.context.audioWorklet.addModule('/voice-capture.js');
    if (this.closed) return;
    const node = this.node = new AudioWorkletNode(this.context, 'voice-capture');
    node.onprocessorerror = () => this.events.disconnected();
    node.port.onmessage = e => this.receive(e.data);
    this.context.createMediaStreamSource(stream).connect(node);
    node.connect(this.context.destination);
  }

  private receive(frame: Float32Array) {
    if (this.closed || this.muted) return;
    const level = Math.sqrt(frame.reduce((sum, x) => sum + x * x, 0) / frame.length);
    if (++this.ticks % 4 === 0) this.events.amplitude(Math.min(1, level * 10));
    const action = this.gate.step(level, this.events.playback());
    this.frames.push(frame);
    if (action === 'wait' && this.frames.length > 18) this.frames.shift();
    if (action === 'start') this.events.start();
    if (action === 'split' || action === 'finish') {
      // Drop most trailing silence and avoid sending a silent tail after a split.
      const frames = action === 'finish' ? this.frames.slice(0, -68) : this.frames;
      this.frames = [];
      this.events.chunk(frames.length > 12 ? wav(frames, this.context.sampleRate) : null, action === 'finish');
    }
  }

  mute(muted: boolean) {
    this.muted = muted;
    this.stream?.getTracks().forEach(t => { t.enabled = !muted; });
    this.frames = [];
    this.gate.reset();
    this.events.amplitude(0);
  }

  close() {
    this.closed = true;
    this.node?.port.close();
    this.node?.disconnect();
    this.stream?.getTracks().forEach(t => t.stop());
    this.frames = [];
  }
}
