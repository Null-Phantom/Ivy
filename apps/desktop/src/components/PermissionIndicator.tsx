import { Eye, Mic, MicOff, ShieldAlert } from "lucide-react";
import { StatusBadge } from "@ivy/ui";
import type { PermissionSnapshot } from "../types/runtime.js";
import type { AssistantActivityState } from "../types/ui.js";

export interface PermissionIndicatorProps {
  permissions: PermissionSnapshot | null;
  activityState: AssistantActivityState;
  inTauri: boolean;
  onClick?: () => void;
}

export function PermissionIndicator({
  permissions,
  activityState,
  inTauri,
  onClick,
}: PermissionIndicatorProps) {
  const micEntry = permissions?.entries.find((e) => e.scope === "microphone");
  const screenEntry = permissions?.entries.find((e) => e.scope === "screen_observation");
  const micActive = activityState === "listening" || Boolean(micEntry?.active_now);
  const screenActive = Boolean(screenEntry?.active_now);
  const emergency = Boolean(permissions?.emergency_stop_active);

  return (
    <button
      type="button"
      onClick={onClick}
      className="flex flex-wrap items-center gap-2 rounded-full border border-[var(--ivy-border)] bg-[var(--ivy-surface)] px-2.5 py-1 text-left transition-colors hover:border-[var(--ivy-border-strong)] cursor-pointer"
      aria-label="Open Permissions Center"
    >
      {emergency ? (
        <StatusBadge tone="danger">
          <ShieldAlert className="h-3 w-3" aria-hidden="true" />
          Emergency Stop
        </StatusBadge>
      ) : null}

      <StatusBadge tone={micActive ? "good" : "neutral"}>
        {micActive ? (
          <Mic className="h-3 w-3" aria-hidden="true" />
        ) : (
          <MicOff className="h-3 w-3" aria-hidden="true" />
        )}
        {micActive
          ? "Mic Active"
          : inTauri
            ? `Mic: ${micEntry?.os_state ?? "unknown"}`
            : "Mic Idle"}
      </StatusBadge>

      <StatusBadge tone={screenActive ? "active" : "neutral"}>
        <Eye className="h-3 w-3" aria-hidden="true" />
        {screenActive ? "Observing Screen" : "Screen Off"}
      </StatusBadge>
    </button>
  );
}
