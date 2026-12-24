import assert from 'node:assert/strict';
import test from 'node:test';
import type { ServerMessage } from '../../shared/protocol.js';
import { mockRouteUtterance } from './sarvam/router.js';
import { JobManager } from './session/JobManager.js';
import { SentenceChunker } from './session/SentenceChunker.js';
import { VoiceSession } from './session/VoiceSession.js';

test('SentenceChunker splits terminal punctuation and long clauses early', () => {
  const chunker = new SentenceChunker(8);
  assert.deepEqual(chunker.push('Hello there. How'), ['Hello there.']);
  assert.deepEqual(chunker.push(' are you today? I am'), ['How are you today?']);
  assert.deepEqual(
    chunker.push(' checking live flights and hotels for your trip, and keeping costs low'),
    ['I am checking live flights and hotels for your trip,'],
  );
  assert.deepEqual(chunker.flush(), ['and keeping costs low']);
});

test('mockRouteUtterance classifies all three gate paths', () => {
  assert.equal(mockRouteUtterance('Um, so...').decision, 'CONTINUE_LISTENING');
  assert.equal(mockRouteUtterance('Hey, what can you do?').decision, 'QUICK_REPLY');
  assert.equal(
    mockRouteUtterance('Plan a 5-day Kyoto itinerary under 90000 with flights').decision,
    'DELEGATE_DEEP_WORK',
  );
});

test('JobManager executes asynchronously without blocking enqueue()', async () => {
  const updates: string[] = [];
  let completedId = '';
  const manager = new JobManager(
    async (prompt) => {
      await new Promise((r) => setTimeout(r, 30));
      return {
        summary: `Done: ${prompt}`,
        toolCalls: [],
        model: 'sarvam-105b (test)',
      };
    },
    {
      onUpdate: (job) => updates.push(job.status),
      onComplete: (job) => {
        completedId = job.jobId;
      },
    },
  );
  const job = manager.enqueue('Plan a trip');
  assert.equal(job.status, 'queued');
  assert.equal(completedId, '');
  await new Promise((r) => setTimeout(r, 80));
  assert.equal(completedId, job.jobId);
  assert.deepEqual(updates, ['queued', 'running', 'completed']);
});

test('VoiceSession handles CONTINUE_LISTENING, delegation + idle injection, and barge-in', async () => {
  const events: ServerMessage[] = [];
  let releaseDeepWork!: () => void;
  const deepGate = new Promise<void>((resolve) => {
    releaseDeepWork = resolve;
  });

  const session = new VoiceSession(
    (msg) => events.push(msg),
    {
      streamFast: async function* (_msgs, signal) {
        for (const word of ['One ', 'two ', 'three ', 'four. ', 'Second sentence.']) {
          await new Promise<void>((resolve, reject) => {
            const t = setTimeout(resolve, 25);
            signal.addEventListener('abort', () => {
              clearTimeout(t);
              reject(new DOMException('Aborted', 'AbortError'));
            }, { once: true });
          });
          yield word;
        }
      },
      streamTts: async function* (sentence, _seq, signal) {
        if (signal.aborted) return;
        yield { audioBase64: Buffer.from(sentence).toString('base64'), mimeType: 'audio/wav' };
      },
      deepWork: async () => {
        await deepGate;
        return {
          summary: 'Your background itinerary is ready.',
          toolCalls: [],
          model: 'sarvam-105b (test)',
        };
      },
    },
  );

  session.init();
  session.handleClientMessage({ type: 'text_input', text: 'Um, so...' });
  await new Promise((r) => setTimeout(r, 30));
  assert.ok(events.some((e) => e.type === 'gate_decision' && e.gate.decision === 'CONTINUE_LISTENING'));
  assert.equal(events.some((e) => e.type === 'assistant_start'), false);

  // Trigger barge-in mid-stream on a delegated deep-work request.
  session.handleClientMessage({ type: 'text_input', text: 'Plan a 4-day Goa budget itinerary' });
  await new Promise((r) => setTimeout(r, 45));
  session.handleClientMessage({ type: 'vad_speech_start' });
  assert.ok(events.some((e) => e.type === 'barge_in'));
  session.handleClientMessage({ type: 'vad_speech_end' });

  // Finish background job and confirm idle-turn injection announces it automatically.
  releaseDeepWork();
  await new Promise((r) => setTimeout(r, 650));
  assert.ok(
    events.some((e) => e.type === 'job_update' && e.job.status === 'completed'),
  );
  assert.ok(
    events.some((e) => e.type === 'assistant_start' && e.mode === 'job_announcement'),
  );

  session.close();
});
