"""Phase 4 workspace configuration isolated from protected Phase 3 core config."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, StrictInt

_DEFAULT_WORKSPACE_ROOT = Path(__file__).resolve().parent.parent / ".workspaces"


class WorkspaceConfig(BaseModel):
    """Validated runtime bounds for Phase 4 workspace and preview operations."""

    model_config = ConfigDict(frozen=True)

    workspace_root_dir: Path = Field(default=_DEFAULT_WORKSPACE_ROOT)
    max_projects: StrictInt = Field(default=20, ge=1, le=200)
    max_files_per_project: StrictInt = Field(default=32, ge=1, le=256)
    max_file_bytes: StrictInt = Field(default=64 * 1024, ge=1024, le=512 * 1024)
    max_workspace_bytes: StrictInt = Field(default=512 * 1024, ge=4096, le=4 * 1024 * 1024)
    max_folder_depth: StrictInt = Field(default=8, ge=1, le=24)
    workspace_rate_limit_rpm: StrictInt = Field(default=120, ge=1, le=1000)


def load_workspace_config(
    *,
    environ: Mapping[str, str] | None = None,
    workspace_root_override: Path | None = None,
) -> WorkspaceConfig:
    """Load Phase 4 workspace configuration cleanly from environment variables."""
    env = os.environ if environ is None else environ
    raw_root = env.get("AETHERUI_WORKSPACE_ROOT", "").strip()
    root_dir = workspace_root_override or (Path(raw_root) if raw_root else _DEFAULT_WORKSPACE_ROOT)
    return WorkspaceConfig(
        workspace_root_dir=root_dir,
        max_projects=int(env.get("AETHERUI_MAX_PROJECTS", 20)),
        max_files_per_project=int(env.get("AETHERUI_MAX_FILES_PER_PROJECT", 32)),
        max_file_bytes=int(env.get("AETHERUI_MAX_FILE_BYTES", 64 * 1024)),
        max_workspace_bytes=int(env.get("AETHERUI_MAX_WORKSPACE_BYTES", 512 * 1024)),
        max_folder_depth=int(env.get("AETHERUI_MAX_FOLDER_DEPTH", 8)),
        workspace_rate_limit_rpm=int(env.get("AETHERUI_WORKSPACE_RATE_LIMIT_RPM", 120)),
    )
