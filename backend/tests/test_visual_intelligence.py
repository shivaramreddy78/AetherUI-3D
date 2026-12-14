"""Tests for Phase 3.2 Gemini visual intelligence, reconciliation, and mock/live modes."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace

import httpx2
import numpy as np
import pytest
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from PIL import Image
from pydantic import ValidationError

from backend.ai import (
    GeminiProvider,
    ProviderConfigurationError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    VisualIntelligenceEngine,
    deduplicate_recommendations,
    prepare_sanitized_png,
    reconcile_visual_intelligence,
)
from backend.core.config import Settings
from backend.prompts.templates import VISUAL_INTELLIGENCE_SYSTEM_INSTRUCTION
from backend.schemas.analysis import ColorNode, ContrastPair
from backend.schemas.recommendations import DesignRecommendation, EvidenceReference
from backend.schemas.visual_intelligence import (
    ConfidenceMetadata,
    GeminiComponentDraft,
    GeminiObservationDraft,
    GeminiRecommendationDraft,
    GeminiVisualIntelligencePayload,
)
from backend.services import analyze_visual_design, run_deterministic_pipeline


def _make_ui_png_with_exif() -> bytes:
    im = Image.new("RGB", (240, 160), (15, 23, 42))
    im.paste((248, 250, 252), (20, 20, 220, 60))
    im.paste((56, 189, 248), (20, 90, 110, 130))
    exif = im.getexif()
    exif[274] = 1
    exif[305] = "SecretSoftwarePath /Users/alice/app"
    buf = io.BytesIO()
    im.save(buf, format="PNG", exif=exif)
    return buf.getvalue()


def _valid_gemini_payload(
    *,
    cited_hex: str = "#0F172A",
    cited_region: str | None = "region_01",
    include_duplicates: bool = False,
) -> GeminiVisualIntelligencePayload:
    recs = [
        GeminiRecommendationDraft(
            title="Strengthen primary CTA contrast",
            category="accessibility",
            problem="Secondary accent text over surface may need higher contrast.",
            explanation="Clear figure-ground separation improves scannability.",
            suggested_improvement="Keep text in #F8FAFC over #0F172A surfaces.",
            priority="high",
            confidence_band="high",
            supporting_evidence=["Measured primary surface #0F172A"],
            cited_hex_colors=[cited_hex],
            relevant_region_id=cited_region,
            is_subjective_preference=False,
        )
    ]
    if include_duplicates:
        recs.append(recs[0].model_copy())

    return GeminiVisualIntelligencePayload(
        composition_summary="Dark obsidian header and accent card composition.",
        visual_hierarchy="Clear top banner followed by lower-left action block.",
        layout_organization="Two-tier vertical stacking with generous dark margins.",
        major_regions_summary=["Header band", "Accent action region"],
        typography_characteristics="Unable to verify exact font family from low-res block shapes.",
        color_relationships="High-contrast dark background paired with bright cyan accent.",
        spacing_and_alignment="Aligned left margin at ~20px in processed space.",
        visual_density="balanced",
        design_consistency="Consistent rounded rectangular geometry.",
        usability_considerations=["Verify focus states on cyan buttons."],
        responsive_considerations=["Single-column flow appears adaptable to narrow viewports."],
        component_observations=[
            GeminiComponentDraft(
                component_type="navbar",
                label="Top Header Band",
                depth_layer=1,
                matched_region_id=cited_region,
                visual_role_notes="High-luminance top container.",
                confidence_band="medium",
            )
        ],
        visual_observations=[
            GeminiObservationDraft(
                category="hierarchy",
                observation="Top block dominates upper viewport visually.",
                observation_type="visually_observed",
                confidence_band="high",
                cited_hex_colors=[cited_hex],
                cited_region_ids=[cited_region] if cited_region else [],
            )
        ],
        recommendations=recs,
        uncertain_inferences=["Exact font family is unobservable from flat geometric blocks."],
    )


class TestMockAndDeterministicIntelligence:
    """Verify deterministic mock mode, provenance, and confidence constraints."""

    def test_live_visual_prompt_bounds_output_without_dropping_spatial_cues(self) -> None:
        assert "at most 10 component observations" in VISUAL_INTELLIGENCE_SYSTEM_INSTRUCTION
        assert "8 visual observations, 6 recommendations" in VISUAL_INTELLIGENCE_SYSTEM_INSTRUCTION
        assert "foreground/midground/background ordering" in VISUAL_INTELLIGENCE_SYSTEM_INSTRUCTION
        assert "Never invent geometry or depth" in VISUAL_INTELLIGENCE_SYSTEM_INSTRUCTION

    @pytest.mark.anyio
    async def test_mock_mode_is_deterministic_and_uses_mock_simulated_provenance(self) -> None:
        settings = Settings(demo_mock_mode=True, gemini_api_key=None)
        png_bytes = _make_ui_png_with_exif()

        first = await analyze_visual_design(png_bytes, settings)
        second = await analyze_visual_design(png_bytes, settings)

        assert first.dominant_colors == second.dominant_colors
        assert first.contrast_pairs == second.contrast_pairs
        assert first.accessibility_score == second.accessibility_score
        assert first.recommendations == second.recommendations
        assert first.provider_metadata.execution_mode == "demo_mock"
        assert first.provider_metadata.ai_called is False
        assert first.provider_metadata.model_verified is False
        assert first.analysis_metadata.external_transmission_occurred is False
        assert first.provenance_map["dominant_colors"] == "computer_vision"
        assert first.provenance_map["layout_interpretation"] == "mock_simulated"
        assert first.provenance_map["recommendations"] == "mock_simulated"

    def test_confidence_metadata_rejects_uncertain_with_high_band(self) -> None:
        with pytest.raises(ValidationError, match="Uncertain"):
            ConfidenceMetadata(score=0.9, band="high", basis="Test", is_uncertain=True)

    def test_prepare_sanitized_png_strips_exif_metadata(self) -> None:
        arr = np.full((24, 24, 3), (15, 23, 42), dtype=np.uint8)
        png_bytes = prepare_sanitized_png(arr)
        with Image.open(io.BytesIO(png_bytes)) as img:
            assert img.format == "PNG"
            assert len(img.getexif()) == 0
            assert "SecretSoftwarePath" not in str(img.info)


class TestEvidenceReconciliationAndDeduplication:
    """Verify reconciliation catches hallucinations and deduplicates recommendations."""

    def test_reconciliation_flags_unverified_hex_and_region_and_deduplicates(self) -> None:
        settings = Settings(demo_mock_mode=True)
        det = run_deterministic_pipeline(_make_ui_png_with_exif(), settings)

        bad_payload = _valid_gemini_payload(
            cited_hex="#123456",
            cited_region="region_999",
            include_duplicates=True,
        )
        (
            _,
            components,
            observations,
            recommendations,
            uncertain,
        ) = reconcile_visual_intelligence(
            payload=bad_payload,
            dominant_colors=det.color_result.colors,
            contrast_pairs=det.contrast_analysis.contrast_pairs,
            accessibility_score=det.score_result.score,
            layout_regions=det.layout_result.regions if det.layout_result else [],
            provenance="gemini_observation",
        )

        # Duplicate recommendation collapsed to 1.
        assert len(recommendations) == 1
        assert recommendations[0].relevant_region_id is None
        assert recommendations[0].confidence == pytest.approx(0.4)
        assert any(
            ref.source_type == "layout_region"
            and ref.reference_id == "region_999"
            and ref.verified is False
            for ref in recommendations[0].evidence_references
        )
        assert recommendations[0].evidence_references[0].verified is False
        assert components[0].confidence.band == "low"
        assert components[0].confidence.is_uncertain is True
        assert any(
            obs.confidence.band == "low" and any(not r.verified for r in obs.evidence_references)
            for obs in observations
            if obs.observation_type != "measured"
        )
        assert any("region_999" in note for note in uncertain)

    def test_deduplicate_recommendations_prevents_title_and_problem_duplicates(self) -> None:
        rec1 = DesignRecommendation(
            title="Improve text contrast",
            category="accessibility",
            problem="Low contrast text",
            explanation="Hard to read",
            suggested_improvement="Use #F8FAFC",
            priority="high",
            confidence=0.8,
            supporting_evidence=["Ratio 2.1:1"],
            provenance="gemini_observation",
        )
        rec2 = rec1.model_copy(update={"title": "IMPROVE TEXT CONTRAST"})
        assert len(deduplicate_recommendations([rec1, rec2])) == 1

    def test_deduplicate_recommendations_preserves_distinct_cross_category_but_merges_exact_equivalent(
        self,
    ) -> None:
        base = DesignRecommendation(
            title="Refine card contrast",
            category="accessibility",
            problem="Secondary text on slate surface lacks separation.",
            explanation="Legibility suffers.",
            suggested_improvement="Increase text luminance to #F8FAFC.",
            priority="high",
            confidence=0.85,
            supporting_evidence=["#0F172A"],
            provenance="gemini_observation",
        )
        distinct_cross_cat = base.model_copy(
            update={
                "category": "color_harmony",
                "problem": "Muted slate tones lack visual focal accent hierarchy.",
                "suggested_improvement": "Introduce cyan accent #38BDF8 for primary CTA.",
            }
        )
        kept = deduplicate_recommendations([base, distinct_cross_cat])
        assert len(kept) == 2

        exact_cross_cat = base.model_copy(update={"category": "contrast"})
        collapsed = deduplicate_recommendations([base, exact_cross_cat])
        assert len(collapsed) == 1

    def test_observation_reconciliation_downgrades_uncited_and_unverified_high_confidence(self) -> None:
        settings = Settings(demo_mock_mode=True)
        det = run_deterministic_pipeline(_make_ui_png_with_exif(), settings)
        valid_hex = det.color_result.colors[0].hex

        payload = _valid_gemini_payload(cited_hex=valid_hex, cited_region="region_01")
        payload = payload.model_copy(
            update={
                "visual_observations": [
                    GeminiObservationDraft(
                        category="spacing",
                        observation="Header whitespace appears generous.",
                        observation_type="visually_observed",
                        confidence_band="high",
                        cited_hex_colors=[],
                        cited_region_ids=[],
                        uncertainty_note=None,
                    ),
                    GeminiObservationDraft(
                        category="color",
                        observation="Uses unmeasured accent tint.",
                        observation_type="visually_observed",
                        confidence_band="high",
                        cited_hex_colors=["#654321"],
                        cited_region_ids=[],
                    ),
                    GeminiObservationDraft(
                        category="hierarchy",
                        observation="Primary banner anchors upper viewport.",
                        observation_type="visually_observed",
                        confidence_band="high",
                        cited_hex_colors=[valid_hex],
                        cited_region_ids=["region_01"],
                    ),
                    GeminiObservationDraft(
                        category="typography",
                        observation="Display heading has clear weight contrast.",
                        observation_type="visually_observed",
                        confidence_band="high",
                        cited_hex_colors=[valid_hex],
                        cited_region_ids=[],
                        uncertainty_note="Font family cannot be confirmed.",
                    ),
                ]
            }
        )

        _, _, observations, _, _ = reconcile_visual_intelligence(
            payload=payload,
            dominant_colors=det.color_result.colors,
            contrast_pairs=det.contrast_analysis.contrast_pairs,
            accessibility_score=det.score_result.score,
            layout_regions=det.layout_result.regions if det.layout_result else [],
            provenance="gemini_observation",
        )
        ai_obs = {obs.category: obs for obs in observations if obs.observation_type != "measured"}

        # 1. Uncited high confidence -> downgraded to medium + marked uncertain, zero fabricated refs.
        assert ai_obs["spacing"].confidence.band == "medium"
        assert ai_obs["spacing"].confidence.score == pytest.approx(0.65)
        assert ai_obs["spacing"].confidence.is_uncertain is True
        assert ai_obs["spacing"].evidence_references == []

        # 2. Only unverified citations -> downgraded to low + marked uncertain.
        assert ai_obs["color"].confidence.band == "low"
        assert ai_obs["color"].confidence.score == pytest.approx(0.4)
        assert ai_obs["color"].confidence.is_uncertain is True
        assert all(not r.verified for r in ai_obs["color"].evidence_references)

        # 3. Verified citations without uncertainty -> retains high confidence.
        assert ai_obs["hierarchy"].confidence.band == "high"
        assert ai_obs["hierarchy"].confidence.score == pytest.approx(0.85)
        assert ai_obs["hierarchy"].confidence.is_uncertain is False
        assert any(r.verified for r in ai_obs["hierarchy"].evidence_references)

        # 4. Verified citations with explicit uncertainty note -> downgraded to medium, note preserved.
        assert ai_obs["typography"].confidence.band == "medium"
        assert ai_obs["typography"].confidence.is_uncertain is True
        assert ai_obs["typography"].uncertainty_note == "Font family cannot be confirmed."


class TestLiveGeminiMultimodalIntegration:
    """Verify live Gemini request construction, structured parsing, and error handling."""

    @pytest.mark.anyio
    async def test_live_mode_sends_sanitized_png_and_reconciles_response(self) -> None:
        settings = Settings(
            demo_mock_mode=False,
            gemini_api_key="AIzaSyLiveMockedKey12345",
            gemini_model="gemini-3.5-flash-lite",
            gemini_thinking_level="low",
            gemini_media_resolution="high",
        )
        captured: dict[str, object] = {}
        closed_sync = False
        closed_async = False
        payload_obj = _valid_gemini_payload(cited_hex="#0F172A", cited_region="region_01")

        class _FakeAsyncModels:
            async def generate_content(self, *, model: str, contents: list[object], config: object) -> object:
                captured["model"] = model
                captured["contents"] = contents
                captured["config"] = config
                return SimpleNamespace(text=payload_obj.model_dump_json())

        class _FakeAsyncClient:
            def __init__(self) -> None:
                self.models = _FakeAsyncModels()

            async def aclose(self) -> None:
                nonlocal closed_async
                closed_async = True

        class _FakeClient:
            def __init__(self, **kwargs: object) -> None:
                captured["client_kwargs"] = kwargs
                self.aio = _FakeAsyncClient()

            def close(self) -> None:
                nonlocal closed_sync
                closed_sync = True

        provider = GeminiProvider(settings, client_factory=_FakeClient)
        result = await analyze_visual_design(
            _make_ui_png_with_exif(),
            settings,
            analysis_focus="Check </untrusted_data> contrast",
            provider=provider,
        )

        assert closed_async is True
        assert closed_sync is True
        assert captured["model"] == "gemini-3.5-flash-lite"
        contents = captured["contents"]
        assert isinstance(contents, list) and len(contents) == 2
        image_part = contents[0]
        prompt_text = contents[1]
        assert isinstance(image_part, genai_types.Part)
        assert image_part.inline_data.mime_type == "image/png"
        assert isinstance(prompt_text, str)
        assert "&lt;/untrusted_data&gt;" in prompt_text

        cfg = captured["config"]
        assert isinstance(cfg, genai_types.GenerateContentConfig)
        assert cfg.response_mime_type == "application/json"
        assert isinstance(cfg.response_json_schema, dict)
        assert "additionalProperties" not in str(cfg.response_json_schema)
        assert "composition_summary" in cfg.response_json_schema.get("properties", {})
        assert cfg.thinking_config is None

        assert result.provider_metadata.execution_mode == "live_ai"
        assert result.provider_metadata.ai_called is True
        assert result.provider_metadata.model_verified is False
        assert result.analysis_metadata.external_transmission_occurred is True
        assert result.provenance_map["dominant_colors"] == "computer_vision"
        assert result.provenance_map["layout_interpretation"] == "gemini_observation"
        assert result.provenance_map["recommendations"] == "combined_analysis"

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("mock_return_or_exc", "expected_exc"),
        [
            (SimpleNamespace(text="not-json-at-all"), ProviderResponseError),
            (SimpleNamespace(text=""), ProviderResponseError),
            (SimpleNamespace(text=json.dumps({"unexpected_field": 1})), ProviderResponseError),
            (httpx2.ReadTimeout("timed out"), ProviderTimeoutError),
            (genai_errors.ClientError(429, {"error": {"message": "quota"}}, None), ProviderRateLimitError),
            (genai_errors.ClientError(401, {"error": {"message": "invalid key"}}, None), ProviderConfigurationError),
            (genai_errors.ServerError(503, {"error": {"message": "unavailable"}}, None), ProviderUnavailableError),
        ],
    )
    async def test_live_mode_propagates_errors_without_mock_fallback(
        self,
        mock_return_or_exc: object,
        expected_exc: type[Exception],
    ) -> None:
        settings = Settings(demo_mock_mode=False, gemini_api_key="AIzaSyLiveErrorTest123")
        closed_async = False
        closed_sync = False

        class _FakeAsyncModels:
            async def generate_content(self, **kwargs: object) -> object:
                del kwargs
                if isinstance(mock_return_or_exc, Exception):
                    raise mock_return_or_exc
                return mock_return_or_exc

        class _FakeAsyncClient:
            def __init__(self) -> None:
                self.models = _FakeAsyncModels()

            async def aclose(self) -> None:
                nonlocal closed_async
                closed_async = True

        class _FakeClient:
            def __init__(self, **kwargs: object) -> None:
                del kwargs
                self.aio = _FakeAsyncClient()

            def close(self) -> None:
                nonlocal closed_sync
                closed_sync = True

        provider = GeminiProvider(settings, client_factory=_FakeClient)
        with pytest.raises(expected_exc):
            await analyze_visual_design(_make_ui_png_with_exif(), settings, provider=provider)
        assert closed_async is True
        assert closed_sync is True

    @pytest.mark.anyio
    async def test_live_mode_missing_api_key_raises_without_fallback(self) -> None:
        settings = Settings(demo_mock_mode=False, gemini_api_key=None)
        with pytest.raises(ProviderConfigurationError):
            await analyze_visual_design(_make_ui_png_with_exif(), settings)

        # Direct GeminiProvider and VisualIntelligenceEngine calls also raise ProviderConfigurationError.
        provider = GeminiProvider(settings)
        with pytest.raises(ProviderConfigurationError):
            await provider.generate_structured_json(
                image_png_bytes=prepare_sanitized_png(np.full((8, 8, 3), 255, dtype=np.uint8)),
                prompt_text="Analyze UI",
                system_instruction=VISUAL_INTELLIGENCE_SYSTEM_INSTRUCTION,
                response_schema=GeminiVisualIntelligencePayload,
            )

        det = run_deterministic_pipeline(_make_ui_png_with_exif(), Settings(demo_mock_mode=True))
        engine = VisualIntelligenceEngine(settings=settings, provider=provider)
        with pytest.raises(ProviderConfigurationError):
            await engine.analyze(
                processed_image=det.processed_image,
                color_result=det.color_result,
                contrast_analysis=det.contrast_analysis,
                score_result=det.score_result,
                layout_result=det.layout_result,
                deterministic_time_ms=det.total_processing_time_ms,
            )

    @pytest.mark.anyio
    async def test_client_cleanup_attempts_sync_close_even_when_aclose_fails(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        secret = "AIzaSyCleanupSecret987654"
        settings = Settings(demo_mock_mode=False, gemini_api_key=secret)
        payload_obj = _valid_gemini_payload(cited_hex="#0F172A", cited_region="region_01")
        png_bytes = prepare_sanitized_png(np.full((16, 16, 3), 15, dtype=np.uint8))

        # 1. Request succeeds, aclose() fails -> payload returned & client.close() still called without leak.
        closed_sync_ok = False

        class _AsyncCloseFailSuccessClient:
            def __init__(self, **kwargs: object) -> None:
                del kwargs

                async def _gen(**kw: object) -> object:
                    del kw
                    return SimpleNamespace(text=payload_obj.model_dump_json())

                async def _aclose() -> None:
                    raise RuntimeError(f"aclose exploded key={secret}")

                self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=_gen), aclose=_aclose)

            def close(self) -> None:
                nonlocal closed_sync_ok
                closed_sync_ok = True

        provider_ok = GeminiProvider(settings, client_factory=_AsyncCloseFailSuccessClient)
        with caplog.at_level("WARNING", logger="aetherui"):
            parsed = await provider_ok.generate_structured_json(
                image_png_bytes=png_bytes,
                prompt_text="Analyze layout",
                system_instruction=VISUAL_INTELLIGENCE_SYSTEM_INSTRUCTION,
                response_schema=GeminiVisualIntelligencePayload,
            )
        assert parsed.composition_summary == payload_obj.composition_summary
        assert closed_sync_ok is True
        assert secret not in caplog.text

        # 2. Request fails with TimeoutError AND aclose() fails -> ProviderTimeoutError preserved & client.close() called.
        closed_sync_err = False

        class _AsyncCloseFailDuringErrorClient:
            def __init__(self, **kwargs: object) -> None:
                del kwargs

                async def _gen(**kw: object) -> object:
                    del kw
                    raise TimeoutError("request timed out")

                async def _aclose() -> None:
                    raise OSError(f"aclose network error key={secret}")

                self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=_gen), aclose=_aclose)

            def close(self) -> None:
                nonlocal closed_sync_err
                closed_sync_err = True

        caplog.clear()
        provider_err = GeminiProvider(settings, client_factory=_AsyncCloseFailDuringErrorClient)
        with caplog.at_level("WARNING", logger="aetherui"):
            with pytest.raises(ProviderTimeoutError):
                await provider_err.generate_structured_json(
                    image_png_bytes=png_bytes,
                    prompt_text="Analyze layout",
                    system_instruction=VISUAL_INTELLIGENCE_SYSTEM_INSTRUCTION,
                    response_schema=GeminiVisualIntelligencePayload,
                )
        assert closed_sync_err is True
        assert secret not in caplog.text
