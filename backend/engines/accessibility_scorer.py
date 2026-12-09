"""Deterministic WCAG palette scoring and accessible color adjustment engine."""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass

from backend.engines.wcag_engine import (
    PaletteContrastAnalysis,
    TextSize,
    calculate_contrast_ratio,
    rgb_to_hex,
)
from backend.schemas.analysis import ColorNode

_SCORING_METHODOLOGY = (
    "Weighted deterministic score (0-100): 40% peak palette contrast capacity "
    "relative to AAA target, 40% AA pair pass ratio, and 20% AAA pair pass ratio."
)

_SCORING_LIMITATIONS = (
    "Scores reflect pairwise contrast combinability across dominant palette colors. "
    "Low pairwise scores do not prove confirmed UI accessibility violations because "
    "palette-only analysis cannot establish actual foreground/background text roles."
)


@dataclass(frozen=True, slots=True)
class AccessibilityScoreResult:
    """Deterministic accessibility score and WCAG-adjusted palette suggestions."""

    score: int
    auto_fixed_palette: list[str]
    pair_count: int
    aa_passing_pairs: int
    aaa_passing_pairs: int
    max_contrast_ratio: float
    methodology: str = _SCORING_METHODOLOGY
    limitations: str = _SCORING_LIMITATIONS
    processing_time_ms: float = 0.0


def _adjust_color_for_contrast(
    color_rgb: tuple[int, int, int],
    anchor_rgb: tuple[int, int, int],
    pole_rgb: tuple[int, int, int],
    target_ratio: float,
) -> tuple[int, int, int]:
    """Blend color_rgb toward pole_rgb via binary search until contrast >= target_ratio."""
    if calculate_contrast_ratio(color_rgb, anchor_rgb) >= target_ratio:
        return color_rgb

    low = 0.0
    high = 1.0
    best = pole_rgb

    for _ in range(24):
        mid = (low + high) * 0.5
        candidate = (
            int(round(color_rgb[0] + (pole_rgb[0] - color_rgb[0]) * mid)),
            int(round(color_rgb[1] + (pole_rgb[1] - color_rgb[1]) * mid)),
            int(round(color_rgb[2] + (pole_rgb[2] - color_rgb[2]) * mid)),
        )
        if calculate_contrast_ratio(candidate, anchor_rgb) >= target_ratio:
            best = candidate
            high = mid
        else:
            low = mid

    return best


def score_palette_accessibility(
    colors: Sequence[ColorNode],
    contrast_analysis: PaletteContrastAnalysis,
    *,
    target_ratio: float | None = None,
) -> AccessibilityScoreResult:
    """Compute a deterministic accessibility score and contrast-safe palette from Phase 2 outputs."""
    if target_ratio is not None and (isinstance(target_ratio, bool) or target_ratio < 1.0 or target_ratio > 21.0):
        raise ValueError("target_ratio must be between 1.0 and 21.0.")

    started_at = time.perf_counter()

    if not colors:
        return AccessibilityScoreResult(
            score=0,
            auto_fixed_palette=[],
            pair_count=0,
            aa_passing_pairs=0,
            aaa_passing_pairs=0,
            max_contrast_ratio=1.0,
            processing_time_ms=round((time.perf_counter() - started_at) * 1000.0, 3),
        )

    is_large = contrast_analysis.text_size == TextSize.LARGE
    aa_target = target_ratio if target_ratio is not None else (3.0 if is_large else 4.5)
    aaa_target = 4.5 if is_large else 7.0

    anchor = colors[0]
    # Luminance ~0.179 is the mathematical midpoint where contrast vs white equals contrast vs black.
    pole_rgb = (255, 255, 255) if anchor.luminance < 0.179 else (0, 0, 0)

    evaluations = contrast_analysis.evaluations
    pair_count = len(evaluations)

    if pair_count == 0:
        pole_hex = rgb_to_hex(pole_rgb)
        fixed = [anchor.hex] if anchor.hex == pole_hex else [anchor.hex, pole_hex]
        return AccessibilityScoreResult(
            score=0,
            auto_fixed_palette=fixed,
            pair_count=0,
            aa_passing_pairs=0,
            aaa_passing_pairs=0,
            max_contrast_ratio=1.0,
            processing_time_ms=round((time.perf_counter() - started_at) * 1000.0, 3),
        )

    aa_passing = sum(1 for ev in evaluations if ev.wcag_aa)
    aaa_passing = sum(1 for ev in evaluations if ev.wcag_aaa)
    max_ratio = max(ev.raw_ratio for ev in evaluations)

    raw_score = (
        40.0 * min(1.0, max_ratio / aaa_target)
        + 40.0 * (aa_passing / pair_count)
        + 20.0 * (aaa_passing / pair_count)
    )
    score = int(round(min(100.0, max(0.0, raw_score))))

    fixed_palette: list[str] = [anchor.hex]
    seen_hexes: set[str] = {anchor.hex}
    for node in colors[1:]:
        adjusted_rgb = _adjust_color_for_contrast(node.rgb, anchor.rgb, pole_rgb, aa_target)
        adjusted_hex = rgb_to_hex(adjusted_rgb)
        if adjusted_hex not in seen_hexes:
            seen_hexes.add(adjusted_hex)
            fixed_palette.append(adjusted_hex)

    elapsed_ms = round((time.perf_counter() - started_at) * 1000.0, 3)

    return AccessibilityScoreResult(
        score=score,
        auto_fixed_palette=fixed_palette,
        pair_count=pair_count,
        aa_passing_pairs=aa_passing,
        aaa_passing_pairs=aaa_passing,
        max_contrast_ratio=round(max_ratio, 2),
        processing_time_ms=elapsed_ms,
    )
