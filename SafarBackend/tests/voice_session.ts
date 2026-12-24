// Offline state-machine tests. No real browser media, microphone, network or timers for audio.
import assert from 'node:assert/strict';
import { setImmediate } from 'node:timers/promises';
import { SpeechGate } from '../../SafarUI/src/services/voiceInput';
import { browserListen, speakReply } from '../../SafarUI/src/services/sarvam';
import { VoiceSession } from '../../SafarUI/src/services/voiceSession';

function gateTests() {
  const gate = new SpeechGate();
  const run = (n: number, rms: number, playback = false) =>
    Array.from({length: n}, () => gate.step(rms, playback));
  assert.ok(run(2000, 0.001).every(action => action === 'wait'));
  assert.ok(run(3, 0.04).every(action => action === 'wait'));
  run(10, 0);
  assert.ok(run(10, 0.03).includes('start'));
  assert.ok(!run(65, 0).includes('finish'));
  assert.equal(run(20, 0.03)[0], 'continue');
  assert.equal(run(80, 0).at(-1), 'finish');
  assert.ok(run(80, 0.025, true).every(action => action === 'wait'));
  assert.ok(run(15, 0.09, true).includes('start'));
  const longSpeech = run(1800, 0.05);
  assert.ok(longSpeech.includes('split') && !longSpeech.includes('finish'));
  assert.equal(run(80, 0).at(-1), 'finish');
}

async function conversation() {
  Object.assign(globalThis, {window: globalThis});
  const sent: string[] = [], cancelled: string[] = [], replies: string[] = [];
  let fragment;
  let phase = '', muted = false, opens = 0, closed = false, interrupted = false;
  let input, finishSpeaking;
  const session = new VoiceSession({
    ready: async () => true, language: () => 'en-IN',
    change: value => { phase = value?.phase ?? 'off'; },
    amplitude() {}, caption() {}, error: message => assert.fail(message),
    submit: (text, unfinished) => {fragment = unfinished; return String(sent.push(text));}, cancel: id => cancelled.push(id),
  }, {
    openContext: () => ({audioWorklet: {}, async resume() {}, async close() {}}),
    hasRemoteSpeech: () => true,
    input: (_, events) => {
      input = events;
      return {open() {opens++;}, mute(value) {muted = value;}, close() {closed = true;}};
    },
    transcribe: async text => text,
    speakReply: (text, _, start, end) => {
      replies.push(text);
      finishSpeaking = end;
      start();
      return () => {interrupted = true;};
    },
  });

  await session.start();
  assert.equal(phase, 'listening');
  input.start();
  input.chunk('plan', false);
  input.chunk('a trip', true);
  input.start(); // resumed before transcription finished
  input.chunk('to Rishikesh', true);
  await setImmediate();
  assert.deepEqual(sent, ['plan a trip to Rishikesh']);
  session.reply('1', 'How many people?');
  assert.equal(phase, 'speaking');
  finishSpeaking();
  assert.equal(phase, 'listening');
  input.start();
  input.chunk('four', true);
  await setImmediate();
  assert.equal(phase, 'thinking');
  input.start();
  assert.deepEqual(cancelled, ['2']);
  session.reply('2', 'obsolete');
  assert.deepEqual(replies, ['How many people?']);
  input.chunk('actually five', true);
  await setImmediate();
  assert.equal(fragment, 'four');
  session.reply('3', 'Five people.');
  input.start();
  assert.ok(interrupted);
  input.chunk('discard', true);
  session.toggleMute();
  await setImmediate();
  assert.ok(muted);
  assert.equal(sent.length, 3);
  session.toggleMute();
  assert.ok(!muted);
  assert.equal(opens, 1);
  input.start();
  input.chunk('last', true);
  session.close();
  await setImmediate();
  assert.equal(phase, 'off');
  assert.equal(sent.length, 3);
  assert.ok(closed);
}

async function browserConversation() {
  Object.assign(globalThis, {window: globalThis});
  const wait = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));
  const sent: string[] = [], replies: string[] = [], stopped: number[] = [];
  let phase = '', listen = 0, finishSpeaking, currentListen: any;
  const session = new VoiceSession({
    ready: async () => true, language: () => 'en-IN',
    change: value => { phase = value?.phase ?? 'off'; },
    amplitude() {}, caption() {}, error: message => assert.fail(message),
    submit: text => String(sent.push(text)), cancel() {},
  }, {
    openContext: () => undefined,
    hasRemoteSpeech: () => false,
    primeSpeech() {},
    hasBrowserRecognition: () => true,
    browserListen: (_language, _interim, final, _fail) => {
      listen++;
      currentListen = final;
      return () => stopped.push(listen);
    },
    input: () => { throw new Error('unused'); },
    transcribe: async () => { throw new Error('unused'); },
    speakReply: (text, _language, start, end) => {
      replies.push(text);
      finishSpeaking = end;
      start();
      return () => stopped.push(99);
    },
  });

  await session.start();
  await wait(400);
  assert.equal(phase, 'listening');
  assert.equal(listen, 1);
  currentListen('Plan a trip to Rishikesh');
  assert.deepEqual(sent, ['Plan a trip to Rishikesh']);
  assert.equal(phase, 'thinking');
  session.reply('1', 'Rishikesh works well in spring.');
  assert.deepEqual(replies, ['Rishikesh works well in spring.']);
  assert.equal(phase, 'speaking');
  finishSpeaking?.(false);
  assert.equal(phase, 'listening');
  await wait(400);
  assert.equal(listen, 2);
  session.close();
  assert.equal(phase, 'off');
  assert.ok(stopped.includes(2));
}

async function browserSpeech() {
  Object.assign(globalThis, { window: globalThis });
  class Utterance {
    text: string;
    lang = '';
    voice: any;
    rate = 1;
    volume = 1;
    onstart: (() => void) | null = null;
    onend: (() => void) | null = null;
    onerror: ((event: { error: string }) => void) | null = null;
    constructor(text: string) { this.text = text; }
  }
  (globalThis as any).SpeechSynthesisUtterance = Utterance;
  const spoken: Utterance[] = [];
  (globalThis as any).speechSynthesis = {
    speaking: false, pending: false,
    getVoices: () => [],
    speak: (utterance: Utterance) => { spoken.push(utterance); },
    cancel() {}, resume() {},
  };
  const ends: (boolean | undefined)[] = [];
  let starts = 0;
  const longReply = 'A'.repeat(210) + '. ' + 'B'.repeat(40) + '.';
  const stop = speakReply(longReply, 'en-IN', () => starts++, failed => ends.push(failed));
  assert.equal(spoken.length, 1);
  spoken[0].onstart?.();
  assert.equal(starts, 1);
  spoken[0].onend?.();
  assert.equal(spoken.length, 2);
  spoken[1].onstart?.();
  spoken[1].onend?.();
  assert.deepEqual(ends, [false]);
  stop();

  class Recognition {
    static instances: Recognition[] = [];
    lang = '';
    continuous = false;
    interimResults = false;
    maxAlternatives = 1;
    onresult: any = null;
    onerror: any = null;
    onend: (() => void) | null = null;
    aborted = false;
    constructor() { Recognition.instances.push(this); }
    start() {}
    stop() {}
    abort() { this.aborted = true; }
  }
  (globalThis as any).SpeechRecognition = Recognition;
  const heard: string[] = [];
  const finals: string[] = [];
  const stopListen = browserListen('en-IN', value => heard.push(value), value => finals.push(value), message => assert.fail(message));
  const recognition = Recognition.instances.at(-1)!;
  recognition.onresult({ results: [[{ transcript: 'Plan a trip' }]] });
  assert.deepEqual(heard, ['Plan a trip']);
  recognition.onend();
  assert.deepEqual(finals, ['Plan a trip']);
  assert.ok(recognition.aborted);
  stopListen();
}

gateTests();
await conversation();
await browserConversation();
await browserSpeech();
console.log('Voice gating and session checks passed');
