import { CheckSquare, RefreshCw, ShieldCheck } from "lucide-react";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  EmptyState,
  StatusBadge,
} from "@ivy/ui";
import { TaskStepper } from "../../components/TaskStepper.js";
import { useAppStore } from "../../stores/useAppStore.js";
import { useAssistantStore } from "../../stores/useAssistantStore.js";

export function TasksScreen() {
  const { tasks, selectedTaskId, selectTask, resolveApproval, cancelTaskById, loadRuntimeTasks } =
    useAssistantStore();
  const { inTauri, runtime, tools, pushToast } = useAppStore();

  const selected = tasks.find((t) => t.task.task_id === selectedTaskId) ?? tasks[0] ?? null;

  const handleApprove = (taskId: string) => {
    void resolveApproval(taskId, true)
      .then(() => {
        pushToast({
          title: "Action Approved",
          description: "Verification step recorded.",
          tone: "success",
        });
      })
      .catch((err: unknown) => {
        pushToast({
          title: "Approval Failed",
          description: err instanceof Error ? err.message : "Could not submit approval.",
          tone: "error",
        });
      });
  };

  const handleDeny = (taskId: string) => {
    void resolveApproval(taskId, false)
      .then(() => {
        pushToast({
          title: "Action Denied",
          description: "Task cancelled safely without external side effects.",
          tone: "info",
        });
      })
      .catch((err: unknown) => {
        pushToast({
          title: "Deny Failed",
          description: err instanceof Error ? err.message : "Could not deny action.",
          tone: "error",
        });
      });
  };

  const handleCancel = (taskId: string) => {
    void cancelTaskById(taskId)
      .then(() => {
        pushToast({ title: "Task Cancelled", tone: "info" });
      })
      .catch((err: unknown) => {
        pushToast({
          title: "Cancel Failed",
          description: err instanceof Error ? err.message : "Could not cancel task.",
          tone: "error",
        });
      });
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-[var(--ivy-text-primary)]">Task Execution</h2>
          <p className="text-xs text-[var(--ivy-text-secondary)]">
            Step-by-step plans, explicit confirmations, error recovery, and verification evidence.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <StatusBadge tone={inTauri && runtime?.running ? "good" : "neutral"}>
            {inTauri && runtime?.running ? "Live Runtime" : "UI Preview Fixtures"}
          </StatusBadge>
          {inTauri && runtime?.running ? (
            <Button size="sm" variant="secondary" onClick={() => void loadRuntimeTasks()}>
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              Refresh
            </Button>
          ) : null}
        </div>
      </div>

      {tasks.length === 0 || !selected ? (
        <EmptyState
          icon={<CheckSquare className="h-5 w-5" aria-hidden="true" />}
          title="No tasks in progress"
          description="Send a prompt from the Assistant screen to create and track a task on the local Python runtime."
        />
      ) : (
        <div className="grid gap-5 lg:grid-cols-[280px_1fr]">
          <div className="space-y-2" role="listbox" aria-label="Task list">
            {tasks.map((item) => {
              const active = item.task.task_id === selected.task.task_id;
              return (
                <button
                  key={item.task.task_id}
                  type="button"
                  role="option"
                  aria-selected={active}
                  onClick={() => selectTask(item.task.task_id)}
                  className={`w-full cursor-pointer rounded-2xl border p-3.5 text-left transition-colors ${
                    active
                      ? "border-[var(--ivy-accent-border)] bg-[var(--ivy-accent-soft)]"
                      : "border-[var(--ivy-border)] bg-[var(--ivy-surface)] hover:border-[var(--ivy-border-strong)]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <StatusBadge
                      tone={
                        item.task.status === "completed"
                          ? "good"
                          : item.task.status === "failed"
                            ? "danger"
                            : item.task.status === "awaiting_approval"
                              ? "warn"
                              : "active"
                      }
                    >
                      {item.task.status.replace("_", " ")}
                    </StatusBadge>
                    <span className="text-[11px] text-[var(--ivy-text-muted)]">
                      {item.task.steps.filter((s) => s.status === "completed").length}/
                      {item.task.steps.length}
                    </span>
                  </div>
                  <p className="mt-2 line-clamp-2 text-xs font-medium text-[var(--ivy-text-primary)]">
                    {item.task.prompt}
                  </p>
                </button>
              );
            })}
          </div>

          <TaskStepper
            item={selected}
            onApprove={handleApprove}
            onDeny={handleDeny}
            onCancel={handleCancel}
          />
        </div>
      )}

      {inTauri && tools.length > 0 ? (
        <Card>
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2 text-sm">
                <ShieldCheck className="h-4 w-4 text-[var(--ivy-accent)]" aria-hidden="true" />
                Registered Automation Tools ({tools.length})
              </CardTitle>
              <CardDescription>
                Platform-neutral desktop, Playwright browser, and jailed workspace interfaces. No
                arbitrary shell execution is exposed.
              </CardDescription>
            </div>
            <StatusBadge tone="good">Policy-Gated</StatusBadge>
          </CardHeader>
          <CardContent>
            <div className="grid gap-2 md:grid-cols-2 lg:grid-cols-3">
              {tools.map((tool) => (
                <div
                  key={tool.tool_name}
                  className="rounded-xl border border-[var(--ivy-border)] bg-[var(--ivy-surface-elevated)] p-3"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-mono text-xs font-medium text-[var(--ivy-text-primary)]">
                      {tool.tool_name}
                    </span>
                    <StatusBadge
                      tone={
                        tool.requires_approval
                          ? "warn"
                          : tool.risk_level === "read_only"
                            ? "good"
                            : "neutral"
                      }
                    >
                      {tool.risk_level}
                    </StatusBadge>
                  </div>
                  <p className="mt-1 line-clamp-2 text-[11px] text-[var(--ivy-text-secondary)]">
                    {tool.verification_strategy}
                  </p>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
