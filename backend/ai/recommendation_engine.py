"""Evidence-based design recommendation engine backed by deterministic CV telemetry."""

from __future__ import annotations

from collections.abc import Sequence

from backend.ai.reconciliation import deduplicate_recommendations
from backend.engines.accessibility_scorer import AccessibilityScoreResult
from backend.engines.layout_analyzer import LayoutAnalysisResult
from backend.engines.wcag_engine import PaletteContrastAnalysis
from backend.schemas.analysis import ColorNode
from backend.schemas.base import IntelligenceProvenance
from backend.schemas.recommendations import DesignRecommendation, EvidenceReference


def build_deterministic_recommendations(
    *,
    colors: Sequence[ColorNode],
    contrast: PaletteContrastAnalysis,
    score_result: AccessibilityScoreResult,
    layout: LayoutAnalysisResult | None,
    provenance: IntelligenceProvenance = "computer_vision",
) -> list[DesignRecommendation]:
    """Generate deterministic, evidence-backed baseline recommendations from CV metrics."""
    recs: list[DesignRecommendation] = []
    primary_hex = colors[0].hex if colors else "#0F172A"

    if score_result.pair_count > 0 and score_result.aa_passing_pairs < score_result.pair_count:
        failing = [p for p in contrast.contrast_pairs if not p.wcag_aa]
        sample_pair = failing[0] if failing else contrast.contrast_pairs[0]
        recs.append(
            DesignRecommendation(
                title="Restrict low-contrast palette combinations to decorative roles",
                category="accessibility",
                problem=(
                    f"{len(failing)} of {score_result.pair_count} measured palette pairs "
                    f"fall below normal-text WCAG AA (4.5:1), such as {sample_pair.fg} / {sample_pair.bg} ({sample_pair.ratio}:1)."
                ),
                explanation=(
                    "Palette-only analysis cannot prove which colors are paired as text and background, "
                    "but pairing low-contrast colors for readable copy causes WCAG AA failures."
                ),
                suggested_improvement=(
                    f"Use high-contrast pairings anchored to {primary_hex} from auto_fixed_palette "
                    f"({', '.join(score_result.auto_fixed_palette[:3])}) for body copy and controls."
                ),
                priority="high" if score_result.score < 60 else "medium",
                confidence=0.9,
                supporting_evidence=[
                    f"Measured accessibility_score={score_result.score}/100",
                    f"Measured contrast {sample_pair.fg} vs {sample_pair.bg} = {sample_pair.ratio}:1",
                ],
                evidence_references=[
                    EvidenceReference(
                        source_type="contrast_pair",
                        reference_id=f"{sample_pair.fg}/{sample_pair.bg}",
                        detail=f"Ratio {sample_pair.ratio}:1 (wcag_aa={sample_pair.wcag_aa})",
                        verified=True,
                    )
                ],
                is_subjective_preference=False,
                provenance=provenance,
            )
        )

    if len(colors) >= 4:
        top_cov = colors[0].coverage_pct
        recs.append(
            DesignRecommendation(
                title="Preserve clear primary-to-accent color dominance",
                category="color_harmony",
                problem=(
                    f"Primary color {primary_hex} covers {top_cov:.1f}% across {len(colors)} extracted clusters."
                ),
                explanation=(
                    "Balanced surface dominance helps secondary accents stand out as focal actions "
                    "without competing visually."
                ),
                suggested_improvement=(
                    "Reserve lower-coverage accent clusters for interactive calls-to-action and status cues."
                ),
                priority="low",
                confidence=0.7,
                supporting_evidence=[
                    f"Extracted {len(colors)} ColorNodes led by {primary_hex} ({top_cov:.2f}%)",
                ],
                evidence_references=[
                    EvidenceReference(
                        source_type="color_node",
                        reference_id=primary_hex,
                        detail=f"Coverage {top_cov:.2f}%, luminance {colors[0].luminance}",
                        verified=True,
                    )
                ],
                is_subjective_preference=True,
                provenance=provenance,
            )
        )

    if layout is not None and layout.regions:
        largest = layout.regions[0]
        if len(layout.regions) >= 15 or layout.overall_edge_density > 0.12:
            recs.append(
                DesignRecommendation(
                    title="Review visual density and spacing between detected regions",
                    category="spacing_consistency",
                    problem=(
                        f"Detected {len(layout.regions)} geometric regions with overall edge density "
                        f"{layout.overall_edge_density:.3f}."
                    ),
                    explanation=(
                        "High contour density across many distinct bounding regions can indicate crowded "
                        "cards or insufficient whitespace separation."
                    ),
                    suggested_improvement=(
                        f"Evaluate padding and grouping around {largest.region_id} "
                        f"({largest.bbox.width}x{largest.bbox.height}px) to strengthen visual hierarchy."
                    ),
                    priority="medium",
                    confidence=0.65,
                    supporting_evidence=[
                        f"OpenCV detected {len(layout.regions)} geometric regions",
                        f"Overall Canny edge density = {layout.overall_edge_density:.4f}",
                    ],
                    evidence_references=[
                        EvidenceReference(
                            source_type="layout_region",
                            reference_id=largest.region_id,
                            detail=f"Largest region {largest.area_pct:.1f}% area, depth_hint={largest.depth_hint}",
                            verified=True,
                        )
                    ],
                    relevant_region_id=largest.region_id,
                    is_subjective_preference=True,
                    provenance=provenance,
                )
            )

    return deduplicate_recommendations(recs)
