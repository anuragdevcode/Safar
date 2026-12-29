import assert from 'node:assert/strict';
import test from 'node:test';
import { startClipRecorder } from '../services/audioRecorder';
import { configureSpeech, speakReply, stopAllSpeech } from '../services/sarvam';
import { AudioPlayer } from '../voice_harness/AudioPlayer';
import { MicStreamer } from '../voice_harness/MicStreamer';
import { resolveVoiceWsUrl } from '../voice_harness/protocol';

function installMockGlobals(impl: {
  getUserMedia: () => Promise<MediaStream>;
  MediaRecorder?: unknown;
  AudioContext?: unknown;
}) {
  const prevWindow = (globalThis as { window?: unknown }).window;
  const prevNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  const prevMediaRecorder = (globalThis as { MediaRecorder?: unknown }).MediaRecorder;

  const win = {
    ...(typeof prevWindow === 'object' && prevWindow ? prevWindow : {}),
    AudioContext: impl.AudioContext,
  };
  (globalThis as { window?: unknown }).window = win;
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: { mediaDevices: { getUserMedia: impl.getUserMedia } },
  });
  if (impl.MediaRecorder !== undefined) {
    (globalThis as { MediaRecorder?: unknown }).MediaRecorder = impl.MediaRecorder;
  }

  return () => {
    (globalThis as { window?: unknown }).window = prevWindow;
    if (prevNavigator) {
      Object.defineProperty(globalThis, 'navigator', prevNavigator);
    } else {
      Reflect.deleteProperty(globalThis, 'navigator');
    }
    if (prevMediaRecorder === undefined) {
      Reflect.deleteProperty(globalThis, 'MediaRecorder');
    } else {
      (globalThis as { MediaRecorder?: unknown }).MediaRecorder = prevMediaRecorder;
    }
  };
}

test('audioRecorder.cancel() stops active MediaStream tracks even before stop() is called', async () => {
  let trackStopped = 0;
  let recorderStopped = 0;
  const fakeStream = {
    getTracks: () => [{ stop: () => { trackStopped += 1; } }],
  } as unknown as MediaStream;

  class FakeMediaRecorder {
    static isTypeSupported = () => false;
    state: 'inactive' | 'recording' = 'inactive';
    mimeType = 'audio/webm';
    ondataavailable: ((ev: { data: Blob }) => void) | null = null;
    onstop: (() => void) | null = null;
    onerror: (() => void) | null = null;
    constructor(_stream: MediaStream) {}
    start() {
      this.state = 'recording';
    }
    stop() {
      recorderStopped += 1;
      this.state = 'inactive';
      // Deliberately omit calling onstop to simulate cancel/unmount racing before stop().
    }
  }

  const restore = installMockGlobals({
    getUserMedia: async () => fakeStream,
    MediaRecorder: FakeMediaRecorder,
  });

  try {
    const rec = await startClipRecorder();
    rec.cancel();
    assert.equal(recorderStopped, 1);
    assert.equal(trackStopped, 1);
  } finally {
    restore();
  }
});

test('MicStreamer.start() cleans up stream and AudioContext when stopped during pending getUserMedia', async () => {
  let trackStopped = 0;
  let ctxClosed = 0;
  let errorCalled = false;
  let resolveGum!: (stream: MediaStream) => void;

  const fakeStream = {
    getTracks: () => [{ stop: () => { trackStopped += 1; } }],
  } as unknown as MediaStream;

  class FakeAudioContext {
    state: 'running' | 'suspended' | 'closed' = 'running';
    sampleRate = 48_000;
    destination = {};
    async resume() {
      this.state = 'running';
    }
    async close() {
      ctxClosed += 1;
      this.state = 'closed';
    }
    createMediaStreamSource() {
      throw new Error('should not attach source after stop()');
    }
    createGain() {
      return { gain: { value: 0 }, connect() {}, disconnect() {} };
    }
  }

  const restore = installMockGlobals({
    getUserMedia: () => new Promise<MediaStream>((resolve) => { resolveGum = resolve; }),
    AudioContext: FakeAudioContext,
  });

  try {
    const mic = new MicStreamer(
      {
        onPcmChunk() {},
        onLevel() {},
        onPossibleSpeech() {},
        onFalseAlarm() {},
        onEchoSuppressed() {},
        onSpeechStart() {},
        onConfirmedBargeIn() {},
        onSpeechEnd() {},
        onError() { errorCalled = true; },
      },
      () => false,
    );
    const startPromise = mic.start();
    // User ends voice mode while browser permission prompt is still open.
    mic.stop();
    resolveGum(fakeStream);
    const started = await startPromise;
    assert.equal(started, false);
    assert.equal(trackStopped, 1);
    assert.equal(ctxClosed, 1);
    assert.equal(errorCalled, false);
  } finally {
    restore();
  }
});

test('resolveVoiceWsUrl replaces pathname cleanly for query strings and origin-only URLs', () => {
  assert.equal(
    resolveVoiceWsUrl('sess 1', 'wss://api.safar.in/ws/safar?v=1', 'https://safar.in'),
    'wss://api.safar.in/ws/voice?v=1&sessionId=sess+1',
  );
  assert.equal(
    resolveVoiceWsUrl('s2', 'wss://api.safar.in', 'https://safar.in'),
    'wss://api.safar.in/ws/voice?sessionId=s2',
  );
  assert.equal(
    resolveVoiceWsUrl('s3', undefined, 'https://safar.in'),
    'wss://safar.in/ws/voice?sessionId=s3',
  );
});

test('AudioPlayer clears fade timer and immediately restores masterGain on next turn', () => {
  const prevWindow = (globalThis as { window?: unknown }).window;
  const cleared: unknown[] = [];
  let nextTimerId = 1;
  const scheduled: Array<{ id: number; fn: () => void }> = [];

  const gainParam = {
    value: 1,
    cancelScheduledValues() {},
    setValueAtTime(v: number) { this.value = v; },
    linearRampToValueAtTime(v: number) { this.value = v; },
  };
  class FakeAudioContext {
    currentTime = 0;
    state: 'running' = 'running';
    destination = {};
    async resume() {}
    async close() {}
    createGain() {
      return { gain: gainParam, connect() {}, disconnect() {} };
    }
    createAnalyser() {
      return { fftSize: 512, connect() {}, disconnect() {}, getFloatTimeDomainData() {} };
    }
    createBuffer(_ch: number, len: number, _sr: number) {
      return { duration: len / 22050, getChannelData: () => new Float32Array(len) };
    }
    createBufferSource() {
      return { buffer: null, onended: null, connect() {}, disconnect() {}, start() {}, stop() {} };
    }
  }
  const win = {
    ...(typeof prevWindow === 'object' && prevWindow ? prevWindow : {}),
    AudioContext: FakeAudioContext,
    setTimeout: (fn: () => void) => {
      const id = nextTimerId++;
      scheduled.push({ id, fn });
      return id;
    },
    clearTimeout: (id: unknown) => {
      cleared.push(id);
    },
  };
  (globalThis as { window?: unknown }).window = win;

  const makeFrame = (turnId: number) => {
    const buf = new ArrayBuffer(12 + 4);
    const dv = new DataView(buf);
    dv.setUint32(0, turnId, true);
    dv.setUint32(4, 0, true);
    dv.setUint32(8, 22050, true);
    return buf;
  };

  try {
    const player = new AudioPlayer();
    player.enqueueBinaryFrame(makeFrame(1));
    player.flush(1);
    assert.equal(scheduled.length, 1);
    assert.equal(gainParam.value, 0.0001);

    // Turn 2 arrives before the 10ms fade timer completes.
    player.enqueueBinaryFrame(makeFrame(2));
    assert.equal(cleared.includes(scheduled[0].id), true);
    assert.equal(gainParam.value, 1);

    player.dispose();
  } finally {
    (globalThis as { window?: unknown }).window = prevWindow;
  }
});

test('stopAllSpeech cancels active remote /api/voice/speak playback', async () => {
  const prevFetch = globalThis.fetch;
  let aborted = false;
  configureSpeech(true, 'sess_test');
  globalThis.fetch = (async (_url: unknown, init?: RequestInit) => {
    const signal = init?.signal;
    return await new Promise<Response>((_resolve, reject) => {
      signal?.addEventListener('abort', () => {
        aborted = true;
        reject(new DOMException('aborted', 'AbortError'));
      });
    });
  }) as typeof fetch;

  try {
    let ended = 0;
    speakReply('Hello world', 'en-IN', () => {}, () => { ended += 1; });
    await Promise.resolve();
    stopAllSpeech();
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(aborted, true);
    assert.equal(ended, 0);
  } finally {
    globalThis.fetch = prevFetch;
    configureSpeech(false, '');
  }
});
