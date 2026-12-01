"""Versioned application event bus validated against AppEventEnvelope."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

from ivy_contracts import SCHEMA_VERSION, AppEventEnvelope, AppEventPayload


class AppEventBus:
    """In-process async event bus emitting contract-validated AppEventEnvelope items."""

    def __init__(self, max_history: int = 200) -> None:
        self._sequence = 0
        self._max_history = max_history
        self._history: list[AppEventEnvelope] = []
        self._subscribers: set[asyncio.Queue[AppEventEnvelope]] = set()
        self._lock = asyncio.Lock()

    async def publish(
        self,
        payload: AppEventPayload,
        *,
        correlation_id: str | None = None,
    ) -> AppEventEnvelope:
        async with self._lock:
            self._sequence += 1
            envelope = AppEventEnvelope(
                schema_version=SCHEMA_VERSION,
                event_id=f"evt_{uuid4().hex}",
                sequence=self._sequence,
                correlation_id=correlation_id,
                emitted_at=datetime.now(UTC),
                payload=payload,
            )
            self._history.append(envelope)
            if len(self._history) > self._max_history:
                self._history = self._history[-self._max_history :]
            for queue in list(self._subscribers):
                if not queue.full():
                    queue.put_nowait(envelope)
            return envelope

    def history(self) -> list[AppEventEnvelope]:
        return list(self._history)

    def subscribe(self, maxsize: int = 128) -> asyncio.Queue[AppEventEnvelope]:
        queue: asyncio.Queue[AppEventEnvelope] = asyncio.Queue(maxsize=maxsize)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[AppEventEnvelope]) -> None:
        self._subscribers.discard(queue)
