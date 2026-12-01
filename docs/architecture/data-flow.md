# Ivy — Data & Control Flows

This document outlines the normative control, event, approval, and cancellation flows enforced across Ivy's layers.

---

## 1. Localhost Runtime Bootstrap & Authentication Flow

1. User launches Ivy desktop app (`apps/desktop`).
2. Rust host (`src-tauri/runtime`) generates a high-entropy 256-bit `IVY_IPC_TOKEN` in memory (never written to disk or frontend static assets).
3. Rust resolves an available localhost port (`127.0.0.1:0` or runtime-reported ephemeral port) and spawns `agent-runtime` passing `IVY_IPC_TOKEN` via environment/inherited pipe.
4. Python runtime binds exclusively to `127.0.0.1`, verifies `Authorization: Bearer <token>` in constant time (`hmac.compare_digest`), and serves `GET /health` with runtime capability status.
5. Frontend obtains runtime session handle only through audited Tauri commands (`commands/`).

---

## 2. Task Execution, Approval & Verification Flow

```text
User Input (Voice/Text)
  |
  v
[React UI] --(Tauri IPC)--> [Rust Host] --(Bearer HTTP/WS)--> [Python Runtime]
                                                                    |
                                           +------------------------+
                                           | 1. Create Task (queued -> planning)
                                           | 2. Emit AppEvent(task.updated)
                                           | 3. Emit typed ToolCall
                                           v
                                    [Policy Engine]
                                     /            \
                      Low-risk &    /              \ Sensitive external effect
                      Permitted    /                \ or missing permission
                                  v                  v
                       [Execute Adapter]    [Emit ApprovalRequest]
                                  |                  |
                                  |         [UI Approval Modal]
                                  |                  | (Approve / Deny / Timeout)
                                  |                  v
                                  |         [ApprovalDecision]
                                  +---------+--------+
                                            | (if approved)
                                            v
                                  [Postcondition Verifier]
                                            |
                                  +---------+---------+
                                  |                   |
                            Verified OK         Verification Failed
                                  |                   |
                                  v                   v
                      ToolResult(succeeded)   ToolResult(failed / escalate)
```

### Anti-Duplication Rule

Every `ToolCall` that can cause external side effects carries an `idempotency_key`. If an execution outcome is uncertain (e.g., network timeout after submission), the runtime marks the call `uncertain` and surfaces recovery/confirmation rather than blindly retrying.

---

## 3. Cancellation & Emergency Stop Flow

1. User presses the Emergency Stop hotkey or clicks the always-visible Stop control in the HUD.
2. Rust immediately emits a cancellation command to all active Python runs, halts active local audio input/output streams, and records an audit event.
3. Python transitions active `Task` and `VoiceSession` objects to `cancelling` -> `cancelled` and aborts child `AsyncIO` tasks / Playwright contexts.
4. UI receives `AppEvent` confirmation and displays the stopped state visibly.

---

## 4. Privacy & Ephemeral Media Flow

- **Default rule**: Raw microphone buffers and screen-capture frames live strictly in memory for the active operation and are discarded immediately afterward (`IVY_STORE_AUDIO_DEBUG=false`, `IVY_STORE_SCREENSHOTS=false`).
- **Visibility rule**: Whenever microphone listening, wake-word detection, or desktop screen observation is active, Rust/Python state updates force an explicit indicator in the React Permission HUD.
