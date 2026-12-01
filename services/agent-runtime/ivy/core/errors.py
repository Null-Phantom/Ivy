"""Typed runtime errors mapped directly to the shared IvyError contract."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from ivy_contracts import SCHEMA_VERSION, ErrorCode, ErrorSeverity, IvyError


class IvyRuntimeException(Exception):
    """Base exception for explicit, structured error propagation."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        severity: ErrorSeverity = ErrorSeverity.ERROR,
        retryable: bool = False,
        http_status: int = 500,
        correlation_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.severity = severity
        self.message = message
        self.retryable = retryable
        self.http_status = http_status
        self.correlation_id = correlation_id
        self.details = details

    def to_contract(self) -> IvyError:
        return IvyError(
            schema_version=SCHEMA_VERSION,
            code=self.code,
            severity=self.severity,
            message=self.message,
            retryable=self.retryable,
            correlation_id=self.correlation_id,
            details=self.details,
            timestamp=datetime.now(UTC),
        )
