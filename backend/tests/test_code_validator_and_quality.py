"""Tests for Phase 3.3 zero-execution static validator and transparent quality scorer."""

from __future__ import annotations

import pytest

from backend.core.config import Settings
from backend.engines.code_validator import validate_generated_bundle
from backend.engines.design_spec_builder import build_design_spec_ir
from backend.engines.quality_scorer import score_synthesized_bundle
from backend.schemas.synthesis import (
    CodeTraceabilityEntry,
    GeminiGeneratedFileDraft,
    SynthesisRequestOptions,
)
from backend.services.visual_intelligence_service import analyze_visual_design
from backend.tests.test_analysis_api_asgi import _encode_sample_image


@pytest.mark.anyio
async def test_validator_rejects_path_traversal_duplicates_and_bundle_limits() -> None:
    settings = Settings(demo_mock_mode=True, max_synthesis_files=2, max_synthesis_file_bytes=1024)
    analysis = await analyze_visual_design(_encode_sample_image("PNG"), settings)
    ir = build_design_spec_ir(analysis=analysis, options=SynthesisRequestOptions(), settings=settings)

    bad_drafts = [
        GeminiGeneratedFileDraft(path="../etc/passwd", file_type="ts", source_code="export const x = 1;"),
        GeminiGeneratedFileDraft(path="src/App.tsx", file_type="tsx", source_code="export default function App(){return <main />;}"),
        GeminiGeneratedFileDraft(path="SRC/app.tsx", file_type="tsx", source_code="export default function App(){return <main />;}"),
    ]
    _, report = validate_generated_bundle(
        drafts=bad_drafts,
        file_provenance="mock_simulated",
        ir=ir,
        settings=settings,
    )
    assert report.passed is False
    assert report.tsc_verified is False
    assert report.runtime_executed is False
    assert report.execution_performed is False
    rule_ids = {e.rule_id for e in report.blocking_errors}
    assert "INVALID_PATH" in rule_ids
    assert "DUPLICATE_PATH" in rule_ids
    assert "MAX_FILES_EXCEEDED" in rule_ids


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("file_type", "path", "bad_code", "expected_rule"),
    [
        ("html", "index.html", "<main><script>alert(1)</script></main>", "HTML_BANNED_TAG"),
        ("html", "index.html", '<main><button onclick="alert(1)">Go</button></main>', "HTML_INLINE_HANDLER"),
        ("html", "index.html", '<main><a href="javascript:alert(1)">Link</a></main>', "HTML_DANGEROUS_URI"),
        ("html", "index.html", '<main><div style="width:expression(1)"></div></main>', "CSS_UNSAFE_STYLE"),
        ("html", "index.html", '<main><a href="java&#x09;script:alert(1)">Link</a></main>', "HTML_DANGEROUS_URI"),
        ("html", "index.html", '<main><a href="jav&#x0a;ascript:alert(1)">Link</a></main>', "HTML_DANGEROUS_URI"),
        ("html", "index.html", "<main><style>body{width:expression(alert(1))}</style></main>", "CSS_UNSAFE_STYLE"),
        ("css", "src/escape.css", r"body { width: \65xpression(1); }", "CSS_UNSAFE_STYLE"),
        ("css", "src/escape2.css", r"body { width: expre\ssion(1); }", "CSS_UNSAFE_STYLE"),
        ("css", "src/escape2b.css", r"body { width: ex\000070ression(1); }", "CSS_UNSAFE_STYLE"),
        ("css", "src/escape3.css", r"@\69mport 'evil.css';", "CSS_UNSAFE_STYLE"),
        ("css", "src/escape_url.css", r"body { background: u\72l(\6a\61vascript:alert(1)); }", "CSS_UNSAFE_STYLE"),
        ("css", "src/escape_ext.css", r"body { background: url('\68ttps://evil.example/bg.png'); }", "EXTERNAL_URL_BLOCKED"),
        ("css", "src/escape_proto.css", r"body { background: url(\/\/evil.example/bg.png); }", "EXTERNAL_URL_BLOCKED"),
        ("html", "index.html", '<main><img src="//evil.example/a.png" alt="x" /></main>', "EXTERNAL_URL_BLOCKED"),
        ("css", "src/styles.css", "body { background: url('https://evil.example/bg.png'); }", "EXTERNAL_URL_BLOCKED"),
        ("css", "src/styles.css", "body { background: url(//evil.example/bg.png); }", "EXTERNAL_URL_BLOCKED"),
        ("tsx", "src/App.tsx", 'export default function App(){ return <main><a onClick={() => {}} href="javascript:alert(1)">Go</a></main>; }', "HTML_DANGEROUS_URI"),
        ("tsx", "src/App.tsx", 'export default function App(){ return <button onClick="alert(1)">Go</button>; }', "JSX_STRING_EVENT_HANDLER"),
        ("tsx", "src/App.tsx", "export default function App(){ return <div dangerouslySetInnerHTML={{__html:'x'}} />; }", "REACT_DANGEROUS_HTML"),
        ("tsx", "src/App.tsx", "export default function App(){ eval('1+1'); return <main />; }", "JS_EVAL"),
        ("tsx", "src/App.tsx", "export default function App(){ const el: any = null; el['innerHTML'] = 'x'; return <main />; }", "OBFUSCATED_BRACKET_SINK"),
        ("tsx", "src/App.tsx", "export default function App(){ const el: any = null; el['in' + 'nerHTML'] = 'x'; return <main />; }", "OBFUSCATED_BRACKET_SINK"),
        ("tsx", "src/App.tsx", "export default function App(){ window?.['eval']('1'); return <main />; }", "GLOBAL_BRACKET_EXEC"),
        ("tsx", "src/App.tsx", r"export default function App(){ (0, ev\u0061l)('1'); return <main />; }", "JS_UNICODE_OBFUSCATION"),
        ("tsx", "src/App.tsx", r"export default function App(){ const el: any = null; el['\u0069nnerHTML'] = 'x'; return <main />; }", "OBFUSCATED_BRACKET_SINK"),
        ("tsx", "src/App.tsx", "import foo from 'evil-pkg';\nexport default function App(){ return <main>{foo}</main>; }", "DISALLOWED_PACKAGE_IMPORT"),
        ("tsx", "src/App.tsx", "const a = 1; import evil from 'evil-pkg';\nexport default function App(){ return <main>{String(a)}{String(evil)}</main>; }", "DISALLOWED_PACKAGE_IMPORT"),
        ("tsx", "src/App.tsx", "export { secret } from 'evil-pkg';\nexport default function App(){ return <main />; }", "DISALLOWED_PACKAGE_IMPORT"),
        ("tsx", "src/App.tsx", "import x from `./evil`;\nexport default function App(){ return <main>{x}</main>; }", "AMBIGUOUS_IMPORT"),
        ("tsx", "src/App.tsx", "export default function App(){ const m = import('./Other'); return <main />; }", "DYNAMIC_IMPORT"),
        ("tsx", "src/App.tsx", "import x from './DoesNotExist';\nexport default function App(){ return <main>{x}</main>; }", "UNRESOLVED_LOCAL_IMPORT"),
        ("ts", "src/tokens.ts", "export const k = 'AIzaSySecretKeyInsideCode1234';", "SECRET_LEAK_RISK"),
        ("html", "index.html", '<main><img src="https://evil.example.com/a.png" alt="x" /></main>', "EXTERNAL_URL_BLOCKED"),
        ("ts", "src/broken.ts", "export const obj = { a: 1;", "UNBALANCED_SYNTAX"),
    ],
)
async def test_validator_blocks_unsafe_html_js_imports_secrets_and_urls(
    file_type: str,
    path: str,
    bad_code: str,
    expected_rule: str,
) -> None:
    settings = Settings(demo_mock_mode=True)
    analysis = await analyze_visual_design(_encode_sample_image("PNG"), settings)
    ir = build_design_spec_ir(analysis=analysis, options=SynthesisRequestOptions(), settings=settings)

    draft = GeminiGeneratedFileDraft(path=path, file_type=file_type, source_code=bad_code)  # type: ignore[arg-type]
    _, report = validate_generated_bundle(
        drafts=[draft],
        file_provenance="mock_simulated",
        ir=ir,
        settings=settings,
    )
    assert report.passed is False
    assert any(e.rule_id == expected_rule for e in report.blocking_errors)
    assert report.tsc_verified is False
    assert report.runtime_executed is False
    assert report.execution_performed is False


@pytest.mark.anyio
async def test_validator_and_quality_scorer_separate_deterministic_and_heuristic_scores() -> None:
    settings = Settings(demo_mock_mode=True)
    analysis = await analyze_visual_design(_encode_sample_image("PNG"), settings)
    ir = build_design_spec_ir(analysis=analysis, options=SynthesisRequestOptions(), settings=settings)
    bg_hex = ir.color_tokens[0].hex

    safe_draft = GeminiGeneratedFileDraft(
        path="src/App.tsx",
        file_type="tsx",
        source_code=(
            "import React from 'react';\n"
            "export default function App() {\n"
            f"  return (<main className='grid md:grid-cols-2' style={{{{ backgroundColor: '{bg_hex}' }}}}>"
            "<div onClick={() => {}}><img src='local.png' /></div></main>);\n"
            "}\n"
        ),
        ir_node_ids=["ir_root"],
        assumption_ids=["asm_typography"],
    )

    files, report = validate_generated_bundle(
        drafts=[safe_draft],
        file_provenance="combined_analysis",
        ir=ir,
        settings=settings,
    )
    assert report.passed is True
    assert any("A11Y_IMG_ALT" == w.rule_id for w in report.warnings)
    assert any("A11Y_CLICKABLE_DIV" == w.rule_id for w in report.warnings)
    assert any("Detected Tailwind responsive prefix" in h for h in report.responsive_heuristics)

    traceability = [
        CodeTraceabilityEntry(
            file_path="src/App.tsx",
            ir_node_ids=["ir_root"],
            evidence_references=[],
            assumption_ids=["asm_typography"],
            unverified_references=["ir_node:ir_fake"],
            provenance="combined_analysis",
        )
    ]
    quality = score_synthesized_bundle(files=files, validation=report, ir=ir, traceability=traceability)
    assert quality.ir_token_adherence_pct == 100.0
    assert quality.evidence_traceability_coverage_pct == 100.0
    assert all(m.is_objective_measurement is True for m in quality.deterministic_checks)
    assert all(m.is_objective_measurement is False for m in quality.heuristic_indicators)
    assert any("tsc_verified=false" in item for item in quality.unverified_claims)
    assert any("ir_node:ir_fake" in item for item in quality.unverified_claims)


@pytest.mark.anyio
async def test_validator_accepts_safe_jsx_arrows_relative_assets_and_harmless_comments() -> None:
    settings = Settings(demo_mock_mode=True)
    analysis = await analyze_visual_design(_encode_sample_image("PNG"), settings)
    ir = build_design_spec_ir(analysis=analysis, options=SynthesisRequestOptions(), settings=settings)

    theme_file = GeminiGeneratedFileDraft(
        path="src/tokens/theme.ts",
        file_type="ts",
        source_code="export const primaryHex = '#0F172A';\n",
        ir_node_ids=["ir_root"],
    )
    css_file = GeminiGeneratedFileDraft(
        path="src/styles/app.css",
        file_type="css",
        source_code=(
            ".card { background-color: #0F172A; border-radius: 12px; padding: 16px; }\n"
            ".badge::before { content: '\\2022'; }\n"
            ".bg-local { background-image: url('./assets/pattern.svg'); }\n"
        ),
        ir_node_ids=["ir_root"],
    )
    app_file = GeminiGeneratedFileDraft(
        path="src/App.tsx",
        file_type="tsx",
        source_code=(
            "// Security guide: never call eval(), import x from 'evil-pkg', or mutate innerHTML.\n"
            "/* Block comment: export { bad } from 'evil-pkg'; window?.['eval'] */\n"
            "import React from 'react';\n"
            "import { primaryHex } from './tokens/theme';\n"
            "export default function App() {\n"
            '  const guidance = "Avoid eval() and innerHTML, and text from \'source\' should stay safe.";\n'
            "  const cls = `rounded p-4 md:grid-cols-2`;\n"
            "  return (\n"
            "    <div style={{ color: primaryHex }}>\n"
            "      <header><nav aria-label='Main'>AetherUI</nav></header>\n"
            "      <main className={cls}>\n"
            "        <img src='./assets/preview.png' alt='Preview graphic' />\n"
            "        <button type='button' onClick={(e) => { if (e.type) return; }}>{guidance}</button>\n"
            "      </main>\n"
            "    </div>\n"
            "  );\n"
            "}\n"
        ),
        ir_node_ids=["ir_root"],
        assumption_ids=["asm_typography"],
    )

    _, report = validate_generated_bundle(
        drafts=[theme_file, css_file, app_file],
        file_provenance="combined_analysis",
        ir=ir,
        settings=settings,
    )
    assert report.passed is True
    assert report.blocking_errors == []
    assert report.disallowed_imports == []
    assert report.unsafe_patterns == []

