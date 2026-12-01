import { AlertTriangle, Inbox, Loader2 } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./button.js";
import { cn } from "./cn.js";

export interface StateViewProps {
  title: string;
  description?: string;
  icon?: ReactNode;
  actionLabel?: string;
  onAction?: () => void;
  className?: string;
}

export function LoadingState({ title, description, className }: StateViewProps) {
  return (
    <div
      role="status"
      className={cn(
        "flex flex-col items-center justify-center rounded-2xl border border-[var(--ivy-border)] bg-[var(--ivy-surface)] px-6 py-10 text-center",
        className,
      )}
    >
      <Loader2 className="h-6 w-6 animate-spin text-[var(--ivy-accent)]" aria-hidden="true" />
      <p className="mt-3 text-sm font-medium text-[var(--ivy-text-primary)]">{title}</p>
      {description ? (
        <p className="mt-1 max-w-sm text-xs text-[var(--ivy-text-secondary)]">{description}</p>
      ) : null}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  icon,
  actionLabel,
  onAction,
  className,
}: StateViewProps) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center rounded-2xl border border-dashed border-[var(--ivy-border-strong)] bg-[var(--ivy-surface)] px-6 py-12 text-center",
        className,
      )}
    >
      <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-[var(--ivy-surface-subtle)] text-[var(--ivy-text-secondary)]">
        {icon ?? <Inbox className="h-5 w-5" aria-hidden="true" />}
      </div>
      <p className="mt-3.5 text-sm font-semibold text-[var(--ivy-text-primary)]">{title}</p>
      {description ? (
        <p className="mt-1.5 max-w-md text-xs leading-relaxed text-[var(--ivy-text-secondary)]">
          {description}
        </p>
      ) : null}
      {actionLabel && onAction ? (
        <Button variant="secondary" size="sm" className="mt-4" onClick={onAction}>
          {actionLabel}
        </Button>
      ) : null}
    </div>
  );
}

export function ErrorState({
  title,
  description,
  actionLabel = "Retry",
  onAction,
  className,
}: StateViewProps) {
  return (
    <div
      role="alert"
      className={cn(
        "flex flex-col items-center justify-center rounded-2xl border border-[color-mix(in_srgb,var(--ivy-danger)_35%,transparent)] bg-[var(--ivy-danger-soft)] px-6 py-8 text-center",
        className,
      )}
    >
      <AlertTriangle className="h-6 w-6 text-[var(--ivy-danger)]" aria-hidden="true" />
      <p className="mt-2.5 text-sm font-semibold text-[var(--ivy-text-primary)]">{title}</p>
      {description ? (
        <p className="mt-1 max-w-md text-xs text-[var(--ivy-text-secondary)]">{description}</p>
      ) : null}
      {onAction ? (
        <Button variant="outline" size="sm" className="mt-4" onClick={onAction}>
          {actionLabel}
        </Button>
      ) : null}
    </div>
  );
}
