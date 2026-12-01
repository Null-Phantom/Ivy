import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "./cn.js";

export type StatusTone = "neutral" | "good" | "warn" | "danger" | "active";

const TONE_CLASSES: Record<StatusTone, string> = {
  neutral:
    "border-[var(--ivy-border)] bg-[var(--ivy-surface-subtle)] text-[var(--ivy-text-secondary)]",
  good: "border-[color-mix(in_srgb,var(--ivy-success)_35%,transparent)] bg-[var(--ivy-success-soft)] text-[var(--ivy-success)]",
  warn: "border-[color-mix(in_srgb,var(--ivy-warning)_35%,transparent)] bg-[var(--ivy-warning-soft)] text-[var(--ivy-warning)]",
  danger:
    "border-[color-mix(in_srgb,var(--ivy-danger)_35%,transparent)] bg-[var(--ivy-danger-soft)] text-[var(--ivy-danger)]",
  active: "border-[var(--ivy-accent-border)] bg-[var(--ivy-accent-soft)] text-[var(--ivy-accent)]",
};

export interface StatusBadgeProps {
  tone: StatusTone;
  children: ReactNode;
  className?: string;
}

export function StatusBadge({ tone, children, className }: StatusBadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium",
        TONE_CLASSES[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

export interface ToastItem {
  id: string;
  title: string;
  description?: string;
  tone?: "info" | "success" | "error";
}

export interface ToastViewportProps {
  items: ToastItem[];
  onDismiss: (id: string) => void;
}

export function ToastViewport({ items, onDismiss }: ToastViewportProps) {
  if (items.length === 0) return null;

  return (
    <div
      aria-live="polite"
      aria-label="Notifications"
      className="fixed bottom-4 right-4 z-50 flex w-full max-w-sm flex-col gap-2"
    >
      {items.map((item) => (
        <div
          key={item.id}
          role="status"
          className="flex items-start gap-3 rounded-2xl border border-[var(--ivy-border-strong)] bg-[var(--ivy-surface-elevated)] p-3.5 text-sm shadow-[var(--ivy-shadow-elevated)]"
        >
          {item.tone === "success" ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[var(--ivy-success)]" />
          ) : item.tone === "error" ? (
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-[var(--ivy-danger)]" />
          ) : (
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-[var(--ivy-accent)]" />
          )}
          <div className="min-w-0 flex-1">
            <p className="font-medium text-[var(--ivy-text-primary)]">{item.title}</p>
            {item.description ? (
              <p className="mt-0.5 text-xs text-[var(--ivy-text-secondary)]">{item.description}</p>
            ) : null}
          </div>
          <button
            type="button"
            onClick={() => onDismiss(item.id)}
            aria-label={`Dismiss ${item.title}`}
            className="rounded-md p-1 text-[var(--ivy-text-muted)] hover:bg-[var(--ivy-surface-subtle)] hover:text-[var(--ivy-text-primary)]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
