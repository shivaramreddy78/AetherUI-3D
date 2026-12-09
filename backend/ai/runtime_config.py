"""Thread-safe server-side AI runtime configuration and single authoritative verification state."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from backend.ai.gemini_provider import GeminiProvider
from backend.ai.mock_provider import MockAIProvider
from backend.ai.model_registry import (
    GeminiModelSpec,
    inspect_model_compatibility,
    list_supported_models,
    normalize_model_id,
)
from backend.ai.provider import AIProvider, ProviderConfigurationError
from backend.core.config import Settings
from backend.schemas.base import ExecutionMode
from backend.schemas.health import ProviderStatusResponse

ThinkingLevel = Literal["low", "medium", "high"]


@dataclass(frozen=True, slots=True)
class ModelVerificationState:
    """Recorded remote verification outcome for a runtime `(mode, model_id, has_key)` tuple."""

    model_id: str
    status: ProviderStatusResponse
    checked_at_utc: datetime
    monotonic_ts: float

    @property
    def verified(self) -> bool:
        return self.status.model_verified

    @property
    def availability_status(self) -> str:
        return self.status.availability_status

    @property
    def message(self) -> str:
        return self.status.message


class AIRuntimeManager:
    """Mutable server-side AI runtime configuration layered cleanly over frozen Settings.

    Acts as the single authoritative verification state shared across `/api/v1/ai/runtime`,
    `/api/v1/ai/verify`, `/api/v1/provider/status`, and Phase 5/6 workflow metadata.
    API keys (`GEMINI_API_KEY`) are never accepted, mutated, returned, or logged.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._base_settings = settings
        self._clock = clock
        self._lock = threading.Lock()
        self._demo_mock_mode: bool = settings.demo_mock_mode
        self._active_model: str = settings.gemini_model
        self._model_overridden: bool = False
        self._thinking_level: ThinkingLevel = settings.gemini_thinking_level
        self._thinking_overridden: bool = False
        self._verifications: dict[tuple[ExecutionMode, str, bool], ModelVerificationState] = {}

    @property
    def base_settings(self) -> Settings:
        return self._base_settings

    @property
    def has_thinking_override(self) -> bool:
        with self._lock:
            return self._thinking_overridden

    def effective_settings(self) -> Settings:
        """Build an effective Settings snapshot without mutating protected base settings."""
        with self._lock:
            updates: dict[str, object] = {
                "demo_mock_mode": self._demo_mock_mode,
                "gemini_model": self._active_model,
                "gemini_thinking_level": self._thinking_level,
            }
            if self._model_overridden:
                updates["gemini_synthesis_model"] = self._active_model
            return self._base_settings.model_copy(update=updates)

    def current_selection(self) -> tuple[ExecutionMode, str, ThinkingLevel]:
        with self._lock:
            mode: ExecutionMode = "demo_mock" if self._demo_mock_mode else "live_ai"
            return mode, self._active_model, self._thinking_level

    def update_runtime(
        self,
        *,
        execution_mode: ExecutionMode | None = None,
        model_id: str | None = None,
        thinking_level: ThinkingLevel | None = None,
    ) -> Settings:
        """Validate and apply runtime mode/model/thinking overrides fail-closed."""
        cleaned_model: str | None = None
        if model_id is not None:
            cleaned_model = normalize_model_id(model_id)

        with self._lock:
            if execution_mode == "live_ai" and not self._base_settings.has_api_key:
                raise ProviderConfigurationError(
                    "Cannot enable live Gemini mode: GEMINI_API_KEY is not configured in the server environment."
                )

            if execution_mode is not None:
                self._demo_mock_mode = execution_mode == "demo_mock"

            if cleaned_model is not None:
                self._active_model = cleaned_model
                self._model_overridden = True

            if thinking_level is not None:
                self._thinking_level = thinking_level
                self._thinking_overridden = True

        return self.effective_settings()

    def _cache_key(self, mode: ExecutionMode, model_id: str, has_api_key: bool) -> tuple[ExecutionMode, str, bool]:
        return (mode, normalize_model_id(model_id), has_api_key)

    def get_cached_verification(self, model_id: str) -> ModelVerificationState | None:
        eff = self.effective_settings()
        mode: ExecutionMode = "demo_mock" if eff.demo_mock_mode else "live_ai"
        key = self._cache_key(mode, model_id, eff.has_api_key)
        with self._lock:
            return self._verifications.get(key)

    def is_within_cooldown(self, model_id: str) -> bool:
        eff = self.effective_settings()
        mode: ExecutionMode = "demo_mock" if eff.demo_mock_mode else "live_ai"
        key = self._cache_key(mode, model_id, eff.has_api_key)
        now = self._clock()
        with self._lock:
            rec = self._verifications.get(key)
            if rec is None:
                return False
            return (now - rec.monotonic_ts) < eff.provider_verify_cooldown_seconds

    def record_verification(self, status: ProviderStatusResponse) -> ModelVerificationState:
        eff = self.effective_settings()
        key = self._cache_key(status.execution_mode, status.configured_model, eff.has_api_key)
        state = ModelVerificationState(
            model_id=key[1],
            status=status,
            checked_at_utc=datetime.now(UTC),
            monotonic_ts=self._clock(),
        )
        with self._lock:
            self._verifications[key] = state
        return state

    def _active_provider(self, eff: Settings, override: AIProvider | None) -> AIProvider:
        if override is not None:
            return override
        if eff.demo_mock_mode:
            return MockAIProvider()
        return GeminiProvider(eff)

    def resolve_provider_status(
        self,
        *,
        provider: AIProvider | None = None,
        verify_remote: bool = False,
    ) -> tuple[ProviderStatusResponse, datetime | None]:
        """Synchronously resolve unified status with cooldown-guarded caching."""
        eff = self.effective_settings()
        active_provider = self._active_provider(eff, provider)
        mode = active_provider.execution_mode

        if mode == "demo_mock" or not eff.has_api_key:
            return active_provider.get_status(verify_remote=False), None

        key = self._cache_key(mode, active_provider.model_name, eff.has_api_key)
        now = self._clock()
        with self._lock:
            cached = self._verifications.get(key)
            if not verify_remote:
                if cached is not None:
                    return cached.status, cached.checked_at_utc
                return active_provider.get_status(verify_remote=False), None
            if cached is not None and (now - cached.monotonic_ts) < eff.provider_verify_cooldown_seconds:
                return cached.status, cached.checked_at_utc

        fresh = active_provider.get_status(verify_remote=True)
        recorded = self.record_verification(fresh)
        return recorded.status, recorded.checked_at_utc

    async def resolve_provider_status_async(
        self,
        *,
        provider: AIProvider | None = None,
        verify_remote: bool = False,
    ) -> tuple[ProviderStatusResponse, datetime | None]:
        """Non-blocking async status & model verification writing to the authoritative cache."""
        eff = self.effective_settings()
        active_provider = self._active_provider(eff, provider)
        mode = active_provider.execution_mode

        if mode == "demo_mock" or not eff.has_api_key:
            return active_provider.get_status(verify_remote=False), None

        key = self._cache_key(mode, active_provider.model_name, eff.has_api_key)
        now = self._clock()
        with self._lock:
            cached = self._verifications.get(key)
            if not verify_remote:
                if cached is not None:
                    return cached.status, cached.checked_at_utc
                return active_provider.get_status(verify_remote=False), None
            if cached is not None and (now - cached.monotonic_ts) < eff.provider_verify_cooldown_seconds:
                return cached.status, cached.checked_at_utc

        if isinstance(active_provider, GeminiProvider):
            fresh = await active_provider.verify_model_async(model_id=active_provider.model_name)
        else:
            fresh = active_provider.get_status(verify_remote=True)
        recorded = self.record_verification(fresh)
        return recorded.status, recorded.checked_at_utc

    def catalog(self) -> list[GeminiModelSpec]:
        return list_supported_models()

    def compatibility(self, model_id: str | None = None) -> dict[str, object]:
        _, active_model, _ = self.current_selection()
        rep = inspect_model_compatibility(model_id or active_model)
        return {
            "model_id": rep.model_id,
            "known_in_catalog": rep.known_in_catalog,
            "is_deprecated": rep.is_deprecated,
            "supports_thinking_level": rep.supports_thinking_level,
            "max_input_tokens": rep.max_input_tokens,
            "max_output_tokens": rep.max_output_tokens,
            "warning": rep.warning,
            "replacement_model_id": rep.replacement_model_id,
        }
