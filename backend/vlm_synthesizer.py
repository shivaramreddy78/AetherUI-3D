"""SRS-compatible mock/live UI synthesis adapter."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from backend.ai.gemini_provider import GeminiProvider
from backend.core.config import Settings


class SRSDetectedComponent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=256)
    depth_layer: int = Field(ge=1, le=4)


class SRSSynthesisPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    detected_components: list[SRSDetectedComponent] = Field(default_factory=list, max_length=32)
    ux_critique: list[str] = Field(min_length=3, max_length=5)
    auto_fixed_palette: list[str] = Field(min_length=4, max_length=4)
    html_tailwind_code: str = Field(min_length=1)


def _mock_synthesis(wcag_summary: dict) -> dict:
    colors = wcag_summary["dominant_colors"]
    pairs = wcag_summary["contrast_pairs"]
    palette = ["#090D16", "#F8FAFC", "#00F0FF", "#8B5CF6"]
    primary = colors[0]["hex"] if colors else "#0F172A"
    measured = pairs[0] if pairs else None
    contrast_note = (
        f"Measured pair {measured['fg']} on {measured['bg']} is {measured['ratio']}:1 "
        f"and {'passes' if measured['wcag_aa'] else 'fails'} WCAG AA."
        if measured
        else "No distinct palette pair was available for a contrast comparison."
    )
    return {
        "detected_components": [
            {"type": "navbar", "label": "Top Navigation Bar", "depth_layer": 1},
            {"type": "hero_card", "label": "Primary Content Container", "depth_layer": 2},
        ],
        "ux_critique": [
            f"{contrast_note} Validate actual foreground/background roles before release.",
            f"Ensure text on dominant color {primary} reaches 4.5:1 for normal-size WCAG AA.",
            "Preserve semantic landmarks and accessible labels in the synthesized page.",
        ],
        "auto_fixed_palette": palette,
        "html_tailwind_code": (
            '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
            '<title>AetherUI 3D</title><script src="https://cdn.tailwindcss.com"></script>'
            '</head><body class="min-h-screen bg-[#050811] text-[#F8FAFC]">'
            '<main class="mx-auto max-w-6xl px-6 py-16"><nav class="mb-12 text-sm font-semibold text-[#00F0FF]">'
            'AETHERUI 3D</nav><section class="rounded-2xl border border-cyan-300/20 bg-slate-950/80 p-10">'
            '<h1 class="text-4xl font-bold">Spatial UI Observatory</h1>'
            '<p class="mt-4 max-w-2xl text-slate-300">A WCAG-aware responsive interface generated in demo mode.</p>'
            '</section></main></body></html>'
        ),
    }


async def synthesize_ui_code(
    png_bytes: bytes,
    wcag_summary: dict,
    *,
    settings: Settings,
) -> dict:
    """Return the SRS synthesis payload in live or deterministic mock mode."""
    if settings.demo_mock_mode or not settings.has_api_key:
        return _mock_synthesis(wcag_summary)

    provider = GeminiProvider(settings)
    pairs = wcag_summary["contrast_pairs"]
    prompt = (
        "Analyze this UI screenshot or wireframe. "
        "Identify 1-32 semantic UI components with depth_layer 1-4, "
        "provide 3-5 concise WCAG/UX critiques referencing the supplied contrast data, "
        "suggest exactly 4 remediated hex colors, and generate a complete self-contained "
        "HTML5 document using Tailwind CSS CDN that faithfully recreates the layout and fixes contrast issues.\n"
        f"WCAG summary: {wcag_summary}\n"
        "Return only the structured JSON fields detected_components, ux_critique, "
        "auto_fixed_palette, and html_tailwind_code."
    )
    payload = await provider.generate_structured_json(
        image_png_bytes=png_bytes,
        prompt_text=prompt,
        system_instruction=(
            "You are a multimodal UI accessibility auditor. "
            "Never include API keys or secrets. Return valid JSON only."
        ),
        response_schema=SRSSynthesisPayload,
        media_resolution=settings.gemini_media_resolution,
    )
    return payload.model_dump()
