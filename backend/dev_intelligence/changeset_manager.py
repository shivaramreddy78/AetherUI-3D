"""Transactional multi-file change management, diff calculation, and conflict-safe rollback."""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

from backend.core.security import sanitize_error_message
from backend.schemas.dev_intelligence import (
    DevelopmentPlanResponse,
    PlanApprovalRequest,
    PlanListResponse,
    PlanRejectionRequest,
    ProposedFileChange,
    RollbackRequest,
)
from backend.workspace.fs_guard import (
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
from backend.workspace.storage import WorkspaceManager

_SAFE_PLAN_ID_RE = re.compile(r"^plan_[a-f0-9]{12}$")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def validate_plan_id(plan_id: str) -> str:
    cleaned = plan_id.strip() if isinstance(plan_id, str) else ""
    if not _SAFE_PLAN_ID_RE.match(cleaned):
        raise WorkspaceSecurityError("Invalid change plan identifier.")
    return cleaned


def compute_diff_preview(
    *,
    path: str,
    old_text: str | None,
    new_text: str | None,
) -> tuple[str, int, int]:
    """Build bounded unified diff preview plus added/removed line counts."""
    old_lines = (old_text or "").splitlines(keepends=True)
    new_lines = (new_text or "").splitlines(keepends=True)
    diff_lines = list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            n=3,
        )
    )
    added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
    preview = "".join(diff_lines)
    if len(preview) > 8192:
        preview = preview[:8192] + "\n... [diff truncated] ..."
    return preview or "(no textual changes)", added, removed


class ChangePlanStore:
    """Thread-safe store for change plans and rollback snapshots under `.dev_plans/`."""

    def __init__(self, manager: WorkspaceManager) -> None:
        self._manager = manager

    def _plans_dir(self) -> Path:
        root = self._manager._root
        if root.is_symlink():
            raise WorkspaceSecurityError("Workspace root must not be a symlink.")
        pdir = root / ".dev_plans"
        pdir.mkdir(parents=True, exist_ok=True)
        return pdir

    def _project_plans_path(self, project_id: str) -> Path:
        pid = validate_project_id(project_id)
        return self._plans_dir() / f"{pid}.json"

    def _load_records(self, project_id: str) -> list[dict[str, object]]:
        self._manager._load_raw_manifest(project_id)
        pfile = self._project_plans_path(project_id)
        if not pfile.is_file():
            return []
        try:
            raw = json.loads(pfile.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
            raise WorkspaceValidationError(
                f"Development plan metadata for '{project_id}' is corrupted and cannot be parsed cleanly. "
                "Existing plan history file has been preserved on disk."
            ) from exc
        if not isinstance(raw, list):
            raise WorkspaceValidationError(
                f"Development plan metadata for '{project_id}' is malformed (expected JSON list). "
                "Existing plan history file has been preserved on disk."
            )
        return [r for r in raw if isinstance(r, dict)]

    def _save_records(self, project_id: str, records: list[dict[str, object]]) -> None:
        pfile = self._project_plans_path(project_id)
        # Keep bounded recent history (max 25 plans per project)
        bounded = records[-25:]
        atomic_write_text(pfile, json.dumps(bounded, indent=2))

    def save_new_plan(self, plan: DevelopmentPlanResponse) -> DevelopmentPlanResponse:
        pid = validate_project_id(plan.project_id)
        with self._manager._lock_for(pid):
            records = self._load_records(pid)
            records.append(
                {
                    "plan": plan.model_dump(mode="json"),
                    "rollback_snapshot": None,
                }
            )
            self._save_records(pid, records)
            return plan

    def list_plans(self, project_id: str) -> PlanListResponse:
        pid = validate_project_id(project_id)
        with self._manager._lock_for(pid):
            records = self._load_records(pid)
            try:
                parsed = [DevelopmentPlanResponse.model_validate(r["plan"]) for r in records if "plan" in r]
            except Exception as exc:
                raise WorkspaceValidationError(
                    f"Development plan entries for '{pid}' contain invalid schema data. "
                    "Existing plan history file has been preserved on disk."
                ) from exc
            parsed.reverse()
            return PlanListResponse(project_id=pid, plans=parsed, total_count=len(parsed))

    def apply_plan(
        self,
        *,
        project_id: str,
        plan_id: str,
        approval: PlanApprovalRequest,
    ) -> DevelopmentPlanResponse:
        if not approval.approve:
            raise WorkspaceValidationError("Explicit approval (approve=true) is required.")
        pid = validate_project_id(project_id)
        valid_plan_id = validate_plan_id(plan_id)

        with self._manager._lock_for(pid):
            raw_manifest = self._manager._load_raw_manifest(pid)
            records = self._load_records(pid)
            rec_idx = next(
                (i for i, r in enumerate(records) if r.get("plan", {}).get("plan_id") == valid_plan_id),  # type: ignore[union-attr]
                None,
            )
            if rec_idx is None:
                raise WorkspaceNotFoundError(f"Change plan '{valid_plan_id}' not found.")

            plan = DevelopmentPlanResponse.model_validate(records[rec_idx]["plan"])
            if plan.plan_status != "pending_review":
                raise WorkspaceConflictError(
                    f"Plan '{valid_plan_id}' has status '{plan.plan_status}' and cannot be applied."
                )

            selected_ids = (
                set(approval.selected_change_ids)
                if approval.selected_change_ids is not None
                else {c.change_id for c in plan.changes}
            )
            selected_changes: list[ProposedFileChange] = [
                c for c in plan.changes if c.change_id in selected_ids
            ]
            if not selected_changes:
                raise WorkspaceValidationError("No proposed changes were selected for application.")

            invalid_changes = [c.path for c in selected_changes if not c.validation_passed]
            if invalid_changes:
                raise WorkspaceValidationError(
                    "Cannot apply changes that failed static validation: " + ", ".join(invalid_changes)
                )

            files_root = self._manager._files_root(pid)
            files_root.mkdir(parents=True, exist_ok=True)
            assert_no_symlinks_under(files_root)

            existing_count, total_bytes, _ = self._manager._scan_summary_counts(files_root)
            projected_delta = 0
            file_count_delta = 0

            # Pre-flight verification: paths, quotas, symlinks, and optimistic SHA-256 checks
            prepared: list[tuple[ProposedFileChange, Path, str | None]] = []
            for ch in selected_changes:
                norm_path, target = resolve_safe_target(
                    files_root,
                    ch.path,
                    is_folder=False,
                    max_depth=self._manager.config.max_folder_depth,
                )
                if ch.action == "create":
                    if target.exists():
                        raise WorkspaceConflictError(
                            f"Conflict: '{norm_path}' now exists on disk; cannot create."
                        )
                    content = ch.proposed_content or ""
                    new_sz = validate_file_content(
                        norm_path,
                        content,
                        max_file_bytes=self._manager.config.max_file_bytes,
                    )
                    projected_delta += new_sz
                    file_count_delta += 1
                    prepared.append((ch, target, None))
                elif ch.action == "modify":
                    if not target.is_file():
                        raise WorkspaceConflictError(
                            f"Conflict: '{norm_path}' no longer exists on disk; cannot modify."
                        )
                    disk_text = target.read_text(encoding="utf-8")
                    if ch.original_sha256 and _sha256_text(disk_text) != ch.original_sha256:
                        raise WorkspaceConflictError(
                            f"Conflict: '{norm_path}' was modified externally since plan generation."
                        )
                    content = ch.proposed_content or ""
                    new_sz = validate_file_content(
                        norm_path,
                        content,
                        max_file_bytes=self._manager.config.max_file_bytes,
                    )
                    projected_delta += new_sz - target.stat().st_size
                    prepared.append((ch, target, disk_text))
                elif ch.action == "delete":
                    if not target.is_file():
                        raise WorkspaceConflictError(
                            f"Conflict: '{norm_path}' no longer exists on disk; cannot delete."
                        )
                    disk_text = target.read_text(encoding="utf-8")
                    if ch.original_sha256 and _sha256_text(disk_text) != ch.original_sha256:
                        raise WorkspaceConflictError(
                            f"Conflict: '{norm_path}' was modified externally since plan generation."
                        )
                    projected_delta -= target.stat().st_size
                    file_count_delta -= 1
                    prepared.append((ch, target, disk_text))

            if existing_count + file_count_delta > self._manager.config.max_files_per_project:
                raise WorkspaceLimitError("Applying plan would exceed workspace max file count.")
            if total_bytes + projected_delta > self._manager.config.max_workspace_bytes:
                raise WorkspaceLimitError("Applying plan would exceed workspace max total byte quota.")

            # Execute transactional writes with immediate local rollback on I/O error
            snapshot_pre_files: dict[str, str] = {}
            snapshot_created_paths: list[str] = []
            snapshot_deleted_files: dict[str, str] = {}
            snapshot_post_hashes: dict[str, str | None] = {}
            applied_ops: list[tuple[ProposedFileChange, Path, str | None]] = []

            try:
                for ch, target, prev_text in prepared:
                    if ch.action == "create":
                        content = ch.proposed_content or ""
                        atomic_write_text(target, content)
                        snapshot_created_paths.append(ch.path)
                        snapshot_post_hashes[ch.path] = _sha256_text(content)
                    elif ch.action == "modify":
                        assert prev_text is not None
                        content = ch.proposed_content or ""
                        atomic_write_text(target, content)
                        snapshot_pre_files[ch.path] = prev_text
                        snapshot_post_hashes[ch.path] = _sha256_text(content)
                    elif ch.action == "delete":
                        assert prev_text is not None
                        target.unlink()
                        snapshot_deleted_files[ch.path] = prev_text
                        snapshot_post_hashes[ch.path] = None
                    applied_ops.append((ch, target, prev_text))
            except Exception:
                # Best-effort recovery of already-written ops if OS I/O failed mid-batch
                for ch_done, tgt_done, prev_done in reversed(applied_ops):
                    try:
                        if ch_done.action == "create":
                            tgt_done.unlink(missing_ok=True)
                        elif ch_done.action in {"modify", "delete"} and prev_done is not None:
                            atomic_write_text(tgt_done, prev_done)
                    except Exception:
                        pass
                raise

            updated_count, _, _ = self._manager._scan_summary_counts(files_root)
            self._manager._bump_project_revision(pid, raw_manifest, active_files=updated_count)
            applied_rev = int(raw_manifest.get("revision", 1))  # type: ignore[arg-type]

            updated_plan = plan.model_copy(
                update={
                    "plan_status": "applied",
                    "approved_at_utc": datetime.now(UTC),
                    "applied_revision": applied_rev,
                    "can_apply": False,
                    "can_rollback": True,
                    "applied_change_ids": [c.change_id for c in selected_changes],
                }
            )
            records[rec_idx] = {
                "plan": updated_plan.model_dump(mode="json"),
                "rollback_snapshot": {
                    "pre_files": snapshot_pre_files,
                    "created_paths": snapshot_created_paths,
                    "deleted_files": snapshot_deleted_files,
                    "post_hashes": snapshot_post_hashes,
                },
            }
            self._save_records(pid, records)
            return updated_plan

    def rollback_plan(
        self,
        *,
        project_id: str,
        plan_id: str,
        req: RollbackRequest,
    ) -> DevelopmentPlanResponse:
        if not req.confirm:
            raise WorkspaceValidationError("Explicit confirmation (confirm=true) is required for rollback.")
        pid = validate_project_id(project_id)
        valid_plan_id = validate_plan_id(plan_id)

        with self._manager._lock_for(pid):
            raw_manifest = self._manager._load_raw_manifest(pid)
            records = self._load_records(pid)
            rec_idx = next(
                (i for i, r in enumerate(records) if r.get("plan", {}).get("plan_id") == valid_plan_id),  # type: ignore[union-attr]
                None,
            )
            if rec_idx is None:
                raise WorkspaceNotFoundError(f"Change plan '{valid_plan_id}' not found.")

            plan = DevelopmentPlanResponse.model_validate(records[rec_idx]["plan"])
            snapshot = records[rec_idx].get("rollback_snapshot")
            if plan.plan_status != "applied" or not isinstance(snapshot, dict):
                raise WorkspaceConflictError(
                    f"Plan '{valid_plan_id}' cannot be rolled back in status '{plan.plan_status}'."
                )

            files_root = self._manager._files_root(pid)
            assert_no_symlinks_under(files_root)

            pre_files: dict[str, str] = dict(snapshot.get("pre_files", {}))  # type: ignore[arg-type]
            created_paths: list[str] = list(snapshot.get("created_paths", []))  # type: ignore[arg-type]
            deleted_files: dict[str, str] = dict(snapshot.get("deleted_files", {}))  # type: ignore[arg-type]
            post_hashes: dict[str, str | None] = dict(snapshot.get("post_hashes", {}))  # type: ignore[arg-type]

            # Verify no unrelated newer changes modified/created/deleted any affected path
            resolved_targets: dict[str, Path] = {}
            for path_str, expected_post_hash in post_hashes.items():
                norm_p, target = resolve_safe_target(
                    files_root,
                    path_str,
                    is_folder=False,
                    max_depth=self._manager.config.max_folder_depth,
                )
                resolved_targets[norm_p] = target
                if expected_post_hash is None:
                    if target.exists():
                        raise WorkspaceConflictError(
                            f"Rollback blocked: '{norm_p}' was recreated after plan application."
                        )
                else:
                    if not target.is_file():
                        raise WorkspaceConflictError(
                            f"Rollback blocked: '{norm_p}' was removed or replaced after plan application."
                        )
                    current_hash = _sha256_text(target.read_text(encoding="utf-8"))
                    if current_hash != expected_post_hash:
                        raise WorkspaceConflictError(
                            f"Rollback blocked: '{norm_p}' has newer modifications that would be overwritten."
                        )

            for created_p in created_paths:
                tgt = resolved_targets[created_p]
                tgt.unlink(missing_ok=True)
            for mod_p, orig_text in pre_files.items():
                atomic_write_text(resolved_targets[mod_p], orig_text)
            for del_p, orig_text in deleted_files.items():
                atomic_write_text(resolved_targets[del_p], orig_text)

            updated_count, _, _ = self._manager._scan_summary_counts(files_root)
            self._manager._bump_project_revision(pid, raw_manifest, active_files=updated_count)

            rolled = plan.model_copy(
                update={
                    "plan_status": "rolled_back",
                    "can_apply": False,
                    "can_rollback": False,
                }
            )
            records[rec_idx]["plan"] = rolled.model_dump(mode="json")
            self._save_records(pid, records)
            return rolled

    def reject_plan(
        self,
        *,
        project_id: str,
        plan_id: str,
        req: PlanRejectionRequest,
    ) -> DevelopmentPlanResponse:
        """Explicitly decline a proposed plan without touching workspace files."""
        if not req.reject:
            raise WorkspaceValidationError("Explicit rejection (reject=true) is required.")
        pid = validate_project_id(project_id)
        valid_plan_id = validate_plan_id(plan_id)

        with self._manager._lock_for(pid):
            self._manager._load_raw_manifest(pid)
            records = self._load_records(pid)
            rec_idx = next(
                (i for i, r in enumerate(records) if r.get("plan", {}).get("plan_id") == valid_plan_id),  # type: ignore[union-attr]
                None,
            )
            if rec_idx is None:
                raise WorkspaceNotFoundError(f"Change plan '{valid_plan_id}' not found.")

            plan = DevelopmentPlanResponse.model_validate(records[rec_idx]["plan"])
            if plan.plan_status not in {"pending_review", "validation_failed"}:
                raise WorkspaceConflictError(
                    f"Plan '{valid_plan_id}' cannot be rejected from status '{plan.plan_status}'."
                )

            cleaned_reason = (
                sanitize_error_message(Exception(req.reason))[:300]
                if req.reason and req.reason.strip()
                else "Explicitly rejected by user prior to disk application."
            )
            rejected = plan.model_copy(
                update={
                    "plan_status": "rejected",
                    "can_apply": False,
                    "can_rollback": False,
                    "rejection_reason": cleaned_reason,
                }
            )
            records[rec_idx]["plan"] = rejected.model_dump(mode="json")
            self._save_records(pid, records)
            return rejected
