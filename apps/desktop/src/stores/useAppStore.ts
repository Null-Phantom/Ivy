import { create } from "zustand";
import type { ToastItem } from "@ivy/ui";
import {
  fetchAudioDevices,
  fetchCapabilities,
  fetchDesktopAutomationCapability,
  fetchPermissionSnapshot,
  fetchProviderKeyStatuses,
  fetchRegisteredTools,
  fetchRuntimeStatus,
  isTauriHostAvailable,
  openOsPermissionSettings,
  removeProviderKey,
  resetEmergencyStop,
  restartRuntimeSidecar,
  saveProviderKey,
  setPermissionEnabled,
  triggerEmergencyStop,
} from "../services/tauriBridge.js";
import type {
  AudioDeviceInfo,
  DesktopAutomationCapability,
  PermissionScope,
  PermissionSnapshot,
  ProviderKeyStatus,
  RuntimeCapabilities,
  RuntimeStatus,
  ToolSpecSummary,
} from "../types/runtime.js";
import type { AppRoute } from "../types/ui.js";

interface AppStoreState {
  route: AppRoute;
  sidebarCollapsed: boolean;
  inTauri: boolean;
  runtimeLoading: boolean;
  runtimeError: string | null;
  runtime: RuntimeStatus | null;
  capabilities: RuntimeCapabilities | null;
  permissions: PermissionSnapshot | null;
  desktopCapability: DesktopAutomationCapability | null;
  tools: ToolSpecSummary[];
  providerKeys: ProviderKeyStatus[];
  audioDevices: AudioDeviceInfo[];
  toasts: ToastItem[];

  setRoute: (route: AppRoute) => void;
  toggleSidebar: () => void;
  pushToast: (toast: Omit<ToastItem, "id">) => void;
  dismissToast: (id: string) => void;
  applyRuntimeHealthEvent: (status: RuntimeStatus) => void;
  refreshHostState: () => Promise<void>;
  restartSidecar: () => Promise<void>;
  togglePermissionScope: (scope: PermissionScope, enabled: boolean) => Promise<void>;
  openOsSettings: (scope: PermissionScope) => Promise<void>;
  saveKeychainSecret: (provider: string, secret: string) => Promise<void>;
  deleteKeychainSecret: (provider: string) => Promise<void>;
  activateEmergencyStop: (reason?: string) => Promise<void>;
  clearEmergencyStop: () => Promise<void>;
}

export const useAppStore = create<AppStoreState>((set, get) => ({
  route: "assistant",
  sidebarCollapsed: false,
  inTauri: isTauriHostAvailable(),
  runtimeLoading: false,
  runtimeError: null,
  runtime: null,
  capabilities: null,
  permissions: null,
  desktopCapability: null,
  tools: [],
  providerKeys: [],
  audioDevices: [],
  toasts: [],

  setRoute: (route) => set({ route }),
  toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),

  pushToast: (toast) => {
    const id = `toast_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
    set((s) => ({ toasts: [...s.toasts.slice(-3), { ...toast, id }] }));
  },

  dismissToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),

  applyRuntimeHealthEvent: (runtime) => set({ runtime }),

  refreshHostState: async () => {
    const inTauri = isTauriHostAvailable();
    set({ inTauri });
    if (!inTauri) {
      set({
        runtimeLoading: false,
        runtimeError: null,
        runtime: null,
        capabilities: null,
        permissions: null,
        desktopCapability: null,
        tools: [],
        providerKeys: [],
      });
      return;
    }

    set({ runtimeLoading: true, runtimeError: null });
    try {
      const [runtime, permissions, providerKeys, audioDevices, desktopCapability] =
        await Promise.all([
          fetchRuntimeStatus(),
          fetchPermissionSnapshot(),
          fetchProviderKeyStatuses(),
          fetchAudioDevices().catch(() => []),
          fetchDesktopAutomationCapability().catch(() => null),
        ]);
      let capabilities: RuntimeCapabilities | null = null;
      let tools: ToolSpecSummary[] = [];
      if (runtime?.running) {
        [capabilities, tools] = await Promise.all([
          fetchCapabilities().catch(() => null),
          fetchRegisteredTools().catch(() => []),
        ]);
      }
      set({
        runtime,
        permissions,
        desktopCapability,
        capabilities,
        tools,
        providerKeys: providerKeys ?? [],
        audioDevices,
        runtimeLoading: false,
      });
    } catch (err) {
      set({
        runtimeLoading: false,
        runtimeError: err instanceof Error ? err.message : "Failed to contact Tauri runtime host.",
      });
    }
  },

  restartSidecar: async () => {
    if (!get().inTauri) return;
    set({ runtimeLoading: true, runtimeError: null });
    try {
      const runtime = await restartRuntimeSidecar();
      const [capabilities, tools] = runtime?.running
        ? await Promise.all([
            fetchCapabilities().catch(() => null),
            fetchRegisteredTools().catch(() => []),
          ])
        : [null, []];
      set({ runtime, capabilities, tools, runtimeLoading: false });
      get().pushToast({
        title: "Runtime Sidecar Connected",
        description: runtime ? `Listening on 127.0.0.1:${runtime.port}` : undefined,
        tone: "success",
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to restart Python sidecar.";
      set({ runtimeLoading: false, runtimeError: msg });
      get().pushToast({ title: "Sidecar Restart Failed", description: msg, tone: "error" });
    }
  },

  togglePermissionScope: async (scope, enabled) => {
    if (!get().inTauri) return;
    try {
      const permissions = await setPermissionEnabled(scope, enabled);
      const capabilities = await fetchCapabilities().catch(() => get().capabilities);
      set({ permissions, capabilities });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to update permission policy.";
      get().pushToast({ title: "Permission Update Failed", description: msg, tone: "error" });
    }
  },

  openOsSettings: async (scope) => {
    if (!get().inTauri) return;
    try {
      await openOsPermissionSettings(scope);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to open OS settings.";
      get().pushToast({ title: "Settings Unavailable", description: msg, tone: "error" });
    }
  },

  saveKeychainSecret: async (provider, secret) => {
    if (!get().inTauri) return;
    try {
      const providerKeys = await saveProviderKey(provider, secret);
      const capabilities = await fetchCapabilities().catch(() => get().capabilities);
      set({ providerKeys: providerKeys ?? [], capabilities });
      get().pushToast({
        title: "Credential Saved to OS Keychain",
        description: `${provider} key stored securely outside frontend state.`,
        tone: "success",
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Keychain update failed.";
      get().pushToast({ title: "Keychain Error", description: msg, tone: "error" });
    }
  },

  deleteKeychainSecret: async (provider) => {
    if (!get().inTauri) return;
    try {
      const providerKeys = await removeProviderKey(provider);
      const capabilities = await fetchCapabilities().catch(() => get().capabilities);
      set({ providerKeys: providerKeys ?? [], capabilities });
      get().pushToast({
        title: "Credential Removed",
        description: `${provider} key deleted from OS Keychain.`,
        tone: "info",
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Keychain removal failed.";
      get().pushToast({ title: "Keychain Error", description: msg, tone: "error" });
    }
  },

  activateEmergencyStop: async (reason = "User activated Emergency Stop") => {
    if (!get().inTauri) {
      get().pushToast({
        title: "Emergency Stop (Preview Mode)",
        description: "Hardware/OS runtime halt requires running inside the Tauri desktop host.",
        tone: "info",
      });
      return;
    }
    try {
      const permissions = await triggerEmergencyStop(reason);
      const runtime = await fetchRuntimeStatus();
      set({ permissions, runtime });
      get().pushToast({
        title: "Emergency Stop Active",
        description: "All runtime capabilities and automation remain halted.",
        tone: "error",
      });
    } catch (err) {
      set({
        runtimeError: err instanceof Error ? err.message : "Emergency stop invocation failed.",
      });
    }
  },

  clearEmergencyStop: async () => {
    if (!get().inTauri) return;
    try {
      const permissions = await resetEmergencyStop();
      const runtime = await fetchRuntimeStatus();
      set({ permissions, runtime });
      get().pushToast({
        title: "Emergency Stop Cleared",
        description: "System returned to normal permission checks.",
        tone: "success",
      });
    } catch (err) {
      set({
        runtimeError: err instanceof Error ? err.message : "Failed to clear emergency stop.",
      });
    }
  },
}));
