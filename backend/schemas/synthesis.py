"""AI code synthesis and design-token specification schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.schemas.analysis import (
    ColorNode,
    ContrastPair,
    DetectedComponent,
    LayoutRegion,
)
from backend.schemas.base import ExecutionMode, HexColor, ProvenanceTag, SynthesisProvenance
from backend.schemas.design_spec import DesignSpecIR, IRDesignAssumption
from backend.schemas.recommendations import DesignRecommendation, EvidenceReference


class DesignTokens(BaseModel):
    """Structured design tokens aligned with extracted palette colors."""

    model_config = ConfigDict(str_strip_whitespace=True)

    colors: dict[str, HexColor] = Field(default_factory=dict)
    spacing_scale: list[str] = Field(default_factory=list)
    typography_notes: list[str] = Field(default_factory=list)


class CodeSynthesisSpec(BaseModel):
    """Validated non-executed UI code artifacts and component specifications."""

    model_config = ConfigDict(str_strip_whitespace=True)

    html_tailwind_code: str = Field(..., description="Responsive HTML5 + Tailwind CSS markup.")
    react_tsx_code: str | None = Field(default=None, description="Optional React + TypeScript JSX component.")
    typescript_interfaces: str | None = Field(default=None, description="Optional TypeScript prop interfaces.")
    tailwind_suggestions: list[str] = Field(default_factory=list)
    design_tokens: DesignTokens = Field(default_factory=DesignTokens)
    component_specs: list[DetectedComponent] = Field(default_factory=list)
    execution_mode: ExecutionMode
    model_used: str = Field(..., min_length=1)
    provenance: ProvenanceTag


SynthesisFramework = Literal["html", "react"]
SynthesisStylingSystem = Literal["tailwind"]
SynthesisGenerationMode = Literal["full_bundle", "component_library"]
SynthesisBreakpoint = Literal["mobile", "tablet", "desktop"]


class SynthesisTarget(BaseModel):
    """Target frontend framework and styling adapter configuration."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    framework: SynthesisFramework = Field(default="react")
    styling_system: SynthesisStylingSystem = Field(default="tailwind")
    typescript: bool = Field(default=True)


class SynthesisRequestOptions(BaseModel):
    """Validated user synthesis options extracted from multipart form parameters."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    target: SynthesisTarget = Field(default_factory=SynthesisTarget)
    accessibility_target: Literal["AA", "AAA"] = Field(default="AA")
    responsive_breakpoints: list[SynthesisBreakpoint] = Field(
        default_factory=lambda: ["mobile", "tablet", "desktop"],
        min_length=1,
        max_length=3,
    )
    component_prefix: str = Field(default="Aether", pattern=r"^[A-Z][A-Za-z0-9]{1,23}$")
    custom_instructions: str | None = Field(default=None, max_length=500)
    accepted_recommendation_titles: list[str] = Field(default_factory=list, max_length=12)
    generation_mode: SynthesisGenerationMode = Field(default="full_bundle")
    include_legacy_spec: bool = Field(default=False)
    text_size: Literal["normal", "large"] = Field(default="normal")
    include_layout_regions: bool = Field(default=True)
    analysis_focus: str | None = Field(default=None, max_length=200)
    media_resolution: Literal["low", "medium", "high"] | None = Field(default=None)

    @model_validator(mode="after")
    def _validate_target_compatibility(self) -> SynthesisRequestOptions:
        if self.target.framework == "html" and self.target.typescript:
            object.__setattr__(
                self,
                "target",
                self.target.model_copy(update={"typescript": False}),
            )
        return self


class GeminiGeneratedFileDraft(BaseModel):
    """Strict generated file DTO enforced on Gemini structured code synthesis output."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    path: str = Field(..., min_length=1, max_length=128)
    file_type: Literal["html", "tsx", "ts", "css"]
    source_code: str = Field(..., min_length=1, max_length=65536)
    ir_node_ids: list[str] = Field(default_factory=list, max_length=16)
    assumption_ids: list[str] = Field(default_factory=list, max_length=12)


class GeminiTraceabilityDraft(BaseModel):
    """Strict traceability link returned by Gemini referencing IR nodes and assumptions."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_path: str = Field(..., min_length=1, max_length=128)
    ir_node_ids: list[str] = Field(default_factory=list, max_length=16)
    evidence_ids: list[str] = Field(default_factory=list, max_length=16)
    assumption_ids: list[str] = Field(default_factory=list, max_length=12)


class GeminiCodeSynthesisPayload(BaseModel):
    """Strict JSON schema expected from Gemini code synthesis (zero forged measurements)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    files: list[GeminiGeneratedFileDraft] = Field(..., min_length=1, max_length=16)
    traceability_links: list[GeminiTraceabilityDraft] = Field(default_factory=list, max_length=32)
    applied_recommendations: list[str] = Field(default_factory=list, max_length=12)
    additional_assumptions: list[str] = Field(default_factory=list, max_length=10)
    implementation_notes: list[str] = Field(default_factory=list, max_length=10)


class CodeValidationFinding(BaseModel):
    """Single deterministic finding reported by the static zero-execution validator."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    rule_id: str = Field(..., min_length=1, max_length=64)
    category: Literal[
        "path_safety",
        "bundle_limit",
        "html_security",
        "js_ts_screening",
        "import_allowlist",
        "secret_scan",
        "network_reference",
        "accessibility",
        "responsive_heuristic",
    ]
    severity: Literal["error", "warning"]
    path: str = Field(..., min_length=1, max_length=128)
    line_hint: int | None = Field(default=None, ge=1)
    message: str = Field(..., min_length=1, max_length=300)


class GeneratedCodeFile(BaseModel):
    """Validated inert source file artifact returned to callers."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    path: str = Field(..., min_length=1, max_length=128)
    file_type: Literal["html", "tsx", "ts", "css"]
    source_code: str = Field(..., min_length=1)
    byte_size: int = Field(..., gt=0)
    provenance: SynthesisProvenance
    ir_node_ids: list[str] = Field(default_factory=list)
    assumption_ids: list[str] = Field(default_factory=list)
    validation_status: Literal["passed", "warnings", "failed"]
    findings: list[CodeValidationFinding] = Field(default_factory=list)


class CodeValidationReport(BaseModel):
    """Complete deterministic validation report explicitly disclosing unexecuted checks."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    passed: bool
    checks_executed: list[str] = Field(default_factory=list)
    blocking_errors: list[CodeValidationFinding] = Field(default_factory=list)
    warnings: list[CodeValidationFinding] = Field(default_factory=list)
    disallowed_imports: list[str] = Field(default_factory=list)
    unsafe_patterns: list[str] = Field(default_factory=list)
    external_urls: list[str] = Field(default_factory=list)
    secret_findings: list[str] = Field(default_factory=list)
    accessibility_findings: list[str] = Field(default_factory=list)
    responsive_heuristics: list[str] = Field(default_factory=list)
    total_files: int = Field(..., ge=0)
    total_bytes: int = Field(..., ge=0)
    tsc_verified: Literal[False] = Field(default=False)
    runtime_executed: Literal[False] = Field(default=False)
    execution_performed: Literal[False] = Field(default=False)


class QualityCheckScore(BaseModel):
    """Individual deterministic or heuristic quality metric with explicit objectivity flag."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    metric_id: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=128)
    score: float = Field(..., ge=0.0, le=100.0)
    is_objective_measurement: bool
    basis: str = Field(..., min_length=1, max_length=256)
    rationale: str = Field(..., min_length=1, max_length=300)


class SynthesisQualityReport(BaseModel):
    """Quality scoring strictly separating deterministic checks from heuristic indicators."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    deterministic_checks_passed: int = Field(..., ge=0)
    deterministic_checks_total: int = Field(..., ge=0)
    ir_token_adherence_pct: float = Field(..., ge=0.0, le=100.0)
    evidence_traceability_coverage_pct: float = Field(..., ge=0.0, le=100.0)
    deterministic_checks: list[QualityCheckScore] = Field(default_factory=list)
    heuristic_indicators: list[QualityCheckScore] = Field(default_factory=list)
    unverified_claims: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class CodeTraceabilityEntry(BaseModel):
    """Verified traceability record linking a generated file to IR nodes and CV/AI evidence."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    file_path: str = Field(..., min_length=1, max_length=128)
    ir_node_ids: list[str] = Field(default_factory=list)
    evidence_references: list[EvidenceReference] = Field(default_factory=list)
    assumption_ids: list[str] = Field(default_factory=list)
    unverified_references: list[str] = Field(default_factory=list)
    provenance: SynthesisProvenance


class ServerAnalysisSummary(BaseModel):
    """Compact summary of authoritative server-executed Phase 2/3.2 visual analysis."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    dominant_colors: list[ColorNode]
    contrast_pairs: list[ContrastPair]
    accessibility_score: int = Field(..., ge=0, le=100)
    auto_fixed_palette: list[HexColor]
    layout_regions: list[LayoutRegion]
    recommendations: list[DesignRecommendation]
    uncertain_findings: list[str] = Field(default_factory=list)
    visual_ai_called: bool
    visual_model_used: str = Field(..., min_length=1)


class SynthesisExecutionMetadata(BaseModel):
    """Execution telemetry, privacy flags, and prompt/model provenance metadata."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    execution_mode: ExecutionMode
    provider_name: str = Field(..., min_length=1)
    model_used: str = Field(..., min_length=1)
    model_verified: bool = Field(default=False)
    prompt_version: str = Field(..., min_length=1)
    ai_called: bool
    deterministic_time_ms: int = Field(..., ge=0)
    visual_ai_time_ms: int = Field(..., ge=0)
    synthesis_time_ms: int = Field(..., ge=0)
    total_processing_time_ms: int = Field(..., ge=0)
    external_transmission_occurred: bool
    persisted: Literal[False] = Field(default=False)


class CodeSynthesisResponse(BaseModel):
    """Top-level Phase 3.3 response returned by POST /api/v1/synthesize."""

    model_config = ConfigDict(str_strip_whitespace=True)

    request_options: SynthesisRequestOptions
    analysis_summary: ServerAnalysisSummary
    design_spec_ir: DesignSpecIR
    files: list[GeneratedCodeFile]
    validation: CodeValidationReport
    quality: SynthesisQualityReport
    traceability: list[CodeTraceabilityEntry]
    assumptions: list[IRDesignAssumption]
    legacy_spec: CodeSynthesisSpec | None = Field(default=None)
    limitations: list[str] = Field(default_factory=list)
    provider_metadata: SynthesisExecutionMetadata
    provenance_map: dict[str, SynthesisProvenance]
