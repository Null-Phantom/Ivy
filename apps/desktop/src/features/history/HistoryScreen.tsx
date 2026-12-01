import { History, MessageSquarePlus, Search, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import {
  Button,
  Card,
  CardContent,
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  EmptyState,
  IconButton,
  Input,
  StatusBadge,
} from "@ivy/ui";
import { useAppStore } from "../../stores/useAppStore.js";
import { useAssistantStore } from "../../stores/useAssistantStore.js";
import { useSettingsStore } from "../../stores/useSettingsStore.js";
import type { ConversationThread } from "../../types/ui.js";

function getDateGroupLabel(isoDate: string): "Today" | "Yesterday" | "Earlier" {
  const date = new Date(isoDate);
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startOfItem = new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const diffDays = Math.round((startOfToday - startOfItem) / 86_400_000);
  if (diffDays <= 0) return "Today";
  if (diffDays === 1) return "Yesterday";
  return "Earlier";
}

export function HistoryScreen() {
  const [query, setQuery] = useState("");
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);
  const [confirmClearOpen, setConfirmClearOpen] = useState(false);

  const { setRoute, pushToast } = useAppStore();
  const locale = useSettingsStore((s) => s.settings.locale);
  const {
    conversations,
    activeConversationId,
    selectConversation,
    deleteConversation,
    clearHistory,
    startNewConversation,
  } = useAssistantStore();

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return conversations;
    return conversations.filter(
      (c) =>
        c.title.toLowerCase().includes(q) ||
        c.preview.toLowerCase().includes(q) ||
        c.messages.some((m) => m.content.toLowerCase().includes(q)),
    );
  }, [conversations, query]);

  const grouped = useMemo(() => {
    const buckets: Record<"Today" | "Yesterday" | "Earlier", ConversationThread[]> = {
      Today: [],
      Yesterday: [],
      Earlier: [],
    };
    for (const item of filtered) {
      buckets[getDateGroupLabel(item.updatedAt)].push(item);
    }
    return buckets;
  }, [filtered]);

  const pendingThread = conversations.find((c) => c.id === pendingDeleteId) ?? null;

  const handleOpen = (id: string) => {
    selectConversation(id);
    setRoute("assistant");
  };

  const handleConfirmDelete = () => {
    if (!pendingDeleteId) return;
    deleteConversation(pendingDeleteId);
    setPendingDeleteId(null);
    pushToast({ title: "Conversation deleted", tone: "info" });
  };

  const handleConfirmClearAll = () => {
    clearHistory();
    setConfirmClearOpen(false);
    pushToast({ title: "Conversation history cleared", tone: "info" });
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-[var(--ivy-text-primary)]">
            Conversation History
          </h2>
          <p className="text-xs text-[var(--ivy-text-secondary)]">
            Search, resume, or remove conversations stored in the current UI session.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="secondary"
            onClick={() => {
              startNewConversation(locale);
              setRoute("assistant");
            }}
          >
            <MessageSquarePlus className="h-3.5 w-3.5" aria-hidden="true" />
            New Conversation
          </Button>
          <Button
            size="sm"
            variant="danger"
            disabled={conversations.length === 0}
            onClick={() => setConfirmClearOpen(true)}
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            Clear History
          </Button>
        </div>
      </div>

      <div className="relative">
        <Search
          className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--ivy-text-muted)]"
          aria-hidden="true"
        />
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search conversations or messages..."
          aria-label="Search conversation history"
          className="pl-9"
        />
      </div>

      {conversations.length === 0 ? (
        <EmptyState
          icon={<History className="h-5 w-5" aria-hidden="true" />}
          title="No conversation history"
          description="Your conversations with Ivy will appear here. Start a new chat anytime."
          actionLabel="Start New Conversation"
          onAction={() => {
            startNewConversation(locale);
            setRoute("assistant");
          }}
        />
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={<Search className="h-5 w-5" aria-hidden="true" />}
          title="No matching conversations"
          description={`Nothing matched "${query}". Try a different search phrase.`}
          actionLabel="Clear Search"
          onAction={() => setQuery("")}
        />
      ) : (
        <div className="space-y-6">
          {(["Today", "Yesterday", "Earlier"] as const).map((group) => {
            const list = grouped[group];
            if (list.length === 0) return null;
            return (
              <section key={group} aria-label={`${group} conversations`} className="space-y-2.5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--ivy-text-muted)]">
                  {group}
                </h3>
                <div className="space-y-2.5">
                  {list.map((thread) => {
                    const isCurrent = thread.id === activeConversationId;
                    return (
                      <Card
                        key={thread.id}
                        className={isCurrent ? "border-[var(--ivy-accent-border)]" : undefined}
                      >
                        <CardContent className="flex items-center justify-between gap-4 p-4">
                          <button
                            type="button"
                            onClick={() => handleOpen(thread.id)}
                            className="min-w-0 flex-1 cursor-pointer text-left"
                          >
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="truncate text-sm font-semibold text-[var(--ivy-text-primary)]">
                                {thread.title}
                              </span>
                              <StatusBadge tone="neutral">{thread.locale}</StatusBadge>
                              {isCurrent ? <StatusBadge tone="active">Active</StatusBadge> : null}
                            </div>
                            <p className="mt-1 truncate text-xs text-[var(--ivy-text-secondary)]">
                              {thread.preview}
                            </p>
                            <p className="mt-1.5 text-[11px] text-[var(--ivy-text-muted)]">
                              {new Date(thread.updatedAt).toLocaleString([], {
                                month: "short",
                                day: "numeric",
                                hour: "2-digit",
                                minute: "2-digit",
                              })}{" "}
                              · {thread.messages.length} messages
                            </p>
                          </button>

                          <div className="flex items-center gap-1.5">
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => handleOpen(thread.id)}
                            >
                              Open
                            </Button>
                            <IconButton
                              label={`Delete ${thread.title}`}
                              tooltip="Delete conversation"
                              variant="ghost"
                              icon={<Trash2 className="h-4 w-4 text-[var(--ivy-danger)]" />}
                              onClick={() => setPendingDeleteId(thread.id)}
                            />
                          </div>
                        </CardContent>
                      </Card>
                    );
                  })}
                </div>
              </section>
            );
          })}
        </div>
      )}

      {/* Delete Single Conversation Confirmation */}
      <Dialog
        open={pendingDeleteId !== null}
        onOpenChange={(open) => {
          if (!open) setPendingDeleteId(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete conversation?</DialogTitle>
            <DialogDescription>
              This removes{" "}
              <span className="font-medium text-[var(--ivy-text-primary)]">
                {pendingThread?.title ?? "this conversation"}
              </span>{" "}
              from your local history. This action cannot be undone.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose asChild>
              <Button variant="outline">Cancel</Button>
            </DialogClose>
            <Button variant="danger" onClick={handleConfirmDelete}>
              Delete Conversation
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Clear All History Confirmation */}
      <Dialog open={confirmClearOpen} onOpenChange={setConfirmClearOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Clear all conversation history?</DialogTitle>
            <DialogDescription>
              All {conversations.length} conversations in your session history will be permanently
              removed.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose asChild>
              <Button variant="outline">Cancel</Button>
            </DialogClose>
            <Button variant="danger" onClick={handleConfirmClearAll}>
              Clear All History
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
