"""Authoritative Phase 3.3 -> Phase 4 synthesis handoff with independent revalidation."""

from __future__ import annotations

import hashlib
import json

from backend.core.config import Settings
from backend.engines.code_validator import validate_generated_bundle
from backend.schemas.synthesis import (
    CodeSynthesisResponse,
    GeminiGeneratedFileDraft,
)
from backend.schemas.workspace import (
    WorkspaceCreateRequest,
    WorkspaceInitFromSynthesisRequest,
    WorkspaceProjectResponse,
)
from backend.workspace.fs_guard import (
    WorkspaceConflictError,
    WorkspaceLimitError,
    WorkspaceValidationError,
    normalize_relative_path,
)
from backend.workspace.storage import WorkspaceManager


def _compute_synthesis_digest(synthesis: CodeSynthesisResponse) -> str:
    canonical = json.dumps(
        {
            "framework": synthesis.request_options.target.framework,
            "files": sorted((f.path, f.source_code) for f in synthesis.files),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def initialize_workspace_from_synthesis(
    *,
    manager: WorkspaceManager,
    request: WorkspaceInitFromSynthesisRequest,
    settings: Settings,
    owner_id: str | None = None,
) -> WorkspaceProjectResponse:
    """Independently revalidate a Phase 3.3 synthesis bundle and create a bounded workspace."""
    synthesis = request.synthesis_result
    if not synthesis.files:
        raise WorkspaceValidationError("Synthesis result contains no generated files.")

    # Never trust client-supplied validation flags: construct drafts and revalidate independently.
    drafts: list[GeminiGeneratedFileDraft] = []
    initial_files: dict[str, str] = {}
    seen_paths: set[str] = set()

    for artifact in synthesis.files:
        norm_path = normalize_relative_path(
            artifact.path,
            is_folder=False,
            max_depth=manager.config.max_folder_depth,
        )
        if norm_path in seen_paths:
            raise WorkspaceValidationError(f"Duplicate file '{norm_path}' in synthesis bundle.")
        seen_paths.add(norm_path)
        drafts.append(
            GeminiGeneratedFileDraft(
                path=norm_path,
                file_type=artifact.file_type,
                source_code=artifact.source_code,
                ir_node_ids=list(artifact.ir_node_ids),
                assumption_ids=list(artifact.assumption_ids),
            )
        )
        initial_files[norm_path] = artifact.source_code

    if len(initial_files) > manager.config.max_files_per_project:
        raise WorkspaceLimitError(
            f"Synthesis bundle file count exceeds workspace limit ({manager.config.max_files_per_project})."
        )

    is_mock = synthesis.provider_metadata.execution_mode == "demo_mock"
    file_prov = "mock_simulated" if is_mock else "combined_analysis"

    # Re-run authoritative Phase 3.3 static validator regardless of client validation claims.
    _, revalidation_report = validate_generated_bundle(
        drafts=drafts,
        file_provenance=file_prov,
        ir=synthesis.design_spec_ir,
        settings=settings,
    )
    if not revalidation_report.passed:
        raise WorkspaceValidationError(
            "Synthesis bundle failed independent Phase 4 security revalidation."
        )

    digest = _compute_synthesis_digest(synthesis)
    if not request.allow_duplicate_import:
        duplicate = manager.find_by_source_digest(digest, owner_id=owner_id)
        if duplicate is not None:
            raise WorkspaceConflictError(
                f"Identical synthesis bundle already initialized as project '{duplicate.project_id}'."
            )

    notes = [
        f"Initialized from Phase 3.3 synthesis ({synthesis.request_options.target.framework}, "
        f"mode={synthesis.provider_metadata.execution_mode}).",
        "Independent Phase 4 revalidation passed with execution_performed=false.",
    ]
    if synthesis.limitations:
        notes.extend(synthesis.limitations[:3])

    source_mode = "synthesis_mock" if is_mock else "synthesis_live"
    return manager.create_project(
        WorkspaceCreateRequest(
            name=request.project_name,
            description=request.description,
            starter_template="blank",
        ),
        source_mode=source_mode,
        source_digest=digest,
        initial_files=initial_files,
        synthesis_notes=notes,
        owner_id=owner_id,
    )
