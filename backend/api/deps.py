"""FastAPI dependency providers."""

from __future__ import annotations

from fastapi import Depends, Request

from backend.ai.provider import AIProvider
from backend.ai.runtime_config import AIRuntimeManager
from backend.core.config import Settings
from backend.core.security import SlidingWindowRateLimiter
from backend.dev_intelligence.orchestrator import DevOperationGuard
from backend.services.code_synthesis_service import SynthesisConcurrencyGuard
from backend.services.foundation_service import ProviderStatusCache, select_ai_provider
from backend.workspace.storage import WorkspaceManager


def get_ai_runtime_manager(request: Request) -> AIRuntimeManager:
    """Retrieve the server-side AI runtime manager bound to app.state."""
    return request.app.state.ai_runtime


def get_dev_operation_guard(request: Request) -> DevOperationGuard:
    """Retrieve the concurrency and duplicate-request guard for AI engineering calls."""
    return request.app.state.dev_operation_guard


def get_settings(request: Request) -> Settings:
    """Retrieve effective validated Settings (applying runtime non-secret overrides if present)."""
    runtime: AIRuntimeManager | None = getattr(request.app.state, "ai_runtime", None)
    if runtime is not None:
        return runtime.effective_settings()
    return request.app.state.settings


def get_rate_limiter(request: Request) -> SlidingWindowRateLimiter:
    """Retrieve the shared SlidingWindowRateLimiter bound to app.state."""
    return request.app.state.rate_limiter


def get_synthesis_rate_limiter(request: Request) -> SlidingWindowRateLimiter:
    """Retrieve the stricter sliding-window rate limiter for code synthesis."""
    return request.app.state.synthesis_rate_limiter


def get_synthesis_concurrency_guard(request: Request) -> SynthesisConcurrencyGuard:
    """Retrieve the shared concurrency guard bounding active synthesis requests."""
    return request.app.state.synthesis_concurrency_guard


def get_provider_status_cache(request: Request) -> ProviderStatusCache:
    """Retrieve the shared ProviderStatusCache bound to app.state."""
    return request.app.state.provider_status_cache


def get_workspace_manager(request: Request) -> WorkspaceManager:
    """Retrieve the shared Phase 4 WorkspaceManager bound to app.state."""
    return request.app.state.workspace_manager


def enforce_workspace_rate_limit(
    request: Request,
) -> None:
    """Enforce per-client IP sliding-window limits for workspace operations."""
    limiter: SlidingWindowRateLimiter = request.app.state.workspace_rate_limiter
    client_host = request.client.host if request.client and request.client.host else "unknown"
    limiter.check(client_host)


def enforce_rate_limit(
    request: Request,
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
) -> None:
    """Enforce per-client IP sliding-window rate limits."""
    client_host = request.client.host if request.client and request.client.host else "unknown"
    limiter.check(client_host)


def enforce_synthesis_rate_limit(
    request: Request,
    limiter: SlidingWindowRateLimiter = Depends(get_synthesis_rate_limiter),
) -> None:
    """Enforce stricter per-client IP sliding-window limits for synthesis endpoints."""
    client_host = request.client.host if request.client and request.client.host else "unknown"
    limiter.check(client_host)


def get_ai_provider(settings: Settings = Depends(get_settings)) -> AIProvider:
    """Resolve the active AI provider from application settings."""
    return select_ai_provider(settings)
