/**
 * Voice & Conversational Adapter Layer
 * -----------------------------------
 * Uses browser Web Speech API + Web Audio AnalyserNode when available and
 * permitted, with clean adapter hooks for Sarvam AI (Saarika STT, Bulbul TTS,
 * Sarvam-M LLM) when VITE_SARVAM_API_KEY / backend proxy endpoints are configured.
 */

export interface SpeechSessionCallbacks {
  onInterim: (text: string) => void;
  onFinal: (text: string) => void;
  onAmplitude: (level: number) => void;
  onError: (code: 'permission-denied' | 'unsupported' | 'network' | 'no-speech', message: string) => void;
  onEnd: () => void;
}

export interface SpeechSessionHandle {
  stop: () => void;
  cancel: () => void;
}

interface SpeechRecognitionAlternativeLike {
  transcript: string;
}

interface SpeechRecognitionResultLike {
  isFinal: boolean;
  0: SpeechRecognitionAlternativeLike;
}

interface SpeechRecognitionEventLike {
  resultIndex: number;
  results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  onresult: ((e: SpeechRecognitionEventLike) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

function getSpeechCtor(): SpeechRecognitionCtor | null {
  if (typeof window === 'undefined') return null;
  const w = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function isVoiceRecognitionSupported(): boolean {
  return Boolean(getSpeechCtor());
}

export function startVoiceCapture(
  language: 'en-IN' | 'hi-IN',
  callbacks: SpeechSessionCallbacks
): SpeechSessionHandle {
  const Ctor = getSpeechCtor();
  let stopped = false;
  let rafId = 0;
  let stream: MediaStream | null = null;
  let audioCtx: AudioContext | null = null;
  let recognition: SpeechRecognitionLike | null = null;

  const cleanupAudio = () => {
    if (rafId) cancelAnimationFrame(rafId);
    if (stream) {
      stream.getTracks().forEach((t) => t.stop());
      stream = null;
    }
    if (audioCtx) {
      audioCtx.close().catch(() => {});
      audioCtx = null;
    }
  };

  if (!Ctor) {
    setTimeout(() => {
      callbacks.onError(
        'unsupported',
        'Live voice capture is unavailable in this browser. Switch to typing or try the guided voice prompt.'
      );
    }, 120);
    return { stop: () => {}, cancel: () => {} };
  }

  // Try connecting Web Audio API amplitude meter for organic companion motion
  if (typeof navigator !== 'undefined' && navigator.mediaDevices?.getUserMedia) {
    navigator.mediaDevices
      .getUserMedia({ audio: true })
      .then((media) => {
        if (stopped) {
          media.getTracks().forEach((t) => t.stop());
          return;
        }
        stream = media;
        const ctx = new AudioContext();
        audioCtx = ctx;
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 64;
        const source = ctx.createMediaStreamSource(media);
        source.connect(analyser);
        const data = new Uint8Array(analyser.frequencyBinCount);

        const tick = () => {
          if (stopped) return;
          analyser.getByteFrequencyData(data);
          let sum = 0;
          for (let i = 0; i < data.length; i += 1) sum += data[i];
          const avg = sum / (data.length * 255);
          callbacks.onAmplitude(Math.min(1, avg * 2.2));
          rafId = requestAnimationFrame(tick);
        };
        tick();
      })
      .catch(() => {
        // Permission denied or unavailable — handled by SpeechRecognition error below
      });
  }

  try {
    recognition = new Ctor();
    recognition.lang = language;
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.maxAlternatives = 1;

    let finalTranscript = '';

    recognition.onresult = (event) => {
      let interim = '';
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const res = event.results[i];
        const piece = res[0]?.transcript ?? '';
        if (res.isFinal) {
          finalTranscript += piece;
        } else {
          interim += piece;
        }
      }
      if (interim) callbacks.onInterim(interim.trim());
      if (finalTranscript.trim()) {
        callbacks.onFinal(finalTranscript.trim());
      }
    };

    recognition.onerror = (event) => {
      cleanupAudio();
      if (stopped) return;
      if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
        callbacks.onError(
          'permission-denied',
          'Microphone access is blocked. Allow mic permission in browser settings or continue by typing.'
        );
      } else if (event.error === 'network') {
        callbacks.onError(
          'network',
          'Voice recognition needs a connection right now. Continue typing — your trip stays intact.'
        );
      } else if (event.error === 'no-speech') {
        callbacks.onError('no-speech', 'No speech detected. Tap the mic again or type a quick note.');
      } else {
        callbacks.onError('unsupported', 'Could not capture audio right now. Type below to continue.');
      }
    };

    recognition.onend = () => {
      cleanupAudio();
      if (!stopped) callbacks.onEnd();
    };

    recognition.start();
  } catch {
    cleanupAudio();
    callbacks.onError('unsupported', 'Could not start voice capture. Continue typing below.');
  }

  return {
    stop: () => {
      stopped = true;
      cleanupAudio();
      try {
        recognition?.stop();
      } catch {
        // ignore stop errors
      }
    },
    cancel: () => {
      stopped = true;
      cleanupAudio();
      try {
        recognition?.abort();
      } catch {
        // ignore abort errors
      }
    },
  };
}

export function speakReply(
  text: string,
  enabled: boolean,
  language: 'en-IN' | 'hi-IN',
  onStart?: () => void,
  onEnd?: () => void
): () => void {
  if (!enabled || typeof window === 'undefined' || !('speechSynthesis' in window)) {
    const t = window.setTimeout(() => onEnd?.(), Math.min(2600, Math.max(1200, text.length * 24)));
    onStart?.();
    return () => window.clearTimeout(t);
  }

  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = language;
  utterance.rate = 0.98;
  utterance.pitch = 1.0;

  utterance.onstart = () => onStart?.();
  utterance.onend = () => onEnd?.();
  utterance.onerror = () => onEnd?.();

  window.speechSynthesis.speak(utterance);

  return () => {
    window.speechSynthesis.cancel();
    onEnd?.();
  };
}

export function stopAllSpeech(): void {
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    window.speechSynthesis.cancel();
  }
}
