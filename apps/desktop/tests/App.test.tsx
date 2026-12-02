import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { App } from "../src/app/App.js";
import {
  createPreviewConversations,
  createPreviewTasks,
} from "../src/services/previewDataService.js";
import { DEFAULT_SETTINGS } from "../src/services/settingsPersistence.js";
import { useAppStore } from "../src/stores/useAppStore.js";
import { useAssistantStore } from "../src/stores/useAssistantStore.js";
import { useSettingsStore } from "../src/stores/useSettingsStore.js";

describe("Ivy Desktop UI (Phase 1)", () => {
  beforeEach(() => {
    window.localStorage.clear();
    const convs = createPreviewConversations();
    const tasks = createPreviewTasks();
    useSettingsStore.setState({ settings: DEFAULT_SETTINGS, activeCategory: "general" });
    useAppStore.setState({ route: "assistant", toasts: [], sidebarCollapsed: false });
    useAssistantStore.setState({
      activityState: "idle",
      conversations: convs,
      activeConversationId: convs[0]?.id ?? null,
      tasks,
      selectedTaskId: tasks[0]?.task.task_id ?? "",
    });
  });

  it("renders assistant states (idle, listening, thinking, speaking) and theme switching", () => {
    render(<App />);

    expect(screen.getByText("Ivy Assistant")).toBeInTheDocument();
    expect(screen.getByText("Good evening. How can I help you today?")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Listening" }));
    expect(screen.getByText("Listening · Microphone Live")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Thinking" }));
    expect(
      screen.getByText("Checking permissions and verification criteria before acting."),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Speaking" }));
    expect(screen.getByText("Speaking · Avatar lip-sync active")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Interrupt" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Switch to light theme" }));
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
  });

  it("renders task stepper, pending approval action, and verification evidence", () => {
    render(<App />);
    const nav = screen.getByRole("navigation", { name: "Ivy workspaces" });
    fireEvent.click(within(nav).getByRole("button", { name: "Tasks" }));

    expect(screen.getByText("Task Execution")).toBeInTheDocument();
    expect(screen.getByText("Confirmation Required Before External Action")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Approve & Continue" }));
    expect(screen.getByText("Completion Verification Evidence")).toBeInTheDocument();
  });

  it("supports history search and delete confirmation", () => {
    render(<App />);
    const nav = screen.getByRole("navigation", { name: "Ivy workspaces" });
    fireEvent.click(within(nav).getByRole("button", { name: "History" }));

    const search = screen.getByLabelText("Search conversation history");
    fireEvent.change(search, { target: { value: "notarization" } });
    expect(screen.getByText("Release checklist review")).toBeInTheDocument();
    expect(screen.queryByText("Morning workspace briefing")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Delete Release checklist review" }));
    expect(screen.getByText("Delete conversation?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete Conversation" }));
    expect(screen.queryByText("Release checklist review")).not.toBeInTheDocument();
  });

  it("renders honest permissions center and all 13 settings sections", () => {
    render(<App />);
    const nav = screen.getByRole("navigation", { name: "Ivy workspaces" });

    fireEvent.click(within(nav).getByRole("button", { name: "Permissions" }));
    expect(screen.getByText("Permissions Center")).toBeInTheDocument();
    expect(screen.getByText("Microphone")).toBeInTheDocument();
    expect(screen.getByText("Screen Observation")).toBeInTheDocument();
    expect(screen.getByText("Accessibility")).toBeInTheDocument();
    expect(screen.getByText("Automation")).toBeInTheDocument();
    expect(screen.getByText("Notifications")).toBeInTheDocument();

    fireEvent.click(within(nav).getByRole("button", { name: "Settings" }));
    const settingsNav = screen.getByRole("navigation", { name: "Settings categories" });
    const expectedSections = [
      "General",
      "Appearance",
      "Voice",
      "Wake word",
      "Avatar",
      "Language",
      "Privacy",
      "Permissions",
      "AI provider",
      "Automation",
      "Notifications",
      "Advanced",
      "About Ivy",
    ];
    for (const label of expectedSections) {
      expect(within(settingsNav).getByRole("button", { name: label })).toBeInTheDocument();
    }
    fireEvent.click(within(settingsNav).getByRole("button", { name: "About Ivy" }));
    expect(screen.getByText("Unfinished Integrations (Upcoming Phases)")).toBeInTheDocument();
  });

  it("supports voice mute toggle and Phase 3 voice, wake-word, and privacy settings", () => {
    render(<App />);

    // Mute control is accessible directly from Assistant view.
    fireEvent.click(screen.getByRole("button", { name: "Mute microphone and voice" }));
    expect(screen.getByText("Muted")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Unmute microphone and voice" }));

    const nav = screen.getByRole("navigation", { name: "Ivy workspaces" });
    fireEvent.click(within(nav).getByRole("button", { name: "Settings" }));
    const settingsNav = screen.getByRole("navigation", { name: "Settings categories" });

    fireEvent.click(within(settingsNav).getByRole("button", { name: "Voice" }));
    expect(screen.getByText("Microphone input device")).toBeInTheDocument();
    expect(screen.getByText("Speaker output device")).toBeInTheDocument();
    expect(screen.getByText("Output volume")).toBeInTheDocument();

    fireEvent.click(within(settingsNav).getByRole("button", { name: "Wake word" }));
    expect(screen.getByText("Enable local wake word")).toBeInTheDocument();
    expect(screen.getByText(/Push-to-Talk Local Fallback/i)).toBeInTheDocument();

    fireEvent.click(within(settingsNav).getByRole("button", { name: "Privacy" }));
    expect(screen.getByText("Retain voice session transcripts")).toBeInTheDocument();
  });

  it("stops speaking animation and transitions to listening on interrupt, and exposes Avatar settings", () => {
    render(<App />);

    fireEvent.click(screen.getByRole("button", { name: "Speaking" }));
    expect(screen.getByText("Speaking · Avatar lip-sync active")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Interrupt" }));
    expect(screen.getByText("Listening · Microphone Live")).toBeInTheDocument();
    expect(screen.getByText("Interrupted")).toBeInTheDocument();

    const nav = screen.getByRole("navigation", { name: "Ivy workspaces" });
    fireEvent.click(within(nav).getByRole("button", { name: "Settings" }));
    const settingsNav = screen.getByRole("navigation", { name: "Settings categories" });

    fireEvent.click(within(settingsNav).getByRole("button", { name: "Avatar" }));
    expect(screen.getByText("Show 3D digital human avatar")).toBeInTheDocument();
    expect(screen.getByText("Digital human presentation")).toBeInTheDocument();
    expect(screen.getByText("Avatar stage size")).toBeInTheDocument();
    expect(screen.getByText("GPU & Asset Telemetry")).toBeInTheDocument();
    expect(screen.getByText(/MIT License/)).toBeInTheDocument();
  });
});
