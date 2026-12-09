"""Deterministic offline mock frontend code synthesis grounded in DesignSpecIR."""

from __future__ import annotations

import json
import re
from html import escape

from backend.schemas.design_spec import DesignSpecIR
from backend.schemas.synthesis import (
    GeminiCodeSynthesisPayload,
    GeminiGeneratedFileDraft,
    GeminiTraceabilityDraft,
    SynthesisRequestOptions,
)


def _safe_identifier(raw: str, *, fallback: str = "RegionBlock") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]", " ", raw).title().replace(" ", "")
    if not cleaned or cleaned[0].isdigit():
        return fallback
    return cleaned[:40]


def _pick_tokens(ir: DesignSpecIR) -> tuple[str, str, str, str]:
    token_map = {t.role: t.hex for t in ir.color_tokens}
    bg = token_map.get("background", "#0F172A")
    surface = token_map.get("surface", bg)
    accent = token_map.get("accent", "#38BDF8")
    text = token_map.get("text_primary", "#F8FAFC")
    return bg, surface, accent, text


def build_mock_synthesis_payload(
    *,
    ir: DesignSpecIR,
    options: SynthesisRequestOptions,
) -> GeminiCodeSynthesisPayload:
    """Deterministically generate valid HTML or React+TS+Tailwind files from DesignSpecIR."""
    bg_hex, surface_hex, accent_hex, text_hex = _pick_tokens(ir)
    prefix = options.component_prefix
    section_nodes = [n for n in ir.component_nodes if n.node_id != "ir_root"][:6]
    all_node_ids = [n.node_id for n in ir.component_nodes]
    all_asm_ids = [a.assumption_id for a in ir.assumptions[:4]]
    all_ev_ids = [f"{ev.source_type}:{ev.reference_id}" for ev in ir.evidence_references[:6]]

    if options.target.framework == "html":
        section_html_blocks: list[str] = []
        for node in section_nodes:
            title_safe = escape(node.label)
            role_safe = escape(node.role)
            section_html_blocks.append(
                f'        <article class="rounded-xl border p-6 shadow-sm" '
                f'style="background-color: {surface_hex}; border-color: {accent_hex}; color: {text_hex};">\n'
                f'          <div class="flex items-center justify-between gap-4">\n'
                f'            <h2 class="text-lg font-semibold">{title_safe}</h2>\n'
                f'            <span class="rounded-full px-3 py-1 text-xs font-medium" '
                f'style="background-color: {accent_hex}; color: {bg_hex};">{role_safe}</span>\n'
                f"          </div>\n"
                f'          <p class="mt-2 text-sm opacity-90">Offline mock section anchored to IR node {escape(node.node_id)}.</p>\n'
                f'          <button type="button" class="mt-4 rounded-lg px-4 py-2 text-sm font-medium '
                f'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2" '
                f'style="background-color: {accent_hex}; color: {bg_hex};">Inspect Action</button>\n'
                f"        </article>"
            )

        if not section_html_blocks:
            section_html_blocks.append(
                f'        <section class="rounded-xl border p-6" style="border-color: {accent_hex};">\n'
                f'          <h2 class="text-lg font-semibold">Primary Content Canvas</h2>\n'
                f'          <p class="mt-2 text-sm opacity-90">Simulated offline layout shell ({ir.canvas_width}x{ir.canvas_height}px).</p>\n'
                f"        </section>"
            )

        html_doc = (
            "<!DOCTYPE html>\n"
            '<html lang="en">\n'
            "<head>\n"
            '  <meta charset="utf-8" />\n'
            '  <meta name="viewport" content="width=device-width, initial-scale=1.0" />\n'
            f"  <title>{escape(prefix)} Synthesized UI Preview (Mock)</title>\n"
            "</head>\n"
            f'<body class="min-h-screen antialiased" style="background-color: {bg_hex}; color: {text_hex};">\n'
            '  <header class="border-b px-6 py-4" '
            f'style="border-color: {accent_hex};">\n'
            '    <nav aria-label="Primary navigation" class="mx-auto flex max-w-6xl items-center justify-between">\n'
            f'      <h1 class="text-xl font-bold">{escape(prefix)} Design Layout</h1>\n'
            f'      <span class="text-xs opacity-80">WCAG {escape(options.accessibility_target)} Target</span>\n'
            "    </nav>\n"
            "  </header>\n"
            '  <main class="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-8">\n'
            '    <div class="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">\n'
            + "\n".join(section_html_blocks)
            + "\n    </div>\n"
            "  </main>\n"
            "</body>\n"
            "</html>\n"
        )
        files = [
            GeminiGeneratedFileDraft(
                path="index.html",
                file_type="html",
                source_code=html_doc,
                ir_node_ids=all_node_ids[:8],
                assumption_ids=all_asm_ids,
            )
        ]
        trace_links = [
            GeminiTraceabilityDraft(
                file_path="index.html",
                ir_node_ids=all_node_ids[:8],
                evidence_ids=all_ev_ids,
                assumption_ids=all_asm_ids,
            )
        ]
    else:
        tokens_payload = {token.token_name: token.hex for token in ir.color_tokens}
        tokens_ts = (
            f"export const {prefix.lower()}ThemeTokens = "
            + json.dumps(tokens_payload, indent=2)
            + " as const;\n\n"
            f"export type {prefix}ThemeTokenKey = keyof typeof {prefix.lower()}ThemeTokens;\n"
        )

        types_ts = (
            f"export interface {prefix}RegionCardProps {{\n"
            "  nodeId: string;\n"
            "  title: string;\n"
            "  role: string;\n"
            "  accentHex: string;\n"
            "  surfaceHex: string;\n"
            "  textHex: string;\n"
            "  backgroundHex: string;\n"
            "}\n"
        )

        card_comp = f"{prefix}RegionCard"
        card_tsx = (
            "import React from 'react';\n"
            f"import type {{ {prefix}RegionCardProps }} from '../types/design';\n\n"
            f"export function {card_comp}({{\n"
            "  nodeId,\n"
            "  title,\n"
            "  role,\n"
            "  accentHex,\n"
            "  surfaceHex,\n"
            "  textHex,\n"
            "  backgroundHex,\n"
            f"}}: {prefix}RegionCardProps) {{\n"
            "  return (\n"
            "    <article\n"
            '      data-ir-node={nodeId}\n'
            '      className="flex flex-col justify-between rounded-xl border p-6 shadow-sm"\n'
            "      style={{ backgroundColor: surfaceHex, borderColor: accentHex, color: textHex }}\n"
            "    >\n"
            "      <div>\n"
            '        <div className="flex items-center justify-between gap-3">\n'
            '          <h2 className="text-lg font-semibold">{title}</h2>\n'
            "          <span\n"
            '            className="rounded-full px-2.5 py-1 text-xs font-medium"\n'
            "            style={{ backgroundColor: accentHex, color: backgroundHex }}\n"
            "          >\n"
            "            {role}\n"
            "          </span>\n"
            "        </div>\n"
            '        <p className="mt-2 text-sm opacity-90">Offline deterministic mock component ({nodeId}).</p>\n'
            "      </div>\n"
            "      <button\n"
            '        type="button"\n'
            '        className="mt-4 self-start rounded-lg px-4 py-2 text-sm font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2"\n'
            "        style={{ backgroundColor: accentHex, color: backgroundHex }}\n"
            "      >\n"
            "        Primary Action\n"
            "      </button>\n"
            "    </article>\n"
            "  );\n"
            "}\n"
        )

        cards_data = [
            {
                "nodeId": node.node_id,
                "title": node.label,
                "role": node.role,
            }
            for node in (section_nodes or ir.component_nodes[:1])
        ]

        app_tsx = (
            "import React from 'react';\n"
            f"import {{ {prefix.lower()}ThemeTokens }} from './tokens/theme';\n"
            f"import {{ {card_comp} }} from './components/{card_comp}';\n\n"
            "const REGIONS = "
            + json.dumps(cards_data, indent=2)
            + ";\n\n"
            f"export default function {prefix}Layout() {{\n"
            f"  const bgHex = {prefix.lower()}ThemeTokens.bg_primary ?? '{bg_hex}';\n"
            f"  const surfaceHex = {prefix.lower()}ThemeTokens.surface_alt ?? '{surface_hex}';\n"
            f"  const accentHex = {prefix.lower()}ThemeTokens.accent_primary ?? '{accent_hex}';\n"
            f"  const textHex = {prefix.lower()}ThemeTokens.text_primary ?? '{text_hex}';\n\n"
            "  return (\n"
            "    <div\n"
            '      className="min-h-screen antialiased"\n'
            "      style={{ backgroundColor: bgHex, color: textHex }}\n"
            "    >\n"
            '      <header className="border-b px-6 py-4" style={{ borderColor: accentHex }}>\n'
            '        <nav aria-label="Primary navigation" className="mx-auto flex max-w-6xl items-center justify-between">\n'
            f'          <h1 className="text-xl font-bold">{prefix} Synthesized Interface</h1>\n'
            f'          <span className="text-xs opacity-80">WCAG {options.accessibility_target}</span>\n'
            "        </nav>\n"
            "      </header>\n"
            '      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-8">\n'
            '        <section className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">\n'
            "          {REGIONS.map((item) => (\n"
            f"            <{card_comp}\n"
            "              key={item.nodeId}\n"
            "              nodeId={item.nodeId}\n"
            "              title={item.title}\n"
            "              role={item.role}\n"
            "              accentHex={accentHex}\n"
            "              surfaceHex={surfaceHex}\n"
            "              textHex={textHex}\n"
            "              backgroundHex={bgHex}\n"
            "            />\n"
            "          ))}\n"
            "        </section>\n"
            "      </main>\n"
            "    </div>\n"
            "  );\n"
            "}\n"
        )

        files = [
            GeminiGeneratedFileDraft(
                path="src/tokens/theme.ts",
                file_type="ts",
                source_code=tokens_ts,
                ir_node_ids=["ir_root"],
                assumption_ids=all_asm_ids[:2],
            ),
            GeminiGeneratedFileDraft(
                path="src/types/design.ts",
                file_type="ts",
                source_code=types_ts,
                ir_node_ids=all_node_ids[:4],
                assumption_ids=all_asm_ids[:2],
            ),
            GeminiGeneratedFileDraft(
                path=f"src/components/{card_comp}.tsx",
                file_type="tsx",
                source_code=card_tsx,
                ir_node_ids=[n.node_id for n in section_nodes] or ["ir_root"],
                assumption_ids=all_asm_ids,
            ),
            GeminiGeneratedFileDraft(
                path="src/App.tsx",
                file_type="tsx",
                source_code=app_tsx,
                ir_node_ids=all_node_ids[:8],
                assumption_ids=all_asm_ids,
            ),
        ]
        trace_links = [
            GeminiTraceabilityDraft(
                file_path=f.path,
                ir_node_ids=f.ir_node_ids,
                evidence_ids=all_ev_ids,
                assumption_ids=f.assumption_ids,
            )
            for f in files
        ]

    return GeminiCodeSynthesisPayload(
        files=files,
        traceability_links=trace_links,
        applied_recommendations=[rec.title for rec in ir.accepted_recommendations],
        additional_assumptions=[
            "Simulated deterministic offline template generated from DesignSpecIR without calling Gemini."
        ],
        implementation_notes=[
            f"Mock bundle generated deterministically for {_safe_identifier(prefix)} ({options.target.framework})."
        ],
    )
