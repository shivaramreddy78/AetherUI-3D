"""Pydantic v2 request and response schemas for Phase 4 workspace, editor, and preview."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.schemas.synthesis import (
    CodeSynthesisResponse,
    CodeValidationFinding,
)


class WorkspaceCreateRequest(BaseModel):
    """Create a new empty or starter workspace project."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(..., min_length=1, max_length=80)
    description: str = Field(default="", max_length=240)
    starter_template: Literal["blank", "static_html"] = Field(default="blank")


class WorkspaceRenameRequest(BaseModel):
    """Update safe project display metadata."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(..., min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=240)


class WorkspaceResetRequest(BaseModel):
    """Explicit confirmation payload for resetting project workspace files."""

    model_config = ConfigDict(extra="forbid")

    confirm: bool = Field(..., description="Must be true to execute reset.")


class WorkspaceDeleteResponse(BaseModel):
    """Confirmation envelope returned after deleting a workspace project."""

    model_config = ConfigDict(frozen=True)

    deleted_project_id: str
    status: Literal["deleted"] = "deleted"


class WorkspaceFileMetadata(BaseModel):
    """Safe metadata descriptor for a workspace file or folder."""

    model_config = ConfigDict(frozen=True)

    path: str
    name: str
    kind: Literal["file", "folder"]
    extension: str | None = None
    language: str | None = None
    byte_size: int = Field(default=0, ge=0)
    sha256: str | None = None
    editable: bool = True
    previewable: bool = False
    read_only_reason: str | None = None
    updated_at_utc: datetime


class WorkspaceTreeNode(BaseModel):
    """Hierarchical folder/file node for the Workspace File Explorer."""

    model_config = ConfigDict(frozen=True)

    path: str
    name: str
    kind: Literal["file", "folder"]
    extension: str | None = None
    language: str | None = None
    byte_size: int = Field(default=0, ge=0)
    editable: bool = True
    previewable: bool = False
    read_only_reason: str | None = None
    children: list[WorkspaceTreeNode] = Field(default_factory=list)


class WorkspaceProjectStats(BaseModel):
    """Aggregate project file and size statistics."""

    model_config = ConfigDict(frozen=True)

    file_count: int = Field(..., ge=0)
    folder_count: int = Field(..., ge=0)
    total_bytes: int = Field(..., ge=0)
    max_files: int = Field(..., gt=0)
    max_total_bytes: int = Field(..., gt=0)


class WorkspaceProjectMetadata(BaseModel):
    """Authoritative server-managed workspace project record."""

    model_config = ConfigDict(frozen=True)

    project_id: str
    name: str
    description: str = ""
    status: Literal["empty", "active", "reset", "error"]
    source_mode: Literal["blank", "starter", "synthesis_mock", "synthesis_live"]
    revision: int = Field(..., ge=1)
    created_at_utc: datetime
    updated_at_utc: datetime
    file_count: int = Field(..., ge=0)
    total_bytes: int = Field(..., ge=0)
    has_synthesis_snapshot: bool = False
    previewable: bool = False


class WorkspaceListResponse(BaseModel):
    """Listing of all managed projects inside workspace_root."""

    model_config = ConfigDict(frozen=True)

    projects: list[WorkspaceProjectMetadata]
    total_count: int = Field(..., ge=0)
    max_projects: int = Field(..., ge=1, le=200)


class WorkspaceProjectResponse(BaseModel):
    """Complete opened workspace state including tree, stats, and optional synthesis handoff."""

    model_config = ConfigDict(frozen=True)

    project: WorkspaceProjectMetadata
    tree: list[WorkspaceTreeNode]
    files: list[WorkspaceFileMetadata]
    stats: WorkspaceProjectStats
    synthesis_notes: list[str] = Field(default_factory=list)
    file_mapping: dict[str, str] = Field(default_factory=dict)


class WorkspaceFileContentResponse(BaseModel):
    """Read response for opening an individual file in the source editor."""

    model_config = ConfigDict(frozen=True)

    project_id: str
    metadata: WorkspaceFileMetadata
    content: str
    execution_performed: Literal[False] = False


class WorkspaceFileCreateRequest(BaseModel):
    """Create a new text file or empty folder inside a workspace project."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    path: str = Field(..., min_length=1, max_length=200)
    kind: Literal["file", "folder"] = Field(default="file")
    content: str = Field(default="")
    overwrite: bool = Field(default=False)


class WorkspaceFileSaveRequest(BaseModel):
    """Save edited file content with optional optimistic SHA-256 check."""

    model_config = ConfigDict(extra="forbid")

    path: str = Field(..., min_length=1, max_length=200)
    content: str
    expected_sha256: str | None = Field(default=None, min_length=64, max_length=64)


class WorkspaceBatchSaveRequest(BaseModel):
    """Transactional save-all payload across multiple open tabs."""

    model_config = ConfigDict(extra="forbid")

    files: list[WorkspaceFileSaveRequest] = Field(..., min_length=1, max_length=32)


class WorkspaceBatchSaveResponse(BaseModel):
    """Response confirming atomic multi-file save."""

    model_config = ConfigDict(frozen=True)

    project: WorkspaceProjectMetadata
    saved_files: list[WorkspaceFileMetadata]


class WorkspaceFileMoveRequest(BaseModel):
    """Rename or move a file/folder inside the workspace boundary."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_path: str = Field(..., min_length=1, max_length=200)
    dest_path: str = Field(..., min_length=1, max_length=200)
    overwrite: bool = Field(default=False)


class WorkspaceInitFromSynthesisRequest(BaseModel):
    """Authoritative handoff payload from Phase 3.3 CodeSynthesisResponse."""

    model_config = ConfigDict(extra="forbid")

    project_name: str = Field(..., min_length=1, max_length=80)
    description: str = Field(default="", max_length=240)
    synthesis_result: CodeSynthesisResponse
    allow_duplicate_import: bool = Field(default=False)


class WorkspacePreviewAssetInfo(BaseModel):
    """Record of local asset inlining or rejection during preview assembly."""

    model_config = ConfigDict(frozen=True)

    path: str
    status: Literal["inlined", "blocked", "missing", "unsupported"]
    detail: str


class WorkspacePreviewResponse(BaseModel):
    """Isolated static preview document, strict CSP metadata, and defense-in-depth findings."""

    model_config = ConfigDict(frozen=True)

    project_id: str
    project_revision: int
    entry_path: str | None = None
    status: Literal["ready", "blocked", "unsupported", "empty"]
    rendered: bool
    preview_html: str | None = None
    csp_policy: str
    sandbox_attribute: Literal[""] = ""
    scripts_enabled: Literal[False] = False
    same_origin_enabled: Literal[False] = False
    execution_performed: Literal[False] = False
    blocking_errors: list[CodeValidationFinding] = Field(default_factory=list)
    warnings: list[CodeValidationFinding] = Field(default_factory=list)
    assets: list[WorkspacePreviewAssetInfo] = Field(default_factory=list)
    explanation: str
