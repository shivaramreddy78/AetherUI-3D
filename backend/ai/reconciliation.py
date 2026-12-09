"""Evidence reconciliation ensuring AI outputs never contradict or fabricate CV metrics."""

from __future__ import annotations

from collections.abc import Sequence

from backend.schemas.analysis import ColorNode, ContrastPair, LayoutRegion
from backend.schemas.base import IntelligenceProvenance
from backend.schemas.recommendations import DesignRecommendation, EvidenceReference
from backend.schemas.visual_intelligence import (
    ComponentObservation,
    ConfidenceMetadata,
    GeminiVisualIntelligencePayload,
    LayoutInterpretation,
    VisualObservation,
)

_BAND_SCORES: dict[str, float] = {
    "high": 0.85,
    "medium": 0.65,
    "low": 0.4,
}


def confidence_from_band(
    band: str,
    *,
    basis: str,
    is_uncertain: bool = False,
) -> ConfidenceMetadata:
    """Create a transparent ConfidenceMetadata object with explicit basis and bounds."""
    resolved_band = band if band in _BAND_SCORES else "low"
    if is_uncertain and resolved_band == "high":
        resolved_band = "medium"
    return ConfidenceMetadata(
        score=_BAND_SCORES[resolved_band],
        band=resolved_band,  # type: ignore[arg-type]
        basis=basis,
        is_uncertain=is_uncertain,
    )


def _normalize_hex(raw: str) -> str:
    return raw.strip().upper()


def _dedupe_strings(items: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        cleaned = item.strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            result.append(cleaned)
    return result


def deduplicate_recommendations(
    recommendations: Sequence[DesignRecommendation],
) -> list[DesignRecommendation]:
    """Remove duplicate recommendations while preserving distinct cross-category issues.

    Within the same category, duplicates by normalized title or problem (for the same region)
    are collapsed. Across different categories, recommendations are merged conservatively only
    when title, problem, suggested improvement, and region are all identical.
    """
    seen_category_keys: set[tuple[str, str, str | None]] = set()
    seen_exact_cross_category: set[tuple[str, str, str, str | None]] = set()
    unique: list[DesignRecommendation] = []
    for rec in recommendations:
        region_key = rec.relevant_region_id.strip().lower() if rec.relevant_region_id else None
        title_norm = rec.title.strip().lower()
        problem_norm = rec.problem.strip().lower()
        action_norm = rec.suggested_improvement.strip().lower()

        key = (rec.category, title_norm, region_key)
        problem_key = (rec.category, problem_norm, region_key)
        exact_cross_key = (title_norm, problem_norm, action_norm, region_key)
        if (
            key in seen_category_keys
            or problem_key in seen_category_keys
            or exact_cross_key in seen_exact_cross_category
        ):
            continue
        seen_category_keys.add(key)
        seen_category_keys.add(problem_key)
        seen_exact_cross_category.add(exact_cross_key)
        unique.append(rec)
    return unique


def reconcile_visual_intelligence(
    *,
    payload: GeminiVisualIntelligencePayload,
    dominant_colors: Sequence[ColorNode],
    contrast_pairs: Sequence[ContrastPair],
    accessibility_score: int,
    layout_regions: Sequence[LayoutRegion],
    provenance: IntelligenceProvenance,
) -> tuple[
    LayoutInterpretation,
    list[ComponentObservation],
    list[VisualObservation],
    list[DesignRecommendation],
    list[str],
]:
    """Cross-check AI payload against deterministic Phase 2/3 measurements."""
    color_map: dict[str, ColorNode] = {node.hex.upper(): node for node in dominant_colors}
    region_map: dict[str, LayoutRegion] = {region.region_id: region for region in layout_regions}
    uncertain_notes: list[str] = list(payload.uncertain_inferences)

    layout_interpretation = LayoutInterpretation(
        composition_summary=payload.composition_summary,
        visual_hierarchy=payload.visual_hierarchy,
        layout_organization=payload.layout_organization,
        major_regions_summary=_dedupe_strings(payload.major_regions_summary),
        typography_characteristics=payload.typography_characteristics,
        color_relationships=payload.color_relationships,
        spacing_and_alignment=payload.spacing_and_alignment,
        visual_density=payload.visual_density,
        design_consistency=payload.design_consistency,
        usability_considerations=_dedupe_strings(payload.usability_considerations),
        responsive_considerations=_dedupe_strings(payload.responsive_considerations),
        uncertain_interpretations=_dedupe_strings(payload.uncertain_inferences),
        provenance=provenance,
    )

    # Reconcile component observations against OpenCV regions.
    components: list[ComponentObservation] = []
    for comp in payload.component_observations:
        matched_region = region_map.get(comp.matched_region_id) if comp.matched_region_id else None
        uncertainty = comp.uncertainty_note
        band = comp.confidence_band
        comp_provenance: IntelligenceProvenance = provenance

        if comp.matched_region_id and matched_region is None:
            band = "low"
            uncertainty = (
                f"Cited geometric region '{comp.matched_region_id}' was not present in OpenCV output."
            )
            uncertain_notes.append(uncertainty)
        elif matched_region is not None:
            comp_provenance = "combined_analysis" if provenance == "gemini_observation" else provenance

        is_uncertain = bool(uncertainty) or band == "low"
        basis = (
            "Multimodal component recognition anchored to OpenCV geometric bounding box."
            if matched_region is not None
            else "Visual pattern inference from screenshot without deterministic bounding-box match."
        )
        components.append(
            ComponentObservation(
                component_type=comp.component_type,
                label=comp.label,
                depth_layer=comp.depth_layer,
                bbox=matched_region.bbox if matched_region is not None else None,
                matched_region_id=matched_region.region_id if matched_region is not None else None,
                visual_role_notes=comp.visual_role_notes,
                provenance=comp_provenance,
                confidence=confidence_from_band(band, basis=basis, is_uncertain=is_uncertain),
                uncertainty_note=uncertainty,
            )
        )

    # Start visual observations with deterministic measured summary nodes, then add reconciled AI notes.
    observations: list[VisualObservation] = []
    if dominant_colors:
        lead = dominant_colors[0]
        observations.append(
            VisualObservation(
                category="color",
                observation=(
                    f"Measured dominant palette contains {len(dominant_colors)} color clusters, "
                    f"led by {lead.hex} ({lead.coverage_pct:.2f}% sampled area)."
                ),
                observation_type="measured",
                provenance="computer_vision",
                confidence=ConfidenceMetadata(
                    score=1.0,
                    band="high",
                    basis="Directly measured via deterministic MiniBatchKMeans pixel clustering.",
                    is_uncertain=False,
                ),
                evidence_references=[
                    EvidenceReference(
                        source_type="color_node",
                        reference_id=lead.hex,
                        detail=f"Luminance {lead.luminance}, coverage {lead.coverage_pct}%",
                        verified=True,
                    )
                ],
            )
        )

    if contrast_pairs:
        aa_count = sum(1 for p in contrast_pairs if p.wcag_aa)
        observations.append(
            VisualObservation(
                category="accessibility",
                observation=(
                    f"Measured {aa_count}/{len(contrast_pairs)} palette contrast pairs meet "
                    f"normal-text WCAG AA (>= 4.5:1); palette score is {accessibility_score}/100."
                ),
                observation_type="measured",
                provenance="computer_vision",
                confidence=ConfidenceMetadata(
                    score=1.0,
                    band="high",
                    basis="Mathematically computed via WCAG 2.1 luminance ratios; role pairing not assumed.",
                    is_uncertain=False,
                ),
                evidence_references=[
                    EvidenceReference(
                        source_type="accessibility_score",
                        reference_id="palette_wcag_score",
                        detail=f"Score {accessibility_score}/100 across {len(contrast_pairs)} candidate pairs.",
                        verified=True,
                    )
                ],
                uncertainty_note="Palette-only ratios do not establish confirmed UI text violations.",
            )
        )

    seen_obs: set[tuple[str, str]] = {(o.category, o.observation.lower()) for o in observations}
    for obs in payload.visual_observations:
        key = (obs.category, obs.observation.lower())
        if key in seen_obs:
            continue
        seen_obs.add(key)

        refs: list[EvidenceReference] = []
        has_unverified = False
        for raw_hex in obs.cited_hex_colors:
            norm_hex = _normalize_hex(raw_hex)
            if norm_hex in color_map:
                node = color_map[norm_hex]
                refs.append(
                    EvidenceReference(
                        source_type="color_node",
                        reference_id=node.hex,
                        detail=f"Measured coverage {node.coverage_pct}%, luminance {node.luminance}",
                        verified=True,
                    )
                )
            else:
                has_unverified = True
                refs.append(
                    EvidenceReference(
                        source_type="color_node",
                        reference_id=norm_hex,
                        detail="Hex color cited by AI was not in measured dominant palette.",
                        verified=False,
                    )
                )

        for region_id in obs.cited_region_ids:
            if region_id in region_map:
                reg = region_map[region_id]
                refs.append(
                    EvidenceReference(
                        source_type="layout_region",
                        reference_id=reg.region_id,
                        detail=f"OpenCV bbox ({reg.bbox.x},{reg.bbox.y},{reg.bbox.width}x{reg.bbox.height})",
                        verified=True,
                    )
                )
            else:
                has_unverified = True
                refs.append(
                    EvidenceReference(
                        source_type="layout_region",
                        reference_id=region_id,
                        detail="Region ID cited by AI was not present in OpenCV geometry.",
                        verified=False,
                    )
                )

        has_verified_ref = any(r.verified for r in refs)
        uncertainty = obs.uncertainty_note
        band = obs.confidence_band
        if has_unverified:
            band = "low"
            msg = "Contains references not verified against deterministic CV measurements."
            uncertainty = f"{uncertainty} {msg}".strip() if uncertainty else msg
            uncertain_notes.append(f"{obs.category}: {msg}")
        elif not has_verified_ref:
            if band == "high":
                band = "medium"
            msg = "Observation cited no measured palette or layout references and remains unverified."
            if not uncertainty:
                uncertainty = msg
            uncertain_notes.append(f"{obs.category}: {msg}")

        obs_provenance: IntelligenceProvenance = (
            "combined_analysis"
            if provenance == "gemini_observation" and has_verified_ref
            else provenance
        )
        is_uncertain = (
            bool(uncertainty)
            or band == "low"
            or obs.observation_type == "inferred"
            or not has_verified_ref
        )
        basis = (
            "Visual observation cross-checked against measured CV telemetry."
            if has_verified_ref
            else "Visual inference from processed screenshot without direct CV measurement match."
        )

        observations.append(
            VisualObservation(
                category=obs.category,
                observation=obs.observation,
                observation_type=obs.observation_type,
                provenance=obs_provenance,
                confidence=confidence_from_band(band, basis=basis, is_uncertain=is_uncertain),
                evidence_references=refs,
                uncertainty_note=uncertainty,
            )
        )

    # Reconcile recommendations.
    reconciled_recs: list[DesignRecommendation] = []
    for rec in payload.recommendations:
        refs = []
        has_unverified = False
        for raw_hex in rec.cited_hex_colors:
            norm_hex = _normalize_hex(raw_hex)
            if norm_hex in color_map:
                refs.append(
                    EvidenceReference(
                        source_type="color_node",
                        reference_id=norm_hex,
                        detail=f"Verified measured palette color ({color_map[norm_hex].coverage_pct}% coverage)",
                        verified=True,
                    )
                )
            else:
                has_unverified = True
                refs.append(
                    EvidenceReference(
                        source_type="color_node",
                        reference_id=norm_hex,
                        detail="Cited color was not found in measured dominant palette.",
                        verified=False,
                    )
                )

        resolved_region = rec.relevant_region_id if rec.relevant_region_id in region_map else None
        if rec.relevant_region_id and resolved_region is None:
            has_unverified = True
            refs.append(
                EvidenceReference(
                    source_type="layout_region",
                    reference_id=rec.relevant_region_id.strip()[:128] or "unknown_region",
                    detail="Region ID cited by AI was not present in OpenCV geometry.",
                    verified=False,
                )
            )
            uncertain_notes.append(
                f"Recommendation '{rec.title}' cited unverified region '{rec.relevant_region_id}' "
                "and was marked uncertain with low confidence."
            )
        elif resolved_region is not None:
            refs.append(
                EvidenceReference(
                    source_type="layout_region",
                    reference_id=resolved_region,
                    detail="Verified OpenCV layout region",
                    verified=True,
                )
            )

        rec_band = "low" if has_unverified else rec.confidence_band
        rec_provenance: IntelligenceProvenance = (
            "combined_analysis"
            if provenance == "gemini_observation" and any(r.verified for r in refs)
            else provenance
        )
        reconciled_recs.append(
            DesignRecommendation(
                title=rec.title,
                category=rec.category,
                problem=rec.problem,
                explanation=rec.explanation,
                suggested_improvement=rec.suggested_improvement,
                priority=rec.priority,
                confidence=_BAND_SCORES[rec_band],
                supporting_evidence=rec.supporting_evidence,
                evidence_references=refs,
                relevant_region_id=resolved_region,
                is_subjective_preference=rec.is_subjective_preference,
                provenance=rec_provenance,
            )
        )

    return (
        layout_interpretation,
        components,
        observations,
        deduplicate_recommendations(reconciled_recs),
        _dedupe_strings(uncertain_notes),
    )
