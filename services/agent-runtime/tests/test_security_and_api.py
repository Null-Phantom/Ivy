"""Security, localhost binding, IPC authentication, and provider endpoint tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from ivy.core.config import RuntimeSettings
from ivy.main import create_app
from ivy.observability.logging import redact_sensitive_fields
from ivy.security.auth import verify_bearer_token

TEST_TOKEN = "unit-test-ipc-token-64chars-long"


def test_runtime_settings_rejects_non_loopback_host() -> None:
    with pytest.raises(ValidationError):
        RuntimeSettings(runtime_host="0.0.0.0")  # noqa: S104


def test_verify_bearer_token_constant_time_checks() -> None:
    assert verify_bearer_token("abc123", "Bearer abc123")
    assert not verify_bearer_token("abc123", "Bearer wrong")
    assert not verify_bearer_token("abc123", "Basic abc123")
    assert not verify_bearer_token("", "Bearer anything")


def test_log_redactor_scrubs_nested_secrets() -> None:
    cleaned = redact_sensitive_fields(
        None,
        "info",
        {
            "event": "startup",
            "ipc_token": "super-secret-value",
            "nested": {"openai_api_key": "sk-test-1234", "safe": "ok"},
        },
    )
    assert cleaned["ipc_token"] == "[REDACTED]"
    assert cleaned["nested"]["openai_api_key"] == "[REDACTED]"
    assert cleaned["nested"]["safe"] == "ok"


def test_all_v1_endpoints_require_ipc_auth_and_report_health(tmp_path: Path) -> None:
    settings = RuntimeSettings(
        env="test",
        sqlite_path=tmp_path / "test.db",
        ipc_token=SecretStr(TEST_TOKEN),
    )
    app = create_app(settings)
    auth = {"Authorization": f"Bearer {TEST_TOKEN}"}

    with TestClient(app) as client:
        for method, path in [
            ("GET", "/v1/health"),
            ("GET", "/v1/runtime/info"),
            ("GET", "/v1/capabilities"),
            ("GET", "/v1/permissions"),
            ("GET", "/v1/tasks"),
        ]:
            unauth = client.request(method, path)
            assert unauth.status_code == 401
            assert unauth.json()["code"] == "unauthorized_ipc"

            wrong = client.request(method, path, headers={"Authorization": "Bearer invalid"})
            assert wrong.status_code == 401

        health = client.get("/v1/health", headers=auth)
        assert health.status_code == 200
        health_data = health.json()
        assert health_data["status"] == "ok"
        assert health_data["host_bound"] == "127.0.0.1"
        assert health_data["emergency_stop_active"] is False

        caps = client.get("/v1/capabilities", headers=auth)
        assert caps.status_code == 200
        assert caps.json()["phase"] == "phase-5"
        assert caps.json()["ai_planner_enabled"] is False

        sync_resp = client.post(
            "/v1/providers/sync",
            json={"credentials": {"openai": "sk-secret-value-not-returned", "elevenlabs": None}},
            headers=auth,
        )
        assert sync_resp.status_code == 200
        assert "sk-secret-value-not-returned" not in sync_resp.text
        providers = {p["provider"]: p for p in sync_resp.json()["providers"]}
        assert providers["openai"]["configured"] is True
        assert providers["openai"]["source"] == "keychain"
        assert providers["elevenlabs"]["configured"] is False

        stop_resp = client.post(
            "/v1/emergency-stop",
            json={"reason": "test stop"},
            headers=auth,
        )
        assert stop_resp.status_code == 200
        assert stop_resp.json()["emergency_stop_active"] is True

        degraded_health = client.get("/v1/health", headers=auth)
        assert degraded_health.json()["status"] == "degraded"
