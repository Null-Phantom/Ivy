import { AlertTriangle, CheckCircle2, Circle, Clock, ShieldCheck, XCircle } from "lucide-react";
import { Button, Card, CardContent, CardHeader, CardTitle, StatusBadge } from "@ivy/ui";
import type { TaskWorkspaceItem } from "../types/ui.js";

export interface TaskStepperProps {
  item: TaskWorkspaceItem;
  onApprove: (taskId: string) => void;
  onDeny: (taskId: string) => void;
  onCancel?: (taskId: string) => void;
}

export function TaskStepper({ item, onApprove, onDeny, onCancel }: TaskStepperProps) {
  const { task, pendingApproval, recoverySuggestion, completionEvidence, isPreview } = item;
  const completedCount = task.steps.filter((s) => s.status === "completed").length;
  const canCancel = onCancel && !["completed", "failed", "cancelled"].includes(task.status);

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <CardTitle className="text-base">{task.prompt}</CardTitle>
              {isPreview ? <StatusBadge tone="neutral">UI Preview</StatusBadge> : null}
            </div>
            <p className="mt-1 text-xs text-[var(--ivy-text-secondary)]">
              {completedCount} of {task.steps.length} steps completed · Status:{" "}
              <span className="font-medium text-[var(--ivy-text-primary)]">{task.status}</span>
            </p>
          </div>
          <div className="flex items-center gap-2">
            {canCancel ? (
              <Button size="sm" variant="outline" onClick={() => onCancel(task.task_id)}>
                Cancel Task
              </Button>
            ) : null}
            <StatusBadge
              tone={
                task.status === "completed"
                  ? "good"
                  : task.status === "failed"
                    ? "danger"
                    : task.status === "awaiting_approval"
                      ? "warn"
                      : "active"
              }
            >
              {task.status.replace("_", " ")}
            </StatusBadge>
          </div>
        </CardHeader>

        <CardContent>
          <ol className="space-y-2.5" aria-label="Task execution steps">
            {task.steps.map((step, idx) => {
              const isCompleted = step.status === "completed";
              const isFailed = step.status === "failed";
              const isWaiting = step.status === "awaiting_approval";
              const isCurrent =
                step.status === "executing" ||
                step.status === "planning" ||
                step.status === "verifying" ||
                isWaiting;

              return (
                <li
                  key={step.step_id}
                  className={`flex items-start justify-between gap-3 rounded-xl border px-3.5 py-3 ${
                    isCurrent
                      ? "border-[var(--ivy-accent-border)] bg-[var(--ivy-accent-soft)]"
                      : "border-[var(--ivy-border)] bg-[var(--ivy-surface-elevated)]"
                  }`}
                >
                  <div className="flex items-start gap-3">
                    <span className="mt-0.5 shrink-0">
                      {isCompleted ? (
                        <CheckCircle2
                          className="h-4 w-4 text-[var(--ivy-success)]"
                          aria-hidden="true"
                        />
                      ) : isFailed ? (
                        <XCircle className="h-4 w-4 text-[var(--ivy-danger)]" aria-hidden="true" />
                      ) : isWaiting ? (
                        <Clock className="h-4 w-4 text-[var(--ivy-warning)]" aria-hidden="true" />
                      ) : (
                        <Circle
                          className="h-4 w-4 text-[var(--ivy-text-muted)]"
                          aria-hidden="true"
                        />
                      )}
                    </span>
                    <div>
                      <p className="text-sm font-medium text-[var(--ivy-text-primary)]">
                        {idx + 1}. {step.title}
                      </p>
                      <p className="mt-0.5 text-xs text-[var(--ivy-text-secondary)]">
                        Step status: {step.status.replace("_", " ")} · Verification:{" "}
                        {step.verification.replace("_", " ")}
                      </p>
                    </div>
                  </div>
                </li>
              );
            })}
          </ol>
        </CardContent>
      </Card>

      {pendingApproval ? (
        <Card className="border-[color-mix(in_srgb,var(--ivy-warning)_40%,transparent)]">
          <CardHeader>
            <div className="flex items-center justify-between gap-2">
              <CardTitle className="flex items-center gap-2 text-sm text-[var(--ivy-warning)]">
                <AlertTriangle className="h-4 w-4" aria-hidden="true" />
                Confirmation Required Before External Action
              </CardTitle>
              <StatusBadge tone="warn">{pendingApproval.risk_level.replace("_", " ")}</StatusBadge>
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-sm text-[var(--ivy-text-primary)]">
              {pendingApproval.action_summary}
            </p>
            <div className="rounded-xl border border-[var(--ivy-border)] bg-[var(--ivy-surface-subtle)] px-3 py-2 text-xs text-[var(--ivy-text-secondary)]">
              Target: {pendingApproval.affected_targets.join(", ")}
            </div>
            <div className="flex flex-wrap gap-2.5">
              <Button size="sm" variant="primary" onClick={() => onApprove(task.task_id)}>
                Approve &amp; Continue
              </Button>
              <Button size="sm" variant="outline" onClick={() => onDeny(task.task_id)}>
                Deny Action
              </Button>
            </div>
          </CardContent>
        </Card>
      ) : null}

      {task.error ? (
        <Card className="border-[color-mix(in_srgb,var(--ivy-danger)_40%,transparent)]">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-sm text-[var(--ivy-danger)]">
              <XCircle className="h-4 w-4" aria-hidden="true" />
              Error &amp; Recovery ({task.error.code})
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            <p className="text-[var(--ivy-text-primary)]">{task.error.message}</p>
            {recoverySuggestion ? (
              <p className="text-xs text-[var(--ivy-text-secondary)]">
                Suggested recovery: {recoverySuggestion}
              </p>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {completionEvidence ? (
        <Card className="border-[color-mix(in_srgb,var(--ivy-success)_35%,transparent)]">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-sm text-[var(--ivy-success)]">
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
              Completion Verification Evidence
            </CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-sm text-[var(--ivy-text-primary)]">{completionEvidence}</p>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
