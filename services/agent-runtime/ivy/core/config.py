"""Core runtime configuration with localhost-only and privacy-by-default invariants."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from ivy_contracts import LocaleCode, VoiceGender
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class RuntimeSettings(BaseSettings):
    """Validated runtime settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="IVY_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    runtime_host: str = "127.0.0.1"
    runtime_port: int = Field(default=8742, ge=0, le=65535)
    ipc_token: SecretStr = Field(default=SecretStr(""))

    sqlite_path: Path = Path("./data/ivy.db")

    # Privacy defaults: never persist raw mic audio or screenshots unless explicitly enabled.
    store_audio_debug: bool = False
    store_screenshots: bool = False
    telemetry_enabled: bool = False

    default_locale: LocaleCode = LocaleCode.EN_IN
    default_voice_gender: VoiceGender = VoiceGender.FEMALE
    wake_word_enabled: bool = False
    wake_word_phrase: str = Field(default="Hey Ivy", min_length=1, max_length=64)

    @field_validator("runtime_host")
    @classmethod
    def enforce_loopback_host(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in LOOPBACK_HOSTS:
            raise ValueError(
                f"IVY_RUNTIME_HOST must bind to loopback only (one of {sorted(LOOPBACK_HOSTS)}), "
                f"got '{value}'"
            )
        return normalized
