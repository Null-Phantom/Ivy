import {
  Accessibility,
  Bell,
  Bot,
  ExternalLink,
  Eye,
  Mic,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  ErrorState,
  LoadingState,
  StatusBadge,
  Switch,
  type StatusTone,
} from "@ivy/ui";
import type { PermissionEntry, PermissionScope } from "@ivy/contracts";
import { useAppStore } from "../../stores/useAppStore.js";

const OS_SETTINGS_SCOPES = new Set<PermissionScope>([
  "microphone",
  "wake_word",
  "screen_observation",
  "accessibility",
  "desktop_automation",
]);

interface PermissionCategorySpec {
  id: string;
  title: string;
  description: string;
  scopes: PermissionScope[];
  icon: typeof Mic;
}

const PERMISSION_CATEGORIES: PermissionCategorySpec[] = [
  {
    id: "microphone",
    title: "Microphone",
    description: "Required for voice conversation and local wake-word audio input.",
    scopes: ["microphone", "wake_word"],
    icon: Mic,
  },
  {
    id: "screen_observation",
    title: "Screen Observation",
    description: "Explicitly permissioned desktop frame capture for visual context fallback.",
    scopes: ["screen_observation"],
    icon: Eye,
  },
  {
    id: "accessibility",
    title: "Accessibility",
    description: "macOS Accessibility / Windows UI Automation read and control access.",
    scopes: ["accessibility"],
    icon: Accessibility,
  },
  {
    id: "automation",
    title: "Automation",
    description: "Browser automation, desktop UI control, app launch, and scoped file access.",
    scopes: [
      "browser_automation",
      "desktop_automation",
      "application_launch",
      "file_read",
      "file_write",
    ],
    icon: Bot,
  },
  {
    id: "notifications",
    title: "Notifications",
    description: "System notifications for completed background tasks and pending approvals.",
    scopes: ["notifications"],
    icon: Bell,
  },
];

function toneForEntry(entry: PermissionEntry | undefined, inTauri: boolean): StatusTone {
  if (!inTauri || !entry) return "neutral";
  if (entry.active_now) return "active";
  if (entry.os_state === "granted" && entry.user_enabled) return "good";
  if (entry.os_state === "denied" || entry.os_state === "restricted") return "danger";
  return "warn";
}

export function PermissionsScreen() {
  const {
    inTauri,
    runtimeLoading,
    runtimeError,
    permissions,
    desktopCapability,
    refreshHostState,
    togglePermissionScope,
    openOsSettings,
    activateEmergencyStop,
    clearEmergencyStop,
  } = useAppStore();

  const findEntry = (scope: PermissionScope) =>
    permissions?.entries.find((item) => item.scope === scope);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-[var(--ivy-text-primary)]">
            Permissions Center
          </h2>
          <p className="text-xs text-[var(--ivy-text-secondary)]">
            Actual capability states reported by the desktop runtime. Ivy never invents granted
            permissions.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant="secondary"
            onClick={() => void refreshHostState()}
            disabled={runtimeLoading}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${runtimeLoading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            Refresh Status
          </Button>
          {permissions?.emergency_stop_active ? (
            <Button size="sm" variant="outline" onClick={() => void clearEmergencyStop()}>
              Clear Emergency Stop
            </Button>
          ) : (
            <Button
              size="sm"
              variant="danger"
              disabled={!inTauri}
              onClick={() => void activateEmergencyStop("Emergency stop from Permissions Center")}
            >
              <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
              Emergency Stop
            </Button>
          )}
        </div>
      </div>

      {!inTauri ? (
        <Card className="border-[color-mix(in_srgb,var(--ivy-warning)_35%,transparent)]">
          <CardHeader>
            <CardTitle className="text-sm text-[var(--ivy-warning)]">
              Browser Preview Mode — Desktop Runtime Not Attached
            </CardTitle>
            <CardDescription>
              Real OS permission states (macOS TCC &amp; Windows privacy/UIA capabilities) are
              queried from the Tauri Rust host. Because this UI is running in a browser preview, all
              capabilities honestly report unavailable rather than simulated grants.
            </CardDescription>
          </CardHeader>
        </Card>
      ) : null}

      {inTauri && desktopCapability ? (
        <Card>
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
            <div>
              <CardTitle className="text-sm">
                Native Desktop Adapter ({desktopCapability.platform})
              </CardTitle>
              <CardDescription>{desktopCapability.note}</CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge tone={desktopCapability.accessibility_granted ? "good" : "warn"}>
                AX / UIA: {desktopCapability.accessibility_granted ? "granted" : "pending"}
              </StatusBadge>
              <StatusBadge tone={desktopCapability.screen_capture_granted ? "good" : "warn"}>
                Screen: {desktopCapability.screen_capture_granted ? "granted" : "pending"}
              </StatusBadge>
              <StatusBadge tone={desktopCapability.execution_enabled ? "active" : "neutral"}>
                {desktopCapability.execution_enabled ? "Bridge Ready" : "Read-Only / Pending"}
              </StatusBadge>
            </div>
          </CardHeader>
        </Card>
      ) : null}

      {runtimeLoading ? (
        <LoadingState
          title="Querying desktop runtime permissions"
          description="Requesting live capability snapshot from the Tauri host..."
        />
      ) : runtimeError ? (
        <ErrorState
          title="Unable to read desktop permissions"
          description={runtimeError}
          onAction={() => void refreshHostState()}
        />
      ) : (
        <div className="grid gap-4">
          {PERMISSION_CATEGORIES.map((category) => {
            const Icon = category.icon;
            return (
              <Card key={category.id}>
                <CardHeader className="flex flex-row items-start justify-between gap-3">
                  <div className="flex items-start gap-3">
                    <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[var(--ivy-surface-subtle)] text-[var(--ivy-accent)]">
                      <Icon className="h-4 w-4" aria-hidden="true" />
                    </div>
                    <div>
                      <CardTitle>{category.title}</CardTitle>
                      <CardDescription>{category.description}</CardDescription>
                    </div>
                  </div>
                </CardHeader>

                <CardContent className="space-y-2">
                  {category.scopes.map((scope) => {
                    const entry = findEntry(scope);
                    const label = inTauri
                      ? (entry?.os_state ?? "unavailable")
                      : "unavailable (browser preview)";
                    return (
                      <div
                        key={scope}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--ivy-border)] bg-[var(--ivy-surface-elevated)] px-3.5 py-2.5"
                      >
                        <div>
                          <p className="text-xs font-medium text-[var(--ivy-text-primary)]">
                            {scope}
                          </p>
                          <p className="text-[11px] text-[var(--ivy-text-muted)]">
                            {entry?.reason ??
                              (inTauri
                                ? "Reported directly by Tauri host."
                                : "Launch inside Ivy desktop app to inspect OS grant state.")}
                          </p>
                        </div>
                        <div className="flex items-center gap-2">
                          <StatusBadge tone={toneForEntry(entry, inTauri)}>
                            {entry?.active_now ? "active now" : label}
                          </StatusBadge>
                          {inTauri && entry?.os_state === "granted" ? (
                            <Switch
                              aria-label={`Toggle ${scope}`}
                              checked={entry.user_enabled}
                              disabled={Boolean(permissions?.emergency_stop_active)}
                              onCheckedChange={(checked) =>
                                void togglePermissionScope(scope, checked)
                              }
                            />
                          ) : inTauri && OS_SETTINGS_SCOPES.has(scope) ? (
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => void openOsSettings(scope)}
                            >
                              <ExternalLink className="h-3 w-3" aria-hidden="true" />
                              Open OS Settings
                            </Button>
                          ) : null}
                        </div>
                      </div>
                    );
                  })}
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
