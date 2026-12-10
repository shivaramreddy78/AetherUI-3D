"""Phase 8 tests for code/dependency explanation, security boundaries, and live-mock parity."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

from pydantic import SecretStr

from backend.ai.gemini_provider import GeminiProvider
from backend.ai.provider import ProviderUsageTelemetry
from backend.core.config import Settings
from backend.main import create_app
from backend.schemas.dev_intelligence import GeminiCodeExplanationPayload
from backend.tests.test_workspace_preview_and_api_asgi import _asgi_json
from backend.workspace.config import WorkspaceConfig


def _make_app(tmp_path: Path, *, demo_mock: bool = True, api_key: str | None = None):
    settings = Settings(
        demo_mock_mode=demo_mock,
        gemini_api_key=SecretStr(api_key) if api_key else None,
    )
    ws_cfg = WorkspaceConfig(workspace_root_dir=tmp_path / "workspaces")
    return create_app(settings=settings, workspace_config=ws_cfg)


def test_explain_code_and_selection_in_mock_mode(tmp_path: Path) -> None:
    app = _make_app(tmp_path, demo_mock=True)

    status, _, created = asyncio.run(
        _asgi_json(
            app,
            "POST",
            "/api/v1/workspaces",
            payload={"name": "Explain Studio", "starter_template": "static_html"},
        )
    )
    assert status == 201
    pid = created["project"]["project_id"]

    # 1. Explain full file (index.html)
    status_full, _, body = asyncio.run(
        _asgi_json(
            app,
            "POST",
            f"/api/v1/workspaces/{pid}/dev/explain",
            payload={"path": "index.html"},
        )
    )
    assert status_full == 200
    assert body["project_id"] == pid
    assert body["path"] == "index.html"
    assert body["selection_range"] is None
    assert body["execution_performed"] is False
    assert body["provider_metadata"]["execution_mode"] == "demo_mock"
    assert body["provider_metadata"]["ai_called"] is False
    assert body["deterministic_facts"]["path"] == "index.html"
    assert "styles.css" in body["deterministic_facts"]["outbound_dependencies"]
    assert body["ai_explanation"]
    assert body["dependency_explanation"]

    # 2. Explain selected snippet with inline secret redaction
    status_sel, _, sel_body = asyncio.run(
        _asgi_json(
            app,
            "POST",
            f"/api/v1/workspaces/{pid}/dev/explain",
            payload={
                "path": "styles.css",
                "selected_code": "body { color: #fff; /* AIzaSyDummySecretKey123456 */ }",
                "start_line": 1,
                "end_line": 3,
                "question": "Is contrast safe?",
            },
        )
    )
    assert status_sel == 200
    assert sel_body["selection_range"] == "L1-L3"
    assert "index.html" in sel_body["deterministic_facts"]["inbound_dependents"]
    assert "Is contrast safe?" in sel_body["ai_explanation"]


def test_explain_code_rejects_sensitive_traversal_and_missing_paths(tmp_path: Path) -> None:
    app = _make_app(tmp_path, demo_mock=True)
    _, _, created = asyncio.run(
        _asgi_json(
            app,
            "POST",
            "/api/v1/workspaces",
            payload={"name": "Security Explain", "starter_template": "static_html"},
        )
    )
    pid = created["project"]["project_id"]

    # Traversal rejected
    s_trav, _, b_trav = asyncio.run(
        _asgi_json(
            app,
            "POST",
            f"/api/v1/workspaces/{pid}/dev/explain",
            payload={"path": "../secrets.txt"},
        )
    )
    assert s_trav == 400
    assert b_trav["error_code"] == "WORKSPACE_SECURITY_ERROR"

    # Dotfile / .env rejected
    s_env, _, b_env = asyncio.run(
        _asgi_json(
            app,
            "POST",
            f"/api/v1/workspaces/{pid}/dev/explain",
            payload={"path": ".env"},
        )
    )
    assert s_env == 400
    assert b_env["error_code"] == "WORKSPACE_SECURITY_ERROR"

    # Missing file returns 404
    s_miss, _, b_miss = asyncio.run(
        _asgi_json(
            app,
            "POST",
            f"/api/v1/workspaces/{pid}/dev/explain",
            payload={"path": "nonexistent.html"},
        )
    )
    assert s_miss == 404
    assert b_miss["error_code"] == "WORKSPACE_NOT_FOUND"


def test_explain_code_live_mode_wraps_untrusted_input_and_respects_thinking_level(tmp_path: Path) -> None:
    app = _make_app(tmp_path, demo_mock=False, api_key="AIzaFakeTestKeyForUnitTestsOnly")
    _, _, created = asyncio.run(
        _asgi_json(
            app,
            "POST",
            "/api/v1/workspaces",
            payload={"name": "Live Explain", "starter_template": "static_html"},
        )
    )
    pid = created["project"]["project_id"]

    mock_payload = GeminiCodeExplanationPayload(
        summary="Live explanation summary.",
        key_behaviors=["Renders semantic landmark."],
        dependency_explanation="Links styles.css.",
        potential_issues=[],
        suggested_improvements=["Add skip link."],
    )
    mock_telemetry = ProviderUsageTelemetry(
        model_used="gemini-4-hydrogen",
        retry_count=0,
        latency_ms=42,
        input_tokens_actual=120,
        output_tokens_actual=45,
        finish_reason="STOP",
    )

    with patch.object(
        GeminiProvider,
        "generate_structured_text_json",
        new=AsyncMock(return_value=(mock_payload, mock_telemetry)),
    ) as mock_gen:
        status, _, body = asyncio.run(
            _asgi_json(
                app,
                "POST",
                f"/api/v1/workspaces/{pid}/dev/explain",
                payload={
                    "path": "index.html",
                    "selected_code": "<h1>Hello</h1>",
                    "start_line": 1,
                    "end_line": 1,
                    "thinking_level": "high",
                },
            )
        )

    assert status == 200
    assert body["ai_explanation"] == "Live explanation summary."
    assert body["provider_metadata"]["ai_called"] is True
    assert body["execution_performed"] is False
    kwargs = mock_gen.call_args.kwargs
    assert kwargs["thinking_level"] == "high"
    assert '<untrusted_data source="selected_code">' in kwargs["prompt_text"]
    assert '<untrusted_data source="static_file_facts">' in kwargs["prompt_text"]
