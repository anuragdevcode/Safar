import type { DeepWorkResult, ToolCallTrace } from '../../../shared/protocol.js';
import { config } from './config.js';

export interface DeepToolDefinition {
  name: string;
  description: string;
  parameters: Record<string, unknown>;
  execute: (args: Record<string, unknown>) => Promise<Record<string, unknown>>;
}

/**
 * Extensible tool registry for flagship `sarvam-105b` deep-work jobs.
 * Includes two self-contained demo tools for trip planning & budget analysis.
 */
export const DEEP_TOOL_REGISTRY: DeepToolDefinition[] = [
  {
    name: 'lookup_destination_intel',
    description: 'Look up seasonal weather, transit hubs, and signature stops for a destination.',
    parameters: {
      type: 'object',
      properties: {
        destination: { type: 'string', description: 'City or region name' },
      },
      required: ['destination'],
    },
    execute: async (args) => {
      const destination = String(args.destination ?? 'Kyoto').trim();
      const low = destination.toLowerCase();
      if (low.includes('rishikesh')) {
        return {
          destination: 'Rishikesh',
          bestSeason: 'February to April',
          avgTempC: '13–24°C',
          highlights: ['Kunjapuri Sunrise Trek', 'Ganga Rafting', 'Triveni Ghat Aarti'],
          transitHubs: ['Haridwar Jn', 'ISBT Kashmiri Gate Volvo', 'Dehradun DED'],
        };
      }
      if (low.includes('jaipur')) {
        return {
          destination: 'Jaipur',
          bestSeason: 'November to February',
          avgTempC: '10–25°C',
          highlights: ['Amber Fort', 'Hawa Mahal Old City Walk', 'Nahargarh Sunset'],
          transitHubs: ['Jaipur Jn', 'Sindhi Camp Bus Stand', 'Jaipur JAI'],
        };
      }
      return {
        destination,
        bestSeason: 'Spring & Autumn shoulder months',
        avgTempC: '14–22°C',
        highlights: ['Old Quarter Walking Tour', 'Local Food Market', 'Signature Viewpoint'],
        transitHubs: [`${destination} Central Station`, `${destination} International Airport`],
      };
    },
  },
  {
    name: 'calculate_trip_budget',
    description: 'Compute a deterministic per-person INR trip budget breakdown with 4% buffer.',
    parameters: {
      type: 'object',
      properties: {
        days: { type: 'number', description: 'Number of trip days' },
        travellers: { type: 'number', description: 'Group size' },
        international: { type: 'boolean', description: 'True if international flight needed' },
      },
      required: ['days'],
    },
    execute: async (args) => {
      const daysRaw = Number(args.days ?? 4);
      const travellersRaw = Number(args.travellers ?? 2);
      const days = Math.max(1, Math.min(30, Number.isFinite(daysRaw) ? daysRaw : 4));
      const travellers = Math.max(1, Math.min(20, Number.isFinite(travellersRaw) ? travellersRaw : 2));
      const intl =
        args.international === true ||
        args.international === 1 ||
        String(args.international).toLowerCase() === 'true';
      const transit = intl ? 42000 : 3200;
      const stay = (intl ? 4800 : 1400) * Math.max(1, days - 1);
      const meals = (intl ? 1800 : 500) * days;
      const activities = (intl ? 1500 : 450) * Math.min(days, 4);
      const subtotal = transit + stay + meals + activities;
      const buffer = Math.round((subtotal * 0.04) / 50) * 50;
      const totalPerPerson = subtotal + buffer;
      return {
        currency: 'INR',
        days,
        travellers,
        transitPerPerson: transit,
        stayPerPerson: stay,
        mealsPerPerson: meals,
        activitiesPerPerson: activities,
        bufferPerPerson: buffer,
        totalPerPerson,
        groupTotal: totalPerPerson * travellers,
      };
    },
  },
];

function findTool(name: string): DeepToolDefinition | undefined {
  return DEEP_TOOL_REGISTRY.find((t) => t.name === name);
}

function inferDestination(prompt: string): string {
  const match = prompt.match(
    /\b(?:to|for|in)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)/,
  );
  if (match?.[1] && !/^(The|My|A|An|This|Next)$/.test(match[1])) return match[1];
  for (const city of ['Kyoto', 'Tokyo', 'Rishikesh', 'Jaipur', 'Goa', 'Manali', 'Paris', 'Bali']) {
    if (prompt.toLowerCase().includes(city.toLowerCase())) return city;
  }
  return 'Kyoto';
}

async function runMockDeepWork(prompt: string): Promise<DeepWorkResult> {
  const destination = inferDestination(prompt);
  const daysMatch = prompt.match(/(\d+)[- ]?day/i);
  const days = daysMatch ? Number(daysMatch[1]) : 4;
  const international = !/(rishikesh|jaipur|goa|manali|udaipur|kasol|landour)/i.test(destination);

  const toolCalls: ToolCallTrace[] = [];

  // Simulate multi-step reasoning + tool execution asynchronously (~2.4s total).
  await new Promise((r) => setTimeout(r, 900));
  const intelTool = findTool('lookup_destination_intel')!;
  const t0 = performance.now();
  const intel = await intelTool.execute({ destination });
  toolCalls.push({
    tool: intelTool.name,
    args: { destination },
    output: intel,
    durationMs: Math.round(performance.now() - t0 + 120),
  });

  await new Promise((r) => setTimeout(r, 1100));
  const budgetTool = findTool('calculate_trip_budget')!;
  const t1 = performance.now();
  const budget = await budgetTool.execute({ days, travellers: 2, international });
  toolCalls.push({
    tool: budgetTool.name,
    args: { days, travellers: 2, international },
    output: budget,
    durationMs: Math.round(performance.now() - t1 + 85),
  });

  await new Promise((r) => setTimeout(r, 500));

  const highlights = (intel.highlights as string[]).join(', ');
  const total = Number(budget.totalPerPerson).toLocaleString('en-IN');

  return {
    model: `${config.models.deepLlm} (mock)`,
    reasoning:
      `1. Extracted destination=${destination}, duration=${days} days, international=${international}. ` +
      '2. Called lookup_destination_intel for seasonal window and transit hubs. ' +
      '3. Called calculate_trip_budget for deterministic INR breakdown including 4% buffer. ' +
      '4. Synthesized spoken-friendly summary for idle-turn injection.',
    summary:
      `Your ${days}-day ${destination} plan is ready. Estimated cost comes to ₹${total} per person, covering transit, stays, meals, and highlights like ${highlights}.`,
    plan: [
      `Day 1: Arrive via ${(intel.transitHubs as string[])[0]} and settle in`,
      `Day 2: ${(intel.highlights as string[])[0]} + local food walk`,
      `Day 3: ${(intel.highlights as string[])[1] ?? 'Neighborhood exploration'}`,
      `Day ${days}: ${(intel.highlights as string[])[2] ?? 'Sunrise viewpoint'} & departure`,
    ],
    structured: { intel, budget },
    toolCalls,
  };
}

/**
 * Executes asynchronous deep work against flagship `sarvam-105b` with reasoning & tool calling.
 */
export async function runDeepWork(prompt: string): Promise<DeepWorkResult> {
  if (config.mockMode) {
    return runMockDeepWork(prompt);
  }

  const toolSpecs = DEEP_TOOL_REGISTRY.map((t) => ({
    type: 'function',
    function: {
      name: t.name,
      description: t.description,
      parameters: t.parameters,
    },
  }));

  const messages: Array<Record<string, unknown>> = [
    {
      role: 'system',
      content:
        'You are the deep-work reasoning tier of a dual-brain voice assistant. ' +
        'Use the provided tools when helpful for destination info or budget calculations. ' +
        'Produce a clear, structured JSON answer with keys: summary (concise 1-2 spoken sentences), plan (array of short day strings), and notes.',
    },
    { role: 'user', content: prompt },
  ];

  const toolCallsTrace: ToolCallTrace[] = [];
  let reasoningText = '';

  for (let round = 0; round < 3; round++) {
    const res = await fetch('https://api.sarvam.ai/v1/chat/completions', {
      method: 'POST',
      headers: {
        'Api-Subscription-Key': config.apiKey,
        Authorization: `Bearer ${config.apiKey}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        model: config.models.deepLlm,
        temperature: 0.2,
        max_tokens: 900,
        tools: toolSpecs,
        tool_choice: 'auto',
        messages,
      }),
    });

    if (!res.ok) {
      throw new Error(`sarvam-105b returned HTTP ${res.status}`);
    }

    const data = (await res.json()) as {
      choices?: Array<{
        message?: {
          content?: string;
          reasoning_content?: string;
          tool_calls?: Array<{
            id: string;
            function: { name: string; arguments: string };
          }>;
        };
      }>;
    };

    const msg = data.choices?.[0]?.message;
    if (!msg) break;
    if (msg.reasoning_content) {
      reasoningText = reasoningText
        ? `${reasoningText}\n${msg.reasoning_content}`
        : msg.reasoning_content;
    }

    if (msg.tool_calls && msg.tool_calls.length > 0) {
      messages.push({ role: 'assistant', content: msg.content ?? '', tool_calls: msg.tool_calls });
      for (const call of msg.tool_calls) {
        const tool = findTool(call.function.name);
        let args: Record<string, unknown> = {};
        try {
          const parsedArgs = JSON.parse(call.function.arguments || '{}') as unknown;
          if (parsedArgs && typeof parsedArgs === 'object' && !Array.isArray(parsedArgs)) {
            args = parsedArgs as Record<string, unknown>;
          }
        } catch {
          // Feed an empty argument object back to the model on malformed JSON.
        }
        const started = performance.now();
        let output: Record<string, unknown>;
        if (!tool) {
          output = { error: `Unknown tool: ${call.function.name}` };
        } else {
          try {
            output = await tool.execute(args);
          } catch (err) {
            output = { error: err instanceof Error ? err.message : 'Tool execution failed' };
          }
        }
        toolCallsTrace.push({
          tool: call.function.name,
          args,
          output,
          durationMs: Math.round(performance.now() - started),
        });
        messages.push({
          role: 'tool',
          tool_call_id: call.id,
          content: JSON.stringify(output),
        });
      }
      continue;
    }

    const content = String(msg.content ?? '').trim();
    let summary = content;
    let plan: string[] | undefined;
    let structured: Record<string, unknown> | undefined;
    try {
      const jsonCandidate = content
        .replace(/^```(?:json)?\s*/i, '')
        .replace(/\s*```$/, '')
        .trim();
      const parsed = JSON.parse(jsonCandidate) as Record<string, unknown>;
      if (typeof parsed.summary === 'string') summary = parsed.summary;
      if (Array.isArray(parsed.plan)) plan = parsed.plan.map(String);
      structured = parsed;
    } catch {
      // Plain text response is still valid.
    }

    return {
      model: config.models.deepLlm,
      summary: summary || 'Your background research job is complete.',
      reasoning: reasoningText || undefined,
      plan,
      structured,
      toolCalls: toolCallsTrace,
    };
  }

  return {
    model: config.models.deepLlm,
    summary: 'Deep-work job finished after executing tools.',
    reasoning: reasoningText || undefined,
    toolCalls: toolCallsTrace,
  };
}
