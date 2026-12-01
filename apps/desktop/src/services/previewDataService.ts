import type { ConversationThread, TaskWorkspaceItem } from "../types/ui.js";

/**
 * Clearly isolated UI preview fixtures for inspecting Phase 1 visual screens
 * before Phase 2-4 voice, LangGraph, and automation backends are wired.
 */
export function createPreviewConversations(referenceNow = new Date()): ConversationThread[] {
  const iso = (minutesAgo: number) =>
    new Date(referenceNow.getTime() - minutesAgo * 60_000).toISOString();

  return [
    {
      id: "conv_today_morning",
      title: "Morning workspace briefing",
      preview: "Aaj ki meetings aur pending pull requests summarize kar diye hain.",
      locale: "hi-Latn",
      updatedAt: iso(28),
      messages: [
        {
          id: "msg_1",
          role: "user",
          content: "Ivy, aaj ka schedule aur pending PRs short mein batao.",
          timestamp: iso(30),
          locale: "hi-Latn",
          isPreview: true,
        },
        {
          id: "msg_2",
          role: "assistant",
          content:
            "Sample Preview: Aapke paas 11:30 AM par design sync hai aur 2 open PR reviews pending hain. Note: Live calendar aur GitHub tools Phase 4 mein connect honge.",
          timestamp: iso(28),
          locale: "hi-Latn",
          linkedTaskId: "task_preview_active",
          isPreview: true,
        },
      ],
    },
    {
      id: "conv_yesterday_notes",
      title: "Release checklist review",
      preview: "Drafted the pre-release signing and notarization verification list.",
      locale: "en-IN",
      updatedAt: iso(60 * 26),
      messages: [
        {
          id: "msg_3",
          role: "user",
          content: "Check our macOS notarization and Windows signing notes.",
          timestamp: iso(60 * 26 + 4),
          locale: "en-IN",
          isPreview: true,
        },
        {
          id: "msg_4",
          role: "assistant",
          content:
            "Sample Preview: The release overview covers Developer ID signing + notarytool on macOS and Authenticode signing on Windows 10/11.",
          timestamp: iso(60 * 26),
          locale: "en-IN",
          isPreview: true,
        },
      ],
    },
    {
      id: "conv_older_hindi",
      title: "Hindi voice tone setup",
      preview: "Default voice ko calm aur natural Hindi-English cadence par set kiya.",
      locale: "hi-IN",
      updatedAt: iso(60 * 24 * 6),
      messages: [
        {
          id: "msg_5",
          role: "user",
          content: "Kya aap Hindi aur English dono mein baat kar sakti ho?",
          timestamp: iso(60 * 24 * 6 + 3),
          locale: "hi-IN",
          isPreview: true,
        },
        {
          id: "msg_6",
          role: "assistant",
          content:
            "Sample Preview: Ji haan — Hindi, Hinglish, aur English teeno supported languages hain. Real-time audio Phase 2 mein enable hoga.",
          timestamp: iso(60 * 24 * 6),
          locale: "hi-IN",
          isPreview: true,
        },
      ],
    },
  ];
}

export function createPreviewTasks(referenceNow = new Date()): TaskWorkspaceItem[] {
  const iso = (secondsAgo: number) =>
    new Date(referenceNow.getTime() - secondsAgo * 1000).toISOString();

  return [
    {
      task: {
        schema_version: "1.0.0",
        task_id: "task_preview_active",
        status: "awaiting_approval",
        priority: "normal",
        locale: "en-IN",
        prompt: "Review open design PR and post an approval comment after confirmation",
        steps: [
          {
            step_id: "step_1",
            title: "Check browser automation permission state",
            status: "completed",
            tool_call_id: "call_perm_1",
            verification: "verified",
          },
          {
            step_id: "step_2",
            title: "Read pull request diff summary in browser",
            status: "completed",
            tool_call_id: "call_read_2",
            verification: "verified",
          },
          {
            step_id: "step_3",
            title: "Post review comment externally (awaiting approval)",
            status: "awaiting_approval",
            tool_call_id: "call_post_3",
            verification: "unverified",
          },
          {
            step_id: "step_4",
            title: "Verify posted comment appears on PR thread",
            status: "queued",
            tool_call_id: null,
            verification: "not_applicable",
          },
        ],
        result_summary: null,
        error: null,
        created_at: iso(45),
        updated_at: iso(8),
      },
      pendingApproval: {
        schema_version: "1.0.0",
        approval_id: "appr_preview_3",
        task_id: "task_preview_active",
        call_id: "call_post_3",
        tool_name: "browser.submit_comment",
        risk_level: "external_sensitive",
        action_summary:
          "Publish review comment on PR #42 ('LGTM on design tokens and contrast checks').",
        affected_targets: ["https://github.com/example/ivy/pull/42"],
        idempotency_key: "idem_pr42_comment_preview",
        requested_at: iso(8),
        expires_at: new Date(referenceNow.getTime() + 180_000).toISOString(),
      },
      recoverySuggestion: null,
      completionEvidence: null,
      isPreview: true,
    },
    {
      task: {
        schema_version: "1.0.0",
        task_id: "task_preview_verified",
        status: "completed",
        priority: "low",
        locale: "en-IN",
        prompt: "Verify local runtime health and contract schemas",
        steps: [
          {
            step_id: "step_v1",
            title: "Validate JSON Schema and Zod contract parity",
            status: "completed",
            tool_call_id: "call_v1",
            verification: "verified",
          },
          {
            step_id: "step_v2",
            title: "Confirm localhost runtime bind address",
            status: "completed",
            tool_call_id: "call_v2",
            verification: "verified",
          },
        ],
        result_summary: "Verified 44 contract symbols and loopback binding (Preview fixture).",
        error: null,
        created_at: iso(1800),
        updated_at: iso(1760),
      },
      pendingApproval: null,
      recoverySuggestion: null,
      completionEvidence:
        "Postcondition check confirmed schema_version 1.0.0 parity and 127.0.0.1 binding.",
      isPreview: true,
    },
    {
      task: {
        schema_version: "1.0.0",
        task_id: "task_preview_error",
        status: "failed",
        priority: "normal",
        locale: "en-IN",
        prompt: "Observe active IDE window for layout check",
        steps: [
          {
            step_id: "step_e1",
            title: "Check Screen Observation permission",
            status: "completed",
            tool_call_id: "call_e1",
            verification: "verified",
          },
          {
            step_id: "step_e2",
            title: "Capture active window context",
            status: "failed",
            tool_call_id: "call_e2",
            verification: "verification_failed",
          },
        ],
        result_summary: null,
        error: {
          schema_version: "1.0.0",
          code: "permission_denied",
          severity: "warning",
          message: "Screen observation permission is not granted by the operating system.",
          retryable: true,
          correlation_id: "corr_preview_err",
          details: { scope: "screen_observation" },
          timestamp: iso(3600),
        },
        created_at: iso(3620),
        updated_at: iso(3600),
      },
      pendingApproval: null,
      recoverySuggestion:
        "Grant Screen Observation access in Permissions Center, then retry the observation step.",
      completionEvidence: null,
      isPreview: true,
    },
  ];
}
