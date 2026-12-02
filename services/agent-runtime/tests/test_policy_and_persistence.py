"""Policy engine, event bus, and SQLite migration tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import aiosqlite
from ivy_contracts import (
    SCHEMA_VERSION,
    DesktopPlatform,
    ErrorCode,
    PermissionEntry,
    PermissionGrantState,
    PermissionScope,
    PermissionSnapshot,
    TaskPriority,
    TaskStatus,
    ToolCall,
    ToolRiskLevel,
    ToolTarget,
)

from ivy.events.bus import AppEventBus
from ivy.persistence.sqlite import SqliteDatabase
from ivy.policies.engine import PolicyEngine

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"


def _snapshot(*, browser_granted: bool = True, emergency_stop: bool = False) -> PermissionSnapshot:
    now = datetime.now(UTC)
    return PermissionSnapshot(
        schema_version=SCHEMA_VERSION,
        platform=DesktopPlatform.MACOS,
        emergency_stop_active=emergency_stop,
        captured_at=now,
        entries=[
            PermissionEntry(
                scope=PermissionScope.BROWSER_AUTOMATION,
                os_state=(
                    PermissionGrantState.GRANTED if browser_granted else PermissionGrantState.DENIED
                ),
                user_enabled=browser_granted,
                active_now=False,
                reason=None,
                updated_at=now,
            )
        ],
    )


def _tool_call(
    *,
    tool_name: str = "browser.navigate",
    target: ToolTarget = ToolTarget.BROWSER,
    risk: ToolRiskLevel = ToolRiskLevel.LOCAL_REVERSIBLE,
    requires_approval: bool = False,
) -> ToolCall:
    return ToolCall(
        schema_version=SCHEMA_VERSION,
        call_id="call_01",
        task_id="task_01",
        tool_name=tool_name,
        target=target,
        risk_level=risk,
        arguments={"url": "https://example.com"},
        idempotency_key="idem_key_0001",
        requires_approval=requires_approval,
        timeout_ms=5000,
        created_at=datetime.now(UTC),
    )


def test_policy_blocks_arbitrary_shell_tools() -> None:
    engine = PolicyEngine()
    decision = engine.evaluate(
        _tool_call(tool_name="shell.run", target=ToolTarget.SYSTEM_INFO),
        _snapshot(),
    )
    assert decision.decision == "deny"
    assert decision.error_code == ErrorCode.POLICY_BLOCKED


def test_policy_blocks_when_emergency_stop_active() -> None:
    engine = PolicyEngine()
    decision = engine.evaluate(_tool_call(), _snapshot(emergency_stop=True))
    assert decision.decision == "deny"
    assert decision.error_code == ErrorCode.EMERGENCY_STOP


def test_policy_requires_permission_and_approval_for_sensitive_tools() -> None:
    engine = PolicyEngine()
    denied = engine.evaluate(_tool_call(), _snapshot(browser_granted=False))
    assert denied.decision == "deny"
    assert denied.error_code == ErrorCode.PERMISSION_DENIED

    approval = engine.evaluate(
        _tool_call(risk=ToolRiskLevel.EXTERNAL_SENSITIVE),
        _snapshot(browser_granted=True),
    )
    assert approval.decision == "require_approval"
    assert approval.error_code == ErrorCode.APPROVAL_REQUIRED


async def test_sqlite_migrations_and_event_bus(tmp_path: Path) -> None:
    db_path = tmp_path / "ivy_test.db"
    db = SqliteDatabase(db_path, MIGRATIONS_DIR)

    first = await db.initialize()
    assert first == ["0001_init", "0002_phase6_agent_memory"]
    second = await db.initialize()
    assert second == []

    async with aiosqlite.connect(db_path) as conn:
        cursor = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        tables = {row[0] for row in await cursor.fetchall()}
    assert {
        "schema_migrations",
        "tasks",
        "approval_audit_log",
        "memory_entries",
        "task_checkpoints",
        "task_checkpoint_writes",
        "idempotency_ledger",
        "memory_records",
        "memory_settings",
    } <= tables

    bus = AppEventBus()
    from ivy_contracts import LocaleCode, Task, TaskUpdatedEvent

    now = datetime.now(UTC)
    task = Task(
        schema_version=SCHEMA_VERSION,
        task_id="task_evt_1",
        status=TaskStatus.QUEUED,
        priority=TaskPriority.NORMAL,
        locale=LocaleCode.EN_IN,
        prompt="Verify runtime",
        steps=[],
        created_at=now,
        updated_at=now,
    )
    env = await bus.publish(TaskUpdatedEvent(event_type="task.updated", task=task))
    assert env.sequence == 1
    assert len(bus.history()) == 1
