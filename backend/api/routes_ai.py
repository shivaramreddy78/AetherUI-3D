"""Phase 6 AI runtime configuration, model catalog, and unified non-blocking verification endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from backend.auth.dependencies import get_current_user, require_csrf
from backend.ai.model_registry import GeminiModelSpec, inspect_model_compatibility
from backend.ai.provider import AIProvider, ProviderModelUnavailableError
from backend.ai.runtime_config import AIRuntimeManager, ThinkingLevel
from backend.api.deps import (
    enforce_rate_limit,
    get_ai_provider,
    get_ai_runtime_manager,
    get_dev_operation_guard,
)
from backend.dev_intelligence.orchestrator import DevOperationGuard
from backend.schemas.base import ExecutionMode
from backend.schemas.health import ProviderStatusResponse

router = APIRouter(
    prefix="/ai",
    tags=["ai-runtime"],
    dependencies=[Depends(get_current_user), Depends(require_csrf)],
)


class ModelCompatibilityInfo(BaseModel):
    """Non-secret local catalog and compatibility summary for the active model."""

    model_config = ConfigDict(frozen=True)

    model_id: str
    known_in_catalog: bool
    is_deprecated: bool
    supports_thinking_level: bool
    max_input_tokens: int
    max_output_tokens: int
    warning: str | None = None
    replacement_model_id: str | None = None


class AIRuntimeStatusResponse(BaseModel):
    """Safe runtime status, model catalog, and readiness payload (never contains API keys)."""

    model_config = ConfigDict(frozen=True)

    execution_mode: ExecutionMode
    provider_name: str
    api_key_configured: bool
    live_mode_allowed: bool
    active_model: str
    thinking_level: ThinkingLevel
    thinking_level_overridden: bool = False
    model_verified: bool
    availability_status: Literal[
        "mock_ready",
        "live_configured_unverified",
        "live_missing_credentials",
        "live_available",
        "live_unavailable",
    ]
    status_message: str
    last_verified_at_utc: datetime | None = None
    active_compatibility: ModelCompatibilityInfo
    supported_models: list[GeminiModelSpec] = Field(default_factory=list)
    active_dev_operations: int = Field(default=0, ge=0)


class AIRuntimeUpdateRequest(BaseModel):
    """Runtime selection update (mode, model, thinking level). API keys are env-only."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    execution_mode: ExecutionMode | None = None
    model_id: str | None = Field(default=None, min_length=2, max_length=64)
    thinking_level: ThinkingLevel | None = None


def _build_runtime_status(
    *,
    runtime: AIRuntimeManager,
    guard: DevOperationGuard,
    provider_status: ProviderStatusResponse,
    checked_at: datetime | None,
) -> AIRuntimeStatusResponse:
    eff = runtime.effective_settings()
    mode, active_model, thinking = runtime.current_selection()
    compat = inspect_model_compatibility(active_model)
    compat_info = ModelCompatibilityInfo(
        model_id=compat.model_id,
        known_in_catalog=compat.known_in_catalog,
        is_deprecated=compat.is_deprecated,
        supports_thinking_level=compat.supports_thinking_level,
        max_input_tokens=compat.max_input_tokens,
        max_output_tokens=compat.max_output_tokens,
        warning=compat.warning,
        replacement_model_id=compat.replacement_model_id,
    )

    msg = provider_status.message
    if mode == "demo_mock":
        msg = (
            "Offline deterministic mock mode is active (zero external API calls). "
            + (
                "Server GEMINI_API_KEY is configured and ready if you switch to live mode."
                if eff.has_api_key
                else "Configure GEMINI_API_KEY in server environment (.env) to enable live Gemini."
            )
        )

    return AIRuntimeStatusResponse(
        execution_mode=mode,
        provider_name=provider_status.provider_name,
        api_key_configured=eff.has_api_key,
        live_mode_allowed=eff.has_api_key,
        active_model=active_model,
        thinking_level=thinking,
        thinking_level_overridden=runtime.has_thinking_override,
        model_verified=provider_status.model_verified,
        availability_status=provider_status.availability_status,
        status_message=msg,
        last_verified_at_utc=checked_at,
        active_compatibility=compat_info,
        supported_models=runtime.catalog(),
        active_dev_operations=guard.active_count,
    )


@router.get(
    "/runtime",
    response_model=AIRuntimeStatusResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
async def get_ai_runtime_endpoint(
    runtime: AIRuntimeManager = Depends(get_ai_runtime_manager),
    provider: AIProvider = Depends(get_ai_provider),
    guard: DevOperationGuard = Depends(get_dev_operation_guard),
) -> AIRuntimeStatusResponse:
    """Return active AI runtime mode, safe credential presence, and supported model catalog."""
    status, checked_at = runtime.resolve_provider_status(provider=provider, verify_remote=False)
    return _build_runtime_status(
        runtime=runtime,
        guard=guard,
        provider_status=status,
        checked_at=checked_at,
    )


@router.patch(
    "/runtime",
    response_model=AIRuntimeStatusResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
async def update_ai_runtime_endpoint(
    payload: AIRuntimeUpdateRequest,
    runtime: AIRuntimeManager = Depends(get_ai_runtime_manager),
    guard: DevOperationGuard = Depends(get_dev_operation_guard),
) -> AIRuntimeStatusResponse:
    """Update non-secret AI runtime selection (mode, model, thinking level) cleanly."""
    try:
        runtime.update_runtime(
            execution_mode=payload.execution_mode,
            model_id=payload.model_id,
            thinking_level=payload.thinking_level,
        )
    except ValueError as exc:
        raise ProviderModelUnavailableError(str(exc)) from exc

    status, checked_at = runtime.resolve_provider_status(verify_remote=False)
    return _build_runtime_status(
        runtime=runtime,
        guard=guard,
        provider_status=status,
        checked_at=checked_at,
    )


@router.post(
    "/verify",
    response_model=AIRuntimeStatusResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
async def verify_ai_runtime_model_endpoint(
    runtime: AIRuntimeManager = Depends(get_ai_runtime_manager),
    provider: AIProvider = Depends(get_ai_provider),
    guard: DevOperationGuard = Depends(get_dev_operation_guard),
) -> AIRuntimeStatusResponse:
    """Verify configured Gemini model metadata asynchronously via the unified verification store."""
    status, checked_at = await runtime.resolve_provider_status_async(
        provider=provider,
        verify_remote=True,
    )
    return _build_runtime_status(
        runtime=runtime,
        guard=guard,
        provider_status=status,
        checked_at=checked_at,
    )
