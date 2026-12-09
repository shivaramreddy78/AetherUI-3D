"""Tests for the deterministic MiniBatchKMeans dominant color extractor."""

from __future__ import annotations

import numpy as np
import pytest

from backend.engines.color_extractor import ColorExtractionError, extract_dominant_colors
from backend.engines.wcag_engine import calculate_relative_luminance


def _make_striped_image(colors_with_widths: list[tuple[tuple[int, int, int], int]], height: int = 100) -> np.ndarray:
    blocks = [
        np.full((height, width, 3), color, dtype=np.uint8)
        for color, width in colors_with_widths
    ]
    return np.concatenate(blocks, axis=1)


class TestDominantColorExtraction:
    """Verify MiniBatchKMeans extraction, coverage math, determinism, and edge cases."""

    def test_extracts_six_distinct_colors_sorted_by_coverage(self) -> None:
        palette_spec = [
            ((15, 23, 42), 35),
            ((56, 189, 248), 25),
            ((139, 92, 246), 18),
            ((248, 250, 252), 12),
            ((16, 185, 129), 6),
            ((244, 63, 94), 4),
        ]
        img = _make_striped_image(palette_spec, height=100)

        result = extract_dominant_colors(img)

        assert len(result.colors) == 6
        assert [c.rgb for c in result.colors] == [rgb for rgb, _ in palette_spec]
        assert [c.hex for c in result.colors] == [
            "#0F172A",
            "#38BDF8",
            "#8B5CF6",
            "#F8FAFC",
            "#10B981",
            "#F43F5E",
        ]
        assert [c.coverage_pct for c in result.colors] == [35.0, 25.0, 18.0, 12.0, 6.0, 4.0]
        assert sum(c.coverage_pct for c in result.colors) == pytest.approx(100.0, abs=0.1)

    def test_single_color_image_returns_one_node(self) -> None:
        img = np.full((60, 80, 3), (0, 255, 0), dtype=np.uint8)

        result = extract_dominant_colors(img)

        assert len(result.colors) == 1
        node = result.colors[0]
        assert node.hex == "#00FF00"
        assert node.rgb == (0, 255, 0)
        assert node.coverage_pct == 100.0
        # Pure green relative luminance is 0.7152, NOT RGB average (0.3333).
        assert node.luminance == pytest.approx(0.7152, abs=1e-4)

    def test_fewer_than_six_unique_colors_returns_only_distinct_colors(self) -> None:
        img = _make_striped_image(
            [
                ((10, 20, 30), 60),
                ((200, 150, 100), 30),
                ((255, 255, 255), 10),
            ],
            height=50,
        )

        result = extract_dominant_colors(img)

        assert len(result.colors) == 3
        assert len({c.hex for c in result.colors}) == 3
        assert sum(c.coverage_pct for c in result.colors) == pytest.approx(100.0, abs=0.1)

    def test_black_and_white_image(self) -> None:
        img = _make_striped_image(
            [
                ((0, 0, 0), 75),
                ((255, 255, 255), 25),
            ],
            height=40,
        )

        result = extract_dominant_colors(img)

        assert len(result.colors) == 2
        assert result.colors[0].hex == "#000000"
        assert result.colors[0].luminance == 0.0
        assert result.colors[0].coverage_pct == 75.0
        assert result.colors[1].hex == "#FFFFFF"
        assert result.colors[1].luminance == 1.0
        assert result.colors[1].coverage_pct == 25.0

    def test_gradient_image_produces_six_unique_colors_summing_to_100(self) -> None:
        ramp = np.linspace(0, 255, 256, dtype=np.uint8)
        gradient = np.zeros((120, 256, 3), dtype=np.uint8)
        gradient[:, :, 0] = ramp[None, :]
        gradient[:, :, 1] = ramp[None, :] // 2
        gradient[:, :, 2] = 255 - ramp[None, :]

        result = extract_dominant_colors(gradient)

        assert len(result.colors) == 6
        assert len({c.hex for c in result.colors}) == 6
        coverages = [c.coverage_pct for c in result.colors]
        assert coverages == sorted(coverages, reverse=True)
        assert sum(coverages) == pytest.approx(100.0, abs=0.15)
        for node in result.colors:
            r, g, b = node.rgb
            assert node.hex == f"#{r:02X}{g:02X}{b:02X}"
            assert node.luminance == pytest.approx(calculate_relative_luminance(node.rgb), abs=1e-5)

    def test_deterministic_results_across_repeated_runs(self) -> None:
        rng = np.random.default_rng(123)
        noisy = rng.integers(0, 256, size=(240, 320, 3), dtype=np.uint8)

        first = extract_dominant_colors(noisy, max_samples=15_000)
        second = extract_dominant_colors(noisy, max_samples=15_000)

        assert first.colors == second.colors
        assert first.sampled_pixel_count == 15_000
        assert second.sampled_pixel_count == 15_000

    def test_very_small_one_by_one_image(self) -> None:
        tiny = np.array([[[12, 34, 56]]], dtype=np.uint8)
        result = extract_dominant_colors(tiny)

        assert len(result.colors) == 1
        assert result.colors[0].rgb == (12, 34, 56)
        assert result.colors[0].hex == "#0C2238"
        assert result.colors[0].coverage_pct == 100.0

    @pytest.mark.parametrize(
        "bad_input",
        [
            np.empty((0, 10, 3), dtype=np.uint8),
            np.empty((10, 0, 3), dtype=np.uint8),
            np.zeros((10, 10), dtype=np.uint8),
            np.zeros((10, 10, 4), dtype=np.uint8),
            np.zeros((10, 10, 3), dtype=np.float32),
        ],
    )
    def test_rejects_empty_or_invalid_arrays(self, bad_input: np.ndarray) -> None:
        with pytest.raises(ColorExtractionError):
            extract_dominant_colors(bad_input)

    def test_skewed_palette_with_seven_distinct_colors_returns_six_colors(self) -> None:
        # Clean 7-color skewed array: 99.94% dark background + 6 small accent stripes.
        skew = np.full((1000, 100, 3), (10, 10, 10), dtype=np.uint8)
        accents = [
            (250, 0, 0),
            (0, 250, 0),
            (0, 0, 250),
            (250, 250, 0),
            (0, 250, 250),
            (250, 0, 250),
        ]
        for idx, rgb in enumerate(accents):
            skew[990 + idx, :10, :] = rgb

        result = extract_dominant_colors(skew)

        assert len(result.colors) == 6
        assert len({c.hex for c in result.colors}) == 6
        assert all(c.coverage_pct > 0.0 for c in result.colors)
        assert sum(c.coverage_pct for c in result.colors) == pytest.approx(100.0, abs=0.1)
        assert result.colors[0].rgb == (10, 10, 10)
        # Ensure noisy near-background phantom centroids (e.g. #0F0E0D) do not replace accents.
        returned_hexes = {c.hex for c in result.colors}
        assert "#0000FA" in returned_hexes
        assert "#FA0000" in returned_hexes
        assert "#FA00FA" in returned_hexes
        assert "#FAFA00" in returned_hexes

    def test_skewed_palette_with_six_distinct_colors_recovers_all_six(self) -> None:
        skew6 = np.full((1000, 100, 3), (10, 10, 10), dtype=np.uint8)
        accents = [
            (250, 0, 0),
            (0, 250, 0),
            (0, 0, 250),
            (250, 250, 0),
            (0, 250, 250),
        ]
        for idx, rgb in enumerate(accents):
            skew6[990 + idx, :10, :] = rgb

        result = extract_dominant_colors(skew6)

        assert {c.rgb for c in result.colors} == {(10, 10, 10), *accents}

    def test_sampling_without_replacement_produces_unique_and_deterministic_samples(self) -> None:
        # 200 distinct colors; max_samples=150 must return exact 150 sampled pixels.
        arr = np.zeros((10, 20, 3), dtype=np.uint8)
        for i in range(200):
            arr[i // 20, i % 20] = (i, (i * 3) % 256, (i * 7) % 256)

        first = extract_dominant_colors(arr, max_samples=150)
        second = extract_dominant_colors(arr, max_samples=150)

        assert first.sampled_pixel_count == 150
        assert first.unique_sampled_colors == 150
        assert first.colors == second.colors

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"n_colors": True},
            {"n_colors": 0},
            {"max_samples": True},
            {"max_samples": -5},
            {"batch_size": True},
            {"max_iter": True},
            {"n_init": True},
        ],
    )
    def test_rejects_boolean_and_non_positive_config_arguments(self, kwargs: dict[str, object]) -> None:
        arr = np.zeros((10, 10, 3), dtype=np.uint8)
        with pytest.raises(ValueError, match="positive integer"):
            extract_dominant_colors(arr, **kwargs)  # type: ignore[arg-type]
