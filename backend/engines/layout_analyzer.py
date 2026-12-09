"""Deterministic OpenCV geometric layout region analyzer."""

from __future__ import annotations

import time
from dataclasses import dataclass

import cv2
import numpy as np

from backend.schemas.analysis import BoundingBox, LayoutRegion

_LAYOUT_LIMITATIONS = (
    "Regions represent deterministic OpenCV edge/contour bounding boxes only. "
    "Geometric containment and aspect ratios do not prove semantic UI component "
    "roles without multimodal verification."
)


class LayoutAnalysisError(ValueError):
    """Raised when an invalid RGB array is supplied for geometric layout analysis."""


@dataclass(frozen=True, slots=True)
class LayoutAnalysisResult:
    """Deterministic geometric layout measurements extracted from an RGB image."""

    regions: list[LayoutRegion]
    image_width: int
    image_height: int
    overall_edge_density: float
    processing_time_ms: float
    limitations: str = _LAYOUT_LIMITATIONS


def _validate_rgb_array(rgb_array: np.ndarray) -> np.ndarray:
    if not isinstance(rgb_array, np.ndarray):
        raise LayoutAnalysisError("rgb_array must be a NumPy ndarray.")
    if rgb_array.ndim != 3 or rgb_array.shape[2] != 3:
        raise LayoutAnalysisError("rgb_array must have shape (height, width, 3).")
    if rgb_array.shape[0] <= 0 or rgb_array.shape[1] <= 0:
        raise LayoutAnalysisError("rgb_array must contain at least one pixel.")
    if rgb_array.dtype != np.uint8:
        raise LayoutAnalysisError("rgb_array must have dtype uint8.")
    return rgb_array


def analyze_layout_geometry(
    rgb_array: np.ndarray,
    *,
    max_regions: int = 25,
) -> LayoutAnalysisResult:
    """Extract deterministic geometric bounding boxes and edge density using OpenCV."""
    if isinstance(max_regions, bool) or not isinstance(max_regions, int) or max_regions <= 0:
        raise ValueError("max_regions must be a positive integer.")

    validated = _validate_rgb_array(rgb_array)
    started_at = time.perf_counter()

    height, width, _ = validated.shape
    total_area = float(height * width)

    gray = cv2.cvtColor(validated, cv2.COLOR_RGB2GRAY)
    # Lower hysteresis thresholds capture subtle dark-mode surface borders alongside high-contrast edges.
    edges = cv2.Canny(gray, threshold1=15, threshold2=60)
    overall_edge_density = round(float(np.count_nonzero(edges)) / total_area, 4)

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)

    min_w = max(8, int(width * 0.02))
    min_h = max(8, int(height * 0.02))
    min_area = total_area * 0.001
    max_area = total_area * 0.95

    raw_boxes: list[tuple[int, int, int, int]] = []
    seen_boxes: set[tuple[int, int, int, int]] = set()

    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        area = float(bw * bh)
        if bw < min_w or bh < min_h:
            continue
        if area < min_area or area > max_area:
            continue
        box_key = (x, y, bw, bh)
        if box_key not in seen_boxes:
            seen_boxes.add(box_key)
            raw_boxes.append(box_key)

    raw_boxes.sort(key=lambda b: (-(b[2] * b[3]), b[1], b[0]))
    selected_boxes = raw_boxes[:max_regions]

    regions: list[LayoutRegion] = []
    for idx, (x, y, bw, bh) in enumerate(selected_boxes):
        area = float(bw * bh)
        depth_hint = 0
        for ox, oy, obw, obh in selected_boxes:
            if (ox, oy, obw, obh) == (x, y, bw, bh):
                continue
            if (obw * obh) > area and ox <= x and oy <= y and (ox + obw) >= (x + bw) and (oy + obh) >= (y + bh):
                depth_hint += 1

        roi_edges = edges[y : y + bh, x : x + bw]
        roi_edge_density = round(float(np.count_nonzero(roi_edges)) / area, 4)
        regions.append(
            LayoutRegion(
                region_id=f"region_{idx + 1:02d}",
                bbox=BoundingBox(x=x, y=y, width=bw, height=bh),
                area_pct=round((area / total_area) * 100.0, 2),
                aspect_ratio=round(bw / bh, 3),
                edge_density=roi_edge_density,
                depth_hint=depth_hint,
            )
        )

    elapsed_ms = round((time.perf_counter() - started_at) * 1000.0, 3)

    return LayoutAnalysisResult(
        regions=regions,
        image_width=width,
        image_height=height,
        overall_edge_density=overall_edge_density,
        processing_time_ms=elapsed_ms,
    )
