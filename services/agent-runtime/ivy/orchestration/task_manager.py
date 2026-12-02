"""SQLite-backed task lifecycle, cancellation, approval handling, checkpoints, and streaming."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import uuid4

from ivy_contracts import (
    SCHEMA_VERSION,
    ApprovalDecision,
    CreateTaskRequest,
    ErrorCode,
    ErrorSeverity,
    PermissionSnapshot,
    Task,
    TaskStatus,
    TaskUpdatedEvent,
)

from ivy.agent.graph import IvyAgentOrchestrator
from ivy.agent.sanitization import UntrustedContentSource
from ivy.core.errors import IvyRuntimeException
from ivy.events.bus import AppEventBus
from ivy.persistence.sqlite import CheckpointRecord, SqliteDatabase

PermissionProvider = Callable[[], Awaitable[PermissionSnapshot]]


class TaskManager:
    """Coordinates persistent task state, Phase 6 orchestration, cancellation, and approvals."""

    def __init__(
        self,
        db: SqliteDatabase,
        event_bus: AppEventBus,
        *,
        orchestrator: IvyAgentOrchestrator | None = None,
        permissions_provider: PermissionProvider | None = None,
    ) -> None:
        self._db = db
        self._event_bus = event_bus
        self._orchestrator = orchestrator
        self._permissions_provider = permissions_provider
        self._active_runs: dict[str, asyncio.Task[None]] = {}
        self._lock = asyncio.Lock()

    def bind_runtime(
        self,
        *,
        orchestrator: IvyAgentOrchestrator,
        permissions_provider: PermissionProvider,
    ) -> None:
        self._orchestrator = orchestrator
        self._permissions_provider = permissions_provider

    async def create_task(
        self,
        request: CreateTaskRequest,
        *,
        require_approval: bool = False,
        emergency_stop_active: bool = False,
        force_llm_provider: bool = False,
        untrusted_inputs: list[tuple[UntrustedContentSource, str]] | None = None,
    ) -> Task:
        if emergency_stop_active:
            raise IvyRuntimeException(
                ErrorCode.EMERGENCY_STOP,
                "Emergency stop is active; new tasks cannot be started.",
                severity=ErrorSeverity.WARNING,
                http_status=409,
            )

        now = datetime.now(UTC)
        task_id = f"task_{uuid4().hex[:16]}"
        task = Task(
            schema_version=SCHEMA_VERSION,
            task_id=task_id,
            status=TaskStatus.RECEIVED,
            priority=request.priority,
            locale=request.locale,
            prompt=request.prompt,
            steps=[],
            result_summary=None,
            error=None,
            created_at=now,
            updated_at=now,
        )
        await self._db.upsert_task(task)
        await self._event_bus.publish(
            TaskUpdatedEvent(event_type="task.updated", task=task),
            correlation_id=task_id,
        )

        runner = asyncio.create_task(
            self._execute_lifecycle(
                task_id,
                request=request,
                require_approval=require_approval,
                force_llm_provider=force_llm_provider,
                untrusted_inputs=untrusted_inputs,
            ),
            name=f"ivy-task-{task_id}",
        )
        self._active_runs[task_id] = runner
        return task

    async def _execute_lifecycle(
        self,
        task_id: str,
        *,
        request: CreateTaskRequest,
        require_approval: bool,
        force_llm_provider: bool,
        untrusted_inputs: list[tuple[UntrustedContentSource, str]] | None,
    ) -> None:
        try:
            await asyncio.sleep(0.01)
            task = await self.get_task(task_id)
            if self._orchestrator is None or self._permissions_provider is None:
                raise IvyRuntimeException(
                    ErrorCode.INTERNAL_ERROR,
                    "Agent orchestrator is not initialized.",
                    severity=ErrorSeverity.CRITICAL,
                    http_status=500,
                )

            await self._orchestrator.execute_new_task(
                task=task,
                request=request,
                permissions_provider=self._permissions_provider,
                require_approval=require_approval,
                untrusted_inputs=untrusted_inputs,
                force_llm_provider=force_llm_provider,
            )
        except asyncio.CancelledError:
            current = await self._db.get_task(task_id)
            if current is None or current.status != TaskStatus.PAUSED:
                await self._mark_cancelled(task_id, "Task cancelled while running.")
            raise
        finally:
            self._active_runs.pop(task_id, None)

    async def get_task(self, task_id: str) -> Task:
        task = await self._db.get_task(task_id)
        if task is None:
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                f"Task '{task_id}' was not found.",
                severity=ErrorSeverity.WARNING,
                http_status=404,
            )
        return task

    async def list_tasks(self, limit: int = 50) -> list[Task]:
        return await self._db.list_tasks(limit=limit)

    async def list_checkpoints(self, task_id: str) -> list[CheckpointRecord]:
        await self.get_task(task_id)
        if self._orchestrator is None:
            return []
        return await self._orchestrator.checkpointer.list_task_checkpoints(task_id)

    async def cancel_task(self, task_id: str, reason: str = "Cancelled by user") -> Task:
        async with self._lock:
            task = await self.get_task(task_id)
            if task.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
                return task

            if self._orchestrator is not None:
                self._orchestrator.cancel_token(task_id, reason)

            runner = self._active_runs.pop(task_id, None)
            if runner is not None and not runner.done():
                runner.cancel()
            return await self._mark_cancelled(task_id, reason)

    async def pause_task(self, task_id: str, reason: str = "Paused by user") -> Task:
        async with self._lock:
            task = await self.get_task(task_id)
            if task.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
                return task
            if self._orchestrator is not None:
                await self._orchestrator.pause_task(task, reason=reason)
            runner = self._active_runs.pop(task_id, None)
            if runner is not None and not runner.done():
                runner.cancel()
            return await self.get_task(task_id)

    async def resume_task(self, task_id: str) -> Task:
        async with self._lock:
            task = await self.get_task(task_id)
            if task.status in (TaskStatus.COMPLETED, TaskStatus.CANCELLED):
                return task
            if self._orchestrator is None or self._permissions_provider is None:
                raise IvyRuntimeException(
                    ErrorCode.INTERNAL_ERROR,
                    "Agent orchestrator is not initialized.",
                    http_status=500,
                )
            await self._orchestrator.resume_task(
                task=task,
                permissions_provider=self._permissions_provider,
            )
            return await self.get_task(task_id)

    async def _mark_cancelled(self, task_id: str, reason: str) -> Task:
        task = await self.get_task(task_id)
        now = datetime.now(UTC)
        updated_steps = [
            step.model_copy(update={"status": TaskStatus.CANCELLED})
            if step.status not in (TaskStatus.COMPLETED, TaskStatus.FAILED)
            else step
            for step in task.steps
        ]
        cancelled = task.model_copy(
            update={
                "status": TaskStatus.CANCELLED,
                "steps": updated_steps,
                "result_summary": reason,
                "updated_at": now,
            }
        )
        await self._db.upsert_task(cancelled)
        await self._event_bus.publish(
            TaskUpdatedEvent(event_type="task.updated", task=cancelled),
            correlation_id=task_id,
        )
        return cancelled

    async def submit_approval(self, task_id: str, decision: ApprovalDecision) -> Task:
        async with self._lock:
            task = await self.get_task(task_id)
            if task.status not in (TaskStatus.AWAITING_APPROVAL, TaskStatus.WAITING_APPROVAL):
                raise IvyRuntimeException(
                    ErrorCode.VALIDATION_ERROR,
                    f"Task '{task_id}' is not awaiting approval (status={task.status}).",
                    severity=ErrorSeverity.WARNING,
                    http_status=409,
                )
            if self._orchestrator is None or self._permissions_provider is None:
                raise IvyRuntimeException(
                    ErrorCode.INTERNAL_ERROR,
                    "Agent orchestrator is not initialized.",
                    http_status=500,
                )
            await self._orchestrator.resume_task(
                task=task,
                permissions_provider=self._permissions_provider,
                approval_decision=decision,
            )
            return await self.get_task(task_id)

    async def cancel_all(self, reason: str) -> None:
        for task_id in list(self._active_runs.keys()):
            await self.cancel_task(task_id, reason=reason)
        all_tasks = await self._db.list_tasks(limit=100)
        for task in all_tasks:
            if task.status in (
                TaskStatus.AWAITING_APPROVAL,
                TaskStatus.WAITING_APPROVAL,
                TaskStatus.PAUSED,
                TaskStatus.QUEUED,
                TaskStatus.RECEIVED,
                TaskStatus.PLANNING,
                TaskStatus.EXECUTING,
            ):
                await self.cancel_task(task.task_id, reason=reason)
