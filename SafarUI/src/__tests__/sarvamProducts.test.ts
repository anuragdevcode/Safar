import test from 'node:test';
import assert from 'node:assert/strict';
import {
  SARVAM_PRODUCT_CATALOG,
  calculateDubCostInr,
  clearSarvamTrace,
  computeReadinessSummary,
  generateCoworkBrief,
  getSarvamTraceSnapshot,
  importTravelDocument,
  normalizeExtractedBookings,
  recordSarvamTrace,
  submitDictation,
} from '../services/sarvamProducts';

test('catalog covers all 11 Sarvam products without duplicates', () => {
  assert.equal(SARVAM_PRODUCT_CATALOG.length, 11);
  const keys = new Set(SARVAM_PRODUCT_CATALOG.map((p) => p.key));
  assert.equal(keys.size, 11);
  for (const key of [
    'sarvam-105b',
    'token-factory',
    'sarvam-prism',
    'saaras',
    'bulbul',
    'dictate',
    'mayura-translate',
    'document-ai',
    'voice-agents',
    'content-studio',
    'cowork',
  ]) {
    assert.ok(keys.has(key as (typeof SARVAM_PRODUCT_CATALOG)[number]['key']), `Missing ${key}`);
  }
});

test('computeReadinessSummary reports honest counts and never fakes 11/11', () => {
  assert.equal(computeReadinessSummary(null).readyCount, 0);
  const partial = computeReadinessSummary({
    status: 'ok',
    products: {
      'sarvam-105b': { ready: true },
      'voice-agents': { ready: false },
      dictate: { ready: true },
    },
  });
  assert.equal(partial.readyCount, 2);
  assert.equal(partial.total, 11);
  assert.equal(partial.label, 'Sarvam 2/11 · Partial');
});

test('calculateDubCostInr enforces ₹40/min capped at 30s', () => {
  assert.equal(calculateDubCostInr(15), 10);
  assert.equal(calculateDubCostInr(30), 20);
  assert.equal(calculateDubCostInr(120), 20);
  assert.equal(calculateDubCostInr(-5), 0);
});

test('normalizeExtractedBookings handles single object, array, and nested items', () => {
  assert.equal(normalizeExtractedBookings(null).length, 0);
  assert.equal(normalizeExtractedBookings({ provider: 'IndiGo' }).length, 1);
  assert.equal(normalizeExtractedBookings([{ provider: 'A' }, { provider: 'B' }]).length, 2);
  assert.equal(normalizeExtractedBookings({ bookings: [{ provider: 'IRCTC' }] }).length, 1);
});

test('Dictate, Document AI, and Cowork clients match backend contract & record trace', async () => {
  clearSarvamTrace();
  const originalFetch = globalThis.fetch;
  const calls: Array<{ url: string; method?: string; body?: unknown }> = [];

  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, method: init?.method, body: init?.body });
    if (url.endsWith('/api/dictate')) {
      return new Response(
        JSON.stringify({
          text: 'Book Zostel Rishikesh for 4 friends',
          transcript: 'uh book zostel rishikesh for four friends',
          language_code: 'en-IN',
          vocabulary_used: ['Zostel', 'Rishikesh'],
          sarvamTrace: { product: 'dictate', model: 'dictate-v1', latency_ms: 420, status: 200 },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    }
    if (url.endsWith('/api/documents/import')) {
      return new Response(
        JSON.stringify({
          job_id: 'job_123',
          strategy: 'extract',
          extracted: { booking_type: 'train', provider: 'IRCTC', reference_code: 'PNR123', amount_inr: 1800 },
          raw_markdown_masked: 'IRCTC [REDACTED]',
          pii_redacted_count: 2,
          cost_estimate_inr: 2.5,
          sarvamTrace: { product: 'document-ai', model: 'sarvam-vision-v1', latency_ms: 1900, status: 200 },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    }
    return new Response(
      JSON.stringify({
        brief_markdown: 'Ready to book.',
        split_bill: [{ label: 'Transit', total_inr: 4000, per_person_inr: 1000 }],
        conflicts: [],
        whatsapp_draft: 'Trip ready!',
        tool_calls: ['get_trip_state', 'compute_split_bill'],
        numeric_check: true,
        used_fallback: false,
        sarvamTrace: { product: 'cowork', model: 'managed_agents', latency_ms: 2100, status: 200 },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }) as typeof fetch;

  try {
    const dic = await submitDictation(new Blob(['RIFF'], { type: 'audio/wav' }), 'hi-IN', {
      sessionId: 'sess_1',
      outputRules: 'clean punctuation',
    });
    assert.equal(dic.ok, true);
    if (dic.ok) assert.deepEqual(dic.data.vocabulary_used, ['Zostel', 'Rishikesh']);
    const dicForm = calls[0].body as FormData;
    assert.equal(dicForm.get('language'), 'hi-IN');
    assert.equal(dicForm.get('session_id'), 'sess_1');
    assert.equal(dicForm.get('output_rules'), 'clean punctuation');

    const doc = await importTravelDocument(
      new File(['%PDF'], 'ticket.pdf', { type: 'application/pdf' }),
      'od-IN',
      { sessionId: 'sess_1', mode: 'advanced', strategy: 'extract' },
    );
    assert.equal(doc.ok, true);
    if (doc.ok) assert.equal(doc.data.pii_redacted_count, 2);
    const docForm = calls[1].body as FormData;
    assert.equal(docForm.get('mode'), 'advanced');
    assert.equal(docForm.get('strategy'), 'extract');
    assert.equal(docForm.get('language'), 'od-IN');

    const cow = await generateCoworkBrief({
      session_id: 'sess_1',
      travellers_count: 4,
      language: 'en-IN',
    });
    assert.equal(cow.ok, true);
    if (cow.ok) assert.equal(cow.data.numeric_check, true);

    recordSarvamTrace({ product: 'sarvam-prism', model: 'sarvam-prism', latency_ms: 95, status: 200 });
    const trace = getSarvamTraceSnapshot();
    assert.equal(trace.length, 4);
    assert.equal(trace[0].product, 'sarvam-prism');
  } finally {
    globalThis.fetch = originalFetch;
    clearSarvamTrace();
  }
});
