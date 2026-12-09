"""Deterministic dominant color extraction engine using MiniBatchKMeans."""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
from sklearn.cluster import MiniBatchKMeans

from backend.engines.wcag_engine import calculate_relative_luminance, rgb_to_hex
from backend.schemas import ColorNode

DEFAULT_TARGET_COLORS: int = 6
DEFAULT_MAX_SAMPLES: int = 50_000
DEFAULT_BATCH_SIZE: int = 1024
DEFAULT_MAX_ITER: int = 100
DEFAULT_N_INIT: int = 3
DEFAULT_RANDOM_STATE: int = 42

_EXTRACTION_LIMITATIONS = (
    "Palette clusters represent statistically dominant colors from sampled pixels "
    "using MiniBatchKMeans in sRGB space. Small high-contrast text accents may be "
    "under-represented, and extracted nodes do not carry semantic UI roles."
)


class ColorExtractionError(ValueError):
    """Raised when an invalid or empty RGB array is supplied for color extraction."""


@dataclass(frozen=True, slots=True)
class ColorExtractionResult:
    """Extracted dominant ColorNode palette and deterministic extraction telemetry."""

    colors: list[ColorNode]
    sampled_pixel_count: int
    unique_sampled_colors: int
    processing_time_ms: float
    limitations: str = _EXTRACTION_LIMITATIONS


def _validate_positive_int(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer.")
    return value


def _validate_rgb_array(rgb_array: np.ndarray) -> np.ndarray:
    if not isinstance(rgb_array, np.ndarray):
        raise ColorExtractionError("rgb_array must be a NumPy ndarray.")
    if rgb_array.ndim != 3 or rgb_array.shape[2] != 3:
        raise ColorExtractionError("rgb_array must have shape (height, width, 3).")
    if rgb_array.shape[0] <= 0 or rgb_array.shape[1] <= 0:
        raise ColorExtractionError("rgb_array must contain at least one pixel.")
    if rgb_array.dtype != np.uint8:
        raise ColorExtractionError("rgb_array must have dtype uint8.")
    return rgb_array


def _pack_rgb(pixels: np.ndarray) -> np.ndarray:
    """Pack (N, 3) uint8 RGB rows into uint32 keys for fast vectorized uniqueness."""
    r = pixels[:, 0].astype(np.uint32)
    g = pixels[:, 1].astype(np.uint32)
    b = pixels[:, 2].astype(np.uint32)
    return (r << 16) | (g << 8) | b


def _unpack_rgb(packed_color: int) -> tuple[int, int, int]:
    return (
        (packed_color >> 16) & 0xFF,
        (packed_color >> 8) & 0xFF,
        packed_color & 0xFF,
    )


def _deduplicate_and_backfill_centers(
    raw_centers: np.ndarray,
    unique_packed: np.ndarray,
    unique_counts: np.ndarray,
    target_k: int,
) -> np.ndarray:
    """Ensure cluster centers contain target_k unique uint8 RGB colors without duplicates."""
    rounded = np.clip(np.rint(raw_centers), 0, 255).astype(np.uint8)

    selected_rows: list[tuple[int, int, int]] = []
    seen: set[tuple[int, int, int]] = set()

    for row in rounded:
        rgb = (int(row[0]), int(row[1]), int(row[2]))
        if rgb not in seen:
            seen.add(rgb)
            selected_rows.append(rgb)

    if len(selected_rows) < target_k:
        # Fill any missing slots from the most frequent unused sampled colors.
        order = np.argsort(-unique_counts, kind="stable")
        for idx in order:
            rgb = _unpack_rgb(int(unique_packed[idx]))
            if rgb not in seen:
                seen.add(rgb)
                selected_rows.append(rgb)
                if len(selected_rows) == target_k:
                    break

    return np.array(selected_rows[:target_k], dtype=np.uint8)


def _assign_nearest_centers(
    sampled_f32: np.ndarray,
    centers_u8: np.ndarray,
) -> np.ndarray:
    """Assign each sampled pixel to its nearest deduplicated RGB center."""
    centers_f32 = centers_u8.astype(np.float32)
    # Process in chunks to keep intermediate broadcast memory bounded.
    n_samples = sampled_f32.shape[0]
    labels = np.empty(n_samples, dtype=np.intp)
    chunk_size = 16_384

    for start in range(0, n_samples, chunk_size):
        end = min(start + chunk_size, n_samples)
        diffs = sampled_f32[start:end, None, :] - centers_f32[None, :, :]
        sq_dists = np.sum(diffs * diffs, axis=2)
        labels[start:end] = np.argmin(sq_dists, axis=1)

    return labels


def _resolve_empty_clusters(
    sampled_f32: np.ndarray,
    centers_u8: np.ndarray,
    unique_packed: np.ndarray,
    unique_counts: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Replace any empty clusters with high-frequency unused sampled colors."""
    final_centers = centers_u8.copy()
    labels = _assign_nearest_centers(sampled_f32, final_centers)
    counts = np.bincount(labels, minlength=final_centers.shape[0])

    if not np.any(counts == 0):
        return final_centers, labels, counts

    frequency_order = np.argsort(-unique_counts, kind="stable")
    excluded: set[tuple[int, int, int]] = set()

    while np.any(counts == 0):
        empty_indices = np.flatnonzero(counts == 0)
        active: set[tuple[int, int, int]] = set()
        for idx in range(final_centers.shape[0]):
            rgb = (
                int(final_centers[idx, 0]),
                int(final_centers[idx, 1]),
                int(final_centers[idx, 2]),
            )
            if counts[idx] == 0:
                excluded.add(rgb)
            else:
                active.add(rgb)

        candidates = (
            _unpack_rgb(int(unique_packed[pos]))
            for pos in frequency_order
        )
        replaced_any = False
        for empty_idx in empty_indices:
            replacement: tuple[int, int, int] | None = None
            for candidate in candidates:
                if candidate not in active and candidate not in excluded:
                    replacement = candidate
                    break
            if replacement is None:
                break
            final_centers[empty_idx] = replacement
            active.add(replacement)
            replaced_any = True

        if not replaced_any:
            break

        labels = _assign_nearest_centers(sampled_f32, final_centers)
        counts = np.bincount(labels, minlength=final_centers.shape[0])

    return final_centers, labels, counts


def _align_cluster_centers(
    sampled_f32: np.ndarray,
    centers_u8: np.ndarray,
    unique_packed: np.ndarray,
    unique_counts: np.ndarray,
    target_k: int,
    *,
    max_refinement_steps: int = 3,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Resolve empty clusters and align each center to its assigned pixel mean."""
    centers, labels, counts = _resolve_empty_clusters(
        sampled_f32,
        centers_u8,
        unique_packed,
        unique_counts,
    )

    for _ in range(max_refinement_steps):
        refined = centers.copy()
        for idx in range(centers.shape[0]):
            mask = labels == idx
            if np.any(mask):
                refined[idx] = np.clip(
                    np.rint(sampled_f32[mask].mean(axis=0)),
                    0,
                    255,
                ).astype(np.uint8)

        deduped = _deduplicate_and_backfill_centers(
            refined.astype(np.float32),
            unique_packed,
            unique_counts,
            target_k,
        )
        next_centers, next_labels, next_counts = _resolve_empty_clusters(
            sampled_f32,
            deduped,
            unique_packed,
            unique_counts,
        )
        if np.array_equal(next_centers, centers):
            return next_centers, next_labels, next_counts
        centers, labels, counts = next_centers, next_labels, next_counts

    return centers, labels, counts


def extract_dominant_colors(
    rgb_array: np.ndarray,
    *,
    n_colors: int = DEFAULT_TARGET_COLORS,
    max_samples: int = DEFAULT_MAX_SAMPLES,
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_iter: int = DEFAULT_MAX_ITER,
    n_init: int = DEFAULT_N_INIT,
    random_state: int = DEFAULT_RANDOM_STATE,
) -> ColorExtractionResult:
    """Extract up to n_colors dominant sRGB colors deterministically using MiniBatchKMeans."""
    _validate_positive_int(n_colors, "n_colors")
    _validate_positive_int(max_samples, "max_samples")
    _validate_positive_int(batch_size, "batch_size")
    _validate_positive_int(max_iter, "max_iter")
    _validate_positive_int(n_init, "n_init")

    validated = _validate_rgb_array(rgb_array)
    started_at = time.perf_counter()

    pixels = validated.reshape(-1, 3)
    total_pixels = pixels.shape[0]

    if total_pixels > max_samples:
        rng = np.random.default_rng(random_state)
        sample_indices = rng.choice(total_pixels, size=max_samples, replace=False)
        sampled_u8 = pixels[sample_indices]
    else:
        sampled_u8 = pixels

    sampled_count = sampled_u8.shape[0]
    packed = _pack_rgb(sampled_u8)
    unique_packed, unique_counts = np.unique(packed, return_counts=True)
    unique_count = int(unique_packed.shape[0])
    target_k = min(n_colors, unique_count)

    sampled_f32 = sampled_u8.astype(np.float32)

    if unique_count <= n_colors:
        # Seed MiniBatchKMeans with exact unique colors when <= n_colors exist,
        # ensuring deterministic clustering without losing small distinct colors.
        init_centers = np.array(
            [_unpack_rgb(int(code)) for code in unique_packed],
            dtype=np.float32,
        )
        kmeans = MiniBatchKMeans(
            n_clusters=target_k,
            init=init_centers,
            n_init=1,
            batch_size=min(batch_size, sampled_count),
            max_iter=max_iter,
            random_state=random_state,
            reassignment_ratio=0.0,
        )
        kmeans.fit(sampled_f32)
    else:
        kmeans = MiniBatchKMeans(
            n_clusters=target_k,
            init="k-means++",
            n_init=n_init,
            batch_size=min(batch_size, sampled_count),
            max_iter=max_iter,
            random_state=random_state,
            reassignment_ratio=0.01,
        )
        kmeans.fit(sampled_f32)

    deduped_centers = _deduplicate_and_backfill_centers(
        kmeans.cluster_centers_,
        unique_packed,
        unique_counts,
        target_k,
    )
    final_centers, labels, counts = _align_cluster_centers(
        sampled_f32,
        deduped_centers,
        unique_packed,
        unique_counts,
        target_k,
    )

    nodes: list[ColorNode] = []
    for idx in range(final_centers.shape[0]):
        count = int(counts[idx])
        if count == 0:
            continue
        rgb = (
            int(final_centers[idx, 0]),
            int(final_centers[idx, 1]),
            int(final_centers[idx, 2]),
        )
        hex_code = rgb_to_hex(rgb)
        luminance = round(calculate_relative_luminance(rgb), 6)
        coverage_pct = round(min(100.0, max(0.0, (count / sampled_count) * 100.0)), 4)
        nodes.append(
            ColorNode(
                hex=hex_code,
                rgb=rgb,
                luminance=luminance,
                coverage_pct=coverage_pct,
            )
        )

    nodes.sort(key=lambda node: (-node.coverage_pct, node.hex))

    elapsed_ms = round((time.perf_counter() - started_at) * 1000.0, 3)

    return ColorExtractionResult(
        colors=nodes,
        sampled_pixel_count=sampled_count,
        unique_sampled_colors=unique_count,
        processing_time_ms=elapsed_ms,
    )
