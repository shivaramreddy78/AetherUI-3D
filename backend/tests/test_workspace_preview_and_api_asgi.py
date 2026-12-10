"""Phase 4 tests for isolated static preview security and full ASGI workspace workflows."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.core.config import Settings
from backend.main import create_app
from backend.schemas.workspace import WorkspaceCreateRequest
from backend.tests.auth_test_support import use_test_auth_overrides
from backend.tests.test_analysis_api_asgi import _build_multipart_body, _encode_sample_image
from backend.tests.test_fastapi_and_foundation_service import _asgi_request
from backend.workspace.config import WorkspaceConfig
from backend.workspace.preview_engine import PREVIEW_CSP_POLICY, build_isolated_preview
from backend.workspace.storage import WorkspaceManager


async def _asgi_json(
    app: object,
    method: str,
    path: str,
    *,
    payload: object | None = None,
    query_string: bytes = b"",
    multipart_body: bytes | None = None,
    multipart_ctype: str | None = None,
) -> tuple[int, dict[str, str], dict[str, object]]:
    use_test_auth_overrides(app)
    headers = [(b"host", b"testserver"), (b"origin", b"http://localhost:5173")]
    raw_body = b""
    if multipart_body is not None and multipart_ctype is not None:
        raw_body = multipart_body
        headers.append((b"content-type", multipart_ctype.encode("latin1")))
    elif payload is not None:
        raw_body = json.dumps(payload).encode("utf-8")
        headers.append((b"content-type", b"application/json"))
    headers.append((b"content-length", str(len(raw_body)).encode("ascii")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string,
        "headers": headers,
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }
    sent = False
    status_code = 0
    resp_headers: dict[str, str] = {}
    chunks: list[bytes] = []

    async def receive() -> dict[str, object]:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": raw_body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(msg: dict[str, object]) -> None:
        nonlocal status_code
        if msg["type"] == "http.response.start":
            status_code = int(msg["status"])  # type: ignore[arg-type]
            for k, v in msg.get("headers", []):  # type: ignore[assignment]
                resp_headers[k.decode("latin1").lower()] = v.decode("latin1")
        elif msg["type"] == "http.response.body":
            chunks.append(bytes(msg.get("body", b"")))  # type: ignore[arg-type]

    await app(scope, receive, send)  # type: ignore[operator]
    body_payload = json.loads(b"".join(chunks).decode("utf-8")) if chunks else {}
    return status_code, resp_headers, body_payload


class TestPreviewEngineSecurity:
    """Verify preview blocks scripts, handlers, obfuscated URIs, unsafe CSS/SVG, and traversal."""

    def test_valid_static_preview_inlines_css_and_safe_svg_with_strict_csp(self, tmp_path: Path) -> None:
        mgr = WorkspaceManager(WorkspaceConfig(workspace_root_dir=tmp_path))
        proj = mgr.create_project(WorkspaceCreateRequest(name="SafePreview", starter_template="blank"))
        pid = proj.project.project_id

        mgr.create_entry(
            pid,
            rel_path="styles.css",
            kind="file",
            content="body { background: #0b0f17; color: #f8fafc; }",
        )
        mgr.create_entry(
            pid,
            rel_path="icon.svg",
            kind="file",
            content='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" /></svg>',
        )
        mgr.create_entry(
            pid,
            rel_path="index.html",
            kind="file",
            content=(
                '<!DOCTYPE html><html><head><link rel="stylesheet" href="./styles.css" /></head>'
                '<body><main><img src="./icon.svg" alt="Badge" /></main></body></html>'
            ),
        )

        preview = build_isolated_preview(manager=mgr, project_id=pid)
        assert preview.status == "ready"
        assert preview.rendered is True
        assert preview.sandbox_attribute == ""
        assert preview.scripts_enabled is False
        assert preview.same_origin_enabled is False
        assert preview.execution_performed is False
        assert preview.csp_policy == PREVIEW_CSP_POLICY
        assert preview.preview_html is not None
        assert "script-src 'none'" in preview.preview_html
        assert "background: #0b0f17" in preview.preview_html
        assert "data:image/svg+xml;utf8," in preview.preview_html

    def test_tsx_only_workspace_reports_unsupported_without_execution(self, tmp_path: Path) -> None:
        mgr = WorkspaceManager(WorkspaceConfig(workspace_root_dir=tmp_path))
        proj = mgr.create_project(WorkspaceCreateRequest(name="ReactOnly", starter_template="blank"))
        mgr.create_entry(
            proj.project.project_id,
            rel_path="src/App.tsx",
            kind="file",
            content="export default function App(){ return <main>Hi</main>; }",
        )
        preview = build_isolated_preview(manager=mgr, project_id=proj.project.project_id)
        assert preview.status == "unsupported"
        assert preview.rendered is False
        assert preview.preview_html is None
        assert preview.execution_performed is False

    @pytest.mark.parametrize(
        ("extra_files", "bad_html"),
        [
            ({}, "<main><script>window.parent.postMessage('pwn', '*')</script></main>"),
            ({}, '<main><button onclick="alert(1)">Click</button></main>'),
            ({}, '<main><a href="javascript:alert(1)">Link</a></main>'),
            ({}, '<main><a href="java&#x09;script:top.location=\'https://evil.com\'">Nav</a></main>'),
            ({}, '<main><a href="#x" target="_top">NavTop</a></main>'),
            ({}, '<main><form action="https://evil.example/steal"><button>Send</button></form></main>'),
            ({}, '<main><base href="https://evil.example/" /></main>'),
            ({}, '<main><img src="https://evil.example/track.png" alt="x" /></main>'),
            ({}, '<main><img src="data:text/html,<script>alert(1)</script>" alt="x" /></main>'),
            ({}, '<main><link rel="stylesheet" href="https://evil.example/ext.css" /></main>'),
            ({}, "<main><style>@import 'https://evil.example/a.css';</style></main>"),
            ({}, r"<main><style>body { width: \65xpression(1); }</style></main>"),
            ({}, '<main><svg><script>alert(1)</script></svg></main>'),
            ({}, '<main><svg><foreignObject><body onload="alert(1)"></body></foreignObject></svg></main>'),
            ({}, '<main><svg><use xlink:href="https://evil.example/sprite.svg#a" /></svg></main>'),
            ({}, '<main><meta http-equiv="Content-Security-Policy" content="script-src \'unsafe-inline\'" /></main>'),
            ({}, '<main><link rel="stylesheet" href="../secret.css" /></main>'),
            ({}, '<main><img src="../secret.svg" alt="x" /></main>'),
            (
                {"bad.svg": '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>'},
                '<main><img src="./bad.svg" alt="Unsafe SVG" /></main>',
            ),
        ],
    )
    def test_preview_blocks_xss_exfiltration_traversal_and_csp_bypass(
        self,
        tmp_path: Path,
        extra_files: dict[str, str],
        bad_html: str,
    ) -> None:
        mgr = WorkspaceManager(WorkspaceConfig(workspace_root_dir=tmp_path))
        proj = mgr.create_project(WorkspaceCreateRequest(name="Adversarial", starter_template="blank"))
        pid = proj.project.project_id
        for p, c in extra_files.items():
            mgr.create_entry(pid, rel_path=p, kind="file", content=c)
        mgr.create_entry(pid, rel_path="index.html", kind="file", content=bad_html)

        preview = build_isolated_preview(manager=mgr, project_id=pid)
        assert preview.status == "blocked"
        assert preview.rendered is False
        assert preview.preview_html is None
        assert len(preview.blocking_errors) >= 1


class TestWorkspaceEndToEndASGI:
    """Verify full synthesis -> workspace -> explorer -> editor -> preview -> reset -> delete."""

    @pytest.mark.anyio
    async def test_full_e2e_workspace_flow_over_asgi(self, tmp_path: Path) -> None:
        app = create_app(
            Settings(demo_mock_mode=True, synthesis_rate_limit_rpm=20),
            workspace_config=WorkspaceConfig(workspace_root_dir=tmp_path),
        )

        # 1. Synthesize HTML workspace from screenshot.
        body, ctype = _build_multipart_body(
            filename="ui.png",
            content_type="image/png",
            file_bytes=_encode_sample_image("PNG"),
            fields={"project_name": "E2E Lab", "framework": "html"},
        )
        c_init, _, p_init = await _asgi_json(
            app,
            "POST",
            "/api/v1/workspaces/synthesize-and-init",
            multipart_body=body,
            multipart_ctype=ctype,
        )
        assert c_init == 201
        pid = str(p_init["project"]["project_id"])  # type: ignore[index]

        # 2. List workspaces + read tree + read index.html.
        c_list, _, p_list = await _asgi_json(app, "GET", "/api/v1/workspaces")
        assert c_list == 200
        assert p_list["total_count"] == 1

        c_read, _, p_read = await _asgi_json(
            app,
            "GET",
            f"/api/v1/workspaces/{pid}/file",
            query_string=b"path=index.html",
        )
        assert c_read == 200
        orig_html = str(p_read["content"])
        orig_sha = str(p_read["metadata"]["sha256"])  # type: ignore[index]

        # 3. Preview passes initially.
        c_prev1, _, p_prev1 = await _asgi_json(app, "POST", f"/api/v1/workspaces/{pid}/preview")
        assert c_prev1 == 200
        assert p_prev1["status"] == "ready"
        assert p_prev1["rendered"] is True
        assert p_prev1["sandbox_attribute"] == ""

        # 4. Edit index.html cleanly -> preview refreshes.
        edited_html = orig_html.replace("Design Layout", "Edited Observatory Layout")
        c_save, _, p_save = await _asgi_json(
            app,
            "PUT",
            f"/api/v1/workspaces/{pid}/files",
            payload={"path": "index.html", "content": edited_html, "expected_sha256": orig_sha},
        )
        assert c_save == 200
        edited_sha = str(p_save["metadata"]["sha256"])  # type: ignore[index]

        c_prev2, _, p_prev2 = await _asgi_json(app, "POST", f"/api/v1/workspaces/{pid}/preview")
        assert c_prev2 == 200
        assert "Edited Observatory Layout" in str(p_prev2["preview_html"])

        # 5. Unsafe edit injects <script> -> preview blocks cleanly without corrupting workspace.
        c_save_bad, _, _ = await _asgi_json(
            app,
            "PUT",
            f"/api/v1/workspaces/{pid}/files",
            payload={
                "path": "index.html",
                "content": "<main><script>alert(1)</script></main>",
                "expected_sha256": edited_sha,
            },
        )
        assert c_save_bad == 200
        c_prev_bad, _, p_prev_bad = await _asgi_json(app, "POST", f"/api/v1/workspaces/{pid}/preview")
        assert c_prev_bad == 200
        assert p_prev_bad["status"] == "blocked"
        assert p_prev_bad["rendered"] is False
        assert p_prev_bad["preview_html"] is None

        # 6. Reset workspace restores original clean synthesis snapshot -> preview works again.
        c_reset, _, _ = await _asgi_json(
            app,
            "POST",
            f"/api/v1/workspaces/{pid}/reset",
            payload={"confirm": True},
        )
        assert c_reset == 200
        c_prev_res, _, p_prev_res = await _asgi_json(app, "POST", f"/api/v1/workspaces/{pid}/preview")
        assert c_prev_res == 200
        assert p_prev_res["status"] == "ready"

        # 7. Delete workspace requires confirmation, then succeeds.
        c_del_no, _, _ = await _asgi_request(app, "DELETE", f"/api/v1/workspaces/{pid}")
        assert c_del_no == 422

        c_del_yes, _, p_del = await _asgi_json(
            app,
            "DELETE",
            f"/api/v1/workspaces/{pid}",
            query_string=b"confirm=true",
        )
        assert c_del_yes == 200
        assert p_del["status"] == "deleted"

        c_gone, _, _ = await _asgi_json(app, "GET", f"/api/v1/workspaces/{pid}")
        assert c_gone == 404


def test_preview_sanitizes_case_insensitive_style_close_in_css_comments(tmp_path: Path) -> None:
    manager = WorkspaceManager(WorkspaceConfig(workspace_root_dir=tmp_path / "ws"))
    created = manager.create_project(WorkspaceCreateRequest(name="CSS Close", starter_template="blank"))
    pid = created.project.project_id

    css_payload = (
        "/* Spatial tokens safe comment */\n"
        "/* </STYLE><div id='injected'>HACK</div> */\n"
        "/* </StYlE   > */\n"
        ".card { color: #38bdf8; content: \"</STYLE>\"; }\n"
    )
    manager.create_entry(pid, rel_path="styles.css", kind="file", content=css_payload)
    manager.create_entry(
        pid,
        rel_path="index.html",
        kind="file",
        content="<!DOCTYPE html><html><head><link rel=\"stylesheet\" href=\"styles.css\"></head><body><main class=\"card\">Safe</main></body></html>",
    )

    preview = build_isolated_preview(manager=manager, project_id=pid)
    assert preview.status == "ready"
    assert preview.rendered is True
    assert preview.sandbox_attribute == ""
    assert preview.scripts_enabled is False
    assert preview.same_origin_enabled is False
    assert preview.preview_html is not None

    style_start = preview.preview_html.index('<style data-preview-css="styles.css">')
    style_end = preview.preview_html.index("</style>", style_start)
    style_body = preview.preview_html[style_start + len('<style data-preview-css="styles.css">') : style_end]
    assert "</STYLE>" not in style_body
    assert "</StYlE" not in style_body
    assert "</style" not in style_body.lower()
    assert r"<\/style" in style_body
    assert "/* Spatial tokens safe comment */" in style_body
    assert PREVIEW_CSP_POLICY in preview.preview_html


def test_preview_ignores_commented_link_tags_and_inlines_active_stylesheets(tmp_path: Path) -> None:
    manager = WorkspaceManager(WorkspaceConfig(workspace_root_dir=tmp_path / "ws"))
    created = manager.create_project(WorkspaceCreateRequest(name="Comment Link", starter_template="blank"))
    pid = created.project.project_id

    manager.create_entry(pid, rel_path="real.css", kind="file", content="body { color: #0ea5e9; }")
    manager.create_entry(pid, rel_path="extra.css", kind="file", content="main { padding: 16px; }")
    manager.create_entry(
        pid,
        rel_path="index.html",
        kind="file",
        content=(
            "<!DOCTYPE html><html><head>\n"
            "  <!-- Keep unrelated comment intact -->\n"
            "  <!-- <link rel=\"stylesheet\" href=\"ghost.css\"> -->\n"
            "  <link rel=\"stylesheet\" href=\"real.css\">\n"
            "  <!-- <link rel='stylesheet' href='ghost2.css'> -->\n"
            "  <link rel='stylesheet' href='extra.css' />\n"
            "</head><body><main>Active</main></body></html>"
        ),
    )

    preview = build_isolated_preview(manager=manager, project_id=pid)
    assert preview.status == "ready"
    assert preview.rendered is True
    assert preview.preview_html is not None
    html_out = preview.preview_html
    assert "<!-- Keep unrelated comment intact -->" in html_out
    assert '<!-- <link rel="stylesheet" href="ghost.css"> -->' in html_out
    assert "<!-- <link rel='stylesheet' href='ghost2.css'> -->" in html_out
    assert '<style data-preview-css="real.css">' in html_out
    assert "body { color: #0ea5e9; }" in html_out
    assert '<style data-preview-css="extra.css">' in html_out
    assert "main { padding: 16px; }" in html_out
    assert html_out.index('<style data-preview-css="real.css">') < html_out.index('<style data-preview-css="extra.css">')
