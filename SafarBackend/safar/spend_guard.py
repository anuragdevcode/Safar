"""Persistent daily spend, guest quota, and resource-owner guard for Sarvam API calls.

Uses the shared SQLAlchemy engine (PostgreSQL/Supabase via ``DATABASE_URL``) in
production so budgets, guest caps, and Content Studio ownership survive ephemeral
container restarts. Falls back to WAL-mode SQLite (``SafarBackend/safar_spend.sqlite``
or ``SARVAM_SPEND_DB``) for local dev and isolated tests.

Environment variables:
- ``SARVAM_DAILY_BUDGET_INR`` (default ``40.0``)
- ``GUEST_DAILY_LIMIT`` (default ``30``)
- ``SARVAM_SPEND_DB`` (optional SQLite path override)
"""

from __future__ import annotations

import os
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import (
    Column,
    Float,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    delete,
    func,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from .models import ROOT

DEFAULT_DAILY_BUDGET_INR = 40.0
DEFAULT_GUEST_DAILY_LIMIT = 30
DEFAULT_DB_FILENAME = "safar_spend.sqlite"

spend_meta = MetaData()

daily_spend_table = Table(
    "daily_spend",
    spend_meta,
    Column("day", String, primary_key=True),
    Column("bucket", String, primary_key=True),
    Column("spent_inr", Float, nullable=False, default=0.0),
    Column("calls", Integer, nullable=False, default=0),
)

guest_daily_usage_table = Table(
    "guest_daily_usage",
    spend_meta,
    Column("day", String, primary_key=True),
    Column("guest_id", String, primary_key=True),
    Column("calls", Integer, nullable=False, default=0),
    Column("spent_inr", Float, nullable=False, default=0.0),
)

resource_owners_table = Table(
    "resource_owners",
    spend_meta,
    Column("kind", String, primary_key=True),
    Column("resource_id", String, primary_key=True),
    Column("owner_user_id", String, nullable=False),
    Column("created_at", String, nullable=False),
    Index("idx_resource_owners_lookup", "kind", "owner_user_id"),
)


def _daily_budget_inr() -> float:
    raw = os.getenv("SARVAM_DAILY_BUDGET_INR", "").strip()
    if not raw:
        return DEFAULT_DAILY_BUDGET_INR
    try:
        return max(0.0, float(raw))
    except ValueError:
        return DEFAULT_DAILY_BUDGET_INR


def _guest_daily_limit() -> int:
    raw = os.getenv("GUEST_DAILY_LIMIT", "").strip()
    if not raw:
        return DEFAULT_GUEST_DAILY_LIMIT
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_GUEST_DAILY_LIMIT


def _db_path() -> Path:
    raw = os.getenv("SARVAM_SPEND_DB", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return (ROOT / DEFAULT_DB_FILENAME).resolve()


def _postgres_url() -> str | None:
    if os.getenv("SARVAM_SPEND_DB", "").strip():
        return None
    raw = os.getenv("DATABASE_URL", "").strip()
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://") and "+psycopg" not in raw:
        return "postgresql+psycopg://" + raw[len("postgresql://") :]
    if raw.startswith("postgresql+"):
        return raw
    return None


def _today_utc() -> str:
    return datetime.now(UTC).date().isoformat()


def _denied_payload(
    *,
    reason: str,
    day_key: str,
    clean_bucket: str,
    cost: float,
    budget: float,
    total_spent: float,
    clean_guest: str | None,
    guest_calls: int,
    guest_limit: int,
) -> dict:
    return {
        "allowed": False,
        "reason": reason,
        "day": day_key,
        "reset_tz": "UTC",
        "bucket": clean_bucket,
        "cost_inr": cost,
        "daily_budget_inr": budget,
        "spent_inr": round(total_spent, 4),
        "remaining_inr": round(max(0.0, budget - total_spent), 4),
        "guest_id": clean_guest,
        "guest_calls": guest_calls,
        "guest_daily_limit": guest_limit,
    }


def _allowed_payload(
    *,
    day_key: str,
    clean_bucket: str,
    cost: float,
    budget: float,
    new_total: float,
    clean_guest: str | None,
    guest_calls: int,
    guest_limit: int,
) -> dict:
    return {
        "allowed": True,
        "reason": None,
        "day": day_key,
        "reset_tz": "UTC",
        "bucket": clean_bucket,
        "cost_inr": cost,
        "daily_budget_inr": budget,
        "spent_inr": round(new_total, 4),
        "remaining_inr": round(max(0.0, budget - new_total), 4),
        "guest_id": clean_guest,
        "guest_calls": guest_calls,
        "guest_daily_limit": guest_limit,
    }


class SpendGuard:
    """Thread-safe, restart-persistent INR budget, guest cap, and resource-owner store."""

    def __init__(self, db_path: str | Path | None = None, *, engine: Engine | None = None):
        self._engine: Engine | None = engine
        self._upsert = None
        self.db_path: Path | None = None
        self._lock = threading.Lock()
        if engine is not None:
            self._upsert = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
        else:
            self.db_path = Path(db_path).expanduser().resolve() if db_path else _db_path()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        assert self.db_path is not None
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        existed = self.db_path.exists()
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=10.0,
            isolation_level=None,  # Explicit BEGIN IMMEDIATE transactions
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        if not existed:
            try:
                os.chmod(self.db_path, 0o600)
            except OSError:
                pass
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            if self._engine is not None:
                spend_meta.create_all(self._engine)
                return
            conn = self._connect()
            try:
                # Set WAL once during schema initialization rather than on every request.
                conn.execute("PRAGMA journal_mode=WAL")
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS daily_spend (
                        day TEXT NOT NULL,
                        bucket TEXT NOT NULL,
                        spent_inr REAL NOT NULL DEFAULT 0.0,
                        calls INTEGER NOT NULL DEFAULT 0,
                        PRIMARY KEY (day, bucket)
                    );
                    CREATE TABLE IF NOT EXISTS guest_daily_usage (
                        day TEXT NOT NULL,
                        guest_id TEXT NOT NULL,
                        calls INTEGER NOT NULL DEFAULT 0,
                        spent_inr REAL NOT NULL DEFAULT 0.0,
                        PRIMARY KEY (day, guest_id)
                    );
                    CREATE TABLE IF NOT EXISTS resource_owners (
                        kind TEXT NOT NULL,
                        resource_id TEXT NOT NULL,
                        owner_user_id TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        PRIMARY KEY (kind, resource_id)
                    );
                    CREATE INDEX IF NOT EXISTS idx_resource_owners_lookup
                        ON resource_owners (kind, owner_user_id);
                    """
                )
            finally:
                conn.close()

    def _lock_day_tx(self, db, day_key: str) -> None:
        if self._engine is not None and self._engine.dialect.name == "postgresql":
            db.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
                {"lock_key": f"safar_spend_guard:{day_key}"},
            )

    def check_and_record(
        self,
        bucket: str,
        cost_inr: float,
        guest_id: str | None = None,
        *,
        day: str | None = None,
    ) -> tuple[bool, dict]:
        """Atomically verify daily INR budget + guest call cap and record usage if allowed."""
        clean_bucket = (bucket or "").strip().lower()[:64]
        if not clean_bucket:
            raise ValueError("Spend bucket must be non-empty.")
        cost = round(float(cost_inr), 4)
        if cost < 0:
            raise ValueError("Cost cannot be negative.")
        clean_guest = (guest_id or "").strip()[:128] or None
        budget = _daily_budget_inr()
        guest_limit = _guest_daily_limit()
        day_key = day or _today_utc()

        if self._engine is not None:
            return self._check_and_record_engine(
                clean_bucket, cost, clean_guest, budget, guest_limit, day_key
            )

        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                total_row = conn.execute(
                    "SELECT COALESCE(SUM(spent_inr), 0.0) AS total_spent FROM daily_spend WHERE day = ?",
                    (day_key,),
                ).fetchone()
                total_spent = float(total_row["total_spent"]) if total_row else 0.0

                guest_calls = 0
                if clean_guest is not None:
                    guest_row = conn.execute(
                        "SELECT calls FROM guest_daily_usage WHERE day = ? AND guest_id = ?",
                        (day_key, clean_guest),
                    ).fetchone()
                    guest_calls = int(guest_row["calls"]) if guest_row else 0

                if cost > 0 and (total_spent + cost) > (budget + 1e-9):
                    conn.execute("ROLLBACK")
                    return False, _denied_payload(
                        reason="daily_budget_exceeded",
                        day_key=day_key,
                        clean_bucket=clean_bucket,
                        cost=cost,
                        budget=budget,
                        total_spent=total_spent,
                        clean_guest=clean_guest,
                        guest_calls=guest_calls,
                        guest_limit=guest_limit,
                    )

                if clean_guest is not None and (guest_calls + 1) > guest_limit:
                    conn.execute("ROLLBACK")
                    return False, _denied_payload(
                        reason="guest_daily_limit_exceeded",
                        day_key=day_key,
                        clean_bucket=clean_bucket,
                        cost=cost,
                        budget=budget,
                        total_spent=total_spent,
                        clean_guest=clean_guest,
                        guest_calls=guest_calls,
                        guest_limit=guest_limit,
                    )

                conn.execute(
                    """
                    INSERT INTO daily_spend (day, bucket, spent_inr, calls)
                    VALUES (?, ?, ?, 1)
                    ON CONFLICT(day, bucket) DO UPDATE SET
                        spent_inr = spent_inr + excluded.spent_inr,
                        calls = calls + 1
                    """,
                    (day_key, clean_bucket, cost),
                )
                if clean_guest is not None:
                    conn.execute(
                        """
                        INSERT INTO guest_daily_usage (day, guest_id, calls, spent_inr)
                        VALUES (?, ?, 1, ?)
                        ON CONFLICT(day, guest_id) DO UPDATE SET
                            calls = calls + 1,
                            spent_inr = spent_inr + excluded.spent_inr
                        """,
                        (day_key, clean_guest, cost),
                    )
                    guest_calls += 1

                conn.execute("COMMIT")
                return True, _allowed_payload(
                    day_key=day_key,
                    clean_bucket=clean_bucket,
                    cost=cost,
                    budget=budget,
                    new_total=total_spent + cost,
                    clean_guest=clean_guest,
                    guest_calls=guest_calls,
                    guest_limit=guest_limit,
                )
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            finally:
                conn.close()

    def _check_and_record_engine(
        self,
        clean_bucket: str,
        cost: float,
        clean_guest: str | None,
        budget: float,
        guest_limit: int,
        day_key: str,
    ) -> tuple[bool, dict]:
        assert self._engine is not None and self._upsert is not None
        with self._lock, self._engine.begin() as db:
            self._lock_day_tx(db, day_key)
            total_spent = float(
                db.scalar(
                    select(func.coalesce(func.sum(daily_spend_table.c.spent_inr), 0.0)).where(
                        daily_spend_table.c.day == day_key
                    )
                )
                or 0.0
            )
            guest_calls = 0
            if clean_guest is not None:
                guest_calls = int(
                    db.scalar(
                        select(guest_daily_usage_table.c.calls).where(
                            guest_daily_usage_table.c.day == day_key,
                            guest_daily_usage_table.c.guest_id == clean_guest,
                        )
                    )
                    or 0
                )

            if cost > 0 and (total_spent + cost) > (budget + 1e-9):
                return False, _denied_payload(
                    reason="daily_budget_exceeded",
                    day_key=day_key,
                    clean_bucket=clean_bucket,
                    cost=cost,
                    budget=budget,
                    total_spent=total_spent,
                    clean_guest=clean_guest,
                    guest_calls=guest_calls,
                    guest_limit=guest_limit,
                )
            if clean_guest is not None and (guest_calls + 1) > guest_limit:
                return False, _denied_payload(
                    reason="guest_daily_limit_exceeded",
                    day_key=day_key,
                    clean_bucket=clean_bucket,
                    cost=cost,
                    budget=budget,
                    total_spent=total_spent,
                    clean_guest=clean_guest,
                    guest_calls=guest_calls,
                    guest_limit=guest_limit,
                )

            stmt = self._upsert(daily_spend_table).values(
                day=day_key, bucket=clean_bucket, spent_inr=cost, calls=1
            )
            db.execute(
                stmt.on_conflict_do_update(
                    index_elements=["day", "bucket"],
                    set_={
                        "spent_inr": daily_spend_table.c.spent_inr + stmt.excluded.spent_inr,
                        "calls": daily_spend_table.c.calls + 1,
                    },
                )
            )
            if clean_guest is not None:
                g_stmt = self._upsert(guest_daily_usage_table).values(
                    day=day_key, guest_id=clean_guest, calls=1, spent_inr=cost
                )
                db.execute(
                    g_stmt.on_conflict_do_update(
                        index_elements=["day", "guest_id"],
                        set_={
                            "calls": guest_daily_usage_table.c.calls + 1,
                            "spent_inr": guest_daily_usage_table.c.spent_inr
                            + g_stmt.excluded.spent_inr,
                        },
                    )
                )
                guest_calls += 1

            return True, _allowed_payload(
                day_key=day_key,
                clean_bucket=clean_bucket,
                cost=cost,
                budget=budget,
                new_total=total_spent + cost,
                clean_guest=clean_guest,
                guest_calls=guest_calls,
                guest_limit=guest_limit,
            )

    def refund(
        self,
        bucket: str,
        cost_inr: float,
        guest_id: str | None = None,
        *,
        day: str | None = None,
    ) -> None:
        """Atomically release a provisional spend/quota charge after a non-billable failure."""
        clean_bucket = (bucket or "").strip().lower()[:64]
        cost = round(max(0.0, float(cost_inr)), 4)
        if not clean_bucket:
            return
        clean_guest = (guest_id or "").strip()[:128] or None
        day_key = day or _today_utc()

        if self._engine is not None:
            with self._lock, self._engine.begin() as db:
                self._lock_day_tx(db, day_key)
                row = db.execute(
                    select(daily_spend_table.c.spent_inr, daily_spend_table.c.calls).where(
                        daily_spend_table.c.day == day_key,
                        daily_spend_table.c.bucket == clean_bucket,
                    )
                ).first()
                if row is not None:
                    db.execute(
                        update(daily_spend_table)
                        .where(
                            daily_spend_table.c.day == day_key,
                            daily_spend_table.c.bucket == clean_bucket,
                        )
                        .values(
                            spent_inr=round(max(0.0, float(row.spent_inr) - cost), 4),
                            calls=max(0, int(row.calls) - 1),
                        )
                    )
                if clean_guest is not None:
                    g_row = db.execute(
                        select(
                            guest_daily_usage_table.c.calls,
                            guest_daily_usage_table.c.spent_inr,
                        ).where(
                            guest_daily_usage_table.c.day == day_key,
                            guest_daily_usage_table.c.guest_id == clean_guest,
                        )
                    ).first()
                    if g_row is not None:
                        db.execute(
                            update(guest_daily_usage_table)
                            .where(
                                guest_daily_usage_table.c.day == day_key,
                                guest_daily_usage_table.c.guest_id == clean_guest,
                            )
                            .values(
                                calls=max(0, int(g_row.calls) - 1),
                                spent_inr=round(max(0.0, float(g_row.spent_inr) - cost), 4),
                            )
                        )
            return

        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    UPDATE daily_spend
                    SET spent_inr = MAX(0.0, ROUND(spent_inr - ?, 4)),
                        calls = MAX(0, calls - 1)
                    WHERE day = ? AND bucket = ?
                    """,
                    (cost, day_key, clean_bucket),
                )
                if clean_guest is not None:
                    conn.execute(
                        """
                        UPDATE guest_daily_usage
                        SET calls = MAX(0, calls - 1),
                            spent_inr = MAX(0.0, ROUND(spent_inr - ?, 4))
                        WHERE day = ? AND guest_id = ?
                        """,
                        (cost, day_key, clean_guest),
                    )
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            finally:
                conn.close()

    def get_spend_status(self, *, day: str | None = None) -> dict:
        """Return today's cumulative spend breakdown across buckets and active guests."""
        day_key = day or _today_utc()
        budget = _daily_budget_inr()
        guest_limit = _guest_daily_limit()

        if self._engine is not None:
            with self._engine.connect() as db:
                rows = db.execute(
                    select(
                        daily_spend_table.c.bucket,
                        daily_spend_table.c.spent_inr,
                        daily_spend_table.c.calls,
                    )
                    .where(daily_spend_table.c.day == day_key)
                    .order_by(daily_spend_table.c.bucket)
                ).all()
                active_guests = int(
                    db.scalar(
                        select(func.count())
                        .select_from(guest_daily_usage_table)
                        .where(
                            guest_daily_usage_table.c.day == day_key,
                            guest_daily_usage_table.c.calls > 0,
                        )
                    )
                    or 0
                )
            rows_data = [(str(r.bucket), float(r.spent_inr), int(r.calls)) for r in rows]
        else:
            with self._lock:
                conn = self._connect()
                try:
                    rows = conn.execute(
                        "SELECT bucket, spent_inr, calls FROM daily_spend WHERE day = ? ORDER BY bucket",
                        (day_key,),
                    ).fetchall()
                    guest_row = conn.execute(
                        "SELECT COUNT(*) AS cnt FROM guest_daily_usage WHERE day = ? AND calls > 0",
                        (day_key,),
                    ).fetchone()
                finally:
                    conn.close()
            rows_data = [(str(r["bucket"]), float(r["spent_inr"]), int(r["calls"])) for r in rows]
            active_guests = int(guest_row["cnt"]) if guest_row else 0

        buckets: dict[str, dict[str, float | int]] = {}
        total_spent = 0.0
        total_calls = 0
        for bucket_name, raw_spent, calls in rows_data:
            spent = round(raw_spent, 4)
            buckets[bucket_name] = {"spent_inr": spent, "calls": calls}
            total_spent += spent
            total_calls += calls

        return {
            "day": day_key,
            "reset_tz": "UTC",
            "daily_budget_inr": budget,
            "spent_inr": round(total_spent, 4),
            "remaining_inr": round(max(0.0, budget - total_spent), 4),
            "total_calls": total_calls,
            "guest_daily_limit": guest_limit,
            "active_guests": active_guests,
            "buckets": buckets,
        }

    def record_resource_owner(self, kind: str, resource_id: str, owner_user_id: str) -> None:
        """Persist ``(kind, resource_id) -> owner_user_id`` ownership (never overwrites an existing owner)."""
        clean_kind = (kind or "").strip().lower()[:32]
        clean_id = (resource_id or "").strip()[:128]
        clean_owner = (owner_user_id or "").strip()[:128]
        if not clean_kind or not clean_id or not clean_owner:
            raise ValueError("kind, resource_id, and owner_user_id must be non-empty.")
        now = datetime.now(UTC).isoformat()

        if self._engine is not None:
            assert self._upsert is not None
            with self._lock, self._engine.begin() as db:
                db.execute(
                    self._upsert(resource_owners_table)
                    .values(
                        kind=clean_kind,
                        resource_id=clean_id,
                        owner_user_id=clean_owner,
                        created_at=now,
                    )
                    .on_conflict_do_nothing(index_elements=["kind", "resource_id"])
                )
            return

        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO resource_owners (kind, resource_id, owner_user_id, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(kind, resource_id) DO NOTHING
                    """,
                    (clean_kind, clean_id, clean_owner, now),
                )
            finally:
                conn.close()

    def get_resource_owner(self, kind: str, resource_id: str) -> str | None:
        """Return the recorded owner_user_id for ``(kind, resource_id)``, or None if untracked."""
        clean_kind = (kind or "").strip().lower()[:32]
        clean_id = (resource_id or "").strip()[:128]
        if not clean_kind or not clean_id:
            return None

        if self._engine is not None:
            with self._engine.connect() as db:
                owner = db.scalar(
                    select(resource_owners_table.c.owner_user_id).where(
                        resource_owners_table.c.kind == clean_kind,
                        resource_owners_table.c.resource_id == clean_id,
                    )
                )
            return str(owner) if owner else None

        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT owner_user_id FROM resource_owners WHERE kind = ? AND resource_id = ?",
                    (clean_kind, clean_id),
                ).fetchone()
            finally:
                conn.close()
        return str(row["owner_user_id"]) if row else None

    def list_owned_resources(self, kind: str, owner_user_id: str) -> set[str]:
        """Return all resource IDs of ``kind`` owned by ``owner_user_id``."""
        clean_kind = (kind or "").strip().lower()[:32]
        clean_owner = (owner_user_id or "").strip()[:128]
        if not clean_kind or not clean_owner:
            return set()

        if self._engine is not None:
            with self._engine.connect() as db:
                rows = db.scalars(
                    select(resource_owners_table.c.resource_id).where(
                        resource_owners_table.c.kind == clean_kind,
                        resource_owners_table.c.owner_user_id == clean_owner,
                    )
                ).all()
            return {str(r) for r in rows}

        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT resource_id FROM resource_owners WHERE kind = ? AND owner_user_id = ?",
                    (clean_kind, clean_owner),
                ).fetchall()
            finally:
                conn.close()
        return {str(row["resource_id"]) for row in rows}

    def delete_resource_owner(self, kind: str, resource_id: str) -> None:
        """Remove an ownership record after the upstream resource is deleted."""
        clean_kind = (kind or "").strip().lower()[:32]
        clean_id = (resource_id or "").strip()[:128]
        if not clean_kind or not clean_id:
            return

        if self._engine is not None:
            with self._lock, self._engine.begin() as db:
                db.execute(
                    delete(resource_owners_table).where(
                        resource_owners_table.c.kind == clean_kind,
                        resource_owners_table.c.resource_id == clean_id,
                    )
                )
            return

        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "DELETE FROM resource_owners WHERE kind = ? AND resource_id = ?",
                    (clean_kind, clean_id),
                )
            finally:
                conn.close()


_GUARD_LOCK = threading.Lock()
_DEFAULT_GUARD: SpendGuard | None = None
_DEFAULT_ENGINE: Engine | None = None
_OWNS_DEFAULT_ENGINE = False


def configure_default_engine(engine: Engine | None) -> None:
    """Bind the default guard to a shared SQLAlchemy engine (e.g. Postgres in production)."""
    global _DEFAULT_ENGINE, _DEFAULT_GUARD, _OWNS_DEFAULT_ENGINE
    with _GUARD_LOCK:
        if _OWNS_DEFAULT_ENGINE and _DEFAULT_ENGINE is not None and _DEFAULT_ENGINE is not engine:
            _DEFAULT_ENGINE.dispose()
        _DEFAULT_ENGINE = engine
        _OWNS_DEFAULT_ENGINE = False
        _DEFAULT_GUARD = SpendGuard(engine=engine) if engine is not None else None


def _get_default_guard() -> SpendGuard:
    global _DEFAULT_GUARD, _DEFAULT_ENGINE, _OWNS_DEFAULT_ENGINE
    with _GUARD_LOCK:
        if _DEFAULT_ENGINE is not None and not os.getenv("SARVAM_SPEND_DB", "").strip():
            if _DEFAULT_GUARD is None or _DEFAULT_GUARD._engine is not _DEFAULT_ENGINE:
                _DEFAULT_GUARD = SpendGuard(engine=_DEFAULT_ENGINE)
            return _DEFAULT_GUARD
        pg_url = _postgres_url()
        if pg_url is not None:
            if _DEFAULT_GUARD is None or _DEFAULT_GUARD._engine is None:
                _DEFAULT_ENGINE = create_engine(pg_url, pool_pre_ping=True)
                _OWNS_DEFAULT_ENGINE = True
                _DEFAULT_GUARD = SpendGuard(engine=_DEFAULT_ENGINE)
            return _DEFAULT_GUARD
        target = _db_path()
        if _DEFAULT_GUARD is None or _DEFAULT_GUARD._engine is not None or _DEFAULT_GUARD.db_path != target:
            _DEFAULT_GUARD = SpendGuard(target)
        return _DEFAULT_GUARD


def reset_default_guard() -> None:
    """Clear the cached module-level guard (used by tests and shutdown)."""
    global _DEFAULT_GUARD, _DEFAULT_ENGINE, _OWNS_DEFAULT_ENGINE
    with _GUARD_LOCK:
        if _OWNS_DEFAULT_ENGINE and _DEFAULT_ENGINE is not None:
            _DEFAULT_ENGINE.dispose()
        _DEFAULT_GUARD = None
        _DEFAULT_ENGINE = None
        _OWNS_DEFAULT_ENGINE = False


def check_and_record(
    bucket: str,
    cost_inr: float,
    guest_id: str | None = None,
    *,
    day: str | None = None,
) -> tuple[bool, dict]:
    """Check daily budget & guest cap and record usage atomically."""
    return _get_default_guard().check_and_record(bucket, cost_inr, guest_id=guest_id, day=day)


def refund(
    bucket: str,
    cost_inr: float,
    guest_id: str | None = None,
    *,
    day: str | None = None,
) -> None:
    """Release a provisional spend/quota charge after a non-billable failure."""
    _get_default_guard().refund(bucket, cost_inr, guest_id=guest_id, day=day)


def get_spend_status() -> dict:
    """Return current UTC-day spend summary."""
    return _get_default_guard().get_spend_status()


def record_resource_owner(kind: str, resource_id: str, owner_user_id: str) -> None:
    """Record ownership for a Content Studio voice or dubbing job."""
    _get_default_guard().record_resource_owner(kind, resource_id, owner_user_id)


def get_resource_owner(kind: str, resource_id: str) -> str | None:
    """Look up the recorded owner of a Content Studio voice or dubbing job."""
    return _get_default_guard().get_resource_owner(kind, resource_id)


def list_owned_resources(kind: str, owner_user_id: str) -> set[str]:
    """List resource IDs owned by ``owner_user_id`` for ``kind``."""
    return _get_default_guard().list_owned_resources(kind, owner_user_id)


def delete_resource_owner(kind: str, resource_id: str) -> None:
    """Delete a Content Studio resource ownership record after deletion."""
    _get_default_guard().delete_resource_owner(kind, resource_id)
