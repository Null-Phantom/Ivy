# Ivy — Platform Support & Dependency Matrix

This document defines supported target operating systems, pinned toolchain baselines, and native OS requirements for **Windows 10/11** and **macOS**.

---

## 1. Target Desktop Operating Systems

| Platform    | Target Versions                                       | Architecture                         | Verification Status (Phase 0)                                                                                                                  |
| ----------- | ----------------------------------------------------- | ------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| **macOS**   | macOS 13 (Ventura) – macOS 26+                        | `x86_64` and `arm64` (Apple Silicon) | Verified locally on **macOS 26.7.3 (`x86_64`)**; `aarch64-apple-darwin` target must be built on Apple Silicon or added via `rustup target add` |
| **Windows** | Windows 10 (22H2 / Build 19045+) & Windows 11 (23H2+) | `x86_64`                             | Configured for **GitHub Actions `windows-latest`**; requires real Windows 10/11 hardware/VM testing before any release claims                  |

---

## 2. Pinned Development Toolchain

| Tool        | Minimum / Pinned Version                         | Notes                                                                                                     |
| ----------- | ------------------------------------------------ | --------------------------------------------------------------------------------------------------------- |
| **Node.js** | `>=22.0.0` (verified on `v25.5.0`)               | Required for Vite, React, TypeScript, and Tauri CLI                                                       |
| **pnpm**    | `10.x` (verified on `10.28.1`)                   | Monorepo workspace package manager (`packageManager` pinned in root `package.json`)                       |
| **Python**  | `>=3.12,<3.14` (verified on `3.12.12`)           | **Note**: On systems where `python3` defaults to `3.11`, pin `python3.12` via `uv` (`uv python pin 3.12`) |
| **uv**      | `>=0.9.0` (verified on `0.9.28`)                 | Python environment, lockfile (`uv.lock`), and dependency management                                       |
| **Rust**    | `>=1.85.0` (verified on `1.100.0`)               | `rustc`, `cargo`, `rustfmt`, `clippy`                                                                     |
| **Tauri**   | `2.x` (`@tauri-apps/cli 2.x`, `tauri 2.x` crate) | Desktop application host                                                                                  |

---

## 3. Native Platform Dependencies

### macOS Requirements

- **Build tools**: Xcode (`>=15`, verified on `Xcode 26.5`) and Apple Command Line Tools.
- **Native WebView**: System WKWebView (included with macOS).
- **Runtime Permissions (TCC)**:
  - `NSMicrophoneUsageDescription` (voice input & local wake word)
  - Accessibility (`AXIsProcessTrusted` / System Settings -> Privacy & Security -> Accessibility) for desktop UI automation
  - Screen Recording (`CGPreflightScreenCaptureAccess`) for permissioned desktop observation
- **Distribution**: Developer ID Application signing + Apple notarization (`notarytool`) + hardened runtime entitlements.

### Windows 10/11 Requirements

- **Build tools**: Visual Studio 2022 Build Tools with "Desktop development with C++" (`MSVC v143+` and Windows 10/11 SDK).
- **WebView Runtime**: Microsoft Edge WebView2 Runtime (pre-installed on Windows 11; bundled bootstrapper/check required for Windows 10).
- **Native Automation**: Windows UI Automation (`UIAutomationCore` via `windows` / `uiautomation` crates or isolated COM bridge) and Windows Credential Manager (`keyring`).
- **Distribution**: Authenticode code-signing certificate and NSIS/MSI installer validation on clean Windows 10 and Windows 11 VMs.

---

## 4. Honest Platform Limitations (Phase 0)

- Windows UI Automation, Windows installer generation, and Windows Credential Manager behavior are **not yet executed on real Windows hardware** from this macOS workstation; CI Windows checks verify compilation, linting, and unit tests until Windows device testing is performed.
- Apple Silicon (`arm64`) universal macOS builds are not locally verified when running solely on an `x86_64` Mac without the `aarch64-apple-darwin` target and native testing.
