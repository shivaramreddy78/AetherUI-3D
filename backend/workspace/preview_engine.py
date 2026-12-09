"""Isolated static HTML/CSS/SVG preview validator and sandboxed HTML assembler."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from backend.engines.code_validator import _check_css_content, _check_uri_safety, _normalize_uri_value
from backend.schemas.synthesis import CodeValidationFinding
from backend.schemas.workspace import WorkspacePreviewAssetInfo, WorkspacePreviewResponse
from backend.workspace.fs_guard import (
    WorkspaceError,
    WorkspaceNotFoundError,
    resolve_safe_target,
    validate_project_id,
)
from backend.workspace.storage import WorkspaceManager

PREVIEW_CSP_POLICY = (
    "default-src 'none'; "
    "style-src 'unsafe-inline'; "
    "img-src data: blob: 'self'; "
    "script-src 'none'; "
    "connect-src 'none'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "form-action 'none'; "
    "frame-ancestors 'none'"
)

_FORBIDDEN_PREVIEW_TAGS: frozenset[str] = frozenset(
    {
        "script",
        "iframe",
        "object",
        "embed",
        "applet",
        "base",
        "form",
        "foreignobject",
        "portal",
        "frame",
        "frameset",
    }
)
_PREVIEW_URI_ATTRS: frozenset[str] = frozenset(
    {"href", "src", "action", "formaction", "data", "poster", "xlink:href"}
)
_SAFE_RASTER_DATA_URI_RE = re.compile(
    r"^data:image/(?:png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=]+$",
    re.IGNORECASE,
)
_UNSAFE_HTML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_META_CSP_STRIP_RE = re.compile(
    r"<meta\b[^>]*http-equiv\s*=\s*['\"]?\s*content-security-policy\s*['\"]?[^>]*>",
    re.IGNORECASE,
)
_HEAD_OPEN_RE = re.compile(r"<head\b[^>]*>", re.IGNORECASE)
_HTML_OPEN_RE = re.compile(r"<html\b[^>]*>", re.IGNORECASE)
_CSS_STYLE_CLOSE_RE = re.compile(r"</\s*style", re.IGNORECASE)


class _PreviewMarkupParser(HTMLParser):
    """Strict preview scanner for HTML and inline SVG content (zero script/handler tolerance)."""

    def __init__(self, *, path_label: str, svg_only: bool = False, source_text: str = "") -> None:
        super().__init__(convert_charrefs=True)
        self._path_label = path_label
        self._svg_only = svg_only
        self._in_style = False
        self._line_offsets: list[int] = [0]
        for line in source_text.splitlines(keepends=True):
            self._line_offsets.append(self._line_offsets[-1] + len(line))
        self.findings: list[CodeValidationFinding] = []
        self.style_blocks: list[tuple[int, str]] = []
        self.stylesheets_to_inline: list[tuple[int, str]] = []
        self.stylesheet_spans: list[tuple[int, int]] = []
        self.local_img_refs: list[tuple[int, str]] = []
        self.img_tag_spans: list[tuple[int, int, str]] = []

    def _current_tag_span(self) -> tuple[int, int] | None:
        raw_tag = self.get_starttag_text()
        if not raw_tag:
            return None
        lineno, col = self.getpos()
        if lineno - 1 >= len(self._line_offsets):
            return None
        start = self._line_offsets[lineno - 1] + col
        return (start, start + len(raw_tag))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        line_no = self.getpos()[0]

        if tag_lower == "style":
            self._in_style = True

        if tag_lower in _FORBIDDEN_PREVIEW_TAGS:
            self.findings.append(
                CodeValidationFinding(
                    rule_id="PREVIEW_FORBIDDEN_TAG",
                    category="html_security",
                    severity="error",
                    path=self._path_label,
                    line_hint=line_no,
                    message=f"Element <{tag_lower}> is forbidden in isolated Phase 4 preview.",
                )
            )
            return

        if tag_lower in {"set", "animate", "animatetransform", "animatemotion"}:
            # SVG declarative animation targeting href/xlink:href can mutate attributes dynamically.
            for k, v in attrs:
                if k.lower() in {"attributename"} and (v or "").strip().lower() in {"href", "xlink:href", "src"}:
                    self.findings.append(
                        CodeValidationFinding(
                            rule_id="PREVIEW_SVG_UNSAFE_ANIMATION",
                            category="html_security",
                            severity="error",
                            path=self._path_label,
                            line_hint=line_no,
                            message="SVG animation targeting URI attributes is forbidden.",
                        )
                    )

        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if tag_lower == "meta":
            equiv = attr_map.get("http-equiv", "").strip().lower()
            if equiv in {"refresh", "content-security-policy"}:
                self.findings.append(
                    CodeValidationFinding(
                        rule_id="PREVIEW_FORBIDDEN_META",
                        category="html_security",
                        severity="error",
                        path=self._path_label,
                        line_hint=line_no,
                        message=f"<meta http-equiv='{equiv}'> is forbidden in preview content.",
                    )
                )

        if tag_lower == "link":
            rel = attr_map.get("rel", "").strip().lower()
            href = attr_map.get("href", "").strip()
            if rel != "stylesheet":
                self.findings.append(
                    CodeValidationFinding(
                        rule_id="PREVIEW_DISALLOWED_LINK",
                        category="html_security",
                        severity="error",
                        path=self._path_label,
                        line_hint=line_no,
                        message=f"Only local <link rel='stylesheet'> is allowed in preview (got rel='{rel or 'none'}').",
                    )
                )
            else:
                rule_id, msg = _check_uri_safety(href)
                if rule_id is not None and msg is not None:
                    self.findings.append(
                        CodeValidationFinding(
                            rule_id=rule_id,
                            category="network_reference",
                            severity="error",
                            path=self._path_label,
                            line_hint=line_no,
                            message=msg,
                        )
                    )
                elif href:
                    self.stylesheets_to_inline.append((line_no, href))
                    span = self._current_tag_span()
                    if span is not None:
                        self.stylesheet_spans.append(span)

        for raw_name, raw_val in attrs:
            attr_lower = raw_name.lower()
            val_str = raw_val or ""

            if attr_lower.startswith("on"):
                self.findings.append(
                    CodeValidationFinding(
                        rule_id="PREVIEW_INLINE_EVENT_HANDLER",
                        category="html_security",
                        severity="error",
                        path=self._path_label,
                        line_hint=line_no,
                        message=f"Inline event handler '{attr_lower}' is forbidden in preview.",
                    )
                )
            if attr_lower == "target" and val_str.strip().lower() in {"_top", "_parent"}:
                self.findings.append(
                    CodeValidationFinding(
                        rule_id="PREVIEW_TOP_NAVIGATION",
                        category="html_security",
                        severity="error",
                        path=self._path_label,
                        line_hint=line_no,
                        message=f"Navigation target='{val_str.strip()}' is forbidden in preview.",
                    )
                )
            if attr_lower == "style":
                for css_rule, css_msg in _check_css_content(val_str):
                    self.findings.append(
                        CodeValidationFinding(
                            rule_id=css_rule,
                            category="network_reference" if css_rule == "EXTERNAL_URL_BLOCKED" else "html_security",
                            severity="error",
                            path=self._path_label,
                            line_hint=line_no,
                            message=css_msg,
                        )
                    )
            if attr_lower == "srcset":
                for item in val_str.split(","):
                    part_uri = item.strip().split(" ")[0] if item.strip() else ""
                    if part_uri:
                        self._inspect_preview_uri(part_uri, attr_lower, line_no, tag_lower)
            elif attr_lower in _PREVIEW_URI_ATTRS and not (tag_lower == "link" and attr_lower == "href"):
                self._inspect_preview_uri(val_str, attr_lower, line_no, tag_lower)

    def _inspect_preview_uri(self, raw_uri: str, attr_name: str, line_no: int, tag_name: str) -> None:
        normalized = _normalize_uri_value(raw_uri)
        if not normalized or normalized.startswith("#"):
            return
        rule_id, msg = _check_uri_safety(raw_uri)
        if rule_id is not None and msg is not None:
            self.findings.append(
                CodeValidationFinding(
                    rule_id=rule_id,
                    category="network_reference" if rule_id == "EXTERNAL_URL_BLOCKED" else "html_security",
                    severity="error",
                    path=self._path_label,
                    line_hint=line_no,
                    message=msg,
                )
            )
            return

        lower = normalized.lower()
        if lower.startswith("data:"):
            if not _SAFE_RASTER_DATA_URI_RE.match(normalized):
                self.findings.append(
                    CodeValidationFinding(
                        rule_id="PREVIEW_UNSAFE_DATA_URI",
                        category="html_security",
                        severity="error",
                        path=self._path_label,
                        line_hint=line_no,
                        message=f"Unsupported or potentially unsafe data: URI in {attr_name}.",
                    )
                )
            return

        if tag_name == "use" and not normalized.startswith("#"):
            self.findings.append(
                CodeValidationFinding(
                    rule_id="PREVIEW_SVG_EXTERNAL_USE",
                    category="html_security",
                    severity="error",
                    path=self._path_label,
                    line_hint=line_no,
                    message="SVG <use> referencing external resources is forbidden.",
                )
            )
            return

        if tag_name == "img" and attr_name == "src":
            self.local_img_refs.append((line_no, normalized))
            span = self._current_tag_span()
            if span is not None:
                self.img_tag_spans.append((span[0], span[1], normalized))

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "style":
            self._in_style = False

    def handle_data(self, data: str) -> None:
        if self._in_style and data.strip():
            self.style_blocks.append((self.getpos()[0], data))


def _resolve_relative_asset(entry_path: str, raw_ref: str) -> str:
    base_dir = PurePosixPath(entry_path).parent
    joined = (base_dir / raw_ref).as_posix()
    return joined


def _validate_and_scan_html_or_svg(
    *,
    content: str,
    path_label: str,
    svg_only: bool = False,
) -> _PreviewMarkupParser:
    parser = _PreviewMarkupParser(path_label=path_label, svg_only=svg_only, source_text=content)
    try:
        parser.feed(content)
        parser.close()
    except Exception as exc:  # noqa: BLE001
        parser.findings.append(
            CodeValidationFinding(
                rule_id="PREVIEW_MALFORMED_MARKUP",
                category="html_security",
                severity="error",
                path=path_label,
                message=f"Malformed markup failed parser safely ({type(exc).__name__}).",
            )
        )
    for line_no, css_text in parser.style_blocks:
        for css_rule, css_msg in _check_css_content(css_text):
            parser.findings.append(
                CodeValidationFinding(
                    rule_id=css_rule,
                    category="network_reference" if css_rule == "EXTERNAL_URL_BLOCKED" else "html_security",
                    severity="error",
                    path=path_label,
                    line_hint=line_no,
                    message=css_msg,
                )
            )
    return parser


def _sanitize_css_for_style_element(css_text: str) -> str:
    """Prevent CSS content/comments from closing its enclosing HTML <style> element."""
    return _CSS_STYLE_CLOSE_RE.sub(lambda _: "<\\/style", css_text)


def _replace_outside_html_comments(
    raw_html: str,
    pattern: re.Pattern[str],
    replacer: object,
) -> str:
    """Apply regex replacements while preserving HTML comments verbatim."""
    parts: list[str] = []
    cursor = 0
    for comment_match in _UNSAFE_HTML_COMMENT_RE.finditer(raw_html):
        chunk = raw_html[cursor : comment_match.start()]
        parts.append(pattern.sub(replacer, chunk))  # type: ignore[arg-type]
        parts.append(comment_match.group(0))
        cursor = comment_match.end()
    parts.append(pattern.sub(replacer, raw_html[cursor:]))  # type: ignore[arg-type]
    return "".join(parts)


def _inject_csp_and_inline_assets(
    raw_html: str,
    *,
    inlined_css_blocks: list[tuple[str, str]],
    inlined_svg_srcs: dict[str, str],
    stylesheet_spans: list[tuple[int, int]] | None = None,
    img_tag_spans: list[tuple[int, int, str]] | None = None,
) -> str:
    # Replace only parser-verified active elements using exact raw_html spans when available.
    replacements: list[tuple[int, int, str]] = []
    if stylesheet_spans is not None and len(stylesheet_spans) == len(inlined_css_blocks):
        for (start, end), (css_path, css_text) in zip(stylesheet_spans, inlined_css_blocks, strict=True):
            safe_css = _sanitize_css_for_style_element(css_text)
            replacements.append(
                (
                    start,
                    end,
                    f"<style data-preview-css=\"{html.escape(css_path, quote=True)}\">\n{safe_css}\n</style>",
                )
            )
    if img_tag_spans is not None and inlined_svg_srcs:
        for start, end, img_ref in img_tag_spans:
            data_uri = inlined_svg_srcs.get(img_ref)
            if not data_uri:
                continue
            tag_slice = raw_html[start:end]
            rewritten = re.sub(
                r"""(\bsrc\s*=\s*['"])[^'"]*(['"])""",
                lambda m, uri=data_uri: f"{m.group(1)}{uri}{m.group(2)}",
                tag_slice,
                count=1,
                flags=re.IGNORECASE,
            )
            replacements.append((start, end, rewritten))

    if replacements:
        replacements.sort(key=lambda item: item[0])
        buf: list[str] = []
        pos = 0
        for start, end, rep in replacements:
            if start < pos:
                continue
            buf.append(raw_html[pos:start])
            buf.append(rep)
            pos = end
        buf.append(raw_html[pos:])
        cleaned = "".join(buf)
    else:
        css_cursor = iter(inlined_css_blocks)

        def _replace_link(match: re.Match[str]) -> str:
            try:
                css_path, css_text = next(css_cursor)
            except StopIteration:
                return ""
            safe_css = _sanitize_css_for_style_element(css_text)
            return f"<style data-preview-css=\"{html.escape(css_path, quote=True)}\">\n{safe_css}\n</style>"

        cleaned = _replace_outside_html_comments(
            raw_html,
            re.compile(r"""<link\b[^>]*rel\s*=\s*['"]?stylesheet['"]?[^>]*>""", re.IGNORECASE),
            _replace_link,
        )
        for raw_ref, data_uri in inlined_svg_srcs.items():
            cleaned = _replace_outside_html_comments(
                cleaned,
                re.compile(rf"""(\bsrc\s*=\s*['"]){re.escape(raw_ref)}(['"])"""),
                lambda m, uri=data_uri: f"{m.group(1)}{uri}{m.group(2)}",
            )

    cleaned = _META_CSP_STRIP_RE.sub("", cleaned)

    safe_csp_attr = html.escape(PREVIEW_CSP_POLICY, quote=False).replace('"', "&quot;")
    csp_meta = f'<meta http-equiv="Content-Security-Policy" content="{safe_csp_attr}" />'
    head_match = _HEAD_OPEN_RE.search(cleaned)
    if head_match:
        idx = head_match.end()
        return f"{cleaned[:idx]}\n  {csp_meta}\n{cleaned[idx:]}"

    html_match = _HTML_OPEN_RE.search(cleaned)
    if html_match:
        idx = html_match.end()
        return f"{cleaned[:idx]}\n<head>\n  {csp_meta}\n</head>\n{cleaned[idx:]}"

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        f"<head>\n  <meta charset=\"utf-8\" />\n  {csp_meta}\n</head>\n"
        f"<body>\n{cleaned}\n</body>\n"
        "</html>\n"
    )


def build_isolated_preview(
    *,
    manager: WorkspaceManager,
    project_id: str,
    entry_path: str | None = None,
) -> WorkspacePreviewResponse:
    """Validate project static files and build a strict-CSP, zero-execution preview payload."""
    pid = validate_project_id(project_id)
    with manager._lock_for(pid):
        raw_manifest = manager._load_raw_manifest(pid)
        files_root = manager._files_root(pid)
        file_count, total_bytes, html_paths = manager._scan_summary_counts(files_root)
        project = manager._to_project_meta_from_counts(
            raw_manifest,
            file_count=file_count,
            total_bytes=total_bytes,
            previewable=bool(html_paths),
        )

        if file_count == 0:
            return WorkspacePreviewResponse(
                project_id=project.project_id,
                project_revision=project.revision,
                entry_path=None,
                status="empty",
                rendered=False,
                preview_html=None,
                csp_policy=PREVIEW_CSP_POLICY,
                explanation="Project contains no files yet. Create or import an HTML file to generate a static preview.",
            )

        if not html_paths:
            return WorkspacePreviewResponse(
                project_id=project.project_id,
                project_revision=project.revision,
                entry_path=None,
                status="unsupported",
                rendered=False,
                preview_html=None,
                csp_policy=PREVIEW_CSP_POLICY,
                explanation=(
                    "Static Phase 4 preview supports HTML and CSS files only. "
                    "React/TSX/JS compilation and execution are disabled inside Phase 4 to maintain zero script execution."
                ),
            )

        chosen_entry = entry_path.strip() if entry_path else (
            "index.html" if "index.html" in html_paths else html_paths[0]
        )
        norm_entry, entry_target = resolve_safe_target(
            files_root,
            chosen_entry,
            is_folder=False,
            max_depth=manager.config.max_folder_depth,
        )
        if not entry_target.is_file():
            raise WorkspaceNotFoundError(f"File '{norm_entry}' not found in workspace.")
        entry_ext = entry_target.suffix.lower()
        if entry_ext != ".html":
            return WorkspacePreviewResponse(
                project_id=project.project_id,
                project_revision=project.revision,
                entry_path=norm_entry,
                status="unsupported",
                rendered=False,
                preview_html=None,
                csp_policy=PREVIEW_CSP_POLICY,
                explanation=f"Preview entry '{norm_entry}' is not an HTML file.",
            )

        raw_html = entry_target.read_text(encoding="utf-8")
        parser = _validate_and_scan_html_or_svg(content=raw_html, path_label=norm_entry)
        blocking_errors: list[CodeValidationFinding] = list(parser.findings)
        assets: list[WorkspacePreviewAssetInfo] = []
        inlined_css_blocks: list[tuple[str, str]] = []
        inlined_svg_srcs: dict[str, str] = {}

        for _, raw_href in parser.stylesheets_to_inline:
            candidate_rel = _resolve_relative_asset(norm_entry, raw_href)
            try:
                norm_css, css_path = resolve_safe_target(
                    files_root,
                    candidate_rel,
                    is_folder=False,
                    max_depth=manager.config.max_folder_depth,
                )
                if not css_path.is_file():
                    raise WorkspaceNotFoundError(f"Stylesheet '{norm_css}' missing.")
                if css_path.suffix.lower() != ".css":
                    assets.append(
                        WorkspacePreviewAssetInfo(
                            path=norm_css,
                            status="blocked",
                            detail="Linked stylesheet must have .css extension.",
                        )
                    )
                    blocking_errors.append(
                        CodeValidationFinding(
                            rule_id="PREVIEW_NON_CSS_STYLESHEET",
                            category="html_security",
                            severity="error",
                            path=norm_css,
                            message="Linked stylesheet must be a .css file.",
                        )
                    )
                    continue
                css_content = css_path.read_text(encoding="utf-8")
                css_issues = _check_css_content(css_content)
                if css_issues:
                    for css_rule, css_msg in css_issues:
                        blocking_errors.append(
                            CodeValidationFinding(
                                rule_id=css_rule,
                                category="html_security",
                                severity="error",
                                path=norm_css,
                                message=css_msg,
                            )
                        )
                    assets.append(
                        WorkspacePreviewAssetInfo(
                            path=norm_css,
                            status="blocked",
                            detail="Stylesheet rejected due to unsafe CSS rules.",
                        )
                    )
                else:
                    inlined_css_blocks.append((norm_css, css_content))
                    assets.append(
                        WorkspacePreviewAssetInfo(
                            path=norm_css,
                            status="inlined",
                            detail="Validated local stylesheet inlined cleanly.",
                        )
                    )
            except WorkspaceError as exc:
                assets.append(
                    WorkspacePreviewAssetInfo(
                        path=raw_href,
                        status="blocked" if "escape" in str(exc).lower() or "forbidden" in str(exc).lower() or "symlink" in str(exc).lower() else "missing",
                        detail=str(exc),
                    )
                )
                blocking_errors.append(
                    CodeValidationFinding(
                        rule_id="PREVIEW_UNSAFE_LOCAL_ASSET",
                        category="path_safety",
                        severity="error",
                        path=norm_entry,
                        message=f"Stylesheet reference '{raw_href}' failed workspace path check.",
                    )
                )

        for _, raw_src in parser.local_img_refs:
            candidate_rel = _resolve_relative_asset(norm_entry, raw_src)
            try:
                norm_img, img_path = resolve_safe_target(
                    files_root,
                    candidate_rel,
                    is_folder=False,
                    max_depth=manager.config.max_folder_depth,
                )
                if not img_path.is_file():
                    assets.append(
                        WorkspacePreviewAssetInfo(
                            path=raw_src,
                            status="missing",
                            detail="Local asset not found in workspace.",
                        )
                    )
                    continue
                if img_path.suffix.lower() != ".svg":
                    assets.append(
                        WorkspacePreviewAssetInfo(
                            path=norm_img,
                            status="unsupported",
                            detail="Only validated .svg local image assets are supported in text preview.",
                        )
                    )
                    continue
                svg_content = img_path.read_text(encoding="utf-8")
                svg_scan = _validate_and_scan_html_or_svg(
                    content=svg_content,
                    path_label=norm_img,
                    svg_only=True,
                )
                if svg_scan.findings:
                    blocking_errors.extend(svg_scan.findings)
                    assets.append(
                        WorkspacePreviewAssetInfo(
                            path=norm_img,
                            status="blocked",
                            detail="Local SVG rejected due to unsafe elements or attributes.",
                        )
                    )
                else:
                    inlined_svg_srcs[raw_src] = f"data:image/svg+xml;utf8,{quote(svg_content)}"
                    assets.append(
                        WorkspacePreviewAssetInfo(
                            path=norm_img,
                            status="inlined",
                            detail="Validated local SVG encoded as inert data URI.",
                        )
                    )
            except WorkspaceError as exc:
                assets.append(
                    WorkspacePreviewAssetInfo(
                        path=raw_src,
                        status="blocked",
                        detail=str(exc),
                    )
                )
                blocking_errors.append(
                    CodeValidationFinding(
                        rule_id="PREVIEW_UNSAFE_LOCAL_ASSET",
                        category="path_safety",
                        severity="error",
                        path=norm_entry,
                        message=f"Image reference '{raw_src}' failed workspace boundary validation.",
                    )
                )

    if blocking_errors:
        return WorkspacePreviewResponse(
            project_id=project.project_id,
            project_revision=project.revision,
            entry_path=norm_entry,
            status="blocked",
            rendered=False,
            preview_html=None,
            csp_policy=PREVIEW_CSP_POLICY,
            blocking_errors=blocking_errors,
            assets=assets,
            explanation="Preview blocked because one or more security or boundary checks failed.",
        )

    assembled_html = _inject_csp_and_inline_assets(
        raw_html,
        inlined_css_blocks=inlined_css_blocks,
        inlined_svg_srcs=inlined_svg_srcs,
        stylesheet_spans=parser.stylesheet_spans,
        img_tag_spans=parser.img_tag_spans,
    )
    return WorkspacePreviewResponse(
        project_id=project.project_id,
        project_revision=project.revision,
        entry_path=norm_entry,
        status="ready",
        rendered=True,
        preview_html=assembled_html,
        csp_policy=PREVIEW_CSP_POLICY,
        blocking_errors=[],
        assets=assets,
        explanation="Isolated static HTML/CSS preview generated cleanly with sandbox='' and strict CSP.",
    )
