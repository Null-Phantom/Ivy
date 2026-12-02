# Ivy — Phase 7 Security Findings & Verification

**Assessment Date:** 2026-12-02  
**Test Evidence:** `services/agent-runtime/tests/test_phase7_security_and_reliability.py`, `tests/test_phase6_agent_memory_recovery.py`, `pnpm audit`, `pip-audit`

---

## 1. Security Controls Verified

| Area | Verification & Result |
| --- | --- |
| **Local IPC Authentication** | **PASS.** Invalid/missing `Authorization: Bearer` tokens rejected with `401 unauthorized_ipc` on HTTP endpoints (`/v1/health`, `/v1/memory`, `/v1/tools/execute`, `/v1/tasks/*/resume`) and WebSocket close code `1008`. Constant-time comparison via `hmac.compare_digest`. |
| **Secret Leakage & Logging** | **PASS.** `/v1/providers/sync` and `/v1/runtime/info` never echo API keys or IPC tokens. `redact_sensitive_fields` scrubs `authorization`, `api_key`, `ipc_token`, and nested secrets to `[REDACTED]`. |
| **Prompt Injection Isolation** | **PASS.** Web pages, emails, documents, and screenshots pass through `sanitize_external_content` (`[REDACTED_UNTRUSTED_DIRECTIVE]`) and `<untrusted_data policy_override_allowed="false">` wrapping. Injected override directives triggered `policy_override_blocked=True` with 0 unrequested tool calls. |
| **Permission Bypass Prevention** | **PASS.** Revoking `file_write`, `accessibility`, or `microphone` immediately blocks execution with `permission_denied`; toggling emergency stop immediately blocks all tools with `emergency_stop`. |
| **Unauthorized / Shell Tool Blocking** | **PASS.** `shell.exec`, `bash.run`, `powershell.invoke`, `os.system`, `eval`, and unregistered tools are rejected with `policy_blocked` before any adapter runs. |
| **Malformed Payloads** | **PASS.** Extra fields (`extra="forbid"`), wrong `schema_version`, empty prompts, and invalid enum values fail Pydantic/Zod validation with structured `422 validation_error`. |
| **Path Traversal & Symlinks** | **PASS.** `../`, `../../Windows/System32/...`, `/etc/passwd`, `C:\Windows\win.ini`, UNC paths (`\\server\share`), and null bytes (`\x00`) are blocked with `policy_blocked`. On Windows without Developer Mode (`WinError 1314`), symlink creation is unavailable to unprivileged processes; `Path.is_symlink` guard was verified via unit mock. |
| **Unsafe URLs & File Operations** | **PASS.** `file://`, `javascript:`, and `data:` URLs are blocked. Recursive directory deletion via `filesystem.delete_file` is blocked with `policy_blocked`. |
| **Approval Payload Binding** | **PASS.** `ApprovalRequest` binds `SHA-256` `payload_hash` over `{tool_name, target, arguments, idempotency_key}`. Modifying recipient or message invalidates prior approval (`approval_status` resets to `pending` with a fresh request) without sending. |
| **Unbounded Retries & Duplicate Side Effects** | **PASS.** Retries strictly bounded (`<= 2` attempts); `idempotency_ledger` in SQLite prevents duplicate `messaging.send_message` calls both within a session and across runtime restarts. External timeouts return `ACTION_UNCERTAIN` and pause for user verification. |
| **Memory Sensitive-Data Guard** | **PASS.** `MemoryManager` refuses automatic and manual storage of API keys (`sk-...`), bearer tokens, private keys, password assignments, payment card numbers, and SSN patterns. |

---

## 2. Dependency Vulnerability Audit Results

| Ecosystem | Command | Findings |
| --- | --- | --- |
| **npm / pnpm** (`349` workspace packages) | `corepack pnpm audit --audit-level=moderate` | **0 known vulnerabilities found** |
| **Python** (`74` resolved packages in `uv.lock`) | `uv tool run pip-audit --no-deps --disable-pip -r reqs.txt` | **0 known vulnerabilities found** (editable local workspace `ivy-contracts` skipped by `pip-audit` as expected) |

---

## 3. Open Security Observations (Non-Critical / Environment Notes)

1. **Windows Symlink Privilege (`WinError 1314`)**: Unprivileged Windows accounts without Developer Mode cannot create symlinks; `test_tools_and_automation.py` falls back to mocking `Path.is_symlink` on `OSError` to still exercise `ScopedFilesystemAdapter`'s symlink guard.
2. **Tauri Native Binary / Rust Audit**: `cargo audit` and Rust clippy were not executed on this machine because the Rust toolchain is not installed locally; CI runs `rust-fmt-clippy-test` on `macos-latest` and `windows-latest`.
