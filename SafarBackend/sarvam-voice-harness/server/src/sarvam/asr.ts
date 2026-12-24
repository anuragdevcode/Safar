import WebSocket from 'ws';
import { config } from './config.js';

export interface AsrCallbacks {
  onVad: (event: 'speech_start' | 'speech_end', source: 'asr') => void;
  onInterim: (text: string) => void;
  onFinal: (text: string) => void;
  onError: (message: string) => void;
}

/**
 * Streaming ASR adapter targeting Sarvam `saaras:v4` WebSocket with VAD signals.
 * Falls back to lightweight mock energy-based VAD when MOCK_MODE=true.
 */
export class StreamingAsrAdapter {
  private ws: WebSocket | null = null;
  private closed = false;
  private mockSpeaking = false;
  private mockSilenceFrames = 0;
  private mockSpeechFrames = 0;
  private mockChunkCount = 0;

  constructor(private readonly callbacks: AsrCallbacks) {}

  start(): void {
    this.closed = false;
    if (config.mockMode) return;

    if (this.ws) {
      const previous = this.ws;
      this.ws = null;
      try {
        previous.close();
      } catch {
        // Ignore close errors on stale sockets.
      }
    }

    const params = new URLSearchParams({
      model: config.models.asr,
      'language-code': config.asr.language,
      mode: config.asr.mode,
      sample_rate: String(config.asr.sampleRate),
      input_audio_codec: 'pcm_s16le',
      vad_signals: 'true',
    });

    const url = `wss://api.sarvam.ai/speech-to-text/ws?${params.toString()}`;
    const socket = new WebSocket(url, {
      headers: { 'Api-Subscription-Key': config.apiKey },
    });
    this.ws = socket;

    socket.on('message', (raw) => {
      if (this.ws !== socket || this.closed) return;
      try {
        const msg = JSON.parse(raw.toString()) as Record<string, unknown>;
        const type = String(msg.type ?? '');
        const data = (msg.data ?? msg) as Record<string, unknown>;
        const signal = String(data.signal_type ?? data.event ?? type);

        if (signal === 'START_SPEECH' || signal === 'speech_start') {
          this.callbacks.onVad('speech_start', 'asr');
          return;
        }
        if (signal === 'END_SPEECH' || signal === 'speech_end') {
          this.callbacks.onVad('speech_end', 'asr');
          return;
        }

        const transcript = String(data.transcript ?? data.text ?? '').trim();
        if (!transcript) return;
        const isFinal =
          type === 'transcript' ||
          Boolean(data.is_final) ||
          data.transcript_type === 'final';
        if (isFinal) {
          this.callbacks.onFinal(transcript);
        } else {
          this.callbacks.onInterim(transcript);
        }
      } catch {
        this.callbacks.onError('Malformed ASR frame received from saaras:v4.');
      }
    });

    socket.on('error', (err) => {
      if (this.ws !== socket || this.closed) return;
      this.callbacks.onError(`saaras:v4 stream error: ${err.message}`);
    });

    socket.on('close', () => {
      if (this.ws === socket) this.ws = null;
    });
  }

  pushPcm16(chunk: Buffer): void {
    if (this.closed || chunk.length < 2) return;

    if (config.mockMode) {
      this.processMockEnergyVad(chunk);
      return;
    }

    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      if (!this.ws) this.start();
      return;
    }

    this.ws.send(
      JSON.stringify({
        audio: {
          data: chunk.toString('base64'),
          sample_rate: config.asr.sampleRate,
          encoding: 'pcm_s16le',
        },
      }),
    );
  }

  flush(): void {
    if (config.mockMode) {
      if (this.mockSpeaking) {
        this.mockSpeaking = false;
        this.callbacks.onVad('speech_end', 'asr');
        this.callbacks.onFinal(
          'Plan a 4-day Rishikesh itinerary under ₹12,000 with transport and stays.',
        );
      }
      return;
    }
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: 'flush' }));
    }
  }

  private processMockEnergyVad(chunk: Buffer): void {
    const sampleCount = Math.floor(chunk.length / 2);
    let sumSq = 0;
    for (let i = 0; i < sampleCount; i++) {
      const sample = chunk.readInt16LE(i * 2) / 32768;
      sumSq += sample * sample;
    }
    const rms = Math.sqrt(sumSq / Math.max(1, sampleCount));

    if (rms > 0.028) {
      this.mockSpeechFrames += 1;
      this.mockSilenceFrames = 0;
      if (!this.mockSpeaking && this.mockSpeechFrames >= 2) {
        this.mockSpeaking = true;
        this.mockChunkCount = 0;
        this.callbacks.onVad('speech_start', 'asr');
      }
      if (this.mockSpeaking) {
        this.mockChunkCount += 1;
        if (this.mockChunkCount === 3) {
          this.callbacks.onInterim('Listening to live microphone input...');
        }
      }
    } else if (this.mockSpeaking) {
      this.mockSilenceFrames += 1;
      if (this.mockSilenceFrames >= 12) {
        this.mockSpeaking = false;
        this.mockSpeechFrames = 0;
        this.mockSilenceFrames = 0;
        this.callbacks.onVad('speech_end', 'asr');
        this.callbacks.onFinal(
          'Mock mic captured! Compare weekend trip budgets for Jaipur and Rishikesh.',
        );
      }
    } else {
      this.mockSpeechFrames = 0;
    }
  }

  close(): void {
    this.closed = true;
    this.mockSpeaking = false;
    if (this.ws) {
      try {
        this.ws.close();
      } catch {
        // Ignore close errors.
      }
      this.ws = null;
    }
  }
}
