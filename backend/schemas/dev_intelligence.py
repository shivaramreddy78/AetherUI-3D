"""Pydantic v2 request and response schemas for Phase 5 AI development intelligence."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.schemas.base import ExecutionMode
from backend.schemas.design_spec import IRDesignAssumption
from backend.schemas.synthesis import CodeValidationFinding

DevAnalysisConfidence = Literal["parsed", "lexical", "unsupported"]
DevDiagnosticSource = Literal["static_analyzer", "ai_hypothesis"]
DevPlanStatus = Literal[
    "pending_review",
    "validation_failed",
    "applied",
    "rolled_back",
    "rejected",
]
DevChangeAction = Literal["create", "modify", "delete"]
TaskClassification = Literal[
    "architecture_understanding",
    "ui_styling_and_layout",
    "accessibility_remediation",
    "feature_implementation",
    "bug_fix_and_diagnostics",
    "refactoring_and_cleanup",
    "configuration_and_dependencies",
]
CompletenessStatus = Literal["complete", "ambiguous", "incomplete"]


class OrchestrationTelemetry(BaseModel):
    """Transparent Phase 6 task-routing and context-budget telemetry."""

    model_config = ConfigDict(frozen=True)

    task_classification: TaskClassification
    routing_reason: str
    selected_context_paths: list[str] = Field(default_factory=list)
    dropped_context_paths: list[str] = Field(default_factory=list)
    estimated_input_tokens: int = Field(default=0, ge=0)
    token_budget: int = Field(default=8000, ge=1)
    budget_truncated: bool = Field(default=False)
    completeness_status: CompletenessStatus = "complete"
    clarification_warnings: list[str] = Field(default_factory=list)


class DevExecutionMetadata(BaseModel):
    """Execution telemetry and privacy flags for Phase 5/6 AI development calls."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    execution_mode: ExecutionMode
    provider_name: str = Field(..., min_length=1)
    model_used: str = Field(..., min_length=1)
    model_verified: bool = Field(default=False)
    ai_called: bool
    external_transmission_occurred: bool
    processing_time_ms: int = Field(..., ge=0)
    persisted: bool = Field(default=False)
    retry_count: int = Field(default=0, ge=0)
    input_tokens_estimated: int = Field(default=0, ge=0)
    input_tokens_actual: int | None = None
    output_tokens_actual: int | None = None
    finish_reason: str | None = None
    model_warning: str | None = None


class ContextCollectionStats(BaseModel):
    """Bounded workspace scanning statistics with secret-exclusion counts."""

    model_config = ConfigDict(frozen=True)

    files_total: int = Field(..., ge=0)
    files_included: int = Field(..., ge=0)
    files_excluded_sensitive: int = Field(..., ge=0)
    files_skipped_limit_or_binary: int = Field(..., ge=0)
    context_bytes_used: int = Field(..., ge=0)
    max_context_bytes: int = Field(..., ge=1)
    truncated: bool = Field(default=False)


class ProjectAnalyzeRequest(BaseModel):
    """Optional request parameters for AI-assisted workspace understanding."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    focus: str | None = Field(default=None, max_length=240)
    include_ai_summary: bool = Field(default=True)
    model_override: str | None = Field(default=None, max_length=64)
    thinking_level: Literal["low", "medium", "high"] | None = None
    token_budget: int | None = Field(default=None, ge=512, le=32000)


class ProjectFileInsight(BaseModel):
    """Structured static insight extracted for a single permitted workspace file."""

    model_config = ConfigDict(frozen=True)

    path: str
    language: str | None = None
    byte_size: int = Field(..., ge=0)
    line_count: int = Field(..., ge=0)
    role: Literal[
        "entry_point",
        "stylesheet",
        "module",
        "config",
        "documentation",
        "asset",
        "unknown",
    ]
    imports: list[str] = Field(default_factory=list)
    exports: list[str] = Field(default_factory=list)
    symbols: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)
    analysis_confidence: DevAnalysisConfidence


class DependencyEdge(BaseModel):
    """Directed file/module/stylesheet dependency relationship."""

    model_config = ConfigDict(frozen=True)

    source_path: str
    target: str
    resolved_path: str | None = None
    edge_kind: Literal["relative", "external", "unresolved", "stylesheet", "asset"]
    is_cycle_member: bool = Field(default=False)


class CodebaseDiagnostic(BaseModel):
    """Codebase-level structural, dependency, configuration, or debt diagnostic."""

    model_config = ConfigDict(frozen=True)

    diagnostic_id: str
    category: Literal[
        "architecture",
        "circular_dependency",
        "config_consistency",
        "missing_dependency",
        "duplicate_or_suspicious",
        "technical_debt",
        "security_hygiene",
        "unsupported_language",
    ]
    severity: Literal["error", "warning", "info"]
    path: str | None = None
    line_hint: int | None = None
    message: str
    suggestion: str
    source: DevDiagnosticSource
    confidence: Literal["high", "medium", "low"]


class GeminiProjectAnalysisPayload(BaseModel):
    """Strict structured JSON schema requested from Gemini for project understanding."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    architecture_summary: str = Field(..., min_length=1, max_length=2000)
    key_modules: list[str] = Field(default_factory=list, max_length=16)
    recommendations: list[str] = Field(default_factory=list, max_length=12)
    potential_risks: list[str] = Field(default_factory=list, max_length=12)


class ProjectAnalysisResponse(BaseModel):
    """Complete Phase 5 project understanding and codebase intelligence report."""

    model_config = ConfigDict(frozen=True)

    project_id: str
    project_revision: int = Field(..., ge=1)
    detected_stack: list[str] = Field(default_factory=list)
    architecture_style: str
    entry_points: list[str] = Field(default_factory=list)
    file_insights: list[ProjectFileInsight] = Field(default_factory=list)
    dependency_edges: list[DependencyEdge] = Field(default_factory=list)
    circular_dependencies: list[list[str]] = Field(default_factory=list)
    missing_dependencies: list[str] = Field(default_factory=list)
    diagnostics: list[CodebaseDiagnostic] = Field(default_factory=list)
    excluded_sensitive_paths: list[str] = Field(default_factory=list)
    recommended_checks: list[str] = Field(default_factory=list)
    ai_summary: str | None = None
    ai_recommendations: list[str] = Field(default_factory=list)
    context_stats: ContextCollectionStats
    provider_metadata: DevExecutionMetadata
    orchestration_info: OrchestrationTelemetry | None = None
    execution_performed: Literal[False] = False


class PlanCreateRequest(BaseModel):
    """User development goal submitted to generate a multi-file implementation plan."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    goal: str = Field(..., min_length=3, max_length=800)
    target_paths: list[str] = Field(default_factory=list, max_length=12)
    model_override: str | None = Field(default=None, max_length=64)
    thinking_level: Literal["low", "medium", "high"] | None = None
    token_budget: int | None = Field(default=None, ge=512, le=32000)


class ImplementationPlanStep(BaseModel):
    """Single step in a structured AI implementation plan."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    step_id: str = Field(..., min_length=1, max_length=40)
    title: str = Field(..., min_length=1, max_length=160)
    description: str = Field(..., min_length=1, max_length=600)
    affected_paths: list[str] = Field(default_factory=list, max_length=12)
    rationale: str = Field(..., min_length=1, max_length=400)


class GeminiPlanFileChangeDraft(BaseModel):
    """Strict per-file change draft emitted by Gemini or Mock planning provider."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action: DevChangeAction
    path: str = Field(..., min_length=1, max_length=160)
    proposed_content: str | None = Field(default=None, max_length=65536)
    summary: str = Field(..., min_length=1, max_length=300)


class GeminiDevelopmentPlanPayload(BaseModel):
    """Strict structured JSON schema requested from Gemini for multi-file planning."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: str = Field(..., min_length=1, max_length=1200)
    steps: list[ImplementationPlanStep] = Field(default_factory=list, max_length=10)
    file_changes: list[GeminiPlanFileChangeDraft] = Field(default_factory=list, max_length=12)
    identified_dependencies: list[str] = Field(default_factory=list, max_length=12)
    assumptions: list[str] = Field(default_factory=list, max_length=10)
    risks: list[str] = Field(default_factory=list, max_length=10)


class ProposedFileChange(BaseModel):
    """Validated, reviewable file change entry inside a multi-file implementation plan."""

    model_config = ConfigDict(frozen=True)

    change_id: str
    action: DevChangeAction
    path: str
    language: str | None = None
    original_sha256: str | None = None
    proposed_content: str | None = None
    summary: str
    diff_preview: str
    added_lines: int = Field(..., ge=0)
    removed_lines: int = Field(..., ge=0)
    validation_passed: bool
    validation_findings: list[CodeValidationFinding] = Field(default_factory=list)


class PlanValidationSummary(BaseModel):
    """Aggregate static validation status across all proposed file changes."""

    model_config = ConfigDict(frozen=True)

    passed: bool
    error_count: int = Field(..., ge=0)
    warning_count: int = Field(..., ge=0)
    findings: list[CodeValidationFinding] = Field(default_factory=list)
    execution_performed: Literal[False] = False


class DevelopmentPlanResponse(BaseModel):
    """Complete reviewable/applicable/rollback-capable AI change plan."""

    model_config = ConfigDict(frozen=True)

    plan_id: str
    project_id: str
    base_revision: int = Field(..., ge=1)
    request_goal: str
    plan_status: DevPlanStatus
    summary: str
    steps: list[ImplementationPlanStep] = Field(default_factory=list)
    changes: list[ProposedFileChange] = Field(default_factory=list)
    identified_dependencies: list[str] = Field(default_factory=list)
    validation_report: PlanValidationSummary
    assumptions: list[IRDesignAssumption] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    created_at_utc: datetime
    approved_at_utc: datetime | None = None
    applied_revision: int | None = None
    can_apply: bool
    can_rollback: bool
    applied_change_ids: list[str] = Field(default_factory=list)
    rejection_reason: str | None = None
    provider_metadata: DevExecutionMetadata
    orchestration_info: OrchestrationTelemetry | None = None


class PlanListResponse(BaseModel):
    """List of recorded Phase 5 change plans for a project."""

    model_config = ConfigDict(frozen=True)

    project_id: str
    plans: list[DevelopmentPlanResponse] = Field(default_factory=list)
    total_count: int = Field(..., ge=0)


class PlanApprovalRequest(BaseModel):
    """Explicit user approval payload required before applying any proposed change."""

    model_config = ConfigDict(extra="forbid")

    approve: Literal[True] = Field(
        ...,
        description="Explicit approval must be true; unapproved changes are never applied.",
    )
    selected_change_ids: list[str] | None = Field(default=None, max_length=12)


class PlanRejectionRequest(BaseModel):
    """Explicit user rejection payload for declining a proposed multi-file change plan."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reject: Literal[True] = Field(
        default=True,
        description="Explicit rejection flag marking plan permanently declined.",
    )
    reason: str | None = Field(default=None, max_length=300)


class RollbackRequest(BaseModel):
    """Explicit user confirmation payload for safely rolling back an applied change plan."""

    model_config = ConfigDict(extra="forbid")

    confirm: bool = Field(..., description="Must be true to execute rollback.")


class StaticCheckResult(BaseModel):
    """Individual static quality, syntax, config, or execution-boundary check result."""

    model_config = ConfigDict(frozen=True)

    check_id: str
    name: str
    category: Literal[
        "syntax",
        "security",
        "config",
        "dependency",
        "accessibility",
        "execution_policy",
    ]
    status: Literal["passed", "warning", "failed", "skipped_disabled"]
    path: str | None = None
    details: str
    command_hint: str | None = None


class ProjectValidationResponse(BaseModel):
    """Zero-execution project validation report and static command discovery."""

    model_config = ConfigDict(frozen=True)

    project_id: str
    project_revision: int = Field(..., ge=1)
    overall_status: Literal["passed", "warnings", "failed"]
    detected_project_types: list[str] = Field(default_factory=list)
    discovered_commands: list[str] = Field(default_factory=list)
    execution_performed: Literal[False] = False
    execution_boundary_note: str
    checks: list[StaticCheckResult] = Field(default_factory=list)
    error_count: int = Field(..., ge=0)
    warning_count: int = Field(..., ge=0)


class DiagnosisRequest(BaseModel):
    """Error or validation failure submitted for intelligent cause diagnosis."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    error_text: str = Field(..., min_length=1, max_length=4000)
    affected_path: str | None = Field(default=None, max_length=200)
    include_ai_hypotheses: bool = Field(default=True)
    model_override: str | None = Field(default=None, max_length=64)
    thinking_level: Literal["low", "medium", "high"] | None = None
    token_budget: int | None = Field(default=None, ge=512, le=32000)


class DiagnosisCause(BaseModel):
    """Root-cause explanation explicitly distinguishing confirmed errors from hypotheses."""

    model_config = ConfigDict(frozen=True)

    title: str
    explanation: str
    affected_path: str | None = None
    line_hint: int | None = None
    classification: Literal["confirmed_static_error", "ai_hypothesis"]
    confidence: Literal["high", "medium", "low"]
    recommended_actions: list[str] = Field(default_factory=list)


class GeminiDiagnosisPayload(BaseModel):
    """Strict structured JSON schema emitted by Gemini for AI error hypotheses."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    hypotheses: list[DiagnosisCause] = Field(default_factory=list, max_length=6)
    safety_notes: list[str] = Field(default_factory=list, max_length=6)


class ErrorDiagnosisResponse(BaseModel):
    """Combined error diagnosis separating confirmed static findings from AI guesses."""

    model_config = ConfigDict(frozen=True)

    project_id: str
    redacted_error_summary: str
    confirmed_errors: list[DiagnosisCause] = Field(default_factory=list)
    ai_hypotheses: list[DiagnosisCause] = Field(default_factory=list)
    provider_metadata: DevExecutionMetadata
    orchestration_info: OrchestrationTelemetry | None = None
    safety_notes: list[str] = Field(default_factory=list)
    execution_performed: Literal[False] = False


class CodeExplainRequest(BaseModel):
    """Request to explain a workspace file, selected code range, and dependencies."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    path: str = Field(..., min_length=1, max_length=200)
    selected_code: str | None = Field(default=None, max_length=8000)
    start_line: int | None = Field(default=None, ge=1, le=20000)
    end_line: int | None = Field(default=None, ge=1, le=20000)
    question: str | None = Field(default=None, max_length=500)
    model_override: str | None = Field(default=None, max_length=64)
    thinking_level: Literal["low", "medium", "high"] | None = None
    token_budget: int | None = Field(default=None, ge=512, le=32000)


class DeterministicFileFacts(BaseModel):
    """Deterministic static structure, imports/dependents, and issues for the explained file."""

    model_config = ConfigDict(frozen=True)

    path: str
    language: str | None = None
    role: str
    byte_size: int = Field(..., ge=0)
    line_count: int = Field(..., ge=0)
    imports: list[str] = Field(default_factory=list)
    exports: list[str] = Field(default_factory=list)
    symbols: list[str] = Field(default_factory=list)
    outbound_dependencies: list[str] = Field(default_factory=list)
    unresolved_dependencies: list[str] = Field(default_factory=list)
    inbound_dependents: list[str] = Field(default_factory=list)
    static_issues: list[str] = Field(default_factory=list)
    analysis_confidence: DevAnalysisConfidence = "parsed"


class ExplanationSection(BaseModel):
    """One structured section of a code explanation."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(..., min_length=1, max_length=120)
    content: str = Field(..., min_length=1, max_length=4000)


class GeminiCodeExplanationPayload(BaseModel):
    """Strict structured JSON schema emitted by Gemini for code & dependency explanations."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: str = Field(..., min_length=1, max_length=4000)
    sections: list[ExplanationSection] = Field(default_factory=list, max_length=12)
    key_behaviors: list[str] = Field(default_factory=list, max_length=8)
    dependency_explanation: str = Field(..., min_length=1, max_length=1200)
    potential_issues: list[str] = Field(default_factory=list, max_length=8)
    suggested_improvements: list[str] = Field(default_factory=list, max_length=8)


class CodeExplainResponse(BaseModel):
    """Structured explanation separating deterministic static file facts from AI interpretation."""

    model_config = ConfigDict(frozen=True)

    project_id: str
    path: str
    selection_range: str | None = None
    deterministic_facts: DeterministicFileFacts
    ai_explanation: str
    sections: list[ExplanationSection] = Field(default_factory=list)
    key_behaviors: list[str] = Field(default_factory=list)
    dependency_explanation: str
    potential_issues: list[str] = Field(default_factory=list)
    suggested_improvements: list[str] = Field(default_factory=list)
    safety_notes: list[str] = Field(default_factory=list)
    provider_metadata: DevExecutionMetadata
    orchestration_info: OrchestrationTelemetry | None = None
    execution_performed: Literal[False] = False
