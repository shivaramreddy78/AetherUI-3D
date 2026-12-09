"""Zero-execution static quality validation, change-bundle verification, and command discovery."""

from __future__ import annotations

import json
import posixpath
from pathlib import PurePosixPath

from backend.core.config import Settings
from backend.dev_intelligence.codebase_analyzer import analyze_workspace_codebase
from backend.dev_intelligence.context_collector import (
    WorkspaceContextBundle,
    collect_workspace_context,
    is_sensitive_path,
)
from backend.engines.code_validator import (
    _SECRET_PATTERNS,
    _STATEMENT_IMPORT_RE,
    _mask_js_comments_and_strings,
    validate_generated_bundle,
)
from backend.schemas.design_spec import DesignSpecIR, IRAccessibilityConstraints
from backend.schemas.dev_intelligence import (
    GeminiPlanFileChangeDraft,
    PlanValidationSummary,
    ProjectValidationResponse,
    StaticCheckResult,
)
from backend.schemas.synthesis import (
    CodeValidationFinding,
    GeminiGeneratedFileDraft,
)
from backend.workspace.fs_guard import (
    EDITABLE_EXTENSIONS,
    WorkspaceError,
    normalize_relative_path,
    validate_file_content,
)
from backend.workspace.preview_engine import _validate_and_scan_html_or_svg
from backend.workspace.storage import WorkspaceManager


def _empty_virtual_ir(bundle: WorkspaceContextBundle) -> DesignSpecIR:
    """Minimal schema-valid IR placeholder used strictly when delegating static checks."""
    return DesignSpecIR(
        image_format="PNG",
        canvas_width=1280,
        canvas_height=800,
        accessibility_constraints=IRAccessibilityConstraints(
            target_level="AA",
            min_normal_contrast_ratio=4.5,
            accessibility_score_measured=85,
        ),
        provenance="mock_simulated",
    )


def _resolve_virtual_relative_import(
    importer_path: str,
    spec: str,
    virtual_paths: set[str],
) -> bool:
    importer_dir = posixpath.dirname(importer_path)
    joined = posixpath.normpath(posixpath.join(importer_dir, spec))
    if joined.startswith("..") or joined.startswith("/"):
        return False
    candidates = [joined]
    if not PurePosixPath(joined).suffix:
        candidates.extend(
            [
                f"{joined}.tsx",
                f"{joined}.ts",
                f"{joined}.jsx",
                f"{joined}.js",
                f"{joined}.css",
                f"{joined}/index.tsx",
                f"{joined}/index.ts",
                f"{joined}/index.jsx",
                f"{joined}/index.js",
            ]
        )
    return any(c in virtual_paths for c in candidates)


def validate_proposed_changes(
    *,
    drafts: list[GeminiPlanFileChangeDraft],
    bundle: WorkspaceContextBundle,
    manager: WorkspaceManager,
    settings: Settings,
) -> tuple[dict[str, list[CodeValidationFinding]], PlanValidationSummary]:
    """Statically validate proposed multi-file changes BEFORE approval or disk application."""
    per_path_findings: dict[str, list[CodeValidationFinding]] = {}
    all_findings: list[CodeValidationFinding] = []
    virtual_files: dict[str, str] = {f.path: f.raw_content for f in bundle.files}
    seen_targets: set[str] = set()
    existing_paths = {f.path for f in bundle.files}

    # Build post-change virtual manifest cleanly first for relative import resolution.
    for draft in drafts:
        raw_p = draft.path.strip()
        if is_sensitive_path(raw_p):
            continue
        try:
            norm_p = normalize_relative_path(
                raw_p,
                is_folder=False,
                max_depth=manager.config.max_folder_depth,
            )
        except WorkspaceError:
            continue
        if draft.action == "delete":
            virtual_files.pop(norm_p, None)
        else:
            virtual_files[norm_p] = draft.proposed_content or ""

    virtual_paths = set(virtual_files.keys())
    ir_stub = _empty_virtual_ir(bundle)

    # Collect valid non-empty code drafts for combined single-pass validation.
    # For .js/.jsx, map validation-only extension aliases (.ts/.tsx) so full JS/JSX
    # lexical, subscript, and markup checks run cleanly without mutating code_validator.py.
    batch_candidates: list[tuple[str, GeminiGeneratedFileDraft]] = []
    validation_alias_to_real: dict[str, str] = {}
    ordered_norm_paths: list[str] = []

    for draft in drafts:
        findings: list[CodeValidationFinding] = []
        raw_path = draft.path.strip()

        is_traversal_or_abs = (
            raw_path.startswith(("/", "\\"))
            or "\\" in raw_path
            or ":" in raw_path
            or ".." in raw_path.split("/")
        )
        if not is_traversal_or_abs and is_sensitive_path(raw_path):
            findings.append(
                CodeValidationFinding(
                    rule_id="SENSITIVE_PATH_FORBIDDEN",
                    category="path_safety",
                    severity="error",
                    path=raw_path[:128] or "(invalid)",
                    message="AI plans cannot create, modify, or delete secret/hidden/env files.",
                )
            )
            per_path_findings[raw_path] = findings
            all_findings.extend(findings)
            continue

        try:
            norm_path = normalize_relative_path(
                raw_path,
                is_folder=False,
                max_depth=manager.config.max_folder_depth,
            )
        except WorkspaceError as exc:
            findings.append(
                CodeValidationFinding(
                    rule_id="INVALID_WORKSPACE_PATH",
                    category="path_safety",
                    severity="error",
                    path=raw_path[:128] or "(invalid)",
                    message=str(exc),
                )
            )
            per_path_findings[raw_path] = findings
            all_findings.extend(findings)
            continue

        if norm_path.lower() in seen_targets:
            findings.append(
                CodeValidationFinding(
                    rule_id="DUPLICATE_CHANGE_PATH",
                    category="path_safety",
                    severity="error",
                    path=norm_path,
                    message=f"Duplicate change operation targeting '{norm_path}'.",
                )
            )
        seen_targets.add(norm_path.lower())

        ext = PurePosixPath(norm_path).suffix.lower()
        if ext not in EDITABLE_EXTENSIONS:
            findings.append(
                CodeValidationFinding(
                    rule_id="UNSUPPORTED_EXTENSION",
                    category="path_safety",
                    severity="error",
                    path=norm_path,
                    message=f"Extension '{ext}' is not editable in Phase 5 plans.",
                )
            )

        if draft.action == "create" and norm_path in existing_paths:
            findings.append(
                CodeValidationFinding(
                    rule_id="CREATE_CONFLICT_EXISTS",
                    category="path_safety",
                    severity="error",
                    path=norm_path,
                    message=f"Cannot create '{norm_path}' because the file already exists.",
                )
            )
        elif draft.action in {"modify", "delete"} and norm_path not in existing_paths:
            findings.append(
                CodeValidationFinding(
                    rule_id="TARGET_FILE_MISSING",
                    category="path_safety",
                    severity="error",
                    path=norm_path,
                    message=f"Cannot {draft.action} '{norm_path}' because it does not exist.",
                )
            )

        if draft.action != "delete":
            content = draft.proposed_content
            if content is None:
                findings.append(
                    CodeValidationFinding(
                        rule_id="MISSING_PROPOSED_CONTENT",
                        category="bundle_limit",
                        severity="error",
                        path=norm_path,
                        message=f"Action '{draft.action}' requires non-null proposed_content.",
                    )
                )
            else:
                try:
                    validate_file_content(
                        norm_path,
                        content,
                        max_file_bytes=manager.config.max_file_bytes,
                    )
                except WorkspaceError as exc:
                    findings.append(
                        CodeValidationFinding(
                            rule_id="CONTENT_LIMIT_OR_BINARY_ERROR",
                            category="bundle_limit",
                            severity="error",
                            path=norm_path,
                            message=str(exc),
                        )
                    )

                for sec_msg, sec_pat in _SECRET_PATTERNS:
                    if sec_pat.search(content):
                        findings.append(
                            CodeValidationFinding(
                                rule_id="SECRET_PATTERN_DETECTED",
                                category="secret_screening",
                                severity="error",
                                path=norm_path,
                                message=sec_msg,
                            )
                        )

                if ext in {".html", ".css", ".ts", ".tsx", ".js", ".jsx"} and content.strip():
                    if ext == ".js":
                        val_path = f"{norm_path}.ts"
                        val_ftype = "ts"
                    elif ext == ".jsx":
                        val_path = f"{norm_path}.tsx"
                        val_ftype = "tsx"
                    else:
                        val_path = norm_path
                        val_ftype = ext.lstrip(".")
                    validation_alias_to_real[val_path] = norm_path
                    batch_candidates.append(
                        (
                            norm_path,
                            GeminiGeneratedFileDraft(
                                path=val_path,
                                file_type=val_ftype,  # type: ignore[arg-type]
                                source_code=content,
                            ),
                        )
                    )
                elif ext == ".json":
                    try:
                        json.loads(content)
                    except json.JSONDecodeError as exc:
                        findings.append(
                            CodeValidationFinding(
                                rule_id="INVALID_JSON_SYNTAX",
                                category="bundle_limit",
                                severity="error",
                                path=norm_path,
                                line_hint=exc.lineno,
                                message=f"Invalid JSON syntax: {exc.msg}",
                            )
                        )
                elif ext == ".svg":
                    svg_scan = _validate_and_scan_html_or_svg(
                        content=content,
                        path_label=norm_path,
                        svg_only=True,
                    )
                    findings.extend(svg_scan.findings)

        per_path_findings[norm_path] = findings
        ordered_norm_paths.append(norm_path)

    # Execute static bundle validation in chunks bounded by settings.max_synthesis_files / bytes
    # (normally a single pass for <= max_synthesis_files) while preserving exact per-file findings.
    if batch_candidates:
        max_chunk_files = max(1, settings.max_synthesis_files)
        max_chunk_bytes = max(1024, settings.max_synthesis_total_bytes)
        chunks: list[list[tuple[str, GeminiGeneratedFileDraft]]] = []
        current_chunk: list[tuple[str, GeminiGeneratedFileDraft]] = []
        current_bytes = 0
        for item in batch_candidates:
            item_bytes = len(item[1].source_code.encode("utf-8"))
            if current_chunk and (
                len(current_chunk) >= max_chunk_files or current_bytes + item_bytes > max_chunk_bytes
            ):
                chunks.append(current_chunk)
                current_chunk = []
                current_bytes = 0
            current_chunk.append(item)
            current_bytes += item_bytes
        if current_chunk:
            chunks.append(current_chunk)

        for chunk in chunks:
            validated_objs, _ = validate_generated_bundle(
                drafts=[draft_obj for _, draft_obj in chunk],
                file_provenance="mock_simulated",
                ir=ir_stub,
                settings=settings,
            )
            source_by_real_path = {real_p: draft_obj.source_code for real_p, draft_obj in chunk}
            for vfile in validated_objs:
                real_path = validation_alias_to_real.get(vfile.path, vfile.path)
                target_list = per_path_findings.setdefault(real_path, [])
                raw_source = source_by_real_path.get(real_path, "")
                for item in vfile.findings:
                    if item.rule_id in {"MAX_FILES_EXCEEDED", "BUNDLE_TOO_LARGE", "FILE_TOO_LARGE"}:
                        continue
                    if item.rule_id == "UNRESOLVED_LOCAL_IMPORT" and raw_source:
                        comment_free = _mask_js_comments_and_strings(raw_source, mask_strings=False)
                        all_resolved = True
                        for imp_m in _STATEMENT_IMPORT_RE.finditer(comment_free):
                            spec = imp_m.group(2).strip()
                            if (spec.startswith("./") or spec.startswith("../")) and not _resolve_virtual_relative_import(
                                real_path, spec, virtual_paths
                            ):
                                all_resolved = False
                                break
                        if all_resolved:
                            continue
                    # Re-map validation alias path back to real workspace relative path cleanly.
                    remapped = (
                        item.model_copy(update={"path": real_path})
                        if item.path != real_path
                        else item
                    )
                    target_list.append(remapped)

    for norm_path in ordered_norm_paths:
        all_findings.extend(per_path_findings.get(norm_path, []))

    # Check total projected workspace file count and byte quota
    projected_total_bytes = sum(len(text.encode("utf-8")) for text in virtual_files.values())
    if len(virtual_files) > manager.config.max_files_per_project:
        all_findings.append(
            CodeValidationFinding(
                rule_id="WORKSPACE_FILE_LIMIT",
                category="bundle_limit",
                severity="error",
                path="(workspace)",
                message=f"Projected file count ({len(virtual_files)}) exceeds workspace limit ({manager.config.max_files_per_project}).",
            )
        )
    if projected_total_bytes > manager.config.max_workspace_bytes:
        all_findings.append(
            CodeValidationFinding(
                rule_id="WORKSPACE_BYTE_LIMIT",
                category="bundle_limit",
                severity="error",
                path="(workspace)",
                message=f"Projected size ({projected_total_bytes} B) exceeds workspace limit ({manager.config.max_workspace_bytes} B).",
            )
        )

    err_count = sum(1 for f in all_findings if f.severity == "error")
    warn_count = sum(1 for f in all_findings if f.severity == "warning")
    summary = PlanValidationSummary(
        passed=err_count == 0,
        error_count=err_count,
        warning_count=warn_count,
        findings=all_findings[:50],
    )
    return per_path_findings, summary


def validate_workspace_project(
    manager: WorkspaceManager,
    project_id: str,
) -> ProjectValidationResponse:
    """Discover project types/commands and run safe zero-execution validation checks."""
    bundle = collect_workspace_context(manager, project_id)
    analysis = analyze_workspace_codebase(bundle)

    detected_types: list[str] = list(analysis["detected_stack"])  # type: ignore[arg-type]
    discovered_commands: list[str] = []
    checks: list[StaticCheckResult] = []
    check_seq = 0

    def next_id() -> str:
        nonlocal check_seq
        check_seq += 1
        return f"chk_{check_seq:03d}"

    # Discover package.json scripts safely via json.loads (never executed)
    for f in bundle.files:
        if f.path == "package.json":
            try:
                pkg = json.loads(f.raw_content)
                scripts = pkg.get("scripts") if isinstance(pkg, dict) else None
                if isinstance(scripts, dict):
                    for script_name, cmd in sorted(scripts.items()):
                        if isinstance(cmd, str):
                            discovered_commands.append(f"npm run {script_name}  # {cmd[:80]}")
            except json.JSONDecodeError:
                pass

    if any(f.extension == ".html" for f in bundle.files) and not discovered_commands:
        discovered_commands.append("Isolated Phase 4 Static Preview (POST /api/v1/workspaces/{id}/preview)")

    # Translate codebase diagnostics into categorized static quality checks
    diagnostics = analysis["diagnostics"]  # type: ignore[assignment]
    for diag in diagnostics:
        cat_map = {
            "config_consistency": "config",
            "missing_dependency": "dependency",
            "circular_dependency": "dependency",
            "security_hygiene": "security",
            "architecture": "accessibility",
            "duplicate_or_suspicious": "syntax",
            "technical_debt": "syntax",
            "unsupported_language": "config",
        }
        status = "failed" if diag.severity == "error" else "warning"
        checks.append(
            StaticCheckResult(
                check_id=next_id(),
                name=diag.category.replace("_", " ").title(),
                category=cat_map.get(diag.category, "syntax"),  # type: ignore[arg-type]
                status=status,
                path=diag.path,
                details=diag.message,
            )
        )

    if not any(c.status == "failed" for c in checks):
        checks.append(
            StaticCheckResult(
                check_id=next_id(),
                name="Static Syntax & Structural Baseline",
                category="syntax",
                status="passed",
                path=None,
                details=f"Scanned {len(bundle.files)} workspace file(s) with zero syntax or configuration blockers.",
            )
        )

    # Mandatory zero-execution policy check
    checks.append(
        StaticCheckResult(
            check_id=next_id(),
            name="Restricted Command Execution Boundary",
            category="execution_policy",
            status="skipped_disabled",
            path=None,
            details=(
                "Arbitrary shell, Node, Vite, TypeScript compiler, or Python test execution is disabled "
                "inside Phase 5 API requests to preserve zero-RCE guarantees."
            ),
            command_hint=discovered_commands[0] if discovered_commands else None,
        )
    )

    err_count = sum(1 for c in checks if c.status == "failed")
    warn_count = sum(1 for c in checks if c.status == "warning")
    overall = "failed" if err_count > 0 else ("warnings" if warn_count > 0 else "passed")

    return ProjectValidationResponse(
        project_id=bundle.project_id,
        project_revision=bundle.project_revision,
        overall_status=overall,
        detected_project_types=detected_types,
        discovered_commands=discovered_commands,
        execution_boundary_note=(
            "Phase 5 validation performs zero-execution static syntax, import-graph, CSS/HTML, "
            "secret-hygiene, and JSON config verification only."
        ),
        checks=checks,
        error_count=err_count,
        warning_count=warn_count,
    )
