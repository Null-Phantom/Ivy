# Ivy — Production Deployment Guide

## 1. Environment Separation (`development`, `staging`, `production`)

| Aspect | Development | Staging | Production |
| --- | --- | --- | --- |
| **Frontend Vite Config** | `vite build --mode development` (`sourcemap: true`) | `vite build --mode staging` (`sourcemap: "hidden"`) | `vite build --mode production` (`sourcemap: false`, `drop: ["debugger"]`) |
| **Tauri Overlay** | [tauri.conf.json](file:///c:/Users/Yug%20Mittal/Desktop/IVY/apps/desktop/src-tauri/tauri.conf.json) | [tauri.staging.conf.json](file:///c:/Users/Yug%20Mittal/Desktop/IVY/apps/desktop/src-tauri/tauri.staging.conf.json) (`ai.ivy.desktop.staging`) | [tauri.bundle.conf.json](file:///c:/Users/Yug%20Mittal/Desktop/IVY/apps/desktop/src-tauri/tauri.bundle.conf.json) (`ai.ivy.desktop`) |
| **Python Runtime (`IVY_ENV`)** | `development` (`/docs` & `/openapi.json` enabled) | `staging` (debug docs disabled) | `production` (debug docs disabled, strict privacy defaults) |
| **Update Channel** | `development` | `staging` | `stable` |
| **Provider Secrets** | Local `.env` or OS Keychain | OS Keychain via Rust host | OS Keychain via Rust host (never bundled) |

---

## 2. Release Packaging Architecture

1. **Frozen Python Sidecar** ([build_sidecar.py](file:///c:/Users/Yug%20Mittal/Desktop/IVY/scripts/build/build_sidecar.py)):
   - Packages `services/agent-runtime` (including SQL migrations under `migrations/`) via PyInstaller into `apps/desktop/src-tauri/binaries/agent-runtime-<target-triple>`.
2. **Tauri 2 Native Bundle**:
   - Bundles the React production `dist/` assets, Rust host binary, and `externalBin` sidecar into platform-native installers.
   - The Rust host generates a per-launch 256-bit CSPRNG `IVY_IPC_TOKEN` and binds the Python runtime strictly to `127.0.0.1` on an ephemeral port.

---

## 3. Required External Credentials & Accounts (GitHub Actions Secrets)

Production releases cannot be signed, notarized, or published without these externally provisioned credentials configured in GitHub Actions repository/environment secrets:

### Windows Signing
- `WINDOWS_SIGNING_CERT_B64`: Base64-encoded `.pfx` Authenticode code-signing certificate (EV or Organization Validated, or Azure Trusted Signing credentials).
- `WINDOWS_SIGNING_CERT_PASSWORD`: Password protecting the `.pfx` certificate.

### macOS Signing & Notarization
- Active **Apple Developer Program** membership (Organization or Individual).
- `APPLE_CERTIFICATE_B64`: Base64-encoded `.p12` **Developer ID Application** (and optionally Developer ID Installer) certificate exported from Keychain Access.
- `APPLE_CERTIFICATE_PASSWORD`: Password for the `.p12` export.
- `APPLE_SIGNING_IDENTITY`: Full certificate identity string (e.g. `Developer ID Application: Your Org (TEAMID)`).
- `APPLE_ID`: Apple ID email used with `xcrun notarytool`.
- `APPLE_APP_SPECIFIC_PASSWORD`: App-specific password generated at `appleid.apple.com`.
- `APPLE_TEAM_ID`: 10-character Apple Developer Team ID.

### Signed Update Manifests
- `IVY_UPDATE_SIGNING_PRIVATE_KEY`: Base64-encoded 32-byte Ed25519 private key used by [sign_manifest.py](file:///c:/Users/Yug%20Mittal/Desktop/IVY/scripts/release/sign_manifest.py) to sign `latest.json`. The matching public key is configured via `IVY_UPDATE_PUBLIC_KEY_B64`.

---

## 4. Release Pipeline Execution

The release workflow ([release.yml](file:///c:/Users/Yug%20Mittal/Desktop/IVY/.github/workflows/release.yml)) runs automatically on `v*.*.*` tags or manual `workflow_dispatch`:
1. `verify-release-gates`: Contract parity, ESLint, TypeScript, Vitest, Ruff, Mypy, Pytest, `pnpm audit`, and `pip-audit`.
2. `build-windows`: Builds NSIS/MSI installers on `windows-latest`, enforces Authenticode signature verification (`Get-AuthenticodeSignature`) for production, and writes `SHA256SUMS.txt`.
3. `build-macos`: Builds `.app` and `.dmg` for `aarch64-apple-darwin` and `x86_64-apple-darwin` on `macos-latest` with hardened runtime + `entitlements.plist`, signs, notarizes via `notarytool`, staples, and verifies with `spctl --assess`.
4. `publish-release`: Generates Ed25519-signed `latest.json` and creates a draft GitHub Release for final human smoke sign-off before marking public.
