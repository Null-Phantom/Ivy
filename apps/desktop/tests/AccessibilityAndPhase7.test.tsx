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

describe("Phase 7 Accessibility, Usability, and Responsive Layout", () => {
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

  it("exposes screen-reader labels, aria-current navigation, and listbox semantics", () => {
    render(<App />);

    const nav = screen.getByRole("navigation", { name: "Ivy workspaces" });
    const assistantBtn = within(nav).getByRole("button", { name: "Assistant" });
    expect(assistantBtn).toHaveAttribute("aria-current", "page");

    const tasksBtn = within(nav).getByRole("button", { name: "Tasks" });
    fireEvent.click(tasksBtn);
    expect(tasksBtn).toHaveAttribute("aria-current", "page");

    const taskListbox = screen.getByRole("listbox", { name: "Task list" });
    const options = within(taskListbox).getAllByRole("option");
    expect(options.length).toBeGreaterThan(0);
    expect(options[0]).toHaveAttribute("aria-selected", "true");
    if (options[1]) {
      fireEvent.click(options[1]);
      expect(options[1]).toHaveAttribute("aria-selected", "true");
    }

    const stepsList = screen.getByRole("list", { name: "Task execution steps" });
    expect(stepsList).toBeInTheDocument();
  });

  it("supports keyboard navigation and Enter-to-send without Shift", () => {
    render(<App />);
    const input = screen.getByRole("textbox");
    input.focus();
    expect(document.activeElement).toBe(input);

    fireEvent.change(input, { target: { value: "Open calculator" } });
    fireEvent.keyDown(input, { key: "Enter", shiftKey: false });
    expect((input as HTMLTextAreaElement).value).toBe("");
  });

  it("applies reduced motion preference and supports window resizing", () => {
    useSettingsStore.setState({
      settings: { ...DEFAULT_SETTINGS, reducedMotion: true },
      activeCategory: "appearance",
    });
    render(<App />);

    // Verify reduced motion toggle is accessible in Appearance settings.
    const nav = screen.getByRole("navigation", { name: "Ivy workspaces" });
    fireEvent.click(within(nav).getByRole("button", { name: "Settings" }));
    const reducedSwitch = screen.getByRole("switch", { name: "Reduced motion" });
    expect(reducedSwitch).toHaveAttribute("aria-checked", "true");

    // Simulate compact desktop window resize and verify navigation remains usable.
    Object.defineProperty(window, "innerWidth", { writable: true, configurable: true, value: 900 });
    Object.defineProperty(window, "innerHeight", { writable: true, configurable: true, value: 640 });
    fireEvent(window, new Event("resize"));
    expect(screen.getByRole("navigation", { name: "Ivy workspaces" })).toBeInTheDocument();
  });
});
