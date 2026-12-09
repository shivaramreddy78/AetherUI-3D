"""Phase 7 regression tests for async responsiveness, storage caching/locks, corruption handling, and multi-file validation."""

from __future__ import annotations

import asyncio
import hashlib
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from backend.core.config import Settings
from backend.dev_intelligence.changeset_manager import ChangePlanStore
from backend.dev_intelligence.context_collector import collect_workspace_context
from backend.dev_intelligence.dev_service import (
    apply_development_plan_workflow,
    create_development_plan_workflow,
    list_project_plans_workflow,
    rollback_development_plan_workflow,
)
from backend.dev_intelligence.quality_validator import validate_proposed_changes
from backend.main import create_app
from backend.schemas.dev_intelligence import (
    GeminiPlanFileChangeDraft,
    PlanApprovalRequest,
    PlanCreateRequest,
    RollbackRequest,
)
from backend.schemas.workspace import (
    WorkspaceCreateRequest,
    WorkspaceFileSaveRequest,
)
from backend.tests.test_workspace_preview_and_api_asgi import _asgi_json
from backend.workspace.config import WorkspaceConfig
from backend.workspace.fs_guard import (
    WorkspaceConflictError,
    WorkspaceNotFoundError,
    WorkspaceSecurityError,
    WorkspaceValidationError,
)
from backend.workspace.preview_engine import build_isolated_preview
from backend.workspace.storage import WorkspaceManager


def _make_config(tmp_path: Path, **overrides: int) -> WorkspaceConfig:
    return WorkspaceConfig(workspace_root_dir=tmp_path, **overrides)


def _seed_project(manager: WorkspaceManager, name: str, *, num_styles: int = 4) -> str:
    files = {
        "index.html": (
            "<!doctype html><html><head>"
            + "".join(f'<link rel="stylesheet" href="styles/s{i}.css">' for i in range(num_styles))
            + '</head><body><main><h1>Test</h1><img src="assets/logo.svg" alt="logo"></main></body></html>'
        ),
        "assets/logo.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/></svg>',
        "src/app.ts": "export const hello = 'world';\n",
    }
    for i in range(num_styles):
        files[f"styles/s{i}.css"] = f".c{i} {{ color: #e2e8f0; }}\n"
    created = manager.create_project(
        WorkspaceCreateRequest(name=name, starter_template="blank"),
        initial_files=files,
    )
    return created.project.project_id


@pytest.mark.anyio
async def test_asgi_event_loop_responsiveness_and_concurrent_requests(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, max_projects=25, workspace_rate_limit_rpm=500)
    mgr = WorkspaceManager(cfg)
    pids = [_seed_project(mgr, f"Proj {i}", num_styles=8) for i in range(10)]
    target_pid = pids[0]

    settings = Settings(demo_mock_mode=True, rate_limit_rpm=500)
    app = create_app(settings=settings, workspace_config=cfg)

    # Warm up threadpool cleanly
    st_warm, _, body_warm = await _asgi_json(app, "GET", "/api/v1/health")
    assert st_warm == 200
    assert body_warm["status"] == "ok"

    # Measure asyncio heartbeat lag while concurrent workspace + preview + dev validation run
    lags: list[float] = []
    stop = False

    async def ticker() -> None:
        while not stop:
            t0 = time.perf_counter()
            await asyncio.sleep(0.005)
            lags.append((time.perf_counter() - t0 - 0.005) * 1000.0)

    ticker_task = asyncio.create_task(ticker())
    await asyncio.sleep(0.02)
    try:
        results = await asyncio.gather(
            _asgi_json(app, "GET", "/api/v1/workspaces"),
            _asgi_json(app, "GET", f"/api/v1/workspaces/{target_pid}"),
            _asgi_json(app, "POST", f"/api/v1/workspaces/{target_pid}/preview"),
            _asgi_json(app, "POST", f"/api/v1/workspaces/{target_pid}/dev/validate"),
            _asgi_json(app, "GET", "/api/v1/health"),
        )
    finally:
        await asyncio.sleep(0.02)
        stop = True
        await ticker_task

    for status, _, _ in results:
        assert status == 200
    # Pure I/O workspace list & preview stay off the event loop; GIL contention during simultaneous AST/regex
    # remains bounded well below single-threaded synchronous stalls (>60-120ms baseline).
    assert max(lags) < 40.0


@pytest.mark.anyio
async def test_asgi_correlation_and_timing_headers(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    app = create_app(settings=Settings(demo_mock_mode=True), workspace_config=cfg)

    headers_out: dict[bytes, bytes] = {}
    status_code = 0
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "path": "/api/v1/health",
        "raw_path": b"/api/v1/health",
        "query_string": b"",
        "headers": [(b"host", b"testserver"), (b"x-request-id", b"trace-phase7-001")],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg: dict[str, object]) -> None:
        nonlocal status_code, headers_out
        if msg["type"] == "http.response.start":
            status_code = int(msg["status"])  # type: ignore[arg-type]
            headers_out = dict(msg["headers"])  # type: ignore[arg-type]

    await app(scope, receive, send)
    assert status_code == 200
    assert headers_out[b"x-request-id"] == b"trace-phase7-001"
    assert float(headers_out[b"x-response-time-ms"].decode("ascii")) >= 0.0


def test_storage_hash_consistency_cache_invalidation_and_lock_cleanup(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    mgr = WorkspaceManager(cfg)
    pid = _seed_project(mgr, "Hash Consistency", num_styles=2)

    opened_1 = mgr.open_project(pid)
    hashes_1 = {f.path: f.sha256 for f in opened_1.files}
    assert hashes_1["src/app.ts"] == hashlib.sha256(b"export const hello = 'world';\n").hexdigest()

    # list_projects skips hashing yet preserves exact file_count, total_bytes, previewable
    listed = mgr.list_projects()
    assert listed.total_count == 1
    assert listed.projects[0].file_count == opened_1.project.file_count
    assert listed.projects[0].total_bytes == opened_1.project.total_bytes
    assert listed.projects[0].previewable is True

    # save_file & batch_save_files compute identical SHA-256 directly from saved buffer
    saved = mgr.save_file(
        pid,
        WorkspaceFileSaveRequest(
            path="src/app.ts",
            content="export const hello = 'updated';\n",
            expected_sha256=hashes_1["src/app.ts"],
        ),
    )
    expected_updated = hashlib.sha256(b"export const hello = 'updated';\n").hexdigest()
    assert saved.metadata.sha256 == expected_updated

    # Optimistic conflict on stale hash must still trigger 409 conflict
    with pytest.raises(WorkspaceConflictError):
        mgr.save_file(
            pid,
            WorkspaceFileSaveRequest(
                path="src/app.ts",
                content="export const conflict = true;\n",
                expected_sha256=hashes_1["src/app.ts"],
            ),
        )

    batch_res = mgr.batch_save_files(
        pid,
        [
            WorkspaceFileSaveRequest(
                path="styles/s0.css",
                content=".c0 { color: #38bdf8; }\n",
                expected_sha256=hashes_1["styles/s0.css"],
            ),
            WorkspaceFileSaveRequest(
                path="src/app.ts",
                content="export const hello = 'batch';\n",
                expected_sha256=expected_updated,
            ),
        ],
    )
    assert len(batch_res.saved_files) == 2
    batch_by_path = {f.path: f.sha256 for f in batch_res.saved_files}
    assert batch_by_path["src/app.ts"] == hashlib.sha256(b"export const hello = 'batch';\n").hexdigest()
    assert batch_res.project.revision >= 3

    # 1. Normal external edit must never use stale hashes
    ext_target = mgr._files_root(pid) / "src" / "app.ts"
    ext_content = "export const external = 123456;\n"
    ext_target.write_text(ext_content, encoding="utf-8")
    ext_hash = hashlib.sha256(ext_content.encode("utf-8")).hexdigest()
    assert {f.path: f.sha256 for f in mgr.open_project(pid).files}["src/app.ts"] == ext_hash
    assert mgr.read_file(pid, "src/app.ts").metadata.sha256 == ext_hash

    # 2. Same-size external in-place modification invalidates old hash immediately
    same_size_v1 = "export const external = 654321;\n"
    assert len(same_size_v1.encode("utf-8")) == len(ext_content.encode("utf-8"))
    ext_target.write_text(same_size_v1, encoding="utf-8")
    same_size_v1_hash = hashlib.sha256(same_size_v1.encode("utf-8")).hexdigest()
    assert {f.path: f.sha256 for f in mgr.open_project(pid).files}["src/app.ts"] == same_size_v1_hash

    # 3. Same-size in-place modification WITH preserved inode + (atime_ns, mtime_ns) via os.utime
    # must NOT return stale hashes OR bypass optimistic save/batch_save conflict checks!
    stat_before = ext_target.stat()
    same_size_v2 = "export const external = 999999;\n"
    assert len(same_size_v2.encode("utf-8")) == len(same_size_v1.encode("utf-8"))
    with open(ext_target, "w", encoding="utf-8") as handle:
        handle.write(same_size_v2)
    os.utime(ext_target, ns=(stat_before.st_atime_ns, stat_before.st_mtime_ns))
    stat_after = ext_target.stat()
    assert stat_after.st_ino == stat_before.st_ino
    assert stat_after.st_size == stat_before.st_size
    assert stat_after.st_mtime_ns == stat_before.st_mtime_ns

    same_size_v2_hash = hashlib.sha256(same_size_v2.encode("utf-8")).hexdigest()
    assert {f.path: f.sha256 for f in mgr.open_project(pid).files}["src/app.ts"] == same_size_v2_hash
    assert mgr.read_file(pid, "src/app.ts").metadata.sha256 == same_size_v2_hash

    with pytest.raises(WorkspaceConflictError):
        mgr.save_file(
            pid,
            WorkspaceFileSaveRequest(
                path="src/app.ts",
                content="export const should_conflict = true;\n",
                expected_sha256=same_size_v1_hash,
            ),
        )

    with pytest.raises(WorkspaceConflictError):
        mgr.batch_save_files(
            pid,
            [
                WorkspaceFileSaveRequest(
                    path="src/app.ts",
                    content="export const batch_conflict = true;\n",
                    expected_sha256=same_size_v1_hash,
                )
            ],
        )

    # Delete project cleans per-project lock and recreated project cannot reuse stale entries
    assert pid in mgr._project_locks
    mgr.delete_project(pid, confirm=True)
    assert pid not in mgr._project_locks

    recreated_pid = _seed_project(mgr, "Recreated Project", num_styles=1)
    assert recreated_pid != pid
    recreated_opened = mgr.open_project(recreated_pid)
    assert {f.path: f.sha256 for f in recreated_opened.files}["src/app.ts"] == hashlib.sha256(
        b"export const hello = 'world';\n"
    ).hexdigest()


def test_corrupted_manifest_and_dev_plans_preserve_evidence(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    mgr = WorkspaceManager(cfg)
    healthy_pid = _seed_project(mgr, "Healthy Project", num_styles=1)
    broken_pid = _seed_project(mgr, "Broken Project", num_styles=1)

    # Corrupt broken_pid's manifest on disk intentionally
    broken_meta = mgr._meta_path(broken_pid)
    corrupt_payload = "{corrupted_json_prefix: true"
    broken_meta.write_text(corrupt_payload, encoding="utf-8")

    # list_projects skips corrupted entry cleanly while preserving broken file intact
    listed = mgr.list_projects()
    assert [p.project_id for p in listed.projects] == [healthy_pid]
    assert broken_meta.read_text(encoding="utf-8") == corrupt_payload

    # open_project raises actionable WorkspaceValidationError (422), never deleting file
    with pytest.raises(WorkspaceValidationError, match="corrupted"):
        mgr.open_project(broken_pid)
    assert broken_meta.read_text(encoding="utf-8") == corrupt_payload

    # Corrupt .dev_plans file for healthy_pid similarly raises WorkspaceValidationError without data loss
    plans_path = ChangePlanStore(mgr)._project_plans_path(healthy_pid)
    plans_path.write_text("[{broken json", encoding="utf-8")
    with pytest.raises(WorkspaceValidationError, match="corrupted"):
        list_project_plans_workflow(manager=mgr, project_id=healthy_pid)
    assert plans_path.read_text(encoding="utf-8") == "[{broken json"

    # Confirmed deletion can still remove corrupted workspace cleanly
    mgr.delete_project(broken_pid, confirm=True)
    assert not broken_meta.exists()


def test_symlink_rejection_in_summary_scan_and_preview(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    mgr = WorkspaceManager(cfg)
    pid = _seed_project(mgr, "Symlink Check", num_styles=1)

    outside = tmp_path / "secret_outside.txt"
    outside.write_text("TOP_SECRET", encoding="utf-8")
    symlink_path = mgr._files_root(pid) / "escape.css"
    symlink_path.symlink_to(outside)

    with pytest.raises(WorkspaceSecurityError):
        mgr.list_projects()
    with pytest.raises(WorkspaceSecurityError):
        build_isolated_preview(manager=mgr, project_id=pid)


def test_concurrent_reads_saves_previews_and_deletion_are_thread_safe(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, max_projects=10)
    mgr = WorkspaceManager(cfg)
    pid = _seed_project(mgr, "Concurrent Target", num_styles=3)
    other_pid = _seed_project(mgr, "Delete Race Target", num_styles=2)

    errors: list[Exception] = []

    def worker_save(idx: int) -> None:
        try:
            mgr.save_file(
                pid,
                WorkspaceFileSaveRequest(
                    path="src/app.ts",
                    content=f"export const v = {idx};\n",
                ),
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def worker_read_preview(idx: int) -> None:
        try:
            mgr.read_file(pid, "src/app.ts")
            build_isolated_preview(manager=mgr, project_id=pid)
            mgr.list_projects()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def worker_delete_or_read(idx: int) -> None:
        try:
            if idx == 0:
                mgr.delete_project(other_pid, confirm=True)
            else:
                try:
                    mgr.open_project(other_pid)
                except WorkspaceNotFoundError:
                    pass
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = []
        for i in range(12):
            futs.append(pool.submit(worker_save, i))
            futs.append(pool.submit(worker_read_preview, i))
            futs.append(pool.submit(worker_delete_or_read, i))
        for fut in futs:
            fut.result()

    assert errors == []


def test_multifile_validation_imports_js_jsx_parity_and_per_file_attribution(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    mgr = WorkspaceManager(cfg)
    pid = _seed_project(mgr, "Multi File Val", num_styles=1)
    bundle = collect_workspace_context(mgr, pid)
    settings = Settings(demo_mock_mode=True)

    drafts = [
        GeminiPlanFileChangeDraft(
            action="create",
            path="src/Button.jsx",
            proposed_content=(
                "import React from 'react';\n"
                "import { helper } from './helper';\n"
                "export function Button() { return <button type='button'>{helper()}</button>; }\n"
            ),
            summary="Safe JSX button resolving local .js helper",
        ),
        GeminiPlanFileChangeDraft(
            action="create",
            path="src/helper.js",
            proposed_content="export function helper() { return 'ok'; }\n",
            summary="Safe JS helper",
        ),
        GeminiPlanFileChangeDraft(
            action="create",
            path="src/bad.js",
            proposed_content="export function run(x) { return el['innerHTML'] = eval(x); }\n",
            summary="Unsafe JS sinks must fail",
        ),
        GeminiPlanFileChangeDraft(
            action="modify",
            path="styles/s0.css",
            proposed_content="body { background-image: url(https://evil.example/a.png); }\n",
            summary="Unsafe external CSS URL must fail",
        ),
    ]

    per_path, summary = validate_proposed_changes(
        drafts=drafts,
        bundle=bundle,
        manager=mgr,
        settings=settings,
    )
    assert summary.passed is False
    # Safe JSX + JS drafts importing each other must have zero errors!
    assert [f for f in per_path["src/Button.jsx"] if f.severity == "error"] == []
    assert [f for f in per_path["src/helper.js"] if f.severity == "error"] == []
    # Unsafe .js and .css drafts receive exact per-file findings with real paths!
    bad_js_rules = {f.rule_id for f in per_path["src/bad.js"]}
    assert "JS_EVAL" in bad_js_rules or "DOM_SUBSCRIPT_SINK" in bad_js_rules
    assert all(f.path == "src/bad.js" for f in per_path["src/bad.js"])
    bad_css_rules = {f.rule_id for f in per_path["styles/s0.css"]}
    assert "EXTERNAL_URL_BLOCKED" in bad_css_rules
    assert all(f.path == "styles/s0.css" for f in per_path["styles/s0.css"])


def test_phase5_plan_apply_and_rollback_preserve_integrity_after_phase7_edits(tmp_path: Path) -> None:
    async def _run() -> None:
        cfg = _make_config(tmp_path)
        mgr = WorkspaceManager(cfg)
        pid = mgr.create_project(
            WorkspaceCreateRequest(name="Plan Tx", starter_template="static_html")
        ).project.project_id
        orig_html = mgr.read_file(pid, "index.html").content
        settings = Settings(demo_mock_mode=True)
        from backend.ai.mock_provider import MockAIProvider

        plan = await create_development_plan_workflow(
            manager=mgr,
            project_id=pid,
            request=PlanCreateRequest(goal="Add pricing section"),
            settings=settings,
            provider=MockAIProvider(),
        )
        applied = apply_development_plan_workflow(
            manager=mgr,
            project_id=pid,
            plan_id=plan.plan_id,
            approval=PlanApprovalRequest(approve=True),
        )
        assert applied.plan_status == "applied"
        assert mgr.open_project(pid).project.revision > 1

        rolled = rollback_development_plan_workflow(
            manager=mgr,
            project_id=pid,
            plan_id=plan.plan_id,
            request=RollbackRequest(confirm=True),
        )
        assert rolled.plan_status == "rolled_back"
        assert mgr.read_file(pid, "index.html").content == orig_html

    asyncio.run(_run())
