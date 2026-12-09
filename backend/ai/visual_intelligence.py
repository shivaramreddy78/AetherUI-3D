"""Complete Gemini and Mock visual intelligence orchestration engine."""

from __future__ import annotations

import time

from backend.ai.gemini_provider import GeminiProvider, prepare_sanitized_png
from backend.ai.mock_provider import MockAIProvider
from backend.ai.provider import AIProvider, ProviderConfigurationError
from backend.ai.reconciliation import deduplicate_recommendations, reconcile_visual_intelligence
from backend.ai.recommendation_engine import build_deterministic_recommendations
from backend.core.config import ConfigurationError, Settings
from backend.engines.accessibility_scorer import AccessibilityScoreResult
from backend.engines.color_extractor import ColorExtractionResult
from backend.engines.image_processor import ProcessedImage
from backend.engines.layout_analyzer import LayoutAnalysisResult
from backend.engines.wcag_engine import PaletteContrastAnalysis
from backend.prompts.templates import (
    PROMPT_VERSION,
    VISUAL_INTELLIGENCE_SYSTEM_INSTRUCTION,
    build_visual_intelligence_prompt,
)
from backend.schemas.base import IntelligenceProvenance
from backend.schemas.visual_intelligence import (
    AnalysisMetadata,
    GeminiVisualIntelligencePayload,
    ProviderExecutionMetadata,
    VisualAnalysisResponse,
)


class VisualIntelligenceEngine:
    """Coordinates deterministic CV telemetry with Gemini or Mock visual reasoning."""

    def __init__(self, settings: Settings, provider: AIProvider) -> None:
        self._settings = settings
        self._provider = provider

    async def analyze(
        self,
        *,
        processed_image: ProcessedImage,
        color_result: ColorExtractionResult,
        contrast_analysis: PaletteContrastAnalysis,
        score_result: AccessibilityScoreResult,
        layout_result: LayoutAnalysisResult | None,
        deterministic_time_ms: int,
        analysis_focus: str | None = None,
        media_resolution: str | None = None,
    ) -> VisualAnalysisResponse:
        """Produce a reconciled VisualAnalysisResponse in Mock or Live AI mode."""
        if isinstance(self._provider, MockAIProvider):
            return self._provider.build_mock_visual_intelligence(
                processed_image=processed_image,
                color_result=color_result,
                contrast=contrast_analysis,
                score_result=score_result,
                layout=layout_result,
                deterministic_time_ms=deterministic_time_ms,
            )

        if not isinstance(self._provider, GeminiProvider):
            raise ProviderConfigurationError("Unsupported AI provider configured for visual analysis.")

        try:
            self._settings.require_live_credentials()
        except ConfigurationError as exc:
            raise ProviderConfigurationError(
                "GEMINI_API_KEY is required when DEMO_MOCK_MODE is disabled."
            ) from exc

        colors = color_result.colors
        contrast = contrast_analysis
        layout = layout_result
        regions = layout.regions if layout is not None else []
        proc = processed_image

        sanitized_png = prepare_sanitized_png(proc.rgb_array)
        prompt_text = build_visual_intelligence_prompt(
            dominant_colors=colors,
            contrast_pairs=contrast.contrast_pairs,
            accessibility_score=score_result.score,
            layout_regions=regions,
            image_dimensions=(proc.processed_width, proc.processed_height),
            analysis_focus=analysis_focus,
        )

        ai_started = time.perf_counter()
        ai_payload = await self._provider.generate_structured_json(
            image_png_bytes=sanitized_png,
            prompt_text=prompt_text,
            system_instruction=VISUAL_INTELLIGENCE_SYSTEM_INSTRUCTION,
            response_schema=GeminiVisualIntelligencePayload,
            media_resolution=media_resolution or self._settings.gemini_media_resolution,
        )
        ai_ms = max(0, int(round((time.perf_counter() - ai_started) * 1000.0)))

        (
            layout_interp,
            comp_obs,
            vis_obs,
            ai_recs,
            uncertain_findings,
        ) = reconcile_visual_intelligence(
            payload=ai_payload,
            dominant_colors=colors,
            contrast_pairs=contrast.contrast_pairs,
            accessibility_score=score_result.score,
            layout_regions=regions,
            provenance="gemini_observation",
        )

        det_recs = build_deterministic_recommendations(
            colors=colors,
            contrast=contrast,
            score_result=score_result,
            layout=layout,
            provenance="computer_vision",
        )
        merged_recs = deduplicate_recommendations([*ai_recs, *det_recs])

        provenance_map: dict[str, IntelligenceProvenance] = {
            "dominant_colors": "computer_vision",
            "contrast_pairs": "computer_vision",
            "accessibility_score": "computer_vision",
            "auto_fixed_palette": "computer_vision",
            "layout_regions": "computer_vision",
            "layout_interpretation": "gemini_observation",
            "component_observations": "combined_analysis",
            "visual_observations": "combined_analysis",
            "recommendations": "combined_analysis",
        }

        return VisualAnalysisResponse(
            dominant_colors=list(colors),
            contrast_pairs=contrast.contrast_pairs,
            accessibility_score=score_result.score,
            accessibility_score_methodology=score_result.methodology,
            accessibility_limitations=score_result.limitations,
            auto_fixed_palette=score_result.auto_fixed_palette,
            layout_regions=regions,
            layout_limitations=layout.limitations if layout is not None else "Layout geometry disabled.",
            layout_interpretation=layout_interp,
            component_observations=comp_obs,
            visual_observations=vis_obs,
            recommendations=merged_recs,
            uncertain_findings=uncertain_findings,
            analysis_metadata=AnalysisMetadata(
                image_format=proc.image_format,
                original_width=proc.original_width,
                original_height=proc.original_height,
                processed_width=proc.processed_width,
                processed_height=proc.processed_height,
                sampled_pixel_count=color_result.sampled_pixel_count,
                total_processing_time_ms=deterministic_time_ms + ai_ms,
                deterministic_time_ms=deterministic_time_ms,
                ai_time_ms=ai_ms,
                external_transmission_occurred=True,
            ),
            provider_metadata=ProviderExecutionMetadata(
                execution_mode=self._provider.execution_mode,
                provider_name=self._provider.provider_name,
                model_used=self._provider.model_name,
                model_verified=False,
                prompt_version=PROMPT_VERSION,
                ai_called=True,
            ),
            provenance_map=provenance_map,
        )
