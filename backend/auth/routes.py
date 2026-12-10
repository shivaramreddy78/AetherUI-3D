"""Account creation, login, logout, and current-session endpoints."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from backend.api.deps import get_settings
from backend.auth.dependencies import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    get_auth_store,
    get_current_session,
    require_anonymous_csrf,
    require_csrf,
)
from backend.auth.security import hash_password, new_token, token_digest, verify_password
from backend.auth.store import (
    AuthSession,
    AuthStore,
    AuthUser,
    DuplicateAccountError,
)
from backend.core.config import Environment, Settings
from backend.core.security import RateLimitExceededError
from backend.schemas.auth import AuthCsrfResponse, AuthRegistration, AuthCredentials, AuthUserResponse

router = APIRouter(prefix="/auth", tags=["authentication"])
_DUMMY_PASSWORD_HASH = hash_password("unavailable-account-password")


def _secure_cookie(settings: Settings) -> bool:
    return settings.environment in {Environment.STAGING, Environment.PRODUCTION}


def _user_response(user: AuthUser) -> AuthUserResponse:
    return AuthUserResponse(
        id=user.id,
        email=user.email,
        created_at_utc=user.created_at_utc,
    )


def _rate_limit(request: Request, store: AuthStore) -> None:
    host = request.client.host if request.client and request.client.host else "unknown"
    if not store.consume_auth_attempt(
        host,
        now=int(time.time()),
        max_requests=10,
        window_seconds=900,
    ):
        raise RateLimitExceededError("Authentication rate limit exceeded. Please retry later.")


def _set_session_cookies(
    response: Response,
    *,
    session_token: str,
    csrf_token: str,
    settings: Settings,
) -> None:
    secure = _secure_cookie(settings)
    response.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=settings.auth_session_ttl_seconds,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf_token,
        max_age=settings.auth_session_ttl_seconds,
        httponly=False,
        secure=secure,
        samesite="strict",
        path="/",
    )


def _issue_session(
    user: AuthUser,
    *,
    response: Response,
    store: AuthStore,
    settings: Settings,
) -> None:
    session_token = new_token()
    csrf_token = new_token()
    expires_at = int(time.time()) + settings.auth_session_ttl_seconds
    store.create_session(
        token_hash=token_digest(session_token),
        user_id=user.id,
        csrf_token_hash=token_digest(csrf_token),
        expires_at=expires_at,
    )
    _set_session_cookies(
        response,
        session_token=session_token,
        csrf_token=csrf_token,
        settings=settings,
    )


@router.get("/csrf", response_model=AuthCsrfResponse)
def csrf_token_endpoint(response: Response, settings: Settings = Depends(get_settings)) -> AuthCsrfResponse:
    """Issue a short-lived double-submit token for anonymous auth form requests."""
    csrf_token = new_token()
    response.set_cookie(
        CSRF_COOKIE,
        csrf_token,
        max_age=900,
        httponly=False,
        secure=_secure_cookie(settings),
        samesite="strict",
        path="/",
    )
    return AuthCsrfResponse(csrf_token=csrf_token)


@router.post(
    "/signup",
    response_model=AuthUserResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_anonymous_csrf)],
)
def signup_endpoint(
    payload: AuthRegistration,
    request: Request,
    response: Response,
    store: AuthStore = Depends(get_auth_store),
    settings: Settings = Depends(get_settings),
) -> AuthUserResponse:
    _rate_limit(request, store)
    try:
        user = store.create_user(payload.email, hash_password(payload.password))
    except DuplicateAccountError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from exc
    _issue_session(user, response=response, store=store, settings=settings)
    return _user_response(user)


@router.post(
    "/login",
    response_model=AuthUserResponse,
    dependencies=[Depends(require_anonymous_csrf)],
)
def login_endpoint(
    payload: AuthCredentials,
    request: Request,
    response: Response,
    store: AuthStore = Depends(get_auth_store),
    settings: Settings = Depends(get_settings),
) -> AuthUserResponse:
    _rate_limit(request, store)
    account = store.get_account(payload.email)
    password_hash = account.password_hash if account else _DUMMY_PASSWORD_HASH
    password_matches = verify_password(payload.password, password_hash)
    if account is None or not password_matches:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email or password is incorrect.",
        )
    _issue_session(account.user, response=response, store=store, settings=settings)
    return _user_response(account.user)


@router.get("/me", response_model=AuthUserResponse)
def current_user_endpoint(session: AuthSession = Depends(get_current_session)) -> AuthUserResponse:
    return _user_response(session.user)


@router.get("/session", response_model=AuthUserResponse | None)
def session_status_endpoint(
    request: Request,
    store: AuthStore = Depends(get_auth_store),
) -> AuthUserResponse | None:
    """Return the current user's safe profile or null without treating signed-out as an error."""
    raw_token = request.cookies.get(SESSION_COOKIE)
    if not raw_token:
        return None
    session = store.get_session(token_digest(raw_token), now=int(time.time()))
    return _user_response(session.user) if session is not None else None


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_csrf)])
def logout_endpoint(
    request: Request,
    response: Response,
    store: AuthStore = Depends(get_auth_store),
    settings: Settings = Depends(get_settings),
) -> Response:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if raw_token:
        store.delete_session(token_digest(raw_token))
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        secure=_secure_cookie(settings),
        httponly=True,
        samesite="lax",
    )
    response.delete_cookie(
        CSRF_COOKIE,
        path="/",
        secure=_secure_cookie(settings),
        httponly=False,
        samesite="strict",
    )
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
