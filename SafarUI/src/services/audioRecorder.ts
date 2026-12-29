/**
 * Compact browser audio recorder for Sarvam Dictate (<=30s) and
 * Content Studio voice cloning / consent verification (10–15s).
 * Re-encodes MediaRecorder output to 16 kHz mono Int16 WAV when supported
 * so Safari, Chrome, and Firefox all send clean, accepted audio payloads.
 */

export interface RecordedClip {
  blob: Blob;
  filename: string;
  durationSec: number;
  mimeType: string;
}

function writeString(view: DataView, offset: number, value: string): void {
  for (let i = 0; i < value.length; i += 1) {
    view.setUint8(offset + i, value.charCodeAt(i));
  }
}

export function encodePcm16Wav(samples: Float32Array, sampleRate: number): Blob {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  writeString(view, 0, 'RIFF');
  view.setUint32(4, 36 + samples.length * 2, true);
  writeString(view, 8, 'WAVE');
  writeString(view, 12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeString(view, 36, 'data');
  view.setUint32(40, samples.length * 2, true);

  let offset = 44;
  for (let i = 0; i < samples.length; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    offset += 2;
  }
  return new Blob([buffer], { type: 'audio/wav' });
}

function downsampleMono(buffer: AudioBuffer, targetRate: number): Float32Array {
  const ch0 = buffer.getChannelData(0);
  const channels = buffer.numberOfChannels;
  const mono = new Float32Array(ch0.length);
  if (channels === 1) {
    mono.set(ch0);
  } else {
    for (let c = 0; c < channels; c += 1) {
      const data = buffer.getChannelData(c);
      for (let i = 0; i < data.length; i += 1) {
        mono[i] += data[i] / channels;
      }
    }
  }
  if (buffer.sampleRate === targetRate) return mono;
  const ratio = buffer.sampleRate / targetRate;
  const outLen = Math.max(1, Math.round(mono.length / ratio));
  const out = new Float32Array(outLen);
  for (let i = 0; i < outLen; i += 1) {
    const srcIdx = i * ratio;
    const low = Math.floor(srcIdx);
    const high = Math.min(mono.length - 1, low + 1);
    const frac = srcIdx - low;
    out[i] = mono[low] * (1 - frac) + mono[high] * frac;
  }
  return out;
}

async function normalizeToWav(raw: Blob, fallbackExt: string, durationSec: number): Promise<RecordedClip> {
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) throw new Error('no-audiocontext');
    const ctx = new AudioCtx();
    try {
      const arr = await raw.arrayBuffer();
      const decoded = await ctx.decodeAudioData(arr);
      const pcm = downsampleMono(decoded, 16000);
      const wavBlob = encodePcm16Wav(pcm, 16000);
      return {
        blob: wavBlob,
        filename: 'recording.wav',
        durationSec: Math.max(durationSec, Math.round(decoded.duration * 10) / 10),
        mimeType: 'audio/wav',
      };
    } finally {
      void ctx.close().catch(() => {});
    }
  } catch {
    return {
      blob: raw,
      filename: `recording.${fallbackExt}`,
      durationSec,
      mimeType: raw.type || `audio/${fallbackExt}`,
    };
  }
}

export function isMediaRecorderSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof MediaRecorder !== 'undefined' &&
    typeof navigator !== 'undefined' &&
    Boolean(navigator.mediaDevices?.getUserMedia)
  );
}

export interface ActiveClipRecorder {
  stop: () => Promise<RecordedClip>;
  cancel: () => void;
}

export async function startClipRecorder(): Promise<ActiveClipRecorder> {
  if (!isMediaRecorderSupported()) {
    throw new Error('Microphone recording is not supported in this browser.');
  }
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const preferredMime = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg'].find(
    (type) => typeof MediaRecorder.isTypeSupported === 'function' && MediaRecorder.isTypeSupported(type),
  );
  const recorder = preferredMime
    ? new MediaRecorder(stream, { mimeType: preferredMime })
    : new MediaRecorder(stream);
  const chunks: Blob[] = [];
  const startedAt = Date.now();
  let cancelled = false;

  let tracksStopped = false;
  const stopTracks = () => {
    if (tracksStopped) return;
    tracksStopped = true;
    stream.getTracks().forEach((t) => t.stop());
  };

  recorder.ondataavailable = (ev) => {
    if (ev.data.size > 0) chunks.push(ev.data);
  };
  recorder.onstop = () => {
    stopTracks();
  };
  recorder.start(200);

  return {
    stop: () =>
      new Promise<RecordedClip>((resolve, reject) => {
        recorder.onerror = () => {
          stopTracks();
          reject(new Error('Audio recording failed.'));
        };
        recorder.onstop = () => {
          stopTracks();
          if (cancelled) {
            reject(new Error('Recording cancelled.'));
            return;
          }
          const mime = recorder.mimeType || preferredMime || 'audio/webm';
          const ext = mime.includes('mp4') ? 'm4a' : mime.includes('ogg') ? 'ogg' : 'webm';
          const durationSec = Math.max(0.5, Math.round(((Date.now() - startedAt) / 1000) * 10) / 10);
          const raw = new Blob(chunks, { type: mime });
          void normalizeToWav(raw, ext, durationSec).then(resolve, reject);
        };
        if (recorder.state !== 'inactive') {
          recorder.stop();
        } else {
          stopTracks();
          reject(new Error('Recorder already stopped.'));
        }
      }),
    cancel: () => {
      cancelled = true;
      if (recorder.state !== 'inactive') {
        try {
          recorder.stop();
        } catch {
          // Ignore stop race if already inactive.
        }
      }
      stopTracks();
    },
  };
}
