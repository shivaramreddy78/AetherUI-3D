"""FastAPI application factory and error/middleware foundation for AetherUI 3D."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
import re
import time
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.ai.provider import AIProviderError
from backend.ai.runtime_config import AIRuntimeManager
from backend.auth.store import AuthStore
from backend.api.router import api_router
from backend.api.routes_srs import router as srs_router
from backend.core.config import Settings, load_settings
from backend.core.logging import configure_logging
from backend.core.security import (
    PayloadTooLargeError,
    RateLimitExceededError,
    SecurityError,
    SlidingWindowRateLimiter,
    sanitize_error_message,
)
from backend.dev_intelligence.orchestrator import DevOperationGuard
from backend.engines.design_spec_builder import IRLimitError
from backend.engines.image_processor import ImageProcessingError, ImageValidationError
from backend.schemas.base import ExecutionMode
from backend.schemas.health import ErrorResponse
from backend.services.code_synthesis_service import (
    SynthesisConcurrencyError,
    SynthesisConcurrencyGuard,
    SynthesisValidationError,
)
from backend.services.foundation_service import ProviderStatusCache
from backend.workspace.config import WorkspaceConfig, load_workspace_config
from backend.workspace.fs_guard import WorkspaceError
from backend.workspace.storage import WorkspaceManager


def _active_mode(settings: Settings) -> ExecutionMode:
    return "demo_mock" if settings.demo_mock_mode else "live_ai"


def _register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(RateLimitExceededError)
    async def handle_rate_limit(request: Request, exc: RateLimitExceededError) -> JSONResponse:
        settings: Settings = request.app.state.settings
        payload = ErrorResponse(
            error_code="RATE_LIMIT_EXCEEDED",
            message=sanitize_error_message(exc),
            execution_mode=_active_mode(settings),
        )
        return JSONResponse(status_code=429, content=payload.model_dump())

    @app.exception_handler(PayloadTooLargeError)
    async def handle_payload_too_large(request: Request, exc: PayloadTooLargeError) -> JSONResponse:
        settings: Settings = request.app.state.settings
        payload = ErrorResponse(
            error_code="PAYLOAD_TOO_LARGE",
            message=sanitize_error_message(exc),
            execution_mode=_active_mode(settings),
        )
        return JSONResponse(status_code=413, content=payload.model_dump())

    @app.exception_handler(SecurityError)
    async def handle_security_error(request: Request, exc: SecurityError) -> JSONResponse:
        settings: Settings = request.app.state.settings
        payload = ErrorResponse(
            error_code="SECURITY_VALIDATION_ERROR",
            message=sanitize_error_message(exc),
            execution_mode=_active_mode(settings),
        )
        return JSONResponse(status_code=400, content=payload.model_dump())

    @app.exception_handler(ImageValidationError)
    async def handle_image_validation(
        request: Request,
        exc: ImageValidationError,
    ) -> JSONResponse:
        settings: Settings = request.app.state.settings
        message = sanitize_error_message(exc)
        is_unsupported = "unsupported image format" in message.lower()
        status_code = 415 if is_unsupported else 400
        error_code = "UNSUPPORTED_IMAGE_FORMAT" if is_unsupported else "INVALID_IMAGE"
        payload = ErrorResponse(
            error_code=error_code,
            message=message,
            execution_mode=_active_mode(settings),
        )
        return JSONResponse(status_code=status_code, content=payload.model_dump())

    @app.exception_handler(ImageProcessingError)
    async def handle_image_processing(
        request: Request,
        exc: ImageProcessingError,
    ) -> JSONResponse:
        settings: Settings = request.app.state.settings
        payload = ErrorResponse(
            error_code="IMAGE_PROCESSING_ERROR",
            message=sanitize_error_message(exc),
            execution_mode=_active_mode(settings),
        )
        return JSONResponse(status_code=400, content=payload.model_dump())

    @app.exception_handler(AIProviderError)
    async def handle_provider_error(request: Request, exc: AIProviderError) -> JSONResponse:
        settings: Settings = request.app.state.settings
        payload = ErrorResponse(
            error_code=exc.error_code,
            message=sanitize_error_message(exc),
            execution_mode=_active_mode(settings),
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(SynthesisConcurrencyError)
    async def handle_synthesis_concurrency(
        request: Request,
        exc: SynthesisConcurrencyError,
    ) -> JSONResponse:
        settings: Settings = request.app.state.settings
        payload = ErrorResponse(
            error_code="SERVICE_BUSY",
            message=sanitize_error_message(exc),
            execution_mode=_active_mode(settings),
        )
        return JSONResponse(status_code=503, content=payload.model_dump())

    @app.exception_handler(SynthesisValidationError)
    async def handle_synthesis_validation(
        request: Request,
        exc: SynthesisValidationError,
    ) -> JSONResponse:
        settings: Settings = request.app.state.settings
        message = sanitize_error_message(exc)
        if exc.report is not None and exc.report.blocking_errors:
            first = exc.report.blocking_errors[0]
            message = f"{message} Blocking rule: {first.rule_id}: {first.message}"
        payload = ErrorResponse(
            error_code="SYNTHESIS_VALIDATION_FAILED",
            message=message,
            execution_mode=_active_mode(settings),
        )
        return JSONResponse(status_code=422, content=payload.model_dump())

    @app.exception_handler(IRLimitError)
    async def handle_ir_limit(request: Request, exc: IRLimitError) -> JSONResponse:
        settings: Settings = request.app.state.settings
        payload = ErrorResponse(
            error_code="VALIDATION_ERROR",
            message=sanitize_error_message(exc),
            execution_mode=_active_mode(settings),
        )
        return JSONResponse(status_code=422, content=payload.model_dump())

    @app.exception_handler(WorkspaceError)
    async def handle_workspace_error(request: Request, exc: WorkspaceError) -> JSONResponse:
        settings: Settings = request.app.state.settings
        payload = ErrorResponse(
            error_code=exc.error_code,
            message=sanitize_error_message(exc),
            execution_mode=_active_mode(settings),
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        del exc
        settings: Settings = request.app.state.settings
        payload = ErrorResponse(
            error_code="VALIDATION_ERROR",
            message="Request parameters failed validation.",
            execution_mode=_active_mode(settings),
        )
        return JSONResponse(status_code=422, content=payload.model_dump())

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        settings: Settings = request.app.state.settings
        detail_msg = exc.detail if isinstance(exc.detail, str) else "HTTP request error."
        payload = ErrorResponse(
            error_code=f"HTTP_{exc.status_code}",
            message=sanitize_error_message(Exception(detail_msg)),
            execution_mode=_active_mode(settings),
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=payload.model_dump(),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(request: Request, exc: Exception) -> JSONResponse:
        del exc
        settings: Settings = request.app.state.settings
        payload = ErrorResponse(
            error_code="INTERNAL_SERVER_ERROR",
            message="An unexpected internal error occurred.",
            execution_mode=_active_mode(settings),
        )
        return JSONResponse(status_code=500, content=payload.model_dump())


def create_app(
    settings: Settings | None = None,
    *,
    workspace_config: WorkspaceConfig | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or load_settings()
    resolved_workspace_config = workspace_config or load_workspace_config()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        secrets = (
            [resolved_settings.gemini_api_key.get_secret_value()]
            if resolved_settings.gemini_api_key is not None
            else []
        )
        logger = configure_logging(
            level=resolved_settings.log_level,
            secrets=secrets,
        )
        application.state.logger = logger
        logger.info(
            "AetherUI 3D backend initialized (env=%s, mode=%s)",
            resolved_settings.environment.value,
            _active_mode(resolved_settings),
        )
        yield
        logger.info("AetherUI 3D backend shutting down")

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        lifespan=lifespan,
        docs_url=None if resolved_settings.is_production else "/docs",
        redoc_url=None if resolved_settings.is_production else "/redoc",
    )
    application.state.settings = resolved_settings
    application.state.auth_store = AuthStore(resolved_settings.auth_database_path)
    application.state.rate_limiter = SlidingWindowRateLimiter(
        max_requests=resolved_settings.rate_limit_rpm,
        window_seconds=60.0,
    )
    application.state.synthesis_rate_limiter = SlidingWindowRateLimiter(
        max_requests=resolved_settings.synthesis_rate_limit_rpm,
        window_seconds=60.0,
    )
    application.state.synthesis_concurrency_guard = SynthesisConcurrencyGuard(
        max_concurrent=resolved_settings.max_concurrent_synthesis,
    )
    application.state.workspace_config = resolved_workspace_config
    application.state.workspace_manager = WorkspaceManager(resolved_workspace_config)
    application.state.workspace_rate_limiter = SlidingWindowRateLimiter(
        max_requests=resolved_workspace_config.workspace_rate_limit_rpm,
        window_seconds=60.0,
    )
    application.state.provider_status_cache = ProviderStatusCache(
        cooldown_seconds=resolved_settings.provider_verify_cooldown_seconds,
    )
    application.state.ai_runtime = AIRuntimeManager(resolved_settings)
    application.state.dev_operation_guard = DevOperationGuard(
        max_concurrent=resolved_settings.max_concurrent_synthesis,
    )

    allow_credentials = "*" not in resolved_settings.cors_origins
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_settings.cors_origins),
        allow_credentials=allow_credentials,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-CSRF-Token"],
    )

    _register_exception_handlers(application)

    _safe_req_id_re = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")

    @application.middleware("http")
    async def request_correlation_and_timing(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        incoming_id = (request.headers.get("X-Request-ID") or "").strip()
        request_id = incoming_id if _safe_req_id_re.match(incoming_id) else f"req_{uuid.uuid4().hex[:12]}"
        request.state.request_id = request_id
        started = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Response-Time-Ms"] = f"{elapsed_ms:.2f}"
        app_logger = getattr(request.app.state, "logger", None)
        if app_logger is not None:
            app_logger.info(
                "http_request id=%s method=%s path=%s status=%s duration_ms=%.2f",
                request_id,
                request.method,
                request.url.path,
                response.status_code,
                elapsed_ms,
            )
        return response

    application.include_router(api_router)
    application.include_router(srs_router)
    return application


app = create_app()
