"""Typed Pydantic state, lifecycle, cancellation, and recovery models for Ivy's AI agent."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal, TypedDict

from ivy_contracts import (
    ApprovalRequest,
    IvyError,
    LocaleCode,
    PlanStep,
    TaskStatus,
    ToolCall,
    ToolResult,
)
from pydantic import BaseModel, ConfigDict, Field

from ivy.agent.sanitization import SanitizedExternalData
from ivy.providers.llm import IntentUnderstanding


class AgentLifecycleState(StrEnum):
    """Explicit Phase 6 task lifecycle states."""

    RECEIVED = "received"
    UNDERSTANDING = "understanding"
    PLANNING = "planning"
    WAITING_APPROVAL = "waiting_approval"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    RECOVERING = "recovering"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


def to_contract_task_status(state: AgentLifecycleState) -> TaskStatus:
    """Map internal Phase 6 lifecycle state to the shared contract TaskStatus enum."""
    mapping: dict[AgentLifecycleState, TaskStatus] = {
        AgentLifecycleState.RECEIVED: TaskStatus.RECEIVED,
        AgentLifecycleState.UNDERSTANDING: TaskStatus.UNDERSTANDING,
        AgentLifecycleState.PLANNING: TaskStatus.PLANNING,
        # Keep awaiting_approval on Task.status for UI/WS consumers expecting it,
        # while recording waiting_approval in lifecycle history/checkpoint.
        AgentLifecycleState.WAITING_APPROVAL: TaskStatus.AWAITING_APPROVAL,
        AgentLifecycleState.EXECUTING: TaskStatus.EXECUTING,
        AgentLifecycleState.VERIFYING: TaskStatus.VERIFYING,
        AgentLifecycleState.RECOVERING: TaskStatus.RECOVERING,
        AgentLifecycleState.PAUSED: TaskStatus.PAUSED,
        AgentLifecycleState.COMPLETED: TaskStatus.COMPLETED,
        AgentLifecycleState.FAILED: TaskStatus.FAILED,
        AgentLifecycleState.CANCELLED: TaskStatus.CANCELLED,
    }
    return mapping[state]


class CancellationToken:
    """Async-safe cooperative cancellation token checked across agent nodes and retries."""

    def __init__(self) -> None:
        self._event = asyncio.Event()
        self._reason: str = "Cancelled by user"

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    @property
    def reason(self) -> str:
        return self._reason

    def cancel(self, reason: str = "Cancelled by user") -> None:
        self._reason = reason
        self._event.set()

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise asyncio.CancelledError(self._reason)

    async def sleep_with_cancel(self, seconds: float) -> None:
        if seconds <= 0:
            self.raise_if_cancelled()
            return
        try:
            await asyncio.wait_for(self._event.wait(), timeout=seconds)
        except TimeoutError:
            return
        raise asyncio.CancelledError(self._reason)


class RecoveryPolicy(BaseModel):
    """Bounded retry and exponential backoff configuration."""

    model_config = ConfigDict(extra="forbid")

    max_retries: int = Field(default=2, ge=0, le=5)
    base_delay_seconds: float = Field(default=0.05, ge=0.0, le=10.0)
    max_delay_seconds: float = Field(default=1.0, ge=0.01, le=30.0)
    backoff_multiplier: float = Field(default=2.0, ge=1.0, le=4.0)


class AgentTaskRecord(BaseModel):
    """Complete typed agent task record carrying all required Phase 6 lifecycle fields."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    user_instruction: str
    locale: LocaleCode = LocaleCode.EN_IN
    execution_mode: Literal["fast_path", "langgraph_plan"] = "langgraph_plan"
    lifecycle_state: AgentLifecycleState = AgentLifecycleState.RECEIVED
    parsed_intent: IntentUnderstanding | None = None
    plan: list[PlanStep] = Field(default_factory=list)
    current_step_index: int = 0
    current_step: PlanStep | None = None
    completed_steps: list[str] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    approval_status: Literal[
        "not_required", "pending", "approved", "denied", "invalidated", "expired"
    ] = "not_required"
    pending_approval: ApprovalRequest | None = None
    approved_payload_hash: str | None = None
    checkpoint: str | None = None
    results: list[ToolResult] = Field(default_factory=list)
    verification_evidence: list[dict[str, Any]] = Field(default_factory=list)
    final_status: AgentLifecycleState = AgentLifecycleState.RECEIVED
    result_summary: str | None = None
    error: IvyError | None = None
    retry_counts: dict[str, int] = Field(default_factory=dict)
    untrusted_context: list[SanitizedExternalData] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AgentGraphState(TypedDict):
    """LangGraph TypedDict wrapping serialized AgentTaskRecord and control flags."""

    task_id: str
    record_json: str
    next_action: Literal["plan", "policy", "execute", "verify", "recover", "pause", "finalize"]
    recovery_notes: list[str]
    require_approval_override: bool
    force_llm_provider: bool
