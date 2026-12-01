# Ivy — System Architecture

## 1. Architectural Philosophy & Non-Negotiable Invariants

Ivy is designed as a **security-bounded, verifiable desktop system**, not a prompt wrapper with raw shell access. Every architectural boundary enforces these invariants:

1. **Process & Trust Separation**:
   - The **React UI** is an untrusted presentation layer for rendering state, 3D avatar motion, chat/task timelines, permission HUD indicators, and confirmation prompts. It never holds provider API keys, never spawns arbitrary processes, and never executes OS automation directly.
   - The **Rust/Tauri Host** owns the desktop lifecycle, OS Keychain integration, hardware/OS permission checks, global emergency stop, authenticated IPC bootstrapping, and native OS accessibility bindings.
   - The **Python Agent Runtime** runs locally on `127.0.0.1` (ephemeral port when managed by Tauri), authenticates every IPC request with a per-launch cryptographic bearer token, and runs planning, policy evaluation, memory access, and voice orchestration.
2. **No Arbitrary Shell Execution**: LLMs may only emit typed, schema-validated `ToolCall` intents. Deterministic policy checks gate execution before any adapter runs.
3. **Human-in-the-Loop Approvals & Idempotency**: Sensitive external side effects require an explicit `ApprovalRequest` -> `ApprovalDecision` from the user and carry idempotency keys so retries do not duplicate external effects.
4. **Verification Before Completion**: Task completion requires an explicit verification step confirming postconditions rather than assuming a tool call succeeded.
5. **Privacy by Default**: Microphone buffers and desktop screenshots are transient in memory unless explicitly enabled or approved for a single active action. No raw audio or screenshots are persisted or sent to telemetry by default.
6. **Cancellation & Emergency Stop**: Cancellation tokens and a global emergency stop signal propagate from the Rust host down through Python tasks, Playwright sessions, and audio streams.

---

## 2. Module Responsibilities & Boundaries

### `apps/desktop/src/` — React + TypeScript Frontend

- `app/`: Application bootstrap, error boundaries, providers, top-level routing/view composition.
- `components/`: Reusable UI building blocks wrapping `packages/ui`.
- `features/`: Vertical slices (`assistant`, `chat`, `voice`, `avatar`, `tasks`, `history`, `settings`).
- `services/`: Typed Tauri invoke wrappers and authenticated localhost runtime client validated with Zod (`@ivy/contracts`).
- `stores/`: Deterministic UI state (permission status HUD, active run state, approval queue, voice state).
- `layouts/`, `hooks/`, `lib/`, `styles/`, `types/`, `assets/`: Layout shells, hooks, styling tokens, and static frontend assets.

### `apps/desktop/src-tauri/` — Tauri 2 / Rust Host

- `main.rs` & `lib.rs`: Tauri app setup, single-instance guard, tray/window management, emergency stop shortcut registration.
- `runtime/`: Spawns and supervises the Python `agent-runtime` sidecar on `127.0.0.1`, manages ephemeral port discovery and readiness health checks.
- `security/`: Per-launch IPC token generation (CSPRNG), constant-time verification helpers, OS Keychain / Credential Manager secret access (never written to frontend bundles).
- `permissions/`: Runtime permission state registry (microphone, screen observation, browser automation, desktop UI control, file access) exposed visibly to the UI.
- `platform/macos/` & `platform/windows/`: Platform-specific TCC / Win32 / UIA capability adapters and permission status probes.
- `commands/`: Audited Tauri IPC commands callable from the React UI via strict capability definitions (`capabilities/`).

### `services/agent-runtime/ivy/` — Python 3.12+ AI Runtime

- `api/`: FastAPI HTTP/WebSocket routes bound to `127.0.0.1`, enforcing `Authorization: Bearer <ipc_token>` on non-public endpoints (and strict schema validation).
- `core/`: Settings (`pydantic-settings`), lifecycle management, typed error hierarchy, cancellation registry.
- `agent/` & `orchestration/`: LangGraph state graphs, planner-executor-verifier loops (Phase 4).
- `providers/`: LLM and multimodal model client abstractions (no hardcoded provider lock-in).
- `voice/`: Provider abstractions for OpenAI Realtime evaluation, configurable STT/TTS fallback, Hindi/Hinglish/English language routing, and local wake-word coordination.
- `tools/` & `policies/`: Typed tool registry and deterministic policy engine evaluating scope, risk tier, permissions, confirmation requirements, and idempotency keys.
- `memory/` & `persistence/`: SQLite local-first storage, schema migrations, and user-inspectable/deletable memory interfaces.
- `events/`: Versioned application event bus streaming `AppEvent` payloads to the desktop UI.
- `security/` & `observability/`: Bearer token verification middleware, secret redaction filters, structured logging (`structlog`), OpenTelemetry, and PII-scrubbed Sentry hooks.

### `packages/contracts/` — Shared Versioned Contracts

- `schemas/`: Canonical JSON Schema (Draft 2020-12) definitions for `Task`, `ToolCall`, `ToolResult`, `Permission`, `Approval`, `VoiceSession`, and `Error`.
- `events/`: Canonical JSON Schema definitions for versioned `AppEvent` envelopes and domain events.
- `scripts/`: Deterministic generator and parity verifier producing Pydantic v2 models (`generated/python/` + mirrored runtime package) and Zod schemas (`generated/ts/`).

### `automation/` — Controlled Execution Adapters

- `browser/`: Playwright-based browser workflow runner (isolated from LLM prompts).
- `windows/` & `macos/`: OS-native UI Automation / Accessibility adapters.
- `accessibility/`, `screenshots/`, `keyboard/`, `mouse/`, `verification/`: Scoped input, fallback visual inspection, and postcondition verifiers.

---

## 3. Team Parallelization Model (2-Person Team)

The `packages/contracts/` boundary enables independent development:

- **Developer A (Desktop, Rust, Avatar & OS Native)**: Owns `apps/desktop/`, `packages/ui/`, `packages/design-tokens/`, and native macOS/Windows Tauri adapters.
- **Developer B (AI Runtime, Voice, Policy & Automation)**: Owns `services/agent-runtime/`, `automation/`, and persistence/observability services.
- **Shared Contract Gate**: Any change to IPC payloads, tool schemas, approvals, or events starts in `packages/contracts/schemas/` and must pass `pnpm contracts:verify` before merging.

See [System Overview](docs/architecture/system-overview.md) and [Data Flow](docs/architecture/data-flow.md) for detailed sequence diagrams and contract specs.
