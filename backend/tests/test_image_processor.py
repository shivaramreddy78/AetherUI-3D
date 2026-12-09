"""Tests for the secure image processor engine."""

from __future__ import annotations

import io
import struct
import zlib

import numpy as np
import pytest
from PIL import Image

from backend.engines.image_processor import (
    DEFAULT_MAX_FILE_BYTES,
    ImageValidationError,
    process_image_bytes,
)


def _encode_image(
    img: Image.Image,
    fmt: str,
    **save_kwargs: object,
) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=fmt, **save_kwargs)
    return buf.getvalue()


def _make_exact_size_png(target_bytes: int) -> bytes:
    """Construct a valid PNG with an exact byte length using an ancillary tEXt chunk."""
    base = _encode_image(Image.new("RGB", (8, 8), color=(30, 60, 90)), "PNG")
    # Insert a tEXt chunk immediately before the 12-byte IEND chunk.
    iend = base[-12:]
    prefix = base[:-12]
    # tEXt chunk overhead: 4 (len) + 4 ('tEXt') + 4 ('pad\0') + 4 (CRC) = 16 bytes.
    pad_len = target_bytes - len(prefix) - len(iend) - 16
    assert pad_len >= 0
    chunk_body = b"tEXtpad\x00" + (b"a" * pad_len)
    chunk = (
        struct.pack(">I", 4 + pad_len)
        + chunk_body
        + struct.pack(">I", zlib.crc32(chunk_body) & 0xFFFFFFFF)
    )
    payload = prefix + chunk + iend
    assert len(payload) == target_bytes
    return payload


def _make_header_only_png(width: int, height: int) -> bytes:
    """Create a tiny PNG container whose IHDR claims large dimensions."""
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr = (
        struct.pack(">I", 13)
        + b"IHDR"
        + ihdr_data
        + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF)
    )
    iend = (
        struct.pack(">I", 0)
        + b"IEND"
        + struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
    )
    return b"\x89PNG\r\n\x1a\n" + ihdr + iend


class TestValidImageFormats:
    """Verify valid PNG, JPEG, and WEBP inputs normalize cleanly."""

    @pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
    def test_accepts_supported_formats(self, fmt: str) -> None:
        source = Image.new("RGB", (64, 48), color=(18, 52, 86))
        payload = _encode_image(source, fmt)

        result = process_image_bytes(payload)

        assert result.image_format == fmt
        assert result.original_width == 64
        assert result.original_height == 48
        assert result.processed_width == 64
        assert result.processed_height == 48
        assert result.pixel_count == 64 * 48
        assert result.rgb_array.shape == (48, 64, 3)
        assert result.rgb_array.dtype == np.uint8
        assert result.rgb_array.flags.c_contiguous
        assert result.processing_time_ms >= 0.0


class TestInputValidationAndSecurity:
    """Verify untrusted and malformed inputs are safely rejected."""

    def test_rejects_empty_input(self) -> None:
        with pytest.raises(ImageValidationError, match="empty"):
            process_image_bytes(b"")

    def test_rejects_non_bytes_input(self) -> None:
        with pytest.raises(ImageValidationError, match="bytes"):
            process_image_bytes("not-bytes")  # type: ignore[arg-type]

    def test_rejects_invalid_bytes(self) -> None:
        with pytest.raises(ImageValidationError):
            process_image_bytes(b"not a valid image payload at all 123456")

    def test_rejects_corrupted_png_payload(self) -> None:
        valid_png = _encode_image(Image.new("RGB", (32, 32), color=(10, 20, 30)), "PNG")
        truncated = valid_png[: len(valid_png) // 2]
        with pytest.raises(ImageValidationError):
            process_image_bytes(truncated)

    @pytest.mark.parametrize("fmt", ["GIF", "BMP", "TIFF"])
    def test_rejects_unsupported_image_formats(self, fmt: str) -> None:
        source = Image.new("RGB", (32, 32), color=(200, 100, 50))
        payload = _encode_image(source, fmt)
        with pytest.raises(ImageValidationError, match="Unsupported image format"):
            process_image_bytes(payload)

    def test_rejects_oversized_input_before_decoding(self) -> None:
        payload = b"\x00" * 2048
        with pytest.raises(ImageValidationError, match="maximum allowed size"):
            process_image_bytes(payload, max_file_bytes=1024)

    def test_default_max_file_limit_is_10_mb(self) -> None:
        assert DEFAULT_MAX_FILE_BYTES == 10 * 1024 * 1024
        exact_10mb = _make_exact_size_png(DEFAULT_MAX_FILE_BYTES)
        result = process_image_bytes(exact_10mb)
        assert result.image_format == "PNG"
        assert result.processed_width == 8

        oversized_10mb_plus_1 = _make_exact_size_png(DEFAULT_MAX_FILE_BYTES + 1)
        with pytest.raises(ImageValidationError, match="maximum allowed size"):
            process_image_bytes(oversized_10mb_plus_1)

    def test_rejects_excessive_pixel_dimensions_protection(self) -> None:
        # 500 x 500 = 250,000 pixels, rejected when max_input_pixels=100_000.
        payload = _encode_image(Image.new("RGB", (500, 500), color=(0, 0, 0)), "PNG")
        with pytest.raises(ImageValidationError, match="maximum allowed"):
            process_image_bytes(payload, max_input_pixels=100_000)

    def test_rejects_header_only_oversized_and_decompression_bomb_png(self) -> None:
        # 8000 x 6000 = 48M pixels (> DEFAULT_MAX_INPUT_PIXELS = 40M).
        with pytest.raises(ImageValidationError, match="maximum allowed"):
            process_image_bytes(_make_header_only_png(8000, 6000))

        # 20000 x 20000 = 400M pixels (> Pillow 2x MAX_IMAGE_PIXELS).
        with pytest.raises(ImageValidationError, match="decompression bomb"):
            process_image_bytes(_make_header_only_png(20000, 20000))

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"max_file_bytes": True},
            {"max_file_bytes": 0},
            {"max_dimension": True},
            {"max_dimension": -10},
            {"max_input_pixels": True},
            {"background_rgb": (True, 0, 0)},
            {"background_rgb": (256, 0, 0)},
            {"background_rgb": None},
        ],
    )
    def test_rejects_invalid_and_boolean_configuration(self, kwargs: dict[str, object]) -> None:
        payload = _encode_image(Image.new("RGB", (8, 8), color=(0, 0, 0)), "PNG")
        with pytest.raises(ValueError):
            process_image_bytes(payload, **kwargs)  # type: ignore[arg-type]

    def test_validation_error_messages_do_not_expose_paths(self) -> None:
        for bad_payload in (b"", b"not-an-image", _make_header_only_png(8000, 6000)):
            with pytest.raises(ImageValidationError) as exc_info:
                process_image_bytes(bad_payload)
            message = str(exc_info.value)
            assert "/Users/" not in message
            assert ".py" not in message


class TestImageNormalization:
    """Verify color mode normalization, transparency compositing, EXIF, and resizing."""

    def test_grayscale_converts_to_3_channel_rgb(self) -> None:
        gray = Image.new("L", (40, 20), color=128)
        payload = _encode_image(gray, "PNG")

        result = process_image_bytes(payload)

        assert result.rgb_array.shape == (20, 40, 3)
        assert result.rgb_array.dtype == np.uint8
        assert np.all(result.rgb_array == 128)

    def test_rgba_transparency_composites_over_white_default(self) -> None:
        rgba = Image.new("RGBA", (20, 20), color=(0, 0, 0, 0))
        # Left half fully opaque red, right half fully transparent.
        for y in range(20):
            for x in range(10):
                rgba.putpixel((x, y), (255, 0, 0, 255))

        payload = _encode_image(rgba, "PNG")
        result = process_image_bytes(payload)

        assert result.rgb_array.shape == (20, 20, 3)
        assert tuple(result.rgb_array[0, 0]) == (255, 0, 0)
        assert tuple(result.rgb_array[0, 15]) == (255, 255, 255)

    def test_rgba_transparency_supports_custom_background(self) -> None:
        rgba = Image.new("RGBA", (10, 10), color=(255, 0, 0, 0))
        payload = _encode_image(rgba, "PNG")

        result = process_image_bytes(payload, background_rgb=(15, 23, 42))

        assert tuple(result.rgb_array[5, 5]) == (15, 23, 42)

    def test_palette_png_with_transparency_composites_cleanly(self) -> None:
        rgba = Image.new("RGBA", (16, 16), color=(0, 0, 0, 0))
        for y in range(16):
            for x in range(8):
                rgba.putpixel((x, y), (0, 128, 255, 255))
        paletted = rgba.convert("P", palette=Image.Palette.ADAPTIVE)
        payload = _encode_image(paletted, "PNG")

        result = process_image_bytes(payload)

        assert result.rgb_array.shape == (16, 16, 3)
        assert tuple(result.rgb_array[0, 12]) == (255, 255, 255)

    def test_exif_orientation_is_applied(self) -> None:
        # Raw stored dimensions are 80x40 with Orientation=6 (rotate 90 CCW / 270 CW -> 40x80).
        raw = Image.new("RGB", (80, 40), color=(255, 255, 255))
        # Paint top-left corner of raw image blue.
        for y in range(10):
            for x in range(10):
                raw.putpixel((x, y), (0, 0, 255))

        exif = raw.getexif()
        exif[274] = 6  # EXIF Orientation 6: display rotated 90 degrees clockwise (80x40 -> 40x80).
        payload = _encode_image(raw, "JPEG", exif=exif, quality=95)

        result = process_image_bytes(payload)

        assert result.original_width == 40
        assert result.original_height == 80
        assert result.processed_width == 40
        assert result.processed_height == 80
        assert result.rgb_array.shape == (80, 40, 3)
        # After 270° CCW (i.e. 90° CW) transpose, raw top-left (0,0) moves to top-right (39,0).
        top_right_pixel = result.rgb_array[2, 37]
        assert top_right_pixel[2] > 200
        assert top_right_pixel[0] < 50

    def test_resizes_oversized_image_preserving_aspect_ratio(self) -> None:
        oversized = Image.new("RGB", (800, 400), color=(40, 80, 120))
        payload = _encode_image(oversized, "PNG")

        result = process_image_bytes(payload, max_dimension=200)

        assert result.original_width == 800
        assert result.original_height == 400
        assert result.processed_width == 200
        assert result.processed_height == 100
        assert result.pixel_count == 200 * 100
        assert result.rgb_array.shape == (100, 200, 3)
        assert result.rgb_array.dtype == np.uint8

    def test_resizes_oversized_rgba_before_compositing_preserving_transparency(self) -> None:
        oversized_rgba = Image.new("RGBA", (600, 300), color=(0, 0, 0, 0))
        oversized_rgba.paste((10, 200, 50, 255), (0, 0, 300, 300))
        payload = _encode_image(oversized_rgba, "PNG")

        result = process_image_bytes(payload, max_dimension=200, background_rgb=(15, 23, 42))

        assert result.original_width == 600
        assert result.original_height == 300
        assert result.processed_width == 200
        assert result.processed_height == 100
        assert tuple(result.rgb_array[50, 25]) == (10, 200, 50)
        assert tuple(result.rgb_array[50, 175]) == (15, 23, 42)

    @pytest.mark.parametrize(
        ("val16", "expected8"),
        [
            (0, 0),
            (32768, 128),
            (65535, 255),
        ],
    )
    def test_16bit_grayscale_scales_accurately_to_8bit_rgb(
        self,
        val16: int,
        expected8: int,
    ) -> None:
        i16_payload = _encode_image(
            Image.fromarray(np.full((16, 16), val16, dtype=np.uint16), mode="I;16"),
            "PNG",
        )
        i16_res = process_image_bytes(i16_payload)
        assert i16_res.rgb_array.shape == (16, 16, 3)
        assert i16_res.rgb_array.dtype == np.uint8
        assert abs(int(i16_res.rgb_array[0, 0, 0]) - expected8) <= 1
        assert tuple(i16_res.rgb_array[0, 0]) == (
            int(i16_res.rgb_array[0, 0, 0]),
            int(i16_res.rgb_array[0, 0, 1]),
            int(i16_res.rgb_array[0, 0, 2]),
        )

    def test_cmyk_la_and_tRNS_modes_normalize_to_rgb(self) -> None:
        cmyk_payload = _encode_image(Image.new("CMYK", (16, 16), (0, 255, 255, 0)), "JPEG")
        cmyk_res = process_image_bytes(cmyk_payload)
        assert cmyk_res.rgb_array.shape == (16, 16, 3)
        assert cmyk_res.rgb_array[0, 0, 0] > 200

        la_payload = _encode_image(Image.new("LA", (16, 16), (100, 0)), "PNG")
        la_res = process_image_bytes(la_payload, background_rgb=(12, 34, 56))
        assert tuple(la_res.rgb_array[0, 0]) == (12, 34, 56)

        trns_payload = _encode_image(
            Image.new("RGB", (16, 16), (0, 255, 0)),
            "PNG",
            transparency=(0, 255, 0),
        )
        trns_res = process_image_bytes(trns_payload, background_rgb=(20, 40, 60))
        assert tuple(trns_res.rgb_array[0, 0]) == (20, 40, 60)

    def test_oversized_la_resizes_before_compositing_preserving_transparency(self) -> None:
        la_big = Image.new("LA", (600, 300), (100, 0))
        la_big.paste((200, 255), (0, 0, 300, 300))
        res = process_image_bytes(
            _encode_image(la_big, "PNG"),
            max_dimension=200,
            background_rgb=(15, 23, 42),
        )
        assert res.processed_width == 200
        assert res.processed_height == 100
        assert tuple(res.rgb_array[50, 25]) == (200, 200, 200)
        assert tuple(res.rgb_array[50, 175]) == (15, 23, 42)

    @pytest.mark.parametrize(
        ("orientation", "expected_size", "expected_marker_coord"),
        [
            (1, (60, 30), (2, 2)),
            (2, (60, 30), (2, 57)),
            (3, (60, 30), (27, 57)),
            (4, (60, 30), (27, 2)),
            (5, (30, 60), (2, 2)),
            (6, (30, 60), (2, 27)),
            (7, (30, 60), (57, 27)),
            (8, (30, 60), (57, 2)),
        ],
    )
    def test_all_exif_orientations_1_through_8(
        self,
        orientation: int,
        expected_size: tuple[int, int],
        expected_marker_coord: tuple[int, int],
    ) -> None:
        raw = Image.new("RGB", (60, 30), color=(255, 255, 255))
        raw.paste((0, 0, 255), (0, 0, 8, 8))
        exif = raw.getexif()
        exif[274] = orientation
        payload = _encode_image(raw, "JPEG", exif=exif, quality=95)

        result = process_image_bytes(payload)

        assert (result.original_width, result.original_height) == expected_size
        row, col = expected_marker_coord
        pixel = result.rgb_array[row, col]
        assert pixel[2] > 200
        assert pixel[0] < 50

    def test_combined_exif_rgba_and_resize_preserves_orientation_and_alpha(self) -> None:
        rgba_exif = Image.new("RGBA", (800, 400), (0, 0, 0, 0))
        rgba_exif.paste((255, 0, 0, 255), (0, 0, 100, 100))
        exif = rgba_exif.getexif()
        exif[274] = 6
        payload = _encode_image(rgba_exif, "WEBP", exif=exif, lossless=True)

        result = process_image_bytes(payload, max_dimension=200, background_rgb=(15, 23, 42))

        assert (result.original_width, result.original_height) == (400, 800)
        assert (result.processed_width, result.processed_height) == (100, 200)
        assert tuple(result.rgb_array[10, 90]) == (255, 0, 0)
        assert tuple(result.rgb_array[180, 10]) == (15, 23, 42)

    @pytest.mark.parametrize("fmt", ["WEBP", "PNG"])
    def test_animated_image_uses_first_frame(self, fmt: str) -> None:
        frame_0 = Image.new("RGB", (24, 24), color=(220, 30, 40))
        frame_1 = Image.new("RGB", (24, 24), color=(30, 40, 220))
        buf = io.BytesIO()
        save_kw = {"lossless": True} if fmt == "WEBP" else {}
        frame_0.save(
            buf,
            format=fmt,
            save_all=True,
            append_images=[frame_1],
            duration=100,
            **save_kw,
        )

        result = process_image_bytes(buf.getvalue())

        assert result.image_format == fmt
        assert tuple(result.rgb_array[12, 12]) == (220, 30, 40)
