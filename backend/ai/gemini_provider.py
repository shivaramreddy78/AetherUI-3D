"""Production Google Gen AI SDK (google-genai) provider with retry, budget, and lifecycle controls."""

from __future__ import annotations

import asyncio
import io
import logging
import random
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

import numpy as np
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from PIL import Image
from pydantic import BaseModel, ValidationError

from backend.ai.model_registry import inspect_model_compatibility, normalize_model_id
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


_TIMEOUT_EXCEPTION_TYPES: tuple[type[BaseException], ...] = _discover_timeout_exception_types()

_ModelT = TypeVar("_ModelT", bound=BaseModel)

MAX_PROMPT_CHARS = 180_000
MAX_RESPONSE_CHARS = 512 * 1024
MAX_IMAGE_PNG_BYTES = 10 * 1024 * 1024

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
            return ProviderResponseError(
                f"Gemini API rejected request: {sanitize_error_message(exc)}"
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
            "response_schema": response_schema,
        }
        if compat.supports_thinking_level:
            kwargs["thinking_config"] = genai_types.ThinkingConfig(
                thinking_level=resolved_thinking,  # type: ignore[arg-type]
            )
        return genai_types.GenerateContentConfig(**kwargs)  # type: ignore[arg-type]

    def _compute_backoff_seconds(self, attempt: int, remaining_budget: float) -> float:
        base = min(self._retry_policy.initial_delay_seconds, 0.25) * (
            self._retry_policy.backoff_multiplier ** attempt
        )
        capped = min(base, min(self._retry_policy.max_delay_seconds, 2.0))
        jitter = random.uniform(0.0, min(self._retry_policy.jitter, 0.15))
        delay = capped + jitter
        return max(0.0, min(delay, max(0.0, remaining_budget - 0.1)))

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
            except (ProviderTimeoutError, ProviderRateLimitError, ProviderUnavailableError):
                remaining_after = timeout_seconds - (time.monotonic() - started_wall)
                if attempt + 1 >= max_attempts or remaining_after <= 0.25:
                    raise
                delay = self._compute_backoff_seconds(attempt, remaining_after)
                retry_count += 1
                _logger.warning(
                    "Transient Gemini failure for model=%s (retry %d/%d in %.2fs)",
                    model_id,
                    retry_count,
                    max_retries,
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

        config = self._build_generate_config(
            model_id=target_model,
            system_instruction=system_instruction,
            response_schema=response_schema,
            max_output_tokens=eff_tokens,
            thinking_level=thinking_level,
        )
        return await self._execute_with_bounded_retries(
            model_id=target_model,
            contents=[prompt_text],
            config=config,
            response_schema=response_schema,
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
        config = self._build_generate_config(
            model_id=target_model,
            system_instruction=system_instruction,
            response_schema=response_schema,
            max_output_tokens=self._settings.ai_max_output_tokens,
        )
        parsed, _ = await self._execute_with_bounded_retries(
            model_id=target_model,
            contents=[image_part, prompt_text],
            config=config,
            response_schema=response_schema,
            timeout_seconds=self._settings.ai_timeout_seconds,
            max_retries=self._retry_policy.max_retries,
        )
        return parsed
