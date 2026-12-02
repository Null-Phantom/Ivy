"""User-controlled memory manager separating preferences, history, facts, and temp context."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from ivy_contracts import (
    SCHEMA_VERSION,
    ErrorCode,
    ErrorSeverity,
    MemoryCategory,
    MemoryEntry,
    MemorySettings,
)

from ivy.agent.sanitization import detect_sensitive_categories
from ivy.core.errors import IvyRuntimeException
from ivy.persistence.sqlite import SqliteDatabase


class MemoryManager:
    """Manages inspectable, editable, deletable, and toggleable user memory categories."""

    def __init__(self, db: SqliteDatabase) -> None:
        self._db = db
        self._temporary_context: dict[str, MemoryEntry] = {}

    async def get_settings(self) -> MemorySettings:
        return await self._db.get_memory_settings()

    async def update_settings(
        self,
        *,
        memory_enabled: bool | None = None,
        capture_conversation_history: bool | None = None,
        capture_task_history: bool | None = None,
    ) -> MemorySettings:
        current = await self._db.get_memory_settings()
        updated = current.model_copy(
            update={
                "memory_enabled": (
                    current.memory_enabled if memory_enabled is None else memory_enabled
                ),
                "capture_conversation_history": (
                    current.capture_conversation_history
                    if capture_conversation_history is None
                    else capture_conversation_history
                ),
                "capture_task_history": (
                    current.capture_task_history
                    if capture_task_history is None
                    else capture_task_history
                ),
                "updated_at": datetime.now(UTC),
            }
        )
        return await self._db.upsert_memory_settings(updated)

    async def put_memory(
        self,
        *,
        category: MemoryCategory,
        memory_key: str,
        content: str,
        source: str = "user",
        user_confirmed: bool = False,
        metadata: dict[str, Any] | None = None,
        ttl_seconds: int | None = None,
        automatic: bool = False,
    ) -> MemoryEntry | None:
        """Create a memory entry, enforcing disabled state and sensitive-data rejection."""
        settings = await self.get_settings()
        if automatic and not settings.memory_enabled:
            return None
        if (
            automatic
            and category == MemoryCategory.CONVERSATION_HISTORY
            and not settings.capture_conversation_history
        ):
            return None
        if (
            automatic
            and category == MemoryCategory.TASK_HISTORY
            and not settings.capture_task_history
        ):
            return None

        sensitive_hits = detect_sensitive_categories(content)
        if sensitive_hits:
            if automatic:
                # Never automatically store secrets, passwords, payment cards, or tokens.
                return None
            raise IvyRuntimeException(
                ErrorCode.POLICY_BLOCKED,
                "Sensitive credentials or payment details cannot be stored in memory "
                f"(detected: {', '.join(sensitive_hits)}).",
                severity=ErrorSeverity.WARNING,
                http_status=400,
            )

        now = datetime.now(UTC)
        expires_at = now + timedelta(seconds=ttl_seconds) if ttl_seconds is not None else None
        entry = MemoryEntry(
            schema_version=SCHEMA_VERSION,
            memory_id=f"mem_{uuid4().hex[:14]}",
            category=category,
            memory_key=memory_key.strip()[:128],
            content=content.strip()[:4000],
            metadata=metadata,
            source=source.strip()[:64],
            user_confirmed=user_confirmed,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )

        if category == MemoryCategory.TEMPORARY_CONTEXT:
            self._temporary_context[entry.memory_id] = entry
            return entry

        return await self._db.upsert_memory_record(entry)

    async def list_memories(
        self,
        *,
        category: MemoryCategory | None = None,
        limit: int = 100,
    ) -> list[MemoryEntry]:
        now = datetime.now(UTC)
        results: list[MemoryEntry] = []

        if category in (None, MemoryCategory.TEMPORARY_CONTEXT):
            active_temp: dict[str, MemoryEntry] = {}
            for mid, item in self._temporary_context.items():
                if item.expires_at is None or item.expires_at > now:
                    active_temp[mid] = item
                    results.append(item)
            self._temporary_context = active_temp

        if category != MemoryCategory.TEMPORARY_CONTEXT:
            persisted = await self._db.list_memory_records(category=category, limit=limit)
            results.extend(p for p in persisted if p.expires_at is None or p.expires_at > now)

        results.sort(key=lambda e: e.updated_at, reverse=True)
        return results[:limit]

    async def get_memory(self, memory_id: str) -> MemoryEntry:
        if memory_id in self._temporary_context:
            return self._temporary_context[memory_id]
        found = await self._db.get_memory_record(memory_id)
        if found is None:
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                f"Memory entry '{memory_id}' was not found.",
                severity=ErrorSeverity.WARNING,
                http_status=404,
            )
        return found

    async def update_memory(
        self,
        memory_id: str,
        *,
        content: str | None = None,
        memory_key: str | None = None,
        user_confirmed: bool | None = None,
    ) -> MemoryEntry:
        existing = await self.get_memory(memory_id)
        next_content = existing.content if content is None else content.strip()
        if not next_content:
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                "Memory content cannot be empty.",
                severity=ErrorSeverity.WARNING,
                http_status=422,
            )
        sensitive_hits = detect_sensitive_categories(next_content)
        if sensitive_hits:
            raise IvyRuntimeException(
                ErrorCode.POLICY_BLOCKED,
                "Sensitive credentials or payment details cannot be saved to memory "
                f"(detected: {', '.join(sensitive_hits)}).",
                severity=ErrorSeverity.WARNING,
                http_status=400,
            )

        updated = existing.model_copy(
            update={
                "content": next_content[:4000],
                "memory_key": (
                    existing.memory_key if memory_key is None else memory_key.strip()[:128]
                ),
                "user_confirmed": (
                    existing.user_confirmed if user_confirmed is None else user_confirmed
                ),
                "updated_at": datetime.now(UTC),
            }
        )
        if updated.category == MemoryCategory.TEMPORARY_CONTEXT:
            self._temporary_context[memory_id] = updated
            return updated
        return await self._db.upsert_memory_record(updated)

    async def delete_memory(self, memory_id: str) -> bool:
        if memory_id in self._temporary_context:
            del self._temporary_context[memory_id]
            return True
        return await self._db.delete_memory_record(memory_id)

    async def clear_conversation_history(self) -> int:
        return await self._db.clear_memory_category(MemoryCategory.CONVERSATION_HISTORY)

    async def clear_temporary_context(self) -> int:
        count = len(self._temporary_context)
        self._temporary_context.clear()
        return count

    async def retrieve_prompt_context(self, *, limit: int = 8) -> list[str]:
        settings = await self.get_settings()
        if not settings.memory_enabled:
            return []
        entries: list[MemoryEntry] = []
        for cat in (MemoryCategory.USER_PREFERENCES, MemoryCategory.LONG_TERM_FACTS):
            entries.extend(await self.list_memories(category=cat, limit=limit))
        return [f"[{e.category.value}] {e.memory_key}: {e.content}" for e in entries[:limit]]
