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
  normalizeSplitBill,
  recordSarvamTrace,
  submitDictation,
} from '../services/sarvamProducts';
import { parseBriefMarkdown, parseInlineMarkdown } from '../components/BriefMarkdown';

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
  const studio = SARVAM_PRODUCT_CATALOG.find((p) => p.key === 'content-studio');
  const cowork = SARVAM_PRODUCT_CATALOG.find((p) => p.key === 'cowork');
  assert.equal(studio?.endpoint, '/voices/create, /voices/clone, /dubbing/jobs');
  assert.equal(cowork?.endpoint, '/v2/agents + /v1/responses + /api/mcp');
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

test('normalizeSplitBill matches backend compute_split_bill payload without double-dividing or leaking keys', () => {
  const backendPayload = {
    travellers: 3,
    group_total_inr: 10000,
    per_person_inr: 3333,
    remainder_inr: 1,
    breakdown_per_person_inr: {
      transport: 1200,
      stay: 1100,
      activities: 500,
      food: 400,
      buffer: 133,
    },
    target_per_person_inr: 4000,
    is_over_budget: false,
  };

  const normalized = normalizeSplitBill(backendPayload, 2);
  assert.equal(normalized.travellers, 3);
  assert.equal(normalized.groupTotalInr, 10000);
  assert.equal(normalized.perPersonInr, 3333);
  assert.equal(normalized.remainderInr, 1);
  assert.deepEqual(normalized.rows, [
    { label: 'Transport', perPersonInr: 1200, totalInr: 3600 },
    { label: 'Stay', perPersonInr: 1100, totalInr: 3300 },
    { label: 'Activities', perPersonInr: 500, totalInr: 1500 },
    { label: 'Food', perPersonInr: 400, totalInr: 1200 },
    { label: 'Buffer', perPersonInr: 133, totalInr: 399 },
  ]);

  const scalarOnly = normalizeSplitBill(
    { travellers: 2, group_total_inr: 9220, per_person_inr: 4610, remainder_inr: 0 },
    2,
  );
  assert.equal(scalarOnly.travellers, 2);
  assert.equal(scalarOnly.groupTotalInr, 9220);
  assert.equal(scalarOnly.perPersonInr, 4610);
  assert.equal(scalarOnly.remainderInr, 0);
  assert.deepEqual(scalarOnly.rows, []);

  const legacyRows = normalizeSplitBill(
    [{ label: 'Transit', total_inr: 4000, per_person_inr: 1000 }],
    4,
  );
  assert.equal(legacyRows.travellers, 4);
  assert.equal(legacyRows.groupTotalInr, 4000);
  assert.equal(legacyRows.perPersonInr, 1000);
  assert.deepEqual(legacyRows.rows, [{ label: 'Transit', perPersonInr: 1000, totalInr: 4000 }]);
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

test('BriefMarkdown safely parses headings, lists, bold, code, and keeps raw HTML as text', () => {
  const sample = [
    '## 2-Day Rishikesh Brief',
    '',
    '**Travellers:** 2 using `IRCTC` <script>alert(1)</script>',
    '',
    '### Budget & Split',
    '- Group total: **₹9,220**',
    '  - Per person: ₹4,610',
    '',
    '1. Confirm train',
    '2. Pack 10,000 mAh power bank',
  ].join('\n');

  const blocks = parseBriefMarkdown(sample);
  assert.deepEqual(
    blocks.map((b) => b.kind),
    ['heading', 'paragraph', 'heading', 'ul', 'ol'],
  );
  assert.equal(blocks[0].kind === 'heading' ? blocks[0].level : 0, 2);
  assert.deepEqual(blocks[3], {
    kind: 'ul',
    items: [
      { text: 'Group total: **₹9,220**', depth: 0 },
      { text: 'Per person: ₹4,610', depth: 1 },
    ],
  });
  assert.deepEqual(blocks[4], {
    kind: 'ol',
    items: [
      { text: 'Confirm train', depth: 0 },
      { text: 'Pack 10,000 mAh power bank', depth: 0 },
    ],
  });

  const inline = parseInlineMarkdown('**Travellers:** 2 using `IRCTC` <script>alert(1)</script>');
  assert.deepEqual(inline, [
    { kind: 'bold', value: 'Travellers:' },
    { kind: 'text', value: ' 2 using ' },
    { kind: 'code', value: 'IRCTC' },
    { kind: 'text', value: ' <script>alert(1)</script>' },
  ]);
});
