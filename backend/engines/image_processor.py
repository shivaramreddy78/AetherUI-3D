"""Secure in-memory image validation and normalization engine."""

from __future__ import annotations

import io
import time
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_FORMATS: frozenset[str] = frozenset({"PNG", "JPEG", "WEBP"})
_DIRECT_RESAMPLE_MODES: frozenset[str] = frozenset({"RGB", "RGBA", "L", "LA"})
DEFAULT_MAX_FILE_BYTES: int = 10 * 1024 * 1024  # 10 MB
DEFAULT_MAX_DIMENSION: int = 1600
DEFAULT_MAX_INPUT_PIXELS: int = 40_000_000
DEFAULT_BACKGROUND_RGB: tuple[int, int, int] = (255, 255, 255)


class ImageProcessingError(Exception):
    """Base exception for controlled image processing failures."""


class ImageValidationError(ImageProcessingError):
    """Raised when untrusted image bytes fail size, format, or integrity checks."""


class ImageNormalizationError(ImageProcessingError):
    """Raised when a validated image cannot be normalized into an RGB array."""


@dataclass(frozen=True, slots=True)
class ProcessedImage:
    """Normalized RGB image array and deterministic processing metadata.

    original_width and original_height reflect dimensions after EXIF orientation
    normalization and before any aspect-preserving downscaling.
    """

    original_width: int
    original_height: int
    processed_width: int
    processed_height: int
    image_format: str
    pixel_count: int
    rgb_array: np.ndarray
    processing_time_ms: float


def _validate_positive_int(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer.")
    return value


def _validate_background_rgb(background_rgb: Sequence[int]) -> tuple[int, int, int]:
    if (
        isinstance(background_rgb, (str, bytes, bytearray))
        or not isinstance(background_rgb, Sequence)
        or len(background_rgb) != 3
    ):
        raise ValueError("background_rgb must be a 3-element RGB tuple.")
    channels: list[int] = []
    for channel in background_rgb:
        if isinstance(channel, bool) or not isinstance(channel, int) or channel < 0 or channel > 255:
            raise ValueError("Each background_rgb channel must be an integer between 0 and 255.")
        channels.append(channel)
    return (channels[0], channels[1], channels[2])


def _validate_dimensions(width: int, height: int, max_input_pixels: int) -> None:
    if width <= 0 or height <= 0:
        raise ImageValidationError("Image dimensions must be positive.")
    if width * height > max_input_pixels:
        raise ImageValidationError(
            f"Image resolution exceeds the maximum allowed {max_input_pixels} pixels."
        )


def _normalize_to_rgb(img: Image.Image, background_rgb: tuple[int, int, int]) -> Image.Image:
    """Composite transparent modes over background_rgb and convert to RGB."""
    if img.mode.startswith("I"):
        arr = np.asarray(img)
        if img.mode.startswith("I;16") or arr.dtype == np.uint16:
            scaled = np.clip(
                np.rint(arr.astype(np.float32) * (255.0 / 65535.0)),
                0,
                255,
            ).astype(np.uint8)
        else:
            min_val = int(arr.min()) if arr.size else 0
            max_val = int(arr.max()) if arr.size else 0
            if min_val >= 0 and max_val <= 255:
                scaled = arr.astype(np.uint8)
            elif min_val >= 0 and max_val <= 65535:
                scaled = np.clip(
                    np.rint(arr.astype(np.float32) * (255.0 / 65535.0)),
                    0,
                    255,
                ).astype(np.uint8)
            elif max_val > min_val:
                scaled_f = (arr.astype(np.float32) - min_val) * (255.0 / (max_val - min_val))
                scaled = np.clip(np.rint(scaled_f), 0, 255).astype(np.uint8)
            else:
                scaled = np.zeros(arr.shape, dtype=np.uint8)

        gray_img = Image.fromarray(scaled, mode="L")
        try:
            return gray_img.convert("RGB")
        finally:
            gray_img.close()

    has_transparency = img.mode in {"RGBA", "LA", "PA"} or ("transparency" in img.info)
    if has_transparency:
        rgba = img if img.mode == "RGBA" else img.convert("RGBA")
        try:
            canvas = Image.new("RGB", rgba.size, background_rgb)
            alpha = rgba.getchannel("A")
            try:
                canvas.paste(rgba, mask=alpha)
            finally:
                alpha.close()
            return canvas
        finally:
            if rgba is not img:
                rgba.close()

    if img.mode == "RGB":
        return img.copy()
    return img.convert("RGB")


def process_image_bytes(
    image_bytes: bytes,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_dimension: int = DEFAULT_MAX_DIMENSION,
    max_input_pixels: int = DEFAULT_MAX_INPUT_PIXELS,
    background_rgb: tuple[int, int, int] = DEFAULT_BACKGROUND_RGB,
) -> ProcessedImage:
    """Validate and normalize untrusted PNG, JPEG, or WEBP bytes into an RGB uint8 array."""
    _validate_positive_int(max_file_bytes, "max_file_bytes")
    _validate_positive_int(max_dimension, "max_dimension")
    _validate_positive_int(max_input_pixels, "max_input_pixels")
    bg_rgb = _validate_background_rgb(background_rgb)

    if not isinstance(image_bytes, (bytes, bytearray)):
        raise ImageValidationError("Image input must be raw bytes.")
    if len(image_bytes) == 0:
        raise ImageValidationError("Image input is empty.")
    if len(image_bytes) > max_file_bytes:
        raise ImageValidationError(
            f"Image payload exceeds the maximum allowed size of {max_file_bytes} bytes."
        )

    started_at = time.perf_counter()
    buffer = io.BytesIO(image_bytes)

    try:
        # Pass 1: validate container header, format, dimensions, and bitstream integrity.
        try:
            with Image.open(buffer) as probe_img:
                image_format = probe_img.format
                if image_format not in ALLOWED_FORMATS:
                    raise ImageValidationError(
                        "Unsupported image format. Only PNG, JPEG, and WEBP are accepted."
                    )
                probe_width, probe_height = probe_img.size
                _validate_dimensions(probe_width, probe_height, max_input_pixels)
                probe_img.verify()
        except ImageValidationError:
            raise
        except Image.DecompressionBombError as exc:
            raise ImageValidationError("Image rejected due to decompression bomb protection.") from exc
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
            raise ImageValidationError("Invalid or corrupted image data.") from exc

        # Pass 2: decode pixels in memory, apply EXIF orientation, resize, and normalize.
        buffer.seek(0)
        oriented_img: Image.Image | None = None
        resized_img: Image.Image | None = None
        rgb_img: Image.Image | None = None

        try:
            with Image.open(buffer) as decoded_img:
                if getattr(decoded_img, "is_animated", False):
                    decoded_img.seek(0)
                decoded_img.load()
                oriented_img = ImageOps.exif_transpose(decoded_img)

            original_width, original_height = oriented_img.size
            _validate_dimensions(original_width, original_height, max_input_pixels)

            longest_side = max(original_width, original_height)
            needs_resize = longest_side > max_dimension
            target_size = (
                (
                    max(1, round(original_width * (max_dimension / longest_side))),
                    max(1, round(original_height * (max_dimension / longest_side))),
                )
                if needs_resize
                else None
            )

            # Downscale direct-resampleable modes prior to alpha compositing to lower peak memory.
            if (
                target_size is not None
                and oriented_img.mode in _DIRECT_RESAMPLE_MODES
                and "transparency" not in oriented_img.info
            ):
                resized_img = oriented_img.resize(
                    target_size,
                    resample=Image.Resampling.LANCZOS,
                )
                oriented_img.close()
                oriented_img = None

                rgb_img = _normalize_to_rgb(resized_img, bg_rgb)
                resized_img.close()
                resized_img = None
                final_img = rgb_img
            else:
                rgb_img = _normalize_to_rgb(oriented_img, bg_rgb)
                oriented_img.close()
                oriented_img = None

                if target_size is not None:
                    resized_img = rgb_img.resize(
                        target_size,
                        resample=Image.Resampling.LANCZOS,
                    )
                    rgb_img.close()
                    rgb_img = None
                    final_img = resized_img
                else:
                    final_img = rgb_img

            rgb_array = np.array(final_img, dtype=np.uint8, copy=True)
            if not rgb_array.flags.c_contiguous:
                rgb_array = np.ascontiguousarray(rgb_array, dtype=np.uint8)

            if rgb_array.ndim != 3 or rgb_array.shape[2] != 3 or rgb_array.dtype != np.uint8:
                raise ImageNormalizationError("Normalized image array has unexpected shape or dtype.")

            processed_height, processed_width, _ = rgb_array.shape
        except ImageValidationError:
            raise
        except ImageNormalizationError:
            raise
        except Image.DecompressionBombError as exc:
            raise ImageValidationError("Image rejected due to decompression bomb protection.") from exc
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
            raise ImageValidationError("Invalid or corrupted image data.") from exc
        finally:
            if oriented_img is not None:
                oriented_img.close()
            if resized_img is not None:
                resized_img.close()
            if rgb_img is not None:
                rgb_img.close()
    finally:
        buffer.close()

    elapsed_ms = round((time.perf_counter() - started_at) * 1000.0, 3)

    return ProcessedImage(
        original_width=original_width,
        original_height=original_height,
        processed_width=processed_width,
        processed_height=processed_height,
        image_format=image_format,
        pixel_count=processed_width * processed_height,
        rgb_array=rgb_array,
        processing_time_ms=elapsed_ms,
    )
