"""Strict filesystem path validation, symlink rejection, and atomic writes for workspaces."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path, PurePosixPath

_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._\-]+$")
_SAFE_PROJECT_ID_RE = re.compile(r"^proj_[a-f0-9]{12}$")

EDITABLE_EXTENSIONS: frozenset[str] = frozenset(
    {".html", ".css", ".js", ".ts", ".tsx", ".jsx", ".json", ".svg", ".md", ".txt"}
)
PREVIEWABLE_EXTENSIONS: frozenset[str] = frozenset({".html", ".css", ".svg"})
NON_EXECUTABLE_CODE_EXTENSIONS: frozenset[str] = frozenset({".js", ".ts", ".tsx", ".jsx"})

LANGUAGE_BY_EXT: dict[str, str] = {
    ".html": "html",
    ".css": "css",
    ".js": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".jsx": "jsx",
    ".json": "json",
    ".svg": "svg",
    ".md": "markdown",
    ".txt": "text",
}


class WorkspaceError(Exception):
    """Base domain error for Phase 4 workspace operations (safe external messages)."""

    error_code: str = "WORKSPACE_ERROR"
    status_code: int = 400


class WorkspaceNotFoundError(WorkspaceError):
    error_code = "WORKSPACE_NOT_FOUND"
    status_code = 404


class WorkspaceConflictError(WorkspaceError):
    error_code = "WORKSPACE_CONFLICT"
    status_code = 409


class WorkspaceSecurityError(WorkspaceError):
    error_code = "WORKSPACE_SECURITY_ERROR"
    status_code = 400


class WorkspaceValidationError(WorkspaceError):
    error_code = "WORKSPACE_VALIDATION_ERROR"
    status_code = 422


class WorkspaceLimitError(WorkspaceError):
    error_code = "WORKSPACE_LIMIT_EXCEEDED"
    status_code = 422


def validate_project_id(project_id: str) -> str:
    """Validate strict server-issued project ID format without filesystem side effects."""
    cleaned = project_id.strip() if isinstance(project_id, str) else ""
    if not _SAFE_PROJECT_ID_RE.match(cleaned):
        raise WorkspaceSecurityError("Invalid project identifier.")
    return cleaned


def normalize_relative_path(
    raw_path: str,
    *,
    is_folder: bool = False,
    max_depth: int = 8,
) -> str:
    """Validate and canonicalize a relative POSIX path inside a project tree."""
    if not isinstance(raw_path, str):
        raise WorkspaceValidationError("Path must be a string.")
    candidate = raw_path.strip()
    if not candidate:
        raise WorkspaceValidationError("Path must not be empty.")
    if "\x00" in candidate or "\\" in candidate or ":" in candidate:
        raise WorkspaceSecurityError("Forbidden path characters or drive separator detected.")
    if candidate.startswith("/"):
        raise WorkspaceSecurityError("Absolute paths are forbidden.")

    parts = [p for p in candidate.split("/") if p != ""]
    if not parts:
        raise WorkspaceValidationError("Path must contain at least one segment.")
    if len(parts) > max_depth:
        raise WorkspaceLimitError(f"Path depth exceeds maximum allowed depth of {max_depth}.")

    for part in parts:
        if part in {".", ".."}:
            raise WorkspaceSecurityError("Path traversal segments are forbidden.")
        if part.startswith("."):
            raise WorkspaceSecurityError("Hidden dotfiles and dot-directories are forbidden.")
        if not _SAFE_SEGMENT_RE.match(part):
            raise WorkspaceValidationError(f"Unsupported characters in path segment '{part}'.")

    pure = PurePosixPath(*parts)
    if not is_folder:
        suffix = pure.suffix.lower()
        if suffix not in EDITABLE_EXTENSIONS:
            raise WorkspaceValidationError(
                f"Unsupported file extension '{suffix or '(none)'}'. Supported: "
                + ", ".join(sorted(EDITABLE_EXTENSIONS))
            )
    return pure.as_posix()


def resolve_safe_target(
    files_root: Path,
    rel_path: str,
    *,
    is_folder: bool = False,
    max_depth: int = 8,
) -> tuple[str, Path]:
    """Resolve rel_path strictly inside files_root, rejecting any symlink or escape."""
    norm_rel = normalize_relative_path(rel_path, is_folder=is_folder, max_depth=max_depth)
    resolved_root = files_root.resolve()
    if files_root.is_symlink():
        raise WorkspaceSecurityError("Workspace root must not be a symlink.")

    current = resolved_root
    for segment in norm_rel.split("/"):
        current = current / segment
        if current.is_symlink():
            raise WorkspaceSecurityError("Symlinks are forbidden inside workspace boundaries.")

    resolved_target = current.resolve()
    if not resolved_target.is_relative_to(resolved_root) or resolved_target == resolved_root:
        raise WorkspaceSecurityError("Path escapes controlled workspace root.")

    return norm_rel, current


def assert_no_symlinks_under(root: Path) -> None:
    """Verify no symlinks exist anywhere under root before reading/exporting files."""
    if root.is_symlink():
        raise WorkspaceSecurityError("Workspace directory symlink detected.")
    for current_dir, dirnames, filenames in os.walk(root, followlinks=False):
        cur = Path(current_dir)
        for d in dirnames:
            if (cur / d).is_symlink():
                raise WorkspaceSecurityError("Symlink directory detected inside workspace.")
        for f in filenames:
            if (cur / f).is_symlink():
                raise WorkspaceSecurityError("Symlink file detected inside workspace.")


def validate_file_content(
    rel_path: str,
    content: str,
    *,
    max_file_bytes: int,
) -> int:
    """Verify UTF-8 text content without NUL bytes and within size caps."""
    if not isinstance(content, str):
        raise WorkspaceValidationError("File content must be UTF-8 text.")
    if "\x00" in content:
        raise WorkspaceSecurityError(f"Binary NUL bytes are forbidden in '{rel_path}'.")
    encoded = content.encode("utf-8")
    if len(encoded) > max_file_bytes:
        raise WorkspaceLimitError(
            f"File '{rel_path}' exceeds maximum size of {max_file_bytes} bytes."
        )
    return len(encoded)


def atomic_write_text(target: Path, content: str) -> None:
    """Write UTF-8 content atomically using sibling temp file + os.replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=".tmp_aether_",
            delete=False,
        ) as handle:
            tmp_path = handle.name
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path is not None:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except OSError:
                pass
        raise
