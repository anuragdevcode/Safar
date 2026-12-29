"""Small transactional repository. All blocking DB work runs outside the event loop."""

import asyncio
import os
import time
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Column,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    delete,
    event,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .models import ROOT

meta = MetaData()
sessions = Table(
    "sessions",
    meta,
    Column("id", String, primary_key=True),
    Column("owner", String, index=True),
    Column("revision", Integer),
    Column("snapshot", JSON),
    Column("updated", Integer, index=True),
)
turns = Table(
    "turns",
    meta,
    Column("session", String, primary_key=True),
    Column("intent", String, primary_key=True),
    Column("events", JSON),
    Column("created", Integer, index=True),
)
conversations = Table(
    "conversations",
    meta,
    Column("session", String, primary_key=True),
    Column("trip", String, primary_key=True),
    Column("history", JSON, nullable=False),
    Column("updated", Integer, index=True),
)
docs = Table(
    "workspace",
    meta,
    Column("owner", String, primary_key=True),
    Column("id", String, primary_key=True),
    Column("document", JSON),
    Column("updated", Integer),
)
previews = Table(
    "previews",
    meta,
    Column("session", String, primary_key=True),
    Column("token", String),
    Column("selection", JSON),
    Column("preview", JSON),
    Column("expires", Integer),
    Column("reference", String),
)
destinations = Table(
    "destinations",
    meta,
    Column("id", String, primary_key=True),
    Column("profile", JSON, nullable=False),
    Column("updated", Integer, index=True),
)
# Authoritative agent harness tables (isolated per owner; PostgreSQL/Supabase compatible).
agent_user_profiles = Table(
    "agent_user_profiles",
    meta,
    Column("owner", String, primary_key=True),
    Column("data", JSON, nullable=False),
    Column("revision", Integer, nullable=False, default=1),
    Column("updated", Integer, index=True),
)
agent_goals = Table(
    "agent_goals",
    meta,
    Column("owner", String, primary_key=True),
    Column("trip_id", String, primary_key=True),
    Column("task_id", String, nullable=False),
    Column("data", JSON, nullable=False),
    Column("revision", Integer, nullable=False, default=1),
    Column("updated", Integer, index=True),
)
agent_progress = Table(
    "agent_progress",
    meta,
    Column("owner", String, primary_key=True),
    Column("session_id", String, primary_key=True),
    Column("trip_id", String, primary_key=True),
    Column("task_id", String, nullable=False),
    Column("data", JSON, nullable=False),
    Column("revision", Integer, nullable=False, default=1),
    Column("updated", Integer, index=True),
)
agent_tool_executions = Table(
    "agent_tool_executions",
    meta,
    Column("idempotency_key", String, primary_key=True),
    Column("owner", String, index=True, nullable=False),
    Column("session_id", String, index=True, nullable=False),
    Column("trip_id", String, index=True, nullable=False),
    Column("tool_name", String, nullable=False),
    Column("status", String, nullable=False),
    Column("revision", Integer, nullable=False, default=1),
    Column("data", JSON, nullable=False),
    Column("created", Integer, index=True),
)
agent_evidence = Table(
    "agent_evidence",
    meta,
    Column("evidence_id", String, primary_key=True),
    Column("owner", String, index=True, nullable=False),
    Column("session_id", String, index=True, nullable=False),
    Column("trip_id", String, index=True, nullable=False),
    Column("tool_name", String, nullable=False),
    Column("revision", Integer, nullable=False, default=1),
    Column("data", JSON, nullable=False),
    Column("created", Integer, index=True),
)
# Supplementary-only memory (summaries/notes). Deleting rows here never affects authoritative state.
agent_memories = Table(
    "agent_memories",
    meta,
    Column("memory_id", String, primary_key=True),
    Column("owner", String, index=True, nullable=False),
    Column("trip_id", String, index=True, nullable=False),
    Column("kind", String, nullable=False),
    Column("content", String, nullable=False),
    Column("revision", Integer, nullable=False, default=1),
    Column("created", Integer, index=True),
)


def background(fn):
    async def run(*args, **kwargs):
        return await asyncio.to_thread(fn, *args, **kwargs)

    return run


PRICING_TTL_SECONDS = 1800  # 30-min default freshness window for live/sandbox pricing.
MAX_PRICING_TTL_SECONDS = 48 * 3600  # Reject untrusted far-future expiry timestamps.


def is_pricing_fresh(profile: dict | None, *, now_epoch: float | None = None) -> bool:
    """Return True only when a dynamic destination's pricing TTL has not expired."""
    if not isinstance(profile, dict):
        return False
    if not profile.get("isDynamic"):
        return True
    now = time.time() if now_epoch is None else now_epoch
    expires_raw = profile.get("pricingExpiresAt")
    if isinstance(expires_raw, str) and expires_raw.strip():
        try:
            dt = datetime.fromisoformat(expires_raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            ts = dt.timestamp()
            return now < ts <= (now + MAX_PRICING_TTL_SECONDS)
        except ValueError:
            return False
    # Fall back to newest retrievedAt across pricingSummary / options if no explicit expiry.
    stamps: list[float] = []
    summary = profile.get("pricingSummary")
    if isinstance(summary, dict):
        for entry in summary.values():
            if isinstance(entry, dict) and isinstance(entry.get("retrievedAt"), str):
                try:
                    dt = datetime.fromisoformat(entry["retrievedAt"].replace("Z", "+00:00"))
                    stamps.append((dt if dt.tzinfo else dt.replace(tzinfo=UTC)).timestamp())
                except ValueError:
                    pass
    for key in ("transportOptions", "stayOptions"):
        for item in profile.get(key) or []:
            if not isinstance(item, dict):
                continue
            prov = item.get("provenance") if isinstance(item.get("provenance"), dict) else {}
            raw_ts = prov.get("retrievedAt") or item.get("retrievedAt")
            if isinstance(raw_ts, str):
                try:
                    dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
                    stamps.append((dt if dt.tzinfo else dt.replace(tzinfo=UTC)).timestamp())
                except ValueError:
                    pass
    if not stamps:
        return False
    return (max(stamps) + PRICING_TTL_SECONDS) > now


def selection(t):
    return t.model_dump(
        exclude={
            "customItinerary",
            "candidateDestinationIds",
            "savedExperienceIds",
            "dismissedExperienceIds",
        }
    )


class Store:
    def __init__(self):
        db_url = os.getenv("DATABASE_URL", "").strip()
        if db_url.startswith("postgres://"):
            db_url = "postgresql+psycopg://" + db_url[len("postgres://") :]
        elif db_url.startswith("postgresql://") and "+psycopg" not in db_url:
            db_url = "postgresql+psycopg://" + db_url[len("postgresql://") :]
        if not db_url:
            path = ROOT / "safar.sqlite"
            path.touch(mode=0o600, exist_ok=True)
            path.chmod(0o600)
            db_url = f"sqlite:///{path}"
        self.engine = create_engine(db_url, pool_pre_ping=True)
        if self.engine.dialect.name == "sqlite":
            @event.listens_for(self.engine, "connect")
            def _configure_sqlite(dbapi_conn, _conn_record):
                cursor = dbapi_conn.cursor()
                try:
                    cursor.execute("PRAGMA busy_timeout=5000")
                    cursor.execute("PRAGMA journal_mode=WAL")
                finally:
                    cursor.close()
        self.upsert = pg_insert if self.engine.dialect.name == "postgresql" else sqlite_insert
        meta.create_all(self.engine)
        self.cleanup()

    def cleanup(self):
        with self.engine.begin() as db:
            now = int(time.time())
            db.execute(delete(sessions).where(sessions.c.updated < now - 86400))
            db.execute(delete(conversations).where(conversations.c.updated < now - 86400))
            db.execute(delete(turns).where(turns.c.created < now - 86400))
            db.execute(delete(previews).where(previews.c.expires < now - 86400))
            db.execute(delete(destinations).where(destinations.c.updated < now - 86400 * 30))
            db.execute(
                delete(agent_tool_executions).where(
                    agent_tool_executions.c.created < now - 86400 * 30
                )
            )
            db.execute(delete(agent_evidence).where(agent_evidence.c.created < now - 86400 * 30))
            db.execute(delete(agent_memories).where(agent_memories.c.created < now - 86400 * 30))

    @background
    def create(self, owner, snap):
        sid = "sess_" + uuid4().hex
        with self.engine.begin() as db:
            db.execute(
                insert(sessions).values(
                    id=sid,
                    owner=owner,
                    revision=snap.stateRevision,
                    snapshot={**snap.model_dump(), "sessionId": sid},
                    updated=int(time.time()),
                )
            )
        return sid

    @background
    def session(self, sid, owner):
        with self.engine.connect() as db:
            return db.scalar(
                select(sessions.c.snapshot).where(
                    sessions.c.id == sid,
                    sessions.c.owner == owner,
                    sessions.c.updated > time.time() - 86400,
                )
            )

    @background
    def sync(self, snap, owner: str | None = None):
        conditions = [
            sessions.c.id == snap.sessionId,
            sessions.c.revision <= snap.stateRevision,
        ]
        if owner is not None:
            conditions.append(sessions.c.owner == owner)
        with self.engine.begin() as db:
            result = db.execute(
                update(sessions)
                .where(*conditions)
                .values(
                    snapshot=snap.model_dump(),
                    revision=snap.stateRevision,
                    updated=int(time.time()),
                )
            )
            return result.rowcount == 1

    @background
    def replay(self, i):
        with self.engine.connect() as db:
            return db.scalar(
                select(turns.c.events).where(
                    turns.c.session == i.sessionId, turns.c.intent == i.intentId
                )
            )

    @background
    def history(self, snapshot):
        with self.engine.connect() as db:
            history = db.scalar(
                select(conversations.c.history).where(
                    conversations.c.session == snapshot.sessionId,
                    conversations.c.trip == snapshot.trip.id,
                    conversations.c.updated > time.time() - 86400,
                )
            )
        if history:
            return history
        # Saved trips may be opened in a fresh session. Never import system instructions.
        turns = snapshot.recentConversation
        return [
            message.model_dump()
            for a, b in zip(turns, turns[1:], strict=False)
            if a.role == "user" and b.role == "safar"
            for message in (a, b)
        ]

    @background
    def finish(self, i, events, trip_id=None, history=None):
        with self.engine.begin() as db:
            inserted = db.execute(
                self.upsert(turns)
                .values(
                    session=i.sessionId,
                    intent=i.intentId,
                    events=events,
                    created=int(time.time()),
                )
                .on_conflict_do_nothing()
            )

            # Commit a full exchange and its replay record together, exactly once.
            if not inserted.rowcount or history is None or not trip_id:
                return
            reply = next(
                (e["text"] for e in reversed(events) if e["type"] == "agent.message.complete"), None
            )
            if not reply or i.type not in ("user.message", "user.voice"):
                return
            messages = [
                *history,
                {"role": "user", "text": (i.unfinished + " " + i.payload["text"]).strip()[-2000:]},
                {"role": "safar", "text": reply},
            ]
            values = dict(history=messages[-24:], updated=int(time.time()))
            db.execute(
                self.upsert(conversations)
                .values(session=i.sessionId, trip=trip_id, **values)
                .on_conflict_do_update(index_elements=["session", "trip"], set_=values)
            )

    @background
    def issue(self, sid, t, preview):
        token = uuid4().hex
        data = dict(
            token=token,
            selection=selection(t),
            preview=preview,
            expires=int(time.time()) + 600,
            reference=None,
        )
        with self.engine.begin() as db:
            db.execute(
                self.upsert(previews)
                .values(session=sid, **data)
                .on_conflict_do_update(index_elements=["session"], set_=data)
            )
        return token

    @background
    def respond(self, sid, token, t, approved):
        with self.engine.begin() as db:
            query = (
                (previews.c.session == sid)
                & (previews.c.token == token)
                & (previews.c.expires >= int(time.time()))
                & previews.c.reference.is_(None)
            )
            row = db.execute(select(previews).where(query)).first()
            if not row or row.selection != selection(t):
                return None
            ref = "SAMPLE-" + uuid4().hex[:10].upper() if approved else "rejected"
            # Single-use token even under simultaneous confirmation attempts.
            if db.execute(update(previews).where(query).values(reference=ref)).rowcount != 1:
                return None
            return ref

    @background
    def documents(self, owner):
        with self.engine.connect() as db:
            return dict(
                db.execute(
                    select(docs.c.id, docs.c.document)
                    .where(docs.c.owner == owner)
                    .order_by(docs.c.updated.desc())
                ).all()
            )

    @background
    def save(self, owner, key, value):
        with self.engine.begin() as db:
            if value is None:
                db.execute(delete(docs).where(docs.c.owner == owner, docs.c.id == key))
            else:
                data = dict(document=value, updated=int(time.time()))
                db.execute(
                    self.upsert(docs)
                    .values(owner=owner, id=key, **data)
                    .on_conflict_do_update(index_elements=["owner", "id"], set_=data)
                )

    @background
    def save_destination(self, profile: dict):
        key = profile.get("id")
        if not isinstance(key, str) or not key:
            return
        copy = dict(profile)
        copy.setdefault("cachedAt", datetime.now(UTC).isoformat())
        with self.engine.begin() as db:
            data = dict(profile=copy, updated=int(time.time()))
            db.execute(
                self.upsert(destinations)
                .values(id=key, **data)
                .on_conflict_do_update(index_elements=["id"], set_=data)
            )

    @background
    def load_destination(self, dest_id: str):
        with self.engine.connect() as db:
            return db.scalar(
                select(destinations.c.profile).where(
                    destinations.c.id == dest_id,
                    destinations.c.updated > time.time() - 86400 * 30,
                )
            )

    @background
    def load_destinations(self):
        with self.engine.connect() as db:
            return list(
                db.scalars(
                    select(destinations.c.profile).where(
                        destinations.c.updated > time.time() - 86400 * 30
                    )
                ).all()
            )

    @background
    def load_user_state(self, owner: str):
        with self.engine.connect() as db:
            return db.scalar(
                select(agent_user_profiles.c.data).where(agent_user_profiles.c.owner == owner)
            )

    @background
    def save_user_state(self, owner: str, data: dict, revision: int):
        with self.engine.begin() as db:
            values = dict(data=data, revision=revision, updated=int(time.time()))
            db.execute(
                self.upsert(agent_user_profiles)
                .values(owner=owner, **values)
                .on_conflict_do_update(
                    index_elements=["owner"],
                    set_=values,
                    where=agent_user_profiles.c.revision <= revision,
                )
            )

    @background
    def load_goal(self, owner: str, trip_id: str):
        with self.engine.connect() as db:
            return db.scalar(
                select(agent_goals.c.data).where(
                    agent_goals.c.owner == owner,
                    agent_goals.c.trip_id == trip_id,
                )
            )

    @background
    def save_goal(self, owner: str, trip_id: str, task_id: str, data: dict, revision: int):
        with self.engine.begin() as db:
            values = dict(task_id=task_id, data=data, revision=revision, updated=int(time.time()))
            db.execute(
                self.upsert(agent_goals)
                .values(owner=owner, trip_id=trip_id, **values)
                .on_conflict_do_update(
                    index_elements=["owner", "trip_id"],
                    set_=values,
                    where=agent_goals.c.revision <= revision,
                )
            )

    @background
    def load_progress(self, owner: str, session_id: str, trip_id: str):
        with self.engine.connect() as db:
            return db.scalar(
                select(agent_progress.c.data).where(
                    agent_progress.c.owner == owner,
                    agent_progress.c.session_id == session_id,
                    agent_progress.c.trip_id == trip_id,
                )
            )

    @background
    def save_progress(
        self, owner: str, session_id: str, trip_id: str, task_id: str, data: dict, revision: int
    ):
        with self.engine.begin() as db:
            values = dict(task_id=task_id, data=data, revision=revision, updated=int(time.time()))
            db.execute(
                self.upsert(agent_progress)
                .values(owner=owner, session_id=session_id, trip_id=trip_id, **values)
                .on_conflict_do_update(
                    index_elements=["owner", "session_id", "trip_id"],
                    set_=values,
                    where=agent_progress.c.revision <= revision,
                )
            )

    @background
    def get_tool_execution(self, idempotency_key: str):
        with self.engine.connect() as db:
            return db.scalar(
                select(agent_tool_executions.c.data).where(
                    agent_tool_executions.c.idempotency_key == idempotency_key
                )
            )

    @background
    def save_tool_execution(
        self,
        idempotency_key: str,
        owner: str,
        session_id: str,
        trip_id: str,
        tool_name: str,
        status: str,
        revision: int,
        data: dict,
    ):
        with self.engine.begin() as db:
            values = dict(
                owner=owner,
                session_id=session_id,
                trip_id=trip_id,
                tool_name=tool_name,
                status=status,
                revision=revision,
                data=data,
                created=int(time.time()),
            )
            db.execute(
                self.upsert(agent_tool_executions)
                .values(idempotency_key=idempotency_key, **values)
                .on_conflict_do_update(index_elements=["idempotency_key"], set_=values)
            )

    @background
    def list_tool_executions(self, owner: str, session_id: str, trip_id: str, limit: int = 30):
        with self.engine.connect() as db:
            return list(
                db.scalars(
                    select(agent_tool_executions.c.data)
                    .where(
                        agent_tool_executions.c.owner == owner,
                        agent_tool_executions.c.session_id == session_id,
                        agent_tool_executions.c.trip_id == trip_id,
                    )
                    .order_by(agent_tool_executions.c.created.desc())
                    .limit(limit)
                ).all()
            )

    @background
    def save_evidence(
        self,
        evidence_id: str,
        owner: str,
        session_id: str,
        trip_id: str,
        tool_name: str,
        revision: int,
        data: dict,
    ):
        with self.engine.begin() as db:
            values = dict(
                owner=owner,
                session_id=session_id,
                trip_id=trip_id,
                tool_name=tool_name,
                revision=revision,
                data=data,
                created=int(time.time()),
            )
            db.execute(
                self.upsert(agent_evidence)
                .values(evidence_id=evidence_id, **values)
                .on_conflict_do_update(
                    index_elements=["evidence_id"],
                    set_=values,
                    where=agent_evidence.c.revision <= revision,
                )
            )

    @background
    def list_evidence(self, owner: str, trip_id: str, limit: int = 40):
        with self.engine.connect() as db:
            return list(
                db.scalars(
                    select(agent_evidence.c.data)
                    .where(
                        agent_evidence.c.owner == owner,
                        agent_evidence.c.trip_id == trip_id,
                    )
                    .order_by(agent_evidence.c.revision.desc(), agent_evidence.c.created.desc())
                    .limit(limit)
                ).all()
            )

    @background
    def save_memory(
        self,
        memory_id: str,
        owner: str,
        trip_id: str,
        kind: str,
        content: str,
        revision: int,
    ):
        with self.engine.begin() as db:
            values = dict(
                owner=owner,
                trip_id=trip_id,
                kind=kind,
                content=content,
                revision=revision,
                created=int(time.time()),
            )
            db.execute(
                self.upsert(agent_memories)
                .values(memory_id=memory_id, **values)
                .on_conflict_do_update(index_elements=["memory_id"], set_=values)
            )

    @background
    def list_memories(self, owner: str, trip_id: str, limit: int = 12):
        with self.engine.connect() as db:
            rows = db.execute(
                select(
                    agent_memories.c.memory_id,
                    agent_memories.c.owner,
                    agent_memories.c.trip_id,
                    agent_memories.c.kind,
                    agent_memories.c.content,
                    agent_memories.c.revision,
                    agent_memories.c.created,
                )
                .where(
                    agent_memories.c.owner == owner,
                    agent_memories.c.trip_id == trip_id,
                )
                .order_by(agent_memories.c.created.desc())
                .limit(limit)
            ).all()
            return [
                {
                    "memoryId": r.memory_id,
                    "owner": r.owner,
                    "tripId": r.trip_id,
                    "kind": r.kind,
                    "content": r.content,
                    "revision": r.revision,
                    "createdAt": str(r.created),
                }
                for r in rows
            ]

    @background
    def delete_trip_memories(self, owner: str, trip_id: str) -> int:
        with self.engine.begin() as db:
            res = db.execute(
                delete(agent_memories).where(
                    agent_memories.c.owner == owner,
                    agent_memories.c.trip_id == trip_id,
                )
            )
            return int(res.rowcount or 0)
