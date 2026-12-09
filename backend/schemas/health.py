"""Health, provider status, and standardized error response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.schemas.base import ExecutionMode


class HealthResponse(BaseModel):
    """Service liveness and deterministic engine readiness payload."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok", "degraded"] = Field(..., description="Overall API health status.")
    service: str = Field(..., min_length=1, description="Service display name.")
    version: str = Field(..., min_length=1, description="API version string.")
    environment: str = Field(..., min_length=1, description="Active runtime environment.")
    engines_ready: bool = Field(..., description="True when deterministic CV/WCAG engines are ready.")
    timestamp_utc: datetime = Field(..., description="UTC timestamp when health was checked.")


class ProviderStatusResponse(BaseModel):
    """Safe diagnostic status for the active AI provider (never exposes secrets)."""

    model_config = ConfigDict(frozen=True)

    execution_mode: ExecutionMode = Field(..., description="Active execution mode ('demo_mock' or 'live_ai').")
    provider_name: str = Field(..., min_length=1, description="Configured provider implementation name.")
    configured_model: str = Field(..., min_length=1, description="Configured Gemini or mock model identifier.")
    api_key_configured: bool = Field(..., description="Whether a non-empty API key is present.")
    live_integration_ready: bool = Field(
        ...,
        description="Whether Phase 3.2 live Gemini visual intelligence is configured and callable (credentials present and not failing remote verification).",
    )
    model_verified: bool = Field(
        default=False,
        description="True only when an authorized remote model check verified the configured model.",
    )
    visual_intelligence_implemented: bool = Field(
        default=True,
        description="True because Phase 3.2 visual intelligence analysis is implemented.",
    )
    code_synthesis_implemented: bool = Field(
        default=False,
        description="False until Phase 3.3 code synthesis is implemented.",
    )
    availability_status: Literal[
        "mock_ready",
        "live_configured_unverified",
        "live_missing_credentials",
        "live_available",
        "live_unavailable",
    ] = Field(..., description="Current provider availability state.")
    message: str = Field(..., min_length=1, description="Human-readable provider readiness explanation.")


class ErrorResponse(BaseModel):
    """Sanitized external API error envelope."""

    model_config = ConfigDict(frozen=True)

    error_code: str = Field(..., min_length=1, description="Machine-readable error identifier.")
    message: str = Field(..., min_length=1, description="Sanitized, path-free error message.")
    execution_mode: ExecutionMode | None = Field(
        default=None,
        description="Execution mode active when the error occurred, if known.",
    )
    request_id: str | None = Field(default=None, description="Optional request correlation identifier.")
