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
    payload_hash: str | None = Field(default=None, max_length=128)
    decided_at: IsoTimestamp


class ApprovalDecidedEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["approval.decided"]
    decision: ApprovalDecision


JsonMap = dict[str, Any]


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
    payload_hash: str | None = Field(default=None, max_length=128)
    tool_arguments: JsonMap | None = Field(default=None)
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
    ELEMENT_NOT_FOUND = "element_not_found"
    UNSUPPORTED_APPLICATION = "unsupported_application"
    VERIFICATION_FAILED = "verification_failed"
    UNCERTAIN_SIDE_EFFECT = "uncertain_side_effect"
    ACTION_UNCERTAIN = "ACTION_UNCERTAIN"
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


class PlanStep(BaseModel):

    model_config = ConfigDict(extra="forbid")

    step_id: ContractId
    title: str = Field(min_length=1, max_length=200)
    tool_name: str = Field(min_length=1, max_length=128, pattern="^[a-z][a-z0-9_.]*$")
    arguments: JsonMap
    risk_tier: str
    requires_approval: bool
    idempotency_key: str = Field(min_length=8, max_length=128, pattern="^[a-zA-Z0-9._:-]+$")
    timeout_ms: int | None = Field(default=None, ge=100, le=300000)
    max_retries: int | None = Field(default=None, ge=0, le=5)


class TaskPriority(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class TaskStatus(StrEnum):
    RECEIVED = "received"
    UNDERSTANDING = "understanding"
    QUEUED = "queued"
    PLANNING = "planning"
    WAITING_APPROVAL = "waiting_approval"
    AWAITING_APPROVAL = "awaiting_approval"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    RECOVERING = "recovering"
    PAUSED = "paused"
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


class Task(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    task_id: ContractId
    status: TaskStatus
    priority: TaskPriority
    locale: LocaleCode
    prompt: str = Field(min_length=1, max_length=8000)
    steps: list[TaskStep]
    parsed_intent: JsonMap | None = Field(default=None)
    plan: list[PlanStep] | None = Field(default=None)
    current_step_id: ContractId | None = Field(default=None)
    completed_steps: list[ContractId] | None = Field(default=None)
    tool_calls: list[ToolCall] | None = Field(default=None)
    approval_status: str | None = Field(default=None, max_length=64)
    checkpoint_id: str | None = Field(default=None, max_length=128)
    results: list[ToolResult] | None = Field(default=None)
    verification_evidence: list[JsonMap] | None = Field(default=None)
    execution_mode: str | None = Field(default=None, max_length=64)
    idempotency_key: str | None = Field(default=None, max_length=128)
    result_summary: str | None = Field(default=None, max_length=4000)
    error: IvyError | None = Field(default=None)
    created_at: IsoTimestamp
    updated_at: IsoTimestamp


class TaskUpdatedEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["task.updated"]
    task: Task


class ToolCallRequestedEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["tool.call_requested"]
    tool_call: ToolCall


class ToolResultRecordedEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["tool.result_recorded"]
    tool_result: ToolResult


class VisemeId(StrEnum):
    SIL = "sil"
    AA = "aa"
    AO = "ao"
    E = "e"
    IH = "ih"
    OH = "oh"
    UW = "uw"
    FV = "fv"
    S = "s"
    SH = "sh"
    MBP = "mbp"
    KG = "kg"
    TH = "th"


class VoiceVisemeCue(BaseModel):

    model_config = ConfigDict(extra="forbid")

    offset_ms: float = Field(ge=0)
    duration_ms: float = Field(ge=10)
    viseme: VisemeId
    intensity: float = Field(ge=0, le=1)


class VoiceLipSyncFrame(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    turn_id: ContractId
    chunk_sequence: int = Field(ge=0)
    sample_rate: int = Field(ge=8000)
    chunk_duration_ms: float = Field(ge=0)
    rms_level: float = Field(ge=0, le=1)
    visemes: list[VoiceVisemeCue]
    is_final: bool
    timestamp: IsoTimestamp


class VoiceLipSyncEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["voice.lip_sync"]
    frame: VoiceLipSyncFrame


class VoiceMetrics(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    wake_detection_ms: float | None = Field(ge=0)
    stt_latency_ms: float | None = Field(ge=0)
    time_to_first_response_ms: float | None = Field(ge=0)
    time_to_first_audio_ms: float | None = Field(ge=0)
    end_to_end_ms: float | None = Field(ge=0)
    interruption_latency_ms: float | None = Field(ge=0)
    audio_dropouts: int = Field(ge=0)
    idle_cloud_bytes_sent: int = Field(ge=0)
    measured_at: IsoTimestamp


class VoiceMetricsEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["voice.metrics"]
    metrics: VoiceMetrics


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
    wake_word_engine: str | None = Field(default=None)
    barge_in_supported: bool
    active_mic_capture: bool
    muted: bool
    volume: int = Field(ge=0, le=100)
    retain_transcripts: bool
    input_device_id: str | None = Field(default=None, max_length=128)
    output_device_id: str | None = Field(default=None, max_length=128)
    error_message: str | None = Field(default=None, max_length=500)
    started_at: IsoTimestamp
    updated_at: IsoTimestamp


class VoiceSessionUpdatedEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["voice.session_updated"]
    session: VoiceSession


class VoiceTranscript(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    turn_id: ContractId
    role: str
    text: str = Field(max_length=8000)
    detected_locale: LocaleCode
    is_final: bool
    timestamp: IsoTimestamp


class VoiceTranscriptEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    event_type: Literal["voice.transcript"]
    transcript: VoiceTranscript


AppEventPayload = Annotated[
    Union[
        TaskUpdatedEvent,
        ToolCallRequestedEvent,
        ToolResultRecordedEvent,
        ApprovalRequestedEvent,
        ApprovalDecidedEvent,
        PermissionSnapshotEvent,
        VoiceSessionUpdatedEvent,
        VoiceTranscriptEvent,
        VoiceMetricsEvent,
        VoiceLipSyncEvent,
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


class AudioDeviceKind(StrEnum):
    INPUT = "input"
    OUTPUT = "output"


class AudioDeviceInfo(BaseModel):

    model_config = ConfigDict(extra="forbid")

    device_id: ContractId
    name: str = Field(min_length=1, max_length=200)
    kind: AudioDeviceKind
    is_default: bool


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


class MemoryCategory(StrEnum):
    USER_PREFERENCES = "user_preferences"
    CONVERSATION_HISTORY = "conversation_history"
    TASK_HISTORY = "task_history"
    LONG_TERM_FACTS = "long_term_facts"
    TEMPORARY_CONTEXT = "temporary_context"


class MemoryEntry(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    memory_id: ContractId
    category: MemoryCategory
    memory_key: str = Field(min_length=1, max_length=128)
    content: str = Field(min_length=1, max_length=4000)
    metadata: JsonMap | None = Field(default=None)
    source: str = Field(min_length=1, max_length=64)
    user_confirmed: bool
    expires_at: IsoTimestamp | None = Field(default=None)
    created_at: IsoTimestamp
    updated_at: IsoTimestamp


class MemorySettings(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    memory_enabled: bool
    capture_conversation_history: bool
    capture_task_history: bool
    updated_at: IsoTimestamp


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


class ScreenBounds(BaseModel):

    model_config = ConfigDict(extra="forbid")

    x: float
    y: float
    width: float = Field(ge=0)
    height: float = Field(ge=0)


class ScreenCaptureFrame(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    mime_type: Literal["image/png"]
    base64_png: str = Field(min_length=1, max_length=12000000)
    persisted: bool
    captured_at: IsoTimestamp


class ToolSpecSummary(BaseModel):

    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion
    tool_name: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=1, max_length=500)
    target: ToolTarget
    risk_level: ToolRiskLevel
    required_permission: PermissionScope | None
    requires_approval: bool
    default_timeout_ms: int = Field(ge=100, le=300000)
    verification_strategy: str = Field(min_length=1, max_length=500)
    error_codes: list[ErrorCode]
    input_schema: JsonMap
    output_schema: JsonMap


class UiElementNode(BaseModel):

    model_config = ConfigDict(extra="forbid")

    element_id: str = Field(min_length=1, max_length=128)
    role: str = Field(min_length=1, max_length=128)
    name: str = Field(max_length=512)
    value: str | None = Field(max_length=2000)
    enabled: bool
    focused: bool
    bounds: ScreenBounds | None
    depth: int = Field(ge=0, le=32)
    locator_hint: str | None = Field(max_length=512)


class WindowInfo(BaseModel):

    model_config = ConfigDict(extra="forbid")

    window_id: str = Field(min_length=1, max_length=128)
    app_name: str = Field(max_length=256)
    process_name: str = Field(max_length=256)
    pid: int = Field(ge=0)
    title: str = Field(max_length=512)
    bounds: ScreenBounds | None
    is_focused: bool


__all__ = [
    "SCHEMA_VERSION",
    "ApprovalDecider",
    "ApprovalOutcome",
    "ContractId",
    "IsoTimestamp",
    "SchemaVersion",
    "ApprovalDecision",
    "ApprovalDecidedEvent",
    "JsonMap",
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
    "PlanStep",
    "TaskPriority",
    "TaskStatus",
    "VerificationStatus",
    "TaskStep",
    "ToolTarget",
    "ToolCall",
    "ToolResultStatus",
    "ToolResult",
    "Task",
    "TaskUpdatedEvent",
    "ToolCallRequestedEvent",
    "ToolResultRecordedEvent",
    "VisemeId",
    "VoiceVisemeCue",
    "VoiceLipSyncFrame",
    "VoiceLipSyncEvent",
    "VoiceMetrics",
    "VoiceMetricsEvent",
    "VoiceGender",
    "VoiceProviderKind",
    "VoiceSessionState",
    "VoiceSession",
    "VoiceSessionUpdatedEvent",
    "VoiceTranscript",
    "VoiceTranscriptEvent",
    "AppEventPayload",
    "AppEventEnvelope",
    "AudioDeviceKind",
    "AudioDeviceInfo",
    "CreateTaskRequest",
    "CredentialSource",
    "MemoryCategory",
    "MemoryEntry",
    "MemorySettings",
    "ProviderId",
    "ProviderConfigStatus",
    "RuntimeCapabilities",
    "RuntimeHealthState",
    "RuntimeHealth",
    "ScreenBounds",
    "ScreenCaptureFrame",
    "ToolSpecSummary",
    "UiElementNode",
    "WindowInfo",
]
