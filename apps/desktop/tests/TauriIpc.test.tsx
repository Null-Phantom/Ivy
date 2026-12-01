import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { invokeMock } = vi.hoisted(() => ({
  invokeMock: vi.fn((cmd: string) => {
    if (cmd === "get_runtime_status") {
      return Promise.resolve({
        host_bound: "127.0.0.1",
        port: 51234,
        running: true,
        lifecycle: "running",
        restart_count: 0,
        emergency_stop_active: false,
        platform: "macos",
        arch: "x86_64",
        phase: "phase-2",
        note: "Connected",
        last_health: null,
      });
    }
    if (cmd === "get_permission_snapshot") {
      return Promise.resolve({
        schema_version: "1.0.0",
        platform: "macos",
        entries: [],
        emergency_stop_active: false,
        captured_at: "2026-12-01T10:00:00Z",
      });
    }
    if (cmd === "get_provider_key_status") {
      return Promise.resolve([{ provider: "openai", configured: true, storage: "macOS Keychain" }]);
    }
    if (cmd === "get_capabilities") {
      return Promise.resolve({
        schema_version: "1.0.0",
        phase: "phase-2",
        ai_planner_enabled: false,
        voice_pipeline_enabled: false,
        browser_automation_enabled: false,
        desktop_automation_enabled: false,
        supported_locales: ["en-IN"],
        providers: [],
        captured_at: "2026-12-01T10:00:00Z",
      });
    }
    if (cmd === "list_tasks") {
      return Promise.resolve([]);
    }
    return Promise.resolve(null);
  }),
}));

vi.mock("@tauri-apps/api/core", () => ({
  invoke: invokeMock,
}));

vi.mock("@tauri-apps/api/event", () => ({
  listen: vi.fn(() => Promise.resolve(() => {})),
}));

import { App } from "../src/app/App.js";
import { DEFAULT_SETTINGS } from "../src/services/settingsPersistence.js";
import { useAppStore } from "../src/stores/useAppStore.js";
import { useSettingsStore } from "../src/stores/useSettingsStore.js";

describe("Ivy Desktop Tauri IPC Integration", () => {
  beforeEach(() => {
    invokeMock.mockClear();
    useSettingsStore.setState({ settings: DEFAULT_SETTINGS, activeCategory: "general" });
    useAppStore.setState({ route: "assistant", toasts: [], sidebarCollapsed: false });
  });

  it("reads runtime status, permissions, capabilities, and keychain status over Tauri IPC", async () => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    try {
      render(<App />);
      await waitFor(() => {
        expect(screen.getByText("Runtime Ready (51234)")).toBeInTheDocument();
      });
      expect(invokeMock).toHaveBeenCalledWith("get_runtime_status");
      expect(invokeMock).toHaveBeenCalledWith("get_permission_snapshot");
      expect(invokeMock).toHaveBeenCalledWith("get_provider_key_status");
      expect(invokeMock).toHaveBeenCalledWith("get_capabilities");
    } finally {
      delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
    }
  });
});
