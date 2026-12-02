"""Typed messaging and email draft/dispatch adapters with idempotency tracking."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable
from uuid import uuid4


@runtime_checkable
class MessagingAdapter(Protocol):
    """Protocol for safe draft preparation and confirmed external message dispatch."""

    async def prepare_message(
        self, *, recipient: str, body: str, channel: str = "message"
    ) -> dict[str, Any]: ...

    async def send_message(
        self, *, recipient: str, body: str, idempotency_key: str
    ) -> dict[str, Any]: ...

    async def send_email(
        self, *, recipient: str, subject: str, body: str, idempotency_key: str
    ) -> dict[str, Any]: ...


class LocalSandboxMessagingAdapter:
    """Controlled local messaging adapter recording drafts and confirmed dispatches."""

    def __init__(self) -> None:
        self.drafts: list[dict[str, Any]] = []
        self.sent_messages: list[dict[str, Any]] = []
        self.sent_emails: list[dict[str, Any]] = []

    async def prepare_message(
        self, *, recipient: str, body: str, channel: str = "message"
    ) -> dict[str, Any]:
        draft = {
            "draft_id": f"draft_{uuid4().hex[:12]}",
            "channel": channel,
            "recipient": recipient,
            "body": body,
            "prepared_only": True,
            "sent": False,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self.drafts.append(draft)
        return draft

    async def send_message(
        self, *, recipient: str, body: str, idempotency_key: str
    ) -> dict[str, Any]:
        record = {
            "message_id": f"msg_{uuid4().hex[:12]}",
            "recipient": recipient,
            "body": body,
            "idempotency_key": idempotency_key,
            "sent": True,
            "sent_at": datetime.now(UTC).isoformat(),
        }
        self.sent_messages.append(record)
        return record

    async def send_email(
        self, *, recipient: str, subject: str, body: str, idempotency_key: str
    ) -> dict[str, Any]:
        record = {
            "email_id": f"email_{uuid4().hex[:12]}",
            "recipient": recipient,
            "subject": subject,
            "body": body,
            "idempotency_key": idempotency_key,
            "sent": True,
            "sent_at": datetime.now(UTC).isoformat(),
        }
        self.sent_emails.append(record)
        return record
