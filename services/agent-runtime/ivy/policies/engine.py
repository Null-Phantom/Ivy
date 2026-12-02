"""Deterministic tool execution policy engine with risk tiers and payload-bound approvals."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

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


class RiskTier(StrEnum):
    """Four-level Phase 6 risk taxonomy."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


def compute_payload_hash(
    *,
    tool_name: str,
    target: ToolTarget | str,
    arguments: dict[str, Any],
    idempotency_key: str,
) -> str:
    """Compute canonical SHA-256 digest binding an approval to the exact action and payload."""
    canonical = json.dumps(
        {
            "tool_name": tool_name,
            "target": str(target.value if isinstance(target, ToolTarget) else target),
            "arguments": arguments,
            "idempotency_key": idempotency_key,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def classify_risk_tier(tool_call: ToolCall) -> RiskTier:
    """Classify a ToolCall into low / medium / high / critical risk."""
    name = tool_call.tool_name
    if tool_call.risk_level == ToolRiskLevel.DESTRUCTIVE or name in (
        "filesystem.delete_file",
        "finance.submit_transaction",
        "security.privileged_admin",
    ):
        return RiskTier.CRITICAL

    if name == "browser.fill_form":
        if tool_call.arguments.get("submit_button_name"):
            return RiskTier.HIGH
        return RiskTier.MEDIUM

    if tool_call.risk_level == ToolRiskLevel.EXTERNAL_SENSITIVE or name in (
        "messaging.send_message",
        "email.send_email",
        "browser.download",
        "desktop.close_application",
    ):
        return RiskTier.HIGH

    if tool_call.risk_level == ToolRiskLevel.READ_ONLY or name in (
        "desktop.open_application",
        "browser.open_url",
        "browser.search",
    ):
        return RiskTier.LOW

    return RiskTier.MEDIUM


@dataclass(frozen=True)
class PolicyDecision:
    """Result of deterministic policy evaluation for a typed ToolCall."""

    decision: Literal["allow", "require_approval", "deny"]
    reason: str
    error_code: ErrorCode | None = None
    risk_tier: RiskTier = RiskTier.LOW
    payload_hash: str = ""


class PolicyEngine:
    """Evaluates typed ToolCall intents against permissions, risk tiers, and payload bindings."""

    def evaluate(
        self,
        tool_call: ToolCall,
        permissions: PermissionSnapshot,
        required_permissions: tuple[PermissionScope, ...] | list[PermissionScope] | None = None,
        approval_granted: bool = False,
        expected_payload_hash: str | None = None,
        approved_payload_hash: str | None = None,
    ) -> PolicyDecision:
        actual_hash = expected_payload_hash or compute_payload_hash(
            tool_name=tool_call.tool_name,
            target=tool_call.target,
            arguments=tool_call.arguments,
            idempotency_key=tool_call.idempotency_key,
        )
        risk_tier = classify_risk_tier(tool_call)

        if permissions.emergency_stop_active:
            return PolicyDecision(
                decision="deny",
                reason="Emergency stop is active; all tool execution is suspended.",
                error_code=ErrorCode.EMERGENCY_STOP,
                risk_tier=risk_tier,
                payload_hash=actual_hash,
            )

        lowered_name = tool_call.tool_name.lower()
        if any(lowered_name.startswith(prefix) for prefix in PROHIBITED_SHELL_PREFIXES):
            return PolicyDecision(
                decision="deny",
                reason="Arbitrary shell or OS command execution tools are strictly prohibited.",
                error_code=ErrorCode.POLICY_BLOCKED,
                risk_tier=RiskTier.CRITICAL,
                payload_hash=actual_hash,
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
                    risk_tier=risk_tier,
                    payload_hash=actual_hash,
                )
            if not entry.user_enabled or entry.os_state != PermissionGrantState.GRANTED:
                return PolicyDecision(
                    decision="deny",
                    reason=(
                        f"Capability '{required_scope}' is not granted and enabled "
                        f"(os_state={entry.os_state}, user_enabled={entry.user_enabled})."
                    ),
                    error_code=ErrorCode.PERMISSION_DENIED,
                    risk_tier=risk_tier,
                    payload_hash=actual_hash,
                )

        needs_approval = (
            tool_call.requires_approval
            or risk_tier in (RiskTier.HIGH, RiskTier.CRITICAL)
            or tool_call.risk_level
            in (
                ToolRiskLevel.EXTERNAL_SENSITIVE,
                ToolRiskLevel.DESTRUCTIVE,
            )
        )
        # Filling a form without submitting is explicitly medium-risk (no approval gate).
        if (
            tool_call.tool_name == "browser.fill_form"
            and not tool_call.arguments.get("submit_button_name")
        ):
            needs_approval = False

        if needs_approval:
            if not approval_granted:
                return PolicyDecision(
                    decision="require_approval",
                    reason=(
                        f"Tool '{tool_call.tool_name}' (risk={risk_tier.value}) "
                        "requires explicit user confirmation before execution."
                    ),
                    error_code=ErrorCode.APPROVAL_REQUIRED,
                    risk_tier=risk_tier,
                    payload_hash=actual_hash,
                )
            if approved_payload_hash is not None and approved_payload_hash != actual_hash:
                return PolicyDecision(
                    decision="require_approval",
                    reason=(
                        "Approval invalidated because the action payload or target changed "
                        "after confirmation; fresh user approval is required."
                    ),
                    error_code=ErrorCode.APPROVAL_REQUIRED,
                    risk_tier=risk_tier,
                    payload_hash=actual_hash,
                )

        return PolicyDecision(
            decision="allow",
            reason="Permitted by active policy.",
            risk_tier=risk_tier,
            payload_hash=actual_hash,
        )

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
