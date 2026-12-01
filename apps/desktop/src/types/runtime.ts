import { z } from "zod";
import {
  AppEventEnvelopeSchema,
  DesktopPlatformSchema,
  PermissionSnapshotSchema,
  RuntimeCapabilitiesSchema,
  RuntimeHealthSchema,
  TaskSchema,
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

export type RuntimeStatus = z.infer<typeof RuntimeStatusSchema>;
export type ProviderKeyStatus = z.infer<typeof ProviderKeyStatusSchema>;
export type {
  AppEventEnvelope,
  PermissionSnapshot,
  RuntimeCapabilities,
  RuntimeHealth,
  Task,
} from "@ivy/contracts";
export {
  AppEventEnvelopeSchema,
  PermissionSnapshotSchema,
  RuntimeCapabilitiesSchema,
  RuntimeHealthSchema,
  TaskSchema,
};
