"""Phase 4 workspace, project management, file explorer/editor, and preview API routes."""

from __future__ import annotations

from typing import Literal

import anyio
from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from backend.ai.provider import AIProvider
from backend.auth.dependencies import get_current_user, require_csrf, require_owned_project
from backend.auth.store import AuthUser
from backend.api.deps import (
    enforce_synthesis_rate_limit,
    enforce_workspace_rate_limit,
    get_ai_provider,
    get_settings,
    get_synthesis_concurrency_guard,
    get_workspace_manager,
)
from backend.api.routes_synthesis import _parse_list_form_field
from backend.core.config import Settings
from backend.core.security import read_limited_bytes
from backend.schemas.synthesis import (
    SynthesisFramework,
    SynthesisGenerationMode,
    SynthesisRequestOptions,
    SynthesisStylingSystem,
    SynthesisTarget,
)
from backend.schemas.workspace import (
    WorkspaceBatchSaveRequest,
    WorkspaceBatchSaveResponse,
    WorkspaceCreateRequest,
    WorkspaceDeleteResponse,
    WorkspaceFileContentResponse,
    WorkspaceFileCreateRequest,
    WorkspaceFileMoveRequest,
    WorkspaceFileSaveRequest,
    WorkspaceInitFromSynthesisRequest,
    WorkspaceListResponse,
    WorkspacePreviewResponse,
    WorkspaceProjectResponse,
    WorkspaceRenameRequest,
    WorkspaceResetRequest,
)
from backend.services.code_synthesis_service import (
    SynthesisConcurrencyGuard,
    synthesize_ui_from_upload,
)
from backend.workspace.preview_engine import build_isolated_preview
from backend.workspace.storage import WorkspaceManager
from backend.workspace.synthesis_handoff import initialize_workspace_from_synthesis

router = APIRouter(
    prefix="/workspaces",
    tags=["workspace"],
    dependencies=[Depends(get_current_user), Depends(require_csrf)],
)


@router.get(
    "",
    response_model=WorkspaceListResponse,
    dependencies=[Depends(enforce_workspace_rate_limit)],
)
def list_workspaces_endpoint(
    user: AuthUser = Depends(get_current_user),
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceListResponse:
    """List projects owned by the authenticated account."""
    return manager.list_projects(owner_id=user.id)


@router.post(
    "",
    status_code=201,
    response_model=WorkspaceProjectResponse,
    dependencies=[Depends(enforce_workspace_rate_limit)],
)
def create_workspace_endpoint(
    payload: WorkspaceCreateRequest,
    user: AuthUser = Depends(get_current_user),
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceProjectResponse:
    """Create a new blank or starter Phase 4 workspace project."""
    return manager.create_project(payload, owner_id=user.id)


@router.post(
    "/init-from-synthesis",
    status_code=201,
    response_model=WorkspaceProjectResponse,
    dependencies=[Depends(enforce_workspace_rate_limit)],
)
def init_workspace_from_synthesis_endpoint(
    payload: WorkspaceInitFromSynthesisRequest,
    user: AuthUser = Depends(get_current_user),
    manager: WorkspaceManager = Depends(get_workspace_manager),
    settings: Settings = Depends(get_settings),
) -> WorkspaceProjectResponse:
    """Validate a Phase 3.3 synthesis bundle independently and initialize a workspace."""
    return initialize_workspace_from_synthesis(
        manager=manager,
        request=payload,
        settings=settings,
        owner_id=user.id,
    )


@router.post(
    "/synthesize-and-init",
    status_code=201,
    response_model=WorkspaceProjectResponse,
    dependencies=[Depends(enforce_synthesis_rate_limit)],
)
async def synthesize_and_init_workspace_endpoint(
    file: UploadFile = File(..., description="Uploaded UI screenshot or wireframe (PNG, JPEG, or WEBP)."),
    project_name: str = Form(default="Synthesized Workspace", min_length=1, max_length=80),
    description: str = Form(default="", max_length=240),
    framework: SynthesisFramework = Form(default="html"),
    styling_system: SynthesisStylingSystem = Form(default="tailwind"),
    typescript: bool = Form(default=False),
    accessibility_target: Literal["AA", "AAA"] = Form(default="AA"),
    responsive_breakpoints: list[str] | None = Form(default=None),
    component_prefix: str = Form(default="Aether", max_length=24),
    custom_instructions: str | None = Form(default=None, max_length=500),
    accepted_recommendation_titles: list[str] | None = Form(default=None),
    generation_mode: SynthesisGenerationMode = Form(default="full_bundle"),
    text_size: Literal["normal", "large"] = Form(default="normal"),
    include_layout_regions: bool = Form(default=True),
    analysis_focus: str | None = Form(default=None, max_length=200),
    media_resolution: Literal["low", "medium", "high"] | None = Form(default=None),
    allow_duplicate_import: bool = Form(default=True),
    settings: Settings = Depends(get_settings),
    provider: AIProvider = Depends(get_ai_provider),
    concurrency_guard: SynthesisConcurrencyGuard = Depends(get_synthesis_concurrency_guard),
    manager: WorkspaceManager = Depends(get_workspace_manager),
    user: AuthUser = Depends(get_current_user),
) -> WorkspaceProjectResponse:
    """Execute Phase 3.3 synthesis server-side and initialize a validated workspace."""
    try:
        image_bytes = await read_limited_bytes(file, max_bytes=settings.max_upload_bytes)
    finally:
        await file.close()

    parsed_breakpoints = _parse_list_form_field(responsive_breakpoints, allow_comma_split=True)
    parsed_recs = _parse_list_form_field(accepted_recommendation_titles, allow_comma_split=False)

    try:
        options = SynthesisRequestOptions(
            target=SynthesisTarget(
                framework=framework,
                styling_system=styling_system,
                typescript=typescript,
            ),
            accessibility_target=accessibility_target,
            responsive_breakpoints=parsed_breakpoints or ["mobile", "tablet", "desktop"],  # type: ignore[arg-type]
            component_prefix=component_prefix,
            custom_instructions=custom_instructions,
            accepted_recommendation_titles=parsed_recs,
            generation_mode=generation_mode,
            include_legacy_spec=False,
            text_size=text_size,
            include_layout_regions=include_layout_regions,
            analysis_focus=analysis_focus,
            media_resolution=media_resolution,
        )
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc

    synthesis = await synthesize_ui_from_upload(
        image_bytes,
        settings,
        options=options,
        provider=provider,
        concurrency_guard=concurrency_guard,
    )
    return await anyio.to_thread.run_sync(
        lambda: initialize_workspace_from_synthesis(
            manager=manager,
            request=WorkspaceInitFromSynthesisRequest(
                project_name=project_name,
                description=description,
                synthesis_result=synthesis,
                allow_duplicate_import=allow_duplicate_import,
            ),
            settings=settings,
            owner_id=user.id,
        )
    )


@router.get(
    "/{project_id}",
    response_model=WorkspaceProjectResponse,
    dependencies=[Depends(enforce_workspace_rate_limit), Depends(require_owned_project)],
)
def open_workspace_endpoint(
    project_id: str,
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceProjectResponse:
    """Open a project and load its hierarchical file tree and statistics."""
    return manager.open_project(project_id)


@router.patch(
    "/{project_id}",
    response_model=WorkspaceProjectResponse,
    dependencies=[Depends(enforce_workspace_rate_limit), Depends(require_owned_project)],
)
def rename_workspace_endpoint(
    project_id: str,
    payload: WorkspaceRenameRequest,
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceProjectResponse:
    """Update workspace project name and optional description safely."""
    return manager.rename_project(
        project_id,
        name=payload.name,
        description=payload.description,
    )


@router.post(
    "/{project_id}/reset",
    response_model=WorkspaceProjectResponse,
    dependencies=[Depends(enforce_workspace_rate_limit), Depends(require_owned_project)],
)
def reset_workspace_endpoint(
    project_id: str,
    payload: WorkspaceResetRequest,
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceProjectResponse:
    """Reset workspace files to initial synthesis snapshot or empty state."""
    return manager.reset_project(project_id, confirm=payload.confirm)


@router.delete(
    "/{project_id}",
    response_model=WorkspaceDeleteResponse,
    dependencies=[Depends(enforce_workspace_rate_limit), Depends(require_owned_project)],
)
def delete_workspace_endpoint(
    project_id: str,
    confirm: bool = Query(default=False, description="Must be true to confirm deletion."),
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceDeleteResponse:
    """Delete a workspace project permanently after explicit confirmation."""
    manager.delete_project(project_id, confirm=confirm)
    return WorkspaceDeleteResponse(deleted_project_id=project_id)


@router.get(
    "/{project_id}/tree",
    response_model=WorkspaceProjectResponse,
    dependencies=[Depends(enforce_workspace_rate_limit), Depends(require_owned_project)],
)
def refresh_tree_endpoint(
    project_id: str,
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceProjectResponse:
    """Refresh hierarchical tree and stats for a project."""
    return manager.open_project(project_id)


@router.get(
    "/{project_id}/file",
    response_model=WorkspaceFileContentResponse,
    dependencies=[Depends(enforce_workspace_rate_limit), Depends(require_owned_project)],
)
def read_workspace_file_endpoint(
    project_id: str,
    path: str = Query(..., min_length=1, max_length=200),
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceFileContentResponse:
    """Read a workspace text file as inert content for editor display."""
    return manager.read_file(project_id, path)


@router.post(
    "/{project_id}/files",
    status_code=201,
    response_model=WorkspaceProjectResponse,
    dependencies=[Depends(enforce_workspace_rate_limit), Depends(require_owned_project)],
)
def create_workspace_entry_endpoint(
    project_id: str,
    payload: WorkspaceFileCreateRequest,
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceProjectResponse:
    """Create a new file or empty folder within bounded workspace root."""
    return manager.create_entry(
        project_id,
        rel_path=payload.path,
        kind=payload.kind,
        content=payload.content,
        overwrite=payload.overwrite,
    )


@router.put(
    "/{project_id}/files",
    response_model=WorkspaceFileContentResponse,
    dependencies=[Depends(enforce_workspace_rate_limit), Depends(require_owned_project)],
)
def save_workspace_file_endpoint(
    project_id: str,
    payload: WorkspaceFileSaveRequest,
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceFileContentResponse:
    """Atomically save modified file contents with optional SHA-256 conflict check."""
    return manager.save_file(project_id, payload)


@router.put(
    "/{project_id}/files/batch",
    response_model=WorkspaceBatchSaveResponse,
    dependencies=[Depends(enforce_workspace_rate_limit), Depends(require_owned_project)],
)
def batch_save_workspace_files_endpoint(
    project_id: str,
    payload: WorkspaceBatchSaveRequest,
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceBatchSaveResponse:
    """Validate and atomically save multiple open editor tabs."""
    return manager.batch_save_files(project_id, payload.files)


@router.post(
    "/{project_id}/files/move",
    response_model=WorkspaceProjectResponse,
    dependencies=[Depends(enforce_workspace_rate_limit), Depends(require_owned_project)],
)
def move_workspace_entry_endpoint(
    project_id: str,
    payload: WorkspaceFileMoveRequest,
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceProjectResponse:
    """Rename or move a file or folder safely inside the project root."""
    return manager.move_entry(
        project_id,
        source_path=payload.source_path,
        dest_path=payload.dest_path,
        overwrite=payload.overwrite,
    )


@router.delete(
    "/{project_id}/files",
    response_model=WorkspaceProjectResponse,
    dependencies=[Depends(enforce_workspace_rate_limit), Depends(require_owned_project)],
)
def delete_workspace_entry_endpoint(
    project_id: str,
    path: str = Query(..., min_length=1, max_length=200),
    confirm: bool = Query(default=False, description="Must be true to delete."),
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceProjectResponse:
    """Delete a file or folder inside the project after explicit confirmation."""
    return manager.delete_entry(project_id, rel_path=path, confirm=confirm)


@router.post(
    "/{project_id}/preview",
    response_model=WorkspacePreviewResponse,
    dependencies=[Depends(enforce_workspace_rate_limit), Depends(require_owned_project)],
)
def build_workspace_preview_endpoint(
    project_id: str,
    entry_path: str | None = Query(default=None, max_length=200),
    manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspacePreviewResponse:
    """Validate and assemble an isolated, strict-CSP static preview document."""
    return build_isolated_preview(
        manager=manager,
        project_id=project_id,
        entry_path=entry_path,
    )
