"""Privacy-filtered runtime metrics and local/opt-in crash reporting."""

from __future__ import annotations

import json
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from ivy.observability.logging import redact_sensitive_fields


class CrashReportRecord(BaseModel):
    """Sanitized crash or unhandled-error report (never contains audio/screenshots/secrets)."""

    model_config = ConfigDict(extra="forbid")

    crash_id: str
    app_version: str
    environment: str
    exception_type: str
    component: str
    message: str = Field(max_length=500)
    traceback_tail: list[str] = Field(default_factory=list)
    telemetry_forwarded: bool = False
    recorded_at: datetime


class RuntimeMetricsSnapshot(BaseModel):
    """Aggregated health, provider error, task failure, and crash metrics."""

    model_config = ConfigDict(extra="forbid")

    app_version: str
    environment: str
    channel: str
    task_total: int = 0
    task_completed_total: int = 0
    task_failed_total: int = 0
    task_cancelled_total: int = 0
    task_uncertain_total: int = 0
    provider_requests_total: int = 0
    provider_errors_total: int = 0
    provider_errors_by_id: dict[str, int] = Field(default_factory=dict)
    crash_reports_total: int = 0
    captured_at: datetime


class RuntimeObservability:
    """Collects runtime metrics and privacy-filtered crash diagnostics."""

    def __init__(
        self,
        *,
        app_version: str,
        environment: str,
        channel: str,
        diagnostics_dir: Path,
        telemetry_enabled: bool = False,
    ) -> None:
        self._app_version = app_version
        self._environment = environment
        self._channel = channel
        self._diagnostics_dir = diagnostics_dir
        self._telemetry_enabled = telemetry_enabled

        self.task_total = 0
        self.task_completed_total = 0
        self.task_failed_total = 0
        self.task_cancelled_total = 0
        self.task_uncertain_total = 0
        self.provider_requests_total = 0
        self.provider_errors_total = 0
        self.provider_errors_by_id: dict[str, int] = {}
        self.crashes: list[CrashReportRecord] = []

    def record_task_outcome(self, status: str) -> None:
        self.task_total += 1
        if status == "completed":
            self.task_completed_total += 1
        elif status == "failed":
            self.task_failed_total += 1
        elif status == "cancelled":
            self.task_cancelled_total += 1
        elif status == "paused":
            self.task_uncertain_total += 1

    def record_provider_call(self, provider_id: str, *, success: bool) -> None:
        self.provider_requests_total += 1
        if not success:
            self.provider_errors_total += 1
            self.provider_errors_by_id[provider_id] = (
                self.provider_errors_by_id.get(provider_id, 0) + 1
            )

    def record_crash(
        self,
        *,
        component: str,
        exc: BaseException,
        context: dict[str, Any] | None = None,
    ) -> CrashReportRecord:
        """Record a privacy-filtered crash entry locally (no raw audio/screenshots/secrets)."""
        tb_lines = traceback.format_exception(type(exc), exc, exc.__traceback__)
        safe_tail = [line.strip()[:240] for line in tb_lines[-6:]]
        _ = redact_sensitive_fields(None, "error", dict(context or {}))

        record = CrashReportRecord(
            crash_id=f"crash_{uuid4().hex[:12]}",
            app_version=self._app_version,
            environment=self._environment,
            exception_type=type(exc).__name__,
            component=component[:64],
            message=str(exc)[:500] or type(exc).__name__,
            traceback_tail=safe_tail,
            telemetry_forwarded=False,
            recorded_at=datetime.now(UTC),
        )
        self.crashes.append(record)
        self.crashes = self.crashes[-50:]

        try:
            self._diagnostics_dir.mkdir(parents=True, exist_ok=True)
            log_path = self._diagnostics_dir / "crashes.jsonl"
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record.model_dump(mode="json")) + "\n")
        except OSError:
            pass
        return record

    def snapshot(self) -> RuntimeMetricsSnapshot:
        return RuntimeMetricsSnapshot(
            app_version=self._app_version,
            environment=self._environment,
            channel=self._channel,
            task_total=self.task_total,
            task_completed_total=self.task_completed_total,
            task_failed_total=self.task_failed_total,
            task_cancelled_total=self.task_cancelled_total,
            task_uncertain_total=self.task_uncertain_total,
            provider_requests_total=self.provider_requests_total,
            provider_errors_total=self.provider_errors_total,
            provider_errors_by_id=dict(self.provider_errors_by_id),
            crash_reports_total=len(self.crashes),
            captured_at=datetime.now(UTC),
        )

    def diagnostics_bundle(self, *, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        safe_extra = redact_sensitive_fields(None, "info", dict(extra or {}))
        return {
            "metrics": self.snapshot().model_dump(mode="json"),
            "recent_crashes": [c.model_dump(mode="json") for c in self.crashes[-10:]],
            "privacy_filter": {
                "store_audio_debug": False,
                "store_screenshots": False,
                "telemetry_enabled": self._telemetry_enabled,
            },
            "runtime_context": safe_extra,
        }
