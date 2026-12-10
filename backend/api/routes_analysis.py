"""Visual intelligence analysis endpoint."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, UploadFile

from backend.ai.provider import AIProvider
from backend.auth.dependencies import get_current_user, require_csrf
from backend.api.deps import enforce_rate_limit, get_ai_provider, get_settings
from backend.core.config import Settings
from backend.core.security import read_limited_bytes
from backend.schemas.analysis import VisualAnalysisRequest
from backend.schemas.visual_intelligence import VisualAnalysisResponse
from backend.services.visual_intelligence_service import analyze_visual_design

router = APIRouter(
    tags=["analysis"],
    dependencies=[Depends(get_current_user), Depends(require_csrf)],
)


@router.post(
    "/analyze",
    response_model=VisualAnalysisResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
async def analyze_endpoint(
    file: UploadFile = File(..., description="Uploaded UI screenshot or wireframe (PNG, JPEG, or WEBP)."),
    text_size: Literal["normal", "large"] = Form(default="normal"),
    include_layout_regions: bool = Form(default=True),
    analysis_focus: str | None = Form(default=None, max_length=200),
    media_resolution: Literal["low", "medium", "high"] | None = Form(default=None),
    settings: Settings = Depends(get_settings),
    provider: AIProvider = Depends(get_ai_provider),
) -> VisualAnalysisResponse:
    """Analyze an uploaded UI image using deterministic CV/WCAG and AI/Mock visual intelligence.

    Alpha-transparent uploads are composited against white (255, 255, 255) via
    ``VisualAnalysisRequest`` defaults; Phase 3.3 code synthesis remains disabled.
    """
    try:
        image_bytes = await read_limited_bytes(file, max_bytes=settings.max_upload_bytes)
    finally:
        await file.close()

    request_options = VisualAnalysisRequest(
        text_size=text_size,
        include_layout_regions=include_layout_regions,
        include_code_synthesis=False,
    )
    return await analyze_visual_design(
        image_bytes,
        settings,
        request=request_options,
        analysis_focus=analysis_focus,
        media_resolution=media_resolution,
        provider=provider,
    )
