/*
 * AUTO-GENERATED FILE — DO NOT EDIT MANUALLY.
 * Source of truth: packages/contracts/schemas/*.schema.json and events/*.schema.json
 * Regenerate with: pnpm contracts:generate
 */

import { z } from "zod";

export const SCHEMA_VERSION = "1.0.0" as const;

export const ApprovalDeciderSchema = z.enum(["user", "system_timeout", "emergency_stop"]);
export type ApprovalDecider = z.infer<typeof ApprovalDeciderSchema>;

export const ApprovalOutcomeSchema = z.enum(["approved", "denied", "expired", "cancelled"]);
export type ApprovalOutcome = z.infer<typeof ApprovalOutcomeSchema>;

export const ContractIdSchema = z.string().min(1).max(128).regex(new RegExp("^[a-zA-Z0-9._:-]+$"));
export type ContractId = z.infer<typeof ContractIdSchema>;

export const IsoTimestampSchema = z.iso.datetime({ offset: true });
export type IsoTimestamp = z.infer<typeof IsoTimestampSchema>;

export const SchemaVersionSchema = z.literal("1.0.0");
export type SchemaVersion = z.infer<typeof SchemaVersionSchema>;

export const ApprovalDecisionSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  approval_id: ContractIdSchema,
  outcome: ApprovalOutcomeSchema,
  decided_by: ApprovalDeciderSchema,
  reason: z.string().max(500).nullable().optional(),
  payload_hash: z.string().max(128).nullable().optional(),
  decided_at: IsoTimestampSchema,
});
export type ApprovalDecision = z.infer<typeof ApprovalDecisionSchema>;

export const ApprovalDecidedEventSchema = z.strictObject({
  event_type: z.literal("approval.decided"),
  decision: ApprovalDecisionSchema,
});
export type ApprovalDecidedEvent = z.infer<typeof ApprovalDecidedEventSchema>;

export const JsonMapSchema = z.record(z.string(), z.unknown());
export type JsonMap = z.infer<typeof JsonMapSchema>;

export const ToolRiskLevelSchema = z.enum(["read_only", "local_reversible", "external_sensitive", "destructive"]);
export type ToolRiskLevel = z.infer<typeof ToolRiskLevelSchema>;

export const ApprovalRequestSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  approval_id: ContractIdSchema,
  task_id: ContractIdSchema,
  call_id: ContractIdSchema,
  tool_name: z.string().min(1).max(128).regex(new RegExp("^[a-z][a-z0-9_.]*$")),
  risk_level: ToolRiskLevelSchema,
  action_summary: z.string().min(1).max(500),
  affected_targets: z.array(z.string().min(1).max(500)),
  idempotency_key: z.string().min(8).max(128).regex(new RegExp("^[a-zA-Z0-9._:-]+$")),
  payload_hash: z.string().max(128).nullable().optional(),
  tool_arguments: JsonMapSchema.nullable().optional(),
  requested_at: IsoTimestampSchema,
  expires_at: IsoTimestampSchema,
});
export type ApprovalRequest = z.infer<typeof ApprovalRequestSchema>;

export const ApprovalRequestedEventSchema = z.strictObject({
  event_type: z.literal("approval.requested"),
  approval: ApprovalRequestSchema,
});
export type ApprovalRequestedEvent = z.infer<typeof ApprovalRequestedEventSchema>;

export const EmergencyStopSourceSchema = z.enum(["user", "system"]);
export type EmergencyStopSource = z.infer<typeof EmergencyStopSourceSchema>;

export const EmergencyStopTriggeredEventSchema = z.strictObject({
  event_type: z.literal("security.emergency_stop"),
  reason: z.string().min(1).max(500),
  triggered_by: EmergencyStopSourceSchema,
});
export type EmergencyStopTriggeredEvent = z.infer<typeof EmergencyStopTriggeredEventSchema>;

export const DesktopPlatformSchema = z.enum(["macos", "windows", "linux"]);
export type DesktopPlatform = z.infer<typeof DesktopPlatformSchema>;

export const PermissionGrantStateSchema = z.enum(["granted", "denied", "prompt", "restricted", "unavailable"]);
export type PermissionGrantState = z.infer<typeof PermissionGrantStateSchema>;

export const PermissionScopeSchema = z.enum(["microphone", "wake_word", "screen_observation", "accessibility", "browser_automation", "desktop_automation", "file_read", "file_write", "application_launch", "notifications"]);
export type PermissionScope = z.infer<typeof PermissionScopeSchema>;

export const PermissionEntrySchema = z.strictObject({
  scope: PermissionScopeSchema,
  os_state: PermissionGrantStateSchema,
  user_enabled: z.boolean(),
  active_now: z.boolean(),
  reason: z.string().max(300).nullable().optional(),
  updated_at: IsoTimestampSchema,
});
export type PermissionEntry = z.infer<typeof PermissionEntrySchema>;

export const PermissionSnapshotSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  platform: DesktopPlatformSchema,
  entries: z.array(PermissionEntrySchema),
  emergency_stop_active: z.boolean(),
  captured_at: IsoTimestampSchema,
});
export type PermissionSnapshot = z.infer<typeof PermissionSnapshotSchema>;

export const PermissionSnapshotEventSchema = z.strictObject({
  event_type: z.literal("permission.snapshot"),
  snapshot: PermissionSnapshotSchema,
});
export type PermissionSnapshotEvent = z.infer<typeof PermissionSnapshotEventSchema>;

export const ErrorCodeSchema = z.enum(["validation_error", "unauthorized_ipc", "permission_denied", "approval_required", "approval_denied", "policy_blocked", "tool_timeout", "tool_execution_failed", "element_not_found", "unsupported_application", "verification_failed", "uncertain_side_effect", "ACTION_UNCERTAIN", "cancelled", "emergency_stop", "provider_unavailable", "internal_error"]);
export type ErrorCode = z.infer<typeof ErrorCodeSchema>;

export const ErrorSeveritySchema = z.enum(["info", "warning", "error", "critical"]);
export type ErrorSeverity = z.infer<typeof ErrorSeveritySchema>;

export const IvyErrorSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  code: ErrorCodeSchema,
  severity: ErrorSeveritySchema,
  message: z.string().min(1).max(1000),
  retryable: z.boolean(),
  correlation_id: z.string().min(1).max(128).nullable().optional(),
  details: z.record(z.string(), z.unknown()).nullable().optional(),
  timestamp: IsoTimestampSchema,
});
export type IvyError = z.infer<typeof IvyErrorSchema>;

export const RuntimeErrorEventSchema = z.strictObject({
  event_type: z.literal("runtime.error"),
  error: IvyErrorSchema,
});
export type RuntimeErrorEvent = z.infer<typeof RuntimeErrorEventSchema>;

export const LocaleCodeSchema = z.enum(["en-IN", "en-US", "hi-IN", "hi-Latn"]);
export type LocaleCode = z.infer<typeof LocaleCodeSchema>;

export const PlanStepSchema = z.strictObject({
  step_id: ContractIdSchema,
  title: z.string().min(1).max(200),
  tool_name: z.string().min(1).max(128).regex(new RegExp("^[a-z][a-z0-9_.]*$")),
  arguments: JsonMapSchema,
  risk_tier: z.string(),
  requires_approval: z.boolean(),
  idempotency_key: z.string().min(8).max(128).regex(new RegExp("^[a-zA-Z0-9._:-]+$")),
  timeout_ms: z.number().int().min(100).max(300000).optional(),
  max_retries: z.number().int().min(0).max(5).optional(),
});
export type PlanStep = z.infer<typeof PlanStepSchema>;

export const TaskPrioritySchema = z.enum(["low", "normal", "high", "urgent"]);
export type TaskPriority = z.infer<typeof TaskPrioritySchema>;

export const TaskStatusSchema = z.enum(["received", "understanding", "queued", "planning", "waiting_approval", "awaiting_approval", "executing", "verifying", "recovering", "paused", "completed", "failed", "cancelling", "cancelled"]);
export type TaskStatus = z.infer<typeof TaskStatusSchema>;

export const VerificationStatusSchema = z.enum(["verified", "unverified", "verification_failed", "not_applicable"]);
export type VerificationStatus = z.infer<typeof VerificationStatusSchema>;

export const TaskStepSchema = z.strictObject({
  step_id: ContractIdSchema,
  title: z.string().min(1).max(200),
  status: TaskStatusSchema,
  tool_call_id: ContractIdSchema.nullable().optional(),
  verification: VerificationStatusSchema,
});
export type TaskStep = z.infer<typeof TaskStepSchema>;

export const ToolTargetSchema = z.enum(["browser", "desktop_ui", "filesystem", "application", "memory", "system_info"]);
export type ToolTarget = z.infer<typeof ToolTargetSchema>;

export const ToolCallSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  call_id: ContractIdSchema,
  task_id: ContractIdSchema,
  tool_name: z.string().min(1).max(128).regex(new RegExp("^[a-z][a-z0-9_.]*$")),
  target: ToolTargetSchema,
  risk_level: ToolRiskLevelSchema,
  arguments: JsonMapSchema,
  idempotency_key: z.string().min(8).max(128).regex(new RegExp("^[a-zA-Z0-9._:-]+$")),
  requires_approval: z.boolean(),
  timeout_ms: z.number().int().min(100).max(300000),
  created_at: IsoTimestampSchema,
});
export type ToolCall = z.infer<typeof ToolCallSchema>;

export const ToolResultStatusSchema = z.enum(["succeeded", "failed", "blocked_by_policy", "awaiting_approval", "cancelled", "timed_out", "uncertain"]);
export type ToolResultStatus = z.infer<typeof ToolResultStatusSchema>;

export const ToolResultSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  call_id: ContractIdSchema,
  task_id: ContractIdSchema,
  status: ToolResultStatusSchema,
  verification: VerificationStatusSchema,
  verification_summary: z.string().max(1000).nullable().optional(),
  output: z.record(z.string(), z.unknown()).nullable().optional(),
  error: IvyErrorSchema.nullable().optional(),
  duration_ms: z.number().int().min(0),
  completed_at: IsoTimestampSchema,
});
export type ToolResult = z.infer<typeof ToolResultSchema>;

export const TaskSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  task_id: ContractIdSchema,
  status: TaskStatusSchema,
  priority: TaskPrioritySchema,
  locale: LocaleCodeSchema,
  prompt: z.string().min(1).max(8000),
  steps: z.array(TaskStepSchema),
  parsed_intent: JsonMapSchema.nullable().optional(),
  plan: z.array(PlanStepSchema).optional(),
  current_step_id: ContractIdSchema.nullable().optional(),
  completed_steps: z.array(ContractIdSchema).optional(),
  tool_calls: z.array(ToolCallSchema).optional(),
  approval_status: z.string().max(64).nullable().optional(),
  checkpoint_id: z.string().max(128).nullable().optional(),
  results: z.array(ToolResultSchema).optional(),
  verification_evidence: z.array(JsonMapSchema).optional(),
  execution_mode: z.string().max(64).nullable().optional(),
  idempotency_key: z.string().max(128).nullable().optional(),
  result_summary: z.string().max(4000).nullable().optional(),
  error: IvyErrorSchema.nullable().optional(),
  created_at: IsoTimestampSchema,
  updated_at: IsoTimestampSchema,
});
export type Task = z.infer<typeof TaskSchema>;

export const TaskUpdatedEventSchema = z.strictObject({
  event_type: z.literal("task.updated"),
  task: TaskSchema,
});
export type TaskUpdatedEvent = z.infer<typeof TaskUpdatedEventSchema>;

export const ToolCallRequestedEventSchema = z.strictObject({
  event_type: z.literal("tool.call_requested"),
  tool_call: ToolCallSchema,
});
export type ToolCallRequestedEvent = z.infer<typeof ToolCallRequestedEventSchema>;

export const ToolResultRecordedEventSchema = z.strictObject({
  event_type: z.literal("tool.result_recorded"),
  tool_result: ToolResultSchema,
});
export type ToolResultRecordedEvent = z.infer<typeof ToolResultRecordedEventSchema>;

export const VisemeIdSchema = z.enum(["sil", "aa", "ao", "e", "ih", "oh", "uw", "fv", "s", "sh", "mbp", "kg", "th"]);
export type VisemeId = z.infer<typeof VisemeIdSchema>;

export const VoiceVisemeCueSchema = z.strictObject({
  offset_ms: z.number().min(0),
  duration_ms: z.number().min(10),
  viseme: VisemeIdSchema,
  intensity: z.number().min(0).max(1),
});
export type VoiceVisemeCue = z.infer<typeof VoiceVisemeCueSchema>;

export const VoiceLipSyncFrameSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  turn_id: ContractIdSchema,
  chunk_sequence: z.number().int().min(0),
  sample_rate: z.number().int().min(8000),
  chunk_duration_ms: z.number().min(0),
  rms_level: z.number().min(0).max(1),
  visemes: z.array(VoiceVisemeCueSchema),
  is_final: z.boolean(),
  timestamp: IsoTimestampSchema,
});
export type VoiceLipSyncFrame = z.infer<typeof VoiceLipSyncFrameSchema>;

export const VoiceLipSyncEventSchema = z.strictObject({
  event_type: z.literal("voice.lip_sync"),
  frame: VoiceLipSyncFrameSchema,
});
export type VoiceLipSyncEvent = z.infer<typeof VoiceLipSyncEventSchema>;

export const VoiceMetricsSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  wake_detection_ms: z.number().min(0).nullable(),
  stt_latency_ms: z.number().min(0).nullable(),
  time_to_first_response_ms: z.number().min(0).nullable(),
  time_to_first_audio_ms: z.number().min(0).nullable(),
  end_to_end_ms: z.number().min(0).nullable(),
  interruption_latency_ms: z.number().min(0).nullable(),
  audio_dropouts: z.number().int().min(0),
  idle_cloud_bytes_sent: z.number().int().min(0),
  measured_at: IsoTimestampSchema,
});
export type VoiceMetrics = z.infer<typeof VoiceMetricsSchema>;

export const VoiceMetricsEventSchema = z.strictObject({
  event_type: z.literal("voice.metrics"),
  metrics: VoiceMetricsSchema,
});
export type VoiceMetricsEvent = z.infer<typeof VoiceMetricsEventSchema>;

export const VoiceGenderSchema = z.enum(["female", "male"]);
export type VoiceGender = z.infer<typeof VoiceGenderSchema>;

export const VoiceProviderKindSchema = z.enum(["openai_realtime", "decoupled_stt_tts", "unconfigured"]);
export type VoiceProviderKind = z.infer<typeof VoiceProviderKindSchema>;

export const VoiceSessionStateSchema = z.enum(["idle", "wake_listening", "listening", "thinking", "speaking", "interrupted", "muted", "error"]);
export type VoiceSessionState = z.infer<typeof VoiceSessionStateSchema>;

export const VoiceSessionSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  session_id: ContractIdSchema,
  state: VoiceSessionStateSchema,
  locale: LocaleCodeSchema,
  voice_gender: VoiceGenderSchema,
  provider: VoiceProviderKindSchema,
  wake_word_enabled: z.boolean(),
  wake_word_phrase: z.string().min(1).max(64),
  wake_word_engine: z.string().optional(),
  barge_in_supported: z.boolean(),
  active_mic_capture: z.boolean(),
  muted: z.boolean(),
  volume: z.number().int().min(0).max(100),
  retain_transcripts: z.boolean(),
  input_device_id: z.string().max(128).nullable().optional(),
  output_device_id: z.string().max(128).nullable().optional(),
  error_message: z.string().max(500).nullable().optional(),
  started_at: IsoTimestampSchema,
  updated_at: IsoTimestampSchema,
});
export type VoiceSession = z.infer<typeof VoiceSessionSchema>;

export const VoiceSessionUpdatedEventSchema = z.strictObject({
  event_type: z.literal("voice.session_updated"),
  session: VoiceSessionSchema,
});
export type VoiceSessionUpdatedEvent = z.infer<typeof VoiceSessionUpdatedEventSchema>;

export const VoiceTranscriptSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  turn_id: ContractIdSchema,
  role: z.string(),
  text: z.string().max(8000),
  detected_locale: LocaleCodeSchema,
  is_final: z.boolean(),
  timestamp: IsoTimestampSchema,
});
export type VoiceTranscript = z.infer<typeof VoiceTranscriptSchema>;

export const VoiceTranscriptEventSchema = z.strictObject({
  event_type: z.literal("voice.transcript"),
  transcript: VoiceTranscriptSchema,
});
export type VoiceTranscriptEvent = z.infer<typeof VoiceTranscriptEventSchema>;

export const AppEventPayloadSchema = z.discriminatedUnion("event_type", [TaskUpdatedEventSchema, ToolCallRequestedEventSchema, ToolResultRecordedEventSchema, ApprovalRequestedEventSchema, ApprovalDecidedEventSchema, PermissionSnapshotEventSchema, VoiceSessionUpdatedEventSchema, VoiceTranscriptEventSchema, VoiceMetricsEventSchema, VoiceLipSyncEventSchema, EmergencyStopTriggeredEventSchema, RuntimeErrorEventSchema]);
export type AppEventPayload = z.infer<typeof AppEventPayloadSchema>;

export const AppEventEnvelopeSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  event_id: ContractIdSchema,
  sequence: z.number().int().min(0),
  correlation_id: ContractIdSchema.nullable().optional(),
  emitted_at: IsoTimestampSchema,
  payload: AppEventPayloadSchema,
});
export type AppEventEnvelope = z.infer<typeof AppEventEnvelopeSchema>;

export const AudioDeviceKindSchema = z.enum(["input", "output"]);
export type AudioDeviceKind = z.infer<typeof AudioDeviceKindSchema>;

export const AudioDeviceInfoSchema = z.strictObject({
  device_id: ContractIdSchema,
  name: z.string().min(1).max(200),
  kind: AudioDeviceKindSchema,
  is_default: z.boolean(),
});
export type AudioDeviceInfo = z.infer<typeof AudioDeviceInfoSchema>;

export const CreateTaskRequestSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  prompt: z.string().min(1).max(8000),
  locale: LocaleCodeSchema,
  priority: TaskPrioritySchema,
  session_id: ContractIdSchema.nullable().optional(),
});
export type CreateTaskRequest = z.infer<typeof CreateTaskRequestSchema>;

export const CredentialSourceSchema = z.enum(["keychain", "env", "unconfigured"]);
export type CredentialSource = z.infer<typeof CredentialSourceSchema>;

export const MemoryCategorySchema = z.enum(["user_preferences", "conversation_history", "task_history", "long_term_facts", "temporary_context"]);
export type MemoryCategory = z.infer<typeof MemoryCategorySchema>;

export const MemoryEntrySchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  memory_id: ContractIdSchema,
  category: MemoryCategorySchema,
  memory_key: z.string().min(1).max(128),
  content: z.string().min(1).max(4000),
  metadata: JsonMapSchema.nullable().optional(),
  source: z.string().min(1).max(64),
  user_confirmed: z.boolean(),
  expires_at: IsoTimestampSchema.nullable().optional(),
  created_at: IsoTimestampSchema,
  updated_at: IsoTimestampSchema,
});
export type MemoryEntry = z.infer<typeof MemoryEntrySchema>;

export const MemorySettingsSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  memory_enabled: z.boolean(),
  capture_conversation_history: z.boolean(),
  capture_task_history: z.boolean(),
  updated_at: IsoTimestampSchema,
});
export type MemorySettings = z.infer<typeof MemorySettingsSchema>;

export const ProviderIdSchema = z.enum(["openai", "elevenlabs", "deepgram"]);
export type ProviderId = z.infer<typeof ProviderIdSchema>;

export const ProviderConfigStatusSchema = z.strictObject({
  provider: ProviderIdSchema,
  configured: z.boolean(),
  source: CredentialSourceSchema,
  updated_at: IsoTimestampSchema,
});
export type ProviderConfigStatus = z.infer<typeof ProviderConfigStatusSchema>;

export const RuntimeCapabilitiesSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  phase: z.string().min(1).max(64),
  ai_planner_enabled: z.boolean(),
  voice_pipeline_enabled: z.boolean(),
  browser_automation_enabled: z.boolean(),
  desktop_automation_enabled: z.boolean(),
  supported_locales: z.array(LocaleCodeSchema),
  providers: z.array(ProviderConfigStatusSchema),
  captured_at: IsoTimestampSchema,
});
export type RuntimeCapabilities = z.infer<typeof RuntimeCapabilitiesSchema>;

export const RuntimeHealthStateSchema = z.enum(["starting", "ok", "degraded", "stopping", "stopped"]);
export type RuntimeHealthState = z.infer<typeof RuntimeHealthStateSchema>;

export const RuntimeHealthSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  status: RuntimeHealthStateSchema,
  service: z.string().min(1).max(128),
  version: z.string().min(1).max(64),
  python_version: z.string().min(1).max(64),
  host_bound: z.literal("127.0.0.1"),
  port: z.number().int().min(0).max(65535),
  uptime_ms: z.number().int().min(0),
  emergency_stop_active: z.boolean(),
  checked_at: IsoTimestampSchema,
});
export type RuntimeHealth = z.infer<typeof RuntimeHealthSchema>;

export const ScreenBoundsSchema = z.strictObject({
  x: z.number(),
  y: z.number(),
  width: z.number().min(0),
  height: z.number().min(0),
});
export type ScreenBounds = z.infer<typeof ScreenBoundsSchema>;

export const ScreenCaptureFrameSchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  width: z.number().int().min(1),
  height: z.number().int().min(1),
  mime_type: z.literal("image/png"),
  base64_png: z.string().min(1).max(12000000),
  persisted: z.boolean(),
  captured_at: IsoTimestampSchema,
});
export type ScreenCaptureFrame = z.infer<typeof ScreenCaptureFrameSchema>;

export const ToolSpecSummarySchema = z.strictObject({
  schema_version: SchemaVersionSchema,
  tool_name: z.string().min(1).max(128),
  description: z.string().min(1).max(500),
  target: ToolTargetSchema,
  risk_level: ToolRiskLevelSchema,
  required_permission: PermissionScopeSchema.nullable(),
  requires_approval: z.boolean(),
  default_timeout_ms: z.number().int().min(100).max(300000),
  verification_strategy: z.string().min(1).max(500),
  error_codes: z.array(ErrorCodeSchema),
  input_schema: JsonMapSchema,
  output_schema: JsonMapSchema,
});
export type ToolSpecSummary = z.infer<typeof ToolSpecSummarySchema>;

export const UiElementNodeSchema = z.strictObject({
  element_id: z.string().min(1).max(128),
  role: z.string().min(1).max(128),
  name: z.string().max(512),
  value: z.string().max(2000).nullable(),
  enabled: z.boolean(),
  focused: z.boolean(),
  bounds: ScreenBoundsSchema.nullable(),
  depth: z.number().int().min(0).max(32),
  locator_hint: z.string().max(512).nullable(),
});
export type UiElementNode = z.infer<typeof UiElementNodeSchema>;

export const WindowInfoSchema = z.strictObject({
  window_id: z.string().min(1).max(128),
  app_name: z.string().max(256),
  process_name: z.string().max(256),
  pid: z.number().int().min(0),
  title: z.string().max(512),
  bounds: ScreenBoundsSchema.nullable(),
  is_focused: z.boolean(),
});
export type WindowInfo = z.infer<typeof WindowInfoSchema>;
