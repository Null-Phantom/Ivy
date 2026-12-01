import { create } from "zustand";
import type { AppEventEnvelope, ApprovalRequest, LocaleCode, Task } from "@ivy/contracts";
import { createPreviewConversations, createPreviewTasks } from "../services/previewDataService.js";
import {
  cancelRuntimeTask,
  createRuntimeTask,
  isTauriHostAvailable,
  listRuntimeTasks,
  submitRuntimeApproval,
} from "../services/tauriBridge.js";
import type {
  AssistantActivityState,
  ChatMessage,
  ConversationThread,
  TaskWorkspaceItem,
} from "../types/ui.js";

function taskToWorkspaceItem(
  task: Task,
  pendingApproval: ApprovalRequest | null = null,
): TaskWorkspaceItem {
  return {
    task,
    pendingApproval,
    recoverySuggestion: task.error
      ? "Review the reported error and adjust permissions or runtime settings before retrying."
      : null,
    completionEvidence:
      task.status === "completed" ? (task.result_summary ?? "Completed on local runtime.") : null,
    isPreview: false,
  };
}

interface AssistantStoreState {
  activityState: AssistantActivityState;
  liveTranscript: string;
  thinkingStage: string;
  volume: number;
  muted: boolean;

  conversations: ConversationThread[];
  activeConversationId: string | null;
  tasks: TaskWorkspaceItem[];
  selectedTaskId: string;

  setActivityState: (next: AssistantActivityState) => void;
  setLiveTranscript: (text: string) => void;
  setVolume: (vol: number) => void;
  toggleMute: () => void;
  startNewConversation: (locale: LocaleCode) => void;
  selectConversation: (id: string) => void;
  deleteConversation: (id: string) => void;
  clearHistory: () => void;

  loadRuntimeTasks: () => Promise<void>;
  applyRuntimeEvent: (envelope: AppEventEnvelope) => void;
  submitPrompt: (prompt: string, locale: LocaleCode, runtimeConnected: boolean) => Promise<void>;
  cancelTaskById: (taskId: string) => Promise<void>;
  selectTask: (taskId: string) => void;
  resolveApproval: (taskId: string, approved: boolean) => Promise<void>;
}

const initialConversations = createPreviewConversations();
const initialTasks = createPreviewTasks();

export const useAssistantStore = create<AssistantStoreState>((set, get) => ({
  activityState: "idle",
  liveTranscript: "",
  thinkingStage: "Analyzing request & checking permissions",
  volume: 82,
  muted: false,

  conversations: initialConversations,
  activeConversationId: initialConversations[0]?.id ?? null,
  tasks: initialTasks,
  selectedTaskId: initialTasks[0]?.task.task_id ?? "",

  setActivityState: (next) =>
    set({
      activityState: next,
      liveTranscript:
        next === "listening"
          ? "Preview transcript: Ivy, open my morning workspace checklist..."
          : "",
    }),

  setLiveTranscript: (text) => set({ liveTranscript: text }),
  setVolume: (volume) => set({ volume: Math.max(0, Math.min(100, volume)), muted: volume === 0 }),
  toggleMute: () => set((s) => ({ muted: !s.muted })),

  startNewConversation: (locale) => {
    const id = `conv_${Date.now()}`;
    const thread: ConversationThread = {
      id,
      title: "New conversation",
      preview: "No messages yet",
      locale,
      updatedAt: new Date().toISOString(),
      messages: [],
    };
    set((s) => ({
      conversations: [thread, ...s.conversations],
      activeConversationId: id,
    }));
  },

  selectConversation: (id) => set({ activeConversationId: id }),

  deleteConversation: (id) =>
    set((s) => {
      const remaining = s.conversations.filter((c) => c.id !== id);
      const nextActive =
        s.activeConversationId === id ? (remaining[0]?.id ?? null) : s.activeConversationId;
      return { conversations: remaining, activeConversationId: nextActive };
    }),

  clearHistory: () => set({ conversations: [], activeConversationId: null }),

  loadRuntimeTasks: async () => {
    if (!isTauriHostAvailable()) return;
    const remoteTasks = await listRuntimeTasks().catch(() => null);
    if (!remoteTasks) return;
    if (remoteTasks.length > 0) {
      const wrapped = remoteTasks.map((t) => taskToWorkspaceItem(t));
      set({
        tasks: wrapped,
        selectedTaskId: wrapped[0]?.task.task_id ?? "",
      });
    } else {
      set({ tasks: [], selectedTaskId: "" });
    }
  },

  applyRuntimeEvent: (envelope) => {
    const payload = envelope.payload;
    if (payload.event_type === "task.updated") {
      const updatedTask = payload.task;
      set((s) => {
        const exists = s.tasks.some((item) => item.task.task_id === updatedTask.task_id);
        const nextTasks = exists
          ? s.tasks.map((item) =>
              item.task.task_id === updatedTask.task_id
                ? taskToWorkspaceItem(
                    updatedTask,
                    updatedTask.status === "awaiting_approval" ? item.pendingApproval : null,
                  )
                : item,
            )
          : [taskToWorkspaceItem(updatedTask), ...s.tasks];
        return {
          tasks: nextTasks,
          selectedTaskId: s.selectedTaskId || updatedTask.task_id,
        };
      });
    } else if (payload.event_type === "approval.requested") {
      const req = payload.approval;
      set((s) => ({
        tasks: s.tasks.map((item) =>
          item.task.task_id === req.task_id ? { ...item, pendingApproval: req } : item,
        ),
      }));
    } else if (payload.event_type === "approval.decided") {
      const decision = payload.decision;
      set((s) => ({
        tasks: s.tasks.map((item) =>
          item.pendingApproval?.approval_id === decision.approval_id
            ? { ...item, pendingApproval: null }
            : item,
        ),
      }));
    }
  },

  submitPrompt: async (prompt, locale, runtimeConnected) => {
    const trimmed = prompt.trim();
    if (!trimmed) return;
    const now = new Date().toISOString();
    const state = get();
    let targetId = state.activeConversationId;
    let threads = [...state.conversations];

    if (!targetId || !threads.some((t) => t.id === targetId)) {
      targetId = `conv_${Date.now()}`;
      threads = [
        {
          id: targetId,
          title: trimmed.slice(0, 48),
          preview: trimmed,
          locale,
          updatedAt: now,
          messages: [],
        },
        ...threads,
      ];
    }

    const userMsg: ChatMessage = {
      id: `msg_u_${Date.now()}`,
      role: "user",
      content: trimmed,
      timestamp: now,
      locale,
      isPreview: !runtimeConnected,
    };

    if (runtimeConnected && isTauriHostAvailable()) {
      const createdTask = await createRuntimeTask({ prompt: trimmed, locale });
      const replyText = createdTask
        ? `Runtime accepted task ${createdTask.task_id} (${createdTask.status}). Inspect live progress in Tasks.`
        : "Runtime task creation returned empty result.";

      const runtimeReply: ChatMessage = {
        id: `msg_a_${Date.now() + 1}`,
        role: "assistant",
        content: replyText,
        timestamp: new Date().toISOString(),
        locale,
        linkedTaskId: createdTask?.task_id,
        isPreview: false,
      };

      threads = threads.map((t) => {
        if (t.id !== targetId) return t;
        const isFresh = t.messages.length === 0;
        return {
          ...t,
          title: isFresh ? trimmed.slice(0, 48) : t.title,
          preview: replyText,
          updatedAt: now,
          messages: [...t.messages, userMsg, runtimeReply],
        };
      });

      set((s) => ({
        conversations: threads,
        activeConversationId: targetId,
        tasks: createdTask
          ? [taskToWorkspaceItem(createdTask), ...s.tasks.filter((i) => !i.isPreview)]
          : s.tasks,
        selectedTaskId: createdTask?.task_id ?? s.selectedTaskId,
      }));
      return;
    }

    const previewReply: ChatMessage = {
      id: `msg_a_${Date.now() + 1}`,
      role: "assistant",
      content:
        "UI Preview: Message queued locally. Live LLM reasoning, LangGraph planning, and voice synthesis connect in upcoming phases.",
      timestamp: now,
      locale,
      isPreview: true,
    };

    threads = threads.map((t) => {
      if (t.id !== targetId) return t;
      const isFresh = t.messages.length === 0;
      return {
        ...t,
        title: isFresh ? trimmed.slice(0, 48) : t.title,
        preview: previewReply.content,
        updatedAt: now,
        messages: [...t.messages, userMsg, previewReply],
      };
    });

    set({ conversations: threads, activeConversationId: targetId });
  },

  cancelTaskById: async (taskId) => {
    const target = get().tasks.find((item) => item.task.task_id === taskId);
    if (!target) return;
    if (!target.isPreview && isTauriHostAvailable()) {
      const updated = await cancelRuntimeTask(taskId, "Cancelled by user in desktop UI");
      if (updated) {
        set((s) => ({
          tasks: s.tasks.map((i) => (i.task.task_id === taskId ? taskToWorkspaceItem(updated) : i)),
        }));
      }
      return;
    }
    set((s) => ({
      tasks: s.tasks.map((i) =>
        i.task.task_id === taskId
          ? {
              ...i,
              pendingApproval: null,
              task: { ...i.task, status: "cancelled", updated_at: new Date().toISOString() },
            }
          : i,
      ),
    }));
  },

  selectTask: (selectedTaskId) => set({ selectedTaskId }),

  resolveApproval: async (taskId, approved) => {
    const target = get().tasks.find((item) => item.task.task_id === taskId);
    if (!target) return;

    if (!target.isPreview && target.pendingApproval && isTauriHostAvailable()) {
      const updated = await submitRuntimeApproval({
        taskId,
        approvalId: target.pendingApproval.approval_id,
        outcome: approved ? "approved" : "denied",
        reason: approved ? "Approved in Ivy Desktop" : "Denied in Ivy Desktop",
      });
      if (updated) {
        set((s) => ({
          tasks: s.tasks.map((item) =>
            item.task.task_id === taskId ? taskToWorkspaceItem(updated) : item,
          ),
        }));
      }
      return;
    }

    set((s) => ({
      tasks: s.tasks.map((item) => {
        if (item.task.task_id !== taskId) return item;
        const now = new Date().toISOString();
        return {
          ...item,
          pendingApproval: null,
          task: {
            ...item.task,
            status: approved ? "completed" : "cancelled",
            updated_at: now,
            result_summary: approved
              ? "Preview approval granted; postcondition check verified."
              : "Action denied by user; external request was not sent.",
            steps: item.task.steps.map((step) => {
              if (step.status === "awaiting_approval" || step.status === "queued") {
                return {
                  ...step,
                  status: approved ? "completed" : "cancelled",
                  verification: approved ? "verified" : "not_applicable",
                };
              }
              return step;
            }),
          },
          completionEvidence: approved
            ? "Preview Verification: External action confirmed and recorded without duplicate retries."
            : "Cancelled before external side effect.",
        };
      }),
    }));
  },
}));
