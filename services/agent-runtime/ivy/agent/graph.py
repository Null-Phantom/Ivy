"""LangGraph task orchestration, fast paths, checkpoints, approvals, and recovery."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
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
    IvyError,
    MemoryCategory,
    PermissionSnapshot,
    PlanStep,
    Task,
    TaskStatus,
    TaskStep,
    TaskUpdatedEvent,
    ToolCall,
    ToolResultStatus,
    ToolRiskLevel,
    ToolTarget,
    VerificationStatus,
)
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from ivy.agent.checkpoint import SqliteLangGraphCheckpointer
from ivy.agent.fast_path import try_match_fast_path
from ivy.agent.models import (
    AgentGraphState,
    AgentLifecycleState,
    AgentTaskRecord,
    CancellationToken,
    RecoveryPolicy,
    to_contract_task_status,
)
from ivy.agent.recovery import RecoveryEngine
from ivy.agent.sanitization import (
    UntrustedContentSource,
    sanitize_external_content,
)
from ivy.core.errors import IvyRuntimeException
from ivy.events.bus import AppEventBus
from ivy.memory.manager import MemoryManager
from ivy.observability.metrics import RuntimeObservability
from ivy.persistence.sqlite import SqliteDatabase
from ivy.policies.engine import PolicyEngine, RiskTier, compute_payload_hash
from ivy.providers.llm import (
    DeterministicPlannerProvider,
    IntentUnderstanding,
    LLMProvider,
    OpenAILLMProvider,
    PlannerInput,
)
from ivy.providers.registry import ProviderRegistry
from ivy.tools.registry import ToolRegistry

PermissionProvider = Callable[[], Awaitable[PermissionSnapshot]]


def _risk_tier_for_tool(tool_name: str, arguments: dict[str, Any], tools: ToolRegistry) -> RiskTier:
    spec = tools.get_tool(tool_name)
    if spec is None:
        return RiskTier.CRITICAL
    if tool_name == "browser.fill_form":
        return RiskTier.HIGH if arguments.get("submit_button_name") else RiskTier.MEDIUM
    if spec.risk_level == ToolRiskLevel.DESTRUCTIVE:
        return RiskTier.CRITICAL
    if spec.risk_level == ToolRiskLevel.EXTERNAL_SENSITIVE:
        return RiskTier.HIGH
    if spec.risk_level == ToolRiskLevel.READ_ONLY or tool_name in (
        "desktop.open_application",
        "browser.open_url",
        "browser.search",
    ):
        return RiskTier.LOW
    return RiskTier.MEDIUM


def _requires_approval_for_step(
    tool_name: str,
    arguments: dict[str, Any],
    tools: ToolRegistry,
) -> bool:
    spec = tools.get_tool(tool_name)
    if spec is None:
        return True
    if tool_name == "browser.fill_form":
        return bool(arguments.get("submit_button_name"))
    return spec.requires_approval or spec.risk_level in (
        ToolRiskLevel.EXTERNAL_SENSITIVE,
        ToolRiskLevel.DESTRUCTIVE,
    )


def _affected_targets_for_step(step: PlanStep) -> list[str]:
    targets: list[str] = []
    for key in ("recipient", "url", "relative_path", "app_id", "app_name_or_id", "target"):
        val = step.arguments.get(key)
        if isinstance(val, str) and val.strip():
            targets.append(val.strip()[:500])
    return targets or [step.tool_name]


class IvyAgentOrchestrator:
    """Coordinates fast paths, LangGraph planning, checkpoints, policy gates, and recovery."""

    def __init__(
        self,
        *,
        db: SqliteDatabase,
        event_bus: AppEventBus,
        tools: ToolRegistry,
        policy_engine: PolicyEngine,
        provider_registry: ProviderRegistry,
        memory_manager: MemoryManager | None = None,
        llm_provider: LLMProvider | None = None,
        recovery_policy: RecoveryPolicy | None = None,
        observability: RuntimeObservability | None = None,
    ) -> None:
        self._db = db
        self._event_bus = event_bus
        self._tools = tools
        self._policy = policy_engine
        self._provider_registry = provider_registry
        self._memory = memory_manager
        self._custom_llm = llm_provider
        self._observability = observability
        self._recovery = RecoveryEngine(tools=tools, db=db, policy=recovery_policy)
        self._checkpointer = SqliteLangGraphCheckpointer(db)
        self._tokens: dict[str, CancellationToken] = {}
        self._graph = self._compile_graph()

    @property
    def checkpointer(self) -> SqliteLangGraphCheckpointer:
        return self._checkpointer

    def set_llm_provider(self, provider: LLMProvider | None) -> None:
        self._custom_llm = provider

    def get_cancellation_token(self, task_id: str) -> CancellationToken:
        token = self._tokens.get(task_id)
        if token is None:
            token = CancellationToken()
            self._tokens[task_id] = token
        return token

    def cancel_token(self, task_id: str, reason: str = "Cancelled by user") -> None:
        token = self.get_cancellation_token(task_id)
        token.cancel(reason)

    def _resolve_llm_provider(self, *, force_llm_provider: bool) -> LLMProvider:
        if self._custom_llm is not None:
            return self._custom_llm
        openai_provider = OpenAILLMProvider(self._provider_registry)
        if openai_provider.is_available():
            return openai_provider
        if force_llm_provider:
            return openai_provider
        return DeterministicPlannerProvider()

    def _compile_graph(self) -> Any:
        builder: StateGraph[AgentGraphState] = StateGraph(AgentGraphState)
        builder.add_node("understand", self._node_understand)
        builder.add_node("plan", self._node_plan)
        builder.add_node("policy_check", self._node_policy_check)
        builder.add_node("execute", self._node_execute)
        builder.add_node("verify", self._node_verify)
        builder.add_node("recover", self._node_recover)
        builder.add_node("finalize", self._node_finalize)

        builder.add_edge(START, "understand")
        builder.add_conditional_edges(
            "understand",
            lambda s: s["next_action"],
            {"plan": "plan", "finalize": "finalize"},
        )
        builder.add_conditional_edges(
            "plan",
            lambda s: s["next_action"],
            {"policy": "policy_check", "pause": END, "finalize": "finalize"},
        )
        builder.add_conditional_edges(
            "policy_check",
            lambda s: s["next_action"],
            {"execute": "execute", "pause": END, "finalize": "finalize"},
        )
        builder.add_conditional_edges(
            "execute",
            lambda s: s["next_action"],
            {"verify": "verify", "recover": "recover", "finalize": "finalize"},
        )
        builder.add_conditional_edges(
            "verify",
            lambda s: s["next_action"],
            {"policy": "policy_check", "recover": "recover", "finalize": "finalize"},
        )
        builder.add_conditional_edges(
            "recover",
            lambda s: s["next_action"],
            {"execute": "execute", "policy": "policy_check", "pause": END, "finalize": "finalize"},
        )
        builder.add_edge("finalize", END)
        return builder.compile(checkpointer=self._checkpointer)

    async def execute_new_task(
        self,
        *,
        task: Task,
        request: CreateTaskRequest,
        permissions_provider: PermissionProvider,
        require_approval: bool = False,
        untrusted_inputs: list[tuple[UntrustedContentSource, str]] | None = None,
        force_llm_provider: bool = False,
    ) -> AgentTaskRecord:
        token = self.get_cancellation_token(task.task_id)
        self._active_permissions_provider = permissions_provider

        sanitized_untrusted = [
            sanitize_external_content(raw, source=src) for src, raw in (untrusted_inputs or [])
        ]
        record = AgentTaskRecord(
            task_id=task.task_id,
            user_instruction=request.prompt,
            locale=request.locale,
            lifecycle_state=AgentLifecycleState.RECEIVED,
            final_status=AgentLifecycleState.RECEIVED,
            untrusted_context=sanitized_untrusted,
        )
        await self._persist_and_publish(task, record)

        fast_match = (
            None
            if (require_approval or sanitized_untrusted or force_llm_provider)
            else try_match_fast_path(request.prompt, request.locale)
        )
        if fast_match is not None:
            record = record.model_copy(
                update={
                    "execution_mode": "fast_path",
                    "lifecycle_state": AgentLifecycleState.UNDERSTANDING,
                }
            )
            return await self._run_fast_path(
                base_task=task,
                record=record,
                fast_match=fast_match,
                permissions_provider=permissions_provider,
                token=token,
            )

        record = record.model_copy(update={"execution_mode": "langgraph_plan"})
        initial_state: AgentGraphState = {
            "task_id": task.task_id,
            "record_json": record.model_dump_json(),
            "next_action": "plan",
            "recovery_notes": [],
            "require_approval_override": require_approval,
            "force_llm_provider": force_llm_provider,
        }
        config: RunnableConfig = {"configurable": {"thread_id": task.task_id}}
        self._base_tasks[task.task_id] = task
        try:
            final_state = await self._graph.ainvoke(initial_state, config=config)
            final_record = AgentTaskRecord.model_validate_json(final_state["record_json"])
            await self._persist_and_publish(task, final_record)
            if final_record.pending_approval is not None:
                await self._event_bus.publish(
                    ApprovalRequestedEvent(
                        event_type="approval.requested",
                        approval=final_record.pending_approval,
                    ),
                    correlation_id=task.task_id,
                )
            return final_record
        except asyncio.CancelledError:
            latest = await self._checkpointer.load_latest_agent_snapshot(task.task_id) or record
            if latest.lifecycle_state == AgentLifecycleState.PAUSED:
                await self._persist_and_publish(task, latest)
                return latest
            cancelled = latest.model_copy(
                update={
                    "lifecycle_state": AgentLifecycleState.CANCELLED,
                    "final_status": AgentLifecycleState.CANCELLED,
                    "result_summary": token.reason,
                }
            )
            await self._persist_and_publish(task, cancelled)
            raise

    async def resume_task(
        self,
        *,
        task: Task,
        permissions_provider: PermissionProvider,
        approval_decision: ApprovalDecision | None = None,
    ) -> AgentTaskRecord:
        self._active_permissions_provider = permissions_provider
        self._base_tasks[task.task_id] = task
        token = CancellationToken()
        self._tokens[task.task_id] = token

        snapshot = await self._checkpointer.load_latest_agent_snapshot(task.task_id)
        if snapshot is None:
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                f"No resumable checkpoint exists for task '{task.task_id}'.",
                severity=ErrorSeverity.WARNING,
                http_status=404,
            )

        if approval_decision is not None:
            pending = snapshot.pending_approval or await self._db.get_pending_approval_for_task(
                task.task_id
            )
            if pending is None:
                raise IvyRuntimeException(
                    ErrorCode.VALIDATION_ERROR,
                    f"Task '{task.task_id}' has no pending approval request.",
                    severity=ErrorSeverity.WARNING,
                    http_status=409,
                )
            if pending.approval_id != approval_decision.approval_id:
                raise IvyRuntimeException(
                    ErrorCode.VALIDATION_ERROR,
                    (
                        f"Approval ID '{approval_decision.approval_id}' "
                        "does not match pending request."
                    ),
                    severity=ErrorSeverity.WARNING,
                    http_status=409,
                )

            await self._db.record_approval_decision(approval_decision)
            await self._event_bus.publish(
                ApprovalDecidedEvent(event_type="approval.decided", decision=approval_decision),
                correlation_id=task.task_id,
            )

            if approval_decision.outcome != ApprovalOutcome.APPROVED:
                denied_rec = snapshot.model_copy(
                    update={
                        "lifecycle_state": AgentLifecycleState.CANCELLED,
                        "final_status": AgentLifecycleState.CANCELLED,
                        "approval_status": (
                            "denied"
                            if approval_decision.outcome == ApprovalOutcome.DENIED
                            else approval_decision.outcome.value
                        ),
                        "pending_approval": None,
                        "result_summary": (
                            f"Approval {approval_decision.outcome.value}: "
                            f"{approval_decision.reason or 'action not approved'}"
                        ),
                    }
                )
                await self._checkpointer.save_agent_snapshot(
                    denied_rec, step_index=denied_rec.current_step_index
                )
                await self._persist_and_publish(task, denied_rec)
                return denied_rec

            # Enforce exact payload binding: reject if decision hash or step hash drifted.
            current_step = (
                snapshot.plan[snapshot.current_step_index]
                if snapshot.current_step_index < len(snapshot.plan)
                else None
            )
            current_hash = (
                compute_payload_hash(
                    tool_name=current_step.tool_name,
                    target=(
                        spec.target
                        if (spec := self._tools.get_tool(current_step.tool_name)) is not None
                        else ToolTarget.SYSTEM_INFO
                    ),
                    arguments=current_step.arguments,
                    idempotency_key=current_step.idempotency_key,
                )
                if current_step is not None
                else pending.payload_hash
            )
            decision_hash_mismatch = (
                approval_decision.payload_hash is not None
                and pending.payload_hash is not None
                and approval_decision.payload_hash != pending.payload_hash
            )
            payload_drifted = (
                pending.payload_hash is not None
                and current_hash is not None
                and pending.payload_hash != current_hash
            )
            if decision_hash_mismatch or payload_drifted:
                invalidated = snapshot.model_copy(
                    update={
                        "lifecycle_state": AgentLifecycleState.WAITING_APPROVAL,
                        "approval_status": "invalidated",
                        "approved_payload_hash": None,
                        "pending_approval": None,
                    }
                )
                # Re-enter policy_check to emit fresh approval request bound to the new payload.
                state: AgentGraphState = {
                    "task_id": task.task_id,
                    "record_json": invalidated.model_dump_json(),
                    "next_action": "policy",
                    "recovery_notes": ["Prior approval invalidated due to payload change."],
                    "require_approval_override": False,
                    "force_llm_provider": False,
                }
                resumed_inv = await self._run_remaining_steps(task, state, token)
                return resumed_inv

            snapshot = snapshot.model_copy(
                update={
                    "approval_status": "approved",
                    "approved_payload_hash": pending.payload_hash,
                    "pending_approval": None,
                    "lifecycle_state": AgentLifecycleState.EXECUTING,
                }
            )
        else:
            # Resuming a paused/checkpointed task (e.g. after pause or simulated crash).
            snapshot = snapshot.model_copy(
                update={
                    "lifecycle_state": AgentLifecycleState.EXECUTING,
                    "error": None,
                }
            )

        if not snapshot.plan:
            completed = snapshot.model_copy(
                update={
                    "lifecycle_state": AgentLifecycleState.COMPLETED,
                    "final_status": AgentLifecycleState.COMPLETED,
                    "result_summary": "Approval granted and verification recorded.",
                    "verification_evidence": [
                        *snapshot.verification_evidence,
                        {"type": "approval_gate", "verified": True},
                    ],
                }
            )
            await self._checkpointer.save_agent_snapshot(completed, step_index=0)
            await self._persist_and_publish(task, completed)
            return completed

        resume_state: AgentGraphState = {
            "task_id": task.task_id,
            "record_json": snapshot.model_dump_json(),
            "next_action": "policy",
            "recovery_notes": [],
            "require_approval_override": False,
            "force_llm_provider": False,
        }
        return await self._run_remaining_steps(task, resume_state, token)

    async def pause_task(self, task: Task, reason: str = "Paused by user") -> AgentTaskRecord:
        token = self.get_cancellation_token(task.task_id)
        snapshot = await self._checkpointer.load_latest_agent_snapshot(task.task_id)
        if snapshot is None:
            snapshot = AgentTaskRecord(
                task_id=task.task_id,
                user_instruction=task.prompt,
                locale=task.locale,
                lifecycle_state=AgentLifecycleState.PAUSED,
                final_status=AgentLifecycleState.PAUSED,
                result_summary=reason,
            )
        else:
            snapshot = snapshot.model_copy(
                update={
                    "lifecycle_state": AgentLifecycleState.PAUSED,
                    "final_status": AgentLifecycleState.PAUSED,
                    "result_summary": reason,
                }
            )
        await self._checkpointer.save_agent_snapshot(
            snapshot, step_index=snapshot.current_step_index
        )
        token.cancel(reason)
        await self._persist_and_publish(task, snapshot)
        return snapshot

    # --- Internal graph nodes & fast-path runner ---

    _base_tasks: dict[str, Task] = {}
    _active_permissions_provider: PermissionProvider

    async def _run_fast_path(
        self,
        *,
        base_task: Task,
        record: AgentTaskRecord,
        fast_match: Any,
        permissions_provider: PermissionProvider,
        token: CancellationToken,
    ) -> AgentTaskRecord:
        step_id = f"step_{uuid4().hex[:8]}"
        step = PlanStep(
            step_id=step_id,
            title=fast_match.step_title,
            tool_name=fast_match.tool_name,
            arguments=fast_match.arguments,
            risk_tier=fast_match.risk_tier,
            requires_approval=False,
            idempotency_key=f"idem_{record.task_id}_{step_id}",
            timeout_ms=10_000,
            max_retries=1,
        )
        record = record.model_copy(
            update={
                "parsed_intent": IntentUnderstanding(
                    goal=fast_match.goal,
                    complexity="simple",
                    intent_kind=fast_match.intent_kind,
                    locale=record.locale,
                ),
                "plan": [step],
                "current_step_index": 0,
                "current_step": step,
                "lifecycle_state": AgentLifecycleState.EXECUTING,
            }
        )
        await self._persist_and_publish(base_task, record)

        permissions = await permissions_provider()
        token.raise_if_cancelled()

        tool_call, tool_result = await self._tools.execute(
            tool_name=step.tool_name,
            arguments=step.arguments,
            permissions=permissions,
            task_id=record.task_id,
            idempotency_key=step.idempotency_key,
            timeout_ms=step.timeout_ms,
        )
        token.raise_if_cancelled()

        if tool_result.status != ToolResultStatus.SUCCEEDED:
            recovery = await self._recovery.evaluate_failure(
                step=step,
                result=tool_result,
                attempt=0,
                permissions=permissions,
                token=token,
            )
            if recovery.outcome == "already_succeeded":
                tool_result = tool_result.model_copy(
                    update={
                        "status": ToolResultStatus.SUCCEEDED,
                        "verification": VerificationStatus.VERIFIED,
                        "verification_summary": recovery.reason,
                        "output": recovery.verified_output,
                        "error": None,
                    }
                )
            elif recovery.outcome == "retry_allowed":
                await token.sleep_with_cancel(recovery.backoff_seconds)
                tool_call, tool_result = await self._tools.execute(
                    tool_name=step.tool_name,
                    arguments=step.arguments,
                    permissions=permissions,
                    task_id=record.task_id,
                    idempotency_key=step.idempotency_key,
                    timeout_ms=step.timeout_ms,
                )

        if tool_result.status == ToolResultStatus.SUCCEEDED:
            completed = record.model_copy(
                update={
                    "lifecycle_state": AgentLifecycleState.COMPLETED,
                    "final_status": AgentLifecycleState.COMPLETED,
                    "completed_steps": [step.step_id],
                    "current_step": None,
                    "tool_calls": [tool_call],
                    "results": [tool_result],
                    "verification_evidence": [
                        {
                            "step_id": step.step_id,
                            "tool_name": step.tool_name,
                            "verification": tool_result.verification.value,
                            "summary": tool_result.verification_summary,
                        }
                    ],
                    "result_summary": (
                        tool_result.verification_summary or f"Done: {fast_match.goal}."
                    ),
                }
            )
            chk_id = await self._checkpointer.save_agent_snapshot(completed, step_index=1)
            completed = completed.model_copy(update={"checkpoint": chk_id})
            await self._record_task_memory(completed)
            await self._persist_and_publish(base_task, completed)
            return completed

        failed_state = (
            AgentLifecycleState.PAUSED
            if tool_result.status == ToolResultStatus.UNCERTAIN
            else AgentLifecycleState.FAILED
        )
        failed = record.model_copy(
            update={
                "lifecycle_state": failed_state,
                "final_status": failed_state,
                "tool_calls": [tool_call],
                "results": [tool_result],
                "error": tool_result.error,
                "result_summary": (
                    tool_result.error.message
                    if tool_result.error
                    else f"Blocked or failed during {fast_match.goal}."
                ),
            }
        )
        chk_id = await self._checkpointer.save_agent_snapshot(failed, step_index=0)
        failed = failed.model_copy(update={"checkpoint": chk_id})
        await self._persist_and_publish(base_task, failed)
        return failed

    async def _run_remaining_steps(
        self,
        task: Task,
        state: AgentGraphState,
        token: CancellationToken,
    ) -> AgentTaskRecord:
        """Drive graph execution cleanly from a resumed checkpoint or approval decision."""
        self._base_tasks[task.task_id] = task
        # Execute nodes step-by-step using the same node handlers and checkpoint store.
        current = state
        try:
            while True:
                token.raise_if_cancelled()
                action = current["next_action"]
                if action == "policy":
                    current = await self._node_policy_check(current)
                elif action == "execute":
                    current = await self._node_execute(current)
                elif action == "verify":
                    current = await self._node_verify(current)
                elif action == "recover":
                    current = await self._node_recover(current)
                elif action == "pause":
                    break
                elif action == "finalize":
                    current = await self._node_finalize(current)
                    break
                else:
                    current = await self._node_finalize(current)
                    break
        except asyncio.CancelledError:
            latest = AgentTaskRecord.model_validate_json(current["record_json"])
            if latest.lifecycle_state != AgentLifecycleState.PAUSED:
                latest = latest.model_copy(
                    update={
                        "lifecycle_state": AgentLifecycleState.CANCELLED,
                        "final_status": AgentLifecycleState.CANCELLED,
                        "result_summary": token.reason,
                    }
                )
            await self._persist_and_publish(task, latest)
            raise

        final_record = AgentTaskRecord.model_validate_json(current["record_json"])
        await self._persist_and_publish(task, final_record)
        if final_record.pending_approval is not None:
            await self._event_bus.publish(
                ApprovalRequestedEvent(
                    event_type="approval.requested",
                    approval=final_record.pending_approval,
                ),
                correlation_id=task.task_id,
            )
        return final_record

    async def _node_understand(self, state: AgentGraphState) -> AgentGraphState:
        token = self.get_cancellation_token(state["task_id"])
        token.raise_if_cancelled()
        record = AgentTaskRecord.model_validate_json(state["record_json"])
        record = record.model_copy(update={"lifecycle_state": AgentLifecycleState.UNDERSTANDING})
        base_task = self._base_tasks[state["task_id"]]
        await self._persist_and_publish(base_task, record)

        if self._memory is not None:
            await self._memory.put_memory(
                category=MemoryCategory.CONVERSATION_HISTORY,
                memory_key=f"user_turn_{record.task_id}",
                content=record.user_instruction,
                source="task_intake",
                user_confirmed=False,
                automatic=True,
            )

        return {
            **state,
            "record_json": record.model_dump_json(),
            "next_action": "plan",
        }

    async def _node_plan(self, state: AgentGraphState) -> AgentGraphState:
        token = self.get_cancellation_token(state["task_id"])
        token.raise_if_cancelled()
        record = AgentTaskRecord.model_validate_json(state["record_json"])
        record = record.model_copy(update={"lifecycle_state": AgentLifecycleState.PLANNING})
        base_task = self._base_tasks[state["task_id"]]
        await self._persist_and_publish(base_task, record)

        llm = self._resolve_llm_provider(force_llm_provider=state["force_llm_provider"])
        memory_ctx = await self._memory.retrieve_prompt_context() if self._memory else []
        available_tools = [spec.tool_name for spec in self._tools.list_specs()]

        try:
            planned = await llm.understand_and_plan(
                PlannerInput(
                    instruction=record.user_instruction,
                    locale=record.locale,
                    available_tools=available_tools,
                    memory_context=memory_ctx,
                    untrusted_context=record.untrusted_context,
                )
            )
            if self._observability is not None:
                self._observability.record_provider_call(llm.provider_name, success=True)
        except IvyRuntimeException as exc:
            if self._observability is not None:
                self._observability.record_provider_call(llm.provider_name, success=False)
            failed = record.model_copy(
                update={
                    "lifecycle_state": AgentLifecycleState.FAILED,
                    "final_status": AgentLifecycleState.FAILED,
                    "error": exc.to_contract(),
                    "result_summary": exc.message,
                }
            )
            chk_id = await self._checkpointer.save_agent_snapshot(failed, step_index=0)
            failed = failed.model_copy(update={"checkpoint": chk_id})
            return {**state, "record_json": failed.model_dump_json(), "next_action": "finalize"}

        plan_steps: list[PlanStep] = []
        for idx, proposed in enumerate(planned.steps):
            spec = self._tools.get_tool(proposed.tool_name)
            if spec is None:
                err = IvyError(
                    schema_version=SCHEMA_VERSION,
                    code=ErrorCode.POLICY_BLOCKED,
                    severity=ErrorSeverity.ERROR,
                    message=f"Planner proposed unregistered tool '{proposed.tool_name}'.",
                    retryable=False,
                    timestamp=datetime.now(UTC),
                )
                failed = record.model_copy(
                    update={
                        "parsed_intent": planned.understanding,
                        "lifecycle_state": AgentLifecycleState.FAILED,
                        "final_status": AgentLifecycleState.FAILED,
                        "error": err,
                        "result_summary": err.message,
                    }
                )
                return {
                    **state,
                    "record_json": failed.model_dump_json(),
                    "next_action": "finalize",
                }
            step_id = f"step_{idx + 1}_{uuid4().hex[:6]}"
            risk_tier = _risk_tier_for_tool(proposed.tool_name, proposed.arguments, self._tools)
            needs_approval = _requires_approval_for_step(
                proposed.tool_name, proposed.arguments, self._tools
            )
            plan_steps.append(
                PlanStep(
                    step_id=step_id,
                    title=proposed.title,
                    tool_name=proposed.tool_name,
                    arguments=proposed.arguments,
                    risk_tier=risk_tier.value,
                    requires_approval=needs_approval,
                    idempotency_key=f"idem_{record.task_id}_{step_id}",
                    timeout_ms=proposed.timeout_ms or spec.default_timeout_ms,
                    max_retries=2,
                )
            )

        if state["require_approval_override"] and not plan_steps:
            # Compatibility with explicit ?require_approval=true intake tests.
            now = datetime.now(UTC)
            step_id = f"step_gate_{uuid4().hex[:6]}"
            approval = ApprovalRequest(
                schema_version=SCHEMA_VERSION,
                approval_id=f"appr_{uuid4().hex[:12]}",
                task_id=record.task_id,
                call_id=f"call_{uuid4().hex[:12]}",
                tool_name="runtime.confirm_task_gate",
                risk_level=ToolRiskLevel.EXTERNAL_SENSITIVE,
                action_summary="Confirm gated runtime check before completing task.",
                affected_targets=["local-runtime-gate"],
                idempotency_key=f"idem_{record.task_id}",
                payload_hash=compute_payload_hash(
                    tool_name="runtime.confirm_task_gate",
                    target="system_info",
                    arguments={"prompt": record.user_instruction},
                    idempotency_key=f"idem_{record.task_id}",
                ),
                requested_at=now,
                expires_at=now + timedelta(minutes=5),
            )
            waiting = record.model_copy(
                update={
                    "parsed_intent": planned.understanding,
                    "lifecycle_state": AgentLifecycleState.WAITING_APPROVAL,
                    "approval_status": "pending",
                    "pending_approval": approval,
                }
            )
            chk_id = await self._checkpointer.save_agent_snapshot(waiting, step_index=0)
            waiting = waiting.model_copy(update={"checkpoint": chk_id})
            await self._db.record_approval_request(approval)
            return {**state, "record_json": waiting.model_dump_json(), "next_action": "pause"}

        updated = record.model_copy(
            update={
                "parsed_intent": planned.understanding,
                "plan": plan_steps,
                "current_step_index": 0,
                "current_step": plan_steps[0] if plan_steps else None,
                "result_summary": planned.direct_reply,
            }
        )
        chk_id = await self._checkpointer.save_agent_snapshot(updated, step_index=0)
        updated = updated.model_copy(update={"checkpoint": chk_id})
        next_act: Literal["policy", "finalize"] = "policy" if plan_steps else "finalize"
        return {**state, "record_json": updated.model_dump_json(), "next_action": next_act}

    async def _node_policy_check(self, state: AgentGraphState) -> AgentGraphState:
        token = self.get_cancellation_token(state["task_id"])
        token.raise_if_cancelled()
        record = AgentTaskRecord.model_validate_json(state["record_json"])
        if record.current_step_index >= len(record.plan):
            return {**state, "next_action": "finalize"}

        step = record.plan[record.current_step_index]
        spec = self._tools.get_tool(step.tool_name)
        if spec is None:
            err = IvyError(
                schema_version=SCHEMA_VERSION,
                code=ErrorCode.POLICY_BLOCKED,
                severity=ErrorSeverity.ERROR,
                message=f"Tool '{step.tool_name}' is not registered.",
                retryable=False,
                timestamp=datetime.now(UTC),
            )
            failed = record.model_copy(
                update={
                    "lifecycle_state": AgentLifecycleState.FAILED,
                    "final_status": AgentLifecycleState.FAILED,
                    "error": err,
                    "result_summary": err.message,
                }
            )
            return {**state, "record_json": failed.model_dump_json(), "next_action": "finalize"}

        permissions = await self._active_permissions_provider()
        dynamic_risk = (
            ToolRiskLevel.EXTERNAL_SENSITIVE
            if (step.tool_name == "browser.fill_form" and step.arguments.get("submit_button_name"))
            else (
                ToolRiskLevel.LOCAL_REVERSIBLE
                if step.tool_name == "browser.fill_form"
                else spec.risk_level
            )
        )
        probe_call = ToolCall(
            schema_version=SCHEMA_VERSION,
            call_id=f"probe_{uuid4().hex[:10]}",
            task_id=record.task_id,
            tool_name=spec.tool_name,
            target=spec.target,
            risk_level=dynamic_risk,
            arguments=step.arguments,
            idempotency_key=step.idempotency_key,
            requires_approval=_requires_approval_for_step(
                step.tool_name, step.arguments, self._tools
            ),
            timeout_ms=step.timeout_ms or spec.default_timeout_ms,
            created_at=datetime.now(UTC),
        )
        payload_hash = compute_payload_hash(
            tool_name=probe_call.tool_name,
            target=probe_call.target,
            arguments=probe_call.arguments,
            idempotency_key=probe_call.idempotency_key,
        )
        approved_for_step = (
            record.approval_status == "approved"
            and record.approved_payload_hash == payload_hash
        )
        decision = self._policy.evaluate(
            probe_call,
            permissions,
            required_permissions=spec.required_permissions,
            approval_granted=approved_for_step,
            expected_payload_hash=payload_hash,
            approved_payload_hash=record.approved_payload_hash if approved_for_step else None,
        )

        if decision.decision == "deny":
            err = IvyError(
                schema_version=SCHEMA_VERSION,
                code=decision.error_code or ErrorCode.POLICY_BLOCKED,
                severity=ErrorSeverity.WARNING,
                message=decision.reason,
                retryable=False,
                timestamp=datetime.now(UTC),
            )
            failed = record.model_copy(
                update={
                    "current_step": step,
                    "lifecycle_state": AgentLifecycleState.FAILED,
                    "final_status": AgentLifecycleState.FAILED,
                    "error": err,
                    "result_summary": f"Blocked: {decision.reason}",
                }
            )
            chk_id = await self._checkpointer.save_agent_snapshot(
                failed, step_index=record.current_step_index
            )
            failed = failed.model_copy(update={"checkpoint": chk_id})
            return {**state, "record_json": failed.model_dump_json(), "next_action": "finalize"}

        if decision.decision == "require_approval":
            now = datetime.now(UTC)
            approval = ApprovalRequest(
                schema_version=SCHEMA_VERSION,
                approval_id=f"appr_{uuid4().hex[:12]}",
                task_id=record.task_id,
                call_id=probe_call.call_id,
                tool_name=step.tool_name,
                risk_level=dynamic_risk,
                action_summary=f"{step.title} ({step.tool_name})",
                affected_targets=_affected_targets_for_step(step),
                idempotency_key=step.idempotency_key,
                payload_hash=payload_hash,
                tool_arguments=step.arguments,
                requested_at=now,
                expires_at=now + timedelta(minutes=5),
            )
            waiting = record.model_copy(
                update={
                    "current_step": step,
                    "lifecycle_state": AgentLifecycleState.WAITING_APPROVAL,
                    "approval_status": "pending",
                    "pending_approval": approval,
                }
            )
            chk_id = await self._checkpointer.save_agent_snapshot(
                waiting, step_index=record.current_step_index
            )
            waiting = waiting.model_copy(update={"checkpoint": chk_id})
            await self._db.record_approval_request(approval)
            return {**state, "record_json": waiting.model_dump_json(), "next_action": "pause"}

        ready = record.model_copy(
            update={
                "current_step": step,
                "lifecycle_state": AgentLifecycleState.EXECUTING,
            }
        )
        return {**state, "record_json": ready.model_dump_json(), "next_action": "execute"}

    async def _node_execute(self, state: AgentGraphState) -> AgentGraphState:
        token = self.get_cancellation_token(state["task_id"])
        token.raise_if_cancelled()
        record = AgentTaskRecord.model_validate_json(state["record_json"])
        base_task = self._base_tasks[state["task_id"]]
        step = record.plan[record.current_step_index]

        executing = record.model_copy(
            update={
                "current_step": step,
                "lifecycle_state": AgentLifecycleState.EXECUTING,
            }
        )
        await self._persist_and_publish(base_task, executing)

        permissions = await self._active_permissions_provider()
        tool_call, tool_result = await self._tools.execute(
            tool_name=step.tool_name,
            arguments=step.arguments,
            permissions=permissions,
            task_id=record.task_id,
            approval_granted=record.approval_status == "approved",
            approved_payload_hash=record.approved_payload_hash,
            idempotency_key=step.idempotency_key,
            timeout_ms=step.timeout_ms,
        )
        token.raise_if_cancelled()

        updated = executing.model_copy(
            update={
                "tool_calls": [*executing.tool_calls, tool_call],
                "results": [*executing.results, tool_result],
            }
        )
        chk_id = await self._checkpointer.save_agent_snapshot(
            updated, step_index=record.current_step_index
        )
        updated = updated.model_copy(update={"checkpoint": chk_id})

        if tool_result.status == ToolResultStatus.SUCCEEDED:
            return {**state, "record_json": updated.model_dump_json(), "next_action": "verify"}

        return {**state, "record_json": updated.model_dump_json(), "next_action": "recover"}

    async def _node_verify(self, state: AgentGraphState) -> AgentGraphState:
        token = self.get_cancellation_token(state["task_id"])
        token.raise_if_cancelled()
        record = AgentTaskRecord.model_validate_json(state["record_json"])
        base_task = self._base_tasks[state["task_id"]]
        step = record.plan[record.current_step_index]
        last_result = record.results[-1]

        verifying = record.model_copy(update={"lifecycle_state": AgentLifecycleState.VERIFYING})
        await self._persist_and_publish(base_task, verifying)

        if last_result.verification != VerificationStatus.VERIFIED:
            return {**state, "record_json": verifying.model_dump_json(), "next_action": "recover"}

        sanitized_out = _sanitize_tool_output(step.tool_name, last_result.output)
        evidence = {
            "step_id": step.step_id,
            "tool_name": step.tool_name,
            "verification": last_result.verification.value,
            "summary": last_result.verification_summary,
            "sanitized_output": sanitized_out,
        }
        next_index = record.current_step_index + 1
        next_step = record.plan[next_index] if next_index < len(record.plan) else None
        completed_steps = [*record.completed_steps, step.step_id]

        # Clear single-use approval binding after executing the approved step.
        next_approval_status = (
            "not_required" if step.requires_approval else record.approval_status
        )
        next_approved_hash = None if step.requires_approval else record.approved_payload_hash

        progressed = verifying.model_copy(
            update={
                "completed_steps": completed_steps,
                "current_step_index": next_index,
                "current_step": next_step,
                "approval_status": next_approval_status,
                "approved_payload_hash": next_approved_hash,
                "verification_evidence": [*verifying.verification_evidence, evidence],
            }
        )
        chk_id = await self._checkpointer.save_agent_snapshot(progressed, step_index=next_index)
        progressed = progressed.model_copy(update={"checkpoint": chk_id})
        next_act: Literal["policy", "finalize"] = "policy" if next_step is not None else "finalize"
        return {**state, "record_json": progressed.model_dump_json(), "next_action": next_act}

    async def _node_recover(self, state: AgentGraphState) -> AgentGraphState:
        token = self.get_cancellation_token(state["task_id"])
        token.raise_if_cancelled()
        record = AgentTaskRecord.model_validate_json(state["record_json"])
        base_task = self._base_tasks[state["task_id"]]
        step = record.plan[record.current_step_index]
        last_result = record.results[-1]

        recovering = record.model_copy(update={"lifecycle_state": AgentLifecycleState.RECOVERING})
        await self._persist_and_publish(base_task, recovering)

        permissions = await self._active_permissions_provider()
        attempt = record.retry_counts.get(step.step_id, 0)
        decision = await self._recovery.evaluate_failure(
            step=step,
            result=last_result,
            attempt=attempt,
            permissions=permissions,
            token=token,
        )

        if decision.outcome == "already_succeeded":
            next_index = record.current_step_index + 1
            next_step = record.plan[next_index] if next_index < len(record.plan) else None
            healed = recovering.model_copy(
                update={
                    "completed_steps": [*recovering.completed_steps, step.step_id],
                    "current_step_index": next_index,
                    "current_step": next_step,
                    "verification_evidence": [
                        *recovering.verification_evidence,
                        {
                            "step_id": step.step_id,
                            "tool_name": step.tool_name,
                            "verification": "verified",
                            "summary": decision.reason,
                            "recovered": True,
                        },
                    ],
                }
            )
            chk_id = await self._checkpointer.save_agent_snapshot(healed, step_index=next_index)
            healed = healed.model_copy(update={"checkpoint": chk_id})
            return {
                **state,
                "record_json": healed.model_dump_json(),
                "next_action": "policy" if next_step is not None else "finalize",
                "recovery_notes": [*state["recovery_notes"], decision.reason],
            }

        if decision.outcome == "retry_allowed":
            await token.sleep_with_cancel(decision.backoff_seconds)
            next_counts = {**recovering.retry_counts, step.step_id: attempt + 1}
            retried = recovering.model_copy(update={"retry_counts": next_counts})
            chk_id = await self._checkpointer.save_agent_snapshot(
                retried, step_index=record.current_step_index
            )
            retried = retried.model_copy(update={"checkpoint": chk_id})
            return {
                **state,
                "record_json": retried.model_dump_json(),
                "next_action": "execute",
                "recovery_notes": [*state["recovery_notes"], decision.reason],
            }

        if decision.outcome == "action_uncertain":
            err = IvyError(
                schema_version=SCHEMA_VERSION,
                code=ErrorCode.ACTION_UNCERTAIN,
                severity=ErrorSeverity.WARNING,
                message=decision.reason,
                retryable=False,
                timestamp=datetime.now(UTC),
            )
            paused = recovering.model_copy(
                update={
                    "lifecycle_state": AgentLifecycleState.PAUSED,
                    "final_status": AgentLifecycleState.PAUSED,
                    "error": err,
                    "result_summary": decision.reason,
                }
            )
            chk_id = await self._checkpointer.save_agent_snapshot(
                paused, step_index=record.current_step_index
            )
            paused = paused.model_copy(update={"checkpoint": chk_id})
            await self._persist_and_publish(base_task, paused)
            return {
                **state,
                "record_json": paused.model_dump_json(),
                "next_action": "pause",
                "recovery_notes": [*state["recovery_notes"], decision.reason],
            }

        err = last_result.error or IvyError(
            schema_version=SCHEMA_VERSION,
            code=ErrorCode.TOOL_EXECUTION_FAILED,
            severity=ErrorSeverity.ERROR,
            message=decision.reason,
            retryable=False,
            timestamp=datetime.now(UTC),
        )
        failed = recovering.model_copy(
            update={
                "lifecycle_state": AgentLifecycleState.FAILED,
                "final_status": AgentLifecycleState.FAILED,
                "error": err,
                "result_summary": decision.reason,
            }
        )
        chk_id = await self._checkpointer.save_agent_snapshot(
            failed, step_index=record.current_step_index
        )
        failed = failed.model_copy(update={"checkpoint": chk_id})
        return {
            **state,
            "record_json": failed.model_dump_json(),
            "next_action": "finalize",
            "recovery_notes": [*state["recovery_notes"], decision.reason],
        }

    async def _node_finalize(self, state: AgentGraphState) -> AgentGraphState:
        record = AgentTaskRecord.model_validate_json(state["record_json"])
        if record.lifecycle_state in (
            AgentLifecycleState.WAITING_APPROVAL,
            AgentLifecycleState.PAUSED,
            AgentLifecycleState.CANCELLED,
            AgentLifecycleState.FAILED,
        ):
            final_rec = record.model_copy(update={"final_status": record.lifecycle_state})
            return {**state, "record_json": final_rec.model_dump_json()}

        verified_all = (
            len(record.completed_steps) == len(record.plan)
            and all(
                e.get("verification") == "verified" for e in record.verification_evidence
            )
        )
        summaries = [
            str(e.get("summary", ""))
            for e in record.verification_evidence
            if e.get("summary")
        ]
        summary_text = record.result_summary
        if summaries:
            llm = self._resolve_llm_provider(force_llm_provider=False)
            summary_text = await llm.summarize_outcome(
                instruction=record.user_instruction,
                locale=record.locale,
                step_summaries=summaries,
                verified=verified_all,
            )

        completed = record.model_copy(
            update={
                "lifecycle_state": AgentLifecycleState.COMPLETED,
                "final_status": AgentLifecycleState.COMPLETED,
                "result_summary": summary_text or "Completed.",
            }
        )
        chk_id = await self._checkpointer.save_agent_snapshot(
            completed, step_index=len(completed.plan)
        )
        completed = completed.model_copy(update={"checkpoint": chk_id})
        await self._record_task_memory(completed)
        return {**state, "record_json": completed.model_dump_json()}

    async def _record_task_memory(self, record: AgentTaskRecord) -> None:
        if self._observability is not None:
            self._observability.record_task_outcome(str(record.final_status))
        if self._memory is None:
            return
        summary_content = (
            f"{record.user_instruction[:300]} -> "
            f"{record.result_summary or record.final_status.value}"
        )
        await self._memory.put_memory(
            category=MemoryCategory.TASK_HISTORY,
            memory_key=record.task_id,
            content=summary_content,
            source="agent_orchestrator",
            user_confirmed=False,
            automatic=True,
        )

    async def _persist_and_publish(self, base_task: Task, record: AgentTaskRecord) -> Task:
        contract_steps = _build_contract_steps(record)
        contract_status = to_contract_task_status(record.lifecycle_state)
        updated = base_task.model_copy(
            update={
                "status": contract_status,
                "steps": contract_steps,
                "parsed_intent": (
                    record.parsed_intent.model_dump(mode="json")
                    if record.parsed_intent is not None
                    else None
                ),
                "plan": record.plan,
                "current_step_id": record.current_step.step_id if record.current_step else None,
                "completed_steps": record.completed_steps,
                "tool_calls": record.tool_calls,
                "approval_status": record.approval_status,
                "checkpoint_id": record.checkpoint,
                "results": record.results,
                "verification_evidence": record.verification_evidence,
                "execution_mode": record.execution_mode,
                "result_summary": record.result_summary,
                "error": record.error,
                "updated_at": datetime.now(UTC),
            }
        )
        await self._db.upsert_task(updated)
        await self._event_bus.publish(
            TaskUpdatedEvent(event_type="task.updated", task=updated),
            correlation_id=updated.task_id,
        )
        return updated


def _build_contract_steps(record: AgentTaskRecord) -> list[TaskStep]:
    if not record.plan:
        status = to_contract_task_status(record.lifecycle_state)
        ver = (
            VerificationStatus.VERIFIED
            if record.lifecycle_state == AgentLifecycleState.COMPLETED
            else VerificationStatus.NOT_APPLICABLE
        )
        return [
            TaskStep(
                step_id=f"step_{record.task_id[:8]}",
                title=(
                    record.parsed_intent.goal[:200]
                    if record.parsed_intent
                    else "Process instruction"
                ),
                status=status,
                tool_call_id=record.tool_calls[0].call_id if record.tool_calls else None,
                verification=ver,
            )
        ]

    completed_set = set(record.completed_steps)
    calls_by_key = {tc.idempotency_key: tc for tc in record.tool_calls}
    results_by_call = {tr.call_id: tr for tr in record.results}
    result_by_index: list[TaskStep] = []
    for idx, plan_step in enumerate(record.plan):
        matching_call = calls_by_key.get(plan_step.idempotency_key)
        matching_res = results_by_call.get(matching_call.call_id) if matching_call else None

        if plan_step.step_id in completed_set:
            step_status = TaskStatus.COMPLETED
            ver = VerificationStatus.VERIFIED
        elif idx == record.current_step_index:
            step_status = to_contract_task_status(record.lifecycle_state)
            ver = (
                matching_res.verification
                if matching_res is not None
                else VerificationStatus.UNVERIFIED
            )
        else:
            step_status = TaskStatus.QUEUED
            ver = VerificationStatus.NOT_APPLICABLE

        result_by_index.append(
            TaskStep(
                step_id=plan_step.step_id,
                title=plan_step.title,
                status=step_status,
                tool_call_id=matching_call.call_id if matching_call else None,
                verification=ver,
            )
        )
    return result_by_index


def _sanitize_tool_output(tool_name: str, output: dict[str, Any] | None) -> dict[str, Any] | None:
    if output is None:
        return None
    if tool_name.startswith("browser."):
        cleaned = dict(output)
        for text_key in ("page_title", "aria_snapshot"):
            if isinstance(cleaned.get(text_key), str):
                sanitized = sanitize_external_content(
                    cleaned[text_key], source=UntrustedContentSource.WEB_PAGE
                )
                cleaned[text_key] = sanitized.sanitized_text
        cleaned["content_source"] = UntrustedContentSource.WEB_PAGE.value
        return cleaned
    return output
