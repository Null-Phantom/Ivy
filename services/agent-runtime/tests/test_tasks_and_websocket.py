"""Task API, cancellation, approval workflow, and authenticated WebSocket tests."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from ivy_contracts import AppEventEnvelope
from pydantic import SecretStr
from starlette.websockets import WebSocketDisconnect

from ivy.core.config import RuntimeSettings
from ivy.main import create_app

TEST_TOKEN = "task-websocket-test-token-64chars"
AUTH_HEADERS = {"Authorization": f"Bearer {TEST_TOKEN}"}


def test_task_lifecycle_approval_and_cancellation(tmp_path: Path) -> None:
    settings = RuntimeSettings(
        env="test",
        sqlite_path=tmp_path / "tasks.db",
        ipc_token=SecretStr(TEST_TOKEN),
    )
    app = create_app(settings)

    with TestClient(app) as client:
        # 1. Create standard task and wait briefly for completion
        created = client.post(
            "/v1/tasks",
            json={
                "schema_version": "1.0.0",
                "prompt": "Check runtime readiness",
                "locale": "en-IN",
                "priority": "normal",
                "session_id": None,
            },
            headers=AUTH_HEADERS,
        )
        assert created.status_code == 201
        task_id = created.json()["task_id"]

        final_status = "queued"
        for _ in range(25):
            fetched = client.get(f"/v1/tasks/{task_id}", headers=AUTH_HEADERS)
            assert fetched.status_code == 200
            final_status = fetched.json()["status"]
            if final_status == "completed":
                break
            time.sleep(0.02)
        assert final_status == "completed"

        # 2. Create gated task and stream WebSocket events while approving
        gated = client.post(
            "/v1/tasks?require_approval=true",
            json={
                "schema_version": "1.0.0",
                "prompt": "Gated action check",
                "locale": "en-IN",
                "priority": "high",
                "session_id": None,
            },
            headers=AUTH_HEADERS,
        )
        assert gated.status_code == 201
        gated_id = gated.json()["task_id"]

        approval_id: str | None = None
        with client.websocket_connect(f"/v1/tasks/{gated_id}/events", headers=AUTH_HEADERS) as ws:
            for _ in range(10):
                msg = ws.receive_text()
                env = AppEventEnvelope.model_validate_json(msg)
                if env.payload.event_type == "approval.requested":
                    approval_id = env.payload.approval.approval_id
                    break

            assert approval_id is not None

            approved = client.post(
                f"/v1/tasks/{gated_id}/approval",
                json={
                    "schema_version": "1.0.0",
                    "approval_id": approval_id,
                    "outcome": "approved",
                    "decided_by": "user",
                    "reason": "Verified in test",
                    "decided_at": datetime.now(UTC).isoformat(),
                },
                headers=AUTH_HEADERS,
            )
            assert approved.status_code == 200
            assert approved.json()["status"] == "completed"

            saw_completed = False
            for _ in range(5):
                raw = ws.receive_text()
                env = AppEventEnvelope.model_validate_json(raw)
                if (
                    env.payload.event_type == "task.updated"
                    and env.payload.task.status == "completed"
                ):
                    saw_completed = True
                    break
            assert saw_completed

        # 3. Cancel an awaiting task
        to_cancel = client.post(
            "/v1/tasks?require_approval=true",
            json={
                "schema_version": "1.0.0",
                "prompt": "Task to cancel",
                "locale": "hi-Latn",
                "priority": "low",
                "session_id": None,
            },
            headers=AUTH_HEADERS,
        )
        cancel_id = to_cancel.json()["task_id"]
        time.sleep(0.05)
        cancelled = client.post(
            f"/v1/tasks/{cancel_id}/cancel",
            json={"reason": "No longer needed"},
            headers=AUTH_HEADERS,
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"

        # 4. Unknown task returns structured 404 IvyError
        missing = client.get("/v1/tasks/task_missing_999", headers=AUTH_HEADERS)
        assert missing.status_code == 404
        assert missing.json()["code"] == "validation_error"


def test_websocket_rejects_unauthenticated_connections(tmp_path: Path) -> None:
    settings = RuntimeSettings(
        env="test",
        sqlite_path=tmp_path / "ws_auth.db",
        ipc_token=SecretStr(TEST_TOKEN),
    )
    app = create_app(settings)

    with TestClient(app) as client:
        with (
            pytest.raises(WebSocketDisconnect) as exc_info,
            client.websocket_connect("/v1/tasks/task_any/events"),
        ):
            pass
        assert exc_info.value.code == 1008

        with (
            pytest.raises(WebSocketDisconnect) as exc_info_bad,
            client.websocket_connect(
                "/v1/tasks/task_any/events",
                headers={"Authorization": json.dumps({"bad": "header"})},
            ),
        ):
            pass
        assert exc_info_bad.value.code == 1008
