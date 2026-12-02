"""Phase 8 verification: build configs, signed updates, observability, and release packaging."""

from __future__ import annotations

import base64
import hashlib
import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from ivy_contracts import ErrorCode
from pydantic import SecretStr, ValidationError

from ivy.core.config import RuntimeSettings
from ivy.main import create_app
from ivy.observability.logging import redact_sensitive_fields
from ivy.providers.llm import UnavailableLLMProvider
from ivy.updates.manager import (
    UpdateManager,
    UpdatePolicy,
    UpdateStateKind,
    is_newer_version,
    sign_manifest_payload,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
AUTH_HEADERS = {"Authorization": "Bearer phase8-test-token"}


def _ed25519_keypair() -> tuple[str, str]:
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_b64 = base64.b64encode(
        priv.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
    ).decode("ascii")
    pub_b64 = base64.b64encode(
        pub.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
    ).decode("ascii")
    return priv_b64, pub_b64


def test_environment_separation_and_production_hardening(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        RuntimeSettings(update_manifest_url="http://evil.example.com/latest.json")

    prod_settings = RuntimeSettings(
        env="production",
        app_channel="stable",
        ipc_token=SecretStr("phase8-test-token"),
        sqlite_path=tmp_path / "prod.db",
        diagnostics_dir=tmp_path / "diag",
        updates_cache_dir=tmp_path / "updates",
    )
    assert prod_settings.debug_endpoints_enabled is False
    assert prod_settings.store_audio_debug is False
    assert prod_settings.store_screenshots is False
    assert prod_settings.telemetry_enabled is False

    app = create_app(prod_settings)
    with TestClient(app) as client:
        # Debug OpenAPI/Swagger endpoints must be disabled in production.
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404

        info = client.get("/v1/runtime/info", headers=AUTH_HEADERS)
        assert info.status_code == 200
        assert info.json()["environment"] == "production"
        assert info.json()["channel"] == "stable"
        assert info.json()["debug_endpoints_enabled"] is False


async def test_signed_update_lifecycle_tamper_rejection_and_failure_recovery(
    tmp_path: Path,
) -> None:
    priv_b64, pub_b64 = _ed25519_keypair()
    installer_bytes = b"IVY_SIGNED_INSTALLER_PAYLOAD_v0.2.0"
    installer_sha = hashlib.sha256(installer_bytes).hexdigest()

    manifest = {
        "schema_version": "1.0.0",
        "version": "0.2.0",
        "channel": "stable",
        "published_at": datetime.now(UTC).isoformat(),
        "release_notes": "Phase 8 signed release",
        "platforms": {
            "windows-x86_64": {
                "url": "https://updates.ivy.local/Ivy_0.2.0_x64-setup.exe",
                "sha256": installer_sha,
                "size_bytes": len(installer_bytes),
                "installer_kind": "nsis",
                "artifact_signature_b64": None,
            }
        },
    }
    manifest["signature_b64"] = sign_manifest_payload(manifest, priv_b64)

    # 1. Tampered manifest signature must be rejected cleanly.
    tampered = {**manifest, "version": "9.9.9"}

    def _tampered_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=tampered)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_tampered_handler)) as http_client:
        mgr_bad = UpdateManager(
            current_version="0.1.0",
            platform_target="windows-x86_64",
            cache_dir=tmp_path / "cache_bad",
            manifest_url="https://updates.ivy.local/latest.json",
            public_key_b64=pub_b64,
            http_client=http_client,
        )
        from ivy.core.errors import IvyRuntimeException

        with pytest.raises(IvyRuntimeException) as exc_info:
            await mgr_bad.check_for_updates()
        assert exc_info.value.code == ErrorCode.POLICY_BLOCKED

    # 2. Corrupted download hash must recover cleanly and delete partial file.
    def _corrupt_download_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("latest.json"):
            return httpx.Response(200, json=manifest)
        return httpx.Response(200, content=b"CORRUPTED_BYTES")

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(_corrupt_download_handler)
    ) as http_client:
        mgr_corrupt = UpdateManager(
            current_version="0.1.0",
            platform_target="windows-x86_64",
            cache_dir=tmp_path / "cache_corrupt",
            manifest_url="https://updates.ivy.local/latest.json",
            public_key_b64=pub_b64,
            http_client=http_client,
        )
        await mgr_corrupt.check_for_updates()
        with pytest.raises(IvyRuntimeException) as dl_exc:
            await mgr_corrupt.download_update()
        assert dl_exc.value.code == ErrorCode.VERIFICATION_FAILED
        assert mgr_corrupt.status().state == UpdateStateKind.FAILED_RECOVERED
        assert not (tmp_path / "cache_corrupt" / "staging" / "ivy-0.2.0.exe").exists()

    # 3. Valid check -> download -> block silent install -> allow confirmed install.
    launched_paths: list[Path] = []

    async def _launcher(path: Path) -> bool:
        launched_paths.append(path)
        return True

    def _valid_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("latest.json"):
            return httpx.Response(200, json=manifest)
        return httpx.Response(200, content=installer_bytes)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_valid_handler)) as http_client:
        mgr_ok = UpdateManager(
            current_version="0.1.0",
            platform_target="windows-x86_64",
            cache_dir=tmp_path / "cache_ok",
            manifest_url="https://updates.ivy.local/latest.json",
            public_key_b64=pub_b64,
            policy=UpdatePolicy(require_user_confirmation=True, auto_install=False),
            http_client=http_client,
            installer_launcher=_launcher,
        )
        checked = await mgr_ok.check_for_updates()
        assert checked.state == UpdateStateKind.AVAILABLE
        assert checked.available_version == "0.2.0"

        ready = await mgr_ok.download_update()
        assert ready.state == UpdateStateKind.VERIFIED_READY
        assert ready.verified_sha256 == installer_sha

        # Silent install must be blocked.
        with pytest.raises(IvyRuntimeException) as silent_exc:
            await mgr_ok.install_update(user_confirmed=False)
        assert silent_exc.value.code == ErrorCode.APPROVAL_REQUIRED
        assert len(launched_paths) == 0

        # Explicit user confirmation proceeds cleanly.
        installed = await mgr_ok.install_update(user_confirmed=True)
        assert installed.state == UpdateStateKind.INSTALLING
        assert len(launched_paths) == 1

    assert is_newer_version("0.2.0", "0.1.0")
    assert not is_newer_version("0.1.0", "0.2.0")


def test_observability_metrics_crash_reporting_and_privacy_filtering(tmp_path: Path) -> None:
    scrubbed = redact_sensitive_fields(
        None,
        "error",
        {
            "base64_png": "iVBORw0KGgo=",
            "raw_audio": "pcm_bytes",
            "screenshot": "img",
            "sentry_dsn": "https://key@sentry.io/1",
            "safe_field": "ok",
        },
    )
    assert scrubbed["base64_png"] == "[REDACTED]"
    assert scrubbed["raw_audio"] == "[REDACTED]"
    assert scrubbed["screenshot"] == "[REDACTED]"
    assert scrubbed["sentry_dsn"] == "[REDACTED]"
    assert scrubbed["safe_field"] == "ok"

    settings = RuntimeSettings(
        env="staging",
        app_channel="staging",
        ipc_token=SecretStr("phase8-test-token"),
        sqlite_path=tmp_path / "obs.db",
        diagnostics_dir=tmp_path / "diag",
    )
    app = create_app(settings)
    app.state.orchestrator.set_llm_provider(UnavailableLLMProvider("Outage"))

    with TestClient(app) as client:
        # Trigger a provider error via force_llm_provider=true and wait for failure outcome.
        created = client.post(
            "/v1/tasks?force_llm_provider=true",
            headers=AUTH_HEADERS,
            json={
                "schema_version": "1.0.0",
                "prompt": "Plan complex audit",
                "locale": "en-IN",
                "priority": "normal",
            },
        )
        task_id = created.json()["task_id"]
        for _ in range(60):
            st = client.get(f"/v1/tasks/{task_id}", headers=AUTH_HEADERS).json()
            if st["status"] == "failed":
                break
            time.sleep(0.02)
        assert st["status"] == "failed"
        # Record a crash event directly on observability to verify local JSONL + diagnostics.
        app.state.observability.record_crash(
            component="test_harness",
            exc=RuntimeError("Simulated recoverable crash"),
        )

        metrics = client.get("/v1/observability/metrics", headers=AUTH_HEADERS)
        assert metrics.status_code == 200
        m_data = metrics.json()
        assert m_data["environment"] == "staging"
        assert m_data["provider_errors_total"] >= 1
        assert m_data["crash_reports_total"] == 1

        diag = client.get("/v1/observability/diagnostics", headers=AUTH_HEADERS)
        assert diag.status_code == 200
        d_data = diag.json()
        assert d_data["privacy_filter"]["store_audio_debug"] is False
        assert d_data["privacy_filter"]["store_screenshots"] is False
        assert len(d_data["recent_crashes"]) == 1
        assert (tmp_path / "diag" / "crashes.jsonl").is_file()


def test_release_manifest_signer_and_packaging_configs_exist(tmp_path: Path) -> None:
    priv_b64, pub_b64 = _ed25519_keypair()
    win_exe = tmp_path / "Ivy_0.1.0_x64-setup.exe"
    win_exe.write_bytes(b"WINDOWS_EXE_BYTES")
    out_manifest = tmp_path / "latest.json"

    env = {"IVY_UPDATE_SIGNING_PRIVATE_KEY": priv_b64, **dict(__import__("os").environ)}
    proc = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "release" / "sign_manifest.py"),
            "--version",
            "0.1.0",
            "--channel",
            "stable",
            "--base-url",
            "https://github.com/Null-Phantom/Ivy/releases/download/v0.1.0",
            "--release-notes",
            "Initial release",
            "--windows-exe",
            str(win_exe),
            "--output",
            str(out_manifest),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Wrote signed update manifest" in proc.stdout
    signed_json = json.loads(out_manifest.read_text(encoding="utf-8"))
    from ivy.updates.manager import verify_manifest_signature

    assert verify_manifest_signature(signed_json, pub_b64)

    # Verify essential Tauri packaging, macOS entitlements, and CI release workflow exist.
    tauri_dir = REPO_ROOT / "apps" / "desktop" / "src-tauri"
    assert (tauri_dir / "tauri.conf.json").is_file()
    assert (tauri_dir / "tauri.bundle.conf.json").is_file()
    assert (tauri_dir / "tauri.staging.conf.json").is_file()
    assert (tauri_dir / "entitlements.plist").is_file()
    assert (tauri_dir / "Info.plist").is_file()
    assert (REPO_ROOT / ".github" / "workflows" / "release.yml").is_file()
    assert (REPO_ROOT / "scripts" / "build" / "build_sidecar.py").is_file()
    assert (REPO_ROOT / "scripts" / "build" / "build_windows.ps1").is_file()
    assert (REPO_ROOT / "scripts" / "build" / "build_macos.sh").is_file()
