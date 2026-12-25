"""Dedicated SQLAlchemy tables for invite-only users and revocable auth sessions.

Shares the application's SQLAlchemy engine (PostgreSQL/Supabase or SQLite) while
keeping all auth tables and queries isolated inside ``safar/auth/``.
"""

import time
from uuid import uuid4

from sqlalchemy import Boolean, Column, Integer, MetaData, String, Table, delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .security import digest_token, hash_password, verify_password

auth_meta = MetaData()

auth_users = Table(
    "auth_users",
    auth_meta,
    Column("id", String, primary_key=True),
    Column("email", String, unique=True, index=True, nullable=False),
    Column("name", String, nullable=False),
    Column("role", String, nullable=False, default="guest"),
    Column("password_hash", String, nullable=False),
    Column("is_active", Boolean, nullable=False, default=True),
    Column("created_at", Integer, nullable=False),
    Column("updated_at", Integer, nullable=False),
)

auth_sessions = Table(
    "auth_sessions",
    auth_meta,
    Column("token_hash", String, primary_key=True),
    Column("user_id", String, index=True, nullable=False),
    Column("expires_at", Integer, index=True, nullable=False),
    Column("created_at", Integer, nullable=False),
)


class AuthStore:
    """Synchronous auth repository; call via ``asyncio.to_thread`` from async handlers."""

    def __init__(self, engine) -> None:
        self.engine = engine
        self.upsert = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
        auth_meta.create_all(self.engine)
        self.cleanup()

    def cleanup(self) -> None:
        now = int(time.time())
        with self.engine.begin() as db:
            db.execute(delete(auth_sessions).where(auth_sessions.c.expires_at < now))

    def upsert_user(
        self, email: str, password: str, *, name: str = "Traveller", role: str = "guest"
    ) -> dict:
        norm_email = email.strip().lower()
        now = int(time.time())
        pw_hash = hash_password(password)
        with self.engine.begin() as db:
            existing = db.execute(
                select(auth_users.c.id).where(auth_users.c.email == norm_email)
            ).first()
            user_id = existing.id if existing else f"usr_{uuid4().hex[:16]}"
            values = dict(
                id=user_id,
                email=norm_email,
                name=name.strip() or norm_email.split("@")[0].title(),
                role=role,
                password_hash=pw_hash,
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            update_values = {
                k: v for k, v in values.items() if k not in ("id", "email", "created_at")
            }
            db.execute(
                self.upsert(auth_users)
                .values(**values)
                .on_conflict_do_update(index_elements=["email"], set_=update_values)
            )
        return {"id": user_id, "email": norm_email, "name": values["name"], "role": role}

    def list_users(self) -> list[dict]:
        with self.engine.connect() as db:
            rows = db.execute(
                select(
                    auth_users.c.id,
                    auth_users.c.email,
                    auth_users.c.name,
                    auth_users.c.role,
                    auth_users.c.is_active,
                ).order_by(auth_users.c.created_at.asc())
            ).all()
        return [
            {
                "id": r.id,
                "email": r.email,
                "name": r.name,
                "role": r.role,
                "isActive": bool(r.is_active),
            }
            for r in rows
        ]

    def delete_user(self, email: str) -> bool:
        norm_email = email.strip().lower()
        with self.engine.begin() as db:
            user = db.execute(
                select(auth_users.c.id).where(auth_users.c.email == norm_email)
            ).first()
            if not user:
                return False
            db.execute(delete(auth_sessions).where(auth_sessions.c.user_id == user.id))
            db.execute(delete(auth_users).where(auth_users.c.id == user.id))
            return True

    def verify_credentials(self, email: str, password: str) -> dict | None:
        norm_email = email.strip().lower()
        if not norm_email or not password:
            return None
        with self.engine.connect() as db:
            row = db.execute(select(auth_users).where(auth_users.c.email == norm_email)).first()
        if not row or not row.is_active:
            return None
        if not verify_password(password, row.password_hash):
            return None
        return {"id": row.id, "email": row.email, "name": row.name, "role": row.role}

    def create_session(self, user_id: str, token: str, ttl_hours: int) -> int:
        now = int(time.time())
        expires_at = now + ttl_hours * 3600
        with self.engine.begin() as db:
            db.execute(
                self.upsert(auth_sessions).values(
                    token_hash=digest_token(token),
                    user_id=user_id,
                    expires_at=expires_at,
                    created_at=now,
                )
            )
        return expires_at

    def get_session_user(self, token: str | None) -> dict | None:
        if not token:
            return None
        now = int(time.time())
        t_hash = digest_token(token)
        with self.engine.connect() as db:
            row = db.execute(
                select(
                    auth_users.c.id,
                    auth_users.c.email,
                    auth_users.c.name,
                    auth_users.c.role,
                    auth_users.c.is_active,
                    auth_sessions.c.expires_at,
                )
                .join(auth_sessions, auth_sessions.c.user_id == auth_users.c.id)
                .where(auth_sessions.c.token_hash == t_hash)
            ).first()
        if not row or not row.is_active or row.expires_at < now:
            return None
        return {"id": row.id, "email": row.email, "name": row.name, "role": row.role}

    def revoke_session(self, token: str | None) -> None:
        if not token:
            return
        with self.engine.begin() as db:
            db.execute(
                delete(auth_sessions).where(auth_sessions.c.token_hash == digest_token(token))
            )
