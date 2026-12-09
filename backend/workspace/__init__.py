"""Phase 4 workspace, project management, filesystem guard, and preview engine."""

from backend.workspace.config import WorkspaceConfig, load_workspace_config
from backend.workspace.fs_guard import (
    EDITABLE_EXTENSIONS,
    LANGUAGE_BY_EXT,
    PREVIEWABLE_EXTENSIONS,
    WorkspaceConflictError,
    WorkspaceError,
    WorkspaceLimitError,
    WorkspaceNotFoundError,
    WorkspaceSecurityError,
    WorkspaceValidationError,
    normalize_relative_path,
    validate_project_id,
)

__all__ = [
    "EDITABLE_EXTENSIONS",
    "LANGUAGE_BY_EXT",
    "PREVIEWABLE_EXTENSIONS",
    "WorkspaceConfig",
    "WorkspaceConflictError",
    "WorkspaceError",
    "WorkspaceLimitError",
    "WorkspaceNotFoundError",
    "WorkspaceSecurityError",
    "WorkspaceValidationError",
    "load_workspace_config",
    "normalize_relative_path",
    "validate_project_id",
]
