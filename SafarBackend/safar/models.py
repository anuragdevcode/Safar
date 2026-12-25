"""Wire contract. Financial totals, permissions and tool calls never come from a snapshot."""

import calendar
import json
import re
from datetime import date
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
    if url.startswith("/"):
        return True
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,100}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]
Category = Literal["trek", "food", "adventure", "calm", "culture"]
Mode = Literal["train", "bus", "flight", "cab"]
Stay = Literal["guesthouse", "camp", "hostel"]
View = Literal["explore", "map", "tickets", "stays", "itinerary", "journal"]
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


class Coordinates(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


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


class Trip(BaseModel):
    id: Id
    origin: Label = "Delhi"
    destinationId: Id | None = None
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
    ] = "plan"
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
        self.lastChange = None
        return self
