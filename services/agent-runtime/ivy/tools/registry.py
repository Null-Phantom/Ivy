"""Typed, policy-enforced tool registry and verified execution engine for Ivy."""

from __future__ import annotations

import asyncio
import contextvars
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4

from ivy_contracts import (
    SCHEMA_VERSION,
    ErrorCode,
    ErrorSeverity,
    IvyError,
    MemoryCategory,
    PermissionScope,
    PermissionSnapshot,
    ToolCall,
    ToolCallRequestedEvent,
    ToolResult,
    ToolResultRecordedEvent,
    ToolResultStatus,
    ToolRiskLevel,
    ToolSpecSummary,
    ToolTarget,
    VerificationStatus,
)
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ivy.core.errors import IvyRuntimeException
from ivy.events.bus import AppEventBus
from ivy.policies.engine import PolicyEngine, compute_payload_hash
from ivy.tools.browser import PlaywrightBrowserManager
from ivy.tools.desktop_client import DesktopHostAdapter
from ivy.tools.filesystem import ScopedFilesystemAdapter
from ivy.tools.messaging import LocalSandboxMessagingAdapter, MessagingAdapter

if TYPE_CHECKING:
    from ivy.memory.manager import MemoryManager
    from ivy.persistence.sqlite import SqliteDatabase

_CURRENT_IDEMPOTENCY_KEY: contextvars.ContextVar[str] = contextvars.ContextVar(
    "ivy_current_idempotency_key", default=""
)

_ToolExecutionTuple = tuple[dict[str, Any], VerificationStatus, str]
_ToolHandler = Callable[[BaseModel], Awaitable[_ToolExecutionTuple]]


def _typed[M: BaseModel](
    _model_type: type[M],
    fn: Callable[[M], Awaitable[_ToolExecutionTuple]],
) -> _ToolHandler:
    """Adapt a strongly typed Pydantic argument handler into the generic registry signature."""

    async def _wrapped(args: BaseModel) -> _ToolExecutionTuple:
        return await fn(cast(M, args))

    return _wrapped


class _EmptyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _FocusWindowArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    app_name_or_id: str = Field(min_length=1, max_length=256)


class _AppLifecycleArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    app_id: str = Field(min_length=1, max_length=64)


class _ElementQueryArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pid: int | None = Field(default=None, ge=1)
    role: str | None = Field(default=None, max_length=128)
    name_contains: str | None = Field(default=None, max_length=256)
    max_depth: int = Field(default=4, ge=1, le=12)
    limit: int = Field(default=25, ge=1, le=100)


class _TypeTextArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)


class _PressKeyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=32)
    modifiers: list[str] = Field(default_factory=list, max_length=4)


class _MouseActionArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str = Field(pattern="^(move|left_click|double_click|right_click|scroll)$")
    x: float
    y: float
    delta_y: int | None = Field(default=None, ge=-2000, le=2000)


class _BrowserOpenUrlArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=8, max_length=2048)
    new_tab: bool = False


class _BrowserSearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=512)
    engine_base_url: str = Field(default="https://duckduckgo.com/", max_length=512)


class _BrowserSelectTabArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tab_id: str = Field(min_length=1, max_length=64)


class _BrowserObserveArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_elements: int = Field(default=40, ge=1, le=100)


class _BrowserClickArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, max_length=256)
    label: str | None = Field(default=None, max_length=256)
    placeholder: str | None = Field(default=None, max_length=256)
    text: str | None = Field(default=None, max_length=256)
    test_id: str | None = Field(default=None, max_length=128)
    css_selector: str | None = Field(default=None, max_length=256)


class _BrowserFormField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, max_length=256)
    label: str | None = Field(default=None, max_length=256)
    placeholder: str | None = Field(default=None, max_length=256)
    test_id: str | None = Field(default=None, max_length=128)
    css_selector: str | None = Field(default=None, max_length=256)
    value: str = Field(max_length=4000)


class _BrowserFillFormArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fields: list[_BrowserFormField] = Field(min_length=1, max_length=32)
    submit_button_name: str | None = Field(default=None, max_length=128)


class _BrowserDownloadArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str = Field(default="link", max_length=64)
    name: str = Field(min_length=1, max_length=256)


class _FsListArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    relative_path: str = Field(default=".", max_length=512)
    max_entries: int = Field(default=200, ge=1, le=500)


class _FsCreateDirArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    relative_path: str = Field(min_length=1, max_length=512)
    exist_ok: bool = True


class _FsReadFileArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    relative_path: str = Field(min_length=1, max_length=512)
    max_bytes: int = Field(default=32_768, ge=1, le=262_144)


class _FsWriteFileArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    relative_path: str = Field(min_length=1, max_length=512)
    content: str = Field(max_length=262_144)
    overwrite: bool = True


class _FsDeleteFileArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    relative_path: str = Field(min_length=1, max_length=512)


class _PrepareMessageArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipient: str = Field(min_length=1, max_length=256)
    body: str = Field(min_length=1, max_length=4000)
    channel: str = Field(default="message", min_length=1, max_length=32)


class _SendMessageArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipient: str = Field(min_length=1, max_length=256)
    body: str = Field(min_length=1, max_length=4000)


class _SendEmailArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipient: str = Field(min_length=1, max_length=256)
    subject: str = Field(min_length=1, max_length=256)
    body: str = Field(min_length=1, max_length=8000)


class _ModifyPreferenceArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=128)
    value: str = Field(min_length=1, max_length=1000)


class _SubmitTransactionArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipient: str = Field(min_length=1, max_length=256)
    amount: float = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=8)


class _PrivilegedAdminArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: str = Field(min_length=1, max_length=128)
    target: str = Field(min_length=1, max_length=256)


class _GenericToolOutput(BaseModel):
    model_config = ConfigDict(extra="allow")


@dataclass(frozen=True)
class RegisteredTool:
    """Complete typed definition for an executable Ivy automation tool."""

    tool_name: str
    description: str
    target: ToolTarget
    risk_level: ToolRiskLevel
    required_permission: PermissionScope | None
    required_permissions: tuple[PermissionScope, ...]
    requires_approval: bool
    default_timeout_ms: int
    verification_strategy: str
    error_codes: tuple[ErrorCode, ...]
    input_model: type[BaseModel]
    output_schema: dict[str, Any]
    handler: _ToolHandler

    def to_summary(self) -> ToolSpecSummary:
        return ToolSpecSummary(
            schema_version=SCHEMA_VERSION,
            tool_name=self.tool_name,
            description=self.description,
            target=self.target,
            risk_level=self.risk_level,
            required_permission=self.required_permission,
            requires_approval=self.requires_approval,
            default_timeout_ms=self.default_timeout_ms,
            verification_strategy=self.verification_strategy,
            error_codes=list(self.error_codes),
            input_schema=self.input_model.model_json_schema(),
            output_schema=self.output_schema,
        )


class ToolRegistry:
    """Central registry enforcing schema, policy, approval, timeout, and verification."""

    def __init__(
        self,
        *,
        policy_engine: PolicyEngine,
        event_bus: AppEventBus,
        desktop: DesktopHostAdapter,
        browser: PlaywrightBrowserManager,
        filesystem: ScopedFilesystemAdapter,
        messaging: MessagingAdapter | None = None,
        memory_manager: MemoryManager | None = None,
        db: SqliteDatabase | None = None,
    ) -> None:
        self._policy = policy_engine
        self._event_bus = event_bus
        self._desktop = desktop
        self._browser = browser
        self._filesystem = filesystem
        self._messaging: MessagingAdapter = messaging or LocalSandboxMessagingAdapter()
        self._memory = memory_manager
        self._db = db
        self._tools: dict[str, RegisteredTool] = {}
        self._idempotency_cache: dict[tuple[str, str], ToolResult] = {}
        self._register_builtin_tools()

    def list_specs(self) -> list[ToolSpecSummary]:
        return [self._tools[name].to_summary() for name in sorted(self._tools)]

    def get_tool(self, tool_name: str) -> RegisteredTool | None:
        return self._tools.get(tool_name)

    def _register(self, tool: RegisteredTool) -> None:
        self._tools[tool.tool_name] = tool

    async def emergency_stop(self) -> None:
        """Close active automation sessions immediately on emergency stop."""
        await self._browser.emergency_stop_close()

    async def execute(
        self,
        *,
        tool_name: str,
        arguments: dict[str, Any],
        permissions: PermissionSnapshot,
        task_id: str | None = None,
        approval_granted: bool = False,
        approved_payload_hash: str | None = None,
        idempotency_key: str | None = None,
        timeout_ms: int | None = None,
    ) -> tuple[ToolCall, ToolResult]:
        call_id = f"call_{uuid4().hex}"
        resolved_task_id = task_id or f"task_tool_{uuid4().hex[:12]}"
        resolved_key = idempotency_key or f"idem_{uuid4().hex[:16]}"
        started = time.monotonic()

        spec = self._tools.get(tool_name)
        if spec is None:
            return self._reject_unregistered(
                call_id=call_id,
                task_id=resolved_task_id,
                tool_name=tool_name,
                arguments=arguments,
                idempotency_key=resolved_key,
                permissions=permissions,
                started=started,
            )

        effective_timeout_ms = timeout_ms or spec.default_timeout_ms
        dynamic_risk = spec.risk_level
        dynamic_requires_approval = spec.requires_approval
        if spec.tool_name == "browser.fill_form":
            has_submit = bool(arguments.get("submit_button_name"))
            dynamic_risk = (
                ToolRiskLevel.EXTERNAL_SENSITIVE if has_submit else ToolRiskLevel.LOCAL_REVERSIBLE
            )
            dynamic_requires_approval = has_submit

        tool_call = ToolCall(
            schema_version=SCHEMA_VERSION,
            call_id=call_id,
            task_id=resolved_task_id,
            tool_name=spec.tool_name,
            target=spec.target,
            risk_level=dynamic_risk,
            arguments=arguments,
            idempotency_key=resolved_key,
            requires_approval=dynamic_requires_approval,
            timeout_ms=effective_timeout_ms,
            created_at=datetime.now(UTC),
        )

        # Deduplicate external/destructive calls sharing an explicit idempotency key.
        cache_key = (spec.tool_name, resolved_key)
        is_side_effecting = dynamic_risk in (
            ToolRiskLevel.EXTERNAL_SENSITIVE,
            ToolRiskLevel.DESTRUCTIVE,
        )
        if is_side_effecting and idempotency_key is not None:
            cached = self._idempotency_cache.get(cache_key)
            if cached is None and self._db is not None:
                ledger = await self._db.get_idempotency_record(resolved_key)
                if ledger is not None and ledger.result_json is not None:
                    cached = ToolResult.model_validate_json(ledger.result_json)
                    self._idempotency_cache[cache_key] = cached
            if cached is not None:
                if cached.status == ToolResultStatus.SUCCEEDED:
                    return tool_call, cached
                if cached.status == ToolResultStatus.UNCERTAIN:
                    uncertain_res = self._error_result(
                        call_id=call_id,
                        task_id=resolved_task_id,
                        status=ToolResultStatus.UNCERTAIN,
                        verification=VerificationStatus.UNVERIFIED,
                        code=ErrorCode.ACTION_UNCERTAIN,
                        message=(
                            "ACTION_UNCERTAIN: Prior execution with this idempotency key timed "
                            "out or has unverified outcome; user confirmation is required before "
                            "retrying."
                        ),
                        duration_ms=int((time.monotonic() - started) * 1000),
                    )
                    return tool_call, uncertain_res

        await self._event_bus.publish(
            ToolCallRequestedEvent(event_type="tool.call_requested", tool_call=tool_call),
            correlation_id=resolved_task_id,
        )

        payload_hash = compute_payload_hash(
            tool_name=tool_call.tool_name,
            target=tool_call.target,
            arguments=tool_call.arguments,
            idempotency_key=tool_call.idempotency_key,
        )
        decision = self._policy.evaluate(
            tool_call,
            permissions,
            required_permissions=spec.required_permissions,
            approval_granted=approval_granted,
            expected_payload_hash=payload_hash,
            approved_payload_hash=approved_payload_hash,
        )
        if decision.decision == "deny":
            res = self._error_result(
                call_id=call_id,
                task_id=resolved_task_id,
                status=ToolResultStatus.BLOCKED_BY_POLICY,
                verification=VerificationStatus.UNVERIFIED,
                code=decision.error_code or ErrorCode.POLICY_BLOCKED,
                message=decision.reason,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            await self._record_result(res, resolved_task_id)
            return tool_call, res

        if decision.decision == "require_approval":
            res = ToolResult(
                schema_version=SCHEMA_VERSION,
                call_id=call_id,
                task_id=resolved_task_id,
                status=ToolResultStatus.AWAITING_APPROVAL,
                verification=VerificationStatus.UNVERIFIED,
                verification_summary=decision.reason,
                output={"payload_hash": payload_hash, "risk_tier": decision.risk_tier.value},
                error=IvyError(
                    schema_version=SCHEMA_VERSION,
                    code=ErrorCode.APPROVAL_REQUIRED,
                    severity=ErrorSeverity.WARNING,
                    message=decision.reason,
                    retryable=False,
                    timestamp=datetime.now(UTC),
                ),
                duration_ms=int((time.monotonic() - started) * 1000),
                completed_at=datetime.now(UTC),
            )
            await self._record_result(res, resolved_task_id)
            return tool_call, res

        try:
            validated_args = spec.input_model.model_validate(arguments)
        except ValidationError as exc:
            err_msg = exc.errors()[0]["msg"]
            res = self._error_result(
                call_id=call_id,
                task_id=resolved_task_id,
                status=ToolResultStatus.FAILED,
                verification=VerificationStatus.VERIFICATION_FAILED,
                code=ErrorCode.VALIDATION_ERROR,
                message=f"Invalid arguments for '{spec.tool_name}': {err_msg}",
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            await self._record_result(res, resolved_task_id)
            return tool_call, res

        if is_side_effecting and idempotency_key is not None and self._db is not None:
            await self._db.upsert_idempotency_record(
                idempotency_key=resolved_key,
                tool_name=spec.tool_name,
                payload_hash=payload_hash,
                task_id=resolved_task_id,
                status="pending",
                result=None,
            )

        token = _CURRENT_IDEMPOTENCY_KEY.set(resolved_key)
        try:
            res = await self._run_handler(
                spec=spec,
                validated_args=validated_args,
                call_id=call_id,
                task_id=resolved_task_id,
                timeout_ms=effective_timeout_ms,
                started=started,
                is_side_effecting=is_side_effecting,
            )
        finally:
            _CURRENT_IDEMPOTENCY_KEY.reset(token)

        if is_side_effecting and idempotency_key is not None:
            if res.status in (ToolResultStatus.SUCCEEDED, ToolResultStatus.UNCERTAIN):
                self._idempotency_cache[cache_key] = res
            if self._db is not None:
                await self._db.upsert_idempotency_record(
                    idempotency_key=resolved_key,
                    tool_name=spec.tool_name,
                    payload_hash=payload_hash,
                    task_id=resolved_task_id,
                    status=res.status.value,
                    result=res,
                )

        await self._record_result(res, resolved_task_id)
        return tool_call, res

    def _reject_unregistered(
        self,
        *,
        call_id: str,
        task_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        idempotency_key: str,
        permissions: PermissionSnapshot,
        started: float,
    ) -> tuple[ToolCall, ToolResult]:
        safe_name = tool_name if tool_name else "unknown"
        fallback_call = ToolCall(
            schema_version=SCHEMA_VERSION,
            call_id=call_id,
            task_id=task_id,
            tool_name=safe_name,
            target=ToolTarget.SYSTEM_INFO,
            risk_level=ToolRiskLevel.DESTRUCTIVE,
            arguments=arguments,
            idempotency_key=idempotency_key,
            requires_approval=True,
            timeout_ms=5000,
            created_at=datetime.now(UTC),
        )
        policy_decision = self._policy.evaluate(fallback_call, permissions)
        code = policy_decision.error_code or ErrorCode.POLICY_BLOCKED
        message = (
            policy_decision.reason
            if policy_decision.decision == "deny"
            else f"Tool '{tool_name}' is not in Ivy's registered tool catalog."
        )
        res = self._error_result(
            call_id=call_id,
            task_id=task_id,
            status=ToolResultStatus.BLOCKED_BY_POLICY,
            verification=VerificationStatus.UNVERIFIED,
            code=code,
            message=message,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        return fallback_call, res

    async def _run_handler(
        self,
        *,
        spec: RegisteredTool,
        validated_args: BaseModel,
        call_id: str,
        task_id: str,
        timeout_ms: int,
        started: float,
        is_side_effecting: bool = False,
    ) -> ToolResult:
        try:
            output, verification, summary = await asyncio.wait_for(
                spec.handler(validated_args),
                timeout=timeout_ms / 1000.0,
            )
            if verification == VerificationStatus.VERIFIED:
                final_status = ToolResultStatus.SUCCEEDED
            elif verification == VerificationStatus.VERIFICATION_FAILED:
                final_status = ToolResultStatus.FAILED
            else:
                final_status = ToolResultStatus.UNCERTAIN

            result_error = (
                None
                if final_status == ToolResultStatus.SUCCEEDED
                else IvyError(
                    schema_version=SCHEMA_VERSION,
                    code=(
                        ErrorCode.VERIFICATION_FAILED
                        if final_status == ToolResultStatus.FAILED
                        else ErrorCode.UNCERTAIN_SIDE_EFFECT
                    ),
                    severity=ErrorSeverity.WARNING,
                    message=summary,
                    retryable=not is_side_effecting,
                    timestamp=datetime.now(UTC),
                )
            )
            return ToolResult(
                schema_version=SCHEMA_VERSION,
                call_id=call_id,
                task_id=task_id,
                status=final_status,
                verification=verification,
                verification_summary=summary,
                output=output,
                error=result_error,
                duration_ms=int((time.monotonic() - started) * 1000),
                completed_at=datetime.now(UTC),
            )
        except TimeoutError:
            if is_side_effecting:
                return self._error_result(
                    call_id=call_id,
                    task_id=task_id,
                    status=ToolResultStatus.UNCERTAIN,
                    verification=VerificationStatus.UNVERIFIED,
                    code=ErrorCode.ACTION_UNCERTAIN,
                    message=(
                        f"ACTION_UNCERTAIN: External tool '{spec.tool_name}' exceeded "
                        f"{timeout_ms}ms timeout and its outcome cannot be verified."
                    ),
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
            return self._error_result(
                call_id=call_id,
                task_id=task_id,
                status=ToolResultStatus.TIMED_OUT,
                verification=VerificationStatus.UNVERIFIED,
                code=ErrorCode.TOOL_TIMEOUT,
                message=f"Tool '{spec.tool_name}' exceeded {timeout_ms}ms timeout.",
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except IvyRuntimeException as exc:
            blocked_codes = {
                ErrorCode.EMERGENCY_STOP,
                ErrorCode.PERMISSION_DENIED,
                ErrorCode.POLICY_BLOCKED,
                ErrorCode.UNSUPPORTED_APPLICATION,
            }
            status = (
                ToolResultStatus.BLOCKED_BY_POLICY
                if exc.code in blocked_codes
                else ToolResultStatus.FAILED
            )
            return self._error_result(
                call_id=call_id,
                task_id=task_id,
                status=status,
                verification=VerificationStatus.VERIFICATION_FAILED,
                code=exc.code,
                message=exc.message,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except Exception as exc:
            return self._error_result(
                call_id=call_id,
                task_id=task_id,
                status=ToolResultStatus.FAILED,
                verification=VerificationStatus.UNVERIFIED,
                code=ErrorCode.TOOL_EXECUTION_FAILED,
                message=f"Unexpected error in '{spec.tool_name}': {exc}",
                duration_ms=int((time.monotonic() - started) * 1000),
            )

    async def _record_result(self, res: ToolResult, task_id: str) -> None:
        await self._event_bus.publish(
            ToolResultRecordedEvent(event_type="tool.result_recorded", tool_result=res),
            correlation_id=task_id,
        )

    @staticmethod
    def _error_result(
        *,
        call_id: str,
        task_id: str,
        status: ToolResultStatus,
        verification: VerificationStatus,
        code: ErrorCode,
        message: str,
        duration_ms: int,
    ) -> ToolResult:
        return ToolResult(
            schema_version=SCHEMA_VERSION,
            call_id=call_id,
            task_id=task_id,
            status=status,
            verification=verification,
            verification_summary=message[:1000],
            output=None,
            error=IvyError(
                schema_version=SCHEMA_VERSION,
                code=code,
                severity=ErrorSeverity.ERROR,
                message=message,
                retryable=code not in (ErrorCode.POLICY_BLOCKED, ErrorCode.UNSUPPORTED_APPLICATION),
                timestamp=datetime.now(UTC),
            ),
            duration_ms=max(0, duration_ms),
            completed_at=datetime.now(UTC),
        )

    def _register_builtin_tools(self) -> None:
        generic_out = _GenericToolOutput.model_json_schema()
        desktop_errors = (
            ErrorCode.PERMISSION_DENIED,
            ErrorCode.EMERGENCY_STOP,
            ErrorCode.PROVIDER_UNAVAILABLE,
            ErrorCode.TOOL_EXECUTION_FAILED,
            ErrorCode.TOOL_TIMEOUT,
        )
        browser_errors = (
            ErrorCode.PERMISSION_DENIED,
            ErrorCode.POLICY_BLOCKED,
            ErrorCode.EMERGENCY_STOP,
            ErrorCode.ELEMENT_NOT_FOUND,
            ErrorCode.TOOL_EXECUTION_FAILED,
            ErrorCode.TOOL_TIMEOUT,
        )
        fs_errors = (
            ErrorCode.PERMISSION_DENIED,
            ErrorCode.POLICY_BLOCKED,
            ErrorCode.EMERGENCY_STOP,
            ErrorCode.VALIDATION_ERROR,
        )

        self._register_desktop_tools(generic_out, desktop_errors)
        self._register_browser_tools(generic_out, browser_errors)
        self._register_filesystem_tools(generic_out, fs_errors)
        self._register_phase6_tools(generic_out)

    def _register_desktop_tools(
        self,
        generic_out: dict[str, Any],
        desktop_errors: tuple[ErrorCode, ...],
    ) -> None:
        async def _get_active_window(_: _EmptyArgs) -> _ToolExecutionTuple:
            win = await self._desktop.get_active_window()
            ok = bool(win.get("app_name") or win.get("title") or win.get("window_id"))
            summary = f"Active window: {win.get('app_name', 'unknown')} ({win.get('title', '')})"
            return (
                {"window": win},
                VerificationStatus.VERIFIED if ok else VerificationStatus.UNVERIFIED,
                summary,
            )

        self._register(
            RegisteredTool(
                tool_name="desktop.get_active_window",
                description="Inspect the currently focused OS application and window title.",
                target=ToolTarget.DESKTOP_UI,
                risk_level=ToolRiskLevel.READ_ONLY,
                required_permission=PermissionScope.ACCESSIBILITY,
                required_permissions=(PermissionScope.ACCESSIBILITY,),
                requires_approval=False,
                default_timeout_ms=5000,
                verification_strategy=(
                    "Confirm foreground metadata includes app_name and window_id."
                ),
                error_codes=desktop_errors,
                input_model=_EmptyArgs,
                output_schema=generic_out,
                handler=_typed(_EmptyArgs, _get_active_window),
            )
        )

        async def _list_windows(_: _EmptyArgs) -> _ToolExecutionTuple:
            windows = await self._desktop.list_windows()
            return (
                {"windows": windows, "count": len(windows)},
                VerificationStatus.VERIFIED,
                f"Enumerated {len(windows)} visible windows.",
            )

        self._register(
            RegisteredTool(
                tool_name="desktop.list_windows",
                description="List visible desktop windows without capturing screen pixels.",
                target=ToolTarget.DESKTOP_UI,
                risk_level=ToolRiskLevel.READ_ONLY,
                required_permission=PermissionScope.ACCESSIBILITY,
                required_permissions=(PermissionScope.ACCESSIBILITY,),
                requires_approval=False,
                default_timeout_ms=6000,
                verification_strategy="Confirm window list payload is well-formed.",
                error_codes=desktop_errors,
                input_model=_EmptyArgs,
                output_schema=generic_out,
                handler=_typed(_EmptyArgs, _list_windows),
            )
        )

        async def _focus_window(args: _FocusWindowArgs) -> _ToolExecutionTuple:
            focused = await self._desktop.focus_window(args.app_name_or_id)
            target_low = args.app_name_or_id.lower()
            app_low = str(focused.get("app_name", "")).lower()
            title_low = str(focused.get("title", "")).lower()
            exact_match = target_low in app_low or target_low in title_low
            has_identity = bool(app_low or title_low)
            status = (
                VerificationStatus.VERIFIED
                if exact_match
                else (
                    VerificationStatus.VERIFICATION_FAILED
                    if has_identity
                    else VerificationStatus.UNVERIFIED
                )
            )
            summary = (
                f"Focus '{args.app_name_or_id}' -> active app '{focused.get('app_name', '')}'."
            )
            return ({"window": focused}, status, summary)

        self._register(
            RegisteredTool(
                tool_name="desktop.focus_window",
                description="Bring a running window to focus and verify the active window.",
                target=ToolTarget.DESKTOP_UI,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=PermissionScope.DESKTOP_AUTOMATION,
                required_permissions=(
                    PermissionScope.ACCESSIBILITY,
                    PermissionScope.DESKTOP_AUTOMATION,
                ),
                requires_approval=False,
                default_timeout_ms=7000,
                verification_strategy="Verify active window matches requested app or title.",
                error_codes=(*desktop_errors, ErrorCode.ELEMENT_NOT_FOUND),
                input_model=_FocusWindowArgs,
                output_schema=generic_out,
                handler=_typed(_FocusWindowArgs, _focus_window),
            )
        )

        async def _open_application(args: _AppLifecycleArgs) -> _ToolExecutionTuple:
            outcome = await self._desktop.open_application(args.app_id)
            if not outcome.get("launched"):
                return (
                    {"outcome": outcome},
                    VerificationStatus.VERIFICATION_FAILED,
                    f"Application '{args.app_id}' failed to launch.",
                )
            try:
                active = await self._desktop.get_active_window()
                app_low = str(active.get("app_name", "")).lower()
                proc_low = str(active.get("process_name", "")).lower()
                target_low = args.app_id.lower()
                if target_low in app_low or target_low in proc_low:
                    return (
                        {"outcome": outcome, "active_window": active},
                        VerificationStatus.VERIFIED,
                        f"Launched '{args.app_id}' and verified foreground window.",
                    )
                windows = await self._desktop.list_windows()
                found = any(
                    target_low in str(w.get("app_name", "")).lower()
                    or target_low in str(w.get("process_name", "")).lower()
                    for w in windows
                )
                return (
                    {"outcome": outcome, "active_window": active},
                    VerificationStatus.VERIFIED if found else VerificationStatus.UNVERIFIED,
                    (
                        f"Launched '{args.app_id}' and confirmed window presence."
                        if found
                        else f"Launch exited zero for '{args.app_id}'; window match inconclusive."
                    ),
                )
            except IvyRuntimeException:
                return (
                    {"outcome": outcome},
                    VerificationStatus.UNVERIFIED,
                    f"Launch '{args.app_id}' exited zero; verification requires Accessibility.",
                )

        self._register(
            RegisteredTool(
                tool_name="desktop.open_application",
                description="Launch an allowlisted desktop application without shell execution.",
                target=ToolTarget.APPLICATION,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=PermissionScope.APPLICATION_LAUNCH,
                required_permissions=(PermissionScope.APPLICATION_LAUNCH,),
                requires_approval=False,
                default_timeout_ms=10_000,
                verification_strategy="Confirm launch exit status and verify app window presence.",
                error_codes=(*desktop_errors, ErrorCode.UNSUPPORTED_APPLICATION),
                input_model=_AppLifecycleArgs,
                output_schema=generic_out,
                handler=_typed(_AppLifecycleArgs, _open_application),
            )
        )

        async def _close_application(args: _AppLifecycleArgs) -> _ToolExecutionTuple:
            outcome = await self._desktop.close_application(args.app_id)
            try:
                windows = await self._desktop.list_windows()
                still_open = any(
                    args.app_id.lower() in str(w.get("app_name", "")).lower() for w in windows
                )
                status = (
                    VerificationStatus.UNVERIFIED if still_open else VerificationStatus.VERIFIED
                )
                summary = (
                    f"Close requested for '{args.app_id}', though a prompt window may remain."
                    if still_open
                    else f"Closed '{args.app_id}' and verified no windows remain visible."
                )
                return ({"outcome": outcome, "still_open": still_open}, status, summary)
            except IvyRuntimeException:
                return (
                    {"outcome": outcome},
                    VerificationStatus.UNVERIFIED,
                    f"Close signal sent to '{args.app_id}'; visibility check unavailable.",
                )

        self._register(
            RegisteredTool(
                tool_name="desktop.close_application",
                description="Quit an allowlisted desktop application cleanly (approval gated).",
                target=ToolTarget.APPLICATION,
                risk_level=ToolRiskLevel.EXTERNAL_SENSITIVE,
                required_permission=PermissionScope.APPLICATION_LAUNCH,
                required_permissions=(PermissionScope.APPLICATION_LAUNCH,),
                requires_approval=True,
                default_timeout_ms=10_000,
                verification_strategy=(
                    "Confirm target app windows close cleanly without force-kill."
                ),
                error_codes=(
                    *desktop_errors,
                    ErrorCode.UNSUPPORTED_APPLICATION,
                    ErrorCode.APPROVAL_REQUIRED,
                ),
                input_model=_AppLifecycleArgs,
                output_schema=generic_out,
                handler=_typed(_AppLifecycleArgs, _close_application),
            )
        )

        async def _capture_screen(_: _EmptyArgs) -> _ToolExecutionTuple:
            frame = await self._desktop.capture_screen()
            valid = (
                bool(frame.get("base64_png"))
                and int(frame.get("width", 0)) >= 1
                and int(frame.get("height", 0)) >= 1
            )
            dims = f"{frame.get('width')}x{frame.get('height')}"
            return (
                {"frame": frame},
                VerificationStatus.VERIFIED if valid else VerificationStatus.VERIFICATION_FAILED,
                f"Captured transient in-memory screen frame ({dims}, persisted=False).",
            )

        self._register(
            RegisteredTool(
                tool_name="desktop.capture_screen",
                description="Capture a transient in-memory PNG screenshot of the primary display.",
                target=ToolTarget.DESKTOP_UI,
                risk_level=ToolRiskLevel.READ_ONLY,
                required_permission=PermissionScope.SCREEN_OBSERVATION,
                required_permissions=(PermissionScope.SCREEN_OBSERVATION,),
                requires_approval=False,
                default_timeout_ms=10_000,
                verification_strategy="Verify valid PNG dimensions and persisted=false.",
                error_codes=desktop_errors,
                input_model=_EmptyArgs,
                output_schema=generic_out,
                handler=_typed(_EmptyArgs, _capture_screen),
            )
        )

        async def _find_element(args: _ElementQueryArgs) -> _ToolExecutionTuple:
            elements = await self._desktop.find_elements(args.model_dump())
            return (
                {"elements": elements, "count": len(elements)},
                VerificationStatus.VERIFIED,
                f"Found {len(elements)} matching UI accessibility nodes.",
            )

        self._register(
            RegisteredTool(
                tool_name="desktop.find_element",
                description="Query native Accessibility (macOS AX / Windows UIA) UI elements.",
                target=ToolTarget.DESKTOP_UI,
                risk_level=ToolRiskLevel.READ_ONLY,
                required_permission=PermissionScope.ACCESSIBILITY,
                required_permissions=(PermissionScope.ACCESSIBILITY,),
                requires_approval=False,
                default_timeout_ms=8000,
                verification_strategy="Inspect accessibility tree nodes matching filters.",
                error_codes=desktop_errors,
                input_model=_ElementQueryArgs,
                output_schema=generic_out,
                handler=_typed(_ElementQueryArgs, _find_element),
            )
        )

        async def _click_element(args: _ElementQueryArgs) -> _ToolExecutionTuple:
            before_active = await self._desktop.get_active_window()
            clicked = await self._desktop.click_element(args.model_dump())
            after_active = await self._desktop.get_active_window()
            label = clicked.get("name") or clicked.get("role") or "element"
            status = (
                VerificationStatus.VERIFIED
                if clicked.get("element_id")
                else VerificationStatus.UNVERIFIED
            )
            return (
                {
                    "clicked_element": clicked,
                    "active_window_before": before_active,
                    "active_window_after": after_active,
                },
                status,
                f"Invoked UI element '{label}' under '{after_active.get('app_name', '')}'.",
            )

        self._register(
            RegisteredTool(
                tool_name="desktop.click_element",
                description="Invoke or click a native UI element using semantic lookup first.",
                target=ToolTarget.DESKTOP_UI,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=PermissionScope.DESKTOP_AUTOMATION,
                required_permissions=(
                    PermissionScope.ACCESSIBILITY,
                    PermissionScope.DESKTOP_AUTOMATION,
                ),
                requires_approval=False,
                default_timeout_ms=10_000,
                verification_strategy=(
                    "Confirm target element identity and re-check foreground window."
                ),
                error_codes=(*desktop_errors, ErrorCode.ELEMENT_NOT_FOUND),
                input_model=_ElementQueryArgs,
                output_schema=generic_out,
                handler=_typed(_ElementQueryArgs, _click_element),
            )
        )

        async def _type_text(args: _TypeTextArgs) -> _ToolExecutionTuple:
            outcome = await self._desktop.type_text(args.text)
            active = await self._desktop.get_active_window()
            typed = bool(outcome.get("typed"))
            count = outcome.get("char_count", 0)
            target_app = active.get("app_name", "focused window")
            return (
                {"result": outcome, "active_window": active},
                VerificationStatus.VERIFIED if typed else VerificationStatus.VERIFICATION_FAILED,
                f"Typed {count} characters into '{target_app}'.",
            )

        self._register(
            RegisteredTool(
                tool_name="desktop.type_text",
                description="Type Unicode text into the currently focused desktop input field.",
                target=ToolTarget.DESKTOP_UI,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=PermissionScope.DESKTOP_AUTOMATION,
                required_permissions=(PermissionScope.DESKTOP_AUTOMATION,),
                requires_approval=False,
                default_timeout_ms=10_000,
                verification_strategy="Confirm input dispatch completed while verifying focus.",
                error_codes=desktop_errors,
                input_model=_TypeTextArgs,
                output_schema=generic_out,
                handler=_typed(_TypeTextArgs, _type_text),
            )
        )

        async def _press_key(args: _PressKeyArgs) -> _ToolExecutionTuple:
            outcome = await self._desktop.press_key(args.key, args.modifiers)
            active = await self._desktop.get_active_window()
            pressed = bool(outcome.get("pressed"))
            combo = "+".join([*args.modifiers, args.key])
            return (
                {"result": outcome, "active_window": active},
                VerificationStatus.VERIFIED if pressed else VerificationStatus.VERIFICATION_FAILED,
                f"Dispatched shortcut '{combo}' on '{active.get('app_name', 'foreground')}'.",
            )

        self._register(
            RegisteredTool(
                tool_name="desktop.press_key",
                description="Send a controlled keyboard key or modifier shortcut.",
                target=ToolTarget.DESKTOP_UI,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=PermissionScope.DESKTOP_AUTOMATION,
                required_permissions=(PermissionScope.DESKTOP_AUTOMATION,),
                requires_approval=False,
                default_timeout_ms=6000,
                verification_strategy="Verify keystroke synthesis completed cleanly.",
                error_codes=desktop_errors,
                input_model=_PressKeyArgs,
                output_schema=generic_out,
                handler=_typed(_PressKeyArgs, _press_key),
            )
        )

        async def _mouse_action(args: _MouseActionArgs) -> _ToolExecutionTuple:
            outcome = await self._desktop.mouse_action(args.model_dump())
            performed = bool(outcome.get("performed"))
            status = (
                VerificationStatus.UNVERIFIED
                if performed
                else VerificationStatus.VERIFICATION_FAILED
            )
            return (
                {"result": outcome},
                status,
                f"Mouse '{args.action}' at ({args.x}, {args.y}); follow-up observation required.",
            )

        self._register(
            RegisteredTool(
                tool_name="desktop.mouse_action",
                description="Fallback coordinate mouse action when Accessibility locators fail.",
                target=ToolTarget.DESKTOP_UI,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=PermissionScope.DESKTOP_AUTOMATION,
                required_permissions=(PermissionScope.DESKTOP_AUTOMATION,),
                requires_approval=False,
                default_timeout_ms=6000,
                verification_strategy=(
                    "Marked uncertain until follow-up observation verifies UI effect."
                ),
                error_codes=desktop_errors,
                input_model=_MouseActionArgs,
                output_schema=generic_out,
                handler=_typed(_MouseActionArgs, _mouse_action),
            )
        )

    def _register_browser_tools(
        self,
        generic_out: dict[str, Any],
        browser_errors: tuple[ErrorCode, ...],
    ) -> None:
        async def _browser_open_url(args: _BrowserOpenUrlArgs) -> _ToolExecutionTuple:
            res = await self._browser.open_url(args.url, new_tab=args.new_tab)
            ok = bool(res.get("verified_loaded"))
            return (
                res,
                VerificationStatus.VERIFIED if ok else VerificationStatus.VERIFICATION_FAILED,
                f"Loaded URL '{res.get('final_url')}' (status={res.get('http_status')}).",
            )

        self._register(
            RegisteredTool(
                tool_name="browser.open_url",
                description="Navigate a Playwright tab to an http(s) URL and sanitize title.",
                target=ToolTarget.BROWSER,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=PermissionScope.BROWSER_AUTOMATION,
                required_permissions=(PermissionScope.BROWSER_AUTOMATION,),
                requires_approval=False,
                default_timeout_ms=20_000,
                verification_strategy="Confirm final URL uses http(s) and HTTP status < 400.",
                error_codes=browser_errors,
                input_model=_BrowserOpenUrlArgs,
                output_schema=generic_out,
                handler=_typed(_BrowserOpenUrlArgs, _browser_open_url),
            )
        )

        async def _browser_search(args: _BrowserSearchArgs) -> _ToolExecutionTuple:
            res = await self._browser.search(args.query, engine_base_url=args.engine_base_url)
            ok = bool(res.get("verified_loaded"))
            return (
                res,
                VerificationStatus.VERIFIED if ok else VerificationStatus.VERIFICATION_FAILED,
                f"Executed search for '{args.query}' and captured sanitized a11y tree.",
            )

        self._register(
            RegisteredTool(
                tool_name="browser.search",
                description="Perform a web search via Playwright with sanitized semantic output.",
                target=ToolTarget.BROWSER,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=PermissionScope.BROWSER_AUTOMATION,
                required_permissions=(PermissionScope.BROWSER_AUTOMATION,),
                requires_approval=False,
                default_timeout_ms=25_000,
                verification_strategy="Verify search results loaded and aria snapshot captured.",
                error_codes=browser_errors,
                input_model=_BrowserSearchArgs,
                output_schema=generic_out,
                handler=_typed(_BrowserSearchArgs, _browser_search),
            )
        )

        async def _browser_observe(args: _BrowserObserveArgs) -> _ToolExecutionTuple:
            obs = await self._browser.observe_page(max_elements=args.max_elements)
            count = len(obs.get("interactive_elements", []))
            return (
                obs,
                VerificationStatus.VERIFIED,
                f"Observed '{obs.get('url')}' via aria snapshot ({count} semantic controls).",
            )

        self._register(
            RegisteredTool(
                tool_name="browser.observe_page",
                description="Read Playwright page accessibility snapshot tagged as untrusted data.",
                target=ToolTarget.BROWSER,
                risk_level=ToolRiskLevel.READ_ONLY,
                required_permission=PermissionScope.BROWSER_AUTOMATION,
                required_permissions=(PermissionScope.BROWSER_AUTOMATION,),
                requires_approval=False,
                default_timeout_ms=10_000,
                verification_strategy="Return sanitized accessibility snapshot and semantic nodes.",
                error_codes=browser_errors,
                input_model=_BrowserObserveArgs,
                output_schema=generic_out,
                handler=_typed(_BrowserObserveArgs, _browser_observe),
            )
        )

        async def _browser_list_tabs(_: _EmptyArgs) -> _ToolExecutionTuple:
            tabs = await self._browser.list_tabs()
            return (
                tabs,
                VerificationStatus.VERIFIED,
                f"Listed {len(tabs.get('tabs', []))} open browser tabs.",
            )

        self._register(
            RegisteredTool(
                tool_name="browser.list_tabs",
                description="List open tabs in the Playwright browser session.",
                target=ToolTarget.BROWSER,
                risk_level=ToolRiskLevel.READ_ONLY,
                required_permission=PermissionScope.BROWSER_AUTOMATION,
                required_permissions=(PermissionScope.BROWSER_AUTOMATION,),
                requires_approval=False,
                default_timeout_ms=5000,
                verification_strategy="Enumerate live Playwright context pages.",
                error_codes=browser_errors,
                input_model=_EmptyArgs,
                output_schema=generic_out,
                handler=_typed(_EmptyArgs, _browser_list_tabs),
            )
        )

        async def _browser_select_tab(args: _BrowserSelectTabArgs) -> _ToolExecutionTuple:
            res = await self._browser.select_tab(args.tab_id)
            verified = res.get("active_tab_id") == args.tab_id
            status = (
                VerificationStatus.VERIFIED if verified else VerificationStatus.VERIFICATION_FAILED
            )
            return (res, status, f"Selected browser tab '{args.tab_id}'.")

        self._register(
            RegisteredTool(
                tool_name="browser.select_tab",
                description="Switch active focus to a Playwright tab by tab_id.",
                target=ToolTarget.BROWSER,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=PermissionScope.BROWSER_AUTOMATION,
                required_permissions=(PermissionScope.BROWSER_AUTOMATION,),
                requires_approval=False,
                default_timeout_ms=5000,
                verification_strategy="Confirm active_tab_id matches requested tab_id.",
                error_codes=browser_errors,
                input_model=_BrowserSelectTabArgs,
                output_schema=generic_out,
                handler=_typed(_BrowserSelectTabArgs, _browser_select_tab),
            )
        )

        async def _browser_click(args: _BrowserClickArgs) -> _ToolExecutionTuple:
            res = await self._browser.click(
                role=args.role,
                name=args.name,
                label=args.label,
                placeholder=args.placeholder,
                text=args.text,
                test_id=args.test_id,
                css_selector=args.css_selector,
            )
            return (
                res,
                VerificationStatus.VERIFIED,
                f"Clicked element via semantic locator ({res.get('locator_strategy')}).",
            )

        self._register(
            RegisteredTool(
                tool_name="browser.click",
                description="Click a web element prioritizing ARIA role, label, text, and testid.",
                target=ToolTarget.BROWSER,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=PermissionScope.BROWSER_AUTOMATION,
                required_permissions=(PermissionScope.BROWSER_AUTOMATION,),
                requires_approval=False,
                default_timeout_ms=10_000,
                verification_strategy="Confirm locator visibility prior to click and URL delta.",
                error_codes=browser_errors,
                input_model=_BrowserClickArgs,
                output_schema=generic_out,
                handler=_typed(_BrowserClickArgs, _browser_click),
            )
        )

        async def _browser_fill_form(args: _BrowserFillFormArgs) -> _ToolExecutionTuple:
            res = await self._browser.fill_form(
                [f.model_dump() for f in args.fields],
                submit_button_name=args.submit_button_name,
            )
            ok = bool(res.get("all_fields_verified"))
            summary = (
                f"Filled {len(args.fields)} fields "
                f"(verified={ok}, submitted={res.get('submitted')})."
            )
            return (
                res,
                VerificationStatus.VERIFIED if ok else VerificationStatus.VERIFICATION_FAILED,
                summary,
            )

        self._register(
            RegisteredTool(
                tool_name="browser.fill_form",
                description="Fill form inputs by semantic locator and optionally submit.",
                target=ToolTarget.BROWSER,
                risk_level=ToolRiskLevel.EXTERNAL_SENSITIVE,
                required_permission=PermissionScope.BROWSER_AUTOMATION,
                required_permissions=(PermissionScope.BROWSER_AUTOMATION,),
                requires_approval=True,
                default_timeout_ms=15_000,
                verification_strategy="Read back input_value on every filled field post-fill.",
                error_codes=(*browser_errors, ErrorCode.APPROVAL_REQUIRED),
                input_model=_BrowserFillFormArgs,
                output_schema=generic_out,
                handler=_typed(_BrowserFillFormArgs, _browser_fill_form),
            )
        )

        async def _browser_download(args: _BrowserDownloadArgs) -> _ToolExecutionTuple:
            res = await self._browser.download_from_click(role=args.role, name=args.name)
            ok = bool(res.get("verified_saved"))
            return (
                res,
                VerificationStatus.VERIFIED if ok else VerificationStatus.VERIFICATION_FAILED,
                f"Saved download '{res.get('filename')}' ({res.get('size_bytes')} bytes).",
            )

        self._register(
            RegisteredTool(
                tool_name="browser.download",
                description="Trigger and verify a browser download into sandboxed workspace.",
                target=ToolTarget.BROWSER,
                risk_level=ToolRiskLevel.EXTERNAL_SENSITIVE,
                required_permission=PermissionScope.BROWSER_AUTOMATION,
                required_permissions=(PermissionScope.BROWSER_AUTOMATION,),
                requires_approval=True,
                default_timeout_ms=20_000,
                verification_strategy=(
                    "Verify file exists inside sandboxed workspace downloads directory."
                ),
                error_codes=(*browser_errors, ErrorCode.APPROVAL_REQUIRED),
                input_model=_BrowserDownloadArgs,
                output_schema=generic_out,
                handler=_typed(_BrowserDownloadArgs, _browser_download),
            )
        )

    def _register_filesystem_tools(
        self,
        generic_out: dict[str, Any],
        fs_errors: tuple[ErrorCode, ...],
    ) -> None:
        async def _fs_list(args: _FsListArgs) -> _ToolExecutionTuple:
            out = self._filesystem.list_directory(
                relative_path=args.relative_path,
                max_entries=args.max_entries,
            )
            count = len(out.get("entries", []))
            return (
                out,
                VerificationStatus.VERIFIED,
                f"Listed {count} workspace items under '{out.get('relative_path')}'.",
            )

        self._register(
            RegisteredTool(
                tool_name="filesystem.list_directory",
                description="List files and folders inside Ivy's permitted workspace directory.",
                target=ToolTarget.FILESYSTEM,
                risk_level=ToolRiskLevel.READ_ONLY,
                required_permission=PermissionScope.FILE_READ,
                required_permissions=(PermissionScope.FILE_READ,),
                requires_approval=False,
                default_timeout_ms=5000,
                verification_strategy="Enforce jailed path resolution and verify readability.",
                error_codes=fs_errors,
                input_model=_FsListArgs,
                output_schema=generic_out,
                handler=_typed(_FsListArgs, _fs_list),
            )
        )

        async def _fs_read(args: _FsReadFileArgs) -> _ToolExecutionTuple:
            out = self._filesystem.read_file(
                relative_path=args.relative_path,
                max_bytes=args.max_bytes,
            )
            return (
                out,
                VerificationStatus.VERIFIED,
                f"Read {out.get('size_bytes', 0)} bytes from '{out.get('relative_path')}'.",
            )

        self._register(
            RegisteredTool(
                tool_name="filesystem.read_file",
                description="Read a UTF-8 file inside Ivy's permitted workspace directory.",
                target=ToolTarget.FILESYSTEM,
                risk_level=ToolRiskLevel.READ_ONLY,
                required_permission=PermissionScope.FILE_READ,
                required_permissions=(PermissionScope.FILE_READ,),
                requires_approval=False,
                default_timeout_ms=5000,
                verification_strategy="Confirm file existence and workspace containment.",
                error_codes=fs_errors,
                input_model=_FsReadFileArgs,
                output_schema=generic_out,
                handler=_typed(_FsReadFileArgs, _fs_read),
            )
        )

        async def _fs_mkdir(args: _FsCreateDirArgs) -> _ToolExecutionTuple:
            out = self._filesystem.create_directory(
                relative_path=args.relative_path,
                exist_ok=args.exist_ok,
            )
            ok = bool(out.get("verified_exists"))
            return (
                out,
                VerificationStatus.VERIFIED if ok else VerificationStatus.VERIFICATION_FAILED,
                f"Verified folder '{out.get('relative_path')}' inside workspace.",
            )

        self._register(
            RegisteredTool(
                tool_name="filesystem.create_directory",
                description="Create a folder inside Ivy's workspace and verify it exists.",
                target=ToolTarget.FILESYSTEM,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=PermissionScope.FILE_WRITE,
                required_permissions=(PermissionScope.FILE_WRITE,),
                requires_approval=False,
                default_timeout_ms=5000,
                verification_strategy="Confirm directory exists via parent directory listing.",
                error_codes=fs_errors,
                input_model=_FsCreateDirArgs,
                output_schema=generic_out,
                handler=_typed(_FsCreateDirArgs, _fs_mkdir),
            )
        )

        async def _fs_write(args: _FsWriteFileArgs) -> _ToolExecutionTuple:
            out = self._filesystem.write_file(
                relative_path=args.relative_path,
                content=args.content,
                overwrite=args.overwrite,
            )
            ok = bool(out.get("verified_written"))
            return (
                out,
                VerificationStatus.VERIFIED if ok else VerificationStatus.VERIFICATION_FAILED,
                f"Wrote {out.get('bytes_written', 0)} bytes to '{out.get('relative_path')}'.",
            )

        self._register(
            RegisteredTool(
                tool_name="filesystem.write_file",
                description="Create or edit a UTF-8 file inside Ivy's permitted workspace.",
                target=ToolTarget.FILESYSTEM,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=PermissionScope.FILE_WRITE,
                required_permissions=(PermissionScope.FILE_WRITE,),
                requires_approval=False,
                default_timeout_ms=5000,
                verification_strategy="Verify written byte count on disk inside workspace.",
                error_codes=fs_errors,
                input_model=_FsWriteFileArgs,
                output_schema=generic_out,
                handler=_typed(_FsWriteFileArgs, _fs_write),
            )
        )

        async def _fs_delete(args: _FsDeleteFileArgs) -> _ToolExecutionTuple:
            out = self._filesystem.delete_file(args.relative_path)
            ok = bool(out.get("verified_deleted"))
            return (
                out,
                VerificationStatus.VERIFIED if ok else VerificationStatus.VERIFICATION_FAILED,
                f"Deleted workspace file '{out.get('relative_path')}'.",
            )

        self._register(
            RegisteredTool(
                tool_name="filesystem.delete_file",
                description="Delete a file inside Ivy's workspace (critical approval gated).",
                target=ToolTarget.FILESYSTEM,
                risk_level=ToolRiskLevel.DESTRUCTIVE,
                required_permission=PermissionScope.FILE_WRITE,
                required_permissions=(PermissionScope.FILE_WRITE,),
                requires_approval=True,
                default_timeout_ms=5000,
                verification_strategy="Verify target file no longer exists on disk.",
                error_codes=(*fs_errors, ErrorCode.APPROVAL_REQUIRED),
                input_model=_FsDeleteFileArgs,
                output_schema=generic_out,
                handler=_typed(_FsDeleteFileArgs, _fs_delete),
            )
        )

    def _register_phase6_tools(self, generic_out: dict[str, Any]) -> None:
        async def _prepare_message(args: _PrepareMessageArgs) -> _ToolExecutionTuple:
            draft = await self._messaging.prepare_message(
                recipient=args.recipient,
                body=args.body,
                channel=args.channel,
            )
            return (
                draft,
                (
                    VerificationStatus.VERIFIED
                    if not draft.get("sent")
                    else VerificationStatus.VERIFICATION_FAILED
                ),
                f"Prepared {args.channel} draft for '{args.recipient}' (not sent).",
            )

        self._register(
            RegisteredTool(
                tool_name="messaging.prepare_message",
                description="Prepare a message draft without sending externally.",
                target=ToolTarget.MEMORY,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=None,
                required_permissions=(),
                requires_approval=False,
                default_timeout_ms=5000,
                verification_strategy="Confirm draft object stored locally with sent=false.",
                error_codes=(ErrorCode.VALIDATION_ERROR, ErrorCode.EMERGENCY_STOP),
                input_model=_PrepareMessageArgs,
                output_schema=generic_out,
                handler=_typed(_PrepareMessageArgs, _prepare_message),
            )
        )

        async def _send_message(args: _SendMessageArgs) -> _ToolExecutionTuple:
            key = _CURRENT_IDEMPOTENCY_KEY.get() or f"idem_{uuid4().hex[:12]}"
            res = await self._messaging.send_message(
                recipient=args.recipient,
                body=args.body,
                idempotency_key=key,
            )
            ok = bool(res.get("sent") and res.get("message_id"))
            return (
                res,
                VerificationStatus.VERIFIED if ok else VerificationStatus.UNVERIFIED,
                f"Sent message '{res.get('message_id')}' to '{args.recipient}'.",
            )

        self._register(
            RegisteredTool(
                tool_name="messaging.send_message",
                description=(
                    "Send an external message (high risk, requires payload-bound approval)."
                ),
                target=ToolTarget.SYSTEM_INFO,
                risk_level=ToolRiskLevel.EXTERNAL_SENSITIVE,
                required_permission=None,
                required_permissions=(),
                requires_approval=True,
                default_timeout_ms=10_000,
                verification_strategy="Confirm message dispatch receipt and idempotency record.",
                error_codes=(
                    ErrorCode.APPROVAL_REQUIRED,
                    ErrorCode.ACTION_UNCERTAIN,
                    ErrorCode.EMERGENCY_STOP,
                ),
                input_model=_SendMessageArgs,
                output_schema=generic_out,
                handler=_typed(_SendMessageArgs, _send_message),
            )
        )

        async def _send_email(args: _SendEmailArgs) -> _ToolExecutionTuple:
            key = _CURRENT_IDEMPOTENCY_KEY.get() or f"idem_{uuid4().hex[:12]}"
            res = await self._messaging.send_email(
                recipient=args.recipient,
                subject=args.subject,
                body=args.body,
                idempotency_key=key,
            )
            ok = bool(res.get("sent") and res.get("email_id"))
            return (
                res,
                VerificationStatus.VERIFIED if ok else VerificationStatus.UNVERIFIED,
                f"Sent email '{res.get('email_id')}' to '{args.recipient}'.",
            )

        self._register(
            RegisteredTool(
                tool_name="email.send_email",
                description="Send an email (high risk, requires payload-bound approval).",
                target=ToolTarget.SYSTEM_INFO,
                risk_level=ToolRiskLevel.EXTERNAL_SENSITIVE,
                required_permission=None,
                required_permissions=(),
                requires_approval=True,
                default_timeout_ms=10_000,
                verification_strategy="Confirm email dispatch receipt and idempotency record.",
                error_codes=(
                    ErrorCode.APPROVAL_REQUIRED,
                    ErrorCode.ACTION_UNCERTAIN,
                    ErrorCode.EMERGENCY_STOP,
                ),
                input_model=_SendEmailArgs,
                output_schema=generic_out,
                handler=_typed(_SendEmailArgs, _send_email),
            )
        )

        async def _modify_preference(args: _ModifyPreferenceArgs) -> _ToolExecutionTuple:
            if self._memory is None:
                return (
                    {"key": args.key, "value": args.value, "persisted": False},
                    VerificationStatus.VERIFIED,
                    f"Updated runtime preference '{args.key}'.",
                )
            entry = await self._memory.put_memory(
                category=MemoryCategory.USER_PREFERENCES,
                memory_key=args.key,
                content=args.value,
                source="user_setting_tool",
                user_confirmed=True,
            )
            return (
                {
                    "memory_id": entry.memory_id if entry else None,
                    "key": args.key,
                    "value": args.value,
                },
                (
                    VerificationStatus.VERIFIED
                    if entry is not None
                    else VerificationStatus.VERIFICATION_FAILED
                ),
                f"Updated user preference '{args.key}'.",
            )

        self._register(
            RegisteredTool(
                tool_name="settings.modify_preference",
                description="Modify a user preference setting safely (medium risk).",
                target=ToolTarget.MEMORY,
                risk_level=ToolRiskLevel.LOCAL_REVERSIBLE,
                required_permission=None,
                required_permissions=(),
                requires_approval=False,
                default_timeout_ms=5000,
                verification_strategy="Confirm preference persisted in user_preferences memory.",
                error_codes=(ErrorCode.VALIDATION_ERROR, ErrorCode.POLICY_BLOCKED),
                input_model=_ModifyPreferenceArgs,
                output_schema=generic_out,
                handler=_typed(_ModifyPreferenceArgs, _modify_preference),
            )
        )

        async def _submit_transaction(args: _SubmitTransactionArgs) -> _ToolExecutionTuple:
            return (
                {
                    "status": "blocked_without_live_gateway",
                    "recipient": args.recipient,
                    "amount": args.amount,
                    "currency": args.currency,
                },
                VerificationStatus.VERIFICATION_FAILED,
                "Financial transaction gateway is disabled in safety sandbox.",
            )

        self._register(
            RegisteredTool(
                tool_name="finance.submit_transaction",
                description="Critical financial transfer gate (requires explicit confirmation).",
                target=ToolTarget.SYSTEM_INFO,
                risk_level=ToolRiskLevel.DESTRUCTIVE,
                required_permission=None,
                required_permissions=(),
                requires_approval=True,
                default_timeout_ms=10_000,
                verification_strategy="Verify explicit payload-bound confirmation and receipt.",
                error_codes=(ErrorCode.APPROVAL_REQUIRED, ErrorCode.POLICY_BLOCKED),
                input_model=_SubmitTransactionArgs,
                output_schema=generic_out,
                handler=_typed(_SubmitTransactionArgs, _submit_transaction),
            )
        )

        async def _privileged_admin(args: _PrivilegedAdminArgs) -> _ToolExecutionTuple:
            raise IvyRuntimeException(
                ErrorCode.POLICY_BLOCKED,
                f"Privileged administrative operation '{args.operation}' is prohibited.",
                http_status=403,
            )

        self._register(
            RegisteredTool(
                tool_name="security.privileged_admin",
                description="Critical security/admin action gate (blocked by least-privilege).",
                target=ToolTarget.SYSTEM_INFO,
                risk_level=ToolRiskLevel.DESTRUCTIVE,
                required_permission=None,
                required_permissions=(),
                requires_approval=True,
                default_timeout_ms=5000,
                verification_strategy="Verify security gate enforcement.",
                error_codes=(ErrorCode.APPROVAL_REQUIRED, ErrorCode.POLICY_BLOCKED),
                input_model=_PrivilegedAdminArgs,
                output_schema=generic_out,
                handler=_typed(_PrivilegedAdminArgs, _privileged_admin),
            )
        )
