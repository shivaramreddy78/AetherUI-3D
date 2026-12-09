"""Tests for the mathematical WCAG 2.1 luminance and contrast engine."""

from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image

from backend.engines.color_extractor import extract_dominant_colors
from backend.engines.image_processor import process_image_bytes
from backend.engines.wcag_engine import (
    InvalidColorError,
    TextSize,
    analyze_palette_contrast,
    calculate_contrast_ratio,
    calculate_relative_luminance,
    evaluate_contrast,
    linearize_srgb_channel,
)
from backend.schemas import ColorNode


class TestWCAGReferenceCalculations:
    """Validate WCAG 2.1 luminance, linearization, and reference contrast ratios."""

    def test_black_against_white_is_21_to_1(self) -> None:
        result = evaluate_contrast("#000000", "#FFFFFF")
        assert result.ratio == pytest.approx(21.0, abs=1e-6)
        assert result.wcag_aa is True
        assert result.wcag_aaa is True

    def test_white_against_black_is_21_to_1(self) -> None:
        result = evaluate_contrast("#FFFFFF", "#000000")
        assert result.ratio == pytest.approx(21.0, abs=1e-6)
        assert result.wcag_aa is True
        assert result.wcag_aaa is True

    def test_identical_colors_have_contrast_1_to_1(self) -> None:
        result = evaluate_contrast("#38BDF8", "#38BDF8")
        assert result.ratio == pytest.approx(1.0, abs=1e-6)
        assert result.wcag_aa is False
        assert result.wcag_aaa is False

    def test_black_against_777777_approx_4_69(self) -> None:
        result = evaluate_contrast("#000000", "#777777")
        assert result.raw_ratio == pytest.approx(4.6895, abs=0.005)
        assert result.ratio == pytest.approx(4.69, abs=0.01)
        assert result.wcag_aa is True
        assert result.wcag_aaa is False

    def test_767676_against_white_approx_4_54(self) -> None:
        result = evaluate_contrast("#767676", "#FFFFFF")
        assert result.raw_ratio == pytest.approx(4.542, abs=0.005)
        assert result.ratio == pytest.approx(4.54, abs=0.01)
        assert result.wcag_aa is True
        assert result.wcag_aaa is False

    def test_srgb_linearization_threshold_0_04045(self) -> None:
        # 10 / 255 = 0.0392156... <= 0.04045 -> linear / 12.92
        assert linearize_srgb_channel(10) == pytest.approx((10 / 255.0) / 12.92, rel=1e-9)
        # 11 / 255 = 0.043137... > 0.04045 -> gamma curve
        expected_11 = (((11 / 255.0) + 0.055) / 1.055) ** 2.4
        assert linearize_srgb_channel(11) == pytest.approx(expected_11, rel=1e-9)

    def test_relative_luminance_primary_weights(self) -> None:
        assert calculate_relative_luminance("#FF0000") == pytest.approx(0.2126, abs=1e-6)
        assert calculate_relative_luminance("#00FF00") == pytest.approx(0.7152, abs=1e-6)
        assert calculate_relative_luminance("#0000FF") == pytest.approx(0.0722, abs=1e-6)


class TestWCAGThresholdsAndRounding:
    """Verify explicit text-size thresholds and absence of premature rounding."""

    def test_normal_vs_large_text_thresholds_applied_explicitly(self) -> None:
        # #777777 vs #FFFFFF has contrast ratio ~4.48:1 (passes large AA >=3.0, fails normal AA >=4.5).
        normal_eval = evaluate_contrast("#777777", "#FFFFFF", text_size=TextSize.NORMAL)
        large_eval = evaluate_contrast("#777777", "#FFFFFF", text_size=TextSize.LARGE)

        assert 4.4 < normal_eval.raw_ratio < 4.5
        assert normal_eval.wcag_aa is False
        assert normal_eval.wcag_aaa is False

        assert large_eval.wcag_aa is True
        assert large_eval.wcag_aaa is False

        # #767676 vs #FFFFFF has contrast ratio ~4.54:1 (passes large AAA >=4.5, fails normal AAA >=7.0).
        normal_454 = evaluate_contrast("#767676", "#FFFFFF", text_size=TextSize.NORMAL)
        large_454 = evaluate_contrast("#767676", "#FFFFFF", text_size=TextSize.LARGE)
        assert normal_454.wcag_aa is True
        assert normal_454.wcag_aaa is False
        assert large_454.wcag_aa is True
        assert large_454.wcag_aaa is True

    def test_no_premature_rounding_before_pass_fail_decision(self) -> None:
        # (118, 119, 118) vs (255, 255, 255) has raw ratio ~4.4962, which rounds
        # to 4.50 at two decimal places but is strictly < 4.5 and must fail AA.
        raw = calculate_contrast_ratio((118, 119, 118), (255, 255, 255))
        evaluation = evaluate_contrast((118, 119, 118), (255, 255, 255), text_size=TextSize.NORMAL)

        assert 4.495 < raw < 4.5
        assert evaluation.ratio == 4.5
        assert evaluation.wcag_aa is False

    def test_threshold_boundaries_around_3_0_and_7_0(self) -> None:
        below_3 = next(
            (r, r, r)
            for r in range(140, 155)
            if 2.95 <= calculate_contrast_ratio((r, r, r), (255, 255, 255)) < 3.0
        )
        above_3 = next(
            (r, r, r)
            for r in range(140, 155)
            if 3.0 <= calculate_contrast_ratio((r, r, r), (255, 255, 255)) < 3.05
        )
        assert evaluate_contrast(below_3, (255, 255, 255), text_size=TextSize.LARGE).wcag_aa is False
        assert evaluate_contrast(above_3, (255, 255, 255), text_size=TextSize.LARGE).wcag_aa is True

        below_7 = next(
            (r, r, r)
            for r in range(75, 105)
            if 6.8 <= calculate_contrast_ratio((r, r, r), (255, 255, 255)) < 7.0
        )
        above_7 = next(
            (r, r, r)
            for r in range(75, 105)
            if 7.0 <= calculate_contrast_ratio((r, r, r), (255, 255, 255)) < 7.2
        )
        assert evaluate_contrast(below_7, (255, 255, 255), text_size=TextSize.NORMAL).wcag_aaa is False
        assert evaluate_contrast(above_7, (255, 255, 255), text_size=TextSize.NORMAL).wcag_aaa is True

    def test_srgb_linearization_all_256_values(self) -> None:
        for ch in range(256):
            s = ch / 255.0
            expected = s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4
            assert linearize_srgb_channel(ch) == pytest.approx(expected, abs=1e-12)

    def test_supports_lowercase_and_uppercase_hex(self) -> None:
        lower = evaluate_contrast(" #000000 ", "#ffffff")
        upper = evaluate_contrast("#000000", "#FFFFFF")
        assert lower == upper
        assert lower.fg == "#000000"
        assert lower.bg == "#FFFFFF"


class TestWCAGValidationAndPaletteAnalysis:
    """Verify invalid color rejection and pairwise palette candidate evaluation."""

    @pytest.mark.parametrize(
        "bad_color",
        [
            "",
            "#12345",
            "#1234567",
            "#GGGGGG",
            "000000",
            "#FFF",
            (256, 0, 0),
            (-1, 0, 0),
            (0, 0),
            (1.5, 0, 0),
            (True, 0, 0),
        ],
    )
    def test_rejects_malformed_colors(self, bad_color: object) -> None:
        with pytest.raises(InvalidColorError):
            calculate_relative_luminance(bad_color)  # type: ignore[arg-type]

    def test_rejects_invalid_text_size(self) -> None:
        with pytest.raises(ValueError, match="text_size"):
            evaluate_contrast("#000000", "#FFFFFF", text_size="huge")

    def test_pairwise_comparison_count_for_six_colors_is_15(self) -> None:
        palette = ["#0F172A", "#38BDF8", "#8B5CF6", "#F8FAFC", "#10B981", "#F43F5E"]
        analysis = analyze_palette_contrast(palette)

        assert analysis.scope == "palette_candidates"
        assert "cannot establish" in analysis.disclaimer.lower()
        assert analysis.text_size == TextSize.NORMAL
        assert len(analysis.contrast_pairs) == 15
        assert len(analysis.evaluations) == 15
        unique_unordered = {frozenset((pair.fg, pair.bg)) for pair in analysis.contrast_pairs}
        assert len(unique_unordered) == 15

    def test_accepts_numpy_uint8_arrays_and_scalars(self) -> None:
        np_black = np.array([0, 0, 0], dtype=np.uint8)
        np_white = np.array([255, 255, 255], dtype=np.int32)
        scalar_tuple = (np.uint8(255), np.uint8(0), np.uint8(0))

        assert calculate_relative_luminance(np_black) == 0.0
        assert calculate_relative_luminance(scalar_tuple) == pytest.approx(0.2126, abs=1e-6)
        evaluation = evaluate_contrast(np_black, np_white)
        assert evaluation.ratio == 21.0
        assert evaluation.wcag_aaa is True

    @pytest.mark.parametrize(
        "bad_np",
        [
            np.array([True, False, False], dtype=np.bool_),
            np.array([0.0, 0.0, 0.0], dtype=np.float32),
            np.array([[0, 0, 0]], dtype=np.uint8),
            np.array([0, 0], dtype=np.uint8),
            np.array([-1, 0, 0], dtype=np.int16),
            np.array([256, 0, 0], dtype=np.uint16),
            (np.bool_(True), np.uint8(0), np.uint8(0)),
        ],
    )
    def test_rejects_invalid_numpy_rgb_inputs(self, bad_np: object) -> None:
        with pytest.raises(InvalidColorError):
            calculate_relative_luminance(bad_np)  # type: ignore[arg-type]

    def test_palette_analysis_empty_single_duplicate_and_large_text(self) -> None:
        empty_res = analyze_palette_contrast([])
        assert empty_res.contrast_pairs == []

        single_res = analyze_palette_contrast(["#000000"])
        assert single_res.contrast_pairs == []

        dedup_res = analyze_palette_contrast(["#000000", "#000000", "#ffffff"])
        assert len(dedup_res.contrast_pairs) == 1
        assert dedup_res.contrast_pairs[0].ratio == 21.0

        nodes = [
            ColorNode(hex="#777777", rgb=(119, 119, 119), luminance=0.184475, coverage_pct=50.0),
            ColorNode(hex="#FFFFFF", rgb=(255, 255, 255), luminance=1.0, coverage_pct=50.0),
        ]
        large_res = analyze_palette_contrast(nodes, text_size="large")
        assert large_res.text_size == TextSize.LARGE
        assert large_res.contrast_pairs[0].wcag_aa is True
        assert large_res.contrast_pairs[0].wcag_aaa is False

    @pytest.mark.parametrize("bad_colors", [None, "#000000", b"#000000", 123])
    def test_analyze_palette_contrast_rejects_invalid_collection(self, bad_colors: object) -> None:
        with pytest.raises(InvalidColorError):
            analyze_palette_contrast(bad_colors)  # type: ignore[arg-type]


class TestEnginePipelineIntegration:
    """Verify end-to-end integration across image_processor, color_extractor, and wcag_engine."""

    def test_end_to_end_pipeline_on_six_color_png(self) -> None:
        width, height = 180, 60
        img = Image.new("RGB", (width, height))
        colors = [
            (15, 23, 42),
            (56, 189, 248),
            (139, 92, 246),
            (248, 250, 252),
            (16, 185, 129),
            (244, 63, 94),
        ]
        stripe_width = width // len(colors)
        for idx, color in enumerate(colors):
            for x in range(idx * stripe_width, (idx + 1) * stripe_width):
                for y in range(height):
                    img.putpixel((x, y), color)

        buf = io.BytesIO()
        img.save(buf, format="PNG")

        processed = process_image_bytes(buf.getvalue())
        extraction = extract_dominant_colors(processed.rgb_array)
        contrast = analyze_palette_contrast(extraction.colors)

        assert len(extraction.colors) == 6
        assert len(contrast.contrast_pairs) == 15
        assert all(1.0 <= pair.ratio <= 21.0 for pair in contrast.contrast_pairs)
