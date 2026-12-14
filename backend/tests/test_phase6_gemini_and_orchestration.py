"""Comprehensive Phase 6 automated tests (100% mocked transport; zero live API calls)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
from google import genai
from google.genai import _transformers
from google.genai import errors as genai_errors

from backend.ai import (
    AIRuntimeManager,
    GeminiProvider,
    ProviderConfigurationError,
    ProviderInputLimitError,
    ProviderModelUnavailableError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RetryPolicy,
    inspect_model_compatibility,
    list_supported_models,
    normalize_model_id,
)
from backend.ai.model_registry import default_fallback_model
from backend.ai.provider import ProviderUsageTelemetry
from backend.api.deps import get_ai_provider
from backend.core.config import Settings
from backend.dev_intelligence.ai_dev_provider import execute_development_plan_ai
from backend.dev_intelligence.codebase_analyzer import analyze_workspace_codebase
from backend.dev_intelligence.context_collector import collect_workspace_context
from backend.dev_intelligence.dev_service import create_development_plan_workflow
from backend.dev_intelligence.orchestrator import (
    DevConcurrencyConflictError,
    DevOperationGuard,
    classify_dev_task,
    select_relevant_context,
)
from backend.main import create_app
from backend.schemas.dev_intelligence import (
    GeminiDevelopmentPlanPayload,
    GeminiDiagnosisPayload,
    GeminiProjectAnalysisPayload,
    PlanCreateRequest,
)
from backend.schemas.synthesis import GeminiCodeSynthesisPayload
from backend.schemas.workspace import WorkspaceCreateRequest
from backend.tests.test_fastapi_and_foundation_service import _asgi_get
from backend.tests.test_workspace_preview_and_api_asgi import _asgi_json
from backend.workspace.config import WorkspaceConfig
from backend.workspace.storage import WorkspaceManager


async def _noop_async(*args: object, **kwargs: object) -> None:
    del args, kwargs


def _make_fake_client(
    *,
    gen_fn: object | None = None,
    get_fn: object | None = None,
    events: list[str] | None = None,
):
    class _FakeClient:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs

            async def _gen(**kw: object) -> object:
                if gen_fn is None:
                    return SimpleNamespace(text="{}")
                res = gen_fn(**kw)  # type: ignore[operator]
                if asyncio.iscoroutine(res):
                    return await res
                return res

            async def _get(*, model: str) -> object:
                if get_fn is None:
                    return SimpleNamespace(name=f"models/{model}")
                res = get_fn(model=model)  # type: ignore[operator]
                if asyncio.iscoroutine(res):
                    return await res
                return res

            async def _aclose() -> None:
                if events is not None:
                    events.append("aclose")

            self.aio = SimpleNamespace(
                models=SimpleNamespace(generate_content=_gen, get=_get),
                aclose=_aclose,
            )
            self.models = SimpleNamespace(get=lambda *, model: SimpleNamespace(name=f"models/{model}"))

        def close(self) -> None:
            if events is not None:
                events.append("close")

    return _FakeClient


def test_google_genai_t_schema_supports_all_phase5_and_phase6_payloads() -> None:
    client = genai.Client(api_key="AIzaSySchemaInspectionOnlyKey123")
    try:
        for model_cls in (
            GeminiProjectAnalysisPayload,
            GeminiDevelopmentPlanPayload,
            GeminiDiagnosisPayload,
            GeminiCodeSynthesisPayload,
        ):
            schema_obj = _transformers.t_schema(client, model_cls)
            assert schema_obj.properties
    finally:
        client.close()


def test_model_registry_catalog_deprecation_and_validation() -> None:
    models = {m.model_id for m in list_supported_models()}
    assert {
        "gemini-3.5-flash",
        "gemini-4-hydrogen",
        "gemini-4-neon",
        "gemini-4-carbon",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    } <= models
    assert inspect_model_compatibility("gemini-3.5-flash").supports_thinking_level is False
    assert inspect_model_compatibility("gemini-3.8-flash").supports_thinking_level is False
    assert default_fallback_model("gemini-3.5-flash") == "gemini-3.8-flash"
    assert default_fallback_model("gemini-3.8-flash") == "gemini-3.5-flash"

    compat_rec = inspect_model_compatibility("models/GEMINI-4-HYDROGEN")
    assert compat_rec.model_id == "gemini-4-hydrogen"
    assert compat_rec.known_in_catalog is True
    assert compat_rec.is_deprecated is False

    compat_dep = inspect_model_compatibility("gemini-2.5-flash")
    assert compat_dep.is_deprecated is True
    assert compat_dep.replacement_model_id == "gemini-4-hydrogen"
    assert compat_dep.warning and "deprecated" in compat_dep.warning.lower()

    for bad_id in ("", "../bad", "bad?key=123", "gemini model spaces", "a"):
        with pytest.raises(ValueError):
            normalize_model_id(bad_id)


def test_gemini_retries_rate_limits_timeouts_and_extracts_telemetry() -> None:
    async def _run() -> None:
        settings = Settings(
            demo_mock_mode=False,
            gemini_api_key="AIzaSyPhase6SecretRetryKey999",
            gemini_model="gemini-4-hydrogen",
            ai_synthesis_timeout_seconds=30.0,
        )
        sleep_calls: list[float] = []
        attempts = 0
        expected = GeminiProjectAnalysisPayload(
            architecture_summary="Telemetry verified layout.",
            key_modules=["index.html"],
            recommendations=["Keep semantic landmarks"],
            potential_risks=[],
        )

        def _flaky_then_ok(**kwargs: object) -> object:
            nonlocal attempts
            del kwargs
            attempts += 1
            if attempts == 1:
                raise genai_errors.ClientError(429, {"error": {"message": "quota"}}, None)
            if attempts == 2:
                raise httpx2.ReadTimeout("upstream slow")
            return SimpleNamespace(
                text=expected.model_dump_json(),
                usage_metadata=SimpleNamespace(
                    prompt_token_count=412,
                    candidates_token_count=96,
                    total_token_count=508,
                ),
                candidates=[SimpleNamespace(finish_reason="STOP")],
            )

        provider = GeminiProvider(
            settings,
            retry_policy=RetryPolicy(max_retries=2, initial_delay_seconds=0.05, jitter=0.0),
            client_factory=_make_fake_client(gen_fn=_flaky_then_ok),
            sleep_fn=lambda d: sleep_calls.append(d) or _noop_async(),  # type: ignore[arg-type, return-value]
        )

        parsed, telemetry = await provider.generate_structured_text_json(
            prompt_text="Summarize index.html safely.",
            system_instruction="Return strict JSON.",
            response_schema=GeminiProjectAnalysisPayload,
        )
        assert parsed.architecture_summary == "Telemetry verified layout."
        assert attempts == 3
        assert len(sleep_calls) == 2
        assert telemetry.retry_count == 2
        assert telemetry.input_tokens_actual == 412
        assert telemetry.output_tokens_actual == 96
        assert telemetry.total_tokens_actual == 508
        assert telemetry.finish_reason == "STOP"

        # Non-retryable 404 model error must NOT retry and maps to ProviderModelUnavailableError.
        calls_404 = 0

        def _model_404(**kwargs: object) -> object:
            nonlocal calls_404
            del kwargs
            calls_404 += 1
            raise genai_errors.ClientError(404, {"error": {"message": "models/bad not found"}}, None)

        provider_404 = GeminiProvider(
            settings,
            retry_policy=RetryPolicy(max_retries=2),
            client_factory=_make_fake_client(gen_fn=_model_404),
            sleep_fn=_noop_async,
        )
        with pytest.raises(ProviderModelUnavailableError):
            await provider_404.generate_structured_text_json(
                prompt_text="Summarize index.html",
                system_instruction="Return JSON",
                response_schema=GeminiProjectAnalysisPayload,
                model_override="gemini-nonexistent-99",
            )
        assert calls_404 == 1

    asyncio.run(_run())


def test_gemini_handles_truncation_safety_bounds_cancellation_and_redaction(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def _run() -> None:
        secret = "AIzaSyNeverLeakPhase6Secret777"
        settings = Settings(
            demo_mock_mode=False,
            gemini_api_key=secret,
            gemini_model="gemini-4-hydrogen",
        )

        # 1. Pre-flight prompt limit fails before instantiating client
        created_clients = 0

        def _counting_factory(**kwargs: object) -> object:
            nonlocal created_clients
            created_clients += 1
            return _make_fake_client()(**kwargs)

        p_lim = GeminiProvider(settings, client_factory=_counting_factory)
        with pytest.raises(ProviderInputLimitError):
            await p_lim.generate_structured_text_json(
                prompt_text="x" * 185_000,
                system_instruction="sys",
                response_schema=GeminiProjectAnalysisPayload,
            )
        assert created_clients == 0

        # 2. MAX_TOKENS truncated JSON yields specific truncation explanation
        p_trunc = GeminiProvider(
            settings,
            client_factory=_make_fake_client(
                gen_fn=lambda **kw: SimpleNamespace(
                    text='{"architecture_summary": "cut off',
                    candidates=[SimpleNamespace(finish_reason="MAX_TOKENS")],
                )
            ),
            sleep_fn=_noop_async,
        )
        with pytest.raises(ProviderResponseError, match="max_output_tokens"):
            await p_trunc.generate_structured_text_json(
                prompt_text="Analyze project",
                system_instruction="Return JSON",
                response_schema=GeminiProjectAnalysisPayload,
            )

        # 3. Cancellation cleans up async and sync transports without masking CancelledError
        events: list[str] = []

        def _cancel_gen(**kw: object) -> object:
            del kw
            raise asyncio.CancelledError()

        p_cancel = GeminiProvider(
            settings,
            client_factory=_make_fake_client(gen_fn=_cancel_gen, events=events),
            sleep_fn=_noop_async,
        )
        with pytest.raises(asyncio.CancelledError):
            await p_cancel.generate_structured_text_json(
                prompt_text="Analyze project",
                system_instruction="Return JSON",
                response_schema=GeminiProjectAnalysisPayload,
            )
        assert events == ["aclose", "close"]

        # 4. Bad key in 401 ClientError is never exposed in error message or logs
        def _err_401(**kw: object) -> object:
            del kw
            raise genai_errors.ClientError(401, {"error": {"message": f"Invalid API key {secret}"}}, None)

        p_auth = GeminiProvider(settings, client_factory=_make_fake_client(gen_fn=_err_401))
        with caplog.at_level("WARNING", logger="aetherui"):
            with pytest.raises(ProviderConfigurationError) as exc_info:
                await p_auth.generate_structured_text_json(
                    prompt_text="Analyze",
                    system_instruction="JSON",
                    response_schema=GeminiProjectAnalysisPayload,
                )
        assert secret not in str(exc_info.value)
        assert secret not in caplog.text

    asyncio.run(_run())


def test_gemini_retry_diagnostics_log_only_safe_exception_metadata(caplog: pytest.LogCaptureFixture) -> None:
    async def _run() -> None:
        api_key = "AIzaSyDiagnosticSecret123456789"
        private_body = "PRIVATE_PROVIDER_RESPONSE_BODY"
        private_prompt = "PRIVATE_GENERATION_PROMPT"
        settings = Settings(
            demo_mock_mode=False,
            gemini_api_key=api_key,
            gemini_model="gemini-4-hydrogen",
            gemini_fallback_model="gemini-4-hydrogen",
            ai_synthesis_timeout_seconds=30.0,
        )

        def _server_error(**kwargs: object) -> object:
            del kwargs
            raise genai_errors.ServerError(
                503,
                {
                    "error": {
                        "status": "UNAVAILABLE",
                        "message": f"{private_body} {api_key}",
                        "details": [
                            {
                                "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                                "reason": "SERVICE_UNAVAILABLE",
                                "metadata": {"secret": "PRIVATE_NESTED_METADATA"},
                            },
                            {
                                "@type": "type.googleapis.com/google.rpc.RetryInfo",
                                "retryDelay": "1.5s",
                            },
                        ],
                    }
                },
                None,
            )

        provider = GeminiProvider(
            settings,
            retry_policy=RetryPolicy(max_retries=1, initial_delay_seconds=0.0, jitter=0.0),
            client_factory=_make_fake_client(gen_fn=_server_error),
            sleep_fn=_noop_async,
        )
        with caplog.at_level("WARNING", logger="aetherui"):
            with pytest.raises(ProviderUnavailableError) as exc_info:
                await provider.generate_structured_text_json(
                    prompt_text=private_prompt,
                    system_instruction="Return strict JSON.",
                    response_schema=GeminiProjectAnalysisPayload,
                )

        assert str(exc_info.value) == "Gemini API service temporarily unavailable. Safe to retry shortly."

    asyncio.run(_run())

    messages = [
        record.getMessage()
        for record in caplog.records
        if "Gemini generation attempt failed:" in record.getMessage()
    ]
    assert len(messages) == 2
    assert "exception=ServerError http_status=503 category=server_error" in messages[0]
    assert (
        "provider_status=UNAVAILABLE provider_reason=SERVICE_UNAVAILABLE "
        "provider_retry_delay_seconds=1.50"
    ) in messages[0]
    assert "model=gemini-4-hydrogen attempt=1/2 outcome=retry" in messages[0]
    assert "model=gemini-4-hydrogen attempt=2/2 outcome=stop" in messages[1]
    assert "PRIVATE_PROVIDER_RESPONSE_BODY" not in caplog.text
    assert "PRIVATE_NESTED_METADATA" not in caplog.text
    assert "PRIVATE_GENERATION_PROMPT" not in caplog.text
    assert "AIzaSyDiagnosticSecret123456789" not in caplog.text


def test_task_classifier_and_token_budgeted_context_ranking(tmp_path: Path) -> None:
    mgr = WorkspaceManager(WorkspaceConfig(workspace_root_dir=tmp_path / "ws_rank"))
    pid = mgr.create_project(WorkspaceCreateRequest(name="Ranked Context", starter_template="blank")).project.project_id

    mgr.create_entry(pid, rel_path="src/unrelated_large.ts", kind="file", content="// padding\n" + ("export const x = 1;\n" * 200))
    mgr.create_entry(pid, rel_path="styles/theme.css", kind="file", content=":root { --bg: #0b0f17; color: #f8fafc; }\n")
    mgr.create_entry(pid, rel_path="index.html", kind="file", content="<!doctype html><html><head><link rel='stylesheet' href='styles/theme.css'/></head><body><main><h1>Hi</h1></main></body></html>")

    bundle = collect_workspace_context(mgr, pid)
    static = analyze_workspace_codebase(bundle)

    route = classify_dev_task(
        operation="plan",
        query_text="Improve CSS layout spacing and theme contrast",
        target_paths=["styles/theme.css"],
        static_analysis=static,
    )
    assert route.task_classification in {"ui_styling_and_layout", "accessibility_remediation"}

    # Tight budget (~600 tokens) should prioritize styles/theme.css & index.html and drop noisy unrelated_large.ts
    budgeted = select_relevant_context(
        bundle=bundle,
        static_analysis=static,
        task_route=route,
        target_paths=["styles/theme.css"],
        query_text="Improve CSS layout spacing",
        token_budget=600,
    )
    assert "styles/theme.css" in budgeted.selected_paths
    assert "src/unrelated_large.ts" in budgeted.dropped_paths
    assert budgeted.budget_truncated is True
    assert budgeted.estimated_input_tokens <= 600


def test_incomplete_ai_plan_flagged_cleanly_and_concurrency_guard_blocks_duplicates(tmp_path: Path) -> None:
    async def _run() -> None:
        mgr = WorkspaceManager(WorkspaceConfig(workspace_root_dir=tmp_path / "ws_incomplete"))
        pid = mgr.create_project(WorkspaceCreateRequest(name="Incomplete Plan", starter_template="static_html")).project.project_id
        settings = Settings(demo_mock_mode=False, gemini_api_key="AIzaSyIncompletePlanTest99")

        empty_plan = GeminiDevelopmentPlanPayload(
            summary="Need more clarification on target widget.",
            steps=[],
            file_changes=[],
            assumptions=["Unclear placement."],
        )
        provider = GeminiProvider(
            settings,
            client_factory=_make_fake_client(gen_fn=lambda **kw: SimpleNamespace(text=empty_plan.model_dump_json())),
        )
        plan = await create_development_plan_workflow(
            manager=mgr,
            project_id=pid,
            request=PlanCreateRequest(goal="fix"),
            settings=settings,
            provider=provider,
        )
        assert plan.plan_status == "validation_failed"
        assert plan.can_apply is False
        assert plan.orchestration_info is not None
        assert plan.orchestration_info.completeness_status == "incomplete"
        assert any("zero file changes" in w.lower() for w in plan.orchestration_info.clarification_warnings)

        # Duplicate in-flight guard verification
        guard = DevOperationGuard(max_concurrent=2)
        tok = guard.try_acquire(project_id=pid, operation="plan", fingerprint="abc")
        with pytest.raises(DevConcurrencyConflictError):
            guard.try_acquire(project_id=pid, operation="plan", fingerprint="abc")
        guard.release(tok)
        tok2 = guard.try_acquire(project_id=pid, operation="plan", fingerprint="abc")
        guard.release(tok2)

    asyncio.run(_run())


def test_phase6_ai_runtime_verify_and_plan_rejection_asgi_endpoints(tmp_path: Path) -> None:
    async def _run() -> None:
        secret = "AIzaSyRuntimeSecretKeyNeverLeak888"
        cfg = WorkspaceConfig(workspace_root_dir=tmp_path / "ws_p6_asgi")

        # 1. Server without env key must fail closed when switching to live_ai
        app_nokey = create_app(
            settings=Settings(demo_mock_mode=True, gemini_api_key=None),
            workspace_config=cfg,
        )
        st_rt, _, rt_body = await _asgi_get(app_nokey, "/api/v1/ai/runtime")
        assert st_rt == 200
        assert rt_body["execution_mode"] == "demo_mock"
        assert rt_body["api_key_configured"] is False
        assert rt_body["live_mode_allowed"] is False

        st_live_fail, _, err_live = await _asgi_json(
            app_nokey,
            "PATCH",
            "/api/v1/ai/runtime",
            payload={"execution_mode": "live_ai"},
        )
        assert st_live_fail == 503
        assert err_live["error_code"] == "PROVIDER_NOT_CONFIGURED"

        # 2. Server WITH env key allows safe mode/model selection & verification without leaking key
        events: list[str] = []
        settings_with_key = Settings(
            demo_mock_mode=True,
            gemini_api_key=secret,
            gemini_model="gemini-3.8-flash",
        )
        app = create_app(settings=settings_with_key, workspace_config=cfg)

        st_patch, _, body_patch = await _asgi_json(
            app,
            "PATCH",
            "/api/v1/ai/runtime",
            payload={"execution_mode": "live_ai", "model_id": "gemini-4-hydrogen", "thinking_level": "medium"},
        )
        assert st_patch == 200
        assert body_patch["execution_mode"] == "live_ai"
        assert body_patch["active_model"] == "gemini-4-hydrogen"
        assert body_patch["model_verified"] is False
        assert body_patch["api_key_configured"] is True
        assert secret not in json.dumps(body_patch)

        # Inject fake provider to test POST /api/v1/ai/verify cleanly without real network
        mocked_provider = GeminiProvider(
            app.state.ai_runtime.effective_settings(),
            client_factory=_make_fake_client(events=events),
        )
        app.dependency_overrides[get_ai_provider] = lambda: mocked_provider
        st_ver, _, body_ver = await _asgi_json(app, "POST", "/api/v1/ai/verify")
        assert st_ver == 200
        assert body_ver["model_verified"] is True
        assert body_ver["availability_status"] == "live_available"
        assert "aclose" in events and "close" in events
        app.dependency_overrides.clear()

        # Switch back to mock for offline workspace plan + explicit reject lifecycle
        st_mock, _, _ = await _asgi_json(
            app,
            "PATCH",
            "/api/v1/ai/runtime",
            payload={"execution_mode": "demo_mock"},
        )
        assert st_mock == 200

        st_c, _, created = await _asgi_json(
            app,
            "POST",
            "/api/v1/workspaces",
            payload={"name": "Reject Plan Test", "starter_template": "static_html"},
        )
        assert st_c == 201
        pid = created["project"]["project_id"]

        st_p, _, plan = await _asgi_json(
            app,
            "POST",
            f"/api/v1/workspaces/{pid}/dev/plan",
            payload={"goal": "Add accessible summary metrics card"},
        )
        assert st_p == 201
        assert plan["plan_status"] == "pending_review"
        assert plan["orchestration_info"]["task_classification"]

        st_rej, _, rejected = await _asgi_json(
            app,
            "POST",
            f"/api/v1/workspaces/{pid}/dev/plans/{plan['plan_id']}/reject",
            payload={"reject": True, "reason": "Not aligned with design tokens"},
        )
        assert st_rej == 200
        assert rejected["plan_status"] == "rejected"
        assert rejected["can_apply"] is False
        assert "Not aligned" in rejected["rejection_reason"]

        # Applying an explicitly rejected plan must fail closed cleanly with 409
        st_app_fail, _, _ = await _asgi_json(
            app,
            "POST",
            f"/api/v1/workspaces/{pid}/dev/plans/{plan['plan_id']}/apply",
            payload={"approve": True},
        )
        assert st_app_fail == 409

    asyncio.run(_run())


def test_real_sdk_async_transport_has_single_retry_owner_and_no_multiplication(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure BaseApiClient._async_request + _execute_with_bounded_retries never multiply retries."""
    from google.genai import _api_client

    async def _run() -> None:
        settings = Settings(
            demo_mock_mode=False,
            gemini_api_key="AIzaSyRetryBoundsCheckKey123",
            gemini_model="gemini-4-hydrogen",
            gemini_fallback_model="gemini-4-hydrogen",
            ai_max_retries=2,
            ai_synthesis_timeout_seconds=15.0,
        )
        http_calls = 0

        async def _fake_async_request_once(self: object, http_request: object, stream: bool = False) -> object:
            nonlocal http_calls
            del self, http_request, stream
            http_calls += 1
            raise genai_errors.ClientError(429, {"error": {"message": "rate limited"}}, None)

        monkeypatch.setattr(_api_client.BaseApiClient, "_async_request_once", _fake_async_request_once)
        provider = GeminiProvider(settings, sleep_fn=_noop_async)

        with pytest.raises(ProviderRateLimitError):
            await provider.generate_structured_text_json(
                prompt_text="Summarize module",
                system_instruction="Return JSON",
                response_schema=GeminiProjectAnalysisPayload,
            )
        # Exactly 1 initial + 2 retries = 3 HTTP attempts (NEVER 3 * 3 = 9).
        assert http_calls == 3

        # Persistent 503 ServerError also bounds cleanly at 3 HTTP attempts.
        http_calls = 0

        async def _fake_503(self: object, http_request: object, stream: bool = False) -> object:
            nonlocal http_calls
            del self, http_request, stream
            http_calls += 1
            raise genai_errors.ServerError(503, {"error": {"message": "unavailable"}}, None)

        monkeypatch.setattr(_api_client.BaseApiClient, "_async_request_once", _fake_503)
        with pytest.raises(ProviderUnavailableError):
            await provider.generate_structured_text_json(
                prompt_text="Summarize module",
                system_instruction="Return JSON",
                response_schema=GeminiProjectAnalysisPayload,
            )
        assert http_calls == 3

        # Auth (401), model not found (404), and invalid request (400) fail on first HTTP attempt.
        for code_err, expected_cls in (
            (401, ProviderConfigurationError),
            (404, ProviderModelUnavailableError),
            (400, ProviderResponseError),
        ):
            http_calls = 0

            async def _fake_nonretry(
                self: object,
                http_request: object,
                stream: bool = False,
                _code: int = code_err,
            ) -> object:
                nonlocal http_calls
                del self, http_request, stream
                http_calls += 1
                raise genai_errors.ClientError(_code, {"error": {"message": "rejected"}}, None)

            monkeypatch.setattr(_api_client.BaseApiClient, "_async_request_once", _fake_nonretry)
            with pytest.raises(expected_cls):
                await provider.generate_structured_text_json(
                    prompt_text="Summarize module",
                    system_instruction="Return JSON",
                    response_schema=GeminiProjectAnalysisPayload,
                )
            assert http_calls == 1

    asyncio.run(_run())


def test_gemini_falls_back_once_only_for_temporary_service_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _run() -> None:
        expected = GeminiProjectAnalysisPayload(architecture_summary="Analyzed by fallback.")
        provider = GeminiProvider(
            Settings(
                demo_mock_mode=False,
                gemini_api_key="AIzaSyFallbackTestKey123456",
                gemini_model="gemini-3.5-flash",
                gemini_fallback_model="gemini-3.8-flash",
            ),
            retry_policy=RetryPolicy(max_retries=0),
        )
        calls: list[str] = []

        async def _primary_unavailable(**kwargs: object):
            model_id = str(kwargs["model_id"])
            calls.append(model_id)
            config = kwargs["config"]
            assert getattr(config, "thinking_config", None) is None
            schema = getattr(config, "response_json_schema", {})
            assert "additionalProperties" not in str(schema)
            if model_id == "gemini-3.5-flash":
                raise ProviderUnavailableError("primary unavailable")
            return expected, ProviderUsageTelemetry(model_used=model_id)

        monkeypatch.setattr(provider, "_execute_with_bounded_retries", _primary_unavailable)
        payload, usage = await provider.generate_structured_text_json(
            prompt_text="Analyze the workspace.",
            system_instruction="Return JSON.",
            response_schema=GeminiProjectAnalysisPayload,
            max_retries=0,
        )

        assert payload.architecture_summary == "Analyzed by fallback."
        assert usage.model_used == "gemini-3.8-flash"
        assert calls == ["gemini-3.5-flash", "gemini-3.8-flash"]

        nonrecoverable_errors = [
            ProviderRateLimitError("quota exceeded"),
            ProviderConfigurationError("authentication failed"),
            ProviderResponseError("invalid request"),
        ]
        for error in nonrecoverable_errors:
            restricted_provider = GeminiProvider(
                Settings(
                    demo_mock_mode=False,
                    gemini_api_key="AIzaSyFallbackRestrictedTestKey",
                    gemini_model="gemini-3.5-flash",
                    gemini_fallback_model="gemini-3.8-flash",
                ),
                retry_policy=RetryPolicy(max_retries=0),
            )
            attempts = 0

            async def _nonrecoverable(**kwargs: object):
                nonlocal attempts
                del kwargs
                attempts += 1
                raise error

            monkeypatch.setattr(
                restricted_provider,
                "_execute_with_bounded_retries",
                _nonrecoverable,
            )
            with pytest.raises(type(error)):
                await restricted_provider.generate_structured_text_json(
                    prompt_text="Analyze the workspace.",
                    system_instruction="Return JSON.",
                    response_schema=GeminiProjectAnalysisPayload,
                    max_retries=0,
                )
            assert attempts == 1

    asyncio.run(_run())


def test_gemini_fallback_uses_shared_deadline_and_reserved_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _run() -> None:
        settings = Settings(
            demo_mock_mode=False,
            gemini_api_key="AIzaSyFallbackBudgetCheckKey123",
            gemini_model="gemini-3.5-flash",
            gemini_fallback_model="gemini-3.8-flash",
            ai_synthesis_timeout_seconds=60.0,
        )
        provider = GeminiProvider(settings, retry_policy=RetryPolicy(max_retries=2))
        expected = GeminiProjectAnalysisPayload(architecture_summary="Generated by fallback.")
        clock = [1000.0]
        monkeypatch.setattr("backend.ai.gemini_provider.time.monotonic", lambda: clock[0])
        budgets: list[tuple[str, float]] = []

        async def _consume_primary_budget(**kwargs: object):
            model_id = str(kwargs["model_id"])
            timeout_seconds = float(kwargs["timeout_seconds"])
            budgets.append((model_id, timeout_seconds))
            if model_id == "gemini-3.5-flash":
                clock[0] += timeout_seconds
                raise ProviderUnavailableError("primary unavailable")
            return expected, ProviderUsageTelemetry(model_used=model_id)

        monkeypatch.setattr(provider, "_execute_with_bounded_retries", _consume_primary_budget)
        payload, usage = await provider.generate_structured_text_json(
            prompt_text="Analyze the workspace.",
            system_instruction="Return JSON.",
            response_schema=GeminiProjectAnalysisPayload,
        )

        assert payload.architecture_summary == "Generated by fallback."
        assert [model for model, _ in budgets] == ["gemini-3.5-flash", "gemini-3.8-flash"]
        assert budgets[0][1] == pytest.approx(24.0)
        assert budgets[1][1] == pytest.approx(36.0)
        assert sum(timeout for _, timeout in budgets) == pytest.approx(60.0)
        assert usage.model_used == "gemini-3.8-flash"

    asyncio.run(_run())


def test_gemini_request_budget_is_applied_to_sdk_http_options() -> None:
    async def _run() -> None:
        settings = Settings(
            demo_mock_mode=False,
            gemini_api_key="AIzaSySdkTimeoutCheckKey123",
        )
        response = GeminiProjectAnalysisPayload(architecture_summary="Generated.")
        captured: dict[str, object] = {}

        class _FakeAsyncModels:
            async def generate_content(self, **kwargs: object) -> object:
                del kwargs
                return SimpleNamespace(text=response.model_dump_json())

        class _FakeClient:
            def __init__(self, **kwargs: object) -> None:
                captured.update(kwargs)
                self.aio = SimpleNamespace(
                    models=_FakeAsyncModels(),
                    aclose=_noop_async,
                )

            def close(self) -> None:
                return None

        provider = GeminiProvider(settings, client_factory=_FakeClient)
        payload, _ = await provider._invoke_structured_once(
            model_id="gemini-3.5-flash",
            contents=["Analyze."],
            config=SimpleNamespace(),  # type: ignore[arg-type]
            response_schema=GeminiProjectAnalysisPayload,
            timeout_seconds=27.5,
        )

        assert payload.architecture_summary == "Generated."
        http_options = captured["http_options"]
        assert http_options.timeout == 27_500  # type: ignore[attr-defined]
        assert http_options.retry_options.attempts == 1  # type: ignore[attr-defined]

    asyncio.run(_run())


def test_gemini_does_not_retry_without_minimum_provider_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _run() -> None:
        provider = GeminiProvider(
            Settings(
                demo_mock_mode=False,
                gemini_api_key="AIzaSyRetryDeadlineCheckKey123",
                ai_synthesis_timeout_seconds=30.0,
            ),
            retry_policy=RetryPolicy(max_retries=2, initial_delay_seconds=0.0, jitter=0.0),
        )
        calls = 0

        async def _fail_with_deadline(**kwargs: object) -> None:
            nonlocal calls
            del kwargs
            calls += 1
            await asyncio.sleep(0.6)
            cause = genai_errors.ServerError(
                504,
                {"error": {"status": "DEADLINE_EXCEEDED"}},
                None,
            )
            raise provider.normalize_error(cause) from cause

        monkeypatch.setattr(provider, "_invoke_structured_once", _fail_with_deadline)
        with pytest.raises(ProviderUnavailableError):
            await provider._execute_with_bounded_retries(
                model_id=provider.model_name,
                contents=[],
                config=SimpleNamespace(),  # type: ignore[arg-type]
                response_schema=GeminiProjectAnalysisPayload,
                timeout_seconds=10.5,
                max_retries=2,
            )
        assert calls == 1

        with pytest.raises(ProviderTimeoutError, match="at least 10 seconds"):
            await provider._execute_with_bounded_retries(
                model_id=provider.model_name,
                contents=[],
                config=SimpleNamespace(),  # type: ignore[arg-type]
                response_schema=GeminiProjectAnalysisPayload,
                timeout_seconds=9.0,
                max_retries=2,
            )
        assert calls == 1

    asyncio.run(_run())


def test_thinking_level_precedence_across_workflows_and_synthesis(tmp_path: Path) -> None:
    """Explicit precedence: request override > runtime/env override > classifier default."""
    from backend.ai.code_synthesis_provider import GeminiCodeSynthesisProvider
    from backend.dev_intelligence.dev_service import (
        analyze_project_workflow,
        diagnose_project_error_workflow,
    )
    from backend.engines.design_spec_builder import build_design_spec_ir
    from backend.schemas.dev_intelligence import DiagnosisRequest, ProjectAnalyzeRequest
    from backend.schemas.synthesis import (
        GeminiCodeSynthesisPayload,
        GeminiGeneratedFileDraft,
        SynthesisRequestOptions,
    )
    from backend.services.visual_intelligence_service import analyze_visual_design
    from backend.tests.test_analysis_api_asgi import _encode_sample_image

    async def _run() -> None:
        mgr = WorkspaceManager(WorkspaceConfig(workspace_root_dir=tmp_path / "ws_think"))
        pid = mgr.create_project(WorkspaceCreateRequest(name="Think Precedence", starter_template="static_html")).project.project_id

        captured_levels: list[str] = []

        def _cap_gen(*, config: object, **kwargs: object) -> object:
            del kwargs
            lvl = str(getattr(getattr(config, "thinking_config", None), "thinking_level", ""))
            captured_levels.append(lvl)
            schema_props = (getattr(config, "response_json_schema", None) or {}).get("properties", {})
            if "file_changes" in schema_props:
                return SimpleNamespace(text=GeminiDevelopmentPlanPayload(summary="Plan", steps=[], file_changes=[]).model_dump_json())
            if "hypotheses" in schema_props:
                return SimpleNamespace(text=GeminiDiagnosisPayload(hypotheses=[]).model_dump_json())
            if "files" in schema_props:
                return SimpleNamespace(
                    text=GeminiCodeSynthesisPayload(
                        files=[GeminiGeneratedFileDraft(path="index.html", file_type="html", source_code="<main>Ok</main>")]
                    ).model_dump_json()
                )
            return SimpleNamespace(text=GeminiProjectAnalysisPayload(architecture_summary="Analysis").model_dump_json())

        base = Settings(
            demo_mock_mode=False,
            gemini_api_key="AIzaSyThinkingPrecedence123",
            gemini_model="gemini-4-hydrogen",
        )
        runtime = AIRuntimeManager(base)

        # 1. No runtime override and default 'low' -> classifier default applies ('medium' for analyze, 'low' for diagnose).
        eff_default = runtime.effective_settings()
        prov_default = GeminiProvider(eff_default, client_factory=_make_fake_client(gen_fn=_cap_gen))
        await analyze_project_workflow(
            manager=mgr,
            project_id=pid,
            request=ProjectAnalyzeRequest(),
            settings=eff_default,
            provider=prov_default,
            runtime_manager=runtime,
        )
        await diagnose_project_error_workflow(
            manager=mgr,
            project_id=pid,
            request=DiagnosisRequest(error_text="Syntax error in index.html"),
            settings=eff_default,
            provider=prov_default,
            runtime_manager=runtime,
        )
        assert captured_levels == ["ThinkingLevel.MEDIUM", "ThinkingLevel.LOW"]

        # 2. Explicit runtime override ('high') must win across analyze, plan, diagnose, AND synthesis.
        captured_levels.clear()
        eff_high = runtime.update_runtime(thinking_level="high")
        prov_high = GeminiProvider(eff_high, client_factory=_make_fake_client(gen_fn=_cap_gen))
        await analyze_project_workflow(
            manager=mgr,
            project_id=pid,
            request=ProjectAnalyzeRequest(),
            settings=eff_high,
            provider=prov_high,
            runtime_manager=runtime,
        )
        await create_development_plan_workflow(
            manager=mgr,
            project_id=pid,
            request=PlanCreateRequest(goal="Add responsive card grid layout"),
            settings=eff_high,
            provider=prov_high,
            runtime_manager=runtime,
        )
        await diagnose_project_error_workflow(
            manager=mgr,
            project_id=pid,
            request=DiagnosisRequest(error_text="Module not found"),
            settings=eff_high,
            provider=prov_high,
            runtime_manager=runtime,
        )
        # Check Phase 3.3 synthesis consistency
        mock_vis = await analyze_visual_design(_encode_sample_image("PNG"), Settings(demo_mock_mode=True))
        ir = build_design_spec_ir(analysis=mock_vis, options=SynthesisRequestOptions(), settings=eff_high)
        await GeminiCodeSynthesisProvider(prov_high, eff_high).generate_synthesis_payload(
            ir=ir,
            options=SynthesisRequestOptions(),
        )
        assert captured_levels == ["ThinkingLevel.HIGH"] * 4

        # 3. Explicit runtime reset to 'low' beats classifier 'medium', while per-request 'high' beats runtime 'low'.
        captured_levels.clear()
        eff_low = runtime.update_runtime(thinking_level="low")
        prov_low = GeminiProvider(eff_low, client_factory=_make_fake_client(gen_fn=_cap_gen))
        await analyze_project_workflow(
            manager=mgr,
            project_id=pid,
            request=ProjectAnalyzeRequest(),
            settings=eff_low,
            provider=prov_low,
            runtime_manager=runtime,
        )
        await analyze_project_workflow(
            manager=mgr,
            project_id=pid,
            request=ProjectAnalyzeRequest(thinking_level="high"),
            settings=eff_low,
            provider=prov_low,
            runtime_manager=runtime,
        )
        assert captured_levels == ["ThinkingLevel.LOW", "ThinkingLevel.HIGH"]

    asyncio.run(_run())


def test_unified_verification_cache_consistency_across_endpoints(tmp_path: Path) -> None:
    """Verify /api/v1/ai/verify, /api/v1/ai/runtime, and /api/v1/provider/status share one cache."""

    async def _run() -> None:
        cfg = WorkspaceConfig(workspace_root_dir=tmp_path / "ws_unified_cache")
        app = create_app(
            settings=Settings(
                demo_mock_mode=False,
                gemini_api_key="AIzaSyUnifiedCacheKey123",
                gemini_model="gemini-4-hydrogen",
                provider_verify_cooldown_seconds=30.0,
            ),
            workspace_config=cfg,
        )
        get_calls: list[str] = []

        def _ok_get(*, model: str) -> object:
            get_calls.append(model)
            return SimpleNamespace(name=f"models/{model}")

        app.dependency_overrides[get_ai_provider] = lambda: GeminiProvider(
            app.state.ai_runtime.effective_settings(),
            client_factory=_make_fake_client(get_fn=_ok_get),
        )

        # 1. Verify once via POST /api/v1/ai/verify -> /provider/status immediately shares verified state & cooldown.
        st1, _, b1 = await _asgi_json(app, "POST", "/api/v1/ai/verify")
        assert st1 == 200 and b1["model_verified"] is True
        assert get_calls == ["gemini-4-hydrogen"]

        st2, _, b2 = await _asgi_get(app, "/api/v1/provider/status", query_string=b"verify=true")
        assert st2 == 200 and b2["model_verified"] is True
        assert b2["availability_status"] == "live_available"
        # No second remote probe occurred within cooldown!
        assert get_calls == ["gemini-4-hydrogen"]

        st3, _, b3 = await _asgi_get(app, "/api/v1/provider/status", query_string=b"verify=false")
        assert st3 == 200 and b3["model_verified"] is True

        # 2. Switch model to gemini-4-carbon (failing probe) -> BOTH endpoints reset to unverified then live_unavailable.
        st_sw, _, b_sw = await _asgi_json(app, "PATCH", "/api/v1/ai/runtime", payload={"model_id": "gemini-4-carbon"})
        assert st_sw == 200 and b_sw["model_verified"] is False
        assert b_sw["availability_status"] == "live_configured_unverified"

        st_ps_unver, _, b_ps_unver = await _asgi_get(app, "/api/v1/provider/status")
        assert st_ps_unver == 200 and b_ps_unver["model_verified"] is False

        def _fail_get(*, model: str) -> object:
            get_calls.append(f"fail:{model}")
            raise genai_errors.ClientError(404, {"error": {"message": "missing"}}, None)

        app.dependency_overrides[get_ai_provider] = lambda: GeminiProvider(
            app.state.ai_runtime.effective_settings(),
            client_factory=_make_fake_client(get_fn=_fail_get),
        )
        st_fail, _, b_fail = await _asgi_get(app, "/api/v1/provider/status", query_string=b"verify=true")
        assert st_fail == 200 and b_fail["model_verified"] is False
        assert b_fail["availability_status"] == "live_unavailable"

        # Immediately reading /api/v1/ai/runtime reflects the exact same failed verification state!
        st_rt_fail, _, b_rt_fail = await _asgi_get(app, "/api/v1/ai/runtime")
        assert st_rt_fail == 200 and b_rt_fail["model_verified"] is False
        assert b_rt_fail["availability_status"] == "live_unavailable"

        app.dependency_overrides.clear()

    asyncio.run(_run())

