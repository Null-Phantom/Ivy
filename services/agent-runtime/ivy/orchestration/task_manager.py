"""SQLite-backed task lifecycle, cancellation, approval handling, and event streaming."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from ivy_contracts import (
    SCHEMA_VERSION,
    ApprovalDecidedEvent,
    ApprovalDecision,
    ApprovalOutcome,
    ApprovalRequest,
    ApprovalRequestedEvent,
    CreateTaskRequest,
    ErrorCode,
    ErrorSeverity,
    Task,
    TaskStatus,
    TaskStep,
    TaskUpdatedEvent,
    ToolRiskLevel,
    VerificationStatus,
)

from ivy.core.errors import IvyRuntimeException
from ivy.events.bus import AppEventBus
from ivy.persistence.sqlite import SqliteDatabase


class TaskManager:
    """Coordinates persistent task state, cancellation, and explicit approvals."""

    def __init__(self, db: SqliteDatabase, event_bus: AppEventBus) -> None:
        self._db = db
        self._event_bus = event_bus
        self._active_runs: dict[str, asyncio.Task[None]] = {}
        self._pending_approvals: dict[str, ApprovalRequest] = {}
        self._lock = asyncio.Lock()

    async def create_task(
        self,
        request: CreateTaskRequest,
        *,
        require_approval: bool = False,
        emergency_stop_active: bool = False,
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
        steps = [
            TaskStep(
                step_id=f"step_{uuid4().hex[:8]}",
                title="Validate task intake & runtime safety state",
                status=TaskStatus.QUEUED,
                tool_call_id=None,
                verification=VerificationStatus.NOT_APPLICABLE,
            ),
            TaskStep(
                step_id=f"step_{uuid4().hex[:8]}",
                title=(
                    "Await user approval gate before completion"
                    if require_approval
                    else "Record runtime intake outcome (AI planner connects in Phase 4)"
                ),
                status=TaskStatus.QUEUED,
                tool_call_id=None,
                verification=VerificationStatus.NOT_APPLICABLE,
            ),
        ]

        task = Task(
            schema_version=SCHEMA_VERSION,
            task_id=task_id,
            status=TaskStatus.QUEUED,
            priority=request.priority,
            locale=request.locale,
            prompt=request.prompt,
            steps=steps,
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
            self._execute_lifecycle(task_id, require_approval=require_approval),
            name=f"ivy-task-{task_id}",
        )
        self._active_runs[task_id] = runner
        return task

    async def _execute_lifecycle(self, task_id: str, *, require_approval: bool) -> None:
        try:
            await asyncio.sleep(0.02)
            task = await self.get_task(task_id)
            now = datetime.now(UTC)
            step1 = task.steps[0].model_copy(
                update={
                    "status": TaskStatus.COMPLETED,
                    "verification": VerificationStatus.VERIFIED,
                }
            )

            if require_approval:
                step2 = task.steps[1].model_copy(
                    update={
                        "status": TaskStatus.AWAITING_APPROVAL,
                        "verification": VerificationStatus.UNVERIFIED,
                    }
                )
                awaiting = task.model_copy(
                    update={
                        "status": TaskStatus.AWAITING_APPROVAL,
                        "steps": [step1, step2],
                        "updated_at": now,
                    }
                )
                await self._db.upsert_task(awaiting)
                await self._event_bus.publish(
                    TaskUpdatedEvent(event_type="task.updated", task=awaiting),
                    correlation_id=task_id,
                )

                approval = ApprovalRequest(
                    schema_version=SCHEMA_VERSION,
                    approval_id=f"appr_{uuid4().hex[:12]}",
                    task_id=task_id,
                    call_id=f"call_{uuid4().hex[:12]}",
                    tool_name="runtime.confirm_task_gate",
                    risk_level=ToolRiskLevel.EXTERNAL_SENSITIVE,
                    action_summary="Confirm gated runtime check before completing task.",
                    affected_targets=["local-runtime-gate"],
                    idempotency_key=f"idem_{task_id}",
                    requested_at=now,
                    expires_at=now + timedelta(minutes=5),
                )
                self._pending_approvals[task_id] = approval
                await self._db.record_approval_request(approval)
                await self._event_bus.publish(
                    ApprovalRequestedEvent(
                        event_type="approval.requested",
                        approval=approval,
                    ),
                    correlation_id=task_id,
                )
                return

            step2 = task.steps[1].model_copy(
                update={
                    "status": TaskStatus.COMPLETED,
                    "verification": VerificationStatus.VERIFIED,
                }
            )
            completed = task.model_copy(
                update={
                    "status": TaskStatus.COMPLETED,
                    "steps": [step1, step2],
                    "result_summary": (
                        "Task intake verified on localhost runtime (Phase 2). "
                        "Autonomous LLM planning and OS/browser tools connect in Phase 4."
                    ),
                    "updated_at": now,
                }
            )
            await self._db.upsert_task(completed)
            await self._event_bus.publish(
                TaskUpdatedEvent(event_type="task.updated", task=completed),
                correlation_id=task_id,
            )
        except asyncio.CancelledError:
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

    async def cancel_task(self, task_id: str, reason: str = "Cancelled by user") -> Task:
        async with self._lock:
            task = await self.get_task(task_id)
            if task.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
                return task

            runner = self._active_runs.pop(task_id, None)
            if runner is not None and not runner.done():
                runner.cancel()
            self._pending_approvals.pop(task_id, None)
            return await self._mark_cancelled(task_id, reason)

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
            if task.status != TaskStatus.AWAITING_APPROVAL:
                raise IvyRuntimeException(
                    ErrorCode.VALIDATION_ERROR,
                    f"Task '{task_id}' is not awaiting approval (status={task.status}).",
                    severity=ErrorSeverity.WARNING,
                    http_status=409,
                )

            pending = self._pending_approvals.get(task_id)
            if pending is not None and pending.approval_id != decision.approval_id:
                raise IvyRuntimeException(
                    ErrorCode.VALIDATION_ERROR,
                    f"Approval ID '{decision.approval_id}' does not match pending request.",
                    severity=ErrorSeverity.WARNING,
                    http_status=409,
                )

            await self._db.record_approval_decision(decision)
            await self._event_bus.publish(
                ApprovalDecidedEvent(event_type="approval.decided", decision=decision),
                correlation_id=task_id,
            )
            self._pending_approvals.pop(task_id, None)

            now = datetime.now(UTC)
            approved = decision.outcome == ApprovalOutcome.APPROVED
            next_status = TaskStatus.COMPLETED if approved else TaskStatus.CANCELLED
            updated_steps = [
                step.model_copy(
                    update={
                        "status": next_status,
                        "verification": (
                            VerificationStatus.VERIFIED
                            if approved
                            else VerificationStatus.NOT_APPLICABLE
                        ),
                    }
                )
                if step.status == TaskStatus.AWAITING_APPROVAL
                else step
                for step in task.steps
            ]
            updated = task.model_copy(
                update={
                    "status": next_status,
                    "steps": updated_steps,
                    "result_summary": (
                        "Approval granted and verification recorded."
                        if approved
                        else f"Approval {decision.outcome.value}: {decision.reason or 'denied'}"
                    ),
                    "updated_at": now,
                }
            )
            await self._db.upsert_task(updated)
            await self._event_bus.publish(
                TaskUpdatedEvent(event_type="task.updated", task=updated),
                correlation_id=task_id,
            )
            return updated

    async def cancel_all(self, reason: str) -> None:
        for task_id in list(self._active_runs.keys()):
            await self.cancel_task(task_id, reason=reason)
        for task_id in list(self._pending_approvals.keys()):
            await self.cancel_task(task_id, reason=reason)
