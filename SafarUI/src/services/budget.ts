import { DESTINATIONS } from '../data/destinations';
import type {
  BudgetBreakdown,
  BudgetConflict,
  DestinationProfile,
  ItineraryStop,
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

export function getSelectedTransport(trip: TripState, dest: DestinationProfile): TransportOption {
  return (
    dest.transportOptions.find((t) => t.mode === trip.transportMode) ??
    dest.transportOptions[0]
  );
}

export function getSelectedStay(trip: TripState, dest: DestinationProfile): StayOption {
  return (
    dest.stayOptions.find((s) => s.style === trip.stayStyle) ??
    dest.stayOptions[0]
  );
}

export function getNights(trip: TripState, transport: TransportOption): number {
  const baseNights = Math.max(0, trip.days - 1);
  // Overnight buses save one night stay on short trips when days >= 3
  if (transport.mode === 'bus' && trip.days >= 3 && transport.departure >= '20:00') {
    return Math.max(1, baseNights - 1);
  }
  return baseNights;
}

export function computeBudget(
  trip: TripState,
  catalog: Record<string, DestinationProfile> = DESTINATIONS
): BudgetBreakdown {
  const dest = getDestination(trip, catalog);
  if (!dest) {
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

  const transport = getSelectedTransport(trip, dest);
  const stay = getSelectedStay(trip, dest);
  const nights = getNights(trip, transport);

  const transportPerPerson = transport.costPerPersonRoundTrip;
  const stayPerPerson = stay.costPerPersonPerNight * nights;

  const selectedExps = dest.experiences.filter((e) =>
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

  const cheaperTransport = [...dest.transportOptions]
    .filter((t) => t.costPerPersonRoundTrip < currentTransport.costPerPersonRoundTrip)
    .sort((a, b) => a.costPerPersonRoundTrip - b.costPerPersonRoundTrip)[0];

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

  const cheaperStay = [...dest.stayOptions]
    .filter((s) => s.costPerPersonPerNight < currentStay.costPerPersonPerNight)
    .sort((a, b) => a.costPerPersonPerNight - b.costPerPersonPerNight)[0];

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
    label: `Raise target to ₹${Math.ceil(breakdown.totalPerPerson / 100) * 100}/person`,
    detail: `Keep current transport, stay, and activities unchanged`,
    savingsPerPerson: 0,
    patch: { budgetPerPerson: Math.ceil(breakdown.totalPerPerson / 100) * 100 },
  });

  return {
    totalEstimatedPerPerson: breakdown.totalPerPerson,
    targetPerPerson: trip.budgetPerPerson,
    shortfallPerPerson: shortfall,
    reason: `Current estimated plan sits ₹${shortfall.toLocaleString('en-IN')} per person above your ₹${trip.budgetPerPerson.toLocaleString('en-IN')} target (₹${(shortfall * trip.travellers).toLocaleString('en-IN')} over total for ${trip.travellers}).`,
    alternatives: alternatives.filter(a => a.savingsPerPerson > 0 || a.patch.budgetPerPerson).slice(0, 3),
  };
}

export function buildItinerary(
  trip: TripState,
  catalog: Record<string, DestinationProfile> = DESTINATIONS
): ItineraryStop[] {
  if (trip.customItinerary && trip.customItinerary.length > 0) {
    return trip.customItinerary;
  }

  const dest = getDestination(trip, catalog);
  if (!dest) return [];

  const transport = getSelectedTransport(trip, dest);
  const stay = getSelectedStay(trip, dest);
  const selectedExps = dest.experiences.filter((e) =>
    trip.selectedExperienceIds.includes(e.id)
  );
  const changedSet = new Set(trip.lastChange?.affectedIds ?? []);

  const stops: ItineraryStop[] = [];

  stops.push({
    id: `stop-dep-${transport.id}`,
    day: 1,
    time: transport.departure,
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

  stops.push({
    id: `stop-stay-${stay.id}`,
    day: 1,
    time: transport.arrival,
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

  const returnDay = trip.days;
  stops.push({
    id: `stop-ret-${transport.id}`,
    day: returnDay,
    time: transport.mode === 'bus' ? '21:30' : '18:00',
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

  return stops.sort((a, b) => {
    if (a.day !== b.day) return a.day - b.day;
    return a.time.localeCompare(b.time);
  });
}

export function formatINR(amount: number): string {
  return `₹${Math.round(amount).toLocaleString('en-IN')}`;
}
