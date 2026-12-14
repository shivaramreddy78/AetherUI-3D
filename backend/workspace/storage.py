"""Thread-safe filesystem workspace manager for Phase 4 projects and files."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from backend.schemas.workspace import (
    WorkspaceBatchSaveResponse,
    WorkspaceCreateRequest,
    WorkspaceFileContentResponse,
    WorkspaceFileMetadata,
    WorkspaceFileSaveRequest,
    WorkspaceListResponse,
    WorkspaceProjectMetadata,
    WorkspaceProjectResponse,
    WorkspaceProjectStats,
    WorkspaceTreeNode,
)
from backend.workspace.config import WorkspaceConfig
from backend.workspace.fs_guard import (
    EDITABLE_EXTENSIONS,
    LANGUAGE_BY_EXT,
    PREVIEWABLE_EXTENSIONS,
    WorkspaceConflictError,
    WorkspaceLimitError,
    WorkspaceNotFoundError,
    WorkspaceSecurityError,
    WorkspaceValidationError,
    assert_no_symlinks_under,
    atomic_write_text,
    resolve_safe_target,
    validate_file_content,
    validate_project_id,
)

_STARTER_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>AetherUI Static Workspace</title>
  <link rel="stylesheet" href="./styles.css" />
</head>
<body>
  <header class="site-header">
    <nav aria-label="Primary navigation">
      <h1>AetherUI 3D Workspace</h1>
    </nav>
  </header>
  <main class="container">
    <section class="panel">
      <h2>Static Preview Ready</h2>
      <p>Edit HTML and CSS safely inside the isolated workspace.</p>
    </section>
  </main>
</body>
</html>
"""

_STARTER_CSS = """body {
  margin: 0;
  font-family: system-ui, -apple-system, sans-serif;
  background-color: #0b0f17;
  color: #f8fafc;
}

.site-header {
  padding: 16px 24px;
  border-bottom: 1px solid #1e293b;
}

.container {
  max-width: 960px;
  margin: 24px auto;
  padding: 0 24px;
}

.panel {
  background-color: #111827;
  border: 1px solid #334155;
  border-radius: 10px;
  padding: 20px;
}
"""


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_logger = logging.getLogger("aetherui.workspace.storage")


class WorkspaceManager:
    """Authoritative filesystem project/file store isolated under WorkspaceConfig.workspace_root_dir."""

    def __init__(self, config: WorkspaceConfig) -> None:
        self._config = config
        self._root = config.workspace_root_dir
        self._meta_dir = self._root / ".meta"
        self._projects_dir = self._root / "projects"
        self._global_lock = threading.Lock()
        self._project_locks: dict[str, threading.RLock] = {}
        self._ensure_root_dirs()

    @property
    def config(self) -> WorkspaceConfig:
        return self._config

    def _ensure_root_dirs(self) -> None:
        if self._root.is_symlink():
            raise WorkspaceSecurityError("Workspace root directory must not be a symlink.")
        self._meta_dir.mkdir(parents=True, exist_ok=True)
        self._projects_dir.mkdir(parents=True, exist_ok=True)

    def _lock_for(self, project_id: str) -> threading.RLock:
        with self._global_lock:
            lock = self._project_locks.get(project_id)
            if lock is None:
                lock = threading.RLock()
                self._project_locks[project_id] = lock
            return lock

    def _meta_path(self, project_id: str) -> Path:
        valid_id = validate_project_id(project_id)
        return self._meta_dir / f"{valid_id}.json"

    def _snapshot_path(self, project_id: str) -> Path:
        valid_id = validate_project_id(project_id)
        return self._meta_dir / f"{valid_id}.snapshot.json"

    def _files_root(self, project_id: str) -> Path:
        valid_id = validate_project_id(project_id)
        return self._projects_dir / valid_id / "files"

    def _load_raw_manifest(self, project_id: str) -> dict[str, object]:
        mpath = self._meta_path(project_id)
        if not mpath.is_file():
            raise WorkspaceNotFoundError("Workspace project not found.")
        try:
            raw = json.loads(mpath.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
            raise WorkspaceValidationError(
                f"Workspace manifest for '{project_id}' is corrupted and cannot be parsed cleanly. "
                "Existing manifest file has been preserved on disk."
            ) from exc
        if not isinstance(raw, dict) or not all(
            k in raw for k in ("project_id", "name", "created_at_utc", "updated_at_utc")
        ):
            raise WorkspaceValidationError(
                f"Workspace manifest for '{project_id}' is malformed and missing required metadata fields. "
                "Existing manifest file has been preserved on disk."
            )
        return raw

    def _save_raw_manifest(self, project_id: str, data: dict[str, object]) -> None:
        atomic_write_text(self._meta_path(project_id), json.dumps(data, indent=2))

    def _scan_summary_counts(
        self,
        files_root: Path,
    ) -> tuple[int, int, list[str]]:
        """Single-pass os.walk enforcing symlink containment without reading or hashing file contents."""
        if not files_root.exists():
            return 0, 0, []
        if files_root.is_symlink():
            raise WorkspaceSecurityError("Workspace directory symlink detected.")

        file_count = 0
        total_bytes = 0
        html_paths: list[str] = []
        resolved_root = files_root.resolve()

        for current_dir, dirnames, filenames in os.walk(resolved_root, followlinks=False):
            dirnames.sort()
            filenames.sort()
            cur = Path(current_dir)
            for d in dirnames:
                if (cur / d).is_symlink():
                    raise WorkspaceSecurityError("Symlink directory detected inside workspace.")
            for fname in filenames:
                fpath = cur / fname
                if fpath.is_symlink():
                    raise WorkspaceSecurityError("Symlink file detected inside workspace.")
                if fname.startswith(".tmp_aether_") or fname.startswith("."):
                    continue
                stat = fpath.stat()
                file_count += 1
                total_bytes += stat.st_size
                if fpath.suffix.lower() == ".html":
                    html_paths.append(fpath.relative_to(resolved_root).as_posix())
        return file_count, total_bytes, html_paths

    def _scan_files_and_folders(
        self,
        files_root: Path,
        *,
        include_hashes: bool = True,
        project_id: str | None = None,
    ) -> tuple[list[WorkspaceFileMetadata], list[str], int]:
        del project_id
        if not files_root.exists():
            return [], [], 0
        if files_root.is_symlink():
            raise WorkspaceSecurityError("Workspace directory symlink detected.")

        files: list[WorkspaceFileMetadata] = []
        folders: list[str] = []
        total_bytes = 0
        resolved_root = files_root.resolve()

        for current_dir, dirnames, filenames in os.walk(resolved_root, followlinks=False):
            dirnames.sort()
            filenames.sort()
            cur = Path(current_dir)
            for d in dirnames:
                if (cur / d).is_symlink():
                    raise WorkspaceSecurityError("Symlink directory detected inside workspace.")
            rel_dir = cur.relative_to(resolved_root).as_posix()
            if rel_dir != ".":
                folders.append(rel_dir)
            for fname in filenames:
                fpath = cur / fname
                if fpath.is_symlink():
                    raise WorkspaceSecurityError("Symlink file detected inside workspace.")
                if fname.startswith(".tmp_aether_") or fname.startswith("."):
                    continue
                rel_path = fpath.relative_to(resolved_root).as_posix()
                stat = fpath.stat()
                total_bytes += stat.st_size
                ext = fpath.suffix.lower()
                editable = ext in EDITABLE_EXTENSIONS
                previewable = ext in PREVIEWABLE_EXTENSIONS
                read_only_reason = (
                    None
                    if editable
                    else f"Unsupported or non-text extension '{ext or '(none)'}' is read-only."
                )
                content_hash: str | None = None
                if include_hashes and editable and stat.st_size <= self._config.max_file_bytes:
                    raw_bytes = fpath.read_bytes()
                    raw_bytes.decode("utf-8")
                    content_hash = hashlib.sha256(raw_bytes).hexdigest()

                files.append(
                    WorkspaceFileMetadata(
                        path=rel_path,
                        name=fname,
                        kind="file",
                        extension=ext or None,
                        language=LANGUAGE_BY_EXT.get(ext),
                        byte_size=stat.st_size,
                        sha256=content_hash,
                        editable=editable,
                        previewable=previewable,
                        read_only_reason=read_only_reason,
                        updated_at_utc=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
                    )
                )
        return files, folders, total_bytes

    def _build_tree(
        self,
        files: list[WorkspaceFileMetadata],
        folders: list[str],
    ) -> list[WorkspaceTreeNode]:
        folder_nodes: dict[str, dict[str, object]] = {}
        root_children: list[WorkspaceTreeNode] = []

        # Create folder skeletons cleanly in breadth order.
        for fpath in sorted(folders, key=lambda p: (p.count("/"), p)):
            name = PurePosixPath(fpath).name
            folder_nodes[fpath] = {
                "node": WorkspaceTreeNode(
                    path=fpath,
                    name=name,
                    kind="folder",
                    editable=True,
                    previewable=False,
                    children=[],
                ),
                "children": [],
            }

        for fpath, entry in folder_nodes.items():
            parent_rel = PurePosixPath(fpath).parent.as_posix()
            if parent_rel != "." and parent_rel in folder_nodes:
                cast_list = folder_nodes[parent_rel]["children"]
                assert isinstance(cast_list, list)
                cast_list.append(entry["node"])
            else:
                root_children.append(entry["node"])  # type: ignore[arg-type]

        for file_meta in sorted(files, key=lambda m: m.path):
            leaf = WorkspaceTreeNode(
                path=file_meta.path,
                name=file_meta.name,
                kind="file",
                extension=file_meta.extension,
                language=file_meta.language,
                byte_size=file_meta.byte_size,
                editable=file_meta.editable,
                previewable=file_meta.previewable,
                read_only_reason=file_meta.read_only_reason,
                children=[],
            )
            parent_rel = PurePosixPath(file_meta.path).parent.as_posix()
            if parent_rel != "." and parent_rel in folder_nodes:
                cast_list = folder_nodes[parent_rel]["children"]
                assert isinstance(cast_list, list)
                cast_list.append(leaf)
            else:
                root_children.append(leaf)

        def _finalize(node: WorkspaceTreeNode) -> WorkspaceTreeNode:
            if node.kind == "file":
                return node
            raw_children = folder_nodes[node.path]["children"]
            assert isinstance(raw_children, list)
            finalized = [_finalize(ch) for ch in raw_children]
            finalized.sort(key=lambda c: (0 if c.kind == "folder" else 1, c.name.lower()))
            return node.model_copy(update={"children": finalized})

        final_roots = [_finalize(n) for n in root_children]
        final_roots.sort(key=lambda c: (0 if c.kind == "folder" else 1, c.name.lower()))
        return final_roots

    def _to_project_meta_from_counts(
        self,
        raw: dict[str, object],
        *,
        file_count: int,
        total_bytes: int,
        previewable: bool,
    ) -> WorkspaceProjectMetadata:
        project_id = str(raw["project_id"])
        status = str(raw.get("status", "active"))
        if file_count == 0 and status == "active":
            status = "empty"
        elif file_count > 0 and status == "empty":
            status = "active"
        return WorkspaceProjectMetadata(
            project_id=project_id,
            name=str(raw["name"]),
            description=str(raw.get("description", "")),
            status=status,  # type: ignore[arg-type]
            source_mode=str(raw.get("source_mode", "blank")),  # type: ignore[arg-type]
            revision=int(raw.get("revision", 1)),  # type: ignore[arg-type]
            created_at_utc=datetime.fromisoformat(str(raw["created_at_utc"])),
            updated_at_utc=datetime.fromisoformat(str(raw["updated_at_utc"])),
            file_count=file_count,
            total_bytes=total_bytes,
            has_synthesis_snapshot=self._snapshot_path(project_id).is_file(),
            previewable=previewable,
        )

    def _to_project_meta(
        self,
        raw: dict[str, object],
        *,
        files: list[WorkspaceFileMetadata],
        total_bytes: int,
    ) -> WorkspaceProjectMetadata:
        previewable = any(f.extension == ".html" for f in files)
        return self._to_project_meta_from_counts(
            raw,
            file_count=len(files),
            total_bytes=total_bytes,
            previewable=previewable,
        )

    def _iter_valid_project_manifests(
        self,
        *,
        owner_id: str | None = None,
    ) -> list[tuple[str, dict[str, object]]]:
        """Return valid project manifests owned by the requested account in this workspace root."""
        self._ensure_root_dirs()
        valid: list[tuple[str, dict[str, object]]] = []
        for mpath in sorted(self._meta_dir.glob("proj_*.json")):
            if mpath.name.endswith(".snapshot.json"):
                continue
            pid = mpath.stem
            try:
                validate_project_id(pid)
            except WorkspaceSecurityError:
                continue
            if not mpath.is_file() or not self._projects_dir.joinpath(pid).is_dir():
                continue
            try:
                raw = self._load_raw_manifest(pid)
                if owner_id is not None and raw.get("owner_id") != owner_id:
                    continue
                valid.append((pid, raw))
            except (WorkspaceNotFoundError, WorkspaceValidationError, ValueError) as exc:
                _logger.warning("Skipping corrupted or unavailable project %s: %s", pid, exc)
        return valid

    def list_projects(self, *, owner_id: str | None = None) -> WorkspaceListResponse:
        self._ensure_root_dirs()
        projects: list[WorkspaceProjectMetadata] = []
        for pid, raw in self._iter_valid_project_manifests(owner_id=owner_id):
            file_count, total_bytes, html_paths = self._scan_summary_counts(
                self._files_root(pid)
            )
            projects.append(
                self._to_project_meta_from_counts(
                    raw,
                    file_count=file_count,
                    total_bytes=total_bytes,
                    previewable=bool(html_paths),
                )
            )

        projects.sort(key=lambda p: p.updated_at_utc, reverse=True)
        return WorkspaceListResponse(
            projects=projects,
            total_count=len(projects),
            max_projects=self._config.max_projects,
        )

    def find_by_source_digest(
        self,
        digest: str,
        *,
        owner_id: str | None = None,
    ) -> WorkspaceProjectMetadata | None:
        self._ensure_root_dirs()
        for mpath in sorted(self._meta_dir.glob("proj_*.json")):
            if mpath.name.endswith(".snapshot.json"):
                continue
            pid = mpath.stem
            try:
                validate_project_id(pid)
            except WorkspaceSecurityError:
                continue
            with self._lock_for(pid):
                if not mpath.is_file():
                    continue
                try:
                    raw = self._load_raw_manifest(pid)
                except (WorkspaceNotFoundError, WorkspaceValidationError, ValueError):
                    continue
                if owner_id is not None and raw.get("owner_id") != owner_id:
                    continue
                if raw.get("source_digest") == digest:
                    file_count, total_bytes, html_paths = self._scan_summary_counts(
                        self._files_root(pid)
                    )
                    return self._to_project_meta_from_counts(
                        raw,
                        file_count=file_count,
                        total_bytes=total_bytes,
                        previewable=bool(html_paths),
                    )
        return None

    def create_project(
        self,
        req: WorkspaceCreateRequest,
        *,
        source_mode: str = "blank",
        source_digest: str | None = None,
        initial_files: dict[str, str] | None = None,
        synthesis_notes: list[str] | None = None,
        owner_id: str | None = None,
    ) -> WorkspaceProjectResponse:
        with self._global_lock:
            self._ensure_root_dirs()
            owner_project_count = len(self._iter_valid_project_manifests(owner_id=owner_id))
            if owner_project_count >= self._config.max_projects:
                raise WorkspaceLimitError(
                    f"Maximum project limit of {self._config.max_projects} reached."
                )
            project_id = f"proj_{uuid.uuid4().hex[:12]}"

        with self._lock_for(project_id):
            files_root = self._files_root(project_id)
            files_root.mkdir(parents=True, exist_ok=True)

            seed_files: dict[str, str] = {}
            resolved_mode = source_mode
            if initial_files is not None:
                seed_files = dict(initial_files)
            elif req.starter_template == "static_html":
                resolved_mode = "starter"
                seed_files = {
                    "index.html": _STARTER_HTML,
                    "styles.css": _STARTER_CSS,
                }

            if len(seed_files) > self._config.max_files_per_project:
                raise WorkspaceLimitError(
                    f"Project file count exceeds limit ({self._config.max_files_per_project})."
                )

            total_seed_bytes = 0
            resolved_targets: list[tuple[str, Path, str]] = []
            for rel_path, content in seed_files.items():
                norm, target = resolve_safe_target(
                    files_root,
                    rel_path,
                    is_folder=False,
                    max_depth=self._config.max_folder_depth,
                )
                fsize = validate_file_content(norm, content, max_file_bytes=self._config.max_file_bytes)
                total_seed_bytes += fsize
                resolved_targets.append((norm, target, content))

            if total_seed_bytes > self._config.max_workspace_bytes:
                raise WorkspaceLimitError(
                    f"Total workspace size exceeds limit ({self._config.max_workspace_bytes} bytes)."
                )

            for _, target, content in resolved_targets:
                atomic_write_text(target, content)

            now_iso = datetime.now(UTC).isoformat()
            manifest: dict[str, object] = {
                "project_id": project_id,
                "name": req.name,
                "description": req.description,
                "status": "active" if seed_files else "empty",
                "source_mode": resolved_mode,
                "source_digest": source_digest,
                "revision": 1,
                "created_at_utc": now_iso,
                "updated_at_utc": now_iso,
                "synthesis_notes": list(synthesis_notes or []),
            }
            if owner_id is not None:
                manifest["owner_id"] = owner_id
            self._save_raw_manifest(project_id, manifest)

            if initial_files is not None:
                snapshot = {
                    "files": seed_files,
                    "synthesis_notes": list(synthesis_notes or []),
                }
                atomic_write_text(self._snapshot_path(project_id), json.dumps(snapshot, indent=2))

            opened = self._open_project_unlocked(project_id, raw_manifest=manifest)
            mapping = {k: k for k in seed_files}
            return opened.model_copy(
                update={
                    "synthesis_notes": list(synthesis_notes or []),
                    "file_mapping": mapping,
                }
            )

    def assert_project_owner(self, project_id: str, owner_id: str) -> None:
        """Hide projects not owned by the authenticated account as not found."""
        with self._lock_for(project_id):
            raw = self._load_raw_manifest(project_id)
            if raw.get("owner_id") != owner_id:
                raise WorkspaceNotFoundError("Workspace project not found.")

    def get_project_owner(self, project_id: str) -> str | None:
        """Return the manifest owner for explicit administrative migration checks."""
        with self._lock_for(project_id):
            raw = self._load_raw_manifest(project_id)
            owner_id = raw.get("owner_id")
            return str(owner_id) if isinstance(owner_id, str) else None

    def assign_legacy_project_owner(self, project_id: str, owner_id: str) -> None:
        """Explicitly assign an unowned legacy project; never overwrite an existing owner."""
        with self._lock_for(project_id):
            raw = self._load_raw_manifest(project_id)
            if raw.get("owner_id") is not None:
                raise WorkspaceConflictError("Workspace project already has an owner.")
            raw["owner_id"] = owner_id
            self._save_raw_manifest(project_id, raw)

    def _open_project_unlocked(
        self,
        pid: str,
        *,
        raw_manifest: dict[str, object] | None = None,
    ) -> WorkspaceProjectResponse:
        raw = raw_manifest if raw_manifest is not None else self._load_raw_manifest(pid)
        files_root = self._files_root(pid)
        files, folders, total_bytes = self._scan_files_and_folders(files_root, project_id=pid)
        meta = self._to_project_meta(raw, files=files, total_bytes=total_bytes)
        tree = self._build_tree(files, folders)
        notes = [str(x) for x in raw.get("synthesis_notes", [])]  # type: ignore[attr-defined]
        return WorkspaceProjectResponse(
            project=meta,
            tree=tree,
            files=files,
            stats=WorkspaceProjectStats(
                file_count=len(files),
                folder_count=len(folders),
                total_bytes=total_bytes,
                max_files=self._config.max_files_per_project,
                max_total_bytes=self._config.max_workspace_bytes,
            ),
            synthesis_notes=notes,
            file_mapping={f.path: f.path for f in files},
        )

    def open_project(self, project_id: str) -> WorkspaceProjectResponse:
        pid = validate_project_id(project_id)
        with self._lock_for(pid):
            return self._open_project_unlocked(pid)

    def rename_project(
        self,
        project_id: str,
        *,
        name: str,
        description: str | None = None,
    ) -> WorkspaceProjectResponse:
        pid = validate_project_id(project_id)
        with self._lock_for(pid):
            raw = self._load_raw_manifest(pid)
            raw["name"] = name.strip()
            if description is not None:
                raw["description"] = description.strip()
            raw["revision"] = int(raw.get("revision", 1)) + 1  # type: ignore[arg-type]
            raw["updated_at_utc"] = datetime.now(UTC).isoformat()
            self._save_raw_manifest(pid, raw)
            return self._open_project_unlocked(pid, raw_manifest=raw)

    def reset_project(self, project_id: str, *, confirm: bool) -> WorkspaceProjectResponse:
        if not confirm:
            raise WorkspaceValidationError("Explicit confirmation (confirm=true) is required to reset a project.")
        pid = validate_project_id(project_id)
        with self._lock_for(pid):
            raw = self._load_raw_manifest(pid)
            files_root = self._files_root(pid)
            if files_root.exists():
                assert_no_symlinks_under(files_root)
                shutil.rmtree(files_root)
            files_root.mkdir(parents=True, exist_ok=True)

            snap_path = self._snapshot_path(pid)
            restored_count = 0
            if snap_path.is_file():
                try:
                    snap = json.loads(snap_path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
                    raise WorkspaceValidationError(
                        f"Workspace snapshot for '{pid}' is corrupted and cannot be restored cleanly."
                    ) from exc
                snap_files: dict[str, str] = snap.get("files", {}) if isinstance(snap, dict) else {}
                for rel_path, content in snap_files.items():
                    norm, target = resolve_safe_target(
                        files_root,
                        rel_path,
                        is_folder=False,
                        max_depth=self._config.max_folder_depth,
                    )
                    validate_file_content(norm, content, max_file_bytes=self._config.max_file_bytes)
                    atomic_write_text(target, content)
                    restored_count += 1

            raw["status"] = "active" if restored_count > 0 else "reset"
            raw["revision"] = int(raw.get("revision", 1)) + 1  # type: ignore[arg-type]
            raw["updated_at_utc"] = datetime.now(UTC).isoformat()
            self._save_raw_manifest(pid, raw)
            return self._open_project_unlocked(pid, raw_manifest=raw)

    def delete_project(self, project_id: str, *, confirm: bool) -> None:
        if not confirm:
            raise WorkspaceValidationError("Explicit confirmation (confirm=true) is required to delete a project.")
        pid = validate_project_id(project_id)
        with self._lock_for(pid):
            mpath = self._meta_path(pid)
            if not mpath.is_file():
                raise WorkspaceNotFoundError("Workspace project not found.")
            proj_dir = self._projects_dir / pid
            if proj_dir.exists():
                assert_no_symlinks_under(proj_dir)
                shutil.rmtree(proj_dir)
            mpath.unlink(missing_ok=True)
            self._snapshot_path(pid).unlink(missing_ok=True)
        with self._global_lock:
            self._project_locks.pop(pid, None)

    def _bump_project_revision(self, project_id: str, raw: dict[str, object], *, active_files: int) -> None:
        raw["status"] = "active" if active_files > 0 else "empty"
        raw["revision"] = int(raw.get("revision", 1)) + 1  # type: ignore[arg-type]
        raw["updated_at_utc"] = datetime.now(UTC).isoformat()
        self._save_raw_manifest(project_id, raw)

    def read_file(self, project_id: str, rel_path: str) -> WorkspaceFileContentResponse:
        pid = validate_project_id(project_id)
        with self._lock_for(pid):
            self._load_raw_manifest(pid)
            files_root = self._files_root(pid)
            norm, target = resolve_safe_target(
                files_root,
                rel_path,
                is_folder=False,
                max_depth=self._config.max_folder_depth,
            )
            if not target.is_file():
                raise WorkspaceNotFoundError(f"File '{norm}' not found in workspace.")
            raw_bytes = target.read_bytes()
            content = raw_bytes.decode("utf-8")
            stat = target.stat()
            ext = target.suffix.lower()
            content_hash = hashlib.sha256(raw_bytes).hexdigest()
            meta = WorkspaceFileMetadata(
                path=norm,
                name=target.name,
                kind="file",
                extension=ext or None,
                language=LANGUAGE_BY_EXT.get(ext),
                byte_size=stat.st_size,
                sha256=content_hash,
                editable=ext in EDITABLE_EXTENSIONS,
                previewable=ext in PREVIEWABLE_EXTENSIONS,
                updated_at_utc=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
            )
            return WorkspaceFileContentResponse(project_id=pid, metadata=meta, content=content)

    def create_entry(
        self,
        project_id: str,
        *,
        rel_path: str,
        kind: str,
        content: str = "",
        overwrite: bool = False,
    ) -> WorkspaceProjectResponse:
        pid = validate_project_id(project_id)
        with self._lock_for(pid):
            raw = self._load_raw_manifest(pid)
            files_root = self._files_root(pid)
            is_folder = kind == "folder"
            norm, target = resolve_safe_target(
                files_root,
                rel_path,
                is_folder=is_folder,
                max_depth=self._config.max_folder_depth,
            )

            existing_count, total_bytes, _ = self._scan_summary_counts(files_root)

            if is_folder:
                if target.exists() and not overwrite:
                    raise WorkspaceConflictError(f"Folder or path '{norm}' already exists.")
                target.mkdir(parents=True, exist_ok=True)
                self._bump_project_revision(pid, raw, active_files=existing_count)
                return self._open_project_unlocked(pid, raw_manifest=raw)

            if target.exists():
                if not overwrite:
                    raise WorkspaceConflictError(f"File '{norm}' already exists.")
                if target.is_dir():
                    raise WorkspaceConflictError(f"Path '{norm}' is an existing folder.")
                old_size = target.stat().st_size
                new_file_count = existing_count
            else:
                # Reject attempts to create a file beneath an existing regular file.
                for ancestor in target.parents:
                    if ancestor == files_root.resolve():
                        break
                    if ancestor.is_file():
                        raise WorkspaceConflictError("Parent path segment is an existing file.")
                old_size = 0
                new_file_count = existing_count + 1

            if new_file_count > self._config.max_files_per_project:
                raise WorkspaceLimitError(
                    f"Maximum file count of {self._config.max_files_per_project} reached."
                )

            new_size = validate_file_content(norm, content, max_file_bytes=self._config.max_file_bytes)
            projected_total = (total_bytes - old_size) + new_size
            if projected_total > self._config.max_workspace_bytes:
                raise WorkspaceLimitError(
                    f"Total workspace size would exceed {self._config.max_workspace_bytes} bytes."
                )

            atomic_write_text(target, content)
            self._bump_project_revision(pid, raw, active_files=new_file_count)
            return self._open_project_unlocked(pid, raw_manifest=raw)

    def save_file(
        self,
        project_id: str,
        save_req: WorkspaceFileSaveRequest,
    ) -> WorkspaceFileContentResponse:
        pid = validate_project_id(project_id)
        with self._lock_for(pid):
            raw = self._load_raw_manifest(pid)
            files_root = self._files_root(pid)
            norm, target = resolve_safe_target(
                files_root,
                save_req.path,
                is_folder=False,
                max_depth=self._config.max_folder_depth,
            )
            if not target.is_file():
                raise WorkspaceNotFoundError(f"File '{norm}' does not exist.")

            existing_count, total_bytes, _ = self._scan_summary_counts(files_root)
            stat_before = target.stat()
            old_size = stat_before.st_size
            if save_req.expected_sha256 is not None:
                # Always compute SHA-256 directly from disk bytes at conflict-check boundaries
                # so preserved-mtime external edits cannot bypass optimistic concurrency checks.
                disk_bytes = target.read_bytes()
                disk_bytes.decode("utf-8")
                current_hash = hashlib.sha256(disk_bytes).hexdigest()
                if save_req.expected_sha256 != current_hash:
                    raise WorkspaceConflictError(
                        f"File '{norm}' was modified concurrently; refresh before saving."
                    )

            new_size = validate_file_content(
                norm,
                save_req.content,
                max_file_bytes=self._config.max_file_bytes,
            )
            if (total_bytes - old_size) + new_size > self._config.max_workspace_bytes:
                raise WorkspaceLimitError(
                    f"Total workspace size would exceed {self._config.max_workspace_bytes} bytes."
                )

            new_hash = _sha256_text(save_req.content)
            atomic_write_text(target, save_req.content)
            stat_after = target.stat()
            ext = target.suffix.lower()
            self._bump_project_revision(pid, raw, active_files=existing_count)
            meta = WorkspaceFileMetadata(
                path=norm,
                name=target.name,
                kind="file",
                extension=ext or None,
                language=LANGUAGE_BY_EXT.get(ext),
                byte_size=stat_after.st_size,
                sha256=new_hash,
                editable=ext in EDITABLE_EXTENSIONS,
                previewable=ext in PREVIEWABLE_EXTENSIONS,
                updated_at_utc=datetime.fromtimestamp(stat_after.st_mtime, tz=UTC),
            )
            return WorkspaceFileContentResponse(project_id=pid, metadata=meta, content=save_req.content)

    def batch_save_files(
        self,
        project_id: str,
        requests: list[WorkspaceFileSaveRequest],
    ) -> WorkspaceBatchSaveResponse:
        pid = validate_project_id(project_id)
        with self._lock_for(pid):
            raw = self._load_raw_manifest(pid)
            files_root = self._files_root(pid)
            existing_count, total_bytes, html_paths = self._scan_summary_counts(files_root)

            seen_paths: set[str] = set()
            prepared: list[tuple[str, Path, str, str]] = []
            projected_delta = 0

            for item in requests:
                norm, target = resolve_safe_target(
                    files_root,
                    item.path,
                    is_folder=False,
                    max_depth=self._config.max_folder_depth,
                )
                if norm in seen_paths:
                    raise WorkspaceValidationError(f"Duplicate file path '{norm}' in batch save.")
                seen_paths.add(norm)
                if not target.is_file():
                    raise WorkspaceNotFoundError(f"File '{norm}' does not exist.")
                stat_before = target.stat()
                old_size = stat_before.st_size
                if item.expected_sha256 is not None:
                    # Recompute live digest from disk bytes to defeat preserved-timestamp overwrites.
                    disk_bytes = target.read_bytes()
                    disk_bytes.decode("utf-8")
                    current_hash = hashlib.sha256(disk_bytes).hexdigest()
                    if item.expected_sha256 != current_hash:
                        raise WorkspaceConflictError(f"Concurrent modification detected on '{norm}'.")
                new_size = validate_file_content(
                    norm,
                    item.content,
                    max_file_bytes=self._config.max_file_bytes,
                )
                projected_delta += new_size - old_size
                prepared.append((norm, target, item.content, _sha256_text(item.content)))

            if total_bytes + projected_delta > self._config.max_workspace_bytes:
                raise WorkspaceLimitError(
                    f"Total workspace size would exceed {self._config.max_workspace_bytes} bytes."
                )

            saved_metas: list[WorkspaceFileMetadata] = []
            for norm, target, content, new_hash in prepared:
                atomic_write_text(target, content)
                stat_after = target.stat()
                ext = target.suffix.lower()
                saved_metas.append(
                    WorkspaceFileMetadata(
                        path=norm,
                        name=target.name,
                        kind="file",
                        extension=ext or None,
                        language=LANGUAGE_BY_EXT.get(ext),
                        byte_size=stat_after.st_size,
                        sha256=new_hash,
                        editable=ext in EDITABLE_EXTENSIONS,
                        previewable=ext in PREVIEWABLE_EXTENSIONS,
                        updated_at_utc=datetime.fromtimestamp(stat_after.st_mtime, tz=UTC),
                    )
                )

            self._bump_project_revision(pid, raw, active_files=existing_count)
            proj_meta = self._to_project_meta_from_counts(
                raw,
                file_count=existing_count,
                total_bytes=total_bytes + projected_delta,
                previewable=bool(html_paths),
            )
            return WorkspaceBatchSaveResponse(project=proj_meta, saved_files=saved_metas)

    def move_entry(
        self,
        project_id: str,
        *,
        source_path: str,
        dest_path: str,
        overwrite: bool = False,
    ) -> WorkspaceProjectResponse:
        pid = validate_project_id(project_id)
        with self._lock_for(pid):
            raw = self._load_raw_manifest(pid)
            files_root = self._files_root(pid)

            src_probe = files_root / source_path.strip().lstrip("/")
            is_folder = src_probe.is_dir() and not src_probe.is_symlink()
            norm_src, src_target = resolve_safe_target(
                files_root,
                source_path,
                is_folder=is_folder,
                max_depth=self._config.max_folder_depth,
            )
            if not src_target.exists():
                raise WorkspaceNotFoundError(f"Source path '{norm_src}' does not exist.")

            norm_dst, dst_target = resolve_safe_target(
                files_root,
                dest_path,
                is_folder=src_target.is_dir(),
                max_depth=self._config.max_folder_depth,
            )
            if norm_src == norm_dst:
                raise WorkspaceValidationError("Source and destination paths must differ.")
            if src_target.is_dir() and norm_dst.startswith(f"{norm_src}/"):
                raise WorkspaceValidationError("Cannot move a folder inside itself.")
            if dst_target.exists() and not overwrite:
                raise WorkspaceConflictError(f"Destination '{norm_dst}' already exists.")

            assert_no_symlinks_under(src_target)
            dst_target.parent.mkdir(parents=True, exist_ok=True)
            if dst_target.exists() and overwrite:
                if dst_target.is_dir():
                    shutil.rmtree(dst_target)
                else:
                    dst_target.unlink()
            os.replace(src_target, dst_target)

            existing_count, _, _ = self._scan_summary_counts(files_root)
            self._bump_project_revision(pid, raw, active_files=existing_count)
            return self._open_project_unlocked(pid, raw_manifest=raw)

    def delete_entry(
        self,
        project_id: str,
        *,
        rel_path: str,
        confirm: bool,
    ) -> WorkspaceProjectResponse:
        if not confirm:
            raise WorkspaceValidationError("Explicit confirmation (confirm=true) is required to delete a file or folder.")
        pid = validate_project_id(project_id)
        with self._lock_for(pid):
            raw = self._load_raw_manifest(pid)
            files_root = self._files_root(pid)
            probe = files_root / rel_path.strip().lstrip("/")
            is_folder = probe.is_dir() and not probe.is_symlink()
            norm, target = resolve_safe_target(
                files_root,
                rel_path,
                is_folder=is_folder,
                max_depth=self._config.max_folder_depth,
            )
            if not target.exists():
                raise WorkspaceNotFoundError(f"Path '{norm}' does not exist.")
            assert_no_symlinks_under(target)
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()

            existing_count, _, _ = self._scan_summary_counts(files_root)
            self._bump_project_revision(pid, raw, active_files=existing_count)
            return self._open_project_unlocked(pid, raw_manifest=raw)
