"""Shared primitive types and provenance enums for AetherUI 3D schemas."""

from typing import Annotated, Literal

from pydantic import Field

HexColor = Annotated[
    str,
    Field(
        pattern=r"^#[0-9A-Fa-f]{6}$",
        description="6-digit hexadecimal sRGB color string prefixed with '#' (e.g., '#0F172A').",
    ),
]

RGBChannel = Annotated[
    int,
    Field(
        ge=0,
        le=255,
        description="8-bit sRGB color channel value in the range 0–255.",
    ),
]

ExecutionMode = Literal["demo_mock", "live_ai"]

ProvenanceTag = Literal[
    "deterministic_cv",
    "deterministic_wcag",
    "ai_inferred",
    "mock_simulated",
]

IntelligenceProvenance = Literal[
    "computer_vision",
    "gemini_observation",
    "combined_analysis",
    "mock_simulated",
]

SynthesisProvenance = Literal[
    "computer_vision",
    "gemini_observation",
    "combined_analysis",
    "user_requirement",
    "design_assumption",
    "mock_simulated",
]
