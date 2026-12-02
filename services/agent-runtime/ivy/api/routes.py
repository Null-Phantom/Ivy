"""Authenticated FastAPI HTTP and WebSocket endpoints for Ivy's local runtime."""

from __future__ import annotations

import asyncio
import sys
import time
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import structlog
from fastapi import APIRouter, Query, Request, WebSocket, WebSocketDisconnect
from ivy_contracts import (
    SCHEMA_VERSION,
    AppEventEnvelope,
    ApprovalDecision,
    CreateTaskRequest,
    DesktopPlatform,
    EmergencyStopSource,
    EmergencyStopTriggeredEvent,
    ErrorCode,
    LocaleCode,
    MemoryCategory,
    MemoryEntry,
    MemorySettings,
    PermissionEntry,
    PermissionGrantState,
    PermissionScope,
    PermissionSnapshot,
    PermissionSnapshotEvent,
    ProviderId,
    RuntimeCapabilities,
    RuntimeHealth,
    RuntimeHealthState,
    Task,
    TaskUpdatedEvent,
    ToolCall,
    ToolResult,
    ToolSpecSummary,
    VoiceGender,
    VoiceMetrics,
    VoiceProviderKind,
    VoiceSession,
    VoiceSessionUpdatedEvent,
)
from pydantic import BaseModel, Field

from ivy import __version__
from ivy.core.errors import IvyRuntimeException
from ivy.memory.manager import MemoryManager
from ivy.observability.metrics import RuntimeMetricsSnapshot, RuntimeObservability
from ivy.orchestration.task_manager import TaskManager
from ivy.policies.engine import PolicyDecision, PolicyEngine
from ivy.providers.registry import ProviderRegistry
from ivy.security.auth import AuthDep, authenticate_websocket
from ivy.tools import ToolRegistry
from ivy.updates.manager import UpdateManager, UpdatePolicy, UpdateStatus
from ivy.voice.session_manager import VoiceSessionManager

logger = structlog.get_logger(__name__)

router = APIRouter()


class RuntimeInfoResponse(BaseModel):
    schema_version: str
    version: str
    environment: str
    channel: str
    debug_endpoints_enabled: bool
    python_version: str
    host_bound: str
    emergency_stop_active: bool
    store_audio_debug: bool
    store_screenshots: bool


class UpdateCheckBody(BaseModel):
    manifest_url: str | None = None
    public_key_b64: str | None = None


class UpdateInstallBody(BaseModel):
    user_confirmed: bool = False


class CancelTaskBody(BaseModel):
    reason: str = "Cancelled by user"


class PolicyEvaluationRequest(BaseModel):
    tool_call: ToolCall
    permissions: PermissionSnapshot


class PolicyEvaluationResponse(BaseModel):
    decision: str
    reason: str
    error_code: str | None = None


class EmergencyStopBody(BaseModel):
    reason: str = "User triggered emergency stop"


class EmergencyStopStatusResponse(BaseModel):
    emergency_stop_active: bool
    updated_at: datetime


class SyncProviderCredentialsBody(BaseModel):
    credentials: dict[ProviderId, str | None]


class VoiceConfigureBody(BaseModel):
    locale: LocaleCode | None = None
    voice_gender: VoiceGender | None = None
    provider: VoiceProviderKind | None = None
    wake_word_enabled: bool | None = None
    wake_word_phrase: str | None = Field(default=None, min_length=1, max_length=64)
    volume: int | None = Field(default=None, ge=0, le=100)
    retain_transcripts: bool | None = None
    input_device_id: str | None = None
    output_device_id: str | None = None


class VoiceStartBody(BaseModel):
    wake_listening: bool = False


class VoiceMuteBody(BaseModel):
    muted: bool


class VoiceInterruptBody(BaseModel):
    reason: str = "User interrupted speech"


class VoiceTextTurnBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class ExecuteToolBody(BaseModel):
    tool_name: str = Field(min_length=1, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
    task_id: str | None = None
    approval_granted: bool = False
    approved_payload_hash: str | None = None
    idempotency_key: str | None = None
    timeout_ms: int | None = Field(default=None, ge=100, le=300000)


class ToolExecutionResponse(BaseModel):
    tool_call: ToolCall
    tool_result: ToolResult


class MemoryCreateBody(BaseModel):
    category: MemoryCategory
    memory_key: str = Field(min_length=1, max_length=128)
    content: str = Field(min_length=1, max_length=4000)
    source: str = Field(default="user", min_length=1, max_length=64)
    user_confirmed: bool = True
    metadata: dict[str, Any] | None = None
    ttl_seconds: int | None = Field(default=None, ge=1, le=86_400)


class MemoryUpdateBody(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=4000)
    memory_key: str | None = Field(default=None, min_length=1, max_length=128)
    user_confirmed: bool | None = None


class MemorySettingsBody(BaseModel):
    memory_enabled: bool | None = None
    capture_conversation_history: bool | None = None
    capture_task_history: bool | None = None


class PauseTaskBody(BaseModel):
    reason: str = "Paused by user"


class CheckpointSummaryResponse(BaseModel):
    checkpoint_id: str
    task_id: str
    step_index: int
    lifecycle_state: str
    created_at: str


def default_permission_snapshot(emergency_stop_active: bool) -> PermissionSnapshot:
    now = datetime.now(UTC)
    if sys.platform == "darwin":
        platform = DesktopPlatform.MACOS
    elif sys.platform.startswith("win"):
        platform = DesktopPlatform.WINDOWS
    else:
        platform = DesktopPlatform.LINUX

    return PermissionSnapshot(
        schema_version=SCHEMA_VERSION,
        platform=platform,
        entries=[
            PermissionEntry(
                scope=scope,
                os_state=PermissionGrantState.PROMPT,
                user_enabled=False,
                active_now=False,
                reason="Managed by desktop host; awaiting live OS snapshot sync.",
                updated_at=now,
            )
            for scope in PermissionScope
        ],
        emergency_stop_active=emergency_stop_active,
        captured_at=now,
    )


@router.get("/v1/health", response_model=RuntimeHealth, dependencies=[AuthDep])
async def health_check(request: Request) -> RuntimeHealth:
    started_monotonic: float = request.app.state.started_monotonic
    uptime_ms = max(0, int((time.monotonic() - started_monotonic) * 1000))
    settings = request.app.state.settings
    bound_port: int = request.app.state.bound_port
    emergency_active = bool(request.app.state.emergency_stop_active)

    return RuntimeHealth(
        schema_version=SCHEMA_VERSION,
        status=RuntimeHealthState.DEGRADED if emergency_active else RuntimeHealthState.OK,
        service="ivy-agent-runtime",
        version=__version__,
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        host_bound="127.0.0.1",
        port=bound_port if bound_port > 0 else settings.runtime_port,
        uptime_ms=uptime_ms,
        emergency_stop_active=emergency_active,
        checked_at=datetime.now(UTC),
    )


@router.get("/v1/runtime/info", response_model=RuntimeInfoResponse, dependencies=[AuthDep])
async def runtime_info(request: Request) -> RuntimeInfoResponse:
    settings = request.app.state.settings
    return RuntimeInfoResponse(
        schema_version=SCHEMA_VERSION,
        version=__version__,
        environment=settings.env,
        channel=settings.app_channel,
        debug_endpoints_enabled=settings.debug_endpoints_enabled,
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        host_bound=settings.runtime_host,
        emergency_stop_active=bool(request.app.state.emergency_stop_active),
        store_audio_debug=settings.store_audio_debug,
        store_screenshots=settings.store_screenshots,
    )


@router.get("/v1/capabilities", response_model=RuntimeCapabilities, dependencies=[AuthDep])
async def get_capabilities(request: Request) -> RuntimeCapabilities:
    registry: ProviderRegistry = request.app.state.provider_registry
    voice_manager: VoiceSessionManager = request.app.state.voice_manager
    snapshot: PermissionSnapshot | None = request.app.state.permission_snapshot
    emergency = bool(request.app.state.emergency_stop_active)
    statuses = registry.statuses()
    voice_ready = any(s.configured for s in statuses)
    _ = voice_manager

    browser_ready = not emergency
    desktop_ready = False
    if snapshot is not None:
        browser_entry = next(
            (e for e in snapshot.entries if e.scope == PermissionScope.BROWSER_AUTOMATION),
            None,
        )
        browser_ready = (
            not emergency
            and browser_entry is not None
            and browser_entry.user_enabled
            and browser_entry.os_state == PermissionGrantState.GRANTED
        )
        desktop_ready = not emergency and any(
            e.scope
            in (
                PermissionScope.ACCESSIBILITY,
                PermissionScope.DESKTOP_AUTOMATION,
                PermissionScope.APPLICATION_LAUNCH,
            )
            and e.user_enabled
            and e.os_state == PermissionGrantState.GRANTED
            for e in snapshot.entries
        )

    return RuntimeCapabilities(
        schema_version=SCHEMA_VERSION,
        phase="phase-6",
        ai_planner_enabled=True,
        voice_pipeline_enabled=voice_ready,
        browser_automation_enabled=browser_ready,
        desktop_automation_enabled=desktop_ready,
        supported_locales=list(LocaleCode),
        providers=statuses,
        captured_at=datetime.now(UTC),
    )


@router.get("/v1/tools", response_model=list[ToolSpecSummary], dependencies=[AuthDep])
async def list_registered_tools(request: Request) -> list[ToolSpecSummary]:
    tool_registry: ToolRegistry = request.app.state.tool_registry
    return tool_registry.list_specs()


@router.post("/v1/tools/execute", response_model=ToolExecutionResponse, dependencies=[AuthDep])
async def execute_tool(body: ExecuteToolBody, request: Request) -> ToolExecutionResponse:
    tool_registry: ToolRegistry = request.app.state.tool_registry
    permissions = await get_permissions(request)
    tool_call, tool_result = await tool_registry.execute(
        tool_name=body.tool_name,
        arguments=body.arguments,
        permissions=permissions,
        task_id=body.task_id,
        approval_granted=body.approval_granted,
        approved_payload_hash=body.approved_payload_hash,
        idempotency_key=body.idempotency_key,
        timeout_ms=body.timeout_ms,
    )
    return ToolExecutionResponse(tool_call=tool_call, tool_result=tool_result)


@router.get("/v1/permissions", response_model=PermissionSnapshot, dependencies=[AuthDep])
async def get_permissions(request: Request) -> PermissionSnapshot:
    snapshot: PermissionSnapshot | None = request.app.state.permission_snapshot
    emergency = bool(request.app.state.emergency_stop_active)
    if snapshot is None:
        return default_permission_snapshot(emergency)
    return snapshot.model_copy(update={"emergency_stop_active": emergency})


@router.put("/v1/permissions", response_model=PermissionSnapshot, dependencies=[AuthDep])
async def sync_permissions(
    snapshot: PermissionSnapshot,
    request: Request,
) -> PermissionSnapshot:
    request.app.state.permission_snapshot = snapshot
    request.app.state.emergency_stop_active = snapshot.emergency_stop_active
    await request.app.state.event_bus.publish(
        PermissionSnapshotEvent(event_type="permission.snapshot", snapshot=snapshot)
    )
    return snapshot


@router.post("/v1/providers/sync", dependencies=[AuthDep])
async def sync_providers(
    body: SyncProviderCredentialsBody,
    request: Request,
) -> dict[str, object]:
    registry: ProviderRegistry = request.app.state.provider_registry
    registry.sync_from_host(body.credentials)
    return {"providers": [s.model_dump(mode="json") for s in registry.statuses()]}


@router.post("/v1/tasks", response_model=Task, status_code=201, dependencies=[AuthDep])
async def create_task(
    body: CreateTaskRequest,
    request: Request,
    require_approval: bool = Query(default=False),
    force_llm_provider: bool = Query(default=False),
) -> Task:
    manager: TaskManager = request.app.state.task_manager
    return await manager.create_task(
        body,
        require_approval=require_approval,
        emergency_stop_active=bool(request.app.state.emergency_stop_active),
        force_llm_provider=force_llm_provider,
    )


@router.get("/v1/tasks", response_model=list[Task], dependencies=[AuthDep])
async def list_tasks(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[Task]:
    manager: TaskManager = request.app.state.task_manager
    return await manager.list_tasks(limit=limit)


@router.get("/v1/tasks/{task_id}", response_model=Task, dependencies=[AuthDep])
async def get_task(task_id: str, request: Request) -> Task:
    manager: TaskManager = request.app.state.task_manager
    return await manager.get_task(task_id)


@router.post("/v1/tasks/{task_id}/cancel", response_model=Task, dependencies=[AuthDep])
async def cancel_task(
    task_id: str,
    request: Request,
    body: CancelTaskBody | None = None,
) -> Task:
    manager: TaskManager = request.app.state.task_manager
    reason = body.reason if body else "Cancelled by user"
    return await manager.cancel_task(task_id, reason=reason)


@router.post("/v1/tasks/{task_id}/approval", response_model=Task, dependencies=[AuthDep])
async def submit_approval(
    task_id: str,
    decision: ApprovalDecision,
    request: Request,
) -> Task:
    manager: TaskManager = request.app.state.task_manager
    return await manager.submit_approval(task_id, decision)


@router.post("/v1/tasks/{task_id}/pause", response_model=Task, dependencies=[AuthDep])
async def pause_task(
    task_id: str,
    request: Request,
    body: PauseTaskBody | None = None,
) -> Task:
    manager: TaskManager = request.app.state.task_manager
    reason = body.reason if body else "Paused by user"
    return await manager.pause_task(task_id, reason=reason)


@router.post("/v1/tasks/{task_id}/resume", response_model=Task, dependencies=[AuthDep])
async def resume_task(task_id: str, request: Request) -> Task:
    manager: TaskManager = request.app.state.task_manager
    return await manager.resume_task(task_id)


@router.get(
    "/v1/tasks/{task_id}/checkpoints",
    response_model=list[CheckpointSummaryResponse],
    dependencies=[AuthDep],
)
async def list_task_checkpoints(task_id: str, request: Request) -> list[CheckpointSummaryResponse]:
    manager: TaskManager = request.app.state.task_manager
    records = await manager.list_checkpoints(task_id)
    return [
        CheckpointSummaryResponse(
            checkpoint_id=r.checkpoint_id,
            task_id=r.task_id,
            step_index=r.step_index,
            lifecycle_state=r.lifecycle_state,
            created_at=r.created_at,
        )
        for r in records
    ]


@router.get("/v1/memory", response_model=list[MemoryEntry], dependencies=[AuthDep])
async def list_memory(
    request: Request,
    category: MemoryCategory | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[MemoryEntry]:
    mm: MemoryManager = request.app.state.memory_manager
    return await mm.list_memories(category=category, limit=limit)


@router.post("/v1/memory", response_model=MemoryEntry, status_code=201, dependencies=[AuthDep])
async def create_memory(body: MemoryCreateBody, request: Request) -> MemoryEntry:
    mm: MemoryManager = request.app.state.memory_manager
    entry = await mm.put_memory(
        category=body.category,
        memory_key=body.memory_key,
        content=body.content,
        source=body.source,
        user_confirmed=body.user_confirmed,
        metadata=body.metadata,
        ttl_seconds=body.ttl_seconds,
        automatic=False,
    )
    if entry is None:
        raise IvyRuntimeException(
            ErrorCode.POLICY_BLOCKED,
            "Memory entry was not stored.",
            http_status=400,
        )
    return entry


@router.patch("/v1/memory/{memory_id}", response_model=MemoryEntry, dependencies=[AuthDep])
async def update_memory(
    memory_id: str,
    body: MemoryUpdateBody,
    request: Request,
) -> MemoryEntry:
    mm: MemoryManager = request.app.state.memory_manager
    return await mm.update_memory(
        memory_id,
        content=body.content,
        memory_key=body.memory_key,
        user_confirmed=body.user_confirmed,
    )


@router.delete("/v1/memory/{memory_id}", dependencies=[AuthDep])
async def delete_memory(memory_id: str, request: Request) -> dict[str, bool]:
    mm: MemoryManager = request.app.state.memory_manager
    deleted = await mm.delete_memory(memory_id)
    if not deleted:
        raise IvyRuntimeException(
            ErrorCode.VALIDATION_ERROR,
            f"Memory entry '{memory_id}' was not found.",
            http_status=404,
        )
    return {"deleted": True}


@router.post("/v1/memory/clear-conversations", dependencies=[AuthDep])
async def clear_memory_conversations(request: Request) -> dict[str, int]:
    mm: MemoryManager = request.app.state.memory_manager
    cleared = await mm.clear_conversation_history()
    return {"cleared_count": cleared}


@router.get("/v1/memory/settings", response_model=MemorySettings, dependencies=[AuthDep])
async def get_memory_settings(request: Request) -> MemorySettings:
    mm: MemoryManager = request.app.state.memory_manager
    return await mm.get_settings()


@router.put("/v1/memory/settings", response_model=MemorySettings, dependencies=[AuthDep])
async def update_memory_settings(
    body: MemorySettingsBody,
    request: Request,
) -> MemorySettings:
    mm: MemoryManager = request.app.state.memory_manager
    return await mm.update_settings(
        memory_enabled=body.memory_enabled,
        capture_conversation_history=body.capture_conversation_history,
        capture_task_history=body.capture_task_history,
    )


@router.get(
    "/v1/observability/metrics",
    response_model=RuntimeMetricsSnapshot,
    dependencies=[AuthDep],
)
async def get_observability_metrics(request: Request) -> RuntimeMetricsSnapshot:
    obs: RuntimeObservability = request.app.state.observability
    return obs.snapshot()


@router.get("/v1/observability/diagnostics", dependencies=[AuthDep])
async def get_observability_diagnostics(request: Request) -> dict[str, Any]:
    obs: RuntimeObservability = request.app.state.observability
    settings = request.app.state.settings
    return obs.diagnostics_bundle(
        extra={
            "host_bound": settings.runtime_host,
            "port": request.app.state.bound_port,
            "emergency_stop_active": bool(request.app.state.emergency_stop_active),
        }
    )


@router.get("/v1/updates/status", response_model=UpdateStatus, dependencies=[AuthDep])
async def get_update_status(request: Request) -> UpdateStatus:
    um: UpdateManager = request.app.state.update_manager
    return um.status()


@router.put("/v1/updates/policy", response_model=UpdateStatus, dependencies=[AuthDep])
async def set_update_policy(body: UpdatePolicy, request: Request) -> UpdateStatus:
    um: UpdateManager = request.app.state.update_manager
    return um.update_policy(body)


@router.post("/v1/updates/check", response_model=UpdateStatus, dependencies=[AuthDep])
async def check_for_updates(
    request: Request,
    body: UpdateCheckBody | None = None,
) -> UpdateStatus:
    um: UpdateManager = request.app.state.update_manager
    return await um.check_for_updates(
        manifest_url=body.manifest_url if body else None,
        public_key_b64=body.public_key_b64 if body else None,
    )


@router.post("/v1/updates/download", response_model=UpdateStatus, dependencies=[AuthDep])
async def download_update(request: Request) -> UpdateStatus:
    um: UpdateManager = request.app.state.update_manager
    return await um.download_update()


@router.post("/v1/updates/install", response_model=UpdateStatus, dependencies=[AuthDep])
async def install_update(body: UpdateInstallBody, request: Request) -> UpdateStatus:
    um: UpdateManager = request.app.state.update_manager
    return await um.install_update(user_confirmed=body.user_confirmed)


@router.websocket("/v1/tasks/{task_id}/events")
async def stream_task_events(websocket: WebSocket, task_id: str) -> None:
    if not await authenticate_websocket(websocket):
        return

    await websocket.accept()
    manager: TaskManager = websocket.app.state.task_manager
    event_bus = websocket.app.state.event_bus
    queue = event_bus.subscribe()

    try:
        try:
            current_task = await manager.get_task(task_id)
            snapshot_env = AppEventEnvelope(
                schema_version=SCHEMA_VERSION,
                event_id=f"evt_{uuid4().hex}",
                sequence=0,
                correlation_id=task_id,
                emitted_at=datetime.now(UTC),
                payload=TaskUpdatedEvent(event_type="task.updated", task=current_task),
            )
            await websocket.send_text(snapshot_env.model_dump_json())
        except IvyRuntimeException as exc:
            logger.debug("ws_initial_task_unavailable", task_id=task_id, code=exc.code)

        while True:
            try:
                envelope = await asyncio.wait_for(queue.get(), timeout=20.0)
                if envelope.correlation_id in (None, task_id):
                    await websocket.send_text(envelope.model_dump_json())
            except TimeoutError:
                await websocket.send_json({"type": "heartbeat", "task_id": task_id})
    except WebSocketDisconnect:
        pass
    finally:
        event_bus.unsubscribe(queue)


@router.post(
    "/v1/policies/evaluate",
    response_model=PolicyEvaluationResponse,
    dependencies=[AuthDep],
)
async def evaluate_policy(
    body: PolicyEvaluationRequest,
    request: Request,
) -> PolicyEvaluationResponse:
    engine: PolicyEngine = request.app.state.policy_engine
    effective_permissions = body.permissions.model_copy(
        update={
            "emergency_stop_active": bool(
                body.permissions.emergency_stop_active or request.app.state.emergency_stop_active
            )
        }
    )
    result: PolicyDecision = engine.evaluate(body.tool_call, effective_permissions)
    return PolicyEvaluationResponse(
        decision=result.decision,
        reason=result.reason,
        error_code=result.error_code.value if result.error_code else None,
    )


@router.post(
    "/v1/emergency-stop",
    response_model=EmergencyStopStatusResponse,
    dependencies=[AuthDep],
)
async def trigger_emergency_stop(
    body: EmergencyStopBody,
    request: Request,
) -> EmergencyStopStatusResponse:
    request.app.state.emergency_stop_active = True
    manager: TaskManager = request.app.state.task_manager
    voice_manager: VoiceSessionManager = request.app.state.voice_manager
    tool_registry: ToolRegistry = request.app.state.tool_registry
    await voice_manager.set_muted(True)
    await tool_registry.emergency_stop()
    await manager.cancel_all(reason=body.reason)
    await request.app.state.event_bus.publish(
        EmergencyStopTriggeredEvent(
            event_type="security.emergency_stop",
            reason=body.reason,
            triggered_by=EmergencyStopSource.USER,
        )
    )
    return EmergencyStopStatusResponse(
        emergency_stop_active=True,
        updated_at=datetime.now(UTC),
    )


@router.post(
    "/v1/emergency-stop/reset",
    response_model=EmergencyStopStatusResponse,
    dependencies=[AuthDep],
)
async def reset_emergency_stop(request: Request) -> EmergencyStopStatusResponse:
    request.app.state.emergency_stop_active = False
    return EmergencyStopStatusResponse(
        emergency_stop_active=False,
        updated_at=datetime.now(UTC),
    )


@router.get("/v1/voice/session", response_model=VoiceSession, dependencies=[AuthDep])
async def get_voice_session(request: Request) -> VoiceSession:
    vm: VoiceSessionManager = request.app.state.voice_manager
    return vm.current_session()


@router.get("/v1/voice/metrics", response_model=VoiceMetrics, dependencies=[AuthDep])
async def get_voice_metrics(request: Request) -> VoiceMetrics:
    vm: VoiceSessionManager = request.app.state.voice_manager
    return vm.current_metrics()


@router.post("/v1/voice/configure", response_model=VoiceSession, dependencies=[AuthDep])
async def configure_voice(body: VoiceConfigureBody, request: Request) -> VoiceSession:
    vm: VoiceSessionManager = request.app.state.voice_manager
    return await vm.configure(
        locale=body.locale,
        voice_gender=body.voice_gender,
        provider=body.provider,
        wake_word_enabled=body.wake_word_enabled,
        wake_word_phrase=body.wake_word_phrase,
        volume=body.volume,
        retain_transcripts=body.retain_transcripts,
        input_device_id=body.input_device_id,
        output_device_id=body.output_device_id,
    )


@router.post("/v1/voice/start", response_model=VoiceSession, dependencies=[AuthDep])
async def start_voice(body: VoiceStartBody, request: Request) -> VoiceSession:
    if bool(request.app.state.emergency_stop_active):
        raise IvyRuntimeException(
            ErrorCode.EMERGENCY_STOP,
            "Emergency stop is active; microphone capture cannot be started.",
            http_status=409,
        )
    vm: VoiceSessionManager = request.app.state.voice_manager
    return await vm.start_session(wake_listening=body.wake_listening)


@router.post("/v1/voice/stop", response_model=VoiceSession, dependencies=[AuthDep])
async def stop_voice(request: Request) -> VoiceSession:
    vm: VoiceSessionManager = request.app.state.voice_manager
    return await vm.stop_session()


@router.post("/v1/voice/mute", response_model=VoiceSession, dependencies=[AuthDep])
async def mute_voice(body: VoiceMuteBody, request: Request) -> VoiceSession:
    vm: VoiceSessionManager = request.app.state.voice_manager
    return await vm.set_muted(body.muted)


@router.post("/v1/voice/interrupt", response_model=VoiceSession, dependencies=[AuthDep])
async def interrupt_voice(body: VoiceInterruptBody, request: Request) -> VoiceSession:
    vm: VoiceSessionManager = request.app.state.voice_manager
    return await vm.interrupt(reason=body.reason)


@router.post("/v1/voice/text-turn", response_model=VoiceSession, dependencies=[AuthDep])
async def voice_text_turn(body: VoiceTextTurnBody, request: Request) -> VoiceSession:
    if bool(request.app.state.emergency_stop_active):
        raise IvyRuntimeException(
            ErrorCode.EMERGENCY_STOP,
            "Emergency stop is active; voice turns are suspended.",
            http_status=409,
        )
    vm: VoiceSessionManager = request.app.state.voice_manager
    return await vm.submit_text_turn(body.text)


@router.post("/v1/voice/transcripts/clear", dependencies=[AuthDep])
async def clear_voice_transcripts(request: Request) -> dict[str, bool]:
    vm: VoiceSessionManager = request.app.state.voice_manager
    vm.clear_transcripts()
    return {"cleared": True}


@router.websocket("/v1/voice/events")
async def stream_voice_events(websocket: WebSocket) -> None:
    if not await authenticate_websocket(websocket):
        return
    await websocket.accept()
    vm: VoiceSessionManager = websocket.app.state.voice_manager
    event_bus = websocket.app.state.event_bus
    queue = event_bus.subscribe()
    try:
        initial_env = AppEventEnvelope(
            schema_version=SCHEMA_VERSION,
            event_id=f"evt_{uuid4().hex}",
            sequence=0,
            correlation_id=vm.current_session().session_id,
            emitted_at=datetime.now(UTC),
            payload=VoiceSessionUpdatedEvent(
                event_type="voice.session_updated", session=vm.current_session()
            ),
        )
        await websocket.send_text(initial_env.model_dump_json())

        while True:
            try:
                envelope = await asyncio.wait_for(queue.get(), timeout=20.0)
                if envelope.payload.event_type.startswith("voice.") or (
                    envelope.payload.event_type == "security.emergency_stop"
                ):
                    await websocket.send_text(envelope.model_dump_json())
            except TimeoutError:
                await websocket.send_json({"type": "heartbeat"})
    except WebSocketDisconnect:
        pass
    finally:
        event_bus.unsubscribe(queue)


@router.websocket("/v1/voice/audio")
async def voice_audio_stream(websocket: WebSocket) -> None:
    if not await authenticate_websocket(websocket):
        return
    await websocket.accept()
    vm: VoiceSessionManager = websocket.app.state.voice_manager
    audio_q = vm.subscribe_audio_output()

    async def forward_outbound() -> None:
        while True:
            chunk = await audio_q.get()
            if chunk.is_final and not chunk.pcm16:
                await websocket.send_json({"type": "audio_end"})
            elif chunk.pcm16:
                await websocket.send_bytes(chunk.pcm16)

    outbound_task = asyncio.create_task(forward_outbound())
    try:
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            raw_bytes = msg.get("bytes")
            if isinstance(raw_bytes, bytes) and raw_bytes:
                await vm.ingest_pcm16_frame(raw_bytes)
            elif isinstance(msg.get("text"), str):
                text_data = msg["text"]
                if text_data == "interrupt":
                    await vm.interrupt(reason="Audio socket interrupt")
    except WebSocketDisconnect:
        pass
    finally:
        outbound_task.cancel()
        vm.unsubscribe_audio_output(audio_q)
