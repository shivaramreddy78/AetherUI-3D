"""Tests for backward-compatible schemas, AI providers, and mock/live modes."""

from __future__ import annotations

from types import SimpleNamespace

import httpcore2
import httpx2
import pytest
import requests
from google.genai import errors as genai_errors

from backend.ai import (
    GeminiProvider,
    MockAIProvider,
    ProviderConfigurationError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RetryPolicy,
)
from backend.core.config import Settings
from backend.schemas import (
    AnalysisResponse,
    ColorNode,
    ContrastPair,
    DesignRecommendation,
    DetectedComponent,
    HexColor,
    RGBChannel,
    StructuredVisualAnalysisResponse,
)


class TestBackwardCompatibleSchemas:
    """Ensure Phase 1 imports and validation contracts remain 100% compatible."""

    def test_phase1_schema_models_work_identically(self) -> None:
        response = AnalysisResponse(
            accessibility_score=91,
            processing_time_ms=120,
            dominant_colors=[
                ColorNode(hex="#0F172A", rgb=(15, 23, 42), luminance=0.011, coverage_pct=70.0),
                ColorNode(hex="#F8FAFC", rgb=(248, 250, 252), luminance=0.955, coverage_pct=30.0),
            ],
            contrast_pairs=[
                ContrastPair(fg="#0F172A", bg="#F8FAFC", ratio=17.07, wcag_aa=True, wcag_aaa=True),
            ],
            detected_components=[
                DetectedComponent(type="navbar", label="Top Bar", depth_layer=1),
            ],
            ux_critique=["Maintain visible focus indicators."],
            auto_fixed_palette=["#0F172A", "#F8FAFC"],
            html_tailwind_code="<main>Hello</main>",
        )
        assert response.accessibility_score == 91
        assert HexColor is not None and RGBChannel is not None

    def test_design_recommendation_requires_supporting_evidence(self) -> None:
        with pytest.raises(ValueError):
            DesignRecommendation(
                category="contrast",
                problem="Low contrast",
                explanation="Hard to read",
                suggested_improvement="Darken text",
                priority="high",
                confidence=0.9,
                supporting_evidence=[],
                provenance="mock_simulated",
            )


class TestMockAndGeminiProviders:
    """Verify mock mode, live-mode credential checks, and error normalization."""

    def test_mock_provider_status_requires_no_api_key(self) -> None:
        provider = MockAIProvider()
        status = provider.get_status(verify_remote=True)

        assert provider.health_check() is True
        assert status.execution_mode == "demo_mock"
        assert status.availability_status == "mock_ready"
        assert status.api_key_configured is False
        assert status.live_integration_ready is False
        assert status.model_verified is False
        assert status.visual_intelligence_implemented is True
        assert status.code_synthesis_implemented is True
        assert "Phase 3.2" in status.message
        assert "Phase 3.3" in status.message

    def test_gemini_provider_reports_missing_credentials_without_fallback(self) -> None:
        settings = Settings(demo_mock_mode=False, gemini_api_key=None)
        provider = GeminiProvider(settings)

        assert provider.health_check() is False
        status = provider.get_status(verify_remote=True)
        assert status.execution_mode == "live_ai"
        assert status.availability_status == "live_missing_credentials"
        assert status.api_key_configured is False
        assert status.live_integration_ready is False
        assert status.model_verified is False
        assert status.visual_intelligence_implemented is True
        assert status.code_synthesis_implemented is True

        with pytest.raises(ProviderConfigurationError):
            provider.create_client()

    def test_gemini_provider_configured_unverified_and_mocked_remote_check(self) -> None:
        settings = Settings(
            demo_mock_mode=False,
            gemini_api_key="AIzaSyFakeKeyForUnitTest1234",
            gemini_model="gemini-3.8-flash",
            ai_timeout_seconds=15.0,
            ai_max_retries=2,
        )

        called_models: list[str] = []
        closed = False

        class _FakeClient:
            def __init__(self, **kwargs: object) -> None:
                self.kwargs = kwargs
                self.models = SimpleNamespace(get=lambda *, model: called_models.append(model))

            def close(self) -> None:
                nonlocal closed
                closed = True

        provider = GeminiProvider(settings, client_factory=_FakeClient)
        unverified = provider.get_status(verify_remote=False)
        assert unverified.availability_status == "live_configured_unverified"
        assert unverified.api_key_configured is True
        assert unverified.live_integration_ready is True
        assert unverified.model_verified is False
        assert unverified.visual_intelligence_implemented is True
        assert unverified.code_synthesis_implemented is True
        assert called_models == []

        verified = provider.get_status(verify_remote=True)
        assert verified.availability_status == "live_available"
        assert verified.live_integration_ready is True
        assert verified.model_verified is True
        assert verified.visual_intelligence_implemented is True
        assert verified.code_synthesis_implemented is True
        assert called_models == ["gemini-3.8-flash"]
        assert closed is True

        # Remote probe failure marks live_unavailable with model_verified=False.
        class _FailingStatusClient:
            def __init__(self, **kwargs: object) -> None:
                del kwargs
                self.models = SimpleNamespace(
                    get=lambda *, model: (_ for _ in ()).throw(
                        genai_errors.ServerError(503, {"error": {"message": "down"}}, None)
                    )
                )

            def close(self) -> None:
                return None

        failing_status = GeminiProvider(settings, client_factory=_FailingStatusClient).get_status(verify_remote=True)
        assert failing_status.availability_status == "live_unavailable"
        assert failing_status.live_integration_ready is False
        assert failing_status.model_verified is False
        assert failing_status.code_synthesis_implemented is True

        http_opts = provider.build_http_options()
        assert http_opts.timeout == 15000
        assert http_opts.retry_options is not None
        assert http_opts.retry_options.attempts == 3
        assert isinstance(provider.retry_policy, RetryPolicy)

    def test_gemini_error_normalization_handles_sdk_and_timeout_errors(self) -> None:
        provider = GeminiProvider(Settings(demo_mock_mode=False, gemini_api_key="AIzaSyTest1234"))

        assert isinstance(provider.normalize_error(TimeoutError("timed out")), ProviderTimeoutError)
        assert isinstance(
            provider.normalize_error(genai_errors.ClientError(429, {"error": {"message": "quota"}}, None)),
            ProviderRateLimitError,
        )
        assert isinstance(
            provider.normalize_error(genai_errors.ClientError(401, {"error": {"message": "bad key"}}, None)),
            ProviderConfigurationError,
        )
        assert isinstance(
            provider.normalize_error(genai_errors.ClientError(400, {"error": {"message": "bad req"}}, None)),
            ProviderResponseError,
        )
        assert isinstance(
            provider.normalize_error(genai_errors.ServerError(503, {"error": {"message": "down"}}, None)),
            ProviderUnavailableError,
        )

    @pytest.mark.parametrize(
        "timeout_exc",
        [
            httpx2.ReadTimeout("read timed out"),
            httpx2.ConnectTimeout("connect timed out"),
            httpx2.PoolTimeout("pool timed out"),
            httpx2.WriteTimeout("write timed out"),
            httpcore2.ReadTimeout("core read timed out"),
            requests.exceptions.ReadTimeout("requests read timed out"),
        ],
    )
    def test_gemini_error_normalization_maps_transport_timeouts_to_504(
        self,
        timeout_exc: Exception,
    ) -> None:
        provider = GeminiProvider(Settings(demo_mock_mode=False, gemini_api_key="AIzaSyTest1234"))
        normalized = provider.normalize_error(timeout_exc)
        assert isinstance(normalized, ProviderTimeoutError)
        assert normalized.status_code == 504
        assert normalized.error_code == "PROVIDER_TIMEOUT"

        wrapped = RuntimeError("transport failure")
        wrapped.__cause__ = timeout_exc
        assert isinstance(provider.normalize_error(wrapped), ProviderTimeoutError)

    def test_structured_visual_analysis_response_schema_validates(self) -> None:
        model = StructuredVisualAnalysisResponse(
            accessibility_score=85,
            processing_time_ms=10,
            dominant_colors=[],
            contrast_pairs=[],
            detected_components=[],
            ux_critique=[],
            auto_fixed_palette=[],
            html_tailwind_code="<div></div>",
            execution_mode="demo_mock",
            model_used="mock-deterministic-v1",
            accessibility_score_methodology="Deterministic formula",
        )
        assert model.execution_mode == "demo_mock"
