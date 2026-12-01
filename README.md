# Ivy

Ivy is a cross-platform personal AI desktop voice assistant targeting **Windows 10/11** and **macOS**, built as a real installable desktop application with strict separation between UI, AI reasoning, policy/permission enforcement, and OS automation.

> **Current Status — Phase 0 (Project Foundation)**
> This repository contains the Phase 0 engineering foundation: monorepo structure, versioned contracts, Tauri 2 + React desktop shell, Rust host runtime foundation, Python 3.12+ FastAPI runtime foundation, CI workflows, and architecture documentation.
> Voice streaming, LangGraph multi-step execution, OS automation adapters, and the 3D human avatar rig are **not yet implemented** and will be built in subsequent phases under strict verification and security rules.

---

## Architecture Overview

| Layer            | Technology                                                                | Responsibility                                                                                                                                          |
| ---------------- | ------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Desktop UI**   | React, TypeScript, Tailwind CSS, shadcn/ui, Framer Motion, Three.js / R3F | Avatar presentation, permission visibility HUD, approvals, chat/task timeline, settings                                                                 |
| **Desktop Host** | Tauri 2, Rust                                                             | Window/tray lifecycle, OS Keychain secrets, permission checks, emergency stop, authenticated local IPC & Python sidecar supervision, native OS adapters |
| **AI Runtime**   | Python 3.12+, FastAPI, Pydantic v2, LangGraph (planned), AsyncIO          | Reasoning orchestration, typed tool planning, policy enforcement, voice session coordination, SQLite memory                                             |
| **Contracts**    | JSON Schema, Pydantic v2, Zod                                             | Single versioned source of truth across TypeScript frontend and Python backend                                                                          |
| **Automation**   | Playwright, Windows UI Automation, macOS Accessibility API                | Controlled, policy-gated browser & desktop execution with result verification                                                                           |

---

## Supported Platforms & Verified Baseline

- **macOS**: Tested on macOS 26.7.3 (`x86_64`); targets macOS 13+ (`arm64` / `x86_64`) for production distribution (Apple Silicon `aarch64-apple-darwin` builds require installing the target or building on Apple Silicon / CI).
- **Windows**: Targets Windows 10 (19045+) / Windows 11 (`x86_64`) with WebView2 Runtime. Verified in CI on Windows runners and requires physical/VM Windows device testing before any release claims.

See [Platform Support](docs/architecture/platform-support.md) and [Local Setup](docs/development/local-setup.md) for pinned toolchain requirements.

---

## Repository Structure

```text
ivy/
├── apps/desktop/          # Tauri 2 + React + TypeScript desktop application
├── services/agent-runtime/# Python 3.12+ FastAPI AI runtime
├── packages/contracts/    # Versioned JSON Schemas + generated Pydantic & Zod validators
├── packages/ui/           # Shared UI primitives & components
├── packages/design-tokens/# Shared visual tokens
├── packages/config/       # Shared ESLint, Prettier, TypeScript configs
├── automation/            # Browser, OS accessibility, screenshot & verification modules
├── assets/                # 3D avatar assets, animations, sounds, fonts
├── infrastructure/        # Docker, DB, monitoring, CI/deployment configs
├── scripts/               # Development, build, release, and maintenance scripts
├── tests/                 # Cross-component integration, e2e, security & contract fixtures
└── docs/                  # Architecture, API, security, setup, ADRs & operations docs
```

---

## Quick Start (Phase 0)

Prerequisites: **Node.js 22+ (tested on 25.x)**, **pnpm 10+**, **Python 3.12+**, **uv 0.9+**, **Rust 1.85+ (`rustc`/`cargo`)**, and platform build dependencies (Xcode on macOS; MSVC Build Tools + WebView2 on Windows).

```bash
# 1. Install JavaScript / TypeScript workspace dependencies
pnpm install

# 2. Generate & verify shared contracts (JSON Schema -> Pydantic & Zod)
pnpm contracts:verify

# 3. Setup Python 3.12 runtime environment
./scripts/development/setup-python.sh

# 4. Run full verification suite (frontend, contracts, python, rust)
./scripts/development/verify-all.sh
```

For full setup instructions (including Windows PowerShell equivalents and Tauri development commands), read [docs/development/local-setup.md](docs/development/local-setup.md).

---

## Documentation Index

- [ARCHITECTURE.md](ARCHITECTURE.md) — Core system boundaries, module responsibilities, and non-negotiable invariants
- [SECURITY.md](SECURITY.md) — Security model, threat boundaries, secret handling, and vulnerability reporting
- [CONTRIBUTING.md](CONTRIBUTING.md) — Git workflow, branch protection, conventional commits, and PR gates
- [docs/architecture/system-overview.md](docs/architecture/system-overview.md) — Detailed component breakdown
- [docs/architecture/data-flow.md](docs/architecture/data-flow.md) — Control, event, approval, and cancellation flows
- [docs/architecture/platform-support.md](docs/architecture/platform-support.md) — Windows 10/11 & macOS version/dependency matrix
- [docs/development/local-setup.md](docs/development/local-setup.md) — Step-by-step setup & test commands
- [docs/deployment/release-overview.md](docs/deployment/release-overview.md) — Packaging, code signing, notarization & release readiness criteria
