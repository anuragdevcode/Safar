import { useSyncExternalStore } from 'react';
import type { LanguageCode } from '../constants/languages';
import { configuredBase } from './apiClient';

export type SarvamProductKey =
  | 'sarvam-105b'
  | 'token-factory'
  | 'sarvam-prism'
  | 'saaras'
  | 'bulbul'
  | 'dictate'
  | 'mayura-translate'
  | 'document-ai'
  | 'voice-agents'
  | 'content-studio'
  | 'cowork';

export interface SarvamProductCatalogItem {
  key: SarvamProductKey;
  shortLabel: string;
  label: string;
  role: string;
  model: string;
  endpoint: string;
  coreGroup: 'Voice' | 'Reasoning' | 'Language' | 'Documents' | 'Studio' | 'Agents';
}

export const SARVAM_PRODUCT_CATALOG: readonly SarvamProductCatalogItem[] = [
  {
    key: 'sarvam-105b',
    shortLabel: '105B',
    label: 'Sarvam 105B',
    role: 'Fast conversational brain & itinerary narration',
    model: 'sarvam-105b-conversations',
    endpoint: '/v2/chat/completions',
    coreGroup: 'Reasoning',
  },
  {
    key: 'token-factory',
    shortLabel: 'Token Factory',
    label: 'Token Factory',
    role: 'Inspiration photo vision analysis (Gemma 4)',
    model: 'gemma4',
    endpoint: '/v2/chat/completions',
    coreGroup: 'Reasoning',
  },
  {
    key: 'sarvam-prism',
    shortLabel: 'Prism',
    label: 'Sarvam Prism',
    role: 'System-1 voice routing gate & consent check',
    model: 'sarvam-prism',
    endpoint: '/v2/systemone',
    coreGroup: 'Reasoning',
  },
  {
    key: 'saaras',
    shortLabel: 'Saaras',
    label: 'Saaras v4',
    role: 'Realtime streaming speech-to-text & consent ASR',
    model: 'saaras:v4',
    endpoint: '/speech-to-text/ws',
    coreGroup: 'Voice',
  },
  {
    key: 'bulbul',
    shortLabel: 'Bulbul',
    label: 'Bulbul v4',
    role: 'Streaming Indian-language voice synthesis',
    model: 'bulbul:v4-flash',
    endpoint: '/text-to-speech/ws',
    coreGroup: 'Voice',
  },
  {
    key: 'dictate',
    shortLabel: 'Dictate',
    label: 'Dictate',
    role: 'Trip-vocabulary cleaned dictation (<=30s)',
    model: 'dictate-v1',
    endpoint: '/v2/dictate',
    coreGroup: 'Voice',
  },
  {
    key: 'mayura-translate',
    shortLabel: 'Mayura',
    label: 'Mayura / Translate',
    role: '10-language journal translation w/ number check',
    model: 'mayura:v1',
    endpoint: '/translate',
    coreGroup: 'Language',
  },
  {
    key: 'document-ai',
    shortLabel: 'Doc AI',
    label: 'Document AI',
    role: 'Flight/train/hotel PDF & receipt extraction + PII mask',
    model: 'sarvam-vision-v1',
    endpoint: '/doc-ai/v1/job/extract',
    coreGroup: 'Documents',
  },
  {
    key: 'voice-agents',
    shortLabel: 'Samvaad',
    label: 'Voice Agents',
    role: 'Samvaad live travel concierge call mode',
    model: 'samvaad-call',
    endpoint: '/api/voice-agent/session',
    coreGroup: 'Agents',
  },
  {
    key: 'content-studio',
    shortLabel: 'Studio',
    label: 'Content Studio',
    role: 'Consented voice cloning & cost-guarded dubbing',
    model: 'voices/clone + dubbing',
    endpoint: '/voices/create, /voices/clone, /dubbing/jobs',
    coreGroup: 'Studio',
  },
  {
    key: 'cowork',
    shortLabel: 'Cowork',
    label: 'Cowork Agents',
    role: 'Group-trip brief agent w/ tool loop & MCP server',
    model: 'managed_agents',
    endpoint: '/v2/agents + /v1/responses + /api/mcp',
    coreGroup: 'Agents',
  },
] as const;

export interface SarvamHealthProduct {
  ready: boolean;
  label?: string;
  endpoint?: string;
  note?: string;
}

export interface SarvamHealthPayload {
  status: string;
  demoGuestEnabled?: boolean;
  sarvamReady?: boolean;
  voiceAgentsReady?: boolean;
  products?: Record<string, SarvamHealthProduct>;
}

export interface SarvamTraceEntry {
  product: string;
  model?: string;
  endpoint?: string;
  latency_ms?: number;
  status?: number | string;
  fallback?: boolean;
  ts?: string;
}

export interface DictateResult {
  text: string;
  transcript: string;
  language_code: string;
  vocabulary_used: string[];
  sarvamTrace?: SarvamTraceEntry | SarvamTraceEntry[];
}

export interface ExtractedBooking {
  booking_type?: string;
  provider?: string;
  reference_code?: string;
  origin?: string;
  destination?: string;
  start_datetime?: string;
  end_datetime?: string;
  passengers?: number | string | string[];
  amount_inr?: number | null;
  notes?: string;
  [key: string]: unknown;
}

export interface DocumentImportResult {
  job_id: string;
  strategy: string;
  extracted: ExtractedBooking | ExtractedBooking[] | Record<string, unknown> | null;
  raw_markdown_masked: string;
  pii_redacted_count: number;
  cost_estimate_inr: number;
  sarvamTrace?: SarvamTraceEntry | SarvamTraceEntry[];
}

export interface VoiceAgentSession {
  ready: boolean;
  url?: string;
  reference_id?: string;
  call_token?: string;
  expires_at?: string;
  initial_language_name?: string;
  max_duration_seconds?: number;
  agent_variables?: Record<string, string>;
  setup_hint?: string;
}

export interface StudioVoice {
  voice_id: string;
  name?: string;
  language?: string;
  created_at?: string;
  permit_hash?: string;
}

export interface VoicesListResult {
  voices: StudioVoice[];
  max_voices: number;
}

export interface VoiceCreateResult {
  voice_id: string;
  permit_hash?: string;
  sarvamTrace?: SarvamTraceEntry | SarvamTraceEntry[];
}

export interface NarrateResult {
  audio_b64: string;
  content_type?: string;
  sarvamTrace?: SarvamTraceEntry | SarvamTraceEntry[];
}

export interface DubJobResult {
  job_id: string;
  cost_estimate_inr: number;
  status: string;
  sarvamTrace?: SarvamTraceEntry | SarvamTraceEntry[];
}

export interface DubExportAsset {
  type?: string;
  url?: string;
  language?: string;
  srt?: string;
  content?: string;
  [key: string]: unknown;
}

export interface DubStatusResult {
  job_id: string;
  status: string;
  live_status?: Record<string, unknown> | string;
  exports?: {
    srt?: string;
    subtitle_text?: string;
    assets?: DubExportAsset[];
    [key: string]: unknown;
  } | DubExportAsset[];
  sarvamTrace?: SarvamTraceEntry | SarvamTraceEntry[];
}

export interface CoworkSplitRow {
  label?: string;
  category?: string;
  total_inr?: number;
  per_person_inr?: number;
  amount_inr?: number;
  share_inr?: number;
  [key: string]: unknown;
}

export interface CoworkSplitBreakdown {
  transport?: number;
  stay?: number;
  activities?: number;
  food?: number;
  buffer?: number;
  [key: string]: unknown;
}

export interface CoworkSplitPayload {
  travellers?: number;
  group_total_inr?: number;
  per_person_inr?: number;
  remainder_inr?: number;
  breakdown_per_person_inr?: CoworkSplitBreakdown;
  target_per_person_inr?: number;
  is_over_budget?: boolean;
  items?: CoworkSplitRow[];
  rows?: CoworkSplitRow[];
  categories?: CoworkSplitRow[];
  [key: string]: unknown;
}

export interface NormalizedSplitBillRow {
  label: string;
  perPersonInr: number;
  totalInr: number;
}

export interface NormalizedSplitBill {
  travellers: number;
  groupTotalInr: number | null;
  perPersonInr: number | null;
  remainderInr: number;
  rows: NormalizedSplitBillRow[];
}

export interface CoworkConflictItem {
  type?: string;
  severity?: string;
  message?: string;
  day?: number;
}

export interface CoworkBriefResult {
  brief_markdown: string;
  split_bill: CoworkSplitRow[] | CoworkSplitPayload | Record<string, unknown>;
  conflicts: Array<string | CoworkConflictItem>;
  whatsapp_draft: string;
  tool_calls: Array<{ name?: string; tool?: string; status?: string; latency_ms?: number } | string>;
  numeric_check?: boolean | { passed?: boolean; mismatches?: string[]; flagged?: string[] };
  used_fallback?: boolean;
  sarvamTrace?: SarvamTraceEntry | SarvamTraceEntry[];
}

export type ProductResult<T> =
  | { ok: true; status: number; data: T }
  | { ok: false; status: number; error: string };

/* -------------------------------------------------------------------------- */
/* Reactive Sarvam Trace Ring Buffer                                          */
/* -------------------------------------------------------------------------- */

const MAX_TRACE_ENTRIES = 60;
let traceBuffer: SarvamTraceEntry[] = [];
const listeners = new Set<() => void>();

function notifyTrace(): void {
  listeners.forEach((cb) => cb());
}

export function recordSarvamTrace(
  input?: SarvamTraceEntry | SarvamTraceEntry[] | null,
): void {
  if (!input) return;
  const list = Array.isArray(input) ? input : [input];
  if (list.length === 0) return;
  const stamped = list
    .filter((entry) => entry && typeof entry.product === 'string')
    .map((entry) => ({
      ...entry,
      ts: entry.ts ?? new Date().toISOString(),
    }));
  if (stamped.length === 0) return;
  traceBuffer = [...stamped.reverse(), ...traceBuffer].slice(0, MAX_TRACE_ENTRIES);
  notifyTrace();
}

export function replaceSarvamTrace(entries: SarvamTraceEntry[]): void {
  const clean = entries
    .filter((entry) => entry && typeof entry.product === 'string')
    .slice(0, MAX_TRACE_ENTRIES);
  traceBuffer = clean;
  notifyTrace();
}

export function clearSarvamTrace(): void {
  traceBuffer = [];
  notifyTrace();
}

export function getSarvamTraceSnapshot(): SarvamTraceEntry[] {
  return traceBuffer;
}

export function subscribeSarvamTrace(cb: () => void): () => void {
  listeners.add(cb);
  return () => listeners.delete(cb);
}

export function useSarvamTrace(): SarvamTraceEntry[] {
  return useSyncExternalStore(
    subscribeSarvamTrace,
    getSarvamTraceSnapshot,
    getSarvamTraceSnapshot,
  );
}

/* -------------------------------------------------------------------------- */
/* Pure Helper Utilities (also unit-tested directly)                          */
/* -------------------------------------------------------------------------- */

export const DUB_RATE_INR_PER_MIN = 40;
export const DOC_AI_RATE_BASIC_INR = 1;
export const DOC_AI_RATE_ADVANCED_INR = 2.5;

export function calculateDubCostInr(durationSeconds: number): number {
  const clamped = Math.max(0, Math.min(30, durationSeconds));
  return Math.round(((clamped / 60) * DUB_RATE_INR_PER_MIN) * 100) / 100;
}

export function computeReadinessSummary(health: SarvamHealthPayload | null): {
  readyCount: number;
  total: number;
  label: string;
} {
  const total = SARVAM_PRODUCT_CATALOG.length;
  if (!health?.products) {
    return {
      readyCount: 0,
      total,
      label: health ? 'Sarvam · Checking' : `Sarvam ${total} products`,
    };
  }
  let readyCount = 0;
  for (const item of SARVAM_PRODUCT_CATALOG) {
    if (health.products[item.key]?.ready) {
      readyCount += 1;
    }
  }
  const suffix = readyCount === total ? 'Live' : readyCount > 0 ? 'Partial' : 'Offline';
  return {
    readyCount,
    total,
    label: `Sarvam ${readyCount}/${total} · ${suffix}`,
  };
}

const CANONICAL_SPLIT_ORDER: ReadonlyArray<{ key: string; label: string }> = [
  { key: 'transport', label: 'Transport' },
  { key: 'stay', label: 'Stay' },
  { key: 'activities', label: 'Activities' },
  { key: 'food', label: 'Food' },
  { key: 'buffer', label: 'Buffer' },
];

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function humanizeSplitKey(key: string): string {
  const cleaned = key.replace(/_inr$/i, '').replace(/[_-]+/g, ' ').trim();
  if (!cleaned) return 'Item';
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
}

export function normalizeSplitBill(
  split: CoworkBriefResult['split_bill'] | null | undefined,
  fallbackTravellers = 1,
): NormalizedSplitBill {
  const baseTravellers = Math.max(
    1,
    Math.round(isFiniteNumber(fallbackTravellers) && fallbackTravellers > 0 ? fallbackTravellers : 1),
  );

  if (!split) {
    return {
      travellers: baseTravellers,
      groupTotalInr: null,
      perPersonInr: null,
      remainderInr: 0,
      rows: [],
    };
  }

  const normalizeRowArray = (
    items: CoworkSplitRow[],
    travellers: number,
  ): NormalizedSplitBillRow[] =>
    items.map((row, idx) => {
      const label = row.label || row.category || `Item ${idx + 1}`;
      const explicitTotal = isFiniteNumber(row.total_inr)
        ? row.total_inr
        : isFiniteNumber(row.amount_inr)
          ? row.amount_inr
          : null;
      const explicitPerPerson = isFiniteNumber(row.per_person_inr)
        ? row.per_person_inr
        : isFiniteNumber(row.share_inr)
          ? row.share_inr
          : null;
      const perPersonInr =
        explicitPerPerson ??
        (explicitTotal !== null ? Math.round(explicitTotal / travellers) : 0);
      const totalInr = explicitTotal ?? perPersonInr * travellers;
      return { label, perPersonInr, totalInr };
    });

  if (Array.isArray(split)) {
    const rows = normalizeRowArray(split, baseTravellers);
    const groupTotalInr = rows.reduce((sum, row) => sum + row.totalInr, 0);
    const perPersonInr =
      rows.length > 0 ? rows.reduce((sum, row) => sum + row.perPersonInr, 0) : null;
    return {
      travellers: baseTravellers,
      groupTotalInr: rows.length > 0 ? groupTotalInr : null,
      perPersonInr,
      remainderInr: 0,
      rows,
    };
  }

  if (typeof split === 'object') {
    const obj = split as CoworkSplitPayload;
    const travellers =
      isFiniteNumber(obj.travellers) && obj.travellers > 0
        ? Math.round(obj.travellers)
        : baseTravellers;

    let rows: NormalizedSplitBillRow[] = [];
    const breakdown = obj.breakdown_per_person_inr;
    if (breakdown && typeof breakdown === 'object' && !Array.isArray(breakdown)) {
      const seen = new Set<string>();
      for (const { key, label } of CANONICAL_SPLIT_ORDER) {
        const val = breakdown[key];
        if (isFiniteNumber(val)) {
          rows.push({ label, perPersonInr: val, totalInr: val * travellers });
          seen.add(key);
        }
      }
      for (const [key, val] of Object.entries(breakdown)) {
        if (!seen.has(key) && isFiniteNumber(val)) {
          rows.push({
            label: humanizeSplitKey(key),
            perPersonInr: val,
            totalInr: val * travellers,
          });
        }
      }
    } else if (Array.isArray(obj.items)) {
      rows = normalizeRowArray(obj.items, travellers);
    } else if (Array.isArray(obj.rows)) {
      rows = normalizeRowArray(obj.rows, travellers);
    } else if (Array.isArray(obj.categories)) {
      rows = normalizeRowArray(obj.categories, travellers);
    }

    const rowTotalSum = rows.reduce((sum, row) => sum + row.totalInr, 0);
    const rowPerPersonSum = rows.reduce((sum, row) => sum + row.perPersonInr, 0);

    const groupTotalInr = isFiniteNumber(obj.group_total_inr)
      ? obj.group_total_inr
      : rows.length > 0
        ? rowTotalSum
        : null;

    const perPersonInr = isFiniteNumber(obj.per_person_inr)
      ? obj.per_person_inr
      : rows.length > 0
        ? rowPerPersonSum
        : groupTotalInr !== null
          ? Math.floor(groupTotalInr / travellers)
          : null;

    const remainderInr = isFiniteNumber(obj.remainder_inr) ? obj.remainder_inr : 0;

    return {
      travellers,
      groupTotalInr,
      perPersonInr,
      remainderInr,
      rows,
    };
  }

  return {
    travellers: baseTravellers,
    groupTotalInr: null,
    perPersonInr: null,
    remainderInr: 0,
    rows: [],
  };
}

export function normalizeExtractedBookings(
  extracted: DocumentImportResult['extracted'],
): ExtractedBooking[] {
  if (!extracted) return [];
  if (Array.isArray(extracted)) return extracted.filter((e) => e && typeof e === 'object');
  if (typeof extracted === 'object') {
    const maybeList = (extracted as { bookings?: unknown; items?: unknown }).bookings
      ?? (extracted as { items?: unknown }).items;
    if (Array.isArray(maybeList)) {
      return maybeList.filter((e): e is ExtractedBooking => Boolean(e && typeof e === 'object'));
    }
    return [extracted as ExtractedBooking];
  }
  return [];
}

/* -------------------------------------------------------------------------- */
/* Internal Fetch Helpers                                                     */
/* -------------------------------------------------------------------------- */

function handleUnauthorized(status: number): void {
  if (status === 401 && typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('safar:unauthorized'));
  }
}

async function parseErrorMessage(res: Response, fallback: string): Promise<string> {
  const raw = await res.text().catch(() => '');
  if (!raw) return fallback;
  try {
    const parsed = JSON.parse(raw) as { detail?: unknown; error?: unknown; message?: unknown };
    for (const candidate of [parsed.detail, parsed.error, parsed.message]) {
      if (typeof candidate === 'string' && candidate.trim()) return candidate.trim();
    }
    return fallback;
  } catch {
    return raw.slice(0, 220) || fallback;
  }
}

async function requestJson<T>(
  path: string,
  init: RequestInit,
  fallbackError: string,
  timeoutMs = 40000,
  skipUnauthorized = false,
): Promise<ProductResult<T>> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  const parentSignal = init.signal;
  const onParentAbort = () => controller.abort();
  let requestSignal: AbortSignal = controller.signal;
  if (parentSignal) {
    if (typeof AbortSignal.any === 'function') {
      requestSignal = AbortSignal.any([controller.signal, parentSignal]);
    } else if (parentSignal.aborted) {
      controller.abort();
    } else {
      parentSignal.addEventListener('abort', onParentAbort, { once: true });
    }
  }
  try {
    const res = await fetch(`${configuredBase}${path}`, {
      credentials: 'include',
      ...init,
      signal: requestSignal,
      headers: {
        Accept: 'application/json',
        ...(init.headers ?? {}),
      },
    });
    if (!res.ok) {
      if (!skipUnauthorized) handleUnauthorized(res.status);
      return {
        ok: false,
        status: res.status,
        error: await parseErrorMessage(res, fallbackError),
      };
    }
    const data = (await res.json()) as T & { sarvamTrace?: SarvamTraceEntry | SarvamTraceEntry[] };
    if (data && 'sarvamTrace' in data) {
      recordSarvamTrace(data.sarvamTrace);
    }
    return { ok: true, status: res.status, data };
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      return { ok: false, status: 504, error: 'Request timed out. Please retry.' };
    }
    return {
      ok: false,
      status: 0,
      error: err instanceof Error ? err.message : fallbackError,
    };
  } finally {
    window.clearTimeout(timer);
    parentSignal?.removeEventListener('abort', onParentAbort);
  }
}

/* -------------------------------------------------------------------------- */
/* API Methods (Exact Backend Contract)                                       */
/* -------------------------------------------------------------------------- */

export async function fetchSarvamHealth(): Promise<ProductResult<SarvamHealthPayload>> {
  return requestJson<SarvamHealthPayload>(
    '/api/health',
    { method: 'GET' },
    'Health check unavailable.',
    12000,
    true,
  );
}

export async function fetchServerSarvamTrace(): Promise<ProductResult<{ entries: SarvamTraceEntry[] }>> {
  const res = await requestJson<{ entries: SarvamTraceEntry[] }>(
    '/api/sarvam/trace',
    { method: 'GET' },
    'Sarvam trace unavailable.',
    12000,
    true,
  );
  if (res.ok && Array.isArray(res.data.entries)) {
    replaceSarvamTrace(res.data.entries);
  }
  return res;
}

export async function submitDictation(
  file: Blob,
  language: LanguageCode,
  opts?: { sessionId?: string; outputRules?: string; filename?: string },
): Promise<ProductResult<DictateResult>> {
  const form = new FormData();
  form.append('file', file, opts?.filename || 'dictation.wav');
  form.append('language', language);
  if (opts?.sessionId) form.append('session_id', opts.sessionId);
  if (opts?.outputRules) form.append('output_rules', opts.outputRules);

  return requestJson<DictateResult>(
    '/api/dictate',
    { method: 'POST', body: form },
    'Dictation service is currently unavailable.',
    35000,
  );
}

export async function importTravelDocument(
  file: File,
  language: LanguageCode,
  opts?: { sessionId?: string; mode?: 'basic' | 'advanced'; strategy?: 'extract' | 'parse' },
): Promise<ProductResult<DocumentImportResult>> {
  const form = new FormData();
  form.append('file', file, file.name);
  form.append('language', language);
  if (opts?.sessionId) form.append('session_id', opts.sessionId);
  if (opts?.mode) form.append('mode', opts.mode);
  if (opts?.strategy) form.append('strategy', opts.strategy);

  return requestJson<DocumentImportResult>(
    '/api/documents/import',
    { method: 'POST', body: form },
    'Document AI could not parse that file right now.',
    90000,
  );
}

export async function fetchVoiceAgentSession(
  sessionId: string,
  language: LanguageCode,
): Promise<ProductResult<VoiceAgentSession>> {
  const qs = new URLSearchParams({
    session_id: sessionId,
    language,
  });
  return requestJson<VoiceAgentSession>(
    `/api/voice-agent/session?${qs.toString()}`,
    { method: 'GET' },
    'Voice Agent session is unavailable.',
    20000,
  );
}

export async function listStudioVoices(): Promise<ProductResult<VoicesListResult>> {
  return requestJson<VoicesListResult>(
    '/api/content-studio/voices',
    { method: 'GET' },
    'Could not load cloned voices.',
    20000,
  );
}

export async function createStudioVoice(
  refAudio: Blob,
  consentAudio: Blob,
  name: string,
  language: LanguageCode,
  opts?: { refFilename?: string; consentFilename?: string },
): Promise<ProductResult<VoiceCreateResult>> {
  const form = new FormData();
  form.append('ref_audio', refAudio, opts?.refFilename || 'voice-sample.wav');
  form.append('consent_audio', consentAudio, opts?.consentFilename || 'consent.wav');
  form.append('name', name.trim());
  form.append('language', language);

  return requestJson<VoiceCreateResult>(
    '/api/content-studio/voices',
    { method: 'POST', body: form },
    'Could not verify consent or create cloned voice.',
    60000,
  );
}

export async function deleteStudioVoice(
  voiceId: string,
): Promise<ProductResult<{ deleted?: boolean }>> {
  return requestJson<{ deleted?: boolean }>(
    `/api/content-studio/voices/${encodeURIComponent(voiceId)}`,
    { method: 'DELETE' },
    'Could not delete voice.',
    20000,
  );
}

export async function narrateWithStudioVoice(payload: {
  voice_id: string;
  text: string;
  language: LanguageCode;
  session_id?: string;
}): Promise<ProductResult<NarrateResult>> {
  return requestJson<NarrateResult>(
    '/api/content-studio/narrate',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    'Narration failed. Check voice availability.',
    60000,
  );
}

export async function startDubJob(
  file: File,
  opts: {
    sourceLanguage: LanguageCode;
    targetLanguage: LanguageCode;
    durationSeconds: number;
    confirmCost: boolean;
  },
): Promise<ProductResult<DubJobResult>> {
  const form = new FormData();
  form.append('file', file, file.name);
  form.append('source_language', opts.sourceLanguage);
  form.append('target_language', opts.targetLanguage);
  form.append('duration_seconds', String(Math.round(opts.durationSeconds)));
  form.append('confirm_cost', opts.confirmCost ? 'true' : 'false');

  return requestJson<DubJobResult>(
    '/api/content-studio/dub',
    { method: 'POST', body: form },
    'Could not start dubbing job.',
    60000,
  );
}

export async function pollDubJob(jobId: string): Promise<ProductResult<DubStatusResult>> {
  return requestJson<DubStatusResult>(
    `/api/content-studio/dub/${encodeURIComponent(jobId)}`,
    { method: 'GET' },
    'Could not fetch dubbing status.',
    25000,
  );
}

export async function generateCoworkBrief(payload: {
  session_id: string;
  travellers_count?: number;
  language?: LanguageCode;
  goal?: string;
}): Promise<ProductResult<CoworkBriefResult>> {
  return requestJson<CoworkBriefResult>(
    '/api/cowork/brief',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    'Cowork trip brief is currently unavailable.',
    90000,
  );
}
