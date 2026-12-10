"""Explicit auth dependency overrides for legacy endpoint integration tests."""

from __future__ import annotations

from datetime import UTC, datetime

from backend.auth.dependencies import get_current_user, require_csrf, require_owned_project
from backend.auth.store import AuthUser

_TEST_USER = AuthUser(
    id="integration-test-user",
    email="integration-test@example.test",
    created_at_utc=datetime.now(UTC).isoformat(),
)


def use_test_auth_overrides(app: object) -> None:
    """Keep non-auth API tests focused while auth-specific tests exercise real enforcement."""
    app.dependency_overrides[get_current_user] = lambda: _TEST_USER  # type: ignore[attr-defined]
    app.dependency_overrides[require_csrf] = lambda: None  # type: ignore[attr-defined]
    app.dependency_overrides[require_owned_project] = lambda: None  # type: ignore[attr-defined]

