"""Versioned framework-neutral DesignSpecIR schemas for Phase 3.3 synthesis."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.schemas.analysis import BoundingBox, ContrastPair, LayoutRegion
from backend.schemas.base import HexColor, SynthesisProvenance
from backend.schemas.recommendations import EvidenceReference


class IRColorToken(BaseModel):
    """Named color token traced to deterministic CV clusters or explicit design assumptions."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    token_name: str = Field(..., min_length=1, max_length=64)
    hex: HexColor
    role: Literal["background", "surface", "text_primary", "text_muted", "accent", "border", "secondary"]
    luminance: float = Field(..., ge=0.0, le=1.0)
    coverage_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    wcag_aa_verified: bool = Field(default=False)
    provenance: SynthesisProvenance
    evidence_ids: list[str] = Field(default_factory=list, max_length=8)


class IRDesignAssumption(BaseModel):
    """Explicit engineering assumption compensating for properties not measurable from an image."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    assumption_id: str = Field(..., min_length=1, max_length=32)
    category: Literal["typography", "spacing", "responsive", "color", "layout", "interaction"]
    description: str = Field(..., min_length=1, max_length=300)
    rationale: str = Field(..., min_length=1, max_length=300)
    confidence_band: Literal["medium", "low"] = Field(default="low")
    origin: Literal["inferred_fallback", "unverified_observation_fallback", "framework_default"]


class IRAccessibilityConstraints(BaseModel):
    """Deterministic WCAG targets and structural accessibility rules derived for synthesis."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    target_level: Literal["AA", "AAA"] = Field(default="AA")
    min_normal_contrast_ratio: float = Field(..., ge=3.0, le=21.0)
    approved_contrast_pairs: list[ContrastPair] = Field(default_factory=list, max_length=20)
    safe_palette_candidates: list[HexColor] = Field(default_factory=list, max_length=12)
    required_landmarks: list[str] = Field(default_factory=lambda: ["header", "main"])
    require_focus_visible: bool = Field(default=True)
    accessibility_score_measured: int = Field(..., ge=0, le=100)


class IRAcceptedRecommendation(BaseModel):
    """Server-generated design recommendation explicitly accepted by user selection."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    title: str = Field(..., min_length=1, max_length=160)
    category: str = Field(..., min_length=1, max_length=64)
    suggested_improvement: str = Field(..., min_length=1, max_length=600)
    relevant_region_id: str | None = Field(default=None, max_length=64)
    evidence_ids: list[str] = Field(default_factory=list, max_length=8)
    provenance: SynthesisProvenance


class IRComponentNode(BaseModel):
    """Flat, bounded component node referencing parent_id, tokens, and verified regions."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    node_id: str = Field(..., min_length=1, max_length=32)
    parent_id: str | None = Field(default=None, max_length=32)
    role: str = Field(..., min_length=1, max_length=64)
    semantic_tag: str = Field(..., min_length=1, max_length=32)
    label: str = Field(..., min_length=1, max_length=160)
    depth_layer: int = Field(..., ge=0, le=10)
    matched_region_id: str | None = Field(default=None, max_length=64)
    bbox: BoundingBox | None = Field(default=None)
    token_refs: list[str] = Field(default_factory=list, max_length=8)
    evidence_ids: list[str] = Field(default_factory=list, max_length=8)
    assumption_ids: list[str] = Field(default_factory=list, max_length=8)
    confidence_band: Literal["high", "medium", "low"]
    is_uncertain: bool = Field(default=True)
    provenance: SynthesisProvenance


class DesignSpecIR(BaseModel):
    """Versioned, framework-neutral design specification built only from server analysis."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    ir_version: Literal["3.3.0"] = Field(default="3.3.0")
    image_format: str = Field(..., min_length=1, max_length=16)
    canvas_width: int = Field(..., gt=0)
    canvas_height: int = Field(..., gt=0)
    color_tokens: list[IRColorToken] = Field(default_factory=list, max_length=16)
    typography_assumptions: list[str] = Field(default_factory=list, max_length=8)
    spacing_scale: list[str] = Field(default_factory=list, max_length=12)
    responsive_assumptions: list[str] = Field(default_factory=list, max_length=8)
    layout_regions: list[LayoutRegion] = Field(default_factory=list, max_length=32)
    component_nodes: list[IRComponentNode] = Field(default_factory=list, max_length=32)
    accessibility_constraints: IRAccessibilityConstraints
    accepted_recommendations: list[IRAcceptedRecommendation] = Field(default_factory=list, max_length=12)
    evidence_references: list[EvidenceReference] = Field(default_factory=list, max_length=64)
    assumptions: list[IRDesignAssumption] = Field(default_factory=list, max_length=20)
    uncertain_findings: list[str] = Field(default_factory=list, max_length=32)
    rejected_user_selectors: list[str] = Field(default_factory=list, max_length=12)
    custom_instructions_applied: str | None = Field(default=None, max_length=500)
    provenance: SynthesisProvenance
