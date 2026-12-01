"""
AUTO-GENERATED FILE — DO NOT EDIT MANUALLY.
Source of truth: packages/contracts/schemas/*.schema.json and events/*.schema.json
Regenerate with: pnpm contracts:generate
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Literal, Union

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

SCHEMA_VERSION: Literal["1.0.0"] = "1.0.0"

class ApprovalDecider(StrEnum):
    USER = "user"
    SYSTEM_TIMEOUT = "system_timeout"
    EMERGENCY_STOP = "emergency_stop"


class ApprovalOutcome(StrEnum):
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


ContractId = Annotated[str, Field(min_length=1, max_length=128, pattern="^[a-zA-Z0-9._:-]+$")]


IsoTimestamp = AwareDatetime


SchemaVersion = Literal["1.0.0"]


class ApprovalDecision(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    approval_id: ContractId
    outcome: ApprovalOutcome
    decided_by: ApprovalDecider
    reason: str | None = Field(default=None, max_length=500)
    decided_at: IsoTimestamp


class ApprovalDecidedEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["approval.decided"]
    decision: ApprovalDecision


class ToolRiskLevel(StrEnum):
    READ_ONLY = "read_only"
    LOCAL_REVERSIBLE = "local_reversible"
    EXTERNAL_SENSITIVE = "external_sensitive"
    DESTRUCTIVE = "destructive"


class ApprovalRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    approval_id: ContractId
    task_id: ContractId
    call_id: ContractId
    tool_name: str = Field(min_length=1, max_length=128, pattern="^[a-z][a-z0-9_.]*$")
    risk_level: ToolRiskLevel
    action_summary: str = Field(min_length=1, max_length=500)
    affected_targets: list[str]
    idempotency_key: str = Field(min_length=8, max_length=128, pattern="^[a-zA-Z0-9._:-]+$")
    requested_at: IsoTimestamp
    expires_at: IsoTimestamp


class ApprovalRequestedEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["approval.requested"]
    approval: ApprovalRequest


class EmergencyStopSource(StrEnum):
    USER = "user"
    SYSTEM = "system"


class EmergencyStopTriggeredEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["security.emergency_stop"]
    reason: str = Field(min_length=1, max_length=500)
    triggered_by: EmergencyStopSource


class DesktopPlatform(StrEnum):
    MACOS = "macos"
    WINDOWS = "windows"
    LINUX = "linux"


class PermissionGrantState(StrEnum):
    GRANTED = "granted"
    DENIED = "denied"
    PROMPT = "prompt"
    RESTRICTED = "restricted"
    UNAVAILABLE = "unavailable"


class PermissionScope(StrEnum):
    MICROPHONE = "microphone"
    WAKE_WORD = "wake_word"
    SCREEN_OBSERVATION = "screen_observation"
    ACCESSIBILITY = "accessibility"
    BROWSER_AUTOMATION = "browser_automation"
    DESKTOP_AUTOMATION = "desktop_automation"
    FILE_READ = "file_read"
    FILE_WRITE = "file_write"
    APPLICATION_LAUNCH = "application_launch"
    NOTIFICATIONS = "notifications"


class PermissionEntry(BaseModel):

    model_config = ConfigDict(extra="forbid")

    scope: PermissionScope
    os_state: PermissionGrantState
    user_enabled: bool
    active_now: bool
    reason: str | None = Field(default=None, max_length=300)
    updated_at: IsoTimestamp


class PermissionSnapshot(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    platform: DesktopPlatform
    entries: list[PermissionEntry]
    emergency_stop_active: bool
    captured_at: IsoTimestamp


class PermissionSnapshotEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["permission.snapshot"]
    snapshot: PermissionSnapshot


class ErrorCode(StrEnum):
    VALIDATION_ERROR = "validation_error"
    UNAUTHORIZED_IPC = "unauthorized_ipc"
    PERMISSION_DENIED = "permission_denied"
    APPROVAL_REQUIRED = "approval_required"
    APPROVAL_DENIED = "approval_denied"
    POLICY_BLOCKED = "policy_blocked"
    TOOL_TIMEOUT = "tool_timeout"
    TOOL_EXECUTION_FAILED = "tool_execution_failed"
    VERIFICATION_FAILED = "verification_failed"
    UNCERTAIN_SIDE_EFFECT = "uncertain_side_effect"
    CANCELLED = "cancelled"
    EMERGENCY_STOP = "emergency_stop"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    INTERNAL_ERROR = "internal_error"


class ErrorSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class IvyError(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    code: ErrorCode
    severity: ErrorSeverity
    message: str = Field(min_length=1, max_length=1000)
    retryable: bool
    correlation_id: str | None = Field(default=None, min_length=1, max_length=128)
    details: dict[str, Any] | None = Field(default=None)
    timestamp: IsoTimestamp


class RuntimeErrorEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["runtime.error"]
    error: IvyError


class LocaleCode(StrEnum):
    """Supported conversation locale (English, Hindi, Hinglish)."""
    EN_IN = "en-IN"
    EN_US = "en-US"
    HI_IN = "hi-IN"
    HI_LATN = "hi-Latn"


class TaskPriority(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class TaskStatus(StrEnum):
    QUEUED = "queued"
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"


class VerificationStatus(StrEnum):
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    VERIFICATION_FAILED = "verification_failed"
    NOT_APPLICABLE = "not_applicable"


class TaskStep(BaseModel):

    model_config = ConfigDict(extra="forbid")

    step_id: ContractId
    title: str = Field(min_length=1, max_length=200)
    status: TaskStatus
    tool_call_id: ContractId | None = Field(default=None)
    verification: VerificationStatus


class Task(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    task_id: ContractId
    status: TaskStatus
    priority: TaskPriority
    locale: LocaleCode
    prompt: str = Field(min_length=1, max_length=8000)
    steps: list[TaskStep]
    result_summary: str | None = Field(default=None, max_length=4000)
    error: IvyError | None = Field(default=None)
    created_at: IsoTimestamp
    updated_at: IsoTimestamp


class TaskUpdatedEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["task.updated"]
    task: Task


JsonMap = dict[str, Any]


class ToolTarget(StrEnum):
    BROWSER = "browser"
    DESKTOP_UI = "desktop_ui"
    FILESYSTEM = "filesystem"
    APPLICATION = "application"
    MEMORY = "memory"
    SYSTEM_INFO = "system_info"


class ToolCall(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    call_id: ContractId
    task_id: ContractId
    tool_name: str = Field(min_length=1, max_length=128, pattern="^[a-z][a-z0-9_.]*$")
    target: ToolTarget
    risk_level: ToolRiskLevel
    arguments: JsonMap
    idempotency_key: str = Field(min_length=8, max_length=128, pattern="^[a-zA-Z0-9._:-]+$")
    requires_approval: bool
    timeout_ms: int = Field(ge=100, le=300000)
    created_at: IsoTimestamp


class ToolCallRequestedEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["tool.call_requested"]
    tool_call: ToolCall


class ToolResultStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED_BY_POLICY = "blocked_by_policy"
    AWAITING_APPROVAL = "awaiting_approval"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    UNCERTAIN = "uncertain"


class ToolResult(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    call_id: ContractId
    task_id: ContractId
    status: ToolResultStatus
    verification: VerificationStatus
    verification_summary: str | None = Field(default=None, max_length=1000)
    output: dict[str, Any] | None = Field(default=None)
    error: IvyError | None = Field(default=None)
    duration_ms: int = Field(ge=0)
    completed_at: IsoTimestamp


class ToolResultRecordedEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["tool.result_recorded"]
    tool_result: ToolResult


class VoiceGender(StrEnum):
    FEMALE = "female"
    MALE = "male"


class VoiceProviderKind(StrEnum):
    OPENAI_REALTIME = "openai_realtime"
    DECOUPLED_STT_TTS = "decoupled_stt_tts"
    UNCONFIGURED = "unconfigured"


class VoiceSessionState(StrEnum):
    IDLE = "idle"
    WAKE_LISTENING = "wake_listening"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    INTERRUPTED = "interrupted"
    MUTED = "muted"
    ERROR = "error"


class VoiceSession(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    session_id: ContractId
    state: VoiceSessionState
    locale: LocaleCode
    voice_gender: VoiceGender
    provider: VoiceProviderKind
    wake_word_enabled: bool
    wake_word_phrase: str = Field(min_length=1, max_length=64)
    barge_in_supported: bool
    active_mic_capture: bool
    started_at: IsoTimestamp
    updated_at: IsoTimestamp


class VoiceSessionUpdatedEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["voice.session_updated"]
    session: VoiceSession


AppEventPayload = Annotated[
    Union[
        TaskUpdatedEvent,
        ToolCallRequestedEvent,
        ToolResultRecordedEvent,
        ApprovalRequestedEvent,
        ApprovalDecidedEvent,
        PermissionSnapshotEvent,
        VoiceSessionUpdatedEvent,
        EmergencyStopTriggeredEvent,
        RuntimeErrorEvent,
    ],
    Field(discriminator="event_type"),
]


class AppEventEnvelope(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    event_id: ContractId
    sequence: int = Field(ge=0)
    correlation_id: ContractId | None = Field(default=None)
    emitted_at: IsoTimestamp
    payload: AppEventPayload


class CreateTaskRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    prompt: str = Field(min_length=1, max_length=8000)
    locale: LocaleCode
    priority: TaskPriority
    session_id: ContractId | None = Field(default=None)


class CredentialSource(StrEnum):
    KEYCHAIN = "keychain"
    ENV = "env"
    UNCONFIGURED = "unconfigured"


class ProviderId(StrEnum):
    OPENAI = "openai"
    ELEVENLABS = "elevenlabs"
    DEEPGRAM = "deepgram"


class ProviderConfigStatus(BaseModel):

    model_config = ConfigDict(extra="forbid")

    provider: ProviderId
    configured: bool
    source: CredentialSource
    updated_at: IsoTimestamp


class RuntimeCapabilities(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    phase: str = Field(min_length=1, max_length=64)
    ai_planner_enabled: bool
    voice_pipeline_enabled: bool
    browser_automation_enabled: bool
    desktop_automation_enabled: bool
    supported_locales: list[LocaleCode]
    providers: list[ProviderConfigStatus]
    captured_at: IsoTimestamp


class RuntimeHealthState(StrEnum):
    STARTING = "starting"
    OK = "ok"
    DEGRADED = "degraded"
    STOPPING = "stopping"
    STOPPED = "stopped"


class RuntimeHealth(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    status: RuntimeHealthState
    service: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=64)
    python_version: str = Field(min_length=1, max_length=64)
    host_bound: Literal["127.0.0.1"]
    port: int = Field(ge=0, le=65535)
    uptime_ms: int = Field(ge=0)
    emergency_stop_active: bool
    checked_at: IsoTimestamp


__all__ = [
    "SCHEMA_VERSION",
    "ApprovalDecider",
    "ApprovalOutcome",
    "ContractId",
    "IsoTimestamp",
    "SchemaVersion",
    "ApprovalDecision",
    "ApprovalDecidedEvent",
    "ToolRiskLevel",
    "ApprovalRequest",
    "ApprovalRequestedEvent",
    "EmergencyStopSource",
    "EmergencyStopTriggeredEvent",
    "DesktopPlatform",
    "PermissionGrantState",
    "PermissionScope",
    "PermissionEntry",
    "PermissionSnapshot",
    "PermissionSnapshotEvent",
    "ErrorCode",
    "ErrorSeverity",
    "IvyError",
    "RuntimeErrorEvent",
    "LocaleCode",
    "TaskPriority",
    "TaskStatus",
    "VerificationStatus",
    "TaskStep",
    "Task",
    "TaskUpdatedEvent",
    "JsonMap",
    "ToolTarget",
    "ToolCall",
    "ToolCallRequestedEvent",
    "ToolResultStatus",
    "ToolResult",
    "ToolResultRecordedEvent",
    "VoiceGender",
    "VoiceProviderKind",
    "VoiceSessionState",
    "VoiceSession",
    "VoiceSessionUpdatedEvent",
    "AppEventPayload",
    "AppEventEnvelope",
    "CreateTaskRequest",
    "CredentialSource",
    "ProviderId",
    "ProviderConfigStatus",
    "RuntimeCapabilities",
    "RuntimeHealthState",
    "RuntimeHealth",
]
