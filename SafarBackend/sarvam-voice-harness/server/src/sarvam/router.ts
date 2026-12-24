import type { GateDecision, GateProbabilities, GateResult } from '../../../shared/protocol.js';
import { config } from './config.js';

const DECISION_CRITERIA: Record<GateDecision, string> = {
  CONTINUE_LISTENING:
    'Incomplete thought, mid-sentence pause, filler word (um, uh, hmm, like, wait), or user is still thinking.',
  QUICK_REPLY:
    'Direct conversational greeting, short factual question, clarification, acknowledgment, or small talk answerable immediately.',
  DELEGATE_DEEP_WORK:
    'Requires multi-step reasoning, structured itinerary or plan, research, comparison, budget calculation, or tool execution.',
};

function normalizeProbabilities(raw: Partial<GateProbabilities>, winner: GateDecision): GateProbabilities {
  const read = (value: unknown, fallback: number): number => {
    const n = Number(value);
    return value !== undefined && Number.isFinite(n) && n >= 0 ? Math.max(0.01, n) : fallback;
  };
  const base: GateProbabilities = {
    CONTINUE_LISTENING: read(raw.CONTINUE_LISTENING, 0.05),
    QUICK_REPLY: read(raw.QUICK_REPLY, 0.05),
    DELEGATE_DEEP_WORK: read(raw.DELEGATE_DEEP_WORK, 0.05),
  };
  if (raw[winner] === undefined) base[winner] = 0.85;
  const total = base.CONTINUE_LISTENING + base.QUICK_REPLY + base.DELEGATE_DEEP_WORK;
  return {
    CONTINUE_LISTENING: Number((base.CONTINUE_LISTENING / total).toFixed(3)),
    QUICK_REPLY: Number((base.QUICK_REPLY / total).toFixed(3)),
    DELEGATE_DEEP_WORK: Number((base.DELEGATE_DEEP_WORK / total).toFixed(3)),
  };
}

export function mockRouteUtterance(utterance: string, simulateIncomplete = false): GateResult {
  const started = performance.now();
  const clean = utterance.trim();
  const low = clean.toLowerCase();

  const endsDangling =
    simulateIncomplete ||
    /(\.\.\.|…|-|—)$/.test(clean) ||
    /\b(um+|uh+|hmm+|er+|well|so|and|but|because|like|actually|wait|let me think)\s*$/i.test(clean);

  const deepWorkPattern =
    /\b(plan|itinerary|compare|research|analyze|analyse|budget|calculate|breakdown|schedule|flight|hotel|flights|hotels|route|multi-day|\d+[- ]day|deep dive|report|strategy|architecture|recommend.*for)\b/i;

  let decision: GateDecision;
  let probabilities: GateProbabilities;
  let reason: string;

  if (endsDangling || (clean.split(/\s+/).length <= 2 && /^(um|uh|hmm|wait|so|well|haan|matlab)\b/i.test(low))) {
    decision = 'CONTINUE_LISTENING';
    probabilities = { CONTINUE_LISTENING: 0.86, QUICK_REPLY: 0.11, DELEGATE_DEEP_WORK: 0.03 };
    reason = 'Detected hesitation, filler, or incomplete clause; holding turn silently.';
  } else if (deepWorkPattern.test(low)) {
    decision = 'DELEGATE_DEEP_WORK';
    probabilities = { CONTINUE_LISTENING: 0.04, QUICK_REPLY: 0.12, DELEGATE_DEEP_WORK: 0.84 };
    reason = 'Multi-step planning, comparison, or tool-use intent detected; delegating to sarvam-105b.';
  } else {
    decision = 'QUICK_REPLY';
    probabilities = { CONTINUE_LISTENING: 0.06, QUICK_REPLY: 0.85, DELEGATE_DEEP_WORK: 0.09 };
    reason = 'Direct conversational turn suited for the fast voice loop.';
  }

  return {
    decision,
    probabilities,
    reason,
    model: `${config.models.router} (mock)`,
    latencyMs: Math.round(performance.now() - started + 18),
  };
}

/**
 * Fast interaction gate using Sarvam's System-1 `sarvam-prism` Decisions API (`POST /v2/systemone`).
 */
export async function routeUtterance(
  utterance: string,
  contextSummary: string,
  signal: AbortSignal,
  simulateIncomplete = false,
): Promise<GateResult> {
  if (config.mockMode || simulateIncomplete) {
    return mockRouteUtterance(utterance, simulateIncomplete);
  }

  const started = performance.now();
  const res = await fetch('https://api.sarvam.ai/v2/systemone', {
    method: 'POST',
    signal,
    headers: {
      'Api-Subscription-Key': config.apiKey,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      model: config.models.router,
      state: {
        utterance,
        recentContext: contextSummary,
      },
      questions: {
        gate: {
          type: 'choice',
          instructions:
            'Classify how a live voice assistant should respond to the latest user utterance.',
          criteria: DECISION_CRITERIA,
        },
      },
    }),
  });

  if (!res.ok) {
    throw new Error(`sarvam-prism returned HTTP ${res.status}`);
  }

  const json = (await res.json()) as Record<string, unknown>;
  const answers = (json.answers ?? json.results ?? json) as Record<string, unknown>;
  const gate = (answers.gate ?? answers) as Record<string, unknown>;
  const rawChoice = String(gate.choice ?? gate.answer ?? gate.decision ?? 'QUICK_REPLY');
  const decision: GateDecision =
    rawChoice === 'CONTINUE_LISTENING' ||
    rawChoice === 'QUICK_REPLY' ||
    rawChoice === 'DELEGATE_DEEP_WORK'
      ? rawChoice
      : 'QUICK_REPLY';

  const rawProbs = (gate.probabilities ?? gate.scores ?? {}) as Partial<GateProbabilities>;
  return {
    decision,
    probabilities: normalizeProbabilities(rawProbs, decision),
    reason: `Classified by ${config.models.router} Decisions API.`,
    model: config.models.router,
    latencyMs: Math.round(performance.now() - started),
  };
}
