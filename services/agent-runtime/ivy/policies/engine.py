"""Deterministic tool execution policy engine (Phase 0 baseline)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ivy_contracts import (
    ErrorCode,
    PermissionGrantState,
    PermissionScope,
    PermissionSnapshot,
    ToolCall,
    ToolRiskLevel,
    ToolTarget,
)

PROHIBITED_SHELL_PREFIXES = (
    "shell.",
    "os.exec",
    "os.system",
    "subprocess.",
    "bash",
    "powershell",
    "cmd.",
    "eval",
)

TARGET_TO_SCOPE: dict[ToolTarget, PermissionScope | None] = {
    ToolTarget.BROWSER: PermissionScope.BROWSER_AUTOMATION,
    ToolTarget.DESKTOP_UI: PermissionScope.DESKTOP_AUTOMATION,
    ToolTarget.APPLICATION: PermissionScope.APPLICATION_LAUNCH,
    ToolTarget.FILESYSTEM: PermissionScope.FILE_WRITE,
    ToolTarget.MEMORY: None,
    ToolTarget.SYSTEM_INFO: None,
}


@dataclass(frozen=True)
class PolicyDecision:
    """Result of deterministic policy evaluation for a typed ToolCall."""

    decision: Literal["allow", "require_approval", "deny"]
    reason: str
    error_code: ErrorCode | None = None


class PolicyEngine:
    """Evaluates typed ToolCall intents against permissions, safety rules, and emergency stop."""

    def evaluate(
        self,
        tool_call: ToolCall,
        permissions: PermissionSnapshot,
        required_permissions: tuple[PermissionScope, ...] | list[PermissionScope] | None = None,
        approval_granted: bool = False,
    ) -> PolicyDecision:
        if permissions.emergency_stop_active:
            return PolicyDecision(
                decision="deny",
                reason="Emergency stop is active; all tool execution is suspended.",
                error_code=ErrorCode.EMERGENCY_STOP,
            )

        lowered_name = tool_call.tool_name.lower()
        if any(lowered_name.startswith(prefix) for prefix in PROHIBITED_SHELL_PREFIXES):
            return PolicyDecision(
                decision="deny",
                reason="Arbitrary shell or OS command execution tools are strictly prohibited.",
                error_code=ErrorCode.POLICY_BLOCKED,
            )

        scopes_to_check = (
            list(required_permissions)
            if required_permissions is not None
            else ([scope] if (scope := self._required_scope(tool_call)) is not None else [])
        )
        for required_scope in scopes_to_check:
            entry = next(
                (item for item in permissions.entries if item.scope == required_scope),
                None,
            )
            if entry is None:
                return PolicyDecision(
                    decision="deny",
                    reason=f"Permission state for '{required_scope}' is unavailable.",
                    error_code=ErrorCode.PERMISSION_DENIED,
                )
            if not entry.user_enabled or entry.os_state != PermissionGrantState.GRANTED:
                return PolicyDecision(
                    decision="deny",
                    reason=(
                        f"Capability '{required_scope}' is not granted and enabled "
                        f"(os_state={entry.os_state}, user_enabled={entry.user_enabled})."
                    ),
                    error_code=ErrorCode.PERMISSION_DENIED,
                )

        if not approval_granted and (
            tool_call.requires_approval
            or tool_call.risk_level
            in (
                ToolRiskLevel.EXTERNAL_SENSITIVE,
                ToolRiskLevel.DESTRUCTIVE,
            )
        ):
            return PolicyDecision(
                decision="require_approval",
                reason=(
                    f"Tool '{tool_call.tool_name}' ({tool_call.risk_level}) "
                    "requires explicit user confirmation before execution."
                ),
                error_code=ErrorCode.APPROVAL_REQUIRED,
            )

        return PolicyDecision(decision="allow", reason="Permitted by active policy.")

    @staticmethod
    def _required_scope(tool_call: ToolCall) -> PermissionScope | None:
        if tool_call.tool_name == "desktop.capture_screen":
            return PermissionScope.SCREEN_OBSERVATION
        if tool_call.tool_name in (
            "desktop.find_element",
            "desktop.list_windows",
            "desktop.get_active_window",
        ):
            return PermissionScope.ACCESSIBILITY
        if tool_call.target == ToolTarget.FILESYSTEM and tool_call.risk_level == (
            ToolRiskLevel.READ_ONLY
        ):
            return PermissionScope.FILE_READ
        return TARGET_TO_SCOPE[tool_call.target]
