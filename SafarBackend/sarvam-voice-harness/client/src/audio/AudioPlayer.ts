/**
 * Gapless chunked Web Audio API player with instant per-turn barge-in flush.
 * Decodes incoming base64 audio chunks and schedules AudioBufferSourceNodes back-to-back.
 */
export class AudioPlayer {
  private context: AudioContext | null = null;
  private nextStartTime = 0;
  private activeTurnId: number | null = null;
  private abortedTurns = new Set<number>();
  private playingSources = new Set<AudioBufferSourceNode>();
  private pendingDecodes = 0;

  private ensureContext(): AudioContext {
    if (!this.context) {
      this.context = new AudioContext();
    }
    if (this.context.state === 'suspended') {
      void this.context.resume().catch(() => {});
    }
    return this.context;
  }

  /** Must be called from a user gesture to satisfy browser autoplay policies. */
  unlock(): void {
    this.ensureContext();
  }

  isPlaying(): boolean {
    return this.playingSources.size > 0 || this.pendingDecodes > 0;
  }

  async enqueue(turnId: number, base64Audio: string): Promise<void> {
    if (this.abortedTurns.has(turnId)) return;

    if (this.activeTurnId !== null && turnId < this.activeTurnId) return;
    if (this.activeTurnId !== turnId) {
      this.activeTurnId = turnId;
    }

    const ctx = this.ensureContext();
    this.pendingDecodes += 1;

    try {
      const binary = atob(base64Audio);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) {
        bytes[i] = binary.charCodeAt(i);
      }
      const audioBuffer = await ctx.decodeAudioData(bytes.buffer.slice(0));

      if (this.abortedTurns.has(turnId) || this.activeTurnId !== turnId) {
        return;
      }

      const source = ctx.createBufferSource();
      source.buffer = audioBuffer;
      source.connect(ctx.destination);

      const startAt = Math.max(ctx.currentTime + 0.02, this.nextStartTime);
      this.nextStartTime = startAt + audioBuffer.duration;
      this.playingSources.add(source);

      source.onended = () => {
        this.playingSources.delete(source);
        source.disconnect();
      };
      source.start(startAt);
    } catch {
      // Ignore invalid or aborted audio chunk.
    } finally {
      this.pendingDecodes = Math.max(0, this.pendingDecodes - 1);
    }
  }

  /** Immediately stop all active AudioBufferSourceNodes and flush queued buffers. */
  flush(abortedTurnId?: number): void {
    if (abortedTurnId !== undefined) {
      this.abortedTurns.add(abortedTurnId);
      if (this.abortedTurns.size > 50) {
        const first = this.abortedTurns.values().next().value;
        if (first !== undefined) this.abortedTurns.delete(first);
      }
    }
    for (const source of this.playingSources) {
      try {
        source.stop(0);
        source.disconnect();
      } catch {
        // Source may already be ended.
      }
    }
    this.playingSources.clear();
    this.nextStartTime = this.context?.currentTime ?? 0;
    if (abortedTurnId === undefined || this.activeTurnId === abortedTurnId) {
      this.activeTurnId = null;
    }
  }

  dispose(): void {
    this.flush();
    void this.context?.close().catch(() => {});
    this.context = null;
  }
}
