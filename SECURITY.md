# Security Policy & Architecture Safeguards

## 1. Security Principles

Ivy operates on the user's personal computer with optional access to audio, screen context, browser sessions, and desktop applications. Security and user sovereignty are first-class engineering requirements:

1. **No Arbitrary OS Command Execution by AI**: Models cannot invoke raw shell commands (`bash`, `sh`, `cmd`, `powershell`) or eval arbitrary code. Every action is expressed as a typed, schema-validated `ToolCall` and evaluated by a deterministic policy engine.
2. **Localhost Binding & Authenticated IPC**:
   - The local Python runtime binds exclusively to `127.0.0.1` (never `0.0.0.0`).
   - Every IPC request and event stream between the Tauri/Rust host and the Python runtime requires a per-session CSPRNG bearer token generated at startup (`IVY_IPC_TOKEN`) and compared in constant time.
3. **Secret Isolation**:
   - API keys and credentials are never stored in frontend source code, Vite bundles, or unencrypted repository files.
   - In desktop builds, secrets live in the OS Keychain (macOS Keychain / Windows Credential Manager) managed by Rust.
4. **Visible Permissions & Emergency Stop**:
   - Active capabilities (microphone, wake word, screen observation, browser automation, OS control) must always be reflected accurately in the UI.
   - An emergency stop control immediately halts ongoing tasks, cancels automation, and mutes audio pipelines.
5. **Privacy-First Telemetry & Storage**:
   - Raw microphone audio and screenshots are never persisted to disk or transmitted to error tracking by default.
   - Logs and Sentry events (when enabled) pass through PII/secret redaction filters.
6. **Confirmation & Anti-Duplication**:
   - Sensitive external actions (sending messages, emails, purchases, destructive file operations, credentialed submits) require explicit user approval.
   - Non-idempotent actions carry idempotency keys and must not be blindly retried on uncertain network/UI errors.

---

## 2. Supported Versions (Pre-Release)

Ivy is currently in **Phase 0 (Pre-release Foundation)**. Security patches are applied directly to `main`.

---

## 3. Reporting a Vulnerability

Do **not** open public GitHub issues for security vulnerabilities, exposed secrets, or privilege-escalation findings.

Instead:

1. Contact the repository maintainers privately via GitHub Private Vulnerability Reporting (Security Advisories) or the private team security channel.
2. Include reproduction steps, affected component (`desktop`, `src-tauri`, `agent-runtime`, `automation`, or `contracts`), impact assessment, and any suggested mitigation.
3. If a secret was accidentally committed, treat it as compromised: revoke/rotate the credential immediately and purge it from git history.
