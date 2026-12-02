# Ivy — Troubleshooting & Support Diagnostics Guide

## 1. Collecting Redacted Support Diagnostics

Ivy exposes a privacy-filtered diagnostic snapshot on the authenticated localhost runtime:
- **Metrics endpoint**: `GET /v1/observability/metrics` (app version, environment, channel, task totals/failures/crashes, provider error counters).
- **Diagnostics bundle**: `GET /v1/observability/diagnostics` (recent sanitized crash records with traceback tails, privacy filter flags, and redacted runtime context — zero secrets, audio buffers, or screenshots).
- **Local crash log**: `<diagnostics_dir>/crashes.jsonl` (created only when an unexpected exception occurs).

---

## 2. Common Issues & Resolution

| Symptom | Likely Cause | Resolution |
| --- | --- | --- |
| **Sidecar fails to start / "MissingExecutable"** | Sidecar binary missing or blocked by antivirus | Verify `agent-runtime` binary exists beside `Ivy.exe` / inside `Ivy.app/Contents/MacOS/`, or use **Settings → Advanced → Restart Sidecar**. |
| **AI Provider Unavailable (`503 provider_unavailable`)** | Missing/expired API key or offline network | Add or re-save the API key in **Settings → AI provider** (stored in OS Keychain) and verify internet connectivity. |
| **Desktop / Screen actions return `permission_denied`** | OS Accessibility or Screen Recording not granted | Open **Permissions Center** → click **Open OS Settings** and enable Ivy; restart Ivy if macOS TCC requires re-check. |
| **Task paused with `ACTION_UNCERTAIN`** | External sensitive call timed out with unverified result | Check the target service/inbox manually first; never blindly repeat until you confirm whether the action completed. |
| **Update rejected (`400 policy_blocked` / `verification_failed`)** | Untrusted URL, tampered manifest signature, or corrupt download | Ivy automatically discarded the partial file; retry update check from an official HTTPS feed. |
| **Windows SmartScreen warning** | Installer built unsigned or with a new OV cert without reputation | Only install builds signed with a valid Authenticode certificate matching `SHA256SUMS.txt`. |
