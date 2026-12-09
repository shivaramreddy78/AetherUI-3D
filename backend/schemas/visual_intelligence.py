"""Phase 3.2 structured Gemini visual intelligence schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.schemas.analysis import BoundingBox, ColorNode, ContrastPair, LayoutRegion
from backend.schemas.base import ExecutionMode, HexColor, IntelligenceProvenance
from backend.schemas.recommendations import (
    DesignRecommendation,
    EvidenceReference,
    RecommendationCategory,
    RecommendationPriority,
)


class ConfidenceMetadata(BaseModel):
    """Transparent confidence representation explaining how certainty was assigned."""

    model_config = ConfigDict(str_strip_whitespace=True)

    score: float = Field(..., ge=0.0, le=1.0)
    band: Literal["high", "medium", "low"]
    basis: str = Field(
        ...,
        min_length=1,
        description="Methodological reason for the confidence assignment.",
    )
    is_uncertain: bool = Field(default=False)

    @model_validator(mode="after")
    def _validate_band_consistency(self) -> ConfidenceMetadata:
        if self.is_uncertain and self.band == "high":
            raise ValueError("Uncertain findings cannot carry 'high' confidence.")
        return self


class VisualObservation(BaseModel):
    """Single provenance-tagged visual or measured design observation."""

    model_config = ConfigDict(str_strip_whitespace=True)

    category: Literal[
        "composition",
        "hierarchy",
        "typography",
        "color",
        "spacing",
        "density",
        "consistency",
        "accessibility",
        "usability",
        "responsive",
    ]
    observation: str = Field(..., min_length=1)
    observation_type: Literal["measured", "visually_observed", "inferred"]
    provenance: IntelligenceProvenance
    confidence: ConfidenceMetadata
    evidence_references: list[EvidenceReference] = Field(default_factory=list)
    uncertainty_note: str | None = Field(default=None)


class ComponentObservation(BaseModel):
    """Visual component pattern observation optionally anchored to an OpenCV region."""

    model_config = ConfigDict(str_strip_whitespace=True)

    component_type: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=256)
    depth_layer: int = Field(..., ge=0)
    bbox: BoundingBox | None = Field(default=None)
    matched_region_id: str | None = Field(default=None)
    visual_role_notes: str = Field(..., min_length=1)
    provenance: IntelligenceProvenance
    confidence: ConfidenceMetadata
    uncertainty_note: str | None = Field(default=None)


class LayoutInterpretation(BaseModel):
    """Structured multimodal layout, typography, spacing, and visual density analysis."""

    model_config = ConfigDict(str_strip_whitespace=True)

    composition_summary: str = Field(..., min_length=1)
    visual_hierarchy: str = Field(..., min_length=1)
    layout_organization: str = Field(..., min_length=1)
    major_regions_summary: list[str] = Field(default_factory=list)
    typography_characteristics: str = Field(..., min_length=1)
    color_relationships: str = Field(..., min_length=1)
    spacing_and_alignment: str = Field(..., min_length=1)
    visual_density: Literal["low", "balanced", "high", "uncertain"]
    design_consistency: str = Field(..., min_length=1)
    usability_considerations: list[str] = Field(default_factory=list)
    responsive_considerations: list[str] = Field(default_factory=list)
    uncertain_interpretations: list[str] = Field(default_factory=list)
    provenance: IntelligenceProvenance


class AnalysisMetadata(BaseModel):
    """Image telemetry, stage timings, and privacy transmission disclosures."""

    model_config = ConfigDict(frozen=True)

    image_format: str = Field(..., min_length=1)
    original_width: int = Field(..., gt=0)
    original_height: int = Field(..., gt=0)
    processed_width: int = Field(..., gt=0)
    processed_height: int = Field(..., gt=0)
    sampled_pixel_count: int = Field(..., gt=0)
    total_processing_time_ms: int = Field(..., ge=0)
    deterministic_time_ms: int = Field(..., ge=0)
    ai_time_ms: int = Field(..., ge=0)
    external_transmission_occurred: bool = Field(
        ...,
        description="True when normalized PNG bytes were sent to an external AI provider.",
    )


class ProviderExecutionMetadata(BaseModel):
    """Execution mode, provider identity, and verification state metadata."""

    model_config = ConfigDict(frozen=True)

    execution_mode: ExecutionMode
    provider_name: str = Field(..., min_length=1)
    model_used: str = Field(..., min_length=1)
    model_verified: bool = Field(
        ...,
        description="True only when model availability has been verified via an authorized API check.",
    )
    prompt_version: str = Field(..., min_length=1)
    ai_called: bool


# --- Strict Gemini JSON Response Schema DTOs (extra='forbid', no Phase 2 metrics) ---


class GeminiComponentDraft(BaseModel):
    """Strict component observation shape expected from Gemini structured JSON."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    component_type: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=256)
    depth_layer: int = Field(..., ge=0, le=10)
    matched_region_id: str | None = Field(default=None, max_length=64)
    visual_role_notes: str = Field(..., min_length=1, max_length=500)
    confidence_band: Literal["high", "medium", "low"]
    uncertainty_note: str | None = Field(default=None, max_length=300)


class GeminiObservationDraft(BaseModel):
    """Strict visual observation shape expected from Gemini structured JSON."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    category: Literal[
        "composition",
        "hierarchy",
        "typography",
        "color",
        "spacing",
        "density",
        "consistency",
        "accessibility",
        "usability",
        "responsive",
    ]
    observation: str = Field(..., min_length=1, max_length=600)
    observation_type: Literal["visually_observed", "inferred"]
    confidence_band: Literal["high", "medium", "low"]
    cited_hex_colors: list[str] = Field(default_factory=list, max_length=6)
    cited_region_ids: list[str] = Field(default_factory=list, max_length=10)
    uncertainty_note: str | None = Field(default=None, max_length=300)


class GeminiRecommendationDraft(BaseModel):
    """Strict recommendation shape expected from Gemini structured JSON."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(..., min_length=1, max_length=160)
    category: RecommendationCategory
    problem: str = Field(..., min_length=1, max_length=400)
    explanation: str = Field(..., min_length=1, max_length=600)
    suggested_improvement: str = Field(..., min_length=1, max_length=600)
    priority: RecommendationPriority
    confidence_band: Literal["high", "medium", "low"]
    supporting_evidence: list[str] = Field(..., min_length=1, max_length=6)
    cited_hex_colors: list[str] = Field(default_factory=list, max_length=6)
    relevant_region_id: str | None = Field(default=None, max_length=64)
    is_subjective_preference: bool = Field(default=False)


class GeminiVisualIntelligencePayload(BaseModel):
    """Strict JSON schema enforced on live Gemini multimodal responses."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    composition_summary: str = Field(..., min_length=1, max_length=1000)
    visual_hierarchy: str = Field(..., min_length=1, max_length=1000)
    layout_organization: str = Field(..., min_length=1, max_length=1000)
    major_regions_summary: list[str] = Field(default_factory=list, max_length=12)
    typography_characteristics: str = Field(..., min_length=1, max_length=800)
    color_relationships: str = Field(..., min_length=1, max_length=800)
    spacing_and_alignment: str = Field(..., min_length=1, max_length=800)
    visual_density: Literal["low", "balanced", "high", "uncertain"]
    design_consistency: str = Field(..., min_length=1, max_length=800)
    usability_considerations: list[str] = Field(default_factory=list, max_length=10)
    responsive_considerations: list[str] = Field(default_factory=list, max_length=8)
    component_observations: list[GeminiComponentDraft] = Field(default_factory=list, max_length=20)
    visual_observations: list[GeminiObservationDraft] = Field(default_factory=list, max_length=20)
    recommendations: list[GeminiRecommendationDraft] = Field(default_factory=list, max_length=12)
    uncertain_inferences: list[str] = Field(default_factory=list, max_length=12)


class VisualAnalysisResponse(BaseModel):
    """Complete Phase 3.2 visual intelligence response separating measured facts from AI output."""

    model_config = ConfigDict(str_strip_whitespace=True)

    dominant_colors: list[ColorNode]
    contrast_pairs: list[ContrastPair]
    accessibility_score: int = Field(..., ge=0, le=100)
    accessibility_score_methodology: str = Field(..., min_length=1)
    accessibility_limitations: str = Field(..., min_length=1)
    auto_fixed_palette: list[HexColor]
    layout_regions: list[LayoutRegion]
    layout_limitations: str = Field(..., min_length=1)
    layout_interpretation: LayoutInterpretation
    component_observations: list[ComponentObservation]
    visual_observations: list[VisualObservation]
    recommendations: list[DesignRecommendation]
    uncertain_findings: list[str]
    analysis_metadata: AnalysisMetadata
    provider_metadata: ProviderExecutionMetadata
    provenance_map: dict[str, IntelligenceProvenance]
