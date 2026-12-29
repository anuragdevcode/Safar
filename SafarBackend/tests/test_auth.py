"""Tests for the isolated invite-only auth module (safar/auth/)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from safar.auth import (
    AuthStore,
    hash_password,
    reset_rate_limits,
    verify_password,
)
from safar.auth.store import auth_users
from safar.main import app
from safar.storage import Store


@pytest.fixture(autouse=True)
def _reset_auth_env(tmp_path, monkeypatch):
    reset_rate_limits()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/auth.sqlite")
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("AUTH_ADMIN_EMAIL", "owner@safar.com")
    monkeypatch.setenv("AUTH_ADMIN_PASSWORD", "Owner@2026!")
    monkeypatch.setenv("AUTH_OWNER_NAME", "Owner")
    monkeypatch.setenv("AUTH_CONTACT_HINT", "DM Owner for access.")
    monkeypatch.delenv("SAFAR_ENABLE_SARVAM", raising=False)
    monkeypatch.setenv("SAFAR_LIVE_RESEARCH", "false")


def test_password_hashing_uses_salted_scrypt():
    h1 = hash_password("Secret@123")
    h2 = hash_password("Secret@123")
    assert h1.startswith("scrypt$")
    assert h1 != h2  # Unique per-user random salt
    assert verify_password("Secret@123", h1) is True
    assert verify_password("wrong", h1) is False
    assert verify_password("Secret@123", "plaintext") is False


def test_routes_protected_and_signup_disabled():
    with TestClient(app) as client:
        # Public endpoints remain reachable.
        assert client.get("/health").status_code == 200
        assert client.get("/api/languages").status_code == 200
        me = client.get("/api/auth/me").json()
        assert me["authenticated"] is False
        assert me["authRequired"] is True
        assert me["signupEnabled"] is False
        assert me["contactHint"] == "DM Owner for access."

        # Protected REST routes return 401 before login.
        assert (
            client.post(
                "/api/sessions",
                json={
                    "snapshot": {"sessionId": "pending", "stateRevision": 1, "trip": {"id": "t"}}
                },
            ).status_code
            == 401
        )
        assert client.get("/api/workspace").status_code == 401
        assert client.get("/api/services").status_code == 401
        assert (
            client.post("/api/voice/speak", json={"text": "Hi", "language": "en-IN"}).status_code
            == 401
        )

        # Protected WebSockets close with 1008 before login.
        for path in ("/ws/safar?sessionId=s1", "/ws/voice?sessionId=s1"):
            with pytest.raises(WebSocketDisconnect) as exc_info:
                with client.websocket_connect(path):
                    pass
            assert exc_info.value.code == 1008

        # Public signup/register endpoints are hard-blocked.
        assert (
            client.post("/api/auth/signup", json={"email": "x@y.com", "password": "pw"}).status_code
            == 403
        )
        assert (
            client.post(
                "/api/auth/register", json={"email": "x@y.com", "password": "pw"}
            ).status_code
            == 403
        )


def test_login_sets_secure_cookie_unlocks_api_and_logout_revokes():
    with TestClient(app) as client:
        # Password in DB must never be plaintext.
        with app.state.db.engine.connect() as db:
            row = db.execute(
                select(auth_users).where(auth_users.c.email == "owner@safar.com")
            ).first()
            assert row is not None
            assert row.password_hash.startswith("scrypt$")
            assert "Owner@2026!" not in row.password_hash

        # Wrong password gives generic 401.
        bad = client.post(
            "/api/auth/login",
            json={"email": "owner@safar.com", "password": "wrong"},
        )
        assert bad.status_code == 401
        assert bad.json()["detail"] == "Invalid email or password."

        # Valid login over simulated HTTPS reverse proxy sets HttpOnly, SameSite=Strict, Secure cookie.
        ok = client.post(
            "/api/auth/login",
            headers={"x-forwarded-proto": "https"},
            json={"email": "owner@safar.com", "password": "Owner@2026!"},
        )
        assert ok.status_code == 200
        set_cookie = ok.headers.get("set-cookie", "").lower()
        assert "httponly" in set_cookie
        assert "samesite=strict" in set_cookie
        assert "secure" in set_cookie

        # Re-login over local HTTP so TestClient sends cookie back over http://testserver.
        ok_local = client.post(
            "/api/auth/login",
            json={"email": "owner@safar.com", "password": "Owner@2026!"},
        )
        assert ok_local.status_code == 200
        assert client.get("/api/auth/me").json()["authenticated"] is True

        # Protected APIs now succeed.
        created = client.post(
            "/api/sessions",
            json={
                "snapshot": {"sessionId": "pending", "stateRevision": 1, "trip": {"id": "auth-t"}}
            },
        )
        assert created.status_code == 200
        sid = created.json()["sessionId"]
        with client.websocket_connect(f"/ws/voice?sessionId={sid}") as ws:
            assert ws.receive_json()["type"] == "ready"

        # Logout revokes session server-side immediately.
        assert client.post("/api/auth/logout").status_code == 200
        assert client.get("/api/auth/me").json()["authenticated"] is False
        assert client.get("/api/workspace").status_code == 401


def test_login_rate_limiting():
    with TestClient(app) as client:
        statuses = [
            client.post(
                "/api/auth/login",
                json={"email": "owner@safar.com", "password": f"bad_{i}"},
            ).status_code
            for i in range(9)
        ]
        assert 429 in statuses


def test_auth_store_cli_lifecycle(tmp_path):
    store = Store()
    auth = AuthStore(store.engine)
    auth.upsert_user("judge@safar.com", "Judge@2026!", name="Judge", role="guest")
    assert len(auth.list_users()) >= 1
    assert auth.verify_credentials("judge@safar.com", "Judge@2026!") is not None
    assert auth.delete_user("judge@safar.com") is True
    assert auth.verify_credentials("judge@safar.com", "Judge@2026!") is None
    store.engine.dispose()


def test_logout_clears_workspace_and_isolates_auth_users():
    with TestClient(app) as client:
        g1 = client.post("/api/auth/guest")
        assert g1.status_code == 200
        g1_id = g1.json()["user"]["id"]
        s1 = client.post(
            "/api/sessions",
            json={"snapshot": {"sessionId": "pending", "stateRevision": 1, "trip": {"id": "t1"}}},
        )
        assert s1.status_code == 200
        sid1 = s1.json()["sessionId"]
        assert (
            client.put(
                "/api/trips/t1",
                json={"id": "t1", "destinationId": "rishikesh"},
            ).status_code
            == 200
        )

        # Logout must clear both auth and workspace cookies.
        out = client.post("/api/auth/logout")
        assert out.status_code == 200
        cleared = "\n".join(out.headers.get_list("set-cookie")).lower()
        assert "safar_auth=" in cleared
        assert "safar_workspace=" in cleared

        # Even if a client replays Guest 1's old workspace cookie as Guest 2,
        # auth-bound ownership prevents cross-user access.
        g2 = client.post("/api/auth/guest")
        assert g2.status_code == 200
        assert g2.json()["user"]["id"] != g1_id
        assert client.get("/api/workspace").json()["trips"] == []
        assert client.get(f"/api/sessions/{sid1}/snapshot").status_code == 404


def test_mcp_requires_auth_or_bearer_token_when_auth_enabled(monkeypatch):
    with TestClient(app) as client:
        # Without auth cookie or SAFAR_MCP_TOKEN -> 401.
        denied = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        assert denied.status_code == 401

        # With configured bearer token -> 200 (wrong token -> 401).
        monkeypatch.setenv("SAFAR_MCP_TOKEN", "secret-mcp-token-xyz")
        assert (
            client.post(
                "/api/mcp",
                headers={"Authorization": "Bearer wrong-token"},
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            ).status_code
            == 401
        )
        ok = client.post(
            "/api/mcp",
            headers={"Authorization": "Bearer secret-mcp-token-xyz"},
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        )
        assert ok.status_code == 200
        assert ok.json()["result"] == {}

        # Logged-in session cookie also works without bearer token.
        monkeypatch.delenv("SAFAR_MCP_TOKEN", raising=False)
        assert client.post("/api/auth/guest").status_code == 200
        ok_cookie = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "ping"})
        assert ok_cookie.status_code == 200


def test_origin_rejects_spoofed_host_and_forwarded_proto(monkeypatch):
    from starlette.requests import Request

    from safar import main as main_mod

    monkeypatch.setenv("SAFAR_ORIGINS", "https://safar.example")
    scope = {
        "type": "http",
        "method": "POST",
        "scheme": "http",
        "path": "/api/intents",
        "headers": [
            (b"origin", b"https://attacker.example"),
            (b"host", b"attacker.example"),
            (b"x-forwarded-proto", b"https"),
        ],
        "server": ("127.0.0.1", 8000),
    }
    assert main_mod._is_origin_allowed("https://attacker.example", Request(scope)) is False


def test_auth_cleanup_prunes_guests_skips_guest_scrypt_and_revokes_prior_session():
    import time

    from sqlalchemy import update

    from safar.auth.router import _LOGIN_ATTEMPTS, _MAX_RATE_LIMIT_KEYS, _check_login_rate_limit
    from safar.auth.store import auth_sessions

    with TestClient(app) as client:
        # Guest account uses unusable password sentinel (no wasted scrypt hash).
        assert client.post("/api/auth/guest").status_code == 200
        with app.state.db.engine.connect() as db:
            guest_row = db.execute(
                select(auth_users).where(auth_users.c.role == "guest")
            ).first()
            assert guest_row is not None
            assert guest_row.password_hash == "!"

        # Login revokes previous safar_auth token and admin list supports limit/offset.
        prev_tok = client.cookies.get("safar_auth")
        assert prev_tok
        assert (
            client.post(
                "/api/auth/login",
                json={"email": "owner@safar.com", "password": "Owner@2026!"},
            ).status_code
            == 200
        )
        assert app.state.auth.get_session_user(prev_tok) is None
        limited = client.get("/api/auth/admin/users?limit=1&offset=0").json()["users"]
        assert len(limited) == 1

        # Cleanup prunes expired guest users past the 1h grace window, keeping owner.
        old_ts = int(time.time()) - 7200
        with app.state.db.engine.begin() as db:
            db.execute(
                update(auth_sessions)
                .where(auth_sessions.c.user_id == guest_row.id)
                .values(expires_at=old_ts)
            )
            db.execute(
                update(auth_users)
                .where(auth_users.c.id == guest_row.id)
                .values(created_at=old_ts)
            )
        app.state.auth.cleanup()
        with app.state.db.engine.connect() as db:
            remaining_emails = {
                r.email for r in db.execute(select(auth_users.c.email)).all()
            }
        assert "owner@safar.com" in remaining_emails
        assert guest_row.email not in remaining_emails

    # Rate-limit dict stays bounded under rotating keys.
    for i in range(_MAX_RATE_LIMIT_KEYS + 50):
        _check_login_rate_limit(("ip", f"10.0.0.{i}"), 10)
    assert len(_LOGIN_ATTEMPTS) <= _MAX_RATE_LIMIT_KEYS


