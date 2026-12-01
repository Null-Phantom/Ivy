"""In-memory provider credential awareness (synced from OS Keychain or env)."""

from __future__ import annotations

import os
from datetime import UTC, datetime

from ivy_contracts import CredentialSource, ProviderConfigStatus, ProviderId
from pydantic import SecretStr

ENV_KEY_NAMES: dict[ProviderId, str] = {
    ProviderId.OPENAI: "OPENAI_API_KEY",
    ProviderId.ELEVENLABS: "ELEVENLABS_API_KEY",
    ProviderId.DEEPGRAM: "DEEPGRAM_API_KEY",
}


class ProviderRegistry:
    """Tracks provider credential availability without ever exposing secret values."""

    def __init__(self) -> None:
        self._keychain_secrets: dict[ProviderId, SecretStr] = {}
        self._updated_at: dict[ProviderId, datetime] = {}

    def sync_from_host(self, credentials: dict[ProviderId, str | None]) -> None:
        now = datetime.now(UTC)
        for provider, secret in credentials.items():
            if secret and secret.strip():
                self._keychain_secrets[provider] = SecretStr(secret.strip())
            else:
                self._keychain_secrets.pop(provider, None)
            self._updated_at[provider] = now

    def get_secret(self, provider: ProviderId) -> SecretStr | None:
        if provider in self._keychain_secrets:
            return self._keychain_secrets[provider]
        env_val = os.getenv(ENV_KEY_NAMES[provider], "").strip()
        return SecretStr(env_val) if env_val else None

    def statuses(self) -> list[ProviderConfigStatus]:
        now = datetime.now(UTC)
        items: list[ProviderConfigStatus] = []
        for provider in ProviderId:
            if provider in self._keychain_secrets:
                source = CredentialSource.KEYCHAIN
                configured = True
            elif os.getenv(ENV_KEY_NAMES[provider], "").strip():
                source = CredentialSource.ENV
                configured = True
            else:
                source = CredentialSource.UNCONFIGURED
                configured = False

            items.append(
                ProviderConfigStatus(
                    provider=provider,
                    configured=configured,
                    source=source,
                    updated_at=self._updated_at.get(provider, now),
                )
            )
        return items
