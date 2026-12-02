# Ivy — Windows Installation & Packaging Guide

## 1. Windows Installer Format Evaluation

| Format | Pros | Cons | Ivy Decision |
| --- | --- | --- | --- |
| **NSIS (`.exe`)** | Compact LZMA compression, native WebView2 bootstrapper integration, flexible per-machine/per-user install, clean uninstaller | Less common for GPO enterprise mass push | **Primary consumer installer** (`--bundles nsis`) |
| **MSI (`.msi` via WiX)** | Enterprise MDM / Intune / GPO (`msiexec /qn`) friendly, transactional Windows Installer rollback | Larger package, requires WiX Toolset on build host | **Enterprise / secondary installer** (`--bundles msi`) |

Both targets are configured in [tauri.conf.json](file:///c:/Users/Yug%20Mittal/Desktop/IVY/apps/desktop/src-tauri/tauri.conf.json) with WebView2 `embedBootstrapper`, SHA-256 Authenticode digesting, and DigiCert RFC 3161 timestamping (`http://timestamp.digicert.com`).

---

## 2. Signing Requirements

- Sign both the embedded `agent-runtime-x86_64-pc-windows-msvc.exe` sidecar and the final NSIS `.exe` / `.msi` installers with an Authenticode certificate (`signtool.exe` / Azure Trusted Signing).
- An EV Code Signing certificate or Azure Trusted Signing profile is recommended to build immediate Microsoft SmartScreen reputation.
- Verify locally using PowerShell:
  ```powershell
  Get-AuthenticodeSignature .\dist-release\windows\Ivy_0.1.0_x64-setup.exe
  ```
  Status must equal `Valid`.

---

## 3. Clean Installation (Windows 10 / 11 `x64`)

1. Verify the downloaded installer checksum against `SHA256SUMS.txt`:
   ```powershell
   Get-FileHash .\Ivy_0.1.0_x64-setup.exe -Algorithm SHA256
   ```
2. Run the signed installer (`Ivy_<version>_x64-setup.exe` or `.msi`).
3. If Microsoft Edge WebView2 Runtime is absent, the embedded bootstrapper installs it automatically.
4. Launch **Ivy** from the Start Menu. On first launch, configure optional AI provider keys in **Settings → AI provider** (stored encrypted in Windows Credential Manager).

---

## 4. Upgrading & Uninstalling

- **Upgrades**: Running a newer signed NSIS `.exe` or `.msi` with the same `ai.ivy.desktop` identifier upgrades the application binaries in place while preserving user data under `%APPDATA%\ai.ivy.desktop\` (`ivy.db` SQLite migrations run automatically on startup) and OS Credential Manager keys.
- **Uninstall**: Open **Windows Settings → Apps → Installed apps → Ivy → Uninstall** (or run the NSIS uninstaller in `Program Files\Ivy\uninstall.exe`).
- **Full Data Purge (Optional)**: After uninstalling, remove `%APPDATA%\ai.ivy.desktop\` and delete saved provider keys from Windows Credential Manager if desired.
