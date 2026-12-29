"""Non-blocking background job queue delegating deep work directly to ``safar.agent.Agent``."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import UTC, datetime
from time import perf_counter
from typing import Any
from uuid import uuid4

from ..agent import Agent
from ..models import Intent, RequestTurn, Snapshot

logger = logging.getLogger("safar.voice_harness.jobs")

DeepRunner = Callable[[str, str, Callable[[dict[str, Any]], Awaitable[None]]], Awaitable[str]]


MAX_RETAINED_JOBS = 25


class JobManager:
    """Queues async Safar Agent turns without blocking the fast conversational voice loop."""

    def __init__(
        self,
        *,
        on_update: Callable[[dict[str, Any]], Awaitable[None]],
        on_complete: Callable[[dict[str, Any]], Awaitable[None]],
        on_agent_event: Callable[[dict[str, Any]], Awaitable[None]],
        on_snapshot_updated: Callable[[dict[str, Any]], None] | None = None,
        before_deep_job: Callable[[], Awaitable[None]] | None = None,
        active_registry: dict[str, tuple] | None = None,
        runner: DeepRunner | None = None,
        db: Any = None,
        ai: Any = None,
        session_id: str | None = None,
        user: str | None = None,
    ) -> None:
        self._on_update = on_update
        self._on_complete = on_complete
        self._on_agent_event = on_agent_event
        self._on_snapshot_updated = on_snapshot_updated
        self._before_deep_job = before_deep_job
        self._active_registry = active_registry
        self._runner = runner
        self._db = db
        self._ai = ai
        self._session_id = session_id
        self._user = user
        self._jobs: dict[str, dict[str, Any]] = {}
        self._completed_total = 0
        self._tasks: set[asyncio.Task] = set()
        self._closed = False

    def _prune_jobs(self) -> None:
        finished = [
            jid
            for jid, info in self._jobs.items()
            if info.get("status") in ("completed", "failed")
        ]
        excess = len(finished) - MAX_RETAINED_JOBS
        for jid in finished[: max(0, excess)]:
            self._jobs.pop(jid, None)

    def enqueue(
        self,
        prompt: str,
        *,
        language: str | None = None,
        is_hinglish: bool = False,
    ) -> dict[str, Any]:
        job_id = f"job_{uuid4().hex[:8]}"
        job: dict[str, Any] = {
            "jobId": job_id,
            "status": "queued",
            "prompt": prompt,
            "startedAt": datetime.now(UTC).isoformat(),
            "canvasMessageSent": False,
        }
        self._jobs[job_id] = job
        task = asyncio.create_task(
            self._execute(job_id, prompt, language=language, is_hinglish=is_hinglish)
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return dict(job)

    async def _execute(
        self,
        job_id: str,
        prompt: str,
        *,
        language: str | None = None,
        is_hinglish: bool = False,
    ) -> None:
        started = perf_counter()
        job = self._jobs[job_id]
        if not self._closed:
            await self._on_update(dict(job))

        job["status"] = "running"
        if not self._closed:
            await self._on_update(dict(job))

        try:
            if self._runner is not None:
                summary = await self._runner(job_id, prompt, self._on_agent_event)
                canvas_sent = False
            else:
                summary, canvas_sent = await self._run_safar_agent(
                    job_id, prompt, language=language, is_hinglish=is_hinglish
                )
            job["status"] = "completed"
            self._completed_total += 1
            job["completedAt"] = datetime.now(UTC).isoformat()
            job["durationMs"] = round((perf_counter() - started) * 1000)
            job["canvasMessageSent"] = canvas_sent
            job["result"] = {"summary": summary}
        except asyncio.CancelledError:
            # Keep JobStatus wire-compatible while marking superseded cancellations cleanly.
            job["status"] = "failed"
            job["cancelled"] = True
            job["completedAt"] = datetime.now(UTC).isoformat()
            job["durationMs"] = round((perf_counter() - started) * 1000)
            job["error"] = "Superseded by newer request"
            if not self._closed:
                await self._on_update(dict(job))
            raise
        except Exception as exc:
            logger.warning("Voice deep job %s failed (%s)", job_id, type(exc).__name__)
            err_msg = f"Safar could not finish that update ({type(exc).__name__})."
            job["status"] = "failed"
            job["completedAt"] = datetime.now(UTC).isoformat()
            job["durationMs"] = round((perf_counter() - started) * 1000)
            job["error"] = err_msg
            if not self._closed:
                await self._on_agent_event(
                    {
                        "eventId": f"err_{job_id}",
                        "sessionId": self._session_id or "voice",
                        "turnId": f"vt_{job_id}",
                        "timestamp": datetime.now(UTC).isoformat(),
                        "type": "agent.error",
                        "source": "agent",
                        "code": "voice_job_failed",
                        "message": err_msg,
                        "retryable": True,
                    }
                )

        if not self._closed:
            await self._on_update(dict(job))
            await self._on_complete(dict(job))
        self._prune_jobs()

    async def _run_safar_agent(
        self,
        job_id: str,
        prompt: str,
        *,
        language: str | None = None,
        is_hinglish: bool = False,
    ) -> tuple[str, bool]:
        if self._db is None or not self._session_id or not self._user:
            raise RuntimeError("No Safar session attached to voice job manager.")
        if self._before_deep_job is not None:
            await self._before_deep_job()
        raw_snap = await self._db.session(self._session_id, self._user)
        if not raw_snap:
            raise RuntimeError("Safar session expired.")
        snapshot = Snapshot.model_validate(raw_snap)
        intent = Intent(
            intentId=f"vint_{job_id}",
            sessionId=snapshot.sessionId,
            turnId=f"vt_{job_id}",
            stateRevision=snapshot.stateRevision,
            type="user.voice",
            payload={"text": prompt[:2000], "source": "voice"},
        )
        frame = RequestTurn(intent=intent, snapshot=snapshot)
        spoken_summary = ""
        canvas_message_sent = False

        async def forward(evt: dict[str, Any]) -> None:
            nonlocal spoken_summary, canvas_message_sent
            if evt.get("type") == "agent.message.complete":
                spoken_summary = str(evt.get("text") or "").strip()
                canvas_message_sent = True
            if not self._closed:
                await self._on_agent_event(evt)

        agent = Agent(
            frame,
            self._db,
            self._ai,
            forward,
            owner=self._user,
            voice_language=language,
            is_hinglish=is_hinglish,
        )
        my_task = asyncio.current_task()
        if self._active_registry is not None and my_task is not None:
            prior = self._active_registry.get(self._session_id)
            if prior and prior[2] is not my_task:
                prior[2].cancel()
            self._active_registry[self._session_id] = (
                intent.turnId,
                intent.stateRevision,
                my_task,
                intent.intentId,
            )
        try:
            async with asyncio.timeout(45):
                await agent.run()
            await self._db.finish(intent, agent.events, frame.snapshot.trip.id, agent.history)
            if agent.last_snapshot and self._on_snapshot_updated is not None:
                self._on_snapshot_updated(agent.last_snapshot)
            return spoken_summary or "I've updated your trip plan.", canvas_message_sent
        except asyncio.CancelledError:
            with suppress(Exception):
                await agent.mark_interrupted("Superseded by newer request")
            raise
        finally:
            if (
                self._active_registry is not None
                and my_task is not None
                and self._active_registry.get(self._session_id, (None, None, None, None))[2]
                is my_task
            ):
                self._active_registry.pop(self._session_id, None)

    def counts(self) -> tuple[int, int]:
        active = sum(1 for j in self._jobs.values() if j["status"] in ("queued", "running"))
        return active, self._completed_total

    def clear(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        self._jobs.clear()
        self._completed_total = 0

    async def close(self) -> None:
        self._closed = True
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task
        self._jobs.clear()
