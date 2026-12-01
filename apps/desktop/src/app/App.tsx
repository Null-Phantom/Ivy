import { MotionConfig } from "framer-motion";
import { useEffect } from "react";
import { AssistantScreen } from "../features/assistant/AssistantScreen.js";
import { HistoryScreen } from "../features/history/HistoryScreen.js";
import { PermissionsScreen } from "../features/permissions/PermissionsScreen.js";
import { SettingsScreen } from "../features/settings/SettingsScreen.js";
import { TasksScreen } from "../features/tasks/TasksScreen.js";
import { DesktopShell } from "../layouts/DesktopShell.js";
import { subscribeRuntimeEvents, subscribeRuntimeHealth } from "../services/tauriBridge.js";
import { useAppStore } from "../stores/useAppStore.js";
import { useAssistantStore } from "../stores/useAssistantStore.js";
import { useSettingsStore } from "../stores/useSettingsStore.js";

export function App() {
  const route = useAppStore((s) => s.route);
  const setRoute = useAppStore((s) => s.setRoute);
  const refreshHostState = useAppStore((s) => s.refreshHostState);
  const applyRuntimeHealthEvent = useAppStore((s) => s.applyRuntimeHealthEvent);
  const applyRuntimeEvent = useAssistantStore((s) => s.applyRuntimeEvent);
  const loadRuntimeTasks = useAssistantStore((s) => s.loadRuntimeTasks);

  const reducedMotion = useSettingsStore((s) => s.settings.reducedMotion);
  const defaultRoute = useSettingsStore((s) => s.settings.defaultRoute);

  useEffect(() => {
    setRoute(defaultRoute);
    void refreshHostState().then(() => loadRuntimeTasks());

    let unlistenHealth: (() => void) | null = null;
    let unlistenEvents: (() => void) | null = null;

    void subscribeRuntimeHealth((status) => {
      applyRuntimeHealthEvent(status);
      if (status.running) {
        void loadRuntimeTasks();
      }
    }).then((fn) => {
      unlistenHealth = fn;
    });

    void subscribeRuntimeEvents((envelope) => {
      applyRuntimeEvent(envelope);
    }).then((fn) => {
      unlistenEvents = fn;
    });

    return () => {
      unlistenHealth?.();
      unlistenEvents?.();
    };
    // Initialize default route, runtime state, and Tauri event subscriptions once on mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <MotionConfig reducedMotion={reducedMotion ? "always" : "user"}>
      <DesktopShell>
        {route === "assistant" ? <AssistantScreen /> : null}
        {route === "tasks" ? <TasksScreen /> : null}
        {route === "history" ? <HistoryScreen /> : null}
        {route === "permissions" ? <PermissionsScreen /> : null}
        {route === "settings" ? <SettingsScreen /> : null}
      </DesktopShell>
    </MotionConfig>
  );
}
