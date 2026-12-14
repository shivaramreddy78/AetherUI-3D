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
from backend.ai.gemini_provider import (
    _extract_gemini_error_metadata,
    _gemini_exception_diagnostics,
    _sanitize_gemini_json_schema,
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

    def test_gemini_schema_sanitizer_keeps_structure_and_drops_local_constraints(self) -> None:
        from backend.schemas.dev_intelligence import GeminiProjectAnalysisPayload
        from backend.schemas.visual_intelligence import GeminiVisualIntelligencePayload

        schema = _sanitize_gemini_json_schema(GeminiProjectAnalysisPayload.model_json_schema())
        visual_schema = _sanitize_gemini_json_schema(GeminiVisualIntelligencePayload.model_json_schema())

        assert isinstance(schema, dict)
        assert schema["type"] == "object"
        assert schema["required"] == ["architecture_summary"]
        properties = schema["properties"]
        assert set(properties) == {
            "architecture_summary",
            "key_modules",
            "potential_risks",
            "recommendations",
        }
        assert properties["key_modules"] == {"type": "array", "items": {"type": "string"}}
        assert "additionalProperties" not in str(schema)
        assert "description" not in str(schema)
        assert "maxLength" not in str(schema)
        assert "maxItems" not in str(schema)
        assert isinstance(visual_schema, dict)
        recommendation = visual_schema["$defs"]["GeminiRecommendationDraft"]
        assert "title" in recommendation["properties"]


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
        rejected = provider.normalize_error(
            genai_errors.ClientError(
                400,
                {"error": {"message": "private provider response body"}},
                None,
            )
        )
        assert isinstance(rejected, ProviderResponseError)
        assert "HTTP 400" in str(rejected)
        assert "private provider response body" not in str(rejected)
        assert isinstance(
            provider.normalize_error(genai_errors.ServerError(503, {"error": {"message": "down"}}, None)),
            ProviderUnavailableError,
        )

    def test_gemini_exception_diagnostics_classify_safe_metadata(self) -> None:
        cases = [
            (TimeoutError("timeout detail must not be logged"), ("TimeoutError", None, "timeout")),
            (
                genai_errors.ClientError(429, {"error": {"message": "private body"}}, None),
                ("ClientError", 429, "client_error"),
            ),
            (
                genai_errors.ServerError(503, {"error": {"message": "private body"}}, None),
                ("ServerError", 503, "server_error"),
            ),
            (httpx2.ConnectError("network detail must not be logged"), ("ConnectError", None, "network_error")),
            (ValueError("private message"), ("ValueError", None, "other")),
        ]

        for error, expected in cases:
            assert _gemini_exception_diagnostics(error) == expected

        wrapped = RuntimeError("wrapper detail")
        wrapped.__cause__ = genai_errors.ServerError(
            503, {"error": {"message": "private body"}}, None
        )
        assert _gemini_exception_diagnostics(wrapped) == ("ServerError", 503, "server_error")

    def test_gemini_error_metadata_extracts_only_allowlisted_scalars(self) -> None:
        exception = genai_errors.ServerError(
            503,
            {
                "error": {
                    "code": 503,
                    "status": "UNAVAILABLE",
                    "message": "PRIVATE_PROVIDER_MESSAGE",
                    "details": [
                        {
                            "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                            "reason": "SERVICE_UNAVAILABLE",
                            "metadata": {"secret": "PRIVATE_METADATA"},
                        },
                        {
                            "@type": "type.googleapis.com/google.rpc.RetryInfo",
                            "retryDelay": "1.25s",
                        },
                    ],
                }
            },
            None,
        )
        assert _extract_gemini_error_metadata(exception) == (
            "UNAVAILABLE",
            "SERVICE_UNAVAILABLE",
            1.25,
        )

    @pytest.mark.parametrize(
        ("payload", "expected"),
        [
            ({"error": {"message": "PRIVATE_MESSAGE"}}, (None, None, None)),
            (
                {
                    "error": {
                        "status": "PRIVATE_STATUS",
                        "details": [
                            {
                                "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                                "reason": "PRIVATE_REASON!",
                            },
                            {
                                "@type": "type.googleapis.com/google.rpc.RetryInfo",
                                "retryDelay": "1s PRIVATE_VALUE",
                            },
                        ],
                    }
                },
                (None, None, None),
            ),
            (
                {
                    "error": {
                        "status": "UNAVAILABLE",
                        "details": [
                            {
                                "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                                "reason": {"secret": "PRIVATE_REASON"},
                            },
                            {
                                "@type": "type.googleapis.com/google.rpc.RetryInfo",
                                "retryDelay": "3601s",
                            },
                        ],
                    }
                },
                ("UNAVAILABLE", None, None),
            ),
        ],
    )
    def test_gemini_error_metadata_omits_missing_or_unexpected_values(
        self,
        payload: dict[str, object],
        expected: tuple[str | None, str | None, float | None],
    ) -> None:
        exception = genai_errors.ServerError(503, payload, None)
        assert _extract_gemini_error_metadata(exception) == expected

    def test_gemini_error_metadata_ignores_non_sdk_exception(self) -> None:
        assert _extract_gemini_error_metadata(
            RuntimeError("PRIVATE_EXCEPTION_MESSAGE")
        ) == (None, None, None)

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
