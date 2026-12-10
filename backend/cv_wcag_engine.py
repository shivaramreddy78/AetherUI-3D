"""SRS-compatible image preprocessing and WCAG audit adapters."""

from __future__ import annotations

import cv2
import numpy as np

from backend.engines.accessibility_scorer import score_palette_accessibility
from backend.engines.color_extractor import extract_dominant_colors
from backend.engines.image_processor import process_image_bytes
from backend.engines.wcag_engine import analyze_palette_contrast


def preprocess_image(image_bytes: bytes, sketch_mode: bool) -> tuple[np.ndarray, bytes]:
    """Decode and optionally enhance a UI screenshot or hand-drawn sketch."""
    processed = process_image_bytes(image_bytes)
    rgb_array = processed.rgb_array

    if sketch_mode:
        bgr = cv2.cvtColor(rgb_array, cv2.COLOR_RGB2BGR)
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        threshold = cv2.adaptiveThreshold(
            blurred,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            11,
            2,
        )
        rgb_array = cv2.cvtColor(threshold, cv2.COLOR_GRAY2RGB)

    bgr_array = cv2.cvtColor(rgb_array, cv2.COLOR_RGB2BGR)
    encode_ok, png = cv2.imencode(".png", bgr_array)
    if not encode_ok:
        raise ValueError("Failed to encode processed image as PNG.")
    return rgb_array, png.tobytes()


def compute_wcag_audit(rgb_array: np.ndarray, k: int = 6) -> dict:
    """Resize, cluster, and compute the deterministic WCAG 2.1 telemetry."""
    if not isinstance(rgb_array, np.ndarray) or rgb_array.ndim != 3 or rgb_array.shape[2] != 3:
        raise ValueError("rgb_array must have shape (height, width, 3).")
    if k != 6:
        raise ValueError("The SRS palette contract requires k=6.")

    resized = cv2.resize(rgb_array, (200, 200), interpolation=cv2.INTER_AREA)
    if resized.dtype != np.uint8:
        resized = np.clip(resized, 0, 255).astype(np.uint8)

    extraction = extract_dominant_colors(resized, n_colors=6)
    contrast = analyze_palette_contrast(extraction.colors)
    score = score_palette_accessibility(extraction.colors, contrast)
    aa_score = (
        round(100 * score.aa_passing_pairs / score.pair_count)
        if score.pair_count
        else 0
    )

    return {
        "accessibility_score": aa_score,
        "dominant_colors": [color.model_dump() for color in extraction.colors],
        "contrast_pairs": [pair.model_dump() for pair in contrast.contrast_pairs],
    }
