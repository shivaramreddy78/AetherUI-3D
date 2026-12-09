"""Language-aware static codebase intelligence, dependency graph, and diagnostic engine."""

from __future__ import annotations

import ast
import hashlib
import json
import posixpath
import re
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import PurePosixPath

from backend.dev_intelligence.context_collector import (
    CollectedWorkspaceFile,
    WorkspaceContextBundle,
)
from backend.engines.code_validator import (
    _check_balanced_delimiters,
    _check_css_content,
    _mask_js_comments_and_strings,
    _resolve_relative_import,
)
from backend.schemas.dev_intelligence import (
    CodebaseDiagnostic,
    DependencyEdge,
    ProjectFileInsight,
)
from backend.workspace.fs_guard import LANGUAGE_BY_EXT

_JS_IMPORT_RE = re.compile(
    r"""(?:^|[;\n}])\s*(?:import|export)\s+(?:type\s+)?(?:[A-Za-z0-9_$,\s*{}:*]+\s+from\s+)?(['"])([^'"]+)\1""",
    re.MULTILINE,
)
_JS_SYMBOL_RE = re.compile(
    r"""\b(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:function|class|interface|type)\s+([A-Za-z_][A-Za-z0-9_]*)\b|\bexport\s+const\s+([A-Za-z_][A-Za-z0-9_]*)\b"""
)
_JS_EXPORT_RE = re.compile(
    r"""\bexport\s+(?:default\s+)?(?:async\s+)?(?:function|const|let|var|class|interface|type)\s+([A-Za-z_][A-Za-z0-9_]*)\b"""
)
_CSS_IMPORT_RE = re.compile(r"""@import\s+(?:url\s*\(\s*)?['"]([^'"]+)['"]""", re.IGNORECASE)
_TECH_DEBT_RE = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b")


class _StructureHTMLParser(HTMLParser):
    """Extract links, scripts, assets, semantic landmarks, and duplicate IDs via stdlib HTMLParser."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stylesheets: list[str] = []
        self.scripts: list[str] = []
        self.images: list[str] = []
        self.inline_handlers: int = 0
        self.inline_scripts: int = 0
        self.has_title: bool = False
        self.has_main: bool = False
        self.seen_ids: set[str] = set()
        self.duplicate_ids: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "").strip() for k, v in attrs}
        if tag_l == "title":
            self.has_title = True
        elif tag_l == "main":
            self.has_main = True
        elif tag_l == "link" and attr_map.get("rel", "").lower() == "stylesheet":
            href = attr_map.get("href", "")
            if href:
                self.stylesheets.append(href)
        elif tag_l == "script":
            src = attr_map.get("src", "")
            if src:
                self.scripts.append(src)
            else:
                self.inline_scripts += 1
        elif tag_l == "img":
            src = attr_map.get("src", "")
            if src and not src.lower().startswith("data:"):
                self.images.append(src)

        elem_id = attr_map.get("id", "")
        if elem_id:
            if elem_id in self.seen_ids and elem_id not in self.duplicate_ids:
                self.duplicate_ids.append(elem_id)
            self.seen_ids.add(elem_id)

        for attr_name in attr_map:
            if attr_name.startswith("on"):
                self.inline_handlers += 1


def _resolve_relative_asset_path(source_path: str, ref: str, known_paths: set[str]) -> str | None:
    cleaned = ref.split("#", 1)[0].split("?", 1)[0].strip()
    if not cleaned:
        return None
    if cleaned.lower().startswith(("http://", "https://", "//", "data:", "blob:")):
        return None
    base = posixpath.dirname(source_path)
    joined = posixpath.normpath(posixpath.join(base, cleaned))
    if joined.startswith("..") or joined.startswith("/"):
        return None
    if joined in known_paths:
        return joined
    for suffix in (".tsx", ".ts", ".jsx", ".js", ".css", ".html"):
        if f"{joined}{suffix}" in known_paths:
            return f"{joined}{suffix}"
    return None


def _resolve_js_module(source_path: str, spec: str, known_paths: set[str]) -> str | None:
    base = posixpath.dirname(source_path)
    joined = posixpath.normpath(posixpath.join(base, spec))
    if joined.startswith("..") or joined.startswith("/"):
        return None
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
    for cand in candidates:
        if cand in known_paths:
            return cand
    return None


def _detect_cycles(edges: list[DependencyEdge]) -> list[list[str]]:
    """Find directed cycles among resolved workspace dependency edges deterministically."""
    adj: dict[str, list[str]] = defaultdict(list)
    nodes: set[str] = set()
    for e in edges:
        if e.resolved_path and e.resolved_path != e.source_path:
            adj[e.source_path].append(e.resolved_path)
            nodes.add(e.source_path)
            nodes.add(e.resolved_path)

    state: dict[str, int] = {}  # 0/absent=unvisited, 1=visiting, 2=done
    stack: list[str] = []
    cycles: list[list[str]] = []
    seen_cycle_keys: set[tuple[str, ...]] = set()

    def dfs(u: str) -> None:
        state[u] = 1
        stack.append(u)
        for v in sorted(set(adj.get(u, []))):
            st = state.get(v, 0)
            if st == 0:
                dfs(v)
            elif st == 1 and v in stack:
                idx = stack.index(v)
                cyc = stack[idx:] + [v]
                canonical = tuple(sorted(set(cyc)))
                if canonical not in seen_cycle_keys:
                    seen_cycle_keys.add(canonical)
                    cycles.append(cyc)
        stack.pop()
        state[u] = 2

    for n in sorted(nodes):
        if state.get(n, 0) == 0:
            dfs(n)
    return cycles


def analyze_workspace_codebase(bundle: WorkspaceContextBundle) -> dict[str, object]:
    """Perform multi-language static analysis, dependency graphing, and architecture identification."""
    known_paths = {f.path for f in bundle.files}
    file_insights: list[ProjectFileInsight] = []
    raw_edges: list[DependencyEdge] = []
    diagnostics: list[CodebaseDiagnostic] = []
    missing_dependencies: list[str] = []
    declared_npm_packages: set[str] = set()
    has_package_json = False
    entry_points: list[str] = []
    stack_tags: set[str] = set()
    sha_to_paths: dict[str, list[str]] = defaultdict(list)

    diag_seq = 0

    def next_diag_id() -> str:
        nonlocal diag_seq
        diag_seq += 1
        return f"diag_{diag_seq:03d}"

    # Pre-scan package.json if present using json.loads
    for f in bundle.files:
        if f.path == "package.json":
            has_package_json = True
            try:
                pkg = json.loads(f.raw_content)
                if isinstance(pkg, dict):
                    for sec in ("dependencies", "devDependencies", "peerDependencies"):
                        sec_val = pkg.get(sec)
                        if isinstance(sec_val, dict):
                            declared_npm_packages.update(str(k) for k in sec_val.keys())
            except json.JSONDecodeError:
                pass

    for f in bundle.files:
        sha = hashlib.sha256(f.raw_content.encode("utf-8")).hexdigest()
        if f.byte_size >= 16:
            sha_to_paths[sha].append(f.path)

        line_count = len(f.raw_content.splitlines()) if f.raw_content else 0
        lang = LANGUAGE_BY_EXT.get(f.extension)
        imports: list[str] = []
        exports: list[str] = []
        symbols: list[str] = []
        file_issues: list[str] = []
        confidence: str = "unsupported"
        role: str = "unknown"

        # Determine stack & role cleanly
        if f.path in {"index.html", "main.tsx", "src/main.tsx", "src/App.tsx", "App.tsx", "main.py"}:
            role = "entry_point"
            entry_points.append(f.path)

        if f.extension == ".py":
            lang = "python"
            stack_tags.add("Python")
            confidence = "parsed"
            if role == "unknown":
                role = "module"
            try:
                tree = ast.parse(f.raw_content)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            imports.append(alias.name)
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        prefix = "." * node.level
                        imports.append(f"{prefix}{node.module}")
                    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        symbols.append(node.name)
                        if not node.name.startswith("_"):
                            exports.append(node.name)
                    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec"}:
                        msg = f"Dynamic Python {node.func.id}() call detected."
                        file_issues.append(msg)
                        diagnostics.append(
                            CodebaseDiagnostic(
                                diagnostic_id=next_diag_id(),
                                category="security_hygiene",
                                severity="warning",
                                path=f.path,
                                line_hint=getattr(node, "lineno", None),
                                message=msg,
                                suggestion="Avoid dynamic eval/exec execution.",
                                source="static_analyzer",
                                confidence="high",
                            )
                        )
            except SyntaxError as exc:
                msg = f"Python syntax error at line {exc.lineno}: {exc.msg}"
                file_issues.append(msg)
                diagnostics.append(
                    CodebaseDiagnostic(
                        diagnostic_id=next_diag_id(),
                        category="config_consistency",
                        severity="error",
                        path=f.path,
                        line_hint=exc.lineno,
                        message=msg,
                        suggestion="Fix Python syntax before execution or packaging.",
                        source="static_analyzer",
                        confidence="high",
                    )
                )

        elif f.extension == ".json":
            stack_tags.add("JSON Config")
            confidence = "parsed"
            role = "config"
            try:
                parsed_json = json.loads(f.raw_content)
                if f.path == "package.json" and isinstance(parsed_json, dict):
                    scripts = parsed_json.get("scripts")
                    if not isinstance(scripts, dict) or not scripts:
                        diagnostics.append(
                            CodebaseDiagnostic(
                                diagnostic_id=next_diag_id(),
                                category="config_consistency",
                                severity="info",
                                path=f.path,
                                message="package.json declares no npm scripts (test/build/dev).",
                                suggestion="Add standard build/test scripts when moving to full bundle tooling.",
                                source="static_analyzer",
                                confidence="high",
                            )
                        )
            except json.JSONDecodeError as exc:
                msg = f"Malformed JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
                file_issues.append(msg)
                diagnostics.append(
                    CodebaseDiagnostic(
                        diagnostic_id=next_diag_id(),
                        category="config_consistency",
                        severity="error",
                        path=f.path,
                        line_hint=exc.lineno,
                        message=msg,
                        suggestion="Repair JSON syntax (missing comma, brace, or unquoted key).",
                        source="static_analyzer",
                        confidence="high",
                    )
                )

        elif f.extension in {".html", ".svg"}:
            stack_tags.add("HTML5" if f.extension == ".html" else "SVG Assets")
            confidence = "parsed"
            if role == "unknown":
                role = "entry_point" if f.extension == ".html" else "asset"
                if role == "entry_point":
                    entry_points.append(f.path)
            parser = _StructureHTMLParser()
            try:
                parser.feed(f.raw_content)
                parser.close()
            except Exception as exc:  # noqa: BLE001
                msg = f"Malformed markup ({type(exc).__name__})."
                file_issues.append(msg)
                diagnostics.append(
                    CodebaseDiagnostic(
                        diagnostic_id=next_diag_id(),
                        category="config_consistency",
                        severity="error",
                        path=f.path,
                        message=msg,
                        suggestion="Verify closing HTML/SVG tags and attribute quoting.",
                        source="static_analyzer",
                        confidence="high",
                    )
                )
            for css_ref in parser.stylesheets:
                imports.append(css_ref)
                resolved = _resolve_relative_asset_path(f.path, css_ref, known_paths)
                is_ext = css_ref.lower().startswith(("http://", "https://", "//"))
                raw_edges.append(
                    DependencyEdge(
                        source_path=f.path,
                        target=css_ref,
                        resolved_path=resolved,
                        edge_kind="external" if is_ext else ("stylesheet" if resolved else "unresolved"),
                    )
                )
                if not is_ext and resolved is None:
                    missing_dependencies.append(f"{f.path} -> {css_ref}")
                    diagnostics.append(
                        CodebaseDiagnostic(
                            diagnostic_id=next_diag_id(),
                            category="missing_dependency",
                            severity="warning",
                            path=f.path,
                            message=f"Linked stylesheet '{css_ref}' does not exist in workspace.",
                            suggestion=f"Create '{css_ref}' or fix the <link href> path.",
                            source="static_analyzer",
                            confidence="high",
                        )
                    )
            for img_ref in parser.images:
                imports.append(img_ref)
                resolved_img = _resolve_relative_asset_path(f.path, img_ref, known_paths)
                is_ext_img = img_ref.lower().startswith(("http://", "https://", "//"))
                raw_edges.append(
                    DependencyEdge(
                        source_path=f.path,
                        target=img_ref,
                        resolved_path=resolved_img,
                        edge_kind="external" if is_ext_img else ("asset" if resolved_img else "unresolved"),
                    )
                )
                if not is_ext_img and resolved_img is None:
                    missing_dependencies.append(f"{f.path} -> {img_ref}")
            if f.extension == ".html":
                if not parser.has_main:
                    diagnostics.append(
                        CodebaseDiagnostic(
                            diagnostic_id=next_diag_id(),
                            category="architecture",
                            severity="info",
                            path=f.path,
                            message="HTML document omits a semantic <main> landmark.",
                            suggestion="Wrap primary page content in <main> for screen-reader navigation.",
                            source="static_analyzer",
                            confidence="high",
                        )
                    )
                if parser.duplicate_ids:
                    diagnostics.append(
                        CodebaseDiagnostic(
                            diagnostic_id=next_diag_id(),
                            category="duplicate_or_suspicious",
                            severity="warning",
                            path=f.path,
                            message=f"Duplicate HTML id(s): {', '.join(parser.duplicate_ids)}.",
                            suggestion="Ensure DOM id attributes are unique per document.",
                            source="static_analyzer",
                            confidence="high",
                        )
                    )
                if parser.inline_scripts or parser.inline_handlers:
                    diagnostics.append(
                        CodebaseDiagnostic(
                            diagnostic_id=next_diag_id(),
                            category="security_hygiene",
                            severity="warning",
                            path=f.path,
                            message="Inline scripts or event handlers will be blocked by Phase 4 preview CSP/sandbox.",
                            suggestion="Use declarative HTML/CSS or isolated TSX modules cleanly.",
                            source="static_analyzer",
                            confidence="high",
                        )
                    )

        elif f.extension == ".css":
            stack_tags.add("CSS")
            confidence = "lexical"
            role = "stylesheet"
            css_issues = _check_css_content(f.raw_content)
            for _, css_msg in css_issues:
                file_issues.append(css_msg)
                diagnostics.append(
                    CodebaseDiagnostic(
                        diagnostic_id=next_diag_id(),
                        category="security_hygiene",
                        severity="warning",
                        path=f.path,
                        message=css_msg,
                        suggestion="Remove external URLs, @import, or legacy CSS expressions.",
                        source="static_analyzer",
                        confidence="high",
                    )
                )
            for imp_m in _CSS_IMPORT_RE.finditer(f.raw_content):
                spec = imp_m.group(1)
                imports.append(spec)
                raw_edges.append(
                    DependencyEdge(
                        source_path=f.path,
                        target=spec,
                        resolved_path=_resolve_relative_asset_path(f.path, spec, known_paths),
                        edge_kind="external" if spec.startswith(("http", "//")) else "stylesheet",
                    )
                )
            if f.raw_content.count("{") != f.raw_content.count("}"):
                msg = "Unbalanced curly braces '{' / '}' in CSS stylesheet."
                file_issues.append(msg)
                diagnostics.append(
                    CodebaseDiagnostic(
                        diagnostic_id=next_diag_id(),
                        category="config_consistency",
                        severity="error",
                        path=f.path,
                        message=msg,
                        suggestion="Balance CSS rule blocks.",
                        source="static_analyzer",
                        confidence="medium",
                    )
                )

        elif f.extension in {".tsx", ".ts", ".jsx", ".js"}:
            stack_tags.add("TypeScript" if f.extension in {".ts", ".tsx"} else "JavaScript")
            if f.extension in {".tsx", ".jsx"}:
                stack_tags.add("React/JSX")
            confidence = "lexical"
            if role == "unknown":
                role = "module"

            comment_free = _mask_js_comments_and_strings(f.raw_content, mask_strings=False)
            bal_err = _check_balanced_delimiters(f.raw_content)
            if bal_err is not None:
                file_issues.append(bal_err)
                diagnostics.append(
                    CodebaseDiagnostic(
                        diagnostic_id=next_diag_id(),
                        category="config_consistency",
                        severity="error",
                        path=f.path,
                        message=bal_err,
                        suggestion="Fix mismatched delimiters in module.",
                        source="static_analyzer",
                        confidence="medium",
                    )
                )

            for m in _JS_IMPORT_RE.finditer(comment_free):
                spec = m.group(2).strip()
                imports.append(spec)
                if spec.startswith("./") or spec.startswith("../"):
                    resolved = _resolve_js_module(f.path, spec, known_paths)
                    raw_edges.append(
                        DependencyEdge(
                            source_path=f.path,
                            target=spec,
                            resolved_path=resolved,
                            edge_kind="relative" if resolved else "unresolved",
                        )
                    )
                    if resolved is None and not _resolve_relative_import(f.path, spec, known_paths):
                        missing_dependencies.append(f"{f.path} -> {spec}")
                        diagnostics.append(
                            CodebaseDiagnostic(
                                diagnostic_id=next_diag_id(),
                                category="missing_dependency",
                                severity="error",
                                path=f.path,
                                message=f"Unresolved local import '{spec}'.",
                                suggestion="Create the target module or fix the relative import path.",
                                source="static_analyzer",
                                confidence="high",
                            )
                        )
                else:
                    raw_edges.append(
                        DependencyEdge(
                            source_path=f.path,
                            target=spec,
                            resolved_path=None,
                            edge_kind="external",
                        )
                    )
                    pkg_root = spec.split("/")[0] if not spec.startswith("@") else "/".join(spec.split("/")[:2])
                    if has_package_json and pkg_root not in declared_npm_packages:
                        missing_dependencies.append(f"{f.path} -> {pkg_root} (not in package.json)")
                        diagnostics.append(
                            CodebaseDiagnostic(
                                diagnostic_id=next_diag_id(),
                                category="missing_dependency",
                                severity="warning",
                                path=f.path,
                                message=f"Package '{pkg_root}' imported without declaration in package.json.",
                                suggestion="Add compatible dependency or restrict to allowlisted 'react' / local modules.",
                                source="static_analyzer",
                                confidence="high",
                            )
                        )

            for sym_m in _JS_SYMBOL_RE.finditer(comment_free):
                sym = sym_m.group(1) or sym_m.group(2)
                if sym and sym not in symbols:
                    symbols.append(sym)
            for exp_m in _JS_EXPORT_RE.finditer(comment_free):
                exp = exp_m.group(1)
                if exp and exp not in exports:
                    exports.append(exp)

        elif f.extension in {".md", ".txt"}:
            role = "documentation"
            confidence = "unsupported"
        else:
            role = "unknown"
            confidence = "unsupported"
            diagnostics.append(
                CodebaseDiagnostic(
                    diagnostic_id=next_diag_id(),
                    category="unsupported_language",
                    severity="info",
                    path=f.path,
                    message=f"Extension '{f.extension or '(none)'}' has no deep semantic parser.",
                    suggestion="Treat insights for this file as basic metadata only.",
                    source="static_analyzer",
                    confidence="high",
                )
            )

        if f.extension in {".py", ".ts", ".tsx", ".js", ".jsx", ".css", ".html"}:
            debt_matches = _TECH_DEBT_RE.findall(f.raw_content)
            if debt_matches:
                diagnostics.append(
                    CodebaseDiagnostic(
                        diagnostic_id=next_diag_id(),
                        category="technical_debt",
                        severity="info",
                        path=f.path,
                        message=f"Found {len(debt_matches)} technical-debt marker(s) ({', '.join(sorted(set(debt_matches)))}).",
                        suggestion="Track or resolve placeholder comments cleanly.",
                        source="static_analyzer",
                        confidence="high",
                    )
                )

        file_insights.append(
            ProjectFileInsight(
                path=f.path,
                language=lang,
                byte_size=f.byte_size,
                line_count=line_count,
                role=role,  # type: ignore[arg-type]
                imports=imports[:24],
                exports=exports[:24],
                symbols=symbols[:24],
                issues=file_issues[:10],
                analysis_confidence=confidence,  # type: ignore[arg-type]
            )
        )

    # Duplicate exact-file check
    for paths in sha_to_paths.values():
        if len(paths) > 1:
            diagnostics.append(
                CodebaseDiagnostic(
                    diagnostic_id=next_diag_id(),
                    category="duplicate_or_suspicious",
                    severity="warning",
                    path=paths[0],
                    message=f"Identical duplicate file content shared across: {', '.join(paths)}.",
                    suggestion="Consolidate duplicated modules or stylesheets into a single reusable unit.",
                    source="static_analyzer",
                    confidence="high",
                )
            )

    cycles = _detect_cycles(raw_edges)
    cycle_nodes = {node for cyc in cycles for node in cyc}
    edges = [
        e.model_copy(
            update={
                "is_cycle_member": (
                    e.source_path in cycle_nodes and e.resolved_path in cycle_nodes
                )
            }
        )
        for e in raw_edges
    ]
    for cyc in cycles:
        diagnostics.append(
            CodebaseDiagnostic(
                diagnostic_id=next_diag_id(),
                category="circular_dependency",
                severity="warning",
                path=cyc[0],
                message=f"Circular dependency cycle detected: {' -> '.join(cyc)}.",
                suggestion="Extract shared types or utilities into an acyclic leaf module.",
                source="static_analyzer",
                confidence="high",
            )
        )

    if bundle.excluded_sensitive_paths:
        diagnostics.append(
            CodebaseDiagnostic(
                diagnostic_id=next_diag_id(),
                category="security_hygiene",
                severity="info",
                path=None,
                message=f"Excluded {len(bundle.excluded_sensitive_paths)} sensitive/hidden path(s) from AI context.",
                suggestion="Keep secrets out of AI context and client-visible bundles.",
                source="static_analyzer",
                confidence="high",
            )
        )

    # Classify overall project architecture style
    if not bundle.files:
        arch_style = "Empty Workspace"
    elif "React/JSX" in stack_tags and "HTML5" in stack_tags:
        arch_style = "Hybrid Static HTML + React/TypeScript Workspace"
    elif "React/JSX" in stack_tags:
        arch_style = "Modular React / TypeScript Component Workspace"
    elif "Python" in stack_tags:
        arch_style = "Python Module Workspace"
    elif "HTML5" in stack_tags:
        arch_style = "Static HTML5 / CSS Previewable Workspace"
    else:
        arch_style = "General Text / Configuration Workspace"

    recommended_checks = ["Phase 5 Zero-Execution Static Validation"]
    if "HTML5" in stack_tags or "CSS" in stack_tags:
        recommended_checks.append("Isolated Sandbox Preview Check")
    if has_package_json:
        recommended_checks.append("Discovered package.json script review (manual only)")

    return {
        "detected_stack": sorted(stack_tags),
        "architecture_style": arch_style,
        "entry_points": list(dict.fromkeys(entry_points)),
        "file_insights": file_insights,
        "dependency_edges": edges,
        "circular_dependencies": cycles,
        "missing_dependencies": sorted(set(missing_dependencies)),
        "diagnostics": diagnostics,
        "recommended_checks": recommended_checks,
    }
