"""Direct-ASGI tests for POST /api/v1/analyze without httpx."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace

import httpx2
import pytest
from google.genai import errors as genai_errors
from PIL import Image

from backend.ai import GeminiProvider
from backend.api.deps import get_ai_provider
from backend.core.config import Settings
from backend.main import create_app
from backend.schemas.analysis import VisualAnalysisRequest
from backend.tests.auth_test_support import use_test_auth_overrides


def _build_multipart_body(
    *,
    filename: str,
    content_type: str,
    file_bytes: bytes,
    fields: dict[str, str] | None = None,
) -> tuple[bytes, str]:
    boundary = "----AetherUIBoundary7d9e3f"
    parts: list[bytes] = []
    if fields:
        for name, value in fields.items():
            parts.append(
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                    f"{value}\r\n"
                ).encode("utf-8")
            )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8")
        + file_bytes
        + f"\r\n--{boundary}--\r\n".encode("utf-8")
    )
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


async def _asgi_post(
    app: object,
    path: str,
    *,
    body: bytes,
    content_type: str,
) -> tuple[int, dict[str, str], dict[str, object]]:
    use_test_auth_overrides(app)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [
            (b"host", b"testserver"),
            (b"origin", b"http://localhost:5173"),
            (b"content-type", content_type.encode("latin1")),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }
    sent_body = False
    status_code = 0
    resp_headers: dict[str, str] = {}
    resp_chunks: list[bytes] = []

    async def receive() -> dict[str, object]:
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, object]) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])  # type: ignore[arg-type]
            for k, v in message.get("headers", []):  # type: ignore[assignment]
                resp_headers[k.decode("latin1").lower()] = v.decode("latin1")
        elif message["type"] == "http.response.body":
            resp_chunks.append(bytes(message.get("body", b"")))  # type: ignore[arg-type]

    await app(scope, receive, send)  # type: ignore[operator]
    payload = json.loads(b"".join(resp_chunks).decode("utf-8"))
    return status_code, resp_headers, payload


def _encode_sample_image(fmt: str = "PNG") -> bytes:
    im = Image.new("RGB", (160, 100), (15, 23, 42))
    im.paste((248, 250, 252), (10, 10, 150, 40))
    im.paste((56, 189, 248), (10, 55, 90, 85))
    buf = io.BytesIO()
    im.save(buf, format=fmt)
    return buf.getvalue()


class TestAnalyzeEndpointASGI:
    """Verify POST /api/v1/analyze across mock, validation, error, and live-failure paths."""

    @pytest.mark.anyio
    @pytest.mark.parametrize(("fmt", "mime"), [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")])
    async def test_analyze_mock_mode_accepts_supported_formats(self, fmt: str, mime: str) -> None:
        app = create_app(Settings(demo_mock_mode=True, rate_limit_rpm=20))
        body, ctype = _build_multipart_body(
            filename=f"sample.{fmt.lower()}",
            content_type=mime,
            file_bytes=_encode_sample_image(fmt),
            fields={"text_size": "normal", "analysis_focus": "Check hierarchy"},
        )

        code, headers, payload = await _asgi_post(app, "/api/v1/analyze", body=body, content_type=ctype)

        assert code == 200
        assert headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert payload["provider_metadata"]["execution_mode"] == "demo_mock"
        assert payload["provider_metadata"]["ai_called"] is False
        assert payload["analysis_metadata"]["external_transmission_occurred"] is False
        assert payload["provenance_map"]["dominant_colors"] == "computer_vision"
        assert payload["provenance_map"]["recommendations"] == "mock_simulated"
        assert len(payload["dominant_colors"]) >= 2

    @pytest.mark.anyio
    async def test_analyze_rejects_unsupported_corrupt_and_oversized_uploads(self) -> None:
        app = create_app(Settings(demo_mock_mode=True, max_upload_bytes=1024, rate_limit_rpm=20))

        # Unsupported GIF -> 415.
        gif_buf = io.BytesIO()
        Image.new("RGB", (10, 10), (1, 2, 3)).save(gif_buf, format="GIF")
        gif_body, gif_ctype = _build_multipart_body(
            filename="anim.gif",
            content_type="image/gif",
            file_bytes=gif_buf.getvalue(),
        )
        code_415, _, err_415 = await _asgi_post(app, "/api/v1/analyze", body=gif_body, content_type=gif_ctype)
        assert code_415 == 415
        assert err_415["error_code"] == "UNSUPPORTED_IMAGE_FORMAT"

        # Invalid bytes -> 400.
        bad_body, bad_ctype = _build_multipart_body(
            filename="fake.png",
            content_type="image/png",
            file_bytes=b"definitely-not-a-png",
        )
        code_400, _, err_400 = await _asgi_post(app, "/api/v1/analyze", body=bad_body, content_type=bad_ctype)
        assert code_400 == 400
        assert err_400["error_code"] == "INVALID_IMAGE"

        # Oversized > 1024 bytes -> 413.
        big_body, big_ctype = _build_multipart_body(
            filename="big.png",
            content_type="image/png",
            file_bytes=b"\x89PNG" + (b"\x00" * 2048),
        )
        code_413, _, err_413 = await _asgi_post(app, "/api/v1/analyze", body=big_body, content_type=big_ctype)
        assert code_413 == 413
        assert err_413["error_code"] == "PAYLOAD_TOO_LARGE"

    @pytest.mark.anyio
    async def test_analyze_enforces_rate_limit_and_validation_errors(self) -> None:
        app = create_app(Settings(demo_mock_mode=True, rate_limit_rpm=1))
        body, ctype = _build_multipart_body(
            filename="ui.png",
            content_type="image/png",
            file_bytes=_encode_sample_image("PNG"),
        )
        code1, _, _ = await _asgi_post(app, "/api/v1/analyze", body=body, content_type=ctype)
        assert code1 == 200

        code2, _, err2 = await _asgi_post(app, "/api/v1/analyze", body=body, content_type=ctype)
        assert code2 == 429
        assert err2["error_code"] == "RATE_LIMIT_EXCEEDED"

        # Invalid text_size -> 422.
        app2 = create_app(Settings(demo_mock_mode=True, rate_limit_rpm=10))
        bad_param_body, bad_param_ctype = _build_multipart_body(
            filename="ui.png",
            content_type="image/png",
            file_bytes=_encode_sample_image("PNG"),
            fields={"text_size": "giant"},
        )
        code_422, _, err_422 = await _asgi_post(
            app2,
            "/api/v1/analyze",
            body=bad_param_body,
            content_type=bad_param_ctype,
        )
        assert code_422 == 422
        assert err_422["error_code"] == "VALIDATION_ERROR"

    @pytest.mark.anyio
    async def test_analyze_live_mode_failures_return_error_response_without_mock_fallback(self) -> None:
        secret = "AIzaSySecretMustNotLeakInError99"
        # 1. Missing API key -> 503.
        app_nokey = create_app(Settings(demo_mock_mode=False, gemini_api_key=None, rate_limit_rpm=10))
        body, ctype = _build_multipart_body(
            filename="ui.png",
            content_type="image/png",
            file_bytes=_encode_sample_image("PNG"),
        )
        code_503, _, err_503 = await _asgi_post(app_nokey, "/api/v1/analyze", body=body, content_type=ctype)
        assert code_503 == 503
        assert err_503["error_code"] == "PROVIDER_NOT_CONFIGURED"
        assert err_503["execution_mode"] == "live_ai"

        # 2. Mocked Gemini timeout -> 504, and mocked quota 429 -> 429.
        for exc, expected_code, expected_err in (
            (httpx2.ReadTimeout("timeout"), 504, "PROVIDER_TIMEOUT"),
            (genai_errors.ClientError(429, {"error": {"message": f"quota {secret}"}}, None), 429, "PROVIDER_RATE_LIMITED"),
        ):
            settings = Settings(demo_mock_mode=False, gemini_api_key=secret, rate_limit_rpm=10)
            app_live = create_app(settings)

            class _FailAsyncModels:
                async def generate_content(self, **kwargs: object) -> object:
                    del kwargs
                    raise exc

            class _FailClient:
                def __init__(self, **kwargs: object) -> None:
                    del kwargs
                    self.aio = SimpleNamespace(models=_FailAsyncModels(), aclose=_noop_async)

                def close(self) -> None:
                    return None

            app_live.dependency_overrides[get_ai_provider] = lambda: GeminiProvider(
                settings,
                client_factory=_FailClient,
            )
            code, _, err = await _asgi_post(app_live, "/api/v1/analyze", body=body, content_type=ctype)
            assert code == expected_code
            assert err["error_code"] == expected_err
            assert err["execution_mode"] == "live_ai"
            assert secret not in json.dumps(err)

    @pytest.mark.anyio
    async def test_analyze_request_surface_fixes_white_alpha_compositing_and_reserves_synthesis(
        self,
    ) -> None:
        req = VisualAnalysisRequest()
        assert req.background_rgb == (255, 255, 255)
        assert req.include_code_synthesis is False

        # Transparent border composited over fixed white produces #FFFFFF as a measured color.
        rgba = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        solid = Image.new("RGBA", (40, 40), (15, 23, 42, 255))
        rgba.paste(solid, (30, 30))
        buf = io.BytesIO()
        rgba.save(buf, format="PNG")

        app = create_app(Settings(demo_mock_mode=True, rate_limit_rpm=10))
        body, ctype = _build_multipart_body(
            filename="alpha.png",
            content_type="image/png",
            file_bytes=buf.getvalue(),
            fields={"text_size": "normal"},
        )
        code, _, payload = await _asgi_post(app, "/api/v1/analyze", body=body, content_type=ctype)
        assert code == 200
        hexes = {c["hex"] for c in payload["dominant_colors"]}
        assert "#FFFFFF" in hexes


async def _noop_async() -> None:
    return None
