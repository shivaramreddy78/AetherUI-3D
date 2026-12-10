"""FastAPI dependencies for session authentication and project authorization."""

from __future__ import annotations

import hmac
import time

from fastapi import Depends, HTTPException, Request, status

from backend.api.deps import get_settings, get_workspace_manager
from backend.auth.security import token_digest
from backend.auth.store import AuthSession, AuthStore, AuthUser
from backend.core.config import Settings
from backend.workspace.storage import WorkspaceManager

SESSION_COOKIE = "aether_session"
CSRF_COOKIE = "aether_csrf"


def get_auth_store(request: Request) -> AuthStore:
    return request.app.state.auth_store


def _validate_origin(request: Request, settings: Settings) -> None:
    origin = request.headers.get("origin")
    if not origin:
        return
    normalized_origin = origin.rstrip("/")
    request_origin = f"{request.url.scheme}://{request.url.netloc}"
    allowed_origins = {item.rstrip("/") for item in settings.cors_origins}
    if normalized_origin != request_origin and normalized_origin not in allowed_origins:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Request origin is not allowed.")


def require_anonymous_csrf(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    _validate_origin(request, settings)
    cookie_token = request.cookies.get(CSRF_COOKIE, "")
    header_token = request.headers.get("x-csrf-token", "")
    if not cookie_token or not header_token or not hmac.compare_digest(cookie_token, header_token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed.")


def get_current_session(
    request: Request,
    store: AuthStore = Depends(get_auth_store),
) -> AuthSession:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    session = store.get_session(token_digest(raw_token), now=int(time.time()))
    if session is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session is invalid or expired.")
    return session


def get_current_user(session: AuthSession = Depends(get_current_session)) -> AuthUser:
    return session.user


def require_csrf(
    request: Request,
    session: AuthSession = Depends(get_current_session),
    settings: Settings = Depends(get_settings),
) -> None:
    _validate_origin(request, settings)
    cookie_token = request.cookies.get(CSRF_COOKIE, "")
    header_token = request.headers.get("x-csrf-token", "")
    if (
        not cookie_token
        or not header_token
        or not hmac.compare_digest(cookie_token, header_token)
        or not hmac.compare_digest(token_digest(cookie_token), session.csrf_token_hash)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed.")


def require_owned_project(
    project_id: str,
    user: AuthUser = Depends(get_current_user),
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> None:
    manager.assert_project_owner(project_id, user.id)

