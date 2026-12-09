"""Structured design recommendation schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.schemas.base import ExecutionMode, IntelligenceProvenance, ProvenanceTag

RecommendationCategory = Literal[
    "color",
    "color_harmony",
    "contrast",
    "visual_hierarchy",
    "typography_hierarchy",
    "layout",
    "layout_organization",
    "spacing_consistency",
    "visual_balance",
    "consistency",
    "component_consistency",
    "readability",
    "responsive",
    "accessibility",
    "usability",
]

RecommendationPriority = Literal["critical", "high", "medium", "low"]


class EvidenceReference(BaseModel):
    """Explicit link between a finding/recommendation and measured or visual evidence."""

    model_config = ConfigDict(str_strip_whitespace=True)

    source_type: Literal[
        "color_node",
        "contrast_pair",
        "accessibility_score",
        "layout_region",
        "visual_observation",
    ]
    reference_id: str = Field(..., min_length=1, max_length=128)
    detail: str = Field(..., min_length=1, max_length=512)
    verified: bool = Field(
        default=True,
        description="True when verified against deterministic Phase 2/3 measurements.",
    )


class DesignRecommendation(BaseModel):
    """Evidence-backed design or accessibility improvement recommendation."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(default="", max_length=160, description="Concise recommendation headline.")
    category: RecommendationCategory
    problem: str = Field(..., min_length=1, description="Observed design or contrast issue.")
    explanation: str = Field(..., min_length=1, description="Why the observation matters.")
    suggested_improvement: str = Field(..., min_length=1, description="Actionable remediation step.")
    priority: RecommendationPriority
    confidence: float = Field(..., ge=0.0, le=1.0)
    supporting_evidence: list[str] = Field(
        ...,
        min_length=1,
        description="Measured CV/WCAG values or explicit visual cues supporting this item.",
    )
    evidence_references: list[EvidenceReference] = Field(default_factory=list)
    relevant_region_id: str | None = Field(
        default=None,
        description="Optional LayoutRegion identifier when tied to a specific geometric area.",
    )
    is_subjective_preference: bool = Field(
        default=False,
        description="True when the suggestion reflects stylistic preference rather than an objective issue.",
    )
    provenance: ProvenanceTag | IntelligenceProvenance

    @model_validator(mode="after")
    def _ensure_title(self) -> DesignRecommendation:
        if not self.title:
            self.title = self.problem[:120]
        return self


class RecommendationsResponse(BaseModel):
    """Collection of structured design recommendations with execution metadata."""

    model_config = ConfigDict(str_strip_whitespace=True)

    execution_mode: ExecutionMode
    model_used: str = Field(..., min_length=1)
    recommendations: list[DesignRecommendation] = Field(default_factory=list)
