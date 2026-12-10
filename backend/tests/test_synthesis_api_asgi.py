"""Direct-ASGI tests for Phase 3.3 POST /api/v1/synthesize without httpx."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest

from backend.ai import GeminiProvider
from backend.api.deps import get_ai_provider
from backend.api.routes_synthesis import _parse_list_form_field
from backend.core.config import Settings
from backend.main import create_app
from backend.schemas.synthesis import (
    GeminiCodeSynthesisPayload,
    GeminiGeneratedFileDraft,
)
from backend.tests.test_analysis_api_asgi import (
    _asgi_post,
    _build_multipart_body,
    _encode_sample_image,
)
from backend.tests.test_code_synthesis_engine import _mock_visual_payload


class TestSynthesizeEndpointASGI:
    """Verify POST /api/v1/synthesize security bounds, limits, and compatibility."""

    @pytest.mark.anyio
    async def test_synthesize_mock_mode_html_and_react_without_disk_persistence(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.chdir(tmp_path)
        app = create_app(Settings(demo_mock_mode=True, synthesis_rate_limit_rpm=20))

        # 1. React + TypeScript + Tailwind.
        body, ctype = _build_multipart_body(
            filename="screen.png",
            content_type="image/png",
            file_bytes=_encode_sample_image("PNG"),
            fields={
                "framework": "react",
                "styling_system": "tailwind",
                "typescript": "true",
                "accessibility_target": "AA",
                "responsive_breakpoints": "mobile,desktop",
                "component_prefix": "Nova",
                "custom_instructions": "Use subtle card separation.",
                "accepted_recommendation_titles": json.dumps(
                    [
                        "Restrict low-contrast palette combinations to decorative roles",
                        "Forged Client Recommendation",
                    ]
                ),
                "include_legacy_spec": "true",
                # Attempted client-supplied trusted fields must not forge evidence or provenance.
                "verified": "true",
                "provenance": "computer_vision",
            },
        )
        code, headers, payload = await _asgi_post(app, "/api/v1/synthesize", body=body, content_type=ctype)
        assert code == 200
        assert headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert payload["provider_metadata"]["execution_mode"] == "demo_mock"
        assert payload["provider_metadata"]["ai_called"] is False
        assert payload["provider_metadata"]["external_transmission_occurred"] is False
        assert payload["provider_metadata"]["persisted"] is False
        assert payload["validation"]["passed"] is True
        assert payload["validation"]["tsc_verified"] is False
        assert payload["validation"]["runtime_executed"] is False
        assert payload["validation"]["execution_performed"] is False
        assert payload["design_spec_ir"]["rejected_user_selectors"] == ["Forged Client Recommendation"]
        assert [r["title"] for r in payload["design_spec_ir"]["accepted_recommendations"]] == [
            "Restrict low-contrast palette combinations to decorative roles"
        ]
        assert payload["provenance_map"]["generated_files"] == "mock_simulated"
        assert payload["legacy_spec"] is not None
        assert any(f["path"] == "src/App.tsx" for f in payload["files"])

        # 2. Self-contained HTML + Tailwind.
        body_html, ctype_html = _build_multipart_body(
            filename="wireframe.webp",
            content_type="image/webp",
            file_bytes=_encode_sample_image("WEBP"),
            fields={"framework": "html", "styling_system": "tailwind"},
        )
        code2, _, payload2 = await _asgi_post(
            app,
            "/api/v1/synthesize",
            body=body_html,
            content_type=ctype_html,
        )
        assert code2 == 200
        assert any(f["path"] == "index.html" for f in payload2["files"])

        # Ensure zero files were written to current working directory.
        assert list(tmp_path.iterdir()) == []

    @pytest.mark.anyio
    async def test_synthesize_enforces_upload_limits_validation_rate_limit_and_concurrency(self) -> None:
        # 1. Rate limit -> 429 RATE_LIMIT_EXCEEDED.
        app_rl = create_app(Settings(demo_mock_mode=True, synthesis_rate_limit_rpm=1))
        body, ctype = _build_multipart_body(
            filename="ui.png",
            content_type="image/png",
            file_bytes=_encode_sample_image("PNG"),
        )
        c1, _, _ = await _asgi_post(app_rl, "/api/v1/synthesize", body=body, content_type=ctype)
        c2, _, err_rl = await _asgi_post(app_rl, "/api/v1/synthesize", body=body, content_type=ctype)
        assert c1 == 200
        assert c2 == 429
        assert err_rl["error_code"] == "RATE_LIMIT_EXCEEDED"

        # 2. Saturated concurrency guard -> 503 SERVICE_BUSY immediately.
        app_busy = create_app(Settings(demo_mock_mode=True, synthesis_rate_limit_rpm=10, max_concurrent_synthesis=1))
        assert app_busy.state.synthesis_concurrency_guard.try_acquire() is True
        try:
            c_busy, _, err_busy = await _asgi_post(app_busy, "/api/v1/synthesize", body=body, content_type=ctype)
            assert c_busy == 503
            assert err_busy["error_code"] == "SERVICE_BUSY"
        finally:
            app_busy.state.synthesis_concurrency_guard.release()

        # 3. Oversized upload -> 413 PAYLOAD_TOO_LARGE, bad custom instructions -> 422 VALIDATION_ERROR.
        app_lim = create_app(
            Settings(demo_mock_mode=True, synthesis_rate_limit_rpm=20, max_upload_bytes=1024)
        )
        big_body, big_ctype = _build_multipart_body(
            filename="big.png",
            content_type="image/png",
            file_bytes=b"\x89PNG" + b"\x00" * 2048,
        )
        c_big, _, err_big = await _asgi_post(app_lim, "/api/v1/synthesize", body=big_body, content_type=big_ctype)
        assert c_big == 413
        assert err_big["error_code"] == "PAYLOAD_TOO_LARGE"

        app_bad = create_app(Settings(demo_mock_mode=True, synthesis_rate_limit_rpm=20))
        bad_prefix_body, bad_prefix_ctype = _build_multipart_body(
            filename="ui.png",
            content_type="image/png",
            file_bytes=_encode_sample_image("PNG"),
            fields={"component_prefix": "invalid_lowercase"},
        )
        c_bad, _, err_bad = await _asgi_post(
            app_bad,
            "/api/v1/synthesize",
            body=bad_prefix_body,
            content_type=bad_prefix_ctype,
        )
        assert c_bad == 422
        assert err_bad["error_code"] == "VALIDATION_ERROR"

    @pytest.mark.anyio
    async def test_synthesize_live_mode_failures_return_sanitized_errors_without_fallback(self) -> None:
        secret = "AIzaSySecretSynthMustNotLeak99"
        body, ctype = _build_multipart_body(
            filename="ui.png",
            content_type="image/png",
            file_bytes=_encode_sample_image("PNG"),
        )

        # 1. Missing API key -> 503 PROVIDER_NOT_CONFIGURED before CV.
        app_nokey = create_app(Settings(demo_mock_mode=False, gemini_api_key=None, synthesis_rate_limit_rpm=10))
        c_503, _, err_503 = await _asgi_post(app_nokey, "/api/v1/synthesize", body=body, content_type=ctype)
        assert c_503 == 503
        assert err_503["error_code"] == "PROVIDER_NOT_CONFIGURED"

        # 2. Unsafe generated bundle rejected -> 422 SYNTHESIS_VALIDATION_FAILED without leaking code/secret.
        settings = Settings(demo_mock_mode=False, gemini_api_key=secret, synthesis_rate_limit_rpm=10)
        app_unsafe = create_app(settings)
        visual_payload = _mock_visual_payload()
        unsafe_synth = GeminiCodeSynthesisPayload(
            files=[
                GeminiGeneratedFileDraft(
                    path="index.html",
                    file_type="html",
                    source_code=f"<main><script>const k='{secret}';</script></main>",
                )
            ]
        )

        class _UnsafeModels:
            async def generate_content(self, *, config: object, **kwargs: object) -> object:
                del kwargs
                if "files" in (getattr(config, "response_json_schema", None) or {}).get("properties", {}):  # type: ignore[attr-defined]
                    return SimpleNamespace(text=unsafe_synth.model_dump_json())
                return SimpleNamespace(text=visual_payload.model_dump_json())

        class _UnsafeClient:
            def __init__(self, **kwargs: object) -> None:
                del kwargs
                self.aio = SimpleNamespace(models=_UnsafeModels(), aclose=_noop_async)

            def close(self) -> None:
                return None

        app_unsafe.dependency_overrides[get_ai_provider] = lambda: GeminiProvider(
            settings,
            client_factory=_UnsafeClient,
        )
        c_422, _, err_422 = await _asgi_post(app_unsafe, "/api/v1/synthesize", body=body, content_type=ctype)
        assert c_422 == 422
        assert err_422["error_code"] == "SYNTHESIS_VALIDATION_FAILED"
        assert secret not in json.dumps(err_422)

        # 3. Stage-2 synthesis timeout -> 504 PROVIDER_TIMEOUT without fallback.
        app_timeout = create_app(settings)

        class _TimeoutModels:
            async def generate_content(self, *, config: object, **kwargs: object) -> object:
                del kwargs
                if "files" in (getattr(config, "response_json_schema", None) or {}).get("properties", {}):  # type: ignore[attr-defined]
                    raise httpx2.ReadTimeout("synthesis timed out")
                return SimpleNamespace(text=visual_payload.model_dump_json())

        class _TimeoutClient:
            def __init__(self, **kwargs: object) -> None:
                del kwargs
                self.aio = SimpleNamespace(models=_TimeoutModels(), aclose=_noop_async)

            def close(self) -> None:
                return None

        app_timeout.dependency_overrides[get_ai_provider] = lambda: GeminiProvider(
            settings,
            client_factory=_TimeoutClient,
        )
        c_504, _, err_504 = await _asgi_post(app_timeout, "/api/v1/synthesize", body=body, content_type=ctype)
        assert c_504 == 504
        assert err_504["error_code"] == "PROVIDER_TIMEOUT"

    @pytest.mark.anyio
    async def test_analyze_endpoint_remains_intact_alongside_synthesize(self) -> None:
        app = create_app(Settings(demo_mock_mode=True, rate_limit_rpm=20, synthesis_rate_limit_rpm=20))
        body, ctype = _build_multipart_body(
            filename="ui.png",
            content_type="image/png",
            file_bytes=_encode_sample_image("PNG"),
        )
        c_analyze, _, p_analyze = await _asgi_post(app, "/api/v1/analyze", body=body, content_type=ctype)
        assert c_analyze == 200
        assert "layout_interpretation" in p_analyze
        assert "files" not in p_analyze

    @pytest.mark.anyio
    async def test_synthesize_preserves_comma_recommendation_titles_and_repeated_fields(
        self,
    ) -> None:
        # 1. Direct helper checks comma preservation vs breakpoint splitting.
        comma_title = "Review visual hierarchy, spacing, and contrast"
        assert _parse_list_form_field([comma_title], allow_comma_split=False) == [comma_title]
        assert _parse_list_form_field(["mobile,desktop"], allow_comma_split=True) == [
            "mobile",
            "desktop",
        ]
        assert _parse_list_form_field(
            ["First title, with comma", "Second title"],
            allow_comma_split=False,
        ) == ["First title, with comma", "Second title"]

        # 2. End-to-end repeated form fields containing a comma in title + matched server rec.
        boundary = "----AetherUISynthRepeatBoundary"
        png_bytes = _encode_sample_image("PNG")
        parts = [
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"framework\"\r\n\r\nhtml\r\n".encode("utf-8"),
            (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="accepted_recommendation_titles"\r\n\r\n'
                "Restrict low-contrast palette combinations to decorative roles\r\n"
            ).encode("utf-8"),
            (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="accepted_recommendation_titles"\r\n\r\n'
                f"{comma_title}\r\n"
            ).encode("utf-8"),
            (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="file"; filename="ui.png"\r\n'
                "Content-Type: image/png\r\n\r\n"
            ).encode("utf-8")
            + png_bytes
            + f"\r\n--{boundary}--\r\n".encode("utf-8"),
        ]
        body = b"".join(parts)
        ctype = f"multipart/form-data; boundary={boundary}"

        app = create_app(Settings(demo_mock_mode=True, synthesis_rate_limit_rpm=20))
        code, _, payload = await _asgi_post(app, "/api/v1/synthesize", body=body, content_type=ctype)
        assert code == 200
        assert [r["title"] for r in payload["design_spec_ir"]["accepted_recommendations"]] == [
            "Restrict low-contrast palette combinations to decorative roles"
        ]
        # Must remain intact as 1 unsplit string in rejected_user_selectors rather than 3 fragments.
        assert payload["design_spec_ir"]["rejected_user_selectors"] == [comma_title]


async def _noop_async() -> None:
    return None
