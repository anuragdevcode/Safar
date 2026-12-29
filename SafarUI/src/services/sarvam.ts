import type { LanguageCode } from '../constants/languages';
import { configuredBase } from './apiClient';

const MAX_INSPIRATION_BYTES = 4 * 1024 * 1024;
const ALLOWED_IMAGE_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp']);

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

const activeRemoteStops = new Set<() => void>();

export function stopAllSpeech() {
  getSynth()?.cancel();
  for (const stop of Array.from(activeRemoteStops)) {
    stop();
  }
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
    activeRemoteStops.delete(cancel);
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
  const cancel = () => {
    if (ended || signal.aborted) return;
    ended = true;
    activeRemoteStops.delete(cancel);
    controller.abort();
    clearTimers();
    try {
      source?.stop();
    } catch {
      // Source may already have ended.
    }
    audio?.pause();
    if (!remote) getSynth()?.cancel();
    cleanup();
  };
  activeRemoteStops.add(cancel);
  void play().catch(() => finish(true));
  return cancel;
}

export interface JournalTranslateStopInput {
  id: string;
  title: string;
  note?: string;
}

export interface JournalTranslatePackingInput {
  id: string;
  label: string;
}

export interface JournalTranslateRequest {
  targetLanguage: LanguageCode;
  sourceLanguage?: LanguageCode | 'auto';
  mode?: 'modern-colloquial' | 'formal' | 'classic-colloquial' | 'code-mixed';
  title?: string;
  stops?: JournalTranslateStopInput[];
  packing?: JournalTranslatePackingInput[];
}

export interface JournalTranslateResponse {
  targetLanguage: LanguageCode;
  sourceLanguage: string;
  detectedSourceLanguage: string | null;
  model: string;
  mode: string;
  title: string | null;
  stops: { id: string; title: string; note: string }[];
  packing: { id: string; label: string }[];
  apiCalls: number;
  provider: 'sarvam' | 'passthrough';
}

export interface InspirationAnalysisResponse {
  mode: 'sarvam_vision' | 'filename_fallback';
  status: 'analyzed' | 'offline_fallback' | 'unavailable_fallback';
  visionAvailable: boolean;
  model: string | null;
  destinationId: string | null;
  destinationName: string | null;
  destinationGuess: string | null;
  confidence: 'high' | 'medium' | 'low' | 'none';
  visibleText: string;
  clues: string[];
  moodTags: string[];
  summary: string;
  filenameHint: string | null;
  mimeType: string;
  sizeBytes: number;
  message: string;
}

export interface JournalRecapStopInput {
  day: number;
  title: string;
  area?: string;
  time?: string;
}

export interface JournalRecapAudioRequest {
  title?: string;
  destinationName: string;
  origin?: string;
  days: number;
  travellers?: number;
  month?: string;
  budgetPerPerson?: number | null;
  transportMode?: string;
  stayStyle?: string;
  language: LanguageCode;
  stops?: JournalRecapStopInput[];
}

export interface JournalRecapAudioResult {
  blob: Blob;
  script: string;
  source: string;
  language: string;
  speaker: string;
  model: string;
}

type ServiceResult<T> =
  | { ok: true; status: number; data: T }
  | { ok: false; status: number; error: string; script?: string; scriptSource?: string };

function safeDecodeHeader(value: string | null): string {
  if (!value) return '';
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

async function parseErrorDetail(res: Response, fallback: string): Promise<{
  detail: string;
  script?: string;
  scriptSource?: string;
}> {
  const raw = await res.text().catch(() => '');
  if (!raw) return { detail: fallback };
  try {
    const parsed = JSON.parse(raw) as {
      detail?: unknown;
      script?: unknown;
      scriptSource?: unknown;
    };
    const detail = typeof parsed.detail === 'string' && parsed.detail.trim()
      ? parsed.detail.trim()
      : fallback;
    return {
      detail,
      script: typeof parsed.script === 'string' ? parsed.script : undefined,
      scriptSource: typeof parsed.scriptSource === 'string' ? parsed.scriptSource : undefined,
    };
  } catch {
    return { detail: raw.slice(0, 220) || fallback };
  }
}

function handleUnauthorized(status: number) {
  if (status === 401 && typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('safar:unauthorized'));
  }
}

function createTimeoutSignal(
  parent: AbortSignal | undefined,
  timeoutMs: number,
): { signal: AbortSignal; didTimeout: () => boolean; cleanup: () => void } {
  const controller = new AbortController();
  let timedOut = false;
  if (parent?.aborted) {
    controller.abort();
    return { signal: controller.signal, didTimeout: () => false, cleanup: () => {} };
  }
  const onParentAbort = () => controller.abort();
  parent?.addEventListener('abort', onParentAbort, { once: true });
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  return {
    signal: controller.signal,
    didTimeout: () => timedOut && !parent?.aborted,
    cleanup: () => {
      window.clearTimeout(timer);
      parent?.removeEventListener('abort', onParentAbort);
    },
  };
}

export async function translateJournalPlan(
  payload: JournalTranslateRequest,
  signal?: AbortSignal,
): Promise<ServiceResult<JournalTranslateResponse>> {
  const reqSignal = createTimeoutSignal(signal, 35000);
  try {
    const res = await fetch(`${configuredBase}/api/journal/translate`, {
      method: 'POST',
      credentials: 'include',
      signal: reqSignal.signal,
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      handleUnauthorized(res.status);
      const parsed = await parseErrorDetail(
        res,
        res.status === 503
          ? 'Translation is currently offline. Configure Sarvam API access to translate plans.'
          : `Translation failed (HTTP ${res.status}).`,
      );
      return { ok: false, status: res.status, error: parsed.detail };
    }
    const data = (await res.json()) as JournalTranslateResponse;
    return { ok: true, status: res.status, data };
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      if (reqSignal.didTimeout()) {
        return { ok: false, status: 504, error: 'Request timed out. Please retry.' };
      }
      return { ok: false, status: 499, error: 'Translation cancelled.' };
    }
    return {
      ok: false,
      status: 0,
      error: 'Unable to reach translation service. Please try again.',
    };
  } finally {
    reqSignal.cleanup();
  }
}

export async function fetchJournalRecapAudio(
  payload: JournalRecapAudioRequest,
  signal?: AbortSignal,
): Promise<ServiceResult<JournalRecapAudioResult>> {
  const reqSignal = createTimeoutSignal(signal, 45000);
  try {
    const res = await fetch(`${configuredBase}/api/journal/recap-audio`, {
      method: 'POST',
      credentials: 'include',
      signal: reqSignal.signal,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      handleUnauthorized(res.status);
      const parsed = await parseErrorDetail(
        res,
        res.status === 503
          ? 'Audio recap is unavailable while Sarvam voice synthesis is offline.'
          : `Audio recap failed (HTTP ${res.status}).`,
      );
      const headerScript = safeDecodeHeader(res.headers.get('X-Safar-Recap-Script'));
      return {
        ok: false,
        status: res.status,
        error: parsed.detail,
        script: parsed.script ?? (headerScript || undefined),
        scriptSource: parsed.scriptSource ?? (res.headers.get('X-Safar-Recap-Source') || undefined),
      };
    }
    const blob = await res.blob();
    return {
      ok: true,
      status: res.status,
      data: {
        blob,
        script: safeDecodeHeader(res.headers.get('X-Safar-Recap-Script')),
        source: res.headers.get('X-Safar-Recap-Source') ?? 'template',
        language: res.headers.get('X-Safar-Recap-Language') ?? payload.language,
        speaker: res.headers.get('X-Safar-Recap-Speaker') ?? '',
        model: res.headers.get('X-Safar-Recap-Model') ?? 'bulbul:v4-flash',
      },
    };
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      if (reqSignal.didTimeout()) {
        return { ok: false, status: 504, error: 'Request timed out. Please retry.' };
      }
      return { ok: false, status: 499, error: 'Audio recap cancelled.' };
    }
    return {
      ok: false,
      status: 0,
      error: 'Unable to reach audio recap service. Please try again.',
    };
  } finally {
    reqSignal.cleanup();
  }
}

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') resolve(reader.result);
      else reject(new Error('Could not read image data.'));
    };
    reader.onerror = () => reject(reader.error ?? new Error('Could not read image file.'));
    reader.readAsDataURL(file);
  });
}

export async function analyzeInspirationImage(
  file: File,
  signal?: AbortSignal,
): Promise<ServiceResult<InspirationAnalysisResponse>> {
  const mimeType = file.type.toLowerCase();
  if (!ALLOWED_IMAGE_TYPES.has(mimeType)) {
    return {
      ok: false,
      status: 400,
      error: 'Please upload a JPEG, PNG, or WebP image.',
    };
  }
  if (file.size > MAX_INSPIRATION_BYTES) {
    return {
      ok: false,
      status: 413,
      error: 'Photo exceeds the 4 MB upload limit. Try a smaller image.',
    };
  }
  const reqSignal = createTimeoutSignal(signal, 35000);
  try {
    const imageBase64 = await readFileAsDataUrl(file);
    const res = await fetch(`${configuredBase}/api/inspiration/analyze`, {
      method: 'POST',
      credentials: 'include',
      signal: reqSignal.signal,
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({
        filename: file.name,
        mimeType,
        imageBase64,
      }),
    });
    if (!res.ok) {
      handleUnauthorized(res.status);
      const parsed = await parseErrorDetail(
        res,
        `Photo analysis failed (HTTP ${res.status}).`,
      );
      return { ok: false, status: res.status, error: parsed.detail };
    }
    const data = (await res.json()) as InspirationAnalysisResponse;
    return { ok: true, status: res.status, data };
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      if (reqSignal.didTimeout()) {
        return { ok: false, status: 504, error: 'Request timed out. Please retry.' };
      }
      return { ok: false, status: 499, error: 'Photo analysis cancelled.' };
    }
    return {
      ok: false,
      status: 0,
      error: 'Unable to reach photo analysis service.',
    };
  } finally {
    reqSignal.cleanup();
  }
}
