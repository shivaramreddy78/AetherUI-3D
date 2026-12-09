"""Tests for Phase 3.1 deterministic accessibility scoring and OpenCV layout analysis."""

from __future__ import annotations

import numpy as np
import pytest

from backend.engines.accessibility_scorer import score_palette_accessibility
from backend.engines.color_extractor import extract_dominant_colors
from backend.engines.layout_analyzer import LayoutAnalysisError, analyze_layout_geometry
from backend.engines.wcag_engine import TextSize, analyze_palette_contrast, calculate_contrast_ratio


class TestAccessibilityScorer:
    """Verify deterministic palette scoring and WCAG auto-fix adjustments."""

    def test_high_contrast_palette_scores_higher_than_low_contrast_palette(self) -> None:
        high_colors = extract_dominant_colors(
            np.concatenate(
                [
                    np.full((50, 50, 3), (15, 23, 42), dtype=np.uint8),
                    np.full((50, 50, 3), (248, 250, 252), dtype=np.uint8),
                ],
                axis=1,
            )
        ).colors
        high_contrast = analyze_palette_contrast(high_colors)
        high_score = score_palette_accessibility(high_colors, high_contrast)

        low_colors = extract_dominant_colors(
            np.concatenate(
                [
                    np.full((50, 50, 3), (100, 100, 100), dtype=np.uint8),
                    np.full((50, 50, 3), (130, 130, 130), dtype=np.uint8),
                ],
                axis=1,
            )
        ).colors
        low_contrast = analyze_palette_contrast(low_colors)
        low_score = score_palette_accessibility(low_colors, low_contrast)

        assert high_score.score == 100
        assert low_score.score < 30
        assert "do not prove" in low_score.limitations.lower()

        # Auto-fixed palette lifts secondary colors to >= 4.5:1 against anchor.
        anchor_hex = low_score.auto_fixed_palette[0]
        for fixed_hex in low_score.auto_fixed_palette[1:]:
            assert calculate_contrast_ratio(fixed_hex, anchor_hex) >= 4.5

    def test_single_color_and_empty_palettes_are_deterministic(self) -> None:
        single = extract_dominant_colors(np.full((20, 20, 3), (15, 23, 42), dtype=np.uint8)).colors
        single_contrast = analyze_palette_contrast(single)
        single_score = score_palette_accessibility(single, single_contrast)

        assert single_score.score == 0
        assert single_score.auto_fixed_palette == ["#0F172A", "#FFFFFF"]

        empty_score = score_palette_accessibility([], analyze_palette_contrast([]))
        assert empty_score.score == 0
        assert empty_score.auto_fixed_palette == []

    def test_respects_large_text_threshold_when_fixing_palette(self) -> None:
        colors = extract_dominant_colors(
            np.concatenate(
                [
                    np.full((40, 40, 3), (255, 255, 255), dtype=np.uint8),
                    np.full((40, 40, 3), (170, 170, 170), dtype=np.uint8),
                ],
                axis=1,
            )
        ).colors
        large_contrast = analyze_palette_contrast(colors, text_size=TextSize.LARGE)
        res = score_palette_accessibility(colors, large_contrast)
        assert calculate_contrast_ratio(res.auto_fixed_palette[1], res.auto_fixed_palette[0]) >= 3.0


class TestLayoutAnalyzer:
    """Verify deterministic OpenCV bounding-box extraction and uncertainty labeling."""

    def test_detects_distinct_geometric_rectangles_with_depth_hints(self) -> None:
        canvas = np.full((300, 400, 3), (15, 23, 42), dtype=np.uint8)
        # Outer card rectangle.
        canvas[30:270, 40:360] = (30, 41, 59)
        # Nested inner button rectangle.
        canvas[180:230, 80:220] = (56, 189, 248)

        first = analyze_layout_geometry(canvas)
        second = analyze_layout_geometry(canvas)

        assert first.regions == second.regions
        assert first.image_width == 400
        assert first.image_height == 300
        assert len(first.regions) >= 2
        assert all(r.classification_certainty == "uncertain_geometry" for r in first.regions)
        assert any(r.depth_hint >= 1 for r in first.regions)
        assert "do not prove semantic" in first.limitations.lower()

    @pytest.mark.parametrize(
        "bad_array",
        [
            np.zeros((10, 10), dtype=np.uint8),
            np.zeros((10, 10, 4), dtype=np.uint8),
            np.zeros((10, 10, 3), dtype=np.float32),
            np.empty((0, 10, 3), dtype=np.uint8),
        ],
    )
    def test_rejects_invalid_rgb_arrays(self, bad_array: np.ndarray) -> None:
        with pytest.raises(LayoutAnalysisError):
            analyze_layout_geometry(bad_array)
