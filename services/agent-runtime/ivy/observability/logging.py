"""Structured logging with automatic secret/PII redaction and OTel tracing baseline."""

from __future__ import annotations

import logging
import sys
from typing import Any

import structlog
from opentelemetry import trace
from structlog.types import EventDict, WrappedLogger

SENSITIVE_KEY_MARKERS = (
    "token",
    "secret",
    "password",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "credential",
    "sentry_dsn",
    "base64_png",
    "pcm16",
    "raw_audio",
    "screenshot",
    "private_key",
)


def redact_sensitive_fields(
    _logger: WrappedLogger, _method_name: str, event_dict: EventDict
) -> EventDict:
    """Scrub secret-bearing and media-payload keys before structured logs leave the runtime."""
    sanitized: dict[str, Any] = {}
    for key, value in event_dict.items():
        lowered = key.lower()
        if any(marker in lowered for marker in SENSITIVE_KEY_MARKERS):
            sanitized[key] = "[REDACTED]"
        elif isinstance(value, dict):
            sanitized[key] = _redact_dict(value)
        else:
            sanitized[key] = value
    return sanitized


def _redact_dict(payload: dict[Any, Any]) -> dict[Any, Any]:
    cleaned: dict[Any, Any] = {}
    for key, value in payload.items():
        lowered = str(key).lower()
        if any(marker in lowered for marker in SENSITIVE_KEY_MARKERS):
            cleaned[key] = "[REDACTED]"
        elif isinstance(value, dict):
            cleaned[key] = _redact_dict(value)
        else:
            cleaned[key] = value
    return cleaned


def configure_logging(level: str = "INFO") -> None:
    """Configure structured JSON logging on stderr so stdout remains clean for IPC handshake."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(level=numeric_level, format="%(message)s", stream=sys.stderr, force=True)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            redact_sensitive_fields,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
        cache_logger_on_first_use=True,
    )


def get_tracer(name: str = "ivy.agent_runtime") -> trace.Tracer:
    return trace.get_tracer(name)
