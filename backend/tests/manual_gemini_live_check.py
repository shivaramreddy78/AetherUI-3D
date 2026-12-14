"""Optional manual live Gemini verification script (NOT collected by pytest).

Usage (requires explicitly configured environment credentials):
    GEMINI_API_KEY="your-key" GEMINI_MODEL="gemini-3.5-flash-lite" \
        backend/.venv/bin/python backend/tests/manual_gemini_live_check.py

Never prints or logs API keys or secret headers.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

_REPO_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from backend.ai.gemini_provider import GeminiProvider
from backend.ai.provider import AIProviderError
from backend.core.config import load_settings
from backend.core.security import sanitize_error_message


class _ManualPingSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = Field(..., min_length=1, max_length=40)
    model_echo: str = Field(..., min_length=1, max_length=64)


async def _main() -> int:
    if not os.environ.get("GEMINI_API_KEY", "").strip():
        print("SKIPPED: Set GEMINI_API_KEY in environment to run optional live Gemini verification.")
        return 0

    settings = load_settings(
        env_file=None,
        environ={
            **os.environ,
            "DEMO_MOCK_MODE": "false",
            "GEMINI_MODEL": os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        },
    )
    provider = GeminiProvider(settings)

    print(f"Checking model availability for configured model '{provider.model_name}'...")
    status = await provider.verify_model_async()
    print(f"Availability: status={status.availability_status}, verified={status.model_verified}")
    print(f"Details: {status.message}")

    if not status.model_verified:
        return 1

    try:
        parsed, telemetry = await provider.generate_structured_text_json(
            prompt_text=f"Respond with status='ok' and model_echo='{provider.model_name}'.",
            system_instruction="Return strictly valid JSON matching the schema.",
            response_schema=_ManualPingSchema,
            model_override=provider.model_name,
            max_output_tokens=256,
        )
        print(
            "Structured JSON live check PASSED: "
            f"status={parsed.status}, tokens_in={telemetry.input_tokens_actual}, "
            f"tokens_out={telemetry.output_tokens_actual}, retries={telemetry.retry_count}, "
            f"latency_ms={telemetry.latency_ms}"
        )
        return 0
    except AIProviderError as exc:
        print(f"Live structured call failed cleanly [{exc.error_code}]: {sanitize_error_message(exc)}")
        return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
