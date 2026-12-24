import { DESTINATIONS, DESTINATION_LIST } from '../data/destinations';
import type {
  ChangeHighlight,
  ExperienceCategory,
  StayStyle,
  TransportMode,
  TripState,
} from '../types/trip';
import { computeBudget, formatINR, getDestination } from './budget';

export interface ParsedIntentResult {
  patch: Partial<TripState>;
  reply: string;
  triggerResearch?: boolean;
  highlightChange?: ChangeHighlight;
  shouldUndo?: boolean;
  shouldFocusDestination?: boolean;
  shouldJumpTo?: { phase?: TripState['phase']; view?: TripState['view'] };
  awaitingConfirmation?: boolean;
  companionNote?: string;
}

const WORD_NUMBERS: Record<string, number> = {
  solo: 1,
  alone: 1,
  one: 1,
  two: 2,
  couple: 2,
  pair: 2,
  three: 3,
  four: 4,
  five: 5,
  six: 6,
  seven: 7,
  eight: 8,
};

const MONTHS = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
];

function extractBudget(text: string): number | null {
  const lower = text.toLowerCase().replace(/,/g, '');
  const kMatch = lower.match(/(?:₹|rs\.?|inr|budget|around|have)?\s*(\d+(?:\.\d+)?)\s*k\b/);
  if (kMatch) {
    const val = Math.round(parseFloat(kMatch[1]) * 1000);
    if (val >= 1000 && val <= 200000) return val;
  }
  const numMatch = lower.match(/(?:₹|rs\.?|inr)\s*(\d{4,6})\b/);
  if (numMatch) {
    const val = parseInt(numMatch[1], 10);
    if (val >= 1000 && val <= 200000) return val;
  }
  const plainMatch = lower.match(/\b(\d{4,5})\s*(?:each|per person|pp|rupees|budget)\b/);
  if (plainMatch) {
    return parseInt(plainMatch[1], 10);
  }
  return null;
}

function extractTravellers(text: string): number | null {
  const lower = text.toLowerCase();
  if (/\bsolo\b|\bjust me\b|\balone\b/.test(lower)) return 1;
  if (/\bcouple\b/.test(lower)) return 2;
  const digitMatch = lower.match(/\b(\d{1,2})\s*(?:friends|people|travellers|travelers|adults|of us|guys|persons)\b/);
  if (digitMatch) {
    const n = parseInt(digitMatch[1], 10);
    if (n >= 1 && n <= 16) return n;
  }
  for (const [word, n] of Object.entries(WORD_NUMBERS)) {
    const re = new RegExp(`\\b${word}\\s+(?:friends|people|travellers|travelers|of us|guys|adults)\\b`);
    if (re.test(lower)) return n;
  }
  if (/\badd a friend\b|\bone more\b/.test(lower)) return -1; // special increment sentinel
  return null;
}

function extractMonth(text: string): string | null {
  const lower = text.toLowerCase();
  for (const m of MONTHS) {
    const short = m.slice(0, 3).toLowerCase();
    if (lower.includes(m.toLowerCase()) || new RegExp(`\\b${short}\\b`).test(lower)) {
      return m;
    }
  }
  return null;
}

function extractOrigin(text: string): string | null {
  const m = text.match(/\bfrom\s+(delhi|mumbai|bengaluru|bangalore|jaipur|chandigarh|pune|hyderabad|kolkata|dehradun)\b/i);
  if (m) {
    const raw = m[1].toLowerCase();
    if (raw === 'bangalore') return 'Bengaluru';
    return raw.charAt(0).toUpperCase() + raw.slice(1);
  }
  return null;
}

function extractDestinationId(text: string): string | null {
  const lower = text.toLowerCase();
  for (const dest of DESTINATION_LIST) {
    if (lower.includes(dest.id) || lower.includes(dest.name.toLowerCase())) {
      return dest.id;
    }
  }
  // Check secondary keywords only if strong match
  if (/\bganges\b|\blakshman jhula\b|\btapovan\b/.test(lower)) return 'rishikesh';
  if (/\bmussoorie\b|\bchar dukan\b/.test(lower)) return 'landour';
  if (/\bpink city\b|\bpanna meena\b|\bhawa mahal\b/.test(lower)) return 'jaipur';
  if (/\bparvati\b|\bchalal\b|\btosh\b/.test(lower)) return 'kasol';
  if (/\bom beach\b|\bkudle\b/.test(lower)) return 'gokarna';
  if (/\bpichola\b|\bambrai\b/.test(lower)) return 'udaipur';
  return null;
}

function extractInterests(text: string): ExperienceCategory[] {
  const lower = text.toLowerCase();
  const found = new Set<ExperienceCategory>();
  if (/trek|hike|trail|ridge|walk|sunrise|mountain/.test(lower)) found.add('trek');
  if (/food|cafe|chai|eat|street|thali|bakery|breakfast|lunch/.test(lower)) found.add('food');
  if (/adventure|raft|swing|bungee|adrenaline|cliff|rapid/.test(lower)) found.add('adventure');
  if (/culture|temple|ashram|stepwell|history|architecture|mural|fort/.test(lower)) found.add('culture');
  if (/calm|quiet|slow|relax|peace|lake|ghat|aarti|beach|chill/.test(lower)) found.add('calm');
  return Array.from(found);
}

function extractTransport(text: string): TransportMode | null {
  const lower = text.toLowerCase();
  if (/\bbus\b|\bvolvo\b|\bsleeper\b/.test(lower)) return 'bus';
  if (/\btrain\b|\brail\b|\bshatabdi\b/.test(lower)) return 'train';
  if (/\bcab\b|\bcar\b|\btaxi\b|\bdrive\b|\bertiga\b/.test(lower)) return 'cab';
  if (/\bflight\b|\bfly\b|\bplane\b|\bair\b/.test(lower)) return 'flight';
  return null;
}

function extractStay(text: string): StayStyle | null {
  const lower = text.toLowerCase();
  if (/\bhostel\b|\bdorm\b|\bbunk\b/.test(lower)) return 'hostel';
  if (/\bcamp\b|\btent\b|\briverside camp\b/.test(lower)) return 'camp';
  if (/\bguesthouse\b|\bhomestay\b|\bhotel\b|\bhaveli\b|\bcomfort\b/.test(lower)) return 'guesthouse';
  return null;
}

export function interpretMessage(raw: string, trip: TripState): ParsedIntentResult {
  const text = raw.trim();
  const lower = text.toLowerCase();

  // Undo request
  if (/^undo\b|\bgo back\b|\brevert\b/.test(lower)) {
    return {
      patch: {},
      shouldUndo: true,
      reply: 'Reverted your last change. Everything else stays exactly as you left it.',
    };
  }

  // Destination unknown flow
  if (
    /where should i go|suggest|recommend a place|don't know where|not sure where|free weekend|idea for/.test(
      lower
    ) &&
    !extractDestinationId(lower)
  ) {
    const budget = extractBudget(text) ?? 6000;
    const travellers = extractTravellers(text);
    const matches = DESTINATION_LIST.filter((d) => d.typicalWeekendBudget <= budget + 1600)
      .sort((a, b) => Math.abs(a.typicalWeekendBudget - budget) - Math.abs(b.typicalWeekendBudget - budget))
      .slice(0, 4);
    const candidateIds = matches.length ? matches.map((d) => d.id) : ['rishikesh', 'jaipur', 'landour'];
    return {
      patch: {
        phase: 'discovery',
        view: 'explore',
        destinationId: null,
        candidateDestinationIds: candidateIds,
        budgetPerPerson: budget,
        ...(travellers && travellers > 0 ? { travellers } : {}),
        days: 2,
      },
      reply: `With ${formatINR(budget)} and a free weekend from ${trip.origin}, ${matches
        .slice(0, 3)
        .map((m) => m.name)
        .join(', ')} fit best. I plotted them together so you can compare travel time, vibe, and estimated cost.`,
      awaitingConfirmation: true,
    };
  }

  // Navigation intents
  if (/\bshow journal\b|\bfinish\b|\bcomplete trip\b|\btravel document\b|\bpacking\b/.test(lower)) {
    return {
      patch: { phase: 'journal', view: 'journal', isComplete: true },
      reply: 'Your trip is now gathered into a living travel document with packing notes, timeline, and estimated budget. Ask anytime if you want to adjust a stop.',
    };
  }

  if (/\bshow itinerary\b|\bplan the days\b|\bbuild itinerary\b|\bday by day\b/.test(lower)) {
    return {
      patch: { phase: 'itinerary', view: 'itinerary' },
      reply: 'Everything from our conversation is now arranged into a day-by-day route alongside the map. Tap any stop to inspect or adjust it.',
    };
  }

  if (/\brelax day 2\b|\bslower day 2\b|\bless hectic\b/.test(lower) && trip.destinationId === 'rishikesh') {
    const kept = trip.selectedExperienceIds.filter((id) => id !== 'exp-bungee');
    if (!kept.includes('exp-cafe-dawn')) kept.push('exp-cafe-dawn');
    if (!kept.includes('exp-beatles')) kept.push('exp-beatles');
    return {
      patch: {
        selectedExperienceIds: kept,
        customItinerary: null,
        phase: 'itinerary',
        view: 'itinerary',
        lastChange: {
          summary: 'Slowed down Day 2',
          details: ['Kept quiet riverside breakfast & Beatles Ashram', 'Removed intense mid-day drop'],
          affectedIds: ['exp-cafe-dawn', 'exp-beatles'],
          timestamp: Date.now(),
        },
      },
      reply: 'I relaxed Day 2 by keeping the morning chai terrace and the quiet ashram walk while trimming high-adrenaline transit.',
      highlightChange: {
        summary: 'Slowed down Day 2',
        details: ['Added riverside chai morning', 'Removed mid-day valley jump'],
        affectedIds: ['exp-cafe-dawn', 'exp-beatles'],
        timestamp: Date.now(),
      },
    };
  }

  // Ask about a specific experience
  const currentDest = getDestination(trip);
  if (currentDest && /\btell me about\b|\bwhat is\b|\bwhy\b/.test(lower)) {
    const mentioned = currentDest.experiences.find((e) =>
      lower.includes(e.title.split(' ')[0].toLowerCase())
    );
    if (mentioned) {
      return {
        patch: {},
        reply: `${mentioned.title}: ${mentioned.rationale} Plan around ${mentioned.duration} at ${mentioned.bestTime} (${mentioned.costLabel}).`,
      };
    }
  }

  // Extract structured slots from natural speech
  const destId = extractDestinationId(text);
  const origin = extractOrigin(text);
  const budget = extractBudget(text);
  const travellersRaw = extractTravellers(text);
  const travellers = travellersRaw === -1 ? Math.min(16, trip.travellers + 1) : travellersRaw;
  const month = extractMonth(text);
  const interests = extractInterests(text);
  const transportMode = extractTransport(text);
  const stayStyle = extractStay(text);
  const wantsMoreActivities = /spend more on activit|more adventure|upgrade activit|better activit/.test(lower);
  const wantsRemoveRafting = /remove rafting|skip rafting|no rafting/.test(lower);
  const wantsBus = /\bby bus\b|\btake the bus\b|\bswitch to bus\b/.test(lower) || transportMode === 'bus';

  const patch: Partial<TripState> = {};
  const updates: string[] = [];
  const affectedIds: string[] = [];

  if (destId) {
    patch.destinationId = destId;
    patch.candidateDestinationIds = [destId];
    patch.title = `${DESTINATIONS[destId].name} getaway`;
    patch.days = DESTINATIONS[destId].defaultDays;
    patch.packingList = DESTINATIONS[destId].packingBase.map((p) => ({ ...p, checked: false }));
    patch.customItinerary = null;
    updates.push(DESTINATIONS[destId].name);
  }
  if (origin) {
    patch.origin = origin;
    updates.push(`from ${origin}`);
  }
  if (travellers) {
    patch.travellers = travellers;
    updates.push(`${travellers} ${travellers === 1 ? 'traveller' : 'travellers'}`);
  }
  if (month) {
    patch.month = month;
    updates.push(month);
  }
  if (budget) {
    patch.budgetPerPerson = budget;
    updates.push(`${formatINR(budget)} per person`);
  }
  if (interests.length > 0) {
    patch.interests = Array.from(new Set([...trip.interests, ...interests]));
    updates.push(interests.join(', '));
  }
  if (transportMode && (destId || trip.destinationId)) {
    const dest = DESTINATIONS[destId ?? trip.destinationId!];
    const hasMode = dest.transportOptions.some((t) => t.mode === transportMode);
    if (hasMode) {
      patch.transportMode = transportMode;
      affectedIds.push('transport');
    }
  }
  if (stayStyle && (destId || trip.destinationId)) {
    const dest = DESTINATIONS[destId ?? trip.destinationId!];
    const hasStay = dest.stayOptions.some((s) => s.style === stayStyle);
    if (hasStay) {
      patch.stayStyle = stayStyle;
      affectedIds.push('stay');
    }
  }

  const effectiveDestId = destId ?? trip.destinationId;
  const effectiveDest = effectiveDestId ? DESTINATIONS[effectiveDestId] : null;

  // Collaborative update: e.g. "Actually, let's travel by bus and spend more on activities."
  if (effectiveDest && (transportMode || stayStyle || wantsMoreActivities || wantsRemoveRafting)) {
    const prevTransport = effectiveDest.transportOptions.find((t) => t.mode === trip.transportMode);
    const nextTransport = transportMode
      ? effectiveDest.transportOptions.find((t) => t.mode === transportMode) ?? prevTransport
      : prevTransport;

    let nextSelected = [...trip.selectedExperienceIds];
    const changeDetails: string[] = [];

    if (transportMode && nextTransport && nextTransport.mode !== trip.transportMode) {
      const diff = (prevTransport?.costPerPersonRoundTrip ?? 0) - nextTransport.costPerPersonRoundTrip;
      changeDetails.push(
        diff > 0
          ? `${nextTransport.label} saves ${formatINR(diff)}/person`
          : `Switched to ${nextTransport.label}`
      );
      affectedIds.push('transport');
    }

    if (stayStyle && stayStyle !== trip.stayStyle) {
      const st = effectiveDest.stayOptions.find((s) => s.style === stayStyle);
      if (st) changeDetails.push(`Stay updated to ${st.name}`);
      affectedIds.push('stay');
    }

    if (wantsMoreActivities) {
      if (effectiveDest.id === 'rishikesh') {
        const upgrades = ['exp-rafting', 'exp-kunjapuri'];
        for (const id of upgrades) {
          if (!nextSelected.includes(id)) {
            nextSelected.push(id);
            affectedIds.push(id);
          }
        }
        changeDetails.push('Added Kunjapuri Sunrise Trek alongside 16 km Rafting');
      } else {
        const extra = effectiveDest.experiences.find((e) => !nextSelected.includes(e.id));
        if (extra) {
          nextSelected.push(extra.id);
          affectedIds.push(extra.id);
          changeDetails.push(`Added ${extra.title}`);
        }
      }
      patch.selectedExperienceIds = nextSelected;
      patch.customItinerary = null;
    }

    if (wantsRemoveRafting) {
      nextSelected = nextSelected.filter((id) => id !== 'exp-rafting');
      patch.selectedExperienceIds = nextSelected;
      patch.customItinerary = null;
      changeDetails.push('Removed Shivpuri rafting');
      affectedIds.push('exp-rafting');
    }

    if (effectiveDest.id === 'rishikesh' && nextSelected.length === 0) {
      nextSelected = ['exp-kunjapuri', 'exp-rafting', 'exp-food-walk', 'exp-aarti'];
      patch.selectedExperienceIds = nextSelected;
    }

    const previewTrip: TripState = { ...trip, ...patch };
    const nextBudget = computeBudget(previewTrip);

    const summary =
      wantsBus && wantsMoreActivities
        ? 'Switched to overnight bus & upgraded activities'
        : changeDetails[0] ?? 'Updated trip preferences';

    const highlight: ChangeHighlight = {
      summary,
      details: changeDetails,
      affectedIds,
      timestamp: Date.now(),
    };
    patch.lastChange = highlight;

    if (trip.phase === 'arrival' || trip.phase === 'conversation' || trip.phase === 'details') {
      patch.phase = 'decision';
      patch.view = 'explore';
    }

    if (nextBudget.isOverBudget) {
      return {
        patch,
        highlightChange: highlight,
        awaitingConfirmation: true,
        reply: `${summary}. That brings the estimate to ${formatINR(nextBudget.totalPerPerson)}/person, which is ${formatINR(
          nextBudget.totalPerPerson - previewTrip.budgetPerPerson
        )} above your target. I kept your earlier picks intact and laid out trade-offs right beside the budget.`,
      };
    }

    return {
      patch,
      highlightChange: highlight,
      reply: `${summary}. Your revised estimate is ${formatINR(nextBudget.totalPerPerson)} per person (${formatINR(
        nextBudget.groupTotal
      )} for ${previewTrip.travellers}). Everything unrelated stayed unchanged, and you can undo anytime.`,
    };
  }

  // Interests provided → State 04 Discovery + trigger progressive research
  if (effectiveDest && interests.length > 0) {
    const basePicks =
      effectiveDest.id === 'rishikesh'
        ? ['exp-neergarh', 'exp-food-walk', 'exp-rafting', 'exp-aarti']
        : Array.from(
            new Set([
              ...effectiveDest.experiences
                .filter((e) => interests.includes(e.category))
                .map((e) => e.id),
              ...effectiveDest.experiences.slice(0, 2).map((e) => e.id),
            ])
          );

    patch.selectedExperienceIds = basePicks;
    patch.phase = 'discovery';
    patch.view = 'explore';

    return {
      patch,
      triggerResearch: true,
      shouldFocusDestination: true,
      reply: `Great match for ${effectiveDest.name}. I surfaced ${interests
        .map((i) => (i === 'trek' ? 'trekking ridges' : i === 'food' ? 'local food walks' : i === 'adventure' ? 'river adventure' : i))
        .join(', ')} on the map and started checking transit from ${patch.origin ?? trip.origin}, stays, and ${
        patch.month ?? trip.month
      } conditions.`,
    };
  }

  // Initial trip details provided (State 03)
  if (effectiveDest && (origin || travellers || month || budget)) {
    const hasCore = Boolean((travellers || trip.travellers) && (budget || trip.budgetPerPerson) && (month || trip.month));
    patch.phase = hasCore ? 'details' : 'details';
    patch.view = 'explore';
    if (effectiveDest.experiences.length > 0 && trip.selectedExperienceIds.length === 0) {
      patch.selectedExperienceIds = effectiveDest.experiences.slice(0, 3).map((e) => e.id);
    }
    patch.title = `${effectiveDest.name} · ${month ?? trip.month}`;

    return {
      patch,
      shouldFocusDestination: true,
      reply: `Got it: ${patch.origin ?? trip.origin} to ${effectiveDest.name}, ${
        patch.travellers ?? trip.travellers
      } ${(patch.travellers ?? trip.travellers) === 1 ? 'person' : 'friends'}, ${
        patch.month ?? trip.month
      }, around ${formatINR(patch.budgetPerPerson ?? trip.budgetPerPerson)} each. What kind of pace excites you most — trekking, local food, adventure, or quieter corners?`,
    };
  }

  // Destination recognized (State 02)
  if (destId) {
    const dest = DESTINATIONS[destId];
    patch.phase = 'conversation';
    patch.view = 'explore';
    patch.selectedExperienceIds = dest.experiences.slice(0, 3).map((e) => e.id);
    return {
      patch,
      shouldFocusDestination: true,
      reply: `${dest.name} is wonderful. Who is travelling with you, from which city, when are you thinking, and what budget feels comfortable per person?`,
    };
  }

  // Fallback warm natural response
  return {
    patch: {},
    reply: effectiveDest
      ? `Noted for ${effectiveDest.name}. Tell me your dates, group size, budget per person, or any change like "let's travel by bus" and I will adapt the plan live.`
      : 'Tell me a place you have in mind, a budget for a free weekend, or drop a photo or link you saved.',
  };
}

export function matchInspiration(input: {
  sourceType: 'image' | 'link';
  label: string;
  rawInput?: string;
}): { destinationId: string; confidenceNote: string } {
  const combined = `${input.label} ${input.rawInput ?? ''}`.toLowerCase();

  for (const dest of DESTINATION_LIST) {
    if (dest.keywords.some((kw) => combined.includes(kw)) || combined.includes(dest.id)) {
      return {
        destinationId: dest.id,
        confidenceNote: `Matched visual and place cues (${dest.visualCue.toLowerCase()}).`,
      };
    }
  }

  if (input.sourceType === 'image') {
    return {
      destinationId: 'gokarna',
      confidenceNote: 'Sample visual match: coastal cliff ridge & calm crescent shoreline resemble Gokarna, Karnataka.',
    };
  }

  return {
    destinationId: 'rishikesh',
    confidenceNote: 'Sample link match: mapped to Rishikesh foothills. Switch destination anytime if you meant elsewhere.',
  };
}
