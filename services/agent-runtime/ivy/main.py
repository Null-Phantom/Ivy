"""FastAPI application factory for the Ivy localhost agent runtime."""

from __future__ import annotations

import platform
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from ivy_contracts import ErrorCode, ErrorSeverity, PermissionSnapshot

from ivy import __version__
from ivy.agent.graph import IvyAgentOrchestrator
from ivy.api.routes import default_permission_snapshot, router
from ivy.core.config import RuntimeSettings
from ivy.core.errors import IvyRuntimeException
from ivy.events.bus import AppEventBus
from ivy.memory.manager import MemoryManager
from ivy.observability.logging import configure_logging
from ivy.observability.metrics import RuntimeObservability
from ivy.orchestration.task_manager import TaskManager
from ivy.persistence.sqlite import SqliteDatabase
from ivy.policies.engine import PolicyEngine
from ivy.providers.registry import ProviderRegistry
from ivy.tools import (
    HostBridgeClient,
    PlaywrightBrowserManager,
    ScopedFilesystemAdapter,
    ToolRegistry,
)
from ivy.updates.manager import UpdateManager, UpdatePolicy
from ivy.voice.session_manager import VoiceSessionManager

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def _detect_platform_target() -> str:
    machine = platform.machine().lower()
    arch = "aarch64" if machine in ("arm64", "aarch64") else "x86_64"
    if sys.platform.startswith("win"):
        return f"windows-{arch}"
    if sys.platform == "darwin":
        return f"macos-{arch}"
    return f"linux-{arch}"


def create_app(settings: RuntimeSettings | None = None) -> FastAPI:
    """Create and configure the localhost-bound, bearer-authenticated FastAPI app."""
    resolved_settings = settings or RuntimeSettings()
    configure_logging(resolved_settings.log_level)

    db = SqliteDatabase(resolved_settings.sqlite_path, MIGRATIONS_DIR)
    event_bus = AppEventBus()
    provider_registry = ProviderRegistry()
    policy_engine = PolicyEngine()
    memory_manager = MemoryManager(db)
    observability = RuntimeObservability(
        app_version=__version__,
        environment=resolved_settings.env,
        channel=resolved_settings.app_channel,
        diagnostics_dir=resolved_settings.diagnostics_dir,
        telemetry_enabled=resolved_settings.telemetry_enabled,
    )
    update_channel = "staging" if resolved_settings.app_channel == "staging" else "stable"
    update_manager = UpdateManager(
        current_version=__version__,
        platform_target=_detect_platform_target(),
        cache_dir=resolved_settings.updates_cache_dir,
        manifest_url=resolved_settings.update_manifest_url,
        public_key_b64=resolved_settings.update_public_key_b64,
        policy=UpdatePolicy(channel=update_channel),
    )
    task_manager = TaskManager(db, event_bus)
    voice_manager = VoiceSessionManager(event_bus, provider_registry)
    desktop_client = HostBridgeClient(
        resolved_settings.host_bridge_url,
        resolved_settings.host_bridge_token.get_secret_value(),
    )
    browser_manager = PlaywrightBrowserManager(resolved_settings.automation_workspace_root)
    filesystem_adapter = ScopedFilesystemAdapter(resolved_settings.automation_workspace_root)
    tool_registry = ToolRegistry(
        policy_engine=policy_engine,
        event_bus=event_bus,
        desktop=desktop_client,
        browser=browser_manager,
        filesystem=filesystem_adapter,
        memory_manager=memory_manager,
        db=db,
    )
    orchestrator = IvyAgentOrchestrator(
        db=db,
        event_bus=event_bus,
        tools=tool_registry,
        policy_engine=policy_engine,
        provider_registry=provider_registry,
        memory_manager=memory_manager,
        observability=observability,
    )

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        await db.initialize()
        yield
        await voice_manager.stop_session()
        await tool_registry.emergency_stop()
        await task_manager.cancel_all("Runtime shutting down cleanly")

    application = FastAPI(
        title="Ivy Agent Runtime",
        version=__version__,
        docs_url="/docs" if resolved_settings.debug_endpoints_enabled else None,
        openapi_url="/openapi.json" if resolved_settings.debug_endpoints_enabled else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    async def get_live_permissions() -> PermissionSnapshot:
        snapshot: PermissionSnapshot | None = application.state.permission_snapshot
        emergency = bool(application.state.emergency_stop_active)
        if snapshot is None:
            return default_permission_snapshot(emergency)
        return snapshot.model_copy(update={"emergency_stop_active": emergency})

    task_manager.bind_runtime(
        orchestrator=orchestrator,
        permissions_provider=get_live_permissions,
    )

    application.state.settings = resolved_settings
    application.state.ipc_token = resolved_settings.ipc_token.get_secret_value()
    application.state.started_monotonic = time.monotonic()
    application.state.bound_port = resolved_settings.runtime_port
    application.state.emergency_stop_active = False
    application.state.permission_snapshot = None
    application.state.policy_engine = policy_engine
    application.state.provider_registry = provider_registry
    application.state.event_bus = event_bus
    application.state.db = db
    application.state.memory_manager = memory_manager
    application.state.observability = observability
    application.state.update_manager = update_manager
    application.state.orchestrator = orchestrator
    application.state.task_manager = task_manager
    application.state.voice_manager = voice_manager
    application.state.tool_registry = tool_registry

    @application.exception_handler(IvyRuntimeException)
    async def handle_ivy_exception(_request: Request, exc: IvyRuntimeException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content=exc.to_contract().model_dump(mode="json"),
        )

    @application.exception_handler(RequestValidationError)
    async def handle_validation_exception(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        wrapped = IvyRuntimeException(
            ErrorCode.VALIDATION_ERROR,
            "Request payload failed contract validation.",
            severity=ErrorSeverity.WARNING,
            http_status=422,
            details={"error_count": len(exc.errors())},
        )
        return JSONResponse(
            status_code=422,
            content=wrapped.to_contract().model_dump(mode="json"),
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_exception(_request: Request, exc: Exception) -> JSONResponse:
        observability.record_crash(component="fastapi", exc=exc)
        wrapped = IvyRuntimeException(
            ErrorCode.INTERNAL_ERROR,
            "An unexpected internal error occurred in the agent runtime.",
            severity=ErrorSeverity.CRITICAL,
            http_status=500,
            details={"exception_type": type(exc).__name__},
        )
        return JSONResponse(
            status_code=500,
            content=wrapped.to_contract().model_dump(mode="json"),
        )

    application.include_router(router)
    return application


app = create_app()
