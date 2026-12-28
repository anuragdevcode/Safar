export type JourneyPhase =
  | 'arrival'
  | 'conversation'
  | 'details'
  | 'discovery'
  | 'research'
  | 'decision'
  | 'itinerary'
  | 'journal';

export type WorkspaceView = 'explore' | 'map' | 'itinerary' | 'tickets' | 'stays' | 'journal';

import type { LanguageCode } from '../constants/languages';

export type CompanionState =
  | 'idle'
  | 'listening'
  | 'understanding'
  | 'researching'
  | 'speaking'
  | 'interrupted'
  | 'awaiting_confirmation'
  | 'error_recovery';

export type DataConfidence = 'estimated' | 'sample' | 'verified';

export type ProvenanceStatus = 'live' | 'sandbox' | 'open' | 'estimate' | 'unavailable';

export interface Provenance {
  status: ProvenanceStatus;
  provider: string;
  source: string;
  isSandbox: boolean;
  retrievedAt: string;
  currencyOriginal?: string;
  priceOriginal?: number;
  fxRate?: number;
  disclaimer?: string;
}

export interface CapabilityPricingSummary {
  status: ProvenanceStatus;
  provider: string;
  isSandbox?: boolean;
  retrievedAt?: string;
  configured?: boolean;
  disclaimer?: string;
}

export type ExperienceCategory = 'trek' | 'food' | 'adventure' | 'culture' | 'calm';

export type TransportMode = 'bus' | 'train' | 'cab' | 'flight';

export type StayStyle = 'hostel' | 'guesthouse' | 'camp';

export interface LatLng {
  lat: number;
  lng: number;
}

export interface ExperienceItem {
  id: string;
  destinationId: string;
  title: string;
  category: ExperienceCategory;
  summary: string;
  rationale: string;
  duration: string;
  costPerPerson: number;
  costLabel: string;
  confidence: DataConfidence;
  effort: 'Easy' | 'Moderate' | 'Active';
  bestTime: string;
  coords: LatLng;
  image: string;
  tags: string[];
  dayHint: number;
  slotHint: string;
  upgraded?: boolean;
  optionalNote?: string;
  source?: string;
  retrievedAt?: string;
  rating?: number;
  address?: string;
  openingHours?: string;
  bookingUrl?: string;
  provenance?: Provenance;
}

export interface TransportOption {
  id: string;
  mode: TransportMode;
  label: string;
  operatorNote: string;
  departure: string;
  arrival: string;
  duration: string;
  costPerPersonRoundTrip: number;
  oneWayCost: number;
  confidence: DataConfidence;
  pros: string;
  routePoints: LatLng[];
  originHub: string;
  destinationHub: string;
  source?: string;
  retrievedAt?: string;
  bookingUrl?: string;
  carrier?: string;
  serviceNumber?: string;
  stops?: number;
  available?: boolean;
  unavailableReason?: string;
  provenance?: Provenance;
}

export interface StayOption {
  id: string;
  style: StayStyle;
  name: string;
  area: string;
  summary: string;
  costPerPersonPerNight: number;
  confidence: DataConfidence;
  coords: LatLng;
  image: string;
  amenities: string[];
  comfort: 'Budget' | 'Balanced' | 'Quiet';
  source?: string;
  retrievedAt?: string;
  bookingUrl?: string;
  rating?: number;
  reviewCount?: number;
  roomType?: string;
  provenance?: Provenance;
}

export interface ItineraryStop {
  id: string;
  day: number;
  time: string;
  title: string;
  area: string;
  note: string;
  duration: string;
  costPerPerson: number;
  category: ExperienceCategory | 'transit' | 'stay';
  experienceId?: string;
  coords: LatLng;
  confidence: DataConfidence;
  changedTag?: string;
}

export interface PackingItem {
  id: string;
  label: string;
  group: 'Clothing' | 'Gear' | 'Documents' | 'Essentials';
  checked: boolean;
  reason?: string;
}

export interface WeatherProfile {
  monthLabel: string;
  tempLow: number;
  tempHigh: number;
  summary: string;
  crowdNote: string;
  confidence: DataConfidence;
  source?: string;
  retrievedAt?: string;
  provenance?: Provenance;
}

export interface RouteGuidance {
  summary?: string;
  railNote?: string;
  airNote?: string;
  roadNote?: string;
}

export interface DestinationProfile {
  id: string;
  name: string;
  region: string;
  country: string;
  countryCode?: string;
  coords: LatLng;
  coordLabel: string;
  tagline: string;
  heroImage: string;
  galleryImages: string[];
  idealFor: string[];
  distanceFromDelhiKm: number;
  distanceFromOriginKm?: number;
  dailyMeals?: number;
  typicalWeekendBudget: number;
  defaultDays: number;
  bestMonths: string[];
  weather: Record<string, WeatherProfile>;
  localFoodNote: string;
  dietaryNote: string;
  accessibilityNote: string;
  transportOptions: TransportOption[];
  stayOptions: StayOption[];
  experiences: ExperienceItem[];
  packingBase: Omit<PackingItem, 'checked'>[];
  keywords: string[];
  visualCue: string;
  timezone?: string;
  isDynamic?: boolean;
  sources?: Record<string, string | null | undefined>;
  pricingSummary?: Record<string, CapabilityPricingSummary>;
  pricingExpiresAt?: string;
  photoAttribution?: string;
  routeGuidance?: RouteGuidance;
  travelNotes?: string[];
  planningNotes?: string[];
  preferredTransportMode?: TransportMode;
  preferredStayStyle?: StayStyle;
}

export interface ResearchStep {
  id: string;
  label: string;
  detail: string;
  status: 'pending' | 'active' | 'done' | 'interrupted';
  source?: string;
  retrievedAt?: string;
}

export interface ConversationTurn {
  id: string;
  role: 'user' | 'safar';
  text: string;
  timestamp: string;
  source?: 'voice' | 'text' | 'action' | 'image';
  imagePreview?: string;
  linkUrl?: string;
  meta?: string;
}

export interface ChangeHighlight {
  summary: string;
  details: string[];
  affectedIds: string[];
  timestamp: number;
}

export interface BudgetConflict {
  totalEstimatedPerPerson: number;
  targetPerPerson: number;
  shortfallPerPerson: number;
  reason: string;
  alternatives: {
    id: string;
    label: string;
    detail: string;
    savingsPerPerson: number;
    patch: Partial<{
      transportMode: TransportMode;
      stayStyle: StayStyle;
      budgetPerPerson: number;
      removeExpId: string;
    }>;
  }[];
}

export interface TripState {
  id: string;
  title: string;
  phase: JourneyPhase;
  view: WorkspaceView;
  origin: string;
  destinationId: string | null;
  candidateDestinationIds: string[];
  travellers: number;
  month: string;
  startDate?: string | null;
  days: number;
  dateFlexibility: 'Fixed dates' | 'Flexible ±2 days' | 'Any weekend';
  budgetPerPerson: number;
  interests: ExperienceCategory[];
  comfortLevel: 'Backpacker' | 'Balanced' | 'Comfort';
  transportMode: TransportMode;
  stayStyle: StayStyle;
  dietary: string;
  accessibility: string;
  selectedExperienceIds: string[];
  dismissedExperienceIds: string[];
  savedExperienceIds: string[];
  compareExperienceIds: string[];
  customItinerary: ItineraryStop[] | null;
  packingList: PackingItem[];
  researchSteps: ResearchStep[];
  conversation: ConversationTurn[];
  lastChange: ChangeHighlight | null;
  pendingInspiration: {
    sourceType: 'image' | 'link';
    label: string;
    previewUrl?: string;
    rawInput?: string;
    matchedDestinationId: string;
    confidenceNote: string;
  } | null;
  customCoverImage?: string | null;
  destinationProfile?: DestinationProfile | null;
  updatedAt: string;
  isComplete?: boolean;
}

export interface TripSnapshot {
  trip: TripState;
  label: string;
}

export interface UserProfile {
  name: string;
  homeCity: string;
  travelStyle: string;
  dietary: string;
  accessibility: string;
  voiceEnabled: boolean;
  ttsEnabled: boolean;
  preferredLanguage: LanguageCode;
}

export interface FocusedTarget {
  id: string;
  kind: 'destination' | 'experience' | 'stay' | 'stop' | 'transport';
  coords?: LatLng;
  screenPoint?: { x: number; y: number };
  label?: string;
}

export interface BudgetBreakdown {
  transportPerPerson: number;
  stayPerPerson: number;
  activitiesPerPerson: number;
  foodEstimatePerPerson: number;
  bufferPerPerson: number;
  totalPerPerson: number;
  groupTotal: number;
  deltaFromTarget: number;
  isOverBudget: boolean;
  provenance?: Provenance;
}
