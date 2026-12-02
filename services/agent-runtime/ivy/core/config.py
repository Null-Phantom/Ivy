"""Core runtime configuration with environment separation and privacy-by-default invariants."""

from __future__ import annotations

from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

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

    env: Literal["development", "staging", "production"] | Literal["test"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    runtime_host: str = "127.0.0.1"
    runtime_port: int = Field(default=8742, ge=0, le=65535)
    ipc_token: SecretStr = Field(default=SecretStr(""))

    sqlite_path: Path = Path("./data/ivy.db")
    host_bridge_url: str | None = None
    host_bridge_token: SecretStr = Field(default=SecretStr(""))
    automation_workspace_root: Path = Path("./data/workspace")
    updates_cache_dir: Path = Path("./data/updates")
    diagnostics_dir: Path = Path("./data/diagnostics")

    # Release & Update configuration
    app_channel: Literal["development", "staging", "stable"] = "development"
    update_manifest_url: str | None = None
    update_public_key_b64: str | None = None

    # Privacy defaults: never persist raw mic audio or screenshots unless explicitly enabled.
    store_audio_debug: bool = False
    store_screenshots: bool = False
    telemetry_enabled: bool = False
    sentry_dsn: SecretStr = Field(default=SecretStr(""))

    default_locale: LocaleCode = LocaleCode.EN_IN
    default_voice_gender: VoiceGender = VoiceGender.FEMALE
    wake_word_enabled: bool = False
    wake_word_phrase: str = Field(default="Hey Ivy", min_length=1, max_length=64)

    @property
    def debug_endpoints_enabled(self) -> bool:
        """Disable OpenAPI/Swagger debug docs in staging and production builds."""
        return self.env in ("development", "test")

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

    @field_validator("host_bridge_url")
    @classmethod
    def enforce_loopback_host_bridge(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parsed = urlparse(value.strip())
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or host not in LOOPBACK_HOSTS:
            raise ValueError(f"IVY_HOST_BRIDGE_URL must use loopback http(s), got '{value}'")
        return value.strip().rstrip("/")

    @field_validator("update_manifest_url")
    @classmethod
    def validate_update_manifest_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parsed = urlparse(value.strip())
        host = (parsed.hostname or "").lower()
        if parsed.scheme == "https" and parsed.netloc:
            return value.strip()
        if parsed.scheme == "http" and host in LOOPBACK_HOSTS:
            return value.strip()
        raise ValueError(
            "IVY_UPDATE_MANIFEST_URL must use https:// (or loopback http:// for local tests)."
        )
