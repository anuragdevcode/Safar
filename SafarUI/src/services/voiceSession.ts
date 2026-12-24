import {
  browserListen,
  hasBrowserRecognition,
  hasRemoteSpeech,
  primeSpeech,
  speakReply,
  transcribe,
  type Language,
} from './sarvam';
import { VoiceInput } from './voiceInput';

export type VoicePhase = 'connecting' | 'listening' | 'capturing' | 'transcribing' | 'thinking' | 'preparing' | 'speaking';
export interface VoiceState {
  phase: VoicePhase;
  muted: boolean;
}

interface SessionEvents {
  ready: () => Promise<boolean>;
  language: () => Language;
  change: (value: VoiceState | null) => void;
  amplitude: (level: number) => void;
  caption: (text: string) => void;
  error: (message: string) => void;
  submit: (text: string, unfinished?: string) => string | null;
  cancel: (id: string) => void;
}

const media = {
  openContext: () => typeof AudioContext !== 'undefined' ? new AudioContext() : undefined,
  hasRemoteSpeech, hasBrowserRecognition, primeSpeech, browserListen, transcribe, speakReply,
  input: (context: AudioContext, events: ConstructorParameters<typeof VoiceInput>[1]) => new VoiceInput(context, events),
};

// One instance per explicit start gesture. Never re-open a stream to change turns.
export class VoiceSession {
  private context?: AudioContext;
  private input?: VoiceInput;
  private phase: VoicePhase = 'connecting';
  private muted = false;
  private closed = false;
  private turn: string | null = null;
  private stopOutput?: () => void;
  private stopBrowser?: () => void;
  private restart = 0;
  private timeout = 0;
  private transcription = new AbortController();
  private pieces: Promise<string>[] = [];
  private failures = 0;
  private sequence = 0;
  private pendingText = '';
  private unfinished = '';
  private echoUntil = 0;

  constructor(private events: SessionEvents, private drivers = media) {}

  private set(phase: VoicePhase) {
    this.phase = phase;
    this.events.change({ phase, muted: this.muted });
  }

  async start() {
    this.set('connecting');
    try {
      // Unlock browser playback synchronously in the click handler when local.
      if (!this.drivers.hasRemoteSpeech()) this.drivers.primeSpeech?.();
      this.context = this.drivers.openContext();
      await this.context?.resume();
      if (this.closed) return;
      if (!await this.events.ready()) return this.fail('Cannot connect to Safar. Try voice again once connected.');
      if (this.closed) return;
      if (this.drivers.hasRemoteSpeech()) {
        if (!this.context?.audioWorklet) {
          return this.fail('Use a recent browser on localhost or HTTPS for voice mode.');
        }
        this.input = this.drivers.input(this.context, {
          playback: () => this.phase === 'speaking' || performance.now() < this.echoUntil,
          start: () => this.beginUtterance(),
          chunk: (audio, final) => this.capture(audio, final),
          amplitude: this.events.amplitude,
          disconnected: () => this.fail('Microphone disconnected. Reconnect it and start voice again.'),
        });
        await this.input.open();
      } else if (this.drivers.hasBrowserRecognition && !this.drivers.hasBrowserRecognition()) {
        return this.fail('This browser does not support voice recognition. Use Chrome, Edge or Safari, or type instead.');
      }
      if (!this.closed) this.listen();
    } catch {
      this.fail('Could not start voice mode. Check microphone permissions and try again.');
    }
  }

  private listen() {
    if (this.closed) return;
    this.events.caption('');
    this.set('listening');
    if (this.input || this.muted) return;
    window.clearTimeout(this.restart);
    this.restart = window.setTimeout(() => {
      try {
        this.stopBrowser = this.drivers.browserListen(this.events.language(), this.events.caption, text => {
          this.stopBrowser = undefined;
          if (text) this.submit(text);
          else this.listen();
        }, message => this.fail(message));
      } catch {
        this.fail('This browser does not support voice recognition. Try typing instead.');
      }
    }, 350);
  }

  private beginUtterance() {
    // Speech resumed before transcription returned. Keep both fragments in one turn.
    this.sequence++;
    if (this.turn) this.unfinished = this.pendingText;
    this.interruptReply();
    this.set('capturing');
  }

  private capture(audio: Blob | null, final: boolean) {
    const token = this.sequence;
    const signal = this.transcription.signal;
    if (audio) {
      if (this.pieces.length >= 8) {
        this.fail('The microphone has been picking up continuous sound. Try a quieter spot and restart voice.');
        return;
      }
      this.pieces.push(this.drivers.transcribe(audio, signal).catch(() => {
        if (!signal.aborted) {
          // Never retry a clip, and never submit a partially transcribed utterance.
          if (++this.failures >= 2) {
            this.fail('Transcription is unavailable. Check your connection and restart voice mode.');
          } else {
            this.discardInput();
            this.events.error('I couldn’t transcribe that. Please say it again.');
            this.listen();
          }
        }
        return '';
      }));
    }
    if (!final) return;
    this.set('transcribing');
    void Promise.all(this.pieces).then(parts => {
      if (signal.aborted || token !== this.sequence) return;
      this.failures = 0;
      this.pieces = [];
      const text = parts.filter(Boolean).join(' ').trim();
      if (!text) {
        this.events.error('I didn’t catch that. Please say it again.');
        this.listen();
      } else this.submit(text);
    });
  }

  private submit(text: string) {
    if (text.length > 2000) {
      this.events.error('That was too long for one message. Please use shorter sentences.');
      this.listen();
      return;
    }
    this.events.caption('');
    this.set('thinking');
    this.pendingText = [this.unfinished, text].filter(Boolean).join(' ').slice(-2000);
    this.turn = this.events.submit(text, this.unfinished || undefined);
    this.unfinished = '';
    if (!this.turn) return this.listen();
    this.timeout = window.setTimeout(() => {
      this.events.error('That reply timed out. Please try again.');
      this.interrupt();
    }, 55000);
  }

  // Discard playback from any superseded or cancelled request.
  reply(turn: string, text: string) {
    if (this.closed || turn !== this.turn) return;
    this.turn = null;
    window.clearTimeout(this.timeout);
    this.set('preparing');
    const language = /[\u0900-\u097F]/.test(text) ? 'hi-IN' : this.events.language();
    this.stopOutput = this.drivers.speakReply(text, language, () => this.set('speaking'), failed => {
      this.stopOutput = undefined;
      this.echoUntil = performance.now() + 300;
      if (failed) this.events.error('Could not play this reply. You can read it in conversation history.');
      this.listen();
    }, this.context);
  }

  observe(activeTurn: string | null, failed: boolean) {
    if (this.turn && (this.turn !== activeTurn || failed)) {
      this.turn = null;
      window.clearTimeout(this.timeout);
      this.listen();
    }
  }

  private interruptReply() {
    window.clearTimeout(this.timeout);
    if (this.phase === 'speaking') this.echoUntil = performance.now() + 300;
    this.stopOutput?.();
    this.stopOutput = undefined;
    const turn = this.turn;
    this.turn = null;
    if (turn) this.events.cancel(turn);
  }

  interrupt() {
    this.interruptReply();
    this.listen();
  }

  private discardInput() {
    this.input?.mute(this.muted);
    this.unfinished = '';
    this.transcription.abort();
    this.transcription = new AbortController();
    this.pieces = [];
  }

  toggleMute() {
    if (this.closed) return;
    this.muted = !this.muted;
    this.discardInput();
    this.stopBrowser?.();
    this.stopBrowser = undefined;
    window.clearTimeout(this.restart);
    if (['capturing', 'transcribing', 'listening'].includes(this.phase)) {
      this.listen();
    } else this.set(this.phase);
  }

  private fail(message: string) {
    if (this.closed) return;
    this.close();
    this.events.error(message);
  }

  close() {
    if (this.closed) return;
    this.closed = true;
    this.transcription.abort();
    this.pieces = [];
    window.clearTimeout(this.restart);
    this.stopBrowser?.();
    this.interruptReply();
    this.input?.close();
    void this.context?.close().catch(() => {});
    this.events.amplitude(0);
    this.events.caption('');
    this.events.change(null);
  }
}
