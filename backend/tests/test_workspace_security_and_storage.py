"""Phase 4 tests for workspace lifecycle, filesystem isolation, and synthesis handoff."""

from __future__ import annotations

import os
import json
from pathlib import Path

import pytest

from backend.core.config import Settings
from backend.schemas.synthesis import CodeValidationReport, GeneratedCodeFile, SynthesisRequestOptions, SynthesisTarget
from backend.schemas.workspace import (
    WorkspaceCreateRequest,
    WorkspaceFileSaveRequest,
    WorkspaceInitFromSynthesisRequest,
)
from backend.services.code_synthesis_service import synthesize_ui_from_upload
from backend.tests.test_analysis_api_asgi import _encode_sample_image
from backend.workspace.config import WorkspaceConfig, load_workspace_config
from backend.workspace.fs_guard import (
    WorkspaceConflictError,
    WorkspaceLimitError,
    WorkspaceNotFoundError,
    WorkspaceSecurityError,
    WorkspaceValidationError,
)
from backend.workspace.storage import WorkspaceManager
from backend.workspace.synthesis_handoff import initialize_workspace_from_synthesis


class TestWorkspaceLifecycleAndFilesystemSecurity:
    """Verify project lifecycle, path safety, symlink escape defense, and atomic saves."""

    def test_project_lifecycle_and_reset_restore(self, tmp_path: Path) -> None:
        cfg = WorkspaceConfig(workspace_root_dir=tmp_path, max_projects=2)
        mgr = WorkspaceManager(cfg)

        p1 = mgr.create_project(WorkspaceCreateRequest(name="Empty Canvas", starter_template="blank"))
        assert p1.project.status == "empty"
        assert p1.project.file_count == 0

        p2 = mgr.create_project(WorkspaceCreateRequest(name="Starter HTML", starter_template="static_html"))
        assert p2.project.status == "active"
        assert p2.project.file_count == 2
        assert p2.project.previewable is True

        # Max projects limit enforced.
        with pytest.raises(WorkspaceLimitError, match="Maximum project limit"):
            mgr.create_project(WorkspaceCreateRequest(name="Third Project"))

        # List, rename, create empty folder, move file, reset, delete confirmation.
        listed = mgr.list_projects()
        assert listed.total_count == 2

        renamed = mgr.rename_project(p1.project.project_id, name="Renamed Lab", description="Updated notes")
        assert renamed.project.name == "Renamed Lab"

        mgr.create_entry(p1.project.project_id, rel_path="assets/icons", kind="folder")
        opened = mgr.create_entry(p1.project.project_id, rel_path="notes.md", kind="file", content="# Hello")
        assert opened.stats.folder_count >= 2
        assert opened.stats.file_count == 1

        moved = mgr.move_entry(p1.project.project_id, source_path="notes.md", dest_path="assets/notes.md")
        assert any(f.path == "assets/notes.md" for f in moved.files)

        with pytest.raises(WorkspaceValidationError, match="confirm=true"):
            mgr.reset_project(p1.project.project_id, confirm=False)
        reset_p1 = mgr.reset_project(p1.project.project_id, confirm=True)
        assert reset_p1.project.file_count == 0

        with pytest.raises(WorkspaceValidationError, match="confirm=true"):
            mgr.delete_project(p1.project.project_id, confirm=False)
        mgr.delete_project(p1.project.project_id, confirm=True)
        with pytest.raises(WorkspaceNotFoundError):
            mgr.open_project(p1.project.project_id)

    def test_filesystem_rejects_traversal_symlinks_unsupported_and_limits(self, tmp_path: Path) -> None:
        outside = tmp_path / "host_secret.txt"
        outside.write_text("SECRET_HOST_DATA", encoding="utf-8")

        ws_root = tmp_path / "ws"
        cfg = WorkspaceConfig(
            workspace_root_dir=ws_root,
            max_files_per_project=2,
            max_file_bytes=3000,
            max_workspace_bytes=4096,
        )
        mgr = WorkspaceManager(cfg)
        proj = mgr.create_project(WorkspaceCreateRequest(name="SecTest", starter_template="blank"))
        pid = proj.project.project_id

        for bad_path in ("../host_secret.txt", "/etc/passwd", "sub/../../escape.html", ".env", "a\\b.html", "C:a.html"):
            with pytest.raises(WorkspaceSecurityError) as exc_info:
                mgr.create_entry(pid, rel_path=bad_path, kind="file", content="hi")
            assert str(tmp_path) not in str(exc_info.value)

        with pytest.raises(WorkspaceValidationError, match="Unsupported file extension"):
            mgr.create_entry(pid, rel_path="run.py", kind="file", content="print(1)")

        # Symlink escape planted inside files dir must be rejected on read/open/save.
        files_root = ws_root / "projects" / pid / "files"
        os.symlink(outside, files_root / "leak.txt")
        with pytest.raises(WorkspaceSecurityError):
            mgr.read_file(pid, "leak.txt")
        with pytest.raises(WorkspaceSecurityError):
            mgr.open_project(pid)
        (files_root / "leak.txt").unlink()

        # File count, file size, total workspace size, and overwrite protections.
        mgr.create_entry(pid, rel_path="a.html", kind="file", content="a" * 2500)
        with pytest.raises(WorkspaceConflictError):
            mgr.create_entry(pid, rel_path="a.html", kind="file", content="new", overwrite=False)

        with pytest.raises(WorkspaceLimitError):
            mgr.create_entry(pid, rel_path="too_big.html", kind="file", content="x" * 3500)

        with pytest.raises(WorkspaceLimitError):
            mgr.create_entry(pid, rel_path="b.html", kind="file", content="b" * 2000)

        mgr.create_entry(pid, rel_path="b.html", kind="file", content="b" * 200)
        with pytest.raises(WorkspaceLimitError):
            mgr.create_entry(pid, rel_path="c.html", kind="file", content="c")

    def test_optimistic_concurrency_and_atomic_batch_save(self, tmp_path: Path) -> None:
        mgr = WorkspaceManager(WorkspaceConfig(workspace_root_dir=tmp_path, max_file_bytes=2048))
        proj = mgr.create_project(WorkspaceCreateRequest(name="EditorTest", starter_template="static_html"))
        pid = proj.project.project_id

        loaded = mgr.read_file(pid, "index.html")
        stale_hash = loaded.metadata.sha256

        # First save succeeds and advances sha256.
        updated = mgr.save_file(
            pid,
            WorkspaceFileSaveRequest(
                path="index.html",
                content="<!DOCTYPE html><html><body><main>Updated</main></body></html>",
                expected_sha256=stale_hash,
            ),
        )
        assert updated.metadata.sha256 != stale_hash

        # Second save with stale_hash fails with 409 Conflict.
        with pytest.raises(WorkspaceConflictError):
            mgr.save_file(
                pid,
                WorkspaceFileSaveRequest(
                    path="index.html",
                    content="<main>Overwrite</main>",
                    expected_sha256=stale_hash,
                ),
            )

        # Atomic batch save: if second file fails, first file must NOT be partially committed.
        before_css = mgr.read_file(pid, "styles.css").content
        with pytest.raises(WorkspaceLimitError):
            mgr.batch_save_files(
                pid,
                [
                    WorkspaceFileSaveRequest(path="styles.css", content="body { color: white; }"),
                    WorkspaceFileSaveRequest(path="index.html", content="x" * 3000),
                ],
            )
        assert mgr.read_file(pid, "styles.css").content == before_css


def test_project_count_is_owner_scoped_and_ignores_unrelated_entries(tmp_path: Path) -> None:
    root = tmp_path / "owner-scoped-workspaces"
    manager = WorkspaceManager(WorkspaceConfig(workspace_root_dir=root, max_projects=2))

    unrelated = root / "projects" / "empty-test-directory"
    unrelated.mkdir(parents=True)
    (root / ".meta" / "cache.json").write_text("{}", encoding="utf-8")
    (root / ".meta" / "proj_broken.json").write_text("{not-json", encoding="utf-8")
    (root / ".meta" / "proj_fixture.snapshot.json").write_text(
        json.dumps({"fixture": True}),
        encoding="utf-8",
    )

    new_user = "user-zero"
    listing = manager.list_projects(owner_id=new_user)
    assert listing.total_count == 0
    assert listing.max_projects == 2

    first = manager.create_project(
        WorkspaceCreateRequest(name="First"),
        owner_id=new_user,
    )
    assert first.project.project_id.startswith("proj_")
    assert manager.list_projects(owner_id=new_user).total_count == 1

    manager.create_project(
        WorkspaceCreateRequest(name="Other User Project"),
        owner_id="other-user",
    )
    assert manager.list_projects(owner_id=new_user).total_count == 1

    second = manager.create_project(
        WorkspaceCreateRequest(name="Second"),
        owner_id=new_user,
    )
    assert manager.list_projects(owner_id=new_user).total_count == 2

    with pytest.raises(WorkspaceLimitError, match="Maximum project limit"):
        manager.create_project(
            WorkspaceCreateRequest(name="Third"),
            owner_id=new_user,
        )

    assert manager.list_projects(owner_id="other-user").total_count == 1
    assert second.project.project_id.startswith("proj_")


def test_workspace_config_missing_override_uses_isolated_default(tmp_path: Path) -> None:
    config = load_workspace_config(environ={}, workspace_root_override=tmp_path / "configured")
    assert config.workspace_root_dir == tmp_path / "configured"
    assert config.max_projects == 20


def test_workspace_config_rejects_invalid_project_limit(tmp_path: Path) -> None:
    with pytest.raises(Exception):
        load_workspace_config(
            environ={"AETHERUI_MAX_PROJECTS": "not-a-number"},
            workspace_root_override=tmp_path / "configured",
        )


class TestPhase33SynthesisHandoff:
    """Verify authoritative revalidation and duplicate protection during synthesis handoff."""

    @pytest.mark.anyio
    async def test_synthesis_handoff_validates_independently_and_blocks_tampering(
        self,
        tmp_path: Path,
    ) -> None:
        settings = Settings(demo_mock_mode=True)
        mgr = WorkspaceManager(WorkspaceConfig(workspace_root_dir=tmp_path))
        synth = await synthesize_ui_from_upload(
            _encode_sample_image("PNG"),
            settings,
            options=SynthesisRequestOptions(
                target=SynthesisTarget(framework="html", styling_system="tailwind", typescript=False)
            ),
        )

        # 1. Valid handoff succeeds and detects duplicate re-imports.
        ws = initialize_workspace_from_synthesis(
            manager=mgr,
            request=WorkspaceInitFromSynthesisRequest(
                project_name="Synthesized UI",
                synthesis_result=synth,
            ),
            settings=settings,
        )
        assert ws.project.source_mode == "synthesis_mock"
        assert ws.project.has_synthesis_snapshot is True
        assert "index.html" in ws.file_mapping

        with pytest.raises(WorkspaceConflictError, match="already initialized"):
            initialize_workspace_from_synthesis(
                manager=mgr,
                request=WorkspaceInitFromSynthesisRequest(
                    project_name="Dup UI",
                    synthesis_result=synth,
                    allow_duplicate_import=False,
                ),
                settings=settings,
            )

        # 2. Tampered payload claiming validation.passed=True with <script> is rejected independently.
        unsafe_file = GeneratedCodeFile(
            path="index.html",
            file_type="html",
            source_code="<main><script>alert(1)</script></main>",
            byte_size=38,
            provenance="mock_simulated",
            ir_node_ids=["ir_root"],
            assumption_ids=[],
            validation_status="passed",
            findings=[],
        )
        tampered_synth = synth.model_copy(
            update={
                "files": [unsafe_file],
                "validation": CodeValidationReport(
                    passed=True,
                    total_files=1,
                    total_bytes=38,
                ),
            }
        )
        with pytest.raises(WorkspaceValidationError, match="failed independent Phase 4 security revalidation"):
            initialize_workspace_from_synthesis(
                manager=mgr,
                request=WorkspaceInitFromSynthesisRequest(
                    project_name="Tampered UI",
                    synthesis_result=tampered_synth,
                ),
                settings=settings,
            )

        # 3. Empty file list rejected.
        empty_synth = synth.model_copy(update={"files": []})
        with pytest.raises(WorkspaceValidationError, match="no generated files"):
            initialize_workspace_from_synthesis(
                manager=mgr,
                request=WorkspaceInitFromSynthesisRequest(
                    project_name="Empty",
                    synthesis_result=empty_synth,
                ),
                settings=settings,
            )
