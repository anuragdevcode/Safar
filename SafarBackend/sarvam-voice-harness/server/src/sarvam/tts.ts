import WebSocket from 'ws';
import { config } from './config.js';

export interface TtsChunk {
  audioBase64: string;
  mimeType: string;
}

/**
 * Generates a gentle harmonic 16-bit mono WAV buffer sized to the sentence length.
 * Used in MOCK_MODE so the browser executes real decodeAudioData + AudioBufferSourceNode playback
 * and verifies instant barge-in flushing without requiring a live Sarvam API key.
 */
function buildMockWavChunk(sentence: string, seq: number): TtsChunk {
  const sampleRate = 22050;
  const durationSec = Math.min(2.1, Math.max(0.75, sentence.length * 0.022));
  const numSamples = Math.floor(sampleRate * durationSec);
  const buffer = Buffer.alloc(44 + numSamples * 2);

  buffer.write('RIFF', 0);
  buffer.writeUInt32LE(buffer.length - 8, 4);
  buffer.write('WAVE', 8);
  buffer.write('fmt ', 12);
  buffer.writeUInt32LE(16, 16);
  buffer.writeUInt16LE(1, 20); // PCM
  buffer.writeUInt16LE(1, 22); // Mono
  buffer.writeUInt32LE(sampleRate, 24);
  buffer.writeUInt32LE(sampleRate * 2, 28);
  buffer.writeUInt16LE(2, 32);
  buffer.writeUInt16LE(16, 34);
  buffer.write('data', 36);
  buffer.writeUInt32LE(numSamples * 2, 40);

  // Subtle alternating warm cadence frequencies per sentence seq.
  const baseFreq = [293.66, 329.63, 392.0, 349.23][seq % 4];
  for (let i = 0; i < numSamples; i++) {
    const t = i / sampleRate;
    const attack = Math.min(1, t / 0.04);
    const release = Math.min(1, (durationSec - t) / 0.14);
    const pulse = 0.65 + 0.35 * Math.sin(2 * Math.PI * 3.1 * t);
    const env = attack * release * pulse * 0.11;
    const wave =
      Math.sin(2 * Math.PI * baseFreq * t) * 0.72 +
      Math.sin(2 * Math.PI * baseFreq * 1.5 * t) * 0.28;
    buffer.writeInt16LE(Math.round(wave * env * 32767), 44 + i * 2);
  }

  return {
    audioBase64: buffer.toString('base64'),
    mimeType: 'audio/wav',
  };
}

/**
 * Streaming TTS adapter targeting Sarvam `bulbul:v4-flash` WebSocket (`wss://api.sarvam.ai/text-to-speech/ws`).
 */
export async function* streamTtsSentence(
  sentence: string,
  seq: number,
  signal: AbortSignal,
): AsyncGenerator<TtsChunk> {
  const clean = sentence.trim();
  if (!clean || signal.aborted) return;

  if (config.mockMode) {
    await new Promise<void>((resolve) => {
      const onAbort = () => {
        clearTimeout(timer);
        resolve();
      };
      const timer = setTimeout(() => {
        signal.removeEventListener('abort', onAbort);
        resolve();
      }, 65);
      signal.addEventListener('abort', onAbort, { once: true });
    });
    if (signal.aborted) return;
    yield buildMockWavChunk(clean, seq);
    return;
  }

  const queue: TtsChunk[] = [];
  let done = false;
  let error: Error | null = null;
  let wake: (() => void) | null = null;

  const notify = () => {
    const fn = wake;
    wake = null;
    fn?.();
  };

  const url = `wss://api.sarvam.ai/text-to-speech/ws?model=${encodeURIComponent(config.models.tts)}`;
  const ws = new WebSocket(url, {
    headers: { 'Api-Subscription-Key': config.apiKey },
  });

  const onAbort = () => {
    done = true;
    try {
      ws.close();
    } catch {
      // Ignore close errors.
    }
    notify();
  };
  signal.addEventListener('abort', onAbort, { once: true });

  ws.on('open', () => {
    if (done || signal.aborted) {
      try {
        ws.close();
      } catch {
        // Ignore close errors.
      }
      return;
    }
    ws.send(
      JSON.stringify({
        type: 'config',
        data: {
          target_language_code: config.tts.language,
          speaker: config.tts.speaker,
          pace: 1.05,
          speech_sample_rate: config.tts.sampleRate,
          output_audio_codec: 'wav',
        },
      }),
    );
    ws.send(JSON.stringify({ type: 'text', data: { text: clean } }));
    ws.send(JSON.stringify({ type: 'flush' }));
  });

  ws.on('message', (raw, isBinary) => {
    if (isBinary) {
      queue.push({
        audioBase64: Buffer.from(raw as Buffer).toString('base64'),
        mimeType: 'audio/wav',
      });
      notify();
      return;
    }
    try {
      const msg = JSON.parse(raw.toString()) as {
        type?: string;
        data?: { audio?: string; event_type?: string };
      };
      if (msg.type === 'audio' && msg.data?.audio) {
        queue.push({ audioBase64: msg.data.audio, mimeType: 'audio/wav' });
        notify();
      } else if (msg.type === 'event' && msg.data?.event_type === 'final') {
        done = true;
        ws.close();
        notify();
      }
    } catch {
      // Ignore non-JSON frames.
    }
  });

  ws.on('error', (err) => {
    error = err;
    done = true;
    notify();
  });

  ws.on('close', () => {
    done = true;
    notify();
  });

  try {
    while (true) {
      while (queue.length > 0) {
        if (signal.aborted) return;
        yield queue.shift()!;
      }
      if (done) {
        if (error && !signal.aborted) throw error;
        return;
      }
      await new Promise<void>((resolve) => {
        wake = resolve;
      });
    }
  } finally {
    signal.removeEventListener('abort', onAbort);
    if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
      ws.close();
    }
  }
}
