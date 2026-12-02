"""FastAPI application factory for the Ivy localhost agent runtime."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from ivy_contracts import ErrorCode, ErrorSeverity

from ivy import __version__
from ivy.api.routes import router
from ivy.core.config import RuntimeSettings
from ivy.core.errors import IvyRuntimeException
from ivy.events.bus import AppEventBus
from ivy.observability.logging import configure_logging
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
from ivy.voice.session_manager import VoiceSessionManager

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def create_app(settings: RuntimeSettings | None = None) -> FastAPI:
    """Create and configure the localhost-bound, bearer-authenticated FastAPI app."""
    resolved_settings = settings or RuntimeSettings()
    configure_logging(resolved_settings.log_level)

    db = SqliteDatabase(resolved_settings.sqlite_path, MIGRATIONS_DIR)
    event_bus = AppEventBus()
    provider_registry = ProviderRegistry()
    policy_engine = PolicyEngine()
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
        docs_url=None if resolved_settings.env == "production" else "/docs",
        redoc_url=None,
        lifespan=lifespan,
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
