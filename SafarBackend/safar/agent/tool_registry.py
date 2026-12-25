"""Runtime-enforced tool registry supporting FastMCP tools and internal Python handlers.

Markdown documentation (``TOOLS.md``) is descriptive only — every permission check,
confirmation requirement, Pydantic argument validation, timeout, retry, idempotency
deduplication, and stale-revision check executes here in Python at runtime.
"""

import asyncio
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..models import Category, Decision, Mode, Trip
from . import research
from .schemas import ToolExecutionRecord, ToolPermission

logger = logging.getLogger("safar.agent.tools")


class ToolAuthorizationError(PermissionError):
    """Raised when a tool call lacks required permissions or explicit confirmation."""


class ToolExecutionError(RuntimeError):
    """Raised when a tool fails validation, times out, or exceeds retry bounds."""


class EmptyInput(BaseModel):
    model_config = ConfigDict(extra="ignore")


class ResolveDestinationInput(BaseModel):
    query: str = Field(min_length=1, max_length=120)
    origin: str = "Delhi"
    start_date: str | None = None
    days: int = Field(default=3, ge=1, le=30)
    travellers: int = Field(default=2, ge=1, le=20)
    month: str = "February"


class SearchPlacesInput(BaseModel):
    budget: int = Field(ge=500, le=500_000)
    interests: list[Category] = Field(default_factory=list)
    month: str = "February"


class SearchActivitiesInput(BaseModel):
    destination: str = Field(min_length=1, max_length=120)
    interests: list[Category] = Field(default_factory=list)


class SearchHotelsInput(BaseModel):
    destination: str = Field(min_length=1, max_length=120)
    start_date: str | None = None
    days: int = Field(default=3, ge=1, le=30)
    travellers: int = Field(default=2, ge=1, le=20)


class SearchFlightsInput(BaseModel):
    origin: str = "Delhi"
    destination: str = Field(min_length=1, max_length=120)
    start_date: str | None = None
    days: int = Field(default=3, ge=1, le=30)
    travellers: int = Field(default=2, ge=1, le=20)


class SearchTransportInput(BaseModel):
    destination: str = Field(min_length=1, max_length=120)
    mode: Mode | None = None
    origin: str = "Delhi"
    start_date: str | None = None
    days: int = Field(default=3, ge=1, le=30)
    travellers: int = Field(default=2, ge=1, le=20)


class SearchRailBusInput(BaseModel):
    destination: str = Field(min_length=1, max_length=120)
    origin: str = "Delhi"
    start_date: str | None = None
    days: int = Field(default=3, ge=1, le=30)
    travellers: int = Field(default=2, ge=1, le=20)


class ProposeTripUpdateInput(BaseModel):
    decision: Decision


class EstimateBudgetInput(BaseModel):
    trip: Trip


class GetWeatherInput(BaseModel):
    destination: str = Field(min_length=1, max_length=120)
    month: str = "February"
    today: bool = False
    start_date: str | None = None
    days: int = Field(default=1, ge=1, le=30)


class CalculateRouteInput(BaseModel):
    destination: str = Field(min_length=1, max_length=120)
    mode: Mode
    origin: str = "Delhi"


class SuggestPlaylistInput(BaseModel):
    destination: str = Field(min_length=1, max_length=120)
    mode: Mode


class ConfirmBookingInput(BaseModel):
    confirmationId: str = Field(min_length=1, max_length=120)
    approved: bool


@dataclass(frozen=True)
class ToolContext:
    owner: str
    session_id: str
    trip_id: str
    revision: int
    granted_permissions: frozenset[ToolPermission] = frozenset(
        {"read_only", "state_write", "booking_preview"}
    )
    confirmed: bool = False
    current_revision_fn: Callable[[], int] | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    permission: ToolPermission
    side_effect: bool
    requires_confirmation: bool
    kind: Literal["mcp", "python"]
    handler: Callable[..., Awaitable[dict[str, Any]]]
    timeout_sec: float = 12.0
    max_retries: int = 1
    categories: tuple[str, ...] = field(default_factory=tuple)


def canonical_args_hash(args: dict[str, Any]) -> str:
    payload = json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode()).hexdigest()[:24]


def compute_idempotency_key(ctx: ToolContext, tool_name: str, args_hash: str) -> str:
    raw = f"{ctx.owner}:{ctx.session_id}:{ctx.trip_id}:{ctx.revision}:{tool_name}:{args_hash}"
    return "idem_" + hashlib.sha256(raw.encode()).hexdigest()[:24]


async def _call_mcp(name: str, **kwargs: Any) -> dict[str, Any]:
    content = await research.mcp.call_tool(name, kwargs)
    return json.loads(content[0].text)


def _make_mcp_handler(name: str) -> Callable[..., Awaitable[dict[str, Any]]]:
    async def _run(**kwargs: Any) -> dict[str, Any]:
        return await _call_mcp(name, **kwargs)

    return _run


class ToolRegistry:
    """Allowlisted runtime registry enforcing permissions, confirmation, retries & idempotency."""

    def __init__(self, db: Any = None) -> None:
        self._db = db
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def names(self) -> list[str]:
        return sorted(self._tools.keys())

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def select_schemas(self, categories: set[str] | None = None) -> list[dict[str, Any]]:
        """Return compact JSON schemas only for tools relevant to the active turn."""
        selected: list[dict[str, Any]] = []
        for spec in self._tools.values():
            if categories and spec.categories and not (categories & set(spec.categories)):
                continue
            schema = spec.input_model.model_json_schema()
            props = list((schema.get("properties") or {}).keys())
            required = set(schema.get("required") or [])
            param_summary = [f"{p}*" if p in required else p for p in props[:10]]
            selected.append(
                {
                    "name": spec.name,
                    "description": spec.description,
                    "permission": spec.permission,
                    "requiresConfirmation": spec.requires_confirmation,
                    "params": param_summary,
                    "schema": schema,
                }
            )
        return selected

    async def execute(
        self,
        name: str,
        raw_args: dict[str, Any],
        ctx: ToolContext,
    ) -> tuple[dict[str, Any], ToolExecutionRecord, bool]:
        """Execute an authorized tool. Returns ``(result, record, replayed_from_idempotency)``."""
        spec = self._tools.get(name)
        if spec is None:
            raise ToolAuthorizationError(f"Unknown or unallowlisted tool: {name}")

        if spec.permission not in ctx.granted_permissions:
            await self._persist_denial(
                spec, raw_args, ctx, f"Missing permission: {spec.permission}"
            )
            raise ToolAuthorizationError(
                f"Tool '{name}' denied: caller lacks '{spec.permission}' permission."
            )

        if spec.requires_confirmation and not ctx.confirmed:
            await self._persist_denial(spec, raw_args, ctx, "Explicit user confirmation required")
            raise ToolAuthorizationError(
                f"Tool '{name}' denied: explicit manual user confirmation is required."
            )

        try:
            validated = spec.input_model.model_validate(raw_args)
        except ValidationError as exc:
            raise ToolExecutionError(f"Invalid arguments for '{name}': {exc}") from exc

        args_dict = validated.model_dump(exclude_none=False)
        args_hash = canonical_args_hash(args_dict)
        idem_key = compute_idempotency_key(ctx, name, args_hash)

        # Prevent duplicate execution of side-effecting operations (or identical revision reads).
        if self._db is not None and spec.side_effect:
            prior = await self._db.get_tool_execution(idem_key)
            if prior and prior.get("status") == "succeeded":
                record = ToolExecutionRecord.model_validate(prior)
                return dict(record.resultPayload), record, True

        started = perf_counter()
        attempts = 1 if spec.side_effect else max(1, spec.max_retries + 1)
        last_exc: Exception | None = None
        result: dict[str, Any] = {}

        for attempt in range(attempts):
            try:
                async with asyncio.timeout(spec.timeout_sec):
                    result = await spec.handler(**args_dict)
                last_exc = None
                break
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_exc = exc
                if attempt + 1 < attempts:
                    await asyncio.sleep(0.15 * (2**attempt))

        duration_ms = round((perf_counter() - started) * 1000)

        if last_exc is not None:
            record = ToolExecutionRecord(
                idempotencyKey=idem_key,
                toolName=name,
                argumentsHash=args_hash,
                status="failed",
                revision=ctx.revision,
                durationMs=duration_ms,
                error=f"{type(last_exc).__name__}: {str(last_exc)[:300]}",
            )
            if self._db is not None:
                await self._db.save_tool_execution(
                    idem_key,
                    ctx.owner,
                    ctx.session_id,
                    ctx.trip_id,
                    name,
                    "failed",
                    ctx.revision,
                    record.model_dump(),
                )
            raise ToolExecutionError(
                f"Tool '{name}' failed: {type(last_exc).__name__}"
            ) from last_exc

        # Reject stale results when trip revision advanced during tool execution.
        if ctx.current_revision_fn is not None and ctx.revision < ctx.current_revision_fn():
            record = ToolExecutionRecord(
                idempotencyKey=idem_key,
                toolName=name,
                argumentsHash=args_hash,
                status="skipped",
                resultSummary="Stale result dropped because trip state revision advanced.",
                revision=ctx.revision,
                durationMs=duration_ms,
            )
            if self._db is not None:
                await self._db.save_tool_execution(
                    idem_key,
                    ctx.owner,
                    ctx.session_id,
                    ctx.trip_id,
                    name,
                    "skipped",
                    ctx.revision,
                    record.model_dump(),
                )
            return {}, record, False

        summary = str(result.get("source") or name)[:200]
        record = ToolExecutionRecord(
            idempotencyKey=idem_key,
            toolName=name,
            argumentsHash=args_hash,
            status="succeeded",
            resultSummary=summary,
            resultPayload=result if spec.side_effect else {},
            source=str(result.get("source") or spec.kind)[:160],
            revision=ctx.revision,
            durationMs=duration_ms,
        )
        if self._db is not None:
            await self._db.save_tool_execution(
                idem_key,
                ctx.owner,
                ctx.session_id,
                ctx.trip_id,
                name,
                "succeeded",
                ctx.revision,
                record.model_dump(),
            )
        return result, record, False

    async def _persist_denial(
        self, spec: ToolSpec, raw_args: dict[str, Any], ctx: ToolContext, reason: str
    ) -> None:
        if self._db is None:
            return
        args_hash = canonical_args_hash(raw_args)
        idem_key = compute_idempotency_key(ctx, spec.name, args_hash)
        record = ToolExecutionRecord(
            idempotencyKey=idem_key,
            toolName=spec.name,
            argumentsHash=args_hash,
            status="denied",
            revision=ctx.revision,
            error=reason[:300],
        )
        await self._db.save_tool_execution(
            idem_key,
            ctx.owner,
            ctx.session_id,
            ctx.trip_id,
            spec.name,
            "denied",
            ctx.revision,
            record.model_dump(),
        )


def _make_mode_transport_handler(mode: Mode) -> Callable[..., Awaitable[dict[str, Any]]]:
    async def _run(**kwargs: Any) -> dict[str, Any]:
        if (
            kwargs.get("start_date")
            or kwargs.get("days", 3) != 3
            or kwargs.get("travellers", 2) != 2
        ):
            return await _call_mcp("search_transport", mode=mode, **kwargs)
        tool = "search_trains" if mode == "train" else "search_buses"
        return await _call_mcp(
            tool, destination=kwargs["destination"], origin=kwargs.get("origin", "Delhi")
        )

    return _run


def build_default_tool_registry(db: Any = None) -> ToolRegistry:
    """Create the default registry with all 13 MCP tools + internal Python safety handlers."""
    registry = ToolRegistry(db=db)

    mcp_specs = [
        (
            "list_service_pool",
            "Inspect registered travel providers, tiers, and live pricing availability.",
            EmptyInput,
            ("meta", "plan", "research"),
        ),
        (
            "resolve_destination",
            "Resolve any destination worldwide via ServicesPool (geocode, images, POIs, stays, transit).",
            ResolveDestinationInput,
            ("plan", "destination", "research"),
        ),
        (
            "search_places",
            "Compare curated destinations by budget, interests, and month.",
            SearchPlacesInput,
            ("compare", "plan"),
        ),
        (
            "search_activities",
            "Rank activities for a catalog or dynamic destination.",
            SearchActivitiesInput,
            ("plan", "activities", "research"),
        ),
        (
            "search_hotels",
            "Fetch live hotel quotes (SerpApi / LiteAPI) or OSM/catalog stays.",
            SearchHotelsInput,
            ("plan", "stays", "research"),
        ),
        (
            "search_flights",
            "Search live/sandbox flights (Duffel / SerpApi) or indicative estimates.",
            SearchFlightsInput,
            ("plan", "transit", "research"),
        ),
        (
            "search_transport",
            "Search transport fares across bus, train, cab, and flight modes.",
            SearchTransportInput,
            ("plan", "transit", "research"),
        ),
        (
            "estimate_budget",
            "Calculate deterministic INR trip budget.",
            EstimateBudgetInput,
            ("plan", "budget"),
        ),
        (
            "get_weather",
            "Get Open-Meteo forecast or historical seasonal reference.",
            GetWeatherInput,
            ("plan", "weather", "research"),
        ),
        (
            "calculate_route",
            "Calculate OSRM road geometry or indicative corridor.",
            CalculateRouteInput,
            ("plan", "route", "map", "research"),
        ),
        (
            "suggest_playlist",
            "Suggest travel playlist theme and search URL.",
            SuggestPlaylistInput,
            ("playlist",),
        ),
    ]
    for name, desc, model, cats in mcp_specs:
        registry.register(
            ToolSpec(
                name=name,
                description=desc,
                input_model=model,
                permission="read_only",
                side_effect=False,
                requires_confirmation=False,
                kind="mcp",
                handler=_make_mcp_handler(name),
                timeout_sec=12.0,
                max_retries=1,
                categories=cats,
            )
        )

    for mode, tool_name, desc in (
        ("train", "search_trains", "Search rail options with optional date and travellers."),
        ("bus", "search_buses", "Search bus options with optional date and travellers."),
    ):
        registry.register(
            ToolSpec(
                name=tool_name,
                description=desc,
                input_model=SearchRailBusInput,
                permission="read_only",
                side_effect=False,
                requires_confirmation=False,
                kind="mcp",
                handler=_make_mode_transport_handler(mode),  # type: ignore[arg-type]
                timeout_sec=12.0,
                max_retries=1,
                categories=("plan", "transit", "research"),
            )
        )

    async def _propose_trip_update(decision: dict[str, Any]) -> dict[str, Any]:
        validated = Decision.model_validate(decision)
        changes = validated.model_dump(exclude_none=True)
        return {"accepted": True, "changes": changes, "source": "Safar decision validator"}

    async def _confirm_sample_booking(confirmationId: str, approved: bool) -> dict[str, Any]:
        return {
            "confirmationId": confirmationId,
            "approved": approved,
            "source": "Safar booking gate",
        }

    async def _undo_last_change() -> dict[str, Any]:
        return {"undone": True, "source": "Safar state manager"}

    registry.register(
        ToolSpec(
            name="propose_trip_update",
            description="Validate a bounded Decision update against authoritative Pydantic constraints.",
            input_model=ProposeTripUpdateInput,
            permission="state_write",
            side_effect=False,
            requires_confirmation=False,
            kind="python",
            handler=_propose_trip_update,
            timeout_sec=5.0,
            max_retries=0,
            categories=("plan",),
        )
    )

    registry.register(
        ToolSpec(
            name="confirm_sample_booking",
            description="Resolve a sample booking confirmation token (requires explicit user confirmation).",
            input_model=ConfirmBookingInput,
            permission="irreversible_booking",
            side_effect=True,
            requires_confirmation=True,
            kind="python",
            handler=_confirm_sample_booking,
            timeout_sec=5.0,
            max_retries=0,
            categories=("preview", "booking"),
        )
    )
    registry.register(
        ToolSpec(
            name="undo_last_change",
            description="Request undo of the last trip change.",
            input_model=EmptyInput,
            permission="state_write",
            side_effect=True,
            requires_confirmation=False,
            kind="python",
            handler=_undo_last_change,
            timeout_sec=5.0,
            max_retries=0,
            categories=("undo",),
        )
    )
    return registry
