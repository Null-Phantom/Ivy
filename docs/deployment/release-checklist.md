# Ivy — Production Release Checklist

No release may be promoted from draft/staging to production until every gate below is verified with actual evidence.

## Pre-Release Gates

- [ ] **Windows Installer Tested**: Clean install on Windows 10/11 `x64` (NSIS `.exe` and `.msi`), launch, task execution, and upgrade verified.
- [ ] **macOS Installer Tested**: Clean `.dmg` install on Apple Silicon (`arm64`) and Intel (`x86_64`), launch, and TCC permission prompts verified.
- [ ] **Windows Signing Verified**: `Get-AuthenticodeSignature` returns `Valid` for `agent-runtime-x86_64-pc-windows-msvc.exe` and final installers.
- [ ] **macOS Signing & Notarization Verified**: `codesign --verify`, `xcrun notarytool`, `xcrun stapler validate`, and `spctl --assess` succeed on `.app` and `.dmg`.
- [ ] **Upgrade Tested**: Upgrading `N-1` → `N` preserves SQLite tasks/memory/checkpoints and OS Keychain credentials.
- [ ] **Uninstall Tested**: Clean uninstall removes binaries cleanly; optional data purge instructions verified.
- [ ] **Permissions Tested**: Microphone, Accessibility, Screen Observation, Browser Automation, and File Write grant/deny paths verified in UI & runtime.
- [ ] **Voice Tested**: Hindi, Hinglish, English turns, wake-word activation, and barge-in interruption verified on physical audio hardware.
- [ ] **Automation Tested**: Fast paths, LangGraph multi-step planning, payload-bound approvals, Playwright workflows, and `ACTION_UNCERTAIN` recovery verified.
- [ ] **Security Tests Passed**: Auth, path traversal, shell blocking, prompt injection isolation, `pnpm audit`, and `pip-audit` pass with 0 critical/high findings.
- [ ] **No Critical Open Defects**: Zero unresolved critical security, data-loss, or crash defects.
- [ ] **Documentation Completed**: Deployment, installation, rollback, troubleshooting, privacy, and security docs updated for release tag.

> **Current Local Verification Status:** Software QA, Python (`40/40`), Frontend (`18/18`), and dependency audits pass locally; Windows/macOS signed installer builds, notarization, and physical hardware soak remain gated on CI runners with signing secrets configured (see [known-limitations-and-blockers.md](file:///c:/Users/Yug%20Mittal/Desktop/IVY/docs/qa/known-limitations-and-blockers.md)).
