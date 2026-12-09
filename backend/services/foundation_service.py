"""Service-layer orchestration connecting Phase 2 engines with AI providers."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from backend.ai.gemini_provider import GeminiProvider
from backend.ai.mock_provider import MockAIProvider
from backend.ai.provider import (
    AIProvider,
    ProviderConfigurationError,
    ProviderUnavailableError,
)
from backend.core.config import Settings
from backend.engines.accessibility_scorer import (
    AccessibilityScoreResult,
    score_palette_accessibility,
)
from backend.engines.color_extractor import ColorExtractionResult, extract_dominant_colors
from backend.engines.image_processor import ProcessedImage, process_image_bytes
from backend.engines.layout_analyzer import LayoutAnalysisResult, analyze_layout_geometry
from backend.engines.wcag_engine import PaletteContrastAnalysis, analyze_palette_contrast
from backend.schemas.analysis import StructuredVisualAnalysisResponse, VisualAnalysisRequest
from backend.schemas.health import HealthResponse, ProviderStatusResponse


@dataclass(frozen=True, slots=True)
class DeterministicPipelineResult:
    """Combined deterministic Phase 2 and Phase 3.1 CV/WCAG outputs."""

    processed_image: ProcessedImage
    color_result: ColorExtractionResult
    contrast_analysis: PaletteContrastAnalysis
    score_result: AccessibilityScoreResult
    layout_result: LayoutAnalysisResult | None
    total_processing_time_ms: int


class ProviderStatusCache:
    """Thread-safe cooldown cache guarding outbound provider verification probes."""

    def __init__(
        self,
        *,
        cooldown_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if isinstance(cooldown_seconds, bool) or cooldown_seconds <= 0:
            raise ValueError("cooldown_seconds must be positive.")
        self._cooldown_seconds = float(cooldown_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._cached_key: tuple[str, str, bool] | None = None
        self._cached_at: float = 0.0
        self._cached_response: ProviderStatusResponse | None = None

    def get_or_fetch(
        self,
        *,
        cache_key: tuple[str, str, bool],
        fetcher: Callable[[], ProviderStatusResponse],
    ) -> ProviderStatusResponse:
        now = self._clock()
        with self._lock:
            if (
                self._cached_response is not None
                and self._cached_key == cache_key
                and (now - self._cached_at) < self._cooldown_seconds
            ):
                return self._cached_response

        fresh = fetcher()
        recorded_at = self._clock()
        with self._lock:
            self._cached_key = cache_key
            self._cached_at = recorded_at
            self._cached_response = fresh
        return fresh


def select_ai_provider(settings: Settings) -> AIProvider:
    """Select MockAIProvider or GeminiProvider strictly from DEMO_MOCK_MODE."""
    if settings.demo_mock_mode:
        return MockAIProvider()
    return GeminiProvider(settings)


def get_health_status(settings: Settings) -> HealthResponse:
    """Return service health and deterministic engine readiness."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment.value,
        engines_ready=True,
        timestamp_utc=datetime.now(UTC),
    )


def get_provider_status(
    settings: Settings,
    *,
    verify_remote: bool = False,
    status_cache: ProviderStatusCache | None = None,
    provider: AIProvider | None = None,
) -> ProviderStatusResponse:
    """Inspect active provider readiness without leaking credentials or spamming upstream."""
    active_provider = provider or select_ai_provider(settings)
    if not verify_remote or active_provider.execution_mode == "demo_mock" or not settings.has_api_key:
        return active_provider.get_status(verify_remote=verify_remote)

    if status_cache is None:
        return active_provider.get_status(verify_remote=True)

    cache_key = (
        active_provider.execution_mode,
        active_provider.model_name,
        settings.has_api_key,
    )
    return status_cache.get_or_fetch(
        cache_key=cache_key,
        fetcher=lambda: active_provider.get_status(verify_remote=True),
    )


def run_deterministic_pipeline(
    image_bytes: bytes,
    settings: Settings,
    *,
    request: VisualAnalysisRequest | None = None,
) -> DeterministicPipelineResult:
    """Execute Phase 2 CV/WCAG engines plus deterministic scoring and layout analysis."""
    options = request or VisualAnalysisRequest()
    started_at = time.perf_counter()

    processed = process_image_bytes(
        image_bytes,
        max_file_bytes=settings.max_upload_bytes,
        max_dimension=settings.max_image_dimension,
        max_input_pixels=settings.max_input_pixels,
        background_rgb=options.background_rgb,
    )
    color_result = extract_dominant_colors(processed.rgb_array)
    contrast_analysis = analyze_palette_contrast(
        color_result.colors,
        text_size=options.text_size,
    )
    score_result = score_palette_accessibility(
        color_result.colors,
        contrast_analysis,
    )
    layout_result = (
        analyze_layout_geometry(processed.rgb_array)
        if options.include_layout_regions
        else None
    )

    elapsed_ms = max(0, int(round((time.perf_counter() - started_at) * 1000.0)))

    return DeterministicPipelineResult(
        processed_image=processed,
        color_result=color_result,
        contrast_analysis=contrast_analysis,
        score_result=score_result,
        layout_result=layout_result,
        total_processing_time_ms=elapsed_ms,
    )


def run_foundation_analysis(
    image_bytes: bytes,
    settings: Settings,
    *,
    request: VisualAnalysisRequest | None = None,
    provider: AIProvider | None = None,
) -> StructuredVisualAnalysisResponse:
    """Run deterministic pipeline and return mock output or fail closed in live mode."""
    active_provider = provider or select_ai_provider(settings)
    deterministic = run_deterministic_pipeline(
        image_bytes,
        settings,
        request=request,
    )

    if isinstance(active_provider, MockAIProvider):
        return active_provider.build_mock_visual_analysis(
            colors=deterministic.color_result.colors,
            contrast=deterministic.contrast_analysis,
            score_result=deterministic.score_result,
            layout=deterministic.layout_result,
            processing_time_ms=deterministic.total_processing_time_ms,
        )

    if not settings.has_api_key:
        raise ProviderConfigurationError(
            "GEMINI_API_KEY is required when DEMO_MOCK_MODE is disabled."
        )
    raise ProviderUnavailableError(
        "Live Gemini multimodal synthesis is not implemented in Phase 3.1; "
        "enable DEMO_MOCK_MODE=true for deterministic mock output."
    )
