"""Deterministic DesignSpecIR builder enforcing Phase 3.3 trust-boundary rules."""

from __future__ import annotations

import re

from backend.core.config import Settings
from backend.engines.wcag_engine import calculate_contrast_ratio
from backend.schemas.analysis import ColorNode, ContrastPair, LayoutRegion
from backend.schemas.base import SynthesisProvenance
from backend.schemas.design_spec import (
    DesignSpecIR,
    IRAcceptedRecommendation,
    IRAccessibilityConstraints,
    IRColorToken,
    IRComponentNode,
    IRDesignAssumption,
)
from backend.schemas.recommendations import EvidenceReference
from backend.schemas.synthesis import SynthesisRequestOptions
from backend.schemas.visual_intelligence import VisualAnalysisResponse

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_SEMANTIC_TAG_MAP: dict[str, str] = {
    "navbar": "header",
    "header": "header",
    "nav": "nav",
    "navigation": "nav",
    "button": "button",
    "cta": "button",
    "card": "article",
    "input": "div",
    "form": "form",
    "footer": "footer",
    "sidebar": "aside",
    "modal": "section",
    "region": "section",
}


class IRLimitError(ValueError):
    """Raised when DesignSpecIR or untrusted user instructions exceed safety bounds."""


def sanitize_custom_instructions(raw: str | None, *, max_chars: int) -> str | None:
    """Strip control characters and enforce hard character limits on user synthesis instructions."""
    if raw is None:
        return None
    cleaned = _CONTROL_CHAR_RE.sub("", raw).strip()
    if not cleaned:
        return None
    if len(cleaned) > max_chars:
        raise IRLimitError(
            f"custom_instructions exceeds maximum allowed length of {max_chars} characters."
        )
    return cleaned


def _semantic_tag_for(component_type: str) -> str:
    lowered = component_type.strip().lower()
    for keyword, tag in _SEMANTIC_TAG_MAP.items():
        if keyword in lowered:
            return tag
    return "section"


def _build_color_tokens(
    *,
    colors: list[ColorNode],
    contrast_pairs: list[ContrastPair],
    auto_fixed_palette: list[str],
    min_contrast: float,
    assumptions: list[IRDesignAssumption],
    evidence_pool: list[EvidenceReference],
    is_mock: bool,
) -> list[IRColorToken]:
    tokens: list[IRColorToken] = []
    token_provenance: SynthesisProvenance = "mock_simulated" if is_mock else "computer_vision"

    primary_bg = colors[0] if colors else None
    role_names = ("background", "surface", "accent", "secondary")

    for idx, node in enumerate(colors[:6]):
        role = role_names[idx] if idx < len(role_names) else "secondary"
        if idx == 0:
            name = "bg_primary"
        elif idx == 1:
            name = "surface_alt"
        elif idx == 2:
            name = "accent_primary"
        else:
            name = f"palette_{idx + 1}"

        ev_id = f"color:{node.hex.upper()}"
        evidence_pool.append(
            EvidenceReference(
                source_type="color_node",
                reference_id=node.hex.upper(),
                detail=f"Measured CV cluster coverage={node.coverage_pct}%, luminance={node.luminance}",
                verified=True,
            )
        )
        aa_safe = False
        if primary_bg is not None and idx > 0:
            aa_safe = calculate_contrast_ratio(node.hex, primary_bg.hex) >= min_contrast

        tokens.append(
            IRColorToken(
                token_name=name,
                hex=node.hex.upper(),
                role=role,  # type: ignore[arg-type]
                luminance=node.luminance,
                coverage_pct=node.coverage_pct,
                wcag_aa_verified=aa_safe,
                provenance=token_provenance,
                evidence_ids=[ev_id],
            )
        )

    # Guarantee an explicit WCAG-safe text_primary token derived from contrast_pairs / auto_fixed_palette.
    existing_hexes = {t.hex.upper() for t in tokens}
    best_text_hex: str | None = None
    if primary_bg is not None:
        passing_against_bg = [
            p
            for p in contrast_pairs
            if p.ratio >= min_contrast and primary_bg.hex.upper() in {p.fg.upper(), p.bg.upper()}
        ]
        if passing_against_bg:
            top_pair = max(passing_against_bg, key=lambda p: p.ratio)
            best_text_hex = (
                top_pair.bg.upper() if top_pair.fg.upper() == primary_bg.hex.upper() else top_pair.fg.upper()
            )
            evidence_pool.append(
                EvidenceReference(
                    source_type="contrast_pair",
                    reference_id=f"{top_pair.fg}/{top_pair.bg}",
                    detail=f"WCAG contrast ratio {top_pair.ratio}:1",
                    verified=True,
                )
            )
        else:
            for candidate in auto_fixed_palette:
                if calculate_contrast_ratio(candidate, primary_bg.hex) >= min_contrast:
                    best_text_hex = candidate.upper()
                    break

    if best_text_hex is None:
        best_text_hex = "#F8FAFC" if (primary_bg is None or primary_bg.luminance < 0.179) else "#0F172A"
        assumptions.append(
            IRDesignAssumption(
                assumption_id="asm_text_pole",
                category="color",
                description=f"Defaulted high-contrast foreground text token to {best_text_hex}.",
                rationale="Measured palette lacked an explicit 4.5:1 pair against primary background.",
                confidence_band="medium",
                origin="inferred_fallback",
            )
        )
        tokens.append(
            IRColorToken(
                token_name="text_primary",
                hex=best_text_hex,
                role="text_primary",
                luminance=1.0 if best_text_hex == "#F8FAFC" else 0.01,
                coverage_pct=None,
                wcag_aa_verified=(
                    True
                    if primary_bg is None
                    else calculate_contrast_ratio(best_text_hex, primary_bg.hex) >= min_contrast
                ),
                provenance="design_assumption",
                evidence_ids=["asm:asm_text_pole"],
            )
        )
    else:
        tokens.append(
            IRColorToken(
                token_name="text_primary",
                hex=best_text_hex,
                role="text_primary",
                luminance=next((c.luminance for c in colors if c.hex.upper() == best_text_hex), 0.95),
                coverage_pct=next((c.coverage_pct for c in colors if c.hex.upper() == best_text_hex), None),
                wcag_aa_verified=True,
                provenance=token_provenance,
                evidence_ids=[f"color:{best_text_hex}"] if best_text_hex in existing_hexes else ["score:auto_fixed_palette"],
            )
        )

    return tokens


def build_design_spec_ir(
    *,
    analysis: VisualAnalysisResponse,
    options: SynthesisRequestOptions,
    settings: Settings,
) -> DesignSpecIR:
    """Build a bounded, evidence-grounded DesignSpecIR strictly from server VisualAnalysisResponse."""
    is_mock = analysis.provider_metadata.execution_mode == "demo_mock"
    base_prov: SynthesisProvenance = "mock_simulated" if is_mock else "combined_analysis"

    cleaned_instructions = sanitize_custom_instructions(
        options.custom_instructions,
        max_chars=settings.max_custom_instructions_chars,
    )

    assumptions: list[IRDesignAssumption] = [
        IRDesignAssumption(
            assumption_id="asm_typography",
            category="typography",
            description="Using system sans-serif utility scale (text-base/leading-relaxed) instead of proprietary webfonts.",
            rationale="Static screenshot pixels do not establish exact CSS font families or licensing.",
            confidence_band="low",
            origin="framework_default",
        ),
        IRDesignAssumption(
            assumption_id="asm_spacing",
            category="spacing",
            description="Using 4px/8px Tailwind spacing rhythm (p-4, p-6, gap-4, gap-6).",
            rationale="Relative container proportions observed visually map cleanly onto standard spacing tokens.",
            confidence_band="low",
            origin="inferred_fallback",
        ),
        IRDesignAssumption(
            assumption_id="asm_responsive",
            category="responsive",
            description=f"Stack multi-column sections vertically on narrow viewports across {', '.join(options.responsive_breakpoints)}.",
            rationale="Static single-viewport image does not reveal breakpoint media-query behavior.",
            confidence_band="low",
            origin="framework_default",
        ),
    ]

    evidence_pool: list[EvidenceReference] = [
        EvidenceReference(
            source_type="accessibility_score",
            reference_id="palette_wcag_score",
            detail=f"Measured server WCAG palette score {analysis.accessibility_score}/100",
            verified=True,
        )
    ]

    min_ratio = 7.0 if options.accessibility_target == "AAA" else 4.5
    color_tokens = _build_color_tokens(
        colors=analysis.dominant_colors,
        contrast_pairs=analysis.contrast_pairs,
        auto_fixed_palette=analysis.auto_fixed_palette,
        min_contrast=min_ratio,
        assumptions=assumptions,
        evidence_pool=evidence_pool,
        is_mock=is_mock,
    )
    available_token_names = [t.token_name for t in color_tokens[:3]]

    region_map: dict[str, LayoutRegion] = {r.region_id: r for r in analysis.layout_regions}
    for region in analysis.layout_regions[: settings.max_ir_nodes]:
        evidence_pool.append(
            EvidenceReference(
                source_type="layout_region",
                reference_id=region.region_id,
                detail=f"OpenCV bbox ({region.bbox.x},{region.bbox.y},{region.bbox.width}x{region.bbox.height})",
                verified=True,
            )
        )

    uncertain_notes: list[str] = list(analysis.uncertain_findings)
    nodes: list[IRComponentNode] = [
        IRComponentNode(
            node_id="ir_root",
            parent_id=None,
            role="page_shell",
            semantic_tag="main",
            label="Primary Application Layout Shell",
            depth_layer=0,
            matched_region_id=None,
            bbox=None,
            token_refs=available_token_names,
            evidence_ids=["score:palette_wcag_score"],
            assumption_ids=["asm_spacing", "asm_responsive"],
            confidence_band="medium",
            is_uncertain=True,
            provenance="mock_simulated" if is_mock else "design_assumption",
        )
    ]

    used_region_ids: set[str] = set()
    max_nodes = max(1, settings.max_ir_nodes)

    for comp in analysis.component_observations:
        if len(nodes) >= max_nodes:
            break

        # Trust rule: low-confidence uncertain observations cannot independently dictate structural specs.
        if comp.confidence.is_uncertain and comp.confidence.band == "low" and not is_mock:
            uncertain_notes.append(
                f"Excluded low-confidence uncertain component '{comp.label}' from factual IR nodes."
            )
            continue

        matched_reg = region_map.get(comp.matched_region_id) if comp.matched_region_id else None
        if comp.matched_region_id and matched_reg is None:
            uncertain_notes.append(
                f"Omitted unverified region '{comp.matched_region_id}' from IR node for '{comp.label}'."
            )

        node_assumptions: list[str] = ["asm_typography"]
        node_evidence: list[str] = []
        if matched_reg is not None:
            used_region_ids.add(matched_reg.region_id)
            node_evidence.append(f"region:{matched_reg.region_id}")
        else:
            node_assumptions.append("asm_spacing")

        node_prov: SynthesisProvenance
        if is_mock:
            node_prov = "mock_simulated"
        elif matched_reg is not None:
            node_prov = "combined_analysis"
        else:
            node_prov = "gemini_observation"

        nodes.append(
            IRComponentNode(
                node_id=f"ir_{len(nodes):02d}",
                parent_id="ir_root",
                role=comp.component_type,
                semantic_tag=_semantic_tag_for(comp.component_type),
                label=comp.label,
                depth_layer=comp.depth_layer,
                matched_region_id=matched_reg.region_id if matched_reg is not None else None,
                bbox=matched_reg.bbox if matched_reg is not None else None,
                token_refs=available_token_names,
                evidence_ids=node_evidence,
                assumption_ids=node_assumptions,
                confidence_band=comp.confidence.band,
                is_uncertain=comp.confidence.is_uncertain,
                provenance=node_prov,
            )
        )

    # Anchor unmapped deterministic layout regions conservatively as generic layout sections.
    for region in analysis.layout_regions:
        if len(nodes) >= max_nodes:
            break
        if region.region_id in used_region_ids:
            continue
        nodes.append(
            IRComponentNode(
                node_id=f"ir_{len(nodes):02d}",
                parent_id="ir_root",
                role="layout_section",
                semantic_tag="section",
                label=f"Measured Region {region.region_id} ({region.bbox.width}x{region.bbox.height}px)",
                depth_layer=min(10, region.depth_hint + 1),
                matched_region_id=region.region_id,
                bbox=region.bbox,
                token_refs=available_token_names,
                evidence_ids=[f"region:{region.region_id}"],
                assumption_ids=["asm_spacing"],
                confidence_band="medium",
                is_uncertain=True,
                provenance="mock_simulated" if is_mock else "computer_vision",
            )
        )

    # Recommendation acceptance strictly filters against server-generated recommendations only.
    server_rec_by_title = {rec.title.strip().lower(): rec for rec in analysis.recommendations}
    accepted_recs: list[IRAcceptedRecommendation] = []
    rejected_selectors: list[str] = []
    for raw_title in options.accepted_recommendation_titles[:12]:
        normalized = raw_title.strip().lower()
        if not normalized:
            continue
        matched_rec = server_rec_by_title.get(normalized)
        if matched_rec is None:
            rejected_selectors.append(raw_title.strip()[:120])
            continue
        reg_id = (
            matched_rec.relevant_region_id
            if matched_rec.relevant_region_id in region_map
            else None
        )
        accepted_recs.append(
            IRAcceptedRecommendation(
                title=matched_rec.title,
                category=matched_rec.category,
                suggested_improvement=matched_rec.suggested_improvement,
                relevant_region_id=reg_id,
                evidence_ids=[
                    f"{ref.source_type}:{ref.reference_id}"
                    for ref in matched_rec.evidence_references
                    if ref.verified
                ][:8],
                provenance="mock_simulated" if is_mock else matched_rec.provenance,  # type: ignore[arg-type]
            )
        )

    approved_pairs = [p for p in analysis.contrast_pairs if p.ratio >= min_ratio][:20]
    safe_palette = list(analysis.auto_fixed_palette[:12])

    constraints = IRAccessibilityConstraints(
        target_level=options.accessibility_target,
        min_normal_contrast_ratio=min_ratio,
        approved_contrast_pairs=approved_pairs,
        safe_palette_candidates=safe_palette,
        required_landmarks=["header", "main"],
        require_focus_visible=True,
        accessibility_score_measured=analysis.accessibility_score,
    )

    # Deduplicate evidence pool safely within max_ir_evidence_references.
    dedup_evidence: list[EvidenceReference] = []
    seen_ev: set[tuple[str, str]] = set()
    for ev in evidence_pool:
        key = (ev.source_type, ev.reference_id)
        if key not in seen_ev:
            seen_ev.add(key)
            dedup_evidence.append(ev)
        if len(dedup_evidence) >= settings.max_ir_evidence_references:
            break

    bounded_assumptions = assumptions[: settings.max_ir_assumptions]
    bounded_uncertain = list(dict.fromkeys(uncertain_notes))[:32]

    ir = DesignSpecIR(
        image_format=analysis.analysis_metadata.image_format,
        canvas_width=analysis.analysis_metadata.processed_width,
        canvas_height=analysis.analysis_metadata.processed_height,
        color_tokens=color_tokens,
        typography_assumptions=[
            "System sans-serif font stack (font-sans)",
            "Semantic heading hierarchy (h1 -> h2 -> p)",
        ],
        spacing_scale=["4px", "8px", "16px", "24px", "32px"],
        responsive_assumptions=[
            f"Responsive layout targeted for: {', '.join(options.responsive_breakpoints)}",
            "Mobile-first single column stacking collapsing grid regions cleanly below md breakpoint",
        ],
        layout_regions=list(analysis.layout_regions[: settings.max_ir_nodes]),
        component_nodes=nodes,
        accessibility_constraints=constraints,
        accepted_recommendations=accepted_recs,
        evidence_references=dedup_evidence,
        assumptions=bounded_assumptions,
        uncertain_findings=bounded_uncertain,
        rejected_user_selectors=rejected_selectors,
        custom_instructions_applied=cleaned_instructions,
        provenance=base_prov,
    )

    serialized_bytes = len(ir.model_dump_json().encode("utf-8"))
    if serialized_bytes > settings.max_ir_json_bytes:
        raise IRLimitError(
            f"Serialized DesignSpecIR ({serialized_bytes} bytes) exceeds limit of "
            f"{settings.max_ir_json_bytes} bytes."
        )
    return ir
