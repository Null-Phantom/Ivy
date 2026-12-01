# Local Development Setup Guide

This guide covers setting up Ivy on **macOS** and **Windows 10/11**.

---

## 1. Prerequisites

### All Platforms

- **Git** (`2.40+`)
- **Node.js** (`22+`, verified on `25.5.0`) and **pnpm** (`10.x` via Corepack or Homebrew/npm)
- **Python 3.12+** (`uv` can install and pin `3.12` automatically)
- **uv** (`0.9+`)
- **Rust** (`rustup` with stable toolchain, `rustfmt`, `clippy`)

### macOS Specific

```bash
xcode-select --install
# Verify Xcode & Python 3.12
xcodebuild -version
uv python install 3.12
```

### Windows 10/11 Specific (PowerShell)

1. Install **Visual Studio 2022 Build Tools** with _Desktop development with C++_ and Windows SDK.
2. Verify **Microsoft Edge WebView2 Runtime** is installed (standard on Windows 11; install Evergreen Bootstrapper on Windows 10 if absent).
3. Install **Rust** (`rustup-init.exe` targeting `x86_64-pc-windows-msvc`), **Node.js 22+**, **pnpm 10+**, and **uv**:

```powershell
winget install Astral-sh.uv
corepack enable
uv python install 3.12
```

---

## 2. Bootstrap Workspace

```bash
# 1. Copy local env template (optional for standalone backend dev)
cp .env.example .env

# 2. Install Node workspace packages
pnpm install

# 3. Create & sync Python 3.12 virtual environment
./scripts/development/setup-python.sh
# Windows PowerShell equivalent:
# cd services/agent-runtime; uv sync --python 3.12 --extra dev
```

---

## 3. Shared Contracts Workflow

Canonical schemas live in `packages/contracts/schemas/` and `packages/contracts/events/`. Never hand-edit generated files under `packages/contracts/generated/` or `services/agent-runtime/ivy/contracts/`.

```bash
# Regenerate Pydantic v2 + Zod validators from canonical JSON Schemas
pnpm contracts:generate

# Verify zero drift and run cross-language parity fixture tests
pnpm contracts:verify
```

---

## 4. Verification Commands

Run the full verification suite locally before committing:

```bash
# All checks (contracts, frontend lint/typecheck/tests, python lint/mypy/pytest, rust fmt/clippy/test)
./scripts/development/verify-all.sh
```

Individual commands:

```bash
# Frontend & workspace
pnpm lint
pnpm format:check
pnpm typecheck
pnpm test

# Python runtime
cd services/agent-runtime
uv run --python 3.12 ruff check .
uv run --python 3.12 ruff format --check .
uv run --python 3.12 mypy ivy tests
uv run --python 3.12 pytest

# Rust / Tauri host
cd apps/desktop/src-tauri
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test
```

---

## 5. Running Desktop & Runtime in Dev Mode

```bash
# Terminal 1: Start standalone Python runtime (for backend-only dev)
cd services/agent-runtime
IVY_IPC_TOKEN=dev-local-token IVY_RUNTIME_PORT=8742 uv run --python 3.12 python -m ivy

# Terminal 2: Start full Tauri desktop shell (Rust auto-spawns Python sidecar on 127.0.0.1:0)
pnpm desktop:dev
```

For Windows 10/11 and macOS sidecar build, Keychain, and debugging details, see [docs/operations/runtime-debugging.md](../operations/runtime-debugging.md).

_(Note: When launched via Tauri in integrated mode, Rust manages the ephemeral localhost port and per-session `IVY_IPC_TOKEN` automatically.)_
