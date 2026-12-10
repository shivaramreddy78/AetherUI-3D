"""Focused tests for the SRS-compatible CV/WCAG and synthesis adapters."""

from __future__ import annotations

import asyncio
import io

import numpy as np
from fastapi import FastAPI
from PIL import Image

from backend.api.deps import get_settings
from backend.auth.dependencies import get_auth_store, get_current_user, require_csrf
from backend.api.routes_srs import router as srs_router
from backend.api.deps import enforce_rate_limit
from backend.auth.store import AuthStore
from backend.cv_wcag_engine import compute_wcag_audit, preprocess_image
from backend.vlm_synthesizer import synthesize_ui_code
from backend.core.config import Settings


def _png_bytes() -> bytes:
    image = Image.new("RGB", (80, 40), "#0F172A")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


async def _post_asgi(app: FastAPI, path: str, body: bytes, content_type: str) -> tuple[int, dict]:
    sent_body = False
    status_code = 0
    response_chunks: list[bytes] = []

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
            (b"content-type", content_type.encode("latin1")),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }

    async def receive() -> dict:
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])
        elif message["type"] == "http.response.body":
            response_chunks.append(bytes(message.get("body", b"")))

    await app(scope, receive, send)
    import json
    return status_code, json.loads(b"".join(response_chunks).decode("utf-8"))


def test_preprocess_image_sketch_mode_returns_rgb_and_png() -> None:
    rgb, png = preprocess_image(_png_bytes(), sketch_mode=True)

    assert isinstance(rgb, np.ndarray)
    assert rgb.ndim == 3
    assert rgb.shape[2] == 3
    assert png.startswith(b"\x89PNG")


def test_wcag_audit_contract_has_six_or_fewer_colors_and_pairs() -> None:
    image = np.full((100, 100, 3), (15, 23, 42), dtype=np.uint8)
    image[:, 50:] = (248, 250, 252)

    result = compute_wcag_audit(image)

    assert 0 <= result["accessibility_score"] <= 100
    assert len(result["dominant_colors"]) <= 6
    assert all(
        set(color) == {"hex", "rgb", "luminance", "coverage_pct"}
        for color in result["dominant_colors"]
    )
    assert all(
        set(pair) == {"fg", "bg", "ratio", "wcag_aa", "wcag_aaa"}
        for pair in result["contrast_pairs"]
    )


def test_srs_mock_synthesis_preserves_allowlisted_contract() -> None:
    settings = Settings(demo_mock_mode=True)
    wcag = {
        "accessibility_score": 68,
        "dominant_colors": [{"hex": "#0F172A"}],
        "contrast_pairs": [
            {"fg": "#94A3B8", "bg": "#0F172A", "ratio": 7.42, "wcag_aa": True, "wcag_aaa": True}
        ],
    }

    payload = asyncio.run(synthesize_ui_code(_png_bytes(), wcag, settings=settings))

    assert set(payload) == {
        "detected_components",
        "ux_critique",
        "auto_fixed_palette",
        "html_tailwind_code",
    }
    assert len(payload["auto_fixed_palette"]) == 4
    assert "tailwindcss.com" in payload["html_tailwind_code"]


def test_srs_analyze_endpoint_returns_exact_top_level_contract() -> None:
    app = FastAPI()
    app.include_router(srs_router)
    settings = Settings(demo_mock_mode=True)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_current_user] = lambda: object()
    app.dependency_overrides[require_csrf] = lambda: None
    app.dependency_overrides[enforce_rate_limit] = lambda: None

    boundary = "----AetherUISRSTest"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="sketch_mode"\r\n\r\n'
        "true\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="test.png"\r\n'
        "Content-Type: image/png\r\n\r\n"
    ).encode("utf-8") + _png_bytes() + f"\r\n--{boundary}--\r\n".encode("utf-8")
    status_code, payload = asyncio.run(
        _post_asgi(app, "/api/analyze", body, f"multipart/form-data; boundary={boundary}")
    )

    assert status_code == 200
    assert set(payload) == {
        "accessibility_score",
        "processing_time_ms",
        "dominant_colors",
        "contrast_pairs",
        "detected_components",
        "ux_critique",
        "auto_fixed_palette",
        "html_tailwind_code",
    }


def test_srs_analyze_endpoint_rejects_unauthenticated_requests(tmp_path) -> None:
    app = FastAPI()
    app.include_router(srs_router)
    app.dependency_overrides[get_settings] = lambda: Settings(demo_mock_mode=True)
    app.dependency_overrides[get_auth_store] = lambda: AuthStore(tmp_path / "accounts.sqlite3")

    boundary = "----AetherUISecurityTest"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="test.png"\r\n'
        "Content-Type: image/png\r\n\r\n"
    ).encode("utf-8") + _png_bytes() + f"\r\n--{boundary}--\r\n".encode("utf-8")
    status_code, payload = asyncio.run(
        _post_asgi(app, "/api/analyze", body, f"multipart/form-data; boundary={boundary}")
    )

    assert status_code == 401
    assert payload["detail"] == "Authentication required."
