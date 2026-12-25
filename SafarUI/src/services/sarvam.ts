import type { LanguageCode } from '../constants/languages';
import { configuredBase } from './apiClient';

let remote = false;
let sessionId = '';
export function configureSpeech(enabled: boolean, session: string) { remote = enabled; sessionId = session; }

export type Language = LanguageCode;

function getSynth(): SpeechSynthesis | null {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return null;
  return window.speechSynthesis;
}

export function isVoiceRecognitionSupported() {
  return Boolean(
    typeof AudioWorkletNode !== 'undefined' &&
      typeof navigator !== 'undefined' &&
      navigator.mediaDevices?.getUserMedia,
  );
}

export function stopAllSpeech() {
  getSynth()?.cancel();
}

function speechChunks(text: string): string[] {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (!clean) return [];
  const chunks: string[] = [];
  let rest = clean;
  while (rest.length > 220) {
    let cut = -1;
    for (const mark of ['. ', '! ', '? ', '। ', ', ', '; ', ': ']) {
      const at = rest.lastIndexOf(mark, 220);
      if (at >= 0) cut = Math.max(cut, at + mark.length);
    }
    if (cut <= 0) cut = rest.lastIndexOf(' ', 220);
    if (cut <= 0) cut = 220;
    chunks.push(rest.slice(0, cut).trim());
    rest = rest.slice(cut).trim();
  }
  if (rest) chunks.push(rest);
  return chunks;
}

function pickVoice(language: Language): SpeechSynthesisVoice | undefined {
  const voices = getSynth()?.getVoices() ?? [];
  if (!voices.length) return undefined;
  const local = voices.filter(v => v.localService);
  const pool = local.length ? local : voices;
  const wanted = language.toLowerCase();
  const exact = pool.find(v => v.lang.toLowerCase().replace('_', '-') === wanted);
  if (exact) return exact;
  const family = wanted.split('-')[0];
  return pool.find(v => v.lang.toLowerCase().startsWith(family)) ?? pool[0];
}

export function speakReply(text: string, language: Language, onStart: () => void,
  onEnd: (failed?: boolean) => void, context?: AudioContext): () => void {
  const controller = new AbortController();
  const { signal } = controller;
  let source: AudioBufferSourceNode | undefined;
  let audio: HTMLAudioElement | undefined;
  let objectUrl = '';
  let timers: number[] = [];
  let ended = false;
  const clearTimers = () => {
    timers.forEach(id => window.clearTimeout(id));
    timers = [];
  };
  const cleanup = () => {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = '';
    clearTimers();
    source?.disconnect();
  };
  const finish = (failed = false) => {
    if (ended || signal.aborted) return;
    ended = true;
    controller.abort();
    cleanup();
    onEnd(failed);
  };
  const playBrowser = () => {
    const synth = getSynth();
    if (!synth || typeof SpeechSynthesisUtterance === 'undefined') {
      finish(true);
      return;
    }
    const chunks = speechChunks(text);
    if (!chunks.length) {
      finish(false);
      return;
    }
    const voice = pickVoice(language);
    let index = 0;
    let started = false;
    const next = () => {
      if (signal.aborted || ended) return;
      if (index >= chunks.length) {
        finish(false);
        return;
      }
      const utterance = new SpeechSynthesisUtterance(chunks[index++]);
      utterance.lang = language;
      if (voice) utterance.voice = voice;
      utterance.rate = 1;
      utterance.onstart = () => {
        if (signal.aborted || ended || started) return;
        started = true;
        onStart();
      };
      utterance.onend = () => next();
      utterance.onerror = event => {
        if (signal.aborted || ended) return;
        if (event.error === 'interrupted' || event.error === 'canceled') return;
        finish(true);
      };
      synth.speak(utterance);
    };
    const begin = () => {
      if (signal.aborted || ended) return;
      timers.push(window.setTimeout(() => {
        if (!started && !ended && !signal.aborted) {
          synth.cancel();
          finish(true);
        }
      }, 4000));
      // Recover if a browser never emits `end` after speech starts.
      timers.push(window.setTimeout(() => finish(false), 8000 + text.length * 90));
      next();
    };
    // Clear a primed or stale utterance, then make sure output is not left paused.
    const busy = synth.speaking || synth.pending;
    if (busy) synth.cancel();
    synth.resume?.();
    if (busy) timers.push(window.setTimeout(begin, 60));
    else begin();
  };
  const play = async () => {
    if (!remote) {
      playBrowser();
      return;
    }
    const response = await fetch(configuredBase + '/api/voice/speak', {
      method: 'POST', credentials: 'include', signal: AbortSignal.any([signal, AbortSignal.timeout(30000)]),
      headers: { 'Content-Type': 'application/json', 'X-Safar-Session': sessionId },
      body: JSON.stringify({ text: text.slice(0, 1500), language }),
    });
    if (!response.ok) throw new Error('speech');
    if (context) {
      const buffer = await context.decodeAudioData(await response.arrayBuffer());
      if (signal.aborted) return;
      source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(context.destination);
      source.onended = () => finish();
      source.start();
      onStart();
    } else {
      const blob = await response.blob();
      if (signal.aborted) return;
      objectUrl = URL.createObjectURL(blob);
      audio = new Audio(objectUrl);
      audio.onplaying = onStart;
      audio.onended = () => finish();
      audio.onerror = () => finish(true);
      await audio.play();
    }
  };
  void play().catch(() => finish(true));
  return () => {
    if (ended || signal.aborted) return;
    ended = true;
    controller.abort();
    clearTimers();
    source?.stop();
    audio?.pause();
    if (!remote) getSynth()?.cancel();
    cleanup();
  };
}
