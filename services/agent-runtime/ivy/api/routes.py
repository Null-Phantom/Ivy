"""Authenticated FastAPI HTTP and WebSocket endpoints for Ivy's local runtime."""

from __future__ import annotations

import asyncio
import sys
import time
from datetime import UTC, datetime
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
    LocaleCode,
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
)
from pydantic import BaseModel

from ivy import __version__
from ivy.core.errors import IvyRuntimeException
from ivy.orchestration.task_manager import TaskManager
from ivy.policies.engine import PolicyDecision, PolicyEngine
from ivy.providers.registry import ProviderRegistry
from ivy.security.auth import AuthDep, authenticate_websocket

logger = structlog.get_logger(__name__)

router = APIRouter()


class RuntimeInfoResponse(BaseModel):
    schema_version: str
    version: str
    python_version: str
    host_bound: str
    emergency_stop_active: bool
    store_audio_debug: bool
    store_screenshots: bool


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


def _default_permission_snapshot(emergency_stop_active: bool) -> PermissionSnapshot:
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
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        host_bound=settings.runtime_host,
        emergency_stop_active=bool(request.app.state.emergency_stop_active),
        store_audio_debug=settings.store_audio_debug,
        store_screenshots=settings.store_screenshots,
    )


@router.get("/v1/capabilities", response_model=RuntimeCapabilities, dependencies=[AuthDep])
async def get_capabilities(request: Request) -> RuntimeCapabilities:
    registry: ProviderRegistry = request.app.state.provider_registry
    return RuntimeCapabilities(
        schema_version=SCHEMA_VERSION,
        phase="phase-2",
        ai_planner_enabled=False,
        voice_pipeline_enabled=False,
        browser_automation_enabled=False,
        desktop_automation_enabled=False,
        supported_locales=list(LocaleCode),
        providers=registry.statuses(),
        captured_at=datetime.now(UTC),
    )


@router.get("/v1/permissions", response_model=PermissionSnapshot, dependencies=[AuthDep])
async def get_permissions(request: Request) -> PermissionSnapshot:
    snapshot: PermissionSnapshot | None = request.app.state.permission_snapshot
    emergency = bool(request.app.state.emergency_stop_active)
    if snapshot is None:
        return _default_permission_snapshot(emergency)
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
) -> Task:
    manager: TaskManager = request.app.state.task_manager
    return await manager.create_task(
        body,
        require_approval=require_approval,
        emergency_stop_active=bool(request.app.state.emergency_stop_active),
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
