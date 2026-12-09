"""Mathematical WCAG 2.1 relative luminance and contrast evaluation engine."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from itertools import combinations

import numpy as np

from backend.schemas import ColorNode, ContrastPair

_HEX_PATTERN = re.compile(r"^#[0-9A-Fa-f]{6}$")


class InvalidColorError(ValueError):
    """Raised when a color value cannot be parsed or is outside valid sRGB bounds."""


class TextSize(str, Enum):
    """WCAG 2.1 text-size classification determining contrast thresholds."""

    NORMAL = "normal"
    LARGE = "large"


_WCAG_THRESHOLDS: dict[TextSize, tuple[float, float]] = {
    TextSize.NORMAL: (4.5, 7.0),
    TextSize.LARGE: (3.0, 4.5),
}

_PALETTE_CONTRAST_DISCLAIMER = (
    "Pairwise contrast candidates computed across extracted dominant palette colors. "
    "Palette-only analysis cannot establish whether any pair is used as foreground "
    "text and background in the source UI."
)


@dataclass(frozen=True, slots=True)
class ContrastEvaluation:
    """Detailed contrast calculation result preserving unrounded pass/fail accuracy."""

    fg: str
    bg: str
    raw_ratio: float
    ratio: float
    text_size: TextSize
    wcag_aa: bool
    wcag_aaa: bool

    def to_contrast_pair(self) -> ContrastPair:
        """Convert to the public API ContrastPair schema."""
        return ContrastPair(
            fg=self.fg,
            bg=self.bg,
            ratio=self.ratio,
            wcag_aa=self.wcag_aa,
            wcag_aaa=self.wcag_aaa,
        )


@dataclass(frozen=True, slots=True)
class PaletteContrastAnalysis:
    """Structured pairwise contrast candidates for an extracted color palette."""

    scope: str
    disclaimer: str
    text_size: TextSize
    evaluations: tuple[ContrastEvaluation, ...]
    contrast_pairs: list[ContrastPair]


def validate_rgb(rgb: Sequence[int] | np.ndarray) -> tuple[int, int, int]:
    """Validate an RGB sequence or 1D (3,) NumPy array into a 3-tuple of ints in 0..255."""
    if isinstance(rgb, np.ndarray):
        if rgb.ndim != 1 or rgb.shape != (3,):
            raise InvalidColorError("RGB NumPy array must have shape (3,).")
        if not np.issubdtype(rgb.dtype, np.integer) or np.issubdtype(rgb.dtype, np.bool_):
            raise InvalidColorError("RGB NumPy array must have an integer dtype.")
        channels = [int(rgb[0]), int(rgb[1]), int(rgb[2])]
        for channel in channels:
            if channel < 0 or channel > 255:
                raise InvalidColorError("Each RGB channel must be between 0 and 255.")
        return (channels[0], channels[1], channels[2])

    if isinstance(rgb, (str, bytes, bytearray)) or not isinstance(rgb, Sequence):
        raise InvalidColorError("RGB color must be a 3-element sequence or 1D NumPy array of integers.")
    if len(rgb) != 3:
        raise InvalidColorError("RGB color must contain exactly 3 channels.")

    validated: list[int] = []
    for channel in rgb:
        if isinstance(channel, (bool, np.bool_)) or not isinstance(channel, (int, np.integer)):
            raise InvalidColorError("Each RGB channel must be an integer between 0 and 255.")
        channel_int = int(channel)
        if channel_int < 0 or channel_int > 255:
            raise InvalidColorError("Each RGB channel must be between 0 and 255.")
        validated.append(channel_int)

    return (validated[0], validated[1], validated[2])


def parse_hex_color(hex_color: str) -> tuple[int, int, int]:
    """Parse a 6-digit hexadecimal sRGB string ('#RRGGBB') into an RGB tuple."""
    if not isinstance(hex_color, str):
        raise InvalidColorError("Hex color must be a string.")
    cleaned = hex_color.strip()
    if not _HEX_PATTERN.fullmatch(cleaned):
        raise InvalidColorError("Hex color must match '#RRGGBB' format.")

    return (
        int(cleaned[1:3], 16),
        int(cleaned[3:5], 16),
        int(cleaned[5:7], 16),
    )


def rgb_to_hex(rgb: Sequence[int] | np.ndarray) -> str:
    """Convert an RGB sequence or array into an uppercase 6-digit hex string."""
    r, g, b = validate_rgb(rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def normalize_color(color: str | Sequence[int] | np.ndarray) -> tuple[str, tuple[int, int, int]]:
    """Normalize a hex string, RGB sequence, or 1D (3,) array into (uppercase_hex, rgb_tuple)."""
    if isinstance(color, str):
        rgb = parse_hex_color(color)
        return (rgb_to_hex(rgb), rgb)
    rgb = validate_rgb(color)
    return (rgb_to_hex(rgb), rgb)


def linearize_srgb_channel(channel: int | np.integer) -> float:
    """Linearize a single 8-bit sRGB channel using the WCAG 2.1 transfer function."""
    if isinstance(channel, (bool, np.bool_)) or not isinstance(channel, (int, np.integer)):
        raise InvalidColorError("sRGB channel must be an integer between 0 and 255.")
    channel_int = int(channel)
    if channel_int < 0 or channel_int > 255:
        raise InvalidColorError("sRGB channel must be an integer between 0 and 255.")

    normalized = channel_int / 255.0
    if normalized <= 0.04045:
        return normalized / 12.92
    return ((normalized + 0.055) / 1.055) ** 2.4


def calculate_relative_luminance(color: str | Sequence[int] | np.ndarray) -> float:
    """Compute WCAG 2.1 relative luminance in [0.0, 1.0] for a hex or RGB color."""
    _, (r, g, b) = normalize_color(color)
    r_lin = linearize_srgb_channel(r)
    g_lin = linearize_srgb_channel(g)
    b_lin = linearize_srgb_channel(b)
    luminance = 0.2126 * r_lin + 0.7152 * g_lin + 0.0722 * b_lin
    return min(1.0, max(0.0, luminance))


def calculate_contrast_ratio(
    color_a: str | Sequence[int] | np.ndarray,
    color_b: str | Sequence[int] | np.ndarray,
) -> float:
    """Calculate the unrounded WCAG 2.1 contrast ratio in [1.0, 21.0]."""
    lum_a = calculate_relative_luminance(color_a)
    lum_b = calculate_relative_luminance(color_b)
    lighter = max(lum_a, lum_b)
    darker = min(lum_a, lum_b)
    ratio = (lighter + 0.05) / (darker + 0.05)
    return min(21.0, max(1.0, ratio))


def _coerce_text_size(text_size: TextSize | str) -> TextSize:
    if isinstance(text_size, TextSize):
        return text_size
    if isinstance(text_size, str):
        try:
            return TextSize(text_size.strip().lower())
        except ValueError as exc:
            raise ValueError("text_size must be 'normal' or 'large'.") from exc
    raise ValueError("text_size must be 'normal' or 'large'.")


def evaluate_contrast(
    fg: str | Sequence[int] | np.ndarray,
    bg: str | Sequence[int] | np.ndarray,
    *,
    text_size: TextSize | str = TextSize.NORMAL,
) -> ContrastEvaluation:
    """Evaluate foreground/background contrast against explicit WCAG 2.1 thresholds.

    Pass/fail booleans are evaluated on the full-precision contrast ratio before
    rounding the presentation ratio to two decimal places.
    """
    resolved_size = _coerce_text_size(text_size)
    fg_hex, _ = normalize_color(fg)
    bg_hex, _ = normalize_color(bg)

    raw_ratio = calculate_contrast_ratio(fg_hex, bg_hex)
    aa_threshold, aaa_threshold = _WCAG_THRESHOLDS[resolved_size]

    return ContrastEvaluation(
        fg=fg_hex,
        bg=bg_hex,
        raw_ratio=raw_ratio,
        ratio=round(raw_ratio, 2),
        text_size=resolved_size,
        wcag_aa=raw_ratio >= aa_threshold,
        wcag_aaa=raw_ratio >= aaa_threshold,
    )


def analyze_palette_contrast(
    colors: Sequence[ColorNode | str | Sequence[int] | np.ndarray],
    *,
    text_size: TextSize | str = TextSize.NORMAL,
) -> PaletteContrastAnalysis:
    """Evaluate unique unordered pairs across a palette as contrast candidates.

    By default, ContrastPair boolean fields reflect WCAG 2.1 normal-text
    thresholds (AA >= 4.5:1, AAA >= 7.0:1). Set text_size='large' to evaluate
    against large-text thresholds (AA >= 3.0:1, AAA >= 4.5:1).
    """
    if (
        colors is None
        or isinstance(colors, (str, bytes, bytearray))
        or not isinstance(colors, Sequence)
    ):
        raise InvalidColorError("colors must be a sequence of colors or ColorNode instances.")

    resolved_size = _coerce_text_size(text_size)

    unique_hexes: list[str] = []
    seen: set[str] = set()
    for item in colors:
        raw_color: str | Sequence[int] | np.ndarray = item.hex if isinstance(item, ColorNode) else item
        normalized_hex, _ = normalize_color(raw_color)
        if normalized_hex not in seen:
            seen.add(normalized_hex)
            unique_hexes.append(normalized_hex)

    evaluations = tuple(
        evaluate_contrast(color_a, color_b, text_size=resolved_size)
        for color_a, color_b in combinations(unique_hexes, 2)
    )
    contrast_pairs = [evaluation.to_contrast_pair() for evaluation in evaluations]

    return PaletteContrastAnalysis(
        scope="palette_candidates",
        disclaimer=_PALETTE_CONTRAST_DISCLAIMER,
        text_size=resolved_size,
        evaluations=evaluations,
        contrast_pairs=contrast_pairs,
    )
