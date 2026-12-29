import { DESTINATIONS } from '../data/destinations';
import type {
  BudgetBreakdown,
  BudgetConflict,
  DestinationProfile,
  ExperienceItem,
  ItineraryStop,
  Provenance,
  ProvenanceStatus,
  StayOption,
  TransportOption,
  TripState,
} from '../types/trip';

export function getDestination(
  trip: TripState,
  catalog: Record<string, DestinationProfile> = DESTINATIONS
): DestinationProfile | null {
  if (!trip.destinationId) return null;
  return catalog[trip.destinationId] ?? DESTINATIONS[trip.destinationId] ?? null;
}

export function getSelectedTransport(
  trip: TripState,
  dest: DestinationProfile
): TransportOption | null {
  const options = dest.transportOptions ?? [];
  if (options.length === 0) return null;
  return (
    options.find((t) => t.mode === trip.transportMode && t.available !== false) ??
    options.find((t) => t.available !== false) ??
    options.find((t) => t.mode === trip.transportMode) ??
    options[0]
  );
}

export function getSelectedStay(
  trip: TripState,
  dest: DestinationProfile
): StayOption | null {
  const options = dest.stayOptions ?? [];
  if (options.length === 0) return null;
  return options.find((s) => s.style === trip.stayStyle) ?? options[0];
}

export function isOvernightTransit(transport: TransportOption | null): boolean {
  if (!transport || transport.available === false || transport.mode !== 'bus') return false;
  const dep = transport.departure ?? '';
  const arr = transport.arrival ?? '';
  if (!/^\d{2}:\d{2}$/.test(dep) || !/^\d{2}:\d{2}$/.test(arr)) return false;
  const durRaw = (transport.duration ?? '').toLowerCase();
  let durSum = 0;
  for (const m of durRaw.matchAll(/(\d+(?:\.\d+)?)\s*([hm])/g)) {
    durSum += Number(m[1]) * (m[2] === 'h' ? 60 : 1);
  }
  const durMin = Math.round(durSum);
  const earlyLongOvernight = dep >= '18:00' && durMin >= 8 * 60;
  return arr < dep && (dep >= '20:00' || earlyLongOvernight);
}

export function getNights(trip: TripState, transport: TransportOption | null): number {
  const baseNights = Math.max(0, trip.days - 1);
  // Overnight buses save one night stay on short trips when departure runs past midnight
  if (trip.days >= 3 && isOvernightTransit(transport)) {
    return Math.max(1, baseNights - 1);
  }
  return baseNights;
}

function emptyBudget(trip: TripState): BudgetBreakdown {
  return {
    transportPerPerson: 0,
    stayPerPerson: 0,
    activitiesPerPerson: 0,
    foodEstimatePerPerson: 0,
    bufferPerPerson: 0,
    totalPerPerson: 0,
    groupTotal: 0,
    deltaFromTarget: trip.budgetPerPerson,
    isOverBudget: false,
  };
}

export function computeBudget(
  trip: TripState,
  catalog: Record<string, DestinationProfile> = DESTINATIONS
): BudgetBreakdown {
  const dest = getDestination(trip, catalog);
  if (!dest) return emptyBudget(trip);

  const transport = getSelectedTransport(trip, dest);
  const stay = getSelectedStay(trip, dest);
  const nights = getNights(trip, transport);

  const transportPerPerson = transport && transport.available !== false
    ? transport.costPerPersonRoundTrip
    : 0;
  const stayPerPerson = stay ? stay.costPerPersonPerNight * nights : 0;

  const selectedExps = (dest.experiences ?? []).filter((e) =>
    trip.selectedExperienceIds.includes(e.id)
  );
  const activitiesPerPerson = selectedExps.reduce((sum, e) => sum + e.costPerPerson, 0);

  // Exclude double-counted food walks from base daily meal allowance slightly
  const hasFoodWalk = selectedExps.some((e) => e.category === 'food');
  const dailyFoodBase = dest.dailyMeals ?? (hasFoodWalk ? 240 : 380);
  const foodEstimatePerPerson = Math.max(350, dailyFoodBase * trip.days);

  const subTotal = transportPerPerson + stayPerPerson + activitiesPerPerson + foodEstimatePerPerson;
  const bufferPerPerson = Math.round((subTotal * 0.04) / 50) * 50;
  const totalPerPerson = subTotal + bufferPerPerson;
  const groupTotal = totalPerPerson * trip.travellers;
  const deltaFromTarget = trip.budgetPerPerson - totalPerPerson;

  return {
    transportPerPerson,
    stayPerPerson,
    activitiesPerPerson,
    foodEstimatePerPerson,
    bufferPerPerson,
    totalPerPerson,
    groupTotal,
    deltaFromTarget,
    isOverBudget: totalPerPerson > trip.budgetPerPerson,
  };
}

const PROVENANCE_RANK: Record<ProvenanceStatus, number> = {
  unavailable: 0,
  estimate: 1,
  sandbox: 2,
  open: 3,
  live: 4,
};

export function inferProvenanceStatus(item: {
  provenance?: Provenance;
  confidence?: string;
  available?: boolean;
}): ProvenanceStatus {
  if (item.available === false) return 'unavailable';
  if (item.provenance) {
    if (item.provenance.isSandbox && item.provenance.status === 'live') return 'sandbox';
    return item.provenance.status;
  }
  if (item.confidence === 'verified') return 'live';
  return 'estimate';
}

export function summarizeTripProvenance(
  trip: TripState,
  catalog: Record<string, DestinationProfile> = DESTINATIONS
): Provenance | undefined {
  const dest = getDestination(trip, catalog);
  if (!dest) return undefined;
  const transport = getSelectedTransport(trip, dest);
  const stay = getSelectedStay(trip, dest);
  const items = [transport, stay].filter(Boolean) as (TransportOption | StayOption)[];
  if (items.length === 0) return undefined;

  const statuses = items.map(inferProvenanceStatus);
  const worst = statuses.reduce((acc, s) =>
    PROVENANCE_RANK[s] < PROVENANCE_RANK[acc] ? s : acc
  );
  const isSandbox = items.some((i) => i.provenance?.isSandbox || i.provenance?.status === 'sandbox');
  const providers = Array.from(
    new Set(
      items
        .map((i) => i.provenance?.provider ?? i.source)
        .filter((v): v is string => Boolean(v))
    )
  );
  const retrievedAt = items
    .map((i) => i.provenance?.retrievedAt ?? i.retrievedAt)
    .filter((v): v is string => Boolean(v))
    .sort()
    .at(-1) ?? new Date().toISOString();

  return {
    status: isSandbox && worst === 'live' ? 'sandbox' : worst,
    provider: providers.length > 0 ? providers.join(' · ') : 'Safar estimates',
    source:
      worst === 'live' && !isSandbox
        ? 'Live provider quotes'
        : isSandbox
          ? 'Sandbox test data — verify live fares before booking'
          : worst === 'open'
            ? 'Open-data sources with indicative rates'
            : 'Estimated planning ranges — verify before booking',
    isSandbox,
    retrievedAt,
  };
}

export function detectBudgetConflict(
  trip: TripState,
  catalog: Record<string, DestinationProfile> = DESTINATIONS
): BudgetConflict | null {
  const dest = getDestination(trip, catalog);
  if (!dest) return null;
  const breakdown = computeBudget(trip, catalog);
  if (!breakdown.isOverBudget) return null;

  const shortfall = breakdown.totalPerPerson - trip.budgetPerPerson;
  const currentTransport = getSelectedTransport(trip, dest);
  const currentStay = getSelectedStay(trip, dest);

  const alternatives: BudgetConflict['alternatives'] = [];

  const cheaperTransport = currentTransport
    ? [...(dest.transportOptions ?? [])]
        .filter(
          (t) =>
            t.available !== false &&
            t.costPerPersonRoundTrip < currentTransport.costPerPersonRoundTrip
        )
        .sort((a, b) => a.costPerPersonRoundTrip - b.costPerPersonRoundTrip)[0]
    : undefined;

  if (cheaperTransport) {
    const save = breakdown.totalPerPerson - computeBudget({ ...trip, transportMode: cheaperTransport.mode }, catalog).totalPerPerson;
    alternatives.push({
      id: `alt-transport-${cheaperTransport.mode}`,
      label: `Switch to ${cheaperTransport.label}`,
      detail: `${cheaperTransport.duration} journey, keeps all activities intact`,
      savingsPerPerson: save,
      patch: { transportMode: cheaperTransport.mode },
    });
  }

  const cheaperStay = currentStay
    ? [...(dest.stayOptions ?? [])]
        .filter((s) => s.costPerPersonPerNight < currentStay.costPerPersonPerNight)
        .sort((a, b) => a.costPerPersonPerNight - b.costPerPersonPerNight)[0]
    : undefined;

  if (cheaperStay) {
    const save = breakdown.totalPerPerson - computeBudget({ ...trip, stayStyle: cheaperStay.style }, catalog).totalPerPerson;
    alternatives.push({
      id: `alt-stay-${cheaperStay.style}`,
      label: `Stay at ${cheaperStay.name}`,
      detail: `${cheaperStay.area} · ${cheaperStay.comfort.toLowerCase()} comfort`,
      savingsPerPerson: save,
      patch: { stayStyle: cheaperStay.style },
    });
  }

  const priciestExp = dest.experiences
    .filter((e) => trip.selectedExperienceIds.includes(e.id) && e.costPerPerson > 300)
    .sort((a, b) => b.costPerPerson - a.costPerPerson)[0];

  if (priciestExp) {
    alternatives.push({
      id: `alt-exp-${priciestExp.id}`,
      label: `Drop ${priciestExp.title}`,
      detail: 'Leave the time open for an independent walk',
      savingsPerPerson: breakdown.totalPerPerson - computeBudget({
        ...trip, selectedExperienceIds: trip.selectedExperienceIds.filter(id => id !== priciestExp.id),
      }, catalog).totalPerPerson,
      patch: { removeExpId: priciestExp.id },
    });
  }

  alternatives.push({
    id: 'alt-bump-budget',
    label: `Raise target to ${formatINR(Math.ceil(breakdown.totalPerPerson / 100) * 100)}/person`,
    detail: `Keep current transport, stay, and activities unchanged`,
    savingsPerPerson: 0,
    patch: { budgetPerPerson: Math.ceil(breakdown.totalPerPerson / 100) * 100 },
  });

  return {
    totalEstimatedPerPerson: breakdown.totalPerPerson,
    targetPerPerson: trip.budgetPerPerson,
    shortfallPerPerson: shortfall,
    reason: `Current estimated plan sits ${formatINR(shortfall)} per person above your ${formatINR(trip.budgetPerPerson)} target (${formatINR(shortfall * trip.travellers)} over total for ${trip.travellers}).`,
    alternatives: alternatives.filter(a => a.savingsPerPerson > 0 || a.patch.budgetPerPerson).slice(0, 3),
  };
}

export function buildItinerary(
  trip: TripState,
  catalog: Record<string, DestinationProfile> = DESTINATIONS,
  overrideExperiences?: ExperienceItem[]
): ItineraryStop[] {
  if (trip.customItinerary && trip.customItinerary.length > 0) {
    return trip.customItinerary;
  }

  const dest = getDestination(trip, catalog);
  if (!dest) return [];

  const transport = getSelectedTransport(trip, dest);
  const stay = getSelectedStay(trip, dest);
  const expPool =
    overrideExperiences && overrideExperiences.length > 0
      ? overrideExperiences
      : dest.experiences ?? [];
  const selectedExps = expPool.filter((e) =>
    trip.selectedExperienceIds.includes(e.id)
  );
  const changedSet = new Set(trip.lastChange?.affectedIds ?? []);

  const stops: ItineraryStop[] = [];

  if (transport) {
    stops.push({
      id: `stop-dep-${transport.id}`,
      day: 1,
      time: /^\d{2}:\d{2}$/.test(transport.departure) ? transport.departure : '08:00',
      title: `${transport.originHub} → ${transport.destinationHub}`,
      area: transport.label,
      note: transport.pros,
      duration: transport.duration,
      costPerPerson: transport.oneWayCost,
      category: 'transit',
      coords: transport.routePoints[0] ?? dest.coords,
      confidence: transport.confidence,
      changedTag: changedSet.has('transport') ? 'Updated' : undefined,
    });
  }

  if (stay) {
    stops.push({
      id: `stop-stay-${stay.id}`,
      day: 1,
      time: transport && /^\d{2}:\d{2}$/.test(transport.arrival) ? transport.arrival : '14:00',
      title: `Arrive & drop bags at ${stay.name}`,
      area: stay.area,
      note: stay.summary,
      duration: '45m',
      costPerPerson: stay.costPerPersonPerNight * getNights(trip, transport),
      category: 'stay',
      coords: stay.coords,
      confidence: stay.confidence,
      changedTag: changedSet.has('stay') ? 'Updated' : undefined,
    });
  }

  const sortedExps = [...selectedExps].sort((a, b) => {
    if (a.dayHint !== b.dayHint) return a.dayHint - b.dayHint;
    return a.slotHint.localeCompare(b.slotHint);
  });

  for (const exp of sortedExps) {
    stops.push({
      id: `stop-${exp.id}`,
      day: Math.min(exp.dayHint, Math.max(1, trip.days)),
      time: exp.slotHint,
      title: exp.title,
      area: exp.tags[0] ?? dest.region,
      note: exp.summary,
      duration: exp.duration,
      costPerPerson: exp.costPerPerson,
      category: exp.category,
      experienceId: exp.id,
      coords: exp.coords,
      confidence: exp.confidence,
      changedTag: changedSet.has(exp.id) ? 'Upgraded' : undefined,
    });
  }

  if (transport) {
    const returnDay = trip.days;
    const returnTime =
      transport.mode === 'bus' ? '21:30' : transport.mode === 'flight' ? '17:00' : '18:00';
    stops.push({
      id: `stop-ret-${transport.id}`,
      day: returnDay,
      time: returnTime,
      title: `Return to ${trip.origin}`,
      area: transport.destinationHub,
      note: `${transport.label} · allow 30m buffer for boarding.`,
      duration: transport.duration,
      costPerPerson: transport.oneWayCost,
      category: 'transit',
      coords: dest.coords,
      confidence: transport.confidence,
      changedTag: changedSet.has('transport') ? 'Updated' : undefined,
    });
  }

  return stops.sort((a, b) => {
    if (a.day !== b.day) return a.day - b.day;
    return a.time.localeCompare(b.time);
  });
}

const INR_FORMATTER = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 });

export function formatINR(amount: number): string {
  const safe = Number.isFinite(amount) ? Math.round(amount) : 0;
  const formatted = INR_FORMATTER.format(Math.abs(safe));
  return safe < 0 ? `-₹${formatted}` : `₹${formatted}`;
}
