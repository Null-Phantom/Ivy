# Runtime Setup, Build & Debugging Guide (Windows 10/11 & macOS)

This guide covers building, running, and debugging Ivy's **Tauri 2 + Rust + Python FastAPI** sidecar runtime across **macOS** and **Windows 10/11**.

---

## 1. Architecture Recap

```text
React UI (WebView)
  └─ Tauri IPC (`invoke` + `ivy://runtime-*` events)
       └─ Rust Host (`src-tauri`)
            ├─ Generates per-launch 256-bit `IVY_IPC_TOKEN` (never exposed to WebView)
            ├─ Reads/writes provider keys via macOS Keychain / Windows Credential Manager
            └─ Supervises Python sidecar on `127.0.0.1:<ephemeral_port>`
                 └─ Authenticated HTTP (`Authorization: Bearer`) + WebSocket `/v1/tasks/{id}/events`
```

---

## 2. Building & Running in Development Mode

### macOS

1. Sync dependencies:
   ```bash
   pnpm install
   ./scripts/development/setup-python.sh
   ```
2. Launch Tauri desktop app (starts Vite dev server and spawns the Python 3.12 sidecar automatically):
   ```bash
   pnpm desktop:dev
   ```
3. Run standalone Python sidecar manually for backend debugging:
   ```bash
   cd services/agent-runtime
   IVY_IPC_TOKEN=dev-local-token uv run --python 3.12 python -m ivy
   ```
   On startup, stdout emits a single JSON handshake line:
   `{"event": "ready", "host": "127.0.0.1", "port": <port>, "pid": <pid>}`

### Windows 10/11 (PowerShell)

1. Ensure **Visual Studio 2022 Build Tools** (Desktop development with C++), **WebView2 Runtime**, **Rust (`x86_64-pc-windows-msvc`)**, **Node.js 22+**, **pnpm 10+**, and **uv** are installed.
2. Sync dependencies:
   ```powershell
   ./scripts/development/setup-windows.ps1
   ```
3. Launch Tauri desktop app:
   ```powershell
   pnpm desktop:dev
   ```
4. Note: In release/desktop builds, Rust spawns the sidecar with `CREATE_NO_WINDOW` (`0x08000000`) so no console terminal window flashes on Windows.

---

## 3. Debugging Sidecar, Authentication & Permissions

### Verifying Sidecar Health Over Authenticated Localhost HTTP

Use the token printed/passed in standalone mode (`IVY_IPC_TOKEN`):

```bash
curl -H "Authorization: Bearer dev-local-token" http://127.0.0.1:<port>/v1/health
```

Unauthenticated requests must return `401` with `{"code": "unauthorized_ipc", ...}`.

### Logging Inspection

- **Rust host logs**: Set `RUST_LOG=debug` before launching `pnpm desktop:dev` to view sidecar spawn, readiness handshake, health polling, and bounded restart policy messages.
- **Python runtime logs**: Python writes structured JSON logs strictly to `stderr` (with `token`, `api_key`, `secret`, and `authorization` automatically redacted to `[REDACTED]`), forwarded by Rust under the `ivy_sidecar` tracing target.

### Platform Permission Debugging

- **macOS**:
  - `Accessibility` uses `AXIsProcessTrusted()` (`ApplicationServices.framework`).
  - `ScreenObservation` uses `CGPreflightScreenCaptureAccess()` (`CoreGraphics.framework`).
  - When running unsigned dev binaries (`target/debug/ivy-desktop`), macOS TCC grants attach to your terminal/IDE host app (e.g., Terminal, iTerm2, VS Code) under **System Settings -> Privacy & Security**.
- **Windows 10/11**:
  - Credential storage uses **Windows Credential Manager** under target `ai.ivy.desktop` (`openai`, `elevenlabs`, `deepgram`).
  - Verify Credential Manager entries via **Control Panel -> User Accounts -> Credential Manager -> Windows Credentials**.

### Override Variables for Debugging

- `IVY_SIDECAR_BIN`: Override path to a packaged sidecar binary.
- `IVY_PYTHON_BIN`: Override the Python 3.12 executable path used in development mode.
- `IVY_LOG_LEVEL`: Set Python structured log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`).
