"""Local-first SQLite persistence, SQL migrations, and task/approval repositories."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import aiosqlite
from ivy_contracts import ApprovalDecision, ApprovalRequest, Task


class SqliteDatabase:
    """Manages local SQLite connection, migrations, tasks, and approval audit logs."""

    def __init__(self, db_path: Path, migrations_dir: Path) -> None:
        self.db_path = db_path
        self.migrations_dir = migrations_dir

    async def initialize(self) -> list[str]:
        """Create database directory if needed and apply unapplied `.sql` migrations."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        migration_files = sorted(self.migrations_dir.glob("*.sql"))
        applied_now: list[str] = []

        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("PRAGMA journal_mode=WAL;")
            await db.execute("PRAGMA foreign_keys=ON;")
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
                """
            )
            cursor = await db.execute("SELECT version FROM schema_migrations")
            rows = await cursor.fetchall()
            already_applied = {row[0] for row in rows}

            for file_path in migration_files:
                version = file_path.stem
                if version in already_applied:
                    continue
                sql = file_path.read_text(encoding="utf-8")
                await db.executescript(sql)
                await db.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (version, datetime.now(UTC).isoformat()),
                )
                applied_now.append(version)

            await db.commit()

        return applied_now

    async def upsert_task(self, task: Task) -> None:
        payload_json = task.model_dump_json()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO tasks (
                    task_id, schema_version, status, priority, locale,
                    prompt, payload_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    status = excluded.status,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    task.task_id,
                    task.schema_version,
                    task.status.value,
                    task.priority.value,
                    task.locale.value,
                    task.prompt,
                    payload_json,
                    task.created_at.isoformat(),
                    task.updated_at.isoformat(),
                ),
            )
            await db.commit()

    async def get_task(self, task_id: str) -> Task | None:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "SELECT payload_json FROM tasks WHERE task_id = ?",
                (task_id,),
            )
            row = await cursor.fetchone()
        if row is None:
            return None
        return Task.model_validate_json(str(row[0]))

    async def list_tasks(self, limit: int = 50) -> list[Task]:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "SELECT payload_json FROM tasks ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            )
            rows = await cursor.fetchall()
        return [Task.model_validate_json(str(row[0])) for row in rows]

    async def record_approval_request(self, approval: ApprovalRequest) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT OR REPLACE INTO approval_audit_log (
                    approval_id, task_id, call_id, tool_name, risk_level,
                    idempotency_key, outcome, decided_by, requested_at, decided_at
                )
                VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, ?, NULL)
                """,
                (
                    approval.approval_id,
                    approval.task_id,
                    approval.call_id,
                    approval.tool_name,
                    approval.risk_level.value,
                    approval.idempotency_key,
                    approval.requested_at.isoformat(),
                ),
            )
            await db.commit()

    async def record_approval_decision(self, decision: ApprovalDecision) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                UPDATE approval_audit_log
                SET outcome = ?, decided_by = ?, decided_at = ?
                WHERE approval_id = ?
                """,
                (
                    decision.outcome.value,
                    decision.decided_by.value,
                    decision.decided_at.isoformat(),
                    decision.approval_id,
                ),
            )
            await db.commit()
