"""Curated Gemini model compatibility registry and identifier validation for Phase 6."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

_SAFE_MODEL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")

ModelTier = Literal["fast", "balanced", "advanced", "flagship", "custom"]
ModelCatalogStatus = Literal["recommended", "supported", "deprecated", "unverified_custom"]


class GeminiModelSpec(BaseModel):
    """Metadata describing a supported Gemini API model without claiming live verification."""

    model_config = ConfigDict(frozen=True)

    model_id: str = Field(..., min_length=2, max_length=64)
    display_name: str = Field(..., min_length=1, max_length=80)
    tier: ModelTier
    catalog_status: ModelCatalogStatus
    supports_thinking_level: bool = True
    supports_structured_json: bool = True
    supports_multimodal: bool = True
    max_input_tokens: int = Field(default=1_048_576, ge=1)
    max_output_tokens: int = Field(default=65_536, ge=1)
    recommended_for: list[str] = Field(default_factory=list)
    notes: str = Field(..., min_length=1, max_length=400)
    replacement_model_id: str | None = None


_SUPPORTED_MODELS: tuple[GeminiModelSpec, ...] = (
    GeminiModelSpec(
        model_id="gemini-3.5-flash-lite",
        display_name="Gemini 3.5 Flash-Lite",
        tier="fast",
        catalog_status="recommended",
        supports_thinking_level=False,
        recommended_for=["code_generation", "project_analysis", "low_latency", "visual_analysis", "fallback"],
        notes="Live-verified Flash-Lite model for structured analysis and code synthesis requests.",
    ),
)

_DEPRECATED_MODELS: dict[str, tuple[str, str]] = {
    "gemini-2.5-flash": (
        "gemini-3.5-flash-lite",
        "Gemini 2.5 Flash is unavailable to new API accounts; use 'gemini-3.5-flash-lite'.",
    ),
    "gemini-2.5-flash-lite": (
        "gemini-3.5-flash-lite",
        "Gemini 2.5 Flash-Lite is unavailable to new API accounts; use 'gemini-3.5-flash-lite'.",
    ),
}

_MODEL_BY_ID: dict[str, GeminiModelSpec] = {m.model_id: m for m in _SUPPORTED_MODELS}


@dataclass(frozen=True, slots=True)
class ModelCompatibilityReport:
    """Result of validating and looking up a Gemini model identifier."""

    model_id: str
    known_in_catalog: bool
    is_deprecated: bool
    supports_thinking_level: bool
    max_input_tokens: int
    max_output_tokens: int
    warning: str | None
    replacement_model_id: str | None


def normalize_model_id(raw_model: str) -> str:
    """Normalize and strictly validate a Gemini model identifier."""
    if not isinstance(raw_model, str):
        raise ValueError("Gemini model identifier must be a string.")
    cleaned = raw_model.strip()
    if cleaned.startswith("models/"):
        cleaned = cleaned[len("models/") :]
    cleaned = cleaned.lower()
    if ".." in cleaned or not _SAFE_MODEL_ID_RE.match(cleaned):
        raise ValueError(
            "Invalid Gemini model identifier. Expected 2-64 characters using lowercase letters, "
            "digits, '.', '-', or '_'."
        )
    return cleaned


def default_fallback_model(primary_model: str) -> str:
    """Use the live-verified Lite model as the fallback; matching models avoid a second request."""
    normalized = normalize_model_id(primary_model)
    if normalized == "gemini-3.5-flash-lite":
        return "gemini-3.5-flash-lite"
    return "gemini-3.5-flash-lite"


def list_supported_models() -> list[GeminiModelSpec]:
    """Return curated Gemini API model catalog specs."""
    return list(_SUPPORTED_MODELS)


def inspect_model_compatibility(raw_model: str) -> ModelCompatibilityReport:
    """Validate identifier syntax and inspect local catalog / deprecation compatibility."""
    model_id = normalize_model_id(raw_model)
    if model_id in _MODEL_BY_ID:
        spec = _MODEL_BY_ID[model_id]
        return ModelCompatibilityReport(
            model_id=model_id,
            known_in_catalog=True,
            is_deprecated=False,
            supports_thinking_level=spec.supports_thinking_level,
            max_input_tokens=spec.max_input_tokens,
            max_output_tokens=spec.max_output_tokens,
            warning=None,
            replacement_model_id=None,
        )

    if model_id in _DEPRECATED_MODELS:
        replacement, notice = _DEPRECATED_MODELS[model_id]
        return ModelCompatibilityReport(
            model_id=model_id,
            known_in_catalog=False,
            is_deprecated=True,
            supports_thinking_level=not model_id.startswith("gemini-1.5"),
            max_input_tokens=1_048_576,
            max_output_tokens=8192 if model_id.startswith("gemini-1.5") else 65_536,
            warning=notice,
            replacement_model_id=replacement,
        )

    return ModelCompatibilityReport(
        model_id=model_id,
        known_in_catalog=False,
        is_deprecated=False,
        supports_thinking_level=True,
        max_input_tokens=1_048_576,
        max_output_tokens=65_536,
        warning=(
            f"Custom model '{model_id}' is not in the curated catalog; run remote verification "
            "before relying on it in live mode."
        ),
        replacement_model_id=None,
    )
