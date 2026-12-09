"""Computer vision, color extraction, and WCAG accessibility engines."""

from backend.engines.accessibility_scorer import (
    AccessibilityScoreResult,
    score_palette_accessibility,
)
from backend.engines.code_validator import validate_generated_bundle
from backend.engines.color_extractor import (
    ColorExtractionError,
    ColorExtractionResult,
    extract_dominant_colors,
)
from backend.engines.design_spec_builder import (
    IRLimitError,
    build_design_spec_ir,
    sanitize_custom_instructions,
)
from backend.engines.layout_analyzer import (
    LayoutAnalysisError,
    LayoutAnalysisResult,
    analyze_layout_geometry,
)
from backend.engines.image_processor import (
    ALLOWED_FORMATS,
    DEFAULT_BACKGROUND_RGB,
    DEFAULT_MAX_DIMENSION,
    DEFAULT_MAX_FILE_BYTES,
    DEFAULT_MAX_INPUT_PIXELS,
    ImageNormalizationError,
    ImageProcessingError,
    ImageValidationError,
    ProcessedImage,
    process_image_bytes,
)
from backend.engines.quality_scorer import score_synthesized_bundle
from backend.engines.wcag_engine import (
    ContrastEvaluation,
    InvalidColorError,
    PaletteContrastAnalysis,
    TextSize,
    analyze_palette_contrast,
    calculate_contrast_ratio,
    calculate_relative_luminance,
    evaluate_contrast,
    linearize_srgb_channel,
    normalize_color,
    parse_hex_color,
    rgb_to_hex,
    validate_rgb,
)

__all__ = [
    "ALLOWED_FORMATS",
    "AccessibilityScoreResult",
    "ColorExtractionError",
    "ColorExtractionResult",
    "ContrastEvaluation",
    "DEFAULT_BACKGROUND_RGB",
    "DEFAULT_MAX_DIMENSION",
    "DEFAULT_MAX_FILE_BYTES",
    "DEFAULT_MAX_INPUT_PIXELS",
    "IRLimitError",
    "ImageNormalizationError",
    "ImageProcessingError",
    "ImageValidationError",
    "InvalidColorError",
    "LayoutAnalysisError",
    "LayoutAnalysisResult",
    "PaletteContrastAnalysis",
    "ProcessedImage",
    "TextSize",
    "analyze_layout_geometry",
    "analyze_palette_contrast",
    "calculate_contrast_ratio",
    "calculate_relative_luminance",
    "evaluate_contrast",
    "extract_dominant_colors",
    "linearize_srgb_channel",
    "normalize_color",
    "parse_hex_color",
    "process_image_bytes",
    "rgb_to_hex",
    "sanitize_custom_instructions",
    "score_palette_accessibility",
    "score_synthesized_bundle",
    "validate_generated_bundle",
    "validate_rgb",
]
