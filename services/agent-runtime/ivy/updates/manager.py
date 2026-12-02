"""Secure, signed, user-policy-enforced software update manager for Ivy."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from ivy_contracts import ErrorCode, ErrorSeverity
from pydantic import BaseModel, ConfigDict, Field

from ivy.core.errors import IvyRuntimeException

_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([A-Za-z0-9.-]+))?$")


def parse_semver(version: str) -> tuple[int, int, int, str]:
    match = _SEMVER_RE.match(version.strip())
    if not match:
        raise ValueError(f"Invalid semantic version: '{version}'")
    return (
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3)),
        match.group(4) or "",
    )


def is_newer_version(candidate: str, current: str) -> bool:
    c_maj, c_min, c_pat, c_pre = parse_semver(candidate)
    cur_maj, cur_min, cur_pat, cur_pre = parse_semver(current)
    if (c_maj, c_min, c_pat) != (cur_maj, cur_min, cur_pat):
        return (c_maj, c_min, c_pat) > (cur_maj, cur_min, cur_pat)
    # Stable release (empty prerelease) supersedes prerelease of same X.Y.Z.
    return bool(cur_pre and not c_pre)


def _validate_secure_url(url: str) -> str:
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and parsed.netloc:
        return url.strip()
    if parsed.scheme == "http" and host in _LOOPBACK:
        return url.strip()
    raise IvyRuntimeException(
        ErrorCode.POLICY_BLOCKED,
        f"Update URL must use https:// (got '{url}').",
        severity=ErrorSeverity.WARNING,
        http_status=400,
    )


def canonical_manifest_bytes(payload: dict[str, Any]) -> bytes:
    unsigned = {k: v for k, v in payload.items() if k != "signature_b64"}
    return json.dumps(unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )


def sign_manifest_payload(payload: dict[str, Any], private_key_b64: str) -> str:
    raw_key = base64.b64decode(private_key_b64.encode("ascii"))
    priv = Ed25519PrivateKey.from_private_bytes(raw_key)
    sig = priv.sign(canonical_manifest_bytes(payload))
    return base64.b64encode(sig).decode("ascii")


def verify_manifest_signature(payload: dict[str, Any], public_key_b64: str) -> bool:
    sig_b64 = payload.get("signature_b64")
    if not isinstance(sig_b64, str) or not sig_b64.strip():
        return False
    try:
        raw_pub = base64.b64decode(public_key_b64.encode("ascii"))
        raw_sig = base64.b64decode(sig_b64.encode("ascii"))
        pub = Ed25519PublicKey.from_public_bytes(raw_pub)
        pub.verify(raw_sig, canonical_manifest_bytes(payload))
        return True
    except (ValueError, InvalidSignature):
        return False


class UpdatePlatformArtifact(BaseModel):
    """Signed artifact metadata for a specific platform target."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=8, max_length=2048)
    sha256: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    size_bytes: int = Field(ge=1)
    installer_kind: Literal["nsis", "msi", "dmg", "app"]
    artifact_signature_b64: str | None = None


class UpdateManifest(BaseModel):
    """Signed release metadata envelope published at the update feed endpoint."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0.0"] = "1.0.0"
    version: str = Field(min_length=5, max_length=64)
    channel: Literal["staging", "stable"]
    published_at: datetime
    release_notes: str = Field(min_length=1, max_length=4000)
    platforms: dict[str, UpdatePlatformArtifact]
    signature_b64: str = Field(min_length=16, max_length=512)


class UpdatePolicy(BaseModel):
    """User-facing update policy (never silently installs without consent)."""

    model_config = ConfigDict(extra="forbid")

    auto_check: bool = True
    auto_download: bool = False
    auto_install: bool = False
    require_user_confirmation: bool = True
    channel: Literal["staging", "stable"] = "stable"


class UpdateStateKind(StrEnum):
    IDLE = "idle"
    CHECKING = "checking"
    UP_TO_DATE = "up_to_date"
    AVAILABLE = "available"
    DOWNLOADING = "downloading"
    VERIFIED_READY = "verified_ready"
    INSTALLING = "installing"
    FAILED_RECOVERED = "failed_recovered"


class UpdateStatus(BaseModel):
    """Live state of Ivy's update lifecycle exposed to desktop UI and IPC."""

    model_config = ConfigDict(extra="forbid")

    current_version: str
    platform_target: str
    state: UpdateStateKind
    policy: UpdatePolicy
    available_version: str | None = None
    release_notes: str | None = None
    staged_installer_path: str | None = None
    verified_sha256: str | None = None
    user_notification: str | None = None
    last_error: str | None = None
    checked_at: datetime | None = None


InstallerLauncher = Callable[[Path], Awaitable[bool]]


class UpdateManager:
    """Checks signed update manifests, downloads & verifies installers, and enforces consent."""

    def __init__(
        self,
        *,
        current_version: str,
        platform_target: str,
        cache_dir: Path,
        manifest_url: str | None = None,
        public_key_b64: str | None = None,
        policy: UpdatePolicy | None = None,
        http_client: httpx.AsyncClient | None = None,
        installer_launcher: InstallerLauncher | None = None,
    ) -> None:
        self._current_version = current_version
        self._platform_target = platform_target
        self._cache_dir = cache_dir
        self._manifest_url = manifest_url
        self._public_key_b64 = public_key_b64
        self._policy = policy or UpdatePolicy()
        self._client = http_client
        self._installer_launcher = installer_launcher

        self._state = UpdateStateKind.IDLE
        self._latest_manifest: UpdateManifest | None = None
        self._staged_path: Path | None = None
        self._verified_sha256: str | None = None
        self._user_notification: str | None = None
        self._last_error: str | None = None
        self._checked_at: datetime | None = None

    def status(self) -> UpdateStatus:
        return UpdateStatus(
            current_version=self._current_version,
            platform_target=self._platform_target,
            state=self._state,
            policy=self._policy,
            available_version=(
                self._latest_manifest.version if self._latest_manifest else None
            ),
            release_notes=(
                self._latest_manifest.release_notes if self._latest_manifest else None
            ),
            staged_installer_path=str(self._staged_path) if self._staged_path else None,
            verified_sha256=self._verified_sha256,
            user_notification=self._user_notification,
            last_error=self._last_error,
            checked_at=self._checked_at,
        )

    def update_policy(self, policy: UpdatePolicy) -> UpdateStatus:
        self._policy = policy
        return self.status()

    async def check_for_updates(
        self,
        *,
        manifest_url: str | None = None,
        public_key_b64: str | None = None,
    ) -> UpdateStatus:
        target_url = manifest_url or self._manifest_url
        pub_key = public_key_b64 or self._public_key_b64
        if not target_url or not pub_key:
            raise IvyRuntimeException(
                ErrorCode.PROVIDER_UNAVAILABLE,
                "Update feed URL or signing public key is not configured.",
                severity=ErrorSeverity.WARNING,
                http_status=503,
            )

        safe_url = _validate_secure_url(target_url)
        self._state = UpdateStateKind.CHECKING
        self._last_error = None

        close_after = self._client is None
        client = self._client or httpx.AsyncClient(timeout=15.0)
        try:
            resp = await client.get(safe_url)
            resp.raise_for_status()
            raw_payload = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            self._state = UpdateStateKind.FAILED_RECOVERED
            self._last_error = f"Update check failed cleanly: {exc}"
            self._checked_at = datetime.now(UTC)
            return self.status()
        finally:
            if close_after:
                await client.aclose()

        if not isinstance(raw_payload, dict) or not verify_manifest_signature(raw_payload, pub_key):
            self._state = UpdateStateKind.FAILED_RECOVERED
            self._last_error = "Rejected update manifest: invalid Ed25519 signature."
            raise IvyRuntimeException(
                ErrorCode.POLICY_BLOCKED,
                "Rejected update manifest: cryptographic signature verification failed.",
                severity=ErrorSeverity.ERROR,
                http_status=400,
            )

        manifest = UpdateManifest.model_validate(raw_payload)
        self._checked_at = datetime.now(UTC)
        if self._platform_target not in manifest.platforms:
            self._state = UpdateStateKind.UP_TO_DATE
            self._user_notification = (
                f"No release artifact listed for platform '{self._platform_target}'."
            )
            return self.status()

        if not is_newer_version(manifest.version, self._current_version):
            self._state = UpdateStateKind.UP_TO_DATE
            self._latest_manifest = None
            self._user_notification = f"Ivy {self._current_version} is up to date."
            return self.status()

        self._latest_manifest = manifest
        self._state = UpdateStateKind.AVAILABLE
        self._user_notification = (
            f"Ivy {manifest.version} ({manifest.channel}) is available for download."
        )
        return self.status()

    async def download_update(self) -> UpdateStatus:
        if self._latest_manifest is None:
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                "Check for updates before downloading.",
                severity=ErrorSeverity.WARNING,
                http_status=409,
            )

        artifact = self._latest_manifest.platforms[self._platform_target]
        safe_url = _validate_secure_url(artifact.url)
        self._state = UpdateStateKind.DOWNLOADING
        self._last_error = None

        staging_dir = self._cache_dir / "staging"
        staging_dir.mkdir(parents=True, exist_ok=True)
        ext = "exe" if artifact.installer_kind == "nsis" else artifact.installer_kind
        staged_file = staging_dir / f"ivy-{self._latest_manifest.version}.{ext}"

        close_after = self._client is None
        client = self._client or httpx.AsyncClient(timeout=60.0)
        try:
            resp = await client.get(safe_url)
            resp.raise_for_status()
            data = resp.content
        except httpx.HTTPError as exc:
            if staged_file.exists():
                staged_file.unlink()
            self._state = UpdateStateKind.FAILED_RECOVERED
            self._last_error = f"Update download failed and staged state was cleaned: {exc}"
            return self.status()
        finally:
            if close_after:
                await client.aclose()

        digest = hashlib.sha256(data).hexdigest()
        if digest.lower() != artifact.sha256.lower() or len(data) != artifact.size_bytes:
            if staged_file.exists():
                staged_file.unlink()
            self._staged_path = None
            self._verified_sha256 = None
            self._state = UpdateStateKind.FAILED_RECOVERED
            self._last_error = (
                "Update verification failed (SHA-256 or byte-size mismatch); "
                "partial file discarded safely."
            )
            raise IvyRuntimeException(
                ErrorCode.VERIFICATION_FAILED,
                self._last_error,
                severity=ErrorSeverity.ERROR,
                http_status=400,
            )

        staged_file.write_bytes(data)
        self._staged_path = staged_file
        self._verified_sha256 = digest
        self._state = UpdateStateKind.VERIFIED_READY
        self._user_notification = (
            f"Ivy {self._latest_manifest.version} downloaded and verified. "
            "Confirm installation to apply update."
        )
        return self.status()

    async def install_update(self, *, user_confirmed: bool) -> UpdateStatus:
        if self._policy.require_user_confirmation and not user_confirmed:
            raise IvyRuntimeException(
                ErrorCode.APPROVAL_REQUIRED,
                "Silent update installation is disabled; explicit user confirmation is required.",
                severity=ErrorSeverity.WARNING,
                http_status=409,
            )

        if (
            self._state != UpdateStateKind.VERIFIED_READY
            or self._staged_path is None
            or not self._staged_path.is_file()
            or self._latest_manifest is None
        ):
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                "No verified update package is staged for installation.",
                severity=ErrorSeverity.WARNING,
                http_status=409,
            )

        # Re-verify SHA-256 right before launching installer.
        expected = self._latest_manifest.platforms[self._platform_target].sha256.lower()
        actual = hashlib.sha256(self._staged_path.read_bytes()).hexdigest().lower()
        if actual != expected:
            self._staged_path.unlink(missing_ok=True)
            self._staged_path = None
            self._state = UpdateStateKind.FAILED_RECOVERED
            self._last_error = "Staged installer failed pre-install integrity check."
            raise IvyRuntimeException(
                ErrorCode.VERIFICATION_FAILED,
                self._last_error,
                severity=ErrorSeverity.ERROR,
                http_status=400,
            )

        self._state = UpdateStateKind.INSTALLING
        if self._installer_launcher is not None:
            ok = await self._installer_launcher(self._staged_path)
            if not ok:
                self._state = UpdateStateKind.FAILED_RECOVERED
                self._last_error = (
                    "Installer launcher returned non-zero exit; existing version preserved."
                )
                return self.status()

        self._user_notification = (
            f"Installer '{self._staged_path.name}' verified and ready for handoff."
        )
        return self.status()
