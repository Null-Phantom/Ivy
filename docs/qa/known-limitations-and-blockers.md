# Ivy — Known Limitations & Release Blockers

## 1. Release Readiness Determination

**Current Status: CONDITIONAL / NOT READY FOR GENERAL RELEASE (GA)**  
While all Python runtime, LangGraph agent, memory, recovery, contract parity, frontend, and security tests executed in this environment pass (`36/36` Python tests, `18/18` JS/TS tests across contracts/UI/desktop, `0` npm/PyPI vulnerabilities), full production release readiness **cannot be declared** until the cross-platform native desktop gates below are executed and verified on real hardware.

---

## 2. Release Blockers (Must Resolve Before Shipping Installers)

| ID | Blocker | Impact | Required Action to Clear |
| --- | --- | --- | --- |
| **RB-01** | **Rust / Tauri Native Build & Sidecar Integration Test Not Executed Locally** | `cargo` is not installed on this workstation, so `apps/desktop/src-tauri` (including the newly updated `"chrome"` allowlist in `windows/mod.rs` and `macos/mod.rs` and updated `sidecar_integration.rs`) was not compiled or tested locally. | Run `cargo fmt --check`, `cargo clippy -- -D warnings`, and `cargo test` on both `windows-latest` and `macos-latest` CI runners. |
| **RB-02** | **Live macOS Hardware TCC & Accessibility Verification Pending** | macOS Accessibility (`AXIsProcessTrusted`), Screen Recording (`CGPreflightScreenCaptureAccess`), and signed `.app` notarization entitlements cannot be verified on Windows. | Execute smoke checklist on signed macOS build with TCC permissions granted and denied. |
| **RB-03** | **Live WebGL Avatar FPS, Display Scaling & Audio Hardware Soak** | Live GPU frame rate, OS DPI scaling (`125%`/`150%`/`200%`), and physical microphone/speaker barge-in echo cancellation were tested only via unit/JSDOM/synthetic PCM harnesses. | Run live Tauri desktop soak test on physical Windows and macOS laptops with real audio devices. |
| **RB-04** | **Live Cloud Provider Smoke Validation** | `OpenAILLMProvider`, STT/TTS, and Porcupine wake-word adapters were verified via mocked HTTP/WebSocket transports and stub engines; live API latency/rate-limit behavior is unverified with production keys. | Run controlled staging verification using dedicated test API keys in `Settings -> AI provider`. |

---

## 3. Known Product & Platform Limitations

1. **Windows UIPI (User Interface Privilege Isolation)**: Ivy runs unprivileged (standard integrity level) by design and cannot inspect or control elevated Administrator windows or UAC prompts.
2. **Unsupported Custom GPU / DRM Surfaces**: Fullscreen games, DRM media players, and Electron/CEF applications without accessibility bridges may return empty accessibility trees; Ivy reports `unverified` / `element_not_found` rather than claiming success.
3. **Coordinate Mouse Fallbacks**: `desktop.mouse_action` marks results `uncertain` (`unverified`) until a follow-up UI or screen observation confirms the state change.
4. **Windows Symlink Restriction**: Standard non-Developer-Mode Windows accounts cannot create filesystem symlinks (`WinError 1314`).
5. **Windows Sandbox Runtime Note**: Inside restricted Windows sandbox environments that block background thread/socket initialization, `aiosqlite` and `git` network calls must execute in standard user-level desktop execution rather than sandboxed child shells.
6. **Frontend Bundle Chunk Warning**: Vite warns that `DigitalHumanStage` (`1,050.75 kB` minified / `284.98 kB` gzip) and main entry (`717.96 kB` minified / `220.96 kB` gzip) exceed 500 kB due to Three.js / React Three Fiber; lazy-loading `DigitalHumanStage` is recommended as a follow-up optimization.
