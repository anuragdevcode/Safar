import places from '../../../SafarBackend/data/places.json';
import type { DestinationProfile, LatLng, TripState } from '../types/trip';

export const DELHI_COORDS: LatLng = { lat: 28.6692, lng: 77.2295 };

export const DESTINATIONS = places as Record<string, DestinationProfile>;

export const DESTINATION_LIST = Object.values(DESTINATIONS);

export function createSavedUdaipurTrip(): TripState {
  const dest = DESTINATIONS.udaipur;
  return {
    id: 'trip-udaipur-saved',
    title: 'Weekend in Udaipur',
    phase: 'journal',
    view: 'journal',
    origin: 'Delhi',
    destinationId: 'udaipur',
    candidateDestinationIds: ['udaipur'],
    travellers: 2,
    month: 'February',
    days: 2,
    dateFlexibility: 'Flexible ±2 days',
    budgetPerPerson: 7500,
    interests: ['culture', 'food', 'calm'],
    comfortLevel: 'Balanced',
    transportMode: 'train',
    stayStyle: 'guesthouse',
    dietary: 'Vegetarian',
    accessibility: 'No special constraints',
    selectedExperienceIds: ['udp-ambrai', 'udp-bahn'],
    dismissedExperienceIds: [],
    savedExperienceIds: ['udp-ambrai'],
    compareExperienceIds: [],
    customItinerary: null,
    packingList: dest.packingBase.map((p, idx) => ({ ...p, checked: idx === 0 })),
    researchSteps: [
      { id: 'r1', label: 'Transit from Delhi', detail: 'Overnight Mewar Express checked', status: 'done' },
      { id: 'r2', label: 'Lakeside stays', detail: 'Lal Ghat Lime House matched', status: 'done' },
      { id: 'r3', label: 'February weather', detail: '11°C to 26°C clear skies', status: 'done' },
      { id: 'r4', label: 'Budget estimate', detail: 'Within ₹7,500 target per person', status: 'done' },
    ],
    conversation: [
      {
        id: 'u-saved-1',
        role: 'user',
        text: 'A calm weekend by the lakes in Udaipur for two in February.',
        timestamp: 'Saved',
        source: 'voice',
      },
      {
        id: 's-saved-1',
        role: 'safar',
        text: 'I paired the overnight Mewar Express with a quiet Lal Ghat haveli and early walks before the crowds.',
        timestamp: 'Saved',
      },
    ],
    lastChange: null,
    pendingInspiration: null,
    updatedAt: 'Saved yesterday',
    isComplete: true,
  };
}

export function createBlankTrip(): TripState {
  return {
    id: `trip-${Date.now()}`,
    title: 'Untitled journey',
    phase: 'arrival',
    view: 'explore',
    origin: 'Delhi',
    destinationId: null,
    candidateDestinationIds: [],
    travellers: 2,
    month: 'February',
    days: 2,
    dateFlexibility: 'Flexible ±2 days',
    budgetPerPerson: 5000,
    interests: [],
    comfortLevel: 'Balanced',
    transportMode: 'train',
    stayStyle: 'hostel',
    dietary: 'No restriction',
    accessibility: 'Standard access',
    selectedExperienceIds: [],
    dismissedExperienceIds: [],
    savedExperienceIds: [],
    compareExperienceIds: [],
    customItinerary: null,
    packingList: [],
    researchSteps: [],
    conversation: [],
    lastChange: null,
    pendingInspiration: null,
    updatedAt: 'Just now',
  };
}
