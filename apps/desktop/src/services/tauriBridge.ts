import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { z } from "zod";
import {
  AppEventEnvelopeSchema,
  AudioDeviceInfoSchema,
  DesktopAutomationCapabilitySchema,
  PermissionSnapshotSchema,
  ProviderKeyStatusSchema,
  RuntimeCapabilitiesSchema,
  RuntimeStatusSchema,
  TaskSchema,
  ToolSpecSummarySchema,
  VoiceMetricsSchema,
  VoiceSessionSchema,
  type AppEventEnvelope,
  type AudioDeviceInfo,
  type DesktopAutomationCapability,
  type PermissionScope,
  type PermissionSnapshot,
  type ProviderKeyStatus,
  type RuntimeCapabilities,
  type RuntimeStatus,
  type Task,
  type ToolSpecSummary,
  type VoiceMetrics,
  type VoiceSession,
} from "../types/runtime.js";
import type {
  ApprovalOutcome,
  LocaleCode,
  TaskPriority,
  VoiceGender,
  VoiceProviderKind,
} from "@ivy/contracts";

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

export async function setPermissionEnabled(
  scope: PermissionScope,
  enabled: boolean,
): Promise<PermissionSnapshot | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("set_permission_enabled", { scope, enabled });
  return PermissionSnapshotSchema.parse(raw);
}

export async function openOsPermissionSettings(scope: PermissionScope): Promise<void> {
  if (!isTauriHostAvailable()) return;
  await invoke<unknown>("open_os_permission_settings", { scope });
}

export async function fetchDesktopAutomationCapability(): Promise<DesktopAutomationCapability | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("get_desktop_automation_capability");
  return DesktopAutomationCapabilitySchema.parse(raw);
}

export async function fetchRegisteredTools(): Promise<ToolSpecSummary[]> {
  if (!isTauriHostAvailable()) return [];
  const raw = await invoke<unknown>("list_tools");
  return z.array(ToolSpecSummarySchema).parse(raw);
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

export async function subscribeAvatarAudioLevel(
  onLevel: (level: number) => void,
): Promise<UnlistenFn | null> {
  if (!isTauriHostAvailable()) return null;
  return listen<unknown>("ivy://avatar-audio-level", (event) => {
    if (typeof event.payload === "number" && Number.isFinite(event.payload)) {
      onLevel(Math.max(0, Math.min(1, event.payload)));
    }
  });
}

export async function fetchAudioDevices(): Promise<AudioDeviceInfo[]> {
  if (!isTauriHostAvailable()) return [];
  const raw = await invoke<unknown>("get_audio_devices");
  return z.array(AudioDeviceInfoSchema).parse(raw);
}

export async function fetchVoiceSession(): Promise<VoiceSession | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("get_voice_session");
  return VoiceSessionSchema.parse(raw);
}

export async function fetchVoiceMetrics(): Promise<VoiceMetrics | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("get_voice_metrics");
  return VoiceMetricsSchema.parse(raw);
}

export async function configureVoiceSession(patch: {
  locale?: LocaleCode;
  voice_gender?: VoiceGender;
  provider?: VoiceProviderKind;
  wake_word_enabled?: boolean;
  wake_word_phrase?: string;
  volume?: number;
  retain_transcripts?: boolean;
  input_device_id?: string | null;
  output_device_id?: string | null;
}): Promise<VoiceSession | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("configure_voice_session", { payload: patch });
  return VoiceSessionSchema.parse(raw);
}

export async function startVoiceSession(params: {
  wakeListening: boolean;
  inputDeviceId?: string | null;
  outputDeviceId?: string | null;
}): Promise<VoiceSession | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("start_voice_session", {
    wakeListening: params.wakeListening,
    inputDeviceId: params.inputDeviceId ?? null,
    outputDeviceId: params.outputDeviceId ?? null,
  });
  return VoiceSessionSchema.parse(raw);
}

export async function stopVoiceSession(): Promise<VoiceSession | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("stop_voice_session");
  return VoiceSessionSchema.parse(raw);
}

export async function setVoiceMuted(muted: boolean): Promise<VoiceSession | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("set_voice_muted", { muted });
  return VoiceSessionSchema.parse(raw);
}

export async function interruptVoice(reason?: string): Promise<VoiceSession | null> {
  if (!isTauriHostAvailable()) return null;
  const raw = await invoke<unknown>("interrupt_voice", { reason: reason ?? null });
  return VoiceSessionSchema.parse(raw);
}

export async function clearVoiceTranscripts(): Promise<void> {
  if (!isTauriHostAvailable()) return;
  await invoke<unknown>("clear_voice_transcripts");
}
