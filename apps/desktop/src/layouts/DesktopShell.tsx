import {
  CheckSquare,
  History,
  MessageSquareText,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  ShieldCheck,
  ShieldOff,
  Sparkles,
  Sun,
} from "lucide-react";
import type { ReactNode } from "react";
import { Button, IconButton, StatusBadge, ToastViewport, TooltipProvider } from "@ivy/ui";
import { useThemeSync } from "../hooks/useThemeSync.js";
import { useAppStore } from "../stores/useAppStore.js";
import { useAssistantStore } from "../stores/useAssistantStore.js";
import { useSettingsStore } from "../stores/useSettingsStore.js";
import type { AppRoute } from "../types/ui.js";
import { PermissionIndicator } from "../components/PermissionIndicator.js";

const NAV_ITEMS: Array<{ id: AppRoute; label: string; icon: typeof MessageSquareText }> = [
  { id: "assistant", label: "Assistant", icon: MessageSquareText },
  { id: "tasks", label: "Tasks", icon: CheckSquare },
  { id: "history", label: "History", icon: History },
  { id: "permissions", label: "Permissions", icon: ShieldCheck },
  { id: "settings", label: "Settings", icon: Settings },
];

export interface DesktopShellProps {
  children: ReactNode;
}

export function DesktopShell({ children }: DesktopShellProps) {
  const {
    route,
    sidebarCollapsed,
    inTauri,
    runtime,
    permissions,
    toasts,
    setRoute,
    toggleSidebar,
    dismissToast,
    activateEmergencyStop,
    clearEmergencyStop,
  } = useAppStore();
  const activityState = useAssistantStore((s) => s.activityState);
  const { settings, updateSettings } = useSettingsStore();

  const resolvedTheme = useThemeSync(settings.theme, settings.reducedMotion);
  const emergencyActive = Boolean(permissions?.emergency_stop_active);

  const toggleTheme = () => {
    updateSettings({ theme: resolvedTheme === "dark" ? "light" : "dark" });
  };

  return (
    <TooltipProvider delayDuration={250}>
      <div className="flex h-screen w-full overflow-hidden bg-[var(--ivy-canvas)] text-[var(--ivy-text-primary)]">
        {/* Left Navigation Rail */}
        <aside
          aria-label="Primary navigation"
          className={`flex shrink-0 flex-col border-r border-[var(--ivy-border)] bg-[var(--ivy-surface)] transition-[width] duration-200 ${
            sidebarCollapsed ? "w-[72px]" : "w-[228px]"
          }`}
        >
          <div className="flex h-14 items-center justify-between border-b border-[var(--ivy-border)] px-3.5">
            <div className="flex items-center gap-2.5 overflow-hidden">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[var(--ivy-accent-soft)] text-[var(--ivy-accent)]">
                <Sparkles className="h-4 w-4" aria-hidden="true" />
              </div>
              {!sidebarCollapsed ? (
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold tracking-tight">Ivy</p>
                  <p className="truncate text-[11px] text-[var(--ivy-text-muted)]">
                    Personal Companion
                  </p>
                </div>
              ) : null}
            </div>
            <IconButton
              label={sidebarCollapsed ? "Expand navigation" : "Collapse navigation"}
              tooltip={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
              icon={
                sidebarCollapsed ? (
                  <PanelLeftOpen className="h-4 w-4" />
                ) : (
                  <PanelLeftClose className="h-4 w-4" />
                )
              }
              size="sm"
              onClick={toggleSidebar}
            />
          </div>

          <nav className="flex-1 space-y-1 p-2.5" aria-label="Ivy workspaces">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = route === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  aria-current={active ? "page" : undefined}
                  onClick={() => setRoute(item.id)}
                  className={`flex w-full cursor-pointer items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors ${
                    active
                      ? "bg-[var(--ivy-accent-soft)] text-[var(--ivy-accent)]"
                      : "text-[var(--ivy-text-secondary)] hover:bg-[var(--ivy-surface-subtle)] hover:text-[var(--ivy-text-primary)]"
                  } ${sidebarCollapsed ? "justify-center px-0" : ""}`}
                >
                  <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                  {!sidebarCollapsed ? <span className="truncate">{item.label}</span> : null}
                </button>
              );
            })}
          </nav>

          <div className="space-y-2 border-t border-[var(--ivy-border)] p-2.5">
            {emergencyActive ? (
              <Button
                size="sm"
                variant="outline"
                className="w-full justify-center"
                onClick={() => void clearEmergencyStop()}
              >
                {sidebarCollapsed ? "Reset" : "Clear Emergency Stop"}
              </Button>
            ) : (
              <Button
                size="sm"
                variant="danger"
                className="w-full justify-center"
                onClick={() => void activateEmergencyStop()}
                aria-label="Emergency Stop"
              >
                <ShieldOff className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                {!sidebarCollapsed ? <span>Emergency Stop</span> : null}
              </Button>
            )}

            <button
              type="button"
              onClick={toggleTheme}
              aria-label={`Switch to ${resolvedTheme === "dark" ? "light" : "dark"} theme`}
              className={`flex w-full cursor-pointer items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium text-[var(--ivy-text-secondary)] transition-colors hover:bg-[var(--ivy-surface-subtle)] hover:text-[var(--ivy-text-primary)] ${
                sidebarCollapsed ? "justify-center px-0" : ""
              }`}
            >
              {resolvedTheme === "dark" ? (
                <Sun className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              ) : (
                <Moon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              )}
              {!sidebarCollapsed ? (
                <span>{resolvedTheme === "dark" ? "Light theme" : "Dark theme"}</span>
              ) : null}
            </button>
          </div>
        </aside>

        {/* Main Workspace Column */}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-[var(--ivy-border)] bg-[var(--ivy-surface)] px-5">
            <div className="flex min-w-0 items-center gap-2.5">
              <h1 className="truncate text-sm font-semibold capitalize text-[var(--ivy-text-primary)]">
                {route === "assistant" ? "Ivy Assistant" : route}
              </h1>
              <StatusBadge
                tone={
                  !inTauri
                    ? "neutral"
                    : runtime?.running
                      ? "good"
                      : runtime?.lifecycle === "degraded"
                        ? "danger"
                        : "warn"
                }
              >
                {!inTauri
                  ? "UI Preview"
                  : runtime?.running
                    ? `Runtime Ready (${runtime.port})`
                    : `Sidecar: ${runtime?.lifecycle ?? "starting"}`}
              </StatusBadge>
            </div>

            <PermissionIndicator
              permissions={permissions}
              activityState={activityState}
              inTauri={inTauri}
              onClick={() => setRoute("permissions")}
            />
          </header>

          <main id="ivy-main-content" className="min-h-0 flex-1 overflow-y-auto px-5 py-5 sm:px-7">
            <div className="mx-auto flex h-full w-full max-w-5xl flex-col">{children}</div>
          </main>
        </div>
      </div>

      <ToastViewport items={toasts} onDismiss={dismissToast} />
    </TooltipProvider>
  );
}
