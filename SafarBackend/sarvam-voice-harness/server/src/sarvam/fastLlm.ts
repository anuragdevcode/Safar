import { config } from './config.js';

export interface ChatMessage {
  role: 'system' | 'user' | 'assistant';
  content: string;
}

export const FAST_VOICE_SYSTEM_PROMPT =
  'You are a calm, quick voice assistant running in a live phone conversation. ' +
  'Speak naturally in plain prose with short crisp sentences. ' +
  'Never use markdown, bullet lists, headings, emojis, or code blocks. ' +
  'Keep replies under 2 to 3 sentences so audio starts quickly and sounds natural when spoken aloud.';

function buildMockFastReply(prompt: string, mode: 'quick_reply' | 'delegation_ack' | 'job_announcement'): string {
  if (mode === 'delegation_ack') {
    return (
      'Got it, I am putting together the detailed breakdown in the background right now. ' +
      'While that runs, feel free to ask me anything else or adjust your preferences!'
    );
  }
  if (mode === 'job_announcement') {
    return prompt;
  }
  const low = prompt.toLowerCase();
  if (/hello|hi|hey|namaste/.test(low)) {
    return 'Hey there! I am listening in real time. You can ask quick questions or give me a complex task to work on in the background.';
  }
  if (/what can you do|help|capabilities/.test(low)) {
    return 'I handle quick conversation instantly while delegating deep planning and calculations to a background brain. Try asking for a multi-day itinerary or interrupt me mid-sentence to test barge-in!';
  }
  if (/time|weather/.test(low)) {
    return 'That quick question stays right in my fast loop. Everything is running smoothly and ready for your next thought.';
  }
  return 'Sounds good! I caught that right away in the fast voice loop. Keep going, or hand me a detailed task to research in the background.';
}

async function sleepWithAbort(ms: number, signal: AbortSignal): Promise<void> {
  if (signal.aborted) throw new DOMException('Aborted', 'AbortError');
  await new Promise<void>((resolve, reject) => {
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    signal.addEventListener('abort', onAbort, { once: true });
  });
}

/**
 * Streams tokens from `sarvam-105b-conversations` (low-latency voice model, reasoning disabled).
 */
export async function* streamFastReply(
  messages: ChatMessage[],
  signal: AbortSignal,
  options: {
    mode: 'quick_reply' | 'delegation_ack' | 'job_announcement';
    mockTextOverride?: string;
  },
): AsyncGenerator<string> {
  if (config.mockMode) {
    const lastUser = options.mockTextOverride ?? messages[messages.length - 1]?.content ?? '';
    const reply = buildMockFastReply(lastUser, options.mode);
    const words = reply.split(/\s+/);
    for (let i = 0; i < words.length; i++) {
      await sleepWithAbort(i === 0 ? 45 : 34, signal);
      yield (i === 0 ? '' : ' ') + words[i];
    }
    return;
  }

  const res = await fetch('https://api.sarvam.ai/v1/chat/completions', {
    method: 'POST',
    signal,
    headers: {
      'Api-Subscription-Key': config.apiKey,
      Authorization: `Bearer ${config.apiKey}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      model: config.models.fastLlm,
      stream: true,
      temperature: 0.35,
      max_tokens: 180,
      messages,
    }),
  });

  if (!res.ok || !res.body) {
    throw new Error(`sarvam-105b-conversations returned HTTP ${res.status}`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  try {
    while (true) {
      if (signal.aborted) throw new DOMException('Aborted', 'AbortError');
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() ?? '';

      for (const rawLine of lines) {
        const line = rawLine.trim();
        if (!line.startsWith('data:')) continue;
        const payload = line.slice(5).trim();
        if (payload === '[DONE]') return;
        try {
          const parsed = JSON.parse(payload) as {
            choices?: Array<{ delta?: { content?: string } }>;
          };
          const delta = parsed.choices?.[0]?.delta?.content;
          if (delta) yield delta;
        } catch {
          // Skip partial/heartbeat SSE lines.
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}
