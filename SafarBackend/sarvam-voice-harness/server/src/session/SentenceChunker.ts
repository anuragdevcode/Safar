/**
 * Accumulates streamed LLM text deltas and emits natural speakable sentences early
 * on terminal punctuation (., ?, !, ।) or clause boundaries after ~12 words.
 */
export class SentenceChunker {
  private buffer = '';
  private readonly clauseWordThreshold: number;

  constructor(clauseWordThreshold = 12) {
    this.clauseWordThreshold = clauseWordThreshold;
  }

  push(delta: string): string[] {
    this.buffer += delta;
    const ready: string[] = [];

    while (true) {
      const sentenceEnd = this.findSentenceBoundary(this.buffer);
      if (sentenceEnd >= 0) {
        const piece = this.buffer.slice(0, sentenceEnd + 1).trim();
        this.buffer = this.buffer.slice(sentenceEnd + 1).trimStart();
        if (piece) ready.push(piece);
        continue;
      }

      const words = this.buffer.trim().split(/\s+/).filter(Boolean);
      if (words.length >= this.clauseWordThreshold) {
        const clauseEnd = this.findClauseBoundary(this.buffer);
        if (clauseEnd >= 0) {
          const piece = this.buffer.slice(0, clauseEnd + 1).trim();
          this.buffer = this.buffer.slice(clauseEnd + 1).trimStart();
          if (piece) ready.push(piece);
          continue;
        }
      }
      break;
    }

    return ready;
  }

  flush(): string[] {
    const rest = this.buffer.trim();
    this.buffer = '';
    return rest ? [rest] : [];
  }

  reset(): void {
    this.buffer = '';
  }

  private findSentenceBoundary(text: string): number {
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (ch === '.' || ch === '?' || ch === '!' || ch === '।') {
        // Avoid splitting decimal numbers like "3.5" or abbreviations mid-stream without trailing space.
        const next = text[i + 1];
        if (ch === '.' && i > 0 && /\d/.test(text[i - 1]) && next && /\d/.test(next)) {
          continue;
        }
        if (next === undefined || /\s/.test(next)) {
          return i;
        }
      }
    }
    return -1;
  }

  private findClauseBoundary(text: string): number {
    for (let i = text.length - 1; i >= 20; i--) {
      const ch = text[i];
      if ((ch === ',' || ch === ';' || ch === ':' || ch === '—') && /\s/.test(text[i + 1] ?? ' ')) {
        return i;
      }
    }
    return -1;
  }
}
