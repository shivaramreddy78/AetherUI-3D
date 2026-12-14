"""Authentication, CSRF, session, and project-isolation API tests."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import stat
import time
from http.cookies import SimpleCookie
from pathlib import Path

import pytest

from backend.core.config import Environment, Settings
from backend.main import create_app
from backend.schemas.workspace import WorkspaceCreateRequest
from backend.workspace.config import WorkspaceConfig
from backend.workspace.fs_guard import WorkspaceConflictError


async def _request(
    app: object,
    method: str,
    path: str,
    *,
    payload: object | None = None,
    cookies: dict[str, str] | None = None,
    csrf_token: str | None = None,
    client_host: str = "127.0.0.1",
) -> tuple[int, list[tuple[str, str]], dict[str, object]]:
    headers: list[tuple[bytes, bytes]] = [
        (b"host", b"testserver"),
        (b"origin", b"http://localhost:5173"),
    ]
    if cookies:
        headers.append(
            (
                b"cookie",
                "; ".join(f"{key}={value}" for key, value in cookies.items()).encode("latin1"),
            )
        )
    if csrf_token:
        headers.append((b"x-csrf-token", csrf_token.encode("latin1")))
    body = b""
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers.append((b"content-type", b"application/json"))
    headers.append((b"content-length", str(len(body)).encode("ascii")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": headers,
        "client": (client_host, 12345),
        "server": ("testserver", 80),
    }
    sent = False
    status_code = 0
    response_headers: list[tuple[str, str]] = []
    chunks: list[bytes] = []

    async def receive() -> dict[str, object]:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, object]) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])  # type: ignore[arg-type]
            response_headers.extend(
                (key.decode("latin1").lower(), value.decode("latin1"))
                for key, value in message.get("headers", [])  # type: ignore[assignment]
            )
        elif message["type"] == "http.response.body":
            chunks.append(bytes(message.get("body", b"")))  # type: ignore[arg-type]

    await app(scope, receive, send)  # type: ignore[operator]
    raw_response = b"".join(chunks)
    parsed = json.loads(raw_response.decode("utf-8")) if raw_response else {}
    return status_code, response_headers, parsed


def _update_cookies(cookies: dict[str, str], headers: list[tuple[str, str]]) -> None:
    for key, value in headers:
        if key != "set-cookie":
            continue
        parsed = SimpleCookie()
        parsed.load(value)
        for name, morsel in parsed.items():
            if morsel["max-age"] == "0":
                cookies.pop(name, None)
            else:
                cookies[name] = morsel.value


async def _csrf(app: object, cookies: dict[str, str], *, client_host: str = "127.0.0.1") -> str:
    status_code, headers, payload = await _request(
        app,
        "GET",
        "/api/v1/auth/csrf",
        cookies=cookies,
        client_host=client_host,
    )
    assert status_code == 200
    _update_cookies(cookies, headers)
    return str(payload["csrf_token"])


async def _signup(
    app: object,
    email: str,
    password: str,
    *,
    client_host: str = "127.0.0.1",
) -> tuple[dict[str, str], str, dict[str, object]]:
    cookies: dict[str, str] = {}
    csrf_token = await _csrf(app, cookies, client_host=client_host)
    status_code, headers, payload = await _request(
        app,
        "POST",
        "/api/v1/auth/signup",
        payload={"email": email, "password": password},
        cookies=cookies,
        csrf_token=csrf_token,
        client_host=client_host,
    )
    assert status_code == 201
    _update_cookies(cookies, headers)
    assert "aether_session" not in cookies
    login_status, login_headers, _ = await _request(
        app,
        "POST",
        "/api/v1/auth/login",
        payload={"email": email.strip().lower(), "password": password},
        cookies=cookies,
        csrf_token=csrf_token,
        client_host=client_host,
    )
    assert login_status == 200
    _update_cookies(cookies, login_headers)
    return cookies, cookies["aether_csrf"], payload


def _make_app(
    tmp_path: Path,
    *,
    ttl: int = 43_200,
    environment: Environment = Environment.DEVELOPMENT,
) -> object:
    return create_app(
        Settings(
            environment=environment,
            auth_database_path=tmp_path / "auth" / "accounts.sqlite3",
            auth_session_ttl_seconds=ttl,
        ),
        workspace_config=WorkspaceConfig(workspace_root_dir=tmp_path / "workspaces"),
    )


class TestAuthenticationAPI:
    def test_production_auth_cookies_are_secure_and_http_only(self, tmp_path: Path) -> None:
        async def run() -> None:
            app = _make_app(tmp_path, environment=Environment.PRODUCTION)
            cookies: dict[str, str] = {}
            csrf_token = await _csrf(app, cookies)
            status_code, headers, _ = await _request(
                app,
                "POST",
                "/api/v1/auth/signup",
                payload={"email": "secure@gmail.com", "password": "Secure-Cookie-Password1!"},
                cookies=cookies,
                csrf_token=csrf_token,
            )
            assert status_code == 201
            _update_cookies(cookies, headers)
            assert "aether_session" not in cookies
            status_code, headers, _ = await _request(
                app,
                "POST",
                "/api/v1/auth/login",
                payload={"email": "secure@gmail.com", "password": "Secure-Cookie-Password1!"},
                cookies=cookies,
                csrf_token=csrf_token,
            )
            assert status_code == 200
            session_cookie = next(value for key, value in headers if key == "set-cookie" and value.startswith("aether_session="))
            csrf_cookie = next(value for key, value in headers if key == "set-cookie" and value.startswith("aether_csrf="))
            assert "httponly" in session_cookie.lower()
            assert "secure" in session_cookie.lower()
            assert "samesite=lax" in session_cookie.lower()
            assert "secure" in csrf_cookie.lower()
            assert "samesite=strict" in csrf_cookie.lower()

        asyncio.run(run())

    def test_signup_login_duplicate_logout_and_password_hash(self, tmp_path: Path) -> None:
        asyncio.run(self._signup_login_duplicate_logout_and_password_hash(tmp_path))

    async def _signup_login_duplicate_logout_and_password_hash(self, tmp_path: Path) -> None:
        app = _make_app(tmp_path)
        cookies, csrf_token, user = await _signup(
            app,
            " Person@Gmail.com ",
            "A-Strong-Password-123!",
        )
        assert user["email"] == "person@gmail.com"
        assert "password" not in user
        assert "aether_session" in cookies

        database_path = app.state.settings.auth_database_path
        with sqlite3.connect(database_path) as connection:
            stored_hash = connection.execute(
                "SELECT password_hash FROM users WHERE email = ?",
                ("person@gmail.com",),
            ).fetchone()[0]
            assert stored_hash.startswith("scrypt$")
            assert "A-Strong-Password-123!" not in stored_hash
        assert stat.S_IMODE(database_path.stat().st_mode) == 0o600

        status_code, _, duplicate_error = await _request(
            app,
            "POST",
            "/api/v1/auth/signup",
            payload={"email": "person@gmail.com", "password": "A-Strong-Password-123!"},
            cookies=cookies,
            csrf_token=csrf_token,
        )
        assert status_code == 409
        assert duplicate_error["message"] == "An account with this email already exists."

        status_code, _, current = await _request(
            app,
            "GET",
            "/api/v1/auth/me",
            cookies=cookies,
        )
        assert status_code == 200
        assert current["id"] == user["id"]

        status_code, _, denied = await _request(
            app,
            "POST",
            "/api/v1/auth/logout",
            cookies=cookies,
            csrf_token="invalid",
        )
        assert status_code == 403
        assert denied["message"] == "CSRF validation failed."

        status_code, headers, _ = await _request(
            app,
            "POST",
            "/api/v1/auth/logout",
            cookies=cookies,
            csrf_token=csrf_token,
        )
        assert status_code == 204
        _update_cookies(cookies, headers)
        status_code, _, _ = await _request(app, "GET", "/api/v1/auth/me", cookies=cookies)
        assert status_code == 401

        fresh_cookies: dict[str, str] = {}
        fresh_csrf = await _csrf(app, fresh_cookies, client_host="127.0.0.2")
        status_code, _, login_error = await _request(
            app,
            "POST",
            "/api/v1/auth/login",
            payload={"email": "person@gmail.com", "password": "wrong-password"},
            cookies=fresh_cookies,
            csrf_token=fresh_csrf,
            client_host="127.0.0.2",
        )
        assert status_code == 401
        assert login_error["message"] == "Email or password is incorrect."

        status_code, headers, logged_in = await _request(
            app,
            "POST",
            "/api/v1/auth/login",
            payload={"email": "PERSON@gmail.com", "password": "A-Strong-Password-123!"},
            cookies=fresh_cookies,
            csrf_token=fresh_csrf,
            client_host="127.0.0.2",
        )
        assert status_code == 200
        assert logged_in["id"] == user["id"]
        _update_cookies(fresh_cookies, headers)
        status_code, _, current = await _request(
            app,
            "GET",
            "/api/v1/auth/me",
            cookies=fresh_cookies,
        )
        assert status_code == 200
        assert current["id"] == user["id"]

    def test_private_api_rejects_anonymous_and_requires_csrf(self, tmp_path: Path) -> None:
        asyncio.run(self._private_api_rejects_anonymous_and_requires_csrf(tmp_path))

    async def _private_api_rejects_anonymous_and_requires_csrf(self, tmp_path: Path) -> None:
        app = _make_app(tmp_path)
        status_code, _, _ = await _request(app, "GET", "/api/v1/workspaces")
        assert status_code == 401
        status_code, _, session = await _request(app, "GET", "/api/v1/auth/session")
        assert status_code == 200
        assert session is None

        cookies, csrf_token, _ = await _signup(app, "private@gmail.com", "Another-Strong-Password1!")
        status_code, _, _ = await _request(
            app,
            "GET",
            "/api/v1/workspaces",
            cookies=cookies,
        )
        assert status_code == 403
        status_code, _, projects = await _request(
            app,
            "GET",
            "/api/v1/workspaces",
            cookies=cookies,
            csrf_token=csrf_token,
        )
        assert status_code == 200
        assert projects["projects"] == []

    def test_sessions_expire_and_login_is_rate_limited(self, tmp_path: Path) -> None:
        asyncio.run(self._sessions_expire_and_login_is_rate_limited(tmp_path))

    async def _sessions_expire_and_login_is_rate_limited(self, tmp_path: Path) -> None:
        app = _make_app(tmp_path)
        cookies, _, _ = await _signup(app, "expiry@gmail.com", "Expire-With-A-Strong-Password1!")
        with sqlite3.connect(app.state.settings.auth_database_path) as connection:
            connection.execute("UPDATE sessions SET expires_at = ?", (int(time.time()) - 1,))
        status_code, _, _ = await _request(app, "GET", "/api/v1/auth/me", cookies=cookies)
        assert status_code == 401

        rate_app = _make_app(tmp_path / "rate")
        rate_cookies: dict[str, str] = {}
        rate_csrf = await _csrf(rate_app, rate_cookies)
        statuses: list[int] = []
        for _ in range(11):
            status_code, _, _ = await _request(
                rate_app,
                "POST",
                "/api/v1/auth/login",
                payload={"email": "missing@gmail.com", "password": "wrong-password"},
                cookies=rate_cookies,
                csrf_token=rate_csrf,
            )
            statuses.append(status_code)
        assert statuses[:10] == [401] * 10
        assert statuses[10] == 429

    def test_workspace_ownership_and_explicit_legacy_migration(self, tmp_path: Path) -> None:
        asyncio.run(self._workspace_ownership_and_explicit_legacy_migration(tmp_path))

    async def _workspace_ownership_and_explicit_legacy_migration(self, tmp_path: Path) -> None:
        app = _make_app(tmp_path)
        user_a_cookies, user_a_csrf, user_a = await _signup(
            app,
            "first@gmail.com",
            "First-User-Strong-Password1!",
            client_host="10.0.0.1",
        )
        user_b_cookies, user_b_csrf, user_b = await _signup(
            app,
            "second@gmail.com",
            "Second-User-Strong-Password1!",
            client_host="10.0.0.2",
        )
        status_code, _, project = await _request(
            app,
            "POST",
            "/api/v1/workspaces",
            payload={"name": "First user's project", "starter_template": "static_html"},
            cookies=user_a_cookies,
            csrf_token=user_a_csrf,
            client_host="10.0.0.1",
        )
        assert status_code == 201
        project_id = project["project"]["project_id"]

        status_code, _, listed = await _request(
            app,
            "GET",
            "/api/v1/workspaces",
            cookies=user_a_cookies,
            csrf_token=user_a_csrf,
            client_host="10.0.0.1",
        )
        assert status_code == 200
        assert [item["project_id"] for item in listed["projects"]] == [project_id]

        status_code, _, listed = await _request(
            app,
            "GET",
            "/api/v1/workspaces",
            cookies=user_b_cookies,
            csrf_token=user_b_csrf,
            client_host="10.0.0.2",
        )
        assert status_code == 200
        assert listed["projects"] == []
        status_code, _, _ = await _request(
            app,
            "GET",
            f"/api/v1/workspaces/{project_id}",
            cookies=user_b_cookies,
            csrf_token=user_b_csrf,
            client_host="10.0.0.2",
        )
        assert status_code == 404
        status_code, _, _ = await _request(
            app,
            "GET",
            f"/api/v1/workspaces/{project_id}/dev/plans",
            cookies=user_b_cookies,
            csrf_token=user_b_csrf,
            client_host="10.0.0.2",
        )
        assert status_code == 404

        manager = app.state.workspace_manager
        legacy = manager.create_project(WorkspaceCreateRequest(name="Legacy", starter_template="static_html"))
        legacy_id = legacy.project.project_id
        original_html = manager.read_file(legacy_id, "index.html").content
        status_code, _, listed = await _request(
            app,
            "GET",
            "/api/v1/workspaces",
            cookies=user_a_cookies,
            csrf_token=user_a_csrf,
            client_host="10.0.0.1",
        )
        assert status_code == 200
        assert legacy_id not in {item["project_id"] for item in listed["projects"]}

        manager.assign_legacy_project_owner(legacy_id, str(user_a["id"]))
        assert manager.read_file(legacy_id, "index.html").content == original_html
        status_code, _, opened = await _request(
            app,
            "GET",
            f"/api/v1/workspaces/{legacy_id}",
            cookies=user_a_cookies,
            csrf_token=user_a_csrf,
            client_host="10.0.0.1",
        )
        assert status_code == 200
        assert opened["project"]["project_id"] == legacy_id

        with pytest.raises(WorkspaceConflictError, match="already has an owner"):
            manager.assign_legacy_project_owner(legacy_id, str(user_b["id"]))
