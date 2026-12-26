"""SQLite-backed daily spend and guest quota guard for Sarvam API calls.

Persists across process restarts using WAL-mode SQLite and atomic ``BEGIN IMMEDIATE``
transactions so concurrent requests cannot overshoot daily caps.

Environment variables:
- ``SARVAM_DAILY_BUDGET_INR`` (default ``40.0``)
- ``GUEST_DAILY_LIMIT`` (default ``30``)
- ``SARVAM_SPEND_DB`` (optional path override; defaults to ``SafarBackend/safar_spend.sqlite``)
"""

from __future__ import annotations

import os
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from .models import ROOT

DEFAULT_DAILY_BUDGET_INR = 40.0
DEFAULT_GUEST_DAILY_LIMIT = 30
DEFAULT_DB_FILENAME = "safar_spend.sqlite"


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


def _today_utc() -> str:
    return datetime.now(UTC).date().isoformat()


class SpendGuard:
    """Thread-safe, restart-persistent SQLite daily INR budget and guest call guard."""

    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path).expanduser().resolve() if db_path else _db_path()
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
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
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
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
                    """
                )
            finally:
                conn.close()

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
                    return False, {
                        "allowed": False,
                        "reason": "daily_budget_exceeded",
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

                if clean_guest is not None and (guest_calls + 1) > guest_limit:
                    conn.execute("ROLLBACK")
                    return False, {
                        "allowed": False,
                        "reason": "guest_daily_limit_exceeded",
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
                new_total = total_spent + cost
                return True, {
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
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT bucket, spent_inr, calls FROM daily_spend WHERE day = ? ORDER BY bucket",
                    (day_key,),
                ).fetchall()
                guest_row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM guest_daily_usage WHERE day = ?",
                    (day_key,),
                ).fetchone()
            finally:
                conn.close()

        buckets: dict[str, dict[str, float | int]] = {}
        total_spent = 0.0
        total_calls = 0
        for row in rows:
            spent = round(float(row["spent_inr"]), 4)
            calls = int(row["calls"])
            buckets[str(row["bucket"])] = {"spent_inr": spent, "calls": calls}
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
            "active_guests": int(guest_row["cnt"]) if guest_row else 0,
            "buckets": buckets,
        }


_GUARD_LOCK = threading.Lock()
_DEFAULT_GUARD: SpendGuard | None = None


def _get_default_guard() -> SpendGuard:
    global _DEFAULT_GUARD
    target = _db_path()
    with _GUARD_LOCK:
        if _DEFAULT_GUARD is None or _DEFAULT_GUARD.db_path != target:
            _DEFAULT_GUARD = SpendGuard(target)
        return _DEFAULT_GUARD


def reset_default_guard() -> None:
    """Clear the cached module-level guard (used by tests)."""
    global _DEFAULT_GUARD
    with _GUARD_LOCK:
        _DEFAULT_GUARD = None


def check_and_record(
    bucket: str,
    cost_inr: float,
    guest_id: str | None = None,
) -> tuple[bool, dict]:
    """Check daily budget & guest cap and record usage atomically in SQLite."""
    return _get_default_guard().check_and_record(bucket, cost_inr, guest_id=guest_id)


def get_spend_status() -> dict:
    """Return current UTC-day spend summary from SQLite."""
    return _get_default_guard().get_spend_status()
