import { z } from "zod";
import {
  AppEventEnvelopeSchema,
  AudioDeviceInfoSchema,
  DesktopPlatformSchema,
  PermissionSnapshotSchema,
  RuntimeCapabilitiesSchema,
  RuntimeHealthSchema,
  TaskSchema,
  ToolSpecSummarySchema,
  VoiceMetricsSchema,
  VoiceSessionSchema,
  VoiceTranscriptSchema,
} from "@ivy/contracts";

export const SidecarLifecycleStateSchema = z.enum([
  "stopped",
  "starting",
  "running",
  "degraded",
  "stopping",
]);

export const RuntimeStatusSchema = z.strictObject({
  host_bound: z.literal("127.0.0.1"),
  port: z.number().int().min(0).max(65535),
  running: z.boolean(),
  lifecycle: SidecarLifecycleStateSchema,
  restart_count: z.number().int().min(0),
  emergency_stop_active: z.boolean(),
  platform: DesktopPlatformSchema,
  arch: z.string().min(1),
  phase: z.string().min(1),
  note: z.string().min(1),
  last_health: RuntimeHealthSchema.nullable().optional(),
});

export const ProviderKeyStatusSchema = z.strictObject({
  provider: z.string().min(1),
  configured: z.boolean(),
  storage: z.string().min(1),
});

export const DesktopAutomationCapabilitySchema = z.strictObject({
  platform: DesktopPlatformSchema,
  interface_ready: z.boolean(),
  execution_enabled: z.boolean(),
  accessibility_granted: z.boolean(),
  screen_capture_granted: z.boolean(),
  note: z.string().min(1),
});

export type RuntimeStatus = z.infer<typeof RuntimeStatusSchema>;
export type ProviderKeyStatus = z.infer<typeof ProviderKeyStatusSchema>;
export type DesktopAutomationCapability = z.infer<typeof DesktopAutomationCapabilitySchema>;
export type {
  AppEventEnvelope,
  AudioDeviceInfo,
  PermissionScope,
  PermissionSnapshot,
  RuntimeCapabilities,
  RuntimeHealth,
  Task,
  ToolSpecSummary,
  VoiceMetrics,
  VoiceSession,
  VoiceTranscript,
} from "@ivy/contracts";
export {
  AppEventEnvelopeSchema,
  AudioDeviceInfoSchema,
  PermissionSnapshotSchema,
  RuntimeCapabilitiesSchema,
  RuntimeHealthSchema,
  TaskSchema,
  ToolSpecSummarySchema,
  VoiceMetricsSchema,
  VoiceSessionSchema,
  VoiceTranscriptSchema,
};
