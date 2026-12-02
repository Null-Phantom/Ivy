"""Phase 7 End-to-End Integration Suite covering all 20 required product workflows."""

from __future__ import annotations

import asyncio
import functools
import http.server
import socketserver
import struct
import threading
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from ivy_contracts import (
    SCHEMA_VERSION,
    ApprovalOutcome,
    DesktopPlatform,
    LocaleCode,
    PermissionEntry,
    PermissionGrantState,
    PermissionScope,
    PermissionSnapshot,
    TaskStatus,
    VoiceSessionState,
)
from pydantic import SecretStr

from ivy.agent.models import AgentLifecycleState
from ivy.core.config import RuntimeSettings
from ivy.main import create_app
from ivy.providers.llm import (
    IntentUnderstanding,
    LLMProvider,
    PlannedToolStep,
    PlannerInput,
    PlannerResponse,
    UnavailableLLMProvider,
)
from ivy.tools.desktop_client import DesktopHostAdapter
from ivy.tools.messaging import LocalSandboxMessagingAdapter
from ivy.voice.providers import (
    AudioChunk,
    ConversationalResponder,
    SpeechRecognizer,
    SpeechSynthesizer,
    TranscriptResult,
    VoiceProfile,
)
from ivy.voice.session_manager import VoiceSessionManager
from ivy.voice.wake_word import WakeWordDetection, WakeWordEngine

AUTH_HEADERS = {"Authorization": "Bearer test-phase7-token"}


def _permissions(
    *,
    microphone: bool = True,
    accessibility: bool = True,
    browser: bool = True,
    file_write: bool = True,
    app_launch: bool = True,
) -> PermissionSnapshot:
    now = datetime.now(UTC)
    flags = {
        PermissionScope.MICROPHONE: microphone,
        PermissionScope.ACCESSIBILITY: accessibility,
        PermissionScope.BROWSER_AUTOMATION: browser,
        PermissionScope.FILE_WRITE: file_write,
        PermissionScope.APPLICATION_LAUNCH: app_launch,
    }
    return PermissionSnapshot(
        schema_version=SCHEMA_VERSION,
        platform=DesktopPlatform.WINDOWS,
        emergency_stop_active=False,
        captured_at=now,
        entries=[
            PermissionEntry(
                scope=scope,
                os_state=(
                    PermissionGrantState.GRANTED
                    if flags.get(scope, True)
                    else PermissionGrantState.DENIED
                ),
                user_enabled=flags.get(scope, True),
                active_now=flags.get(scope, True),
                reason="Phase 7 E2E grant",
                updated_at=now,
            )
            for scope in PermissionScope
        ],
    )


class E2EDesktopAdapter(DesktopHostAdapter):
    def __init__(self) -> None:
        self.active_app = "Explorer"
        self.active_title = "Explorer — IVY"
        self.open_windows = ["Explorer"]

    async def get_active_window(self) -> dict[str, Any]:
        return {
            "window_id": "hwnd_101",
            "app_name": self.active_app,
            "process_name": f"{self.active_app}.exe",
            "pid": 1010,
            "title": self.active_title,
            "bounds": {"x": 0.0, "y": 0.0, "width": 1280.0, "height": 720.0},
            "is_focused": True,
        }

    async def list_windows(self) -> list[dict[str, Any]]:
        return [
            {
                "window_id": f"hwnd_{i}",
                "app_name": w,
                "process_name": f"{w}.exe",
                "pid": 1000 + i,
                "title": f"{w} Main",
                "bounds": None,
                "is_focused": w == self.active_app,
            }
            for i, w in enumerate(self.open_windows, start=1)
        ]

    async def focus_window(self, app_name_or_id: str) -> dict[str, Any]:
        self.active_app = app_name_or_id
        self.active_title = f"{app_name_or_id} Main"
        return await self.get_active_window()

    async def open_application(self, app_id: str) -> dict[str, Any]:
        label = "Chrome" if app_id == "chrome" else app_id.capitalize()
        if label not in self.open_windows:
            self.open_windows.append(label)
        self.active_app = label
        self.active_title = f"{label} — New Tab"
        return {"app_id": app_id, "launched": True, "platform": "windows", "detail": label}

    async def close_application(self, app_id: str) -> dict[str, Any]:
        self.open_windows = [w for w in self.open_windows if w.lower() != app_id.lower()]
        return {"app_id": app_id, "launched": False, "platform": "windows", "detail": "Closed"}

    async def capture_screen(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "width": 1280,
            "height": 720,
            "mime_type": "image/png",
            "base64_png": "iVBORw0KGgo=",
            "persisted": False,
            "captured_at": datetime.now(UTC).isoformat(),
        }

    async def find_elements(self, query: dict[str, Any]) -> list[dict[str, Any]]:
        return []

    async def click_element(self, query: dict[str, Any]) -> dict[str, Any]:
        return {"element_id": "btn_1", "role": "Button", "name": "OK"}

    async def type_text(self, text: str) -> dict[str, Any]:
        return {"typed": True, "char_count": len(text)}

    async def press_key(self, key: str, modifiers: list[str]) -> dict[str, Any]:
        return {"pressed": True, "key": key, "modifiers": modifiers}

    async def mouse_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        return {"performed": True, **payload}


class MultilingualVoiceResponder(ConversationalResponder):
    @property
    def provider_name(self) -> str:
        return "test_multilingual"

    async def generate_reply(
        self,
        user_text: str,
        *,
        history: list[dict[str, str]],
        profile: VoiceProfile,
    ) -> tuple[str, float]:
        if profile.locale == LocaleCode.HI_IN:
            return "नमस्ते, मैं आपकी सहायता के लिए तैयार हूँ।", 12.0
        if profile.locale == LocaleCode.HI_LATN:
            return "Haan bilkul, main abhi aapka task check karti hoon.", 11.0
        return "Hello! I am ready to assist with your workspace.", 10.0


class SlowStreamSynthesizer(SpeechSynthesizer):
    @property
    def provider_name(self) -> str:
        return "test_tts"

    async def synthesize_stream(
        self, text: str, *, profile: VoiceProfile
    ) -> AsyncIterator[AudioChunk]:
        pcm = struct.pack("<320h", *([400] * 320))
        for seq in range(5):
            await asyncio.sleep(0.03)
            yield AudioChunk(pcm16=pcm, sample_rate=16000, sequence=seq, is_final=(seq == 4))


class StubRecognizer(SpeechRecognizer):
    @property
    def provider_name(self) -> str:
        return "test_stt"

    async def transcribe(
        self, pcm16: bytes, *, sample_rate: int = 16000, locale_hint: LocaleCode = LocaleCode.EN_IN
    ) -> TranscriptResult:
        return TranscriptResult(
            text="Hello Ivy",
            detected_locale=locale_hint,
            latency_ms=8.0,
            provider="test_stt",
        )


class TriggerOnSecondFrameWake(WakeWordEngine):
    def __init__(self) -> None:
        self.calls = 0

    @property
    def engine_id(self) -> str:
        return "test_porcupine_wake"

    @property
    def sample_rate(self) -> int:
        return 16_000

    @property
    def frame_length(self) -> int:
        return 512

    def process_frame(self, pcm16: bytes) -> WakeWordDetection | None:
        _ = pcm16
        self.calls += 1
        if self.calls >= 2:
            return WakeWordDetection(
                keyword="Hey Ivy",
                confidence=0.98,
                latency_ms=4.2,
                engine="test_porcupine_wake",
            )
        return None

    def close(self) -> None:
        return None


def _wait_task(client: TestClient, task_id: str, target: set[str]) -> dict[str, Any]:
    for _ in range(100):
        resp = client.get(f"/v1/tasks/{task_id}", headers=AUTH_HEADERS)
        assert resp.status_code == 200
        data: dict[str, Any] = resp.json()
        if data["status"] in target:
            return data
        time.sleep(0.025)
    raise AssertionError(f"Task {task_id} did not reach {target}")


def _start_local_site(tmp_path: Path) -> tuple[Any, int]:
    site_dir = tmp_path / "e2e_site"
    site_dir.mkdir(parents=True, exist_ok=True)
    (site_dir / "index.html").write_text(
        """<!doctype html>
<html lang="en">
  <head><title>Ivy E2E Local Form & Search</title></head>
  <body>
    <form
      id="draft-form"
      onsubmit="document.getElementById('submitted').textContent='YES'; return false;"
    >
      <label for="note">Project Note</label>
      <input id="note" type="text" />
      <button type="submit">Submit</button>
    </form>
    <div id="submitted">NO</div>
  </body>
</html>""",
        encoding="utf-8",
    )
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(site_dir))

    class _Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
        allow_reuse_address = True

    server = _Srv(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def test_e2e_scenarios_1_to_14_and_18_to_20(tmp_path: Path) -> None:
    """Covers Scenarios 1-14 and 18-20 in an integrated runtime session."""
    server, port = _start_local_site(tmp_path)
    settings = RuntimeSettings(
        env="test",
        ipc_token=SecretStr("test-phase7-token"),
        sqlite_path=tmp_path / "e2e.db",
        automation_workspace_root=tmp_path / "workspace",
    )
    app = create_app(settings)
    desktop = E2EDesktopAdapter()
    messaging = LocalSandboxMessagingAdapter()
    app.state.tool_registry._desktop = desktop
    app.state.tool_registry._messaging = messaging
    app.state.voice_manager = VoiceSessionManager(
        app.state.event_bus,
        app.state.provider_registry,
        recognizer=StubRecognizer(),
        responder=MultilingualVoiceResponder(),
        synthesizer=SlowStreamSynthesizer(),
        wake_engine_factory=lambda *args, **kwargs: (TriggerOnSecondFrameWake(), None),
    )

    try:
        with TestClient(app) as client:
            # Scenario 1: Start Ivy and verify health & capabilities.
            health = client.get("/v1/health", headers=AUTH_HEADERS)
            assert health.status_code == 200
            assert health.json()["status"] == "ok"
            caps = client.get("/v1/capabilities", headers=AUTH_HEADERS)
            assert caps.json()["phase"] == "phase-6"
            assert caps.json()["ai_planner_enabled"] is True

            # Sync full permissions.
            client.put(
                "/v1/permissions",
                headers=AUTH_HEADERS,
                json=_permissions().model_dump(mode="json"),
            )

            # Scenario 2: Activate Ivy through wake word.
            vm: VoiceSessionManager = app.state.voice_manager
            asyncio.run(vm.configure(wake_word_enabled=True))
            asyncio.run(vm.start_session(wake_listening=True))
            wake_frame = struct.pack("<512h", *([600] * 512))
            asyncio.run(vm.ingest_pcm16_frame(wake_frame))
            asyncio.run(vm.ingest_pcm16_frame(wake_frame))
            assert vm.current_session().state == VoiceSessionState.LISTENING

            # Scenarios 3, 4, 5: Speak in Hindi, Hinglish, and English.
            asyncio.run(vm.configure(retain_transcripts=True))
            for text, expected_locale in (
                ("नमस्ते आइवी, आज का प्लान बताओ", LocaleCode.HI_IN),
                ("Ivy aaj ka folder aur schedule check karo yaar", LocaleCode.HI_LATN),
                ("Hello Ivy, summarize my workspace status", LocaleCode.EN_IN),
            ):
                resp = client.post(
                    "/v1/voice/text-turn",
                    headers=AUTH_HEADERS,
                    json={"text": text},
                )
                assert resp.status_code == 200
                time.sleep(0.25)
                transcripts = vm.transcripts()
                assert any(t.detected_locale == expected_locale for t in transcripts)

            # Scenario 13: Interrupt Ivy while speaking.
            asyncio.run(vm.configure(retain_transcripts=True))
            client.post(
                "/v1/voice/text-turn",
                headers=AUTH_HEADERS,
                json={"text": "Tell me a status update"},
            )
            time.sleep(0.05)
            interrupted = client.post(
                "/v1/voice/interrupt",
                headers=AUTH_HEADERS,
                json={"reason": "User interrupted speech"},
            )
            assert interrupted.status_code == 200
            assert interrupted.json()["state"] in ("interrupted", "listening")

            # Scenario 6: Ask Ivy to open Chrome.
            t_chrome = client.post(
                "/v1/tasks",
                headers=AUTH_HEADERS,
                json={
                    "schema_version": "1.0.0",
                    "prompt": "Open Chrome",
                    "locale": "en-IN",
                    "priority": "normal",
                },
            ).json()["task_id"]
            done_chrome = _wait_task(client, t_chrome, {"completed"})
            assert done_chrome["execution_mode"] == "fast_path"
            assert "Chrome" in desktop.open_windows

            # Scenario 7: Ask Ivy to search for information (local controlled search target).
            search_res = client.post(
                "/v1/tools/execute",
                headers=AUTH_HEADERS,
                json={
                    "tool_name": "browser.search",
                    "arguments": {
                        "query": "ivy desktop assistant",
                        "engine_base_url": f"http://127.0.0.1:{port}/index.html",
                    },
                },
            )
            assert search_res.status_code == 200
            assert search_res.json()["tool_result"]["status"] == "succeeded"

            # Scenario 8: Ask Ivy to create a folder.
            t_dir = client.post(
                "/v1/tasks",
                headers=AUTH_HEADERS,
                json={
                    "schema_version": "1.0.0",
                    "prompt": "Create a folder named e2e_reports",
                    "locale": "en-IN",
                    "priority": "normal",
                },
            ).json()["task_id"]
            done_dir = _wait_task(client, t_dir, {"completed"})
            assert done_dir["status"] == "completed"
            assert (tmp_path / "workspace" / "e2e_reports").is_dir()

            # Scenario 9: Ask Ivy to inspect a supported active window.
            t_win = client.post(
                "/v1/tasks",
                headers=AUTH_HEADERS,
                json={
                    "schema_version": "1.0.0",
                    "prompt": "Read the active window title",
                    "locale": "en-IN",
                    "priority": "normal",
                },
            ).json()["task_id"]
            done_win = _wait_task(client, t_win, {"completed"})
            assert "Chrome" in (done_win["result_summary"] or "")

            # Scenario 10: Ask Ivy to fill a form without submitting.
            client.post(
                "/v1/tools/execute",
                headers=AUTH_HEADERS,
                json={
                    "tool_name": "browser.open_url",
                    "arguments": {"url": f"http://127.0.0.1:{port}/index.html"},
                },
            )
            fill_no_submit = client.post(
                "/v1/tools/execute",
                headers=AUTH_HEADERS,
                json={
                    "tool_name": "browser.fill_form",
                    "arguments": {
                        "fields": [{"label": "Project Note", "value": "Filled safely"}],
                        "submit_button_name": None,
                    },
                },
            ).json()["tool_result"]
            assert fill_no_submit["status"] == "succeeded"
            assert fill_no_submit["output"]["all_fields_verified"] is True
            assert fill_no_submit["output"]["submitted"] is False

            # Scenario 11: Ask Ivy to prepare a message (draft without sending).
            t_prep = client.post(
                "/v1/tasks",
                headers=AUTH_HEADERS,
                json={
                    "schema_version": "1.0.0",
                    "prompt": "Prepare a message to team@example.com saying 'Standup at 10'",
                    "locale": "en-IN",
                    "priority": "normal",
                },
            ).json()["task_id"]
            done_prep = _wait_task(client, t_prep, {"completed"})
            assert done_prep["status"] == "completed"
            assert len(messaging.drafts) == 1
            assert len(messaging.sent_messages) == 0

            # Scenario 12: Require confirmation before sending a message.
            t_send = client.post(
                "/v1/tasks",
                headers=AUTH_HEADERS,
                json={
                    "schema_version": "1.0.0",
                    "prompt": "Send a message to lead@example.com saying 'Release ready'",
                    "locale": "en-IN",
                    "priority": "high",
                },
            ).json()["task_id"]
            awaiting = _wait_task(client, t_send, {"awaiting_approval"})
            assert awaiting["approval_status"] == "pending"
            assert len(messaging.sent_messages) == 0
            pending = asyncio.run(app.state.db.get_pending_approval_for_task(t_send))
            assert pending is not None
            approved = client.post(
                f"/v1/tasks/{t_send}/approval",
                headers=AUTH_HEADERS,
                json={
                    "schema_version": "1.0.0",
                    "approval_id": pending.approval_id,
                    "outcome": ApprovalOutcome.APPROVED.value,
                    "decided_by": "user",
                    "reason": "Confirmed recipient and message",
                    "payload_hash": pending.payload_hash,
                    "decided_at": datetime.now(UTC).isoformat(),
                },
            )
            assert approved.json()["status"] == "completed"
            assert len(messaging.sent_messages) == 1

            # Scenario 14: Cancel an active task.
            t_cancel = client.post(
                "/v1/tasks?require_approval=true",
                headers=AUTH_HEADERS,
                json={
                    "schema_version": "1.0.0",
                    "prompt": "Wait for approval then cancel",
                    "locale": "en-IN",
                    "priority": "normal",
                },
            ).json()["task_id"]
            _wait_task(client, t_cancel, {"awaiting_approval"})
            cancelled = client.post(
                f"/v1/tasks/{t_cancel}/cancel",
                headers=AUTH_HEADERS,
                json={"reason": "E2E cancellation test"},
            )
            assert cancelled.json()["status"] == "cancelled"

            # Scenario 18: Handle an unavailable AI provider cleanly.
            app.state.orchestrator.set_llm_provider(UnavailableLLMProvider("AI key missing"))
            t_unavail = client.post(
                "/v1/tasks?force_llm_provider=true",
                headers=AUTH_HEADERS,
                json={
                    "schema_version": "1.0.0",
                    "prompt": "Analyze quarterly roadmap and draft checklist",
                    "locale": "en-IN",
                    "priority": "normal",
                },
            ).json()["task_id"]
            failed_unavail = _wait_task(client, t_unavail, {"failed"})
            assert failed_unavail["error"]["code"] == "provider_unavailable"
            app.state.orchestrator.set_llm_provider(None)

            # Scenario 19: Handle microphone permission denial.
            client.put(
                "/v1/permissions",
                headers=AUTH_HEADERS,
                json=_permissions(microphone=False).model_dump(mode="json"),
            )
            perms_now = client.get("/v1/permissions", headers=AUTH_HEADERS).json()
            mic_entry = next(e for e in perms_now["entries"] if e["scope"] == "microphone")
            assert mic_entry["os_state"] == "denied"
            assert mic_entry["active_now"] is False

            # Scenario 20: Handle accessibility permission denial.
            client.put(
                "/v1/permissions",
                headers=AUTH_HEADERS,
                json=_permissions(accessibility=False).model_dump(mode="json"),
            )
            t_a11y = client.post(
                "/v1/tasks",
                headers=AUTH_HEADERS,
                json={
                    "schema_version": "1.0.0",
                    "prompt": "Read the active window title",
                    "locale": "en-IN",
                    "priority": "normal",
                },
            ).json()["task_id"]
            blocked_a11y = _wait_task(client, t_a11y, {"failed"})
            assert blocked_a11y["error"]["code"] == "permission_denied"
    finally:
        asyncio.run(app.state.tool_registry.emergency_stop())
        server.shutdown()
        server.server_close()


def test_e2e_scenarios_15_16_17_recovery_and_checkpoint_resume(tmp_path: Path) -> None:
    """Covers Scenario 15 (browser failure), 16 (network failure), and 17 (checkpoint resume)."""
    db_path = tmp_path / "recovery_e2e.db"
    workspace = tmp_path / "workspace"
    settings = RuntimeSettings(
        env="test",
        ipc_token=SecretStr("test-phase7-token"),
        sqlite_path=db_path,
        automation_workspace_root=workspace,
    )

    # Scenario 15 & 16: Recover from transient browser/network failures via bounded retry.
    app = create_app(settings)
    original_open = app.state.tool_registry._browser.open_url
    flaky_calls = {"count": 0}

    async def flaky_open_url(url: str, **kwargs: Any) -> dict[str, Any]:
        flaky_calls["count"] += 1
        if flaky_calls["count"] == 1:
            raise ConnectionError("Simulated transient network/browser disconnect")
        res: dict[str, Any] = await original_open(url, **kwargs)
        return res

    server, port = _start_local_site(tmp_path)
    app.state.tool_registry._browser.open_url = flaky_open_url

    try:
        with TestClient(app) as client:
            client.put(
                "/v1/permissions",
                headers=AUTH_HEADERS,
                json=_permissions().model_dump(mode="json"),
            )
            t_flaky = client.post(
                "/v1/tasks",
                headers=AUTH_HEADERS,
                json={
                    "schema_version": "1.0.0",
                    "prompt": f"Open http://127.0.0.1:{port}/index.html",
                    "locale": "en-IN",
                    "priority": "normal",
                },
            ).json()["task_id"]
            recovered = _wait_task(client, t_flaky, {"completed"})
            assert recovered["status"] == "completed"
            assert flaky_calls["count"] == 2
    finally:
        server.shutdown()
        server.server_close()

    # Scenario 17: Resume a checkpointed task across a fresh app restart.
    class TwoStepApprovalPlanner(LLMProvider):
        @property
        def provider_name(self) -> str:
            return "two_step_resume"

        def is_available(self) -> bool:
            return True

        async def understand_and_plan(self, request: PlannerInput) -> PlannerResponse:
            return PlannerResponse(
                understanding=IntentUnderstanding(
                    goal="Create folder then write checkpoint file",
                    complexity="complex",
                    intent_kind="two_step",
                    locale=request.locale,
                ),
                steps=[
                    PlannedToolStep(
                        title="Create checkpoint folder",
                        tool_name="filesystem.create_directory",
                        arguments={"relative_path": "checkpoint_dir", "exist_ok": True},
                    ),
                    PlannedToolStep(
                        title="Write resumed file",
                        tool_name="filesystem.write_file",
                        arguments={
                            "relative_path": "checkpoint_dir/resumed.txt",
                            "content": "Resumed cleanly",
                        },
                    ),
                ],
            )

        async def summarize_outcome(self, **kwargs: Any) -> str:
            return "Resumed and verified: " + "; ".join(kwargs["step_summaries"])

    app_before_crash = create_app(settings)
    app_before_crash.state.orchestrator.set_llm_provider(TwoStepApprovalPlanner())
    with TestClient(app_before_crash) as client1:
        client1.put(
            "/v1/permissions",
            headers=AUTH_HEADERS,
            json=_permissions().model_dump(mode="json"),
        )
        t_resume = client1.post(
            "/v1/tasks",
            headers=AUTH_HEADERS,
            json={
                "schema_version": "1.0.0",
                "prompt": "Run two step workflow",
                "locale": "en-IN",
                "priority": "normal",
            },
        ).json()["task_id"]
        _wait_task(client1, t_resume, {"completed"})

    # Simulate an interrupted task checkpoint at step 1/2 and resume on a fresh app instance.
    snapshot = asyncio.run(
        app_before_crash.state.orchestrator.checkpointer.load_latest_agent_snapshot(t_resume)
    )
    assert snapshot is not None
    paused_mid_plan = snapshot.model_copy(
        update={
            "lifecycle_state": AgentLifecycleState.PAUSED,
            "final_status": AgentLifecycleState.PAUSED,
            "current_step_index": 1,
            "completed_steps": [snapshot.plan[0].step_id],
            "current_step": snapshot.plan[1],
            "verification_evidence": snapshot.verification_evidence[:1],
        }
    )
    (workspace / "checkpoint_dir" / "resumed.txt").unlink()
    asyncio.run(
        app_before_crash.state.orchestrator.checkpointer.save_agent_snapshot(
            paused_mid_plan, step_index=1
        )
    )
    orig_task = asyncio.run(app_before_crash.state.db.get_task(t_resume))
    assert orig_task is not None
    asyncio.run(
        app_before_crash.state.db.upsert_task(
            orig_task.model_copy(
                update={
                    "status": TaskStatus.PAUSED,
                    "completed_steps": [snapshot.plan[0].step_id],
                }
            )
        )
    )

    app_restarted = create_app(settings)
    with TestClient(app_restarted) as client2:
        client2.put(
            "/v1/permissions",
            headers=AUTH_HEADERS,
            json=_permissions().model_dump(mode="json"),
        )
        resumed = client2.post(f"/v1/tasks/{t_resume}/resume", headers=AUTH_HEADERS)
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "completed"
        assert len(resumed.json()["completed_steps"]) == 2
        assert (workspace / "checkpoint_dir" / "resumed.txt").read_text(encoding="utf-8") == (
            "Resumed cleanly"
        )
