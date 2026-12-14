"""Centralized environment-based configuration management."""

from __future__ import annotations

import os
from collections.abc import Mapping
from enum import Enum
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StrictInt,
    field_validator,
    model_validator,
)

_DEFAULT_DEV_CORS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)
_DEFAULT_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
_DEFAULT_AUTH_DATABASE_PATH = Path(__file__).resolve().parent.parent / ".auth" / "accounts.sqlite3"


class ConfigurationError(ValueError):
    """Raised when required application configuration is invalid or inconsistent."""


class Environment(str, Enum):
    """Supported runtime deployment environments."""

    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"
    TEST = "test"


def _parse_bool(raw: object, *, default: bool) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        normalized = raw.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    raise ConfigurationError("Boolean configuration value must be true/false.")


def _parse_cors_origins(raw: object) -> tuple[str, ...]:
    if raw is None:
        return _DEFAULT_DEV_CORS
    if isinstance(raw, (list, tuple)):
        items = [str(item).strip() for item in raw if str(item).strip()]
        return tuple(items)
    if isinstance(raw, str):
        cleaned = raw.strip()
        if not cleaned:
            return ()
        return tuple(part.strip() for part in cleaned.split(",") if part.strip())
    raise ConfigurationError("CORS_ORIGINS must be a comma-separated string or sequence.")


class Settings(BaseModel):
    """Validated runtime settings for the AetherUI 3D backend."""

    model_config = ConfigDict(frozen=True)

    environment: Environment = Field(default=Environment.DEVELOPMENT)
    app_name: str = Field(default="AetherUI 3D API", min_length=1)
    app_version: str = Field(default="0.1.0", min_length=1)
    demo_mock_mode: bool = Field(default=True)
    gemini_api_key: SecretStr | None = Field(default=None)
    gemini_model: str = Field(default="gemini-3.5-flash-lite", min_length=1)
    gemini_fallback_model: str | None = Field(default=None)
    ai_timeout_seconds: float = Field(default=120.0, gt=0.0, le=300.0)
    ai_max_retries: StrictInt = Field(default=3, ge=0, le=5)
    ai_max_output_tokens: StrictInt = Field(default=16384, ge=256, le=65536)
    gemini_thinking_level: Literal["low", "medium", "high"] = Field(default="low")
    gemini_media_resolution: Literal["low", "medium", "high"] = Field(default="high")
    gemini_synthesis_model: str | None = Field(default=None)
    ai_synthesis_timeout_seconds: float = Field(default=60.0, gt=0.0, le=300.0)
    ai_synthesis_max_output_tokens: StrictInt = Field(default=12288, ge=256, le=65536)
    max_upload_bytes: StrictInt = Field(default=10 * 1024 * 1024, gt=0)
    max_input_pixels: StrictInt = Field(default=40_000_000, gt=0)
    max_image_dimension: StrictInt = Field(default=1600, gt=0)
    rate_limit_rpm: StrictInt = Field(default=60, gt=0)
    synthesis_rate_limit_rpm: StrictInt = Field(default=15, gt=0)
    max_concurrent_synthesis: StrictInt = Field(default=4, ge=1, le=32)
    max_ir_nodes: StrictInt = Field(default=32, ge=1, le=128)
    max_ir_assumptions: StrictInt = Field(default=20, ge=1, le=100)
    max_ir_evidence_references: StrictInt = Field(default=64, ge=1, le=256)
    max_custom_instructions_chars: StrictInt = Field(default=500, ge=50, le=2000)
    max_ir_json_bytes: StrictInt = Field(default=32 * 1024, ge=1024, le=512 * 1024)
    max_synthesis_files: StrictInt = Field(default=16, ge=1, le=64)
    max_synthesis_file_bytes: StrictInt = Field(default=64 * 1024, ge=1024, le=512 * 1024)
    max_synthesis_total_bytes: StrictInt = Field(default=256 * 1024, ge=4096, le=2 * 1024 * 1024)
    provider_verify_cooldown_seconds: float = Field(default=30.0, gt=0.0, le=3600.0)
    auth_database_path: Path = Field(default=_DEFAULT_AUTH_DATABASE_PATH)
    auth_session_ttl_seconds: StrictInt = Field(default=43_200, ge=300, le=2_592_000)
    cors_origins: tuple[str, ...] = Field(default=_DEFAULT_DEV_CORS)
    log_level: str = Field(default="INFO", min_length=1)

    @field_validator(
        "ai_timeout_seconds",
        "ai_synthesis_timeout_seconds",
        "provider_verify_cooldown_seconds",
        mode="before",
    )
    @classmethod
    def _reject_bool_float(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ConfigurationError("Float configuration value must not be a boolean.")
        return value

    @field_validator("gemini_api_key", mode="before")
    @classmethod
    def _normalize_api_key(cls, value: object) -> SecretStr | None:
        if value is None:
            return None
        if isinstance(value, SecretStr):
            raw = value.get_secret_value().strip()
            return SecretStr(raw) if raw else None
        if isinstance(value, str):
            raw = value.strip()
            return SecretStr(raw) if raw else None
        raise ConfigurationError("GEMINI_API_KEY must be a string or SecretStr.")

    @field_validator("gemini_model")
    @classmethod
    def _validate_gemini_model(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ConfigurationError("GEMINI_MODEL must not be blank.")
        if cleaned in {"gemini-2.5-flash", "gemini-2.5-flash-lite"}:
            return "gemini-3.5-flash-lite"
        return cleaned

    @field_validator("gemini_synthesis_model", mode="before")
    @classmethod
    def _normalize_synthesis_model(cls, value: object) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                return None
            if cleaned in {"gemini-2.5-flash", "gemini-2.5-flash-lite"}:
                return "gemini-3.5-flash-lite"
            return cleaned
        raise ConfigurationError("GEMINI_SYNTHESIS_MODEL must be a string.")

    @field_validator("gemini_fallback_model", mode="before")
    @classmethod
    def _normalize_fallback_model(cls, value: object) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                return None
            if cleaned in {"gemini-2.5-flash", "gemini-2.5-flash-lite"}:
                return "gemini-3.5-flash-lite"
            return cleaned
        raise ConfigurationError("GEMINI_FALLBACK_MODEL must be a string.")

    @property
    def effective_synthesis_model(self) -> str:
        """Return configured synthesis model override or fall back to gemini_model."""
        return self.gemini_synthesis_model or self.gemini_model

    @model_validator(mode="after")
    def _validate_environment_invariants(self) -> Settings:
        if self.environment == Environment.PRODUCTION and "*" in self.cors_origins:
            raise ConfigurationError("Wildcard '*' CORS origin is forbidden in production.")
        return self

    @property
    def is_production(self) -> bool:
        """Return True when running in the production environment."""
        return self.environment == Environment.PRODUCTION

    @property
    def has_api_key(self) -> bool:
        """Return True when a non-empty Gemini API key is configured."""
        return self.gemini_api_key is not None and bool(self.gemini_api_key.get_secret_value().strip())

    def require_live_credentials(self) -> str:
        """Return the configured Gemini API key or raise ConfigurationError."""
        if not self.has_api_key or self.gemini_api_key is None:
            raise ConfigurationError(
                "GEMINI_API_KEY is required when DEMO_MOCK_MODE is disabled."
            )
        return self.gemini_api_key.get_secret_value()


def load_settings(
    *,
    env_file: Path | None = _DEFAULT_ENV_PATH,
    environ: Mapping[str, str] | None = None,
) -> Settings:
    """Load validated settings from an optional .env file overridden by environment variables."""
    file_values: dict[str, str] = {}
    if env_file is not None and env_file.is_file():
        loaded = dotenv_values(env_file)
        file_values = {k: v for k, v in loaded.items() if v is not None}

    active_env = os.environ if environ is None else environ
    merged: dict[str, str] = {**file_values, **dict(active_env)}

    raw_env = merged.get("APP_ENV", Environment.DEVELOPMENT.value).strip().lower()
    try:
        environment = Environment(raw_env)
    except ValueError as exc:
        raise ConfigurationError(
            "APP_ENV must be one of: development, staging, production, test."
        ) from exc

    try:
        return Settings(
            environment=environment,
            app_name=merged.get("APP_NAME", "AetherUI 3D API"),
            app_version=merged.get("APP_VERSION", "0.1.0"),
            demo_mock_mode=_parse_bool(merged.get("DEMO_MOCK_MODE"), default=True),
            gemini_api_key=merged.get("GEMINI_API_KEY"),
            gemini_model=merged.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            gemini_fallback_model=merged.get("GEMINI_FALLBACK_MODEL"),
            gemini_synthesis_model=merged.get("GEMINI_SYNTHESIS_MODEL"),
            ai_timeout_seconds=float(merged.get("AI_TIMEOUT_SECONDS", 120.0)),
            ai_max_retries=int(merged.get("AI_MAX_RETRIES", 3)),
            ai_max_output_tokens=int(merged.get("AI_MAX_OUTPUT_TOKENS", 16384)),
            ai_synthesis_timeout_seconds=float(
                merged.get("AI_SYNTHESIS_TIMEOUT_SECONDS", 60.0)
            ),
            ai_synthesis_max_output_tokens=int(
                merged.get("AI_SYNTHESIS_MAX_OUTPUT_TOKENS", 12288)
            ),
            gemini_thinking_level=merged.get("GEMINI_THINKING_LEVEL", "low").strip().lower(),
            gemini_media_resolution=merged.get("GEMINI_MEDIA_RESOLUTION", "high").strip().lower(),
            max_upload_bytes=int(merged.get("MAX_UPLOAD_BYTES", 10 * 1024 * 1024)),
            max_input_pixels=int(merged.get("MAX_INPUT_PIXELS", 40_000_000)),
            max_image_dimension=int(merged.get("MAX_IMAGE_DIMENSION", 1600)),
            rate_limit_rpm=int(merged.get("RATE_LIMIT_RPM", 60)),
            synthesis_rate_limit_rpm=int(merged.get("SYNTHESIS_RATE_LIMIT_RPM", 15)),
            max_concurrent_synthesis=int(merged.get("MAX_CONCURRENT_SYNTHESIS", 4)),
            max_ir_nodes=int(merged.get("MAX_IR_NODES", 32)),
            max_ir_assumptions=int(merged.get("MAX_IR_ASSUMPTIONS", 20)),
            max_ir_evidence_references=int(merged.get("MAX_IR_EVIDENCE_REFERENCES", 64)),
            max_custom_instructions_chars=int(merged.get("MAX_CUSTOM_INSTRUCTIONS_CHARS", 500)),
            max_ir_json_bytes=int(merged.get("MAX_IR_JSON_BYTES", 32 * 1024)),
            max_synthesis_files=int(merged.get("MAX_SYNTHESIS_FILES", 16)),
            max_synthesis_file_bytes=int(merged.get("MAX_SYNTHESIS_FILE_BYTES", 64 * 1024)),
            max_synthesis_total_bytes=int(merged.get("MAX_SYNTHESIS_TOTAL_BYTES", 256 * 1024)),
            provider_verify_cooldown_seconds=float(
                merged.get("PROVIDER_VERIFY_COOLDOWN_SECONDS", 30.0)
            ),
            auth_database_path=Path(
                merged.get("AUTH_DATABASE_PATH", str(_DEFAULT_AUTH_DATABASE_PATH))
            ),
            auth_session_ttl_seconds=int(merged.get("AUTH_SESSION_TTL_SECONDS", 43_200)),
            cors_origins=_parse_cors_origins(merged.get("CORS_ORIGINS")),
            log_level=merged.get("LOG_LEVEL", "INFO").strip().upper(),
        )
    except ConfigurationError:
        raise
    except (TypeError, ValueError) as exc:
        raise ConfigurationError(f"Invalid application configuration: {exc}") from exc
