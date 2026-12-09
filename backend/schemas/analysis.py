"""Visual analysis schemas preserving Phase 1 contracts and Phase 3.1 extensions."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.schemas.base import ExecutionMode, HexColor, ProvenanceTag, RGBChannel


class ColorNode(BaseModel):
    """Represents a dominant extracted color cluster and its WCAG luminance metrics."""

    model_config = ConfigDict(str_strip_whitespace=True)

    hex: HexColor
    rgb: tuple[RGBChannel, RGBChannel, RGBChannel] = Field(
        ...,
        description="sRGB color tuple (R, G, B) with each channel between 0 and 255.",
    )
    luminance: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="WCAG 2.1 relative luminance between 0.0 (black) and 1.0 (white).",
    )
    coverage_pct: float = Field(
        ...,
        ge=0.0,
        le=100.0,
        description="Percentage of sampled UI area represented by this color (0.0–100.0).",
    )


class ContrastPair(BaseModel):
    """Evaluated foreground/background color pair and its WCAG 2.1 compliance status."""

    model_config = ConfigDict(str_strip_whitespace=True)

    fg: HexColor = Field(
        ...,
        description="Foreground color as a 6-digit hexadecimal sRGB code.",
    )
    bg: HexColor = Field(
        ...,
        description="Background color as a 6-digit hexadecimal sRGB code.",
    )
    ratio: float = Field(
        ...,
        ge=1.0,
        le=21.0,
        description="WCAG 2.1 contrast ratio ranging from 1.0 to 21.0.",
    )
    wcag_aa: bool = Field(
        ...,
        description="True when the contrast ratio meets WCAG 2.1 Level AA (>= 4.5:1).",
    )
    wcag_aaa: bool = Field(
        ...,
        description="True when the contrast ratio meets WCAG 2.1 Level AAA (>= 7.0:1).",
    )


class DetectedComponent(BaseModel):
    """Represents a UI structural element mapped to a 3D spatial depth layer."""

    model_config = ConfigDict(str_strip_whitespace=True)

    type: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="UI component category (e.g., 'navbar', 'button', 'card', 'input').",
    )
    label: str = Field(
        ...,
        min_length=1,
        max_length=256,
        description="Human-readable label or inferred semantic role for the component.",
    )
    depth_layer: int = Field(
        ...,
        ge=0,
        description="Non-negative spatial z-depth layer index for 3D scene placement.",
    )


class AnalysisResponse(BaseModel):
    """Top-level Phase 1 API response payload returned after multimodal UI and WCAG analysis."""

    model_config = ConfigDict(str_strip_whitespace=True)

    accessibility_score: int = Field(
        ...,
        ge=0,
        le=100,
        description="Aggregate WCAG 2.1 accessibility score from 0 to 100.",
    )
    processing_time_ms: int = Field(
        ...,
        ge=0,
        description="End-to-end backend processing duration in milliseconds.",
    )
    dominant_colors: list[ColorNode] = Field(
        ...,
        description="Extracted dominant colors ordered by visual prominence.",
    )
    contrast_pairs: list[ContrastPair] = Field(
        ...,
        description="Foreground/background contrast pairs evaluated against WCAG 2.1 thresholds.",
    )
    detected_components: list[DetectedComponent] = Field(
        ...,
        description="Detected UI components with assigned spatial depth layers.",
    )
    ux_critique: list[str] = Field(
        ...,
        description="Actionable UX and accessibility findings for the analyzed interface.",
    )
    auto_fixed_palette: list[HexColor] = Field(
        ...,
        description="Suggested WCAG-compliant replacement colors in 6-digit hex format.",
    )
    html_tailwind_code: str = Field(
        ...,
        description="Generated responsive HTML5 and Tailwind CSS markup.",
    )


class BoundingBox(BaseModel):
    """Pixel-space bounding box for a geometric layout region."""

    model_config = ConfigDict(frozen=True)

    x: int = Field(..., ge=0, description="Left edge X coordinate in processed image pixels.")
    y: int = Field(..., ge=0, description="Top edge Y coordinate in processed image pixels.")
    width: int = Field(..., gt=0, description="Region width in pixels.")
    height: int = Field(..., gt=0, description="Region height in pixels.")


class LayoutRegion(BaseModel):
    """Deterministic OpenCV geometric region without semantic UI component claims."""

    model_config = ConfigDict(frozen=True)

    region_id: str = Field(..., min_length=1, description="Deterministic region identifier.")
    bbox: BoundingBox
    area_pct: float = Field(..., ge=0.0, le=100.0, description="Region area percentage of processed image.")
    aspect_ratio: float = Field(..., gt=0.0, description="Width-to-height aspect ratio.")
    edge_density: float = Field(..., ge=0.0, le=1.0, description="Fraction of Canny edge pixels inside region.")
    depth_hint: int = Field(..., ge=0, description="Containment nesting depth among detected regions.")
    classification_certainty: Literal["uncertain_geometry"] = Field(
        default="uncertain_geometry",
        description="Explicitly marks geometry as non-semantic without multimodal confirmation.",
    )


class VisualAnalysisRequest(BaseModel):
    """Internal service options for deterministic and AI visual analysis execution.

    Note: ``POST /api/v1/analyze`` exposes form parameters only for ``text_size`` and
    ``include_layout_regions`` (plus ``analysis_focus`` and ``media_resolution``); it fixes
    ``background_rgb`` to white ``(255, 255, 255)`` and leaves ``include_code_synthesis``
    reserved for Phase 3.3.
    """

    model_config = ConfigDict(frozen=True)

    text_size: Literal["normal", "large"] = Field(
        default="normal",
        description="WCAG 2.1 text-size threshold context ('normal' or 'large').",
    )
    background_rgb: tuple[RGBChannel, RGBChannel, RGBChannel] = Field(
        default=(255, 255, 255),
        description=(
            "Internal service-level background RGB tuple for alpha compositing transparent uploads; "
            "fixed to white (255, 255, 255) on POST /api/v1/analyze."
        ),
    )
    include_layout_regions: bool = Field(
        default=True,
        description="Whether to run deterministic OpenCV geometric region extraction.",
    )
    include_code_synthesis: bool = Field(
        default=False,
        description="Reserved for Phase 3.3 code synthesis (disabled and unused in Phase 3.2).",
    )


class VisualObservation(BaseModel):
    """Single provenance-tagged visual observation."""

    model_config = ConfigDict(str_strip_whitespace=True)

    category: str = Field(..., min_length=1, max_length=64)
    observation: str = Field(..., min_length=1)
    confidence: float = Field(..., ge=0.0, le=1.0)
    provenance: ProvenanceTag


class StructuredVisualAnalysisResponse(AnalysisResponse):
    """Extended analysis schema separating deterministic telemetry from AI/mock inferences."""

    execution_mode: ExecutionMode
    model_used: str = Field(..., min_length=1)
    accessibility_score_methodology: str = Field(..., min_length=1)
    layout_regions: list[LayoutRegion] = Field(default_factory=list)
    ai_observations: list[VisualObservation] = Field(default_factory=list)
    uncertain_findings: list[str] = Field(default_factory=list)
    provenance_map: dict[str, ProvenanceTag] = Field(default_factory=dict)
