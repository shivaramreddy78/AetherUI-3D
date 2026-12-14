"""Production Google Gen AI SDK (google-genai) provider with retry, budget, and lifecycle controls."""

from __future__ import annotations

import asyncio
import io
import logging
import random
import re
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

import numpy as np
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from PIL import Image
from pydantic import BaseModel, ValidationError

from backend.ai.model_registry import (
    default_fallback_model,
    inspect_model_compatibility,
    normalize_model_id,
)
from backend.ai.provider import (
    AIProviderError,
    ProviderConfigurationError,
    ProviderInputLimitError,
    ProviderModelUnavailableError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ProviderUsageTelemetry,
    RetryPolicy,
)
from backend.core.config import ConfigurationError, Settings
from backend.core.security import sanitize_error_message
from backend.schemas.base import ExecutionMode
from backend.schemas.health import ProviderStatusResponse


def _discover_timeout_exception_types() -> tuple[type[BaseException], ...]:
    """Collect built-in and installed transport timeout exception classes."""
    timeout_types: list[type[BaseException]] = [TimeoutError]
    try:
        import httpx2

        timeout_types.append(httpx2.TimeoutException)
    except ImportError:
        pass
    try:
        import httpcore2

        timeout_types.append(httpcore2.TimeoutException)
    except ImportError:
        pass
    try:
        import requests

        timeout_types.append(requests.exceptions.Timeout)
    except ImportError:
        pass
    return tuple(timeout_types)


def _discover_network_exception_types() -> tuple[type[BaseException], ...]:
    """Collect transport-level network exception classes without requiring optional transports."""
    network_types: list[type[BaseException]] = [ConnectionError, OSError]
    for module_name in ("httpx2", "httpcore2", "requests"):
        try:
            module = __import__(module_name)
        except ImportError:
            continue
        names = (
            ("TransportError", "NetworkError", "ProtocolError", "ProxyError")
            if module_name != "requests"
            else ("ConnectionError",)
        )
        for name in names:
            exception_type = getattr(module, name, None)
            if isinstance(exception_type, type) and issubclass(exception_type, BaseException):
                network_types.append(exception_type)
    return tuple(network_types)


_TIMEOUT_EXCEPTION_TYPES: tuple[type[BaseException], ...] = _discover_timeout_exception_types()
_NETWORK_EXCEPTION_TYPES: tuple[type[BaseException], ...] = _discover_network_exception_types()
_GOOGLE_RPC_STATUSES = frozenset(
    {
        "ABORTED",
        "ALREADY_EXISTS",
        "CANCELLED",
        "DATA_LOSS",
        "DEADLINE_EXCEEDED",
        "FAILED_PRECONDITION",
        "INTERNAL",
        "INVALID_ARGUMENT",
        "NOT_FOUND",
        "OK",
        "OUT_OF_RANGE",
        "PERMISSION_DENIED",
        "RESOURCE_EXHAUSTED",
        "UNAUTHENTICATED",
        "UNAVAILABLE",
        "UNIMPLEMENTED",
        "UNKNOWN",
    }
)
_SAFE_PROVIDER_REASON = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_RETRY_DELAY_SECONDS = re.compile(r"^(?:0|[1-9][0-9]*)(?:\.[0-9]+)?s$")

_ModelT = TypeVar("_ModelT", bound=BaseModel)

MAX_PROMPT_CHARS = 180_000
MAX_RESPONSE_CHARS = 512 * 1024
MAX_IMAGE_PNG_BYTES = 10 * 1024 * 1024
MIN_GEMINI_REQUEST_TIMEOUT_SECONDS = 10.0
_GEMINI_SCHEMA_NON_STRUCTURAL_KEYS = frozenset(
    {
        "additionalProperties",
        "default",
        "deprecated",
        "description",
        "examples",
        "exclusiveMaximum",
        "exclusiveMinimum",
        "maximum",
        "maxItems",
        "maxLength",
        "maxProperties",
        "minimum",
        "minItems",
        "minLength",
        "minProperties",
        "multipleOf",
        "pattern",
        "readOnly",
        "title",
        "uniqueItems",
        "writeOnly",
    }
)

_MEDIA_RESOLUTION_MAP: dict[str, genai_types.MediaResolution] = {
    "low": genai_types.MediaResolution.MEDIA_RESOLUTION_LOW,
    "medium": genai_types.MediaResolution.MEDIA_RESOLUTION_MEDIUM,
    "high": genai_types.MediaResolution.MEDIA_RESOLUTION_HIGH,
}
_logger = logging.getLogger("aetherui")


def estimate_token_count(text: str) -> int:
    """Deterministic lightweight token estimate (~4 UTF-8 chars per token)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


async def _close_gemini_client_async(client: genai.Client | None) -> None:
    """Guarantee both async and sync transport close attempts without masking primary errors."""
    if client is None:
        return
    try:
        aio_client = getattr(client, "aio", None)
        if aio_client is not None and hasattr(aio_client, "aclose"):
            try:
                await aio_client.aclose()
            except Exception as cleanup_exc:  # noqa: BLE001
                _logger.warning(
                    "Gemini async client cleanup failed: %s",
                    sanitize_error_message(cleanup_exc, fallback="Async transport cleanup error."),
                )
    finally:
        if hasattr(client, "close"):
            try:
                client.close()
            except Exception as cleanup_exc:  # noqa: BLE001
                _logger.warning(
                    "Gemini sync client cleanup failed: %s",
                    sanitize_error_message(cleanup_exc, fallback="Sync client cleanup error."),
                )


def prepare_sanitized_png(rgb_array: np.ndarray) -> bytes:
    """Encode a normalized uint8 RGB array into metadata-free in-memory PNG bytes."""
    if not isinstance(rgb_array, np.ndarray) or rgb_array.ndim != 3 or rgb_array.shape[2] != 3:
        raise ValueError("rgb_array must be a 3-channel RGB NumPy array.")
    if rgb_array.dtype != np.uint8:
        raise ValueError("rgb_array must have dtype uint8.")

    buf = io.BytesIO()
    img = Image.fromarray(rgb_array, mode="RGB")
    try:
        img.save(buf, format="PNG")
        return buf.getvalue()
    finally:
        img.close()
        buf.close()


def _extract_telemetry(
    raw_response: object,
    *,
    model_used: str,
    retry_count: int,
    latency_ms: int,
) -> ProviderUsageTelemetry:
    usage = getattr(raw_response, "usage_metadata", None)
    input_tokens = getattr(usage, "prompt_token_count", None) if usage is not None else None
    output_tokens = getattr(usage, "candidates_token_count", None) if usage is not None else None
    total_tokens = getattr(usage, "total_token_count", None) if usage is not None else None

    finish_reason: str | None = None
    candidates = getattr(raw_response, "candidates", None)
    if isinstance(candidates, (list, tuple)) and candidates:
        raw_reason = getattr(candidates[0], "finish_reason", None)
        if raw_reason is not None:
            finish_reason = str(getattr(raw_reason, "name", raw_reason))

    return ProviderUsageTelemetry(
        model_used=model_used,
        input_tokens_actual=int(input_tokens) if isinstance(input_tokens, int) else None,
        output_tokens_actual=int(output_tokens) if isinstance(output_tokens, int) else None,
        total_tokens_actual=int(total_tokens) if isinstance(total_tokens, int) else None,
        finish_reason=finish_reason,
        retry_count=retry_count,
        latency_ms=latency_ms,
    )


def _sanitize_gemini_json_schema(node: object) -> object:
    """Keep structural schema fields; the complete Pydantic model validates output locally."""
    if isinstance(node, dict):
        sanitized: dict[object, object] = {}
        for key, value in node.items():
            if key in _GEMINI_SCHEMA_NON_STRUCTURAL_KEYS:
                continue
            if key in {"properties", "$defs", "definitions"} and isinstance(value, dict):
                sanitized[key] = {
                    name: _sanitize_gemini_json_schema(schema)
                    for name, schema in value.items()
                }
            else:
                sanitized[key] = _sanitize_gemini_json_schema(value)
        return sanitized
    if isinstance(node, list):
        return [_sanitize_gemini_json_schema(item) for item in node]
    return node


def _gemini_exception_diagnostics(
    exc: BaseException,
) -> tuple[str, int | None, str]:
    """Extract safe exception metadata without reading or logging exception contents."""
    chain: list[BaseException] = []
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__

    status_code = next(
        (
            code
            for item in chain
            if isinstance((code := getattr(item, "code", None)), int)
            and not isinstance(code, bool)
        ),
        None,
    )
    if any(isinstance(item, _TIMEOUT_EXCEPTION_TYPES) for item in chain):
        category = "timeout"
    elif any(isinstance(item, genai_errors.ClientError) for item in chain):
        category = "client_error"
    elif any(isinstance(item, genai_errors.ServerError) for item in chain):
        category = "server_error"
    elif status_code is not None and 400 <= status_code < 500:
        category = "client_error"
    elif status_code is not None and 500 <= status_code < 600:
        category = "server_error"
    elif any(isinstance(item, _NETWORK_EXCEPTION_TYPES) for item in chain):
        category = "network_error"
    else:
        category = "other"

    return type(chain[-1]).__name__, status_code, category


def _extract_gemini_error_metadata(
    exc: BaseException,
) -> tuple[str | None, str | None, float | None]:
    """Extract allowlisted scalar status, reason, and retry delay from SDK error details."""
    if not isinstance(exc, genai_errors.APIError):
        return None, None, None

    raw_status = getattr(exc, "status", None)
    provider_status = (
        raw_status
        if isinstance(raw_status, str) and raw_status in _GOOGLE_RPC_STATUSES
        else None
    )
    details = getattr(exc, "details", None)
    error = details.get("error") if isinstance(details, dict) else None
    error_details = error.get("details") if isinstance(error, dict) else None
    if not isinstance(error_details, list):
        return provider_status, None, None

    reason: str | None = None
    retry_delay: float | None = None
    for item in error_details:
        if not isinstance(item, dict):
            continue
        type_url = item.get("@type")
        if type_url == "type.googleapis.com/google.rpc.ErrorInfo":
            candidate = item.get("reason")
            if isinstance(candidate, str) and _SAFE_PROVIDER_REASON.fullmatch(candidate):
                reason = candidate
        elif type_url == "type.googleapis.com/google.rpc.RetryInfo":
            candidate = item.get("retryDelay")
            if (
                isinstance(candidate, str)
                and len(candidate) <= 16
                and _RETRY_DELAY_SECONDS.fullmatch(candidate)
            ):
                seconds = float(candidate[:-1])
                if 0 <= seconds <= 3600:
                    retry_delay = seconds

    return provider_status, reason, retry_delay


class GeminiProvider:
    """Hardened Google Gen AI SDK (google-genai==3.7.0) provider."""

    def __init__(
        self,
        settings: Settings,
        *,
        retry_policy: RetryPolicy | None = None,
        client_factory: Callable[..., genai.Client] | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self._settings = settings
        self._retry_policy = retry_policy or RetryPolicy(
            max_retries=settings.ai_max_retries,
        )
        self._client_factory = client_factory or genai.Client
        self._sleep_fn = sleep_fn or asyncio.sleep

    @property
    def provider_name(self) -> str:
        return "google-genai"

    @property
    def execution_mode(self) -> ExecutionMode:
        return "live_ai"

    @property
    def model_name(self) -> str:
        return self._settings.gemini_model

    @property
    def retry_policy(self) -> RetryPolicy:
        return self._retry_policy

    def build_http_options(
        self,
        *,
        timeout_seconds: float | None = None,
        disable_sdk_retries: bool = False,
    ) -> genai_types.HttpOptions:
        """Build google-genai HttpOptions with timeout and configurable SDK retry attempts."""
        effective_timeout = timeout_seconds if timeout_seconds is not None else self._settings.ai_timeout_seconds
        timeout_ms = max(1000, int(effective_timeout * 1000))
        retry_attempts = 1 if disable_sdk_retries else max(1, self._retry_policy.max_retries + 1)
        return genai_types.HttpOptions(
            timeout=timeout_ms,
            retry_options=genai_types.HttpRetryOptions(
                attempts=retry_attempts,
                initial_delay=self._retry_policy.initial_delay_seconds,
                max_delay=self._retry_policy.max_delay_seconds,
                exp_base=self._retry_policy.backoff_multiplier,
                jitter=self._retry_policy.jitter,
                http_status_codes=list(self._retry_policy.retryable_status_codes),
            ),
        )

    def create_client(
        self,
        *,
        timeout_seconds: float | None = None,
        disable_sdk_retries: bool = True,
    ) -> genai.Client:
        """Instantiate an authenticated google-genai Client; SDK HTTP retries disabled by default
        so _execute_with_bounded_retries remains the single retry owner."""
        if not self._settings.has_api_key or self._settings.gemini_api_key is None:
            raise ProviderConfigurationError(
                "GEMINI_API_KEY is not configured for live Gemini access."
            )
        api_key = self._settings.gemini_api_key.get_secret_value()
        return self._client_factory(
            api_key=api_key,
            http_options=self.build_http_options(
                timeout_seconds=timeout_seconds,
                disable_sdk_retries=disable_sdk_retries,
            ),
        )

    def normalize_error(self, exc: Exception) -> AIProviderError:
        """Map SDK, config, transport timeout, and network exceptions to sanitized domain errors."""
        if isinstance(exc, AIProviderError):
            return exc
        if isinstance(exc, ConfigurationError):
            return ProviderConfigurationError(sanitize_error_message(exc))
        if isinstance(exc, _TIMEOUT_EXCEPTION_TYPES) or isinstance(
            getattr(exc, "__cause__", None),
            _TIMEOUT_EXCEPTION_TYPES,
        ):
            return ProviderTimeoutError(
                "Upstream Gemini request timed out. Retry cleanly or reduce workspace context size."
            )
        if isinstance(exc, genai_errors.ClientError):
            status = getattr(exc, "code", None)
            _, provider_reason, _ = _extract_gemini_error_metadata(exc)
            if provider_reason == "API_KEY_INVALID":
                return ProviderConfigurationError(
                    "Gemini API key is invalid or not active. Verify the configured GEMINI_API_KEY."
                )
            if status == 429:
                return ProviderRateLimitError(
                    "Gemini API rate limit or quota exceeded. Wait briefly before retrying."
                )
            if status in {401, 403}:
                return ProviderConfigurationError(
                    "Gemini API authentication or permission failed. Verify GEMINI_API_KEY configuration."
                )
            if status == 404:
                return ProviderModelUnavailableError(
                    "Configured Gemini model was not found or is unavailable for this API key."
                )
            safe_status = (
                f"HTTP {status}"
                if isinstance(status, int) and not isinstance(status, bool)
                else "an HTTP error"
            )
            return ProviderResponseError(
                f"Gemini API rejected the generation request ({safe_status}). "
                "Check the selected model and generation settings."
            )
        if isinstance(exc, genai_errors.ServerError):
            return ProviderUnavailableError(
                "Gemini API service temporarily unavailable. Safe to retry shortly."
            )
        if isinstance(exc, genai_errors.APIError):
            return ProviderUnavailableError("Gemini API communication error.")
        if isinstance(exc, (ConnectionError, OSError)):
            return ProviderUnavailableError("Network error communicating with Gemini provider.")
        return ProviderUnavailableError("Unexpected error communicating with Gemini provider.")

    def _build_generate_config(
        self,
        *,
        model_id: str,
        system_instruction: str,
        response_schema: type[BaseModel],
        max_output_tokens: int,
        thinking_level: str | None = None,
    ) -> genai_types.GenerateContentConfig:
        compat = inspect_model_compatibility(model_id)
        resolved_thinking = (thinking_level or self._settings.gemini_thinking_level).strip().lower()
        if resolved_thinking not in {"low", "medium", "high"}:
            resolved_thinking = self._settings.gemini_thinking_level

        kwargs: dict[str, object] = {
            "system_instruction": system_instruction,
            "temperature": 0.2,
            "max_output_tokens": max(256, min(max_output_tokens, compat.max_output_tokens)),
            "response_mime_type": "application/json",
            "response_json_schema": _sanitize_gemini_json_schema(response_schema.model_json_schema()),
        }
        if compat.supports_thinking_level:
            kwargs["thinking_config"] = genai_types.ThinkingConfig(
                thinking_level=resolved_thinking,  # type: ignore[arg-type]
            )
        return genai_types.GenerateContentConfig(**kwargs)  # type: ignore[arg-type]

    async def _execute_structured_with_fallback(
        self,
        *,
        model_id: str,
        contents: list[object],
        system_instruction: str,
        response_schema: type[_ModelT],
        max_output_tokens: int,
        thinking_level: str | None,
        timeout_seconds: float,
        max_retries: int,
    ) -> tuple[_ModelT, ProviderUsageTelemetry]:
        fallback_raw = self._settings.gemini_fallback_model or default_fallback_model(model_id)
        try:
            fallback_model_id = normalize_model_id(fallback_raw)
        except ValueError as exc:
            raise ProviderModelUnavailableError(
                "Configured Gemini fallback model identifier is invalid."
            ) from exc
        has_fallback = fallback_model_id != model_id

        primary_config = self._build_generate_config(
            model_id=model_id,
            system_instruction=system_instruction,
            response_schema=response_schema,
            max_output_tokens=max_output_tokens,
            thinking_level=thinking_level,
        )
        started_at = time.monotonic()
        deadline = started_at + timeout_seconds
        if has_fallback:
            fallback_reserve = timeout_seconds * 0.6
            primary_deadline = deadline - fallback_reserve
            primary_timeout = primary_deadline - started_at
            if primary_timeout < MIN_GEMINI_REQUEST_TIMEOUT_SECONDS:
                raise ProviderTimeoutError(
                    "Synthesis timeout must provide at least 10 seconds each for primary and fallback models."
                )
        else:
            primary_deadline = deadline

        try:
            primary_remaining = primary_deadline - time.monotonic()
            if primary_remaining < MIN_GEMINI_REQUEST_TIMEOUT_SECONDS:
                raise ProviderTimeoutError(
                    "Insufficient timeout budget remains for the primary Gemini model."
                )
            return await self._execute_with_bounded_retries(
                model_id=model_id,
                contents=contents,
                config=primary_config,
                response_schema=response_schema,
                timeout_seconds=primary_remaining,
                max_retries=max_retries,
            )
        except (
            ProviderUnavailableError,
            ProviderTimeoutError,
        ) as primary_exc:
            if not has_fallback:
                raise

            fallback_remaining = deadline - time.monotonic()
            if fallback_remaining < MIN_GEMINI_REQUEST_TIMEOUT_SECONDS:
                raise

            _logger.warning(
                "Gemini primary model failed; attempting one fallback: primary_model=%s "
                "fallback_model=%s primary_error_code=%s",
                model_id,
                fallback_model_id,
                primary_exc.error_code,
            )
            fallback_config = self._build_generate_config(
                model_id=fallback_model_id,
                system_instruction=system_instruction,
                response_schema=response_schema,
                max_output_tokens=max_output_tokens,
                thinking_level=thinking_level,
            )
            try:
                return await self._execute_with_bounded_retries(
                    model_id=fallback_model_id,
                    contents=contents,
                    config=fallback_config,
                    response_schema=response_schema,
                    timeout_seconds=fallback_remaining,
                    max_retries=0,
                )
            except AIProviderError as fallback_exc:
                _logger.error(
                    "Gemini fallback model failed: primary_model=%s primary_error_code=%s "
                    "fallback_model=%s fallback_error_code=%s",
                    model_id,
                    primary_exc.error_code,
                    fallback_model_id,
                    fallback_exc.error_code,
                )
                raise

    def _compute_backoff_seconds(
        self,
        attempt: int,
        remaining_budget: float,
        *,
        retry_after_seconds: float | None = None,
    ) -> float:
        base = min(self._retry_policy.initial_delay_seconds, 1.0) * (
            self._retry_policy.backoff_multiplier ** attempt
        )
        capped = min(base, min(self._retry_policy.max_delay_seconds, 5.0))
        jitter = random.uniform(0.0, min(self._retry_policy.jitter, 0.35))
        delay = capped + jitter
        if retry_after_seconds is not None and retry_after_seconds > 0:
            delay = max(delay, retry_after_seconds)
        max_safe_delay = max(0.0, remaining_budget - MIN_GEMINI_REQUEST_TIMEOUT_SECONDS)
        return max(0.0, min(delay, max_safe_delay))

    def get_status(self, *, verify_remote: bool = False) -> ProviderStatusResponse:
        """Return safe provider readiness status; optionally check model metadata synchronously."""
        if not self._settings.has_api_key:
            return ProviderStatusResponse(
                execution_mode=self.execution_mode,
                provider_name=self.provider_name,
                configured_model=self.model_name,
                api_key_configured=False,
                live_integration_ready=False,
                model_verified=False,
                visual_intelligence_implemented=True,
                code_synthesis_implemented=True,
                availability_status="live_missing_credentials",
                message=(
                    "Live AI mode is configured without GEMINI_API_KEY; Phase 3.2 visual intelligence "
                    "and Phase 3.3 live code synthesis cannot run without credentials."
                ),
            )

        if not verify_remote:
            return ProviderStatusResponse(
                execution_mode=self.execution_mode,
                provider_name=self.provider_name,
                configured_model=self.model_name,
                api_key_configured=True,
                live_integration_ready=True,
                model_verified=False,
                visual_intelligence_implemented=True,
                code_synthesis_implemented=True,
                availability_status="live_configured_unverified",
                message=(
                    "Phase 3.2 live visual intelligence and Phase 3.3 code synthesis are configured "
                    "with credentials, but model availability has not been remotely verified "
                    "(model_verified=false)."
                ),
            )

        client: genai.Client | None = None
        try:
            client = self.create_client()
            client.models.get(model=self.model_name)
        except Exception as exc:
            normalized = self.normalize_error(exc)
            return ProviderStatusResponse(
                execution_mode=self.execution_mode,
                provider_name=self.provider_name,
                configured_model=self.model_name,
                api_key_configured=True,
                live_integration_ready=False,
                model_verified=False,
                visual_intelligence_implemented=True,
                code_synthesis_implemented=True,
                availability_status="live_unavailable",
                message=normalized.args[0],
            )
        finally:
            if client is not None and hasattr(client, "close"):
                try:
                    client.close()
                except Exception as cleanup_exc:  # noqa: BLE001
                    _logger.warning(
                        "Gemini status client cleanup failed: %s",
                        sanitize_error_message(cleanup_exc, fallback="Sync client cleanup error."),
                    )

        return ProviderStatusResponse(
            execution_mode=self.execution_mode,
            provider_name=self.provider_name,
            configured_model=self.model_name,
            api_key_configured=True,
            live_integration_ready=True,
            model_verified=True,
            visual_intelligence_implemented=True,
            code_synthesis_implemented=True,
            availability_status="live_available",
            message=(
                "Phase 3.2 live visual intelligence and Phase 3.3 live code synthesis are ready; "
                "configured model metadata was remotely verified."
            ),
        )

    async def verify_model_async(
        self,
        *,
        model_id: str | None = None,
        timeout_seconds: float = 10.0,
    ) -> ProviderStatusResponse:
        """Non-blocking async remote model verification without leaking credentials."""
        target_raw = model_id or self.model_name
        try:
            target_model = normalize_model_id(target_raw)
        except ValueError as exc:
            return ProviderStatusResponse(
                execution_mode=self.execution_mode,
                provider_name=self.provider_name,
                configured_model=target_raw.strip() or self.model_name,
                api_key_configured=self._settings.has_api_key,
                live_integration_ready=False,
                model_verified=False,
                visual_intelligence_implemented=True,
                code_synthesis_implemented=True,
                availability_status="live_unavailable",
                message=str(exc),
            )

        if not self._settings.has_api_key:
            return ProviderStatusResponse(
                execution_mode=self.execution_mode,
                provider_name=self.provider_name,
                configured_model=target_model,
                api_key_configured=False,
                live_integration_ready=False,
                model_verified=False,
                visual_intelligence_implemented=True,
                code_synthesis_implemented=True,
                availability_status="live_missing_credentials",
                message="Live AI mode is configured without GEMINI_API_KEY; remote verification skipped.",
            )

        client: genai.Client | None = None
        try:
            client = self.create_client(timeout_seconds=timeout_seconds)
            await asyncio.wait_for(
                client.aio.models.get(model=target_model),
                timeout=timeout_seconds,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            normalized = self.normalize_error(exc)
            return ProviderStatusResponse(
                execution_mode=self.execution_mode,
                provider_name=self.provider_name,
                configured_model=target_model,
                api_key_configured=True,
                live_integration_ready=False,
                model_verified=False,
                visual_intelligence_implemented=True,
                code_synthesis_implemented=True,
                availability_status="live_unavailable",
                message=normalized.args[0],
            )
        finally:
            await _close_gemini_client_async(client)

        return ProviderStatusResponse(
            execution_mode=self.execution_mode,
            provider_name=self.provider_name,
            configured_model=target_model,
            api_key_configured=True,
            live_integration_ready=True,
            model_verified=True,
            visual_intelligence_implemented=True,
            code_synthesis_implemented=True,
            availability_status="live_available",
            message=f"Configured Gemini model '{target_model}' metadata was verified remotely.",
        )

    def health_check(self) -> bool:
        """Return True when live provider credentials are present."""
        return self._settings.has_api_key

    async def _invoke_structured_once(
        self,
        *,
        model_id: str,
        contents: list[object],
        config: genai_types.GenerateContentConfig,
        response_schema: type[_ModelT],
        timeout_seconds: float,
    ) -> tuple[_ModelT, ProviderUsageTelemetry]:
        client: genai.Client | None = None
        started_at = time.perf_counter()
        try:
            client = self.create_client(timeout_seconds=timeout_seconds)
            raw_response = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=model_id,
                    contents=contents,  # type: ignore[arg-type]
                    config=config,
                ),
                timeout=timeout_seconds,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise self.normalize_error(exc) from exc
        finally:
            await _close_gemini_client_async(client)

        elapsed_ms = max(0, int(round((time.perf_counter() - started_at) * 1000.0)))
        telemetry = _extract_telemetry(
            raw_response,
            model_used=model_id,
            retry_count=0,
            latency_ms=elapsed_ms,
        )

        raw_text = getattr(raw_response, "text", None)
        if not isinstance(raw_text, str) or not raw_text.strip():
            reason = (telemetry.finish_reason or "").upper()
            if "SAFETY" in reason or "RECITATION" in reason or "PROHIBITED" in reason:
                raise ProviderResponseError(
                    "Gemini withheld structured output due to upstream safety filtering."
                )
            raise ProviderResponseError("Gemini returned an empty response payload.")

        if len(raw_text.encode("utf-8")) > MAX_RESPONSE_CHARS:
            raise ProviderResponseError(
                "Gemini response exceeded maximum safe payload size limit."
            )

        try:
            parsed = response_schema.model_validate_json(raw_text)
        except (ValidationError, ValueError) as exc:
            if telemetry.finish_reason and "MAX_TOKENS" in telemetry.finish_reason.upper():
                raise ProviderResponseError(
                    "Gemini JSON output was truncated at max_output_tokens before completion."
                ) from exc
            raise ProviderResponseError(
                "Gemini returned malformed or schema-invalid JSON output."
            ) from exc

        return parsed, telemetry

    async def _execute_with_bounded_retries(
        self,
        *,
        model_id: str,
        contents: list[object],
        config: genai_types.GenerateContentConfig,
        response_schema: type[_ModelT],
        timeout_seconds: float,
        max_retries: int,
    ) -> tuple[_ModelT, ProviderUsageTelemetry]:
        started_wall = time.monotonic()
        retry_count = 0
        max_attempts = 1 + max(0, max_retries)

        for attempt in range(max_attempts):
            elapsed = time.monotonic() - started_wall
            remaining = max(0.5, timeout_seconds - elapsed)
            if remaining < MIN_GEMINI_REQUEST_TIMEOUT_SECONDS:
                raise ProviderTimeoutError(
                    "Gemini generation requires at least 10 seconds of remaining request time."
                )
            try:
                parsed, telemetry = await self._invoke_structured_once(
                    model_id=model_id,
                    contents=contents,
                    config=config,
                    response_schema=response_schema,
                    timeout_seconds=remaining,
                )
                return parsed, ProviderUsageTelemetry(
                    model_used=telemetry.model_used,
                    input_tokens_actual=telemetry.input_tokens_actual,
                    output_tokens_actual=telemetry.output_tokens_actual,
                    total_tokens_actual=telemetry.total_tokens_actual,
                    finish_reason=telemetry.finish_reason,
                    retry_count=retry_count,
                    latency_ms=telemetry.latency_ms,
                )
            except asyncio.CancelledError:
                raise
            except (
                ProviderTimeoutError,
                ProviderRateLimitError,
                ProviderUnavailableError,
            ) as normalized_exc:
                original_exc = normalized_exc.__cause__ or normalized_exc
                exception_name, status_code, failure_category = _gemini_exception_diagnostics(
                    original_exc
                )
                provider_status, provider_reason, provider_retry_delay = (
                    _extract_gemini_error_metadata(original_exc)
                )
                remaining_after = timeout_seconds - (time.monotonic() - started_wall)
                if (
                    attempt + 1 >= max_attempts
                    or remaining_after < MIN_GEMINI_REQUEST_TIMEOUT_SECONDS
                ):
                    stop_reason = (
                        "attempt_limit"
                        if attempt + 1 >= max_attempts
                        else "insufficient_timeout_budget"
                    )
                    _logger.warning(
                        "Gemini generation attempt failed: exception=%s http_status=%s "
                        "category=%s provider_status=%s provider_reason=%s "
                        "provider_retry_delay_seconds=%s model=%s attempt=%d/%d "
                        "outcome=stop stop_reason=%s",
                        exception_name,
                        status_code if status_code is not None else "none",
                        failure_category,
                        provider_status or "none",
                        provider_reason or "none",
                        (
                            f"{provider_retry_delay:.2f}"
                            if provider_retry_delay is not None
                            else "none"
                        ),
                        model_id,
                        attempt + 1,
                        max_attempts,
                        stop_reason,
                    )
                    raise
                delay = self._compute_backoff_seconds(
                    attempt,
                    remaining_after,
                    retry_after_seconds=provider_retry_delay,
                )
                retry_count += 1
                _logger.warning(
                    "Gemini generation attempt failed: exception=%s http_status=%s "
                    "category=%s provider_status=%s provider_reason=%s "
                    "provider_retry_delay_seconds=%s model=%s attempt=%d/%d "
                    "outcome=retry delay_seconds=%.2f",
                    exception_name,
                    status_code if status_code is not None else "none",
                    failure_category,
                    provider_status or "none",
                    provider_reason or "none",
                    (
                        f"{provider_retry_delay:.2f}"
                        if provider_retry_delay is not None
                        else "none"
                    ),
                    model_id,
                    attempt + 1,
                    max_attempts,
                    delay,
                )
                if delay > 0:
                    await self._sleep_fn(delay)

        raise ProviderUnavailableError("Gemini provider exhausted bounded retry budget.")

    async def generate_structured_text_json(
        self,
        *,
        prompt_text: str,
        system_instruction: str,
        response_schema: type[_ModelT],
        model_override: str | None = None,
        thinking_level: str | None = None,
        timeout_seconds: float | None = None,
        max_output_tokens: int | None = None,
        max_retries: int | None = None,
    ) -> tuple[_ModelT, ProviderUsageTelemetry]:
        """Execute bounded text-only structured JSON generation with retries and telemetry."""
        if not prompt_text or not prompt_text.strip():
            raise ValueError("prompt_text must not be empty.")
        if len(prompt_text) + len(system_instruction) > MAX_PROMPT_CHARS:
            raise ProviderInputLimitError(
                f"Prompt size exceeds maximum limit of {MAX_PROMPT_CHARS} characters."
            )

        try:
            self._settings.require_live_credentials()
        except ConfigurationError as exc:
            raise ProviderConfigurationError(sanitize_error_message(exc)) from exc

        try:
            target_model = normalize_model_id(model_override or self._settings.effective_synthesis_model)
        except ValueError as exc:
            raise ProviderModelUnavailableError(str(exc)) from exc

        eff_timeout = (
            timeout_seconds if timeout_seconds is not None else self._settings.ai_synthesis_timeout_seconds
        )
        eff_tokens = (
            max_output_tokens
            if max_output_tokens is not None
            else self._settings.ai_synthesis_max_output_tokens
        )
        eff_retries = self._retry_policy.max_retries if max_retries is None else max_retries

        return await self._execute_structured_with_fallback(
            model_id=target_model,
            contents=[prompt_text],
            system_instruction=system_instruction,
            response_schema=response_schema,
            max_output_tokens=eff_tokens,
            thinking_level=thinking_level,
            timeout_seconds=eff_timeout,
            max_retries=eff_retries,
        )

    async def generate_structured_json(
        self,
        *,
        image_png_bytes: bytes,
        prompt_text: str,
        system_instruction: str,
        response_schema: type[_ModelT],
        media_resolution: str | None = None,
    ) -> _ModelT:
        """Execute an async multimodal Gemini request and validate strict JSON output."""
        if not image_png_bytes:
            raise ValueError("image_png_bytes must not be empty.")
        if len(image_png_bytes) > MAX_IMAGE_PNG_BYTES:
            raise ProviderInputLimitError("Sanitized PNG exceeds maximum allowed provider payload size.")
        if not prompt_text.strip():
            raise ValueError("prompt_text must not be empty.")
        if len(prompt_text) + len(system_instruction) > MAX_PROMPT_CHARS:
            raise ProviderInputLimitError(
                f"Prompt size exceeds maximum limit of {MAX_PROMPT_CHARS} characters."
            )

        try:
            self._settings.require_live_credentials()
        except ConfigurationError as exc:
            raise ProviderConfigurationError(sanitize_error_message(exc)) from exc

        try:
            target_model = normalize_model_id(self.model_name)
        except ValueError as exc:
            raise ProviderModelUnavailableError(str(exc)) from exc

        res_key = (media_resolution or self._settings.gemini_media_resolution).strip().lower()
        resolved_resolution = _MEDIA_RESOLUTION_MAP.get(
            res_key,
            genai_types.MediaResolution.MEDIA_RESOLUTION_HIGH,
        )

        image_part = genai_types.Part.from_bytes(
            data=image_png_bytes,
            mime_type="image/png",
            media_resolution=resolved_resolution,
        )
        parsed, _ = await self._execute_structured_with_fallback(
            model_id=target_model,
            contents=[image_part, prompt_text],
            system_instruction=system_instruction,
            response_schema=response_schema,
            max_output_tokens=self._settings.ai_max_output_tokens,
            thinking_level=None,
            timeout_seconds=self._settings.ai_timeout_seconds,
            max_retries=self._retry_policy.max_retries,
        )
        return parsed
