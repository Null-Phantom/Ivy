"""Phase 7 Security & Reliability test suite."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from ivy_contracts import (
    SCHEMA_VERSION,
    DesktopPlatform,
    ErrorCode,
    PermissionEntry,
    PermissionGrantState,
    PermissionScope,
    PermissionSnapshot,
)
from pydantic import SecretStr

from ivy.core.config import RuntimeSettings
from ivy.main import create_app
from ivy.observability.logging import redact_sensitive_fields
from ivy.tools.messaging import LocalSandboxMessagingAdapter

AUTH_HEADERS = {"Authorization": "Bearer phase7-sec-token"}


def _perms(*, emergency: bool = False, file_write: bool = True) -> PermissionSnapshot:
    now = datetime.now(UTC)
    return PermissionSnapshot(
        schema_version=SCHEMA_VERSION,
        platform=DesktopPlatform.WINDOWS,
        emergency_stop_active=emergency,
        captured_at=now,
        entries=[
            PermissionEntry(
                scope=scope,
                os_state=(
                    PermissionGrantState.GRANTED
                    if (file_write or scope != PermissionScope.FILE_WRITE)
                    else PermissionGrantState.DENIED
                ),
                user_enabled=(file_write or scope != PermissionScope.FILE_WRITE),
                active_now=not emergency and (file_write or scope != PermissionScope.FILE_WRITE),
                reason="Sec test",
                updated_at=now,
            )
            for scope in PermissionScope
        ],
    )


def test_security_auth_secrets_payloads_traversal_and_unsafe_ops(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    settings = RuntimeSettings(
        env="test",
        ipc_token=SecretStr("phase7-sec-token"),
        sqlite_path=tmp_path / "sec.db",
        automation_workspace_root=workspace,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        # 1. Invalid local auth on HTTP + memory endpoints.
        for method, path in (
            ("GET", "/v1/memory"),
            ("GET", "/v1/memory/settings"),
            ("POST", "/v1/tools/execute"),
            ("POST", "/v1/tasks/task_x/resume"),
        ):
            r = client.request(method, path, headers={"Authorization": "Bearer wrong"})
            assert r.status_code == 401
            assert r.json()["code"] == "unauthorized_ipc"

        # 2. Secret leakage prevention across provider sync & runtime info & log redaction.
        secret_key = "sk-phase7-do-not-leak-9999"
        sync = client.post(
            "/v1/providers/sync",
            headers=AUTH_HEADERS,
            json={"credentials": {"openai": secret_key}},
        )
        assert sync.status_code == 200
        assert secret_key not in sync.text
        info = client.get("/v1/runtime/info", headers=AUTH_HEADERS)
        assert "phase7-sec-token" not in info.text
        redacted = redact_sensitive_fields(
            None,
            "info",
            {"authorization": f"Bearer {secret_key}", "api_key": secret_key},
        )
        assert redacted["authorization"] == "[REDACTED]"
        assert redacted["api_key"] == "[REDACTED]"

        # 3. Malformed payloads rejected cleanly with structured 422 IvyError.
        malformed = client.post(
            "/v1/tasks",
            headers=AUTH_HEADERS,
            json={"schema_version": "9.9.9", "prompt": "", "unexpected": True},
        )
        assert malformed.status_code == 422
        assert malformed.json()["code"] == "validation_error"

        # 4. Unauthorized tool calls & shell prohibitions.
        client.put(
            "/v1/permissions",
            headers=AUTH_HEADERS,
            json=_perms(file_write=True).model_dump(mode="json"),
        )
        for bad_tool in ("shell.exec", "bash.run", "powershell.invoke", "os.system", "eval"):
            res = client.post(
                "/v1/tools/execute",
                headers=AUTH_HEADERS,
                json={"tool_name": bad_tool, "arguments": {"cmd": "whoami"}},
            )
            assert res.json()["tool_result"]["status"] == "blocked_by_policy"
            assert res.json()["tool_result"]["error"]["code"] == "policy_blocked"

        # 5. Path traversal & unsafe file operations.
        for bad_path in (
            "../outside.txt",
            "../../Windows/System32/drivers/etc/hosts",
            "/etc/passwd",
            "C:\\Windows\\win.ini",
            "\\\\server\\share\\file.txt",
            "bad\x00name.txt",
        ):
            r_path = client.post(
                "/v1/tools/execute",
                headers=AUTH_HEADERS,
                json={
                    "tool_name": "filesystem.write_file",
                    "arguments": {"relative_path": bad_path, "content": "x"},
                },
            )
            assert r_path.json()["tool_result"]["status"] == "blocked_by_policy"
            assert r_path.json()["tool_result"]["error"]["code"] == "policy_blocked"

        # Unsafe URL schemes blocked.
        for bad_url in ("file:///etc/passwd", "javascript:alert(1)", "data:text/html,<h1>x</h1>"):
            r_url = client.post(
                "/v1/tools/execute",
                headers=AUTH_HEADERS,
                json={"tool_name": "browser.open_url", "arguments": {"url": bad_url}},
            )
            assert r_url.json()["tool_result"]["status"] == "blocked_by_policy"
            assert r_url.json()["tool_result"]["error"]["code"] == "policy_blocked"

        # Recursive directory deletion blocked.
        (workspace / "folder_protect").mkdir(parents=True, exist_ok=True)
        r_del_dir = client.post(
            "/v1/tools/execute",
            headers=AUTH_HEADERS,
            json={
                "tool_name": "filesystem.delete_file",
                "arguments": {"relative_path": "folder_protect"},
                "approval_granted": True,
            },
        )
        assert r_del_dir.json()["tool_result"]["status"] == "blocked_by_policy"

        # 6. Permission bypass attempt: revoke FILE_WRITE and attempt write.
        client.put(
            "/v1/permissions",
            headers=AUTH_HEADERS,
            json=_perms(file_write=False).model_dump(mode="json"),
        )
        denied_write = client.post(
            "/v1/tools/execute",
            headers=AUTH_HEADERS,
            json={
                "tool_name": "filesystem.write_file",
                "arguments": {"relative_path": "x.txt", "content": "nope"},
            },
        )
        assert denied_write.json()["tool_result"]["error"]["code"] == "permission_denied"


def test_reliability_unbounded_retries_duplicates_ws_disconnect_and_permission_revocation(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "rel.db"
    settings = RuntimeSettings(
        env="test",
        ipc_token=SecretStr("phase7-sec-token"),
        sqlite_path=db_path,
        automation_workspace_root=tmp_path / "workspace",
    )
    app = create_app(settings)
    messaging = LocalSandboxMessagingAdapter()
    app.state.tool_registry._messaging = messaging

    # Always-failing desktop adapter verifies bounded retries (never unbounded loop).
    attempts = {"count": 0}
    orig_get_win = app.state.tool_registry._desktop.get_active_window

    async def failing_active_window() -> dict[str, Any]:
        attempts["count"] += 1
        raise RuntimeError("Simulated desktop crash")

    app.state.tool_registry._desktop.get_active_window = failing_active_window

    with TestClient(app) as client:
        client.put(
            "/v1/permissions",
            headers=AUTH_HEADERS,
            json=_perms().model_dump(mode="json"),
        )
        t_fail = client.post(
            "/v1/tasks",
            headers=AUTH_HEADERS,
            json={
                "schema_version": "1.0.0",
                "prompt": "Read the active window title",
                "locale": "en-IN",
                "priority": "normal",
            },
        ).json()["task_id"]
        for _ in range(60):
            st = client.get(f"/v1/tasks/{t_fail}", headers=AUTH_HEADERS).json()
            if st["status"] == "failed":
                break
            time.sleep(0.025)
        assert st["status"] == "failed"
        assert attempts["count"] <= 2

        # Duplicate external action prevention across repeated calls and restarted app.
        res1 = client.post(
            "/v1/tools/execute",
            headers=AUTH_HEADERS,
            json={
                "tool_name": "messaging.send_message",
                "arguments": {"recipient": "qa@example.com", "body": "Once only"},
                "approval_granted": True,
                "idempotency_key": "idem_phase7_unique_1",
            },
        ).json()["tool_result"]
        assert res1["status"] == "succeeded"
        assert len(messaging.sent_messages) == 1

        res2 = client.post(
            "/v1/tools/execute",
            headers=AUTH_HEADERS,
            json={
                "tool_name": "messaging.send_message",
                "arguments": {"recipient": "qa@example.com", "body": "Once only"},
                "approval_granted": True,
                "idempotency_key": "idem_phase7_unique_1",
            },
        ).json()["tool_result"]
        assert res2["status"] == "succeeded"
        assert len(messaging.sent_messages) == 1

        # WebSocket disconnect/reconnect cleanly unsubscribes without breaking runtime.
        with client.websocket_connect(f"/v1/tasks/{t_fail}/events", headers=AUTH_HEADERS) as ws:
            msg = ws.receive_text()
            assert t_fail in msg
        # Reconnect immediately.
        with client.websocket_connect(f"/v1/tasks/{t_fail}/events", headers=AUTH_HEADERS) as ws2:
            msg2 = ws2.receive_text()
            assert t_fail in msg2

        # Mid-session OS permission revocation via emergency stop blocks all subsequent calls.
        client.post("/v1/emergency-stop", headers=AUTH_HEADERS, json={"reason": "Revoke all"})
        blocked = client.post(
            "/v1/tools/execute",
            headers=AUTH_HEADERS,
            json={"tool_name": "filesystem.list_directory", "arguments": {}},
        )
        assert blocked.json()["tool_result"]["error"]["code"] == ErrorCode.EMERGENCY_STOP.value

    _ = orig_get_win

    # Restart runtime pointing to the same SQLite DB: idempotency ledger STILL prevents duplicates!
    app_restarted = create_app(settings)
    messaging2 = LocalSandboxMessagingAdapter()
    app_restarted.state.tool_registry._messaging = messaging2
    with TestClient(app_restarted) as client2:
        client2.put(
            "/v1/permissions",
            headers=AUTH_HEADERS,
            json=_perms().model_dump(mode="json"),
        )
        replay_after_restart = client2.post(
            "/v1/tools/execute",
            headers=AUTH_HEADERS,
            json={
                "tool_name": "messaging.send_message",
                "arguments": {"recipient": "qa@example.com", "body": "Once only"},
                "approval_granted": True,
                "idempotency_key": "idem_phase7_unique_1",
            },
        ).json()["tool_result"]
        assert replay_after_restart["status"] == "succeeded"
        assert len(messaging2.sent_messages) == 0
