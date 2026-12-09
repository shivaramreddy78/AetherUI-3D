"""Deterministic offline mock AI provider for DEMO_MOCK_MODE=true."""

from __future__ import annotations

from collections.abc import Sequence

from backend.ai.provider import AIProviderError
from backend.ai.reconciliation import reconcile_visual_intelligence
from backend.ai.recommendation_engine import build_deterministic_recommendations
from backend.engines.accessibility_scorer import AccessibilityScoreResult
from backend.engines.color_extractor import ColorExtractionResult
from backend.engines.image_processor import ProcessedImage
from backend.engines.layout_analyzer import LayoutAnalysisResult
from backend.engines.wcag_engine import PaletteContrastAnalysis
from backend.prompts.templates import PROMPT_VERSION
from backend.schemas.analysis import (
    ColorNode,
    DetectedComponent,
    StructuredVisualAnalysisResponse,
    VisualObservation,
)
from backend.schemas.base import ExecutionMode, IntelligenceProvenance
from backend.schemas.health import ProviderStatusResponse
from backend.schemas.recommendations import DesignRecommendation, RecommendationsResponse
from backend.schemas.synthesis import CodeSynthesisSpec, DesignTokens
from backend.schemas.visual_intelligence import (
    AnalysisMetadata,
    GeminiComponentDraft,
    GeminiObservationDraft,
    GeminiVisualIntelligencePayload,
    ProviderExecutionMetadata,
    VisualAnalysisResponse,
)


class MockAIProvider:
    """Deterministic local provider requiring zero credentials or network access."""

    MOCK_MODEL_ID = "mock-deterministic-v1"

    @property
    def provider_name(self) -> str:
        return "mock-deterministic"

    @property
    def execution_mode(self) -> ExecutionMode:
        return "demo_mock"

    @property
    def model_name(self) -> str:
        return self.MOCK_MODEL_ID

    def get_status(self, *, verify_remote: bool = False) -> ProviderStatusResponse:
        del verify_remote
        return ProviderStatusResponse(
            execution_mode=self.execution_mode,
            provider_name=self.provider_name,
            configured_model=self.MOCK_MODEL_ID,
            api_key_configured=False,
            live_integration_ready=False,
            model_verified=False,
            visual_intelligence_implemented=True,
            code_synthesis_implemented=True,
            availability_status="mock_ready",
            message=(
                "Deterministic mock mode is active: Phase 3.2 visual intelligence and Phase 3.3 "
                "code synthesis run offline with zero external API calls."
            ),
        )

    def health_check(self) -> bool:
        return True

    def normalize_error(self, exc: Exception) -> AIProviderError:
        if isinstance(exc, AIProviderError):
            return exc
        return AIProviderError("Mock provider encountered an unexpected internal error.")

    def build_mock_recommendations(
        self,
        *,
        colors: Sequence[ColorNode],
        contrast: PaletteContrastAnalysis,
        score_result: AccessibilityScoreResult,
    ) -> RecommendationsResponse:
        """Produce deterministic, evidence-tagged mock design recommendations."""
        recommendations: list[DesignRecommendation] = []
        primary_hex = colors[0].hex if colors else "#0F172A"

        if score_result.aa_passing_pairs < score_result.pair_count:
            recommendations.append(
                DesignRecommendation(
                    category="contrast",
                    problem="Some dominant palette pairs fall below normal-text WCAG AA (4.5:1).",
                    explanation=(
                        "If low-contrast palette pairs are used together for text and surfaces, "
                        "readability degrades for low-vision users."
                    ),
                    suggested_improvement=(
                        f"Pair primary surface {primary_hex} with high-contrast entries from "
                        f"auto_fixed_palette ({', '.join(score_result.auto_fixed_palette[:3])})."
                    ),
                    priority="high",
                    confidence=0.85,
                    supporting_evidence=[
                        f"{score_result.aa_passing_pairs}/{score_result.pair_count} palette pairs meet AA",
                        f"Peak measured contrast ratio: {score_result.max_contrast_ratio}:1",
                    ],
                    provenance="mock_simulated",
                )
            )
        else:
            recommendations.append(
                DesignRecommendation(
                    category="color",
                    problem="Verify semantic foreground/background role bindings in live UI.",
                    explanation=(
                        "Pairwise palette contrast is strong, though layout role evidence is "
                        "required to confirm text legibility."
                    ),
                    suggested_improvement="Audit rendered text layers against their immediate container backgrounds.",
                    priority="low",
                    confidence=0.8,
                    supporting_evidence=[
                        f"All {score_result.pair_count} measured palette pairs pass AA",
                        f"Scope: {contrast.scope}",
                    ],
                    provenance="mock_simulated",
                )
            )

        return RecommendationsResponse(
            execution_mode=self.execution_mode,
            model_used=self.MOCK_MODEL_ID,
            recommendations=recommendations,
        )

    def build_mock_code_spec(
        self,
        *,
        colors: Sequence[ColorNode],
        layout: LayoutAnalysisResult | None,
    ) -> CodeSynthesisSpec:
        """Build a deterministic HTML/Tailwind placeholder aligned with measured colors."""
        bg_hex = colors[0].hex if colors else "#0F172A"
        fg_hex = colors[1].hex if len(colors) > 1 else "#F8FAFC"
        accent_hex = colors[2].hex if len(colors) > 2 else "#38BDF8"

        region_count = len(layout.regions) if layout is not None else 0
        components = [
            DetectedComponent(
                type="region",
                label=f"Mock Geometric Container ({region.region_id})",
                depth_layer=region.depth_hint,
            )
            for region in (layout.regions[:4] if layout is not None else [])
        ] or [DetectedComponent(type="section", label="Mock Primary Canvas", depth_layer=0)]

        html_code = (
            f'<main class="min-h-screen p-8" style="background-color: {bg_hex}; color: {fg_hex};">\n'
            f'  <section class="mx-auto max-w-4xl rounded-xl border p-6" '
            f'style="border-color: {accent_hex};">\n'
            f'    <h1 class="text-2xl font-semibold">AetherUI 3D Mock Preview</h1>\n'
            f'    <p class="mt-2 text-sm opacity-90">Detected {region_count} geometric regions.</p>\n'
            f"  </section>\n"
            f"</main>"
        )

        token_colors = {f"palette_{idx + 1}": node.hex for idx, node in enumerate(colors)}
        return CodeSynthesisSpec(
            html_tailwind_code=html_code,
            tailwind_suggestions=["Use explicit contrast-checked foreground tokens over surface colors."],
            design_tokens=DesignTokens(
                colors=token_colors,
                spacing_scale=["4px", "8px", "16px", "24px", "32px"],
                typography_notes=["Mock mode: verify typography hierarchy with live multimodal analysis."],
            ),
            component_specs=components,
            execution_mode=self.execution_mode,
            model_used=self.MOCK_MODEL_ID,
            provenance="mock_simulated",
        )

    def build_mock_visual_analysis(
        self,
        *,
        colors: Sequence[ColorNode],
        contrast: PaletteContrastAnalysis,
        score_result: AccessibilityScoreResult,
        layout: LayoutAnalysisResult | None,
        processing_time_ms: int,
    ) -> StructuredVisualAnalysisResponse:
        """Assemble a complete deterministic mock response backed by real Phase 2 CV metrics."""
        recs = self.build_mock_recommendations(
            colors=colors,
            contrast=contrast,
            score_result=score_result,
        )
        code_spec = self.build_mock_code_spec(colors=colors, layout=layout)

        observations = [
            VisualObservation(
                category="palette",
                observation=(
                    f"[MOCK] Extracted {len(colors)} dominant sRGB color clusters led by "
                    f"{colors[0].hex if colors else 'N/A'}."
                ),
                confidence=1.0,
                provenance="deterministic_cv",
            ),
            VisualObservation(
                category="composition",
                observation="[MOCK] Simulated visual composition summary for offline Phase 3.1 testing.",
                confidence=0.5,
                provenance="mock_simulated",
            ),
        ]

        return StructuredVisualAnalysisResponse(
            accessibility_score=score_result.score,
            processing_time_ms=processing_time_ms,
            dominant_colors=list(colors),
            contrast_pairs=contrast.contrast_pairs,
            detected_components=code_spec.component_specs,
            ux_critique=[
                f"[MOCK] {rec.problem} {rec.suggested_improvement}"
                for rec in recs.recommendations
            ],
            auto_fixed_palette=score_result.auto_fixed_palette,
            html_tailwind_code=code_spec.html_tailwind_code,
            execution_mode=self.execution_mode,
            model_used=self.MOCK_MODEL_ID,
            accessibility_score_methodology=score_result.methodology,
            layout_regions=layout.regions if layout is not None else [],
            ai_observations=observations,
            uncertain_findings=[
                "Palette contrast pairs are candidates only; foreground/background text roles require live multimodal verification.",
                *(
                    [layout.limitations]
                    if layout is not None
                    else []
                ),
            ],
            provenance_map={
                "dominant_colors": "deterministic_cv",
                "contrast_pairs": "deterministic_wcag",
                "accessibility_score": "deterministic_wcag",
                "auto_fixed_palette": "deterministic_wcag",
                "layout_regions": "deterministic_cv",
                "ux_critique": "mock_simulated",
                "html_tailwind_code": "mock_simulated",
            },
        )

    def build_mock_visual_intelligence(
        self,
        *,
        processed_image: ProcessedImage,
        color_result: ColorExtractionResult,
        contrast: PaletteContrastAnalysis,
        score_result: AccessibilityScoreResult,
        layout: LayoutAnalysisResult | None,
        deterministic_time_ms: int,
    ) -> VisualAnalysisResponse:
        """Assemble a deterministic Phase 3.2 VisualAnalysisResponse without calling Gemini."""
        colors = color_result.colors
        regions = layout.regions if layout is not None else []
        lead_hex = colors[0].hex if colors else "#0F172A"

        comp_drafts = [
            GeminiComponentDraft(
                component_type="region",
                label=f"[MOCK] Geometric Region ({region.region_id})",
                depth_layer=region.depth_hint,
                matched_region_id=region.region_id,
                visual_role_notes=(
                    f"Simulated component placeholder anchored to {region.bbox.width}x{region.bbox.height}px region."
                ),
                confidence_band="low",
                uncertainty_note="Mock mode: semantic UI component role was not analyzed by Gemini.",
            )
            for region in regions[:5]
        ]

        obs_drafts = [
            GeminiObservationDraft(
                category="composition",
                observation=(
                    f"[MOCK] Simulated layout summary over {processed_image.processed_width}x"
                    f"{processed_image.processed_height}px canvas with {len(regions)} geometric regions."
                ),
                observation_type="inferred",
                confidence_band="low",
                cited_hex_colors=[lead_hex] if colors else [],
                cited_region_ids=[regions[0].region_id] if regions else [],
                uncertainty_note="Simulated offline mock observation; Gemini was not invoked.",
            ),
            GeminiObservationDraft(
                category="typography",
                observation="[MOCK] Typography characteristics cannot be verified in offline mock mode.",
                observation_type="inferred",
                confidence_band="low",
                uncertainty_note="Simulated mock placeholder; live multimodal inspection required for typography.",
            ),
        ]

        payload = GeminiVisualIntelligencePayload(
            composition_summary=(
                f"[MOCK] Offline deterministic analysis of {processed_image.image_format} input "
                f"({processed_image.processed_width}x{processed_image.processed_height}px)."
            ),
            visual_hierarchy="[MOCK] Simulated visual hierarchy derived strictly from OpenCV region sizes.",
            layout_organization=f"[MOCK] Detected {len(regions)} deterministic geometric bounding regions.",
            major_regions_summary=[
                f"[MOCK] {r.region_id}: {r.bbox.width}x{r.bbox.height}px ({r.area_pct:.1f}% area)"
                for r in regions[:4]
            ],
            typography_characteristics="[MOCK] Font family and type scale require live visual inspection.",
            color_relationships=(
                f"[MOCK] Palette spans {len(colors)} dominant clusters anchored by {lead_hex}."
            ),
            spacing_and_alignment="[MOCK] Spacing assessment simulated from OpenCV contour density.",
            visual_density=(
                "high"
                if (layout is not None and layout.overall_edge_density > 0.12)
                else "balanced"
            ),
            design_consistency="[MOCK] Consistency check simulated in offline demo mode.",
            usability_considerations=["[MOCK] Verify interactive states and focus visibility in live mode."],
            responsive_considerations=["[MOCK] Responsive behavior cannot be inferred from a static mock pass."],
            component_observations=comp_drafts,
            visual_observations=obs_drafts,
            recommendations=[],
            uncertain_inferences=[
                "DEMO_MOCK_MODE=true is active: AI observations are deterministic simulations, not Gemini outputs."
            ],
        )

        (
            layout_interp,
            comp_obs,
            vis_obs,
            _,
            uncertain,
        ) = reconcile_visual_intelligence(
            payload=payload,
            dominant_colors=colors,
            contrast_pairs=contrast.contrast_pairs,
            accessibility_score=score_result.score,
            layout_regions=regions,
            provenance="mock_simulated",
        )

        mock_recs = build_deterministic_recommendations(
            colors=colors,
            contrast=contrast,
            score_result=score_result,
            layout=layout,
            provenance="mock_simulated",
        )

        provenance_map: dict[str, IntelligenceProvenance] = {
            "dominant_colors": "computer_vision",
            "contrast_pairs": "computer_vision",
            "accessibility_score": "computer_vision",
            "auto_fixed_palette": "computer_vision",
            "layout_regions": "computer_vision",
            "layout_interpretation": "mock_simulated",
            "component_observations": "mock_simulated",
            "visual_observations": "mock_simulated",
            "recommendations": "mock_simulated",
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
            recommendations=mock_recs,
            uncertain_findings=uncertain,
            analysis_metadata=AnalysisMetadata(
                image_format=processed_image.image_format,
                original_width=processed_image.original_width,
                original_height=processed_image.original_height,
                processed_width=processed_image.processed_width,
                processed_height=processed_image.processed_height,
                sampled_pixel_count=color_result.sampled_pixel_count,
                total_processing_time_ms=deterministic_time_ms,
                deterministic_time_ms=deterministic_time_ms,
                ai_time_ms=0,
                external_transmission_occurred=False,
            ),
            provider_metadata=ProviderExecutionMetadata(
                execution_mode=self.execution_mode,
                provider_name=self.provider_name,
                model_used=self.MOCK_MODEL_ID,
                model_verified=False,
                prompt_version=PROMPT_VERSION,
                ai_called=False,
            ),
            provenance_map=provenance_map,
        )
