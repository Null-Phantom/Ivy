# Release & Deployment Overview

This document defines Ivy's packaging strategy, signing/notarization requirements, and mandatory production-readiness gates.

> **Important**: A passing build is **not** production readiness. No release may be labeled production-ready without signed installers, security review, reliability/soak tests, real-device validation on both Windows 10/11 and macOS, and documented rollback procedures.

---

## 1. Distribution Artifacts

| Platform          | Target Format                      | Architecture                                   | Bundled Components                                                                                                    |
| ----------------- | ---------------------------------- | ---------------------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| **macOS**         | Signed & Notarized `.dmg` / `.app` | Universal (`arm64` + `x86_64`) or split arches | Tauri binary + React static assets + bundled Python 3.12 `agent-runtime` sidecar (`apps/desktop/src-tauri/binaries/`) |
| **Windows 10/11** | Signed NSIS `.exe` and/or `.msi`   | `x86_64`                                       | Tauri binary + WebView2 bootstrapper + bundled Python 3.12 `agent-runtime` sidecar                                    |

---

## 2. Sidecar Packaging Strategy

Tauri 2 bundles external binaries via `bundle.externalBin` using target-triple suffixes:

- `agent-runtime-x86_64-apple-darwin`
- `agent-runtime-aarch64-apple-darwin`
- `agent-runtime-x86_64-pc-windows-msvc.exe`

In Phase 0, `apps/desktop/src-tauri/binaries/` holds a placeholder `.gitkeep`; standalone frozen sidecar build scripts (`scripts/build/`) and Playwright browser runtime provisioning will be implemented and tested in CI prior to Phase 5 release packaging.

---

## 3. Signing, Notarization & Secrets

### macOS

- Code sign with **Developer ID Application** certificate and hardened runtime (`entitlements.plist`).
- Submit `.dmg`/`.app` to Apple `xcrun notarytool` and staple ticket (`xcrun stapler staple`).
- Verify with `spctl --assess --type execute --verbose` on a clean Mac.

### Windows

- Sign installer and all embedded executables (`agent-runtime-*.exe`, `ivy.exe`) with an EV or trusted Authenticode certificate (`signtool` / Azure Trusted Signing).
- Verify SmartScreen behavior and installation under non-admin user profiles on clean Windows 10 and Windows 11 machines.

---

## 4. Production Release Checklist (Gate Criteria)

- [ ] CI green on `macos-latest` and `windows-latest` across lint, typecheck, contract parity, unit, and integration suites.
- [ ] Dependency and secret scanners report zero critical/high unresolved findings.
- [ ] Real-device validation passed on Windows 10, Windows 11, macOS `arm64`, and macOS `x86_64` (fresh install, permissions flow, upgrade, uninstall).
- [ ] Sidecar shutdown, crash recovery, cancellation, and emergency stop verified under fault injection.
- [ ] Privacy audit verified: zero default raw audio/screenshot persistence, zero PII leakage to telemetry/logs.
- [ ] Checksums (`SHA256SUMS`), release notes, and rollback procedure published.
