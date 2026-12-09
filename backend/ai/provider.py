"""AI provider abstractions, retry policies, and normalized provider exceptions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from backend.schemas.base import ExecutionMode
from backend.schemas.health import ProviderStatusResponse


class AIProviderError(Exception):
    """Base exception for normalized AI provider failures."""

    error_code: str = "AI_PROVIDER_ERROR"
    status_code: int = 502


class ProviderConfigurationError(AIProviderError):
    """Raised when live AI mode is enabled without valid credentials or model config."""

    error_code = "PROVIDER_NOT_CONFIGURED"
    status_code = 503


class ProviderTimeoutError(AIProviderError):
    """Raised when an AI provider call exceeds its configured timeout."""

    error_code = "PROVIDER_TIMEOUT"
    status_code = 504


class ProviderRateLimitError(AIProviderError):
    """Raised when an AI provider rejects a request due to quota or rate limits."""

    error_code = "PROVIDER_RATE_LIMITED"
    status_code = 429


class ProviderUnavailableError(AIProviderError):
    """Raised when the upstream AI provider is unreachable or returns a 5xx error."""

    error_code = "PROVIDER_UNAVAILABLE"
    status_code = 503


class ProviderResponseError(AIProviderError):
    """Raised when an AI provider returns malformed or schema-invalid output."""

    error_code = "PROVIDER_INVALID_RESPONSE"
    status_code = 502


class ProviderModelUnavailableError(AIProviderError):
    """Raised when the requested Gemini model identifier is unavailable or unsupported."""

    error_code = "PROVIDER_MODEL_UNAVAILABLE"
    status_code = 503


class ProviderInputLimitError(AIProviderError):
    """Raised when a prompt or response payload exceeds safe provider limits."""

    error_code = "PROVIDER_INPUT_TOO_LARGE"
    status_code = 422


@dataclass(frozen=True, slots=True)
class ProviderUsageTelemetry:
    """Safe, secret-free execution and token telemetry from a provider invocation."""

    model_used: str
    input_tokens_actual: int | None = None
    output_tokens_actual: int | None = None
    total_tokens_actual: int | None = None
    finish_reason: str | None = None
    retry_count: int = 0
    latency_ms: int = 0


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Bounded exponential-backoff retry configuration for transient upstream errors."""

    max_retries: int = 2
    initial_delay_seconds: float = 1.0
    max_delay_seconds: float = 8.0
    backoff_multiplier: float = 2.0
    jitter: float = 0.25
    retryable_status_codes: tuple[int, ...] = (429, 500, 502, 503, 504)


@runtime_checkable
class AIProvider(Protocol):
    """Common provider interface implemented by MockAIProvider and GeminiProvider."""

    @property
    def provider_name(self) -> str: ...

    @property
    def execution_mode(self) -> ExecutionMode: ...

    @property
    def model_name(self) -> str: ...

    def get_status(self, *, verify_remote: bool = False) -> ProviderStatusResponse: ...

    def health_check(self) -> bool: ...

    def normalize_error(self, exc: Exception) -> AIProviderError: ...
