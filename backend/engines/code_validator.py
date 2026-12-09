"""Conservative, zero-execution static validator for synthesized HTML/React bundles."""

from __future__ import annotations

import html
import posixpath
import re
from html.parser import HTMLParser
from pathlib import PurePosixPath

from backend.core.config import Settings
from backend.schemas.design_spec import DesignSpecIR
from backend.schemas.synthesis import (
    CodeValidationFinding,
    CodeValidationReport,
    GeminiGeneratedFileDraft,
    GeneratedCodeFile,
)

_ALLOWED_EXTENSIONS: frozenset[str] = frozenset({".html", ".tsx", ".ts", ".css"})
_ALLOWED_BARE_IMPORTS: frozenset[str] = frozenset({"react"})
_ALLOWED_EXTERNAL_URLS: frozenset[str] = frozenset(
    {
        "http://www.w3.org/2000/svg",
        "https://www.w3.org/2000/svg",
        "http://www.w3.org/1999/xhtml",
    }
)
_BANNED_HTML_TAGS: frozenset[str] = frozenset(
    {"script", "object", "embed", "applet", "base", "iframe"}
)
_URI_ATTRS: frozenset[str] = frozenset(
    {"href", "src", "action", "formaction", "data", "poster", "xlink:href"}
)
_CTRL_WS_RE = re.compile(r"[\x00-\x20\x7f]+")
_DANGEROUS_URI_SCHEME_RE = re.compile(r"^(?:javascript|vbscript|data:text/html):", re.IGNORECASE)
_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_ESCAPE_RE = re.compile(
    r"\\(?:(\r\n|[\r\n\f])|([0-9A-Fa-f]{1,6})[\t \r\n\f]?|([^\r\n\f0-9A-Fa-f]))"
)
_CSS_URL_RE = re.compile(r"url\s*\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE | re.DOTALL)
_CSS_DANGEROUS_FN_RE = re.compile(
    r"(?:expression\s*\(|@import\b|-moz-binding\s*:|behavior\s*:|url\s*\(\s*['\"]?\s*(?:javascript:|vbscript:|data\s*:\s*text/html|//))",
    re.IGNORECASE,
)
_STYLE_BLOCK_RE = re.compile(r"<style\b[^>]*>(.*?)</style\s*>", re.IGNORECASE | re.DOTALL)

_DANGEROUS_PROP_NAMES: tuple[str, ...] = (
    "innerHTML",
    "outerHTML",
    "insertAdjacentHTML",
    "dangerouslySetInnerHTML",
    "eval",
    "Function",
    "write",
    "writeln",
)
_DANGEROUS_PROP_SET: frozenset[str] = frozenset(_DANGEROUS_PROP_NAMES)

_DANGEROUS_JS_CODE_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("JS_EVAL", "Call or reference to eval is forbidden.", re.compile(r"\beval\b")),
    ("JS_FUNCTION_CTOR", "Dynamic Function constructor is forbidden.", re.compile(r"\b(?:new\s+)?Function\s*\(")),
    ("DOM_WRITE", "document.write() is forbidden.", re.compile(r"\bdocument\s*(?:\?\.)?\s*\.\s*(?:write|writeln)\b")),
    (
        "DOM_INNER_HTML",
        "Unsafe DOM HTML sink (innerHTML/outerHTML) is forbidden.",
        re.compile(r"(?:\?\.|\.)\s*(?:innerHTML|outerHTML)\b"),
    ),
    (
        "DOM_INSERT_ADJACENT",
        "insertAdjacentHTML is forbidden.",
        re.compile(r"(?:\?\.|\.)\s*insertAdjacentHTML\b|\binsertAdjacentHTML\s*\("),
    ),
    ("REACT_DANGEROUS_HTML", "dangerouslySetInnerHTML is forbidden.", re.compile(r"\bdangerouslySetInnerHTML\b")),
    ("DYNAMIC_IMPORT", "Computed or dynamic import() is forbidden.", re.compile(r"\bimport\s*\(")),
    ("REQUIRE_CALL", "CommonJS require() is forbidden in ES module output.", re.compile(r"\brequire\s*\(")),
    ("NET_FETCH", "Direct network client APIs (fetch/XHR/WebSocket) are forbidden.", re.compile(r"\b(?:fetch|XMLHttpRequest|WebSocket|sendBeacon)\b")),
    ("ENV_ACCESS", "Environment variable access (process.env/import.meta.env) is forbidden.", re.compile(r"\b(?:process\s*(?:\?\.)?\.\s*env|import\.meta\.env)\b")),
    ("NODE_BUILTIN", "Node/server API references are forbidden.", re.compile(r"\b(?:child_process|node:fs|node:child_process|fs\.readFile)\b")),
    ("GLOBAL_BRACKET_EXEC", "Dynamic global object subscript lookup is forbidden.", re.compile(r"\b(?:window|globalThis|self)\s*(?:\?\.)?\s*\[")),
)
_UNICODE_ESCAPE_IDENT_RE = re.compile(r"\\u(?:[0-9A-Fa-f]{4}|\{[0-9A-Fa-f]+\})")
_BRACKET_SUBSCRIPT_RE = re.compile(r"\[\s*(.*?)\s*\]", re.DOTALL)
_STRING_LITERAL_CHUNK_RE = re.compile(r"""^(?:['"](?:\\.|[^'"\\])*['"]\s*(?:\+\s*['"](?:\\.|[^'"\\])*['"]\s*)*)$""")
_SINGLE_QUOTED_CHUNK_RE = re.compile(r"""['"]((?:\\.|[^'"\\])*)['"]""")

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Google API key pattern detected.", re.compile(r"AIza[0-9A-Za-z\-_]{10,}")),
    ("Bearer token pattern detected.", re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}")),
    ("API key assignment or header pattern detected.", re.compile(r"(?i)(?:x-goog-api-key|api[_-]?key|authorization)\s*[:=]\s*['\"][^'\"]+['\"]")),
    ("Private key PEM block detected.", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)

_EXTERNAL_URL_RE = re.compile(r"https?://[^\s'\"<>`)]+", re.IGNORECASE)
_SAFE_PATH_RE = re.compile(r"^[A-Za-z0-9._/\-]+$")
_JSX_STRING_HANDLER_RE = re.compile(r"""\bon[A-Za-z0-9_]+\s*=\s*['"][^'"]*['"]""")
_JSX_LOWER_HTML_HANDLER_RE = re.compile(r"""\bon(?:load|error|click|mouseover|focus|blur|submit|change|input)\s*=""")
_JSX_IMG_NO_ALT_RE = re.compile(r"<img\b(?![^>]*\balt\s*=)[^>]*>", re.IGNORECASE)
_CLICKABLE_NON_BUTTON_RE = re.compile(r"<(?:div|span)\b[^>]*\bonClick\s*=", re.IGNORECASE)
_RESPONSIVE_CLASS_RE = re.compile(r"\b(?:sm:|md:|lg:|xl:|grid\b|flex\b|max-w-)")

_STATEMENT_IMPORT_RE = re.compile(
    r"""(?:^|[;\n}])\s*(?:import|export)\s+(?:type\s+)?(?:[A-Za-z0-9_$,\s*{}:*]+\s+from\s+)?(['"])([^'"]+)\1""",
    re.MULTILINE,
)
_AMBIGUOUS_IMPORT_RE = re.compile(
    r"""(?:^|[;\n}])\s*(?:import\s+[^;{\n'"]*(?:`|\$\{)|export\s+(?:type\s+)?(?:\*|\{[^};]*\})\s+from\s*(?:`|\$\{))""",
    re.MULTILINE,
)


def _normalize_uri_value(raw_value: str) -> str:
    """Decode HTML entities and strip ASCII whitespace/control bytes for URI validation."""
    decoded = html.unescape(raw_value)
    return _CTRL_WS_RE.sub("", decoded)


def _check_uri_safety(raw_value: str, *, allow_hash_and_relative: bool = True) -> tuple[str | None, str | None]:
    """Validate URI value safely after normalization; returns (rule_id, detail) if unsafe."""
    normalized = _normalize_uri_value(raw_value)
    if not normalized:
        return None, None
    if _DANGEROUS_URI_SCHEME_RE.match(normalized):
        return "HTML_DANGEROUS_URI", "Dangerous URI scheme detected after normalization."
    if normalized.startswith("//"):
        return "EXTERNAL_URL_BLOCKED", f"Protocol-relative external URL '{normalized}' is forbidden."
    if normalized.lower().startswith(("http://", "https://")) and normalized not in _ALLOWED_EXTERNAL_URLS:
        return "EXTERNAL_URL_BLOCKED", f"External network URL '{normalized}' is forbidden in inert output."
    if not allow_hash_and_relative and normalized.startswith("//"):
        return "EXTERNAL_URL_BLOCKED", f"Protocol-relative URL '{normalized}' is forbidden."
    return None, None


def _decode_css_escapes(css_text: str) -> str:
    """Decode CSS line continuations, \\XXXXXX hex escapes, and escaped characters cleanly."""
    def _replace(match: re.Match[str]) -> str:
        if match.group(1) is not None:
            return ""
        if match.group(2) is not None:
            codepoint = int(match.group(2), 16)
            if codepoint == 0 or (0xD800 <= codepoint <= 0xDFFF) or codepoint > 0x10FFFF:
                return "\ufffd"
            return chr(codepoint)
        return match.group(3) or ""

    return _CSS_ESCAPE_RE.sub(_replace, css_text)


def _check_css_content(css_text: str) -> list[tuple[str, str]]:
    """Inspect CSS declarations after normalizing comments, escapes, and whitespace."""
    without_comments = _CSS_COMMENT_RE.sub("", css_text)
    decoded = _decode_css_escapes(without_comments)
    collapsed_ws = re.sub(r"\s+", " ", decoded)
    issues: list[tuple[str, str]] = []

    if _CSS_DANGEROUS_FN_RE.search(collapsed_ws):
        issues.append(("CSS_UNSAFE_STYLE", "Unsafe CSS expression, @import, or binding construct detected."))

    for url_match in _EXTERNAL_URL_RE.findall(collapsed_ws):
        if url_match not in _ALLOWED_EXTERNAL_URLS:
            issues.append(("EXTERNAL_URL_BLOCKED", f"External network URL '{url_match}' is forbidden in inert output."))

    for match in _CSS_URL_RE.finditer(collapsed_ws):
        raw_url = match.group(2)
        rule_id, msg = _check_uri_safety(raw_url)
        if rule_id is not None and msg is not None:
            mapped_rule = "CSS_UNSAFE_STYLE" if rule_id == "HTML_DANGEROUS_URI" else rule_id
            if not any(r == mapped_rule and m == msg for r, m in issues):
                issues.append((mapped_rule, msg))

    return issues


def _decode_js_escapes(raw: str) -> str:
    """Decode \\uXXXX, \\u{X}, and \\xXX escape sequences inside a literal without executing JS."""
    decoded = re.sub(
        r"\\u\{([0-9A-Fa-f]+)\}",
        lambda m: chr(int(m.group(1), 16)) if int(m.group(1), 16) <= 0x10FFFF else m.group(0),
        raw,
    )
    decoded = re.sub(
        r"\\u([0-9A-Fa-f]{4})",
        lambda m: chr(int(m.group(1), 16)),
        decoded,
    )
    decoded = re.sub(
        r"\\x([0-9A-Fa-f]{2})",
        lambda m: chr(int(m.group(1), 16)),
        decoded,
    )
    return decoded


class _UnsafeHTMLParser(HTMLParser):
    """HTML parser detecting banned tags, inline event handlers, and dangerous URIs."""

    def __init__(self, *, allow_tsx_expr_handlers: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self._allow_tsx_expr_handlers = allow_tsx_expr_handlers
        self._in_style = False
        self._style_chunks: list[tuple[int, str]] = []
        self.findings: list[tuple[str, str, int | None]] = []
        self.external_urls: list[str] = []
        self.saw_main = False
        self.saw_header_or_nav = False
        self.missing_alt_imgs: list[int] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        line_no = self.getpos()[0]

        if tag_lower == "main":
            self.saw_main = True
        if tag_lower in {"header", "nav"}:
            self.saw_header_or_nav = True
        if tag_lower == "style":
            self._in_style = True

        if tag_lower in _BANNED_HTML_TAGS:
            self.findings.append(("HTML_BANNED_TAG", f"Forbidden HTML tag <{tag_lower}> detected.", line_no))

        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag_lower == "meta" and attr_map.get("http-equiv", "").strip().lower() == "refresh":
            self.findings.append(("HTML_META_REFRESH", "<meta http-equiv='refresh'> is forbidden.", line_no))

        if tag_lower == "img" and "alt" not in attr_map:
            self.missing_alt_imgs.append(line_no)

        for name, value in attrs:
            attr_lower = name.lower()
            val_str = value or ""
            if attr_lower.startswith("on"):
                is_tsx_expr = self._allow_tsx_expr_handlers and val_str.lstrip().startswith("{")
                if not is_tsx_expr:
                    self.findings.append(
                        ("HTML_INLINE_HANDLER", f"Inline HTML event handler '{attr_lower}' is forbidden.", line_no)
                    )
            if attr_lower in _URI_ATTRS:
                rule_id, msg = _check_uri_safety(val_str)
                if rule_id is not None and msg is not None:
                    self.findings.append((rule_id, msg, line_no))
                    if rule_id == "EXTERNAL_URL_BLOCKED":
                        self.external_urls.append(_normalize_uri_value(val_str))
            if attr_lower == "style":
                for css_rule, css_msg in _check_css_content(val_str):
                    self.findings.append((css_rule, css_msg, line_no))

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "style":
            self._in_style = False

    def handle_data(self, data: str) -> None:
        if self._in_style and data.strip():
            self._style_chunks.append((self.getpos()[0], data))


def _scan_jsx_tags_balanced(source: str) -> list[tuple[str, str, int | None]]:
    """Scan JSX/HTML tags tracking brace depth so `=>` inside props does not split tags."""
    findings: list[tuple[str, str, int | None]] = []
    i = 0
    n = len(source)
    line = 1

    while i < n:
        ch = source[i]
        if ch == "\n":
            line += 1
            i += 1
            continue
        if ch != "<":
            i += 1
            continue

        # Identify opening tag name (<tag ...). Skip closing </tag> or generics without attrs.
        m_tag = re.match(r"<([A-Za-z][A-Za-z0-9_.:-]*)\b", source[i:])
        if not m_tag:
            i += 1
            continue

        tag_line = line
        tag_name = m_tag.group(1).lower()
        if tag_name in _BANNED_HTML_TAGS:
            findings.append(("HTML_BANNED_TAG", f"Forbidden markup tag <{tag_name}> detected.", tag_line))

        # Walk forward tracking {...} brace depth and quotes until matching '>' at depth 0.
        j = i + len(m_tag.group(0))
        brace_depth = 0
        quote: str | None = None
        tag_body_chars: list[str] = []
        while j < n:
            c = source[j]
            if quote is not None:
                tag_body_chars.append(c)
                if c == "\\":
                    if j + 1 < n:
                        tag_body_chars.append(source[j + 1])
                        j += 2
                        continue
                elif c == quote:
                    quote = None
                j += 1
                continue

            if c in {"'", '"', "`"}:
                quote = c
                tag_body_chars.append(c)
                j += 1
                continue
            if c == "{":
                brace_depth += 1
                tag_body_chars.append(c)
                j += 1
                continue
            if c == "}":
                if brace_depth > 0:
                    brace_depth -= 1
                tag_body_chars.append(c)
                j += 1
                continue
            if c == ">" and brace_depth == 0:
                break
            if c == "\n":
                line += 1
            tag_body_chars.append(c)
            j += 1

        attrs_text = "".join(tag_body_chars)
        # Inspect URI attributes whether quoted directly, braced ({"..."}), or unquoted.
        for attr_match in re.finditer(
            r"""\b(href|src|action|formaction|data|poster|xlink:href)\s*=\s*(?:\{\s*)?(['"])((?:\\.|[^'"\\])*)\2""",
            attrs_text,
            re.IGNORECASE,
        ):
            raw_uri = attr_match.group(3)
            rule_id, msg = _check_uri_safety(raw_uri)
            if rule_id is not None and msg is not None:
                findings.append((rule_id, msg, tag_line))
        for attr_match in re.finditer(
            r"""\b(href|src|action|formaction|data|poster|xlink:href)\s*=\s*([^\s"'`{>]+)""",
            attrs_text,
            re.IGNORECASE,
        ):
            raw_uri = attr_match.group(2)
            rule_id, msg = _check_uri_safety(raw_uri)
            if rule_id is not None and msg is not None:
                findings.append((rule_id, msg, tag_line))

        # Inspect inline CSS style="..." in HTML-like attributes.
        for style_match in re.finditer(
            r"""\bstyle\s*=\s*(['"])((?:\\.|[^'"\\])*)\1""",
            attrs_text,
            re.IGNORECASE,
        ):
            for css_rule, css_msg in _check_css_content(style_match.group(2)):
                findings.append((css_rule, css_msg, tag_line))

        i = j + 1

    return findings


def _validate_relative_path(raw_path: str) -> tuple[str | None, str | None]:
    """Validate and normalize relative POSIX file path cleanly without filesystem access."""
    candidate = raw_path.strip()
    if not candidate:
        return None, "File path must not be empty."
    if "\x00" in candidate or "\\" in candidate or ":" in candidate:
        return None, f"Forbidden character or drive separator in path '{raw_path}'."
    if candidate.startswith("/"):
        return None, f"Absolute path '{raw_path}' is forbidden."
    if not _SAFE_PATH_RE.match(candidate):
        return None, f"Unsupported characters in path '{raw_path}'."

    pure = PurePosixPath(candidate)
    for part in pure.parts:
        if part in {"", ".", ".."}:
            return None, f"Traversal or dot segment detected in path '{raw_path}'."
        if part.startswith("."):
            return None, f"Hidden dotfile segment '{part}' is forbidden in path '{raw_path}'."

    if pure.suffix.lower() not in _ALLOWED_EXTENSIONS:
        return None, f"Unsupported file extension '{pure.suffix}' in path '{raw_path}'."

    return pure.as_posix(), None


def _mask_js_comments_and_strings(
    source: str,
    *,
    mask_strings: bool,
) -> str:
    """Replace JS/TS comments (and optionally string literals) preserving newlines and lengths."""
    out: list[str] = []
    i = 0
    n = len(source)
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            i += 2
            out.append("  ")
            while i < n and source[i] != "\n":
                out.append(" ")
                i += 1
            continue
        if ch == "/" and nxt == "*":
            i += 2
            out.append("  ")
            while i + 1 < n and not (source[i] == "*" and source[i + 1] == "/"):
                out.append("\n" if source[i] == "\n" else " ")
                i += 1
            if i + 1 < n:
                out.append("  ")
                i += 2
            else:
                i = n
            continue
        if ch in {"'", '"', "`"}:
            quote = ch
            out.append(" " if mask_strings else quote)
            i += 1
            while i < n:
                if source[i] == "\\":
                    if mask_strings:
                        out.append(" ")
                        if i + 1 < n:
                            out.append("\n" if source[i + 1] == "\n" else " ")
                            i += 2
                        else:
                            i += 1
                    else:
                        out.append(source[i])
                        if i + 1 < n:
                            out.append(source[i + 1])
                            i += 2
                        else:
                            i += 1
                    continue
                if source[i] == quote:
                    out.append(" " if mask_strings else quote)
                    i += 1
                    break
                if source[i] == "\n":
                    out.append("\n")
                else:
                    out.append(" " if mask_strings else source[i])
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _check_balanced_delimiters(source: str) -> str | None:
    cleaned = _mask_js_comments_and_strings(source, mask_strings=True)
    pairs = {"{": "}", "(": ")", "[": "]"}
    closing = {v: k for k, v in pairs.items()}
    stack: list[tuple[str, int]] = []
    line = 1
    for ch in cleaned:
        if ch == "\n":
            line += 1
        elif ch in pairs:
            stack.append((ch, line))
        elif ch in closing:
            if not stack or stack[-1][0] != closing[ch]:
                return f"Unmatched closing '{ch}' near line {line}."
            stack.pop()
    if stack:
        open_ch, open_line = stack[-1]
        return f"Unclosed '{open_ch}' opened near line {open_line}."
    return None


def _screen_bracket_subscripts(comment_free_source: str) -> list[tuple[str, str]]:
    """Detect obfuscated dangerous property subscripts such as el['innerHTML'] or ['in'+'nerHTML']."""
    issues: list[tuple[str, str]] = []
    for match in _BRACKET_SUBSCRIPT_RE.finditer(comment_free_source):
        inner = match.group(1).strip()
        if not inner:
            continue
        if _STRING_LITERAL_CHUNK_RE.match(inner):
            parts = [_decode_js_escapes(chunk) for chunk in _SINGLE_QUOTED_CHUNK_RE.findall(inner)]
            combined = "".join(parts)
            if combined in _DANGEROUS_PROP_SET:
                issues.append(
                    (
                        "OBFUSCATED_BRACKET_SINK",
                        f"Bracket subscript access to dangerous property '{combined}' is forbidden.",
                    )
                )
    return issues


def _resolve_relative_import(importer_path: str, spec: str, manifest_paths: set[str]) -> bool:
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
                f"{joined}.css",
                f"{joined}/index.tsx",
                f"{joined}/index.ts",
            ]
        )
    return any(cand in manifest_paths for cand in candidates)


def validate_generated_bundle(
    *,
    drafts: list[GeminiGeneratedFileDraft],
    file_provenance: str,
    ir: DesignSpecIR,
    settings: Settings,
) -> tuple[list[GeneratedCodeFile], CodeValidationReport]:
    """Validate synthesized files purely locally without executing code."""
    checks_executed = [
        "path_and_manifest_limits",
        "html_xss_parser",
        "tsx_balanced_attribute_scanner",
        "css_style_expression_and_url_scan",
        "js_ts_lexical_screening",
        "import_allowlist",
        "secret_and_network_screening",
        "static_accessibility_checks",
        "responsive_class_heuristics",
    ]

    all_findings: list[CodeValidationFinding] = []
    disallowed_imports: list[str] = []
    unsafe_patterns: list[str] = []
    external_urls: list[str] = []
    secret_findings: list[str] = []
    accessibility_findings: list[str] = []
    responsive_heuristics: list[str] = []

    if not drafts:
        all_findings.append(
            CodeValidationFinding(
                rule_id="EMPTY_BUNDLE",
                category="bundle_limit",
                severity="error",
                path="(bundle)",
                message="Synthesis produced zero files.",
            )
        )

    if len(drafts) > settings.max_synthesis_files:
        all_findings.append(
            CodeValidationFinding(
                rule_id="MAX_FILES_EXCEEDED",
                category="bundle_limit",
                severity="error",
                path="(bundle)",
                message=f"File count {len(drafts)} exceeds max_synthesis_files ({settings.max_synthesis_files}).",
            )
        )

    normalized_records: list[tuple[str, GeminiGeneratedFileDraft, list[CodeValidationFinding]]] = []
    seen_lower: set[str] = set()
    total_bytes = 0

    for draft in drafts:
        file_findings: list[CodeValidationFinding] = []
        norm_path, path_err = _validate_relative_path(draft.path)
        display_path = norm_path or draft.path.strip()[:128] or "(invalid)"

        if path_err is not None:
            file_findings.append(
                CodeValidationFinding(
                    rule_id="INVALID_PATH",
                    category="path_safety",
                    severity="error",
                    path=display_path,
                    message=path_err,
                )
            )
        else:
            if norm_path.lower() in seen_lower:
                file_findings.append(
                    CodeValidationFinding(
                        rule_id="DUPLICATE_PATH",
                        category="path_safety",
                        severity="error",
                        path=norm_path,
                        message=f"Duplicate file path '{norm_path}' detected.",
                    )
                )
            seen_lower.add(norm_path.lower())

        encoded_size = len(draft.source_code.encode("utf-8"))
        total_bytes += encoded_size
        if encoded_size > settings.max_synthesis_file_bytes:
            file_findings.append(
                CodeValidationFinding(
                    rule_id="FILE_TOO_LARGE",
                    category="bundle_limit",
                    severity="error",
                    path=display_path,
                    message=f"File size {encoded_size} bytes exceeds limit ({settings.max_synthesis_file_bytes}).",
                )
            )

        normalized_records.append((display_path, draft, file_findings))

    if total_bytes > settings.max_synthesis_total_bytes:
        all_findings.append(
            CodeValidationFinding(
                rule_id="BUNDLE_TOO_LARGE",
                category="bundle_limit",
                severity="error",
                path="(bundle)",
                message=f"Total bundle size {total_bytes} bytes exceeds limit ({settings.max_synthesis_total_bytes}).",
            )
        )

    manifest_paths = {rec[0] for rec in normalized_records}
    valid_ir_node_ids = {n.node_id for n in ir.component_nodes}
    valid_assumption_ids = {a.assumption_id for a in ir.assumptions}

    saw_any_main = False
    saw_any_header_nav = False
    saw_any_focus_visible = False
    saw_any_responsive = False

    validated_files: list[GeneratedCodeFile] = []

    for norm_path, draft, file_findings in normalized_records:
        source = draft.source_code
        ftype = draft.file_type

        if "<main" in source.lower():
            saw_any_main = True
        if "<header" in source.lower() or "<nav" in source.lower():
            saw_any_header_nav = True
        if "focus-visible:" in source or "focus:" in source:
            saw_any_focus_visible = True
        if _RESPONSIVE_CLASS_RE.search(source):
            saw_any_responsive = True

        # 1. Secret and unauthorized URL scans across all files.
        for msg, pattern in _SECRET_PATTERNS:
            if pattern.search(source):
                secret_findings.append(f"{norm_path}: {msg}")
                file_findings.append(
                    CodeValidationFinding(
                        rule_id="SECRET_LEAK_RISK",
                        category="secret_scan",
                        severity="error",
                        path=norm_path,
                        message=msg,
                    )
                )

        # In HTML/CSS/TS, scan explicit http(s):// references cleanly while ignoring JS // comments.
        url_scan_surface = (
            _mask_js_comments_and_strings(source, mask_strings=False)
            if ftype in {"ts", "tsx"}
            else source
        )
        for url in _EXTERNAL_URL_RE.findall(url_scan_surface):
            if url not in _ALLOWED_EXTERNAL_URLS:
                external_urls.append(f"{norm_path}: {url}")
                file_findings.append(
                    CodeValidationFinding(
                        rule_id="EXTERNAL_URL_BLOCKED",
                        category="network_reference",
                        severity="error",
                        path=norm_path,
                        message=f"External network URL '{url}' is forbidden in inert output.",
                    )
                )

        # 2. HTML parser + TSX brace-aware tag scanner + <style> block inspection.
        if ftype in {"html", "tsx"}:
            parser = _UnsafeHTMLParser(allow_tsx_expr_handlers=(ftype == "tsx"))
            try:
                parser.feed(source)
                parser.close()
            except Exception as exc:  # noqa: BLE001
                unsafe_patterns.append(f"{norm_path}:HTML_PARSE_ERROR")
                file_findings.append(
                    CodeValidationFinding(
                        rule_id="HTML_PARSE_ERROR",
                        category="html_security",
                        severity="error",
                        path=norm_path,
                        message=f"Markup parsing failed safely ({type(exc).__name__}).",
                    )
                )

            if parser.saw_main:
                saw_any_main = True
            if parser.saw_header_or_nav:
                saw_any_header_nav = True
            external_urls.extend(f"{norm_path}: {u}" for u in parser.external_urls)

            seen_markup_keys: set[tuple[str, int | None, str]] = set()
            for rule_id, msg, line_no in parser.findings:
                key = (rule_id, line_no, msg)
                if key not in seen_markup_keys:
                    seen_markup_keys.add(key)
                    unsafe_patterns.append(f"{norm_path}:{rule_id}")
                    file_findings.append(
                        CodeValidationFinding(
                            rule_id=rule_id,
                            category="network_reference" if rule_id == "EXTERNAL_URL_BLOCKED" else "html_security",
                            severity="error",
                            path=norm_path,
                            line_hint=line_no,
                            message=msg,
                        )
                    )

            for style_line, style_text in parser._style_chunks:
                for css_rule, css_msg in _check_css_content(style_text):
                    key = (css_rule, style_line, css_msg)
                    if key not in seen_markup_keys:
                        seen_markup_keys.add(key)
                        unsafe_patterns.append(f"{norm_path}:{css_rule}")
                        file_findings.append(
                            CodeValidationFinding(
                                rule_id=css_rule,
                                category="network_reference" if css_rule == "EXTERNAL_URL_BLOCKED" else "html_security",
                                severity="error",
                                path=norm_path,
                                line_hint=style_line,
                                message=css_msg,
                            )
                        )

            for style_match in _STYLE_BLOCK_RE.finditer(source):
                for css_rule, css_msg in _check_css_content(style_match.group(1)):
                    if not any(f.rule_id == css_rule and f.message == css_msg for f in file_findings):
                        unsafe_patterns.append(f"{norm_path}:{css_rule}")
                        file_findings.append(
                            CodeValidationFinding(
                                rule_id=css_rule,
                                category="network_reference" if css_rule == "EXTERNAL_URL_BLOCKED" else "html_security",
                                severity="error",
                                path=norm_path,
                                message=css_msg,
                            )
                        )

            for rule_id, msg, line_no in _scan_jsx_tags_balanced(source):
                key = (rule_id, line_no, msg)
                if key not in seen_markup_keys:
                    seen_markup_keys.add(key)
                    unsafe_patterns.append(f"{norm_path}:{rule_id}")
                    if rule_id == "EXTERNAL_URL_BLOCKED":
                        external_urls.append(f"{norm_path}: {msg}")
                    file_findings.append(
                        CodeValidationFinding(
                            rule_id=rule_id,
                            category="network_reference" if rule_id == "EXTERNAL_URL_BLOCKED" else "html_security",
                            severity="error",
                            path=norm_path,
                            line_hint=line_no,
                            message=msg,
                        )
                    )

            for line_no in parser.missing_alt_imgs:
                accessibility_findings.append(f"{norm_path}: <img> missing alt attribute near line {line_no}.")
                file_findings.append(
                    CodeValidationFinding(
                        rule_id="A11Y_IMG_ALT",
                        category="accessibility",
                        severity="warning",
                        path=norm_path,
                        line_hint=line_no,
                        message="<img> element should include an explicit alt attribute.",
                    )
                )

        # 3. JS / TSX lexical screening & import allowlist.
        if ftype in {"tsx", "ts"}:
            comment_free = _mask_js_comments_and_strings(source, mask_strings=False)
            code_only = _mask_js_comments_and_strings(source, mask_strings=True)

            if _UNICODE_ESCAPE_IDENT_RE.search(code_only):
                unsafe_patterns.append(f"{norm_path}:JS_UNICODE_OBFUSCATION")
                file_findings.append(
                    CodeValidationFinding(
                        rule_id="JS_UNICODE_OBFUSCATION",
                        category="js_ts_screening",
                        severity="error",
                        path=norm_path,
                        message="Unicode escape obfuscation in JS/TS identifier code is forbidden.",
                    )
                )

            for rule_id, msg, pat in _DANGEROUS_JS_CODE_PATTERNS:
                if pat.search(code_only):
                    unsafe_patterns.append(f"{norm_path}:{rule_id}")
                    file_findings.append(
                        CodeValidationFinding(
                            rule_id=rule_id,
                            category="js_ts_screening",
                            severity="error",
                            path=norm_path,
                            message=msg,
                        )
                    )

            for sink_rule, sink_msg in _screen_bracket_subscripts(comment_free):
                unsafe_patterns.append(f"{norm_path}:{sink_rule}")
                file_findings.append(
                    CodeValidationFinding(
                        rule_id=sink_rule,
                        category="js_ts_screening",
                        severity="error",
                        path=norm_path,
                        message=sink_msg,
                    )
                )

            if ftype == "tsx" and (
                _JSX_STRING_HANDLER_RE.search(comment_free)
                or _JSX_LOWER_HTML_HANDLER_RE.search(comment_free)
            ):
                unsafe_patterns.append(f"{norm_path}:JSX_STRING_EVENT_HANDLER")
                file_findings.append(
                    CodeValidationFinding(
                        rule_id="JSX_STRING_EVENT_HANDLER",
                        category="js_ts_screening",
                        severity="error",
                        path=norm_path,
                        message="String-encoded or lowercase HTML JSX event handlers are forbidden.",
                    )
                )

            if ftype == "tsx" and _JSX_IMG_NO_ALT_RE.search(source):
                msg_alt = f"{norm_path}: <img> tag missing alt attribute."
                if msg_alt not in accessibility_findings:
                    accessibility_findings.append(msg_alt)
                    file_findings.append(
                        CodeValidationFinding(
                            rule_id="A11Y_IMG_ALT",
                            category="accessibility",
                            severity="warning",
                            path=norm_path,
                            message="<img> element should declare an alt attribute.",
                        )
                    )

            if ftype == "tsx" and _CLICKABLE_NON_BUTTON_RE.search(source):
                accessibility_findings.append(f"{norm_path}: Interactive click handler attached to non-button container.")
                file_findings.append(
                    CodeValidationFinding(
                        rule_id="A11Y_CLICKABLE_DIV",
                        category="accessibility",
                        severity="warning",
                        path=norm_path,
                        message="Prefer semantic <button> or <a> instead of clickable <div>/<span>.",
                    )
                )

            if _AMBIGUOUS_IMPORT_RE.search(comment_free):
                disallowed_imports.append(f"{norm_path}: (ambiguous)")
                file_findings.append(
                    CodeValidationFinding(
                        rule_id="AMBIGUOUS_IMPORT",
                        category="import_allowlist",
                        severity="error",
                        path=norm_path,
                        message="Ambiguous or interpolated import/export module specifier is forbidden.",
                    )
                )

            for match in _STATEMENT_IMPORT_RE.finditer(comment_free):
                spec = match.group(2).strip()
                if spec.startswith("./") or spec.startswith("../"):
                    if not _resolve_relative_import(norm_path, spec, manifest_paths):
                        disallowed_imports.append(f"{norm_path}: {spec}")
                        file_findings.append(
                            CodeValidationFinding(
                                rule_id="UNRESOLVED_LOCAL_IMPORT",
                                category="import_allowlist",
                                severity="error",
                                path=norm_path,
                                message=f"Relative import '{spec}' does not resolve inside generated files.",
                            )
                        )
                elif spec not in _ALLOWED_BARE_IMPORTS:
                    disallowed_imports.append(f"{norm_path}: {spec}")
                    file_findings.append(
                        CodeValidationFinding(
                            rule_id="DISALLOWED_PACKAGE_IMPORT",
                            category="import_allowlist",
                            severity="error",
                            path=norm_path,
                            message=f"External package import '{spec}' is not on the Phase 3.3 allowlist.",
                        )
                    )

            delim_err = _check_balanced_delimiters(source)
            if delim_err is not None:
                file_findings.append(
                    CodeValidationFinding(
                        rule_id="UNBALANCED_SYNTAX",
                        category="js_ts_screening",
                        severity="error",
                        path=norm_path,
                        message=delim_err,
                    )
                )

        if ftype == "css":
            for css_rule, css_msg in _check_css_content(source):
                unsafe_patterns.append(f"{norm_path}:{css_rule}")
                if css_rule == "EXTERNAL_URL_BLOCKED":
                    external_urls.append(f"{norm_path}: {css_msg}")
                file_findings.append(
                    CodeValidationFinding(
                        rule_id=css_rule,
                        category="network_reference" if css_rule == "EXTERNAL_URL_BLOCKED" else "html_security",
                        severity="error",
                        path=norm_path,
                        message=css_msg,
                    )
                )

        all_findings.extend(file_findings)
        has_file_error = any(f.severity == "error" for f in file_findings)
        status = "failed" if has_file_error else ("warnings" if file_findings else "passed")

        filtered_ir_ids = [nid for nid in draft.ir_node_ids if nid in valid_ir_node_ids]
        filtered_asm_ids = [aid for aid in draft.assumption_ids if aid in valid_assumption_ids]

        validated_files.append(
            GeneratedCodeFile(
                path=norm_path,
                file_type=ftype,
                source_code=source,
                byte_size=len(source.encode("utf-8")),
                provenance=file_provenance,  # type: ignore[arg-type]
                ir_node_ids=filtered_ir_ids,
                assumption_ids=filtered_asm_ids,
                validation_status=status,
                findings=file_findings,
            )
        )

    if not saw_any_main:
        accessibility_findings.append("Bundle lacks a semantic <main> landmark element.")
        all_findings.append(
            CodeValidationFinding(
                rule_id="A11Y_MISSING_MAIN",
                category="accessibility",
                severity="warning",
                path="(bundle)",
                message="Generated UI should include a semantic <main> landmark.",
            )
        )
    if not saw_any_header_nav:
        accessibility_findings.append("Bundle lacks a semantic <header> or <nav> landmark.")
        all_findings.append(
            CodeValidationFinding(
                rule_id="A11Y_MISSING_HEADER_NAV",
                category="accessibility",
                severity="warning",
                path="(bundle)",
                message="Generated UI should include a semantic <header> or <nav> landmark.",
            )
        )
    if not saw_any_focus_visible:
        accessibility_findings.append("No focus-visible keyboard indicator utility classes detected.")
    if saw_any_responsive:
        responsive_heuristics.append("Detected Tailwind responsive prefix or flex/grid utility patterns (heuristic only).")
    else:
        responsive_heuristics.append("No Tailwind responsive breakpoint prefixes detected (heuristic only).")

    blocking_errors = [f for f in all_findings if f.severity == "error"]
    warnings = [f for f in all_findings if f.severity == "warning"]

    report = CodeValidationReport(
        passed=len(blocking_errors) == 0,
        checks_executed=checks_executed,
        blocking_errors=blocking_errors,
        warnings=warnings,
        disallowed_imports=list(dict.fromkeys(disallowed_imports)),
        unsafe_patterns=list(dict.fromkeys(unsafe_patterns)),
        external_urls=list(dict.fromkeys(external_urls)),
        secret_findings=list(dict.fromkeys(secret_findings)),
        accessibility_findings=list(dict.fromkeys(accessibility_findings)),
        responsive_heuristics=responsive_heuristics,
        total_files=len(validated_files),
        total_bytes=total_bytes,
        tsc_verified=False,
        runtime_executed=False,
        execution_performed=False,
    )
    return validated_files, report
