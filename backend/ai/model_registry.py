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
        model_id="gemini-3.5-flash",
        display_name="Gemini 3.5 Flash",
        tier="balanced",
        catalog_status="recommended",
        supports_thinking_level=False,
        recommended_for=["code_generation", "project_analysis", "low_latency"],
        notes="Flash model for project analysis and code tasks using provider-default reasoning.",
    ),
    GeminiModelSpec(
        model_id="gemini-4-hydrogen",
        display_name="Gemini 4 Hydrogen",
        tier="balanced",
        catalog_status="recommended",
        recommended_for=["code_generation", "ui_planning", "visual_analysis", "diagnostics"],
        notes=(
            "Current official balanced Gemini 4 model for rapid coding, structured outputs, "
            "and multimodal reasoning (1M context / 64K output)."
        ),
    ),
    GeminiModelSpec(
        model_id="gemini-4-neon",
        display_name="Gemini 4 Neon",
        tier="advanced",
        catalog_status="supported",
        recommended_for=["multi_file_planning", "architecture_review"],
        notes="Frontier Gemini 4 intelligence tailored for multi-step engineering workflows.",
    ),
    GeminiModelSpec(
        model_id="gemini-4-carbon",
        display_name="Gemini 4 Carbon",
        tier="flagship",
        catalog_status="supported",
        recommended_for=["complex_refactoring", "security_audits", "deep_debugging"],
        notes="Flagship Gemini 4 reasoning model for complex software engineering and debugging.",
    ),
    GeminiModelSpec(
        model_id="gemini-3.8-flash",
        display_name="Gemini 3.8 Flash",
        tier="balanced",
        catalog_status="supported",
        supports_thinking_level=False,
        recommended_for=["agentic_workflows", "visual_intelligence"],
        notes=(
            "Flash model for agentic workflows and visual intelligence using provider-default reasoning."
        ),
    ),
    GeminiModelSpec(
        model_id="gemini-3.5-flash-lite",
        display_name="Gemini 3.5 Flash-Lite",
        tier="fast",
        catalog_status="supported",
        recommended_for=["task_classification", "error_diagnosis", "low_latency"],
        notes="Ultra-fast lightweight Gemini model suited for rapid classification and triage.",
    ),
)

_DEPRECATED_MODELS: dict[str, tuple[str, str]] = {
    "gemini-2.5-flash": (
        "gemini-4-hydrogen",
        "Legacy Gemini 2.5 Flash is deprecated per ai.google.dev; migrate to 'gemini-4-hydrogen'.",
    ),
    "gemini-2.5-pro": (
        "gemini-4-carbon",
        "Legacy Gemini 2.5 Pro is deprecated per ai.google.dev; migrate to 'gemini-4-carbon' or 'gemini-4-hydrogen'.",
    ),
    "gemini-2.0-flash": (
        "gemini-3.5-flash-lite",
        "Legacy Gemini 2.0 Flash is retired; migrate to 'gemini-3.5-flash-lite' or 'gemini-4-hydrogen'.",
    ),
    "gemini-1.5-flash": (
        "gemini-4-hydrogen",
        "Legacy Gemini 1.5 Flash is retired; migrate to 'gemini-4-hydrogen'.",
    ),
    "gemini-1.5-pro": (
        "gemini-4-carbon",
        "Legacy Gemini 1.5 Pro is retired; migrate to 'gemini-4-carbon'.",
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
    """Choose the other verified Flash candidate as a single fallback."""
    normalized = normalize_model_id(primary_model)
    if normalized == "gemini-3.5-flash":
        return "gemini-3.8-flash"
    return "gemini-3.5-flash"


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
