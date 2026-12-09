"""Prompt templates and untrusted-input boundary helpers for AI integrations."""

from backend.prompts.synthesis_templates import (
    CODE_SYNTHESIS_SYSTEM_INSTRUCTION,
    SYNTHESIS_PROMPT_VERSION,
    build_code_synthesis_prompt,
)
from backend.prompts.templates import (
    PROMPT_VERSION,
    VISUAL_ANALYSIS_SYSTEM_INSTRUCTION,
    VISUAL_INTELLIGENCE_SYSTEM_INSTRUCTION,
    build_visual_context_prompt,
    build_visual_intelligence_prompt,
)

__all__ = [
    "CODE_SYNTHESIS_SYSTEM_INSTRUCTION",
    "PROMPT_VERSION",
    "SYNTHESIS_PROMPT_VERSION",
    "VISUAL_ANALYSIS_SYSTEM_INSTRUCTION",
    "VISUAL_INTELLIGENCE_SYSTEM_INSTRUCTION",
    "build_code_synthesis_prompt",
    "build_visual_context_prompt",
    "build_visual_intelligence_prompt",
]
