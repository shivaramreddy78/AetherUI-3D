"""Request and response models for account and session endpoints."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

_EMAIL_PATTERN = re.compile(r"^[^@\s]{1,64}@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$")


class AuthCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not _EMAIL_PATTERN.fullmatch(normalized):
            raise ValueError("Enter a valid email address.")
        return normalized


class AuthRegistration(AuthCredentials):
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def require_gmail_email(cls, value: str) -> str:
        if not value.endswith("@gmail.com"):
            raise ValueError("Email must be a valid Gmail address ending in @gmail.com.")
        return value

    @field_validator("password")
    @classmethod
    def require_strong_password(cls, value: str) -> str:
        if not any(ch.isupper() for ch in value):
            raise ValueError("Password must include at least one uppercase letter.")
        if not any(ch.islower() for ch in value):
            raise ValueError("Password must include at least one lowercase letter.")
        if not any(ch.isdigit() for ch in value):
            raise ValueError("Password must include at least one number.")
        if not any(not ch.isalnum() for ch in value):
            raise ValueError("Password must include at least one special character.")
        return value


class AuthUserResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    email: str
    created_at_utc: str


class AuthCsrfResponse(BaseModel):
    csrf_token: str

