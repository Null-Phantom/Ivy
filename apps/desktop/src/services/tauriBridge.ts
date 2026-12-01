import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { z } from "zod";
import {
  AppEventEnvelopeSchema,
  PermissionSnapshotSchema,
  ProviderKeyStatusSchema,
  RuntimeCapabilitiesSchema,
  RuntimeStatusSchema,
  TaskSchema,
  type AppEventEnvelope,
  type PermissionSnapshot,
  type ProviderKeyStatus,
  type RuntimeCapabilities,
  type RuntimeStatus,
  type Task,
} from "../types/runtime.js";
import type { ApprovalOutcome, LocaleCode, TaskPriority } from "@ivy/contracts";

export function isTauriHostAvailable(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

export async function fetchRuntimeStatus(): Promise<RuntimeStatus | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("get_runtime_status");
  return RuntimeStatusSchema.parse(raw);
}

export async function restartRuntimeSidecar(): Promise<RuntimeStatus | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("restart_sidecar");
  return RuntimeStatusSchema.parse(raw);
}

export async function fetchPermissionSnapshot(): Promise<PermissionSnapshot | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("get_permission_snapshot");
  return PermissionSnapshotSchema.parse(raw);
}

export async function fetchCapabilities(): Promise<RuntimeCapabilities | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("get_capabilities");
  return RuntimeCapabilitiesSchema.parse(raw);
}

export async function createRuntimeTask(params: {
  prompt: string;
  locale: LocaleCode;
  priority?: TaskPriority;
  requireApproval?: boolean;
}): Promise<Task | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("create_task", {
    prompt: params.prompt,
    locale: params.locale,
    priority: params.priority ?? "normal",
    requireApproval: params.requireApproval ?? false,
  });
  return TaskSchema.parse(raw);
}

export async function listRuntimeTasks(): Promise<Task[] | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("list_tasks");
  return z.array(TaskSchema).parse(raw);
}

export async function fetchRuntimeTask(taskId: string): Promise<Task | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("get_task", { taskId });
  return TaskSchema.parse(raw);
}

export async function cancelRuntimeTask(taskId: string, reason?: string): Promise<Task | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("cancel_task", { taskId, reason });
  return TaskSchema.parse(raw);
}

export async function submitRuntimeApproval(params: {
  taskId: string;
  approvalId: string;
  outcome: ApprovalOutcome;
  reason?: string;
}): Promise<Task | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("submit_task_approval", {
    taskId: params.taskId,
    approvalId: params.approvalId,
    outcome: params.outcome,
    reason: params.reason ?? null,
  });
  return TaskSchema.parse(raw);
}

export async function fetchProviderKeyStatuses(): Promise<ProviderKeyStatus[] | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("get_provider_key_status");
  return z.array(ProviderKeyStatusSchema).parse(raw);
}

export async function saveProviderKey(
  provider: string,
  apiKey: string,
): Promise<ProviderKeyStatus[] | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("set_provider_key", { provider, apiKey });
  return z.array(ProviderKeyStatusSchema).parse(raw);
}

export async function removeProviderKey(provider: string): Promise<ProviderKeyStatus[] | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("delete_provider_key", { provider });
  return z.array(ProviderKeyStatusSchema).parse(raw);
}

export async function triggerEmergencyStop(reason: string): Promise<PermissionSnapshot | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("trigger_emergency_stop", { reason });
  return PermissionSnapshotSchema.parse(raw);
}

export async function resetEmergencyStop(): Promise<PermissionSnapshot | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("reset_emergency_stop");
  return PermissionSnapshotSchema.parse(raw);
}

export async function subscribeRuntimeHealth(
  onHealth: (status: RuntimeStatus) => void,
): Promise<UnlistenFn | null> {
  if (!isTauriHostAvailable()) return null;
  return listen<unknown>("ivy://runtime-health", (event) => {
    const parsed = RuntimeStatusSchema.safeParse(event.payload);
    if (parsed.success) {
      onHealth(parsed.data);
    }
  });
}

export async function subscribeRuntimeEvents(
  onEvent: (envelope: AppEventEnvelope) => void,
): Promise<UnlistenFn | null> {
  if (!isTauriHostAvailable()) return null;
  return listen<unknown>("ivy://runtime-event", (event) => {
    const parsed = AppEventEnvelopeSchema.safeParse(event.payload);
    if (parsed.success) {
      onEvent(parsed.data);
    }
  });
}
