"""Async service orchestration for Phase 3.2 visual intelligence analysis."""

from __future__ import annotations

import anyio

from backend.ai.provider import AIProvider, ProviderConfigurationError
from backend.ai.visual_intelligence import VisualIntelligenceEngine
from backend.core.config import Settings
from backend.schemas.analysis import VisualAnalysisRequest
from backend.schemas.visual_intelligence import VisualAnalysisResponse
from backend.services.foundation_service import run_deterministic_pipeline, select_ai_provider


async def analyze_visual_design(
    image_bytes: bytes,
    settings: Settings,
    *,
    request: VisualAnalysisRequest | None = None,
    analysis_focus: str | None = None,
    media_resolution: str | None = None,
    provider: AIProvider | None = None,
) -> VisualAnalysisResponse:
    """Validate, preprocess, analyze deterministically, and enrich with AI/mock reasoning."""
    active_provider = provider or select_ai_provider(settings)

    # Fail fast before expensive CV/AI work when live mode lacks credentials.
    if not settings.demo_mock_mode and not settings.has_api_key:
        raise ProviderConfigurationError(
            "GEMINI_API_KEY is required when DEMO_MOCK_MODE is disabled."
        )

    deterministic = await anyio.to_thread.run_sync(
        lambda: run_deterministic_pipeline(image_bytes, settings, request=request)
    )
    engine = VisualIntelligenceEngine(settings=settings, provider=active_provider)
    return await engine.analyze(
        processed_image=deterministic.processed_image,
        color_result=deterministic.color_result,
        contrast_analysis=deterministic.contrast_analysis,
        score_result=deterministic.score_result,
        layout_result=deterministic.layout_result,
        deterministic_time_ms=deterministic.total_processing_time_ms,
        analysis_focus=analysis_focus,
        media_resolution=media_resolution,
    )
