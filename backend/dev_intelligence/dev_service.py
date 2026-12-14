"""Coordinated Phase 5 & Phase 6 backend AI engineering orchestration service."""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, datetime
from pathlib import PurePosixPath

import anyio

from backend.ai.model_registry import inspect_model_compatibility
from backend.ai.provider import AIProvider, ProviderUsageTelemetry
from backend.ai.runtime_config import AIRuntimeManager
from backend.core.config import Settings
from backend.core.security import sanitize_error_message
from backend.dev_intelligence.ai_dev_provider import (
    execute_code_explanation_ai,
    execute_development_plan_ai,
    execute_error_diagnosis_ai,
    execute_project_analysis_ai,
)
from backend.dev_intelligence.changeset_manager import (
    ChangePlanStore,
    compute_diff_preview,
)
from backend.dev_intelligence.codebase_analyzer import analyze_workspace_codebase
from backend.dev_intelligence.context_collector import (
    collect_workspace_context,
    is_sensitive_path,
    redact_sensitive_content,
)
from backend.dev_intelligence.orchestrator import (
    DEFAULT_CONTEXT_TOKEN_BUDGET,
    DevOperationGuard,
    build_orchestration_telemetry,
    classify_dev_task,
    evaluate_plan_completeness,
    select_relevant_context,
)
from backend.dev_intelligence.quality_validator import (
    validate_proposed_changes,
    validate_workspace_project,
)
from backend.schemas.design_spec import IRDesignAssumption
from backend.schemas.dev_intelligence import (
    CodebaseDiagnostic,
    CodeExplainRequest,
    CodeExplainResponse,
    DeterministicFileFacts,
    DevExecutionMetadata,
    DevelopmentPlanResponse,
    DiagnosisCause,
    DiagnosisRequest,
    ErrorDiagnosisResponse,
    OrchestrationTelemetry,
    PlanApprovalRequest,
    PlanCreateRequest,
    PlanListResponse,
    PlanRejectionRequest,
    ProjectAnalysisResponse,
    ProjectAnalyzeRequest,
    ProjectValidationResponse,
    ProposedFileChange,
    RollbackRequest,
)
from backend.workspace.fs_guard import (
    LANGUAGE_BY_EXT,
    WorkspaceError,
    WorkspaceNotFoundError,
    WorkspaceSecurityError,
    normalize_relative_path,
)
from backend.workspace.storage import WorkspaceManager

_PATH_HINT_RE = re.compile(r"\b([A-Za-z0-9._/\-]+\.(?:html|css|tsx|ts|jsx|js|json|svg|py|md|txt))\b")
_LINE_HINT_RE = re.compile(r"(?:line\s+|:)(\d{1,5})\b", re.IGNORECASE)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _exec_meta(
    *,
    provider: AIProvider,
    settings: Settings,
    ai_called: bool,
    elapsed_ms: int,
    telemetry: ProviderUsageTelemetry | None = None,
    orch: OrchestrationTelemetry | None = None,
    runtime_manager: AIRuntimeManager | None = None,
) -> DevExecutionMetadata:
    is_mock = provider.execution_mode == "demo_mock" or settings.demo_mock_mode
    model_used = (
        provider.model_name
        if is_mock
        else (telemetry.model_used if telemetry is not None else settings.effective_synthesis_model)
    )
    model_verified = False
    model_warning: str | None = None
    if not is_mock:
        compat = inspect_model_compatibility(model_used)
        model_warning = compat.warning
        if runtime_manager is not None:
            cached = runtime_manager.get_cached_verification(compat.model_id)
            if cached is not None:
                model_verified = cached.verified

    return DevExecutionMetadata(
        execution_mode=provider.execution_mode,
        provider_name=provider.provider_name,
        model_used=model_used,
        model_verified=model_verified,
        ai_called=ai_called,
        external_transmission_occurred=ai_called,
        processing_time_ms=telemetry.latency_ms if telemetry is not None and ai_called else elapsed_ms,
        persisted=False,
        retry_count=telemetry.retry_count if telemetry is not None else 0,
        input_tokens_estimated=orch.estimated_input_tokens if orch is not None else 0,
        input_tokens_actual=telemetry.input_tokens_actual if telemetry is not None else None,
        output_tokens_actual=telemetry.output_tokens_actual if telemetry is not None else None,
        finish_reason=telemetry.finish_reason if telemetry is not None else None,
        model_warning=model_warning,
    )


async def analyze_project_workflow(
    *,
    manager: WorkspaceManager,
    project_id: str,
    request: ProjectAnalyzeRequest,
    settings: Settings,
    provider: AIProvider,
    operation_guard: DevOperationGuard | None = None,
    runtime_manager: AIRuntimeManager | None = None,
) -> ProjectAnalysisResponse:
    """Inspect workspace architecture, dependency graph, and optional budgeted AI insights."""
    guard_token = (
        operation_guard.try_acquire(
            project_id=project_id,
            operation="analyze",
            fingerprint=f"{request.focus or ''}:{request.include_ai_summary}:{request.model_override or ''}",
        )
        if operation_guard is not None
        else None
    )
    try:
        def _collect_and_analyze():
            b = collect_workspace_context(manager, project_id)
            return b, analyze_workspace_codebase(b)

        bundle, static_analysis = await anyio.to_thread.run_sync(_collect_and_analyze)

        ai_summary: str | None = None
        ai_recommendations: list[str] = []
        diagnostics: list[CodebaseDiagnostic] = list(static_analysis["diagnostics"])  # type: ignore[arg-type]
        ai_called = False
        telemetry: ProviderUsageTelemetry | None = None

        if request.include_ai_summary:
            ai_payload, telemetry, ai_called, orch = await execute_project_analysis_ai(
                provider=provider,
                settings=settings,
                bundle=bundle,
                static_analysis=static_analysis,
                focus=request.focus,
                model_override=request.model_override,
                thinking_level=request.thinking_level,
                runtime_thinking_overridden=(
                    runtime_manager.has_thinking_override if runtime_manager is not None else False
                ),
                token_budget=request.token_budget,
            )
            ai_summary = ai_payload.architecture_summary
            ai_recommendations = list(ai_payload.recommendations)
            for idx, risk_text in enumerate(ai_payload.potential_risks[:4], start=1):
                diagnostics.append(
                    CodebaseDiagnostic(
                        diagnostic_id=f"ai_risk_{idx:02d}",
                        category="architecture",
                        severity="info",
                        path=None,
                        message=risk_text,
                        suggestion="Validate AI observation against deterministic project files.",
                        source="ai_hypothesis",
                        confidence="medium" if ai_called else "low",
                    )
                )
        else:
            route = classify_dev_task(
                operation="analyze",
                query_text=request.focus,
                static_analysis=static_analysis,
            )
            ctx_res = select_relevant_context(
                bundle=bundle,
                static_analysis=static_analysis,
                task_route=route,
                query_text=request.focus,
                token_budget=request.token_budget or DEFAULT_CONTEXT_TOKEN_BUDGET,
            )
            orch = build_orchestration_telemetry(task_route=route, context_result=ctx_res)

        return ProjectAnalysisResponse(
            project_id=bundle.project_id,
            project_revision=bundle.project_revision,
            detected_stack=static_analysis["detected_stack"],  # type: ignore[arg-type]
            architecture_style=str(static_analysis["architecture_style"]),
            entry_points=static_analysis["entry_points"],  # type: ignore[arg-type]
            file_insights=static_analysis["file_insights"],  # type: ignore[arg-type]
            dependency_edges=static_analysis["dependency_edges"],  # type: ignore[arg-type]
            circular_dependencies=static_analysis["circular_dependencies"],  # type: ignore[arg-type]
            missing_dependencies=static_analysis["missing_dependencies"],  # type: ignore[arg-type]
            diagnostics=diagnostics,
            excluded_sensitive_paths=bundle.excluded_sensitive_paths,
            recommended_checks=static_analysis["recommended_checks"],  # type: ignore[arg-type]
            ai_summary=ai_summary,
            ai_recommendations=ai_recommendations,
            context_stats=bundle.stats,
            provider_metadata=_exec_meta(
                provider=provider,
                settings=settings,
                ai_called=ai_called,
                elapsed_ms=telemetry.latency_ms if telemetry is not None else 0,
                telemetry=telemetry,
                orch=orch,
                runtime_manager=runtime_manager,
            ),
            orchestration_info=orch,
        )
    finally:
        if operation_guard is not None:
            operation_guard.release(guard_token)


async def create_development_plan_workflow(
    *,
    manager: WorkspaceManager,
    project_id: str,
    request: PlanCreateRequest,
    settings: Settings,
    provider: AIProvider,
    operation_guard: DevOperationGuard | None = None,
    runtime_manager: AIRuntimeManager | None = None,
) -> DevelopmentPlanResponse:
    """Plan, statically validate, and store a reviewable multi-file change plan (never auto-applied)."""
    guard_token = (
        operation_guard.try_acquire(
            project_id=project_id,
            operation="plan",
            fingerprint=f"{request.goal}:{','.join(request.target_paths)}:{request.model_override or ''}",
        )
        if operation_guard is not None
        else None
    )
    try:
        def _prepare_plan_context():
            b = collect_workspace_context(manager, project_id)
            sa = analyze_workspace_codebase(b)
            tr = classify_dev_task(
                operation="plan",
                query_text=request.goal,
                target_paths=request.target_paths,
                static_analysis=sa,
            )
            return b, sa, tr

        bundle, static_analysis, task_route = await anyio.to_thread.run_sync(_prepare_plan_context)

        ai_plan, telemetry, ai_called, base_orch = await execute_development_plan_ai(
            provider=provider,
            settings=settings,
            bundle=bundle,
            static_analysis=static_analysis,
            goal=request.goal,
            target_paths=request.target_paths,
            model_override=request.model_override,
            thinking_level=request.thinking_level,
            runtime_thinking_overridden=(
                runtime_manager.has_thinking_override if runtime_manager is not None else False
            ),
            token_budget=request.token_budget,
        )

        def _validate_and_store_plan() -> DevelopmentPlanResponse:
            completeness, clarification_warnings = evaluate_plan_completeness(
                payload=ai_plan,
                bundle=bundle,
                task_route=task_route,
            )
            orch = base_orch.model_copy(
                update={
                    "completeness_status": completeness,
                    "clarification_warnings": clarification_warnings,
                }
            )

            per_path_findings, val_summary = validate_proposed_changes(
                drafts=ai_plan.file_changes,
                bundle=bundle,
                manager=manager,
                settings=settings,
            )

            existing_by_path = {f.path: f.raw_content for f in bundle.files}
            proposed_changes: list[ProposedFileChange] = []

            for idx, draft in enumerate(ai_plan.file_changes, start=1):
                raw_p = draft.path.strip()
                try:
                    display_path = normalize_relative_path(
                        raw_p,
                        is_folder=False,
                        max_depth=manager.config.max_folder_depth,
                    )
                except WorkspaceError:
                    display_path = raw_p

                orig_text = existing_by_path.get(display_path)
                orig_sha = _sha256_text(orig_text) if orig_text is not None else None
                new_text = None if draft.action == "delete" else (draft.proposed_content or "")
                diff_text, added, removed = compute_diff_preview(
                    path=display_path,
                    old_text=orig_text,
                    new_text=new_text,
                )
                findings = per_path_findings.get(display_path) or per_path_findings.get(raw_p, [])
                has_err = any(f.severity == "error" for f in findings)
                ext = PurePosixPath(display_path).suffix.lower()

                proposed_changes.append(
                    ProposedFileChange(
                        change_id=f"chg_{idx:02d}",
                        action=draft.action,
                        path=display_path,
                        language=LANGUAGE_BY_EXT.get(ext),
                        original_sha256=orig_sha,
                        proposed_content=new_text,
                        summary=draft.summary,
                        diff_preview=diff_text,
                        added_lines=added,
                        removed_lines=removed,
                        validation_passed=not has_err,
                        validation_findings=findings,
                    )
                )

            all_valid = bool(proposed_changes) and val_summary.passed
            status = "pending_review" if all_valid else "validation_failed"
            plan_id = f"plan_{uuid.uuid4().hex[:12]}"

            assumptions = [
                IRDesignAssumption(
                    assumption_id=f"plan_asm_{i:02d}",
                    category="layout",
                    description=stmt[:300],
                    rationale="Derived during multi-file planning; requires human review.",
                    confidence_band="low",
                    origin="inferred_fallback",
                )
                for i, stmt in enumerate(ai_plan.assumptions[:8], start=1)
            ]

            limitations = [
                "Static validation checks syntax/imports/security without running external Node or Python compilers.",
                "Explicit user approval is strictly required before modifying any workspace file.",
                *clarification_warnings,
            ]

            plan_resp = DevelopmentPlanResponse(
                plan_id=plan_id,
                project_id=bundle.project_id,
                base_revision=bundle.project_revision,
                request_goal=redact_sensitive_content(request.goal),
                plan_status=status,
                summary=ai_plan.summary,
                steps=ai_plan.steps,
                changes=proposed_changes,
                identified_dependencies=ai_plan.identified_dependencies,
                validation_report=val_summary,
                assumptions=assumptions,
                risks=ai_plan.risks,
                limitations=limitations,
                created_at_utc=datetime.now(UTC),
                approved_at_utc=None,
                applied_revision=None,
                can_apply=all_valid,
                can_rollback=False,
                applied_change_ids=[],
                provider_metadata=_exec_meta(
                    provider=provider,
                    settings=settings,
                    ai_called=ai_called,
                    elapsed_ms=telemetry.latency_ms,
                    telemetry=telemetry,
                    orch=orch,
                    runtime_manager=runtime_manager,
                ),
                orchestration_info=orch,
            )

            store = ChangePlanStore(manager)
            return store.save_new_plan(plan_resp)

        return await anyio.to_thread.run_sync(_validate_and_store_plan)
    finally:
        if operation_guard is not None:
            operation_guard.release(guard_token)


def list_project_plans_workflow(
    *,
    manager: WorkspaceManager,
    project_id: str,
) -> PlanListResponse:
    return ChangePlanStore(manager).list_plans(project_id)


def apply_development_plan_workflow(
    *,
    manager: WorkspaceManager,
    project_id: str,
    plan_id: str,
    approval: PlanApprovalRequest,
) -> DevelopmentPlanResponse:
    return ChangePlanStore(manager).apply_plan(
        project_id=project_id,
        plan_id=plan_id,
        approval=approval,
    )


def reject_development_plan_workflow(
    *,
    manager: WorkspaceManager,
    project_id: str,
    plan_id: str,
    request: PlanRejectionRequest,
) -> DevelopmentPlanResponse:
    return ChangePlanStore(manager).reject_plan(
        project_id=project_id,
        plan_id=plan_id,
        req=request,
    )


def rollback_development_plan_workflow(
    *,
    manager: WorkspaceManager,
    project_id: str,
    plan_id: str,
    request: RollbackRequest,
) -> DevelopmentPlanResponse:
    return ChangePlanStore(manager).rollback_plan(
        project_id=project_id,
        plan_id=plan_id,
        req=request,
    )


def validate_project_workflow(
    *,
    manager: WorkspaceManager,
    project_id: str,
) -> ProjectValidationResponse:
    return validate_workspace_project(manager, project_id)


async def diagnose_project_error_workflow(
    *,
    manager: WorkspaceManager,
    project_id: str,
    request: DiagnosisRequest,
    settings: Settings,
    provider: AIProvider,
    operation_guard: DevOperationGuard | None = None,
    runtime_manager: AIRuntimeManager | None = None,
) -> ErrorDiagnosisResponse:
    """Confirm deterministic errors against actual files, then add clearly labeled AI hypotheses."""
    guard_token = (
        operation_guard.try_acquire(
            project_id=project_id,
            operation="diagnose",
            fingerprint=f"{_sha256_text(request.error_text)}:{request.affected_path or ''}",
        )
        if operation_guard is not None
        else None
    )
    try:
        def _prepare_diag_context():
            b = collect_workspace_context(manager, project_id)
            sa = analyze_workspace_codebase(b)
            val = validate_workspace_project(manager, project_id)
            return b, sa, val

        bundle, static_analysis, validation = await anyio.to_thread.run_sync(_prepare_diag_context)

        redacted_err = redact_sensitive_content(sanitize_error_message(Exception(request.error_text)))

        target_path = request.affected_path.strip() if request.affected_path else None
        if not target_path:
            path_m = _PATH_HINT_RE.search(redacted_err)
            if path_m:
                target_path = path_m.group(1)

        line_hint: int | None = None
        line_m = _LINE_HINT_RE.search(redacted_err)
        if line_m:
            line_hint = int(line_m.group(1))

        confirmed_errors: list[DiagnosisCause] = []
        for chk in validation.checks:
            if chk.status == "failed" and (target_path is None or chk.path == target_path):
                confirmed_errors.append(
                    DiagnosisCause(
                        title=f"Confirmed {chk.name} ({chk.category})",
                        explanation=chk.details,
                        affected_path=chk.path,
                        line_hint=line_hint if chk.path == target_path else None,
                        classification="confirmed_static_error",
                        confidence="high",
                        recommended_actions=[
                            f"Inspect '{chk.path or 'workspace configuration'}' cleanly in the source editor.",
                            "Resolve the static syntax/dependency/config failure and re-run validation.",
                        ],
                    )
                )

        ai_hypotheses: list[DiagnosisCause] = []
        safety_notes: list[str] = [
            "All secrets, API keys, and host filesystem paths are scrubbed prior to error diagnosis.",
            "Confirmed static errors are strictly separated from probabilistic AI hypotheses.",
        ]
        ai_called = False
        telemetry: ProviderUsageTelemetry | None = None

        if request.include_ai_hypotheses:
            ai_diag, telemetry, ai_called, orch = await execute_error_diagnosis_ai(
                provider=provider,
                settings=settings,
                bundle=bundle,
                static_analysis=static_analysis,
                redacted_error=redacted_err,
                affected_path=target_path,
                model_override=request.model_override,
                thinking_level=request.thinking_level,
                runtime_thinking_overridden=(
                    runtime_manager.has_thinking_override if runtime_manager is not None else False
                ),
                token_budget=request.token_budget,
            )
            ai_hypotheses = list(ai_diag.hypotheses)
            safety_notes.extend(ai_diag.safety_notes)
        else:
            targets = [target_path] if target_path else []
            route = classify_dev_task(
                operation="diagnose",
                query_text=redacted_err,
                target_paths=targets,
                static_analysis=static_analysis,
            )
            ctx_res = select_relevant_context(
                bundle=bundle,
                static_analysis=static_analysis,
                task_route=route,
                target_paths=targets,
                query_text=redacted_err,
                token_budget=request.token_budget or DEFAULT_CONTEXT_TOKEN_BUDGET,
            )
            orch = build_orchestration_telemetry(task_route=route, context_result=ctx_res)

        return ErrorDiagnosisResponse(
            project_id=bundle.project_id,
            redacted_error_summary=redacted_err[:600],
            confirmed_errors=confirmed_errors,
            ai_hypotheses=ai_hypotheses,
            provider_metadata=_exec_meta(
                provider=provider,
                settings=settings,
                ai_called=ai_called,
                elapsed_ms=telemetry.latency_ms if telemetry is not None else 0,
                telemetry=telemetry,
                orch=orch,
                runtime_manager=runtime_manager,
            ),
            orchestration_info=orch,
            safety_notes=safety_notes,
        )
    finally:
        if operation_guard is not None:
            operation_guard.release(guard_token)


async def explain_workspace_code_workflow(
    *,
    manager: WorkspaceManager,
    project_id: str,
    request: CodeExplainRequest,
    settings: Settings,
    provider: AIProvider,
    operation_guard: DevOperationGuard | None = None,
    runtime_manager: AIRuntimeManager | None = None,
) -> CodeExplainResponse:
    """Explain a permitted workspace file or selected code range with static + AI separation."""
    norm_path = normalize_relative_path(
        request.path,
        is_folder=False,
        max_depth=manager.config.max_folder_depth,
    )
    if is_sensitive_path(norm_path):
        raise WorkspaceSecurityError("Sensitive or credential-bearing files cannot be inspected.")

    snippet_clean = (
        redact_sensitive_content(request.selected_code)
        if request.selected_code is not None
        else None
    )
    selection_range: str | None = None
    if request.start_line is not None and request.end_line is not None and request.end_line >= request.start_line:
        selection_range = f"L{request.start_line}-L{request.end_line}"
    elif request.start_line is not None:
        selection_range = f"L{request.start_line}"

    guard_token = (
        operation_guard.try_acquire(
            project_id=project_id,
            operation="explain",
            fingerprint=(
                f"{norm_path}:{selection_range or ''}:"
                f"{_sha256_text(snippet_clean or '')}:{_sha256_text(request.question or '')}"
            ),
        )
        if operation_guard is not None
        else None
    )
    try:
        def _prepare_explain_context():
            b = collect_workspace_context(manager, project_id)
            if norm_path in b.excluded_sensitive_paths:
                raise WorkspaceSecurityError("Sensitive or excluded workspace files cannot be explained.")
            file_snap = next((f for f in b.files if f.path == norm_path), None)
            if file_snap is None:
                # Confirm existence directly inside bounded workspace root before giving up.
                # (Handles large projects exceeding MAX_CONTEXT_FILES cleanly while still rejecting missing/binary.)
                _ = manager.read_file(project_id, norm_path)
                sa_local = analyze_workspace_codebase(b)
                return b, sa_local, None
            sa_local = analyze_workspace_codebase(b)
            return b, sa_local, file_snap

        bundle, static_analysis, file_snap = await anyio.to_thread.run_sync(_prepare_explain_context)

        insights = static_analysis.get("file_insights", [])
        edges = static_analysis.get("dependency_edges", [])
        insight = next((item for item in insights if getattr(item, "path", None) == norm_path), None)

        if insight is not None:
            outbound = sorted(
                {
                    e.resolved_path
                    for e in edges
                    if e.source_path == norm_path and e.resolved_path is not None
                }
            )
            unresolved = sorted(
                {
                    e.target
                    for e in edges
                    if e.source_path == norm_path and e.edge_kind == "unresolved"
                }
            )
            inbound = sorted(
                {
                    e.source_path
                    for e in edges
                    if e.resolved_path == norm_path and e.source_path != norm_path
                }
            )
            facts = DeterministicFileFacts(
                path=norm_path,
                language=insight.language,
                role=insight.role,
                byte_size=insight.byte_size,
                line_count=insight.line_count,
                imports=list(insight.imports),
                exports=list(insight.exports),
                symbols=list(insight.symbols),
                outbound_dependencies=outbound,
                unresolved_dependencies=unresolved,
                inbound_dependents=inbound,
                static_issues=list(insight.issues),
                analysis_confidence=insight.analysis_confidence,
            )
        else:
            # Fallback if file existed beyond MAX_CONTEXT_FILES: extract exact disk stats cleanly
            file_res = await anyio.to_thread.run_sync(lambda: manager.read_file(project_id, norm_path))
            if not file_res:
                raise WorkspaceNotFoundError(f"File '{norm_path}' not found in workspace.")
            facts = DeterministicFileFacts(
                path=norm_path,
                language=file_res.metadata.language,
                role="module",
                byte_size=file_res.metadata.byte_size,
                line_count=len(file_res.content.splitlines()),
                analysis_confidence="lexical",
            )

        ai_payload, telemetry, ai_called, orch = await execute_code_explanation_ai(
            provider=provider,
            settings=settings,
            bundle=bundle,
            static_analysis=static_analysis,
            file_path=norm_path,
            file_facts=facts.model_dump(),
            selected_code=snippet_clean,
            selection_range=selection_range,
            question=request.question,
            model_override=request.model_override,
            thinking_level=request.thinking_level,
            runtime_thinking_overridden=(
                runtime_manager.has_thinking_override if runtime_manager is not None else False
            ),
            token_budget=request.token_budget,
        )

        return CodeExplainResponse(
            project_id=bundle.project_id,
            path=norm_path,
            selection_range=selection_range,
            deterministic_facts=facts,
            ai_explanation=ai_payload.summary,
            sections=list(ai_payload.sections),
            key_behaviors=list(ai_payload.key_behaviors),
            dependency_explanation=ai_payload.dependency_explanation,
            potential_issues=list(ai_payload.potential_issues),
            suggested_improvements=list(ai_payload.suggested_improvements),
            safety_notes=[
                "Deterministic static imports, exports, symbols, and dependency edges were extracted without code execution.",
                "AI narrative explanations and suggested improvements require human verification before applying edits.",
            ],
            provider_metadata=_exec_meta(
                provider=provider,
                settings=settings,
                ai_called=ai_called,
                elapsed_ms=telemetry.latency_ms,
                telemetry=telemetry,
                orch=orch,
                runtime_manager=runtime_manager,
            ),
            orchestration_info=orch,
        )
    finally:
        if operation_guard is not None:
            operation_guard.release(guard_token)
