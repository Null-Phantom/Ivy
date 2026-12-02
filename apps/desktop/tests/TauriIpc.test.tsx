import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { invokeMock } = vi.hoisted(() => ({
  invokeMock: vi.fn((cmd: string, args?: Record<string, unknown>) => {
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
        phase: "phase-5",
        note: "Connected",
        last_health: null,
      });
    }
    if (cmd === "get_permission_snapshot") {
      return Promise.resolve({
        schema_version: "1.0.0",
        platform: "macos",
        entries: [
          {
            scope: "file_write",
            os_state: "granted",
            user_enabled: false,
            active_now: false,
            reason: "Scoped workspace directory creation enabled when toggled on.",
            updated_at: "2026-12-01T10:00:00Z",
          },
          {
            scope: "accessibility",
            os_state: "prompt",
            user_enabled: false,
            active_now: false,
            reason: "macOS Accessibility permission required.",
            updated_at: "2026-12-01T10:00:00Z",
          },
        ],
        emergency_stop_active: false,
        captured_at: "2026-12-01T10:00:00Z",
      });
    }
    if (cmd === "set_permission_enabled") {
      return Promise.resolve({
        schema_version: "1.0.0",
        platform: "macos",
        entries: [
          {
            scope: args?.scope ?? "file_write",
            os_state: "granted",
            user_enabled: Boolean(args?.enabled),
            active_now: Boolean(args?.enabled),
            reason: "Updated by user toggle.",
            updated_at: "2026-12-01T10:00:02Z",
          },
        ],
        emergency_stop_active: false,
        captured_at: "2026-12-01T10:00:02Z",
      });
    }
    if (cmd === "get_desktop_automation_capability") {
      return Promise.resolve({
        platform: "macos",
        interface_ready: true,
        execution_enabled: false,
        accessibility_granted: false,
        screen_capture_granted: false,
        note: "Accessibility pending.",
      });
    }
    if (cmd === "list_tools") {
      return Promise.resolve([
        {
          schema_version: "1.0.0",
          tool_name: "browser.open_url",
          description: "Open http(s) URL",
          target: "browser",
          risk_level: "local_reversible",
          required_permission: "browser_automation",
          requires_approval: false,
          default_timeout_ms: 20000,
          verification_strategy: "Confirm final http(s) URL loaded cleanly.",
          error_codes: ["permission_denied"],
          input_schema: {},
          output_schema: {},
        },
      ]);
    }
    if (cmd === "get_provider_key_status") {
      return Promise.resolve([{ provider: "openai", configured: true, storage: "macOS Keychain" }]);
    }
    if (cmd === "get_capabilities") {
      return Promise.resolve({
        schema_version: "1.0.0",
        phase: "phase-5",
        ai_planner_enabled: false,
        voice_pipeline_enabled: true,
        browser_automation_enabled: true,
        desktop_automation_enabled: false,
        supported_locales: ["en-IN", "hi-IN", "hi-Latn"],
        providers: [],
        captured_at: "2026-12-01T10:00:00Z",
      });
    }
    if (cmd === "get_audio_devices") {
      return Promise.resolve([
        {
          device_id: "in_default",
          name: "Built-in Microphone",
          kind: "input",
          is_default: true,
        },
        {
          device_id: "out_default",
          name: "Built-in Speakers",
          kind: "output",
          is_default: true,
        },
      ]);
    }
    if (cmd === "get_voice_session") {
      return Promise.resolve({
        schema_version: "1.0.0",
        session_id: "vsess_01",
        state: "idle",
        locale: "en-IN",
        voice_gender: "female",
        provider: "openai_realtime",
        wake_word_enabled: false,
        wake_word_phrase: "Hey Ivy",
        wake_word_engine: "push_to_talk_only",
        barge_in_supported: true,
        active_mic_capture: false,
        muted: false,
        volume: 82,
        retain_transcripts: false,
        input_device_id: null,
        output_device_id: null,
        error_message: null,
        started_at: "2026-12-01T10:00:00Z",
        updated_at: "2026-12-01T10:00:00Z",
      });
    }
    if (cmd === "get_voice_metrics") {
      return Promise.resolve({
        schema_version: "1.0.0",
        wake_detection_ms: null,
        stt_latency_ms: 190,
        time_to_first_response_ms: 340,
        time_to_first_audio_ms: 420,
        end_to_end_ms: 780,
        interruption_latency_ms: null,
        audio_dropouts: 0,
        idle_cloud_bytes_sent: 0,
        measured_at: "2026-12-01T10:00:05Z",
      });
    }
    if (cmd === "set_voice_muted") {
      return Promise.resolve({
        schema_version: "1.0.0",
        session_id: "vsess_01",
        state: args?.muted ? "muted" : "idle",
        locale: "en-IN",
        voice_gender: "female",
        provider: "openai_realtime",
        wake_word_enabled: false,
        wake_word_phrase: "Hey Ivy",
        wake_word_engine: "push_to_talk_only",
        barge_in_supported: true,
        active_mic_capture: false,
        muted: Boolean(args?.muted),
        volume: 82,
        retain_transcripts: false,
        input_device_id: null,
        output_device_id: null,
        error_message: null,
        started_at: "2026-12-01T10:00:00Z",
        updated_at: "2026-12-01T10:00:06Z",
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
import { useAssistantStore } from "../src/stores/useAssistantStore.js";
import { useSettingsStore } from "../src/stores/useSettingsStore.js";

describe("Ivy Desktop Tauri IPC Integration", () => {
  beforeEach(() => {
    invokeMock.mockClear();
    useSettingsStore.setState({ settings: DEFAULT_SETTINGS, activeCategory: "general" });
    useAppStore.setState({ route: "assistant", toasts: [], sidebarCollapsed: false });
    useAssistantStore.setState({
      activityState: "idle",
      voiceSession: null,
      voiceMetrics: null,
      muted: false,
    });
  });

  it("reads runtime, permissions, audio devices, and triggers voice mute over Tauri IPC", async () => {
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
      expect(invokeMock).toHaveBeenCalledWith("get_audio_devices");
      await waitFor(() => {
        expect(invokeMock).toHaveBeenCalledWith("get_voice_session");
      });

      fireEvent.click(screen.getByRole("button", { name: "Mute microphone and voice" }));
      await waitFor(() => {
        expect(invokeMock).toHaveBeenCalledWith("set_voice_muted", { muted: true });
      });

      // Navigate to Permissions Center and toggle a granted scope cleanly.
      const nav = screen.getByRole("navigation", { name: "Ivy workspaces" });
      fireEvent.click(within(nav).getByRole("button", { name: "Permissions" }));
      await waitFor(() => {
        expect(screen.getByText(/Native Desktop Adapter \(macos\)/i)).toBeInTheDocument();
      });
      const toggle = screen.getByRole("switch", { name: "Toggle file_write" });
      fireEvent.click(toggle);
      await waitFor(() => {
        expect(invokeMock).toHaveBeenCalledWith("set_permission_enabled", {
          scope: "file_write",
          enabled: true,
        });
      });
    } finally {
      delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
    }
  });
});
