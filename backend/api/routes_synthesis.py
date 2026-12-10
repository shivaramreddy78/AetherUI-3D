"""Phase 3.3 authoritative code synthesis API endpoint."""

from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from backend.auth.dependencies import get_current_user, require_csrf
from backend.ai.provider import AIProvider
from backend.api.deps import (
    enforce_synthesis_rate_limit,
    get_ai_provider,
    get_settings,
    get_synthesis_concurrency_guard,
)
from backend.core.config import Settings
from backend.core.security import read_limited_bytes
from backend.schemas.synthesis import (
    CodeSynthesisResponse,
    SynthesisFramework,
    SynthesisGenerationMode,
    SynthesisRequestOptions,
    SynthesisStylingSystem,
    SynthesisTarget,
)
from backend.services.code_synthesis_service import (
    SynthesisConcurrencyGuard,
    synthesize_ui_from_upload,
)

router = APIRouter(
    tags=["synthesis"],
    dependencies=[Depends(get_current_user), Depends(require_csrf)],
)


def _parse_list_form_field(
    raw_values: list[str] | None,
    *,
    allow_comma_split: bool = True,
) -> list[str]:
    """Parse repeated form values, JSON array strings, or optional comma-separated strings cleanly."""
    if not raw_values:
        return []
    parsed: list[str] = []
    for item in raw_values:
        text = item.strip()
        if not text:
            continue
        if text.startswith("["):
            try:
                loaded = json.loads(text)
            except json.JSONDecodeError:
                loaded = None
            if isinstance(loaded, list):
                parsed.extend(str(elem).strip() for elem in loaded if str(elem).strip())
                continue
        if allow_comma_split and "," in text and len(raw_values) == 1:
            parsed.extend(part.strip() for part in text.split(",") if part.strip())
        else:
            parsed.append(text)
    return parsed


@router.post(
    "/synthesize",
    response_model=CodeSynthesisResponse,
    dependencies=[Depends(enforce_synthesis_rate_limit)],
)
async def synthesize_endpoint(
    file: UploadFile = File(..., description="Uploaded UI screenshot or wireframe (PNG, JPEG, or WEBP)."),
    framework: SynthesisFramework = Form(default="react"),
    styling_system: SynthesisStylingSystem = Form(default="tailwind"),
    typescript: bool = Form(default=True),
    accessibility_target: Literal["AA", "AAA"] = Form(default="AA"),
    responsive_breakpoints: list[str] | None = Form(default=None),
    component_prefix: str = Form(default="Aether", max_length=24),
    custom_instructions: str | None = Form(default=None, max_length=500),
    accepted_recommendation_titles: list[str] | None = Form(default=None),
    generation_mode: SynthesisGenerationMode = Form(default="full_bundle"),
    include_legacy_spec: bool = Form(default=False),
    text_size: Literal["normal", "large"] = Form(default="normal"),
    include_layout_regions: bool = Form(default=True),
    analysis_focus: str | None = Form(default=None, max_length=200),
    media_resolution: Literal["low", "medium", "high"] | None = Form(default=None),
    settings: Settings = Depends(get_settings),
    provider: AIProvider = Depends(get_ai_provider),
    concurrency_guard: SynthesisConcurrencyGuard = Depends(get_synthesis_concurrency_guard),
) -> CodeSynthesisResponse:
    """Run server-authoritative analysis and generate statically validated frontend code."""
    try:
        image_bytes = await read_limited_bytes(file, max_bytes=settings.max_upload_bytes)
    finally:
        await file.close()

    parsed_breakpoints = _parse_list_form_field(responsive_breakpoints, allow_comma_split=True)
    parsed_recs = _parse_list_form_field(accepted_recommendation_titles, allow_comma_split=False)

    try:
        options = SynthesisRequestOptions(
            target=SynthesisTarget(
                framework=framework,
                styling_system=styling_system,
                typescript=typescript,
            ),
            accessibility_target=accessibility_target,
            responsive_breakpoints=parsed_breakpoints or ["mobile", "tablet", "desktop"],  # type: ignore[arg-type]
            component_prefix=component_prefix,
            custom_instructions=custom_instructions,
            accepted_recommendation_titles=parsed_recs,
            generation_mode=generation_mode,
            include_legacy_spec=include_legacy_spec,
            text_size=text_size,
            include_layout_regions=include_layout_regions,
            analysis_focus=analysis_focus,
            media_resolution=media_resolution,
        )
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc

    return await synthesize_ui_from_upload(
        image_bytes,
        settings,
        options=options,
        provider=provider,
        concurrency_guard=concurrency_guard,
    )
