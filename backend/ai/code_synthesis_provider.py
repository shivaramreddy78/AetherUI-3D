"""Live Gemini structured code synthesis provider delegating to hardened GeminiProvider."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from backend.ai.gemini_provider import GeminiProvider
from backend.core.config import Settings
from backend.prompts.synthesis_templates import (
    CODE_SYNTHESIS_SYSTEM_INSTRUCTION,
    build_code_synthesis_prompt,
)
from backend.schemas.design_spec import DesignSpecIR
from backend.schemas.synthesis import GeminiCodeSynthesisPayload, SynthesisRequestOptions


@runtime_checkable
class SynthesisProvider(Protocol):
    """Protocol implemented cleanly for code synthesis generation."""

    @property
    def synthesis_model_name(self) -> str: ...

    async def generate_synthesis_payload(
        self,
        *,
        ir: DesignSpecIR,
        options: SynthesisRequestOptions,
        image_bytes: bytes | None = None,
    ) -> tuple[GeminiCodeSynthesisPayload, int, str]: ...


class GeminiCodeSynthesisProvider:
    """Executes strict JSON code synthesis against GeminiProvider using only DesignSpecIR."""

    def __init__(self, gemini_provider: GeminiProvider, settings: Settings) -> None:
        self._gemini = gemini_provider
        self._settings = settings

    @property
    def synthesis_model_name(self) -> str:
        return self._settings.effective_synthesis_model

    async def generate_synthesis_payload(
        self,
        *,
        ir: DesignSpecIR,
        options: SynthesisRequestOptions,
        image_bytes: bytes | None = None,
    ) -> tuple[GeminiCodeSynthesisPayload, int, str]:
        """Generate structured frontend code files from the screenshot and DesignSpecIR."""
        prompt_text = build_code_synthesis_prompt(ir=ir, options=options)
        if image_bytes is not None:
            payload = await self._gemini.generate_structured_json(
                image_png_bytes=image_bytes,
                prompt_text=prompt_text,
                system_instruction=CODE_SYNTHESIS_SYSTEM_INSTRUCTION,
                response_schema=GeminiCodeSynthesisPayload,
            )
            return payload, 0, self.synthesis_model_name
        else:
            payload, telemetry = await self._gemini.generate_structured_text_json(
                prompt_text=prompt_text,
                system_instruction=CODE_SYNTHESIS_SYSTEM_INSTRUCTION,
                response_schema=GeminiCodeSynthesisPayload,
                model_override=self.synthesis_model_name,
                timeout_seconds=self._settings.ai_synthesis_timeout_seconds,
                max_output_tokens=self._settings.ai_synthesis_max_output_tokens,
            )
        return payload, telemetry.latency_ms, telemetry.model_used
