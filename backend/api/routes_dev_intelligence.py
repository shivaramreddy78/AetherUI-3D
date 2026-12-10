"""Phase 5 API routes for AI project understanding, planning, changesets, validation, and diagnosis."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.ai.provider import AIProvider
from backend.ai.runtime_config import AIRuntimeManager
from backend.auth.dependencies import get_current_user, require_csrf, require_owned_project
from backend.api.deps import (
    enforce_synthesis_rate_limit,
    enforce_workspace_rate_limit,
    get_ai_provider,
    get_ai_runtime_manager,
    get_dev_operation_guard,
    get_settings,
    get_workspace_manager,
)
from backend.core.config import Settings
from backend.dev_intelligence.dev_service import (
    analyze_project_workflow,
    apply_development_plan_workflow,
    create_development_plan_workflow,
    diagnose_project_error_workflow,
    explain_workspace_code_workflow,
    list_project_plans_workflow,
    reject_development_plan_workflow,
    rollback_development_plan_workflow,
    validate_project_workflow,
)
from backend.dev_intelligence.orchestrator import DevOperationGuard
from backend.schemas.dev_intelligence import (
    CodeExplainRequest,
    CodeExplainResponse,
    DevelopmentPlanResponse,
    DiagnosisRequest,
    ErrorDiagnosisResponse,
    PlanApprovalRequest,
    PlanCreateRequest,
    PlanListResponse,
    PlanRejectionRequest,
    ProjectAnalysisResponse,
    ProjectAnalyzeRequest,
    ProjectValidationResponse,
    RollbackRequest,
)
from backend.workspace.storage import WorkspaceManager

router = APIRouter(
    prefix="/workspaces/{project_id}/dev",
    tags=["dev-intelligence"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_csrf),
        Depends(require_owned_project),
    ],
)


@router.post(
    "/analyze",
    response_model=ProjectAnalysisResponse,
    dependencies=[Depends(enforce_workspace_rate_limit)],
)
async def analyze_workspace_project_endpoint(
    project_id: str,
    payload: ProjectAnalyzeRequest | None = None,
    manager: WorkspaceManager = Depends(get_workspace_manager),
    settings: Settings = Depends(get_settings),
    provider: AIProvider = Depends(get_ai_provider),
    operation_guard: DevOperationGuard = Depends(get_dev_operation_guard),
    runtime_manager: AIRuntimeManager = Depends(get_ai_runtime_manager),
) -> ProjectAnalysisResponse:
    """Analyze workspace project structure, dependencies, cycles, and AI summary."""
    return await analyze_project_workflow(
        manager=manager,
        project_id=project_id,
        request=payload or ProjectAnalyzeRequest(),
        settings=settings,
        provider=provider,
        operation_guard=operation_guard,
        runtime_manager=runtime_manager,
    )


@router.post(
    "/plan",
    status_code=201,
    response_model=DevelopmentPlanResponse,
    dependencies=[Depends(enforce_synthesis_rate_limit)],
)
async def create_dev_plan_endpoint(
    project_id: str,
    payload: PlanCreateRequest,
    manager: WorkspaceManager = Depends(get_workspace_manager),
    settings: Settings = Depends(get_settings),
    provider: AIProvider = Depends(get_ai_provider),
    operation_guard: DevOperationGuard = Depends(get_dev_operation_guard),
    runtime_manager: AIRuntimeManager = Depends(get_ai_runtime_manager),
) -> DevelopmentPlanResponse:
    """Generate and statically validate a reviewable multi-file AI change plan."""
    return await create_development_plan_workflow(
        manager=manager,
        project_id=project_id,
        request=payload,
        settings=settings,
        provider=provider,
        operation_guard=operation_guard,
        runtime_manager=runtime_manager,
    )


@router.get(
    "/plans",
    response_model=PlanListResponse,
    dependencies=[Depends(enforce_workspace_rate_limit)],
)
def list_dev_plans_endpoint(
    project_id: str,
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> PlanListResponse:
    """List recorded implementation change plans and rollback availability for a project."""
    return list_project_plans_workflow(manager=manager, project_id=project_id)


@router.post(
    "/plans/{plan_id}/apply",
    response_model=DevelopmentPlanResponse,
    dependencies=[Depends(enforce_workspace_rate_limit)],
)
def apply_dev_plan_endpoint(
    project_id: str,
    plan_id: str,
    payload: PlanApprovalRequest,
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> DevelopmentPlanResponse:
    """Apply explicitly approved, conflict-checked multi-file changes transactionally."""
    return apply_development_plan_workflow(
        manager=manager,
        project_id=project_id,
        plan_id=plan_id,
        approval=payload,
    )


@router.post(
    "/plans/{plan_id}/reject",
    response_model=DevelopmentPlanResponse,
    dependencies=[Depends(enforce_workspace_rate_limit)],
)
def reject_dev_plan_endpoint(
    project_id: str,
    plan_id: str,
    payload: PlanRejectionRequest | None = None,
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> DevelopmentPlanResponse:
    """Explicitly reject a pending or failed AI development plan without editing files."""
    return reject_development_plan_workflow(
        manager=manager,
        project_id=project_id,
        plan_id=plan_id,
        request=payload or PlanRejectionRequest(),
    )


@router.post(
    "/plans/{plan_id}/rollback",
    response_model=DevelopmentPlanResponse,
    dependencies=[Depends(enforce_workspace_rate_limit)],
)
def rollback_dev_plan_endpoint(
    project_id: str,
    plan_id: str,
    payload: RollbackRequest,
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> DevelopmentPlanResponse:
    """Safely roll back an applied plan after checking for newer conflicting edits."""
    return rollback_development_plan_workflow(
        manager=manager,
        project_id=project_id,
        plan_id=plan_id,
        request=payload,
    )


@router.post(
    "/validate",
    response_model=ProjectValidationResponse,
    dependencies=[Depends(enforce_workspace_rate_limit)],
)
def validate_dev_project_endpoint(
    project_id: str,
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> ProjectValidationResponse:
    """Discover project types/commands and run safe zero-execution static checks."""
    return validate_project_workflow(manager=manager, project_id=project_id)


@router.post(
    "/diagnose",
    response_model=ErrorDiagnosisResponse,
    dependencies=[Depends(enforce_workspace_rate_limit)],
)
async def diagnose_dev_error_endpoint(
    project_id: str,
    payload: DiagnosisRequest,
    manager: WorkspaceManager = Depends(get_workspace_manager),
    settings: Settings = Depends(get_settings),
    provider: AIProvider = Depends(get_ai_provider),
    operation_guard: DevOperationGuard = Depends(get_dev_operation_guard),
    runtime_manager: AIRuntimeManager = Depends(get_ai_runtime_manager),
) -> ErrorDiagnosisResponse:
    """Diagnose validation/build errors separating confirmed facts from AI hypotheses."""
    return await diagnose_project_error_workflow(
        manager=manager,
        project_id=project_id,
        request=payload,
        settings=settings,
        provider=provider,
        operation_guard=operation_guard,
        runtime_manager=runtime_manager,
    )


@router.post(
    "/explain",
    response_model=CodeExplainResponse,
    dependencies=[Depends(enforce_workspace_rate_limit)],
)
async def explain_workspace_code_endpoint(
    project_id: str,
    payload: CodeExplainRequest,
    manager: WorkspaceManager = Depends(get_workspace_manager),
    settings: Settings = Depends(get_settings),
    provider: AIProvider = Depends(get_ai_provider),
    operation_guard: DevOperationGuard = Depends(get_dev_operation_guard),
    runtime_manager: AIRuntimeManager = Depends(get_ai_runtime_manager),
) -> CodeExplainResponse:
    """Explain a workspace file, selected code snippet, and dependency graph safely."""
    return await explain_workspace_code_workflow(
        manager=manager,
        project_id=project_id,
        request=payload,
        settings=settings,
        provider=provider,
        operation_guard=operation_guard,
        runtime_manager=runtime_manager,
    )
