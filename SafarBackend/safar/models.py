"""Wire contract. Financial totals, permissions and tool calls never come from a snapshot."""

import calendar
import json
import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

ROOT = Path(__file__).resolve().parents[1]
PLACES = json.loads((ROOT / "data/places.json").read_text())
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,99}$")]


def _safe_url(url: str) -> bool:
    if not url or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in url) or "\\" in url:
        return False
    if url.startswith("/"):
        return not url.startswith("//")
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,100}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]
Category = Literal["trek", "food", "adventure", "calm", "culture"]
Mode = Literal["train", "bus", "flight", "cab"]
Stay = Literal["guesthouse", "camp", "hostel"]
View = Literal["explore", "map", "tickets", "stays", "itinerary", "journal"]
PriceStatus = Literal["live", "sandbox", "open", "estimate", "unavailable"]


class Provenance(BaseModel):
    """Structured origin/freshness metadata attached to dynamic travel quotes."""

    status: PriceStatus
    provider: str = Field(max_length=120)
    source: str = Field(max_length=160)
    isSandbox: bool = False
    retrievedAt: str = Field(max_length=80)
    currencyOriginal: str | None = Field(default=None, max_length=16)
    priceOriginal: float | None = Field(default=None, ge=0)
    fxRate: float | None = Field(default=None, gt=0)
    disclaimer: str | None = Field(default=None, max_length=320)


class Coordinates(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


MAX_PRICING_TTL_SECONDS = 48 * 3600


class DynamicDestinationProfile(BaseModel):
    """Safety validation for client-submitted dynamic destination profiles."""

    model_config = ConfigDict(extra="ignore")

    id: Slug
    name: str = Field(min_length=1, max_length=120)
    region: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=120)
    countryCode: str | None = Field(default=None, max_length=8)
    coords: Coordinates
    coordLabel: str | None = Field(default=None, max_length=120)
    tagline: str | None = Field(default=None, max_length=300)
    heroImage: str | None = Field(default=None, max_length=2000)
    galleryImages: list[str] = Field(default_factory=list, max_length=12)
    idealFor: list[str] = Field(default_factory=list, max_length=16)
    distanceFromDelhiKm: float | None = Field(default=None, ge=0)
    distanceFromOriginKm: float | None = Field(default=None, ge=0)
    dailyMeals: float | None = Field(default=None, ge=0)
    typicalWeekendBudget: float | None = Field(default=None, ge=0)
    defaultDays: int | None = Field(default=None, ge=1, le=30)
    bestMonths: list[str] = Field(default_factory=list, max_length=12)
    weather: dict | None = None
    localFoodNote: str | None = Field(default=None, max_length=500)
    dietaryNote: str | None = Field(default=None, max_length=500)
    accessibilityNote: str | None = Field(default=None, max_length=500)
    transportOptions: list[dict] = Field(default_factory=list, max_length=20)
    stayOptions: list[dict] = Field(default_factory=list, max_length=20)
    experiences: list[dict] = Field(default_factory=list, max_length=40)
    packingBase: list[dict] = Field(default_factory=list, max_length=40)
    keywords: list[str] = Field(default_factory=list, max_length=40)
    visualCue: str | None = Field(default=None, max_length=300)
    timezone: str | None = Field(default=None, max_length=80)
    isDynamic: bool | None = None
    sources: dict | None = None
    pricingSummary: dict | None = None
    pricingExpiresAt: str | None = Field(default=None, max_length=80)
    photoAttribution: str | None = Field(default=None, max_length=300)
    routeGuidance: dict | None = None
    travelNotes: list[str] = Field(default_factory=list, max_length=20)
    planningNotes: list[str] = Field(default_factory=list, max_length=20)
    preferredTransportMode: Mode | None = None
    preferredStayStyle: Stay | None = None

    @field_validator("pricingExpiresAt")
    @classmethod
    def check_pricing_expiry(cls, value: str | None):
        if value is None or not value.strip():
            return value
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        if dt.timestamp() > datetime.now(UTC).timestamp() + MAX_PRICING_TTL_SECONDS:
            raise ValueError("pricingExpiresAt exceeds maximum allowed TTL")
        return value

    @field_validator("heroImage")
    @classmethod
    def check_hero_url(cls, value: str | None):
        if value is not None and not _safe_url(value):
            raise ValueError("Invalid hero image URL")
        return value

    @field_validator("galleryImages")
    @classmethod
    def check_gallery_urls(cls, values: list[str]):
        for url in values:
            if not _safe_url(url):
                raise ValueError("Invalid gallery image URL")
        return values

    @model_validator(mode="after")
    def check_option_urls(self):
        for collection in (self.transportOptions, self.stayOptions, self.experiences):
            for item in collection:
                if not isinstance(item, dict):
                    raise ValueError("Invalid destination item")
                for key in ("bookingUrl", "image"):
                    raw_url = item.get(key)
                    if isinstance(raw_url, str) and raw_url and not _safe_url(raw_url):
                        raise ValueError(f"Invalid URL in {key}")
        return self


Phase = Literal[
    "arrival",
    "conversation",
    "details",
    "discovery",
    "research",
    "decision",
    "itinerary",
    "journal",
]
Language = Literal[
    "en-IN",
    "hi-IN",
    "bn-IN",
    "ta-IN",
    "te-IN",
    "gu-IN",
    "kn-IN",
    "ml-IN",
    "mr-IN",
    "pa-IN",
    "od-IN",
]


class Preferences(BaseModel):
    interests: list[Category] = Field(default_factory=list, max_length=10)
    comfortLevel: Literal["Backpacker", "Balanced", "Comfort"] = "Balanced"
    dietary: str = Field(default="No restriction", max_length=200)
    accessibility: str = Field(default="Standard access", max_length=200)
    preferredLanguage: Language = "en-IN"


class Stop(BaseModel):
    id: Id
    day: int = Field(ge=1, le=30)
    time: str = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    title: str = Field(min_length=1, max_length=160)
    area: str = Field(max_length=120)
    note: str = Field(max_length=400)
    duration: str = Field(max_length=40)
    costPerPerson: int = Field(ge=0)
    category: Category | Literal["transit", "stay"]
    experienceId: Id | None = None
    coords: Coordinates
    confidence: Literal["estimated", "sample", "verified"]
    changedTag: Label | None = None
    bookingUrl: str | None = Field(default=None, max_length=2000)
    provenance: Provenance | None = None

    @field_validator("bookingUrl")
    @classmethod
    def valid_booking_url(cls, value: str | None):
        if value is not None and not _safe_url(value):
            raise ValueError("Invalid booking URL")
        return value


class Trip(BaseModel):
    id: Id
    origin: Label = "Delhi"
    destinationId: Id | None = None
    destinationName: Label | None = None
    travellers: int = Field(default=2, ge=1, le=20)
    days: int = Field(default=2, ge=1, le=30)
    startDate: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    month: Label = "February"
    budgetPerPerson: int = Field(default=5000, ge=500, le=500000)
    transportMode: Mode = "train"
    stayStyle: Stay = "hostel"
    dateFlexibility: Literal["Fixed dates", "Flexible ±2 days", "Any weekend"] = "Flexible ±2 days"
    selectedExperienceIds: list[Id] = Field(default_factory=list, max_length=40)
    savedExperienceIds: list[Id] = Field(default_factory=list, max_length=200)
    dismissedExperienceIds: list[Id] = Field(default_factory=list, max_length=200)
    candidateDestinationIds: list[Id] = Field(default_factory=list, max_length=20)
    customItinerary: list[Stop] | None = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def consistent_date(self):
        if (
            self.startDate
            and calendar.month_name[date.fromisoformat(self.startDate).month] != self.month
        ):
            raise ValueError("Date must match month")
        return self

    @field_validator("destinationId")
    @classmethod
    def valid_destination_id(cls, value):
        if value is not None and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,99}", value):
            raise ValueError("Invalid destination id")
        return value

    @field_validator("month")
    @classmethod
    def month_name(cls, value):
        if value not in list(calendar.month_name)[1:]:
            raise ValueError("Use a month name")
        return value


class Message(BaseModel):
    role: Literal["user", "safar", "system"]
    text: str = Field(max_length=4000)


class Snapshot(BaseModel):
    sessionId: Id
    stateRevision: int = Field(ge=0, le=2_000_000_000)
    phase: Phase = "arrival"
    view: View = "explore"
    trip: Trip
    preferences: Preferences = Field(default_factory=Preferences)
    pendingConfirmationId: Id | None = None
    recentConversation: list[Message] = Field(default_factory=list, max_length=8)
    # Optional UI awareness fields sent by SafarUI for richer voice/agent grounding.
    destinationName: Label | None = None
    isDynamicDestination: bool | None = None
    budget: dict | None = None
    hasConflict: bool | None = None
    conflict: dict | None = None
    map: dict | None = None
    booking: dict | None = None
    loadedPricingSummary: dict | None = None
    availableViews: list[View] | None = None
    highlightedTargetId: Id | None = None
    shownTransportModes: list[Mode] | None = None
    shownStayIds: list[Id] | None = Field(default=None, max_length=30)
    shownExperienceIds: list[Id] | None = Field(default=None, max_length=60)


class Intent(BaseModel):
    intentId: Id
    sessionId: Id
    turnId: Id
    stateRevision: int
    type: Literal[
        "user.message",
        "user.voice",
        "user.trip.update",
        "user.destination.select",
        "user.transport.select",
        "user.stay.select",
        "user.experience.toggle",
        "user.experience.save",
        "user.experience.dismiss",
        "user.itinerary.edit",
        "user.cover.select",
        "user.booking.request",
        "user.confirmation.respond",
        "user.turn.cancel",
        "user.undo",
        "user.inspiration.submit",
        "user.map.select",
        "user.retry",
    ]
    payload: dict = Field(default_factory=dict, max_length=40)

    @property
    def unfinished(self):
        return self.payload.get("unfinished", "") if self.type == "user.voice" else ""


class RequestTurn(BaseModel):
    intent: Intent
    snapshot: Snapshot

    @model_validator(mode="after")
    def validate_frame(self):
        i, s = self.intent, self.snapshot
        if i.sessionId != s.sessionId or i.stateRevision != s.stateRevision:
            raise ValueError("Mismatched session or revision")
        p = i.payload
        if i.type in ("user.voice", "user.message"):
            if not isinstance(i.unfinished, str) or len(i.unfinished) > 2000:
                raise ValueError("Invalid voice fragment")
            text = p.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > 2000:
                raise ValueError("Expected 1–2000 characters")
        # Wire values in manual selection events mirror a post-edit snapshot.
        t = s.trip
        if i.type == "user.transport.select" and p.get("mode") != t.transportMode:
            raise ValueError("Transport selection mismatch")
        if i.type == "user.stay.select" and p.get("style") != t.stayStyle:
            raise ValueError("Stay selection mismatch")
        if (
            i.type == "user.booking.request"
            and p.get("destinationId", t.destinationId) != t.destinationId
        ):
            raise ValueError("Destination mismatch")
        if i.type == "user.experience.toggle" and (
            type(p.get("selected")) is not bool
            or p["selected"] != (p.get("experienceId") in t.selectedExperienceIds)
        ):
            raise ValueError("Activity selection mismatch")
        if i.type == "user.confirmation.respond":
            if type(p.get("approved")) is not bool or not isinstance(p.get("confirmationId"), str):
                raise ValueError("Explicit confirmation required")
        return self


class Decision(BaseModel):
    """The complete set of changes the language model can propose."""

    model_config = ConfigDict(extra="forbid")
    destinationId: Id | None = None
    destinationQuery: Label | None = None
    origin: Label | None = None
    travellers: int | None = Field(default=None, ge=1, le=20)
    days: int | None = Field(default=None, ge=1, le=30)
    startDate: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    month: Label | None = None
    budgetPerPerson: int | None = Field(default=None, ge=500, le=500000)
    transportMode: Mode | None = None
    stayStyle: Stay | None = None
    interests: list[Category] | None = Field(default=None, max_length=5)
    dietary: Label | None = None
    accessibility: Label | None = None
    comfortLevel: Literal["Balanced", "Backpacker", "Comfort"] | None = None
    dateFlexibility: Literal["Fixed dates", "Flexible ±2 days", "Any weekend"] | None = None
    view: View | None = None
    task: Literal[
        "conversation",
        "plan",
        "compare",
        "preview",
        "undo",
        "weather",
        "details",
        "cheaper",
        "relax",
        "playlist",
        "cover",
        "refresh",
    ] = "plan"
    compareQueries: list[Label] = Field(default_factory=list, max_length=5)
    highlightOptionId: Id | None = None
    highlightKind: Literal["transport", "stay", "experience"] | None = None
    sortBy: Literal["cheapest", "fastest", "balanced"] | None = None
    refreshLivePrices: bool = False
    coverIndex: int | None = Field(default=None, ge=0, le=11)
    add: list[Id] = Field(default_factory=list, max_length=20)
    remove: list[Id] = Field(default_factory=list, max_length=20)
    focus: Id | None = None

    @model_validator(mode="after")
    def known_values(self):
        if self.destinationId and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,99}", self.destinationId):
            raise ValueError("Invalid destination id")
        if self.startDate:
            self.month = calendar.month_name[date.fromisoformat(self.startDate).month]
        if self.month is not None and self.month not in list(calendar.month_name)[1:]:
            raise ValueError("Unknown month")
        return self


class Speech(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    language: Language


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Label = "Traveller"
    homeCity: Label = "Delhi"
    dietary: str = Field(default="No restriction", max_length=200)
    accessibility: str = Field(default="Standard access", max_length=200)
    travelStyle: Label = "Balanced explorer"
    voiceEnabled: bool = True
    ttsEnabled: bool = False
    preferredLanguage: Language = "en-IN"


class PackedItem(BaseModel):
    id: Id
    label: str = Field(min_length=1, max_length=160)
    group: Literal["Clothing", "Gear", "Documents", "Essentials"]
    checked: bool
    reason: str | None = Field(default=None, max_length=240)


class SavedMessage(Message):
    id: Id
    timestamp: Label
    source: Literal["voice", "text", "action", "image"] | None = None
    meta: str | None = Field(default=None, max_length=160)


class SavedStep(BaseModel):
    id: Id
    label: str = Field(max_length=160)
    detail: str = Field(max_length=300)
    status: Literal["done", "active", "pending", "interrupted"]
    source: str | None = Field(default=None, max_length=120)
    retrievedAt: Label | None = None


class SavedTrip(Trip, Preferences):
    title: str = Field(default="Saved journey", max_length=160)
    phase: Phase = "journal"
    view: View = "journal"
    conversation: list[SavedMessage] = Field(default_factory=list, max_length=500)
    packingList: list[PackedItem] = Field(default_factory=list, max_length=100)
    researchSteps: list[SavedStep] = Field(default_factory=list, max_length=12)
    compareExperienceIds: list[Id] = Field(default_factory=list, max_length=40)
    customCoverImage: str | None = None
    destinationProfile: dict | None = None
    isComplete: bool = False
    updatedAt: Label = "Saved"
    pendingInspiration: None = None
    lastChange: dict | None = None

    @model_validator(mode="after")
    def validate_saved(self):
        if not self.destinationId:
            raise ValueError("Select a destination")
        if self.customCoverImage:
            catalog = PLACES.get(self.destinationId)
            allowed = catalog["galleryImages"] if catalog else []
            if self.customCoverImage not in allowed and not _safe_url(self.customCoverImage):
                raise ValueError("Invalid cover image URL")
        if self.destinationProfile is not None:
            if (
                not isinstance(self.destinationProfile, dict)
                or self.destinationProfile.get("id") != self.destinationId
            ):
                raise ValueError("Destination profile mismatch")
            validated = DynamicDestinationProfile.model_validate(self.destinationProfile)
            self.destinationProfile = validated.model_dump(exclude_none=False)
        self.lastChange = None
        return self
