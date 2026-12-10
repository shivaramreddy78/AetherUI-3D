"""Health and AI provider readiness endpoints backed by unified verification state."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from backend.ai.provider import AIProvider
from backend.ai.runtime_config import AIRuntimeManager
from backend.auth.dependencies import get_current_user
from backend.api.deps import (
    enforce_rate_limit,
    get_ai_provider,
    get_ai_runtime_manager,
    get_settings,
)
from backend.core.config import Settings
from backend.schemas.health import HealthResponse, ProviderStatusResponse
from backend.services.foundation_service import get_health_status

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse, dependencies=[Depends(enforce_rate_limit)])
async def health_endpoint(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Return service liveness and deterministic engine readiness."""
    return get_health_status(settings)


@router.get(
    "/provider/status",
    response_model=ProviderStatusResponse,
    dependencies=[Depends(enforce_rate_limit), Depends(get_current_user)],
)
async def provider_status_endpoint(
    verify: bool = Query(
        default=False,
        description="When true in live mode, perform a non-blocking cooldown-guarded metadata check.",
    ),
    runtime: AIRuntimeManager = Depends(get_ai_runtime_manager),
    provider: AIProvider = Depends(get_ai_provider),
) -> ProviderStatusResponse:
    """Return unified configuration and availability status shared with /api/v1/ai/runtime."""
    status, _ = await runtime.resolve_provider_status_async(
        provider=provider,
        verify_remote=verify,
    )
    return status
