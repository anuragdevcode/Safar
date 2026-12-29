import { z } from 'zod';
import type {
  BudgetBreakdown,
  BudgetConflict,
  CapabilityPricingSummary,
  ChangeHighlight,
  CompanionState,
  ConversationTurn,
  DataConfidence,
  DestinationProfile,
  ExperienceCategory,
  ExperienceItem,
  ItineraryStop,
  JourneyPhase,
  LatLng,
  PackingItem,
  Provenance,
  ProvenanceStatus,
  ResearchStep,
  StayOption,
  StayStyle,
  TransportMode,
  TransportOption,
  TripSnapshot,
  TripState,
  UserProfile,
  WeatherProfile,
  WorkspaceView,
} from '../types/trip';

/* -------------------------------------------------------------------------- */
/* Primitive & Domain Schemas                                                 */
/* -------------------------------------------------------------------------- */

export const LatLngSchema = z.object({
  lat: z.number().finite().min(-90).max(90),
  lng: z.number().finite().min(-180).max(180),
});

export const DataConfidenceSchema = z.enum(['estimated', 'sample', 'verified']);
export const ProvenanceStatusSchema = z.enum(['live', 'sandbox', 'open', 'estimate', 'unavailable']);
export const ProvenanceSchema = z
  .object({
    status: ProvenanceStatusSchema,
    provider: z.string().min(1).max(120),
    source: z.string().max(240),
    isSandbox: z.boolean().default(false),
    retrievedAt: z.string().max(80),
    currencyOriginal: z.string().max(12).nullish(),
    priceOriginal: z.number().finite().nonnegative().nullish(),
    fxRate: z.number().finite().positive().nullish(),
    disclaimer: z.string().max(400).nullish(),
  })
  .transform((p) => ({
    status: p.status,
    provider: p.provider,
    source: p.source,
    isSandbox: p.isSandbox,
    retrievedAt: p.retrievedAt,
    ...(p.currencyOriginal != null ? { currencyOriginal: p.currencyOriginal } : {}),
    ...(p.priceOriginal != null ? { priceOriginal: p.priceOriginal } : {}),
    ...(p.fxRate != null ? { fxRate: p.fxRate } : {}),
    ...(p.disclaimer != null ? { disclaimer: p.disclaimer } : {}),
  })) as unknown as z.ZodType<Provenance>;

export const CapabilityPricingSummarySchema = z
  .object({
    status: ProvenanceStatusSchema,
    provider: z.string().min(1).max(120),
    isSandbox: z.boolean().optional(),
    retrievedAt: z.string().max(80).nullish(),
    configured: z.boolean().optional(),
    disclaimer: z.string().max(400).nullish(),
  })
  .transform((c) => ({
    status: c.status,
    provider: c.provider,
    ...(c.isSandbox !== undefined ? { isSandbox: c.isSandbox } : {}),
    ...(c.retrievedAt != null ? { retrievedAt: c.retrievedAt } : {}),
    ...(c.configured !== undefined ? { configured: c.configured } : {}),
    ...(c.disclaimer != null ? { disclaimer: c.disclaimer } : {}),
  })) as unknown as z.ZodType<CapabilityPricingSummary>;
export const ExperienceCategorySchema = z.enum(['trek', 'food', 'adventure', 'culture', 'calm']);
export const TransportModeSchema = z.enum(['bus', 'train', 'cab', 'flight']);
export const StayStyleSchema = z.enum(['hostel', 'guesthouse', 'camp']);
export const JourneyPhaseSchema = z.enum([
  'arrival',
  'conversation',
  'details',
  'discovery',
  'research',
  'decision',
  'itinerary',
  'journal',
]);
export const WorkspaceViewSchema = z.enum([
  'explore',
  'map',
  'itinerary',
  'tickets',
  'stays',
  'journal',
]);
export const CompanionStateSchema = z.enum([
  'idle',
  'listening',
  'understanding',
  'researching',
  'speaking',
  'interrupted',
  'awaiting_confirmation',
  'error_recovery',
]);
export const AsyncStatusSchema = z.enum(['idle', 'loading', 'partial', 'success', 'empty', 'error']);

export const SafeStringSchema = z.string().max(2000);
export const SafeUrlSchema = z
  .string()
  .max(2000)
  .refine(
    (value) =>
      !/[\u0000-\u001f\u007f\s]/.test(value) &&
      ((value.startsWith('/') && !value.startsWith('//') && !value.startsWith('/\\')) ||
        value.startsWith('https://') ||
        value.startsWith('http://') ||
        value.startsWith('blob:')),
    'Only relative or http(s) URLs are allowed'
  );

export const TransportOptionSchema = z.object({
  id: z.string().min(1).max(120),
  mode: TransportModeSchema,
  label: z.string().min(1).max(140),
  operatorNote: z.string().max(320),
  departure: z.string().max(40),
  arrival: z.string().max(40),
  duration: z.string().max(40),
  costPerPersonRoundTrip: z.number().finite().nonnegative(),
  oneWayCost: z.number().finite().nonnegative(),
  confidence: DataConfidenceSchema,
  pros: z.string().max(320),
  routePoints: z.array(LatLngSchema).max(200),
  originHub: z.string().max(120),
  destinationHub: z.string().max(120),
  source: z.string().max(120).optional(),
  retrievedAt: z.string().max(80).optional(),
  bookingUrl: SafeUrlSchema.optional(),
  carrier: z.string().max(120).optional(),
  serviceNumber: z.string().max(60).optional(),
  stops: z.number().int().min(0).max(10).optional(),
  available: z.boolean().optional(),
  unavailableReason: z.string().max(300).optional(),
  provenance: ProvenanceSchema.optional(),
});

export const StayOptionSchema = z.object({
  id: z.string().min(1).max(120),
  style: StayStyleSchema,
  name: z.string().min(1).max(140),
  area: z.string().max(140),
  summary: z.string().max(400),
  costPerPersonPerNight: z.number().finite().nonnegative(),
  confidence: DataConfidenceSchema,
  coords: LatLngSchema,
  image: SafeUrlSchema,
  amenities: z.array(z.string().max(80)).max(16),
  comfort: z.enum(['Budget', 'Balanced', 'Quiet']),
  source: z.string().max(120).optional(),
  retrievedAt: z.string().max(80).optional(),
  bookingUrl: SafeUrlSchema.optional(),
  rating: z.number().finite().min(0).max(10).optional(),
  reviewCount: z.number().int().min(0).optional(),
  roomType: z.string().max(120).optional(),
  provenance: ProvenanceSchema.optional(),
});

export const ExperienceItemSchema = z.object({
  id: z.string().min(1).max(120),
  destinationId: z.string().min(1).max(120),
  title: z.string().min(1).max(160),
  category: ExperienceCategorySchema,
  summary: z.string().max(500),
  rationale: z.string().max(400),
  duration: z.string().max(60),
  costPerPerson: z.number().finite().nonnegative(),
  costLabel: z.string().max(80),
  confidence: DataConfidenceSchema,
  effort: z.enum(['Easy', 'Moderate', 'Active']),
  bestTime: z.string().max(60),
  coords: LatLngSchema,
  image: SafeUrlSchema,
  tags: z.array(z.string().max(60)).max(12),
  dayHint: z.number().int().min(1).max(30),
  slotHint: z.string().max(20),
  upgraded: z.boolean().optional(),
  optionalNote: z.string().max(240).optional(),
  source: z.string().max(120).optional(),
  retrievedAt: z.string().max(80).optional(),
  rating: z.number().finite().min(0).max(10).optional(),
  address: z.string().max(240).optional(),
  openingHours: z.string().max(160).optional(),
  bookingUrl: SafeUrlSchema.optional(),
  provenance: ProvenanceSchema.optional(),
});

export const WeatherProfileSchema = z.object({
  monthLabel: z.string().max(60),
  tempLow: z.number().finite().min(-60).max(60),
  tempHigh: z.number().finite().min(-60).max(60),
  summary: z.string().max(400),
  crowdNote: z.string().max(300),
  confidence: DataConfidenceSchema,
  source: z.string().max(120).optional(),
  retrievedAt: z.string().max(80).optional(),
  provenance: ProvenanceSchema.optional(),
});

export const RouteGuidanceSchema = z.object({
  summary: z.string().max(700).optional(),
  railNote: z.string().max(500).optional(),
  airNote: z.string().max(500).optional(),
  roadNote: z.string().max(500).optional(),
});

export const DestinationProfileSchema = z.object({
  id: z.string().min(1).max(120),
  name: z.string().min(1).max(120),
  region: z.string().max(120),
  country: z.string().max(120),
  countryCode: z.string().max(8).optional(),
  coords: LatLngSchema,
  coordLabel: z.string().max(80),
  tagline: z.string().max(300),
  heroImage: SafeUrlSchema,
  galleryImages: z.array(SafeUrlSchema).max(12),
  idealFor: z.array(z.string().max(60)).max(10),
  distanceFromDelhiKm: z.number().finite().nonnegative(),
  distanceFromOriginKm: z.number().finite().nonnegative().optional(),
  typicalWeekendBudget: z.number().finite().nonnegative(),
  defaultDays: z.number().int().min(1).max(30),
  bestMonths: z.array(z.string().max(30)).max(12),
  weather: z.record(z.string(), WeatherProfileSchema),
  localFoodNote: z.string().max(400),
  dietaryNote: z.string().max(400),
  accessibilityNote: z.string().max(400),
  transportOptions: z.array(TransportOptionSchema).max(20),
  stayOptions: z.array(StayOptionSchema).max(20),
  experiences: z.array(ExperienceItemSchema).max(40),
  packingBase: z.array(
    z.object({
      id: z.string().min(1),
      label: z.string().min(1).max(160),
      group: z.enum(['Clothing', 'Gear', 'Documents', 'Essentials']),
      reason: z.string().max(240).optional(),
    })
  ),
  keywords: z.array(z.string().max(60)).max(30),
  visualCue: z.string().max(240),
  dailyMeals: z.number().finite().nonnegative().optional(),
  timezone: z.string().max(80).optional(),
  isDynamic: z.boolean().optional(),
  sources: z.record(z.string(), z.string().nullable().optional()).optional(),
  pricingSummary: z.record(z.string(), CapabilityPricingSummarySchema).optional(),
  pricingExpiresAt: z.string().max(80).optional(),
  photoAttribution: z.string().max(240).optional(),
  routeGuidance: RouteGuidanceSchema.optional(),
  travelNotes: z.array(z.string().max(500)).max(8).optional(),
  planningNotes: z.array(z.string().max(300)).max(5).optional(),
  preferredTransportMode: TransportModeSchema.optional(),
  preferredStayStyle: StayStyleSchema.optional(),
});

export const ItineraryStopSchema = z.object({
  id: z.string().min(1).max(120),
  day: z.number().int().min(1).max(30),
  time: z.string().regex(/^([01][0-9]|2[0-3]):[0-5][0-9]$/, 'Expected 24-hour HH:MM time'),
  title: z.string().min(1).max(160),
  area: z.string().max(120),
  note: z.string().max(400),
  duration: z.string().max(40),
  costPerPerson: z.number().finite().nonnegative(),
  category: z.union([ExperienceCategorySchema, z.enum(['transit', 'stay'])]),
  experienceId: z.string().max(120).optional(),
  coords: LatLngSchema,
  confidence: DataConfidenceSchema,
  changedTag: z.string().max(40).optional(),
});

export const ChangeHighlightSchema = z.object({
  summary: z.string().max(200),
  details: z.array(z.string().max(240)).max(8),
  affectedIds: z.array(z.string().max(120)).max(24),
  timestamp: z.number().finite(),
});

export const ResearchStepSchema = z.object({
  source: z.string().max(120).optional(),
  retrievedAt: z.string().max(80).optional(),
  id: z.string().min(1).max(80),
  label: z.string().min(1).max(160),
  detail: z.string().max(300),
  status: z.enum(['pending', 'active', 'done', 'interrupted']),
});

/* -------------------------------------------------------------------------- */
/* Booking & Confirmation Schemas (Safety-Gated)                              */
/* -------------------------------------------------------------------------- */

export const BookingLineItemSchema = z.object({
  id: z.string().min(1),
  kind: z.enum(['transport', 'stay', 'activity', 'taxes_buffer']),
  label: z.string().min(1).max(160),
  detail: z.string().max(240),
  amountPerPerson: z.number().finite().nonnegative(),
  confidence: DataConfidenceSchema,
});

export const BookingPreviewSchema = z.object({
  id: z.string().min(1),
  destinationName: z.string().min(1).max(120),
  origin: z.string().min(1).max(120),
  datesLabel: z.string().max(120),
  travellers: z.number().int().min(1).max(20),
  items: z.array(BookingLineItemSchema).max(30),
  totalPerPerson: z.number().finite().nonnegative(),
  groupTotal: z.number().finite().nonnegative(),
  currency: z.literal('INR').default('INR'),
  confidence: DataConfidenceSchema,
  cancellationPolicy: z.string().max(400),
  disclaimer: z.string().max(400),
  provenance: ProvenanceSchema.optional(),
});

export type BookingLineItem = z.infer<typeof BookingLineItemSchema>;
export type BookingPreview = z.infer<typeof BookingPreviewSchema>;

export const ConfirmationRequestSchema = z.object({
  id: z.string().min(1).max(120),
  kind: z.enum(['booking', 'payment', 'budget_tradeoff', 'destination_match', 'destructive']),
  title: z.string().min(1).max(160),
  description: z.string().max(500),
  confirmLabel: z.string().min(1).max(60).default('Confirm'),
  rejectLabel: z.string().min(1).max(60).default('Cancel'),
  irreversible: z.boolean().default(false),
  payload: z.record(z.string(), z.unknown()).optional(),
});

export type ConfirmationRequest = z.infer<typeof ConfirmationRequestSchema>;

/* -------------------------------------------------------------------------- */
/* UI Action Registry Schemas (Strict Allowlist — Never Arbitrary Code)       */
/* -------------------------------------------------------------------------- */

export const SetDestinationPayloadSchema = z.object({
  destinationId: z.string().min(1).max(120).nullable(),
  destination: DestinationProfileSchema.optional(),
  phase: JourneyPhaseSchema.optional(),
  view: WorkspaceViewSchema.optional(),
  reason: z.string().max(240).optional(),
});

export const UpdateTripDetailsPayloadSchema = z.object({
  origin: z.string().min(1).max(100).optional(),
  destinationId: z.string().min(1).max(120).nullable().optional(),
  title: z.string().max(160).optional(),
  travellers: z.number().int().min(1).max(20).optional(),
  month: z.string().max(40).optional(),
  startDate: z.iso.date().nullable().optional(),
  days: z.number().int().min(1).max(30).optional(),
  dateFlexibility: z.enum(['Fixed dates', 'Flexible ±2 days', 'Any weekend']).optional(),
  budgetPerPerson: z.number().finite().min(500).max(500000).optional(),
  interests: z.array(ExperienceCategorySchema).max(10).optional(),
  comfortLevel: z.enum(['Backpacker', 'Balanced', 'Comfort']).optional(),
  transportMode: TransportModeSchema.optional(),
  stayStyle: StayStyleSchema.optional(),
  dietary: z.string().max(200).optional(),
  accessibility: z.string().max(200).optional(),
  phase: JourneyPhaseSchema.optional(),
  view: WorkspaceViewSchema.optional(),
  label: z.string().max(160).optional(),
});

export const FocusMapPayloadSchema = z.object({
  targetId: z.string().max(120).nullable().optional(),
  center: LatLngSchema.optional(),
  zoom: z.number().int().min(2).max(18).optional(),
  mode: z.enum(['regional', 'corridor', 'local']).optional(),
  showMapView: z.boolean().optional(),
});

export const DisplayRoutePayloadSchema = z.object({
  origin: z.string().max(120).optional(),
  destinationId: z.string().max(120).optional(),
  transportMode: TransportModeSchema.optional(),
  routePoints: z.array(LatLngSchema).max(200).optional(),
  visible: z.boolean().default(true),
});

export const ShowTransportOptionsPayloadSchema = z.object({
  options: z.array(TransportOptionSchema).max(20).optional(),
  selectedMode: TransportModeSchema.optional(),
  status: AsyncStatusSchema.optional(),
  error: z.string().max(300).nullable().optional(),
});

export const ShowHotelsPayloadSchema = z.object({
  hotels: z.array(StayOptionSchema).max(20).optional(),
  selectedStyle: StayStyleSchema.optional(),
  status: AsyncStatusSchema.optional(),
  error: z.string().max(300).nullable().optional(),
});

export const HighlightLocationPayloadSchema = z.object({
  targetId: z.string().min(1).max(120),
  label: z.string().max(120).optional(),
  durationMs: z.number().int().min(300).max(15000).optional(),
});

export const UpdateBudgetPayloadSchema = z.object({
  budgetPerPerson: z.number().finite().min(500).max(500000).optional(),
  highlightChange: ChangeHighlightSchema.nullable().optional(),
});

export const GenerateItineraryViewPayloadSchema = z.object({
  stops: z.array(ItineraryStopSchema).max(80).optional(),
  view: WorkspaceViewSchema.default('itinerary'),
  phase: JourneyPhaseSchema.optional(),
  openJournal: z.boolean().optional(),
});

export const UpdateItineraryItemPayloadSchema = z.object({
  operation: z.enum(['add', 'update', 'remove', 'reorder']),
  stopId: z.string().max(120).optional(),
  item: ItineraryStopSchema.optional(),
  direction: z.enum(['up', 'down']).optional(),
  experienceId: z.string().max(120).optional(),
});

export const SetAgentStatusPayloadSchema = z.object({
  status: CompanionStateSchema,
  message: z.string().max(400).optional(),
  activeTurnId: z.string().max(120).nullable().optional(),
  isResearching: z.boolean().optional(),
  error: z.string().max(400).nullable().optional(),
});

export const ShowBookingPreviewPayloadSchema = z.object({
  preview: BookingPreviewSchema.nullable(),
  status: z
    .enum(['idle', 'loading', 'partial', 'ready', 'awaiting_confirmation', 'error'])
    .optional(),
  error: z.string().max(300).nullable().optional(),
});

export const RequestUserConfirmationPayloadSchema = z.object({
  confirmation: ConfirmationRequestSchema,
});

/* Extensible helper action payloads */
export const SetExperienceResultsPayloadSchema = z.object({
  experiences: z.array(ExperienceItemSchema).max(40),
  selectedIds: z.array(z.string().max(120)).optional(),
  status: AsyncStatusSchema.optional(),
  error: z.string().max(300).nullable().optional(),
});

export const SetResearchProgressPayloadSchema = z.object({
  steps: z.array(ResearchStepSchema).max(12),
  weather: WeatherProfileSchema.nullable().optional(),
  status: AsyncStatusSchema.optional(),
  isResearching: z.boolean().optional(),
  error: z.string().max(300).nullable().optional(),
});

export const SetCandidateDestinationsPayloadSchema = z.object({
  destinationIds: z.array(z.string().min(1).max(120)).max(20),
  destinations: z.array(DestinationProfileSchema).max(20).optional(),
  budgetPerPerson: z.number().finite().min(500).max(500000).optional(),
});

export const SetCoverImagePayloadSchema = z.object({
  url: SafeUrlSchema,
});

export const NavigateViewPayloadSchema = z.object({
  view: WorkspaceViewSchema,
  reason: z.string().max(240).optional(),
});

export const PatchDestinationMetaPayloadSchema = z.object({
  destinationId: z.string().min(1).max(120),
  tagline: z.string().max(300).optional(),
  heroImage: SafeUrlSchema.optional(),
  gallery: z.array(SafeUrlSchema).max(12).optional(),
  galleryImages: z.array(SafeUrlSchema).max(12).optional(),
  weather: z.record(z.string(), WeatherProfileSchema).optional(),
  sources: z.record(z.string(), z.string().nullable().optional()).optional(),
  pricingSummary: z.record(z.string(), CapabilityPricingSummarySchema).optional(),
  pricingExpiresAt: z.string().max(80).optional(),
  distanceFromOriginKm: z.number().finite().nonnegative().optional(),
  countryCode: z.string().max(8).optional(),
  photoAttribution: z.string().max(240).optional(),
  bestMonths: z.array(z.string().max(30)).max(12).optional(),
  routeGuidance: RouteGuidanceSchema.optional(),
  travelNotes: z.array(z.string().max(500)).max(8).optional(),
  planningNotes: z.array(z.string().max(300)).max(5).optional(),
  localFoodNote: z.string().max(400).optional(),
  dietaryNote: z.string().max(400).optional(),
  accessibilityNote: z.string().max(400).optional(),
  preferredTransportMode: TransportModeSchema.optional(),
  preferredStayStyle: StayStyleSchema.optional(),
});

export const HighlightCardPayloadSchema = z.object({
  targetId: z.string().min(1).max(120),
  kind: z.enum(['transport', 'stay', 'experience']),
  view: WorkspaceViewSchema.optional(),
  label: z.string().max(120).optional(),
  durationMs: z.number().int().min(300).max(15000).optional(),
});

export const UI_ACTION_SCHEMAS = {
  undoTrip: z.object({}),
  setDestination: SetDestinationPayloadSchema,
  updateTripDetails: UpdateTripDetailsPayloadSchema,
  focusMap: FocusMapPayloadSchema,
  displayRoute: DisplayRoutePayloadSchema,
  showTransportOptions: ShowTransportOptionsPayloadSchema,
  showHotels: ShowHotelsPayloadSchema,
  highlightLocation: HighlightLocationPayloadSchema,
  updateBudget: UpdateBudgetPayloadSchema,
  generateItineraryView: GenerateItineraryViewPayloadSchema,
  updateItineraryItem: UpdateItineraryItemPayloadSchema,
  setAgentStatus: SetAgentStatusPayloadSchema,
  showBookingPreview: ShowBookingPreviewPayloadSchema,
  requestUserConfirmation: RequestUserConfirmationPayloadSchema,
  setExperienceResults: SetExperienceResultsPayloadSchema,
  setResearchProgress: SetResearchProgressPayloadSchema,
  setCandidateDestinations: SetCandidateDestinationsPayloadSchema,
  setCoverImage: SetCoverImagePayloadSchema,
  navigateView: NavigateViewPayloadSchema,
  patchDestinationMeta: PatchDestinationMetaPayloadSchema,
  highlightCard: HighlightCardPayloadSchema,
} as const;

export type UiActionName = keyof typeof UI_ACTION_SCHEMAS;
export type UiActionPayloadMap = {
  [K in UiActionName]: z.infer<(typeof UI_ACTION_SCHEMAS)[K]>;
};

export const UiActionCallSchema = z.object({
  action: z.string().min(1).max(80),
  payload: z.record(z.string(), z.unknown()).default({}),
});

/* -------------------------------------------------------------------------- */
/* Event Envelope & Structured Agent Events (Backend → Frontend)              */
/* -------------------------------------------------------------------------- */

export const EventEnvelopeBaseSchema = z.object({
  eventId: z.string().min(1).max(120),
  sessionId: z.string().min(1).max(120),
  turnId: z.string().min(1).max(120).optional(),
  stateRevision: z.number().int().nonnegative().optional(),
  timestamp: z.string().max(80),
  partial: z.boolean().optional(),
  enforceRevision: z.boolean().optional(),
  originIntent: z.string().max(80).optional(),
  source: z.enum(['agent', 'mock', 'ws', 'rest', 'dev-panel', 'user']).default('agent'),
});

export const AgentEventSchema = EventEnvelopeBaseSchema.and(
  z.discriminatedUnion('type', [
    z.object({
      type: z.literal('agent.status'),
      status: CompanionStateSchema,
      message: z.string().max(400).optional(),
      isResearching: z.boolean().optional(),
    }),
    z.object({
      type: z.literal('agent.transcript'),
      text: z.string().max(2000),
      isFinal: z.boolean(),
    }),
    z.object({
      type: z.literal('agent.message.delta'),
      messageId: z.string().min(1).max(120),
      delta: z.string().max(4000),
    }),
    z.object({
      type: z.literal('agent.message.complete'),
      messageId: z.string().min(1).max(120),
      text: z.string().max(4000),
      meta: z.string().max(160).optional(),
      quickPrompts: z.array(z.string().max(160)).max(6).optional(),
    }),
    z.object({
      type: z.literal('agent.action'),
      action: z.string().min(1).max(80),
      payload: z.record(z.string(), z.unknown()).default({}),
    }),
    z.object({
      type: z.literal('agent.confirmation.requested'),
      confirmation: ConfirmationRequestSchema,
    }),
    z.object({
      type: z.literal('agent.preview.resolved'),
      confirmationId: z.string().min(1).max(100),
      approved: z.boolean(),
      reference: z.string().regex(/^SAMPLE-[A-F0-9]{10}$/).nullable(),
    }),
    z.object({
      type: z.literal('agent.cancelled'),
      reason: z.string().max(240).optional(),
    }),
    z.object({
      type: z.literal('agent.error'),
      code: z.string().max(80),
      message: z.string().max(400),
      retryable: z.boolean().default(true),
    }),
  ])
);

export type AgentEvent = z.infer<typeof AgentEventSchema>;

/* -------------------------------------------------------------------------- */
/* Structured User Intents (Frontend → Backend)                               */
/* -------------------------------------------------------------------------- */

export interface UserIntent {
  intentId: string;
  sessionId: string;
  turnId: string;
  stateRevision: number;
  timestamp: string;
  type:
    | 'user.message'
    | 'user.voice'
    | 'user.trip.update'
    | 'user.destination.select'
    | 'user.transport.select'
    | 'user.stay.select'
    | 'user.experience.toggle'
    | 'user.experience.save'
    | 'user.experience.dismiss'
    | 'user.itinerary.edit'
    | 'user.cover.select'
    | 'user.booking.request'
    | 'user.confirmation.respond'
    | 'user.turn.cancel'
    | 'user.undo'
    | 'user.inspiration.submit'
    | 'user.map.select'
    | 'user.retry';
  payload: Record<string, unknown>;
}

/* -------------------------------------------------------------------------- */
/* Serialized Workspace Snapshot (Sent to Agent for Full Awareness)           */
/* -------------------------------------------------------------------------- */

export interface WorkspaceStateSnapshot {
  sessionId: string;
  stateRevision: number;
  activeTurnId: string | null;
  agentStatus: CompanionState;
  phase: JourneyPhase;
  view: WorkspaceView;
  trip: {
    id: string;
    title: string;
    origin: string;
    destinationId: string | null;
    destinationName: string | null;
    candidateDestinationIds: string[];
    travellers: number;
    month: string;
    startDate?: string | null;
    days: number;
    dateFlexibility: TripState['dateFlexibility'];
    budgetPerPerson: number;
    transportMode: TransportMode;
    stayStyle: StayStyle;
    customItinerary: ItineraryStop[] | null;
    selectedExperienceIds: string[];
    savedExperienceIds: string[];
    dismissedExperienceIds: string[];
  };
  preferences: {
    interests: ExperienceCategory[];
    comfortLevel: TripState['comfortLevel'];
    dietary: string;
    accessibility: string;
    preferredLanguage: UserProfile['preferredLanguage'];
  };
  budget: BudgetBreakdown;
  hasConflict: boolean;
  conflict: BudgetConflict | null;
  map: {
    activeTargetId: string | null;
    showRoute: boolean;
    mode: 'regional' | 'corridor' | 'local';
  };
  booking: {
    status: string;
    hasPreview: boolean;
    bookingRef: string | null;
  };
  pendingConfirmationId: string | null;
  recentConversation: Pick<ConversationTurn, 'role' | 'text' | 'source'>[];
  destinationName?: string | null;
  isDynamicDestination?: boolean;
  loadedPricingSummary?: Record<string, CapabilityPricingSummary> | null;
  availableViews?: WorkspaceView[];
  highlightedTargetId?: string | null;
  shownTransportModes?: TransportMode[];
  shownStayIds?: string[];
  shownExperienceIds?: string[];
}

export type {
  BudgetBreakdown,
  BudgetConflict,
  CapabilityPricingSummary,
  ChangeHighlight,
  CompanionState,
  ConversationTurn,
  DataConfidence,
  DestinationProfile,
  ExperienceCategory,
  ExperienceItem,
  ItineraryStop,
  JourneyPhase,
  LatLng,
  PackingItem,
  Provenance,
  ProvenanceStatus,
  ResearchStep,
  StayOption,
  StayStyle,
  TransportMode,
  TransportOption,
  TripSnapshot,
  TripState,
  UserProfile,
  WeatherProfile,
  WorkspaceView,
};
