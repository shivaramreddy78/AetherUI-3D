"""SRS-compatible public screenshot analysis API."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, File, Form, UploadFile

from backend.api.deps import enforce_rate_limit, get_settings
from backend.auth.dependencies import get_current_user, require_csrf
from backend.core.config import Settings
from backend.core.security import read_limited_bytes
from backend.cv_wcag_engine import compute_wcag_audit, preprocess_image
from backend.schemas.analysis import AnalysisResponse
from backend.vlm_synthesizer import synthesize_ui_code

router = APIRouter(
    prefix="/api",
    tags=["srs-analysis"],
    dependencies=[Depends(get_current_user), Depends(require_csrf)],
)


@router.post("/analyze", response_model=AnalysisResponse)
async def analyze_srs_endpoint(
    file: UploadFile = File(...),
    sketch_mode: bool = Form(default=False),
    settings: Settings = Depends(get_settings),
    _rate_limit: None = Depends(enforce_rate_limit),
) -> AnalysisResponse:
    del _rate_limit
    started_at = time.perf_counter()
    try:
        image_bytes = await read_limited_bytes(file, max_bytes=settings.max_upload_bytes)
    finally:
        await file.close()

    rgb_array, png_bytes = preprocess_image(image_bytes, sketch_mode)
    wcag_summary = compute_wcag_audit(rgb_array)
    synthesis = await synthesize_ui_code(
        png_bytes,
        {
            "accessibility_score": wcag_summary["accessibility_score"],
            "dominant_colors": wcag_summary["dominant_colors"],
            "contrast_pairs": wcag_summary["contrast_pairs"],
        },
        settings=settings,
    )
    processing_time_ms = max(
        0,
        int(round((time.perf_counter() - started_at) * 1000.0)),
    )

    return AnalysisResponse(
        accessibility_score=wcag_summary["accessibility_score"],
        processing_time_ms=processing_time_ms,
        dominant_colors=wcag_summary["dominant_colors"],
        contrast_pairs=wcag_summary["contrast_pairs"],
        detected_components=synthesis["detected_components"],
        ux_critique=synthesis["ux_critique"],
        auto_fixed_palette=synthesis["auto_fixed_palette"],
        html_tailwind_code=synthesis["html_tailwind_code"],
    )
