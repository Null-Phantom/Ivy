"""Phase 7 Performance Benchmarking & Quality Gate Verification (P50 / P95)."""

from __future__ import annotations

import asyncio
import functools
import http.server
import json
import math
import socketserver
import struct
import threading
import time
import tracemalloc
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from ivy_contracts import (
    SCHEMA_VERSION,
    DesktopPlatform,
    LocaleCode,
    PermissionEntry,
    PermissionGrantState,
    PermissionScope,
    PermissionSnapshot,
    TaskStatus,
)
from pydantic import SecretStr

from ivy.agent.models import AgentLifecycleState
from ivy.core.config import RuntimeSettings
from ivy.main import create_app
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

AUTH_HEADERS = {"Authorization": "Bearer phase7-perf-token"}
METRICS_OUT = Path(__file__).resolve().parents[3] / "docs" / "qa" / "performance-metrics.json"


def _percentile(samples: list[float], pct: float) -> float:
    ordered = sorted(samples)
    if not ordered:
        return 0.0
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 3)


def _perms() -> PermissionSnapshot:
    now = datetime.now(UTC)
    return PermissionSnapshot(
        schema_version=SCHEMA_VERSION,
        platform=DesktopPlatform.WINDOWS,
        emergency_stop_active=False,
        captured_at=now,
        entries=[
            PermissionEntry(
                scope=scope,
                os_state=PermissionGrantState.GRANTED,
                user_enabled=True,
                active_now=True,
                reason="Perf test",
                updated_at=now,
            )
            for scope in PermissionScope
        ],
    )


class FastWakeEngine(WakeWordEngine):
    @property
    def engine_id(self) -> str:
        return "perf_wake"

    @property
    def sample_rate(self) -> int:
        return 16_000

    @property
    def frame_length(self) -> int:
        return 512

    def process_frame(self, pcm16: bytes) -> WakeWordDetection | None:
        _ = pcm16
        return WakeWordDetection(
            keyword="Hey Ivy",
            confidence=0.99,
            latency_ms=1.0,
            engine="perf_wake",
        )

    def close(self) -> None:
        return None


class FastRecognizer(SpeechRecognizer):
    @property
    def provider_name(self) -> str:
        return "perf_stt"

    async def transcribe(
        self, pcm16: bytes, *, sample_rate: int = 16000, locale_hint: LocaleCode = LocaleCode.EN_IN
    ) -> TranscriptResult:
        return TranscriptResult(
            text="Check workspace",
            detected_locale=locale_hint,
            latency_ms=1.0,
            provider="perf_stt",
        )


class FastResponder(ConversationalResponder):
    @property
    def provider_name(self) -> str:
        return "perf_llm"

    async def generate_reply(
        self, user_text: str, *, history: list[dict[str, str]], profile: VoiceProfile
    ) -> tuple[str, float]:
        return "Workspace ready.", 1.5


class FastSynthesizer(SpeechSynthesizer):
    @property
    def provider_name(self) -> str:
        return "perf_tts"

    async def synthesize_stream(
        self, text: str, *, profile: VoiceProfile
    ) -> AsyncIterator[AudioChunk]:
        yield AudioChunk(
            pcm16=struct.pack("<160h", *([250] * 160)),
            sample_rate=16000,
            sequence=0,
            is_final=True,
        )


def test_phase7_performance_p50_p95_and_memory_gates(tmp_path: Path) -> None:
    tracemalloc.start()
    start_samples_ms: list[float] = []
    ipc_health_ms: list[float] = []
    fast_path_ms: list[float] = []
    langgraph_plan_ms: list[float] = []
    recovery_ms: list[float] = []
    wake_ms: list[float] = []
    voice_first_response_ms: list[float] = []

    # 1. Runtime startup latency (create_app + TestClient lifespan).
    for idx in range(5):
        t0 = time.perf_counter()
        settings = RuntimeSettings(
            env="test",
            ipc_token=SecretStr("phase7-perf-token"),
            sqlite_path=tmp_path / f"perf_start_{idx}.db",
            automation_workspace_root=tmp_path / f"ws_{idx}",
        )
        app_inst = create_app(settings)
        with TestClient(app_inst) as c:
            res = c.get("/v1/health", headers=AUTH_HEADERS)
            assert res.status_code == 200
        start_samples_ms.append((time.perf_counter() - t0) * 1000.0)

    main_settings = RuntimeSettings(
        env="test",
        ipc_token=SecretStr("phase7-perf-token"),
        sqlite_path=tmp_path / "perf_main.db",
        automation_workspace_root=tmp_path / "ws_main",
    )
    app = create_app(main_settings)
    app.state.voice_manager = VoiceSessionManager(
        app.state.event_bus,
        app.state.provider_registry,
        recognizer=FastRecognizer(),
        responder=FastResponder(),
        synthesizer=FastSynthesizer(),
        wake_engine_factory=lambda *args, **kwargs: (FastWakeEngine(), None),
    )

    with TestClient(app) as client:
        client.put(
            "/v1/permissions",
            headers=AUTH_HEADERS,
            json=_perms().model_dump(mode="json"),
        )

        # 2. IPC responsiveness (/v1/health).
        for _ in range(25):
            t0 = time.perf_counter()
            r = client.get("/v1/health", headers=AUTH_HEADERS)
            assert r.status_code == 200
            ipc_health_ms.append((time.perf_counter() - t0) * 1000.0)

        # 3. Fast-path task completion latency.
        for idx in range(10):
            t0 = time.perf_counter()
            created = client.post(
                "/v1/tasks",
                headers=AUTH_HEADERS,
                json={
                    "schema_version": "1.0.0",
                    "prompt": f"Create a folder named perf_dir_{idx}",
                    "locale": "en-IN",
                    "priority": "normal",
                },
            )
            task_id = created.json()["task_id"]
            while True:
                st = client.get(f"/v1/tasks/{task_id}", headers=AUTH_HEADERS).json()
                if st["status"] == "completed":
                    break
                time.sleep(0.005)
            fast_path_ms.append((time.perf_counter() - t0) * 1000.0)

        # 4. LangGraph planned task completion latency.
        for idx in range(8):
            t0 = time.perf_counter()
            created = client.post(
                "/v1/tasks",
                headers=AUTH_HEADERS,
                json={
                    "schema_version": "1.0.0",
                    "prompt": f"Prepare a message to qa{idx}@example.com saying 'Ready'",
                    "locale": "en-IN",
                    "priority": "normal",
                },
            )
            task_id = created.json()["task_id"]
            while True:
                st = client.get(f"/v1/tasks/{task_id}", headers=AUTH_HEADERS).json()
                if st["status"] == "completed":
                    break
                time.sleep(0.005)
            langgraph_plan_ms.append((time.perf_counter() - t0) * 1000.0)

            # Measure checkpoint pause/resume recovery latency on same task.
            t_rec = time.perf_counter()
            snap = asyncio.run(
                app.state.orchestrator.checkpointer.load_latest_agent_snapshot(task_id)
            )
            assert snap is not None
            paused = snap.model_copy(
                update={
                    "lifecycle_state": AgentLifecycleState.PAUSED,
                    "final_status": AgentLifecycleState.PAUSED,
                }
            )
            asyncio.run(
                app.state.orchestrator.checkpointer.save_agent_snapshot(paused, step_index=1)
            )
            orig = asyncio.run(app.state.db.get_task(task_id))
            assert orig is not None
            asyncio.run(
                app.state.db.upsert_task(orig.model_copy(update={"status": TaskStatus.PAUSED}))
            )
            resumed = client.post(f"/v1/tasks/{task_id}/resume", headers=AUTH_HEADERS)
            assert resumed.status_code == 200
            assert resumed.json()["status"] == "completed"
            recovery_ms.append((time.perf_counter() - t_rec) * 1000.0)

        # 5. Wake-word & voice first-response latency.
        vm: VoiceSessionManager = app.state.voice_manager
        asyncio.run(vm.configure(wake_word_enabled=True))
        wake_pcm = struct.pack("<512h", *([400] * 512))
        for _ in range(10):
            asyncio.run(vm.start_session(wake_listening=True))
            t0 = time.perf_counter()
            asyncio.run(vm.ingest_pcm16_frame(wake_pcm))
            wake_ms.append((time.perf_counter() - t0) * 1000.0)

            t_voice = time.perf_counter()
            client.post("/v1/voice/text-turn", headers=AUTH_HEADERS, json={"text": "Status?"})
            for _ in range(40):
                if vm.current_metrics().time_to_first_response_ms is not None:
                    break
                time.sleep(0.005)
            voice_first_response_ms.append((time.perf_counter() - t_voice) * 1000.0)
            asyncio.run(vm.stop_session())

        # 6. Browser automation latency (Playwright open + observe + fill).
        site_dir = tmp_path / "perf_site"
        site_dir.mkdir(parents=True, exist_ok=True)
        (site_dir / "index.html").write_text(
            "<html><head><title>Perf</title></head>"
            "<body><label for='q'>Q</label><input id='q' type='text'/></body></html>",
            encoding="utf-8",
        )
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(site_dir))

        class _Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
            allow_reuse_address = True

        server = _Srv(("127.0.0.1", 0), handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        browser_ms: list[float] = []
        try:
            for _ in range(3):
                t0 = time.perf_counter()
                open_res = client.post(
                    "/v1/tools/execute",
                    headers=AUTH_HEADERS,
                    json={
                        "tool_name": "browser.open_url",
                        "arguments": {"url": f"http://127.0.0.1:{port}/index.html"},
                    },
                )
                assert open_res.json()["tool_result"]["status"] == "succeeded"
                obs_res = client.post(
                    "/v1/tools/execute",
                    headers=AUTH_HEADERS,
                    json={"tool_name": "browser.observe_page", "arguments": {}},
                )
                assert obs_res.json()["tool_result"]["status"] == "succeeded"
                browser_ms.append((time.perf_counter() - t0) * 1000.0)
        finally:
            asyncio.run(app.state.tool_registry.emergency_stop())
            server.shutdown()
            server.server_close()

    current_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    report: dict[str, Any] = {
        "measured_at": datetime.now(UTC).isoformat(),
        "memory": {
            "current_mib": round(current_mem / (1024 * 1024), 3),
            "peak_mib": round(peak_mem / (1024 * 1024), 3),
        },
        "latencies_ms": {
            "app_startup": {
                "p50": _percentile(start_samples_ms, 50),
                "p95": _percentile(start_samples_ms, 95),
            },
            "ipc_health": {
                "p50": _percentile(ipc_health_ms, 50),
                "p95": _percentile(ipc_health_ms, 95),
            },
            "fast_path_task": {
                "p50": _percentile(fast_path_ms, 50),
                "p95": _percentile(fast_path_ms, 95),
            },
            "langgraph_planned_task": {
                "p50": _percentile(langgraph_plan_ms, 50),
                "p95": _percentile(langgraph_plan_ms, 95),
            },
            "checkpoint_recovery": {
                "p50": _percentile(recovery_ms, 50),
                "p95": _percentile(recovery_ms, 95),
            },
            "wake_word_detection": {
                "p50": _percentile(wake_ms, 50),
                "p95": _percentile(wake_ms, 95),
            },
            "voice_first_response": {
                "p50": _percentile(voice_first_response_ms, 50),
                "p95": _percentile(voice_first_response_ms, 95),
            },
            "browser_open_and_observe": {
                "p50": _percentile(browser_ms, 50),
                "p95": _percentile(browser_ms, 95),
            },
        },
    }

    METRICS_OUT.parent.mkdir(parents=True, exist_ok=True)
    METRICS_OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Enforce measurable quality gates on real test hardware.
    assert report["latencies_ms"]["ipc_health"]["p95"] < 100.0
    assert report["latencies_ms"]["fast_path_task"]["p95"] < 500.0
    assert report["latencies_ms"]["langgraph_planned_task"]["p95"] < 2000.0
    assert report["latencies_ms"]["checkpoint_recovery"]["p95"] < 500.0
    assert report["latencies_ms"]["wake_word_detection"]["p95"] < 50.0
    assert report["latencies_ms"]["voice_first_response"]["p95"] < 500.0
    assert report["latencies_ms"]["browser_open_and_observe"]["p95"] < 5000.0
    assert report["memory"]["peak_mib"] < 256.0
