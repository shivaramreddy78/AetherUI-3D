"""Tests for Phase 3.3 deterministic mock synthesis and live Gemini synthesis integration."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx2
import pytest
from google import genai
from google.genai import _transformers
from google.genai import errors as genai_errors

from backend.ai import (
    GeminiCodeSynthesisProvider,
    GeminiProvider,
    ProviderConfigurationError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from backend.core.config import Settings
from backend.engines.design_spec_builder import build_design_spec_ir
from backend.schemas.synthesis import (
    GeminiCodeSynthesisPayload,
    GeminiGeneratedFileDraft,
    GeminiTraceabilityDraft,
    SynthesisRequestOptions,
    SynthesisTarget,
)
from backend.schemas.visual_intelligence import (
    GeminiComponentDraft,
    GeminiObservationDraft,
    GeminiRecommendationDraft,
    GeminiVisualIntelligencePayload,
)
from backend.services.code_synthesis_service import (
    SynthesisValidationError,
    synthesize_ui_from_upload,
)
from backend.services.visual_intelligence_service import analyze_visual_design
from backend.tests.test_analysis_api_asgi import _encode_sample_image


def _mock_visual_payload(hex_code: str = "#0F172A") -> GeminiVisualIntelligencePayload:
    return GeminiVisualIntelligencePayload(
        composition_summary="Structured dark header and card layout.",
        visual_hierarchy="Clear primary header and stacked action regions.",
        layout_organization="Header and multi-card content grid.",
        major_regions_summary=["Header strip", "Primary panel"],
        typography_characteristics="Clean geometric sans proportions inferred visually.",
        color_relationships=f"Dark obsidian base anchored at {hex_code}.",
        spacing_and_alignment="Consistent outer margins.",
        visual_density="balanced",
        design_consistency="Uniform surface corners.",
        usability_considerations=["Verify keyboard focus visibility."],
        responsive_considerations=["Single column below md breakpoint."],
        component_observations=[
            GeminiComponentDraft(
                component_type="navbar",
                label="Top Navigation Header",
                depth_layer=1,
                matched_region_id="region_01",
                visual_role_notes="Primary header band.",
                confidence_band="high",
            )
        ],
        visual_observations=[
            GeminiObservationDraft(
                category="hierarchy",
                observation="Header band anchors top viewport.",
                observation_type="visually_observed",
                confidence_band="high",
                cited_hex_colors=[hex_code],
                cited_region_ids=["region_01"],
            )
        ],
        recommendations=[
            GeminiRecommendationDraft(
                title="Preserve focus outlines on interactive buttons",
                category="accessibility",
                problem="Low contrast focus rings hamper keyboard users.",
                explanation="Clear focus rings support WCAG keyboard navigation.",
                suggested_improvement="Use focus-visible outline using safe contrast tokens.",
                priority="high",
                confidence_band="high",
                supporting_evidence=[f"Measured color {hex_code}"],
                cited_hex_colors=[hex_code],
                relevant_region_id="region_01",
            )
        ],
        uncertain_inferences=["Exact font family unconfirmed from bitmap."],
    )


def _valid_synthesis_payload() -> GeminiCodeSynthesisPayload:
    return GeminiCodeSynthesisPayload(
        files=[
            GeminiGeneratedFileDraft(
                path="src/tokens/theme.ts",
                file_type="ts",
                source_code="export const aetherColors = { primary: '#0F172A', text: '#F8FAFC' } as const;\n",
                ir_node_ids=["ir_root"],
                assumption_ids=["asm_typography"],
            ),
            GeminiGeneratedFileDraft(
                path="src/App.tsx",
                file_type="tsx",
                source_code=(
                    "import React from 'react';\n"
                    "import { aetherColors } from './tokens/theme';\n"
                    "export default function App() {\n"
                    "  return (\n"
                    "    <div style={{ backgroundColor: aetherColors.primary, color: aetherColors.text }}>\n"
                    "      <header><nav aria-label='Main'>Nav</nav></header>\n"
                    "      <main className='grid md:grid-cols-2 gap-4 p-6'>\n"
                    "        <button type='button' className='focus-visible:outline'>Go</button>\n"
                    "      </main>\n"
                    "    </div>\n"
                    "  );\n"
                    "}\n"
                ),
                ir_node_ids=["ir_01", "ir_nonexistent"],
                assumption_ids=["asm_spacing"],
            ),
        ],
        traceability_links=[
            GeminiTraceabilityDraft(
                file_path="src/App.tsx",
                ir_node_ids=["ir_01", "ir_nonexistent"],
                evidence_ids=["color:#0F172A", "color:#BADBAD"],
                assumption_ids=["asm_spacing", "asm_fake"],
            )
        ],
        applied_recommendations=["Preserve focus outlines on interactive buttons"],
        additional_assumptions=["Assumes neutral border radius 12px."],
    )


def test_google_genai_t_schema_supports_gemini_code_synthesis_payload() -> None:
    client = genai.Client(api_key="AIzaSyDummyKeyForLocalSchemaCheckOnly123")
    try:
        schema_obj = _transformers.t_schema(client, GeminiCodeSynthesisPayload)
        props = set((schema_obj.properties or {}).keys())
        assert {
            "files",
            "traceability_links",
            "applied_recommendations",
            "additional_assumptions",
            "implementation_notes",
        }.issubset(props)
    finally:
        client.close()


class TestMockCodeSynthesis:
    """Verify deterministic offline mock synthesis across HTML and React targets."""

    @pytest.mark.anyio
    @pytest.mark.parametrize("framework", ["html", "react"])
    async def test_mock_synthesis_is_deterministic_offline_and_valid(self, framework: str) -> None:
        settings = Settings(demo_mock_mode=True, gemini_api_key=None)
        png_bytes = _encode_sample_image("PNG")
        options = SynthesisRequestOptions(
            target=SynthesisTarget(
                framework=framework,  # type: ignore[arg-type]
                styling_system="tailwind",
                typescript=(framework == "react"),
            ),
            include_legacy_spec=True,
        )

        first = await synthesize_ui_from_upload(png_bytes, settings, options=options)
        second = await synthesize_ui_from_upload(png_bytes, settings, options=options)

        assert [f.model_dump() for f in first.files] == [f.model_dump() for f in second.files]
        assert first.design_spec_ir == second.design_spec_ir
        assert first.validation.passed is True
        assert first.validation.tsc_verified is False
        assert first.validation.runtime_executed is False
        assert first.validation.execution_performed is False
        assert first.provider_metadata.execution_mode == "demo_mock"
        assert first.provider_metadata.ai_called is False
        assert first.provider_metadata.external_transmission_occurred is False
        assert first.provider_metadata.persisted is False
        assert first.provenance_map["generated_files"] == "mock_simulated"
        assert first.legacy_spec is not None
        assert first.legacy_spec.provenance == "mock_simulated"


class TestLiveGeminiCodeSynthesis:
    """Verify two-stage live synthesis sends no image in stage 2 and reconciles traceability."""

    @pytest.mark.anyio
    async def test_live_synthesis_uses_ir_only_and_reconciles_unverified_refs(self) -> None:
        settings = Settings(
            demo_mock_mode=False,
            gemini_api_key="AIzaSyLiveSynthKey123456",
            gemini_model="gemini-3.8-flash",
            gemini_synthesis_model="gemini-3.8-synth",
            ai_synthesis_max_output_tokens=12288,
            ai_synthesis_timeout_seconds=45.0,
        )
        visual_payload = _mock_visual_payload()
        synth_payload = _valid_synthesis_payload()
        calls: list[dict[str, object]] = []

        class _FakeAsyncModels:
            async def generate_content(
                self,
                *,
                model: str,
                contents: list[object],
                config: object,
            ) -> object:
                calls.append({"model": model, "contents": contents, "config": config})
                if "files" in (getattr(config, "response_json_schema", None) or {}).get("properties", {}):
                    return SimpleNamespace(text=synth_payload.model_dump_json())
                return SimpleNamespace(text=visual_payload.model_dump_json())

        class _FakeAsyncClient:
            def __init__(self) -> None:
                self.models = _FakeAsyncModels()

            async def aclose(self) -> None:
                return None

        class _FakeClient:
            def __init__(self, **kwargs: object) -> None:
                del kwargs
                self.aio = _FakeAsyncClient()

            def close(self) -> None:
                return None

        provider = GeminiProvider(settings, client_factory=_FakeClient)
        result = await synthesize_ui_from_upload(
            _encode_sample_image("PNG"),
            settings,
            options=SynthesisRequestOptions(
                target=SynthesisTarget(framework="react", styling_system="tailwind", typescript=True),
                custom_instructions="Keep header spacious.",
            ),
            provider=provider,
        )

        # Stage 1 sent [Part, str] to visual model; Stage 2 sent [Part, str] (screenshot + IR) to synthesis.
        assert len(calls) == 2
        assert calls[0]["model"] == "gemini-3.8-flash"
        assert len(calls[0]["contents"]) == 2  # type: ignore[arg-type]
        stage2_contents = calls[1]["contents"]
        assert isinstance(stage2_contents, list) and len(stage2_contents) == 2
        assert isinstance(stage2_contents[1], str)

        assert result.provider_metadata.ai_called is True
        assert result.provider_metadata.model_used == "gemini-3.8-synth"
        assert result.provider_metadata.model_verified is False
        assert result.provider_metadata.external_transmission_occurred is True
        assert result.validation.passed is True
        assert result.provenance_map["generated_files"] == "combined_analysis"

        app_trace = next(t for t in result.traceability if t.file_path == "src/App.tsx")
        assert "ir_01" in app_trace.ir_node_ids
        assert "ir_nonexistent" not in app_trace.ir_node_ids
        assert "ir_node:ir_nonexistent" in app_trace.unverified_references
        assert "evidence:color:#BADBAD" in app_trace.unverified_references
        assert "assumption:asm_fake" in app_trace.unverified_references

    @pytest.mark.anyio
    async def test_live_synthesis_rejects_unsafe_gemini_code_with_validation_error(self) -> None:
        settings = Settings(demo_mock_mode=False, gemini_api_key="AIzaSyLiveUnsafeCode123")
        visual_payload = _mock_visual_payload()
        unsafe_payload = GeminiCodeSynthesisPayload(
            files=[
                GeminiGeneratedFileDraft(
                    path="index.html",
                    file_type="html",
                    source_code="<main><script>alert(1)</script></main>",
                )
            ]
        )

        class _FakeAsyncModels:
            async def generate_content(self, *, config: object, **kwargs: object) -> object:
                del kwargs
                if "files" in (getattr(config, "response_json_schema", None) or {}).get("properties", {}):  # type: ignore[attr-defined]
                    return SimpleNamespace(text=unsafe_payload.model_dump_json())
                return SimpleNamespace(text=visual_payload.model_dump_json())

        class _FakeClient:
            def __init__(self, **kwargs: object) -> None:
                del kwargs
                self.aio = SimpleNamespace(models=_FakeAsyncModels(), aclose=_noop_async)

            def close(self) -> None:
                return None

        provider = GeminiProvider(settings, client_factory=_FakeClient)
        with pytest.raises(SynthesisValidationError) as exc_info:
            await synthesize_ui_from_upload(
                _encode_sample_image("PNG"),
                settings,
                options=SynthesisRequestOptions(
                    target=SynthesisTarget(framework="html", styling_system="tailwind", typescript=False)
                ),
                provider=provider,
            )
        assert exc_info.value.report is not None
        assert exc_info.value.report.passed is False

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("synth_return_or_exc", "expected_exc"),
        [
            (SimpleNamespace(text="not-valid-json"), ProviderResponseError),
            (SimpleNamespace(text=""), ProviderResponseError),
            (SimpleNamespace(text=json.dumps({"bad": 1})), ProviderResponseError),
            (httpx2.ReadTimeout("timeout"), ProviderTimeoutError),
            (genai_errors.ClientError(429, {"error": {"message": "quota"}}, None), ProviderRateLimitError),
            (genai_errors.ServerError(503, {"error": {"message": "down"}}, None), ProviderUnavailableError),
        ],
    )
    async def test_synthesis_provider_propagates_errors_without_mock_fallback(
        self,
        synth_return_or_exc: object,
        expected_exc: type[Exception],
    ) -> None:
        settings = Settings(demo_mock_mode=False, gemini_api_key="AIzaSyLiveSynthErr123")
        mock_analysis = await analyze_visual_design(
            _encode_sample_image("PNG"),
            Settings(demo_mock_mode=True),
        )
        ir = build_design_spec_ir(
            analysis=mock_analysis,
            options=SynthesisRequestOptions(),
            settings=settings,
        )

        class _FakeAsyncModels:
            async def generate_content(self, **kwargs: object) -> object:
                del kwargs
                if isinstance(synth_return_or_exc, Exception):
                    raise synth_return_or_exc
                return synth_return_or_exc

        class _FakeClient:
            def __init__(self, **kwargs: object) -> None:
                del kwargs
                self.aio = SimpleNamespace(models=_FakeAsyncModels(), aclose=_noop_async)

            def close(self) -> None:
                return None

        gem = GeminiProvider(settings, client_factory=_FakeClient)
        synth = GeminiCodeSynthesisProvider(gem, settings)
        with pytest.raises(expected_exc):
            await synth.generate_synthesis_payload(ir=ir, options=SynthesisRequestOptions())

    @pytest.mark.anyio
    async def test_synthesis_missing_api_key_raises_provider_configuration_error(self) -> None:
        settings = Settings(demo_mock_mode=False, gemini_api_key=None)
        with pytest.raises(ProviderConfigurationError):
            await synthesize_ui_from_upload(
                _encode_sample_image("PNG"),
                settings,
                options=SynthesisRequestOptions(),
            )


    def test_synthesis_prompt_includes_repeated_card_and_responsive_grid_guidance(self) -> None:
        from backend.prompts.synthesis_templates import (
            CODE_SYNTHESIS_SYSTEM_INSTRUCTION,
            build_code_synthesis_prompt,
        )

        assert "repeated content structures" in CODE_SYNTHESIS_SYSTEM_INSTRUCTION
        assert "styled CSS containers" in CODE_SYNTHESIS_SYSTEM_INSTRUCTION
        assert "grid-template-columns: repeat(auto-fill" in CODE_SYNTHESIS_SYSTEM_INSTRUCTION

        from backend.schemas.design_spec import DesignSpecIR
        ir = DesignSpecIR.model_construct(custom_instructions_applied=None)
        prompt = build_code_synthesis_prompt(ir=ir, options=SynthesisRequestOptions())
        assert "populated repeated cards/items" in prompt
        assert "narrow widths" in prompt


async def _noop_async() -> None:
    return None
