"""Local-first SQLite persistence, SQL migrations, and task/approval/checkpoint/memory repos."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite
from ivy_contracts import (
    SCHEMA_VERSION,
    ApprovalDecision,
    ApprovalRequest,
    MemoryCategory,
    MemoryEntry,
    MemorySettings,
    Task,
    ToolResult,
)


@dataclass(frozen=True)
class CheckpointRecord:
    checkpoint_id: str
    task_id: str
    thread_id: str
    checkpoint_ns: str
    parent_checkpoint_id: str | None
    step_index: int
    lifecycle_state: str
    state_json: str
    metadata_json: str
    created_at: str


@dataclass(frozen=True)
class CheckpointWriteRecord:
    thread_id: str
    checkpoint_ns: str
    checkpoint_id: str
    write_task_id: str
    idx: int
    channel: str
    value_type: str
    value_json: str


@dataclass(frozen=True)
class IdempotencyRecord:
    idempotency_key: str
    tool_name: str
    payload_hash: str
    task_id: str
    status: str
    result_json: str | None
    created_at: str
    updated_at: str


class SqliteDatabase:
    """Manages local SQLite connection, migrations, tasks, checkpoints, ledger, and memory."""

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
                    str(task.status),
                    str(task.priority),
                    str(task.locale),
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
        payload_json = approval.model_dump_json()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT OR REPLACE INTO approval_audit_log (
                    approval_id, task_id, call_id, tool_name, risk_level,
                    idempotency_key, outcome, decided_by, requested_at, decided_at,
                    payload_hash, payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, ?, NULL, ?, ?)
                """,
                (
                    approval.approval_id,
                    approval.task_id,
                    approval.call_id,
                    approval.tool_name,
                    approval.risk_level.value,
                    approval.idempotency_key,
                    approval.requested_at.isoformat(),
                    approval.payload_hash,
                    payload_json,
                ),
            )
            await db.commit()

    async def get_pending_approval_for_task(self, task_id: str) -> ApprovalRequest | None:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """
                SELECT payload_json FROM approval_audit_log
                WHERE task_id = ? AND outcome IS NULL AND payload_json IS NOT NULL
                ORDER BY requested_at DESC LIMIT 1
                """,
                (task_id,),
            )
            row = await cursor.fetchone()
        if row is None or row[0] is None:
            return None
        return ApprovalRequest.model_validate_json(str(row[0]))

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

    async def save_checkpoint(self, record: CheckpointRecord) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT OR REPLACE INTO task_checkpoints (
                    checkpoint_id, task_id, thread_id, checkpoint_ns,
                    parent_checkpoint_id, step_index, lifecycle_state,
                    state_json, metadata_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.checkpoint_id,
                    record.task_id,
                    record.thread_id,
                    record.checkpoint_ns,
                    record.parent_checkpoint_id,
                    record.step_index,
                    record.lifecycle_state,
                    record.state_json,
                    record.metadata_json,
                    record.created_at,
                ),
            )
            await db.commit()

    async def get_checkpoint(
        self,
        *,
        thread_id: str,
        checkpoint_ns: str = "",
        checkpoint_id: str | None = None,
    ) -> CheckpointRecord | None:
        async with aiosqlite.connect(self.db_path) as db:
            if checkpoint_id is not None:
                cursor = await db.execute(
                    """
                    SELECT checkpoint_id, task_id, thread_id, checkpoint_ns,
                           parent_checkpoint_id, step_index, lifecycle_state,
                           state_json, metadata_json, created_at
                    FROM task_checkpoints
                    WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
                    """,
                    (thread_id, checkpoint_ns, checkpoint_id),
                )
            else:
                cursor = await db.execute(
                    """
                    SELECT checkpoint_id, task_id, thread_id, checkpoint_ns,
                           parent_checkpoint_id, step_index, lifecycle_state,
                           state_json, metadata_json, created_at
                    FROM task_checkpoints
                    WHERE thread_id = ? AND checkpoint_ns = ?
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (thread_id, checkpoint_ns),
                )
            row = await cursor.fetchone()
        if row is None:
            return None
        return CheckpointRecord(
            checkpoint_id=str(row[0]),
            task_id=str(row[1]),
            thread_id=str(row[2]),
            checkpoint_ns=str(row[3]),
            parent_checkpoint_id=str(row[4]) if row[4] is not None else None,
            step_index=int(row[5]),
            lifecycle_state=str(row[6]),
            state_json=str(row[7]),
            metadata_json=str(row[8]),
            created_at=str(row[9]),
        )

    async def list_checkpoints(
        self,
        *,
        thread_id: str | None = None,
        task_id: str | None = None,
        checkpoint_ns: str | None = None,
        limit: int = 50,
    ) -> list[CheckpointRecord]:
        async with aiosqlite.connect(self.db_path) as db:
            if thread_id is not None and checkpoint_ns is not None:
                cursor = await db.execute(
                    """
                    SELECT checkpoint_id, task_id, thread_id, checkpoint_ns,
                           parent_checkpoint_id, step_index, lifecycle_state,
                           state_json, metadata_json, created_at
                    FROM task_checkpoints
                    WHERE thread_id = ? AND checkpoint_ns = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (thread_id, checkpoint_ns, limit),
                )
            elif task_id is not None:
                cursor = await db.execute(
                    """
                    SELECT checkpoint_id, task_id, thread_id, checkpoint_ns,
                           parent_checkpoint_id, step_index, lifecycle_state,
                           state_json, metadata_json, created_at
                    FROM task_checkpoints
                    WHERE task_id = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (task_id, limit),
                )
            elif thread_id is not None:
                cursor = await db.execute(
                    """
                    SELECT checkpoint_id, task_id, thread_id, checkpoint_ns,
                           parent_checkpoint_id, step_index, lifecycle_state,
                           state_json, metadata_json, created_at
                    FROM task_checkpoints
                    WHERE thread_id = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (thread_id, limit),
                )
            else:
                cursor = await db.execute(
                    """
                    SELECT checkpoint_id, task_id, thread_id, checkpoint_ns,
                           parent_checkpoint_id, step_index, lifecycle_state,
                           state_json, metadata_json, created_at
                    FROM task_checkpoints
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (limit,),
                )
            rows = await cursor.fetchall()
        return [
            CheckpointRecord(
                checkpoint_id=str(row[0]),
                task_id=str(row[1]),
                thread_id=str(row[2]),
                checkpoint_ns=str(row[3]),
                parent_checkpoint_id=str(row[4]) if row[4] is not None else None,
                step_index=int(row[5]),
                lifecycle_state=str(row[6]),
                state_json=str(row[7]),
                metadata_json=str(row[8]),
                created_at=str(row[9]),
            )
            for row in rows
        ]

    async def save_checkpoint_writes(self, writes: list[CheckpointWriteRecord]) -> None:
        if not writes:
            return
        now = datetime.now(UTC).isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            for w in writes:
                await db.execute(
                    """
                    INSERT OR REPLACE INTO task_checkpoint_writes (
                        thread_id, checkpoint_ns, checkpoint_id, write_task_id,
                        idx, channel, value_type, value_json, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        w.thread_id,
                        w.checkpoint_ns,
                        w.checkpoint_id,
                        w.write_task_id,
                        w.idx,
                        w.channel,
                        w.value_type,
                        w.value_json,
                        now,
                    ),
                )
            await db.commit()

    async def list_checkpoint_writes(
        self,
        *,
        thread_id: str,
        checkpoint_ns: str,
        checkpoint_id: str,
    ) -> list[CheckpointWriteRecord]:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """
                SELECT thread_id, checkpoint_ns, checkpoint_id, write_task_id,
                       idx, channel, value_type, value_json
                FROM task_checkpoint_writes
                WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
                ORDER BY idx ASC
                """,
                (thread_id, checkpoint_ns, checkpoint_id),
            )
            rows = await cursor.fetchall()
        return [
            CheckpointWriteRecord(
                thread_id=str(row[0]),
                checkpoint_ns=str(row[1]),
                checkpoint_id=str(row[2]),
                write_task_id=str(row[3]),
                idx=int(row[4]),
                channel=str(row[5]),
                value_type=str(row[6]),
                value_json=str(row[7]),
            )
            for row in rows
        ]

    async def get_idempotency_record(self, idempotency_key: str) -> IdempotencyRecord | None:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """
                SELECT idempotency_key, tool_name, payload_hash, task_id,
                       status, result_json, created_at, updated_at
                FROM idempotency_ledger
                WHERE idempotency_key = ?
                """,
                (idempotency_key,),
            )
            row = await cursor.fetchone()
        if row is None:
            return None
        return IdempotencyRecord(
            idempotency_key=str(row[0]),
            tool_name=str(row[1]),
            payload_hash=str(row[2]),
            task_id=str(row[3]),
            status=str(row[4]),
            result_json=str(row[5]) if row[5] is not None else None,
            created_at=str(row[6]),
            updated_at=str(row[7]),
        )

    async def upsert_idempotency_record(
        self,
        *,
        idempotency_key: str,
        tool_name: str,
        payload_hash: str,
        task_id: str,
        status: str,
        result: ToolResult | None = None,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        result_json = result.model_dump_json() if result is not None else None
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO idempotency_ledger (
                    idempotency_key, tool_name, payload_hash, task_id,
                    status, result_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(idempotency_key) DO UPDATE SET
                    status = excluded.status,
                    result_json = excluded.result_json,
                    updated_at = excluded.updated_at
                """,
                (
                    idempotency_key,
                    tool_name,
                    payload_hash,
                    task_id,
                    status,
                    result_json,
                    now,
                    now,
                ),
            )
            await db.commit()

    async def get_memory_settings(self) -> MemorySettings:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """
                SELECT memory_enabled, capture_conversation_history,
                       capture_task_history, updated_at
                FROM memory_settings WHERE id = 1
                """
            )
            row = await cursor.fetchone()
        if row is None:
            return MemorySettings(
                schema_version=SCHEMA_VERSION,
                memory_enabled=True,
                capture_conversation_history=True,
                capture_task_history=True,
                updated_at=datetime.now(UTC),
            )
        return MemorySettings(
            schema_version=SCHEMA_VERSION,
            memory_enabled=bool(row[0]),
            capture_conversation_history=bool(row[1]),
            capture_task_history=bool(row[2]),
            updated_at=datetime.fromisoformat(str(row[3])),
        )

    async def upsert_memory_settings(self, settings: MemorySettings) -> MemorySettings:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO memory_settings (
                    id, memory_enabled, capture_conversation_history,
                    capture_task_history, updated_at
                )
                VALUES (1, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    memory_enabled = excluded.memory_enabled,
                    capture_conversation_history = excluded.capture_conversation_history,
                    capture_task_history = excluded.capture_task_history,
                    updated_at = excluded.updated_at
                """,
                (
                    int(settings.memory_enabled),
                    int(settings.capture_conversation_history),
                    int(settings.capture_task_history),
                    settings.updated_at.isoformat(),
                ),
            )
            await db.commit()
        return settings

    async def upsert_memory_record(self, entry: MemoryEntry) -> MemoryEntry:
        meta_json = json.dumps(entry.metadata) if entry.metadata is not None else None
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO memory_records (
                    memory_id, category, memory_key, content, metadata_json,
                    source, user_confirmed, expires_at, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(memory_id) DO UPDATE SET
                    category = excluded.category,
                    memory_key = excluded.memory_key,
                    content = excluded.content,
                    metadata_json = excluded.metadata_json,
                    user_confirmed = excluded.user_confirmed,
                    expires_at = excluded.expires_at,
                    updated_at = excluded.updated_at
                """,
                (
                    entry.memory_id,
                    entry.category.value,
                    entry.memory_key,
                    entry.content,
                    meta_json,
                    entry.source,
                    int(entry.user_confirmed),
                    entry.expires_at.isoformat() if entry.expires_at else None,
                    entry.created_at.isoformat(),
                    entry.updated_at.isoformat(),
                ),
            )
            await db.commit()
        return entry

    async def get_memory_record(self, memory_id: str) -> MemoryEntry | None:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """
                SELECT memory_id, category, memory_key, content, metadata_json,
                       source, user_confirmed, expires_at, created_at, updated_at
                FROM memory_records WHERE memory_id = ?
                """,
                (memory_id,),
            )
            row = await cursor.fetchone()
        if row is None:
            return None
        return self._row_to_memory_entry(row)

    async def list_memory_records(
        self,
        *,
        category: MemoryCategory | None = None,
        limit: int = 100,
    ) -> list[MemoryEntry]:
        async with aiosqlite.connect(self.db_path) as db:
            if category is not None:
                cursor = await db.execute(
                    """
                    SELECT memory_id, category, memory_key, content, metadata_json,
                           source, user_confirmed, expires_at, created_at, updated_at
                    FROM memory_records
                    WHERE category = ?
                    ORDER BY updated_at DESC LIMIT ?
                    """,
                    (category.value, limit),
                )
            else:
                cursor = await db.execute(
                    """
                    SELECT memory_id, category, memory_key, content, metadata_json,
                           source, user_confirmed, expires_at, created_at, updated_at
                    FROM memory_records
                    ORDER BY updated_at DESC LIMIT ?
                    """,
                    (limit,),
                )
            rows = await cursor.fetchall()
        return [self._row_to_memory_entry(row) for row in rows]

    async def delete_memory_record(self, memory_id: str) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "DELETE FROM memory_records WHERE memory_id = ?",
                (memory_id,),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def clear_memory_category(self, category: MemoryCategory) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "DELETE FROM memory_records WHERE category = ?",
                (category.value,),
            )
            await db.commit()
            return int(cursor.rowcount)

    @staticmethod
    def _row_to_memory_entry(row: Any) -> MemoryEntry:
        meta = json.loads(str(row[4])) if row[4] is not None else None
        return MemoryEntry(
            schema_version=SCHEMA_VERSION,
            memory_id=str(row[0]),
            category=MemoryCategory(str(row[1])),
            memory_key=str(row[2]),
            content=str(row[3]),
            metadata=meta,
            source=str(row[5]),
            user_confirmed=bool(row[6]),
            expires_at=datetime.fromisoformat(str(row[7])) if row[7] else None,
            created_at=datetime.fromisoformat(str(row[8])),
            updated_at=datetime.fromisoformat(str(row[9])),
        )
