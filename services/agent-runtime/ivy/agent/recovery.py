"""Bounded retry, exponential backoff, state-inspection, and ACTION_UNCERTAIN recovery."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from ivy_contracts import (
    ErrorCode,
    PermissionSnapshot,
    PlanStep,
    ToolResult,
    ToolResultStatus,
    VerificationStatus,
)

from ivy.agent.models import CancellationToken, RecoveryPolicy
from ivy.persistence.sqlite import SqliteDatabase
from ivy.tools.registry import ToolRegistry


@dataclass(frozen=True)
class RecoveryDecision:
    """Outcome of inspecting system state and deciding whether to retry or pause."""

    outcome: Literal["already_succeeded", "retry_allowed", "action_uncertain", "permanent_fail"]
    reason: str
    backoff_seconds: float = 0.0
    verified_output: dict[str, Any] | None = None


class RecoveryEngine:
    """Handles bounded retries, pre-retry state inspection, and uncertain external outcomes."""

    def __init__(
        self,
        *,
        tools: ToolRegistry,
        db: SqliteDatabase,
        policy: RecoveryPolicy | None = None,
    ) -> None:
        self._tools = tools
        self._db = db
        self._policy = policy or RecoveryPolicy()

    async def evaluate_failure(
        self,
        *,
        step: PlanStep,
        result: ToolResult,
        attempt: int,
        permissions: PermissionSnapshot,
        token: CancellationToken,
    ) -> RecoveryDecision:
        token.raise_if_cancelled()

        # 1. Policy blocks, permission denials, or validation errors are non-retryable.
        if result.status == ToolResultStatus.BLOCKED_BY_POLICY:
            return RecoveryDecision(
                outcome="permanent_fail",
                reason=result.error.message if result.error else "Blocked by policy.",
            )
        if result.error and result.error.code in (
            ErrorCode.VALIDATION_ERROR,
            ErrorCode.PERMISSION_DENIED,
            ErrorCode.POLICY_BLOCKED,
            ErrorCode.UNSUPPORTED_APPLICATION,
            ErrorCode.APPROVAL_DENIED,
            ErrorCode.EMERGENCY_STOP,
        ):
            return RecoveryDecision(
                outcome="permanent_fail",
                reason=result.error.message,
            )

        # 2. Uncertain external side effects MUST NOT be retried blindly.
        is_external = step.risk_tier in ("high", "critical")
        if result.status == ToolResultStatus.UNCERTAIN or (
            result.error and result.error.code == ErrorCode.ACTION_UNCERTAIN
        ):
            return RecoveryDecision(
                outcome="action_uncertain",
                reason=(
                    result.error.message
                    if result.error
                    else (
                        "ACTION_UNCERTAIN: External action outcome cannot be verified; "
                        "user input required."
                    )
                ),
            )

        if is_external and result.status == ToolResultStatus.TIMED_OUT:
            return RecoveryDecision(
                outcome="action_uncertain",
                reason=(
                    f"ACTION_UNCERTAIN: Step '{step.title}' timed out on an external action; "
                    "please verify whether it succeeded before deciding to retry."
                ),
            )

        # 3. Inspect state before retrying so already-applied changes aren't duplicated.
        inspected = await self._inspect_state_before_retry(step=step, permissions=permissions)
        if inspected is not None:
            return inspected

        # 4. Bounded retries with exponential backoff.
        max_retries = min(step.max_retries or self._policy.max_retries, self._policy.max_retries)
        if attempt >= max_retries:
            return RecoveryDecision(
                outcome="permanent_fail",
                reason=(
                    f"Exhausted bounded retries ({max_retries}) for '{step.title}': "
                    f"{result.error.message if result.error else result.status.value}"
                ),
            )

        delay = min(
            self._policy.base_delay_seconds * (self._policy.backoff_multiplier**attempt),
            self._policy.max_delay_seconds,
        )
        return RecoveryDecision(
            outcome="retry_allowed",
            reason=f"State check clear; scheduling retry {attempt + 1}/{max_retries}.",
            backoff_seconds=delay,
        )

    async def _inspect_state_before_retry(
        self,
        *,
        step: PlanStep,
        permissions: PermissionSnapshot,
    ) -> RecoveryDecision | None:
        # Persistent idempotency ledger check first.
        ledger = await self._db.get_idempotency_record(step.idempotency_key)
        if ledger is not None:
            if ledger.status == "succeeded" and ledger.result_json:
                parsed = ToolResult.model_validate_json(ledger.result_json)
                return RecoveryDecision(
                    outcome="already_succeeded",
                    reason="State inspection via idempotency ledger confirmed prior success.",
                    verified_output=parsed.output,
                )
            if ledger.status == "uncertain":
                return RecoveryDecision(
                    outcome="action_uncertain",
                    reason=(
                        "ACTION_UNCERTAIN: Idempotency ledger shows an unverified external "
                        "execution; manual verification required."
                    ),
                )

        # Read-only tool state inspection before retrying local/browser/desktop actions.
        if step.tool_name == "filesystem.create_directory":
            rel_path = str(step.arguments.get("relative_path", ""))
            parent = str(Path(rel_path).parent).replace("\\", "/")
            name = Path(rel_path).name
            _, list_res = await self._tools.execute(
                tool_name="filesystem.list_directory",
                arguments={"relative_path": parent if parent else "."},
                permissions=permissions,
            )
            if list_res.status == ToolResultStatus.SUCCEEDED and list_res.output:
                entries = list_res.output.get("entries", [])
                if any(e.get("name") == name and e.get("kind") == "dir" for e in entries):
                    return RecoveryDecision(
                        outcome="already_succeeded",
                        reason=f"State inspection confirmed directory '{rel_path}' already exists.",
                        verified_output={"relative_path": rel_path, "verified_exists": True},
                    )

        if step.tool_name == "desktop.open_application":
            app_id = str(step.arguments.get("app_id", "")).lower()
            _, win_res = await self._tools.execute(
                tool_name="desktop.list_windows",
                arguments={},
                permissions=permissions,
            )
            if (
                win_res.status == ToolResultStatus.SUCCEEDED
                and win_res.verification == VerificationStatus.VERIFIED
                and win_res.output
            ):
                windows = win_res.output.get("windows", [])
                if any(app_id in str(w.get("app_name", "")).lower() for w in windows):
                    return RecoveryDecision(
                        outcome="already_succeeded",
                        reason=f"State inspection confirmed '{app_id}' window is already open.",
                        verified_output={"app_id": app_id, "launched": True},
                    )

        if step.tool_name == "browser.open_url":
            target_url = str(step.arguments.get("url", ""))
            _, tabs_res = await self._tools.execute(
                tool_name="browser.list_tabs",
                arguments={},
                permissions=permissions,
            )
            if tabs_res.status == ToolResultStatus.SUCCEEDED and tabs_res.output:
                tabs = tabs_res.output.get("tabs", [])
                if any(target_url in str(t.get("url", "")) for t in tabs):
                    return RecoveryDecision(
                        outcome="already_succeeded",
                        reason=(
                            f"State inspection confirmed browser tab already open "
                            f"at '{target_url}'."
                        ),
                        verified_output={"final_url": target_url, "verified_loaded": True},
                    )

        return None
