"""Runtime-enforced tool registry supporting FastMCP tools, Python handlers, and lifecycle hooks.

Markdown documentation (``TOOLS.md``) is descriptive only — every permission check,
confirmation requirement, taint gate, PreToolUse/PostToolUse hook, Pydantic argument
validation, timeout, transient-only retry, idempotency deduplication, secret redaction,
and stale-revision check executes here in Python at runtime.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..models import Category, Decision, Mode, Trip
from . import research
from .compaction import prune_tool_output
from .guardrails import redact_secrets
from .schemas import ToolExecutionRecord, ToolPermission

logger = logging.getLogger("safar.agent.tools")


class ToolAuthorizationError(PermissionError):
    """Raised when a tool call lacks required permissions, confirmation, or PreToolUse approval."""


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
    # True once untrusted external data entered the turn (enforced in PreToolUse taint checks).
    tainted: bool = False
    turn_id: str = ""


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


@dataclass(frozen=True)
class HookDecision:
    allow: bool = True
    reason: str = ""
    modified_args: dict[str, Any] | None = None
    modified_result: dict[str, Any] | None = None


PreToolHook = Callable[[ToolSpec, dict[str, Any], ToolContext], Awaitable[HookDecision | None]]
PostToolHook = Callable[
    [ToolSpec, dict[str, Any], dict[str, Any], ToolContext],
    Awaitable[HookDecision | None],
]


def _is_transient_error(exc: Exception) -> bool:
    """Retry only transient network/timeout/rate-limit/5xx errors — never deterministic bugs."""
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return True
    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code == 429 or code >= 500
    return False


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
    """Allowlisted runtime registry enforcing permissions, hooks, retries & idempotency."""

    def __init__(self, db: Any = None) -> None:
        self._db = db
        self._tools: dict[str, ToolSpec] = {}
        self._pre_hooks: list[PreToolHook] = []
        self._post_hooks: list[PostToolHook] = []
        self._idem_locks: dict[str, tuple[asyncio.Lock, int]] = {}

    @asynccontextmanager
    async def _acquire_idem_lock(self, key: str):
        lock, waiters = self._idem_locks.get(key, (asyncio.Lock(), 0))
        self._idem_locks[key] = (lock, waiters + 1)
        try:
            async with lock:
                yield
        finally:
            cur_lock, cur_waiters = self._idem_locks[key]
            if cur_waiters <= 1:
                self._idem_locks.pop(key, None)
            else:
                self._idem_locks[key] = (cur_lock, cur_waiters - 1)

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def register_pre_hook(self, hook: PreToolHook) -> None:
        self._pre_hooks.append(hook)

    def register_post_hook(self, hook: PostToolHook) -> None:
        self._post_hooks.append(hook)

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
            reason = (
                "Tainted session requires explicit manual user confirmation"
                if ctx.tainted
                else "Explicit user confirmation required"
            )
            await self._persist_denial(spec, raw_args, ctx, reason)
            raise ToolAuthorizationError(
                f"Tool '{name}' denied: explicit manual user confirmation is required."
            )

        # Validate input schema before PreToolUse hooks receive normalized args.
        try:
            validated = spec.input_model.model_validate(raw_args)
        except ValidationError as exc:
            raise ToolExecutionError(f"Invalid arguments for '{name}': {exc}") from exc

        args_dict = validated.model_dump(exclude_none=False)

        # Run composable PreToolUse hooks (policy guards, argument transforms, loop breakers).
        for hook in self._pre_hooks:
            decision = await hook(spec, args_dict, ctx)
            if decision is None:
                continue
            if not decision.allow:
                reason = redact_secrets(decision.reason or "Blocked by PreToolUse hook")[0]
                await self._persist_denial(spec, args_dict, ctx, reason)
                raise ToolAuthorizationError(f"Tool '{name}' blocked by policy hook: {reason}")
            if decision.modified_args is not None:
                try:
                    args_dict = spec.input_model.model_validate(decision.modified_args).model_dump(
                        exclude_none=False
                    )
                except ValidationError as exc:
                    raise ToolExecutionError(
                        f"PreToolUse hook produced invalid arguments for '{name}': {exc}"
                    ) from exc

        args_hash = canonical_args_hash(args_dict)
        idem_key = compute_idempotency_key(ctx, name, args_hash)

        if spec.side_effect and self._db is not None:
            async with self._acquire_idem_lock(idem_key):
                return await self._execute_locked(spec, name, args_dict, args_hash, idem_key, ctx)
        return await self._execute_locked(spec, name, args_dict, args_hash, idem_key, ctx)

    async def _execute_locked(
        self,
        spec: ToolSpec,
        name: str,
        args_dict: dict[str, Any],
        args_hash: str,
        idem_key: str,
        ctx: ToolContext,
    ) -> tuple[dict[str, Any], ToolExecutionRecord, bool]:
        # Prevent duplicate execution of side-effecting operations.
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
                if attempt + 1 < attempts and _is_transient_error(exc):
                    await asyncio.sleep(0.15 * (2**attempt))
                else:
                    break

        duration_ms = round((perf_counter() - started) * 1000)

        if last_exc is not None:
            safe_err = redact_secrets(f"{type(last_exc).__name__}: {str(last_exc)}")[0][:300]
            record = ToolExecutionRecord(
                idempotencyKey=idem_key,
                toolName=name,
                argumentsHash=args_hash,
                status="failed",
                revision=ctx.revision,
                durationMs=duration_ms,
                error=safe_err[:400],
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

        # Run composable PostToolUse hooks (output sanitization, provenance checks, telemetry).
        for hook in self._post_hooks:
            decision = await hook(spec, args_dict, result, ctx)
            if decision is None:
                continue
            if not decision.allow:
                reason = redact_secrets(decision.reason or "Rejected by PostToolUse hook")[0]
                await self._persist_denial(spec, args_dict, ctx, reason)
                raise ToolAuthorizationError(f"Tool '{name}' output blocked by hook: {reason}")
            if decision.modified_result is not None:
                result = decision.modified_result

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

        pruned_summary, _facts = prune_tool_output(name, result, max_tokens=160)
        summary = redact_secrets(pruned_summary or str(result.get("source") or name))[0][:600]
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
            error=redact_secrets(reason[:300])[0],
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
