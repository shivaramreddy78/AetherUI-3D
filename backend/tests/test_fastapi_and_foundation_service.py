"""Tests for foundation orchestration, FastAPI app initialization, and ASGI endpoints."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from backend.ai import GeminiProvider
from backend.ai.provider import ProviderConfigurationError, ProviderUnavailableError
from backend.core.config import Environment, Settings
from backend.core.logging import SecretRedactionFilter
from backend.core.security import RateLimitExceededError
from backend.main import create_app
from backend.tests.auth_test_support import use_test_auth_overrides
from backend.services import (
    ProviderStatusCache,
    get_health_status,
    get_provider_status,
    run_deterministic_pipeline,
    run_foundation_analysis,
)


async def _asgi_request(
    app: object,
    method: str,
    path: str,
    query_string: bytes = b"",
) -> tuple[int, dict[str, str], dict[str, object]]:
    """Invoke a FastAPI ASGI app directly without requiring httpx."""
    use_test_auth_overrides(app)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string,
        "headers": [(b"host", b"testserver"), (b"origin", b"http://localhost:5173")],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }
    received = False
    status_code = 0
    resp_headers: dict[str, str] = {}
    body_chunks: list[bytes] = []

    async def receive() -> dict[str, object]:
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, object]) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])  # type: ignore[arg-type]
            for k, v in message.get("headers", []):  # type: ignore[assignment]
                resp_headers[k.decode("latin1").lower()] = v.decode("latin1")
        elif message["type"] == "http.response.body":
            body_chunks.append(bytes(message.get("body", b"")))  # type: ignore[arg-type]

    await app(scope, receive, send)  # type: ignore[operator]
    payload = json.loads(b"".join(body_chunks).decode("utf-8"))
    return status_code, resp_headers, payload


async def _asgi_get(
    app: object,
    path: str,
    query_string: bytes = b"",
) -> tuple[int, dict[str, str], dict[str, object]]:
    return await _asgi_request(app, "GET", path, query_string=query_string)


def _make_sample_ui_png() -> bytes:
    im = Image.new("RGB", (200, 120), (15, 23, 42))
    im.paste((248, 250, 252), (20, 20, 180, 50))
    im.paste((56, 189, 248), (20, 70, 100, 100))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class TestFoundationServiceIntegration:
    """Verify deterministic Phase 2+3 integration and strict mock/live separation."""

    def test_deterministic_pipeline_and_mock_analysis_work_offline(self) -> None:
        settings = Settings(demo_mock_mode=True, gemini_api_key=None)
        png_bytes = _make_sample_ui_png()

        det = run_deterministic_pipeline(png_bytes, settings)
        assert det.processed_image.processed_width == 200
        assert len(det.color_result.colors) == 3
        assert det.score_result.score >= 80
        assert det.layout_result is not None and len(det.layout_result.regions) >= 2

        first = run_foundation_analysis(png_bytes, settings)
        second = run_foundation_analysis(png_bytes, settings)
        assert first.execution_mode == "demo_mock"
        assert first.model_used == "mock-deterministic-v1"
        assert first.dominant_colors == second.dominant_colors
        assert first.accessibility_score == second.accessibility_score
        assert first.provenance_map["dominant_colors"] == "deterministic_cv"
        assert first.provenance_map["html_tailwind_code"] == "mock_simulated"

    def test_live_mode_never_falls_back_to_mock_output(self) -> None:
        png_bytes = _make_sample_ui_png()

        missing_key_settings = Settings(demo_mock_mode=False, gemini_api_key=None)
        with pytest.raises(ProviderConfigurationError):
            run_foundation_analysis(png_bytes, missing_key_settings)

        configured_settings = Settings(demo_mock_mode=False, gemini_api_key="AIzaSyTest12345")
        with pytest.raises(ProviderUnavailableError):
            run_foundation_analysis(png_bytes, configured_settings)

    def test_health_and_provider_status_service_functions(self) -> None:
        mock_settings = Settings(demo_mock_mode=True)
        health = get_health_status(mock_settings)
        status = get_provider_status(mock_settings)

        assert health.status == "ok"
        assert health.engines_ready is True
        assert status.execution_mode == "demo_mock"
        assert status.availability_status == "mock_ready"


class TestFastAPIFoundationAndASGI:
    """Verify FastAPI app creation, middleware, routes, and error responses."""

    def test_testclient_limitation_without_httpx_is_explicit(self) -> None:
        with pytest.raises(RuntimeError, match="httpx"):
            from fastapi.testclient import TestClient  # noqa: PLC0415

            TestClient(create_app(Settings(demo_mock_mode=True)))

    def test_app_factory_routes_and_production_docs_toggle(self) -> None:
        dev_app = create_app(Settings(environment=Environment.DEVELOPMENT))
        prod_app = create_app(Settings(environment=Environment.PRODUCTION, cors_origins=("https://ui.example.com",)))

        dev_paths = {route.path for route in dev_app.routes}
        assert "/api/v1/health" in dev_paths
        assert "/api/v1/provider/status" in dev_paths
        assert "/api/v1/analyze" in dev_paths
        # Phase 3.3 code synthesis endpoint is now exposed.
        assert "/api/v1/synthesize" in dev_paths
        assert dev_app.docs_url == "/docs"
        assert prod_app.docs_url is None

    @pytest.mark.anyio
    async def test_asgi_health_and_provider_status_and_rate_limit(self) -> None:
        app = create_app(Settings(demo_mock_mode=True, rate_limit_rpm=2))

        code, headers, body = await _asgi_get(app, "/api/v1/health")
        assert code == 200
        assert body["status"] == "ok"
        assert body["engines_ready"] is True
        assert headers.get("access-control-allow-origin") == "http://localhost:5173"

        code2, _, body2 = await _asgi_get(app, "/api/v1/provider/status")
        assert code2 == 200
        assert body2["execution_mode"] == "demo_mock"
        assert body2["availability_status"] == "mock_ready"
        assert body2["api_key_configured"] is False

        # Third request triggers sliding-window rate limiter -> 429 ErrorResponse.
        code3, _, body3 = await _asgi_get(app, "/api/v1/health")
        assert code3 == 429
        assert body3["error_code"] == "RATE_LIMIT_EXCEEDED"
        assert body3["execution_mode"] == "demo_mock"

        # Verify RateLimitExceededError class is exercised.
        assert RateLimitExceededError.__name__ == "RateLimitExceededError"

    @pytest.mark.anyio
    async def test_asgi_live_mode_provider_status_never_exposes_key(self) -> None:
        secret = "AIzaSySuperSecretValue9999"
        app = create_app(Settings(demo_mock_mode=False, gemini_api_key=secret, rate_limit_rpm=10))

        code, _, body = await _asgi_get(app, "/api/v1/provider/status")
        assert code == 200
        assert body["execution_mode"] == "live_ai"
        assert body["api_key_configured"] is True
        assert body["availability_status"] == "live_configured_unverified"
        assert secret not in json.dumps(body)

    @pytest.mark.anyio
    async def test_asgi_404_and_405_return_error_response_envelope(self) -> None:
        app = create_app(Settings(demo_mock_mode=True, rate_limit_rpm=10))

        code_404, _, body_404 = await _asgi_get(app, "/api/v1/does-not-exist")
        assert code_404 == 404
        assert body_404["error_code"] == "HTTP_404"
        assert body_404["execution_mode"] == "demo_mock"
        assert "Not Found" in str(body_404["message"])

        code_405, headers_405, body_405 = await _asgi_request(app, "POST", "/api/v1/health")
        assert code_405 == 405
        assert body_405["error_code"] == "HTTP_405"
        assert body_405["execution_mode"] == "demo_mock"
        assert "allow" in headers_405

    @pytest.mark.anyio
    async def test_asgi_lifespan_startup_and_shutdown(self) -> None:
        secret = "AIzaSyLifespanSecretKey555"
        app = create_app(Settings(demo_mock_mode=False, gemini_api_key=secret))
        events = [{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}]
        sent_events: list[str] = []

        async def receive() -> dict[str, object]:
            return events.pop(0) if events else {"type": "lifespan.shutdown"}

        async def send(message: dict[str, object]) -> None:
            sent_events.append(str(message["type"]))

        await app({"type": "lifespan", "asgi": {"version": "3.0"}}, receive, send)

        assert sent_events == ["lifespan.startup.complete", "lifespan.shutdown.complete"]
        assert hasattr(app.state, "settings")
        assert hasattr(app.state, "rate_limiter")
        assert hasattr(app.state, "provider_status_cache")
        assert hasattr(app.state, "logger")
        assert any(isinstance(f, SecretRedactionFilter) for f in app.state.logger.filters)

    def test_provider_status_verify_cooldown_prevents_repeated_remote_probes(self) -> None:
        now = 50.0
        remote_calls: list[str] = []

        class _FakeClient:
            def __init__(self, **kwargs: object) -> None:
                del kwargs
                self.models = SimpleNamespace(get=lambda *, model: remote_calls.append(model))

            def close(self) -> None:
                return None

        settings = Settings(
            demo_mock_mode=False,
            gemini_api_key="AIzaSyCooldownTestKey123",
            gemini_model="gemini-3.8-flash",
            provider_verify_cooldown_seconds=30.0,
        )
        provider = GeminiProvider(settings, client_factory=_FakeClient)
        cache = ProviderStatusCache(cooldown_seconds=30.0, clock=lambda: now)

        # Default verify_remote=False never triggers remote check.
        default_status = get_provider_status(settings, verify_remote=False, status_cache=cache, provider=provider)
        assert default_status.availability_status == "live_configured_unverified"
        assert remote_calls == []

        # First verify=True hits remote check once; second within cooldown reuses cache.
        first = get_provider_status(settings, verify_remote=True, status_cache=cache, provider=provider)
        second = get_provider_status(settings, verify_remote=True, status_cache=cache, provider=provider)
        assert first.availability_status == "live_available"
        assert second == first
        assert remote_calls == ["gemini-3.8-flash"]

        # After cooldown expires, remote check executes again once.
        now = 85.0
        third = get_provider_status(settings, verify_remote=True, status_cache=cache, provider=provider)
        assert third.availability_status == "live_available"
        assert remote_calls == ["gemini-3.8-flash", "gemini-3.8-flash"]
