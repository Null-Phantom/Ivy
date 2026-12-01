# Ivy — System Overview

This document details the runtime components, process boundaries, and dependency rules for Ivy.

---

## 1. Process Topology

Ivy runs as a coordinated pair of local processes (plus isolated browser worker contexts when needed):

```text
+-------------------------------------------------------------------------+
| Desktop Application (Tauri 2)                                           |
|                                                                         |
|  +---------------------------------+  Tauri IPC   +------------------+  |
|  | WebView (React 19 + TS + R3F)   |<------------>| Rust Core Host   |  |
|  | - 3D Avatar Renderer            |  (Capability | - Tray / Window  |  |
|  | - Chat, Tasks & History UI      |   scoped)    | - Emergency Stop |  |
|  | - Permission Status HUD         |              | - Keychain API   |  |
|  | - Approval Prompts              |              | - OS Permissions |  |
|  +---------------------------------+              | - Native Adapters|  |
|                                                   +--------+---------+  |
+------------------------------------------------------------|------------+
                                                             |
                   127.0.0.1:<ephemeral_port>                | Spawns, monitors,
                   Bearer <CSPRNG_IPC_TOKEN>                 | injects token
                                                             v
+-------------------------------------------------------------------------+
| Python Agent Runtime (Python 3.12+ / FastAPI / AsyncIO)                 |
|                                                                         |
|  - API & WebSocket Event Stream      - Voice Provider Abstraction       |
|  - Task & Orchestration (LangGraph)  - Policy & Approval Gate           |
|  - Typed Tool Registry               - SQLite Persistence & Memory      |
|  - Observability (structlog / OTel)  - Browser / Verification Workers   |
+-------------------------------------------------------------------------+
```

---

## 2. Boundary Rules

| Source                            | Allowed Dependencies                                                         | Prohibited                                                              |
| --------------------------------- | ---------------------------------------------------------------------------- | ----------------------------------------------------------------------- |
| `apps/desktop/src` (React UI)     | `@ivy/contracts`, `@ivy/ui`, `@ivy/design-tokens`, Tauri capability commands | Provider API keys, direct OS/filesystem/shell access, `VITE_*` secrets  |
| `apps/desktop/src-tauri` (Rust)   | OS Keychain, OS TCC/UIA APIs, Python sidecar supervisor, local IPC           | Embedding LLM prompts or business reasoning logic                       |
| `services/agent-runtime` (Python) | `packages/contracts` models, SQLite/optional Postgres, typed adapters        | Exposing `0.0.0.0`, executing raw LLM shell commands, silent exceptions |
| `automation/*`                    | Typed action parameters, postcondition verifiers, cancellation tokens        | Autonomous unapproved sensitive external writes                         |
| `packages/contracts`              | JSON Schema, Pydantic v2, Zod                                                | Runtime side effects or platform-specific code                          |

---

## 3. Core Subsystems

1. **Contracts Layer (`packages/contracts`)**:
   - Owns canonical JSON Schemas (`schemas/` and `events/`).
   - Generates synchronized Pydantic v2 (`services/agent-runtime`) and Zod (`packages/contracts/generated/ts`) validators.
2. **Policy & Approval Engine (`services/agent-runtime/ivy/policies`)**:
   - Evaluates every `ToolCall` against current permission toggles, risk classification, path/domain allowlists, and idempotency requirements before execution.
3. **Desktop Permission & Emergency Stop Subsystem (`apps/desktop/src-tauri`)**:
   - Tracks OS-level permissions (Microphone, Accessibility, Screen Capture) and user-level runtime toggles.
   - Provides a single-action Emergency Stop that cancels active Python tasks and mutes audio paths.
4. **Persistence & Memory (`services/agent-runtime/ivy/persistence`, `memory`)**:
   - Local-first SQLite database (with migrations) storing task metadata, approval audit logs, and explicit user-managed memory entries.
   - Optional PostgreSQL/Redis integration is deferred until local core stability is proven.
5. **3D Avatar & Voice Presentation (`apps/desktop/src/features/avatar`, `voice`)**:
   - Presents reactive avatar state (`idle`, `listening`, `thinking`, `speaking`, `observing`, `error`) synchronized with real runtime events.
